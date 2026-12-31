-- Example trend queries for data/wardogs.db
-- Run all:  python3 -c "import sqlite3;print(sqlite3.connect('data/wardogs.db').executescript(open('queries.sql').read()))"
-- or:       sqlite3 data/wardogs.db < queries.sql   (sqlite3 CLI not installed on the box; use python)
-- Tip: the two :params below pick the snapshots to compare. Defaults = earliest vs latest.
-- Credit: Data from WARDOGS Tracker (https://wardogstracker.gg)

-- 0. Snapshots on file
SELECT '== 0. snapshots ==' AS section;
SELECT snapshot_id, snapshot_key, captured_at, tracker_players, steam_players,
       leaderboard_total, roles_mode
FROM snapshots ORDER BY captured_at;

-- 1. Player count over time (one row per snapshot)
SELECT '== 1. player count over time ==' AS section;
SELECT captured_at,
       tracker_players  AS tracker_players_online,
       usual_players    AS tracker_usual_for_hour,
       steam_players    AS steam_concurrent,
       official_servers,
       leaderboard_total AS tracked_players_on_leaderboard
FROM snapshots ORDER BY captured_at;

-- 1b. Hourly players-online curve from the latest snapshot (tracker keeps the last 24h)
SELECT '== 1b. last 24h hourly players (latest snapshot) ==' AS section;
SELECT h.hours_ago, h.players
FROM status_hourly h
WHERE h.snapshot_id = (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1)
ORDER BY h.hours_ago DESC;

-- 2. Biggest climbers by Wardog level between two snapshots (earliest vs latest)
SELECT '== 2. biggest level climbers ==' AS section;
WITH bounds AS (
  SELECT (SELECT snapshot_id FROM snapshots ORDER BY captured_at ASC  LIMIT 1) AS a,
         (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1) AS b
)
SELECT COALESCE(n.name, l2.player_id) AS player,
       l1.wardog_level AS level_before, l2.wardog_level AS level_after,
       l2.wardog_level - l1.wardog_level AS levels_gained,
       l1.rank AS rank_before, l2.rank AS rank_after,
       l1.rank - l2.rank AS places_climbed
FROM bounds
JOIN leaderboard_entries l1 ON l1.snapshot_id = bounds.a AND l1.category = 'level'
JOIN leaderboard_entries l2 ON l2.snapshot_id = bounds.b AND l2.category = 'level'
                           AND l2.player_id = l1.player_id
LEFT JOIN players n ON n.player_id = l1.player_id
ORDER BY levels_gained DESC, places_climbed DESC
LIMIT 15;

-- 2b. Biggest rank climbers on the level leaderboard (positions gained)
SELECT '== 2b. biggest rank climbers (level board) ==' AS section;
WITH bounds AS (
  SELECT (SELECT snapshot_id FROM snapshots ORDER BY captured_at ASC  LIMIT 1) AS a,
         (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1) AS b
)
SELECT COALESCE(n.name, l2.player_id) AS player,
       l1.rank AS rank_before, l2.rank AS rank_after,
       l1.rank - l2.rank AS places_climbed,
       l2.wardog_level
FROM bounds
JOIN leaderboard_entries l1 ON l1.snapshot_id = bounds.a AND l1.category = 'level'
JOIN leaderboard_entries l2 ON l2.snapshot_id = bounds.b AND l2.category = 'level'
                           AND l2.player_id = l1.player_id
LEFT JOIN players n ON n.player_id = l1.player_id
ORDER BY places_climbed DESC
LIMIT 15;

-- 2c. Biggest XP gainers between the two snapshots
SELECT '== 2c. biggest career XP gainers ==' AS section;
WITH bounds AS (
  SELECT (SELECT snapshot_id FROM snapshots ORDER BY captured_at ASC  LIMIT 1) AS a,
         (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1) AS b
)
SELECT COALESCE(n.name, l2.player_id) AS player,
       l2.career_xp - l1.career_xp AS xp_gained,
       l1.career_xp AS xp_before, l2.career_xp AS xp_after
FROM bounds
JOIN leaderboard_entries l1 ON l1.snapshot_id = bounds.a AND l1.category = 'xp'
JOIN leaderboard_entries l2 ON l2.snapshot_id = bounds.b AND l2.category = 'xp'
                           AND l2.player_id = l1.player_id
LEFT JOIN players n ON n.player_id = l1.player_id
ORDER BY xp_gained DESC
LIMIT 15;

-- 2d. New players who appeared on the leaderboard since the earlier snapshot
SELECT '== 2d. new leaderboard players ==' AS section;
WITH bounds AS (
  SELECT (SELECT snapshot_id FROM snapshots ORDER BY captured_at ASC  LIMIT 1) AS a,
         (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1) AS b
)
SELECT l2.rank, COALESCE(l2.name, l2.player_id) AS player, l2.wardog_level
FROM bounds
JOIN leaderboard_entries l2 ON l2.snapshot_id = bounds.b AND l2.category = 'level'
WHERE NOT EXISTS (SELECT 1 FROM leaderboard_entries l1
                  WHERE l1.snapshot_id = bounds.a AND l1.category = 'level'
                    AND l1.player_id = l2.player_id)
ORDER BY l2.rank;

-- 3. Role-level distribution (latest snapshot; roles are fetched for the top N by level)
SELECT '== 3. role-level distribution, latest snapshot ==' AS section;
WITH latest AS (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1)
SELECT r.role,
       COUNT(*) AS players,
       ROUND(AVG(r.level), 1) AS avg_level,
       MIN(r.level) AS min_level,
       MAX(r.level) AS max_level,
       SUM(r.level >= 50) AS level_50_plus
FROM player_roles r JOIN latest ON r.snapshot_id = latest.snapshot_id
GROUP BY r.role
ORDER BY avg_level DESC;

-- 3b. Which role is each sampled player's highest? (their "main" role)
SELECT '== 3b. main role among sampled players ==' AS section;
WITH latest AS (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1),
best AS (
  SELECT r.player_id, r.role, r.level,
         ROW_NUMBER() OVER (PARTITION BY r.player_id ORDER BY r.level DESC, r.xp DESC) AS rn
  FROM player_roles r JOIN latest ON r.snapshot_id = latest.snapshot_id
)
SELECT role AS main_role, COUNT(*) AS players
FROM best WHERE rn = 1
GROUP BY role ORDER BY players DESC;

-- 3c. Role-level buckets
SELECT '== 3c. role levels by bucket ==' AS section;
WITH latest AS (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1)
SELECT role,
       SUM(level < 20) AS lvl_0_19,
       SUM(level BETWEEN 20 AND 39) AS lvl_20_39,
       SUM(level BETWEEN 40 AND 59) AS lvl_40_59,
       SUM(level >= 60) AS lvl_60_plus
FROM player_roles r JOIN latest ON r.snapshot_id = latest.snapshot_id
GROUP BY role ORDER BY role;

-- 4. Wardog level distribution across the whole leaderboard (latest snapshot)
SELECT '== 4. wardog level distribution (all tracked players) ==' AS section;
WITH latest AS (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1)
SELECT (wardog_level / 25) * 25 AS level_from,
       (wardog_level / 25) * 25 + 24 AS level_to,
       COUNT(*) AS players
FROM leaderboard_entries l JOIN latest ON l.snapshot_id = latest.snapshot_id
WHERE category = 'level'
GROUP BY level_from ORDER BY level_from;

-- 5. Top 10 of each leaderboard (latest snapshot)
SELECT '== 5. top 10 per category, latest snapshot ==' AS section;
WITH latest AS (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1)
SELECT category, rank, COALESCE(name, player_id) AS player, value, wardog_level
FROM leaderboard_entries l JOIN latest ON l.snapshot_id = latest.snapshot_id
WHERE rank <= 10
ORDER BY category, rank;

-- 6. Leaderboard #1 by level whose career XP is lower than #2's (level and XP disagree)
SELECT '== 6. level vs XP leaders ==' AS section;
WITH latest AS (SELECT snapshot_id FROM snapshots ORDER BY captured_at DESC LIMIT 1)
SELECT l.category, l.rank, COALESCE(l.name, l.player_id) AS player, l.wardog_level, l.career_xp
FROM leaderboard_entries l JOIN latest ON l.snapshot_id = latest.snapshot_id
WHERE l.category IN ('level', 'xp') AND l.rank <= 3
ORDER BY l.category, l.rank;
