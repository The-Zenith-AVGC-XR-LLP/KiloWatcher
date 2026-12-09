"""Anonymous install count (only with the user's yes).

Once a day Kilowatcher sends {"id", "version", "channel"} to Zenith's counter, so we can
see how many PCs use Kilowatcher and which versions they run. Nothing else is sent:
no PC name, no measurements, no settings, no hardware or Windows ID.

- "id" is a random number made on this PC the first time (uuid4). It is not derived
  from anything about the PC or the person, and it is not the machine_id used by
  Google sync, so the two can't be linked. Turning the count off deletes it; turning
  it on again makes a new one.
- Settings key "usage_count": None = not asked yet (nothing is sent), True = yes,
  False = no.
- The counter's address comes from the bundled release.json ("stats_url"). Builds
  without one, forks and tests send nothing.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import threading
import urllib.request
import uuid

from . import __version__, config

log = logging.getLogger("kilowatcher.usage")
CHECK_EVERY_S = 3600
FIRST_PING_S = 300  # a little after start-up, not during it


def stats_url() -> str | None:
    from .updater import release_info
    url = (release_info().get("stats_url") or "").rstrip("/")
    return url if re.fullmatch(r"https://[\w.-]+(/[\w./-]*)?", url) else None


def channel() -> str:
    if config.is_store():
        return "store"
    from . import updater
    return "exe" if updater.exe_path() else "source"


def install_id() -> str:
    """This install's random id (made on first use)."""
    s = config.load()
    iid = s.get("install_id") or ""
    if not re.fullmatch(r"[0-9a-f]{32}", iid):
        iid = uuid.uuid4().hex
        config.save({"install_id": iid})
    return iid


def set_choice(on: bool) -> dict:
    """The user's answer. Saying no also forgets the random id."""
    new = {"usage_count": bool(on)}
    if not on:
        new.update(install_id="", usage_last_day="")
    return config.save(new)


def payload() -> dict:
    return {"id": install_id(), "version": __version__, "channel": channel()}


def due(today: str | None = None) -> bool:
    s = config.load()
    today = today or dt.date.today().isoformat()
    return s.get("usage_count") is True and s.get("usage_last_day") != today \
        and stats_url() is not None


def ping(today: str | None = None, timeout: float = 15) -> bool:
    """Send today's count if the user said yes and it wasn't sent today."""
    if not due(today):
        return False
    today = today or dt.date.today().isoformat()
    body = json.dumps(payload()).encode()
    req = urllib.request.Request(
        stats_url() + "/ping", data=body, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "Kilowatcher"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (https only)
            ok = 200 <= r.status < 300
    except Exception as e:  # noqa: BLE001  (offline: try again next hour)
        log.info("install count not sent: %s", e)
        return False
    if ok:
        config.save({"usage_last_day": today})
    return ok


class UsagePinger:
    def __init__(self):
        self._stop = threading.Event()
        threading.Thread(target=self._loop, name="usage-count", daemon=True).start()

    def _loop(self):
        if self._stop.wait(FIRST_PING_S):
            return
        while True:
            try:
                ping()
            except Exception:  # noqa: BLE001
                log.exception("install count failed")
            if self._stop.wait(CHECK_EVERY_S):
                return

    def poke(self):
        threading.Thread(target=ping, daemon=True).start()

    def stop(self):
        self._stop.set()
