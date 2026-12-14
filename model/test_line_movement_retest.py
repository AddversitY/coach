"""Line-movement retest. No downloads, no Odds API calls."""

import math
import random
import unittest
from datetime import datetime, timedelta, timezone

import line_movement_retest as lm
from gate_math import beats_main_each_season, score_column


def _espn(provider='ESPN BET', open_spread=-3.0, close_spread=-4.5, open_total=44.0, close_total=42.5,
          open_ml=(-150, 130), close_ml=(-200, 170)):
    return {
        'provider': provider,
        'open': {
            'homeSpread': open_spread, 'total': open_total,
            'homeMoneyline': open_ml[0], 'awayMoneyline': open_ml[1],
        },
        'close': {
            'homeSpread': close_spread, 'total': close_total,
            'homeMoneyline': close_ml[0], 'awayMoneyline': close_ml[1],
        },
    }


def _rows(seed=7, seasons=((2024, 18), (2025, 18), (2026, 13)), per_week=14, signal=0.0):
    rng = random.Random(seed)
    rows = []
    for season, weeks in seasons:
        for week in range(1, weeks + 1):
            for _ in range(per_week):
                base = rng.uniform(0.3, 0.7)
                move = rng.gauss(0, 1.5)
                logit = math.log(base / (1 - base)) + signal * move
                chance = 1 / (1 + math.exp(-logit))
                rows.append({
                    'season': season, 'week': week, 'market': 'spreads',
                    'base': base, 'move': move, 'y': 1 if rng.random() < chance else 0,
                })
    return rows


class FeatureTest(unittest.TestCase):
    def test_spread_move_points_toward_home(self):
        features = lm.espn_features(_espn(open_spread=-3.0, close_spread=-4.5))
        self.assertAlmostEqual(features['spreadMoveHome'], 1.5)
        features = lm.espn_features(_espn(open_spread=-3.0, close_spread=-1.0))
        self.assertAlmostEqual(features['spreadMoveHome'], -2.0)

    def test_total_move_points_toward_over(self):
        features = lm.espn_features(_espn(open_total=44.0, close_total=42.5))
        self.assertAlmostEqual(features['totalMove'], -1.5)

    def test_moneyline_move_is_home_log_odds_change(self):
        features = lm.espn_features(_espn(open_ml=(-150, 130), close_ml=(-200, 170)))
        self.assertGreater(features['mlMoveHome'], 0)
        same = lm.espn_features(_espn(open_ml=(-150, 130), close_ml=(-150, 130)))
        self.assertAlmostEqual(same['mlMoveHome'], 0.0)

    def test_missing_numbers_stay_missing(self):
        features = lm.espn_features(_espn(open_spread=None, open_total=None, open_ml=(None, 130)))
        self.assertIsNone(features['spreadMoveHome'])
        self.assertIsNone(features['totalMove'])
        self.assertIsNone(features['mlMoveHome'])
        self.assertIsNone(lm.espn_features(None)['spreadMoveHome'])

    def test_no_vig(self):
        self.assertAlmostEqual(lm.no_vig_american(-110, -110), 0.5)
        self.assertIsNone(lm.no_vig_american(None, -110))
        self.assertIsNone(lm.no_vig_american(0, -110))

    def test_game_key_uses_scorecard_codes(self):
        self.assertEqual(lm.game_key_from_id('2025_03_LA_SF'), (2025, 3, 'LAR', 'SF'))
        self.assertIsNone(lm.game_key_from_id('bad'))

    def test_verified_only_drops_unverified_opens(self):
        espn = {
            (2025, 1, 'ARI', 'SF'): _espn(provider='ESPN BET'),
            (2026, 1, 'ARI', 'SF'): _espn(provider='DraftKings'),
        }
        graded = {
            ((2025, 1, 'ARI', 'SF'), 'spreads'): {'main': 0.5, 'book': 0.5, 'y': 1, 'trainedThrough': (2024, 22)},
            ((2026, 1, 'ARI', 'SF'), 'spreads'): {'main': 0.5, 'book': 0.5, 'y': 0, 'trainedThrough': (2025, 22)},
        }
        rows = {row['season']: row for row in lm.build_game_rows(espn, graded, verified_only=True)}
        self.assertIsNotNone(rows[2025]['move'])
        self.assertIsNone(rows[2026]['move'])
        rows = {row['season']: row for row in lm.build_game_rows(espn, graded)}
        self.assertIsNotNone(rows[2026]['move'])

    def test_base_falls_back_to_book_only_without_main(self):
        graded = {
            ((2024, 1, 'ARI', 'SF'), 'h2h'): {'main': None, 'book': 0.4, 'y': 1, 'trainedThrough': ()},
            ((2025, 1, 'ARI', 'SF'), 'h2h'): {'main': 0.6, 'book': 0.4, 'y': 1, 'trainedThrough': (2024, 22)},
        }
        rows = {row['season']: row for row in lm.build_game_rows({}, graded)}
        self.assertEqual(rows[2024]['base'], 0.4)
        self.assertEqual(rows[2025]['base'], 0.6)


class WalkForwardTest(unittest.TestCase):
    def test_matches_gate_math_score_column(self):
        rows = _rows(signal=0.2)
        scored, _folds = lm.walk_forward_rows(rows, 'move', 'base', 'y')
        candidate, main = lm.season_blocks(scored)
        official = score_column(rows, 'move', 'base', 'y')
        for season in ('2025', '2026'):
            block = official['seasons'][season]
            self.assertEqual(block['n'], candidate[season]['n'])
            self.assertAlmostEqual(block['brier'], candidate[season]['brier'], places=12)
            self.assertAlmostEqual(block['logLoss'], candidate[season]['logLoss'], places=12)
            self.assertAlmostEqual(block['brierBaseline'], main[season]['brier'], places=12)
            self.assertAlmostEqual(block['logLossBaseline'], main[season]['logLoss'], places=12)
            self.assertIn('meanBetaGameWeighted', candidate[season])
        self.assertTrue(lm.matches_score_column(official, candidate, main, _folds))

    def test_gate_math_check_catches_each_field(self):
        rows = _rows(signal=0.2)
        scored, folds = lm.walk_forward_rows(rows, 'move', 'base', 'y')
        candidate, main = lm.season_blocks(scored)
        official = score_column(rows, 'move', 'base', 'y')
        self.assertTrue(lm.matches_score_column(official, candidate, main, folds))
        for target, field, bump in (
            (candidate, 'n', 1), (main, 'n', 1), (candidate, 'brier', 1e-9),
            (main, 'brier', 1e-9), (candidate, 'logLoss', 1e-9), (main, 'logLoss', 1e-9),
        ):
            target['2026'][field] += bump
            self.assertFalse(lm.matches_score_column(official, candidate, main, folds), field)
            target['2026'][field] -= bump
        self.assertFalse(lm.matches_score_column(official, candidate, main, folds[:-1]))
        moved = [dict(fold) for fold in folds]
        moved[0]['nTrain'] += 1
        self.assertFalse(lm.matches_score_column(official, candidate, main, moved))

    def test_folds_never_see_the_test_week(self):
        _scored, folds = lm.walk_forward_rows(_rows(), 'move', 'base', 'y')
        self.assertTrue(folds)
        for fold in folds:
            self.assertLess(fold['maxTrainKey'], fold['testKey'])

    def test_real_signal_passes_and_noise_does_not(self):
        strong = _rows(signal=0.8)
        scored, _ = lm.walk_forward_rows(strong, 'move', 'base', 'y')
        candidate, main = lm.season_blocks(scored)
        self.assertTrue(beats_main_each_season(candidate, main))
        noise = [dict(row, move=0.0 if row['season'] == 2026 else row['move']) for row in _rows(signal=0.0)]
        scored, _ = lm.walk_forward_rows(noise, 'move', 'base', 'y')
        candidate, main = lm.season_blocks(scored)
        self.assertFalse(beats_main_each_season(candidate, main))

    def test_missing_season_fails_gate(self):
        rows = [row for row in _rows(signal=0.8) if row['season'] != 2026]
        scored, _ = lm.walk_forward_rows(rows, 'move', 'base', 'y')
        candidate, main = lm.season_blocks(scored)
        self.assertNotIn('2026', candidate)
        self.assertFalse(beats_main_each_season(candidate, main))

    def test_run_market_reports_unavailable_season(self):
        rows = [row for row in _rows() if row['season'] != 2026]
        for row in rows:
            row['trainedThrough'] = (row['season'] - 1, 22)
            row['main'] = row['base']
        block = lm.run_market(rows, 'spreads', label='test')
        self.assertEqual(block['seasons']['2026']['status'], 'unavailable')
        self.assertFalse(block['beatsMainEachSeason'])
        self.assertTrue(block['matchesGateMathScoreColumn'])
        self.assertEqual(block['foldsTrainedOnSameOrLaterWeek'], 0)
        self.assertEqual(block['mainForecastsFitOnSameOrLaterWeek'], 0)

    def test_bootstrap_is_repeatable(self):
        scored, _ = lm.walk_forward_rows(_rows(signal=0.2), 'move', 'base', 'y')
        first = lm.week_bootstrap(scored, 2025, draws=200)
        second = lm.week_bootstrap(scored, 2025, draws=200)
        self.assertEqual(first, second)
        self.assertGreater(first['brierSE'], 0)

    def test_placebo_keeps_each_weeks_moves(self):
        rows = _rows()
        shuffled = lm.shuffled_within_week(rows, 'move')
        for season, week in ((2025, 3), (2026, 7)):
            before = sorted(row['move'] for row in rows if (row['season'], row['week']) == (season, week))
            after = sorted(row['move'] for row in shuffled if (row['season'], row['week']) == (season, week))
            self.assertEqual(before, after)
        self.assertNotEqual([row['move'] for row in rows], [row['move'] for row in shuffled])


class CheckpointTest(unittest.TestCase):
    kickoff = datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc)

    def _times(self, *minutes):
        return sorted(self.kickoff - timedelta(minutes=value) for value in minutes)

    def test_picks_latest_snapshot_not_after_checkpoint(self):
        times = self._times(400, 190, 175, 5)
        chosen = lm.checkpoint_snapshot(times, self.kickoff, 180)
        self.assertEqual(chosen, self.kickoff - timedelta(minutes=190))

    def test_stale_snapshot_is_not_a_checkpoint(self):
        times = self._times(400, 5)
        self.assertIsNone(lm.checkpoint_snapshot(times, self.kickoff, 180))
        self.assertIsNone(lm.checkpoint_snapshot(self._times(5), self.kickoff, 10))

    def test_window(self):
        self.assertEqual(lm.window_minutes(10), 10.0)
        self.assertEqual(lm.window_minutes(1440), 720.0)

    @staticmethod
    def _quote(at, market='spreads', book='fanduel', kickoff='2026-11-29T18:00:00Z', lines=(-3.5, 3.5),
               outcomes=('Los Angeles Rams', 'Arizona Cardinals')):
        return [
            {'market': market, 'book': book, 'at': at, 'kickoff': kickoff, 'away': 'ARI', 'home': 'LA',
             'outcome': outcome, 'line': line, 'decimal': 1.91}
            for outcome, line in zip(outcomes, lines)
        ]

    def test_snapshot_times_drop_rows_at_or_after_kickoff(self):
        kickoffs = {(2026, 'ARI', 'LAR'): (12, self.kickoff, True)}
        rows = (
            self._quote('2026-11-29T15:00:00Z')
            + self._quote('2026-11-29T18:01:00Z', kickoff='2026-11-29T18:05:00Z')
            + [{'market': 'player_pass_yds', 'at': '2026-11-29T15:00:00Z', 'kickoff': '2026-11-29T18:00:00Z',
                'away': 'ARI', 'home': 'LA', 'outcome': 'Over', 'line': 200.5, 'decimal': 1.9}]
        )
        games = lm.snapshot_times(rows, kickoffs)
        self.assertEqual(list(games), [(2026, 12, 'ARI', 'LAR')])
        self.assertEqual(len(games[(2026, 12, 'ARI', 'LAR')]['times']), 1)

    def test_one_sided_quote_is_not_a_snapshot(self):
        kickoffs = {(2026, 'ARI', 'LAR'): (12, self.kickoff, True)}
        one_side = self._quote('2026-11-29T15:00:00Z')[:1]
        mismatched = self._quote('2026-11-29T16:00:00Z', market='totals', lines=(44.5, 45.5), outcomes=('Over', 'Under'))
        self.assertEqual(lm.snapshot_times(one_side + mismatched, kickoffs), {})
        self.assertTrue(lm.two_sided('totals', [('Over', 44.5, 1.9), ('Under', 44.5, 1.9)]))
        self.assertFalse(lm.two_sided('spreads', [('A', -3.5, 1.9), ('B', -3.5, 1.9)]))
        self.assertTrue(lm.two_sided('h2h', [('A', None, 1.5), ('B', None, 2.6)]))

    def test_move_needs_same_book_and_market(self):
        kickoffs = {(2026, 'ARI', 'LAR'): (12, self.kickoff, True)}
        early = self._quote('2026-11-29T14:00:00Z', book='draftkings')
        late = self._quote('2026-11-29T15:00:00Z', book='fanduel')
        games = lm.snapshot_times(early + late, kickoffs)
        table, violations = lm.checkpoint_coverage(games)
        self.assertEqual(violations, 0)
        self.assertEqual(table['T-3h']['2026']['gamesWithCheckpoint'], 1)
        self.assertEqual(table['T-3h']['2026']['gamesWithSameBookMarketEarlierQuote'], 0)
        games = lm.snapshot_times(early + late + self._quote('2026-11-29T13:00:00Z', book='fanduel'), kickoffs)
        table, violations = lm.checkpoint_coverage(games)
        self.assertEqual(violations, 0)
        self.assertEqual(table['T-3h']['2026']['gamesWithSameBookMarketEarlierQuote'], 1)
        self.assertEqual(table['T-3h']['2026']['gamesWithMoveAndResult'], 1)

    def test_coverage_counts_and_no_violations(self):
        pair = ('fanduel', 'spreads')
        games = {
            (2026, 12, 'ARI', 'LAR'): {'kickoff': self.kickoff, 'final': True, 'times': self._times(2000, 190),
                                       'quotes': {pair: self._times(2000, 190)}},
            (2026, 12, 'BUF', 'KC'): {'kickoff': self.kickoff, 'final': False, 'times': self._times(185),
                                      'quotes': {pair: self._times(185)}},
        }
        table, violations = lm.checkpoint_coverage(games)
        self.assertEqual(violations, 0)
        self.assertEqual(table['T-3h']['2026'], {
            'gamesWithCheckpoint': 2, 'gamesWithSameBookMarketEarlierQuote': 1, 'gamesWithMoveAndResult': 1,
        })
        self.assertEqual(table['T-3h']['2025']['gamesWithCheckpoint'], 0)
        self.assertEqual(table['T-10m']['2026']['gamesWithCheckpoint'], 0)

    def test_prop_coverage_needs_two_times(self):
        rows = [
            {'market': 'player_rush_yds', 'at': '2026-11-29T15:00:00Z', 'kickoff': '2026-11-29T18:00:00Z',
             'eventId': 'e', 'player': 'A', 'outcome': 'Over', 'book': 'fanduel'},
            {'market': 'player_rush_yds', 'at': '2026-11-29T16:00:00Z', 'kickoff': '2026-11-29T18:00:00Z',
             'eventId': 'e', 'player': 'A', 'outcome': 'Over', 'book': 'fanduel'},
            {'market': 'player_rush_yds', 'at': '2026-11-29T16:00:00Z', 'kickoff': '2026-11-29T18:00:00Z',
             'eventId': 'e', 'player': 'B', 'outcome': 'Over', 'book': 'fanduel'},
        ]
        out = lm.prop_snapshot_coverage(rows)
        self.assertEqual(out['2026'], {'propSidesPriced': 2, 'propSidesWithTwoOrMoreTimes': 1})
        self.assertEqual(out['2025'], {'propSidesPriced': 0, 'propSidesWithTwoOrMoreTimes': 0})


class PropLogTest(unittest.TestCase):
    def test_counts_clv_and_scorecard_rows(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            kickoff = '2026-11-29T18:00:00Z'
            (base / 'prop-consensus.json').write_text(json.dumps({'alerts': [
                {'kickoff': kickoff, 'clv': 0.1, 'bet': {'fairChance': 0.4}},
                {'kickoff': kickoff, 'clv': None, 'bet': {}},
            ]}))
            (base / 'prop-pricing.json').write_text(json.dumps({
                'alerts': [{'kickoff': kickoff, 'closeChance': 0.5, 'clv': -0.02, 'clvStatus': 'scored'}],
                'scorecardRows': [
                    {'season': 2026, 'coach': 0.51, 'prior': 0.50, 'actual': 30, 'resultStatus': 'final'},
                    {'season': 2026, 'coach': 0.5, 'prior': 0.5, 'actual': 3, 'resultStatus': 'final'},
                    {'season': 2026, 'coach': 0.5, 'prior': None, 'actual': None, 'resultStatus': 'unavailable'},
                ],
            }))
            logs = lm.prop_log_counts(base)
            self.assertEqual(logs['prop-consensus']['2026']['withScoredCloseComparison'], 1)
            self.assertEqual(logs['prop-pricing']['2026']['withScoredCloseComparison'], 1)
            self.assertEqual(logs['prop-crossline'], 'unavailable')
            rows = lm.prop_pricing_scorecard_counts(base)['2026']
            self.assertEqual(rows, {
                'rows': 3, 'withOneHourChance': 3, 'withCloseChance': 2, 'withFinalResult': 2,
                'withAllThree': 2, 'allThreeAndOneHourDiffersFromClose': 1,
            })


class DefaultOffTest(unittest.TestCase):
    def test_candidate_is_off(self):
        self.assertFalse(lm.LINE_MOVEMENT_CANDIDATE)


if __name__ == '__main__':
    unittest.main()
