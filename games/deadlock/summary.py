#!/usr/bin/env python3
"""Write a short Deadlock 'what changed this week' strategy summary."""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
sys.path.insert(0, str(ROOT))

from db import connect  # noqa: E402
from patchtext import summarize_patch  # noqa: E402
from trends import report  # noqa: E402

CREDIT = "Data from deadlock-api.com"
DISCLAIMER = "Unofficial fan content, not affiliated with Valve."


def pct(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:.1f}%"


def pp(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:+.1f} percentage points"


def build_markdown(db_path: Path) -> str:
    data = report(db_path)
    if not data.get("available"):
        return f"# Deadlock weekly strategy\n\n{data.get('reason')}\n"

    snap = data["snapshot"]
    stamp = snap["snapshot_key"]
    lines = [
        f"# Deadlock: what changed this week ({stamp})",
        "",
        f"Snapshot `{snap['captured_at']}`. Window is the last 7 days of tracked matches.",
        "",
        CREDIT + ".",
        DISCLAIMER,
        "",
        "## Activity",
        "",
    ]
    if snap.get("matches_7d"):
        lines.append(
            f"- Tracked matches in the window: **{snap['matches_7d']:,}** "
            f"across **{snap['unique_players_7d']:,}** unique players."
            if snap.get("unique_players_7d")
            else f"- Tracked matches in the window: **{snap['matches_7d']:,}**."
        )
    if snap.get("fetched_matches_per_day"):
        lines.append(f"- Deadlock API matches fetched per day: **{snap['fetched_matches_per_day']:,}**.")
    if snap.get("client_version"):
        lines.append(
            f"- Client version **{snap['client_version']}**"
            + (f" ({snap['client_version_date']})" if snap.get("client_version_date") else "")
            + "."
        )
    if snap.get("steam_players"):
        src = snap.get("steam_players_source") or "unknown"
        lines.append(
            f"- Concurrent players: **{snap['steam_players']:,}** ({src}). "
            "Valve's public Steam player-count endpoint returns 404 for Deadlock."
        )
    else:
        lines.append(
            "- Concurrent Steam players: skipped. "
            "`GetNumberOfCurrentPlayers` returns 404 for app 1422450."
        )

    lines += ["", "## Heroes", ""]
    top = data["top_winrate"][:3]
    if top:
        best = top[0]
        lines.append(
            f"**{best['name']}** leads win rate at **{pct(best['win_rate'])}** "
            f"with a **{pct(best['pick_rate'])}** pick rate over {best['matches']:,} matches."
        )
        others = ", ".join(f"{h['name']} {pct(h['win_rate'])}" for h in top[1:])
        if others:
            lines.append(f"Next on win rate: {others}.")
    picks = data["top_pick"][:3]
    if picks:
        lines.append(
            "Most picked: "
            + ", ".join(f"{h['name']} {pct(h['pick_rate'])}" for h in picks)
            + "."
        )

    movers = data["movers"]
    lines += ["", "## Week-over-week movers", ""]
    if not movers["available"]:
        lines.append(movers["reason"] or "Movers are not available yet.")
    else:
        riser = movers["win_rate"][0]
        faller = movers["win_rate"][-1]
        lines.append(
            f"- Biggest win-rate riser: **{riser['name']}** "
            f"{pct(riser['prev_win_rate'])} → {pct(riser['win_rate'])} ({pp(riser['delta'])})."
        )
        lines.append(
            f"- Biggest win-rate faller: **{faller['name']}** "
            f"{pct(faller['prev_win_rate'])} → {pct(faller['win_rate'])} ({pp(faller['delta'])})."
        )
        pr = movers["pick_rate"][0]
        lines.append(
            f"- Biggest pick-rate riser: **{pr['name']}** "
            f"{pct(pr['prev_pick_rate'])} → {pct(pr['pick_rate'])} ({pp(pr['delta'])})."
        )

    sm = data["snapshot_movers"]
    if not sm["available"]:
        lines.append(f"- Snapshot history: {sm['reason']}")
    else:
        lines.append(
            f"- Snapshot span is {sm['span_days']:.1f} days "
            f"({sm['from_key']} → {sm['to_key']})."
        )

    lines += ["", "## Items and builds", ""]
    if data["must_buy"]:
        item = data["must_buy"][0]
        lines.append(
            f"Must-buy this week: **{item['name']}** "
            f"(tier {item['tier']}, {pct(item['win_rate'])} win rate, {item['matches']:,} matches)."
        )
    if data["top_items"]:
        popular = data["top_items"][0]
        lines.append(
            f"Most purchased tracked item: **{popular['name']}** "
            f"({popular['matches']:,} matches, {pct(popular['win_rate'])} win rate)."
        )
    if data["builds"]:
        b = data["builds"][0]
        wr = pct(b["win_rate"]) if b.get("win_rate") is not None else "n/a"
        lines.append(
            f"Popular build: **{b['name']}** on {b['hero_name']} "
            f"({b['matches'] or 0:,} matches, {wr} win rate)."
        )

    if data["rank_leaders"]:
        lines += ["", "## Rank brackets", ""]
        for row in data["rank_leaders"][:6]:
            lines.append(
                f"- {row['rank_name']}: {row['hero_name']} at {pct(row['win_rate'])} "
                f"({row['matches']:,} matches in that badge bucket)."
            )

    lines += ["", "## Patch callout", ""]
    conn = connect(db_path)
    try:
        heroes = [r["name"] for r in conn.execute("SELECT name FROM heroes WHERE name IS NOT NULL")]
        items = [r["name"] for r in conn.execute("SELECT name FROM items WHERE type = 'upgrade' AND name IS NOT NULL")]
    finally:
        conn.close()
    pc = data["patch_compare"]
    patch = (pc.get("patch") if pc else None) or (data["patches"][0] if data["patches"] else None)
    if patch:
        lines.append(summarize_patch(patch, heroes, items))
        if patch.get("url"):
            lines.append(f"Source post: {patch['url']}")
        if pc.get("available"):
            lines.append(pc.get("note") or "")
            if pc.get("risers"):
                r = pc["risers"][0]
                lines.append(
                    f"Around that post, {r['name']} moved {pp(r['delta'])} in win rate "
                    "versus the previous 7-day window."
                )
        elif pc.get("reason"):
            lines.append(pc["reason"])
    else:
        lines.append("No Steam patch posts are stored yet.")

    lines += [
        "",
        "## How to read this",
        "",
        "Win rates are from public match samples collected by deadlock-api.com, not an official Valve feed.",
        "Item win rates favor purchases that show up in finished games, so treat them as a signal, not a guarantee.",
        "",
        f"_Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')} UTC._",
        "",
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(REPO / "data" / "deadlock.db"))
    ap.add_argument("--out", default=str(REPO / "dist" / "deadlock-weekly-summary.md"))
    a = ap.parse_args(argv)
    text = build_markdown(Path(a.db))
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
