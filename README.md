# WARDOGS stats: daily data pull

Daily snapshots of WARDOGS game stats for a stats newsletter. This is an
**unofficial fan project**. It is not affiliated with BULKHEAD, Team17, or
WARDOGS Tracker.

Sources:

- **WARDOGS Tracker Stats API**: `https://wardogstracker.gg/api/v1` (free, no key,
  120 requests/minute per IP). Used: `/status`, `/leaderboard`, `/players/{steamId}`.
- **Steam Web API**: `ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid=1867240`
  (public, no key). 1867240 is WARDOGS by BULKHEAD / Team17.

> **Data from [WARDOGS Tracker](https://wardogstracker.gg)**
>
> Their terms allow free use, including on monetized channels, as long as this credit
> appears once where readers can see it (newsletter footer, site footer or About page)
> and requests stay at a reasonable rate. Don't present the data as official.
> The tracker only covers players who signed in there and synced, so leaderboards are a
> sample of the player base, not every WARDOGS player.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run a pull

```bash
.venv/bin/python pull.py
```

One run takes about 4 minutes with the default settings. It makes about 232 requests,
spaced at least 1 second apart (at most about 60 per minute, half the 120/minute limit).

What it does:

1. Fetches `/status`: overall health, players online, official servers, the usual count
   for this hour, and the last 24 hours of hourly player counts.
2. Fetches every page of the global leaderboard (100 rows per page) for each sort:
   `level`, `xp`, `cash`, `gold`, `unlocks`. There is no role leaderboard in the API.
3. Fetches the Steam concurrent player count.
4. Fetches `/players/{steamId}` for the top 100 players by level to get their six role
   levels (assault, medic, recon, support, driver, pilot). Change this with
   `--roles N`, `--roles all` or `--roles 0`. `all` means about 2,500 extra requests,
   roughly 45 minutes at the default pacing.
5. Writes everything as one snapshot into `data/wardogs.db`, in a single transaction.

Options:

| Flag | Default | Meaning |
|---|---|---|
| `--db` | `data/wardogs.db` | SQLite file |
| `--snapshot-key` | today's UTC date | Idempotency key. Re-running with the same key replaces that snapshot instead of adding a duplicate. |
| `--roles` | `100` | `N`, `all`, or `0` to skip role profiles |
| `--min-interval` | `1.0` | Minimum seconds between HTTP requests |
| `--sorts` | all five | Comma-separated subset of leaderboard sorts |
| `--log-file` | `logs/pull.log` | Log file (also logs to stdout) |

Retries: network errors, HTTP 429 and 5xx are retried up to 5 times with exponential
backoff, honoring `Retry-After`. Other 4xx errors fail immediately. If the tracker
fails, nothing is written. If Steam or the role fetch fails, the snapshot is still
saved, the missing values are NULL, and `snapshots.notes` records what failed.

Idempotency: the default key is the UTC date, so the scheduled daily job keeps one
snapshot per day and a retry replaces it. Pass a different `--snapshot-key` to keep
several snapshots from the same day (the prototype runs used `test-run-1` and `test-run-2`).

## Database schema

| Table | Contents |
|---|---|
| `snapshots` | One row per snapshot: key, `captured_at` (UTC), tracker status and players, Steam players, leaderboard total, roles mode, request count |
| `status_hourly` | 24 hourly player counts from `/status`, `hours_ago` 0 = latest |
| `leaderboard_entries` | One row per snapshot, category and player: `rank`, `value` (the metric that category is sorted by), name, wardog_level, career_xp, cash, gold, unlocks, synced_at. Primary key `(snapshot_id, category, player_id)` |
| `players` | One row per player: latest known name, first and last seen |
| `player_roles` | Role level and XP per snapshot and player (sampled players only) |
| `player_profiles` | Extra profile fields: leaderboard rank, achievements, clan tag and name, avatar frame |

## Trend queries

```bash
.venv/bin/python run_queries.py     # runs every statement in queries.sql and prints results
```

`queries.sql` covers player counts over time, the 24-hour hourly curve, the biggest
level, rank and XP climbers between the earliest and latest snapshots, new leaderboard
players, role-level distribution and main roles, the Wardog level distribution, and the
top 10 of each leaderboard.

## Public stats site

`site/` is a static, mobile-first page for the newsletter and TikTok audience.
The working name is **WARDOGS Stats Weekly** (`site/config.js`). Rename it there
and in `site/index.html` if you want a different title.

The page reads compact JSON, not the SQLite file:

```bash
python3 export_site.py          # writes site/data/site.json from data/wardogs.db
python3 -m http.server 8000 --directory site
```

On localhost the page loads `site/data/site.json`. On the published host it first
tries `https://raw.githubusercontent.com/jpip447/wardogs-stats/main/site/data/site.json`
so daily workflow commits show up without a redeploy, then falls back to the
bundled JSON.

The site frames leaderboards as **tracked players** (people who synced on
WARDOGS Tracker). Footer credit: Data from [WARDOGS Tracker](https://wardogstracker.gg).
Unofficial fan project, not affiliated with Bulkhead or Team17.

Newsletter signup is a labeled coming-soon placeholder. Set `newsletterUrl` in
`site/config.js` when a real signup page exists.

## Daily schedule (GitHub Actions)

`.github/workflows/daily.yml` runs `pull.py` every day at 11:17 UTC (6:17 AM ET) and
on manual dispatch, then `export_site.py`, then commits `data/wardogs.db` and
`site/data/site.json` back to the repository. The workflow
sets `permissions: contents: write` so the job token can push that commit.

For the scheduled run to succeed, the repository needs:

1. GitHub Actions enabled (Settings → Actions → General).
2. Workflow permissions set to **Read and write permissions** (same page). A read-only
   default blocks the database commit even when the workflow YAML asks for write access.

No API keys or other secrets are required.

## Weekly role snapshot

`weekly_roles.py` enumerates every synced player on the WARDOGS Tracker level
leaderboard, then fetches `/players/{steamId}` for overall level and the six
role levels. Requests are spaced to about 100 per minute. A full run is usually
around 30 minutes.

```bash
python3 weekly_roles.py
```

Outputs:

- `data/roles/history/YYYY-MM-DD.json` — compact per-player snapshot
- `data/roles/latest-summary.json` — top 10 overall, top 5 per role, 5-level
  histograms with player share, min/p25/median/p75/p90/max per role,
  week-over-week climbers, season markers
- `site/data/roles.json` — the same summary the stats site and later video work can read

`seasons.json` lists season start dates taken from Steam news for app 1867240.
The weekly job also flags a possible new season when official Steam news mentions
a season or update after the latest configured start.

`.github/workflows/weekly-roles.yml` runs Sundays at 16:17 UTC, before the Monday
12:47 UTC weekly video, and on manual dispatch.

## Weekly stats video

`video/make_video.py` renders a 9:16 (1080x1920) stats video from `data/wardogs.db`,
plus a `caption.txt` with the post caption, hashtags, data credit, and on-screen script.
Nothing is auto-posted. Download the files and post from your phone.

The first videos work from a single snapshot: top 5 tracked levels, an XP twist,
the richest tracked player, main roles in the top 100, and Steam players now.
Once snapshots span at least 6 days, the same script adds week-over-week climbers
and a player-count trend.

```bash
python3 -m pip install -r video/requirements.txt
# ffmpeg must be on PATH
python3 video/make_video.py --out video/out
# Optional: skip the voiceover and burned-in captions
python3 video/make_video.py --out video/out --no-voice
# Optional: force the Piper fallback instead of Kokoro
python3 video/make_video.py --out video/out --piper
```

`.github/workflows/weekly-video.yml` runs Mondays at 12:47 UTC (after the daily pull)
and on manual dispatch. It uploads the MP4 and caption as a workflow artifact and
publishes them on a GitHub Release tagged `weekly-video-YYYY-MM-DD`.

Phone download:

1. Open https://github.com/jpip447/wardogs-stats/releases on your phone.
2. Open the newest `WARDOGS weekly video` release.
3. Download the `.mp4` and `caption.txt`.
4. Post the video, then paste the caption.

The same files are also on the Actions run under Artifacts → `wardogs-weekly-video`.
Release assets are easier to save on a phone.

The weekly WARDOGS video leads with top kills summed across tracked community
servers for the last 7 days. Official matchmaking is not included. The tracker
has no public server-list API, so the job reads every page of the public server
list and then calls each server's 7-day kill leaderboard, staying under 120
requests a minute. If every 7-day board is empty, it falls back to 30 days and
then the all-time board, and the voiceover says "this month" or "overall".
Players are merged by Steam ID, or by name when an ID is missing. Each server
endpoint returns at most 100 players, so the combined board is top kills across
community servers, not a complete count of every kill.

The cut is about 20–35 seconds, with hard scene changes, a Kokoro voiceover
(`am_fenrir`), light EQ and compression, a ducked background pulse, and
burned-in phrase captions. Kokoro-82M and the `kokoro` package are Apache-2.0,
which allows commercial use. The stock voices are not clones of a named real
person, and the video uses no game audio. Pass `--piper` to use the Piper
fallback, or `--no-voice` to render without speech. If the repo secret
`ELEVENLABS_API_KEY` or `OPENAI_API_KEY` is set, that provider is used
automatically. The video uses original generated audio, no official game art,
and keeps TikTok-safe margins. Credit on screen and in the caption:
**Data from WARDOGS Tracker**.

## Deep Rock Galactic

`games/drg/` is a separate Deep Rock Galactic pipeline. It does not change the
WARDOGS pull, site, or weekly video.

Daily data, all free and unauthenticated:

- Steam concurrent players for app 548430
- Global achievement percentages, with readable names from the Steam community page
- Official Steam community announcements (titles and links only; patch-note text is not stored)

Weekly Deep Dives:

- Primary: https://drgapi.com/v1/deepdives
- Fallback: https://raw.githubusercontent.com/MoritzHayden/drg-api/main/src/v1/json/deep_dives.json
- Optional cross-check: https://hoxxes-briefing.vercel.app/api/v1/briefing
- Freshness: seeds must match https://drg.ghostship.dk/events/deepdive, and the
  rotation must not match last week's stored seeds

Do not use the DRG wiki. Its text is CC BY-NC-SA.

```bash
python3 -m pip install -r games/drg/requirements.txt
python3 games/drg/pull.py                  # daily Steam snapshot + Deep Dive record
python3 games/drg/hoxxes.py                # markdown summary for a Sunday newsletter
python3 games/drg/make_video.py --out games/drg/out
```

`.github/workflows/drg-daily.yml` stores `data/drg.db` and `data/drg-hoxxes.md`.
`.github/workflows/drg-deepdive.yml` runs hourly from Thursday 11:20 UTC through
Friday 12:20 UTC, waits until the new rotation validates, then publishes a
GitHub Release tagged `drg-deepdive-YYYY-MM-DD` with the MP4 and `caption.txt`.
`workflow_dispatch` is available on both workflows.

The 9:16 briefing reuses the shared Piper voice, captions, and audio mix from
`video/`. Loadout notes come from `games/drg/suggestions.yaml` and are labeled
as suggestions. Credit on screen and in the caption: **Deep Dive data: drgapi.com**.
Unofficial fan content, not affiliated with Ghost Ship Games.

## Samples

`samples/` holds real responses captured on Dec 30, 2026, plus `samples/NOTES.md`
describing the response shapes and where reality differs from the docs.

## Deadlock

Deadlock is a second game in this repo. Its code lives in `games/deadlock/` and
does not change the WARDOGS pull, site, or weekly video workflows.

This is unofficial fan content. It is not affiliated with Valve.
**Data from [deadlock-api.com](https://deadlock-api.com).**

Sources:

- Community Deadlock API: `https://api.deadlock-api.com` (free, no key for normal use).
  Hero stats, rank-badge buckets, item stats, build stats, and asset names.
- Steam news: `ISteamNews/GetNewsForApp` for app `1422450`, deduped by `gid`.
- Steam `GetNumberOfCurrentPlayers` returns 404 for Deadlock. The pull stores
  match volume from the Deadlock API and, when it works, an unofficial concurrent
  count from OpenSteamDB's public JSON.

```bash
python3 games/deadlock/pull.py
python3 games/deadlock/run_queries.py
python3 games/deadlock/summary.py --out dist/deadlock-weekly-summary.md
python3 games/deadlock/make_video.py --out dist --preview-frames dist/frames
```

The daily snapshot key is the UTC date. A same-day re-run replaces that snapshot.
Patch posts stay in `patch_posts` and are updated by `gid`.

`.github/workflows/deadlock-daily.yml` runs at 11:41 UTC and on manual dispatch,
then commits `data/deadlock.db`.

`.github/workflows/deadlock-weekly.yml` runs Mondays at 13:17 UTC and on manual
dispatch. It renders a 9:16 meta report, writes the strategy summary, and
publishes a GitHub Release tagged `deadlock-weekly-YYYY-MM-DD`.

The weekly video reuses the shared helpers in `video/voice.py`, `video/audio.py`,
and `video/render.py`. See `games/deadlock/NOTES.md` for API details.
