"""SQLite connection helpers, schema bootstrap, data reset and document numbering."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = APP_DIR / "schema.sql"
DEFAULT_DB_PATH = APP_DIR.parent / "data" / "procurement.db"


def db_path() -> str:
    return os.environ.get("PROCSVC_DB", str(DEFAULT_DB_PATH))


def connect() -> sqlite3.Connection:
    path = db_path()
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))


def init_db(conn: sqlite3.Connection) -> None:
    """Create tables and load the seed data when the database is empty."""
    create_schema(conn)
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        from .seed import seed

        seed(conn)
        conn.commit()


def reset_data(conn: sqlite3.Connection) -> None:
    """Delete every row from every table and load the seed data again."""
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        tables = [
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
        ]
        for table in tables:
            conn.execute(f'DELETE FROM "{table}"')
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_sequence'").fetchone():
            conn.execute("DELETE FROM sqlite_sequence")
        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    from .seed import seed

    seed(conn)
    conn.commit()


def next_number(conn: sqlite3.Connection, prefix: str) -> str:
    """Return the next document number such as REQ-2026-000010 for the current year."""
    year = datetime.now(timezone.utc).year
    name = f"{prefix}-{year}"
    conn.execute(
        "INSERT INTO counters (name, value) VALUES (?, 1) "
        "ON CONFLICT(name) DO UPDATE SET value = value + 1",
        (name,),
    )
    value = conn.execute("SELECT value FROM counters WHERE name = ?", (name,)).fetchone()[0]
    return f"{prefix}-{year}-{value:06d}"
