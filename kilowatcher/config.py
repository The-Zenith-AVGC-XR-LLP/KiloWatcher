"""Paths and user settings for Kilowatcher."""
from __future__ import annotations

import copy
import json
import os
import sys
import threading
from pathlib import Path

APP_NAME = "Kilowatcher"
HOST = "127.0.0.1"
PORT = int(os.environ.get("KILOWATCHER_PORT", "8787"))  # local UI (127.0.0.1 only)


def app_dir() -> Path:
    """Folder holding the exe (frozen) or the project root (from source)."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve().parent
        # dist\Kilowatcher.exe -> keep data in the project folder next to dist
        return exe.parent if exe.name.lower() == "dist" else exe
    return Path(__file__).resolve().parent.parent


def resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")) / "kilowatcher"
    return Path(__file__).resolve().parent


def _default_data_dir() -> Path:
    """Developer/portable builds keep data next to them; installed copies use the
    per-user folder %LOCALAPPDATA%\\Kilowatcher\\data (kept across updates/reinstalls)."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        portable = (os.environ.get("KILOWATCHER_PORTABLE") == "1"
                    or exe.parent.name.lower() == "dist" or (exe.parent / "portable.txt").exists())
        if not portable:
            local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
            return Path(local) / APP_NAME / "data"
    return app_dir() / "data"


DATA_DIR = Path(os.environ.get("KILOWATCHER_DATA") or _default_data_dir())
DB_PATH = DATA_DIR / "kilowatcher.db"
SETTINGS_PATH = DATA_DIR / "settings.json"
LOG_PATH = DATA_DIR / "kilowatcher.log"

DEFAULTS: dict = {
    "sample_interval_s": 5,
    "baseline_w": 75.0,          # motherboard, RAM, disks, fans, monitor (wall watts)
    "psu_efficiency_pct": 90.0,  # GPU+CPU DC watts / efficiency = wall watts
    "cpu_tdp_w": 125.0,          # used only if RAPL counters are unavailable
    "cpu_idle_w": 15.0,
    "power_auto": None,           # estimate the four values above from the hardware (detect.py)
    "power_detected": {},         # last estimate, with its breakdown, for the Settings page
    "country": "",                # ISO code from the setup picker (world.py)
    "region": "",
    "provider": "",
    "tariff_preset": "IN-MH-MSEDCL",
    "tariff": None,              # filled from preset on first run
    "tariff_confirmed": False,   # user said "yes, that's mine" or picked one
    "household_other_kwh": 0.0,  # rest of the home's monthly kWh (decides the slab you are in)
    "include_fixed_in_pc_cost": False,
    "co2_g_per_kwh": 0.0,         # 0 = typical grid figure for the country (world.py)
    # --- LAN multi-PC monitoring ---
    "pc_name": os.environ.get("COMPUTERNAME", "This PC"),
    "lan_share_enabled": False,   # serve a read-only summary to other Kilowatchers on the LAN
    "lan_port": 8788,             # TCP for the summary, UDP for discovery
    "lan_bind_host": "0.0.0.0",
    "lan_token": "",              # pairing token, generated when sharing is first enabled
    "remotes": [],                # [{name, host, port, token}]
    # --- Google account sync (PCs in different places) ---
    "machine_id": "",             # hash of Windows' install id (same after reinstalling)
    "retired_machine_ids": [],    # earlier ids of this PC; their Drive files get removed
    "cloud_sync_enabled": True,   # only does anything after "Sign in with Google"
    "google_client_id": "",       # forks only; the official build bundles oauth_client.json
    "google_client_secret": "",
    "auto_update": True,          # install signed updates automatically
    # --- anonymous install count (usage.py); nothing is sent until the user says yes ---
    "usage_count": None,          # None = not asked yet, True = count this PC, False = don't
    "install_id": "",             # random, made only after a yes; cleared on a no
    "usage_last_day": "",         # local date of the last count sent
    "onboarded": False,           # finished (or skipped) the welcome screen
    "theme": "system",            # system | light | dark
    # --- AI token calculator (beta) ---
    "claude_projects_dir": str(Path.home() / ".claude" / "projects"),
    "usd_to_local": 88.0,
    "ai_subscription_usd_month": 0.0,
    "ai_sync": False,             # share tokens per account with the user's other PCs
    "ai_chat_warn_tokens": 200_000,  # a chat re-reading more than this per step is "big"
    "cache_read_mult": 0.1,       # newer models have their own figure (tokens.CACHE_READ)
    "cache_write_mult": 1.25,
    "cache_write_1h_mult": 2.0,
    "model_prices": {  # USD per 1M tokens: [input, output]
        "claude-fable-5-2": [8.0, 40.0],
        "claude-opus-5-6": [4.0, 20.0],
        "claude-opus-5-5": [4.0, 20.0],
        "claude-opus-5": [5.0, 25.0],
        "claude-opus-4-8": [5.0, 25.0],
        "claude-opus-4-7": [5.0, 25.0],
        "claude-opus-4-6": [5.0, 25.0],
        "claude-sonnet-5-6": [2.0, 10.0],
        "claude-sonnet-5-5": [2.0, 10.0],
        "claude-sonnet-5": [2.0, 10.0],
        "claude-sonnet-4-6": [3.0, 15.0],
        "claude-haiku-5-5": [0.10, 0.50],
        "claude-haiku-4-5": [1.0, 5.0],
    },
}

REGION_PRESET = {"IN": "IN-MH-MSEDCL", "US": "US", "GB": "GB", "DE": "DE", "FR": "FR",
                 "CA": "CA-ON", "AU": "AU", "JP": "JP", "AE": "AE", "SG": "SG", "CN": "CN",
                 "BR": "BR"}


_store: bool | None = None


def is_store() -> bool:
    """True when running as the Microsoft Store (MSIX) package. The Store then installs,
    updates and starts the app, so its own installer, updater and Startup shortcut stay off."""
    global _store
    if _store is None:
        try:
            import ctypes
            n = ctypes.c_uint32(0)
            # 15700 = APPMODEL_ERROR_NO_PACKAGE; 122 = buffer too small, i.e. packaged
            _store = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(n), None) == 122
        except Exception:  # noqa: BLE001
            _store = False
    return _store


def windows_country() -> str:
    """ISO country code of the Windows region setting ('' if unknown)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(16)
        geo = ctypes.windll.kernel32.GetUserDefaultGeoName(buf, 16)  # Windows 10+
        code = buf.value.upper() if geo else ""
    except Exception:
        code = ""
    return {"UK": "GB"}.get(code, code)


def _preset_for_region() -> str:
    """First run: guess a tariff preset from the Windows region (user confirms in the UI)."""
    code = windows_country()
    return REGION_PRESET.get(code, "IN-MH-MSEDCL" if not code else "CUSTOM")


_lock = threading.Lock()
_settings: dict | None = None


def load() -> dict:
    global _settings
    with _lock:
        if _settings is None:
            s = copy.deepcopy(DEFAULTS)
            first_run = not SETTINGS_PATH.exists()
            if first_run:
                s["tariff_preset"] = _preset_for_region()
                from . import world
                cc = windows_country()
                if cc in world.COUNTRIES:
                    s["country"] = cc
                    if s["tariff_preset"] == "CUSTOM":  # no preset: typical rate for the country
                        s["tariff"], s["tariff_preset"] = world.build_tariff(cc)
            if SETTINGS_PATH.exists():
                try:
                    s.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
                except Exception:
                    pass
            for k, v in DEFAULTS["model_prices"].items():  # models newer than the saved list
                s["model_prices"].setdefault(k, list(v))
            if not s.get("tariff"):
                from . import tariffs
                s["tariff"] = copy.deepcopy(tariffs.PRESETS[s["tariff_preset"]])
            _settings = s
        return copy.deepcopy(_settings)


_save_lock = threading.Lock()


def save(new: dict) -> dict:
    """Read-modify-write under one lock, so two threads saving different keys at the same
    moment (cloud sync, hardware detection, the UI) can't undo each other's change."""
    global _settings
    with _save_lock:
        cur = load()
        for k, v in new.items():
            if k in DEFAULTS:
                cur[k] = v
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_PATH)
        with _lock:
            _settings = cur
        return copy.deepcopy(cur)
