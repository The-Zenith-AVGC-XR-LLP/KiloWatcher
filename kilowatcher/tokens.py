"""Beta: estimated API-equivalent cost of local Claude Code usage.

Privacy: only `message.usage` token counts, `message.model`, the message/request ids
(for de-duplication), the timestamp and the project folder name are kept. Message
text is never stored, logged or sent anywhere. Nothing leaves this computer.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
from pathlib import Path

from . import config, db

log = logging.getLogger("kilowatcher.tokens")
_scan_lock = threading.Lock()
last_scan: dict = {"ts": 0, "files": 0, "new_msgs": 0, "error": None}


def _local_day(ts: str) -> str:
    try:
        t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return t.astimezone().strftime("%Y-%m-%d")
    except Exception:
        return dt.date.today().isoformat()


def parse_line(line: str, project: str) -> tuple | None:
    """Return a token_msgs row for an assistant line with usage, else None."""
    if '"usage"' not in line:  # cheap pre-filter: most lines are skipped unparsed
        return None
    try:
        d = json.loads(line)
    except ValueError:
        return None
    m = d.get("message")
    if not isinstance(m, dict):
        return None
    u = m.get("usage")
    model = m.get("model")
    if not isinstance(u, dict) or not model or model == "<synthetic>":
        return None
    key = f'{m.get("id") or ""}|{d.get("requestId") or d.get("uuid") or ""}'
    cc = u.get("cache_creation") or {}
    cw_total = int(u.get("cache_creation_input_tokens") or 0)
    cw_1h = int(cc.get("ephemeral_1h_input_tokens") or 0) if isinstance(cc, dict) else 0
    return (
        key, _local_day(d.get("timestamp") or ""), project, str(model),
        int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0),
        max(0, cw_total - cw_1h), cw_1h, int(u.get("cache_read_input_tokens") or 0),
    )


def scan() -> dict:
    """Incrementally read new bytes of every transcript file."""
    if not _scan_lock.acquire(blocking=False):
        return last_scan
    try:
        root = Path(os.path.expandvars(config.load()["claude_projects_dir"])).expanduser()
        known = {r[0]: (r[1], r[2]) for r in db.execute(
            "SELECT path, size, offset FROM token_files")}
        new_rows, files, offsets = [], 0, []
        if root.is_dir():
            for f in root.rglob("*.jsonl"):
                files += 1
                try:
                    size = f.stat().st_size
                except OSError:
                    continue
                sp = str(f)
                _, off = known.get(sp, (0, 0))
                if size < off:  # file was rewritten
                    off = 0
                if size == off:
                    continue
                project = f.relative_to(root).parts[0]
                start = off
                with open(f, "rb") as fh:
                    fh.seek(off)
                    while off < size:  # 32 MB at a time, so a huge transcript never sits in memory whole
                        data = fh.read(min(size - off, 32 << 20))
                        end = data.rfind(b"\n")
                        if end < 0:
                            break  # partial line still being written (or one giant line)
                        for raw in data[: end + 1].splitlines():
                            row = parse_line(raw.decode("utf-8", "replace"), project)
                            if row:
                                new_rows.append(row)
                        off += end + 1
                        fh.seek(off)
                if off != start:
                    offsets.append((sp, size, off))
        db.executemany(
            "INSERT OR REPLACE INTO token_msgs VALUES(?,?,?,?,?,?,?,?,?)", new_rows)
        db.executemany(
            "INSERT INTO token_files(path,size,offset) VALUES(?,?,?) ON CONFLICT(path) "
            "DO UPDATE SET size=excluded.size, offset=excluded.offset", offsets)
        last_scan.update(ts=dt.datetime.now().timestamp(), files=files,
                         new_msgs=len(new_rows), error=None if root.is_dir()
                         else f"Folder not found: {root}")
    except Exception as e:  # noqa: BLE001
        log.exception("token scan failed")
        last_scan.update(error=str(e))
    finally:
        _scan_lock.release()
    return last_scan


def price_for(model: str, prices: dict) -> tuple[float, float, str | None]:
    """Longest matching price key that the model id starts with."""
    best = None
    for k in prices:
        if model == k or model.startswith(k + "-") or model.startswith(k + "["):
            if best is None or len(k) > len(best):
                best = k
    if best is None:
        return 0.0, 0.0, None
    inp, out = prices[best]
    return float(inp), float(out), best


def cost_usd(row: dict, s: dict) -> float:
    inp, out, _ = price_for(row["model"], s["model_prices"])
    return (row["input"] * inp + row["output"] * out
            + row["cache_write"] * inp * s["cache_write_mult"]
            + row["cache_write_1h"] * inp * s["cache_write_1h_mult"]
            + row["cache_read"] * inp * s["cache_read_mult"]) / 1e6


def summary(month: str | None = None) -> dict:
    s = config.load()
    month = month or dt.date.today().strftime("%Y-%m")
    cols = ("SUM(input) input, SUM(output) output, SUM(cache_write) cache_write, "
            "SUM(cache_write_1h) cache_write_1h, SUM(cache_read) cache_read, COUNT(*) msgs")

    def rows(sql, args=()):
        out = []
        for r in db.query(sql, args):
            d = dict(r)
            d["cost_usd"] = round(cost_usd(d, s), 4)
            out.append(d)
        return out

    by_day_model = rows(f"SELECT day, model, {cols} FROM token_msgs GROUP BY day, model "
                        "ORDER BY day")
    days: dict[str, float] = {}
    for r in by_day_model:
        days[r["day"]] = days.get(r["day"], 0.0) + r["cost_usd"]
    by_model = rows(f"SELECT model, {cols} FROM token_msgs WHERE day LIKE ? GROUP BY model",
                    (month + "%",))
    for r in by_model:
        r["priced_as"] = price_for(r["model"], s["model_prices"])[2]
    by_project = rows(f"SELECT project, model, {cols} FROM token_msgs WHERE day LIKE ? "
                      "GROUP BY project, model", (month + "%",))
    proj: dict[str, dict] = {}
    for r in by_project:
        p = proj.setdefault(r["project"], {"project": r["project"], "cost_usd": 0.0,
                                           "msgs": 0, "tokens": 0})
        p["cost_usd"] += r["cost_usd"]
        p["msgs"] += r["msgs"]
        p["tokens"] += r["input"] + r["output"] + r["cache_write"] + r["cache_write_1h"] \
            + r["cache_read"]
    manual = [dict(r) for r in db.query(
        "SELECT id, day, agent, note, cost_usd FROM manual_ai ORDER BY day DESC, id DESC")]
    manual_month = sum(m["cost_usd"] for m in manual if m["day"].startswith(month))
    today = dt.date.today().isoformat()
    claude_month = sum(r["cost_usd"] for r in by_model)
    return {
        "month": month,
        "claude_today_usd": round(days.get(today, 0.0), 4),
        "claude_month_usd": round(claude_month, 4),
        "manual_month_usd": round(manual_month, 4),
        "subscription_usd": float(s.get("ai_subscription_usd_month") or 0),
        "usd_to_local": float(s.get("usd_to_local") or 1),
        "daily": [{"day": d, "cost_usd": round(c, 4)} for d, c in sorted(days.items())][-90:],
        "by_model": sorted(by_model, key=lambda r: -r["cost_usd"]),
        "by_project": sorted(proj.values(), key=lambda r: -r["cost_usd"]),
        "manual": manual[:200],
        "scan": last_scan,
    }


class TokenWatcher:
    def __init__(self, every_s: int = 600):
        self.every_s = every_s
        self._stop = threading.Event()
        threading.Thread(target=self._loop, name="tokens", daemon=True).start()

    def _loop(self):
        self._stop.wait(20)  # let the app settle first
        while not self._stop.is_set():
            scan()
            self._stop.wait(self.every_s)

    def stop(self):
        self._stop.set()
