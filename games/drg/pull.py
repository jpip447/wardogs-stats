#!/usr/bin/env python3
"""Daily Deep Rock Galactic snapshot, plus the weekly Deep Dive record.

Steam (no key):
  * ISteamUserStats/GetNumberOfCurrentPlayers
  * ISteamUserStats/GetGlobalAchievementPercentagesForApp
  * ISteamNews/GetNewsForApp (steam_community_announcements only)
  * readable achievement names from steamcommunity.com/achievements/548430

Deep Dives:
  * https://drgapi.com/v1/deepdives
  * fallback GitHub JSON, optional hoxxes-briefing cross-check
  * Ghost Ship seed check at https://drg.ghostship.dk/events/deepdive

Writes data/drg.db. Does not use wiki text or store patch-note bodies.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
sys.path.insert(0, str(ROOT))

from db import connect  # noqa: E402
from deepdives import (  # noqa: E402
    current_reset,
    fetch_rotation,
    iso_z,
    seeds_of,
    validate,
    wait_deadline,
)
from fetch import Client, FetchError  # noqa: E402
from steam import (  # noqa: E402
    STEAM_APPID,
    fetch_achievement_names,
    fetch_achievement_percents,
    fetch_news,
    fetch_players,
)

log = logging.getLogger("drg.pull")

EXIT_STALE = 3


def previous_seeds(conn, start_time: str | None) -> tuple[int | None, int | None] | None:
    if start_time:
        row = conn.execute(
            """SELECT dive_id FROM deep_dives
               WHERE start_time < ? AND validated = 1
               ORDER BY start_time DESC LIMIT 1""",
            (start_time,),
        ).fetchone()
    else:
        row = conn.execute(
            """SELECT dive_id FROM deep_dives WHERE validated = 1
               ORDER BY start_time DESC LIMIT 1"""
        ).fetchone()
    if not row:
        return None
    variants = conn.execute(
        "SELECT dive_type, seed FROM deep_dive_variants WHERE dive_id = ?",
        (row["dive_id"],),
    ).fetchall()
    seeds = {v["dive_type"]: v["seed"] for v in variants}
    return seeds.get("Deep Dive"), seeds.get("Elite Deep Dive")


def store_snapshot(conn, key: str, captured_at: str, steam: tuple, achievements: list[dict],
                   request_count: int, notes: list[str]) -> int:
    with conn:
        old = conn.execute("SELECT snapshot_id FROM snapshots WHERE snapshot_key = ?", (key,)).fetchone()
        if old:
            log.info("snapshot_key %s already exists (id %d); replacing it", key, old[0])
            conn.execute("DELETE FROM snapshots WHERE snapshot_id = ?", (old[0],))
        cur = conn.execute(
            """INSERT INTO snapshots (snapshot_key, captured_at, steam_appid, steam_players,
               steam_result, request_count, notes) VALUES (?,?,?,?,?,?,?)""",
            (key, captured_at, STEAM_APPID, steam[0], steam[1], request_count,
             "; ".join(notes) if notes else None),
        )
        sid = cur.lastrowid
        conn.executemany(
            "INSERT INTO achievements (snapshot_id, api_name, display_name, percent) VALUES (?,?,?,?)",
            [(sid, a["api_name"], a.get("display_name"), a.get("percent")) for a in achievements],
        )
    return sid


def store_news(conn, items: list[dict], captured_at: str) -> int:
    new = 0
    with conn:
        for item in items:
            existing = conn.execute("SELECT gid FROM news WHERE gid = ?", (item["gid"],)).fetchone()
            if existing:
                continue
            conn.execute(
                """INSERT INTO news (gid, title, url, author, published_at, feed, first_seen)
                   VALUES (?,?,?,?,?,?,?)""",
                (item["gid"], item["title"], item.get("url"), item.get("author"),
                 item.get("published_at"), item.get("feed"), captured_at),
            )
            new += 1
            log.info("new official news: %s", item["title"])
    return new


def store_dives(conn, data: dict, ghost: dict | None, captured_at: str, validated: bool, notes: list[str]) -> int:
    start = data.get("startTime")
    with conn:
        old = conn.execute("SELECT dive_id FROM deep_dives WHERE start_time = ?", (start,)).fetchone()
        if old:
            conn.execute("DELETE FROM deep_dives WHERE dive_id = ?", (old[0],))
        cur = conn.execute(
            """INSERT INTO deep_dives (start_time, end_time, captured_at, source, ghost_seed,
               ghost_seed_v2, ghost_expires, validated, notes)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (start, data.get("endTime"), captured_at, data.get("source"),
             None if not ghost else ghost.get("Seed"),
             None if not ghost else ghost.get("SeedV2"),
             None if not ghost else ghost.get("ExpirationTime"),
             1 if validated else 0,
             "; ".join(notes) if notes else None),
        )
        dive_id = cur.lastrowid
        for variant in data.get("variants") or []:
            conn.execute(
                """INSERT INTO deep_dive_variants (dive_id, dive_type, name, biome, seed)
                   VALUES (?,?,?,?,?)""",
                (dive_id, variant.get("type"), variant.get("name"), variant.get("biome"), variant.get("seed")),
            )
            for stage in variant.get("stages") or []:
                conn.execute(
                    """INSERT INTO deep_dive_stages (dive_id, dive_type, stage_id, primary_obj,
                       secondary_obj, anomaly, warning) VALUES (?,?,?,?,?,?,?)""",
                    (dive_id, variant.get("type"), stage.get("id"), stage.get("primary"),
                     stage.get("secondary"), stage.get("anomaly"), stage.get("warning")),
                )
    return dive_id


def pull_daily(conn, client: Client, key: str, captured_at: str) -> list[str]:
    notes: list[str] = []
    try:
        steam = fetch_players(client)
    except FetchError as e:
        log.warning("steam player count failed: %s", e)
        steam = (None, None)
        notes.append("steam players failed")

    names: dict[str, str] = {}
    try:
        names = fetch_achievement_names(client)
    except FetchError as e:
        log.warning("achievement names failed: %s", e)
        notes.append("achievement names failed")

    achievements: list[dict] = []
    try:
        for row in fetch_achievement_percents(client):
            achievements.append({
                "api_name": row["api_name"],
                "display_name": names.get(row["api_name"]),
                "percent": row["percent"],
            })
    except FetchError as e:
        log.warning("achievement percents failed: %s", e)
        notes.append("achievement percents failed")

    store_snapshot(conn, key, captured_at, steam, achievements, client.request_count, notes)

    try:
        news = fetch_news(client)
        added = store_news(conn, news, captured_at)
        log.info("news: %d new official announcements stored", added)
    except FetchError as e:
        log.warning("news fetch failed: %s", e)
        notes.append("news failed")
    return notes


def pull_dives(conn, client: Client, captured_at: str, require_fresh: bool) -> tuple[bool, list[str]]:
    data, ghost, notes = fetch_rotation(client)
    prev = previous_seeds(conn, data.get("startTime"))
    ok, reasons = validate(data, ghost, prev)
    notes.extend(reasons)
    if ok:
        store_dives(conn, data, ghost, captured_at, True, notes)
        normal, elite = seeds_of(data)
        log.info("stored fresh Deep Dives start=%s seeds=%s/%s", data.get("startTime"), normal, elite)
        return True, notes
    log.warning("Deep Dive data is not fresh: %s", "; ".join(reasons) or "unknown")
    if require_fresh:
        return False, notes
    # Keep a stale row only when nothing validated exists for this window.
    existing = conn.execute(
        "SELECT validated FROM deep_dives WHERE start_time = ?",
        (data.get("startTime"),),
    ).fetchone()
    if existing and existing["validated"]:
        log.info("keeping previously validated Deep Dive row for %s", data.get("startTime"))
    else:
        store_dives(conn, data, ghost, captured_at, False, notes)
    return False, notes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(REPO / "data" / "drg.db"))
    ap.add_argument("--snapshot-key", default=None, help="idempotency key (default: UTC date)")
    ap.add_argument("--min-interval", type=float, default=1.0)
    ap.add_argument("--daily", action="store_true", help="store Steam players, achievements, and news")
    ap.add_argument("--deep-dive", action="store_true", help="fetch and validate this week's Deep Dives")
    ap.add_argument("--require-fresh", action="store_true",
                    help="exit 3 when Deep Dive data is stale")
    ap.add_argument("--allow-stale-wait", action="store_true",
                    help="if stale and still before Friday 12:00 UTC, exit 0 so an hourly job can retry")
    ap.add_argument("--log-file", default=str(REPO / "logs" / "drg-pull.log"))
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)

    if not a.daily and not a.deep_dive:
        a.daily = True
        a.deep_dive = True

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if a.log_file:
        Path(a.log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(a.log_file))
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    captured_at = iso_z(now)
    key = a.snapshot_key or now.strftime("%Y-%m-%d")
    log.info("=== drg pull start key=%s captured_at=%s db=%s", key, captured_at, a.db)

    conn = connect(Path(a.db))
    client = Client(min_interval=a.min_interval)
    fresh = True
    try:
        if a.daily:
            pull_daily(conn, client, key, captured_at)
        if a.deep_dive:
            try:
                fresh, notes = pull_dives(conn, client, captured_at, a.require_fresh)
            except FetchError as e:
                log.error("Deep Dive fetch failed: %s", e)
                fresh = False
                notes = [str(e)]
            if a.require_fresh and not fresh:
                deadline = wait_deadline(now)
                if a.allow_stale_wait and now < deadline:
                    log.info("waiting for fresh Deep Dive data until %s; notes=%s", iso_z(deadline), notes)
                    return 0
                log.error("Deep Dive data failed freshness checks")
                return EXIT_STALE
    finally:
        conn.close()
    log.info("=== drg pull done requests=%d reset=%s", client.request_count, iso_z(current_reset(now)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
