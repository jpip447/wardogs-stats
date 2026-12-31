"""Steam public endpoints for Deep Rock Galactic (app 548430)."""
from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timezone

from fetch import Client, FetchError

log = logging.getLogger("drg.steam")

STEAM_APPID = 548430
PLAYERS_URL = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/"
ACH_PCT_URL = "https://api.steampowered.com/ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2/"
NEWS_URL = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
ACH_PAGE_URL = "https://steamcommunity.com/achievements/548430"

_NAME_RE = re.compile(r'\\"api_name\\":\\"([^\\]+)\\",\\"name\\":\\"([^\\]+)\\"')
_NAME_RE_PLAIN = re.compile(r'"api_name":"([^"]+)","name":"([^"]+)"')


def fetch_players(client: Client) -> tuple[int | None, int | None]:
    data = client.get_json(PLAYERS_URL, params={"appid": STEAM_APPID})
    resp = (data or {}).get("response") or {}
    log.info("steam players: count=%s result=%s", resp.get("player_count"), resp.get("result"))
    return resp.get("player_count"), resp.get("result")


def fetch_achievement_names(client: Client) -> dict[str, str]:
    text = client.get_text(ACH_PAGE_URL)
    pairs = _NAME_RE.findall(text) or _NAME_RE_PLAIN.findall(text)
    names = {api: html.unescape(name) for api, name in pairs}
    log.info("achievement names: %d readable titles from Steam community", len(names))
    if not names:
        raise FetchError("could not parse readable achievement names from Steam community")
    return names


def fetch_achievement_percents(client: Client) -> list[dict]:
    data = client.get_json(ACH_PCT_URL, params={"gameid": STEAM_APPID})
    rows = ((data or {}).get("achievementpercentages") or {}).get("achievements") or []
    out = []
    for row in rows:
        try:
            pct = float(row.get("percent"))
        except (TypeError, ValueError):
            pct = None
        out.append({"api_name": row.get("name"), "percent": pct})
    log.info("achievement percents: %d rows", len(out))
    return out


def fetch_news(client: Client, count: int = 20) -> list[dict]:
    data = client.get_json(
        NEWS_URL,
        params={
            "appid": STEAM_APPID,
            "count": count,
            "maxlength": 0,
            "feeds": "steam_community_announcements",
        },
    )
    items = ((data or {}).get("appnews") or {}).get("newsitems") or []
    out = []
    for item in items:
        if item.get("feedname") and item.get("feedname") != "steam_community_announcements":
            continue
        ts = item.get("date")
        published = None
        if ts:
            published = datetime.fromtimestamp(int(ts), tz=timezone.utc).replace(microsecond=0)
            published = published.isoformat().replace("+00:00", "Z")
        # Store metadata only. Do not keep announcement or patch-note body text.
        out.append({
            "gid": str(item.get("gid")),
            "title": (item.get("title") or "").strip(),
            "url": item.get("url"),
            "author": item.get("author"),
            "published_at": published,
            "feed": item.get("feedname") or "steam_community_announcements",
        })
    log.info("official news: %d community announcements", len(out))
    return out
