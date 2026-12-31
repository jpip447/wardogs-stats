"""Deadlock 9:16 scenes. Drawing helpers come from the shared WARDOGS renderer."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

VIDEO = Path(__file__).resolve().parent.parent.parent / "video"
DEADLOCK = Path(__file__).resolve().parent
# Load the shared renderer by path so this folder's modules stay unambiguous.
if str(VIDEO) not in sys.path:
    sys.path.append(str(VIDEO))
if str(DEADLOCK) not in sys.path:
    sys.path.insert(0, str(DEADLOCK))

from render import (  # noqa: E402
    CONTENT_B,
    CONTENT_R,
    CYAN,
    GOLD,
    H,
    MUTED,
    PANEL,
    RED,
    SAFE_L,
    SAFE_T,
    W,
    WHITE,
    apply_motion,
    body_font,
    clamp,
    display_font,
    draw_caption,
    draw_text,
    ease_out,
    new_frame,
    wrap_text,
)
from story import CREDIT, DISCLAIMER, Beat, Story, story_duration  # noqa: E402
from textfit import clip_words  # noqa: E402

BAR_COLORS = [GOLD, CYAN, (255, 122, 69), (132, 204, 22), (196, 132, 252)]


def header(draw: ImageDraw.ImageDraw, story: Story) -> None:
    draw_text(draw, (SAFE_L, SAFE_T), "DEADLOCK  META", display_font(36), GOLD, anchor="lt")
    draw_text(draw, (CONTENT_R, SAFE_T + 4), story.date_label, body_font(26, 600), MUTED, anchor="rt")
    draw_text(draw, (SAFE_L, SAFE_T + 48), story.matches_label, body_font(24, 600), CYAN, anchor="lt")


def footer(draw: ImageDraw.ImageDraw) -> None:
    draw_text(draw, ((SAFE_L + CONTENT_R) / 2, CONTENT_B - 8), CREDIT, body_font(22, 600), MUTED, anchor="mb")


def scene_hook(story: Story, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    y = 620
    for i, line in enumerate(story.hook.split("\n")):
        shown = clip_words(line, 18) if i == 0 else line
        size = 92 if len(shown) < 18 else 72
        draw_text(draw, (W / 2, y + i * 110), shown, display_font(size), GOLD if i == 0 else WHITE, anchor="mt")
    bar_w = int(420 * ease_out(min(1.0, t / 0.25)))
    draw.rectangle([W / 2 - bar_w / 2, 868, W / 2 + bar_w / 2, 876], fill=GOLD)
    draw_text(draw, (W / 2, 910), story.hook_sub, body_font(32, 600), CYAN, anchor="mt")
    footer(draw)
    return img


def _bar_row(draw, y, rank, name, value, max_value, progress, label, color) -> None:
    left, right = SAFE_L, CONTENT_R
    draw.rounded_rectangle([left, y, right, y + 118], radius=18, fill=PANEL)
    draw_text(draw, (left + 22, y + 59), str(rank), display_font(48), color, anchor="lm")
    draw_text(draw, (left + 78, y + 32), clip_words(name, 16), body_font(34, 700), WHITE, anchor="lt")
    bar_left, bar_right = left + 78, right - 24
    draw.rounded_rectangle([bar_left, y + 78, bar_right, y + 98], radius=8, fill=(32, 38, 48))
    frac = 0 if max_value <= 0 else (value / max_value) * ease_out(progress)
    fill_r = bar_left + max(12, int((bar_right - bar_left) * frac))
    draw.rounded_rectangle([bar_left, y + 78, fill_r, y + 98], radius=8, fill=color)
    shown = value * ease_out(progress)
    draw_text(draw, (right - 24, y + 32), label.format(shown), display_font(36), color, anchor="rt")


def scene_top_hero(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    title_font = display_font(64)
    title_lines = wrap_text(draw, beat.title, title_font, CONTENT_R - SAFE_L)[:2]
    for i, line in enumerate(title_lines):
        draw_text(draw, (SAFE_L, SAFE_T + 146 + i * 68), line, title_font, WHITE, anchor="lt")
    board = beat.payload.get("board") or []
    local = t / max(beat.duration, 0.1)
    max_v = max((h["win_rate"] or 0) for h in board) or 1
    for i, hero in enumerate(board):
        progress = clamp((local - 0.04 * i) / 0.55)
        y = SAFE_T + 240 + i * 132
        _bar_row(
            draw,
            y,
            i + 1,
            hero["name"],
            (hero["win_rate"] or 0) * 100,
            max_v * 100,
            progress,
            "{:.1f}%",
            BAR_COLORS[i % len(BAR_COLORS)],
        )
    footer(draw)
    return img


def scene_movers(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 146), beat.title, display_font(58), WHITE, anchor="lt")
    progress = ease_out(t / 0.7)
    cards = [
        ("RISER", beat.payload["riser"], GOLD),
        ("FALLER", beat.payload["faller"], RED),
    ]
    for i, (label, row, color) in enumerate(cards):
        top = SAFE_T + 280 + i * 280
        draw.rounded_rectangle([SAFE_L, top, CONTENT_R, top + 250], radius=22, fill=PANEL)
        draw_text(draw, (SAFE_L + 28, top + 28), label, body_font(24, 700), color, anchor="lt")
        draw_text(draw, (SAFE_L + 28, top + 78), clip_words(row["name"], 16), display_font(56), WHITE, anchor="lt")
        delta = row["delta"] * 100 * progress
        draw_text(draw, (SAFE_L + 28, top + 160), f"{delta:+.1f} PP WIN RATE", display_font(40), color, anchor="lt")
    footer(draw)
    return img


def scene_pick(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    hero = beat.payload["hero"]
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    draw_text(draw, (W / 2, 700), clip_words(hero["name"], 16).upper(), display_font(72), WHITE, anchor="mt")
    shown = (hero["pick_rate"] or 0) * 100 * ease_out(t / 0.7)
    draw_text(draw, (W / 2, 820), f"{shown:.1f}%", display_font(96), GOLD, anchor="mt")
    draw_text(draw, (W / 2, 940), "PICK RATE", body_font(32, 700), MUTED, anchor="mt")
    footer(draw)
    return img


def scene_item(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    item = beat.payload["item"]
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), GOLD, anchor="lt")
    y = SAFE_T + 180
    item_font = display_font(64)
    item_lines = wrap_text(draw, item["name"].upper(), item_font, CONTENT_R - SAFE_L)
    if len(item_lines) > 2:
        item_lines = item_lines[:1] + [clip_words(" ".join(item_lines[1:]), 16)]
    for line in item_lines[:2]:
        draw_text(draw, (SAFE_L, y), line, item_font, WHITE, anchor="lt")
        y += 74
    shown = (item["win_rate"] or 0) * 100 * ease_out(t / 0.7)
    draw.rounded_rectangle([SAFE_L, 780, CONTENT_R, 1040], radius=22, fill=PANEL)
    draw_text(draw, (SAFE_L + 32, 820), "WIN RATE", body_font(24, 700), MUTED, anchor="lt")
    draw_text(draw, (SAFE_L + 32, 870), f"{shown:.1f}%", display_font(80), GOLD, anchor="lt")
    meta = f"TIER {item.get('tier') or '—'}   {item.get('matches') or 0:,} MATCHES"
    draw_text(draw, (SAFE_L + 32, 980), meta, body_font(26, 600), CYAN, anchor="lt")
    footer(draw)
    return img


def scene_patch(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    patch = beat.payload.get("patch") or {}
    y = SAFE_T + 180
    title_font = display_font(52)
    title_lines = wrap_text(draw, beat.title, title_font, CONTENT_R - SAFE_L)[:2]
    for line in title_lines:
        draw_text(draw, (SAFE_L, y), line, title_font, WHITE, anchor="lt")
        y += 64
    source_title = patch.get("title") or ""
    if source_title:
        source_font = body_font(28, 600)
        source_lines = wrap_text(draw, source_title, source_font, CONTENT_R - SAFE_L)
        if len(source_lines) > 2:
            source_lines = source_lines[:1] + [clip_words(" ".join(source_lines[1:]), 28)]
        for line in source_lines[:2]:
            draw_text(draw, (SAFE_L, y), line, source_font, MUTED, anchor="lt")
            y += 40
    note = beat.payload.get("line") or ""
    ny = 780
    for line in wrap_text(draw, note, body_font(30, 600), CONTENT_R - SAFE_L)[:5]:
        draw_text(draw, (SAFE_L, ny), line, body_font(30, 600), MUTED, anchor="lt")
        ny += 42
    footer(draw)
    return img


def scene_end(story: Story, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    appear = ease_out(t / 0.25)
    draw_text(draw, (W / 2, 540), "FOLLOW FOR WEEKLY", display_font(48), MUTED, anchor="mt")
    draw_text(draw, (W / 2, 620), "DEADLOCK META", display_font(72), GOLD, anchor="mt")
    bar_w = int(360 * appear)
    draw.rectangle([W / 2 - bar_w / 2, 740, W / 2 + bar_w / 2, 748], fill=CYAN)
    draw_text(draw, (W / 2, 820), CREDIT, body_font(32, 700), WHITE, anchor="mt")
    draw_text(draw, (W / 2, 870), "deadlock-api.com", body_font(28, 600), CYAN, anchor="mt")
    for i, line in enumerate(wrap_text(draw, DISCLAIMER, body_font(24, 600), CONTENT_R - SAFE_L)):
        draw_text(draw, (W / 2, 960 + i * 36), line, body_font(24, 600), MUTED, anchor="mt")
    return img


def render_beat(story: Story, beat: Beat, t: float) -> Image.Image:
    return {
        "top_hero": scene_top_hero,
        "movers": scene_movers,
        "top_pick": scene_pick,
        "item": scene_item,
        "patch": scene_patch,
    }.get(beat.kind, scene_top_hero)(story, beat, t)


def timeline(story: Story) -> list[tuple[str, float, float, Beat | None]]:
    items: list[tuple[str, float, float, Beat | None]] = [("hook", 0.0, story.hook_duration, None)]
    t = story.hook_duration
    for beat in story.beats:
        items.append((beat.kind, t, t + beat.duration, beat))
        t += beat.duration
    items.append(("end", t, t + story.end_duration, None))
    return items


def frame_at(story: Story, seconds: float, caption: str = "") -> Image.Image:
    items = timeline(story)
    total = story_duration(story)
    seconds = clamp(seconds, 0, total - 1e-6)
    current = items[-1]
    for item in items:
        if item[1] <= seconds < item[2]:
            current = item
            break
    kind, start, end, beat = current
    local = seconds - start
    if kind == "hook":
        img = scene_hook(story, local)
    elif kind == "end":
        img = scene_end(story, local)
    else:
        img = render_beat(story, beat, local)
    img = apply_motion(img, local, end - start)
    if caption:
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, CONTENT_B - 70, W, H], fill=(8, 10, 14))
        img = draw_caption(img, caption)
    return img
