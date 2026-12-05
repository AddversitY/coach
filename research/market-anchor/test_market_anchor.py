"""python -m unittest discover -s research/market-anchor -t research/market-anchor"""

import math
import unittest

import market_anchor as ma


def rows(n_weeks=12, per_week=20, signal=0.0):
    import random

    rng = random.Random(3)
    out = []
    for season in (2024, 2025, 2026):
        for week in range(1, n_weeks + 1):
            for i in range(per_week):
                x = rng.gauss(0, 1)
                p = 0.5
                truth = 1 / (1 + math.exp(-(signal * x)))
                out.append({"season": season, "week": week, "game_id": f"{season}_{week}_{i}", "x": x, "p": p,
                            "y": 1.0 if rng.random() < truth else 0.0})
    return out


class MarketAnchorTests(unittest.TestCase):
    def test_no_vig(self):
        self.assertAlmostEqual(ma.no_vig(-110, -110), 0.5)
        self.assertAlmostEqual(ma.no_vig(100, 100), 0.5)
        self.assertIsNone(ma.no_vig(None, -110))

    def test_anchor_alone_equals_anchor(self):
        result = ma.run_method(rows(), [], "p", "y")
        for block in result["seasons"].values():
            self.assertEqual(block["brier"], block["brierAnchor"])
            self.assertFalse(block["beatsAnchor"])

    def test_walk_forward_uses_earlier_weeks_only(self):
        data = rows()
        seen = ma.walk(data, ["x"], "p", "y")
        # The first scored 2025 week needs 120 earlier rows; 2024 supplies them.
        self.assertGreater(len(seen[2025]["y"]), 0)
        # A same-week row added with an impossible value must not change earlier weeks.
        poisoned = data + [{"season": 2026, "week": 12, "game_id": "late", "x": 50.0, "p": 0.5, "y": 1.0}]
        again = ma.walk(poisoned, ["x"], "p", "y")
        self.assertEqual(seen[2025]["m"], again[2025]["m"])

    def test_real_signal_wins_both_seasons(self):
        result = ma.run_method(rows(per_week=60, signal=1.0), ["x"], "p", "y")
        self.assertTrue(result["winsBothSeasons"])

    def test_noise_rarely_wins(self):
        result = ma.run_method(rows(signal=0.0), ["x"], "p", "y")
        for block in result["seasons"].values():
            self.assertLess(abs(block["brier"] - block["brierAnchor"]), 0.01)


if __name__ == "__main__":
    unittest.main()
