"""Per-user install, no admin rights and no separate setup program.

The first time the downloaded Kilowatcher.exe runs (from Downloads, a USB stick, ...), it
copies itself to %LOCALAPPDATA%\\Programs\\Kilowatcher, moves any data it finds next to
itself into %LOCALAPPDATA%\\Kilowatcher\\data, adds a Start-menu entry, start-at-login and an
entry under Windows Settings -> Apps, then restarts from the installed copy. That is how
Discord, VS Code (user setup) and similar apps install per user.

Not installed (portable): builds running from a `dist` folder (developer builds), copies
with a `portable.txt` next to them, and when KILOWATCHER_PORTABLE=1 is set.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, autostart, config

log = logging.getLogger("kilowatcher.installer")

UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Kilowatcher"
DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def _local() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")


def install_dir() -> Path:
    return _local() / "Programs" / config.APP_NAME


def installed_exe() -> Path:
    return install_dir() / f"{config.APP_NAME}.exe"


def start_menu_shortcut() -> Path:
    return (Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" /
            "Programs" / f"{config.APP_NAME}.lnk")


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def current_exe() -> Path | None:
    return Path(sys.executable).resolve() if getattr(sys, "frozen", False) else None


def is_portable(exe: Path | None = None) -> bool:
    exe = exe or current_exe()
    if exe is None:
        return True  # running from source
    return (os.environ.get("KILOWATCHER_PORTABLE") == "1" or exe.parent.name.lower() == "dist"
            or (exe.parent / "portable.txt").exists())


def running_installed() -> bool:
    exe = current_exe()
    return exe is not None and installed_exe().exists() and _same(exe, installed_exe())


def _shortcut(path: Path, target: Path, args: str = "", desc: str = "") -> None:
    import win32com.client  # pywin32
    path.parent.mkdir(parents=True, exist_ok=True)
    lnk = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
    lnk.TargetPath = str(target)
    lnk.Arguments = args
    lnk.WorkingDirectory = str(target.parent)
    lnk.Description = desc
    lnk.IconLocation = str(target)
    lnk.Save()


def _dir_size_kb(p: Path) -> int:
    try:
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) // 1024
    except OSError:
        return 0


def register(exe: Path) -> None:
    """Start-menu entry + Settings -> Apps entry pointing at `exe`. Safe to repeat."""
    import winreg
    _shortcut(start_menu_shortcut(), exe, "",
              "Kilowatcher – see what your PC costs to run")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
        for name, val in {
            "DisplayName": config.APP_NAME,
            "DisplayVersion": __version__,
            "Publisher": "Zenith Avgcxr LLP",
            "DisplayIcon": str(exe),
            "InstallLocation": str(exe.parent),
            "UninstallString": f'"{exe}" --uninstall',
            "QuietUninstallString": f'"{exe}" --uninstall --quiet',
            "URLInfoAbout": "https://github.com/The-Zenith-AVGC-XR-LLP/KiloWatcher",
        }.items():
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)
        for name in ("NoModify", "NoRepair"):
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "EstimatedSize", 0, winreg.REG_DWORD, _dir_size_kb(exe.parent))


def is_registered() -> bool:
    import winreg
    try:
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY).Close()
        return True
    except OSError:
        return False


def _migrate_data(old_exe: Path) -> None:
    """Data used to live next to the exe; carry it into the per-user data folder once."""
    old = old_exe.parent / "data"
    new = config.DATA_DIR
    if not (old / "kilowatcher.db").exists() or (new / "kilowatcher.db").exists():
        return
    if _same(old, new):
        return
    new.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(old, new, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("webview", "*.log*", "*.tmp"))
    log.info("moved data from %s to %s", old, new)


def _running_version() -> str | None:
    """Version of the Kilowatcher already running on this PC ('' if it doesn't say)."""
    import json
    import urllib.request
    try:
        raw = urllib.request.urlopen(f"http://{config.HOST}:{config.PORT}/api/update",
                                     timeout=2).read()
        return str(json.loads(raw).get("current") or "")
    except Exception:  # noqa: BLE001
        return None


def _quit_running(timeout: float = 15) -> bool:
    """Ask the running copy to exit; True once it has stopped answering."""
    import time
    import urllib.request
    try:
        req = urllib.request.Request(f"http://{config.HOST}:{config.PORT}/api/quit", data=b"{}",
                                     method="POST", headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:  # noqa: BLE001
        pass
    end = time.time() + timeout
    while time.time() < end:
        if _running_version() is None:
            time.sleep(1)  # let it release its files
            return True
        time.sleep(0.5)
    return False


def _copy_exe(src: Path, dst: Path) -> None:
    from .updater import swap_in
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".new.exe")
    shutil.copy2(src, tmp)
    # The user already chose to run the downloaded file; drop the copied "downloaded from
    # the internet" mark so the Start-menu copy doesn't show SmartScreen a second time.
    try:
        os.remove(str(tmp) + ":Zone.Identifier")
    except OSError:
        pass
    if dst.exists():
        swap_in(tmp, dst)  # old copy becomes .old.exe; removed at next start
    else:
        os.replace(tmp, dst)


def launch(exe: Path, *args: str) -> None:
    subprocess.Popen([str(exe), *args], cwd=str(exe.parent), close_fds=True,
                     creationflags=DETACHED)


def ensure_installed(hidden: bool) -> bool:
    """Run at start-up. Returns True if this process should exit (the installed copy runs)."""
    exe = current_exe()
    if exe is None or is_portable(exe) or config.is_store():
        return False
    if running_installed():
        try:  # keep the Settings -> Apps version and Start-menu entry current after updates
            register(exe)
            if autostart.is_installed() and not autostart.points_to(exe):
                autostart.install(exe)
        except Exception:  # noqa: BLE001
            log.exception("refreshing install entries failed")
        return False

    target = installed_exe()
    from .updater import parse_version
    running = _running_version()
    if running is not None:
        if not running or parse_version(running) >= parse_version(__version__):
            # Same or newer copy already running: just bring its window up.
            return False  # the single-instance check in app.main() shows the running window
        # An older copy is running (e.g. the user downloaded the new version): replace it.
        log.info("closing running %s to install %s", running, __version__)
        if not _quit_running():
            _stop_running_copies()  # versions before 1.0.1 have no /api/quit
            if _running_version() is not None:
                return False
    try:
        first_install = not is_registered()
        had_autostart = autostart.is_installed()
        _migrate_data(exe)
        installed_ver = _exe_version(target) if target.exists() else None
        if installed_ver is None or parse_version(installed_ver) <= parse_version(__version__):
            _copy_exe(exe, target)
        register(target)
        if first_install or had_autostart:
            autostart.install(target)
        log.info("installed %s to %s", __version__, target)
    except Exception:  # noqa: BLE001
        log.exception("install failed; running from %s instead", exe)
        return False
    launch(target, *(["--hidden"] if hidden else []))
    return True


def _exe_version(exe: Path) -> str | None:
    """File version from the exe's version resource (set by version_info.txt)."""
    try:
        import win32api
        info = win32api.GetFileVersionInfo(str(exe), "\\")
        ms, ls = info["FileVersionMS"], info["FileVersionLS"]
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}"
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------------- uninstall
def _ask(text: str, flags: int) -> int:
    import ctypes
    return ctypes.windll.user32.MessageBoxW(None, text, "Uninstall Kilowatcher", flags)


def _stop_running_copies() -> None:
    import urllib.request

    import psutil
    try:
        req = urllib.request.Request(f"http://{config.HOST}:{config.PORT}/api/quit", data=b"{}",
                                     method="POST", headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:  # noqa: BLE001
        pass
    me = {os.getpid()} | {p.pid for p in psutil.Process().parents()}
    procs = [p for p in psutil.process_iter(["name", "exe"])
             if p.pid not in me and (p.info["name"] or "").lower() == "kilowatcher.exe"]
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=8)


def uninstall(quiet: bool = False) -> int:
    import winreg
    MB_YESNO, MB_YESNOCANCEL, MB_ICONQ, MB_ICONINFO = 0x4, 0x3, 0x20, 0x40
    IDYES, IDCANCEL = 6, 2
    delete_data = False
    if not quiet:
        if _ask("Remove Kilowatcher from this PC?", MB_YESNO | MB_ICONQ) != IDYES:
            return 1
        r = _ask("Also delete your Kilowatcher history and settings?\n\n"
                 "Choose No to keep them in case you install it again.",
                 MB_YESNOCANCEL | MB_ICONQ)
        if r == IDCANCEL:
            return 1
        delete_data = r == IDYES
    _stop_running_copies()
    autostart.uninstall()
    start_menu_shortcut().unlink(missing_ok=True)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        pass
    if delete_data:
        shutil.rmtree(config.DATA_DIR.parent if config.DATA_DIR.name == "data"
                      and config.DATA_DIR.parent.name == config.APP_NAME else config.DATA_DIR,
                      ignore_errors=True)
    d = install_dir()
    if d.exists():
        # this exe may be the one running: remove the folder a moment after we exit
        subprocess.Popen(f'cmd /c ping 127.0.0.1 -n 4 >nul & rmdir /s /q "{d}"',
                         close_fds=True, creationflags=DETACHED | 0x08000000)
    if not quiet:
        _ask("Kilowatcher has been removed." +
             ("" if delete_data else f"\n\nYour data is kept in:\n{config.DATA_DIR}"),
             MB_ICONINFO)
    return 0
