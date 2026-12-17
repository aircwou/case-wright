"""Storage: SQLite by default, PostgreSQL when DATABASE_URL is set.

Callers write SQL once, with `?` placeholders, and use q / q1 / ex / insert / tx.

Rules for SQL that must run on both:
  * placeholders are `?`; never put values into the SQL text
  * `INSERT OR IGNORE` is translated; `ON CONFLICT ... DO UPDATE/NOTHING` works on both
  * use insert() (not lastrowid) to get a generated integer id
  * quote strings with single quotes; LIKE is case sensitive on PostgreSQL
  * wrap SUM() and AVG() results in int()/float(): PostgreSQL may return Decimal
"""
import json
import logging
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .. import config
from . import migrations

log = logging.getLogger("casewright.db")

_lock = threading.RLock()        # serialises all use of the single SQLite connection
_init_lock = threading.Lock()
_local = threading.local()       # the transaction open on this thread, if any
_sqlite: sqlite3.Connection | None = None
_pool = None
_ready = False
_reset_hooks = []


class IntegrityError(Exception):
    """A unique or not-null constraint was violated (same class on both databases)."""


def backend() -> str:
    return "postgres" if config.DATABASE_URL else "sqlite"


# --------------------------------------------------------------------------- dialect

_QUOTED = re.compile(r"""('(?:[^']|'')*'|"(?:[^"]|"")*"|--[^\n]*)""")
_OR_IGNORE = re.compile(r"^\s*INSERT\s+OR\s+IGNORE\s+", re.I)


def to_postgres(sql: str, has_args: bool) -> str:
    """Translate the SQLite-flavoured SQL used by callers into PostgreSQL."""
    m = _OR_IGNORE.match(sql)
    if m:
        sql = "INSERT " + sql[m.end():].rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    if not has_args:
        return sql
    parts = _QUOTED.split(sql)
    for i, part in enumerate(parts):
        part = part.replace("%", "%%")
        if i % 2 == 0:  # outside quotes and comments
            part = part.replace("?", "%s")
        parts[i] = part
    return "".join(parts)


def _storable(value: str, pg: bool) -> str:
    """Replace what a database cannot hold with U+FFFD. Nothing is removed: removing characters would
    let a changed value find the same row as the original (rate limits are keyed on what was sent)."""
    if pg and "\x00" in value:
        value = value.replace("\x00", "\ufffd")  # PostgreSQL text cannot hold NUL
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate, which neither database can store
        value = value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return value


def _args(args, pg: bool) -> tuple:
    out = []
    for a in args:
        if isinstance(a, bool):
            a = int(a)  # flags are INTEGER columns on both databases
        elif isinstance(a, str):
            a = _storable(a, pg)
        out.append(a)
    return tuple(out)


class Result:
    """What execute() returns: rows are plain dicts on both databases."""

    def __init__(self, cursor, pg: bool):
        self._cur = cursor
        self._pg = pg
        self.rowcount = cursor.rowcount

    def fetchone(self) -> dict | None:
        row = self._cur.fetchone() if self._cur.description else None
        return dict(row) if row is not None else None

    def fetchall(self) -> list[dict]:
        return [dict(r) for r in self._cur.fetchall()] if self._cur.description else []

    def __iter__(self):
        return iter(self.fetchall())


class Conn:
    """A thin wrapper over one database connection. This is what tx() yields."""

    def __init__(self, raw, pg: bool):
        self.raw = raw
        self.pg = pg
        self.depth = 0

    def execute(self, sql: str, args=()) -> Result:
        args = _args(args, self.pg)
        try:
            if self.pg:
                import psycopg
                try:
                    cur = self.raw.execute(to_postgres(sql, bool(args)), args or None)
                except psycopg.IntegrityError as e:
                    raise IntegrityError(str(e)) from e
            else:
                cur = self.raw.execute(sql, args)
        except sqlite3.IntegrityError as e:
            raise IntegrityError(str(e)) from e
        return Result(cur, self.pg)

    def q(self, sql: str, args=()) -> list[dict]:
        return self.execute(sql, args).fetchall()

    def q1(self, sql: str, args=()) -> dict | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def insert(self, sql: str, args=()) -> int | None:
        """Run an INSERT into a table with a generated integer `id` column and return the new id
        (None if ON CONFLICT / OR IGNORE skipped the row)."""
        if self.pg:
            row = self.execute(to_postgres(sql, False).rstrip().rstrip(";") + " RETURNING id", args).fetchone()
            return row["id"] if row else None
        res = self.execute(sql, args)
        return res._cur.lastrowid if res.rowcount else None


# --------------------------------------------------------------------------- connections

def _open_sqlite() -> sqlite3.Connection:
    Path(config.DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None: single statements autocommit, tx() issues BEGIN/COMMIT itself.
    c = sqlite3.connect(config.DB_PATH, check_same_thread=False, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    return c


def _open_pool():
    if not config.DATABASE_URL.startswith(("postgres://", "postgresql://")):
        raise config.ConfigError("DATABASE_URL must start with postgres:// or postgresql://")
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    # check= replaces connections that a hosted database dropped while idle.
    # prepare_threshold=None keeps transaction-mode poolers (Neon, Supabase) working.
    return ConnectionPool(config.DATABASE_URL, min_size=1, max_size=config.DB_POOL_MAX, open=True, timeout=30,
                          kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None},
                          check=ConnectionPool.check_connection)


def init() -> None:
    """Open the database and apply pending migrations. Safe to call repeatedly."""
    global _sqlite, _pool, _ready
    if _ready:
        return
    with _init_lock:
        if _ready:
            return
        if backend() == "postgres":
            _pool = _open_pool()
            with _pool.connection() as raw:
                migrations.migrate_postgres(Conn(raw, True))
        else:
            existed = Path(config.DB_PATH).exists()
            _sqlite = _open_sqlite()
            migrations.migrate_sqlite(Conn(_sqlite, False), config.DB_PATH if existed else None)
        _ready = True


def on_reset(fn) -> None:
    """Register a callback that clears anything cached from the current database."""
    _reset_hooks.append(fn)


def reset_connection() -> None:
    """Used by tests to point at a fresh database."""
    global _sqlite, _pool, _ready
    with _init_lock:
        if _sqlite is not None:
            _sqlite.close()
        if _pool is not None:
            _pool.close()
        _sqlite = _pool = None
        _ready = False
    for fn in _reset_hooks:
        fn()


# --------------------------------------------------------------------------- public API

@contextmanager
def tx(lock: str | None = None, shared: bool = False):
    """A transaction. Yields a Conn (execute / q / q1 / insert).

    Everything called on the same thread inside the block, including db.q and db.ex, joins the
    transaction. A nested tx() is a savepoint. Pass lock="some name" to make blocks with the same
    name run one at a time on PostgreSQL (SQLite transactions are already exclusive); use it for
    check-then-write logic such as quotas. With shared=True the lock is a shared one: blocks that share it run
    together, and only wait for (and block) a holder of the exclusive lock of the same name.
    """
    fn = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    current: Conn | None = getattr(_local, "tx", None)
    if current is not None:
        current.depth += 1
        name = f"sp{current.depth}"
        current.raw.execute(f"SAVEPOINT {name}")
        try:
            if lock and current.pg:
                current.execute(f"SELECT {fn}(hashtext(?))", (lock,))
            yield current
        except BaseException:
            current.raw.execute(f"ROLLBACK TO SAVEPOINT {name}")
            current.raw.execute(f"RELEASE SAVEPOINT {name}")
            raise
        else:
            current.raw.execute(f"RELEASE SAVEPOINT {name}")
        finally:
            current.depth -= 1
        return

    init()
    if backend() == "postgres":
        with _pool.connection() as raw, raw.transaction():
            c = Conn(raw, True)
            if lock:
                c.execute(f"SELECT {fn}(hashtext(?))", (lock,))
            _local.tx = c
            try:
                yield c
            finally:
                _local.tx = None
        return

    with _lock:
        _sqlite.execute("BEGIN IMMEDIATE")
        _local.tx = Conn(_sqlite, False)
        try:
            yield _local.tx
            _sqlite.execute("COMMIT")
        except BaseException:
            _sqlite.execute("ROLLBACK")
            raise
        finally:
            _local.tx = None


@contextmanager
def _single():
    """The connection for one statement: the thread's transaction if there is one."""
    current = getattr(_local, "tx", None)
    if current is not None:
        yield current
        return
    init()
    if backend() == "postgres":
        with _pool.connection() as raw:
            yield Conn(raw, True)
    else:
        with _lock:
            yield Conn(_sqlite, False)


def q(sql: str, args=()) -> list[dict]:
    with _single() as c:
        return c.q(sql, args)


def q1(sql: str, args=()) -> dict | None:
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql: str, args=()) -> int:
    """Run one statement; returns the number of rows affected."""
    with _single() as c:
        return c.execute(sql, args).rowcount


def insert(sql: str, args=()) -> int | None:
    with _single() as c:
        return c.insert(sql, args)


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
