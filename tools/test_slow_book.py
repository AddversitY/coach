"""A book still on a number a sharp reference has left."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import slow_book

NOW = datetime(2026, 11, 28, 18, 0, tzinfo=timezone.utc)
KICK = '2026-11-29T18:00:00Z'


def row(book, at, line, market='totals', outcome='Over', decimal=1.91, home='KC', away='ARI', player=''):
    under = 'Under' if outcome == 'Over' else ('Over' if outcome == 'Under' else None)
    rows = [{
        'book': book, 'at': at, 'line': line, 'market': market, 'outcome': outcome,
        'decimal': decimal, 'home': home, 'away': away, 'player': player, 'kickoff': KICK,
    }]
    if under:
        rows.append({**rows[0], 'outcome': under, 'decimal': 1.91})
    return rows


class SlowBookTest(unittest.TestCase):
    def test_a_book_still_on_pinnacles_old_total_is_named(self):
        rows = []
        rows += row('pinnacle', '2026-11-28T14:00:00Z', 47.5)
        rows += row('pinnacle', '2026-11-28T16:00:00Z', 45.5)
        rows += row('fanduel', '2026-11-28T14:00:00Z', 47.5)
        rows += row('fanduel', '2026-11-28T17:30:00Z', 47.5)
        result = slow_book.analyze(rows, NOW)
        self.assertEqual(result['kalshi'], 'unavailable')
        self.assertEqual(len(result['current']), 1)
        flag = result['current'][0]
        self.assertEqual(flag['book'], 'fanduel')
        self.assertEqual(flag['reference'], 'pinnacle')
        self.assertEqual(flag['old'], 47.5)
        self.assertEqual(flag['new'], 45.5)
        text = slow_book.slow_text(result['current'], 'Chiefs total', {'clv': {'n': 0}}, NOW)
        self.assertIn("This book hasn't moved yet: FanDuel is still at 47.5", text)
        self.assertIn('Pinnacle moved to 45.5, 2.0 hours ago', text)
        self.assertIn('a comparison, not a pick', text)
        self.assertIn('0 scored bets', text)
        self.assertIsNone(slow_book.slow_text(result['current'], 'Bills total', {'clv': {'n': 0}}, NOW))

    def test_a_book_that_followed_is_not_named_and_the_hours_are_measured(self):
        rows = []
        rows += row('pinnacle', '2026-11-28T14:00:00Z', 47.5)
        rows += row('pinnacle', '2026-11-28T16:00:00Z', 45.5)
        rows += row('fanduel', '2026-11-28T14:00:00Z', 47.5)
        rows += row('fanduel', '2026-11-28T18:00:00Z', 45.5)
        result = slow_book.analyze(rows, NOW)
        self.assertEqual(result['current'], [])
        fanduel = [row for row in result['follow'] if row['book'] == 'fanduel' and row['reference'] == 'pinnacle']
        self.assertEqual(fanduel[0]['medianHours'], 2.0)
        self.assertEqual(fanduel[0]['stillOpen'], 0)

    def test_a_half_point_wiggle_is_not_a_move_and_two_books_are_not_a_consensus(self):
        rows = []
        rows += row('pinnacle', '2026-11-28T14:00:00Z', 47.5)
        rows += row('pinnacle', '2026-11-28T16:00:00Z', 47.25)
        rows += row('fanduel', '2026-11-28T17:00:00Z', 47.5)
        self.assertEqual(slow_book.analyze(rows, NOW)['current'], [])
        soft = []
        soft += row('bovada', '2026-11-28T14:00:00Z', 47.5)
        soft += row('bovada', '2026-11-28T16:00:00Z', 45.5)
        soft += row('betrivers', '2026-11-28T14:00:00Z', 47.5)
        soft += row('betrivers', '2026-11-28T16:00:00Z', 45.5)
        soft += row('fanduel', '2026-11-28T14:00:00Z', 47.5)
        soft += row('fanduel', '2026-11-28T17:00:00Z', 47.5)
        self.assertEqual(slow_book.analyze(soft, NOW)['current'], [])

    def test_three_other_books_can_be_the_reference_when_pinnacle_is_missing(self):
        rows = []
        for book in ('bovada', 'betrivers', 'draftkings'):
            rows += row(book, '2026-11-28T14:00:00Z', 47.5)
            rows += row(book, '2026-11-28T16:00:00Z', 45.5)
        rows += row('fanduel', '2026-11-28T14:00:00Z', 47.5)
        rows += row('fanduel', '2026-11-28T17:00:00Z', 47.5)
        result = slow_book.analyze(rows, NOW)
        self.assertEqual(result['current'][0]['reference'], 'consensus')
        text = slow_book.slow_text(result['current'], 'which book has not moved', {'clv': {'n': 0}}, NOW)
        self.assertIn('The other books moved to 45.5', text)

    def test_kalshi_is_used_when_a_series_is_saved(self):
        rows = []
        for at, prob in (('2026-11-28T14:00:00Z', 0.50), ('2026-11-28T16:00:00Z', 0.56)):
            decimal = 1 / (prob * 1.045)
            other = 1 / ((1 - prob) * 1.045)
            rows.append({'book': 'kalshi', 'at': at, 'market': 'h2h', 'outcome': 'KC', 'decimal': decimal,
                         'home': 'KC', 'away': 'ARI', 'player': '', 'kickoff': KICK, 'line': None})
            rows.append({'book': 'kalshi', 'at': at, 'market': 'h2h', 'outcome': 'ARI', 'decimal': other,
                         'home': 'KC', 'away': 'ARI', 'player': '', 'kickoff': KICK, 'line': None})
        rows.append({'book': 'fanduel', 'at': '2026-11-28T14:00:00Z', 'market': 'h2h', 'outcome': 'KC',
                     'decimal': 1 / 0.5225, 'home': 'KC', 'away': 'ARI', 'player': '', 'kickoff': KICK, 'line': None})
        rows.append({'book': 'fanduel', 'at': '2026-11-28T14:00:00Z', 'market': 'h2h', 'outcome': 'ARI',
                     'decimal': 1 / 0.5225, 'home': 'KC', 'away': 'ARI', 'player': '', 'kickoff': KICK, 'line': None})
        rows.append({'book': 'fanduel', 'at': '2026-11-28T17:00:00Z', 'market': 'h2h', 'outcome': 'KC',
                     'decimal': 1 / 0.5225, 'home': 'KC', 'away': 'ARI', 'player': '', 'kickoff': KICK, 'line': None})
        rows.append({'book': 'fanduel', 'at': '2026-11-28T17:00:00Z', 'market': 'h2h', 'outcome': 'ARI',
                     'decimal': 1 / 0.5225, 'home': 'KC', 'away': 'ARI', 'player': '', 'kickoff': KICK, 'line': None})
        result = slow_book.analyze(rows, NOW)
        self.assertEqual(result['kalshi'], 'saved')
        self.assertEqual(result['current'][0]['reference'], 'kalshi')
        self.assertIn('Kalshi moved to 56.0%', slow_book.flag_sentence(result['current'][0], NOW))

    def test_the_log_keeps_the_first_price_and_grades_it_after_kickoff(self):
        rows = []
        rows += row('pinnacle', '2026-11-28T14:00:00Z', 47.5, decimal=1.91)
        rows += row('pinnacle', '2026-11-28T16:00:00Z', 45.5, decimal=1.91)
        rows += row('fanduel', '2026-11-28T14:00:00Z', 47.5, decimal=2.1)
        rows += row('fanduel', '2026-11-28T17:30:00Z', 47.5, decimal=2.1)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'slow-book.json'
            log = {'schema': slow_book.SCHEMA, 'alerts': []}
            added = slow_book.update_log(log, rows, NOW)
            self.assertEqual(added, 1)
            self.assertEqual(slow_book.update_log(log, rows, NOW), 0)
            self.assertFalse(log['summary']['passes'])
            self.assertEqual(log['summary']['clv']['n'], 0)
            later = datetime(2026, 11, 29, 20, 0, tzinfo=timezone.utc)
            close = row('pinnacle', '2026-11-29T17:00:00Z', 47.5, decimal=1.91)
            slow_book.update_log(log, rows + close, later)
            path.write_text(json.dumps(log))
            self.assertEqual(log['alerts'][0]['bet']['side'], 'under')
            self.assertEqual(log['alerts'][0]['bet']['decimal'], 1.91)
            self.assertEqual(log['alerts'][0]['clvReference'], 'pinnacle')
            self.assertIsNotNone(log['alerts'][0]['clv'])


if __name__ == '__main__':
    unittest.main()
