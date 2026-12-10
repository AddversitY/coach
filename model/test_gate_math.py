"""Walk-forward gate. No downloads."""

import unittest

from gate_math import (
    beats_main_each_season,
    decide_model,
    decide_signal,
    score_column,
    season_beats,
    season_scores_json,
)


def _row(season, week, value, baseline, outcome, **extra):
    row = {
        "season": season,
        "week": week,
        "value": value,
        "baseline": baseline,
        "outcome": outcome,
    }
    row.update(extra)
    return row


def _history():
    rows = []
    for season, weeks in ((2024, range(1, 18)), (2025, range(1, 8)), (2026, range(1, 8))):
        for week in weeks:
            for index in range(20):
                outcome = 1.0 if (index + week) % 2 == 0 else 0.0
                rows.append(_row(season, week, float((index % 5) - 2), 0.5, outcome))
    return rows


class WalkForwardTests(unittest.TestCase):
    def test_a_later_week_is_not_used_to_fit_an_earlier_week(self):
        rows = _history()
        first = score_column(rows, "value", "baseline", "outcome", min_train=40)
        self.assertTrue(first["folds"])
        for fold in first["folds"]:
            self.assertLess(fold["maxTrainKey"], fold["testKey"])
        rows[-1]["value"] = 999.0
        rows[-1]["outcome"] = 1.0
        second = score_column(rows, "value", "baseline", "outcome", min_train=40)
        self.assertEqual(first["seasons"]["2025"], second["seasons"]["2025"])

    def test_a_missing_value_is_left_out(self):
        rows = _history()
        rows[-1]["value"] = None
        scored = score_column(rows, "value", "baseline", "outcome", min_train=40)
        self.assertGreater(scored["seasons"]["2026"]["n"], 0)

    def test_both_seasons_and_both_scores_have_to_win(self):
        win = {"status": "scored", "n": 100, "brier": 0.2, "brierBaseline": 0.24, "logLoss": 0.6, "logLossBaseline": 0.66}
        lose = {"status": "scored", "n": 100, "brier": 0.25, "brierBaseline": 0.24, "logLoss": 0.7, "logLossBaseline": 0.66}
        small = {"status": "scored", "n": 10, "brier": 0.1, "brierBaseline": 0.2, "logLoss": 0.2, "logLossBaseline": 0.4}
        markets = {"2025": {"win": win, "cover": win}, "2026": {"win": win, "cover": win}}
        self.assertEqual(decide_model(markets, ("win", "cover")), "promoted")
        markets["2026"]["cover"] = lose
        self.assertEqual(decide_model(markets, ("win", "cover")), "rejected")
        markets["2026"]["cover"] = small
        self.assertEqual(decide_model(markets, ("win", "cover")), "rejected")
        markets["2026"] = {"win": {"status": "unavailable", "n": 0}}
        self.assertEqual(decide_model(markets, ("win",)), "rejected")
        tied = dict(win, brier=win["brierBaseline"])
        self.assertFalse(season_beats(tied))

    def test_a_candidate_has_to_beat_main_in_each_season_on_its_own(self):
        main = {"2025": {"n": 250, "brier": 0.250, "logLoss": 0.693}, "2026": {"n": 180, "brier": 0.249, "logLoss": 0.691}}
        both = {"2025": {"n": 250, "brier": 0.249, "logLoss": 0.692}, "2026": {"n": 180, "brier": 0.248, "logLoss": 0.690}}
        self.assertTrue(beats_main_each_season(both, main))
        # A big 2025 win cannot carry a small 2026 loss, even if pooled wins.
        carried = {"2025": {"n": 250, "brier": 0.230, "logLoss": 0.650}, "2026": {"n": 180, "brier": 0.2491, "logLoss": 0.690}}
        self.assertFalse(beats_main_each_season(carried, main))
        tied = {**both, "2026": {"n": 180, "brier": 0.248, "logLoss": 0.691}}
        self.assertFalse(beats_main_each_season(tied, main))
        self.assertFalse(beats_main_each_season({"2025": both["2025"]}, main))
        self.assertFalse(beats_main_each_season(None, main))
        thin = {key: {**value, "n": 10} for key, value in both.items()}
        self.assertFalse(beats_main_each_season(thin, main))
        nan = {**both, "2026": {"n": 180, "brier": float("nan"), "logLoss": 0.690}}
        self.assertFalse(beats_main_each_season(nan, main))
        self.assertTrue(beats_main_each_season({2025: both["2025"], 2026: both["2026"]}, main))

    def test_season_scores_become_means(self):
        blocks = season_scores_json({2026: [50.0, 200, 140.0], 2025: [1.0, 0, 1.0]})
        self.assertEqual(list(blocks), ["2026"])
        self.assertEqual(blocks["2026"], {"n": 200, "brier": 0.25, "logLoss": 0.7})

    def test_a_signal_needs_two_hundred_bets_and_a_positive_floor(self):
        self.assertEqual(decide_signal(None, None), "rejected")
        self.assertEqual(decide_signal(200, 0.0), "rejected")
        self.assertEqual(decide_signal(199, 0.01), "rejected")
        self.assertEqual(decide_signal(200, 0.01), "promoted")


if __name__ == "__main__":
    unittest.main()
