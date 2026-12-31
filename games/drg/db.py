"""SQLite schema for Deep Rock Galactic snapshots."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id     INTEGER PRIMARY KEY,
    snapshot_key    TEXT NOT NULL UNIQUE,
    captured_at     TEXT NOT NULL,
    steam_appid     INTEGER NOT NULL,
    steam_players   INTEGER,
    steam_result    INTEGER,
    request_count   INTEGER,
    notes           TEXT
);

CREATE TABLE IF NOT EXISTS achievements (
    snapshot_id     INTEGER NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    api_name        TEXT NOT NULL,
    display_name    TEXT,
    percent         REAL,
    PRIMARY KEY (snapshot_id, api_name)
);

CREATE TABLE IF NOT EXISTS news (
    gid             TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    url             TEXT,
    author          TEXT,
    published_at    TEXT,
    feed            TEXT,
    first_seen      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deep_dives (
    dive_id         INTEGER PRIMARY KEY,
    start_time      TEXT NOT NULL UNIQUE,
    end_time        TEXT,
    captured_at     TEXT NOT NULL,
    source          TEXT,
    ghost_seed      INTEGER,
    ghost_seed_v2   INTEGER,
    ghost_expires   TEXT,
    validated       INTEGER NOT NULL DEFAULT 0,
    notes           TEXT
);

CREATE TABLE IF NOT EXISTS deep_dive_variants (
    dive_id         INTEGER NOT NULL REFERENCES deep_dives(dive_id) ON DELETE CASCADE,
    dive_type       TEXT NOT NULL,
    name            TEXT,
    biome           TEXT,
    seed            INTEGER,
    PRIMARY KEY (dive_id, dive_type)
);

CREATE TABLE IF NOT EXISTS deep_dive_stages (
    dive_id         INTEGER NOT NULL REFERENCES deep_dives(dive_id) ON DELETE CASCADE,
    dive_type       TEXT NOT NULL,
    stage_id        INTEGER NOT NULL,
    primary_obj     TEXT,
    secondary_obj   TEXT,
    anomaly         TEXT,
    warning         TEXT,
    PRIMARY KEY (dive_id, dive_type, stage_id)
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn
