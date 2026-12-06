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


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(config.DB_PATH, check_same_thread=False, timeout=30)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.executescript(SCHEMA)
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
