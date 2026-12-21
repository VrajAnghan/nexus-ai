"""SQLite connection management with WAL, foreign keys, and Postgres-ready repository seam."""

from pathlib import Path
import sqlite3
from typing import Iterator

from app.core.config import get_settings


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection configured for safety and concurrency."""
    path = db_path or get_settings().db_full_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
    except sqlite3.OperationalError:
        pass
    return conn


def get_db() -> Iterator[sqlite3.Connection]:
    """FastAPI dependency yielding a managed SQLite connection."""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()
