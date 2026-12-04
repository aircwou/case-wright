"""SQLite storage. One file, no server to manage; easy for a department to run."""
import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import config

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  institution TEXT DEFAULT '',
  password_hash TEXT NOT NULL,
  created_at REAL NOT NULL,
  email_alerts INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS cases (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL,          -- queued | running | ready | failed
  stage TEXT DEFAULT '',
  progress INTEGER DEFAULT 0,
  error TEXT DEFAULT '',
  source_kind TEXT,              -- url | file | voice | text | event
  source_ref TEXT,
  source_text TEXT,
  context_json TEXT,
  package_json TEXT,
  share_token TEXT,
  share_teaching_note INTEGER DEFAULT 0,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS case_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT NOT NULL,
  package_json TEXT NOT NULL,
  note TEXT,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS watchlists (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  name TEXT NOT NULL,
  industries TEXT NOT NULL,      -- JSON list
  keywords TEXT NOT NULL,        -- JSON list
  regions TEXT DEFAULT '[]',     -- JSON list
  feeds TEXT DEFAULT '[]',       -- JSON list of extra RSS URLs
  min_score INTEGER DEFAULT 60,
  active INTEGER DEFAULT 1,
  last_scan REAL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  watchlist_id TEXT NOT NULL,
  url TEXT NOT NULL,
  title TEXT NOT NULL,
  summary TEXT,
  source TEXT,
  published TEXT,
  score INTEGER,
  rationale TEXT,
  dilemma TEXT,
  industry TEXT,
  status TEXT DEFAULT 'new',     -- new | drafted | dismissed
  case_id TEXT,
  created_at REAL NOT NULL,
  UNIQUE(user_id, url)
);
CREATE TABLE IF NOT EXISTS notifications (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  link TEXT,
  emailed INTEGER DEFAULT 0,
  read INTEGER DEFAULT 0,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at REAL, finished_at REAL, items_seen INTEGER, items_flagged INTEGER, error TEXT
);
"""


def _connect() -> sqlite3.Connection:
    Path(config.DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


_conn: sqlite3.Connection | None = None


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = _connect()
        _conn.executescript(SCHEMA)
    return _conn


def reset_connection() -> None:
    """Used by tests to point at a fresh database."""
    global _conn
    if _conn is not None:
        _conn.close()
    _conn = None


@contextmanager
def tx():
    with _lock:
        c = conn()
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise


def q(sql: str, args=()) -> list[dict]:
    with _lock:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def q1(sql: str, args=()) -> dict | None:
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql: str, args=()) -> None:
    with tx() as c:
        c.execute(sql, args)


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def now() -> float:
    return time.time()


def dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False)


def loads(s, default=None):
    if not s:
        return default
    try:
        return json.loads(s)
    except Exception:
        return default
