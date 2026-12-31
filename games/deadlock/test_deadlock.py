#!/usr/bin/env python3
"""Unit tests for Deadlock metrics, patch summaries, and short-history trends."""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from db import SCHEMA  # noqa: E402
from metrics import match_count_from_slots, pick_rate, win_rate  # noqa: E402
from patchtext import plain_text, summarize_patch  # noqa: E402
from trends import hero_movers, snapshot_hero_movers  # noqa: E402


class MetricTests(unittest.TestCase):
    def test_win_and_pick_rate(self):
        self.assertAlmostEqual(win_rate(56, 100), 0.56)
        self.assertIsNone(win_rate(1, 0))
        self.assertAlmostEqual(pick_rate(408, 1000), 0.408)
        self.assertAlmostEqual(match_count_from_slots(1200), 100.0)


class PatchTextTests(unittest.TestCase):
    def test_summary_does_not_paste_notes(self):
        post = {
            "title": "Street Brawl Hotfix - 12-19-2026",
            "contents": "[p]- Celestial Blessing: Cooldown increased from 30s to 40s[/p][p]Seven damage adjusted[/p]",
        }
        text = summarize_patch(post, ["Seven", "Haze"], ["Celestial Blessing"])
        self.assertIn("hotfix", text.lower())
        self.assertIn("Seven", text)
        self.assertNotIn("Cooldown increased from 30s to 40s", text)
        self.assertNotIn("[p]", text)
        self.assertIn("original wording", text)

    def test_plain_text_strips_markup(self):
        self.assertEqual(plain_text("[b]Hello[/b] <i>world</i>"), "Hello world")


class TrendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "deadlock.db"
        self.conn = sqlite3.connect(self.db)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.execute(
            """INSERT INTO snapshots (
                snapshot_key, captured_at, window_start, window_end, matches_7d
            ) VALUES ('2026-12-31', '2026-12-31T12:00:00Z', 1, 2, 100000)"""
        )
        self.conn.execute("INSERT INTO heroes (hero_id, name) VALUES (1, 'Seven'), (2, 'Haze')")
        sid = 1
        rows = [
            (sid, "7d", -1, 1, 56000, 44000, 100000, 100000, 1200000, 0.56, 0.40),
            (sid, "7d", -1, 2, 45000, 55000, 100000, 100000, 1200000, 0.45, 0.50),
            (sid, "prev_7d", -1, 1, 50000, 50000, 100000, 100000, 1200000, 0.50, 0.38),
            (sid, "prev_7d", -1, 2, 50000, 50000, 100000, 100000, 1200000, 0.50, 0.52),
        ]
        self.conn.executemany("INSERT INTO hero_stats VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_wow_movers_from_stored_windows(self):
        movers = hero_movers(self.conn, 1)
        self.assertTrue(movers["available"])
        self.assertEqual(movers["win_rate"][0]["name"], "Seven")
        self.assertGreater(movers["win_rate"][0]["delta"], 0)
        self.assertEqual(movers["win_rate"][-1]["name"], "Haze")

    def test_short_snapshot_history(self):
        movers = snapshot_hero_movers(self.conn)
        self.assertFalse(movers["available"])
        self.assertIn("two daily snapshots", movers["reason"])


if __name__ == "__main__":
    unittest.main()
