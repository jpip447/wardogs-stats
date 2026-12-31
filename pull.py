#!/usr/bin/env python3
"""Daily WARDOGS stats pull.

Fetches, from the free WARDOGS Tracker Stats API (no key):
  * GET /api/v1/status                      game status + players online (+ 24h hourly)
  * GET /api/v1/leaderboard?sort=...        global leaderboard, every page, for each
                                            sort: level, xp, cash, gold, unlocks
  * GET /api/v1/players/{steamId}           role levels (optional, --roles N)
and from Steam's public Web API (no key):
  * ISteamUserStats/GetNumberOfCurrentPlayers?appid=1867240

Writes one timestamped snapshot into SQLite (data/wardogs.db).

Idempotent: a snapshot is keyed by its UTC date by default, so re-running on the
same day replaces that day's snapshot instead of adding a duplicate. Use
--snapshot-key to store extra snapshots (e.g. for testing) on the same day.

Data from WARDOGS Tracker (https://wardogstracker.gg).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
TRACKER_BASE = "https://wardogstracker.gg/api/v1"
STEAM_PLAYERS_URL = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/"
STEAM_APPID = 1867240  # WARDOGS (BULKHEAD / Team17)
LEADERBOARD_SORTS = ["level", "xp", "cash", "gold", "unlocks"]
SORT_VALUE_FIELD = {
    "level": "wardogLevel",
    "xp": "careerXp",
    "cash": "cash",
    "gold": "gold",
    "unlocks": "unlocks",
}
ROLES = ["assault", "medic", "recon", "support", "driver", "pilot"]
PAGE_SIZE = 100  # API maximum
USER_AGENT = "wardogs-stats-newsletter/0.1 (+daily snapshot; contact via GitHub repo)"

log = logging.getLogger("wardogs.pull")


class FetchError(RuntimeError):
    pass


class Client:
    """Polite HTTP client: spaces requests out and retries with backoff."""

    def __init__(self, min_interval: float = 1.0, max_retries: int = 5, timeout: float = 30.0):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.timeout = timeout
        self._last = 0.0
        self.request_count = 0

    def _throttle(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def get_json(self, url: str, params: dict | None = None, allow_404: bool = False):
        """Return parsed JSON, or None on 404 when allow_404. Raises FetchError otherwise."""
        attempt = 0
        while True:
            attempt += 1
            self._throttle()
            self.request_count += 1
            retry_after = None
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as e:
                err = f"network error: {e}"
            else:
                if r.status_code == 200:
                    try:
                        return r.json()
                    except ValueError as e:
                        err = f"invalid JSON: {e}"
                elif r.status_code == 404 and allow_404:
                    return None
                elif r.status_code == 429 or r.status_code >= 500:
                    err = f"HTTP {r.status_code}"
                    ra = r.headers.get("Retry-After")
                    if ra:
                        try:
                            retry_after = float(ra)
                        except ValueError:
                            retry_after = None
                else:
                    # 4xx other than 429: retrying won't help
                    raise FetchError(f"GET {r.url} -> HTTP {r.status_code}: {r.text[:200]}")
            if attempt > self.max_retries:
                raise FetchError(f"GET {url} failed after {attempt} attempts: {err}")
            delay = retry_after if retry_after is not None else min(60.0, 2.0 ** attempt)
            log.warning("%s for %s (attempt %d/%d); retrying in %.1fs",
                        err, url, attempt, self.max_retries + 1, delay)
            time.sleep(delay)


# ---------------------------------------------------------------- fetching

def fetch_status(c: Client) -> dict:
    d = c.get_json(f"{TRACKER_BASE}/status")
    if not isinstance(d, dict) or "servers" not in d:
        raise FetchError(f"unexpected /status shape: {str(d)[:200]}")
    log.info("status: overall=%s players=%s officialServers=%s usualPlayers=%s",
             d.get("overall"), d["servers"].get("players"),
             d["servers"].get("officialServers"), d["servers"].get("usualPlayers"))
    return d


def fetch_leaderboard(c: Client, sort: str) -> tuple[int, list[dict]]:
    rows: list[dict] = []
    offset = 0
    total = None
    while True:
        d = c.get_json(f"{TRACKER_BASE}/leaderboard",
                       params={"sort": sort, "limit": PAGE_SIZE, "offset": offset})
        if not isinstance(d, dict) or not isinstance(d.get("players"), list):
            raise FetchError(f"unexpected leaderboard shape for sort={sort}: {str(d)[:200]}")
        if total is None:
            total = int(d.get("total") or 0)
        page = d["players"]
        rows.extend(page)
        offset += PAGE_SIZE
        if not page or offset >= total or offset > 10000:
            break
    # de-duplicate by steamId in case the board shifted between pages
    seen, dedup = set(), []
    for p in rows:
        sid = str(p.get("steamId"))
        if sid in seen:
            continue
        seen.add(sid)
        dedup.append(p)
    if len(dedup) != len(rows):
        log.warning("leaderboard sort=%s: dropped %d duplicate rows (board shifted while paging?)",
                    sort, len(rows) - len(dedup))
    if total is not None and len(dedup) != total:
        log.warning("leaderboard sort=%s: got %d rows but total=%d", sort, len(dedup), total)
    log.info("leaderboard sort=%s: %d rows (total=%s)", sort, len(dedup), total)
    return total or 0, dedup


def fetch_steam_players(c: Client) -> tuple[int | None, int | None]:
    d = c.get_json(STEAM_PLAYERS_URL, params={"appid": STEAM_APPID})
    resp = (d or {}).get("response", {})
    log.info("steam: player_count=%s result=%s", resp.get("player_count"), resp.get("result"))
    return resp.get("player_count"), resp.get("result")


def fetch_roles(c: Client, steam_ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    missing = 0
    for i, sid in enumerate(steam_ids, 1):
        d = c.get_json(f"{TRACKER_BASE}/players/{sid}", allow_404=True)
        if d is None:
            missing += 1
            continue
        out[sid] = d.get("player") or {}
        if i % 50 == 0:
            log.info("roles: fetched %d/%d player profiles", i, len(steam_ids))
    log.info("roles: %d profiles fetched, %d not public/404", len(out), missing)
    return out


# ---------------------------------------------------------------- storage

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id          INTEGER PRIMARY KEY,
    snapshot_key         TEXT NOT NULL UNIQUE,   -- default: UTC date YYYY-MM-DD
    captured_at          TEXT NOT NULL,          -- UTC ISO-8601 of this pull
    tracker_overall      TEXT,
    tracker_players      INTEGER,                -- status.servers.players (in game now, all platforms the tracker sees)
    official_servers     INTEGER,
    usual_players        INTEGER,
    servers_health       TEXT,
    login_health         TEXT,
    login_latency_ms     INTEGER,
    status_checked_at    TEXT,
    steam_appid          INTEGER,
    steam_players        INTEGER,                -- Steam concurrent players
    steam_result         INTEGER,
    leaderboard_total    INTEGER,                -- players on the tracker leaderboard
    roles_mode           TEXT,
    request_count        INTEGER,
    notes                TEXT
);

CREATE TABLE IF NOT EXISTS status_hourly (
    snapshot_id  INTEGER NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    hours_ago    INTEGER NOT NULL,               -- 0 = most recent hour, 23 = oldest
    players      INTEGER,
    PRIMARY KEY (snapshot_id, hours_ago)
);

CREATE TABLE IF NOT EXISTS leaderboard_entries (
    snapshot_id   INTEGER NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    category      TEXT NOT NULL,                 -- level | xp | cash | gold | unlocks
    player_id     TEXT NOT NULL,                 -- SteamID64
    rank          INTEGER NOT NULL,
    value         REAL,                          -- the metric this category is sorted by
    name          TEXT,
    wardog_level  INTEGER,
    career_xp     INTEGER,
    cash          INTEGER,
    gold          INTEGER,
    unlocks       INTEGER,
    synced_at     TEXT,
    PRIMARY KEY (snapshot_id, category, player_id)
);
CREATE INDEX IF NOT EXISTS idx_lb_cat_rank ON leaderboard_entries(category, snapshot_id, rank);
CREATE INDEX IF NOT EXISTS idx_lb_player ON leaderboard_entries(player_id);

CREATE TABLE IF NOT EXISTS players (
    player_id    TEXT PRIMARY KEY,
    name         TEXT,
    first_seen   TEXT,
    last_seen    TEXT
);

CREATE TABLE IF NOT EXISTS player_roles (
    snapshot_id  INTEGER NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    player_id    TEXT NOT NULL,
    role         TEXT NOT NULL,                  -- assault | medic | recon | support | driver | pilot
    level        INTEGER,
    xp           INTEGER,
    PRIMARY KEY (snapshot_id, player_id, role)
);

CREATE TABLE IF NOT EXISTS player_profiles (
    snapshot_id         INTEGER NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    player_id           TEXT NOT NULL,
    leaderboard_rank    INTEGER,
    leaderboard_players INTEGER,
    achievements        INTEGER,
    clan_tag            TEXT,
    clan_name           TEXT,
    avatar_frame        TEXT,
    synced_at           TEXT,
    PRIMARY KEY (snapshot_id, player_id)
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def store(conn: sqlite3.Connection, key: str, captured_at: str, status: dict,
          boards: dict[str, tuple[int, list[dict]]], steam: tuple, roles: dict[str, dict] | None,
          roles_mode: str, request_count: int) -> int:
    srv = status.get("servers") or {}
    login = status.get("login") or {}
    lb_total = max((t for t, _ in boards.values()), default=None)
    with conn:  # one transaction: replace-or-insert atomically
        old = conn.execute("SELECT snapshot_id FROM snapshots WHERE snapshot_key = ?", (key,)).fetchone()
        if old:
            log.info("snapshot_key %s already exists (id %d); replacing it", key, old[0])
            conn.execute("DELETE FROM snapshots WHERE snapshot_id = ?", (old[0],))  # cascades
        cur = conn.execute(
            """INSERT INTO snapshots (snapshot_key, captured_at, tracker_overall, tracker_players,
               official_servers, usual_players, servers_health, login_health, login_latency_ms,
               status_checked_at, steam_appid, steam_players, steam_result, leaderboard_total,
               roles_mode, request_count, notes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (key, captured_at, status.get("overall"), srv.get("players"), srv.get("officialServers"),
             srv.get("usualPlayers"), srv.get("health"), login.get("health"), login.get("latencyMs"),
             srv.get("checkedAt"), STEAM_APPID, steam[0], steam[1], lb_total, roles_mode,
             request_count, None))
        sid = cur.lastrowid
        hourly = status.get("playersHourly") or []
        n = len(hourly)
        conn.executemany("INSERT INTO status_hourly VALUES (?,?,?)",
                         [(sid, n - 1 - i, v) for i, v in enumerate(hourly)])  # list is oldest first
        for cat, (_, rows) in boards.items():
            field = SORT_VALUE_FIELD[cat]
            conn.executemany(
                """INSERT INTO leaderboard_entries (snapshot_id, category, player_id, rank, value, name,
                   wardog_level, career_xp, cash, gold, unlocks, synced_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                [(sid, cat, str(p.get("steamId")), p.get("rank"), p.get(field), p.get("name"),
                  p.get("wardogLevel"), p.get("careerXp"), p.get("cash"), p.get("gold"),
                  p.get("unlocks"), p.get("syncedAt")) for p in rows])
            conn.executemany(
                """INSERT INTO players (player_id, name, first_seen, last_seen) VALUES (?,?,?,?)
                   ON CONFLICT(player_id) DO UPDATE SET
                     name = COALESCE(excluded.name, players.name),
                     last_seen = excluded.last_seen""",
                [(str(p.get("steamId")), p.get("name"), captured_at, captured_at) for p in rows])
        if roles:
            for pid, prof in roles.items():
                st = prof.get("stats") or {}
                clan = prof.get("clan") or {}
                conn.execute(
                    """INSERT OR REPLACE INTO player_profiles VALUES (?,?,?,?,?,?,?,?,?)""",
                    (sid, pid, prof.get("leaderboardRank"), prof.get("leaderboardPlayers"),
                     prof.get("achievements"), clan.get("tag"), clan.get("name"),
                     prof.get("avatarFrame"), st.get("syncedAt")))
                for role, rv in (st.get("roles") or {}).items():
                    rv = rv or {}
                    conn.execute("INSERT OR REPLACE INTO player_roles VALUES (?,?,?,?,?)",
                                 (sid, pid, role, rv.get("level"), rv.get("xp")))
    return sid


# ---------------------------------------------------------------- main

def parse_roles(v: str) -> int | None:
    if v.lower() == "all":
        return -1
    n = int(v)
    if n < 0:
        raise argparse.ArgumentTypeError("--roles must be 0, a positive number, or 'all'")
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(ROOT / "data" / "wardogs.db"))
    ap.add_argument("--snapshot-key", default=None,
                    help="idempotency key (default: today's UTC date, so one snapshot per day)")
    ap.add_argument("--roles", type=parse_roles, default=100,
                    help="fetch role levels for the top N players by level (default 100), 'all', or 0 to skip")
    ap.add_argument("--min-interval", type=float, default=1.0,
                    help="minimum seconds between HTTP requests (default 1.0 => <=60 req/min, limit is 120)")
    ap.add_argument("--sorts", default=",".join(LEADERBOARD_SORTS))
    ap.add_argument("--log-file", default=str(ROOT / "logs" / "pull.log"))
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if a.log_file:
        Path(a.log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(a.log_file))
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    captured_at = now.isoformat().replace("+00:00", "Z")
    key = a.snapshot_key or now.strftime("%Y-%m-%d")
    sorts = [s.strip() for s in a.sorts.split(",") if s.strip()]
    bad = [s for s in sorts if s not in LEADERBOARD_SORTS]
    if bad:
        log.error("unknown sort(s) %s; valid: %s", bad, LEADERBOARD_SORTS)
        return 2

    log.info("=== pull start: snapshot_key=%s captured_at=%s db=%s", key, captured_at, a.db)
    c = Client(min_interval=a.min_interval)
    notes = []
    try:
        status = fetch_status(c)
        boards = {s: fetch_leaderboard(c, s) for s in sorts}
    except FetchError as e:
        log.error("tracker fetch failed, nothing written: %s", e)
        return 1

    try:
        steam = fetch_steam_players(c)
    except FetchError as e:
        log.warning("steam player count failed; storing NULL: %s", e)
        steam = (None, None)
        notes.append("steam failed")

    roles = None
    roles_mode = "none"
    if a.roles != 0:
        level_rows = (boards.get("level") or next(iter(boards.values())))[1]
        ids = [str(p["steamId"]) for p in sorted(level_rows, key=lambda p: p.get("rank") or 10**9)]
        if a.roles != -1:
            ids = ids[: a.roles]
        roles_mode = "all" if a.roles == -1 else f"top{a.roles}"
        log.info("roles: fetching %d player profiles (%s)", len(ids), roles_mode)
        try:
            roles = fetch_roles(c, ids)
        except FetchError as e:
            log.warning("role fetch failed partway; storing snapshot without roles: %s", e)
            roles = None
            notes.append("roles failed")

    conn = connect(Path(a.db))
    try:
        sid = store(conn, key, captured_at, status, boards, steam, roles, roles_mode, c.request_count)
        if notes:
            conn.execute("UPDATE snapshots SET notes = ? WHERE snapshot_id = ?", (", ".join(notes), sid))
            conn.commit()
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t} WHERE snapshot_id = ?", (sid,)).fetchone()[0]
                  for t in ["status_hourly", "leaderboard_entries", "player_roles", "player_profiles"]}
        total_snaps = conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
    finally:
        conn.close()
    log.info("stored snapshot_id=%d key=%s: %s; snapshots in db=%d; http requests=%d",
             sid, key, counts, total_snaps, c.request_count)
    log.info("=== pull done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
