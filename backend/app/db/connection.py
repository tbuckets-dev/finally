"""DB path resolution, connections, initialization and seeding."""

from __future__ import annotations

import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .schema import DEFAULT_CASH, DEFAULT_USER_ID, DEFAULT_WATCHLIST, SCHEMA_SQL

# backend/app/db/connection.py -> parents[3] is the project root (backend/..)
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB_PATH = PROJECT_ROOT / "db" / "finally.db"

_db_path: Path | None = None


def _resolve_path(path: str | Path | None) -> Path:
    if path is not None and str(path) != "":
        return Path(path)
    env = os.environ.get("DB_PATH", "").strip()
    if env:
        return Path(env)
    return DEFAULT_DB_PATH


def get_db_path() -> Path:
    """The active DB path: the one given to init_db(), else resolved from env/default."""
    return _db_path if _db_path is not None else _resolve_path(None)


def format_ts(dt: datetime) -> str:
    """ISO 8601 UTC with millisecond precision and a 'Z' suffix."""
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def now_iso() -> str:
    return format_ts(datetime.now(UTC))


def new_id() -> str:
    return str(uuid.uuid4())


def _open() -> sqlite3.Connection:
    # Autocommit mode; transactions are opened explicitly in transaction().
    conn = sqlite3.connect(get_db_path(), timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """A short-lived connection for reads (autocommit)."""
    conn = _open()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """A short-lived connection holding a write transaction (BEGIN IMMEDIATE)."""
    conn = _open()
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()


def init_db(path: str | Path | None = None) -> None:
    """Resolve and store the DB path, create the schema and seed defaults. Idempotent.

    Seeding happens only when the default user profile does not exist yet, so a user who
    empties the watchlist does not get it re-seeded on the next restart.
    """
    global _db_path
    _db_path = _resolve_path(path)
    _db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = _open()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA_SQL)
        conn.execute("BEGIN IMMEDIATE")
        try:
            exists = conn.execute(
                "SELECT 1 FROM users_profile WHERE id = ?", (DEFAULT_USER_ID,)
            ).fetchone()
            if not exists:
                now = datetime.now(UTC)
                conn.execute(
                    "INSERT INTO users_profile (id, cash_balance, created_at) VALUES (?, ?, ?)",
                    (DEFAULT_USER_ID, DEFAULT_CASH, format_ts(now)),
                )
                for i, ticker in enumerate(DEFAULT_WATCHLIST):
                    # Strictly increasing added_at keeps the seed order stable; dated in the
                    # past so tickers added right after startup still sort after the seed.
                    offset = timedelta(seconds=len(DEFAULT_WATCHLIST) - i)
                    added_at = format_ts(now - offset)
                    conn.execute(
                        "INSERT OR IGNORE INTO watchlist (id, user_id, ticker, added_at) "
                        "VALUES (?, ?, ?, ?)",
                        (new_id(), DEFAULT_USER_ID, ticker, added_at),
                    )
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()
