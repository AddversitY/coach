"""Previous-day wind is context unless it beats the close on both seasons."""

import csv
import json
import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import feature_gate
import wind_forecast as wind

LAMBEAU = wind.STADIUMS['Lambeau Field']
LUCAS_OIL = wind.STADIUMS['Lucas Oil Stadium']
# The nflverse games.csv header as published. It has no roof timestamp.
NFLVERSE_COLUMNS = (
    'game_id,season,game_type,week,gameday,weekday,gametime,away_team,away_score,home_team,home_score,'
    'location,result,total,overtime,old_game_id,gsis,nfl_detail_id,pfr,pff,espn,ftn,away_rest,home_rest,'
    'away_moneyline,home_moneyline,spread_line,away_spread_odds,home_spread_odds,total_line,under_odds,'
    'over_odds,div_game,roof,surface,temp,wind,away_qb_id,home_qb_id,away_qb_name,home_qb_name,'
    'away_coach,home_coach,referee,stadium_id,stadium'
).split(',')
# When each valid hour of snowy_night first arrived in a saved receipt.
ARRIVED = {
    '2025-12-31T22:00': '2025-12-30T22:00Z',
    '2025-12-31T23:00': '2025-12-30T23:30Z',
    '2026-01-01T00:00': '2025-12-31T00:00Z',
    '2026-01-01T01:00': '2025-12-31T01:00Z',
    '2026-01-01T02:00': '2025-12-31T02:00Z',
}


def provider(hourly):
    """Shaped like a Previous Runs response for timezone=UTC. No publication time."""
    return {
        'latitude': 44.5, 'longitude': -88.06, 'generationtime_ms': 0.4, 'utc_offset_seconds': 0,
        'timezone': 'GMT', 'timezone_abbreviation': 'GMT', 'elevation': 195.0,
        'hourly_units': {'time': 'iso8601', **{key: '' for key in hourly if key != 'time'}},
        'hourly': hourly,
    }


def snowy_night():
    return provider({
        'time': ['2025-12-31T22:00', '2025-12-31T23:00',
                 '2026-01-01T00:00', '2026-01-01T01:00', '2026-01-01T02:00'],
        'temperature_2m_previous_day1': [32, 31, 30, 29, 28],
        'wind_speed_10m_previous_day1': [12, 15, 20, 8, 3],
        'rain_previous_day1': [9, 0, 0, 0, 0],
        'showers_previous_day1': [0] * 5,
        'snowfall_previous_day1': [0, 0.1, 0.2, 0.3, 0.4],
        'precipitation_previous_day1': [9, 0.4, 0.6, 0.5, 0.5],
        'temperature_2m': [70] * 5, 'wind_speed_10m': [30] * 5,
        'rain': [3] * 5, 'snowfall': [0] * 5,
    })


def received(payload, at='2025-12-30T12:00Z'):
    return {**payload, 'fetchedAt': at}


def staged(payload, arrived=ARRIVED):
    """One receipt per arrival time. Hours not yet out come back null."""
    snapshots = []
    for fetched in sorted(set(arrived.values())):
        copy = json.loads(json.dumps(payload))
        hourly = copy['hourly']
        for i, stamp in enumerate(hourly['time']):
            if arrived.get(stamp, '9999') > fetched:
                for key, values in hourly.items():
                    if key != 'time' and isinstance(values, list) and i < len(values):
                        values[i] = None
        snapshots.append(received(copy, fetched))
    return snapshots


def save(cache, snapshots, point=LAMBEAU, name='saved.json'):
    path = wind._receipts(wind.receipt_store(cache), *point) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshots))


def schedule(path, *rows):
    with open(path, 'w', newline='') as handle:
        writer = csv.DictWriter(handle, NFLVERSE_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({'game_type': 'REG', 'location': 'Home', **row})


class WindForecastTests(unittest.TestCase):
    def test_one_saved_receipt_matches_eastern_kickoffs_across_dst(self):
        games = [
            {'game_id': name, 'date': day, 'gametime': '13:00', 'roof': 'outdoors', 'stadium': 'Lambeau Field'}
            for name, day in [('fall', date(2025, 9, 7)), ('winter', date(2025, 12, 7))]
        ]
        payload = received(provider({
            'time': ['2025-09-07T17:00', '2025-09-07T18:00', '2025-12-07T17:00', '2025-12-07T18:00'],
            'wind_speed_10m_previous_day1': [12, 30, 40, 15],
        }), '2025-09-06T12:00Z')
        with TemporaryDirectory() as directory, patch.object(wind.urllib.request, 'urlopen') as fetch:
            save(directory, [payload])
            forecasts, _ = wind.load_forecasts(games, wind.receipt_store(directory))
        fetch.assert_not_called()
        self.assertEqual(forecasts['fall']['wind'], 12)
        self.assertEqual(forecasts['winter']['wind'], 15)
        self.assertEqual(forecasts['fall']['forecastHour'], '2025-09-07T17:00+00:00')
        self.assertEqual(forecasts['winter']['forecastHour'], '2025-12-07T18:00+00:00')

    def test_only_games_not_yet_kicked_off_are_fetched_through_utc_midnight(self):
        games = [
            {'game_id': name, 'date': day, 'gametime': '15:00', 'roof': 'outdoors', 'stadium': 'Lambeau Field'}
            for name, day in [('old', date(2025, 12, 7)), ('today', date(2025, 12, 31))]
        ]
        history = received(provider({'time': ['2025-12-07T20:00'], 'wind_speed_10m_previous_day1': [7]}),
                           '2025-12-07T19:00Z')
        current = provider({
            'time': ['2025-12-31T20:00', '2025-12-31T21:00', '2025-12-31T22:00',
                     '2025-12-31T23:00', '2026-01-01T00:00'],
            'rain_previous_day1': [9, 0, 1, 2, 4],
            'showers_previous_day1': [0] * 5,
        })
        with (
            TemporaryDirectory() as directory,
            patch.object(wind.time, 'sleep'),
            patch.object(wind, 'datetime', wraps=datetime) as clock,
            patch.object(wind.urllib.request, 'urlopen') as fetch,
        ):
            save(directory, [history], name='old.json')
            fetch.return_value.__enter__.return_value.read.return_value = json.dumps(current).encode()
            clock.now.side_effect = datetime(2025, 12, 31, 12, tzinfo=wind.EASTERN).astimezone
            forecasts, _ = wind.load_forecasts(games, wind.receipt_store(directory))
        fetch.assert_called_once()
        query = parse_qs(urlsplit(fetch.call_args.args[0].full_url).query)
        self.assertEqual((query['start_date'], query['end_date']), (['2025-12-31'], ['2026-01-01']))
        self.assertEqual(forecasts['old']['wind'], 7)
        self.assertEqual(forecasts['today']['rain'], 7)

    def test_late_eastern_kickoff_refetches_incomplete_next_utc_day(self):
        game = {'game_id': 'night', 'date': date(2025, 12, 31), 'gametime': '22:15',
                'roof': 'outdoors', 'stadium': 'Lambeau Field'}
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
                forecasts, _ = wind.load_forecasts([game], wind.receipt_store(directory))
                self.assertEqual(forecasts['night']['precip'], expected)
            query = parse_qs(urlsplit(fetch.call_args.args[0].full_url).query)
            self.assertEqual(query['start_date'], ['2026-01-01'])
            self.assertEqual(query['end_date'], ['2026-01-01'])

    def test_current_utc_date_refreshes_missing_snow_and_records_receipt(self):
        game = {'game_id': 'day', 'date': date(2025, 12, 31), 'gametime': '13:00',
                'roof': 'outdoors', 'stadium': 'Lambeau Field'}
        hourly = snowy_night()['hourly']
        hourly['time'] = [f'2025-12-31T{hour}:00' for hour in range(18, 23)]
        complete = json.dumps(provider(hourly)).encode()
        hourly['snowfall_previous_day1'][-1] = None
        with (
            TemporaryDirectory() as directory,
            patch.object(wind.time, 'sleep'),
            patch.object(wind, 'datetime', wraps=datetime) as clock,
            patch.object(wind.urllib.request, 'urlopen') as fetch,
        ):
            store = wind.receipt_store(directory)
            fetch.return_value.__enter__.return_value.read.side_effect = [
                json.dumps(provider(hourly)).encode(), complete,
            ]
            for hour, expected in [(9, None), (11, 1)]:
                clock.now.side_effect = datetime(2025, 12, 31, hour, tzinfo=wind.EASTERN).astimezone
                forecasts, _ = wind.load_forecasts([game], store)
                self.assertEqual(forecasts['day']['snow'], expected)
                self.assertEqual(forecasts['day']['leadHours']['2025-12-31T18:00+00:00'], 13 - hour)
            self.assertEqual(fetch.call_count, 2)
            # Replaying after the game must use the receipt available then.
            clock.now.side_effect = datetime(2026, 1, 1, 9, tzinfo=wind.EASTERN).astimezone
            for cutoff, expected in [(5, None), (3, None), (2, 1)]:
                forecasts, _ = wind.load_forecasts([game], store, cutoff_hours=cutoff)
                if cutoff == 5:
                    self.assertNotIn('day', forecasts)
                else:
                    self.assertEqual(forecasts['day']['snow'], expected)
                    self.assertEqual(forecasts['day']['wind'], 12)
            self.assertEqual(fetch.call_count, 2)

    def test_non_utc_response_is_not_matched_to_utc_kickoff(self):
        payload = received(snowy_night())
        payload['utc_offset_seconds'] = -18000
        self.assertEqual(wind._index(payload), {})

    def test_replay_excludes_late_forecasts_even_if_only_last_hour_is_late(self):
        saved = wind.stack(staged(snowy_night()))
        for cutoff, hours in [(24, 0), (21, 3)]:
            with self.subTest(cutoff=cutoff):
                reading = wind.kickoff_forecast(saved, '2025-12-31', 17, cutoff_hours=cutoff)
                self.assertEqual((reading['wind'], reading['temp']), (12, 32))
                self.assertEqual(reading['windowHours'], hours)
                for key in ('rain', 'snow', 'precip'):
                    self.assertIsNone(reading[key])
        self.assertIsNone(wind.kickoff_forecast(saved, '2025-12-31', 17, cutoff_hours=25))
        at_cutoff = wind.kickoff_forecast(saved, '2025-12-31', 17, minute=15, cutoff_hours=20.25)
        self.assertEqual(at_cutoff['precip'], 2)

    def test_provider_response_counts_only_from_a_pregame_receipt(self):
        payload = snowy_night()
        self.assertNotIn('availableAt', payload)
        # Kickoff is 22:15Z. Open-Meteo says nothing about when the run was out.
        for receipt in (None, 'bad', '2025-12-30T21:00', '2025-12-31T22:45Z', '2026-01-01T00:00Z'):
            with self.subTest(receipt=receipt):
                saved = wind.stack([{**payload, 'fetchedAt': receipt}])
                self.assertIsNone(wind.kickoff_forecast(saved, '2025-12-31', 17, minute=15))
        saved = wind.stack([received(payload, '2025-12-31T00:45Z')])
        self.assertIsNone(wind.kickoff_forecast(saved, '2025-12-31', 17, minute=15, cutoff_hours=24))
        reading = wind.kickoff_forecast(saved, '2025-12-31', 17, minute=15, cutoff_hours=21.5)
        self.assertEqual(reading['wind'], 12)
        self.assertEqual(reading['leadHours']['2025-12-31T22:00+00:00'], 21.5)

    def test_negative_or_non_finite_cutoff_is_rejected(self):
        # Received 30 minutes after a 22:15Z kickoff.
        saved = wind.stack([received(snowy_night(), '2025-12-31T22:45Z')])
        self.assertIsNone(wind.kickoff_forecast(saved, '2025-12-31', 17, minute=15, cutoff_hours=0))
        game = {'game_id': 'g', 'date': date(2025, 12, 31), 'gametime': '17:15',
                'roof': 'closed', 'stadium': 'Lucas Oil Stadium'}
        decisions = {'g': [{'roof': 'closed', 'recordedAt': '2025-12-31T22:45Z', 'source': 'x'}]}
        self.assertEqual(wind.replay_roof(game, 0, decisions), 'unavailable')
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'games.csv'
            schedule(path, {'game_id': 'g', 'season': '2025', 'week': '18', 'gameday': '2025-12-31',
                            'gametime': '17:15', 'roof': 'outdoors', 'stadium': 'Lambeau Field'})
            for cutoff in (-1, -0.5, float('nan'), float('inf'), float('-inf'), None, '24', True):
                with self.subTest(cutoff=cutoff):
                    with self.assertRaises(ValueError):
                        wind.kickoff_forecast(saved, '2025-12-31', 17, minute=15, cutoff_hours=cutoff)
                    if cutoff is not None:
                        with self.assertRaises(ValueError):
                            wind.replay_roof(game, cutoff, decisions)
                    with self.assertRaises(ValueError):
                        wind.load_forecasts([game], wind.receipt_store(directory), fetch=False, cutoff_hours=cutoff)
                    with self.assertRaises(ValueError):
                        wind.measure(path, Path(directory), fetch=False, cutoff_hours=cutoff)

    def test_retractable_roof_needs_a_saved_decision_by_the_cutoff(self):
        with (
            TemporaryDirectory() as directory,
            patch.object(wind, 'datetime', wraps=datetime) as clock,
            patch.object(wind.urllib.request, 'urlopen') as fetch,
        ):
            clock.now.side_effect = datetime(2026, 1, 2, tzinfo=wind.EASTERN).astimezone
            save(directory, staged(snowy_night()), point=LUCAS_OIL)
            path = Path(directory) / 'games.csv'
            store = wind.receipt_store(directory)

            def replay(roof, *decided):
                (store / wind.ROOF_DECISIONS).unlink(missing_ok=True)
                for when, call in decided:
                    clock.now.side_effect = datetime.fromisoformat(when).astimezone
                    wind.record_roof_decision(store, 'game', call, 'https://www.colts.com/news/roof')
                clock.now.side_effect = datetime(2026, 1, 2, tzinfo=wind.EASTERN).astimezone
                schedule(path, {
                    'game_id': 'game', 'season': '2025', 'week': '18', 'gameday': '2025-12-31',
                    'weekday': 'Wednesday', 'gametime': '17:15', 'away_team': 'HOU', 'away_score': '10',
                    'home_team': 'IND', 'home_score': '20', 'total_line': '40', 'roof': roof,
                    'surface': 'fieldturf', 'stadium_id': 'IND00', 'stadium': 'Lucas Oil Stadium',
                })
                report = wind.measure(path, Path(directory), cutoff_hours=24)
                games = feature_gate.load_schedule(path)
                forecasts = feature_gate.load_forecasts(games, Path(directory), cutoff_hours=24)
                rows, _, coverage, _ = feature_gate.walk_games(games, {}, {}, {}, forecasts, [])
                self.assertEqual(report['coverage']['bySeason']['2025']['weatherByVariable'],
                                 coverage[2025]['weatherByVariable'])
                return report, rows, coverage[2025]

            late = '2025-12-31T15:00:00-05:00'
            on_time = '2025-12-30T17:15:00-05:00'
            # nflverse open/closed is written after the game; alone it proves nothing.
            unverified = replay('closed')
            self.assertEqual(unverified, replay('open'))
            self.assertEqual(unverified, replay('closed', (late, 'closed')))
            self.assertEqual(unverified[0]['forecasts']['game']['source'], 'unavailable')
            self.assertEqual(unverified[2]['weatherUnavailable'], 1)
            self.assertEqual(replay('closed', (on_time, 'closed'))[2]['weatherNeutral'], 1)
            # A later reversal cannot change what was known at the cutoff.
            self.assertEqual(replay('open', (on_time, 'closed'), (late, 'open'))[2]['weatherNeutral'], 1)
            self.assertEqual(replay('open', (on_time, 'open'))[1][0]['weather_wind'], 12)
            self.assertEqual(replay('', (on_time, 'open'))[1][0]['weather_wind'], 12)
            fetch.assert_not_called()
        self.assertNotIn('roof_confirmed_at', NFLVERSE_COLUMNS)

    def test_day_ahead_receipt_is_shared_by_both_entry_points(self):
        with (
            TemporaryDirectory() as directory,
            patch.object(wind.time, 'sleep'),
            patch.object(wind, 'datetime', wraps=datetime) as clock,
            patch.object(wind.urllib.request, 'urlopen') as fetch,
        ):
            path = Path(directory) / 'games.csv'
            schedule(
                path,
                {'game_id': 'night', 'season': '2025', 'week': '18', 'gameday': '2025-12-31', 'gametime': '17:15',
                 'home_team': 'GB', 'away_team': 'CHI', 'roof': ' Outdoors ', 'stadium': 'Lambeau Field',
                 'wind': '35', 'temp': '60'},
                {'game_id': 'indoor', 'season': '2025', 'week': '18', 'gameday': '2025-12-31', 'gametime': '17:15',
                 'home_team': 'DET', 'away_team': 'MIN', 'roof': 'dome', 'stadium': 'Ford Field',
                 'wind': '40', 'temp': '50'},
            )
            fetch.return_value.__enter__.return_value.read.return_value = json.dumps(snowy_night()).encode()
            # The day before: tomorrow's game is collected, not yet reported.
            clock.now.side_effect = datetime(2025, 12, 30, 17, tzinfo=wind.EASTERN).astimezone
            report = wind.measure(path, Path(directory))
            self.assertEqual(report['forecasts'], {})
            fetch.assert_called_once()
            query = parse_qs(urlsplit(fetch.call_args.args[0].full_url).query)
            self.assertEqual((query['start_date'], query['end_date']), (['2025-12-31'], ['2026-01-01']))
            self.assertEqual(query['timezone'], ['UTC'])
            self.assertEqual(set(query['hourly'][0].split(',')), {
                'temperature_2m_previous_day1', 'wind_speed_10m_previous_day1',
                'rain_previous_day1', 'showers_previous_day1', 'snowfall_previous_day1', 'precipitation_previous_day1',
            })
            # After the game, a clean replay reads that receipt; nothing is downloaded.
            clock.now.side_effect = datetime(2026, 1, 2, 9, tzinfo=wind.EASTERN).astimezone
            report = wind.measure(path, Path(directory), cutoff_hours=24)
            games = feature_gate.load_schedule(path)
            gate = feature_gate.load_forecasts(games, Path(directory), cutoff_hours=24)
            fetch.assert_called_once()
        reading = report['forecasts']['night']
        self.assertEqual(gate['night'], reading)
        self.assertEqual((reading['wind'], reading['temp']), (12, 32))
        self.assertEqual((reading['rain'], reading['snow'], reading['precip']), (0, 1, 2))
        self.assertEqual(reading['forecastHour'], '2025-12-31T22:00+00:00')
        self.assertEqual(set(reading['leadHours'].values()), {24.25})
        self.assertEqual(len(reading['leadHours']), 5)
        self.assertEqual(reading['source'], 'open-meteo-previous-day')
        self.assertNotIn('indoor', report['forecasts'])
        counts = report['coverage']['bySeason']['2025']['weatherByVariable']
        self.assertEqual(counts['snow'], {'available': 1, 'neutral': 1, 'unavailable': 0})

    def test_missing_kickoff_row_keeps_all_four_precipitation_intervals(self):
        payload = snowy_night()
        for series in payload['hourly'].values():
            series.pop(0)
        with TemporaryDirectory() as directory, patch.object(wind.urllib.request, 'urlopen') as fetch:
            save(directory, [received(payload)])
            path = Path(directory) / 'games.csv'
            schedule(path, {'game_id': 'night', 'season': '2025', 'week': '18', 'roof': 'outdoors',
                            'stadium': 'Lambeau Field', 'gameday': '2025-12-31', 'gametime': '17:15'})
            report = wind.measure(path, Path(directory))
        fetch.assert_not_called()
        reading = report['forecasts']['night']
        self.assertEqual(reading['windowHours'], 4)
        self.assertEqual((reading['rain'], reading['snow'], reading['precip']), (0, 1, 2))
        counts = report['coverage']['bySeason']['2025']['weatherByVariable']
        self.assertEqual({key for key, count in counts.items() if count['unavailable']}, {'wind', 'temp'})

    def test_showers_are_rain_but_missing_showers_do_not_mean_zero(self):
        payload = received(snowy_night())
        hourly = payload['hourly']
        hourly['showers_previous_day1'] = [9, 0.2, 0.5, 0.1, 0.7]
        hourly['snowfall_previous_day1'] = [0] * 5
        hourly['precipitation_previous_day1'] = hourly['showers_previous_day1'].copy()
        reading = wind.kickoff_forecast(wind.stack([payload]), '2025-12-31', 17)
        self.assertEqual((reading['rain'], reading['snow'], reading['precip']), (1.5, 0, 1.5))
        hourly['showers_previous_day1'][2] = None
        reading = wind.kickoff_forecast(wind.stack([payload]), '2025-12-31', 17)
        self.assertIsNone(reading['rain'])
        self.assertEqual(reading['precip'], 1.5)

    def test_missing_hours_do_not_become_dry_weather(self):
        payload = snowy_night()
        payload['hourly']['time'].pop()
        with TemporaryDirectory() as directory, patch.object(wind.urllib.request, 'urlopen'):
            save(directory, [received(payload)])
            path = Path(directory) / 'games.csv'
            schedule(
                path,
                {'game_id': 'short', 'season': '2025', 'roof': 'outdoors', 'stadium': 'Lambeau Field',
                 'gameday': '2025-12-31', 'gametime': '17:15', 'wind': '35', 'temp': '60'},
                {'game_id': 'missing', 'season': '2025', 'roof': 'outdoors', 'stadium': 'Unknown',
                 'gameday': '2025-12-31', 'gametime': '17:15', 'wind': '35', 'temp': '60'},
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
                payload = received(snowy_night())
                hourly = payload['hourly']
                hourly['snowfall_previous_day1'] = missing
                del hourly['rain_previous_day1']
                reading = wind.kickoff_forecast(wind.stack([payload]), '2025-12-31', 17)
                self.assertIsNone(reading['snow'])
                self.assertIsNone(reading['rain'])
                self.assertEqual(reading['precip'], 2)

    def test_feature_gate_counts_variables_independently_by_season(self):
        payload = snowy_night()
        payload['hourly']['wind_speed_10m_previous_day1'][0] = None
        del payload['hourly']['snowfall_previous_day1']
        with TemporaryDirectory() as directory, patch.object(wind.urllib.request, 'urlopen') as fetch:
            save(directory, staged(payload))
            path = Path(directory) / 'games.csv'
            schedule(
                path,
                {'game_id': 'partial', 'season': '2025', 'week': '18', 'roof': 'outdoors', 'stadium': 'Lambeau Field',
                 'gameday': '2025-12-31', 'gametime': '17:15', 'home_score': '20', 'away_score': '10',
                 'home_team': 'GB', 'away_team': 'CHI', 'wind': '35', 'temp': '60'},
                {'game_id': 'dome', 'season': '2025', 'week': '18', 'roof': 'dome', 'stadium': 'Ford Field',
                 'gameday': '2025-12-31', 'gametime': '17:15', 'home_score': '17', 'away_score': '14',
                 'home_team': 'DET', 'away_team': 'MIN', 'wind': '40', 'temp': '50'},
                {'game_id': 'absent', 'season': '2026', 'week': '1', 'roof': 'outdoors', 'stadium': 'Lambeau Field',
                 'gameday': '2026-09-13', 'gametime': '13:00', 'home_score': '17', 'away_score': '10',
                 'home_team': 'GB', 'away_team': 'MIN', 'wind': '10', 'temp': '70'},
            )
            games = feature_gate.load_schedule(path)
            forecasts = feature_gate.load_forecasts(games, Path(directory))
            early = feature_gate.load_forecasts(games, Path(directory), cutoff_hours=24)
        fetch.assert_not_called()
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
        for reading in indexed.values():
            reading['availableAt'] = '2025-09-07T13:00Z'
        indexed = {stamp: [reading] for stamp, reading in indexed.items()}
        self.assertIsNone(wind.kickoff_forecast(indexed, '2025-09-07', 13, require_wind=True))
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
