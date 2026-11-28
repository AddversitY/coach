"""Math, leakage, and report text for the residual search. No downloads."""

import unittest

import numpy as np

import residual_search as rs


class Prices(unittest.TestCase):
    def test_even_money_is_a_coin_flip(self):
        self.assertAlmostEqual(rs.no_vig_american(-110, -110), 0.5, places=6)
        self.assertAlmostEqual(rs.no_vig_decimal(1.91, 1.91), 0.5, places=6)

    def test_bad_prices(self):
        self.assertIsNone(rs.no_vig_american(None, -110))
        self.assertIsNone(rs.no_vig_decimal(1.0, 1.91))
        self.assertIsNone(rs.no_vig(0, 0.5))


class SpreadSign(unittest.TestCase):
    def test_home_cover_uses_the_expected_margin(self):
        self.assertTrue(rs.home_cover(10, 3.5))
        self.assertIsNone(rs.home_cover(3.5, 3.5))
        self.assertFalse(rs.home_cover(3, 3.5))


class Leakage(unittest.TestCase):
    def test_last_three_ignores_the_current_game(self):
        values = rs.last3_vs_earlier([1, 2, 3, 4, 5])
        self.assertTrue(np.isnan(values[3]))
        self.assertAlmostEqual(values[4], 2.0)
        changed = rs.last3_vs_earlier([1, 2, 3, 4, 99])
        self.assertAlmostEqual(changed[4], 2.0)

    def test_walk_forward_never_trains_on_the_test_week(self):
        keys, y, p, x = [], [], [], []
        rng = np.random.default_rng(1)
        for week in range(1, 15):
            for _ in range(40):
                keys.append(rs.season_key(2024, week))
                signal = rng.normal()
                chance = float(rs.sigmoid(rs.logit(0.5) + 0.8 * signal))
                y.append(1.0 if rng.random() < chance else 0.0)
                p.append(0.5)
                x.append(signal)
        # A future outcome must not move the 2025 week-1 fit.
        keys.append(rs.season_key(2025, 1))
        y.append(1.0)
        p.append(0.5)
        x.append(3.0)
        keys.append(rs.season_key(2025, 2))
        y.append(0.0)
        p.append(0.5)
        x.append(-3.0)
        _pred, detail = rs.walk_forward(keys, y, p, x, min_train=100, seasons=(2025,))
        self.assertTrue(detail)
        for test_key, train_key, _beta, _n in detail:
            self.assertLess(train_key, test_key)
        week1 = [row for row in detail if row[0] == rs.season_key(2025, 1)]
        self.assertEqual(week1[0][1], rs.season_key(2024, 14))


class Rules(unittest.TestCase):
    def test_standings_eliminate_a_team_that_cannot_catch_up(self):
        wins = [10, 10, 10, 10, 10, 10, 10, 0]
        remaining = [0, 0, 0, 0, 0, 0, 0, 0]
        eliminated, clinched = rs.standings_flags(wins, remaining)
        self.assertTrue(eliminated[-1])
        self.assertFalse(eliminated[0])
        self.assertTrue(clinched[0])

    def test_bh_is_monotone_and_keeps_a_known_case(self):
        q = rs.benjamini_hochberg([0.01, 0.04, 0.03])
        order = np.argsort([0.01, 0.04, 0.03])
        self.assertTrue(np.all(np.diff(q[order]) >= -1e-12))
        self.assertAlmostEqual(q[0], 0.03)

    def test_bootstrap_zero_and_one(self):
        zeros = rs.bootstrap_improvement(np.zeros(20), np.zeros(20), np.arange(20), rounds=300)
        self.assertGreater(zeros['p'], 0.5)
        ones = rs.bootstrap_improvement(np.ones(20), np.zeros(20), np.arange(20), rounds=300)
        self.assertGreater(ones['low'], 0)
        self.assertLess(ones['p'], 0.05)

    def test_decide_season(self):
        self.assertEqual(rs.decide_season({'timing': 'observed', 'n': 200, 'll_delta': 1, 'brier_delta': 1, 'll_low': 1, 'q': 0.01}), 'not pre-kickoff')
        self.assertEqual(rs.decide_season({'timing': 'prekickoff', 'n': 10, 'll_delta': 1, 'brier_delta': 1, 'll_low': 1, 'q': 0.01}), 'too few')
        good = {'timing': 'prekickoff', 'n': 100, 'll_delta': 0.01, 'brier_delta': 0.01, 'll_low': 0.001, 'q': 0.01}
        self.assertEqual(rs.decide_season(good), 'pass')
        good['q'] = 0.2
        self.assertEqual(rs.decide_season(good), 'fail')
        self.assertEqual(rs.decide_season(None), 'unavailable')


class Planted(unittest.TestCase):
    def test_a_real_signal_improves_log_loss(self):
        rng = np.random.default_rng(2)
        keys, y, p, x = [], [], [], []
        for season, weeks in ((2024, range(1, 15)), (2025, range(1, 6))):
            for week in weeks:
                for _ in range(40):
                    signal = float(rng.normal())
                    chance = float(rs.sigmoid(0.8 * signal))
                    keys.append(rs.season_key(season, week))
                    y.append(1.0 if rng.random() < chance else 0.0)
                    p.append(0.5)
                    x.append(signal)
        pred, _detail = rs.walk_forward(keys, y, p, x, min_train=100, seasons=(2025,))
        mask = np.isfinite(pred)
        self.assertGreater(mask.sum(), 80)
        base = rs.log_loss(np.array(y)[mask], np.full(mask.sum(), 0.5)).mean()
        model = rs.log_loss(np.array(y)[mask], pred[mask]).mean()
        self.assertGreater(base - model, 0)


class Report(unittest.TestCase):
    def test_report_uses_the_supplied_number_and_does_not_invent_a_pass(self):
        summary = {
            'passed': [],
            'counts_sentence': 'Scored rows: example.',
            'self_check_sentence': 'Home covered 0.475.',
            'closest': [],
            'unavailable': [('slot_vs_outside_coverage', 'No alignment chart.')],
            'price_sentence': 'Kalshi: 0.',
            'prop_notes': [],
            'results': [{
                'label': 'Travel', 'market': 'spread', 'verdict': 'fail',
                'seasons': {
                    2025: {'n': 100, 'll_delta': 0.0123, 'll_low': -0.01, 'll_high': 0.02, 'brier_delta': 0.001, 'q': 0.4},
                    2026: {'n': 90, 'll_delta': -0.002, 'll_low': -0.02, 'll_high': 0.01, 'brier_delta': -0.001, 'q': 0.8},
                },
            }],
        }
        text = rs.render_markdown(summary)
        self.assertIn('0.0123', text)
        self.assertIn('comparison, not a pick', text)
        self.assertIn('The closing line still wins.', text)
        self.assertNotIn('| pass |', text)


if __name__ == '__main__':
    unittest.main()
