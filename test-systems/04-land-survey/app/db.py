"""Small SQLite data store for parcel and survey records."""

import sqlite3
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    display_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    national_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS parcels (
    parcel_id INTEGER PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(username),
    area INTEGER NOT NULL,
    boundary TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS surveys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parcel_id INTEGER NOT NULL REFERENCES parcels(parcel_id),
    surveyor_id TEXT NOT NULL REFERENCES users(username),
    measured_area INTEGER NOT NULL,
    notes TEXT NOT NULL,
    status TEXT NOT NULL
);
"""

SEED_USERS = (
    ("surveyor_ali", "surveyor", "Ali Darvishi", "09121110001", "1012345678"),
    ("surveyor_sara", "surveyor", "Sara Jafari", "09121110002", "2023456789"),
    ("reviewer_mina", "reviewer", "Mina Tavakoli", "09121110003", "3034567890"),
    ("landowner_sara", "landowner", "Sara Ahmadi", "09121110004", "4045678901"),
)


def connect(path: Path) -> sqlite3.Connection:
    """Open a row-mapped connection with foreign keys enabled."""
    connection = sqlite3.connect(path, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize(path: Path) -> None:
    """Create the database and seed two synthetic parcels."""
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
                "INSERT INTO parcels VALUES (?, ?, ?, ?)",
                (
                    (1001, "landowner_sara", 840, "[[0,0],[0,20],[42,20],[42,0]]"),
                    (1002, "landowner_sara", 510, "[[50,0],[50,15],[84,15],[84,0]]"),
                ),
            )
            connection.executemany(
                "INSERT INTO surveys"
                " (id, parcel_id, surveyor_id, measured_area, notes, status)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    (1, 1001, "surveyor_sara", 842, "Boundary marker needs confirmation.", "submitted"),
                    (2, 1002, "surveyor_sara", 508, "Draft field notes for parcel 1002.", "draft"),
                ),
            )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
