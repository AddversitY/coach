import io
import json
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

from accuracy_scorecard import (
    _paired_chances,
    _saved_agreed,
    _travel_rows,
    apply_platt,
    build_from_files,
    build_scorecard,
    fallback_closes,
    no_vig,
    schedule_from_csv,
    sentence,
    shifted_probability,
    travel_experiment,
)
from build_features import _lookup, attach_longitudes, contexts_for
from nfl_model import ScheduleGame
from nfl_model_v2 import assemble_v2, travel_margin_points
from weather import STADIUMS


NOW = datetime(2026, 11, 21, 22, tzinfo=timezone.utc)


def game(home_score, away_score, week=10):
    return {
        'season': 2026,
        'week': week,
        'date': __import__('datetime').date(2026, 11, 15),
        'away': 'BUF',
        'home': 'KC',
        'home_score': home_score,
        'away_score': away_score,
    }


def close(market, outcome, decimal, line, book='draftkings'):
    return {
        'at': '2026-11-15T16:00:00Z',
        'book': book,
        'eventId': 'nflverse:2026_10_BUF_KC',
        'kickoff': '2026-11-15T18:00:00Z',
        'season': 2026,
        'week': 10,
        'away': 'BUF',
        'home': 'KC',
        'market': market,
        'outcome': outcome,
        'line': line,
        'decimal': decimal,
    }


def model():
    return {
        'v2': {
            'sigma': 13,
            'totalSigma': 13,
            'marginCap': 4,
            'totalCap': 6,
            'scales': {
                'qb': 0, 'injury': 0, 'rest': 0, 'travel': 0,
                'weather': 0, 'injuryTotal': 0, 'qbTotal': 0,
            },
            'coverCalibration': {'intercept': 0, 'slope': 1},
            'totalCalibration': {'intercept': 0, 'slope': 1},
            'teams': {'BUF': {'homeLon': -78.8}, 'KC': {'homeLon': -94.5}},
            'walkForward': {'folds': [fold((2026, 9))]},
        }
    }


def fold(through, intercept=0, slope=1, season=None, week=None):
    return {
        'season': season,
        'week': week,
        'trainedThrough': list(through),
        'trainGames': 500,
        'scales': {
            'qb': 0, 'injury': 0, 'rest': 0, 'travel': 0,
            'weather': 0, 'injuryTotal': 0, 'qbTotal': 0,
        },
        'coverCalibration': {'intercept': intercept, 'slope': slope},
        'totalCalibration': {'intercept': intercept, 'slope': slope},
    }


class AccuracyScorecardTests(unittest.TestCase):
    def test_no_vig_needs_both_sides(self):
        self.assertAlmostEqual(no_vig(1.91, 1.91), 0.5)
        self.assertIsNone(no_vig(1.91, None))
        self.assertIsNone(no_vig(1.0, 1.91))

    def test_saved_pairs_require_matching_lines_for_the_market(self):
        kickoff = datetime(2026, 11, 15, 18, tzinfo=timezone.utc)
        cases = [
            ('spreads', 'Kansas City Chiefs', 'Buffalo Bills', -3, -3, 3),
            ('totals', 'Over', 'Under', 45, -45, 45),
        ]
        for market, left, right, line, bad_line, good_line in cases:
            with self.subTest(market=market):
                saved = {'home': 'KC', 'away': 'BUF', 'rows': [
                    close(market, left, 1.91, line), close(market, right, 1.91, bad_line),
                ]}
                self.assertIsNone(_saved_agreed(saved, kickoff, market, fresh_only=True))
                saved['rows'][1]['line'] = good_line
                self.assertEqual(_saved_agreed(saved, kickoff, market, fresh_only=True)['line'], line)

    def test_close_disclosure_says_game_lines_are_out_of_sample(self):
        with patch('accuracy_scorecard.load_json', side_effect=lambda path: {'asOf': '2026-12-03'} if path == 'model' else {}):
            card = build_from_files(
                history_path='history', results_path='results', model_path='model',
                props_path='props', chances_path='chances', output_path=None,
                now=NOW, schedule=[], fetch=False,
            )
        # No walk-forward block in this model file: say in-sample plainly.
        self.assertIn('treat them as in-sample', card['closeSourceNote'])
        self.assertIn('(as of 2026-12-03)', card['closeSourceNote'])
        self.assertEqual(card['sampleStatus'], 'in-sample-pending-refit')
        self.assertIn('not a pick', card['notice'])
        with patch('accuracy_scorecard.load_json', side_effect=lambda path: model() if path == 'model' else {}):
            card = build_from_files(
                history_path='history', results_path='results', model_path='model',
                props_path='props', chances_path='chances', output_path=None,
                now=NOW, schedule=[], fetch=False,
            )
        self.assertIn('out of sample', card['closeSourceNote'])
        self.assertIn('saw only earlier weeks', card['closeSourceNote'])
        self.assertIn('rest and travel only', card['closeSourceNote'])
        self.assertNotIn('in-sample', card['closeSourceNote'])
        self.assertIn('walk-forward backtest', card['notice'])
        self.assertIn('not a pick', card['notice'])
        self.assertEqual(card['sampleStatus'], 'out-of-sample')
        self.assertEqual(card['sample']['spreads'], 'out-of-sample: weights fit only on earlier weeks')
        self.assertEqual(card['sample']['props'], 'served before kickoff')

    def test_zero_residual_leaves_the_market_before_calibration(self):
        self.assertAlmostEqual(shifted_probability(0.62, 0, 13), 0.62)
        self.assertAlmostEqual(apply_platt(0.5, 0, 1), 0.5)

    def test_a_week_without_a_saved_close_is_unavailable(self):
        card = build_scorecard(
            closes=[],
            schedule=[game(24, 17)],
            model=model(),
            props=[],
            chances=[],
            previous=None,
            now=NOW,
            season=2026,
        )
        week = next(row for row in card['weeks'] if row['week'] == 10)
        self.assertEqual(week['status'], 'unavailable')
        self.assertIsNone(week['coachBrier'])
        self.assertIn('unavailable', week['sentence'])
        self.assertIn('No closing prices were saved', week['sentence'])
        self.assertIsNone(card['seasonToDate']['coachBrier'])

    def test_finished_game_scores_coach_and_the_book_on_the_same_line(self):
        closes = [
            close('spreads', 'Kansas City Chiefs', 1.91, -3.5),
            close('spreads', 'Buffalo Bills', 1.91, 3.5),
            close('totals', 'Over', 1.91, 44.5),
            close('totals', 'Under', 1.91, 44.5),
            close('h2h', 'Kansas City Chiefs', 1.50, None),
            close('h2h', 'Buffalo Bills', 2.60, None),
        ]
        card = build_scorecard(
            closes=closes,
            schedule=[game(24, 17)],
            model=model(),
            props=[],
            chances=[],
            previous=None,
            now=NOW,
            season=2026,
        )
        week = next(row for row in card['weeks'] if row['week'] == 10)
        self.assertEqual(week['status'], 'scored')
        self.assertEqual(week['picks'], 3)
        self.assertIsNotNone(week['coachBrier'])
        self.assertIsNotNone(week['bookBrier'])
        self.assertIn('lower is better', week['sentence'])
        self.assertIn('not a pick', week['sentence'])
        self.assertNotIn('unit', week['sentence'].lower())
        self.assertNotIn('bankroll', week['sentence'].lower())
        families = {row['family'] for row in card['lines']}
        self.assertEqual(families, {'spreads', 'totals', 'h2h'})
        spread = next(row for row in card['lines'] if row['family'] == 'spreads')
        self.assertEqual(spread['result'], 1)
        self.assertAlmostEqual(spread['book'], 0.5)

    def test_a_push_does_not_enter_the_score(self):
        closes = [
            close('spreads', 'Kansas City Chiefs', 1.91, -7.0),
            close('spreads', 'Buffalo Bills', 1.91, 7.0),
        ]
        card = build_scorecard(
            closes=closes,
            schedule=[game(24, 17)],
            model=model(),
            props=[],
            chances=[],
            previous=None,
            now=NOW,
            season=2026,
        )
        week = next(row for row in card['weeks'] if row['week'] == 10)
        self.assertEqual(week['picks'], 0)
        self.assertEqual(week['pushes'], 1)
        self.assertIsNone(week['coachBrier'])
        self.assertIn('pushed', week['sentence'])

    def test_closer_tally_uses_the_chance_nearer_the_result(self):
        text = sentence(
            {
                'status': 'scored',
                'picks': 2,
                'coachBrier': 0.253,
                'bookBrier': 0.251,
                'coachLogLoss': 0.700,
                'bookLogLoss': 0.696,
                'coachCloser': 0,
                'bookCloser': 2,
                'same': 0,
                'waiting': 0,
                'families': {
                    'spreads': {'status': 'unavailable'},
                    'totals': {'status': 'unavailable'},
                    'h2h': {'status': 'unavailable'},
                    'props': {'status': 'scored'},
                },
            },
            season=2026,
            week=2,
        )
        self.assertIn('the books were slightly more accurate: 0.251 vs 0.253', text)
        self.assertIn('lower is better', text)
        self.assertIn('Coach was closer on 0 and the books on 2', text)
        self.assertIn('Spreads, totals and moneylines are unavailable', text)

    def test_a_prop_without_a_served_chance_is_not_invented(self):
        card = build_scorecard(
            closes=[],
            schedule=[game(None, None, week=2)],
            model=model(),
            props=[{
                'season': 2026, 'week': 2, 'playerId': '00-1', 'metric': 'passing_yards',
                'line': 208.5, 'actual': 187, 'prior': 0.49,
            }],
            chances=[],
            previous=None,
            now=NOW,
            season=2026,
        )
        week = next(row for row in card['weeks'] if row['week'] == 2)
        self.assertEqual(week['status'], 'unavailable')
        self.assertEqual(week['reason'], 'no-chance')
        self.assertIsNone(week['coachBrier'])
        self.assertIn("Coach's chance", week['sentence'])
        self.assertEqual(card['lines'], [])

    def test_a_saved_prop_chance_is_scored_against_the_close(self):
        card = build_scorecard(
            closes=[],
            schedule=[],
            model=model(),
            props=[{
                'season': 2026, 'week': 2, 'playerId': '00-1', 'metric': 'passing_yards',
                'line': 208.5, 'actual': 187, 'prior': 0.50,
            }],
            chances=[{
                'season': 2026, 'week': 2, 'playerId': '00-1', 'metric': 'passing_yards',
                'line': 208.5, 'coach': 0.80,
            }],
            previous=None,
            now=NOW,
            season=2026,
        )
        week = next(row for row in card['weeks'] if row['week'] == 2)
        self.assertEqual(week['picks'], 1)
        self.assertEqual(week['bookCloser'], 1)
        self.assertEqual(week['coachCloser'], 0)
        self.assertAlmostEqual(week['bookBrier'], 0.25)
        self.assertAlmostEqual(week['coachBrier'], 0.64)

    def test_two_closes_for_one_prop_count_once(self):
        base = {
            'season': 2026, 'week': 2, 'playerId': '00-1', 'metric': 'passing_yards',
            'line': 208.5, 'actual': 187,
        }
        card = build_scorecard(
            closes=[],
            schedule=[],
            model=model(),
            props=[
                {**base, 'prior': 0.70, 'pinnacle': None, 'books': 4, 'stale': 0},
                {**base, 'prior': 0.50, 'pinnacle': 0.49, 'books': 2, 'stale': 0},
            ],
            chances=[{**base, 'coach': 0.80}],
            previous=None,
            now=NOW,
            season=2026,
        )
        self.assertEqual(len(card['lines']), 1)
        self.assertAlmostEqual(card['lines'][0]['book'], 0.50)
        self.assertEqual(card['seasonToDate']['picks'], 1)

    def test_a_frozen_chance_is_not_replaced(self):
        first = build_scorecard(
            closes=[
                close('h2h', 'Kansas City Chiefs', 1.50, None),
                close('h2h', 'Buffalo Bills', 2.60, None),
            ],
            schedule=[game(24, 17)],
            model=model(),
            props=[],
            chances=[],
            previous=None,
            now=NOW,
            season=2026,
        )
        stored = json.loads(json.dumps(first))
        stored['lines'][0]['coach'] = 0.42
        second = build_scorecard(
            closes=[
                close('h2h', 'Kansas City Chiefs', 1.20, None),
                close('h2h', 'Buffalo Bills', 4.0, None),
            ],
            schedule=[game(24, 17)],
            model=model(),
            props=[],
            chances=[],
            previous=stored,
            now=NOW,
            season=2026,
        )
        self.assertEqual(second['lines'][0]['coach'], 0.42)
        self.assertEqual(len(second['lines']), 1)

    def test_unfinished_saved_closes_wait_instead_of_inventing_a_result(self):
        card = build_scorecard(
            closes=[
                close('h2h', 'Kansas City Chiefs', 1.50, None),
                close('h2h', 'Buffalo Bills', 2.60, None),
            ],
            schedule=[game(None, None)],
            model=model(),
            props=[],
            chances=[],
            previous=None,
            now=NOW,
            season=2026,
        )
        week = next(row for row in card['weeks'] if row['week'] == 10)
        self.assertEqual(week['status'], 'pending')
        self.assertIsNone(week['coachBrier'])
        self.assertIn('no final result', week['sentence'])
        self.assertEqual(card['lines'], [])


def official(**changes):
    row = {
        'season': 2026, 'week': 10, 'home': 'KC', 'away': 'BUF',
        'homeScore': 24, 'awayScore': 17,
        'spreadLine': 3.5, 'totalLine': 44.5,
        'homeSpreadOdds': -110.0, 'awaySpreadOdds': -110.0,
        'overOdds': -110.0, 'underOdds': -110.0,
        'homeMoneyline': -200.0, 'awayMoneyline': 170.0,
    }
    row.update(changes)
    return {'games': [row]}


def unlabeled(market, outcome, decimal, line, at='2026-11-15T17:30:00Z', kickoff='2026-11-15T18:00:00Z'):
    row = close(market, outcome, decimal, line)
    row.update({'at': at, 'kickoff': kickoff, 'season': None, 'week': None, 'eventId': 'abc123'})
    return row


def saved_spread(**changes):
    return [
        unlabeled('spreads', 'Kansas City Chiefs', 1.91, -3.5, **changes),
        unlabeled('spreads', 'Buffalo Bills', 1.91, 3.5, **changes),
    ]


def build(**changes):
    args = dict(
        closes=[], schedule=[game(24, 17)], model=model(), props=[], chances=[],
        previous=None, now=NOW, season=2026,
    )
    args.update(changes)
    return build_scorecard(**args)


class CloseSourceTests(unittest.TestCase):
    def test_the_official_nflverse_close_grades_a_week_with_no_saved_price(self):
        card = build(official=official())
        week = next(row for row in card['weeks'] if row['week'] == 10)
        self.assertEqual(week['status'], 'scored')
        self.assertEqual(week['picks'], 3)
        self.assertEqual(week['closeSources'], {'nflverse': 3})
        spread = next(row for row in card['lines'] if row['family'] == 'spreads')
        # nflverse spread_line is the home margin: +3.5 means the home team was favored.
        self.assertIn(':spreads:-3.5', spread['id'])
        self.assertEqual(spread['closeSource'], 'nflverse')
        self.assertEqual(spread['result'], 1)
        self.assertAlmostEqual(spread['book'], 0.5)
        h2h = next(row for row in card['lines'] if row['family'] == 'h2h')
        self.assertAlmostEqual(h2h['book'], 0.642857, places=5)
        self.assertIn('closeSourceNote', card)

    def test_a_missing_nflverse_price_is_unavailable_not_made_up(self):
        card = build(official=official(homeSpreadOdds=None, homeMoneyline=None))
        self.assertEqual({row['family'] for row in card['lines']}, {'totals'})

    def test_a_game_nflverse_has_no_score_for_is_not_graded(self):
        card = build(
            schedule=[game(None, None)],
            official=official(homeScore=None, awayScore=None),
        )
        self.assertEqual(card['lines'], [])

    def test_a_fresh_saved_snapshot_is_the_labeled_fallback(self):
        card = build(closes=saved_spread())
        spread = next(row for row in card['lines'] if row['family'] == 'spreads')
        self.assertEqual(spread['closeSource'], 'saved-pre-kickoff-snapshot')
        self.assertEqual(spread['closeBook'], 'books')
        self.assertEqual(spread['closeMinutesBeforeKickoff'], 30.0)

    def test_nflverse_beats_a_saved_snapshot(self):
        card = build(closes=saved_spread(), official=official())
        spread = next(row for row in card['lines'] if row['family'] == 'spreads')
        self.assertEqual(spread['closeSource'], 'nflverse')

    def test_an_old_saved_snapshot_is_not_a_close(self):
        card = build(closes=saved_spread(at='2026-11-12T18:00:00Z'))
        self.assertEqual(card['lines'], [])
        week = next(row for row in card['weeks'] if row['week'] == 10)
        self.assertEqual(week['status'], 'unavailable')

    def test_saved_prices_without_a_week_label_are_placed_by_team_and_date(self):
        # 01:15 UTC on Nov 16 is still Sunday night, Nov 15, in the Eastern time zone.
        scheduled = game(24, 17)
        card = build(
            closes=saved_spread(at='2026-11-16T01:00:00Z', kickoff='2026-11-16T01:15:00Z'),
            schedule=[scheduled],
        )
        self.assertEqual([row['week'] for row in card['lines']], [10])

    def test_a_price_for_another_week_is_not_placed(self):
        card = build(closes=saved_spread(kickoff='2026-12-06T18:00:00Z', at='2026-12-06T17:30:00Z'))
        self.assertEqual(card['lines'], [])

    def test_old_game_rows_without_a_source_are_graded_again(self):
        first = build(official=official())
        stored = json.loads(json.dumps(first))
        for row in stored['lines']:
            row.pop('closeSource')
            row['book'] = 0.9
        second = build(official=official(), previous=stored)
        self.assertTrue(all(row['closeSource'] == 'nflverse' for row in second['lines']))
        self.assertTrue(all(row['book'] < 0.9 for row in second['lines']))

    def test_fallback_closes_list_only_what_nflverse_lacks(self):
        closes = saved_spread() + [
            unlabeled('totals', 'Over', 1.91, 44.5),
            unlabeled('totals', 'Under', 1.91, 44.5),
        ]
        rows = fallback_closes(
            closes, [game(24, 17)], 2026,
            official=official(totalLine=None), now=NOW,
        )
        self.assertEqual(sorted(row['market'] for row in rows), ['totals'])
        self.assertEqual(rows[0]['closeSource'], 'saved-pre-kickoff-snapshot')
        self.assertEqual(rows[0]['minutesBeforeKickoff'], 30.0)
        # nflverse has the spread, so the saved spread is not repeated.

    def test_stored_fallback_rows_grade_a_game(self):
        rows = [{
            'season': 2026, 'week': 10, 'away': 'BUF', 'home': 'KC', 'market': 'h2h',
            'line': None, 'chance': 0.6, 'closeSource': 'saved-pre-kickoff-snapshot',
            'closeBook': 'pinnacle', 'minutesBeforeKickoff': 9.0,
        }]
        card = build(official={'games': [], 'fallbackCloses': rows})
        self.assertEqual(len(card['lines']), 1)
        self.assertEqual(card['lines'][0]['closeSource'], 'saved-pre-kickoff-snapshot')
        self.assertEqual(card['lines'][0]['closeBook'], 'pinnacle')

    def test_schedule_csv_keeps_the_eastern_kickoff_time(self):
        games = schedule_from_csv(
            'game_type,season,week,gameday,gametime,away_team,home_team,away_score,home_score\n'
            'REG,2026,13,2026-12-03,20:15,KC,LA,17,10\n'
        )
        self.assertEqual(games[0]['home'], 'LAR')
        self.assertEqual(games[0]['kickoff'].isoformat(), '2026-12-04T01:15:00+00:00')


def week10_closes():
    return [
        close('spreads', 'Kansas City Chiefs', 1.91, -3.5),
        close('spreads', 'Buffalo Bills', 1.91, 3.5),
        close('totals', 'Over', 1.91, 44.5),
        close('totals', 'Under', 1.91, 44.5),
    ]


def model_with(folds):
    built = model()
    built['v2']['walkForward'] = {'folds': folds}
    return built


class TravelExperimentTests(unittest.TestCase):
    schedule = """game_id,season,week,gameday,away_team,home_team,stadium,location,game_type,home_score,away_score,home_qb_id
road,2026,3,2026-09-27,JAX,DEN,Empower Field at Mile High,Home,REG,24,17,den
buf,2025,18,2026-01-04,NE,BUF,Highmark Stadium,Home,REG,21,14,buf
sea,2025,18,2026-01-04,JAX,SEA,Lumen Field,Home,REG,17,20,sea
playoff,2025,19,2026-01-11,SEA,JAX,EverBank Stadium,Home,WC,24,17,old
london,2026,1,2026-09-13,BUF,JAX,Wembley Stadium,Neutral,REG,24,17,new
postponed,2026,2,2026-09-20,MIA,JAX,Lumen Field,Home,REG,,,
future,2026,4,2026-10-04,MIA,JAX,EverBank Stadium,Home,REG,14,21,new
"""

    def setUp(self):
        frame = pd.read_csv(io.StringIO(self.schedule))
        frame['played_on'] = pd.to_datetime(frame.gameday).dt.date
        frame['home_spread_odds'] = frame['away_spread_odds'] = -110
        frame['home_moneyline'], frame['away_moneyline'] = -200, 170
        self.extra = _lookup(frame)
        games = [
            ScheduleGame(r.season, r.week, r.played_on, r.game_id, r.home_team, r.away_team,
                         None if pd.isna(r.home_score) else r.home_score,
                         None if pd.isna(r.away_score) else r.away_score,
                         -3.5, 44.5, 7, 7, r.game_type == 'REG', 0, 0)
            for r in frame.itertuples()
        ]
        self.contexts = contexts_for(games, self.extra, {})

    def replay(self):
        return _travel_rows(self.contexts, self.extra, [], [], [], Path('.'))

    def test_both_paths_use_completed_playoffs_but_ignore_postponed_games(self):
        main, travel = self.replay()
        contexts = attach_longitudes(self.contexts, self.extra, Path('.'), venue_travel=True)
        trained, _ = assemble_v2(contexts, [], [], [])
        for row in trained:
            self.assertEqual(travel[row.game_id], row.travel_margin if row.travel_available else None)
        self.assertEqual(travel['london'], 1)
        expected = travel_margin_points(STADIUMS['EverBank Stadium'][1],
                                        STADIUMS['Empower Field at Mile High'][1])
        self.assertEqual(travel['road'], expected)
        self.assertNotEqual(expected, -1)
        # Main still treats Wembley as Jacksonville's most recent home.
        self.assertEqual(next(r.travel_margin for r in main if r.game_id == 'road'), -1)

    def test_future_venue_cannot_change_either_arm_or_market(self):
        def earlier():
            rows, travel = self.replay()
            return [pair for pair in _paired_chances(rows, travel, self.extra, min_train=3)
                    if pair.game_id == 'road']

        before = earlier()
        self.assertEqual({pair.market for pair in before}, {'spreads', 'h2h'})
        self.assertTrue(all(pair.main != pair.candidate for pair in before))
        self.extra['future']['stadium'] = 'Lumen Field'
        # Neither arm reads the published model, including its final team longitudes.
        with patch('accuracy_scorecard.load_json', side_effect=AssertionError):
            self.assertEqual(earlier(), before)

    def test_full_weekly_fit_preserves_qb_and_injury_in_both_markets(self):
        from nfl_model_v2 import (
            MARGIN_SIGMA, OutAppearance, QbAppearance, SnapAppearance, _fit_scales,
            project_margin, walk_forward_v2,
        )

        # Jacksonville changes quarterbacks twice and has a starting tackle out.
        contexts = [replace(c, away_qb_id='old') if c.game_id == 'road' else c for c in self.contexts]
        quarterbacks = [QbAppearance(2025, 19, 'JAX', 'old', 'Old Arm', 41, 8)]
        snaps = [SnapAppearance(2025, 19, 'JAX', 'Big Tackle', 'LT', .75)]
        outs = [OutAppearance(2026, week, 'JAX', 'Big Tackle', 'LT') for week in (1, 3)]
        rows, travel = _travel_rows(contexts, self.extra, quarterbacks, snaps, outs, Path('.'))
        # The candidate differs from the incumbent only in its travel column.
        candidate = [replace(r, travel_margin=travel[r.game_id] or 0.0,
                             travel_available=travel[r.game_id] is not None) for r in rows]
        road = next(r for r in rows if r.game_id == 'road')
        self.assertNotEqual(road.qb_margin, 0)
        self.assertNotEqual(road.injury_margin, 0)
        pred = next(p for p in walk_forward_v2(rows, min_train=3).predictions if p.game_id == 'road')
        pairs = {p.market: (p.main, p.candidate) for p in
                 _paired_chances(rows, travel, self.extra, min_train=3) if p.game_id == 'road'}
        self.assertEqual(pairs['spreads'][0], pred.probability)
        for i, arm in enumerate([rows, candidate]):
            # Each arm refits on its own earlier weeks, at full precision.
            fit = _fit_scales([r for r in arm if (r.season, r.week) < (2026, 3) and r.margin is not None])
            self.assertNotEqual(fit.qb, round(fit.qb, 6))
            self.assertNotEqual(fit.injury, 0)
            game_row = next(r for r in arm if r.game_id == 'road')
            self.assertEqual((game_row.qb_margin, game_row.injury_margin, game_row.rest_margin),
                             (road.qb_margin, road.injury_margin, road.rest_margin))
            delta = project_margin(game_row, fit) - road.market_margin
            self.assertAlmostEqual(pairs['h2h'][i], shifted_probability(no_vig(1.5, 2.7), delta, MARGIN_SIGMA), 14)
            self.assertAlmostEqual(pairs['spreads'][i], apply_platt(shifted_probability(.5, delta, MARGIN_SIGMA), 0, 1), 14)

    def test_candidate_matching_the_incumbent_travel_scores_identically(self):
        rows, _ = self.replay()
        same = {r.game_id: r.travel_margin for r in rows}
        pairs = list(_paired_chances(rows, same, self.extra, min_train=3))
        self.assertTrue(pairs)
        self.assertTrue(all(p.main == p.candidate for p in pairs))

    def test_excludes_unresolved_venues_and_pushes_from_both_arms(self):
        self.contexts = [replace(c, market_margin=c.margin) if c.game_id == 'london' else c
                         for c in self.contexts]
        for game_id in ('2025_04_MIN_PIT', '2025_10_ATL_IND'):
            self.extra[game_id] = dict(self.extra['road'], location='Neutral')
            self.contexts.append(replace(self.contexts[0], game_id=game_id))
        rows, travel = self.replay()
        report = travel_experiment(rows, travel, self.extra, min_train=3)
        for game_id in ('2025_04_MIN_PIT', '2025_10_ATL_IND'):
            self.assertIn(game_id, report['travelUnavailable'])
            self.assertIsNone(travel[game_id])
        for arm in ('main', 'candidate'):
            self.assertEqual(report['spreads'][arm][2026]['n'], 1)
            self.assertEqual(report['h2h'][arm][2026]['n'], 2)
        self.assertFalse(report['h2h']['passed'])

    def test_missing_training_history_cannot_fall_back_to_snapshots_or_downloads(self):
        import accuracy_scorecard

        output = io.StringIO()
        with TemporaryDirectory() as cache, patch('sys.stdout', output), patch(
            'sys.argv', ['scorecard', '--travel-experiment', '--travel-cache', cache]
        ), patch('urllib.request.urlopen', side_effect=AssertionError), patch(
            'accuracy_scorecard.load_json', side_effect=AssertionError
        ):
            accuracy_scorecard.main()
        report = json.loads(output.getvalue().split('\n', 1)[1])
        self.assertEqual(report['status'], 'unavailable')
        for market in ('spreads', 'h2h'):
            self.assertFalse(report[market]['passed'])
            for season in ('2025', '2026'):
                self.assertEqual(report[market]['main'][season]['status'], 'unavailable')
                self.assertEqual(report[market]['candidate'][season]['status'], 'unavailable')

    def test_melbourne_is_west_from_san_francisco_only_in_candidate(self):
        self.extra['playoff']['stadium'] = "Levi's Stadium"
        self.extra['road'].update(stadium='Melbourne Cricket Ground', location='Neutral')
        self.contexts = [replace(c, home='SF') if c.game_id == 'playoff' else
                         replace(c, away='SF') if c.game_id == 'road' else c for c in self.contexts]
        rows, travel = self.replay()
        self.assertEqual(next(r.travel_margin for r in rows if r.game_id == 'road'), 1)
        self.assertEqual(travel['road'], -1)


class OutOfSampleTests(unittest.TestCase):
    def card(self, folds, previous=None):
        return build_scorecard(
            closes=week10_closes(), schedule=[game(24, 17)], model=model_with(folds),
            props=[], chances=[], previous=previous, now=NOW, season=2026,
        )

    def test_a_game_line_records_the_fit_that_graded_it(self):
        card = self.card([fold((2026, 9))])
        spread = next(row for row in card['lines'] if row['family'] == 'spreads')
        self.assertTrue(spread['outOfSample'])
        self.assertEqual(spread['source'], 'walk-forward-v2')
        self.assertEqual(spread['trainedThrough'], [2026, 9])

    def test_a_fit_that_saw_the_week_never_grades_it(self):
        # Only fits trained through Week 10 or later: Week 10 stays ungraded.
        card = self.card([fold((2026, 10)), fold((2026, 11))])
        self.assertEqual(card['lines'], [])
        week = next(row for row in card['weeks'] if row['week'] == 10)
        self.assertEqual(week['status'], 'unavailable')
        self.assertEqual(week['reason'], 'no-fit')
        self.assertIn('no fit from earlier weeks', week['sentence'])
        self.assertIsNone(week['coachBrier'])

    def test_an_empty_walk_forward_block_grades_nothing(self):
        card = self.card([])
        self.assertEqual(card['lines'], [])
        self.assertEqual(card['seasonToDate']['reason'], 'no-fit')
        self.assertEqual(card['sampleStatus'], 'out-of-sample')

    def test_the_newest_fit_before_the_week_is_used(self):
        # Through Week 8 pulls the chance down; through Week 9 leaves it alone;
        # through Week 10 would lean hard and must not be used.
        folds = [fold((2026, 8), intercept=-1.0), fold((2026, 9)), fold((2026, 10), intercept=2.0)]
        spread = next(row for row in self.card(folds)['lines'] if row['family'] == 'spreads')
        self.assertAlmostEqual(spread['coach'], 0.5, places=4)
        self.assertEqual(spread['trainedThrough'], [2026, 9])

    def test_fits_are_ordered_by_week_not_by_file_order(self):
        folds = [fold((2026, 9)), fold((2025, 22), intercept=-1.0), fold((2026, 8), intercept=1.0)]
        spread = next(row for row in self.card(folds)['lines'] if row['family'] == 'spreads')
        self.assertEqual(spread['trainedThrough'], [2026, 9])

    def test_a_prior_season_fit_grades_week_one(self):
        schedule = [{**game(24, 17), 'week': 1}]
        closes = [{**row, 'week': 1, 'eventId': 'nflverse:2026_01_BUF_KC'} for row in week10_closes()]
        card = build_scorecard(
            closes=closes, schedule=schedule, model=model_with([fold((2025, 22)), fold((2026, 1))]),
            props=[], chances=[], previous=None, now=NOW, season=2026,
        )
        self.assertTrue(card['lines'])
        self.assertTrue(all(row['trainedThrough'] == [2025, 22] for row in card['lines']))

    def test_an_old_in_sample_row_is_graded_again(self):
        stored = self.card([fold((2026, 9))])
        stored = json.loads(json.dumps(stored))
        for row in stored['lines']:
            row['source'] = 'served-v2'
            row.pop('outOfSample', None)
            row['coach'] = 0.99
        fresh = self.card([fold((2026, 9))], previous=stored)
        self.assertTrue(all(row['coach'] != 0.99 for row in fresh['lines']))
        self.assertTrue(all(row['outOfSample'] for row in fresh['lines']))

    def test_an_old_in_sample_row_is_not_kept_when_no_fit_exists(self):
        stored = json.loads(json.dumps(self.card([fold((2026, 9))])))
        for row in stored['lines']:
            row['source'] = 'served-v2'
        fresh = self.card([fold((2026, 10))], previous=stored)
        self.assertEqual(fresh['lines'], [])

    def test_an_out_of_sample_row_stays_frozen(self):
        stored = json.loads(json.dumps(self.card([fold((2026, 9))])))
        stored['lines'][0]['coach'] = 0.42
        fresh = self.card([fold((2026, 9), intercept=1.0)], previous=stored)
        self.assertEqual(fresh['lines'][0]['coach'], 0.42)

    def test_a_malformed_or_non_finite_fit_is_skipped(self):
        bad_cut = fold((2026, 9))
        bad_cut['trainedThrough'] = '2026-9'
        nan = fold((2026, 9), intercept=float('nan'))
        card = self.card([bad_cut, nan])
        self.assertEqual(card['lines'], [])
        good = self.card([fold((2026, 8)), nan])
        self.assertTrue(all(row['trainedThrough'] == [2026, 8] for row in good['lines']))

    def test_a_newer_earlier_weeks_fit_regrades_a_stored_line(self):
        stored = json.loads(json.dumps(self.card([fold((2026, 8), intercept=-1.0)])))
        fresh = self.card([fold((2026, 8), intercept=-1.0), fold((2026, 9))], previous=stored)
        self.assertTrue(all(row['trainedThrough'] == [2026, 9] for row in fresh['lines']))
        spread = next(row for row in fresh['lines'] if row['family'] == 'spreads')
        self.assertAlmostEqual(spread['coach'], 0.5, places=4)

    def test_no_fit_needs_a_usable_close(self):
        # Only a stale saved snapshot (days before kickoff): that is not a close.
        stale = [{**row, 'at': '2026-11-12T16:00:00Z'} for row in week10_closes()]
        card = build_scorecard(
            closes=stale, schedule=[game(24, 17)], model=model_with([]),
            props=[], chances=[], previous=None, now=NOW, season=2026,
        )
        week = next(row for row in card['weeks'] if row['week'] == 10)
        self.assertNotEqual(week.get('reason'), 'no-fit')

    def test_a_mixed_week_says_why_game_markets_were_skipped(self):
        card = build_scorecard(
            closes=week10_closes(), schedule=[game(24, 17)], model=model_with([]),
            props=[{
                'season': 2026, 'week': 10, 'playerId': '00-1', 'metric': 'passing_yards',
                'line': 208.5, 'actual': 187, 'prior': 0.50,
            }],
            chances=[{
                'season': 2026, 'week': 10, 'playerId': '00-1', 'metric': 'passing_yards',
                'line': 208.5, 'coach': 0.60,
            }],
            previous=None, now=NOW, season=2026,
        )
        week = next(row for row in card['weeks'] if row['week'] == 10)
        self.assertEqual(week['status'], 'scored')
        self.assertEqual(week['families']['spreads'].get('reason'), 'no-fit')
        self.assertEqual(week['families']['totals'].get('reason'), 'no-fit')
        self.assertNotIn('reason', week['families']['props'])

    def test_a_non_finite_sigma_grades_nothing(self):
        bad = model_with([fold((2026, 9))])
        bad['v2']['sigma'] = float('nan')
        card = build_scorecard(
            closes=week10_closes(), schedule=[game(24, 17)], model=bad,
            props=[], chances=[], previous=None, now=NOW, season=2026,
        )
        self.assertEqual(card['lines'], [])

    def test_a_stored_close_without_a_line_is_not_a_close(self):
        document = {'fallbackCloses': [{
            'season': 2026, 'week': 10, 'away': 'BUF', 'home': 'KC', 'market': 'spreads',
            'line': None, 'chance': 0.5, 'home_score': 24, 'away_score': 17,
        }], 'games': []}
        for folds in ([fold((2026, 9))], []):
            with self.subTest(folds=len(folds)):
                card = build_scorecard(
                    closes=[], schedule=[game(24, 17)], model=model_with(folds),
                    props=[], chances=[], previous=None, now=NOW, season=2026, official=document,
                )
                self.assertEqual([row for row in card['lines'] if row['family'] == 'spreads'], [])
                week = next(row for row in card['weeks'] if row['week'] == 10)
                self.assertNotEqual(week.get('reason'), 'no-fit')

    def test_a_kept_legacy_line_is_labelled_in_sample(self):
        legacy = model()
        legacy['v2'].pop('walkForward')
        stored = json.loads(json.dumps(self.card([fold((2026, 9))])))
        for row in stored['lines']:
            row['source'] = 'served-v2'
            row.pop('outOfSample', None)
        card = build_scorecard(
            closes=week10_closes(), schedule=[game(24, 17)], model=legacy,
            props=[], chances=[], previous=stored, now=NOW, season=2026,
        )
        self.assertTrue(card['lines'])
        self.assertTrue(all(row['outOfSample'] is False for row in card['lines']))

    def test_a_mixed_week_sentence_names_the_ungraded_markets(self):
        card = build_scorecard(
            closes=week10_closes(), schedule=[game(24, 17)], model=model_with([]),
            props=[{
                'season': 2026, 'week': 10, 'playerId': '00-1', 'metric': 'passing_yards',
                'line': 208.5, 'actual': 187, 'prior': 0.50,
            }],
            chances=[{
                'season': 2026, 'week': 10, 'playerId': '00-1', 'metric': 'passing_yards',
                'line': 208.5, 'coach': 0.60,
            }],
            previous=None, now=NOW, season=2026,
        )
        week = next(row for row in card['weeks'] if row['week'] == 10)
        self.assertIn('Spreads and totals are not graded yet: no fit from earlier weeks', week['sentence'])

    def test_lean_record_counts_the_side_coach_leaned_to(self):
        # Home -3.5 wins by 7 and the total of 41 stays under 44.5.
        card = self.card([fold((2026, 9), intercept=0.4)])
        week = next(row for row in card['weeks'] if row['week'] == 10)
        spreads = week['families']['spreads']
        totals = week['families']['totals']
        self.assertEqual((spreads['leanHits'], spreads['leanMisses']), (1, 0))
        self.assertEqual((totals['leanHits'], totals['leanMisses']), (0, 1))
        self.assertAlmostEqual(spreads['leanHitRate'], 1.0)
        # Never blended across families, and never for moneylines or props.
        self.assertNotIn('leanHitRate', week)
        self.assertNotIn('leanHits', card['seasonToDate'])
        self.assertNotIn('leanHits', week['families']['h2h'])
        self.assertNotIn('leanHits', week['families']['props'])
        self.assertIn('not a betting record', card['leanNote'])

    def test_a_coin_flip_chance_has_no_lean(self):
        card = self.card([fold((2026, 9))])
        week = next(row for row in card['weeks'] if row['week'] == 10)
        spreads = week['families']['spreads']
        self.assertEqual(spreads['leanHits'] + spreads['leanMisses'], 0)
        self.assertIsNone(spreads['leanHitRate'])

    def test_a_thursday_refit_does_not_grade_the_rest_of_its_week(self):
        # Friday's refit: the newest fit saw Thursday of Week 10, and the Week 10
        # fold saw only Week 9. Sunday of Week 10 uses the Week 10 fold.
        folds = [fold((2026, 9), season=2026, week=10), fold((2026, 10), intercept=2.0)]
        card = self.card(folds)
        self.assertTrue(card['lines'])
        self.assertTrue(all(row['trainedThrough'] == [2026, 9] for row in card['lines']))

    def test_a_playoff_week_uses_its_own_unscored_fold(self):
        schedule = [{**game(24, 17), 'week': 19}]
        closes = [{**row, 'week': 19, 'eventId': 'nflverse:2026_19_BUF_KC'} for row in week10_closes()]
        folds = [fold((2026, 17)), fold((2026, 18)), fold((2026, 19), intercept=2.0)]
        card = build_scorecard(
            closes=closes, schedule=schedule, model=model_with(folds),
            props=[], chances=[], previous=None, now=NOW, season=2026,
        )
        self.assertTrue(card['lines'])
        self.assertTrue(all(row['trainedThrough'] == [2026, 18] for row in card['lines']))

    def test_an_older_model_file_keeps_in_sample_lines_labelled(self):
        legacy = model()
        legacy['v2'].pop('walkForward')
        stored = json.loads(json.dumps(self.card([fold((2026, 9))])))
        for row in stored['lines']:
            row['source'] = 'served-v2'
            row['outOfSample'] = False
            row['coach'] = 0.41
        card = build_scorecard(
            closes=week10_closes(), schedule=[game(24, 17)], model=legacy,
            props=[], chances=[], previous=stored, now=NOW, season=2026,
        )
        self.assertTrue(card['lines'])
        self.assertTrue(all(row['coach'] == 0.41 for row in card['lines']))
        self.assertEqual(card['sampleStatus'], 'in-sample-pending-refit')
        self.assertIn('in-sample', card['notice'])
        fresh = build_scorecard(
            closes=week10_closes(), schedule=[game(24, 17)], model=legacy,
            props=[], chances=[], previous=None, now=NOW, season=2026,
        )
        self.assertTrue(all(row['outOfSample'] is False for row in fresh['lines']))
        self.assertTrue(all(row['source'] == 'served-v2' for row in fresh['lines']))


if __name__ == '__main__':
    unittest.main()
