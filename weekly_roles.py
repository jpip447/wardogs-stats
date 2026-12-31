#!/usr/bin/env python3
"""Weekly WARDOGS role-level snapshot.

Enumerates every synced player on the WARDOGS Tracker level leaderboard, then
fetches /players/{steamId} for overall level and the six role levels. Writes a
dated compact history file, a latest summary, and site/data/roles.json.

Throttle defaults to about 100 requests/minute, under the 120/minute limit.
A full run is typically around 30 minutes.

Data from WARDOGS Tracker (https://wardogstracker.gg).
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
TRACKER_BASE = "https://wardogstracker.gg/api/v1"
STEAM_NEWS_URL = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
STEAM_APPID = 1867240
ROLES = ["assault", "medic", "recon", "support", "driver", "pilot"]
PAGE_SIZE = 100
USER_AGENT = "wardogs-stats-newsletter/0.2 (+weekly role snapshot; contact via GitHub repo)"
HISTORY_DIR = ROOT / "data" / "roles" / "history"
SUMMARY_PATH = ROOT / "data" / "roles" / "latest-summary.json"
SITE_PATH = ROOT / "site" / "data" / "roles.json"
PARTIAL_PATH = ROOT / "data" / "roles" / "partial.jsonl"
SEASONS_PATH = ROOT / "seasons.json"
DEFAULT_BUCKETS = [(0, 9), (10, 24), (25, 49), (50, 99), (100, None)]

log = logging.getLogger("wardogs.roles")


class FetchError(RuntimeError):
    pass


class Client:
    def __init__(self, min_interval: float = 0.6, max_retries: int = 5, timeout: float = 30.0):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.timeout = timeout
        self._last = 0.0
        self.request_count = 0

    def _throttle(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def get_json(self, url: str, params: dict | None = None, allow_404: bool = False):
        attempt = 0
        while True:
            attempt += 1
            self._throttle()
            self.request_count += 1
            retry_after = None
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as e:
                err = f"network error: {e}"
            else:
                if r.status_code == 200:
                    try:
                        return r.json()
                    except ValueError as e:
                        err = f"invalid JSON: {e}"
                elif r.status_code == 404 and allow_404:
                    return None
                elif r.status_code == 429 or r.status_code >= 500:
                    err = f"HTTP {r.status_code}"
                    ra = r.headers.get("Retry-After")
                    if ra:
                        try:
                            retry_after = float(ra)
                        except ValueError:
                            retry_after = None
                else:
                    raise FetchError(f"GET {r.url} -> HTTP {r.status_code}: {r.text[:200]}")
            if attempt > self.max_retries:
                raise FetchError(f"GET {url} failed after {attempt} attempts: {err}")
            delay = retry_after if retry_after is not None else min(60.0, 2.0 ** attempt)
            log.warning("%s for %s (attempt %d/%d); retrying in %.1fs",
                        err, url, attempt, self.max_retries + 1, delay)
            time.sleep(delay)


def display_name(name: str | None, steam_id: str) -> str:
    if name and str(name).strip():
        return str(name)
    return f"Player {steam_id[-4:]}"


def fetch_leaderboard_ids(client: Client) -> list[dict]:
    rows: list[dict] = []
    offset = 0
    total = None
    while True:
        data = client.get_json(
            f"{TRACKER_BASE}/leaderboard",
            params={"sort": "level", "limit": PAGE_SIZE, "offset": offset},
        )
        if not isinstance(data, dict) or not isinstance(data.get("players"), list):
            raise FetchError(f"unexpected leaderboard shape: {str(data)[:200]}")
        if total is None:
            total = int(data.get("total") or 0)
        page = data["players"]
        rows.extend(page)
        offset += PAGE_SIZE
        if not page or offset >= total or offset > 10000:
            break
    seen, out = set(), []
    for row in rows:
        sid = str(row.get("steamId") or "")
        if not sid or sid in seen:
            continue
        seen.add(sid)
        out.append(row)
    log.info("leaderboard: %d unique players (total=%s)", len(out), total)
    return out


def compact_player(steam_id: str, board_row: dict, profile: dict | None) -> list:
    player = (profile or {}).get("player") or {}
    stats = player.get("stats") or {}
    roles = stats.get("roles") or {}
    name = display_name(player.get("name") or board_row.get("name"), steam_id)
    overall = stats.get("wardogLevel")
    if overall is None:
        overall = board_row.get("wardogLevel")
    role_levels = []
    for role in ROLES:
        rv = roles.get(role) or {}
        role_levels.append(rv.get("level"))
    return [steam_id, name, overall, *role_levels]


def load_partial(path: Path) -> dict[str, list]:
    found: dict[str, list] = {}
    if not path.exists():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        found[str(row[0])] = row
    return found


def percentile(values: list[int], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    idx = (len(ordered) - 1) * p
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return float(ordered[lo])
    frac = idx - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def choose_buckets(levels: list[int]) -> list[tuple[int, int | None]]:
    if not levels:
        return DEFAULT_BUCKETS
    peak = max(levels)
    if peak >= 100:
        return DEFAULT_BUCKETS
    if peak >= 50:
        return [(0, 9), (10, 24), (25, 39), (40, 49), (50, None)]
    return [(0, 9), (10, 19), (20, 29), (30, 39), (40, None)]


def bucket_label(lo: int, hi: int | None) -> str:
    return f"{lo}+" if hi is None else f"{lo}-{hi}"


def histogram(levels: list[int], buckets: list[tuple[int, int | None]]) -> list[dict]:
    counts = [0] * len(buckets)
    for level in levels:
        for i, (lo, hi) in enumerate(buckets):
            if level >= lo and (hi is None or level <= hi):
                counts[i] += 1
                break
    return [
        {"bucket": bucket_label(lo, hi), "min": lo, "max": hi, "players": counts[i]}
        for i, (lo, hi) in enumerate(buckets)
    ]


def role_index(role: str) -> int:
    return 3 + ROLES.index(role)


def top_players(players: list[list], key_idx: int, limit: int) -> list[dict]:
    ranked = [p for p in players if p[key_idx] is not None]
    ranked.sort(key=lambda p: (-int(p[key_idx]), str(p[1]).lower(), str(p[0])))
    out = []
    for i, row in enumerate(ranked[:limit], 1):
        out.append({
            "rank": i,
            "steamId": row[0],
            "name": row[1],
            "level": row[key_idx],
            "overall": row[2],
        })
    return out


def load_history(history_dir: Path) -> list[dict]:
    snaps = []
    if not history_dir.exists():
        return snaps
    for path in sorted(history_dir.glob("*.json")):
        try:
            snaps.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as e:
            log.warning("skipping unreadable history file %s: %s", path, e)
    snaps.sort(key=lambda s: s.get("capturedAt") or s.get("date") or "")
    return snaps


def previous_snapshot(history: list[dict], current_date: str) -> dict | None:
    earlier = [s for s in history if (s.get("date") or "") < current_date]
    return earlier[-1] if earlier else None


def week_over_week(current: list[list], previous: dict | None) -> dict:
    if not previous:
        return {
            "ready": False,
            "reason": "Need a second weekly snapshot before week-over-week climbers and new top-10 entrants can be ranked.",
            "climbersOverall": [],
            "climbersByRole": {role: [] for role in ROLES},
            "newTop10Overall": [],
            "newTop5ByRole": {role: [] for role in ROLES},
        }
    prev_players = {row[0]: row for row in previous.get("players") or []}
    climbers_overall = []
    climbers_by_role = {role: [] for role in ROLES}
    for row in current:
        old = prev_players.get(row[0])
        if not old:
            continue
        if row[2] is not None and old[2] is not None and row[2] > old[2]:
            climbers_overall.append({
                "steamId": row[0],
                "name": row[1],
                "before": old[2],
                "after": row[2],
                "gained": row[2] - old[2],
            })
        for role in ROLES:
            idx = role_index(role)
            if row[idx] is None or old[idx] is None or row[idx] <= old[idx]:
                continue
            climbers_by_role[role].append({
                "steamId": row[0],
                "name": row[1],
                "before": old[idx],
                "after": row[idx],
                "gained": row[idx] - old[idx],
            })
    climbers_overall.sort(key=lambda r: (-r["gained"], r["name"]))
    for role in ROLES:
        climbers_by_role[role].sort(key=lambda r: (-r["gained"], r["name"]))
        climbers_by_role[role] = climbers_by_role[role][:10]

    prev_top10 = {p["steamId"] for p in top_players(previous.get("players") or [], 2, 10)}
    new_top10 = [p for p in top_players(current, 2, 10) if p["steamId"] not in prev_top10]
    new_top5 = {}
    for role in ROLES:
        prev_top = {p["steamId"] for p in top_players(previous.get("players") or [], role_index(role), 5)}
        new_top5[role] = [p for p in top_players(current, role_index(role), 5) if p["steamId"] not in prev_top]
    return {
        "ready": True,
        "fromDate": previous.get("date"),
        "climbersOverall": climbers_overall[:10],
        "climbersByRole": climbers_by_role,
        "newTop10Overall": new_top10,
        "newTop5ByRole": new_top5,
    }


def load_seasons(path: Path) -> dict:
    if not path.exists():
        return {"todo": "Add season start dates.", "currentSeasonId": None, "seasons": []}
    return json.loads(path.read_text(encoding="utf-8"))


def fetch_steam_news(client: Client) -> list[dict]:
    try:
        data = client.get_json(
            STEAM_NEWS_URL,
            params={"appid": STEAM_APPID, "count": 30, "maxlength": 400, "format": "json"},
        )
    except FetchError as e:
        log.warning("steam news fetch failed: %s", e)
        return []
    items = ((data or {}).get("appnews") or {}).get("newsitems") or []
    out = []
    for item in items:
        ts = item.get("date")
        date = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d") if ts else None
        out.append({
            "title": item.get("title") or "",
            "date": date,
            "url": item.get("url"),
            "feed": item.get("feedlabel"),
        })
    return out


SEASON_NEWS_RE = re.compile(r"\b(season|update)\b", re.I)


def flag_possible_season(news: list[dict], seasons: dict) -> dict:
    known_starts = {s.get("start") for s in seasons.get("seasons") or [] if s.get("start")}
    hits = []
    for item in news:
        title = item.get("title") or ""
        if not SEASON_NEWS_RE.search(title):
            continue
        # Official-looking WARDOGS posts only; skip third-party headlines.
        if not title.upper().startswith("WARDOGS"):
            continue
        hits.append(item)
    latest_known = max(known_starts) if known_starts else None
    newer = [h for h in hits if h.get("date") and (latest_known is None or h["date"] > latest_known)]
    live = [h for h in newer if re.search(r"season\s*0*\d+.*live|now live", h.get("title") or "", re.I)]
    flagged = bool(live or newer)
    reason = None
    if live:
        reason = f"Steam news mentions a season going live after the latest configured start: {live[0]['title']}"
    elif newer:
        reason = f"Steam news mentions a season or update after the latest configured start: {newer[0]['title']}"
    return {
        "flagged": flagged,
        "reason": reason,
        "matches": newer[:8],
    }


def median_trend(history: list[dict], current_summary_roles: dict, current_date: str) -> list[dict]:
    points = []
    for snap in history:
        if snap.get("date") == current_date:
            continue
        roles = ((snap.get("summary") or {}).get("roles")) or {}
        point = {"date": snap.get("date")}
        for role in ROLES:
            point[role] = (roles.get(role) or {}).get("median")
        points.append(point)
    point = {"date": current_date}
    for role in ROLES:
        point[role] = (current_summary_roles.get(role) or {}).get("median")
    points.append(point)
    points.sort(key=lambda p: p.get("date") or "")
    return points


def build_summary(snapshot: dict, history: list[dict], seasons: dict, news_flag: dict) -> dict:
    players = snapshot["players"]
    role_stats = {}
    histograms = {}
    top_by_role = {}
    all_role_levels = []
    for role in ROLES:
        idx = role_index(role)
        levels = [int(p[idx]) for p in players if p[idx] is not None]
        all_role_levels.extend(levels)
        buckets = choose_buckets(levels)
        histograms[role] = histogram(levels, buckets)
        med = percentile(levels, 0.5)
        p90 = percentile(levels, 0.9)
        role_stats[role] = {
            "players": len(levels),
            "median": None if med is None else round(med, 1),
            "p90": None if p90 is None else round(p90, 1),
            "max": max(levels) if levels else None,
            "min": min(levels) if levels else None,
        }
        top_by_role[role] = top_players(players, idx, 5)

    overall_levels = [int(p[2]) for p in players if p[2] is not None]
    overall_med = percentile(overall_levels, 0.5)
    prev = previous_snapshot(history, snapshot["date"])
    wow = week_over_week(players, prev)
    highest_median_role = None
    highest_median_roles = []
    if role_stats:
        best = max((role_stats[role]["median"] or -1) for role in ROLES)
        highest_median_roles = [role for role in ROLES if role_stats[role]["median"] == best]
        highest_median_role = highest_median_roles[0] if highest_median_roles else None
    summary = {
        "generatedAt": snapshot["capturedAt"],
        "date": snapshot["date"],
        "capturedAt": snapshot["capturedAt"],
        "playerCount": snapshot["playerCount"],
        "fetched": snapshot["fetched"],
        "missing": snapshot["missing"],
        "requestCount": snapshot.get("requestCount"),
        "durationSec": snapshot.get("durationSec"),
        "topOverall": top_players(players, 2, 10),
        "topByRole": top_by_role,
        "roles": role_stats,
        "histograms": histograms,
        "overall": {
            "players": len(overall_levels),
            "median": None if overall_med is None else round(overall_med, 1),
            "p90": None if not overall_levels else round(percentile(overall_levels, 0.9), 1),
            "max": max(overall_levels) if overall_levels else None,
        },
        "highestMedianRole": highest_median_role,
        "highestMedianRoles": highest_median_roles,
        "weekOverWeek": wow,
        "medianTrend": median_trend(history, role_stats, snapshot["date"]),
        "seasons": seasons.get("seasons") or [],
        "currentSeasonId": seasons.get("currentSeasonId"),
        "possibleNewSeason": news_flag,
        "credit": "Data from WARDOGS Tracker",
        "creditUrl": "https://wardogstracker.gg",
    }
    return summary


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def run(args: argparse.Namespace) -> int:
    started = time.monotonic()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    captured_at = now.isoformat().replace("+00:00", "Z")
    date_key = args.date or now.strftime("%Y-%m-%d")
    client = Client(min_interval=args.min_interval)
    history_dir = Path(args.history_dir)
    partial_path = Path(args.partial)
    history_dir.mkdir(parents=True, exist_ok=True)

    board = fetch_leaderboard_ids(client)
    if args.limit:
        board = board[: args.limit]
    partial = load_partial(partial_path) if args.resume else {}
    if partial:
        log.info("resume: %d profiles already in %s", len(partial), partial_path)

    players: list[list] = []
    missing = 0
    partial_path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if args.resume and partial_path.exists() else "w"
    with partial_path.open(mode, encoding="utf-8") as partial_file:
        for i, row in enumerate(board, 1):
            sid = str(row.get("steamId"))
            if sid in partial:
                players.append(partial[sid])
                continue
            profile = client.get_json(f"{TRACKER_BASE}/players/{sid}", allow_404=True)
            if profile is None:
                missing += 1
            compact = compact_player(sid, row, profile)
            players.append(compact)
            partial_file.write(json.dumps(compact, ensure_ascii=False) + "\n")
            partial_file.flush()
            if i % 100 == 0 or i == len(board):
                log.info("profiles: %d/%d fetched, %d missing, requests=%d",
                         i, len(board), missing, client.request_count)

    duration = round(time.monotonic() - started, 1)
    snapshot = {
        "date": date_key,
        "capturedAt": captured_at,
        "playerCount": len(board),
        "fetched": len(players) - missing,
        "missing": missing,
        "requestCount": client.request_count,
        "durationSec": duration,
        "roles": ROLES,
        "players": players,
    }
    history = load_history(history_dir)
    seasons = load_seasons(Path(args.seasons))
    news = fetch_steam_news(client)
    news_flag = flag_possible_season(news, seasons)
    summary = build_summary(snapshot, history, seasons, news_flag)
    snapshot["summary"] = {
        "roles": summary["roles"],
        "highestMedianRole": summary["highestMedianRole"],
        "highestMedianRoles": summary["highestMedianRoles"],
        "topOverall": summary["topOverall"],
        "topByRole": summary["topByRole"],
    }

    history_path = history_dir / f"{date_key}.json"
    write_json(history_path, snapshot)
    write_json(Path(args.summary), summary)
    write_json(Path(args.site), summary)
    if partial_path.exists() and not args.keep_partial:
        partial_path.unlink()
    log.info(
        "wrote %s (%d players, %d missing) in %.1fs; highest median role=%s",
        history_path, len(players), missing, duration, summary.get("highestMedianRole"),
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", default=None, help="snapshot date key (default: today UTC)")
    ap.add_argument("--min-interval", type=float, default=0.6,
                    help="minimum seconds between HTTP requests (default 0.6 => ~100 req/min)")
    ap.add_argument("--limit", type=int, default=0, help="fetch only the first N leaderboard players (testing)")
    ap.add_argument("--history-dir", default=str(HISTORY_DIR))
    ap.add_argument("--summary", default=str(SUMMARY_PATH))
    ap.add_argument("--site", default=str(SITE_PATH))
    ap.add_argument("--partial", default=str(PARTIAL_PATH))
    ap.add_argument("--seasons", default=str(SEASONS_PATH))
    ap.add_argument("--resume", action="store_true", help="reuse data/roles/partial.jsonl if present")
    ap.add_argument("--keep-partial", action="store_true")
    ap.add_argument("--rebuild-summary", action="store_true",
                    help="rebuild summaries from the latest history file without fetching")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if args.rebuild_summary:
        history = load_history(Path(args.history_dir))
        if not history:
            log.error("no history files to rebuild from")
            return 1
        snapshot = history[-1]
        seasons = load_seasons(Path(args.seasons))
        previous = json.loads(Path(args.summary).read_text(encoding="utf-8")) if Path(args.summary).exists() else {}
        news_flag = previous.get("possibleNewSeason") or {"flagged": False, "reason": None, "matches": []}
        summary = build_summary(snapshot, history[:-1], seasons, news_flag)
        write_json(Path(args.summary), summary)
        write_json(Path(args.site), summary)
        log.info("rebuilt summaries from %s", snapshot.get("date"))
        return 0
    try:
        return run(args)
    except FetchError as e:
        log.error("weekly role snapshot failed: %s", e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
