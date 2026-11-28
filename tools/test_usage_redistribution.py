"""Usage shares are context unless a week-by-week test wins both seasons."""

import json
import unittest
from pathlib import Path

import usage_redistribution as usage


class UsageTests(unittest.TestCase):
    def test_a_coin_flip_is_not_a_win(self):
        scored = [{'over': 1, 'chance': 0.5, 'base': 0.5} for _ in range(40)]
        row = usage._score(scored)
        self.assertEqual(row['n'], 40)
        self.assertFalse(row['beatsRecent'])

    def test_missing_chance_is_unavailable(self):
        row = usage._score([{'over': 1, 'chance': None, 'base': 0.5}])
        self.assertEqual(row['n'], 0)
        self.assertFalse(row['beatsRecent'])
        self.assertFalse(usage.passes({}))

    def test_context_does_not_change_the_chance(self):
        text = usage._context([
            {'bucket': 'WR2', 'share': 0.25},
            {'bucket': 'WR2', 'share': 0.35},
        ])
        self.assertIn('does not change the chance', text)
        self.assertIn('not a pick', text)

    def test_a_small_slate_does_not_change_a_served_number(self):
        stats = {
            'statKeys': ['targets', 'carries', 'attempts'],
            'rows': [{
                'playerId': 'wr', 'name': 'A', 'position': 'WR', 'team': 'BUF',
                'season': 2025, 'week': 1, 'seasonType': 'REG', 'stats': [8, 0, 0],
            }],
        }
        report = usage.measure(stats)
        self.assertFalse(report['affectsServedNumber'])
        self.assertFalse(report['adopted'])
        self.assertFalse(report['walkForwardWinsBothSeasons'])
        self.assertEqual(report['clv']['n'], 0)

    def test_committed_log_does_not_change_the_served_chance(self):
        path = Path(__file__).resolve().parents[1] / 'assets' / 'usage-redistribution.json'
        report = json.loads(path.read_text())
        self.assertFalse(report['affectsServedNumber'])
        self.assertFalse(report['adopted'])
        self.assertIn('2025', report['byRole'].get('WR', {}))
        self.assertIn('2026', report['byRole'].get('WR', {}))
        self.assertIn('does not change the chance', report['context'])


if __name__ == '__main__':
    unittest.main()
