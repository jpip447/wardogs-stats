"""Shared rate helpers for Deadlock snapshots."""
from __future__ import annotations

PLAYERS_PER_MATCH = 12


def win_rate(wins: int | None, matches: int | None) -> float | None:
    if not matches:
        return None
    return float(wins or 0) / float(matches)


def pick_rate(hero_matches: int | None, match_count: float | None) -> float | None:
    """Share of matches that included this hero.

    Deadlock currently fields unique heroes, so appearances / matches is the
    usual pick rate. match_count is total matches in the window.
    """
    if not hero_matches or not match_count:
        return None
    return float(hero_matches) / float(match_count)


def match_count_from_slots(slots: int | None) -> float | None:
    if not slots:
        return None
    return float(slots) / PLAYERS_PER_MATCH


def hour_floor(ts: int) -> int:
    return ts - (ts % 3600)
