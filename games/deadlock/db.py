"""SQLite schema for Deadlock daily snapshots."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id              INTEGER PRIMARY KEY,
    snapshot_key             TEXT NOT NULL UNIQUE,
    captured_at              TEXT NOT NULL,
    window_start             INTEGER NOT NULL,
    window_end               INTEGER NOT NULL,
    prev_window_start        INTEGER,
    prev_window_end          INTEGER,
    client_version           INTEGER,
    client_version_date      TEXT,
    matches_7d               INTEGER,
    unique_players_7d        INTEGER,
    avg_match_duration_s     REAL,
    fetched_matches_per_day  INTEGER,
    watch_tab_matches        INTEGER,
    steam_players            INTEGER,
    steam_players_source     TEXT,
    steam_players_note       TEXT,
    request_count            INTEGER,
    notes                    TEXT
);

CREATE TABLE IF NOT EXISTS heroes (
    hero_id            INTEGER PRIMARY KEY,
    name               TEXT,
    player_selectable  INTEGER,
    disabled           INTEGER
);

CREATE TABLE IF NOT EXISTS items (
    item_id     INTEGER PRIMARY KEY,
    name        TEXT,
    type        TEXT,
    slot        TEXT,
    tier        INTEGER,
    cost        INTEGER,
    shopable    INTEGER
);

CREATE TABLE IF NOT EXISTS ranks (
    tier  INTEGER PRIMARY KEY,
    name  TEXT
);

CREATE TABLE IF NOT EXISTS hero_stats (
    snapshot_id                       INTEGER NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    window                            TEXT NOT NULL,          -- 7d | prev_7d
    badge_bucket                      INTEGER NOT NULL,       -- -1 = all ranks; else avg_badge
    hero_id                           INTEGER NOT NULL,
    wins                              INTEGER,
    losses                            INTEGER,
    matches                           INTEGER,
    matches_per_bucket                INTEGER,
    bucket_matches_since_first_day    INTEGER,
    win_rate                          REAL,
    pick_rate                         REAL,
    PRIMARY KEY (snapshot_id, window, badge_bucket, hero_id)
);

CREATE TABLE IF NOT EXISTS item_stats (
    snapshot_id     INTEGER NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    item_id         INTEGER NOT NULL,
    wins            INTEGER,
    losses          INTEGER,
    matches         INTEGER,
    players         INTEGER,
    avg_buy_time_s  REAL,
    sold            INTEGER,
    win_rate        REAL,
    PRIMARY KEY (snapshot_id, item_id)
);

CREATE TABLE IF NOT EXISTS build_stats (
    snapshot_id     INTEGER NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    hero_id         INTEGER NOT NULL,
    hero_build_id   INTEGER NOT NULL,
    wins            INTEGER,
    losses          INTEGER,
    matches         INTEGER,
    players         INTEGER,
    win_rate        REAL,
    name            TEXT,
    weekly_favorites INTEGER,
    favorites       INTEGER,
    PRIMARY KEY (snapshot_id, hero_id, hero_build_id)
);

CREATE TABLE IF NOT EXISTS patch_posts (
    gid           TEXT PRIMARY KEY,
    title         TEXT,
    published_at  INTEGER,
    url           TEXT,
    author        TEXT,
    feed          TEXT,
    contents      TEXT,
    first_seen_at TEXT,
    last_seen_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_hero_stats_window
    ON hero_stats(snapshot_id, window, badge_bucket);
CREATE INDEX IF NOT EXISTS idx_item_stats_wr
    ON item_stats(snapshot_id, win_rate);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn
