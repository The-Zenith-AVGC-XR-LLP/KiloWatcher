"""Background sampler: reads power every few seconds and attributes energy to apps."""
from __future__ import annotations

import collections
import datetime as dt
import logging
import threading
import time

import psutil

from . import config, db, icons
from .sensors import GpuPower, PdhSensors, label_for

log = logging.getLogger("kilowatcher.sampler")

BASE_LABEL = "(base system)"
CPU_IDLE_LABEL = "(CPU idle)"
GPU_IDLE_LABEL = "(GPU idle)"


class Sampler:
    def __init__(self):
        self.gpu = GpuPower()
        self.pdh = PdhSensors()
        self.ncpu = psutil.cpu_count() or 1
        self.live = collections.deque(maxlen=720)  # ~1 h at 5 s
        self.current: dict = {}
        self._prev_cpu: dict[int, tuple[float, float, str]] = {}  # pid -> (create, cpu_s, label)
        self._labels: dict[tuple[int, str], str] = {}
        self._pid_label: dict[int, str] = {}
        self._hourly: dict[str, list[float]] = {}
        self._apps: dict[tuple[str, str], list[float]] = {}
        self._last = None
        self._last_flush = time.time()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="sampler", daemon=True)
        psutil.cpu_percent(None)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=10)
        self.flush()
        self.gpu.stop()

    # ------------------------------------------------------------------
    def _label(self, pid: int, name: str) -> str:
        """Cached app label for a pid (cmdline is read once, only for script hosts)."""
        key = (pid, name)
        lab = self._labels.get(key)
        if lab is None:
            kernel = {"system", "registry", "memory compression", "secure system", "interrupts",
                      "vmmem", "vmmemwsl", "idle"}
            exe = name if name.lower().endswith(".exe") or name.lower() in kernel                 else name + ".exe"
            try:
                p = psutil.Process(pid)
                lab = label_for(p, exe)
                try:
                    icons.remember(exe, p.exe())
                except Exception:  # protected/system processes: no icon
                    pass
            except Exception:
                lab = exe
            if len(self._labels) > 5000:
                self._labels.clear()
            self._labels[key] = lab
        return lab

    def _proc_cpu(self) -> dict[str, float]:
        """Relative CPU use per app label for the last interval.

        Uses the PDH "Process V2" counter (one call for all processes). Falls back to
        psutil CPU times on Windows builds without it (much slower).
        """
        deltas: dict[str, float] = {}
        if self.pdh.proc_ok:
            self._pid_label = {}
            for pid, (name, pct) in self.pdh.proc_pct.items():
                lab = self._label(pid, name)
                self._pid_label[pid] = lab
                deltas[lab] = deltas.get(lab, 0.0) + pct
            return deltas
        seen = {}
        for p in psutil.process_iter(["pid", "name", "cpu_times", "create_time"]):
            info = p.info
            pid = info["pid"]
            ct = info.get("cpu_times")
            if pid == 0 or ct is None:  # pid 0 = System Idle Process
                continue
            cpu_s = ct.user + ct.system
            create = info.get("create_time") or 0.0
            label = self._label(pid, info.get("name") or f"pid {pid}")
            prev = self._prev_cpu.get(pid)
            if prev and prev[0] == create:
                d = cpu_s - prev[1]
                if d > 0:
                    deltas[label] = deltas.get(label, 0.0) + d
            seen[pid] = (create, cpu_s, label)
        self._prev_cpu = seen
        self._pid_label = {pid: v[2] for pid, v in seen.items()}
        return deltas

    def _pid_labels(self) -> dict[int, str]:
        return self._pid_label

    def sample(self):
        s = config.load()
        now = time.time()
        eff = max(0.3, float(s["psu_efficiency_pct"]) / 100)
        base_w = float(s["baseline_w"])

        gpu_dc = self.gpu.read()
        cpu_dc, gpu_util = self.pdh.collect()
        util = psutil.cpu_percent(None)
        cpu_src = "RAPL"
        if cpu_dc is None:
            cpu_dc = float(s["cpu_idle_w"]) + util / 100 * max(
                0.0, float(s["cpu_tdp_w"]) - float(s["cpu_idle_w"]))
            cpu_src = "estimate"
        deltas = self._proc_cpu()
        pid_labels = self._pid_labels()

        gpu_wall = (gpu_dc or 0.0) / eff
        cpu_wall = cpu_dc / eff
        total = gpu_wall + cpu_wall + base_w

        # per-app watts right now
        apps_w: dict[str, list[float]] = {}  # label -> [cpu_w, gpu_w, base_w]
        tot_cpu = sum(deltas.values())
        if tot_cpu > 0:
            for lab, d in deltas.items():
                apps_w.setdefault(lab, [0.0, 0.0, 0.0])[0] += cpu_wall * d / tot_cpu
        else:
            apps_w.setdefault(CPU_IDLE_LABEL, [0.0, 0.0, 0.0])[0] += cpu_wall
        gpu_by_label: dict[str, float] = {}
        for pid, u in gpu_util.items():
            lab = pid_labels.get(pid)
            if lab is None:  # GPU user with no CPU time this interval
                try:
                    lab = self._label(pid, psutil.Process(pid).name())
                except Exception:
                    lab = f"pid {pid}"
            gpu_by_label[lab] = gpu_by_label.get(lab, 0.0) + u
        tot_gpu = sum(gpu_by_label.values())
        if gpu_wall > 0:
            if tot_gpu >= 1.0:
                for lab, u in gpu_by_label.items():
                    apps_w.setdefault(lab, [0.0, 0.0, 0.0])[1] += gpu_wall * u / tot_gpu
            else:
                apps_w.setdefault(GPU_IDLE_LABEL, [0.0, 0.0, 0.0])[1] += gpu_wall
        apps_w.setdefault(BASE_LABEL, [0.0, 0.0, 0.0])[2] += base_w

        self.current = {
            "ts": now, "gpu_w": round(gpu_wall, 1), "cpu_w": round(cpu_wall, 1),
            "base_w": round(base_w, 1), "total_w": round(total, 1),
            "gpu_dc_w": None if gpu_dc is None else round(gpu_dc, 1),
            "cpu_dc_w": round(cpu_dc, 1), "cpu_source": cpu_src, "cpu_util": util,
            "gpu_names": list(self.gpu.names.values()),
            "apps": sorted(([k, round(sum(v), 1)] for k, v in apps_w.items()),
                           key=lambda x: -x[1])[:15],
        }
        self.live.append((round(now), round(gpu_wall, 1), round(cpu_wall, 1),
                          round(base_w, 1)))

        # energy accounting; skip gaps (sleep/hibernate) and the first sample
        if self._last is not None:
            dts = now - self._last
            if 0 < dts <= max(30.0, 4 * float(s["sample_interval_s"])):
                h = dts / 3600.0
                t = dt.datetime.fromtimestamp(now)
                hour, day = t.strftime("%Y-%m-%d %H"), t.strftime("%Y-%m-%d")
                acc = self._hourly.setdefault(hour, [0.0, 0.0, 0.0, 0.0])
                acc[0] += gpu_wall * h
                acc[1] += cpu_wall * h
                acc[2] += base_w * h
                acc[3] += dts
                for lab, (c, g, b) in apps_w.items():
                    a = self._apps.setdefault((day, lab), [0.0, 0.0, 0.0])
                    a[0] += c * h
                    a[1] += g * h
                    a[2] += b * h
        self._last = now
        if now - self._last_flush >= 60:
            self.flush()

    def flush(self):
        hourly, apps = self._hourly, self._apps
        self._hourly, self._apps = {}, {}
        self._last_flush = time.time()
        if hourly or apps:
            try:
                db.flush_energy(hourly, apps)
            except Exception as e:  # noqa: BLE001  (e.g. database briefly locked)
                log.exception("flush failed, keeping the data for the next try: %s", e)
                for k, v in hourly.items():
                    acc = self._hourly.setdefault(k, [0.0, 0.0, 0.0, 0.0])
                    for i, x in enumerate(v):
                        acc[i] += x
                for k, v in apps.items():
                    acc = self._apps.setdefault(k, [0.0, 0.0, 0.0])
                    for i, x in enumerate(v):
                        acc[i] += x

    def pending(self) -> tuple[dict, dict]:
        """Not-yet-flushed energy, so the UI is always up to date."""
        return dict(self._hourly), dict(self._apps)

    def _loop(self):
        while not self._stop.is_set():
            t0 = time.time()
            try:
                self.sample()
            except Exception as e:  # noqa: BLE001
                log.exception("sample failed: %s", e)
            interval = max(1.0, float(config.load()["sample_interval_s"]))
            self._stop.wait(max(0.2, interval - (time.time() - t0)))
