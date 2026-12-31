"""Render 1080x1920 vertical stat scenes with Pillow."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from stats import CREDIT, ROLE_LABEL, Beat, Story, fmt_compact, fmt_int, story_duration

W, H = 1080, 1920
FPS = 30

# Organic TikTok / Reels / Shorts overlays. Keep titles and numbers inside this box.
SAFE_L = 80
SAFE_R = 150
SAFE_T = 230
SAFE_B = 470
CONTENT_R = W - SAFE_R
CONTENT_B = H - SAFE_B

BG = (8, 10, 14)
PANEL = (18, 22, 30)
GOLD = (245, 197, 66)
CYAN = (61, 220, 255)
RED = (255, 77, 77)
WHITE = (244, 247, 250)
MUTED = (139, 149, 163)
BAR_COLORS = [
    (245, 197, 66),
    (61, 220, 255),
    (255, 122, 69),
    (132, 204, 22),
    (196, 132, 252),
    (248, 113, 113),
]

FONT_DIR = Path(__file__).resolve().parent / "fonts"
CJK_CANDIDATES = [
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"),
]


def clamp(x: float, a: float = 0.0, b: float = 1.0) -> float:
    return a if x < a else b if x > b else x


def ease_out(t: float) -> float:
    t = clamp(t)
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    t = clamp(t)
    return 3 * t * t - 2 * t * t * t


@lru_cache(maxsize=64)
def _load_font(path: str, size: int, weight: int, index: int = 0) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(path, size=size, index=index)
    try:
        axes = font.get_variation_axes()
    except Exception:
        return font
    values = []
    for axis in axes:
        name = axis.get("name", b"")
        if isinstance(name, bytes):
            name = name.decode("ascii", "ignore")
        name = name.lower()
        if "weight" in name:
            values.append(weight)
        elif "optical" in name:
            values.append(min(max(size, axis["minimum"]), axis["maximum"]))
        else:
            values.append(axis.get("default", axis["minimum"]))
    try:
        font.set_variation_by_axes(values)
    except Exception:
        pass
    return font


def display_font(size: int) -> ImageFont.FreeTypeFont:
    return _load_font(str(FONT_DIR / "Oswald.ttf"), size, 700)


def body_font(size: int, weight: int = 700) -> ImageFont.FreeTypeFont:
    return _load_font(str(FONT_DIR / "Inter.ttf"), size, weight)


@lru_cache(maxsize=1)
def cjk_font_path() -> str | None:
    for p in CJK_CANDIDATES:
        if p.exists():
            return str(p)
    return None


def cjk_font(size: int) -> ImageFont.FreeTypeFont | None:
    path = cjk_font_path()
    if not path:
        return None
    # Index 1 is Noto Sans CJK KR, which also covers JP/SC Han.
    try:
        return ImageFont.truetype(path, size=size, index=1)
    except Exception:
        return ImageFont.truetype(path, size=size, index=0)


def _has_glyph(font: ImageFont.FreeTypeFont, ch: str) -> bool:
    if ch.isspace():
        return True
    try:
        mask = font.getmask(ch)
        return mask.getbbox() is not None
    except Exception:
        return False


def text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> tuple[int, int]:
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0], box[3] - box[1]


def draw_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill,
    anchor: str = "lt",
    fallback: ImageFont.FreeTypeFont | None = None,
) -> None:
    if fallback is None or all(_has_glyph(font, ch) for ch in text):
        draw.text(xy, text, font=font, fill=fill, anchor=anchor)
        return
    # Mixed Latin + CJK: draw per character with fallback.
    # Anchor handling is approximate: measure total width first.
    widths = []
    fonts = []
    for ch in text:
        use = font if _has_glyph(font, ch) else fallback
        fonts.append(use)
        widths.append(text_size(draw, ch, use)[0])
    total = sum(widths)
    x, y = xy
    if anchor[0] == "m":
        x -= total / 2
    elif anchor[0] == "r":
        x -= total
    # vertical anchor: use the primary font
    for ch, use, w in zip(text, fonts, widths):
        draw.text((x, y), ch, font=use, fill=fill, anchor="l" + anchor[1] if len(anchor) > 1 else "lt")
        x += w


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines, cur = [], words[0]
    for word in words[1:]:
        trial = cur + " " + word
        if text_size(draw, trial, font)[0] <= max_w:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    lines.append(cur)
    return lines


@lru_cache(maxsize=1)
def background() -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    px = img.load()
    for y in range(H):
        shade = int(8 + 10 * (y / H))
        for x in range(0, W, 2):
            px[x, y] = (shade, shade + 2, shade + 6)
            if x + 1 < W:
                px[x + 1, y] = (shade, shade + 2, shade + 6)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    for i in range(-H, W, 46):
        d.line([(i, 0), (i + H, H)], fill=(255, 255, 255, 10), width=1)
    d.rectangle([0, 0, W, 12], fill=GOLD + (255,))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    return img.filter(ImageFilter.SMOOTH)


def new_frame() -> Image.Image:
    return background().copy()


def header(draw: ImageDraw.ImageDraw, story: Story) -> None:
    draw_text(draw, (SAFE_L, SAFE_T), "WARDOGS  WEEKLY", display_font(36), GOLD, anchor="lt")
    draw_text(
        draw,
        (CONTENT_R, SAFE_T + 4),
        story.date_label,
        body_font(26, 600),
        MUTED,
        anchor="rt",
    )
    draw_text(
        draw,
        (SAFE_L, SAFE_T + 48),
        f"{fmt_int(story.tracked)} TRACKED PLAYERS",
        body_font(24, 600),
        CYAN,
        anchor="lt",
    )


def footer_credit(draw: ImageDraw.ImageDraw) -> None:
    draw_text(
        draw,
        ((SAFE_L + CONTENT_R) / 2, CONTENT_B - 8),
        CREDIT,
        body_font(22, 600),
        MUTED,
        anchor="mb",
    )


def scene_hook(story: Story, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    # Hook copy is fully on screen from the first frame.
    y = 620
    for i, line in enumerate(story.hook.split("\n")):
        size = 92 if len(line) < 18 else 78
        font = display_font(size)
        color = GOLD if i == 0 else WHITE
        draw_text(draw, (W / 2, y + i * 110), line, font, color, anchor="mt")
    bar_w = int(420 * ease_out(min(1.0, t / 0.25)))
    draw.rectangle([W / 2 - bar_w / 2, 868, W / 2 + bar_w / 2, 876], fill=GOLD)
    sub_font = body_font(32, 600)
    sub_lines = wrap_text(draw, story.hook_sub, sub_font, CONTENT_R - SAFE_L)
    sy = 900
    for line in sub_lines:
        draw_text(draw, (W / 2, sy), line, sub_font, CYAN, anchor="mt")
        sy += 44
    footer_credit(draw)
    return img


def _bar_row(
    draw: ImageDraw.ImageDraw,
    y: int,
    rank: int,
    name: str,
    value: float,
    max_value: float,
    progress: float,
    value_label: str,
    color,
) -> None:
    left = SAFE_L
    right = CONTENT_R
    draw.rounded_rectangle([left, y, right, y + 118], radius=18, fill=PANEL)
    draw_text(draw, (left + 22, y + 59), f"{rank}", display_font(48), color, anchor="lm")
    name_font = body_font(34, 700)
    draw_text(
        draw,
        (left + 78, y + 32),
        name,
        name_font,
        WHITE,
        anchor="lt",
        fallback=cjk_font(34),
    )
    bar_left = left + 78
    bar_right = right - 24
    bar_top = y + 78
    bar_bot = y + 98
    draw.rounded_rectangle([bar_left, bar_top, bar_right, bar_bot], radius=8, fill=(32, 38, 48))
    frac = 0 if max_value <= 0 else (value / max_value) * ease_out(progress)
    fill_r = bar_left + max(12, int((bar_right - bar_left) * frac))
    draw.rounded_rectangle([bar_left, bar_top, fill_r, bar_bot], radius=8, fill=color)
    shown = value * ease_out(progress)
    draw_text(draw, (right - 24, y + 32), value_label.format(shown), display_font(36), color, anchor="rt")


def scene_kills(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 146), beat.title, display_font(58), WHITE, anchor="lt")
    draw_text(
        draw,
        (SAFE_L, SAFE_T + 220),
        "Community servers only. Not official matchmaking.",
        body_font(24, 600),
        MUTED,
        anchor="lt",
    )
    players = beat.payload["players"]
    if not players:
        draw_text(draw, (W / 2, 780), "NO RANKED KILLS", display_font(64), WHITE, anchor="mt")
        window = beat.payload.get("window") or "7d"
        label = {"7d": "Last 7 days", "30d": "Last 30 days", "all": "All recorded kills"}.get(window, "Last 7 days")
        draw_text(draw, (W / 2, 870), label, body_font(32, 600), MUTED, anchor="mt")
        footer_credit(draw)
        return img
    max_v = max(int(p["kills"] or 0) for p in players) or 1
    local = t / max(beat.duration, 0.1)
    for i, p in enumerate(players[:3]):
        progress = clamp((local - 0.04 * i) / 0.55)
        y = SAFE_T + 280 + i * 150
        _bar_row(
            draw,
            y,
            p["rank"],
            p["name"],
            float(p["kills"] or 0),
            float(max_v),
            progress,
            "{:,.0f}",
            BAR_COLORS[i % len(BAR_COLORS)],
        )
    footer_credit(draw)
    return img


def scene_top_levels(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 146), beat.title, display_font(64), WHITE, anchor="lt")
    players = beat.payload["players"]
    levels = [int(p["wardog_level"] or 0) for p in players]
    # Scale from just below the 5th place so close high-level bars still race.
    floor = max(0, min(levels) - 40)
    max_v = max(levels) or 1
    local = t / beat.duration
    for i, p in enumerate(players):
        delay = 0.04 * i
        progress = clamp((local - delay) / 0.55)
        y = SAFE_T + 240 + i * 132
        shown_level = float(p["wardog_level"] or 0)
        _bar_row(
            draw,
            y,
            p["rank"],
            p["display_name"],
            max(0.0, shown_level - floor),
            float(max(1, max_v - floor)),
            progress,
            "LV {:,.0f}",
            BAR_COLORS[i % len(BAR_COLORS)],
        )
        # Count-up label uses the real level, not the scaled bar value.
        draw.rectangle([CONTENT_R - 210, y + 18, CONTENT_R - 18, y + 62], fill=PANEL)
        counted = shown_level * ease_out(progress)
        draw_text(
            draw,
            (CONTENT_R - 24, y + 32),
            f"LV {counted:,.0f}",
            display_font(36),
            BAR_COLORS[i % len(BAR_COLORS)],
            anchor="rt",
        )
    footer_credit(draw)
    return img


def scene_xp_twist(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    twist = beat.payload["twist"]
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), RED, anchor="lt")
    title_font = display_font(58)
    y = SAFE_T + 150
    for line in wrap_text(draw, beat.title, title_font, CONTENT_R - SAFE_L):
        draw_text(draw, (SAFE_L, y), line, title_font, WHITE, anchor="lt")
        y += 68
    a = twist["level_leader"]
    b = twist["xp_leader"]
    if twist["mode"] == "xp_outlier":
        level_top = beat.payload.get("level_top") or []
        idx = min(max(int(b.get("rank") or 1) - 1, 0), max(len(level_top) - 1, 0))
        if level_top:
            a = level_top[idx]
        left_label = f"LEVEL #{a['rank']}"
        right_label = f"XP #{b['rank']}"
    elif twist["mode"] == "rank2_more_xp":
        left_label = "LEVEL #1"
        right_label = "LEVEL #2"
    else:
        left_label = "LEVEL LEADER"
        right_label = "XP LEADER"
    progress = ease_out(t / 0.7)
    cards = [
        (left_label, a, GOLD),
        (right_label, b, CYAN),
    ]
    for i, (label, p, color) in enumerate(cards):
        top = SAFE_T + 340 + i * 280
        draw.rounded_rectangle([SAFE_L, top, CONTENT_R, top + 250], radius=22, fill=PANEL)
        draw_text(draw, (SAFE_L + 28, top + 28), label, body_font(24, 700), color, anchor="lt")
        draw_text(
            draw,
            (SAFE_L + 28, top + 70),
            p["display_name"],
            display_font(52),
            WHITE,
            anchor="lt",
            fallback=cjk_font(52),
        )
        lv = int((p.get("wardog_level") or 0) * progress)
        xp = int((p.get("career_xp") or 0) * progress)
        draw_text(draw, (SAFE_L + 28, top + 150), f"LEVEL  {lv}", display_font(40), color, anchor="lt")
        draw_text(draw, (SAFE_L + 28, top + 198), f"XP  {fmt_int(xp)}", body_font(32, 700), MUTED, anchor="lt")
    footer_credit(draw)
    return img


def scene_richest(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    rich = beat.payload["leader"]
    rank = beat.payload.get("level_rank")
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), GOLD, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 146), "RICHEST TRACKED", display_font(58), WHITE, anchor="lt")
    draw_text(
        draw,
        (W / 2, SAFE_T + 280),
        rich["display_name"],
        display_font(72),
        GOLD,
        anchor="mt",
        fallback=cjk_font(72),
    )
    cash = int((rich.get("cash") or 0) * ease_out(t / 0.7))
    draw_text(draw, (W / 2, SAFE_T + 390), fmt_compact(cash), display_font(120), WHITE, anchor="mt")
    draw_text(draw, (W / 2, SAFE_T + 530), "CASH", body_font(28, 700), MUTED, anchor="mt")
    draw.rounded_rectangle([SAFE_L, SAFE_T + 600, CONTENT_R, SAFE_T + 760], radius=20, fill=PANEL)
    draw_text(
        draw,
        (W / 2, SAFE_T + 640),
        f"LEVEL {rich['wardog_level']}",
        display_font(48),
        CYAN,
        anchor="mt",
    )
    if rank:
        draw_text(
            draw,
            (W / 2, SAFE_T + 704),
            f"#{rank} ON THE LEVEL BOARD",
            body_font(28, 700),
            WHITE,
            anchor="mt",
        )
    # mini cash top 5
    players = beat.payload["players"]
    max_v = max(int(p["cash"] or 0) for p in players) or 1
    local = t / beat.duration
    for i, p in enumerate(players[:3]):
        y = SAFE_T + 790 + i * 70
        progress = clamp((local - 0.08 - i * 0.04) / 0.45)
        draw_text(
            draw,
            (SAFE_L, y),
            f"{p['rank']}  {p['display_name']}",
            body_font(26, 700),
            WHITE,
            anchor="lt",
            fallback=cjk_font(26),
        )
        bar_l, bar_r = SAFE_L + 280, CONTENT_R - 110
        draw.rounded_rectangle([bar_l, y + 8, bar_r, y + 28], radius=8, fill=(32, 38, 48))
        frac = (int(p["cash"] or 0) / max_v) * ease_out(progress)
        draw.rounded_rectangle(
            [bar_l, y + 8, bar_l + max(10, int((bar_r - bar_l) * frac)), y + 28],
            radius=8,
            fill=GOLD,
        )
        draw_text(
            draw,
            (CONTENT_R, y + 4),
            fmt_compact(int((p["cash"] or 0) * ease_out(progress))),
            body_font(24, 700),
            GOLD,
            anchor="rt",
        )
    footer_credit(draw)
    return img


def scene_roles(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 146), beat.title, display_font(60), WHITE, anchor="lt")
    roles = beat.payload["roles"]
    max_v = max(int(r["players"]) for r in roles) or 1
    most = beat.payload["most"]["role"]
    least = beat.payload["least"]["role"]
    local = t / beat.duration
    for i, r in enumerate(roles):
        y = SAFE_T + 250 + i * 118
        role = r["role"]
        color = GOLD if role == most else RED if role == least else BAR_COLORS[i % len(BAR_COLORS)]
        draw.rounded_rectangle([SAFE_L, y, CONTENT_R, y + 104], radius=16, fill=PANEL)
        label = ROLE_LABEL.get(role, role.upper())
        tag = "MOST" if role == most else "LEAST" if role == least else ""
        draw_text(draw, (SAFE_L + 22, y + 28), label, display_font(36), color, anchor="lt")
        if tag:
            draw_text(draw, (SAFE_L + 22, y + 68), tag, body_font(20, 700), MUTED, anchor="lt")
        progress = clamp((local - 0.03 * i) / 0.55)
        shown = int(r["players"] * ease_out(progress))
        draw_text(draw, (CONTENT_R - 22, y + 28), str(shown), display_font(40), WHITE, anchor="rt")
        bar_l, bar_r = SAFE_L + 220, CONTENT_R - 90
        draw.rounded_rectangle([bar_l, y + 70, bar_r, y + 86], radius=6, fill=(32, 38, 48))
        frac = (r["players"] / max_v) * ease_out(progress)
        draw.rounded_rectangle(
            [bar_l, y + 70, bar_l + max(8, int((bar_r - bar_l) * frac)), y + 86],
            radius=6,
            fill=color,
        )
    footer_credit(draw)
    return img


def scene_steam(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 146), "STEAM PLAYERS NOW", display_font(56), WHITE, anchor="lt")
    steam = int(beat.payload["steam"] * ease_out(t / 0.7))
    draw_text(draw, (W / 2, SAFE_T + 320), fmt_int(steam), display_font(120), GOLD, anchor="mt")
    usual = beat.payload.get("usual")
    tracker = beat.payload.get("tracker")
    note = "Concurrent players on Steam"
    if usual and beat.payload["steam"] < usual:
        note = f"Below the usual {fmt_int(usual)} for this hour"
    elif usual and beat.payload["steam"] > usual:
        note = f"Above the usual {fmt_int(usual)} for this hour"
    draw_text(draw, (W / 2, SAFE_T + 470), note, body_font(28, 600), MUTED, anchor="mt")
    if tracker:
        draw_text(
            draw,
            (W / 2, SAFE_T + 520),
            f"Tracker sees {fmt_int(tracker)} on official servers",
            body_font(26, 600),
            CYAN,
            anchor="mt",
        )
    hourly = beat.payload.get("hourly") or []
    if hourly:
        _sparkline(draw, hourly, SAFE_L, SAFE_T + 600, CONTENT_R - SAFE_L, 220, min(1.0, t / 0.8))
        draw_text(draw, (SAFE_L, SAFE_T + 840), "LAST 24 HOURS", body_font(22, 700), MUTED, anchor="lt")
    footer_credit(draw)
    return img


def scene_trend(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 146), beat.title, display_font(56), WHITE, anchor="lt")
    now = int(beat.payload["now"] * ease_out(t / 0.7))
    draw_text(draw, (W / 2, SAFE_T + 320), fmt_int(now), display_font(110), GOLD, anchor="mt")
    delta = beat.payload["delta"]
    color = CYAN if delta >= 0 else RED
    sign = "+" if delta >= 0 else ""
    draw_text(
        draw,
        (W / 2, SAFE_T + 470),
        f"{sign}{fmt_int(delta)} VS LAST WEEK",
        display_font(42),
        color,
        anchor="mt",
    )
    draw_text(
        draw,
        (W / 2, SAFE_T + 540),
        f"Last week: {fmt_int(beat.payload['then'])}",
        body_font(28, 600),
        MUTED,
        anchor="mt",
    )
    hourly = beat.payload.get("hourly") or []
    if hourly:
        _sparkline(draw, hourly, SAFE_L, SAFE_T + 620, CONTENT_R - SAFE_L, 220, min(1.0, t / 0.8))
    footer_credit(draw)
    return img


def scene_climbers(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), GOLD, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 146), beat.title, display_font(60), WHITE, anchor="lt")
    players = beat.payload["players"]
    max_v = max(int(p["gained"]) for p in players) or 1
    local = t / beat.duration
    for i, p in enumerate(players):
        progress = clamp((local - 0.04 * i) / 0.55)
        y = SAFE_T + 240 + i * 132
        _bar_row(
            draw,
            y,
            i + 1,
            p["display_name"],
            float(p["gained"]),
            float(max_v),
            progress,
            "+{:,.0f}",
            BAR_COLORS[i % len(BAR_COLORS)],
        )
    footer_credit(draw)
    return img


def scene_rarity(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 140), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    n = int(beat.payload["n250"] * ease_out(t / 0.65))
    draw_text(draw, (W / 2, SAFE_T + 360), str(n), display_font(180), GOLD, anchor="mt")
    draw_text(draw, (W / 2, SAFE_T + 580), "TRACKED PLAYERS", display_font(48), WHITE, anchor="mt")
    draw_text(draw, (W / 2, SAFE_T + 650), "AT LEVEL 250+", display_font(48), WHITE, anchor="mt")
    footer_credit(draw)
    return img


def scene_hourly(story: Story, beat: Beat, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    header(draw, story)
    draw_text(draw, (SAFE_L, SAFE_T + 110), beat.kicker, body_font(26, 700), CYAN, anchor="lt")
    draw_text(draw, (SAFE_L, SAFE_T + 146), beat.title, display_font(60), WHITE, anchor="lt")
    peak = beat.payload["peak"]
    draw_text(draw, (W / 2, SAFE_T + 320), fmt_int(peak["players"]), display_font(110), GOLD, anchor="mt")
    draw_text(draw, (W / 2, SAFE_T + 460), "PEAK IN THE LAST 24H", body_font(28, 700), MUTED, anchor="mt")
    _sparkline(draw, beat.payload["hourly"], SAFE_L, SAFE_T + 540, CONTENT_R - SAFE_L, 260, min(1.0, t / 0.8))
    footer_credit(draw)
    return img


def _sparkline(draw, hourly, x, y, w, h, progress: float) -> None:
    vals = [int(r["players"] or 0) for r in hourly]
    if len(vals) < 2:
        return
    lo, hi = min(vals), max(vals)
    span = max(1, hi - lo)
    draw.rounded_rectangle([x, y, x + w, y + h], radius=16, fill=PANEL)
    pts = []
    n = len(vals)
    reveal = max(2, int(n * ease_out(progress)))
    for i, v in enumerate(vals[:reveal]):
        px = x + 24 + (w - 48) * (i / (n - 1))
        py = y + h - 24 - (h - 48) * ((v - lo) / span)
        pts.append((px, py))
    if len(pts) >= 2:
        draw.line(pts, fill=CYAN, width=5)
    draw_text(draw, (x + 20, y + 16), f"PEAK {fmt_int(hi)}", body_font(20, 700), MUTED, anchor="lt")
    draw_text(draw, (x + w - 20, y + 16), f"LOW {fmt_int(lo)}", body_font(20, 700), MUTED, anchor="rt")


def scene_end(story: Story, t: float) -> Image.Image:
    img = new_frame()
    draw = ImageDraw.Draw(img)
    appear = ease_out(t / 0.25)
    draw_text(draw, (W / 2, 560), "FOLLOW FOR WEEKLY", display_font(52), MUTED, anchor="mt")
    draw_text(draw, (W / 2, 640), "WARDOGS STATS", display_font(78), GOLD, anchor="mt")
    bar_w = int(360 * appear)
    draw.rectangle([W / 2 - bar_w / 2, 760, W / 2 + bar_w / 2, 768], fill=CYAN)
    draw_text(draw, (W / 2, 840), CREDIT, body_font(32, 700), WHITE, anchor="mt")
    draw_text(draw, (W / 2, 890), "wardogstracker.gg", body_font(28, 600), CYAN, anchor="mt")
    draw_text(
        draw,
        (W / 2, 980),
        "Tracked players only. Unofficial fan stats.",
        body_font(24, 600),
        MUTED,
        anchor="mt",
    )
    return img


def render_beat(story: Story, beat: Beat, t: float) -> Image.Image:
    kind = beat.kind
    if kind == "kills":
        return scene_kills(story, beat, t)
    if kind == "top_levels":
        return scene_top_levels(story, beat, t)
    if kind == "xp_twist":
        return scene_xp_twist(story, beat, t)
    if kind == "richest":
        return scene_richest(story, beat, t)
    if kind == "roles":
        return scene_roles(story, beat, t)
    if kind == "steam_now":
        return scene_steam(story, beat, t)
    if kind == "player_trend":
        return scene_trend(story, beat, t)
    if kind == "climbers":
        return scene_climbers(story, beat, t)
    if kind == "rarity":
        return scene_rarity(story, beat, t)
    if kind == "hourly":
        return scene_hourly(story, beat, t)
    return scene_hook(story, t)


def timeline(story: Story) -> list[tuple[str, float, float, Beat | None]]:
    items: list[tuple[str, float, float, Beat | None]] = [("hook", 0.0, story.hook_duration, None)]
    t = story.hook_duration
    for beat in story.beats:
        items.append((beat.kind, t, t + beat.duration, beat))
        t += beat.duration
    items.append(("end", t, t + story.end_duration, None))
    return items


def apply_motion(img: Image.Image, local: float, duration: float) -> Image.Image:
    """Punch in at the cut, then a slow drift so the frame never sits still."""
    if local < 0.28:
        scale = 1.05 - 0.05 * ease_out(local / 0.28)
    else:
        scale = 1.0 + 0.018 * ease_in_out((local - 0.28) / max(0.05, duration - 0.28))
    if abs(scale - 1.0) < 0.001:
        return img
    nw, nh = int(W * scale), int(H * scale)
    zoomed = img.resize((nw, nh), Image.Resampling.BICUBIC)
    left = (nw - W) // 2
    top = (nh - H) // 2
    return zoomed.crop((left, top, left + W, top + H))


def draw_caption(img: Image.Image, text: str) -> Image.Image:
    if not text:
        return img
    draw = ImageDraw.Draw(img)
    font = display_font(40)
    lines = wrap_text(draw, text.upper(), font, CONTENT_R - SAFE_L - 36)
    lines = lines[:3]
    line_h = 48
    block_h = line_h * len(lines) + 24
    top = 1450 - block_h - 8
    draw.rounded_rectangle(
        [SAFE_L, top, CONTENT_R, top + block_h],
        radius=18,
        fill=(0, 0, 0),
    )
    y = top + 12
    for line in lines:
        # High-contrast stroke so captions stay readable over the scene.
        for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3), (-2, -2), (2, 2)):
            draw_text(draw, (W / 2 + dx, y + dy), line, font, (0, 0, 0), anchor="mt")
        draw_text(draw, (W / 2, y), line, font, WHITE, anchor="mt")
        y += line_h
    return img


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
    # Hard cut: the outgoing scene is fully gone before the next one draws.
    img = apply_motion(img, local, end - start)
    if caption:
        # Captions sit in the lower safe area; hide the small credit line so they don't collide.
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, CONTENT_B - 70, W, H], fill=BG)
        img = draw_caption(img, caption)
    return img
