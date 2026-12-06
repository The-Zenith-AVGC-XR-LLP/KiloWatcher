"""App icons for the Apps page, taken from each program's own .exe and cached as PNG.

The sampler remembers where each exe lives (table app_exe); icons are extracted in the
background the first time the Apps page asks for them. Nothing leaves the PC.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import tempfile
import threading
from pathlib import Path

from . import config, db

log = logging.getLogger("kilowatcher.icons")

_known: dict[str, str] = {}       # exe name (lower) -> full path
_tried: set[str] = set()          # extraction attempted this session
_busy = threading.Lock()

_PS = r"""
Add-Type -AssemblyName System.Drawing
$jobs = Get-Content -Raw -Encoding UTF8 $args[0] | ConvertFrom-Json
foreach ($j in $jobs) {
  try {
    $i = [System.Drawing.Icon]::ExtractAssociatedIcon($j.src)
    if ($i) { $b = $i.ToBitmap(); $b.Save($j.dst, [System.Drawing.Imaging.ImageFormat]::Png); $b.Dispose(); $i.Dispose() }
  } catch {}
}
"""


def icon_dir() -> Path:
    return config.DATA_DIR / "icons"


def exe_of(label: str) -> str:
    """'python.exe (train.py)' -> 'python.exe'; '' for Kilowatcher's own rows like '(base system)'."""
    if not label or label.startswith("("):
        return ""
    return label.split(" (", 1)[0].strip()


def file_name(exe: str) -> str:
    return re.sub(r"[^a-z0-9._-]", "_", exe.lower())[:120] + ".png"


def remember(exe: str, path: str) -> None:
    """Called by the sampler for each new process; stores the exe's location once."""
    k = exe.lower()
    if not path or _known.get(k) == path:
        return
    _known[k] = path
    try:
        db.execute("INSERT OR REPLACE INTO app_exe(exe, path) VALUES(?, ?)", (k, path))
    except Exception as e:  # noqa: BLE001
        log.debug("app_exe: %s", e)


def icon_file(exe: str) -> Path | None:
    f = icon_dir() / file_name(exe)
    return f if f.exists() else None


def ensure(exes: list[str]) -> None:
    """Start extracting icons that aren't cached yet (in the background)."""
    want = []
    for e in {x.lower() for x in exes if x}:
        if e in _tried or icon_file(e):
            continue
        path = _known.get(e)
        if not path:
            rows = db.execute("SELECT path FROM app_exe WHERE exe=?", (e,))
            path = rows[0][0] if rows else ""
            if path:
                _known[e] = path
        if not path:
            continue  # not seen running yet: try again on a later request
        _tried.add(e)
        if Path(path).exists() and _has_icon(path):
            want.append({"src": path, "dst": str(icon_dir() / file_name(e))})
    if want:
        threading.Thread(target=_extract, args=(want,), name="icons", daemon=True).start()


def _has_icon(path: str) -> bool:
    """False for exes without an icon of their own (Windows would show its generic one;
    the page's coloured letter looks better)."""
    try:
        import win32gui
        return win32gui.ExtractIconEx(path, -1) > 0
    except Exception:  # noqa: BLE001
        return True


def _extract(jobs: list[dict]) -> None:
    with _busy:
        icon_dir().mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(jobs, f)
            job_file = f.name
        script = Path(tempfile.gettempdir()) / "kilowatcher_icons.ps1"
        script.write_text(_PS, encoding="utf-8")
        try:
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-File", str(script), job_file], capture_output=True, timeout=120,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as e:  # noqa: BLE001
            log.warning("icon extraction failed: %s", e)
        finally:
            Path(job_file).unlink(missing_ok=True)
