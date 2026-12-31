"""Turn Steam patch posts into original summaries. Never paste the notes."""
from __future__ import annotations

import html
import re

from textfit import finish_sentence

BBCODE = re.compile(r"\[/?[^\]]+\]")
HTML_TAG = re.compile(r"<[^>]+>")
WS = re.compile(r"\s+")


def plain_text(raw: str | None) -> str:
    text = raw or ""
    text = html.unescape(text)
    text = BBCODE.sub(" ", text)
    text = HTML_TAG.sub(" ", text)
    text = WS.sub(" ", text).strip()
    return text


def mentioned_names(text: str, names: list[str]) -> list[str]:
    found = []
    lower = text.lower()
    for name in names:
        if not name or len(name) < 3:
            continue
        if re.search(r"\b" + re.escape(name.lower()) + r"\b", lower):
            found.append(name)
    # Longer names first so "Lady Geist" wins over a shorter overlap.
    found.sort(key=len, reverse=True)
    uniq = []
    for name in found:
        if name not in uniq:
            uniq.append(name)
    return uniq[:8]


def classify_title(title: str | None) -> str:
    t = (title or "").lower()
    if "hotfix" in t:
        return "hotfix"
    if "update" in t or "patch" in t:
        return "update"
    return "announcement"


def summarize_patch(post: dict, hero_names: list[str], item_names: list[str]) -> str:
    """Original wording only. Uses title, date, and which names appear."""
    title = (post.get("title") or "Untitled post").strip()
    kind = classify_title(title)
    body = plain_text(post.get("contents"))
    heroes = mentioned_names(body + " " + title, hero_names)
    items = mentioned_names(body + " " + title, item_names)

    if kind == "hotfix":
        lead = f"Valve shipped a hotfix titled \"{title}\"."
    elif kind == "update":
        lead = f"Valve posted a gameplay update titled \"{title}\"."
    else:
        lead = f"Valve posted a community announcement titled \"{title}\"."

    bits = [lead]
    if heroes:
        shown = ", ".join(heroes[:4])
        bits.append(f"The notes mention {shown}.")
    if items:
        shown = ", ".join(items[:4])
        bits.append(f"Item lines call out {shown}.")
    if not heroes and not items:
        if kind == "announcement":
            bits.append("It reads as an event or shop note more than a ranked balance pass.")
        else:
            bits.append("The post is a balance note; check the linked Steam page for the full list.")
    bits.append("This summary is original wording, not a paste of the patch notes.")
    return " ".join(bits)


def video_patch_line(post: dict | None, hero_names: list[str]) -> str:
    if not post:
        return "No new Steam patch post is stored yet."
    title = (post.get("title") or "a new patch").strip()
    kind = classify_title(title)
    body = plain_text(post.get("contents"))
    heroes = mentioned_names(body + " " + title, hero_names)
    if kind == "hotfix":
        line = finish_sentence(f"Latest Steam note is a hotfix: {title}")
    elif kind == "update":
        line = finish_sentence(f"Latest Steam note is an update: {title}")
    else:
        line = finish_sentence(f"Latest Steam note: {title}")
    if heroes:
        line += f" Names in the notes include {heroes[0]}."
    return line


def short_video_patch_line(post: dict | None) -> str:
    if not post or not post.get("title"):
        return "No new Steam patch post is stored yet."
    title = post["title"].strip()
    kind = classify_title(title)
    if kind == "hotfix":
        return finish_sentence(f"Latest note is a hotfix: {title}")
    if kind == "update":
        return finish_sentence(f"Latest note is an update: {title}")
    return finish_sentence(f"Latest Steam note: {title}")
