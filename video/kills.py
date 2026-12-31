"""Combined 7-day kill board across tracked WARDOGS community servers.

WARDOGS Tracker has no public list endpoint, so the weekly job reads every page
of the public server list for tracked server ids, then calls the documented
GET /api/v1/servers/{server}/leaderboard?range=7d endpoint for each one.
If the 7-day boards are empty, it falls back to 30d and then all.
Requests stay under the 120 per minute limit. Each server response is a top-N
board, so the merged result is top kills across community servers, not every kill.
Official matchmaking servers do not publish kill feeds and are not included.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

TRACKER = "https://wardogstracker.gg"
LIST_URL = TRACKER + "/servers"
BOARD_URL = TRACKER + "/api/v1/servers/{server}/leaderboard?range={range}&limit=100"
WINDOWS = ("7d", "30d", "all")
USER_AGENT = "wardogs-stats-weekly-video/1.0"
# 120 requests/minute is the published cap. Stay a little under it.
MIN_INTERVAL = 0.6
SERVER_ID = re.compile(r"/servers/([0-9a-fA-F-]{36})")


@dataclass
class KillRow:
    key: str
    steam_id: str | None
    name: str
    kills: int
    servers: int


def _get(url: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json,text/html"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _ids_from_html(html: str) -> list[str]:
    ids: list[str] = []
    for match in SERVER_ID.findall(html):
        if match not in ids:
            ids.append(match)
    return ids


def list_server_ids(html: str | None = None) -> list[str]:
    if html is not None:
        return _ids_from_html(html)
    ids: list[str] = []
    page = 1
    while page <= 40:
        url = LIST_URL if page == 1 else f"{LIST_URL}?page={page}"
        status, body = _get(url)
        if status != 200:
            raise RuntimeError(f"server list page {page} returned HTTP {status}")
        text = body.decode("utf-8", "replace")
        new = [server_id for server_id in _ids_from_html(text) if server_id not in ids]
        ids.extend(new)
        if not new or f"page={page + 1}" not in text:
            break
        page += 1
        time.sleep(MIN_INTERVAL)
    return ids


def merge_boards(boards: list[dict]) -> list[KillRow]:
    merged: dict[str, KillRow] = {}
    for board in boards:
        for player in board.get("players") or []:
            steam = (player.get("steamId") or "").strip() or None
            name = (player.get("name") or "").strip() or "Unknown"
            key = f"id:{steam}" if steam else f"name:{name.casefold()}"
            kills = int(player.get("kills") or player.get("total_kills") or player.get("totalKills") or 0)
            row = merged.get(key)
            if row is None:
                merged[key] = KillRow(key=key, steam_id=steam, name=name, kills=kills, servers=1)
            else:
                row.kills += kills
                row.servers += 1
                if name and row.name == "Unknown":
                    row.name = name
    rows = sorted(merged.values(), key=lambda r: (-r.kills, r.name.casefold()))
    return rows


def _fetch_window(ids: list[str], window: str) -> tuple[list[dict], int, list[str]]:
    boards = []
    skipped = 0
    claimed: list[str] = []
    last = 0.0
    for server_id in ids:
        wait = MIN_INTERVAL - (time.monotonic() - last)
        if wait > 0:
            time.sleep(wait)
        url = BOARD_URL.format(server=server_id, range=window)
        status, body = _get(url)
        last = time.monotonic()
        if status == 429:
            time.sleep(2.0)
            status, body = _get(url)
            last = time.monotonic()
        if status == 404:
            skipped += 1
            continue
        if status != 200:
            skipped += 1
            claimed.append(server_id)
            continue
        claimed.append(server_id)
        try:
            payload = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            skipped += 1
            continue
        if payload.get("players"):
            boards.append(payload)
        else:
            skipped += 1
    return boards, skipped, claimed


def fetch_combined_kills() -> dict:
    ids = list_server_ids()
    chosen = "7d"
    boards: list[dict] = []
    skipped = 0
    claimed = ids
    for window in WINDOWS:
        boards, skipped, claimed = _fetch_window(claimed, window)
        chosen = window
        if boards:
            break
    rows = merge_boards(boards)
    return {
        "window": chosen,
        "servers_listed": len(ids),
        "servers_with_kills": len(boards),
        "servers_skipped": skipped,
        "players": [
            {"rank": i, "steam_id": row.steam_id, "name": row.name, "kills": row.kills, "servers": row.servers}
            for i, row in enumerate(rows, 1)
        ],
        "top_n_limit": 100,
    }
