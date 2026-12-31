#!/usr/bin/env python3
"""Export compact JSON for the public stats site.

Reads data/wardogs.db and writes site/data/site.json. The daily workflow runs
this after pull.py so the published site can fetch fresh numbers from GitHub
without a redeploy.

Data from WARDOGS Tracker (https://wardogstracker.gg).
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "data" / "wardogs.db"
DEFAULT_OUT = ROOT / "site" / "data" / "site.json"
SORTS = ["level", "xp", "cash", "gold", "unlocks"]
ROLES = ["assault", "medic", "recon", "support", "driver", "pilot"]
CLIMBER_LIMIT = 15
MIN_COMPARE_HOURS = 12
WEEK_HOURS = 7 * 24
WEEK_TOLERANCE_HOURS = 36


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def hours_between(earlier: str, later: str) -> float:
    return (parse_ts(later) - parse_ts(earlier)).total_seconds() / 3600.0


def display_name(name: str | None, player_id: str) -> str:
    if name and str(name).strip():
        return str(name)
    return f"Player {player_id[-4:]}"


def latest_snapshot(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM snapshots ORDER BY captured_at DESC, snapshot_id DESC LIMIT 1"
    ).fetchone()


def all_snapshots(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM snapshots ORDER BY captured_at ASC, snapshot_id ASC"
        )
    )


def export_history(rows: list[sqlite3.Row]) -> list[dict]:
    return [
        {
            "key": r["snapshot_key"],
            "capturedAt": r["captured_at"],
            "steamPlayers": r["steam_players"],
            "trackerPlayers": r["tracker_players"],
            "usualPlayers": r["usual_players"],
            "leaderboardTotal": r["leaderboard_total"],
            "officialServers": r["official_servers"],
        }
        for r in rows
    ]


def export_hourly(conn: sqlite3.Connection, snapshot_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT hours_ago, players FROM status_hourly
           WHERE snapshot_id = ? ORDER BY hours_ago DESC""",
        (snapshot_id,),
    )
    return [{"hoursAgo": r["hours_ago"], "players": r["players"]} for r in rows]


def export_players(conn: sqlite3.Connection, snapshot_id: int) -> list[list]:
    """One compact row per tracked player, with API rank on each board.

    Row: [name, steamId, level, xp, cash, gold, unlocks,
          rankLevel, rankXp, rankCash, rankGold, rankUnlocks]
    """
    by_id: dict[str, dict] = {}
    for cat in SORTS:
        for r in conn.execute(
            """SELECT player_id, rank, name, wardog_level, career_xp, cash, gold, unlocks
               FROM leaderboard_entries
               WHERE snapshot_id = ? AND category = ?""",
            (snapshot_id, cat),
        ):
            pid = r["player_id"]
            slot = by_id.setdefault(
                pid,
                {
                    "name": r["name"],
                    "level": r["wardog_level"],
                    "xp": r["career_xp"],
                    "cash": r["cash"],
                    "gold": r["gold"],
                    "unlocks": r["unlocks"],
                    "ranks": {},
                },
            )
            slot["ranks"][cat] = r["rank"]
            if r["name"]:
                slot["name"] = r["name"]
            for field, col in (
                ("level", "wardog_level"),
                ("xp", "career_xp"),
                ("cash", "cash"),
                ("gold", "gold"),
                ("unlocks", "unlocks"),
            ):
                if slot[field] is None and r[col] is not None:
                    slot[field] = r[col]

    rows = []
    for pid, slot in by_id.items():
        ranks = slot["ranks"]
        rows.append(
            [
                display_name(slot["name"], pid),
                pid,
                slot["level"],
                slot["xp"],
                slot["cash"],
                slot["gold"],
                slot["unlocks"],
                ranks.get("level"),
                ranks.get("xp"),
                ranks.get("cash"),
                ranks.get("gold"),
                ranks.get("unlocks"),
            ]
        )
    rows.sort(key=lambda row: (row[7] is None, row[7] if row[7] is not None else 10**9, row[0]))
    return rows


def export_roles(conn: sqlite3.Connection, snapshot_id: int) -> dict:
    averages = []
    for role in ROLES:
        r = conn.execute(
            """SELECT COUNT(*) AS players, ROUND(AVG(level), 1) AS avg_level,
                      MIN(level) AS min_level, MAX(level) AS max_level
               FROM player_roles WHERE snapshot_id = ? AND role = ?""",
            (snapshot_id, role),
        ).fetchone()
        if r and r["players"]:
            averages.append(
                {
                    "role": role,
                    "players": r["players"],
                    "avgLevel": r["avg_level"],
                    "minLevel": r["min_level"],
                    "maxLevel": r["max_level"],
                }
            )
    averages.sort(key=lambda item: (-(item["avgLevel"] or 0), item["role"]))

    mains = []
    for r in conn.execute(
        """WITH best AS (
             SELECT player_id, role, level,
                    ROW_NUMBER() OVER (
                      PARTITION BY player_id ORDER BY level DESC, xp DESC, role ASC
                    ) AS rn
             FROM player_roles WHERE snapshot_id = ?
           )
           SELECT role, COUNT(*) AS players
           FROM best WHERE rn = 1
           GROUP BY role ORDER BY players DESC, role ASC""",
        (snapshot_id,),
    ):
        mains.append({"role": r["role"], "players": r["players"]})

    sample = conn.execute(
        "SELECT COUNT(DISTINCT player_id) FROM player_roles WHERE snapshot_id = ?",
        (snapshot_id,),
    ).fetchone()[0]
    return {"sampleSize": sample, "averages": averages, "mains": mains}


def pick_baseline(snapshots: list[sqlite3.Row]) -> tuple[sqlite3.Row | None, str | None, float | None]:
    if len(snapshots) < 2:
        return None, None, None
    latest = snapshots[-1]
    candidates = [
        s
        for s in snapshots[:-1]
        if hours_between(s["captured_at"], latest["captured_at"]) >= MIN_COMPARE_HOURS
    ]
    if not candidates:
        return None, None, None

    def week_distance(s: sqlite3.Row) -> float:
        return abs(hours_between(s["captured_at"], latest["captured_at"]) - WEEK_HOURS)

    week = min(candidates, key=week_distance)
    span = hours_between(week["captured_at"], latest["captured_at"])
    if week_distance(week) <= WEEK_TOLERANCE_HOURS:
        return week, "week", span

    baseline = candidates[0]
    return baseline, "available", hours_between(baseline["captured_at"], latest["captured_at"])


def climber_rows(conn: sqlite3.Connection, earlier_id: int, later_id: int, category: str, metric: str) -> list[dict]:
    metric_sql = {
        "level": "l2.wardog_level - l1.wardog_level",
        "xp": "l2.career_xp - l1.career_xp",
        "rank": "l1.rank - l2.rank",
    }[metric]
    rows = conn.execute(
        f"""SELECT l2.player_id, l2.name,
                   l1.rank AS rank_before, l2.rank AS rank_after,
                   l1.wardog_level AS level_before, l2.wardog_level AS level_after,
                   l1.career_xp AS xp_before, l2.career_xp AS xp_after,
                   {metric_sql} AS gained
            FROM leaderboard_entries l1
            JOIN leaderboard_entries l2
              ON l2.player_id = l1.player_id
             AND l2.snapshot_id = ?
             AND l2.category = ?
            WHERE l1.snapshot_id = ? AND l1.category = ?
              AND {metric_sql} > 0
            ORDER BY gained DESC, (l1.rank - l2.rank) DESC, l2.rank ASC
            LIMIT ?""",
        (later_id, category, earlier_id, category, CLIMBER_LIMIT),
    )
    out = []
    for r in rows:
        out.append(
            {
                "id": r["player_id"],
                "name": display_name(r["name"], r["player_id"]),
                "gained": r["gained"],
                "rankBefore": r["rank_before"],
                "rankAfter": r["rank_after"],
                "places": (r["rank_before"] or 0) - (r["rank_after"] or 0),
                "levelBefore": r["level_before"],
                "levelAfter": r["level_after"],
                "xpBefore": r["xp_before"],
                "xpAfter": r["xp_after"],
            }
        )
    return out


def export_climbers(conn: sqlite3.Connection, snapshots: list[sqlite3.Row]) -> dict:
    latest = snapshots[-1] if snapshots else None
    baseline, window, span = pick_baseline(snapshots)
    if not latest or not baseline:
        have = len(snapshots)
        return {
            "ready": False,
            "window": None,
            "spanHours": None,
            "snapshotCount": have,
            "reason": (
                "Need at least two snapshots about 12 hours apart before climbers can be ranked."
                if have < 2
                else "Snapshots are too close together. Climbers will appear after the next daily pull."
            ),
            "level": [],
            "xp": [],
            "rank": [],
        }

    span_label = (
        f"{span / 24:.1f} days" if span and span >= 36 else f"{span:.0f} hours" if span else ""
    )
    if window == "week":
        note = (
            f"Week-over-week gains among tracked players ({span_label}). "
            "Stats only change when a player syncs on WARDOGS Tracker, so a delayed sync can look like a sudden jump."
        )
    else:
        note = (
            f"Biggest tracked gains over the available history ({span_label}). "
            "Week-over-week rankings start once about seven days of snapshots exist. "
            "Stats only change when a player syncs on WARDOGS Tracker."
        )
    return {
        "ready": True,
        "window": window,
        "spanHours": round(span, 1) if span is not None else None,
        "fromKey": baseline["snapshot_key"],
        "toKey": latest["snapshot_key"],
        "fromCapturedAt": baseline["captured_at"],
        "toCapturedAt": latest["captured_at"],
        "note": note,
        "level": climber_rows(conn, baseline["snapshot_id"], latest["snapshot_id"], "level", "level"),
        "xp": climber_rows(conn, baseline["snapshot_id"], latest["snapshot_id"], "xp", "xp"),
        "rank": climber_rows(conn, baseline["snapshot_id"], latest["snapshot_id"], "level", "rank"),
    }


def build_payload(conn: sqlite3.Connection) -> dict:
    snapshots = all_snapshots(conn)
    latest = snapshots[-1] if snapshots else None
    generated = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if not latest:
        return {
            "generatedAt": generated,
            "latest": None,
            "history": [],
            "hourly": [],
            "roles": {"sampleSize": 0, "averages": [], "mains": []},
            "climbers": export_climbers(conn, snapshots),
            "players": [],
        }

    return {
        "generatedAt": generated,
        "latest": {
            "snapshotKey": latest["snapshot_key"],
            "capturedAt": latest["captured_at"],
            "steamPlayers": latest["steam_players"],
            "trackerPlayers": latest["tracker_players"],
            "usualPlayers": latest["usual_players"],
            "officialServers": latest["official_servers"],
            "leaderboardTotal": latest["leaderboard_total"],
            "trackerOverall": latest["tracker_overall"],
            "rolesMode": latest["roles_mode"],
            "notes": latest["notes"],
        },
        "history": export_history(snapshots),
        "hourly": export_hourly(conn, latest["snapshot_id"]),
        "roles": export_roles(conn, latest["snapshot_id"]),
        "climbers": export_climbers(conn, snapshots),
        "players": export_players(conn, latest["snapshot_id"]),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args(argv)

    db_path = Path(args.db)
    out_path = Path(args.out)
    if not db_path.exists():
        print(f"database not found: {db_path}", file=sys.stderr)
        return 1

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        payload = build_payload(conn)
    finally:
        conn.close()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    out_path.write_text(text + "\n", encoding="utf-8")
    latest = payload.get("latest") or {}
    print(
        f"wrote {out_path} ({out_path.stat().st_size} bytes); "
        f"players={len(payload['players'])} snapshots={len(payload['history'])} "
        f"captured={latest.get('capturedAt')}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
