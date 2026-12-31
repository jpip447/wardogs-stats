"""Offline tests for Deep Dive validation, suggestion matching, and news storage."""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from briefing import Dive, Stage, pick_suggestions  # noqa: E402
from deepdives import (  # noqa: E402
    current_reset,
    fill_nulls,
    normalize_drgapi,
    validate,
    wait_deadline,
)
from steam import fetch_news  # noqa: E402


SAMPLE = {
    "startTime": "2026-12-31T11:00:00Z",
    "endTime": "2027-01-07T11:00:00Z",
    "variants": [
        {
            "type": "Deep Dive",
            "name": "Jagged Crater",
            "biome": "Fungus Bogs",
            "seed": 767824289,
            "stages": [
                {"id": 1, "primary": "Mule x2", "secondary": "Morkite x150", "anomaly": None, "warning": None},
                {"id": 2, "primary": "Morkite x200", "secondary": "Crystal Scan x2", "anomaly": None, "warning": "Swarmageddon"},
                {"id": 3, "primary": "Egg x6", "secondary": "Crystal Scan x2", "anomaly": "Critical Weakness", "warning": "Rival Presence"},
            ],
        },
        {
            "type": "Elite Deep Dive",
            "name": "Rocky Sorrow",
            "biome": "Hollow Bough",
            "seed": 2050766732,
            "stages": [
                {"id": 1, "primary": "Crystal Scan x5", "secondary": "Resinite Mass x1", "anomaly": None, "warning": "Ebonite Outbreak"},
                {"id": 2, "primary": "Escort Duty", "secondary": "Morkite x150", "anomaly": "Rich Atmosphere", "warning": "Scrab Nesting Grounds"},
                {"id": 3, "primary": "Egg x4", "secondary": "Black Box", "anomaly": None, "warning": "Pit Jaw Colony"},
            ],
        },
    ],
}

GHOST = {"Seed": 767824289, "SeedV2": 2050766732, "ExpirationTime": "2027-01-07T11:00:00Z"}
NOW = datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc)


class DeepDiveTests(unittest.TestCase):
    def test_reset_and_deadline(self):
        reset = current_reset(NOW)
        self.assertEqual(reset, datetime(2026, 12, 31, 11, 0, tzinfo=timezone.utc))
        self.assertEqual(wait_deadline(NOW), datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc))

    def test_fresh_rotation_validates(self):
        data = normalize_drgapi(SAMPLE, "test")
        ok, reasons = validate(data, GHOST, previous_seeds=None, now=NOW)
        self.assertTrue(ok, reasons)

    def test_rejects_last_week_seeds(self):
        data = normalize_drgapi(SAMPLE, "test")
        ok, reasons = validate(data, GHOST, previous_seeds=(767824289, 111), now=NOW)
        self.assertFalse(ok)
        self.assertTrue(any("last week" in r for r in reasons))

    def test_rejects_seed_mismatch(self):
        data = normalize_drgapi(SAMPLE, "test")
        ghost = dict(GHOST, Seed=1)
        ok, reasons = validate(data, ghost, None, NOW)
        self.assertFalse(ok)
        self.assertTrue(any("Ghost Ship Seed" in r for r in reasons))

    def test_fills_null_names(self):
        stale = normalize_drgapi(SAMPLE, "drgapi")
        stale["variants"][0]["name"] = None
        filled = fill_nulls(stale, [normalize_drgapi(SAMPLE, "fallback")])
        self.assertEqual(filled["variants"][0]["name"], "Jagged Crater")

    def test_suggestions_prefer_warnings(self):
        table = {
            "warnings": {"Swarmageddon": {"class": "Gunner", "tip": "Hold the swarm."}},
            "anomalies": {},
            "objectives": {"Crystal Scan": {"class": "Scout", "tip": "Light the scans."}},
            "defaults": [{"class": "Engineer", "tip": "Build a nest."}],
        }
        dive = Dive(
            dive_type="Deep Dive",
            name="Jagged Crater",
            biome="Fungus Bogs",
            seed=1,
            stages=[Stage(2, "Morkite x200", "Crystal Scan x2", None, "Swarmageddon")],
        )
        picked = pick_suggestions([dive], table, n=3)
        self.assertEqual(picked[0].klass, "Gunner")
        self.assertGreaterEqual(len(picked), 2)


class NewsFilterTests(unittest.TestCase):
    def test_fetch_news_strips_body(self):
        class Fake:
            def get_json(self, url, params=None):
                self.params = params
                return {
                    "appnews": {
                        "newsitems": [
                            {
                                "gid": "1",
                                "title": "Yuletide 2026 is now live!",
                                "url": "https://example.test/1",
                                "author": "Crew",
                                "contents": "DO NOT STORE THIS BODY",
                                "date": 1797509071,
                                "feedname": "steam_community_announcements",
                            },
                            {
                                "gid": "2",
                                "title": "Third party",
                                "feedname": "pcgamer",
                                "date": 1797509071,
                            },
                        ]
                    }
                }

        items = fetch_news(Fake())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Yuletide 2026 is now live!")
        self.assertNotIn("contents", items[0])
        self.assertNotIn("DO NOT STORE", str(items[0]))


if __name__ == "__main__":
    unittest.main()
