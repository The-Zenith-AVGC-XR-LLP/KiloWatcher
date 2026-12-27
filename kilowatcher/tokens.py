"""Beta: estimated API-equivalent cost of local Claude Code usage.

Privacy: kept per message are the token counts, the model, the ids (for de-duplication),
the time, the project folder name, the chat's id and a short one-way hash of the account;
per chat its title; per tool call its kind and size; per limit message its times. Message
text is never stored, logged or sent anywhere. Nothing leaves this computer unless the
user turns on "Share token totals with my other PCs" (see accounts.share_payload).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
from pathlib import Path

from . import accounts, config, db

log = logging.getLogger("kilowatcher.tokens")
_scan_lock = threading.Lock()
last_scan: dict = {"ts": 0, "files": 0, "new_msgs": 0, "error": None}

# Re-reading the cache costs this times the input price; other models use the setting (0.1).
# Source: platform.claude.com/docs/en/about-claude/pricing (December 2026).
CACHE_READ = {"claude-opus-5-6": 0.05, "claude-opus-5-5": 0.05, "claude-sonnet-5-6": 0.05,
              "claude-sonnet-5-5": 0.05, "claude-fable-5-2": 0.025, "claude-fable-5-1": 0.025}

MSG_SQL = (
    "INSERT INTO token_msgs(msg_key,day,project,model,input,output,cache_write,cache_write_1h,"
    "cache_read,ts,chat,helper) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(msg_key) DO UPDATE SET "
    # the same message is written several times while it streams: keep the final counts.
    # A copied chat repeats old messages: they stay with the chat they were first seen in.
    "input=MAX(input,excluded.input), output=MAX(output,excluded.output), "
    "cache_write=MAX(cache_write,excluded.cache_write), "
    "cache_write_1h=MAX(cache_write_1h,excluded.cache_write_1h), "
    "cache_read=MAX(cache_read,excluded.cache_read), day=excluded.day, "
    "helper=CASE WHEN chat IS NULL THEN excluded.helper ELSE helper END, "
    "ts=COALESCE(ts,excluded.ts), chat=COALESCE(chat,excluded.chat)")

# Only lines holding one of these are parsed; all others are skipped unread.
WANTED = (b'"usage"', b'"bridge-session"', b'"custom-title"', b'"isApiErrorMessage"',
          b'"tool_result"')


def _local_day(ts: str) -> str:
    try:
        t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return t.astimezone().strftime("%Y-%m-%d")
    except Exception:
        return dt.date.today().isoformat()


def usage_row(d: dict, project: str) -> tuple | None:
    """The token counts of an assistant line with usage, else None."""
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


def roots() -> list[Path]:
    """The Claude projects folder(s); several can be given, separated by semicolons."""
    out = []
    for p in str(config.load()["claude_projects_dir"]).split(";"):
        if p.strip():
            r = Path(os.path.expandvars(p.strip())).expanduser()
            if r not in out:
                out.append(r)
    return out


def _created(f: Path) -> float:
    try:
        st = f.stat()
        return getattr(st, "st_birthtime", st.st_ctime)
    except OSError:
        return 0.0


def _scan_file(f: Path, root: Path, off: int, size: int) -> tuple[int, int]:
    """Read f from off to size; returns (new offset, messages found)."""
    parts = f.relative_to(root).parts
    project = parts[0]
    helper = len(parts) > 2  # <project>/<chat>/subagents/agent-*.jsonl
    chat = parts[1] if helper else f.stem
    out = accounts.Collector(chat, project)
    start, rows = off, []
    with open(f, "rb") as fh:
        fh.seek(off)
        while off < size:  # 32 MB at a time, so a huge transcript never sits in memory whole
            data = fh.read(min(size - off, 32 << 20))
            end = data.rfind(b"\n")
            if end < 0:
                break  # partial line still being written (or one giant line)
            for raw in data[: end + 1].split(b"\n"):
                if not any(w in raw for w in WANTED):
                    continue
                try:
                    d = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if not isinstance(d, dict):
                    continue
                row = usage_row(d, project)
                ts = out.line(d)
                if row:
                    rows.append((*row, ts, chat, int(helper)))
            off += end + 1
            fh.seek(off)
    if off != start:
        db.executemany(MSG_SQL, rows)
        out.save()
        db.execute("INSERT INTO token_files(path,size,offset) VALUES(?,?,?) ON CONFLICT(path) "
                   "DO UPDATE SET size=excluded.size, offset=excluded.offset", (str(f), size, off))
    return off, len(rows)


def scan() -> dict:
    """Incrementally read new bytes of every transcript file."""
    if not _scan_lock.acquire(blocking=False):
        return last_scan
    try:
        known = {r[0]: r[1] for r in db.execute("SELECT path, offset FROM token_files")}
        found, missing = {}, []
        for root in roots():
            if not root.is_dir():
                missing.append(str(root))
                continue
            for f in root.rglob("*.jsonl"):
                found.setdefault(f, root)
        new = 0
        # oldest first, so messages repeated in a copied chat are credited to the original
        for f in sorted(found, key=_created):
            try:
                size = f.stat().st_size
                off = known.get(str(f), 0)
                if size < off:  # file was rewritten
                    off = 0
                if size != off:
                    new += _scan_file(f, found[f], off, size)[1]
            except OSError as e:
                log.warning("could not read a chat record: %s", e)
        accounts.refresh()
        last_scan.update(ts=dt.datetime.now().timestamp(), files=len(found), new_msgs=new,
                         error=f"Folder not found: {', '.join(missing)}" if missing else None)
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
    read = price_for(row["model"], {k: (v, 0) for k, v in CACHE_READ.items()})
    read_mult = read[0] if read[2] else s["cache_read_mult"]
    return (row["input"] * inp + row["output"] * out
            + row["cache_write"] * inp * s["cache_write_mult"]
            + row["cache_write_1h"] * inp * s["cache_write_1h_mult"]
            + row["cache_read"] * inp * read_mult) / 1e6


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
