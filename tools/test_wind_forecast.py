"""Previous-day wind is context unless it beats the close on both seasons."""

import json
import unittest
from pathlib import Path

import wind_forecast as wind


class WindForecastTests(unittest.TestCase):
    def test_a_dome_and_a_missing_forecast_stay_out(self):
        self.assertIsNone(wind.forecast_context(18, 40, 1, 'dome'))
        self.assertIsNone(wind.forecast_context(None, None, None, 'outdoors'))
        text = wind.forecast_context(18, 48, 0, 'outdoors')
        self.assertIn('18 mph wind', text)
        self.assertIn('48 F', text)
        self.assertIn('0 mm rain', text)
        self.assertIn('The chance is not changed', text)
        self.assertIn('unavailable', wind.forecast_context(12, None, None))

    def test_kickoff_uses_the_previous_day_run_only(self):
        indexed = {
            '2025-09-07T13:00': {'wind': None, 'temp': 70, 'rain': 0},
            '2025-09-07T16:00': {'wind': 18, 'temp': 55, 'rain': 0.4},
            '2025-09-07T17:00': {'wind': 20, 'temp': 54, 'rain': 0.1},
        }
        self.assertIsNone(wind.kickoff_forecast(indexed, '2025-09-07', 13))
        reading = wind.kickoff_forecast(indexed, '2025-09-07', 16)
        self.assertEqual(reading['wind'], 18)
        self.assertEqual(reading['rain'], 0.5)
        self.assertIsNone(wind.kickoff_forecast(indexed, '2025-09-07', None))

    def test_wind_that_calls_every_under_beats_a_coin_flip(self):
        rows = []
        for week in range(1, 9):
            for index in range(8):
                rows.append({'season': 2024, 'week': week, 'wind': 20 if index % 2 == 0 else 5, 'over': 0 if index % 2 == 0 else 1})
        for season in (2025, 2026):
            for week in range(1, 4):
                for index in range(8):
                    rows.append({'season': season, 'week': week, 'wind': 20 if index % 2 == 0 else 5, 'over': 0 if index % 2 == 0 else 1})
        result = wind.walk_forward(rows, min_train=20, min_test=10)
        self.assertTrue(result['2025']['beatsClose'])
        self.assertTrue(result['2026']['beatsClose'])
        self.assertLess(result['2025']['brierForecast'], result['2025']['brierClose'])

    def test_a_coin_flip_does_not_beat_the_close(self):
        rows = [{'season': 2024, 'week': 1, 'wind': 10, 'over': index % 2} for index in range(40)]
        rows += [{'season': 2025, 'week': 1, 'wind': 10, 'over': index % 2} for index in range(40)]
        rows += [{'season': 2026, 'week': 1, 'wind': 10, 'over': index % 2} for index in range(40)]
        result = wind.walk_forward(rows, min_train=30, min_test=30)
        self.assertFalse(wind.passes(result))
        self.assertFalse(result['2025']['beatsClose'])

    def test_a_push_and_an_indoor_game_are_left_out(self):
        schedule = [
            {'game_type': 'REG', 'roof': 'outdoors', 'season': '2025', 'week': '1', 'home_score': '20', 'away_score': '10', 'total_line': '40', 'game_id': 'a'},
            {'game_type': 'REG', 'roof': 'outdoors', 'season': '2025', 'week': '1', 'home_score': '20', 'away_score': '20', 'total_line': '40', 'game_id': 'push'},
            {'game_type': 'REG', 'roof': 'dome', 'season': '2025', 'week': '1', 'home_score': '30', 'away_score': '27', 'total_line': '40', 'game_id': 'dome'},
        ]
        forecasts = {'a': {'wind': 15}, 'push': {'wind': 15}, 'dome': {'wind': 15}}
        rows = wind.total_rows(schedule, forecasts)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['over'], 0)

    def test_the_saved_comparison_does_not_change_the_chance(self):
        report = json.loads((Path(__file__).resolve().parents[1] / 'assets' / 'wind-forecast.json').read_text())
        self.assertEqual(report['schema'], 'coach-wind-forecast-v1')
        self.assertFalse(report['affectsServedNumber'])
        self.assertFalse(report['adopted'])
        self.assertFalse(report['passesBothSeasons'])
        self.assertEqual(report['fieldGoals'], 'unavailable')
        self.assertEqual(report['totals']['2025']['n'], 180)
        self.assertEqual(report['totals']['2025']['brierForecast'], 0.2511)
        self.assertEqual(report['totals']['2026']['n'], 115)
        self.assertTrue(report['totals']['2026']['beatsClose'])
        self.assertEqual(report['passingYards']['2025']['n'], 21)
        self.assertFalse(report['passingYards']['2025']['beatsClose'])
        self.assertEqual(report['passingYards']['2026']['n'], 47)
        self.assertTrue(report['passingYards']['2026']['beatsClose'])


if __name__ == '__main__':
    unittest.main()
