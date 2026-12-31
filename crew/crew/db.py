"""The database: one file in the app's own folder."""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS source (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE,
    kind    TEXT NOT NULL CHECK (kind IN ('zo', 'computer', 'hermes', 'google')),
    root    TEXT NOT NULL UNIQUE,
    read_at TEXT
);
-- container is '' for a file on disk, or names the archive the file is inside.
CREATE TABLE IF NOT EXISTS file (
    id          INTEGER PRIMARY KEY,
    source_id   INTEGER NOT NULL REFERENCES source(id),
    container   TEXT NOT NULL,
    path        TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('file', 'link', 'group', 'folder')),
    size        INTEGER NOT NULL DEFAULT 0,
    modified_ns INTEGER,
    sha256      TEXT,
    status      TEXT NOT NULL CHECK (status IN ('waiting', 'skipped', 'failed', 'gone')),
    reason      TEXT NOT NULL DEFAULT '',
    group_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE (source_id, container, path)
);
CREATE INDEX IF NOT EXISTS file_sha256 ON file(sha256);
CREATE TABLE IF NOT EXISTS activity (
    id     INTEGER PRIMARY KEY,
    at     TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""


def open_db(home: Path) -> sqlite3.Connection:
    home.mkdir(parents=True, exist_ok=True)
    home.chmod(0o700)
    con = sqlite3.connect(home / "crew.db")
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    return con


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(con: sqlite3.Connection, action: str, detail: str) -> None:
    con.execute("INSERT INTO activity(at, action, detail) VALUES (?, ?, ?)", (now(), action, detail))
