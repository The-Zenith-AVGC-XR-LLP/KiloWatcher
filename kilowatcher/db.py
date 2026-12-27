"""SQLite storage: hourly energy, per-app daily energy, token usage."""
from __future__ import annotations

import sqlite3
import threading

from . import config

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS energy_hourly (
  hour TEXT PRIMARY KEY,          -- local 'YYYY-MM-DD HH'
  gpu_wh REAL DEFAULT 0, cpu_wh REAL DEFAULT 0, base_wh REAL DEFAULT 0,
  seconds REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS app_daily (
  day TEXT, app TEXT,
  cpu_wh REAL DEFAULT 0, gpu_wh REAL DEFAULT 0, base_wh REAL DEFAULT 0,
  PRIMARY KEY (day, app)
);
CREATE TABLE IF NOT EXISTS token_files (
  path TEXT PRIMARY KEY, size INTEGER, offset INTEGER
);
CREATE TABLE IF NOT EXISTS token_msgs (
  msg_key TEXT PRIMARY KEY,
  day TEXT, project TEXT, model TEXT,
  input INTEGER, output INTEGER, cache_write INTEGER, cache_write_1h INTEGER,
  cache_read INTEGER
);
CREATE INDEX IF NOT EXISTS token_msgs_day ON token_msgs(day);
-- Accounts are stored only as a short one-way hash (accounts.py). Times are Unix seconds.
CREATE TABLE IF NOT EXISTS ai_accounts (id TEXT PRIMARY KEY, name TEXT);  -- rowid = letter
CREATE TABLE IF NOT EXISTS ai_orgs (org TEXT, account TEXT, PRIMARY KEY (org, account));
CREATE TABLE IF NOT EXISTS ai_chats (
  chat TEXT PRIMARY KEY, title TEXT, project TEXT,
  assigned TEXT,                  -- account chosen by the user
  app_account TEXT                -- account the Claude desktop app lists the chat under
);
CREATE TABLE IF NOT EXISTS ai_events (  -- from ts on, this chat ran on this account
  chat TEXT, ts REAL, account TEXT, PRIMARY KEY (chat, ts)
);
CREATE TABLE IF NOT EXISTS ai_limits (
  key TEXT PRIMARY KEY, ts REAL, chat TEXT, kind TEXT, resets REAL,
  account TEXT, acct_src TEXT
);
CREATE TABLE IF NOT EXISTS ai_usage (   -- percentages Claude itself showed
  account TEXT, ts REAL, h5 REAL, week REAL, PRIMARY KEY (account, ts)
);
CREATE TABLE IF NOT EXISTS ai_tools (
  id TEXT PRIMARY KEY, ts REAL, chat TEXT, kind TEXT, tokens INTEGER DEFAULT 0,
  pictures INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS remote_tokens (  -- other PCs, 10-minute buckets
  pc TEXT, account TEXT, ts REAL, written INTEGER, new INTEGER, reread INTEGER,
  cost REAL, msgs INTEGER, PRIMARY KEY (pc, account, ts)
);
CREATE TABLE IF NOT EXISTS remote_ai_pcs (pc TEXT PRIMARY KEY, name TEXT, seen REAL);
CREATE TABLE IF NOT EXISTS remote_daily (
  day TEXT, pc TEXT, kwh REAL, cost REAL, currency TEXT, PRIMARY KEY (day, pc)
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS app_exe (exe TEXT PRIMARY KEY, path TEXT);  -- for app icons
CREATE TABLE IF NOT EXISTS manual_ai (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  day TEXT, agent TEXT, note TEXT, cost_usd REAL
);
"""


def _migrate(c: sqlite3.Connection) -> None:
    """1.1: every message also gets its time, chat and account. The chat records are read
    again once to fill these in; messages whose record is gone keep only their day."""
    have = {r[1] for r in c.execute("PRAGMA table_info(token_msgs)")}
    if "ts" not in have:
        for col in ("ts REAL", "chat TEXT", "account TEXT", "acct_src TEXT",
                    "helper INTEGER DEFAULT 0"):
            c.execute(f"ALTER TABLE token_msgs ADD COLUMN {col}")
        c.execute("DELETE FROM token_files")
    c.execute("CREATE INDEX IF NOT EXISTS token_msgs_ts ON token_msgs(ts)")
    c.execute("CREATE INDEX IF NOT EXISTS token_msgs_chat ON token_msgs(chat)")
    c.commit()


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(config.DB_PATH, check_same_thread=False, timeout=30)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.executescript(SCHEMA)
        _migrate(c)
        _conn = c
    return _conn


def execute(sql: str, args=()) -> list:
    with _lock:
        cur = conn().execute(sql, args)
        rows = cur.fetchall()
        conn().commit()
        return rows


def executemany(sql: str, seq) -> None:
    with _lock:
        conn().executemany(sql, seq)
        conn().commit()


def query(sql: str, args=()) -> list[sqlite3.Row]:
    with _lock:
        c = conn()
        c.row_factory = sqlite3.Row
        try:
            return c.execute(sql, args).fetchall()
        finally:
            c.row_factory = None


def flush_energy(hourly: dict, apps: dict) -> None:
    """hourly: {hour: [gpu_wh, cpu_wh, base_wh, seconds]}; apps: {(day, app): [cpu, gpu, base]}"""
    with _lock:
        c = conn()
        c.executemany(
            "INSERT INTO energy_hourly(hour,gpu_wh,cpu_wh,base_wh,seconds) VALUES(?,?,?,?,?) "
            "ON CONFLICT(hour) DO UPDATE SET gpu_wh=gpu_wh+excluded.gpu_wh, "
            "cpu_wh=cpu_wh+excluded.cpu_wh, base_wh=base_wh+excluded.base_wh, "
            "seconds=seconds+excluded.seconds",
            [(h, *v) for h, v in hourly.items()])
        c.executemany(
            "INSERT INTO app_daily(day,app,cpu_wh,gpu_wh,base_wh) VALUES(?,?,?,?,?) "
            "ON CONFLICT(day,app) DO UPDATE SET cpu_wh=cpu_wh+excluded.cpu_wh, "
            "gpu_wh=gpu_wh+excluded.gpu_wh, base_wh=base_wh+excluded.base_wh",
            [(d, a, *v) for (d, a), v in apps.items()])
        c.commit()


def first_seen() -> float:
    """Unix time Kilowatcher first started recording (set once)."""
    import time
    execute("INSERT OR IGNORE INTO meta(k, v) VALUES('first_seen', ?)", (str(time.time()),))
    return float(execute("SELECT v FROM meta WHERE k='first_seen'")[0][0])
