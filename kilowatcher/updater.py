"""Signed auto-update from GitHub Releases.

Each release carries these files:
  Kilowatcher.exe         the new build, for people downloading it by hand
  Kilowatcher-update.exe  the same bytes, fetched only by this updater, so GitHub's
                          download count for Kilowatcher.exe counts people, not updates
  latest.json             {"app","version","sha256","size","asset","notes","published"}
  latest.json.sig         Ed25519 signature of latest.json's exact bytes (base64)

The app trusts only manifests signed with the private key that matches the public key
bundled in kilowatcher/update_pubkey.txt, and installs only an exe whose SHA-256 and size
match the signed manifest. A compromised GitHub account or download mirror is therefore
not enough to push code to users.

Install: Windows lets a running exe be *renamed*, so the update renames the current exe
to Kilowatcher.old.exe, moves the new one into place, starts it with --wait-for-pid and
quits. The new process removes the .old file once the old process is gone.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import __version__, config

log = logging.getLogger("kilowatcher.updater")
CHECK_EVERY_S = 3600       # look for a new release every hour
RECHECK_ON_OPEN_S = 15 * 60  # and when the window opens, if the last look is older
FIRST_CHECK_S = 120
CHECK_TIMEOUT_S = 5  # per server address: GitHub has several and one may not answer
DEFAULT_ASSET = "Kilowatcher.exe"  # manifests from before 1.0.20 name no asset


def parse_version(v: str) -> tuple[int, ...]:
    v = v.strip().lstrip("vV").split("-")[0]
    return tuple(int(p) for p in v.split(".") if p.isdigit())


def release_info() -> dict:
    """Bundled release.json: {"github_repo": "owner/name"} (optional "base_url" for tests)."""
    f = config.resource_dir() / "release.json"
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except Exception:  # noqa: BLE001
        return {}


def public_key() -> bytes | None:
    f = config.resource_dir() / "update_pubkey.txt"
    if not f.exists():
        return None
    try:
        return base64.b64decode(f.read_text(encoding="ascii").strip())
    except Exception:  # noqa: BLE001
        return None


def base_url() -> str | None:
    info = release_info()
    if os.environ.get("KILOWATCHER_UPDATE_BASE"):  # local testing only
        return os.environ["KILOWATCHER_UPDATE_BASE"].rstrip("/")
    if info.get("base_url"):
        return info["base_url"].rstrip("/")
    repo = info.get("github_repo")
    return f"https://github.com/{repo}/releases" if repo else None


def verify_manifest(raw: bytes, sig_b64: bytes, pub: bytes) -> dict:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(base64.b64decode(sig_b64.strip()), raw)
    except (InvalidSignature, ValueError) as e:
        raise ValueError("update signature is not valid") from e
    m = json.loads(raw)
    if m.get("app") != "kilowatcher" or not m.get("version") or len(m.get("sha256", "")) != 64:
        raise ValueError("update manifest is malformed")
    if not re.fullmatch(r"Kilowatcher[\w.-]*\.exe", m.get("asset") or DEFAULT_ASSET):
        raise ValueError("update manifest names an unexpected file")
    return m


def _get(url: str, limit: int, timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"Kilowatcher/{__version__}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (https GitHub)
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("download larger than expected")
    return data


def exe_path() -> Path | None:
    return Path(sys.executable).resolve() if getattr(sys, "frozen", False) else None


def cleanup_old(wait_pid: int | None = None) -> None:
    """Called at start-up: wait for the previous version to exit, then delete it."""
    if wait_pid:
        try:
            import psutil
            psutil.Process(wait_pid).wait(timeout=30)
        except Exception:  # noqa: BLE001
            pass
    exe = exe_path()
    if exe:
        old = exe.with_name(exe.stem + ".old.exe")
        for _ in range(10):
            try:
                old.unlink(missing_ok=True)
                break
            except OSError:
                time.sleep(1)


def swap_in(new_file: Path, target: Path) -> Path:
    """Put new_file at target; the current target becomes <name>.old.exe. Returns old path."""
    old = target.with_name(target.stem + ".old.exe")
    old.unlink(missing_ok=True)
    os.replace(target, old)          # allowed for a running exe
    try:
        os.replace(new_file, target)
    except OSError:
        os.replace(old, target)      # roll back
        raise
    return old


class Updater:
    def __init__(self, on_restart=None, window_visible=None):
        self.on_restart = on_restart          # callable: quit this process (after spawn)
        self.window_visible = window_visible or (lambda: False)
        self.state = "idle"   # idle|checking|uptodate|downloading|ready|installing|error|off
        self.error: str | None = None
        self.latest: dict | None = None
        self.ready_file: Path | None = None
        self.last_check: float | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        threading.Thread(target=self._loop, name="updater", daemon=True).start()

    # ----------------------------------------------------------------- status
    def configured(self) -> str | None:
        """None if updates can work, else the reason they can't."""
        if config.is_store():
            return "Updates come from Microsoft Store."
        if not exe_path():
            return "Running from source: update with git instead."
        if not base_url():
            return "Updates are not set up in this build."
        if not public_key():
            return "This build has no update signing key."
        return None

    def status(self) -> dict:
        return {
            "current": __version__, "state": self.state, "error": self.error,
            "latest": (self.latest or {}).get("version"),
            "notes": (self.latest or {}).get("notes"),
            "last_check": self.last_check, "unavailable": self.configured(),
            "auto": bool(config.load().get("auto_update", True)),
            "page": base_url() + "/latest" if base_url() and "github.com" in base_url() else None,
        }

    # ----------------------------------------------------------------- check + download
    def check(self) -> None:
        if not self._lock.acquire(blocking=False):
            return  # already checking: more clicks must not queue up more checks
        try:
            reason = self.configured()
            if reason:
                self.state, self.error = "off", None
                return
            self.state, self.error = "checking", None
            try:
                base = base_url()
                raw = _get(f"{base}/latest/download/latest.json", 64_000, CHECK_TIMEOUT_S)
                sig = _get(f"{base}/latest/download/latest.json.sig", 4_000, CHECK_TIMEOUT_S)
                m = verify_manifest(raw, sig, public_key())
                self.last_check = time.time()
                self.latest = m
                if parse_version(m["version"]) <= parse_version(__version__):
                    self.state = "uptodate"
                    return
                self.ready_file = self._download(base, m)
                self.state = "ready"
                log.info("update %s downloaded and verified", m["version"])
            except Exception as e:  # noqa: BLE001
                self.state = "error"
                msg = str(getattr(e, "reason", "") or e)
                if getattr(e, "code", None) == 404:
                    msg = "No release published yet."
                self.error = msg
                log.warning("update check failed: %s", e)
                return
        finally:
            self._lock.release()
        if self.state == "ready" and config.load().get("auto_update", True) \
                and not self.window_visible():
            self.install()

    def _download(self, base: str, m: dict) -> Path:
        folder = config.DATA_DIR / "updates"
        folder.mkdir(parents=True, exist_ok=True)
        final = folder / f"Kilowatcher-{m['version']}.exe"
        if final.exists() and hashlib.sha256(final.read_bytes()).hexdigest() == m["sha256"]:
            return final
        self.state = "downloading"
        tag = m.get("tag") or f"v{m['version']}"
        asset = m.get("asset") or DEFAULT_ASSET
        data = _get(f"{base}/download/{tag}/{asset}", int(m.get("size") or 200_000_000),
                    timeout=300)
        if m.get("size") and len(data) != int(m["size"]):
            raise ValueError("downloaded update has the wrong size")
        if hashlib.sha256(data).hexdigest() != m["sha256"]:
            raise ValueError("downloaded update failed its checksum")
        part = final.with_suffix(".part")
        part.write_bytes(data)
        os.replace(part, final)
        for f in folder.glob("Kilowatcher-*.exe"):  # keep only the newest
            if f != final:
                f.unlink(missing_ok=True)
        return final

    # ----------------------------------------------------------------- install
    def install(self) -> bool:
        exe = exe_path()
        if not (exe and self.ready_file and self.ready_file.exists()):
            return False
        # re-verify right before swapping (file could have been changed on disk)
        if hashlib.sha256(self.ready_file.read_bytes()).hexdigest() != self.latest["sha256"]:
            self.state, self.error = "error", "downloaded update was modified"
            return False
        self.state = "installing"
        try:
            swap_in(self.ready_file, exe)
        except OSError as e:
            self.state = "error"
            self.error = (f"Can't replace {exe.name} ({e.strerror}). Move Kilowatcher to a "
                          f"folder you can write to, or download the update manually.")
            return False
        log.info("installed %s, restarting", self.latest["version"])
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        args = [str(exe), "--wait-for-pid", str(os.getpid())]
        if not self.window_visible():
            args.append("--hidden")
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")  # fresh onefile unpack
        subprocess.Popen(args, creationflags=flags, close_fds=True, cwd=str(exe.parent), env=env)
        if self.on_restart:
            self.on_restart()
        return True

    # ----------------------------------------------------------------- loop
    def poke(self):
        self._wake.set()

    def _loop(self):
        self._wake.wait(FIRST_CHECK_S)
        self._wake.clear()
        while not self._stop.is_set():
            self.check()
            self._wake.wait(CHECK_EVERY_S)
            self._wake.clear()

    def check_soon(self) -> None:
        """Window opened: look for an update if the last look is a while ago."""
        if self.last_check is None or time.time() - self.last_check > RECHECK_ON_OPEN_S:
            self._wake.set()

    def stop(self):
        self._stop.set()
        self._wake.set()
