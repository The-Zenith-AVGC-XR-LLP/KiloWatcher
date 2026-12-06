"""Estimate the power-model settings from the PC's own hardware.

Kilowatcher measures GPU power (nvidia-smi) and CPU package power (RAPL) directly. What it
can't measure, motherboard, RAM, disks, fans and monitors, goes into a "baseline" that is
estimated here from what Windows reports about the hardware. Every figure is a typical
value, not a measurement; a plug-in power meter is still the way to an exact number.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import subprocess

log = logging.getLogger("kilowatcher.detect")

_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$c=Get-CimInstance Win32_Processor|Select-Object -First 1
[pscustomobject]@{
 chassis=@((Get-CimInstance Win32_SystemEnclosure).ChassisTypes)
 battery=@(Get-CimInstance Win32_Battery).Count
 cpu=[string]$c.Name; cores=[int]$c.NumberOfCores
 ram=@(Get-CimInstance Win32_PhysicalMemory).Count
 disks=@(Get-CimInstance -Namespace root/Microsoft/Windows/Storage MSFT_PhysicalDisk|
   ForEach-Object{[pscustomobject]@{media=[int]$_.MediaType;bus=[int]$_.BusType}})
 gpus=@(Get-CimInstance Win32_VideoController|
   ForEach-Object{[pscustomobject]@{name=[string]$_.Name;pnp=[string]$_.PNPDeviceID}})
 monitors=@(Get-CimInstance -Namespace root/wmi WmiMonitorConnectionParams|
   ForEach-Object{[int64]$_.VideoOutputTechnology})
}|ConvertTo-Json -Compress -Depth 4
"""

LAPTOP_CHASSIS = {8, 9, 10, 11, 12, 14, 18, 21, 30, 31, 32}
EMBEDDED_OUTPUTS = {6, 11, 13, 0x80000000, -0x80000000}  # LVDS, eDP, UDI embedded, internal


def probe() -> dict:
    """Raw hardware facts from Windows (empty dict if unavailable)."""
    enc = base64.b64encode(_PS.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                           capture_output=True, text=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(r.stdout or "{}")
    except Exception as e:  # noqa: BLE001
        log.warning("hardware probe failed: %s", e)
        return {}


def cpu_power(name: str, cores: int, laptop: bool) -> tuple[float, float]:
    """(TDP, idle) watts from the CPU's model name; used only when RAPL is missing."""
    n = (name or "").upper()
    m = re.search(r"(\d{4,5})([A-Z][A-Z0-9]{0,2})?\b", n)
    suffix = (m.group(2) or "") if m else ""
    if laptop or suffix in {"U", "Y", "P"}:
        tdp = (15.0 if suffix in {"U", "Y"} else
               28.0 if suffix == "P" or suffix.startswith("G") else 45.0)
        if suffix in {"HX"}:
            tdp = 55.0
    elif suffix.startswith("T"):
        tdp = 35.0
    elif suffix in {"K", "KF", "KS", "X", "X3D"} or "THREADRIPPER" in n:
        tdp = 125.0 if "INTEL" in n else 120.0
        if "THREADRIPPER" in n:
            tdp = 280.0
    elif cores and cores >= 12:
        tdp = 105.0
    else:
        tdp = 65.0
    idle = max(3.0, round(tdp * 0.1))
    return tdp, idle


def classify_gpu(name: str, pnp: str) -> str | None:
    """'measured' (NVIDIA, read live by nvidia-smi), 'integrated' (inside the CPU, so in
    the CPU reading), 'unmeasured' (a discrete AMD/Intel card), or None (virtual adapter)."""
    pnp, n = (pnp or "").upper(), (name or "").upper()
    if not pnp.startswith("PCI\\"):
        return None  # remote-desktop, virtual-display and basic-display drivers
    if "VEN_10DE" in pnp:
        return "measured"
    if "VEN_1002" in pnp:
        return "unmeasured" if re.search(r"RADEON\s*(\(TM\)\s*)?(RX|PRO|VII)", n) else "integrated"
    if "VEN_8086" in pnp:
        return "unmeasured" if re.search(r"ARC.*\b[AB]\d{3}", n) else "integrated"
    return "unmeasured"


def estimate(hw: dict) -> dict:
    """Power-model settings plus a readable breakdown of the baseline."""
    chassis = {int(c) for c in (hw.get("chassis") or []) if str(c).lstrip("-").isdigit()}
    laptop = bool(hw.get("battery")) or bool(chassis & LAPTOP_CHASSIS)
    parts: list[tuple[str, float]] = []
    if laptop:
        parts.append(("Laptop board, RAM, fans", 8.0))
    else:
        parts.append(("Motherboard and chipset", 25.0))
        parts.append(("Fans and cooling", 8.0))
        ram = int(hw.get("ram") or 2)
        parts.append((f"RAM ({ram} module{'s' if ram != 1 else ''})", 3.0 * ram))
    hdd = ssd = nvme = 0
    for d in hw.get("disks") or []:
        if d.get("bus") == 7:  # USB: often self-powered or not always attached
            continue
        if d.get("bus") == 17:
            nvme += 1
        elif d.get("media") == 3:
            hdd += 1
        else:
            ssd += 1
    if nvme:
        parts.append((f"NVMe SSD × {nvme}", 3.0 * nvme))
    if ssd:
        parts.append((f"SATA SSD × {ssd}", 2.0 * ssd))
    if hdd:
        parts.append((f"Hard disk × {hdd}", 6.0 * hdd))
    outs = [int(m) for m in hw.get("monitors") or []]
    internal = sum(1 for m in outs if m in EMBEDDED_OUTPUTS)
    external = len(outs) - internal
    if laptop and (internal or not outs):
        parts.append(("Built-in screen", 5.0))
    if external:
        parts.append((f"Monitor × {external} (typical 24–27\")", 25.0 * external))
    gpus = []
    for g in hw.get("gpus") or []:
        how = classify_gpu(g.get("name", ""), g.get("pnp", ""))
        if not how:
            continue
        gpus.append({"name": (g.get("name") or "").strip(), "how": how})
        if how == "unmeasured":  # its idle draw at least; load can't be read for this card
            parts.append((f"{gpus[-1]['name']} (idle, not measured live)", 5.0 if laptop else 15.0))
    tdp, idle = cpu_power(hw.get("cpu", ""), int(hw.get("cores") or 0), laptop)
    return {
        "gpus": gpus,
        "baseline_w": round(sum(w for _, w in parts)),
        "psu_efficiency_pct": 88.0 if laptop else 90.0,
        "cpu_tdp_w": tdp, "cpu_idle_w": idle,
        "kind": "laptop" if laptop else "desktop",
        "cpu": (hw.get("cpu") or "").strip(),
        "parts": [{"name": n, "w": w} for n, w in parts],
    }


POWER_KEYS = ("baseline_w", "psu_efficiency_pct", "cpu_tdp_w", "cpu_idle_w")


def apply(save=None) -> dict | None:
    """Detect and store the estimate when the power model is on automatic."""
    from . import config
    s = config.load()
    if s.get("power_auto") is None:
        # first run of this version: automatic only if the user never changed the old defaults
        old = {"baseline_w": 75.0, "psu_efficiency_pct": 90.0, "cpu_tdp_w": 125.0, "cpu_idle_w": 15.0}
        untouched = all(float(s.get(k) or 0) == v for k, v in old.items())
        config.save({"power_auto": untouched})
        if not untouched:
            return None
    elif not s.get("power_auto"):
        return None
    hw = probe()
    if not hw:
        return None
    est = estimate(hw)
    (save or config.save)({**{k: est[k] for k in POWER_KEYS}, "power_detected": est})
    log.info("power model detected: %s", est)
    return est
