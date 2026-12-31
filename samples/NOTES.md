# API samples and observed response shapes (captured Dec 30, 2026, ~4:53 to 5:00 PM ET)

All requests went to the documented API endpoints with a descriptive User-Agent, spaced about 1 to 1.5 s apart.

## Files

| File | Endpoint |
|---|---|
| `openapi.json` | `GET /api/v1/openapi.json` |
| `llms.txt` | `https://wardogstracker.gg/llms.txt` |
| `status.json`, `status.headers` | `GET /api/v1/status` |
| `leaderboard_sort_level_limit_100_offset_0.json` | first page of the level leaderboard |
| `probe_sort_{xp,cash,gold,unlocks}.json` | first page (default 50) of each other sort |
| `probe_sort_{assault,kills}.json` | invalid sorts, HTTP 400 |
| `probe_sort_level_limit_101.json` | limit above the maximum |
| `probe_sort_level_limit_1_offset_2530.json`, `..._offset_10000.json` | end of the board and past the end |
| `leaderboard_full_all_sorts.json` | every page of all five sorts (about 3.7 MB) |
| `player_76561198065330109.json` | `GET /api/v1/players/{steamId}` for the level #1 player |
| `player_notfound.json` | unknown SteamID, HTTP 404 |
| `steam_players.json` | Steam current players for app 1867240 |
| `steam_storesearch.json`, `steam_appdetails.json` | used to confirm the Steam app id |

## GET /api/v1/status

```
overall: "ok" | "degraded" | "down" | "unknown"
servers: { health, summary, detail, checkedAt, players, officialServers, usualPlayers }
login:   { health, summary, detail, checkedAt, latencyMs }
playersHourly: [24 integers]   // last 24 hours, oldest first
page, source, url, docs
```
Observed: overall ok, 34,225 players on 353 official servers, usual 32,996.

## GET /api/v1/leaderboard?sort=&limit=&offset=

```
sort, total, offset, limit, source, url, docs
players: [ { rank, steamId, name, avatarUrl, wardogLevel, careerXp, cash, gold, unlocks, syncedAt } ]
```

Observed:

- `total` = 2,536 at first check, 2,537 a few minutes later. All five sorts return the same set of players.
- `sort` accepts only `level`, `xp`, `cash`, `gold`, `unlocks`. There is **no role leaderboard**.
  `sort=assault` and `sort=kills` return HTTP 400: `{"error":"sort must be one of: level, xp, cash, gold, unlocks."}`
- Role levels (assault, medic, recon, support, driver, pilot) appear only on `/players/{steamId}`.
- `limit=101` is silently clamped to 100 (HTTP 200, `limit: 100`), not rejected.
- `offset` past the end returns HTTP 200 with an empty `players` list.
- `rank` is a unique position (1..N), not a competition rank. Ties are common: 2,308 of 2,535 adjacent
  pairs on the level board share a level. Within a level, career XP is non-increasing.
- One player (rank 2347 on the level board) has `name: null` and `avatarUrl: null`.
- `cash` and `gold` were never null across the full board, although the docs say they are null when hidden.
- Level and XP leaders differ: level #1 "~ SmOk3 ~" is level 282 with 10,752,981 XP, while
  XP #1 "Tescaro" is level 271 with 10,908,907 XP.
- 10 players are level 0. `syncedAt` ranges from 2026-11-12 to 2026-12-30, so some rows are weeks stale.
- Stats only change when a player syncs. Between two snapshots 8 minutes apart, only 1 of 2,536 players
  had a new `syncedAt`.

## GET /api/v1/players/{steamId}

```
player: { steamId, name, avatarUrl, avatarFrame, profileUrl, unlocksUrl, twitch,
          stats: { wardogLevel, careerXp, cash, gold, unlocks,
                   roles: { assault|medic|recon|support|driver|pilot: { level, xp } }, syncedAt } | null,
          achievements, leaderboardRank, leaderboardPlayers,
          clan: { tag, name, ... } | null }
source, url, docs
```
Unknown or private SteamID: HTTP 404 `{"error":"No public WARDOGS Tracker profile for this SteamID."}`
Undocumented extras seen in the real response: `avatarFrame`, `unlocksUrl`, `clan`.

## Steam

`GET https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid=1867240`
returns `{"response":{"player_count":39726,"result":1}}`.
Steam's store search lists 1867240 "WARDOGS", 4809960 "WARDOGS - Supporter Pack" and 1247160 "WarDogs: Red's Return" (a different game).

Steam's count (about 39.3k to 39.7k) ran about 5k higher than the tracker's `servers.players`
(about 34.0k on official servers). The tracker figure is described as players on official servers.

## Rate limiting and caching

- Docs: 120 requests/minute per IP, 429 with `Retry-After`. No 429 was hit.
- 200 responses carry no rate-limit headers. `cache-control: public, s-maxage=60, stale-while-revalidate=300`.
