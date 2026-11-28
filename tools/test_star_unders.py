"""Star and popular-team unders: a logged test, never a pick."""

import json
import unittest
from pathlib import Path

import star_unders


class StarUnderTests(unittest.TestCase):
    def test_under_profit_uses_the_saved_price(self):
        won = star_unders.score_under(40, 60.5, -110, -110, 64.5)
        lost = star_unders.score_under(80, 60.5, -110, -110, 58.5)
        self.assertAlmostEqual(won['profit'], 100 / 110, places=6)
        self.assertEqual(lost['profit'], -1)
        self.assertAlmostEqual(won['closeMinusOpen'], 60.5 - 64.5)
        self.assertIsNone(star_unders.score_under(60.5, 60.5, -110, -110))
        self.assertIsNone(star_unders.score_under(40, 60.5, None, -110))

    def test_star_is_prior_season_rank_only(self):
        keys = [
            'passing_yards', 'passing_tds', 'passing_interceptions', 'rushing_yards',
            'rushing_tds', 'receiving_yards', 'receiving_tds', 'receptions',
            'rushing_fumbles_lost', 'receiving_fumbles_lost',
        ]
        rows = []
        for index in range(13):
            rows.append({
                'playerId': f'qb{index}', 'position': 'QB', 'season': 2024, 'week': 1,
                'seasonType': 'REG', 'team': 'BUF',
                'stats': [3000 - index * 100, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            })
        ranks, position = star_unders.prior_ranks(rows, keys)
        self.assertTrue(star_unders.is_star('qb0', 2025, ranks, position))
        self.assertFalse(star_unders.is_star('qb12', 2025, ranks, position))
        self.assertFalse(star_unders.is_star('qb0', 2024, ranks, position))

    def test_summary_splits_stars_and_stays_off_the_card(self):
        scored = [
            {'season': 2025, 'star': True, 'popular': False, 'score': star_unders.score_under(30, 50.5, -110, 100, 55.5)},
            {'season': 2025, 'star': False, 'popular': True, 'score': star_unders.score_under(70, 50.5, -110, -110)},
        ]
        report = star_unders.build_report(scored, [])
        self.assertFalse(report['adopted'])
        self.assertFalse(report['shown'])
        self.assertEqual(report['clv']['n'], 0)
        self.assertFalse(report['clv']['passes'])
        stars = report['savedClosingPrices']['stars']['2025']
        self.assertEqual(stars['n'], 1)
        self.assertEqual(stars['profitAtSavedUnderPrice']['mean'], 1)
        self.assertEqual(report['savedClosingPrices']['popularTeams']['2025']['n'], 1)
        self.assertIn('unavailable', report['clv']['reason'])

    def test_missing_files_stay_unavailable(self):
        report = star_unders.measure(
            Path(__file__).resolve().parents[1] / 'assets' / 'nfl-player-stats.json',
            '/tmp/coach-no-such-endzone-raw',
        )
        self.assertEqual(report['savedClosingPrices'], 'unavailable')
        self.assertFalse(report['adopted'])

    def test_committed_log_is_a_test_not_a_pick(self):
        path = Path(__file__).resolve().parents[1] / 'assets' / 'star-unders.json'
        report = json.loads(path.read_text())
        self.assertEqual(report['schema'], star_unders.SCHEMA)
        self.assertFalse(report['adopted'])
        self.assertFalse(report['shown'])
        self.assertEqual(report['clv']['n'], 0)
        self.assertFalse(report['clv']['passes'])
        self.assertGreater(report['savedClosingPrices']['stars']['2025']['n'], 0)
        self.assertIsNotNone(report['savedClosingPrices']['stars']['2025']['profitAtSavedUnderPrice']['mean'])


if __name__ == '__main__':
    unittest.main()
