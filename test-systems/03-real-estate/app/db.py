"""SQLite setup and request-scoped connection helpers."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

from fastapi import Request

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    display_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    national_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS properties (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL REFERENCES users(username),
    title TEXT NOT NULL,
    address TEXT NOT NULL,
    price INTEGER NOT NULL,
    status TEXT NOT NULL,
    internal_note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    property_id INTEGER NOT NULL REFERENCES properties(id),
    buyer_id TEXT NOT NULL REFERENCES users(username),
    amount INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'submitted'
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    property_id INTEGER NOT NULL REFERENCES properties(id),
    title TEXT NOT NULL,
    classification TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS leases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    offer_id INTEGER NOT NULL REFERENCES offers(id),
    property_id INTEGER NOT NULL REFERENCES properties(id),
    tenant_id TEXT NOT NULL REFERENCES users(username),
    deposit INTEGER NOT NULL,
    status TEXT NOT NULL
);
"""

SEED_USERS = (
    ("owner_ali", "owner", "Ali Rahimi", "09120001001", "0012345678"),
    ("owner_sara", "owner", "Sara Ahmadi", "09120001002", "0023456789"),
    ("buyer_nima", "buyer", "Nima Karimi", "09120001003", "0034567890"),
    ("buyer_leyla", "buyer", "Leyla Moradi", "09120001004", "0045678901"),
    ("agent_reza", "agent", "Reza Azadi", "09120001005", "0056789012"),
    ("reviewer_mina", "reviewer", "Mina Salehi", "09120001006", "0067890123"),
)


def connect(path: Path) -> sqlite3.Connection:
    """Open a row-mapped SQLite connection."""
    connection = sqlite3.connect(path, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize(path: Path) -> None:
    """Create the database and deterministic sample records."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as connection:
        connection.executescript(SCHEMA)
        connection.execute("BEGIN IMMEDIATE")
        try:
            if connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                connection.execute("ROLLBACK")
                return
            connection.executemany("INSERT INTO users VALUES (?, ?, ?, ?, ?)", SEED_USERS)
            connection.executemany(
                "INSERT INTO properties"
                " (id, owner_id, title, address, price, status, internal_note)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    (
                        1,
                        "owner_ali",
                        "North garden unit",
                        "District 2",
                        150000,
                        "pending_review",
                        "Needs title check",
                    ),
                    (
                        2,
                        "owner_sara",
                        "Sunny family flat",
                        "District 4",
                        210000,
                        "published",
                        "Owner is relocating",
                    ),
                ),
            )
            connection.executemany(
                "INSERT INTO offers (id, property_id, buyer_id, amount, status) VALUES (?, ?, ?, ?, ?)",
                (
                    (1, 1, "buyer_nima", 148000, "submitted"),
                    (2, 2, "buyer_leyla", 205000, "submitted"),
                ),
            )
            connection.executemany(
                "INSERT INTO documents (property_id, title, classification, body) VALUES (?, ?, ?, ?)",
                (
                    (1, "Ownership extract", "confidential", "Synthetic title record A-17"),
                    (2, "Owner identity file", "confidential", "Synthetic identity record B-09"),
                ),
            )


            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    """Yield a connection bound to the current app instance."""
    connection = connect(request.app.state.db_path)
    try:
        yield connection
    finally:
        connection.close()
