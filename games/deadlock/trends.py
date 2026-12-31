"""Trend queries over data/deadlock.db.

Week-over-week movers use the stored 7-day window versus the previous 7-day
window on the latest snapshot. Snapshot-to-snapshot comparisons turn on once
two daily snapshots exist. Short history is reported instead of invented deltas.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from db import connect

MIN_HERO_MATCHES = 20_000
MIN_ITEM_MATCHES = 80_000
MIN_BUILD_MATCHES = 200


def latest_snapshot(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM snapshots ORDER BY captured_at DESC LIMIT 1").fetchone()


def snapshot_span_days(conn: sqlite3.Connection) -> float:
    rows = conn.execute("SELECT captured_at FROM snapshots ORDER BY captured_at").fetchall()
    if len(rows) < 2:
        return 0.0
    a = datetime.fromisoformat(rows[0]["captured_at"].replace("Z", "+00:00"))
    b = datetime.fromisoformat(rows[-1]["captured_at"].replace("Z", "+00:00"))
    return max(0.0, (b - a).total_seconds() / 86400)


def hero_name(conn: sqlite3.Connection, hero_id: int) -> str:
    row = conn.execute("SELECT name FROM heroes WHERE hero_id = ?", (hero_id,)).fetchone()
    return (row["name"] if row and row["name"] else f"Hero {hero_id}")


def item_name(conn: sqlite3.Connection, item_id: int) -> str:
    row = conn.execute("SELECT name FROM items WHERE item_id = ?", (item_id,)).fetchone()
    return (row["name"] if row and row["name"] else f"Item {item_id}")


def current_heroes(conn: sqlite3.Connection, snapshot_id: int, window: str = "7d") -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT h.*, n.name AS hero_name
           FROM hero_stats h
           LEFT JOIN heroes n ON n.hero_id = h.hero_id
           WHERE h.snapshot_id = ? AND h.window = ? AND h.badge_bucket = -1
           ORDER BY h.win_rate DESC""",
        (snapshot_id, window),
    ).fetchall()


def top_winrate_heroes(conn: sqlite3.Connection, snapshot_id: int, limit: int = 8) -> list[dict]:
    rows = [
        r
        for r in current_heroes(conn, snapshot_id)
        if (r["matches"] or 0) >= MIN_HERO_MATCHES and r["win_rate"] is not None
    ]
    rows.sort(key=lambda r: r["win_rate"], reverse=True)
    return [_hero_dict(r) for r in rows[:limit]]


def top_pick_heroes(conn: sqlite3.Connection, snapshot_id: int, limit: int = 8) -> list[dict]:
    rows = [
        r
        for r in current_heroes(conn, snapshot_id)
        if (r["matches"] or 0) >= MIN_HERO_MATCHES and r["pick_rate"] is not None
    ]
    rows.sort(key=lambda r: r["pick_rate"], reverse=True)
    return [_hero_dict(r) for r in rows[:limit]]


def _hero_dict(r: sqlite3.Row) -> dict:
    return {
        "hero_id": r["hero_id"],
        "name": r["hero_name"] or f"Hero {r['hero_id']}",
        "matches": r["matches"],
        "wins": r["wins"],
        "win_rate": r["win_rate"],
        "pick_rate": r["pick_rate"],
    }


def hero_movers(conn: sqlite3.Connection, snapshot_id: int) -> dict:
    now = {r["hero_id"]: r for r in current_heroes(conn, snapshot_id, "7d")}
    prev = {r["hero_id"]: r for r in current_heroes(conn, snapshot_id, "prev_7d")}
    if not prev:
        return {
            "available": False,
            "reason": "No previous 7-day window is stored yet.",
            "win_rate": [],
            "pick_rate": [],
        }
    wr, pr = [], []
    for hid, cur in now.items():
        old = prev.get(hid)
        if not old:
            continue
        if (cur["matches"] or 0) < MIN_HERO_MATCHES or (old["matches"] or 0) < MIN_HERO_MATCHES:
            continue
        name = cur["hero_name"] or f"Hero {hid}"
        if cur["win_rate"] is not None and old["win_rate"] is not None:
            wr.append(
                {
                    "hero_id": hid,
                    "name": name,
                    "win_rate": cur["win_rate"],
                    "prev_win_rate": old["win_rate"],
                    "delta": cur["win_rate"] - old["win_rate"],
                    "matches": cur["matches"],
                }
            )
        if cur["pick_rate"] is not None and old["pick_rate"] is not None:
            pr.append(
                {
                    "hero_id": hid,
                    "name": name,
                    "pick_rate": cur["pick_rate"],
                    "prev_pick_rate": old["pick_rate"],
                    "delta": cur["pick_rate"] - old["pick_rate"],
                    "matches": cur["matches"],
                }
            )
    wr.sort(key=lambda r: r["delta"], reverse=True)
    pr.sort(key=lambda r: r["delta"], reverse=True)
    return {"available": True, "reason": None, "win_rate": wr, "pick_rate": pr}


def snapshot_hero_movers(conn: sqlite3.Connection) -> dict:
    snaps = conn.execute("SELECT snapshot_id, snapshot_key, captured_at FROM snapshots ORDER BY captured_at").fetchall()
    if len(snaps) < 2:
        return {
            "available": False,
            "reason": "Need at least two daily snapshots for snapshot-to-snapshot movers.",
            "span_days": snapshot_span_days(conn),
            "win_rate": [],
        }
    a, b = snaps[0], snaps[-1]
    left = {r["hero_id"]: r for r in current_heroes(conn, a["snapshot_id"])}
    right = {r["hero_id"]: r for r in current_heroes(conn, b["snapshot_id"])}
    rows = []
    for hid, cur in right.items():
        old = left.get(hid)
        if not old or cur["win_rate"] is None or old["win_rate"] is None:
            continue
        rows.append(
            {
                "hero_id": hid,
                "name": cur["hero_name"] or f"Hero {hid}",
                "delta": cur["win_rate"] - old["win_rate"],
                "win_rate": cur["win_rate"],
                "prev_win_rate": old["win_rate"],
            }
        )
    rows.sort(key=lambda r: r["delta"], reverse=True)
    return {
        "available": True,
        "reason": None,
        "span_days": snapshot_span_days(conn),
        "from_key": a["snapshot_key"],
        "to_key": b["snapshot_key"],
        "win_rate": rows,
    }


def top_items(conn: sqlite3.Connection, snapshot_id: int, limit: int = 10) -> list[dict]:
    rows = conn.execute(
        """SELECT s.*, i.name, i.tier, i.cost, i.slot, i.type, i.shopable
           FROM item_stats s
           LEFT JOIN items i ON i.item_id = s.item_id
           WHERE s.snapshot_id = ? AND (i.type = 'upgrade' OR i.type IS NULL)
           ORDER BY s.matches DESC""",
        (snapshot_id,),
    ).fetchall()
    out = []
    for r in rows[:limit]:
        out.append(_item_dict(r))
    return out


def must_buy_items(conn: sqlite3.Connection, snapshot_id: int, limit: int = 5) -> list[dict]:
    """Popular shop upgrades with a solid win rate. Avoids rare late-game outliers."""
    snap = conn.execute("SELECT matches_7d FROM snapshots WHERE snapshot_id = ?", (snapshot_id,)).fetchone()
    match_count = (snap["matches_7d"] if snap else None) or 0
    # Item `matches` counts player-games, so a common buy can exceed the match total.
    # Require a widely purchased item so late-game T4 outliers do not win on survivorship.
    floor = max(MIN_ITEM_MATCHES, int(match_count) if match_count else MIN_ITEM_MATCHES)
    rows = conn.execute(
        """SELECT s.*, i.name, i.tier, i.cost, i.slot, i.type, i.shopable
           FROM item_stats s
           JOIN items i ON i.item_id = s.item_id
           WHERE s.snapshot_id = ?
             AND i.type = 'upgrade'
             AND i.shopable = 1
             AND COALESCE(i.tier, 0) >= 3
             AND s.matches >= ?
             AND s.win_rate IS NOT NULL
           ORDER BY s.win_rate DESC, s.matches DESC""",
        (snapshot_id, floor),
    ).fetchall()
    return [_item_dict(r) for r in rows[:limit]]


def _item_dict(r: sqlite3.Row) -> dict:
    return {
        "item_id": r["item_id"],
        "name": r["name"] or f"Item {r['item_id']}",
        "matches": r["matches"],
        "players": r["players"],
        "win_rate": r["win_rate"],
        "tier": r["tier"],
        "cost": r["cost"],
        "slot": r["slot"],
    }


def top_builds(conn: sqlite3.Connection, snapshot_id: int, limit: int = 8) -> list[dict]:
    rows = conn.execute(
        """SELECT b.*, h.name AS hero_name
           FROM build_stats b
           LEFT JOIN heroes h ON h.hero_id = b.hero_id
           WHERE b.snapshot_id = ? AND COALESCE(b.matches, 0) >= ?
           ORDER BY COALESCE(b.weekly_favorites, 0) DESC, b.matches DESC""",
        (snapshot_id, MIN_BUILD_MATCHES),
    ).fetchall()
    if not rows:
        rows = conn.execute(
            """SELECT b.*, h.name AS hero_name
               FROM build_stats b
               LEFT JOIN heroes h ON h.hero_id = b.hero_id
               WHERE b.snapshot_id = ?
               ORDER BY COALESCE(b.matches, 0) DESC""",
            (snapshot_id,),
        ).fetchall()
    out = []
    for r in rows[:limit]:
        out.append(
            {
                "hero_id": r["hero_id"],
                "hero_name": r["hero_name"] or f"Hero {r['hero_id']}",
                "build_id": r["hero_build_id"],
                "name": r["name"] or f"Build {r['hero_build_id']}",
                "matches": r["matches"],
                "win_rate": r["win_rate"],
                "weekly_favorites": r["weekly_favorites"],
            }
        )
    return out


def rank_bracket_leaders(conn: sqlite3.Connection, snapshot_id: int) -> list[dict]:
    """Highest win-rate hero in each rank tier, using avg_badge buckets."""
    rows = conn.execute(
        """SELECT h.hero_id, CAST(h.badge_bucket / 10 AS INTEGER) AS tier,
                  SUM(h.matches) AS matches, SUM(h.wins) AS wins,
                  n.name AS hero_name, r.name AS rank_name
           FROM hero_stats h
           LEFT JOIN heroes n ON n.hero_id = h.hero_id
           LEFT JOIN ranks r ON r.tier = CAST(h.badge_bucket / 10 AS INTEGER)
           WHERE h.snapshot_id = ? AND h.window = '7d' AND h.badge_bucket >= 11
           GROUP BY h.hero_id, tier""",
        (snapshot_id,),
    ).fetchall()
    best: dict[int, dict] = {}
    for r in rows:
        matches = r["matches"] or 0
        if matches < 4000:
            continue
        wr = (r["wins"] or 0) / matches
        tier = int(r["tier"])
        cur = best.get(tier)
        if cur is None or wr > cur["win_rate"]:
            best[tier] = {
                "tier": tier,
                "rank_name": r["rank_name"] or f"Tier {tier}",
                "hero_name": r["hero_name"] or f"Hero {r['hero_id']}",
                "win_rate": wr,
                "matches": matches,
            }
    return [best[tier] for tier in sorted(best)]


def recent_patches(conn: sqlite3.Connection, limit: int = 5) -> list[dict]:
    rows = conn.execute(
        """SELECT gid, title, published_at, url, contents
           FROM patch_posts
           ORDER BY published_at DESC
           LIMIT ?""",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def latest_gameplay_patch(conn: sqlite3.Connection) -> dict | None:
    rows = recent_patches(conn, 10)
    return rows[0] if rows else None


def latest_balance_patch(conn: sqlite3.Connection) -> dict | None:
    rows = recent_patches(conn, 10)
    keys = ("update", "hotfix", "patch", "gameplay")
    for r in rows:
        title = (r.get("title") or "").lower()
        if any(k in title for k in keys):
            return r
    return rows[0] if rows else None


def patch_before_after(conn: sqlite3.Connection, snapshot_id: int) -> dict:
    """Compare current 7-day hero win rates with the previous window around a recent patch.

    With only one snapshot this uses the stored previous 7-day window as the
    'before' baseline when a gameplay post landed inside the last 14 days.
    """
    patch = latest_balance_patch(conn)
    if not patch or not patch.get("published_at"):
        return {"available": False, "reason": "No patch posts stored yet.", "heroes": []}
    snap = conn.execute("SELECT captured_at FROM snapshots WHERE snapshot_id = ?", (snapshot_id,)).fetchone()
    captured = datetime.fromisoformat(snap["captured_at"].replace("Z", "+00:00"))
    published = datetime.fromtimestamp(int(patch["published_at"]), tz=timezone.utc)
    age_days = (captured - published).total_seconds() / 86400
    movers = hero_movers(conn, snapshot_id)
    if age_days < 0:
        return {"available": False, "reason": "Patch timestamp is in the future.", "heroes": [], "patch": patch}
    if age_days > 21:
        return {
            "available": False,
            "reason": f"Latest gameplay post is {age_days:.0f} days old; before/after needs a fresher patch.",
            "heroes": [],
            "patch": patch,
            "age_days": age_days,
        }
    if not movers["available"]:
        return {
            "available": False,
            "reason": movers["reason"],
            "heroes": [],
            "patch": patch,
            "age_days": age_days,
        }
    heroes = movers["win_rate"][:5] + list(reversed(movers["win_rate"][-3:]))
    # unique preserve order
    seen = set()
    uniq = []
    for h in movers["win_rate"]:
        if h["hero_id"] in seen:
            continue
        seen.add(h["hero_id"])
        uniq.append(h)
    risers = uniq[:3]
    fallers = list(reversed(uniq[-3:])) if len(uniq) >= 3 else []
    return {
        "available": True,
        "reason": None,
        "patch": patch,
        "age_days": age_days,
        "risers": risers,
        "fallers": fallers,
        "heroes": risers + fallers,
        "note": (
            "Before/after uses the previous 7-day hero window versus the current 7-day window. "
            "That is a coarse split until daily snapshots cover both sides of the patch."
        ),
    }


def report(db_path: Path) -> dict:
    conn = connect(db_path)
    try:
        snap = latest_snapshot(conn)
        if not snap:
            return {"available": False, "reason": "No snapshots in the database."}
        sid = snap["snapshot_id"]
        movers = hero_movers(conn, sid)
        return {
            "available": True,
            "snapshot": dict(snap),
            "span_days": snapshot_span_days(conn),
            "top_winrate": top_winrate_heroes(conn, sid),
            "top_pick": top_pick_heroes(conn, sid),
            "movers": movers,
            "snapshot_movers": snapshot_hero_movers(conn),
            "top_items": top_items(conn, sid),
            "must_buy": must_buy_items(conn, sid),
            "builds": top_builds(conn, sid),
            "rank_leaders": rank_bracket_leaders(conn, sid),
            "patches": recent_patches(conn),
            "patch_compare": patch_before_after(conn, sid),
        }
    finally:
        conn.close()
