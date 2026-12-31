#!/usr/bin/env python3
"""Write a short Hoxxes numbers markdown summary for a future Sunday newsletter."""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def fmt_int(n) -> str:
    if n is None:
        return "n/a"
    return f"{int(n):,}"


def latest_snapshot(conn: sqlite3.Connection):
    return conn.execute(
        "SELECT * FROM snapshots ORDER BY captured_at DESC LIMIT 1"
    ).fetchone()


def previous_week_snapshot(conn: sqlite3.Connection, latest) -> sqlite3.Row | None:
    if not latest:
        return None
    return conn.execute(
        """SELECT * FROM snapshots
           WHERE captured_at <= datetime(?, '-6 days')
           ORDER BY captured_at DESC LIMIT 1""",
        (latest["captured_at"],),
    ).fetchone()


def rarest(conn: sqlite3.Connection, snapshot_id: int, n: int = 8) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT api_name, display_name, percent FROM achievements
           WHERE snapshot_id = ? AND percent IS NOT NULL
           ORDER BY percent ASC, api_name ASC LIMIT ?""",
        (snapshot_id, n),
    ).fetchall()


def recent_news(conn: sqlite3.Connection, n: int = 5) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT title, url, published_at FROM news ORDER BY published_at DESC LIMIT ?",
        (n,),
    ).fetchall()


def latest_dives(conn: sqlite3.Connection):
    dive = conn.execute(
        "SELECT * FROM deep_dives WHERE validated = 1 ORDER BY start_time DESC LIMIT 1"
    ).fetchone()
    if not dive:
        return None, []
    variants = conn.execute(
        "SELECT * FROM deep_dive_variants WHERE dive_id = ? ORDER BY dive_type",
        (dive["dive_id"],),
    ).fetchall()
    return dive, variants


def player_trend_line(latest, previous) -> str:
    now = latest["steam_players"] if latest else None
    if now is None:
        return "Steam concurrent players were unavailable on the latest pull."
    if not previous or previous["steam_players"] is None:
        return (
            f"Steam concurrent players are {fmt_int(now)} on the latest snapshot. "
            "A week-over-week trend will appear after more daily pulls."
        )
    delta = int(now) - int(previous["steam_players"])
    direction = "up" if delta > 0 else "down" if delta < 0 else "unchanged"
    if delta == 0:
        return (
            f"Steam concurrent players are {fmt_int(now)}, unchanged from the snapshot "
            f"on {previous['snapshot_key']}."
        )
    return (
        f"Steam concurrent players are {fmt_int(now)}, {direction} {fmt_int(abs(delta))} "
        f"from {fmt_int(previous['steam_players'])} on {previous['snapshot_key']}."
    )


def build_markdown(db_path: Path) -> str:
    conn = connect(db_path)
    try:
        latest = latest_snapshot(conn)
        previous = previous_week_snapshot(conn, latest) if latest else None
        dive, variants = latest_dives(conn)
        lines = [
            "# Hoxxes numbers",
            "",
            "Unofficial fan summary for a future Sunday newsletter.",
            "Not affiliated with Ghost Ship Games.",
            "",
        ]
        if latest:
            lines += [
                f"Snapshot: {latest['snapshot_key']} ({latest['captured_at']})",
                "",
                "## Player trend",
                "",
                player_trend_line(latest, previous),
                "",
            ]
            rares = rarest(conn, latest["snapshot_id"])
            lines += ["## Rarest achievements", ""]
            if rares:
                for i, row in enumerate(rares, 1):
                    name = row["display_name"] or row["api_name"]
                    lines.append(f"{i}. {name} — {row['percent']:.1f}% of Steam players")
            else:
                lines.append("Achievement percentages were not stored on this snapshot.")
            lines.append("")
        else:
            lines += ["No daily snapshots are stored yet.", ""]

        lines += ["## This week's Deep Dives", ""]
        if dive:
            lines.append(f"Window: {dive['start_time']} to {dive['end_time']}")
            for v in variants:
                lines.append(f"- {v['dive_type']}: {v['name'] or 'name pending'} in {v['biome'] or 'unknown biome'}")
            lines.append("")
            lines.append("Deep Dive data: drgapi.com")
            lines.append("")
        else:
            lines += ["No validated Deep Dive rotation is stored yet.", ""]

        news = recent_news(conn)
        lines += ["## Official Steam announcements", ""]
        if news:
            lines.append("Titles and links only. Patch-note text is not copied here.")
            lines.append("")
            for item in news:
                date = (item["published_at"] or "")[:10]
                title = item["title"]
                url = item["url"] or ""
                lines.append(f"- {date}: [{title}]({url})" if url else f"- {date}: {title}")
        else:
            lines.append("No official announcements stored yet.")
        lines += [
            "",
            "Deep Dive data: drgapi.com",
            "Unofficial fan content, not affiliated with Ghost Ship Games.",
            "",
        ]
        return "\n".join(lines)
    finally:
        conn.close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=str(REPO / "data" / "drg.db"))
    p.add_argument("--out", default=str(REPO / "data" / "drg-hoxxes.md"))
    a = p.parse_args(argv)
    db = Path(a.db)
    if not db.exists():
        raise SystemExit(f"database not found: {db}")
    text = build_markdown(db)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
