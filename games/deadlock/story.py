"""Build a 15-25s Deadlock meta-report story from the snapshot database."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import sys
from pathlib import Path as _Path

_VIDEO = _Path(__file__).resolve().parents[2] / "video"
if str(_VIDEO) not in sys.path:
    sys.path.insert(0, str(_VIDEO))

from db import connect
from patchtext import video_patch_line
from textfit import clip_words, patch_headline
from trends import latest_gameplay_patch, report

CREDIT = "Data from deadlock-api.com"
DISCLAIMER = "Unofficial fan content, not affiliated with Valve."
HASHTAGS = ["#Deadlock", "#DeadlockMeta", "#GamingStats", "#Valve", "#PCGaming"]


@dataclass
class Beat:
    kind: str
    kicker: str
    title: str
    voice: str
    duration: float = 3.0
    payload: dict = field(default_factory=dict)


@dataclass
class Story:
    date_label: str
    snapshot_key: str
    hook: str
    hook_sub: str
    hook_voice: str
    hook_duration: float
    beats: list[Beat]
    end_voice: str
    end_duration: float
    caption: str
    script: str
    matches_label: str


def pct(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:.1f}%"


def story_duration(story: Story) -> float:
    return story.hook_duration + sum(b.duration for b in story.beats) + story.end_duration


def build_script(story: Story) -> str:
    lines = ["ON-SCREEN SCRIPT", f"HOOK: {story.hook.replace(chr(10), ' ')}", f"VO: {story.hook_voice}"]
    for i, beat in enumerate(story.beats, 1):
        lines.append(f"BEAT {i} ({beat.kind}): {beat.title}")
        lines.append(f"VO: {beat.voice}")
    lines.append("END: DEADLOCK META")
    lines.append(f"VO: {story.end_voice}")
    return "\n".join(lines) + "\n"


def build_story(db_path: Path) -> Story:
    data = report(db_path)
    if not data.get("available"):
        raise RuntimeError(data.get("reason") or "no deadlock data")
    snap = data["snapshot"]
    top = data["top_winrate"][0] if data["top_winrate"] else None
    if not top:
        raise RuntimeError("no hero win-rate rows")

    movers = data["movers"]
    riser = movers["win_rate"][0] if movers.get("available") and movers["win_rate"] else None
    faller = movers["win_rate"][-1] if movers.get("available") and movers["win_rate"] else None
    item = data["must_buy"][0] if data["must_buy"] else (data["top_items"][0] if data["top_items"] else None)

    conn = connect(db_path)
    try:
        hero_names = [r["name"] for r in conn.execute("SELECT name FROM heroes WHERE name IS NOT NULL")]
        patch = latest_gameplay_patch(conn)
    finally:
        conn.close()

    hook = f"{clip_words(top['name'], 18).upper()}\nIS THE WINNER"
    hook_sub = f"{pct(top['win_rate'])} win rate this week"
    from hostscript import deadlock_hook, speak_percent

    date_key = snap["snapshot_key"]
    hook_voice = deadlock_hook(date_key, top["name"], speak_percent(float(top["win_rate"])))

    beats: list[Beat] = [
        Beat(
            kind="top_hero",
            kicker="TOP WIN RATE",
            title=clip_words(top["name"], 22).upper(),
            voice=(
                f"They're also showing up in {speak_percent(float(top['pick_rate']))} of matches."
            ),
            payload={"hero": top, "board": data["top_winrate"][:5]},
        )
    ]

    if riser and faller and riser["hero_id"] != faller["hero_id"]:
        beats.append(
            Beat(
                kind="movers",
                kicker="WEEK OVER WEEK",
                title="RISER AND FALLER",
                voice=__import__("hostscript").deadlock_movers(date_key, riser["name"], faller["name"]),
                payload={"riser": riser, "faller": faller},
            )
        )
    elif data["top_pick"]:
        pick = data["top_pick"][0]
        beats.append(
            Beat(
                kind="top_pick",
                kicker="MOST PICKED",
                title=clip_words(pick["name"], 22).upper(),
                voice=f"Meanwhile, {pick['name']} is the most picked hero, at {speak_percent(float(pick['pick_rate']))}.",
                payload={"hero": pick},
            )
        )

    if item:
        beats.append(
            Beat(
                kind="item",
                kicker="MUST BUY",
                title=clip_words(item["name"], 22).upper(),
                voice=__import__("hostscript").deadlock_item(
                date_key, item["name"], speak_percent(float(item["win_rate"]))
            ),
                payload={"item": item},
            )
        )

    patch_line = video_patch_line(patch, hero_names)
    short_patch = "No new Steam note is stored yet."
    if patch and patch.get("title"):
        title = patch["title"]
        low = title.lower()
        if "hotfix" in low:
            short_patch = "A Street Brawl hotfix just landed."
        elif "update" in low:
            short_patch = "A new gameplay update just landed."
        elif "broker" in low or "holiday" in low:
            short_patch = "A holiday shop event is live in the notes."
        else:
            short_patch = "A new Steam community note just landed."
    beats.append(
        Beat(
            kind="patch",
            kicker="PATCH CALLOUT",
            title=patch_headline(patch.get("title") if patch else None),
            voice=short_patch,
            payload={"patch": patch, "line": short_patch},
        )
    )

    # Keep 3-5 beats.
    beats = beats[:5]
    while len(beats) < 3 and data["top_pick"]:
        pick = data["top_pick"][0]
        beats.insert(
            1,
            Beat(
                kind="top_pick",
                kicker="MOST PICKED",
                title=clip_words(pick["name"], 22).upper(),
                voice=f"{pick['name']} is showing up in {pct(pick['pick_rate'])} of matches.",
                payload={"hero": pick},
            ),
        )
        break

    end_voice = __import__("hostscript").deadlock_signoff(date_key)
    date_label = snap["snapshot_key"]
    matches = snap.get("matches_7d")
    matches_label = f"{matches:,} MATCHES / 7 DAYS" if matches else "7 DAY WINDOW"

    caption_bits = [
        f"Deadlock meta report — {date_label}",
        "",
        f"{top['name']} leads win rate at {pct(top['win_rate'])}.",
    ]
    if riser and faller:
        caption_bits.append(
            f"Biggest riser: {riser['name']} ({riser['delta'] * 100:+.1f} pp). "
            f"Biggest faller: {faller['name']} ({faller['delta'] * 100:+.1f} pp)."
        )
    if item:
        caption_bits.append(f"Must-buy item: {item['name']} at {pct(item['win_rate'])} win rate.")
    if patch:
        caption_bits.append(short_patch)
        caption_bits.append(patch_line)
    caption_bits += [
        "",
        CREDIT + ".",
        DISCLAIMER,
        "",
        " ".join(HASHTAGS),
    ]
    story = Story(
        date_label=date_label,
        snapshot_key=snap["snapshot_key"],
        hook=hook,
        hook_sub=hook_sub,
        hook_voice=hook_voice,
        hook_duration=2.2,
        beats=beats,
        end_voice=end_voice,
        end_duration=2.2,
        caption="\n".join(caption_bits),
        script="",
        matches_label=matches_label,
    )
    story.script = build_script(story)
    # Default scene lengths before voice timing.
    for beat in story.beats:
        beat.duration = 3.1
    return story
