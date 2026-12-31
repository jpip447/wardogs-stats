"""Original 9:16 Deep Dive briefing scenes. No game logos, art, or screenshots."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

VIDEO = Path(__file__).resolve().parents[2] / "video"
if str(VIDEO) not in sys.path:
    sys.path.insert(0, str(VIDEO))

from render import (  # noqa: E402
    CONTENT_B,
    CONTENT_R,
    FPS,
    H,
    SAFE_L,
    SAFE_T,
    W,
    apply_motion,
    body_font,
    clamp,
    display_font,
    draw_caption,
    draw_text,
    wrap_text,
)

from briefing import CREDIT, DISCLAIMER, Beat, Dive, Story, story_duration

BG = (10, 12, 16)
PANEL = (22, 26, 32)
AMBER = (232, 168, 56)
MOSS = (126, 196, 110)
TEAL = (78, 196, 186)
WARN = (232, 112, 72)
WHITE = (244, 247, 250)
MUTED = (150, 158, 168)
CARD = (28, 34, 40)

BIOME_TINT = {
    "Fungus Bogs": (46, 78, 42),
    "Hollow Bough": (36, 62, 70),
    "Magma Core": (92, 42, 28),
    "Glacial Strata": (42, 70, 96),
    "Crystalline Caverns": (62, 48, 88),
    "Radioactive Exclusion Zone": (70, 82, 36),
    "Dense Biozone": (40, 74, 52),
    "Sandblasted Corridors": (92, 74, 42),
    "Salt Pits": (78, 78, 70),
    "Azure Weald": (36, 58, 92),
}


def background(tint: tuple[int, int, int] = (28, 34, 40)) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.ellipse([-200, 200, 700, 1100], fill=tint + (50,))
    d.ellipse([500, 900, 1400, 1900], fill=(tint[0] // 2, tint[1] // 2, tint[2] // 2, 70))
    d.polygon([(0, 0), (W, 0), (W, 180), (0, 260)], fill=AMBER + (40,))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    return img.filter(ImageFilter.SMOOTH)


def new_frame(tint: tuple[int, int, int] = (28, 34, 40)) -> Image.Image:
    return background(tint).copy()


def header(draw: ImageDraw.ImageDraw, story: Story) -> None:
    draw_text(draw, (SAFE_L, SAFE_T), "HOXXES BRIEFING", display_font(34), AMBER, anchor="lt")
    draw_text(draw, (CONTENT_R, SAFE_T + 4), story.date_label, body_font(24, 600), MUTED, anchor="rt")
    draw_text(draw, (SAFE_L, SAFE_T + 40), "drgapi.com  ·  unofficial", body_font(18, 600), MUTED, anchor="lt")


def footer(draw: ImageDraw.ImageDraw) -> None:
    draw_text(draw, ((SAFE_L + CONTENT_R) / 2, CONTENT_B - 28), CREDIT, body_font(20, 600), MUTED, anchor="mb")
    draw_text(draw, ((SAFE_L + CONTENT_R) / 2, CONTENT_B - 4), DISCLAIMER, body_font(18, 600), MUTED, anchor="mb")


def scene_hook(story: Story, t: float) -> Image.Image:
    img = new_frame((70, 52, 24))
    draw = ImageDraw.Draw(img)
    header(draw, story)
    y = SAFE_T + 220
    for line in story.hook.split("\n"):
        draw_text(draw, (W / 2, y), line, display_font(92), WHITE, anchor="mt")
        y += 110
    draw_text(draw, (W / 2, y + 30), story.normal.name.upper(), display_font(48), MOSS, anchor="mt")
    draw_text(draw, (W / 2, y + 100), story.normal.biome.upper(), body_font(28, 700), MUTED, anchor="mt")
    draw_text(draw, (W / 2, y + 190), story.elite.name.upper(), display_font(48), TEAL, anchor="mt")
    draw_text(draw, (W / 2, y + 260), story.elite.biome.upper(), body_font(28, 700), MUTED, anchor="mt")
    footer(draw)
    return img


def _stage_card(draw: ImageDraw.ImageDraw, dive: Dive, stage, top: int, accent) -> None:
    draw.rounded_rectangle([SAFE_L, top, CONTENT_R, top + 250], radius=20, fill=PANEL)
    draw_text(draw, (SAFE_L + 24, top + 18), f"STAGE {stage.stage_id}", body_font(22, 700), accent, anchor="lt")
    draw_text(draw, (SAFE_L + 24, top + 52), stage.primary.upper(), display_font(40), WHITE, anchor="lt")
    secondary = (stage.secondary or "No secondary").upper()
    draw_text(draw, (SAFE_L + 24, top + 108), f"SECONDARY  {secondary}", body_font(24, 700), MUTED, anchor="lt")
    warn = stage.warning.upper() if stage.warning else "NO WARNING"
    anom = stage.anomaly.upper() if stage.anomaly else "NO ANOMALY"
    draw_text(draw, (SAFE_L + 24, top + 156), f"WARNING  {warn}", body_font(24, 700), WARN if stage.warning else MUTED, anchor="lt")
    draw_text(draw, (SAFE_L + 24, top + 196), f"ANOMALY  {anom}", body_font(24, 700), TEAL if stage.anomaly else MUTED, anchor="lt")


def scene_dive(story: Story, beat: Beat, t: float) -> Image.Image:
    dive: Dive = beat.payload["dive"]
    tint = BIOME_TINT.get(dive.biome, (28, 34, 40))
    accent = TEAL if "Elite" in dive.dive_type else MOSS
    img = new_frame(tint)
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 78), beat.kicker, body_font(24, 700), accent, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 112), dive.name.upper(), display_font(56), WHITE, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 178), dive.biome.upper(), body_font(28, 700), AMBER, anchor="lt")
    for i, stage in enumerate(dive.stages[:3]):
        _stage_card(draw, dive, stage, SAFE_T + 228 + i * 262, accent)
    footer(draw)
    return img


def scene_tips(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame((58, 46, 28))
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 78), beat.kicker, body_font(24, 700), AMBER, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 114), "NOT OFFICIAL LOADOUTS", display_font(44), WHITE, anchor="lt")
    suggestions = beat.payload["suggestions"]
    for i, item in enumerate(suggestions[:3]):
        top = SAFE_T + 200 + i * 250
        draw.rounded_rectangle([SAFE_L, top, CONTENT_R, top + 226], radius=20, fill=PANEL)
        draw_text(draw, (SAFE_L + 24, top + 22), item.klass.upper(), display_font(40), AMBER, anchor="lt")
        because = f"FOR  {item.because.upper()}" if item.because and item.because != "general" else "GENERAL NOTE"
        draw_text(draw, (SAFE_L + 24, top + 74), because, body_font(22, 700), MUTED, anchor="lt")
        y = top + 112
        for line in wrap_text(draw, item.tip, body_font(26, 600), CONTENT_R - SAFE_L - 48)[:3]:
            draw_text(draw, (SAFE_L + 24, y), line, body_font(26, 600), WHITE, anchor="lt")
            y += 34
    footer(draw)
    return img


def scene_end(story: Story, t: float) -> Image.Image:
    img = new_frame((40, 36, 28))
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (W / 2, SAFE_T + 280), "DIVE WINDOW", body_font(26, 700), AMBER, anchor="mt")
    draw_text(draw, (W / 2, SAFE_T + 340), story.date_label, display_font(72), WHITE, anchor="mt")
    draw_text(draw, (W / 2, SAFE_T + 450), story.normal.name.upper(), display_font(44), MOSS, anchor="mt")
    draw_text(draw, (W / 2, SAFE_T + 520), story.elite.name.upper(), display_font(44), TEAL, anchor="mt")
    draw_text(draw, (W / 2, SAFE_T + 640), "FOLLOW FOR THE NEXT RESET", display_font(36), WHITE, anchor="mt")
    footer(draw)
    return img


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
    elif kind == "tips":
        img = scene_tips(story, beat, local)
    else:
        img = scene_dive(story, beat, local)
    img = apply_motion(img, local, end - start)
    if caption:
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, CONTENT_B - 70, W, H], fill=BG)
        img = draw_caption(img, caption)
    return img
