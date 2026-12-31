"""Shared natural-host phrasing for the weekly WARDOGS, Deadlock, and DRG videos.

Templates are full spoken sentences. A date key picks one template per beat so
the wording changes from week to week without being random on a rerun.
"""
from __future__ import annotations

_ONES = (
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen",
)
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def pick(date_key: str, options: list[str]) -> str:
    if not options:
        raise ValueError("no templates")
    stamp = date_key or "week"
    return options[sum(ord(ch) for ch in stamp) % len(options)]


def _under_100(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    if ones == 0:
        return _TENS[tens]
    return f"{_TENS[tens]}-{_ONES[ones]}"


def speak_number(n: int) -> str:
    n = int(n)
    sign = "minus " if n < 0 else ""
    n = abs(n)
    if n < 100:
        return sign + _under_100(n)
    if n < 1000:
        head, rest = divmod(n, 100)
        if rest == 0:
            return sign + f"{_ONES[head]} hundred"
        return sign + f"{_ONES[head]} hundred {_under_100(rest)}"
    if n < 10000:
        head, rest = divmod(n, 1000)
        if rest == 0:
            return sign + f"{_ONES[head]} thousand"
        return sign + f"{_ONES[head]} thousand {speak_number(rest)}"
    return sign + f"{n:,}"


def speak_percent(value: float) -> str:
    """Speak a 0-1 ratio or a 0-100 percentage as a natural percent."""
    pct = value * 100 if value <= 1 else value
    rounded = round(pct)
    if abs(pct - rounded) < 0.05:
        return f"{speak_number(int(rounded))} percent"
    whole = int(pct)
    tenth = int(round((pct - whole) * 10))
    if tenth == 10:
        return f"{speak_number(whole + 1)} percent"
    return f"{speak_number(whole)} point {speak_number(tenth)} percent"


def speak_cash(n: int) -> str:
    n = int(n)
    if n >= 1_000_000:
        millions = n / 1_000_000
        whole = int(millions)
        frac = millions - whole
        if abs(frac - 0.5) < 0.05:
            return f"{speak_number(whole)} and a half million"
        tenth = int(round(frac * 10))
        if tenth == 10:
            return f"{speak_number(whole + 1)} million"
        if tenth == 0:
            return f"{speak_number(whole)} million"
        return f"{speak_number(whole)} point {speak_number(tenth)} million"
    if n >= 1000:
        return f"{speak_number(int(round(n / 1000)))} thousand"
    return speak_number(n)


def speak_level(n: int) -> str:
    n = int(n)
    if 100 <= n <= 999:
        head, rest = divmod(n, 100)
        if rest == 0:
            return f"{_ONES[head]} hundred"
        if rest < 10:
            return f"{_ONES[head]} oh {_ONES[rest]}"
        return f"{_ONES[head]} {_under_100(rest)}"
    return speak_number(n)


def wardogs_kills(
    date_key: str,
    first: str,
    first_kills: str,
    second: str,
    second_kills: str,
    third: str,
    third_kills: str,
    period: str = "this week",
) -> str:
    return pick(date_key, [
        (
            f"Across every community server {period}, in first place we've got {first} with {first_kills} kills, "
            f"right behind them is {second} with {second_kills}, and rounding out the top three, {third} with {third_kills}."
        ),
        (
            f"Looking across the tracked community servers {period}, {first} leads with {first_kills} kills. "
            f"Right behind them, {second} has {second_kills}, and {third} rounds out the top three with {third_kills}."
        ),
        (
            f"On the community kill board {period}, {first} is out in front with {first_kills} kills. "
            f"{second} is right behind with {second_kills}, and rounding out the top three is {third} with {third_kills}."
        ),
    ])


def wardogs_level(date_key: str, name: str, level: str) -> str:
    return pick(date_key + "-level", [
        f"Meanwhile, {name} is still the level leader, sitting at {level}.",
        f"Over on the level board, {name} leads the tracked players at level {level}.",
        f"And the level leader this week is {name}, at {level}.",
    ])


def wardogs_cash_xp(date_key: str, cash_name: str, cash: str, xp_name: str | None, xp: str | None) -> str:
    if xp_name and xp:
        return pick(date_key + "-cash", [
            f"On cash, {cash_name} is holding {cash} cash. Meanwhile, {xp_name} leads career XP with {xp}.",
            f"The cash leader is {cash_name}, with {cash} cash. And {xp_name} is out in front on XP, at {xp}.",
        ])
    return pick(date_key + "-cash", [
        f"On cash, {cash_name} is holding {cash}.",
        f"The richest tracked player is {cash_name}, with {cash}.",
    ])


def wardogs_signoff(date_key: str) -> str:
    return pick(date_key + "-end", [
        "That's the week in WARDOGS. Follow for the next one.",
        "That's this week's WARDOGS board. Follow for the next update.",
    ])


def deadlock_hook(date_key: str, hero: str, win_rate: str) -> str:
    return pick(date_key, [
        f"Looking at this week's Deadlock meta, {hero} is on top with a {win_rate} win rate.",
        f"This week's Deadlock meta starts with {hero}, winning {win_rate} of their matches.",
        f"In Deadlock this week, {hero} leads the win-rate board at {win_rate}.",
    ])


def deadlock_movers(date_key: str, riser: str, faller: str) -> str:
    return pick(date_key + "-movers", [
        f"Meanwhile, {riser} is climbing, and {faller} slipped back.",
        f"Right behind that story, {riser} rose this week, while {faller} fell off.",
        f"{riser} is the riser to watch, and {faller} is the one who dropped.",
    ])


def deadlock_item(date_key: str, item: str, win_rate: str) -> str:
    return pick(date_key + "-item", [
        f"If you're buying one item, make it {item}. It's winning {win_rate} of the time.",
        f"The must-buy this week is {item}, sitting at a {win_rate} win rate.",
    ])


def deadlock_signoff(date_key: str) -> str:
    return pick(date_key + "-end", [
        "That's the weekly Deadlock meta. Follow for the next one.",
        "That's this week's Deadlock board. Follow for the next update.",
    ])


def drg_hook(date_key: str, dive: str, biome: str) -> str:
    return pick(date_key, [
        f"Alright miners, here's what's waiting on Hoxxes this week. The Deep Dive is {dive} out in the {biome}.",
        f"Alright miners, this week's Deep Dive is {dive}, out in the {biome}.",
        f"Here's the Hoxxes briefing. The Deep Dive this week is {dive}, in the {biome}.",
    ])


def drg_stages(date_key: str, dive_label: str, dive: str, biome: str, stages: list[str]) -> str:
    if not stages:
        body = "The stage list is still pending."
    elif len(stages) == 1:
        body = f"There's one stage, and it's {stages[0]}."
    elif len(stages) == 2:
        body = f"First up is {stages[0]}, and then {stages[1]}."
    else:
        middle = ", then ".join(stages[1:-1])
        body = f"First up is {stages[0]}, then {middle}, and the last stage is {stages[-1]}."
    lead = pick(date_key + dive_label, [
        f"The {dive_label} is {dive}, in the {biome}.",
        f"For the {dive_label}, you're headed to {dive} in the {biome}.",
    ])
    return f"{lead} {body}"


def drg_tips(date_key: str, tips: list[str]) -> str:
    joined = " ".join(tips)
    return pick(date_key + "-tips", [
        f"A couple of suggestions, and these are not official loadouts. {joined}",
        f"Here are a few suggestions only, not official loadouts. {joined}",
    ])


def drg_signoff(date_key: str) -> str:
    return pick(date_key + "-end", [
        "That's the Deep Dive briefing. Rock and stone, and follow for next week.",
        "Briefing complete. Rock and stone, miners.",
    ])
