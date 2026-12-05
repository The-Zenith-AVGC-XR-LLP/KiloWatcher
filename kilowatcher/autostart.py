"""Per-user autostart via a shortcut in the Startup folder (no admin needed)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import config

SHORTCUT = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / \
    "Programs" / "Startup" / f"{config.APP_NAME}.lnk"


def _target(exe: Path | None = None) -> tuple[str, str, str]:
    if exe is not None:
        return str(exe), "--hidden", str(exe.parent)
    if getattr(sys, "frozen", False):
        exe = sys.executable
        return exe, "--hidden", str(Path(exe).parent)
    root = Path(__file__).resolve().parent.parent
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return str(pyw if pyw.exists() else sys.executable), "-m kilowatcher --hidden", str(root)


def is_installed() -> bool:
    return SHORTCUT.exists()


def points_to(exe: Path) -> bool:
    try:
        import win32com.client
        t = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(SHORTCUT)).TargetPath
        return os.path.normcase(os.path.abspath(t)) == os.path.normcase(str(exe))
    except Exception:  # noqa: BLE001
        return False


def install(exe: Path | None = None) -> Path:
    import win32com.client  # pywin32
    target, args, cwd = _target(exe)
    SHORTCUT.parent.mkdir(parents=True, exist_ok=True)
    sh = win32com.client.Dispatch("WScript.Shell")
    lnk = sh.CreateShortcut(str(SHORTCUT))
    lnk.TargetPath = target
    lnk.Arguments = args
    lnk.WorkingDirectory = cwd
    lnk.Description = "Kilowatcher – PC electricity cost tracker"
    frozen_or_exe = exe is not None or getattr(sys, "frozen", False)
    icon = config.resource_dir() / "static" / "logo.ico"
    lnk.IconLocation = target if frozen_or_exe else str(icon)
    lnk.WindowStyle = 7  # minimised
    lnk.Save()
    return SHORTCUT


def uninstall() -> bool:
    if SHORTCUT.exists():
        SHORTCUT.unlink()
        return True
    return False
