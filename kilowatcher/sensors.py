"""Power sensors: NVIDIA GPU (nvidia-smi), CPU package (RAPL via PDH), per-PID GPU use."""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
import time

import psutil

log = logging.getLogger("kilowatcher.sensors")
CREATE_NO_WINDOW = 0x08000000
_job = None


def _kill_with_us(proc: subprocess.Popen) -> None:
    """Put a child in a job object that Windows closes when Kilowatcher exits,
    so no orphaned nvidia-smi is left behind even after a hard kill."""
    global _job
    try:
        import win32api
        import win32con
        import win32job
        if _job is None:
            _job = win32job.CreateJobObject(None, "")
            info = win32job.QueryInformationJobObject(
                _job, win32job.JobObjectExtendedLimitInformation)
            info["BasicLimitInformation"]["LimitFlags"] |=                 win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(
                _job, win32job.JobObjectExtendedLimitInformation, info)
        h = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE,
                                 False, proc.pid)
        win32job.AssignProcessToJobObject(_job, h)
        win32api.CloseHandle(h)
    except Exception as e:  # noqa: BLE001
        log.debug("job object unavailable: %s", e)


class GpuPower:
    """Keeps one long-lived `nvidia-smi -lms` process and reads its lines.

    Much lighter than spawning nvidia-smi every sample.
    """

    def __init__(self, period_ms: int = 1000):
        self.period_ms = period_ms
        self.watts: dict[str, float] = {}
        self.names: dict[str, str] = {}
        self.updated = 0.0
        self.available = shutil.which("nvidia-smi") is not None
        self._proc: subprocess.Popen | None = None
        self._stop = threading.Event()
        if self.available:
            threading.Thread(target=self._run, name="nvidia-smi", daemon=True).start()

    def _run(self):
        while not self._stop.is_set():
            try:
                self._proc = subprocess.Popen(
                    ["nvidia-smi", "--query-gpu=index,name,power.draw",
                     "--format=csv,noheader,nounits", f"-lms={self.period_ms}"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                    creationflags=CREATE_NO_WINDOW)
                _kill_with_us(self._proc)
                for line in self._proc.stdout:  # type: ignore[union-attr]
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) >= 3:
                        try:
                            self.watts[parts[0]] = float(parts[2])
                            self.names[parts[0]] = parts[1]
                            self.updated = time.time()
                        except ValueError:
                            pass  # "[N/A]"
                    if self._stop.is_set():
                        break
            except Exception as e:  # noqa: BLE001
                log.warning("nvidia-smi failed: %s", e)
            finally:
                self._kill()
            self._stop.wait(10)

    def _kill(self):
        p, self._proc = self._proc, None
        if p and p.poll() is None:
            p.kill()

    def read(self) -> float | None:
        if not self.available or time.time() - self.updated > 10:
            return None
        return sum(self.watts.values())

    def stop(self):
        self._stop.set()
        self._kill()


class PdhSensors:
    """RAPL package power and per-process GPU engine utilisation via one PDH query."""

    PID_RE = re.compile(r"pid_(\d+)_luid_(0x[0-9a-fA-F]+_0x[0-9a-fA-F]+)_.*?engtype_([A-Za-z0-9]+)")

    def __init__(self):
        self.ok = False
        self.rapl_ok = False
        self.gpu_ok = False
        self.proc_ok = False
        self.proc_pct: dict[int, tuple[str, float]] = {}
        self._built = 0.0
        self._build()

    def _build(self):
        self.nv_luids = nvidia_luids()  # refreshed hourly with the counters (driver resets)
        try:
            import win32pdh
            self._pdh = win32pdh
            self.q = win32pdh.OpenQuery()
            try:
                self.rapl = win32pdh.AddEnglishCounter(
                    self.q, r"\Energy Meter(RAPL_Package0_PKG)\Power")
                self.rapl_ok = True
            except Exception:
                self.rapl, self.rapl_ok = None, False
            try:  # "name:pid" instances, all processes in one cheap call
                self.proc = win32pdh.AddEnglishCounter(
                    self.q, r"\Process V2(*)\% Processor Time")
                self.proc_ok = True
            except Exception:
                self.proc, self.proc_ok = None, False
            try:
                self.gpu = win32pdh.AddEnglishCounter(
                    self.q, r"\GPU Engine(*)\Utilization Percentage")
                self.gpu_ok = True
            except Exception:
                self.gpu, self.gpu_ok = None, False
            win32pdh.CollectQueryData(self.q)
            self.ok = True
        except Exception as e:  # noqa: BLE001
            log.warning("PDH unavailable: %s", e)
            self.ok = False
        self._built = time.time()

    def collect(self) -> tuple[float | None, dict[int, float]]:
        """Returns (cpu_package_watts or None, {pid: gpu_util_percent})."""
        if not self.ok:
            return None, {}
        if time.time() - self._built > 3600:  # refresh wildcard instances hourly
            try:
                self._pdh.CloseQuery(self.q)
            except Exception:
                pass
            self._build()
        pdh = self._pdh
        try:
            pdh.CollectQueryData(self.q)
        except Exception:
            return None, {}
        cpu_w = None
        if self.rapl_ok:
            try:
                mw = pdh.GetFormattedCounterValue(self.rapl, pdh.PDH_FMT_DOUBLE)[1]
                cpu_w = mw / 1000.0 if mw > 0 else None
            except Exception:
                cpu_w = None
        per_pid: dict[int, float] = {}
        if self.gpu_ok:
            try:
                arr = pdh.GetFormattedCounterArray(self.gpu, pdh.PDH_FMT_DOUBLE)
                by: dict[tuple[int, str], float] = {}
                for name, v in arr.items():
                    m = self.PID_RE.search(name)
                    if not m or v <= 0:
                        continue
                    # only work on the NVIDIA card shares its measured power; apps drawing on
                    # integrated graphics (laptops) would otherwise be charged for it
                    if self.nv_luids and m.group(2).lower() not in self.nv_luids:
                        continue
                    k = (int(m.group(1)), m.group(3))
                    by[k] = by.get(k, 0.0) + v
                for (pid, _eng), v in by.items():  # busiest engine type per pid
                    per_pid[pid] = max(per_pid.get(pid, 0.0), min(v, 100.0))
            except Exception:
                pass
        procs: dict[int, tuple[str, float]] = {}
        if self.proc_ok:
            try:
                arr = pdh.GetFormattedCounterArray(
                    self.proc, pdh.PDH_FMT_DOUBLE | pdh.PDH_FMT_NOCAP100)
                for inst, v in arr.items():
                    name, _, pid = inst.rpartition(":")
                    if name and pid.isdigit() and pid != "0" and v > 0:
                        procs[int(pid)] = (name, v)
            except Exception:
                pass
        self.proc_pct = procs
        return cpu_w, per_pid


def nvidia_luids() -> set[str]:
    """Windows adapter ids ('0xHIGH_0xLOW', as in the GPU Engine counter names) of NVIDIA
    cards, read through DXGI. Empty if unavailable, which means: don't filter."""
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16),
                        ("d", ctypes.c_ubyte * 8)]

        class DESC1(ctypes.Structure):
            _fields_ = [("Description", ctypes.c_wchar * 128), ("VendorId", ctypes.c_uint),
                        ("DeviceId", ctypes.c_uint), ("SubSysId", ctypes.c_uint),
                        ("Revision", ctypes.c_uint), ("DedicatedVideoMemory", ctypes.c_size_t),
                        ("DedicatedSystemMemory", ctypes.c_size_t),
                        ("SharedSystemMemory", ctypes.c_size_t), ("LuidLow", wintypes.DWORD),
                        ("LuidHigh", ctypes.c_long), ("Flags", ctypes.c_uint)]

        def method(obj, index, *argtypes):  # COM vtable call
            vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
            return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtbl[index])

        iid = GUID(0x770AAE78, 0xF26F, 0x4DBA,  # IID_IDXGIFactory1
                   (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
        factory = ctypes.c_void_p()
        if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory)) != 0:
            return set()
        out, i = set(), 0
        try:
            while i < 16:
                adapter = ctypes.c_void_p()
                enum = method(factory, 12, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))
                if enum(factory, i, ctypes.byref(adapter)) != 0:  # EnumAdapters1
                    break
                d = DESC1()
                if method(adapter, 10, ctypes.POINTER(DESC1))(adapter, ctypes.byref(d)) == 0 \
                        and d.VendorId == 0x10DE:  # GetDesc1, NVIDIA
                    out.add(f"0x{d.LuidHigh & 0xFFFFFFFF:08x}_0x{d.LuidLow:08x}")
                method(adapter, 2)(adapter)  # Release
                i += 1
        finally:
            method(factory, 2)(factory)
        return out
    except Exception as e:  # noqa: BLE001
        log.debug("DXGI adapter list unavailable: %s", e)
        return set()


SCRIPT_HOSTS = {"python.exe", "pythonw.exe", "python3.exe", "node.exe", "java.exe",
                "javaw.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "bun.exe", "deno.exe",
                "uv.exe"}


def label_for(proc: psutil.Process, name: str) -> str:
    """'python.exe (train.py)' for script hosts so training runs stand out."""
    if name.lower() not in SCRIPT_HOSTS:
        return name
    try:
        args = proc.cmdline()[1:]
    except Exception:
        return name
    it = iter(args)
    for a in it:
        if a == "-m":
            mod = next(it, "")
            return f"{name} (-m {mod})" if mod else name
        if a in ("-c", "-Command", "-command", "/c", "/C"):
            return name
        if a in ("-W", "-X", "--require", "-r", "-cp", "-classpath", "-jar"):
            nxt = next(it, "")
            if a == "-jar" and nxt:
                return f"{name} ({re.split(r'[\\/]', nxt)[-1]})"
            continue
        if a.startswith("-") or a.startswith("/"):
            continue
        base = re.split(r"[\\/]", a)[-1]
        return f"{name} ({base})" if base else name
    return name
