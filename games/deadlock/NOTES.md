# Deadlock API notes (captured 2026-12-31)

Community API: https://api.deadlock-api.com (docs at `/docs`, OpenAPI at `/openapi.json`).
Free, no key for normal use. Not endorsed by Valve.

## What we pull

| Need | Endpoint | Notes |
|---|---|---|
| Hero win/pick | `GET /v1/analytics/hero-stats` | Default window is 30 days. We request a 7-day window so daily snapshots compare cleanly. `wins`/`matches` give win rate. |
| Rank brackets | same, `bucket=avg_badge` | Badge is `tier * 10 + subtier` (e.g. 11–16 Initiate). Bucket `0` is unranked / unknown. |
| Item popularity / WR | `GET /v1/analytics/item-stats` | Cached 1 hour. We set `min_matches=500`. |
| Popular builds | `GET /v1/analytics/hero-build-stats` and `GET /v1/builds?sort_by=weekly_favorites` | Build stats are match performance. `/v1/builds` adds names and weekly favorites. |
| Names | `/v1/assets/heroes`, `/v1/assets/items`, `/v1/assets/ranks` | Asset payloads include image URLs. We store names only. No Valve art is downloaded. |
| Activity | `/v1/analytics/game-stats`, `/v1/info`, `/v1/matches/active` | Match volume and unique players. Watch-tab active matches are the top 200 live games, not a concurrent player count. |
| Patch notes | Steam `ISteamNews/GetNewsForApp` app 1422450 | Deduped by `gid`. |

## Pick rate

On `bucket=no_bucket`, `matches_per_bucket` equals the hero's own `matches`, so it is not a denominator.
`bucket_matches_since_first_day` is the sum of hero appearances in the window.
Pick rate = hero matches / (that sum / 12), or hero matches / `game-stats.total_matches` when that total is stored.

## Player counts

`ISteamUserStats/GetNumberOfCurrentPlayers` for app 1422450 returns HTTP 404 `{"response":{"result":42}}`.
Valve does not publish a concurrent count for this playtest app through that endpoint.

The pull stores:

- match volume from deadlock-api.com (`game-stats`, `info.fetched_matches_per_day`)
- optional concurrent players from OpenSteamDB's public JSON (`https://opensteamdb.com/api/apps/1422450/series?range=48h`), labeled as an unofficial Steam chart. If that request fails, `steam_players` stays NULL.

## Rate limits (from the OpenAPI description)

Analytics routes share a ClickHouse budget: 26,000 MB/min and 65,000 MB/h per IP, at most 16 concurrent requests. Cached responses cost almost nothing. 429/503/504 include `Retry-After`.

The daily pull is sequential, waits at least 1 second between requests, and stays far under that budget. One item-stats call read about 446 MB compressed on 2026-12-31.

## Attribution

The OpenAPI disclaimer asks users not to present the project as Valve-endorsed.
Credit used in this pipeline: **Data from deadlock-api.com**.
**Unofficial fan content, not affiliated with Valve.**

## Terms

Main stats API: no registration, MIT-licensed server code.
`live.deadlock-api.com` has separate paid terms; this pipeline does not use that service.
