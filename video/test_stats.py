#!/usr/bin/env python3
"""Beat-selection checks against the committed snapshot database."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from stats import build_story, safe_name, speak_name, story_duration  # noqa: E402

DB = ROOT.parent / "data" / "wardogs.db"


class StatsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["WARDOGS_SKIP_KILL_FETCH"] = "1"
        cls.story = build_story(DB)

    def test_has_four_to_six_beats(self):
        self.assertGreaterEqual(len(self.story.beats), 4)
        self.assertLessEqual(len(self.story.beats), 6)

    def test_duration_window(self):
        d = story_duration(self.story)
        self.assertGreaterEqual(d, 15)
        self.assertLessEqual(d, 35)

    def test_single_snapshot_mode_for_short_history(self):
        # Prototype history is only about a day, so week-over-week beats stay off.
        kinds = {b.kind for b in self.story.beats}
        self.assertNotIn("climbers", kinds)
        self.assertNotIn("player_trend", kinds)
        self.assertIn("top_levels", kinds)
        self.assertIn("richest", kinds)

    def test_caption_has_credit_and_hashtags(self):
        cap = self.story.caption
        self.assertIn("Data from WARDOGS Tracker", cap)
        self.assertIn("#WARDOGS", cap)
        tags = [w for w in cap.split() if w.startswith("#") and not w[1:2].isdigit()]
        self.assertGreaterEqual(len(tags), 3)
        self.assertLessEqual(len(tags), 5)
        self.assertIn("ON-SCREEN SCRIPT", self.story.script)

    def test_safe_name_hides_crude_and_empty(self):
        self.assertEqual(safe_name(None, 3), "Player #3")
        self.assertEqual(safe_name("Pressure cook my greasy balls", 3), "Player #3")
        self.assertEqual(safe_name("~ SmOk3 ~", 1), "~ SmOk3 ~")

    def test_speak_name_maps_tags_and_skips_unpronounceable(self):
        self.assertEqual(speak_name("~ SmOk3 ~"), "Smoke")
        self.assertEqual(speak_name("XODA"), "Zoda")
        self.assertEqual(speak_name("Fob Builder"), "Fob Builder")
        self.assertEqual(speak_name("Tescaro"), "Tescaro")
        self.assertIsNone(speak_name("huzur.tar.gz2"))
        self.assertIsNone(speak_name("rN.."))
        self.assertIsNone(speak_name("#1 recon"))


if __name__ == "__main__":
    unittest.main()
