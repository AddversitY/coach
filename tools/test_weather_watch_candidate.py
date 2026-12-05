import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import weather_watch as W

KICK = '2026-12-06T18:00:00Z'
NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)


def payload(wind):
    times = ['2026-12-06T18:00', '2026-12-06T19:00', '2026-12-06T20:00']
    return {'hourly': {'time': times, 'wind_speed_10m': [wind] * 3, 'wind_gusts_10m': [wind + 8] * 3,
                       'precipitation': [0.0] * 3, 'temperature_2m': [40.0] * 3}}


def index(away, home):
    return {'events': [{'awayCode': away, 'homeCode': home, 'startsAt': KICK, 'roof': 'outdoors',
                        'latitude': 41.8, 'longitude': -87.6}]}


def history(away, home):
    row = lambda outcome, book, dec: {'at': '2026-12-05T10:00:00Z', 'book': book, 'kickoff': KICK, 'away': away, 'home': home,
                                      'market': 'totals', 'outcome': outcome, 'line': 44.5, 'decimal': dec, 'player': ''}
    return {'observations': [row('Under', 'fanduel', 1.91), row('Over', 'fanduel', 1.91)]}


def run(wind):
    fetch = lambda url: json.dumps(payload(wind)).encode()
    return W.build(index('JAX', 'CHI'), history('JAX', 'CHI'), NOW, fetch=fetch)


class TierTests(unittest.TestCase):
    def test_tiers(self):
        self.assertEqual(W.tier_of(16), 'wind15+')
        self.assertEqual(W.tier_of(15), 'wind15+')
        self.assertEqual(W.tier_of(12.4), 'wind10-15')
        self.assertEqual(W.tier_of(10), 'wind10-15')
        self.assertIsNone(W.tier_of(9.9))
        self.assertIsNone(W.tier_of(None))

    def test_candidate_gets_a_logged_under_but_is_not_windy(self):
        row = run(12)[0]
        self.assertEqual(row['tier'], 'wind10-15')
        self.assertFalse(row['windy'])
        self.assertEqual(row['bet']['side'], 'under')

    def test_original_record_is_unchanged(self):
        row = run(16)[0]
        self.assertTrue(row['windy'])
        self.assertEqual(row['tier'], 'wind15+')
        self.assertIn('bet', row)

    def test_calm_game_has_no_bet(self):
        row = run(6)[0]
        self.assertIsNone(row['tier'])
        self.assertNotIn('bet', row)

    def test_candidate_is_scored_apart_and_never_promoted(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / 'index.json').write_text(json.dumps(index('JAX', 'CHI')))
            (tmp / 'history.json').write_text(json.dumps(history('JAX', 'CHI')))
            old = W.forecast
            W.forecast = lambda lat, lon, fetch=None: payload(12)
            real_now = W.datetime
            try:
                class Fixed(datetime):
                    @classmethod
                    def now(cls, tz=None):
                        return NOW
                W.datetime = Fixed
                out = tmp / 'out.json'
                W.main(['--index', str(tmp / 'index.json'), '--history', str(tmp / 'history.json'), '--output', str(out)])
            finally:
                W.forecast = old
                W.datetime = real_now
            log = json.loads(out.read_text())
        self.assertEqual(log['candidate']['tier'], 'wind10-15')
        self.assertFalse(log['candidate']['adopted'])
        self.assertFalse(log['candidate']['shown'])
        self.assertFalse(log['candidate']['passes'])
        self.assertEqual(log['summary']['clv']['n'], 0)
        self.assertEqual(len(log['alerts']), 1)


if __name__ == '__main__':
    unittest.main()
