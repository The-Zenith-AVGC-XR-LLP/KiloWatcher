"""Claude accounts, limits and advice, worked out from records already on this PC.

Where the facts come from (all read-only):
  * chat records (~/.claude/projects): which account a chat ran on, limit messages with
    their reset times, chat titles, size of tool results
  * the Claude desktop app's folder: which account a chat is listed under, and the
    5-hour / weekly percentages the app itself displayed (only for the account signed in
    at that moment, so the others show their last known value)

Privacy: an account is stored only as a short one-way hash of its random id. Mail
addresses, names and sign-in data are never read from those files into Kilowatcher.

Anything not displayed by Claude itself is an estimate and is marked as one ("est").
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import logging
import math
import os
import re
import threading
import time
from bisect import bisect_left, bisect_right
from pathlib import Path

from . import config, db

log = logging.getLogger("kilowatcher.accounts")

H5 = 5 * 3600
DAY = 86400
WEEK = 7 * DAY
BUCKET = 600
HISTORY_DAYS = 35
PICTURE_TOKENS = 1500  # a typical screenshot; the records don't hold the real figure
UNKNOWN = "unknown"


def account_id(uuid) -> str | None:
    if not uuid or not isinstance(uuid, str):
        return None
    return hashlib.sha256(b"kilowatcher-account-v1:" + uuid.lower().encode()).hexdigest()[:12]


def _ts(v) -> float | None:
    try:
        return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# ---------------------------------------------------------------- reading chat records
def tool_kind(name: str) -> str:
    n = name.lower()
    if n in ("bash", "powershell", "bashoutput", "monitor") or "terminal" in n:
        return "commands"
    if n in ("read", "edit", "write", "multiedit", "notebookedit", "glob", "grep"):
        return "files"
    if n in ("webfetch", "websearch") or "browser" in n or "chrome" in n:
        return "web"
    if n in ("agent", "task"):
        return "helpers"
    return "other"


_TEXT_RESET = re.compile(
    r"(5-hour|weekly) limit\b.*?resets (?:(\w{3}) (\d{1,2}), )?(\d{1,2})(?::(\d\d))?(am|pm)", re.I)


def limit_from_text(text: str, ts: float) -> tuple[str, float] | None:
    """('5h' | 'week', reset time) from "You've hit your 5-hour limit · resets 4:20pm"."""
    m = _TEXT_RESET.search(text)
    if not m:
        return None
    kind = "week" if m[1].lower() == "weekly" else "5h"
    base = dt.datetime.fromtimestamp(ts)
    at = base.replace(hour=int(m[4]) % 12 + (12 if m[6].lower() == "pm" else 0),
                      minute=int(m[5] or 0), second=0, microsecond=0)
    if m[2]:
        months = "jan feb mar apr may jun jul aug sep oct nov dec".split()
        if m[2].lower() not in months:
            return None
        try:
            at = at.replace(month=months.index(m[2].lower()) + 1, day=int(m[3]))
            if at < base - dt.timedelta(days=1):
                at = at.replace(year=at.year + 1)
        except ValueError:
            return None
    elif at <= base:
        at += dt.timedelta(days=1)
    return kind, at.timestamp()


def parse_limit(d: dict, ts: float) -> tuple[str, float] | None:
    q = d.get("quotaLimits")
    if isinstance(q, dict) and q.get("resetsAt"):
        kind = str(q.get("rateLimitType") or "")
        if kind.startswith("five_hour"):
            return "5h", float(q["resetsAt"])
        if kind == "seven_day":  # not the separate per-model weekly limits
            return "week", float(q["resetsAt"])
    c = (d.get("message") or {}).get("content")
    text = c if isinstance(c, str) else " ".join(
        str(b.get("text") or "") for b in c or [] if isinstance(b, dict))
    return limit_from_text(text, ts)


class Collector:
    """Gathers accounts, title, limits and tool sizes while one chat file is read."""

    def __init__(self, chat: str, project: str):
        self.chat, self.project = chat, project
        self.title: str | None = None
        self.events: list[tuple] = []
        self.limits: list[tuple] = []
        self.calls: list[tuple] = []
        self.results: list[tuple] = []
        self.orgs: set[tuple] = set()
        last = db.execute("SELECT ts, account FROM ai_events WHERE chat=? ORDER BY ts DESC "
                          "LIMIT 1", (chat,))
        self.account = last[0][1] if last else None
        r = db.execute("SELECT MAX(ts) FROM token_msgs WHERE chat=?", (chat,))
        self.last_ts = float(r[0][0] or 0)

    def line(self, d: dict) -> float | None:
        """Take what's needed from one parsed line; returns its time."""
        ts = _ts(d["timestamp"]) if d.get("timestamp") else None
        kind = d.get("type")
        if kind == "bridge-session":  # has no time of its own: counts for the lines after it
            acc = account_id(d.get("ownerAccountUuid"))
            if acc:
                org = account_id(d.get("ownerOrganizationUuid"))
                if org:
                    self.orgs.add((org, acc))
                if acc != self.account:
                    self.account = acc
                    self.events.append((self.chat, self.last_ts, acc))
            return ts
        if kind == "custom-title":
            self.title = str(d.get("customTitle") or "")[:200] or self.title
            return ts
        if ts:
            self.last_ts = max(self.last_ts, ts)
        if d.get("isApiErrorMessage"):
            lim = parse_limit(d, ts) if ts else None
            if lim:
                self.limits.append((str(d.get("uuid") or f"{self.chat}|{ts}"), ts, self.chat, *lim))
            return ts
        content = (d.get("message") or {}).get("content") if isinstance(
            d.get("message"), dict) else None
        for b in content if isinstance(content, list) else ():
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use" and b.get("id"):
                self.calls.append((str(b["id"]), ts, self.chat, tool_kind(str(b.get("name")))))
            elif b.get("type") == "tool_result" and b.get("tool_use_id"):
                c, chars, pics = b.get("content"), 0, 0
                if isinstance(c, str):
                    chars = len(c)
                for x in c if isinstance(c, list) else ():
                    if isinstance(x, dict):
                        chars += len(str(x.get("text") or ""))
                        pics += x.get("type") == "image"
                self.results.append((chars // 4, pics, str(b["tool_use_id"])))
        return ts

    def save(self) -> None:
        db.execute("INSERT INTO ai_chats(chat,title,project) VALUES(?,?,?) ON CONFLICT(chat) DO "
                   "UPDATE SET title=COALESCE(excluded.title,title)",
                   (self.chat, self.title, self.project))
        db.executemany("INSERT OR REPLACE INTO ai_events VALUES(?,?,?)", self.events)
        db.executemany("INSERT OR IGNORE INTO ai_limits(key,ts,chat,kind,resets) "
                       "VALUES(?,?,?,?,?)", self.limits)
        db.executemany("INSERT OR IGNORE INTO ai_tools(id,ts,chat,kind) VALUES(?,?,?,?)",
                       self.calls)
        db.executemany("UPDATE ai_tools SET tokens=?, pictures=? WHERE id=?", self.results)
        db.executemany("INSERT OR IGNORE INTO ai_orgs VALUES(?,?)", sorted(self.orgs))


# ---------------------------------------------------------------- the Claude desktop app
def app_dirs() -> list[Path]:
    out = []
    local, roaming = os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")
    if local:
        out += sorted((Path(local) / "Claude-Data").glob("*"))
    if roaming:
        out.append(Path(roaming) / "Claude")
    return [p for p in out if p.is_dir()]


def _read_app() -> None:
    chats, orgs, usage = [], set(), []
    for base in app_dirs():
        root = base / "claude-code-sessions"  # <account>/<organisation>/local_*.json
        for f in root.glob("*/*/local_*.json"):
            acc, org = account_id(f.parts[-3]), account_id(f.parts[-2])
            orgs.add((org, acc))
            try:
                chat = json.loads(f.read_text(encoding="utf-8")).get("cliSessionId")
            except (OSError, ValueError, AttributeError):
                continue
            if chat:
                chats.append((acc, str(chat)))
        try:
            samples = json.loads((base / "plan-usage-history.json").read_text(
                encoding="utf-8")).get("samples") or []
        except (OSError, ValueError, AttributeError):
            samples = []
        for x in samples:
            try:
                u = x["u"]
                if u.get("fh") is not None or u.get("sd") is not None:
                    usage.append((account_id(x["org"]), x["t"] / 1000, u.get("fh"), u.get("sd")))
            except (KeyError, TypeError, AttributeError):
                continue
    db.executemany("INSERT OR IGNORE INTO ai_orgs VALUES(?,?)", sorted(orgs))
    db.executemany("UPDATE ai_chats SET app_account=? WHERE chat=?", chats)
    by_org: dict[str, list] = {}
    for org, acc in db.execute("SELECT org, account FROM ai_orgs"):
        by_org.setdefault(org, []).append(acc)
    db.executemany("INSERT OR IGNORE INTO ai_usage VALUES(?,?,?,?)", [
        (by_org[o][0], t, h, w) for o, t, h, w in usage
        if len(by_org.get(o, [])) == 1])  # an organisation with several accounts is ambiguous


def signed_in() -> str | None:
    """The account Claude Code is signed in to now; only its random id is looked at."""
    try:
        d = json.loads((Path.home() / ".claude.json").read_text(encoding="utf-8"))
        return account_id((d.get("oauthAccount") or {}).get("accountUuid"))
    except (OSError, ValueError, AttributeError):
        return None


_refresh_lock = threading.Lock()


def refresh() -> None:
    """After a scan or a manual assignment: work out the account of every message.

    record = the chat record says so; user = you assigned it; app = the desktop app lists
    the chat under it; near = from the chat's first account record after the message."""
    with _refresh_lock:
        _read_app()
        events: dict[str, list] = {}
        for chat, ts, acc in db.execute("SELECT chat, ts, account FROM ai_events ORDER BY ts"):
            events.setdefault(chat, []).append((ts, acc))
        chats = {r[0]: (r[1], r[2]) for r in db.execute(
            "SELECT chat, assigned, app_account FROM ai_chats")}
        for table, key in (("token_msgs", "msg_key"), ("ai_limits", "key")):
            changed = []
            for k, ts, chat, old, old_src in db.execute(
                    f"SELECT {key}, ts, chat, account, acct_src FROM {table} WHERE chat IS NOT "
                    "NULL AND (acct_src IS NULL OR acct_src<>'record')"):
                ev = events.get(chat, [])
                i = bisect_left(ev, (ts or 0,)) - 1
                user, app = chats.get(chat, (None, None))
                if i >= 0:
                    new = (ev[i][1], "record")
                elif user:
                    new = (user, "user")
                elif app:
                    new = (app, "app")
                elif ev:
                    new = (ev[0][1], "near")
                else:
                    new = (None, None)
                if new != (old, old_src):
                    changed.append((*new, k))
            db.executemany(f"UPDATE {table} SET account=?, acct_src=? WHERE {key}=?", changed)
        db.execute(
            "INSERT OR IGNORE INTO ai_accounts(id) SELECT account FROM (SELECT account, MIN(ts) t "
            "FROM (SELECT account, ts FROM token_msgs UNION ALL SELECT account, ts FROM ai_usage "
            "UNION ALL SELECT account, ts FROM remote_tokens) WHERE account IS NOT NULL AND "
            f"account<>'{UNKNOWN}' GROUP BY account) ORDER BY t")
        _cache.clear()


def names() -> dict[str, dict]:
    out = {}
    for n, i, name in db.execute("SELECT rowid, id, name FROM ai_accounts ORDER BY rowid"):
        letter = chr(64 + n) if n <= 26 else str(n)
        out[i] = {"id": i, "letter": letter, "name": name or "", "label": name or f"Account {letter}"}
    return out


def rename(account: str, name: str) -> None:
    db.execute("UPDATE ai_accounts SET name=? WHERE id=?", (name.strip()[:40] or None, account))
    _cache.clear()


def assign(chat: str, account: str | None) -> None:
    if account and account not in names():
        raise ValueError("unknown account")
    db.execute("UPDATE ai_chats SET assigned=? WHERE chat=?", (account or None, chat))
    refresh()


# ---------------------------------------------------------------- one account's limits
class Limits:
    """5-hour windows and weekly resets of one account.

    uses:    [(ts, cost)] sorted; cost (USD at API prices) weighs models and re-reading
    samples: [(ts, h5 %, week %)] sorted, as displayed by Claude
    hits:    [(ts, kind, resets)] sorted, from limit messages
    """

    def __init__(self, uses, samples, hits, now):
        self.now = now
        self.uses = [u for u in uses if u[0] <= now]
        self.samples = [s for s in samples if s[0] <= now]
        self.hits = hits
        self._t = [u[0] for u in self.uses]
        self._sum = [0.0]
        for u in self.uses:
            self._sum.append(self._sum[-1] + u[1])
        self.reset_after, self.reset_before = self._last_week_reset()
        self.windows = self._windows()
        self.rate_week = self._rate(2)
        self.rate_5h = self._rate(1) or self._rate_from_hits()

    def cost(self, a: float, b: float) -> float:
        """Cost of what was used after a, up to and including b."""
        return self._sum[bisect_right(self._t, b)] - self._sum[bisect_right(self._t, a)]

    # --- week
    def week_resets(self) -> list[tuple[float, float]]:
        """Weekly resets that are certain, as (not before, not after). A limit message gives
        the exact time; otherwise the displayed percentage went down between two looks."""
        seen = [(t, w) for t, _, w in self.samples if w is not None]
        drops = [(t0, t1) for (t0, w0), (t1, w1) in zip(seen, seen[1:]) if w1 < w0]
        out = []
        for t, kind, r in self.hits:
            # sometimes Claude resets everyone early: then the announced time no longer counts
            if kind == "week" and r <= self.now and (r, r) not in out and not any(
                    t <= t1 < r for _, t1 in drops):
                out.append((r, r))
        out += [(x, y) for x, y in drops if not any(x <= r <= y for r, _ in out)]
        return sorted(out)

    def _last_week_reset(self):
        r = self.week_resets()
        return r[-1] if r else (None, None)

    def next_week_reset(self) -> tuple[float, float] | None:
        """(earliest, latest) time of the next weekly reset. Latest = now: it's due, the
        week has run its seven days but Claude still showed the old percentage."""
        ahead = [r for t, k, r in self.hits if k == "week" and r > self.now
                 and not self._eased(t, r, 2)]
        if ahead:
            return min(ahead), min(ahead)
        if self.reset_before is None:
            return None
        lo, hi = self.reset_after + WEEK, self.reset_before + WEEK
        seen = [(t, w) for t, _, w in self.samples if w is not None and t > self.reset_before]
        if hi <= self.now < hi + 2 * DAY:
            old = [w for t, w in seen if t <= hi and w > 0]
            late = [w for t, w in seen if t > hi]
            if old and late and late[-1] >= old[-1]:
                return self.now, self.now
        while hi <= self.now:
            lo, hi = lo + WEEK, hi + WEEK
        # still counting the old week at the last look, so it wasn't before that
        return min(hi, max([lo, *[t for t, _ in seen if t > hi - WEEK]])), hi

    def _eased(self, hit: float, resets: float, col: int) -> bool:
        """True if Claude showed less than 100% between a limit message and its reset: the
        limit was lifted early, or the message belonged to another account."""
        return any(hit < x[0] < resets and x[col] is not None and x[col] < 100
                   for x in self.samples)

    def week_start(self) -> float | None:
        """Start of the running week (the latest it can have begun)."""
        n = self.next_week_reset()
        if n and n[1] <= self.now:  # due but not seen yet: still the old week
            return self.reset_before
        return n[1] - WEEK if n else None

    # --- tokens per percent
    def _rate(self, col: int) -> float | None:
        """USD per percentage point, learnt from how far the displayed percentage rose while
        a known amount was used. None until it has moved enough to be meaningful."""
        steps = []  # (USD per point, points)
        s = [x for x in self.samples if x[col] is not None]
        for a, b in zip(s, s[1:]):
            up = b[col] - a[col]
            if up <= 0 or b[col] >= 100 or (col == 1 and b[0] - a[0] > H5):
                continue
            c = self.cost(a[0], b[0])
            if c > 0:
                steps.append((c / up, up))
        # the median, so steps that also hold use Kilowatcher can't see (claude.ai, another
        # PC) don't drag the figure down
        total, run = sum(p for _, p in steps), 0.0
        if total < 10:
            return None
        for usd, p in sorted(steps):
            run += p
            if run >= total / 2:
                return usd

    def _rate_from_hits(self) -> float | None:
        """Fallback: the most ever used in a window before a limit message = 100%."""
        best = max((self.cost(w["start"], w["hit"]) for w in self.windows if w["hit"]), default=0)
        return best / 100 if best > 0 else None

    # --- 5-hour windows
    def _windows(self) -> list[dict]:
        known: dict[float, float] = {}  # reset -> first limit message
        for t, kind, r in self.hits:
            if kind == "5h" and not self._eased(t, r, 1):
                known[r] = min(t, known.get(r, t))
        resets = sorted(known)
        out: list[dict] = []
        end = 0.0
        for t in self._t:
            if t < end:
                continue
            i = bisect_right(resets, t)
            if i < len(resets) and t >= resets[i] - H5:
                start, end, exact = resets[i] - H5, resets[i], True
            else:  # opened by this message; Claude counts in steps of ten minutes
                start = math.floor(t / BUCKET) * BUCKET
                end, exact = start + H5, False
                if i < len(resets):
                    end = min(end, resets[i] - H5)
            if out and start < out[-1]["end"]:
                start = out[-1]["end"]
            out.append({"start": start, "end": end, "exact": exact,
                        "hit": known.get(end) if exact else None})
        return out

    def percent(self, col: int, start: float, end: float, rate: float | None):
        """(percent used between start and end, 'shown' | 'est') or (None, None)."""
        s = [x for x in self.samples if start <= x[0] <= end and x[col] is not None]
        if s:
            t, v = s[-1][0], s[-1][col]
            # looked at again later in the same week or window? It can't have been more than that
            later = [x[col] for x in self.samples if x[0] > end and x[col] is not None][:1]
            top = later[0] if later and later[0] >= v else 100.0
            since = self.cost(t, end)
            if since <= 0 or v >= 100:
                return float(v), "shown"
            if rate:
                return min(top, v + since / rate), "est"
            return float(v), "shown"
        if rate:
            return min(100.0, self.cost(start - 1, end) / rate), "est"
        return None, None

    def week_percent(self, at: float):
        """Weekly percentage at a past or present moment."""
        if at >= self.now:
            start = self.week_start()
        else:
            before = [b for _, b in self.week_resets() if b <= at]
            start = before[-1] if before else None
        s = [x for x in self.samples if x[0] <= at and x[2] is not None]
        if start is None:
            if not s:
                return None, None
            start = s[-1][0]
            if at - start > WEEK:  # certainly reset since, but not known when
                return (min(100.0, self.cost(at - WEEK, at) / self.rate_week), "est") \
                    if self.rate_week else (None, None)
        if any(k == "week" and t <= at < r and not self._eased(t, r, 2)
               for t, k, r in self.hits):
            return 100.0, "shown"
        return self.percent(2, start, at, self.rate_week)

    def blocked_until(self) -> tuple[str, float] | None:
        live = [(r, k) for t, k, r in self.hits if t <= self.now < r
                and not self._eased(t, r, 1 if k == "5h" else 2)]
        return (max(live)[1], max(live)[0]) if live else None

    def report(self, since: float) -> dict:
        wins = []
        for w in self.windows:
            if w["end"] < since:
                continue
            upto = min(w["end"], self.now)
            pct, src = (100.0, "shown") if w["hit"] else \
                self.percent(1, w["start"], upto - 1, self.rate_5h)
            running = w["end"] > self.now
            if pct is not None and src == "est":
                pct = min(pct, 99.0)  # there was no limit message, so it wasn't full
            wk = self.week_percent(upto)[0]
            left = None if pct is None or running else round(100 - pct)
            wins.append({**w, "used_pct": None if pct is None else round(pct), "src": src,
                         "running": running, "left_pct": left,
                         # unused time only costs something if the week still had room
                         "wasted": None if left is None or wk is None else
                         bool(left > 0 and wk < 99)})
        weeks = []
        for a, b in self.week_resets():
            if b < since:
                continue
            s = [x for x in self.samples if x[0] <= a and x[2] is not None and x[0] > a - WEEK]
            hit = any(k == "week" and r == b for _, k, r in self.hits)
            if hit or s:
                weeks.append({"reset": b, "reset_from": a, "left_pct": 0 if hit else
                              round(100 - s[-1][2]), "seen": b if hit else s[-1][0]})
        return {"windows": wins, "weeks": weeks}


# ---------------------------------------------------------------- everything together
_cache: dict = {}


def _messages(since: float) -> list[dict]:
    from . import tokens
    s = config.load()
    out = []
    for r in db.query("SELECT ts, chat, account, acct_src, project, model, helper, input, output, "
                      "cache_write, cache_write_1h, cache_read FROM token_msgs WHERE ts>=? "
                      "ORDER BY ts", (since,)):
        d = dict(r)
        d["cost"] = tokens.cost_usd(d, s)
        d["new"] = d["input"] + d["cache_write"] + d["cache_write_1h"]
        out.append(d)
    return out


def _split() -> dict:
    return {"written": 0, "new": 0, "reread": 0, "cost_usd": 0.0, "msgs": 0}


def _add(to: dict, written, new, reread, cost, msgs=1) -> None:
    to["written"] += written
    to["new"] += new
    to["reread"] += reread
    to["cost_usd"] += cost
    to["msgs"] += msgs


def overview(days: int = 7, now: float | None = None) -> dict:
    """Everything the Accounts and Chats panels show."""
    days = max(1, min(int(days), HISTORY_DAYS))
    fresh = now is None
    now = now or time.time()
    if fresh and days in _cache and now - _cache[days][0] < 20:
        return _cache[days][1]
    midnight = dt.datetime.fromtimestamp(now).replace(
        hour=0, minute=0, second=0, microsecond=0).timestamp()
    since = now - days * DAY
    msgs = _messages(now - HISTORY_DAYS * DAY)
    remote = [dict(r) for r in db.query(
        "SELECT t.*, p.name FROM remote_tokens t JOIN remote_ai_pcs p USING(pc) WHERE ts>=? "
        "ORDER BY ts", (now - HISTORY_DAYS * DAY,))]
    titles = {r["chat"]: dict(r) for r in db.query(
        "SELECT chat, title, project, assigned FROM ai_chats")}
    current = signed_in()

    uses: dict[str, list] = {}
    for m in msgs:
        uses.setdefault(m["account"] or UNKNOWN, []).append((m["ts"], m["cost"]))
    for r in remote:
        uses.setdefault(r["account"], []).append((r["ts"], r["cost"]))
    samples: dict[str, list] = {}
    for a, t, h, w in db.execute("SELECT account, ts, h5, week FROM ai_usage ORDER BY ts"):
        samples.setdefault(a, []).append((t, h, w))
    hits: dict[str, list] = {}
    for a, t, k, r in db.execute("SELECT account, ts, kind, resets FROM ai_limits ORDER BY ts"):
        hits.setdefault(a or UNKNOWN, []).append((t, k, r))

    accounts = []
    for a, info in names().items():
        u = sorted(uses.get(a, []))
        lim = Limits(u, samples.get(a, []), hits.get(a, []), now)
        rep = lim.report(since)
        win = lim.windows[-1] if lim.windows and lim.windows[-1]["end"] > now else None
        blocked = lim.blocked_until()
        if win:
            h5 = (100.0, "shown") if blocked and blocked[0] == "5h" else \
                lim.percent(1, win["start"], now, lim.rate_5h)
        else:
            h5 = (0.0, "est")
        wk, wk_src = lim.week_percent(now)
        nxt = lim.next_week_reset()
        seen = samples.get(a, [])
        today, week, by_pc = _split(), _split(), {}
        wk_start = lim.week_start() or now - WEEK
        for m in msgs:
            if m["account"] == a:
                x = (m["output"], m["new"], m["cache_read"], m["cost"])
                if m["ts"] >= midnight:
                    _add(today, *x)
                if m["ts"] >= wk_start:
                    _add(week, *x)
                    _add(by_pc.setdefault("This PC", _split()), *x)
        for r in remote:
            if r["account"] == a:
                x = (r["written"], r["new"], r["reread"], r["cost"], r["msgs"])
                if r["ts"] >= midnight:
                    _add(today, *x)
                if r["ts"] >= wk_start:
                    _add(week, *x)
                    _add(by_pc.setdefault(r["name"] or "Other PC", _split()), *x)
        accounts.append({
            **info, "signed_in": a == current, "last_used": u[-1][0] if u else None,
            "today": today, "week": week, "by_pc": by_pc,
            "h5_pct": None if h5[0] is None else round(h5[0]), "h5_src": h5[1],
            "h5_resets": win["end"] if win else None,
            "week_pct": None if wk is None else round(wk), "week_src": wk_src,
            "week_resets_from": nxt[0] if nxt else None, "week_resets": nxt[1] if nxt else None,
            "last_shown": {"ts": seen[-1][0], "h5": seen[-1][1], "week": seen[-1][2]}
            if seen else None,
            "blocked": {"kind": blocked[0], "until": blocked[1]} if blocked else None,
            "limit_hits": len({(k, r) for t, k, r in hits.get(a, []) if t >= since}), **rep})

    chats: dict[str, dict] = {}
    for m in msgs:
        if m["ts"] < since or not m["chat"]:
            continue
        t = titles.get(m["chat"], {})
        c = chats.setdefault(m["chat"], {
            "chat": m["chat"], "title": t.get("title") or "", "project": m["project"],
            "assigned": t.get("assigned"), "accounts": {}, "memory": 0, "last": 0, **_split()})
        _add(c, m["output"], m["new"], m["cache_read"], m["cost"])
        k = m["account"] or UNKNOWN
        c["accounts"][k] = m["acct_src"]
        c["last"] = m["ts"]
        if not m["helper"]:  # helpers have their own, separate memory
            c["memory"] = m["new"] + m["cache_read"]
    warn = int(config.load().get("ai_chat_warn_tokens") or 200_000)
    for c in chats.values():
        c["big"] = c["memory"] > warn
    chat_list = sorted(chats.values(), key=lambda c: -c["cost_usd"])

    tools: dict[str, dict] = {}
    for kind, n, tok, pics in db.execute(
            "SELECT kind, COUNT(*), SUM(tokens), SUM(pictures) FROM ai_tools WHERE ts>=? "
            "GROUP BY kind", (since,)):
        if n:
            tools[kind] = {"kind": kind, "calls": n, "tokens": tok or 0}
        if pics:
            p = tools.setdefault("pictures", {"kind": "pictures", "calls": 0, "tokens": 0})
            p["calls"] += pics
            p["tokens"] += pics * PICTURE_TOKENS
    total = _split()
    for m in msgs:
        if m["ts"] >= since:
            _add(total, m["output"], m["new"], m["cache_read"], m["cost"])

    out = {
        "now": now, "days": days, "since": since, "accounts": accounts, "total": total,
        "chats": chat_list[:100], "chat_count": len(chat_list), "warn_tokens": warn,
        "tools": sorted(tools.values(), key=lambda t: -t["tokens"]),
        "unknown_chats": sum(UNKNOWN in c["accounts"] for c in chat_list),
        "advice": advice(accounts, now),
        "warnings": warnings(accounts, chat_list, _waiting(hits, titles, now), now),
        "sync": bool(config.load().get("ai_sync")),
        "pcs": [dict(r) for r in db.query("SELECT pc, name, seen FROM remote_ai_pcs")],
    }
    if fresh:
        _cache[days] = (now, out)
    return out


def _waiting(hits: dict, titles: dict, now: float) -> list[dict]:
    """Chats stopped by a limit that has reset in the last 12 hours and not used since."""
    out = []
    for chat, ts, resets, acc in db.execute(
            "SELECT chat, MAX(ts), MAX(resets), account FROM ai_limits WHERE resets>? "
            "GROUP BY chat", (now - DAY / 2,)):
        if resets > now:
            continue
        later = db.execute("SELECT 1 FROM token_msgs WHERE chat=? AND ts>? LIMIT 1", (chat, ts))
        if not later:
            out.append({"chat": chat, "title": titles.get(chat, {}).get("title") or chat[:8],
                        "account": acc, "resets": resets})
    return out


def _dur(s: float) -> str:
    h = max(0, s) / 3600
    if h < 1:
        return f"{max(1, round(h * 60))} min"
    return f"{round(h)} hour{'' if round(h) == 1 else 's'}" if h < 48 else f"{round(h / 24)} days"


def _week_left(a: dict) -> float | None:
    return None if a["week_pct"] is None else 100 - a["week_pct"]


def advice(accounts: list[dict], now: float) -> list[dict]:
    """Which account to use first: the one whose week resets soonest and still has room."""
    ready = [a for a in accounts if (_week_left(a) or 0) >= 5]
    ready.sort(key=lambda a: (a["week_resets"] or math.inf, a["week_pct"]))
    out = []
    first = next((a for a in ready if not a["blocked"] and (a["h5_pct"] or 0) < 95), None)
    for a in ready:
        bits = []
        if a["last_used"] is None:
            bits.append("not used lately")
        elif now - a["last_used"] > 3600:
            bits.append(f"unused for {_dur(now - a['last_used'])}")
        else:
            bits.append("in use")
        if a["week_resets"] and a["week_resets"] <= now:
            bits.append("week reset due any time")
        elif a["week_resets"]:
            spread = a["week_resets"] - a["week_resets_from"] > 3600
            bits.append(f"week resets {'within' if spread else 'in'} {_dur(a['week_resets'] - now)}")
        bits.append(f"{'about ' if a['week_src'] == 'est' else ''}{_week_left(a)}% left")
        if a["blocked"]:
            bits.append(f"at its limit for another {_dur(a['blocked']['until'] - now)}")
        out.append({"account": a["id"], "label": a["label"], "text": ", ".join(bits),
                    "first": a is first})
    out.sort(key=lambda x: not x["first"])
    return out


def warnings(accounts: list[dict], chats: list[dict], waiting: list[dict], now: float) -> list:
    out = []
    label = {a["id"]: a["label"] for a in accounts}
    for a in accounts:
        about = "about " if a["week_src"] == "est" else ""
        if a["blocked"]:
            what = "weekly" if a["blocked"]["kind"] == "week" else "5-hour"
            out.append({"level": "crit", "text": f"{a['label']} hit its {what} limit. It resets in "
                                                 f"{_dur(a['blocked']['until'] - now)}."})
        elif (a["h5_pct"] or 0) >= 80:
            out.append({"level": "warn", "text": f"{a['label']}: {a['h5_pct']}% of the 5-hour limit "
                                                 "used."})
        if (a["week_pct"] or 0) >= 90 and not (a["blocked"] and a["blocked"]["kind"] == "week"):
            out.append({"level": "warn", "text": f"{a['label']}: {about}{a['week_pct']}% of the "
                                                 "weekly limit used. Save your hand-off notes now."})
        left, when = _week_left(a), a["week_resets"]
        if left is not None and left >= 30 and when and now < when < now + DAY / 4:
            out.append({"level": "info", "text": f"{a['label']}: the week resets within "
                                                 f"{_dur(when - now)} with {about}{left:.0f}% unused."})
    big = sorted((c for c in chats if c["big"] and now - c["last"] < DAY / 4),
                 key=lambda c: -c["memory"])
    if big:
        some = ", ".join(f"“{c['title'] or c['chat'][:8]}” ({c['memory'] // 1000}k)" for c in big[:3])
        more = f" and {len(big) - 3} more" if len(big) > 3 else ""
        out.append({"level": "warn", "text": "Chats that got too big, they re-read this many tokens "
                                             f"at every step: {some}{more}. Start a new chat."})
    for w in waiting:
        out.append({"level": "info", "text": f"{label.get(w['account'], 'The account')} has reset: "
                                             f"“{w['title']}” can go on."})
    return out


# ---------------------------------------------------------------- several PCs
_share_cache: dict = {}


def share_payload() -> dict | None:
    """What this PC's summary adds for the user's own other PCs. Only if they turned it on:
    token totals per account hash in 10-minute steps for 8 days, the account names they
    typed, percentages and limit times. No chats, titles, projects or messages."""
    if not config.load().get("ai_sync"):
        return None
    now = time.time()
    if _share_cache and now - _share_cache["at"] < 60:
        return _share_cache["data"]
    b: dict[tuple, list] = {}
    for m in _messages(now - 8 * DAY):
        x = b.setdefault((m["account"] or UNKNOWN, int(m["ts"] // BUCKET * BUCKET)),
                         [0, 0, 0, 0.0, 0])
        for i, v in enumerate((m["output"], m["new"], m["cache_read"], m["cost"], 1)):
            x[i] += v
    data = {
        "made": now,
        "names": {i: n["name"] for i, n in names().items() if n["name"]},
        "buckets": [[a, t, w, n, r, round(c, 5), k] for (a, t), (w, n, r, c, k) in b.items()],
        "usage": [list(r) for r in db.execute(
            "SELECT account, ts, h5, week FROM ai_usage WHERE ts>?", (now - 2 * WEEK,))],
        "limits": [list(r) for r in db.execute(
            "SELECT account, MIN(ts), kind, resets FROM ai_limits WHERE ts>? AND account IS NOT "
            "NULL GROUP BY account, kind, resets", (now - 2 * WEEK,))],
    }
    _share_cache.update(at=now, data=data)
    return data


_seen_remote: dict[str, float] = {}
_ID = re.compile(r"[0-9a-f]{12}")


def store_remote(pc: str | None, name: str, data) -> None:
    """Keep another PC's token totals. Everything is checked: it came over the network."""
    if not pc:
        return
    if not isinstance(data, dict):  # that PC doesn't share (any more)
        if db.execute("SELECT 1 FROM remote_ai_pcs WHERE pc=?", (pc,)):
            forget_remote(pc)
        return
    try:
        made = float(data["made"])
        if _seen_remote.get(pc) == made:
            return
        rows = [(pc, str(a), float(t), int(w), int(n), int(r), float(c), int(k))
                for a, t, w, n, r, c, k in data["buckets"][:20000]
                if a == UNKNOWN or _ID.fullmatch(str(a))]
        usage = [(str(a), float(t), h if h is None else float(h), w if w is None else float(w))
                 for a, t, h, w in data["usage"][:5000] if _ID.fullmatch(str(a))]
        limits = [(f"{a}|{k}|{float(r)}", float(t), str(k), float(r), str(a))
                  for a, t, k, r in data["limits"][:5000]
                  if _ID.fullmatch(str(a)) and k in ("5h", "week")]
        given = {str(i): str(n)[:40] for i, n in dict(data["names"]).items() if _ID.fullmatch(str(i))}
    except (KeyError, TypeError, ValueError) as e:
        log.warning("ignored unreadable token totals from another PC: %s", e)
        return
    if rows:
        db.execute("DELETE FROM remote_tokens WHERE pc=? AND ts>=?", (pc, min(r[2] for r in rows)))
    db.executemany("INSERT OR REPLACE INTO remote_tokens VALUES(?,?,?,?,?,?,?,?)", rows)
    db.executemany("INSERT OR IGNORE INTO ai_usage VALUES(?,?,?,?)", usage)
    db.executemany("INSERT OR IGNORE INTO ai_limits(key,ts,kind,resets,account,acct_src) "
                   "VALUES(?,?,?,?,?,'record')", limits)
    db.execute("INSERT OR REPLACE INTO remote_ai_pcs VALUES(?,?,?)", (pc, str(name)[:64], time.time()))
    known = names()
    for a in {r[1] for r in rows} | {u[0] for u in usage}:
        if a != UNKNOWN and a not in known:
            db.execute("INSERT OR IGNORE INTO ai_accounts(id) VALUES(?)", (a,))
    db.executemany("UPDATE ai_accounts SET name=? WHERE id=? AND name IS NULL",
                   [(n, i) for i, n in given.items() if n])
    _seen_remote[pc] = made
    _cache.clear()


def forget_remote(pc: str) -> None:
    db.execute("DELETE FROM remote_tokens WHERE pc=?", (pc,))
    db.execute("DELETE FROM remote_ai_pcs WHERE pc=?", (pc,))
    _seen_remote.pop(pc, None)
    _cache.clear()


# ---------------------------------------------------------------- export
def export_csv(first: str, last: str, folder: Path | None = None) -> Path:
    """Every message from day first to day last (YYYY-MM-DD) as a CSV in Downloads."""
    a, b = dt.date.fromisoformat(first), dt.date.fromisoformat(last)
    if b < a:
        raise ValueError("the end date is before the start date")
    folder = folder or Path.home() / "Downloads"
    folder.mkdir(parents=True, exist_ok=True)
    path, n = folder / f"kilowatcher-tokens-{a}-to-{b}.csv", 1
    while path.exists():  # never overwrite an earlier export
        n += 1
        path = folder / f"kilowatcher-tokens-{a}-to-{b} ({n}).csv"
    label = names()
    titles = dict(db.execute("SELECT chat, title FROM ai_chats"))
    start = dt.datetime.combine(a, dt.time()).timestamp()
    end = dt.datetime.combine(b + dt.timedelta(days=1), dt.time()).timestamp()

    def safe(v):  # a title starting with = would run as a formula in Excel
        v = str(v or "")
        return "'" + v if v[:1] in "=+-@\t\r" and v else v

    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["time", "account", "chat", "project", "model", "helper agent", "written",
                    "new", "re-read", "API-equivalent USD"])
        for m in _messages(start):
            if m["ts"] >= end:
                break
            w.writerow([dt.datetime.fromtimestamp(m["ts"]).strftime("%Y-%m-%d %H:%M:%S"),
                        safe(label.get(m["account"], {}).get("label", UNKNOWN)),
                        safe(titles.get(m["chat"]) or m["chat"]), safe(m["project"]), m["model"],
                        "yes" if m["helper"] else "", m["output"], m["new"], m["cache_read"],
                        round(m["cost"], 6)])
    return path
