"""On-screen text helpers that never cut a word in half."""
from __future__ import annotations

import re

ELLIPSIS = "..."


def clip_words(text: str, max_chars: int) -> str:
    """Shorten text at a word boundary. Adds an ellipsis only when needed."""
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if max_chars <= 0 or len(raw) <= max_chars:
        return raw
    budget = max_chars - len(ELLIPSIS)
    if budget <= 0:
        return ELLIPSIS[:max_chars]
    words = raw.split(" ")
    kept: list[str] = []
    for word in words:
        trial = " ".join(kept + [word])
        if len(trial) > budget:
            break
        kept.append(word)
    if not kept:
        # A single word longer than the budget: keep the whole word rather than
        # slicing it. Callers that need a hard pixel limit should wrap instead.
        return words[0]
    return " ".join(kept) + ELLIPSIS


def wrap_words(text: str, max_chars: int, max_lines: int = 2) -> list[str]:
    """Wrap on spaces. If more lines remain, ellipsize the last line at a word boundary."""
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if not raw:
        return [""]
    words = raw.split(" ")
    lines: list[str] = []
    current = ""
    for i, word in enumerate(words):
        trial = word if not current else current + " " + word
        if len(trial) <= max_chars:
            current = trial
            continue
        if current:
            lines.append(current)
        current = word
        if len(lines) == max_lines - 1:
            rest = " ".join([current] + words[i + 1 :])
            lines.append(clip_words(rest, max_chars) if len(rest) > max_chars else rest)
            return lines
    if current:
        lines.append(current)
    return lines[:max_lines]


def patch_headline(title: str | None) -> str:
    """Short original on-screen headline for a Steam post. Never a sliced title."""
    low = (title or "").lower()
    if not low.strip():
        return "NO PATCH POST"
    if "hotfix" in low:
        return "STREET BRAWL HOTFIX" if "street brawl" in low else "GAMEPLAY HOTFIX"
    if "update" in low or "patch" in low:
        return "GAMEPLAY UPDATE"
    if "broker" in low or "holiday" in low:
        return "HOLIDAY SHOP EVENT LIVE"
    return "NEW STEAM NOTE"


def finish_sentence(text: str) -> str:
    """Add a period unless the text already ends with sentence punctuation."""
    raw = (text or "").rstrip()
    if not raw:
        return raw
    if raw.endswith((".", "!", "?", "…")):
        return raw
    return raw + "."
