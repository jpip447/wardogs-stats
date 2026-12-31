#!/usr/bin/env python3
"""Print Deadlock trend queries from data/deadlock.db."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
sys.path.insert(0, str(ROOT))

from trends import report  # noqa: E402


def pct(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x * 100:.1f}%"


def pp(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x * 100:+.1f} pp"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(REPO / "data" / "deadlock.db"))
    a = ap.parse_args(argv)
    data = report(Path(a.db))
    if not data.get("available"):
        print(data.get("reason") or "no data")
        return 1

    snap = data["snapshot"]
    print(f"== snapshot {snap['snapshot_key']} {snap['captured_at']} ==")
    print(
        f"matches_7d={snap['matches_7d']} unique_players_7d={snap['unique_players_7d']} "
        f"client={snap['client_version']} steam_players={snap['steam_players']} "
        f"source={snap['steam_players_source']}"
    )
    print(f"stored snapshot span: {data['span_days']:.1f} days")

    print("\n== top win-rate heroes (7d) ==")
    for r in data["top_winrate"]:
        print(f"{r['name']:16} WR {pct(r['win_rate'])}  PR {pct(r['pick_rate'])}  n={r['matches']}")

    print("\n== top pick-rate heroes (7d) ==")
    for r in data["top_pick"]:
        print(f"{r['name']:16} PR {pct(r['pick_rate'])}  WR {pct(r['win_rate'])}  n={r['matches']}")

    movers = data["movers"]
    print("\n== week-over-week hero movers ==")
    if not movers["available"]:
        print(movers["reason"])
    else:
        print("win-rate risers")
        for r in movers["win_rate"][:5]:
            print(f"  {r['name']:16} {pct(r['prev_win_rate'])} -> {pct(r['win_rate'])}  {pp(r['delta'])}")
        print("win-rate fallers")
        for r in list(reversed(movers["win_rate"][-5:])):
            print(f"  {r['name']:16} {pct(r['prev_win_rate'])} -> {pct(r['win_rate'])}  {pp(r['delta'])}")
        print("pick-rate risers")
        for r in movers["pick_rate"][:5]:
            print(f"  {r['name']:16} {pct(r['prev_pick_rate'])} -> {pct(r['pick_rate'])}  {pp(r['delta'])}")

    sm = data["snapshot_movers"]
    print("\n== snapshot-to-snapshot movers ==")
    if not sm["available"]:
        print(sm["reason"])
    else:
        print(f"{sm['from_key']} -> {sm['to_key']} ({sm['span_days']:.1f} days)")
        for r in sm["win_rate"][:5]:
            print(f"  {r['name']:16} {pp(r['delta'])}")

    print("\n== top items by matches ==")
    for r in data["top_items"]:
        print(f"{r['name']:24} n={r['matches']} WR {pct(r['win_rate'])} tier={r['tier']}")

    print("\n== must-buy items ==")
    for r in data["must_buy"]:
        print(f"{r['name']:24} n={r['matches']} WR {pct(r['win_rate'])} tier={r['tier']} cost={r['cost']}")

    print("\n== popular builds ==")
    for r in data["builds"]:
        print(
            f"{r['hero_name']:16} {r['name'][:32]:32} n={r['matches']} "
            f"WR {pct(r['win_rate'])} weekly_fav={r['weekly_favorites']}"
        )

    print("\n== rank-bracket win-rate leaders ==")
    if not data["rank_leaders"]:
        print("No rank-bracket rows yet.")
    for r in data["rank_leaders"]:
        print(f"{r['rank_name']:12} {r['hero_name']:16} WR {pct(r['win_rate'])} n={r['matches']}")

    print("\n== recent Steam posts ==")
    for p in data["patches"]:
        print(f"{p['gid']}  {p['title']}")

    pc = data["patch_compare"]
    print("\n== post-patch before/after ==")
    if not pc.get("available"):
        print(pc.get("reason"))
    else:
        patch = pc["patch"]
        print(f"{patch['title']} ({pc['age_days']:.1f} days ago)")
        print(pc.get("note"))
        for r in pc.get("risers") or []:
            print(f"  riser  {r['name']:16} {pp(r['delta'])}")
        for r in pc.get("fallers") or []:
            print(f"  faller {r['name']:16} {pp(r['delta'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
