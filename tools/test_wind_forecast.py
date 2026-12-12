"""Previous-day wind is context unless it beats the close on both seasons."""

import json
import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import feature_gate
import wind_forecast as wind


def snowy_night():
    return {'hourly': {
        'time': ['2025-12-31T22:00', '2025-12-31T23:00',
                 '2026-01-01T00:00', '2026-01-01T01:00', '2026-01-01T02:00'],
        'temperature_2m_previous_day1': [32, 31, 30, 29, 28],
        'wind_speed_10m_previous_day1': [12, 15, 20, 8, 3],
        'rain_previous_day1': [9, 0, 0, 0, 0],
        'snowfall_previous_day1': [0, 0.1, 0.2, 0.3, 0.4],
        'precipitation_previous_day1': [9, 0.4, 0.6, 0.5, 0.5],
        'temperature_2m': [70] * 5, 'wind_speed_10m': [30] * 5,
        'rain': [3] * 5, 'snowfall': [0] * 5,
    }}


class WindForecastTests(unittest.TestCase):
    def test_one_utc_response_matches_eastern_kickoffs_across_dst(self):
        games = [
            {'game_id': name, 'date': day, 'gametime': '13:00', 'roof': 'open', 'stadium': 'Lambeau Field'}
            for name, day in [('fall', date(2025, 9, 7)), ('winter', date(2025, 12, 7))]
        ]
        payload = {'hourly': {
            'time': ['2025-09-07T17:00', '2025-09-07T18:00', '2025-12-07T17:00', '2025-12-07T18:00'],
            'wind_speed_10m_previous_day1': [12, 30, 40, 15],
        }}
        with patch.object(wind, '_fetch', return_value=payload) as fetch:
            forecasts, _ = wind.load_forecasts(games, Path('.'))
        fetch.assert_called_once()
        self.assertEqual(forecasts['fall']['wind'], 12)
        self.assertEqual(forecasts['winter']['wind'], 15)
        self.assertEqual(forecasts['fall']['forecastHour'], '2025-09-07T17:00+00:00')
        self.assertEqual(forecasts['winter']['forecastHour'], '2025-12-07T18:00+00:00')

    def test_same_day_request_reaches_final_interval_at_utc_midnight(self):
        games = [
            {'game_id': name, 'date': day, 'gametime': '15:00', 'roof': 'open', 'stadium': 'Lambeau Field'}
            for name, day in [('old', date(2025, 12, 7)), ('today', date(2025, 12, 31))]
        ]
        history = {'hourly': {'time': ['2025-12-07T20:00'], 'wind_speed_10m_previous_day1': [7]}}
        current = {'hourly': {
            'time': ['2025-12-31T20:00', '2025-12-31T21:00', '2025-12-31T22:00',
                     '2025-12-31T23:00', '2026-01-01T00:00'],
            'rain_previous_day1': [9, 0, 1, 2, 4],
        }}
        with (
            patch.object(wind, 'datetime', wraps=datetime) as clock,
            patch.object(wind, '_fetch', side_effect=[history, current]) as fetch,
        ):
            clock.now.return_value = datetime(2025, 12, 31, 12, tzinfo=wind.EASTERN)
            forecasts, _ = wind.load_forecasts(games, Path('.'))
        self.assertEqual([call.args[2:4] for call in fetch.call_args_list], [
            ('2025-12-07', '2025-12-30'), ('2025-12-31', '2026-01-01'),
        ])
        self.assertEqual(forecasts['old']['wind'], 7)
        self.assertEqual(forecasts['today']['rain'], 7)

    def test_late_eastern_kickoff_refetches_incomplete_next_utc_day(self):
        game = {'game_id': 'night', 'date': date(2025, 12, 31), 'gametime': '22:15',
                'roof': 'open', 'stadium': 'Lambeau Field'}
        payload = snowy_night()
        payload['hourly']['time'] = [f'2026-01-01T0{hour}:00' for hour in range(3, 8)]
        complete = json.dumps(payload).encode()
        payload['hourly']['time'].pop()
        with (
            TemporaryDirectory() as directory,
            patch.object(wind.time, 'sleep'),
            patch.object(wind, 'datetime', wraps=datetime) as clock,
            patch.object(wind.urllib.request, 'urlopen') as fetch,
        ):
            fetch.return_value.__enter__.return_value.read.side_effect = [json.dumps(payload).encode(), complete]
            for hour, expected in [(1, None), (12, 2)]:
                now = datetime(2025, 12, 31, hour, tzinfo=wind.EASTERN)
                clock.now.side_effect = now.astimezone
                forecasts, _ = wind.load_forecasts([game], Path(directory))
                self.assertEqual(forecasts['night']['precip'], expected)
            query = parse_qs(urlsplit(fetch.call_args.args[0].full_url).query)
            self.assertEqual(query['start_date'], ['2026-01-01'])
            self.assertEqual(query['end_date'], ['2026-01-01'])

    def test_non_utc_response_is_not_matched_to_utc_kickoff(self):
        payload = snowy_night()
        payload['utc_offset_seconds'] = -18000
        self.assertEqual(wind._index(payload), {})

    def test_replay_excludes_late_forecasts_even_if_only_last_hour_is_late(self):
        indexed = wind._index(snowy_night())
        for cutoff, hours in [(24, 0), (21, 3)]:
            with self.subTest(cutoff=cutoff):
                reading = wind.kickoff_forecast(indexed, '2025-12-31', 17, cutoff_hours=cutoff)
                self.assertEqual((reading['wind'], reading['temp']), (12, 32))
                self.assertEqual(reading['windowHours'], hours)
                for key in ('rain', 'snow', 'precip'):
                    self.assertIsNone(reading[key])
        self.assertIsNone(wind.kickoff_forecast(indexed, '2025-12-31', 17, cutoff_hours=25))
        at_cutoff = wind.kickoff_forecast(indexed, '2025-12-31', 17, minute=15, cutoff_hours=20.25)
        self.assertEqual(at_cutoff['precip'], 2)

    def test_previous_day_snow_is_separate_from_rain_across_midnight(self):
        with TemporaryDirectory() as directory, patch.object(wind.urllib.request, 'urlopen') as fetch:
            path = Path(directory) / 'games.csv'
            path.write_text(
                'game_id,season,week,game_type,roof,stadium,gameday,gametime,wind,temp\n'
                'night,2025,18,REG, Open ,Lambeau Field,2025-12-31,17:15,35,60\n'
                'indoor,2025,18,REG,closed,Ford Field,2025-12-31,17:15,40,50\n'
            )
            fetch.return_value.__enter__.return_value.read.return_value = json.dumps(snowy_night()).encode()
            with patch.object(wind.time, 'sleep'):
                report = wind.measure(path, Path(directory))
            fetch.assert_called_once()
            query = parse_qs(urlsplit(fetch.call_args.args[0].full_url).query)
            self.assertEqual(query['end_date'], ['2026-01-01'])
            self.assertEqual(query['timezone'], ['UTC'])
            self.assertEqual(set(query['hourly'][0].split(',')), {
                'temperature_2m_previous_day1', 'wind_speed_10m_previous_day1',
                'rain_previous_day1', 'snowfall_previous_day1', 'precipitation_previous_day1',
            })
        reading = report['forecasts']['night']
        self.assertEqual((reading['wind'], reading['temp']), (12, 32))
        self.assertEqual((reading['rain'], reading['snow'], reading['precip']), (0, 1, 2))
        self.assertEqual(reading['forecastHour'], '2025-12-31T22:00+00:00')
        self.assertEqual(reading['leadHours'], {
            '2025-12-31T22:00+00:00': 24.25,
            '2025-12-31T23:00+00:00': 23.25,
            '2026-01-01T00:00+00:00': 22.25,
            '2026-01-01T01:00+00:00': 21.25,
            '2026-01-01T02:00+00:00': 20.25,
        })
        self.assertEqual(reading['source'], 'open-meteo-previous-day')
        self.assertNotIn('indoor', report['forecasts'])
        counts = report['coverage']['bySeason']['2025']['weatherByVariable']
        self.assertEqual(counts['snow'], {'available': 1, 'neutral': 1, 'unavailable': 0})

    def test_missing_hours_do_not_become_dry_weather(self):
        payload = snowy_night()
        payload['hourly']['time'].pop()
        with TemporaryDirectory() as directory, patch.object(wind, '_fetch', return_value=payload):
            path = Path(directory) / 'games.csv'
            path.write_text(
                'game_id,season,game_type,roof,stadium,gameday,gametime,wind,temp\n'
                'short,2025,REG,open,Lambeau Field,2025-12-31,17:15,35,60\n'
                'missing,2025,REG,open,Unknown,2025-12-31,17:15,35,60\n'
            )
            report = wind.measure(path, Path(directory))
        short = report['forecasts']['short']
        self.assertEqual(short['wind'], 12)
        self.assertIsNone(short['rain'])
        self.assertIsNone(short['snow'])
        missing = report['forecasts']['missing']
        self.assertEqual(missing['source'], 'unavailable')
        self.assertIsNone(missing['wind'])
        self.assertIsNone(missing['temp'])

    def test_missing_forecast_cells_never_use_observations_or_total_precipitation(self):
        for missing in (None, [], [0, 0, None, 0, 0], [0, 0, float('nan'), 0, 0]):
            with self.subTest(missing=missing):
                hourly = snowy_night()['hourly']
                hourly['snowfall_previous_day1'] = missing
                del hourly['rain_previous_day1']
                reading = wind.kickoff_forecast(wind._index({'hourly': hourly}), '2025-12-31', 17)
                self.assertIsNone(reading['snow'])
                self.assertIsNone(reading['rain'])
                self.assertEqual(reading['precip'], 2)

    def test_feature_gate_counts_variables_independently_by_season(self):
        payload = snowy_night()
        payload['hourly']['wind_speed_10m_previous_day1'][0] = None
        del payload['hourly']['snowfall_previous_day1']
        with TemporaryDirectory() as directory, patch.object(wind, '_fetch', return_value=payload):
            path = Path(directory) / 'games.csv'
            path.write_text(
                'game_id,season,week,game_type,roof,stadium,gameday,gametime,home_score,away_score,home_team,away_team,wind,temp\n'
                'partial,2025,18,REG,outdoors,Lambeau Field,2025-12-31,17:15,20,10,GB,CHI,35,60\n'
                'dome,2025,18,REG,dome,Ford Field,2025-12-31,17:15,17,14,DET,MIN,40,50\n'
                'absent,2026,1,REG,open,Lambeau Field,2026-09-13,13:00,17,10,GB,MIN,10,70\n'
            )
            games = feature_gate.load_schedule(path)
            forecasts = feature_gate.load_forecasts(games, Path(directory))
            early = feature_gate.load_forecasts(games, Path(directory), cutoff_hours=24)
        self.assertEqual(set(forecasts), {'partial'})
        rows, _, coverage, _ = feature_gate.walk_games(games, {}, {}, {}, forecasts, [])
        self.assertIsNone(rows[0]['weather_wind'])
        self.assertEqual(rows[0]['weather_temp'], 32)
        self.assertEqual(rows[0]['weather_precip'], 2)
        self.assertEqual(rows[0]['weather_rain'], 0)
        self.assertEqual(rows[0]['weather_lead_hours']['2026-01-01T02:00+00:00'], 20.25)
        self.assertIsNone(rows[0]['weather_snow'])
        self.assertEqual(rows[2]['weather_source'], 'unavailable')
        self.assertIsNone(rows[2]['weather_temp'])
        first = coverage[2025]['weatherByVariable']
        self.assertEqual(first['rain'], {'available': 1, 'neutral': 1, 'unavailable': 0})
        self.assertEqual(first['snow'], {'available': 0, 'neutral': 1, 'unavailable': 1})
        self.assertEqual(first['wind'], first['snow'])
        self.assertEqual(coverage[2026]['weatherByVariable']['temp'],
                         {'available': 0, 'neutral': 0, 'unavailable': 1})
        early_rows, _, early_coverage, _ = feature_gate.walk_games(games, {}, {}, {}, early, [])
        self.assertEqual(early_rows[0]['weather_cutoff_hours'], 24)
        self.assertEqual(early_rows[0]['weather_temp'], 32)
        self.assertIsNone(early_rows[0]['weather_precip'])
        self.assertEqual(early_coverage[2025]['weatherByVariable']['rain']['unavailable'], 1)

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
            '2025-09-07T17:00': {'wind': None, 'temp': 70, 'rain': 0},
            '2025-09-07T20:00': {'wind': 18, 'temp': 55, 'rain': 0.4},
            '2025-09-07T21:00': {'wind': 20, 'temp': 54, 'rain': 0.1},
        }
        self.assertIsNone(wind.kickoff_forecast(indexed, '2025-09-07', 13))
        reading = wind.kickoff_forecast(indexed, '2025-09-07', 16)
        self.assertEqual(reading['wind'], 18)
        self.assertIsNone(reading['rain'])  # One interval cannot represent the whole game.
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
