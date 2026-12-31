#!/usr/bin/env python3
"""Daily Deadlock stats pull.

Fetches, from the community Deadlock API (https://api.deadlock-api.com, no key):
  * hero stats for the last 7 days, overall and by average rank badge
  * hero stats for the previous 7 days (week-over-week baseline)
  * item stats for the last 7 days
  * hero build performance and weekly-favorite published builds
  * hero / item / rank names
  * match volume from game-stats and /v1/info
and from Steam (no key):
  * ISteamNews/GetNewsForApp for app 1422450, deduped by gid

Steam's GetNumberOfCurrentPlayers returns 404 for Deadlock. Concurrent players
are optional and come from OpenSteamDB's public JSON when that request works.

Writes one snapshot into SQLite (data/deadlock.db). The default snapshot key is
the UTC date, so a same-day re-run replaces that day's rows.

Data from deadlock-api.com. Unofficial fan content, not affiliated with Valve.
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
sys.path.insert(0, str(ROOT))

from client import Client, FetchError  # noqa: E402
from db import connect  # noqa: E402
from metrics import hour_floor, match_count_from_slots, pick_rate, win_rate  # noqa: E402

API = "https://api.deadlock-api.com"
STEAM_NEWS = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
STEAM_PLAYERS = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/"
OPENSTEAM_SERIES = "https://opensteamdb.com/api/apps/1422450/series"
STEAM_APPID = 1422450
WINDOW_DAYS = 7

log = logging.getLogger("deadlock.pull")


def _window(now_ts: int) -> tuple[int, int, int, int]:
    end = hour_floor(now_ts)
    start = end - WINDOW_DAYS * 86400
    prev_end = start
    prev_start = prev_end - WINDOW_DAYS * 86400
    return start, end, prev_start, prev_end


def fetch_catalogs(c: Client) -> tuple[list[dict], list[dict], list[dict]]:
    heroes = c.get_json(f"{API}/v1/assets/heroes", {"only_active": "true", "language": "english"})
    items = c.get_json(f"{API}/v1/assets/items", {"language": "english"})
    ranks = c.get_json(f"{API}/v1/assets/ranks", {"language": "english"})
    if not isinstance(heroes, list) or not isinstance(items, list) or not isinstance(ranks, list):
        raise FetchError("unexpected catalog shape")
    log.info("catalogs: heroes=%d items=%d ranks=%d", len(heroes), len(items), len(ranks))
    return heroes, items, ranks


def fetch_hero_stats(c: Client, start: int, end: int, bucket: str) -> list[dict]:
    rows = c.get_json(
        f"{API}/v1/analytics/hero-stats",
        {
            "bucket": bucket,
            "min_unix_timestamp": start,
            "max_unix_timestamp": end,
            "game_mode": "normal",
            "match_mode": "ranked,unranked",
        },
    )
    if not isinstance(rows, list):
        raise FetchError(f"unexpected hero-stats shape for bucket={bucket}")
    log.info("hero-stats bucket=%s window=%s..%s rows=%d", bucket, start, end, len(rows))
    return rows


def fetch_item_stats(c: Client, start: int, end: int) -> list[dict]:
    rows = c.get_json(
        f"{API}/v1/analytics/item-stats",
        {
            "bucket": "no_bucket",
            "min_unix_timestamp": start,
            "max_unix_timestamp": end,
            "game_mode": "normal",
            "match_mode": "ranked,unranked",
            "min_matches": 500,
        },
    )
    if not isinstance(rows, list):
        raise FetchError("unexpected item-stats shape")
    log.info("item-stats rows=%d", len(rows))
    return rows


def fetch_build_stats(c: Client, start: int, end: int) -> list[dict]:
    rows = c.get_json(
        f"{API}/v1/analytics/hero-build-stats",
        {
            "min_unix_timestamp": start,
            "max_unix_timestamp": end,
            "min_matches": 40,
            "game_mode": "normal",
            "match_mode": "ranked,unranked",
        },
    )
    if not isinstance(rows, list):
        raise FetchError("unexpected hero-build-stats shape")
    log.info("hero-build-stats rows=%d", len(rows))
    return rows


def fetch_published_builds(c: Client) -> list[dict]:
    rows = c.get_json(
        f"{API}/v1/builds",
        {
            "sort_by": "weekly_favorites",
            "sort_direction": "desc",
            "limit": 40,
            "only_latest": "true",
        },
    )
    if not isinstance(rows, list):
        raise FetchError("unexpected builds shape")
    log.info("published builds rows=%d", len(rows))
    return rows


def fetch_activity(c: Client, start: int, end: int) -> dict:
    out: dict = {}
    try:
        stats = c.get_json(
            f"{API}/v1/analytics/game-stats",
            {"min_unix_timestamp": start, "max_unix_timestamp": end},
        )
        if isinstance(stats, list) and stats:
            row = stats[0]
            out["matches_7d"] = row.get("total_matches")
            out["unique_players_7d"] = row.get("total_players")
            out["avg_match_duration_s"] = row.get("avg_duration_s")
            log.info(
                "game-stats matches=%s players=%s avg_duration=%.0fs",
                out["matches_7d"],
                out["unique_players_7d"],
                out["avg_match_duration_s"] or 0,
            )
    except FetchError as e:
        log.warning("game-stats failed: %s", e)

    try:
        info = c.get_json(f"{API}/v1/info")
        if isinstance(info, dict):
            out["fetched_matches_per_day"] = info.get("fetched_matches_per_day")
            log.info("api fetched_matches_per_day=%s", out["fetched_matches_per_day"])
    except FetchError as e:
        log.warning("info failed: %s", e)

    try:
        steam_info = c.get_json(f"{API}/v1/assets/steam-info")
        if isinstance(steam_info, dict):
            out["client_version"] = steam_info.get("client_version")
            out["client_version_date"] = steam_info.get("version_datetime")
            log.info("client_version=%s date=%s", out["client_version"], out["client_version_date"])
    except FetchError as e:
        log.warning("steam-info failed: %s", e)

    try:
        active = c.get_json(f"{API}/v1/matches/active")
        if isinstance(active, list):
            out["watch_tab_matches"] = len(active)
            log.info("watch-tab active matches=%d (top 200 cap)", len(active))
    except FetchError as e:
        log.warning("active matches failed: %s", e)
    return out


def fetch_steam_players(c: Client) -> tuple[int | None, str | None, str]:
    """Official Steam count is unavailable; try OpenSteamDB's public series."""
    official = c.get_json(STEAM_PLAYERS, {"appid": STEAM_APPID}, allow_404=True)
    if official is None:
        log.info("Steam GetNumberOfCurrentPlayers returned 404 for app %d", STEAM_APPID)
    elif isinstance(official, dict):
        count = (official.get("response") or {}).get("player_count")
        if count is not None:
            return int(count), "steam", "Steam GetNumberOfCurrentPlayers"

    try:
        series = c.get_json(OPENSTEAM_SERIES, {"range": "48h"})
    except FetchError as e:
        note = (
            "Steam GetNumberOfCurrentPlayers returned 404 for Deadlock; "
            f"OpenSteamDB series failed: {e}"
        )
        log.warning(note)
        return None, None, note

    points = (series or {}).get("points") if isinstance(series, dict) else None
    if not points:
        note = "Steam player count unavailable; OpenSteamDB returned no points"
        log.warning(note)
        return None, None, note
    last = None
    for pt in reversed(points):
        val = pt.get("avg")
        if val is None:
            val = pt.get("peak")
        if val is not None:
            last = int(val)
            break
    if last is None:
        note = "Steam player count unavailable; OpenSteamDB points were empty"
        return None, None, note
    note = (
        "Unofficial concurrent players from OpenSteamDB public JSON. "
        "Valve's GetNumberOfCurrentPlayers returns 404 for Deadlock."
    )
    log.info("opensteamdb concurrent players=%d", last)
    return last, "opensteamdb", note


def fetch_steam_news(c: Client) -> list[dict]:
    data = c.get_json(
        STEAM_NEWS,
        {
            "appid": STEAM_APPID,
            "count": 10,
            "feeds": "steam_community_announcements",
        },
    )
    items = ((data or {}).get("appnews") or {}).get("newsitems") or []
    log.info("steam news items=%d", len(items))
    return items


def _hero_rows(snapshot_id: int, window: str, rows: list[dict], match_count: float | None, badge: bool):
    out = []
    for r in rows:
        matches = r.get("matches") or 0
        slots = r.get("bucket_matches_since_first_day") or r.get("matches_per_bucket")
        denom = match_count if (not badge and match_count) else match_count_from_slots(slots)
        badge_bucket = int(r.get("bucket") or 0) if badge else -1
        out.append(
            (
                snapshot_id,
                window,
                badge_bucket,
                r.get("hero_id"),
                r.get("wins"),
                r.get("losses"),
                matches,
                r.get("matches_per_bucket"),
                r.get("bucket_matches_since_first_day"),
                win_rate(r.get("wins"), matches),
                pick_rate(matches, denom),
            )
        )
    return out


def store(
    conn,
    key: str,
    captured_at: str,
    windows: tuple[int, int, int, int],
    catalogs: tuple[list[dict], list[dict], list[dict]],
    hero_now: list[dict],
    hero_prev: list[dict],
    hero_badge: list[dict],
    items: list[dict],
    build_stats: list[dict],
    published: list[dict],
    activity: dict,
    steam_players: tuple[int | None, str | None, str],
    news: list[dict],
    request_count: int,
    notes: list[str],
) -> int:
    start, end, prev_start, prev_end = windows
    heroes, item_assets, ranks = catalogs
    match_count = activity.get("matches_7d")
    published_by_id = {}
    for row in published:
        hb = row.get("hero_build") or {}
        bid = hb.get("hero_build_id")
        if bid is not None:
            published_by_id[int(bid)] = row

    with conn:
        old = conn.execute("SELECT snapshot_id FROM snapshots WHERE snapshot_key = ?", (key,)).fetchone()
        if old:
            log.info("snapshot_key %s already exists (id %d); replacing it", key, old[0])
            conn.execute("DELETE FROM snapshots WHERE snapshot_id = ?", (old[0],))

        cur = conn.execute(
            """INSERT INTO snapshots (
                snapshot_key, captured_at, window_start, window_end, prev_window_start, prev_window_end,
                client_version, client_version_date, matches_7d, unique_players_7d, avg_match_duration_s,
                fetched_matches_per_day, watch_tab_matches, steam_players, steam_players_source,
                steam_players_note, request_count, notes
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                key,
                captured_at,
                start,
                end,
                prev_start,
                prev_end,
                activity.get("client_version"),
                activity.get("client_version_date"),
                activity.get("matches_7d"),
                activity.get("unique_players_7d"),
                activity.get("avg_match_duration_s"),
                activity.get("fetched_matches_per_day"),
                activity.get("watch_tab_matches"),
                steam_players[0],
                steam_players[1],
                steam_players[2],
                request_count,
                "; ".join(notes) if notes else None,
            ),
        )
        sid = cur.lastrowid

        conn.executemany(
            """INSERT INTO heroes (hero_id, name, player_selectable, disabled) VALUES (?,?,?,?)
               ON CONFLICT(hero_id) DO UPDATE SET
                 name=excluded.name,
                 player_selectable=excluded.player_selectable,
                 disabled=excluded.disabled""",
            [
                (
                    h.get("id"),
                    h.get("name"),
                    1 if h.get("player_selectable") else 0,
                    1 if h.get("disabled") else 0,
                )
                for h in heroes
                if h.get("id") is not None
            ],
        )
        conn.executemany(
            """INSERT INTO items (item_id, name, type, slot, tier, cost, shopable) VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(item_id) DO UPDATE SET
                 name=excluded.name, type=excluded.type, slot=excluded.slot,
                 tier=excluded.tier, cost=excluded.cost, shopable=excluded.shopable""",
            [
                (
                    it.get("id"),
                    it.get("name"),
                    it.get("type"),
                    it.get("item_slot_type"),
                    it.get("item_tier"),
                    it.get("cost"),
                    1 if it.get("shopable") else 0,
                )
                for it in item_assets
                if isinstance(it, dict) and it.get("id") is not None
            ],
        )
        conn.executemany(
            """INSERT INTO ranks (tier, name) VALUES (?,?)
               ON CONFLICT(tier) DO UPDATE SET name=excluded.name""",
            [(r.get("tier"), r.get("name")) for r in ranks if r.get("tier") is not None],
        )

        conn.executemany(
            """INSERT INTO hero_stats VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            _hero_rows(sid, "7d", hero_now, match_count, badge=False)
            + _hero_rows(sid, "prev_7d", hero_prev, None, badge=False)
            + _hero_rows(sid, "7d", hero_badge, match_count, badge=True),
        )
        conn.executemany(
            """INSERT INTO item_stats VALUES (?,?,?,?,?,?,?,?,?)""",
            [
                (
                    sid,
                    r.get("item_id"),
                    r.get("wins"),
                    r.get("losses"),
                    r.get("matches"),
                    r.get("players"),
                    r.get("avg_buy_time_s"),
                    r.get("sold"),
                    win_rate(r.get("wins"), r.get("matches")),
                )
                for r in items
            ],
        )

        # Keep the most-played builds overall, plus every published weekly favorite we can match.
        ranked = sorted(build_stats, key=lambda r: r.get("matches") or 0, reverse=True)
        keep: dict[tuple[int, int], dict] = {}
        for r in ranked[:80]:
            hid, bid = r.get("hero_id"), r.get("hero_build_id")
            if hid is None or bid is None:
                continue
            keep[(int(hid), int(bid))] = r
        per_hero: dict[int, int] = {}
        for r in ranked:
            hid, bid = r.get("hero_id"), r.get("hero_build_id")
            if hid is None or bid is None:
                continue
            hid = int(hid)
            per_hero[hid] = per_hero.get(hid, 0) + 1
            if per_hero[hid] <= 5:
                keep[(hid, int(bid))] = r
        stats_by_build = {
            int(r["hero_build_id"]): r
            for r in build_stats
            if r.get("hero_build_id") is not None
        }
        for bid, pub in published_by_id.items():
            hid = (pub.get("hero_build") or {}).get("hero_id")
            match = stats_by_build.get(int(bid))
            if match and match.get("hero_id") is not None:
                keep[(int(match["hero_id"]), int(bid))] = match
            elif hid is not None:
                keep[(int(hid), int(bid))] = {
                    "hero_id": int(hid),
                    "hero_build_id": int(bid),
                    "wins": None,
                    "losses": None,
                    "matches": None,
                    "players": None,
                }

        build_rows = []
        seen_builds: set[tuple[int, int]] = set()
        for r in keep.values():
            hid, bid = r.get("hero_id"), r.get("hero_build_id")
            if hid is None or bid is None:
                continue
            pair = (int(hid), int(bid))
            if pair in seen_builds:
                continue
            seen_builds.add(pair)
            pub = published_by_id.get(int(bid), {})
            hb = pub.get("hero_build") or {}
            matches = r.get("matches")
            build_rows.append(
                (
                    sid,
                    pair[0],
                    pair[1],
                    r.get("wins"),
                    r.get("losses"),
                    matches,
                    r.get("players"),
                    win_rate(r.get("wins"), matches) if matches else None,
                    hb.get("name"),
                    pub.get("num_weekly_favorites"),
                    pub.get("num_favorites"),
                )
            )
        conn.executemany("INSERT INTO build_stats VALUES (?,?,?,?,?,?,?,?,?,?,?)", build_rows)

        for post in news:
            gid = str(post.get("gid") or "")
            if not gid:
                continue
            conn.execute(
                """INSERT INTO patch_posts (
                    gid, title, published_at, url, author, feed, contents, first_seen_at, last_seen_at
                ) VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(gid) DO UPDATE SET
                    title=excluded.title,
                    published_at=excluded.published_at,
                    url=excluded.url,
                    contents=excluded.contents,
                    last_seen_at=excluded.last_seen_at""",
                (
                    gid,
                    post.get("title"),
                    post.get("date"),
                    post.get("url"),
                    post.get("author"),
                    post.get("feedlabel") or post.get("feedname"),
                    post.get("contents"),
                    captured_at,
                    captured_at,
                ),
            )
    return sid


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(REPO / "data" / "deadlock.db"))
    ap.add_argument("--snapshot-key", default=None, help="idempotency key (default: today's UTC date)")
    ap.add_argument("--min-interval", type=float, default=1.0)
    ap.add_argument("--log-file", default=str(REPO / "logs" / "deadlock-pull.log"))
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if a.log_file:
        Path(a.log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(a.log_file))
    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )

    now = datetime.now(timezone.utc).replace(microsecond=0)
    captured_at = now.isoformat().replace("+00:00", "Z")
    key = a.snapshot_key or now.strftime("%Y-%m-%d")
    windows = _window(int(now.timestamp()))
    log.info("=== deadlock pull start: snapshot_key=%s captured_at=%s db=%s", key, captured_at, a.db)

    c = Client(min_interval=a.min_interval)
    notes: list[str] = []
    try:
        catalogs = fetch_catalogs(c)
        hero_now = fetch_hero_stats(c, windows[0], windows[1], "no_bucket")
        hero_prev = fetch_hero_stats(c, windows[2], windows[3], "no_bucket")
        hero_badge = fetch_hero_stats(c, windows[0], windows[1], "avg_badge")
        items = fetch_item_stats(c, windows[0], windows[1])
        build_stats = fetch_build_stats(c, windows[0], windows[1])
        published = fetch_published_builds(c)
    except FetchError as e:
        log.error("core Deadlock API fetch failed, nothing written: %s", e)
        return 1

    activity = fetch_activity(c, windows[0], windows[1])
    steam_players = fetch_steam_players(c)
    if steam_players[0] is None:
        notes.append("steam concurrent players unavailable")

    try:
        news = fetch_steam_news(c)
    except FetchError as e:
        log.warning("steam news failed; snapshot continues without new posts: %s", e)
        news = []
        notes.append("steam news failed")

    conn = connect(Path(a.db))
    try:
        sid = store(
            conn,
            key,
            captured_at,
            windows,
            catalogs,
            hero_now,
            hero_prev,
            hero_badge,
            items,
            build_stats,
            published,
            activity,
            steam_players,
            news,
            c.request_count,
            notes,
        )
        counts = {
            t: conn.execute(f"SELECT COUNT(*) FROM {t} WHERE snapshot_id = ?", (sid,)).fetchone()[0]
            for t in ["hero_stats", "item_stats", "build_stats"]
        }
        patches = conn.execute("SELECT COUNT(*) FROM patch_posts").fetchone()[0]
        snaps = conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
    finally:
        conn.close()
    log.info(
        "stored snapshot_id=%d key=%s: %s; patch_posts=%d; snapshots=%d; http requests=%d",
        sid,
        key,
        counts,
        patches,
        snaps,
        c.request_count,
    )
    log.info("=== deadlock pull done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
