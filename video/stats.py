"""Pull punchy weekly stat beats from data/wardogs.db.

Stats only change when a player syncs on WARDOGS Tracker, so every beat is
framed as tracked players, not the whole player base.
"""
from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from hostscript import (
    speak_cash as speak_cash_words,
    speak_level,
    speak_number,
    wardogs_cash_xp,
    wardogs_kills,
    wardogs_level,
    wardogs_signoff,
)
from kills import fetch_combined_kills

ROLES = ["assault", "medic", "recon", "support", "driver", "pilot"]
ROLE_LABEL = {r: r.upper() for r in ROLES}

# Crude / TikTok-risky tokens. Matching names are replaced with "Player".
_BLOCKED = re.compile(
    r"\b("
    r"fuck|shit|bitch|asshole|cunt|dick|cock|pussy|slut|whore|"
    r"nigg(?:er|a)|faggot|retard|rape|nazi|"
    r"balls|porn|sex"
    r")\b",
    re.I,
)

CREDIT = "Data from WARDOGS Tracker"
CREDIT_URL = "https://wardogstracker.gg"
HASHTAGS = ["#WARDOGS", "#WARDOGSStats", "#GamingStats", "#Leaderboard", "#PCGaming"]


def parse_ts(value: str) -> datetime:
    text = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def safe_name(name: str | None, rank: int | None = None) -> str:
    raw = (name or "").strip()
    if not raw:
        return f"Player #{rank}" if rank else "Unknown player"
    cleaned = "".join(ch for ch in raw if ch.isprintable())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned or _BLOCKED.search(cleaned):
        return f"Player #{rank}" if rank else "Hidden name"
    if len(cleaned) > 18:
        cleaned = cleaned[:17].rstrip() + "…"
    return cleaned


def fmt_int(n: float | int | None) -> str:
    if n is None:
        return "—"
    return f"{int(round(n)):,}"


def fmt_compact(n: float | int | None) -> str:
    if n is None:
        return "—"
    n = float(n)
    sign = "-" if n < 0 else ""
    n = abs(n)
    if n >= 1_000_000:
        val = n / 1_000_000
        text = f"{val:.1f}M" if val < 100 else f"{val:.0f}M"
        return sign + text.replace(".0M", "M")
    if n >= 10_000:
        val = n / 1_000
        text = f"{val:.1f}K" if val < 100 else f"{val:.0f}K"
        return sign + text.replace(".0K", "K")
    return sign + fmt_int(n)


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, args)]


def _one(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> dict[str, Any] | None:
    row = conn.execute(sql, args).fetchone()
    return dict(row) if row else None


@dataclass
class Snapshot:
    snapshot_id: int
    snapshot_key: str
    captured_at: datetime
    tracker_players: int | None
    usual_players: int | None
    steam_players: int | None
    official_servers: int | None
    leaderboard_total: int | None
    notes: str | None


@dataclass
class Beat:
    kind: str
    title: str
    kicker: str
    lines: list[str]
    payload: dict[str, Any] = field(default_factory=dict)
    duration: float = 3.0
    voice: str = ""


@dataclass
class Story:
    snapshot: Snapshot
    previous: Snapshot | None
    history_days: float
    tracked: int
    hook: str
    hook_sub: str
    beats: list[Beat]
    caption: str
    script: str
    date_label: str
    hook_duration: float = 1.6
    end_duration: float = 2.2
    hook_voice: str = ""
    end_voice: str = "That's the week in WARDOGS. Follow for the next one."


def load_snapshots(conn: sqlite3.Connection) -> list[Snapshot]:
    rows = _rows(
        conn,
        """SELECT snapshot_id, snapshot_key, captured_at, tracker_players, usual_players,
                  steam_players, official_servers, leaderboard_total, notes
           FROM snapshots ORDER BY captured_at ASC""",
    )
    out = []
    for r in rows:
        out.append(
            Snapshot(
                snapshot_id=r["snapshot_id"],
                snapshot_key=r["snapshot_key"],
                captured_at=parse_ts(r["captured_at"]),
                tracker_players=r["tracker_players"],
                usual_players=r["usual_players"],
                steam_players=r["steam_players"],
                official_servers=r["official_servers"],
                leaderboard_total=r["leaderboard_total"],
                notes=r["notes"],
            )
        )
    return out


def pick_previous(latest: Snapshot, snapshots: list[Snapshot], min_days: float = 6.0) -> Snapshot | None:
    """Closest snapshot at least min_days before latest, preferring ~7 days."""
    older = [s for s in snapshots if (latest.captured_at - s.captured_at) >= timedelta(days=min_days)]
    if not older:
        return None
    target = latest.captured_at - timedelta(days=7)
    return min(older, key=lambda s: abs((s.captured_at - target).total_seconds()))


def top_board(conn: sqlite3.Connection, snapshot_id: int, category: str, n: int = 5) -> list[dict[str, Any]]:
    rows = _rows(
        conn,
        """SELECT rank, player_id, name, wardog_level, career_xp, cash, gold, unlocks, value
           FROM leaderboard_entries
           WHERE snapshot_id = ? AND category = ?
           ORDER BY rank ASC LIMIT ?""",
        (snapshot_id, category, n),
    )
    for r in rows:
        r["display_name"] = safe_name(r["name"], r["rank"])
    return rows


def level_rank_of(conn: sqlite3.Connection, snapshot_id: int, player_id: str) -> int | None:
    row = _one(
        conn,
        """SELECT rank FROM leaderboard_entries
           WHERE snapshot_id = ? AND category = 'level' AND player_id = ?""",
        (snapshot_id, player_id),
    )
    return int(row["rank"]) if row else None


def main_roles(conn: sqlite3.Connection, snapshot_id: int) -> list[dict[str, Any]]:
    return _rows(
        conn,
        """WITH best AS (
             SELECT player_id, role, level,
                    ROW_NUMBER() OVER (PARTITION BY player_id ORDER BY level DESC, xp DESC) AS rn
             FROM player_roles WHERE snapshot_id = ?
           )
           SELECT role, COUNT(*) AS players
           FROM best WHERE rn = 1
           GROUP BY role
           ORDER BY players DESC, role ASC""",
        (snapshot_id,),
    )


def hourly_curve(conn: sqlite3.Connection, snapshot_id: int) -> list[dict[str, Any]]:
    return _rows(
        conn,
        """SELECT hours_ago, players FROM status_hourly
           WHERE snapshot_id = ? ORDER BY hours_ago DESC""",
        (snapshot_id,),
    )


def level_counts(conn: sqlite3.Connection, snapshot_id: int) -> dict[str, int]:
    row = _one(
        conn,
        """SELECT COUNT(*) AS n,
                  SUM(wardog_level >= 200) AS n200,
                  SUM(wardog_level >= 250) AS n250,
                  MAX(wardog_level) AS max_level
           FROM leaderboard_entries
           WHERE snapshot_id = ? AND category = 'level'""",
        (snapshot_id,),
    ) or {}
    return {
        "n": int(row.get("n") or 0),
        "n200": int(row.get("n200") or 0),
        "n250": int(row.get("n250") or 0),
        "max_level": int(row.get("max_level") or 0),
    }


def climbers(conn: sqlite3.Connection, prev_id: int, latest_id: int, n: int = 5) -> list[dict[str, Any]]:
    rows = _rows(
        conn,
        """SELECT COALESCE(l2.name, l2.player_id) AS name, l2.player_id,
                  l1.wardog_level AS level_before, l2.wardog_level AS level_after,
                  l2.wardog_level - l1.wardog_level AS gained,
                  l1.rank AS rank_before, l2.rank AS rank_after
           FROM leaderboard_entries l1
           JOIN leaderboard_entries l2
             ON l2.player_id = l1.player_id
            AND l2.snapshot_id = ? AND l2.category = 'level'
           WHERE l1.snapshot_id = ? AND l1.category = 'level'
             AND l2.wardog_level > l1.wardog_level
           ORDER BY gained DESC, (l1.rank - l2.rank) DESC
           LIMIT ?""",
        (latest_id, prev_id, n),
    )
    for i, r in enumerate(rows, 1):
        r["display_name"] = safe_name(r["name"], i)
    return rows


def _xp_twist(level_top: list[dict], xp_top: list[dict]) -> dict[str, Any] | None:
    if len(level_top) < 2 or not xp_top:
        return None
    first, second = level_top[0], level_top[1]
    xp1 = int(first.get("career_xp") or 0)
    xp2 = int(second.get("career_xp") or 0)
    if xp2 > xp1:
        return {
            "mode": "rank2_more_xp",
            "level_leader": first,
            "xp_leader": second,
            "headline": f"{second['display_name']} HAS MORE XP",
            "detail": f"Level #2 still beats #1 on career XP",
        }
    xp_leader = xp_top[0]
    if xp_leader["player_id"] != first["player_id"]:
        return {
            "mode": "xp_leader_differs",
            "level_leader": first,
            "xp_leader": xp_leader,
            "headline": "LEVEL AND XP DISAGREE",
            "detail": f"{xp_leader['display_name']} leads XP at level {xp_leader['wardog_level']}",
        }
    # High XP at a much lower Wardog level (e.g. XP #3 well below the level top 5).
    level_ids = {p["player_id"] for p in level_top[:5]}
    for p in xp_top[:5]:
        if p["player_id"] in level_ids:
            continue
        if int(p.get("wardog_level") or 0) + 40 <= int(first.get("wardog_level") or 0):
            return {
                "mode": "xp_outlier",
                "level_leader": first,
                "xp_leader": p,
                "headline": f"XP #{p['rank']} IS ONLY LEVEL {p['wardog_level']}",
                "detail": (
                    f"{p['display_name']} is XP #{p['rank']} with "
                    f"{fmt_compact(p['career_xp'])} XP at level {p['wardog_level']}"
                ),
            }
    return None


def build_story(db_path: Path) -> Story:
    conn = connect(db_path)
    try:
        snapshots = load_snapshots(conn)
        if not snapshots:
            raise SystemExit(f"no snapshots in {db_path}")
        latest = snapshots[-1]
        previous = pick_previous(latest, snapshots)
        history_days = 0.0
        if previous:
            history_days = (latest.captured_at - previous.captured_at).total_seconds() / 86400.0

        sid = latest.snapshot_id
        tracked = int(latest.leaderboard_total or 0)
        level_top = top_board(conn, sid, "level", 5)
        xp_top = top_board(conn, sid, "xp", 5)
        cash_top = top_board(conn, sid, "cash", 5)
        roles = main_roles(conn, sid)
        hourly = hourly_curve(conn, sid)
        counts = level_counts(conn, sid)
        twist = _xp_twist(level_top, xp_top)
        date_label = latest.captured_at.strftime("%b %-d, %Y").upper()
        date_key = latest.snapshot_key or date_label

        kill_board = None
        if not os.environ.get("WARDOGS_SKIP_KILL_FETCH"):
            try:
                kill_board = fetch_combined_kills()
            except Exception as exc:
                print(f"warning: community kill board unavailable ({exc})")
                kill_board = None

        if kill_board is not None and level_top and cash_top:
            story = _kill_led_story(
                latest, previous, history_days, tracked, level_top, xp_top, cash_top,
                kill_board, date_label, date_key,
            )
            return story

        beats: list[Beat] = []

        if level_top:
            leader = level_top[0]
            beats.append(
                Beat(
                    kind="top_levels",
                    kicker="TRACKED LEADERBOARD",
                    title="TOP 5 BY LEVEL",
                    lines=[
                        f"#{p['rank']}  {p['display_name']}   LV {p['wardog_level']}"
                        for p in level_top
                    ],
                    payload={"players": level_top, "metric": "wardog_level", "unit": "LV"},
                    duration=3.0,
                    voice=_voice_levels(level_top),
                )
            )

        if previous:
            climbed = climbers(conn, previous.snapshot_id, sid, 5)
            if climbed and climbed[0]["gained"] >= 1:
                top = climbed[0]
                beats.append(
                    Beat(
                        kind="climbers",
                        kicker="WEEK OVER WEEK",
                        title="BIGGEST CLIMBERS",
                        lines=[
                            f"{p['display_name']}  +{p['gained']} LV"
                            for p in climbed
                        ],
                        payload={"players": climbed, "days": history_days},
                        duration=3.1,
                        voice=_voice_climbers(climbed),
                    )
                )

        if twist:
            beats.append(
                Beat(
                    kind="xp_twist",
                    kicker="THE TWIST",
                    title=twist["headline"],
                    lines=[twist["detail"]],
                    payload={"twist": twist, "level_top": level_top, "xp_top": xp_top},
                    duration=3.2,
                    voice=_voice_twist(twist, level_top),
                )
            )

        if cash_top:
            rich = cash_top[0]
            rich_rank = level_rank_of(conn, sid, rich["player_id"])
            beats.append(
                Beat(
                    kind="richest",
                    kicker="CASH LEADER",
                    title="RICHEST TRACKED PLAYER",
                    lines=[
                        f"{rich['display_name']}  {fmt_compact(rich['cash'])} cash",
                        f"Level {rich['wardog_level']}"
                        + (f"  ·  #{rich_rank} by level" if rich_rank else ""),
                    ],
                    payload={
                        "players": cash_top,
                        "leader": rich,
                        "level_rank": rich_rank,
                    },
                    duration=3.2,
                    voice=_voice_richest(rich, rich_rank),
                )
            )

        if roles:
            most, least = roles[0], roles[-1]
            beats.append(
                Beat(
                    kind="roles",
                    kicker="TOP 100 BY LEVEL",
                    title="MAIN ROLE SPLIT",
                    lines=[
                        f"Most common: {ROLE_LABEL.get(most['role'], most['role'].upper())} ({most['players']})",
                        f"Least common: {ROLE_LABEL.get(least['role'], least['role'].upper())} ({least['players']})",
                    ],
                    payload={"roles": roles, "most": most, "least": least},
                    duration=3.0,
                    voice=_voice_roles(most, least),
                )
            )

        if previous and (latest.steam_players is not None or latest.tracker_players is not None):
            now = latest.steam_players if latest.steam_players is not None else latest.tracker_players
            then = previous.steam_players if latest.steam_players is not None else previous.tracker_players
            label = "STEAM PLAYERS" if latest.steam_players is not None else "PLAYERS ONLINE"
            if now is not None and then is not None:
                delta = int(now) - int(then)
                beats.append(
                    Beat(
                        kind="player_trend",
                        kicker="WEEK OVER WEEK",
                        title=f"{label} TREND",
                        lines=[
                            f"Now {fmt_int(now)}",
                            f"{'+' if delta >= 0 else ''}{fmt_int(delta)} vs last week",
                        ],
                        payload={
                            "now": int(now),
                            "then": int(then),
                            "delta": delta,
                            "label": label,
                            "hourly": hourly,
                        },
                        duration=3.0,
                        voice=_voice_trend(label, int(now), delta),
                    )
                )

        if latest.steam_players is not None:
            beats.append(
                Beat(
                    kind="steam_now",
                    kicker="RIGHT NOW",
                    title="STEAM PLAYERS",
                    lines=[
                        f"{fmt_int(latest.steam_players)} on Steam",
                        f"{fmt_int(tracked)} tracked players on the board",
                    ],
                    payload={
                        "steam": latest.steam_players,
                        "tracker": latest.tracker_players,
                        "usual": latest.usual_players,
                        "tracked": tracked,
                        "hourly": hourly,
                    },
                    duration=3.0,
                    voice=_voice_steam(int(latest.steam_players)),
                )
            )
        elif hourly:
            peak = max(hourly, key=lambda r: r["players"] or 0)
            beats.append(
                Beat(
                    kind="hourly",
                    kicker="LAST 24 HOURS",
                    title="PLAYERS ONLINE",
                    lines=[f"Peak {fmt_int(peak['players'])} players"],
                    payload={"hourly": hourly, "peak": peak, "tracked": tracked},
                    duration=3.0,
                    voice=f"Players online peaked at {speak_count(int(peak['players']))}.",
                )
            )

        # Keep 4-6 beats. Prefer dropping the 24h/hourly extra, then XP twist if needed.
        if len(beats) > 6:
            drop_order = ["hourly", "xp_twist", "player_trend"]
            for kind in drop_order:
                if len(beats) <= 6:
                    break
                beats = [b for b in beats if b.kind != kind] or beats
            beats = beats[:6]
        if len(beats) < 4 and counts["n250"]:
            beats.append(
                Beat(
                    kind="rarity",
                    kicker="TRACKED PLAYERS",
                    title=f"ONLY {counts['n250']} AT LEVEL 250+",
                    lines=[f"{counts['n200']} tracked players are level 200+"],
                    payload=counts,
                    duration=2.8,
                    voice=f"Only {speak_board_number(int(counts['n250']))} tracked players are at level two fifty.",
                )
            )

        hook, hook_sub = _hook(latest, tracked, level_top, cash_top, twist, counts, previous, conn, sid)
        caption = _caption(latest, tracked, beats, hook, date_label)
        story = Story(
            snapshot=latest,
            previous=previous,
            history_days=history_days,
            tracked=tracked,
            hook=hook,
            hook_sub=hook_sub,
            beats=beats,
            caption=caption,
            script="",
            date_label=date_label,
            hook_voice=_voice_hook(hook, hook_sub),
        )
        story.script = build_script(story)
        return story
    finally:
        conn.close()


def _spoken_player(name: str | None) -> str:
    spoken = speak_name(name)
    return spoken or "a tracked player"


def _kill_led_story(
    latest: Snapshot,
    previous: Snapshot | None,
    history_days: float,
    tracked: int,
    level_top: list[dict],
    xp_top: list[dict],
    cash_top: list[dict],
    kill_board: dict,
    date_label: str,
    date_key: str,
) -> Story:
    top = (kill_board.get("players") or [])[:3]
    hook = "TOP KILLS\nTHIS WEEK" if (kill_board.get("window") or "7d") == "7d" else (
        "TOP KILLS\nTHIS MONTH" if kill_board.get("window") == "30d" else "TOP KILLS\nOVERALL"
    )
    hook_sub = "Tracked community servers, not official matchmaking"
    window = kill_board.get("window") or "7d"
    period = {"7d": "this week", "30d": "this month", "all": "overall"}.get(window, "this week")
    if len(top) >= 3:
        names = [_spoken_player(p["name"]) for p in top]
        kills = [speak_number(int(p["kills"])) for p in top]
        kill_voice = wardogs_kills(
            date_key, names[0], kills[0], names[1], kills[1], names[2], kills[2], period=period
        )
        kill_lines = [f"#{p['rank']}  {p['name']}   {p['kills']} kills" for p in top]
    else:
        kill_voice = (
            f"Across every community server {period}, the tracked kill board is quiet. "
            "No ranked kills came back."
        )
        kill_lines = [f"No ranked community kills {period}"]
        top = []

    leader = level_top[0]
    level_voice = wardogs_level(
        date_key,
        _spoken_player(leader["display_name"]),
        speak_level(int(leader["wardog_level"])),
    )
    rich = cash_top[0]
    xp_leader = xp_top[0] if xp_top else None
    xp_spoken = None
    if xp_leader:
        xp_val = int(xp_leader.get("career_xp") or xp_leader.get("value") or 0)
        xp_spoken = speak_cash_words(xp_val) if xp_val >= 1_000_000 else speak_number(xp_val)
    cash_voice = wardogs_cash_xp(
        date_key,
        _spoken_player(rich["display_name"]),
        speak_cash_words(int(rich["cash"] or 0)),
        _spoken_player(xp_leader["display_name"]) if xp_leader else None,
        xp_spoken,
    )

    beats = [
        Beat(
            kind="kills",
            kicker="TRACKED COMMUNITY SERVERS",
            title={"7d": "TOP KILLS THIS WEEK", "30d": "TOP KILLS THIS MONTH", "all": "TOP KILLS OVERALL"}.get(
                kill_board.get("window") or "7d", "TOP KILLS THIS WEEK"
            ),
            lines=kill_lines,
            payload={
                "players": top,
                "window": window,
                "note": "Community servers only. Not official matchmaking.",
            },
            duration=8.0,
            voice=kill_voice,
        ),
        Beat(
            kind="top_levels",
            kicker="TRACKED LEADERBOARD",
            title="LEVEL LEADER",
            lines=[f"{leader['display_name']}   LV {leader['wardog_level']}"],
            payload={"players": level_top, "metric": "wardog_level", "unit": "LV"},
            duration=4.5,
            voice=level_voice,
        ),
        Beat(
            kind="richest",
            kicker="CASH AND XP",
            title="CASH LEADER",
            lines=[
                f"{rich['display_name']}  {fmt_compact(rich['cash'])} cash",
                f"XP leader: {xp_leader['display_name']}" if xp_leader else "",
            ],
            payload={"players": cash_top, "leader": rich, "level_rank": None, "xp_leader": xp_leader},
            duration=5.0,
            voice=cash_voice,
        ),
    ]
    caption = "\n".join([
        f"WARDOGS weekly stats — {date_label}",
        "",
        f"Top kills across tracked community servers {period}, not official matchmaking.",
        *(
            [f"{p['rank']}. {p['name']} — {p['kills']} kills" for p in top]
            if top
            else [f"No ranked community kills came back {period}."]
        ),
        f"Level leader: {leader['display_name']} at {leader['wardog_level']}.",
        f"Cash leader: {rich['display_name']} with {fmt_int(rich['cash'])} cash.",
        "",
        f"Tracked players only ({fmt_int(tracked)} synced on the tracker). Stats move when players sync.",
        "Kill totals use each community server's top 100 for the chosen window, so this is top kills across community servers.",
        "Unofficial fan stats. Not affiliated with BULKHEAD, Team17, or WARDOGS Tracker.",
        "",
        " ".join(HASHTAGS),
        "",
        f"{CREDIT} ({CREDIT_URL})",
    ])
    story = Story(
        snapshot=latest,
        previous=previous,
        history_days=history_days,
        tracked=tracked,
        hook=hook,
        hook_sub=hook_sub,
        beats=beats,
        caption=caption,
        script="",
        date_label=date_label,
        hook_duration=8.5,
        end_duration=3.2,
        hook_voice="Here's this week's community kill board.",
        end_voice=wardogs_signoff(date_key),
    )
    story.script = build_script(story)
    return story


def _hook(
    latest: Snapshot,
    tracked: int,
    level_top: list[dict],
    cash_top: list[dict],
    twist: dict | None,
    counts: dict[str, int],
    previous: Snapshot | None,
    conn: sqlite3.Connection,
    sid: int,
) -> tuple[str, str]:
    if cash_top:
        rich = cash_top[0]
        rank = level_rank_of(conn, sid, rich["player_id"])
        if rank and rank > 100:
            return (
                "THE RICHEST PLAYER\nISN'T TOP 100",
                f"{rich['display_name']}  ·  {fmt_compact(rich['cash'])} cash  ·  level {rich['wardog_level']}",
            )
        if rank and rank > 50:
            return (
                "THE RICHEST PLAYER\nISN'T TOP 50",
                f"{rich['display_name']}  ·  {fmt_compact(rich['cash'])} cash",
            )
    if twist and twist["mode"] == "rank2_more_xp":
        return (
            "LEVEL #1 DOESN'T\nHAVE THE MOST XP",
            twist["detail"],
        )
    if twist and twist["mode"] == "xp_outlier":
        return (twist["headline"].replace(" IS ", "\nIS "), twist["detail"])
    if previous and latest.steam_players and previous.steam_players:
        delta = latest.steam_players - previous.steam_players
        if abs(delta) >= 2000:
            direction = "UP" if delta > 0 else "DOWN"
            return (
                f"STEAM PLAYERS\n{direction} {fmt_compact(abs(delta))}",
                f"{fmt_int(latest.steam_players)} on Steam right now",
            )
    if counts.get("n250"):
        return (
            f"ONLY {counts['n250']} TRACKED\nPLAYERS AT LEVEL 250+",
            f"{fmt_int(tracked)} players on the tracker board",
        )
    if level_top:
        p = level_top[0]
        return (
            f"LEVEL {p['wardog_level']}\nIS THE TOP",
            f"{p['display_name']} leads {fmt_int(tracked)} tracked players",
        )
    return ("WEEKLY WARDOGS\nSTATS", f"{fmt_int(tracked)} tracked players")


def _caption(latest: Snapshot, tracked: int, beats: list[Beat], hook: str, date_label: str) -> str:
    hook_line = " ".join(hook.split())
    bits = [f"WARDOGS weekly stats — {date_label}", "", hook_line + ".", ""]
    for beat in beats:
        if beat.kind == "top_levels":
            p = beat.payload["players"][0]
            bits.append(f"Top tracked level: {p['display_name']} at {p['wardog_level']}.")
        elif beat.kind == "xp_twist":
            bits.append(beat.payload["twist"]["detail"] + ".")
        elif beat.kind == "richest":
            rich = beat.payload["leader"]
            rank = beat.payload.get("level_rank")
            extra = f", only rank {rank} by level" if rank else ""
            bits.append(
                f"Richest tracked player: {rich['display_name']} with {fmt_int(rich['cash'])} cash at level {rich['wardog_level']}{extra}."
            )
        elif beat.kind == "roles":
            most, least = beat.payload["most"], beat.payload["least"]
            bits.append(
                f"Among the top 100, {most['role']} is the most common main role and {least['role']} is the least."
            )
        elif beat.kind == "steam_now":
            bits.append(f"Steam concurrent players at snapshot time: {fmt_int(beat.payload['steam'])}.")
        elif beat.kind == "climbers":
            p = beat.payload["players"][0]
            bits.append(f"Biggest climber: {p['display_name']} gained {p['gained']} levels.")
        elif beat.kind == "player_trend":
            bits.append(beat.lines[1] + ".")
    bits += [
        "",
        f"Tracked players only ({fmt_int(tracked)} synced on the tracker). Stats move when players sync.",
        "Unofficial fan stats. Not affiliated with BULKHEAD, Team17, or WARDOGS Tracker.",
        "",
        " ".join(HASHTAGS),
        "",
        f"{CREDIT} ({CREDIT_URL})",
    ]
    return "\n".join(bits).strip() + "\n"


# Spoken forms for tags the voice otherwise misreads. Keys are lowercase, symbols stripped.
_PHONETIC_NAMES = {
    "smoke": "Smoke",
    "smok3": "Smoke",
    "xoda": "Zoda",
    "fob builder": "Fob Builder",
    "tescaro": "Tescaro",
    "vava": "Vava",
    "final warning": "Final Warning",
    "cleansky": "Clean Sky",
}

_LEET = str.maketrans({
    "0": "o",
    "1": "i",
    "3": "e",
    "4": "a",
    "5": "s",
    "7": "t",
    "@": "a",
    "$": "s",
})

_ONES = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen",
)
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def _under_100(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    if ones == 0:
        return _TENS[tens]
    return f"{_TENS[tens]}-{_ONES[ones]}"


def speak_board_number(n: int) -> str:
    """Announcer reading for levels and ranks: 292 -> 'two ninety-two'."""
    n = int(n)
    if n < 0:
        n = abs(n)
    if n < 100:
        return _under_100(n)
    if n < 1000:
        head, rest = divmod(n, 100)
        if rest == 0:
            return f"{_ONES[head]} hundred"
        if rest < 10:
            return f"{_ONES[head]} oh {_ONES[rest]}"
        return f"{_ONES[head]} {_under_100(rest)}"
    return str(n)


def _pronounceable_token(token: str) -> bool:
    if not token.isalpha() or not (2 <= len(token) <= 16):
        return False
    letters = token.lower()
    if not any(ch in "aeiouy" for ch in letters):
        return False
    if re.search(r"[^aeiouy]{5,}", letters):
        return False
    return True


def speak_name(name: str | None) -> str | None:
    """Return a speakable player name, or None if the tag should be skipped."""
    raw = name or ""
    cleaned = re.sub(r"[^A-Za-z0-9]+", " ", raw).strip()
    if not cleaned:
        return None
    key = cleaned.lower()
    if key in _PHONETIC_NAMES:
        return _PHONETIC_NAMES[key]
    mapped_key = key.translate(_LEET)
    if mapped_key in _PHONETIC_NAMES:
        return _PHONETIC_NAMES[mapped_key]

    spoken_words: list[str] = []
    for token in cleaned.split():
        if token.isdigit():
            return None
        mapped = token.translate(_LEET)
        if mapped.lower() in _PHONETIC_NAMES:
            spoken_words.append(_PHONETIC_NAMES[mapped.lower()])
            continue
        if not _pronounceable_token(mapped):
            return None
        spoken_words.append(mapped[:1].upper() + mapped[1:].lower())
    if not spoken_words:
        return None
    spoken = " ".join(spoken_words)
    if len(spoken) > 28:
        return None
    return spoken


def speak_count(n: int) -> str:
    n = int(n)
    if n >= 10000:
        thousands = int(round(n / 1000.0))
        head = _under_100(thousands) if thousands < 100 else str(thousands)
        return f"{head} thousand"
    if n < 100:
        return _under_100(n)
    return str(n)


def speak_cash(n: int) -> str:
    if n >= 1_000_000:
        millions = n / 1_000_000
        whole = int(millions)
        tenth = int(round((millions - whole) * 10))
        if tenth == 10:
            whole += 1
            tenth = 0
        head = _under_100(whole) if whole < 100 else str(whole)
        if tenth:
            return f"{head} point {_ONES[tenth]} million"
        return f"{head} million"
    if n >= 1000:
        thousands = int(round(n / 1000.0))
        return f"{_under_100(thousands) if thousands < 100 else str(thousands)} thousand"
    return _under_100(int(n)) if n < 100 else str(int(n))


def _voice_hook(hook: str, hook_sub: str) -> str:
    if "RICHEST" in hook.upper() and "TOP 100" in hook.upper():
        return "The richest player is not top one hundred."
    if "RICHEST" in hook.upper() and "TOP 50" in hook.upper():
        return "The richest player is not top fifty."
    if "DOESN'T" in hook.upper() or "MOST XP" in hook.upper():
        return "Level one does not have the most XP."
    flat = " ".join(hook.split()).replace("ISN'T", "is not").replace("DOESN'T", "does not")
    return flat[:90]


def _voice_levels(players: list[dict]) -> str:
    p = players[0]
    level = speak_board_number(int(p["wardog_level"]))
    spoken = speak_name(p["display_name"])
    if spoken:
        return f"{spoken} leads the level board at {level}."
    return f"The level leader is at {level}."


def _voice_climbers(players: list[dict]) -> str:
    p = players[0]
    gained = speak_board_number(int(p["gained"]))
    spoken = speak_name(p["display_name"])
    if spoken:
        return f"{spoken} climbed {gained} levels this week."
    return f"The biggest climber gained {gained} levels."


def _voice_twist(twist: dict, level_top: list[dict]) -> str:
    b = twist["xp_leader"]
    spoken = speak_name(b["display_name"])
    level = speak_board_number(int(b["wardog_level"]))
    if twist["mode"] == "rank2_more_xp":
        if spoken:
            return f"{spoken} is level two, with more XP than level one."
        return "Level two has more XP than level one."
    if twist["mode"] == "xp_outlier":
        rank = speak_board_number(int(b["rank"]))
        if spoken:
            return f"{spoken} is only level {level}."
        return f"Experience rank {rank} is only level {level}."
    if spoken:
        return f"{spoken} leads career XP, not the level board."
    return "The career XP leader is not the level leader."


def _voice_richest(rich: dict, rank: int | None) -> str:
    cash = speak_cash(int(rich["cash"]))
    spoken = speak_name(rich["display_name"])
    if spoken:
        return f"{spoken} has {cash} cash."
    return f"The richest player has {cash} cash."


def _voice_roles(most: dict, least: dict) -> str:
    top = ROLE_LABEL.get(most["role"], most["role"]).title()
    last = ROLE_LABEL.get(least["role"], least["role"]).title()
    return f"{top} leads the roles. {last} is last."


def _voice_steam(n: int) -> str:
    return f"{speak_count(n).capitalize()} on Steam right now."


def _voice_trend(label: str, now: int, delta: int) -> str:
    direction = "up" if delta >= 0 else "down"
    return f"{label.title()} are {direction} {speak_count(abs(delta))}, now {speak_count(now)}."


def build_script(story: Story) -> str:
    lines = [
        "ON-SCREEN SCRIPT",
        f"Date: {story.date_label}",
        f"Tracked players: {fmt_int(story.tracked)}",
        "",
        f"0.0-{story.hook_duration:.1f}s  HOOK",
        story.hook.replace("\n", " / "),
        story.hook_sub,
        f"VO: {story.hook_voice}",
        "",
    ]
    t = story.hook_duration
    for i, beat in enumerate(story.beats, 1):
        lines.append(f"{t:.1f}-{t + beat.duration:.1f}s  BEAT {i}: {beat.title}")
        lines.append(beat.kicker)
        lines.extend(beat.lines)
        if beat.voice:
            lines.append(f"VO: {beat.voice}")
        lines.append("")
        t += beat.duration
    lines += [
        f"{t:.1f}-{t + story.end_duration:.1f}s  END CARD",
        "Follow for weekly WARDOGS stats",
        CREDIT,
        "Tracked players only. Unofficial fan stats.",
        f"VO: {story.end_voice}",
    ]
    return "\n".join(lines).strip() + "\n"


def story_duration(story: Story) -> float:
    return story.hook_duration + sum(b.duration for b in story.beats) + story.end_duration
