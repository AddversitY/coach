import json
import math
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import accuracy_scorecard
from accuracy_scorecard import (
    _margin_residual,
    _saved_agreed,
    apply_platt,
    build_from_files,
    build_scorecard,
    fallback_closes,
    game_lines,
    no_vig,
    schedule_from_csv,
    sentence,
    shifted_probability,
)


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
        self.assertEqual(card['gameSampleStatus'], 'in-sample-pending-refit')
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
        self.assertNotIn('sampleStatus', card)
        self.assertEqual(card['gameSampleStatus'], 'out-of-sample')
        self.assertEqual(card['sample']['spreads'], 'out-of-sample: weights fit only on earlier weeks')
        self.assertIn('retrospective, in-sample', card['sample']['props'])
        self.assertIn('blend weight fitted on the same sample', card['sample']['props'])
        self.assertIn('one hour before kickoff', card['sample']['one-hour-consensus'])
        self.assertIn('retrospective, in-sample', card['notice'])
        self.assertIn('one hour before kickoff', card['notice'])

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
        self.assertIn('prop scores are in-sample and use closing prices', week['sentence'])
        self.assertIn('prop scores are in-sample and use closing prices', card['seasonToDate']['sentence'])
        scores = card['propScoresBySeason']
        self.assertEqual(scores['2025'], {'status': 'unavailable', 'sampleCount': 0, 'markets': {}})
        self.assertEqual(scores['2026']['sampleCount'], 1)
        [served] = scores['2026']['markets']['passing_yards']
        self.assertEqual(served['source'], 'served-prop')
        self.assertEqual(served['closeSource'], 'propline')
        self.assertEqual(served['sample'], card['sample']['props'])
        self.assertEqual(served['sampleCount'], 1)
        self.assertAlmostEqual(served['brier'], 0.64)
        self.assertAlmostEqual(served['logLoss'], -math.log(0.20), places=6)
        self.assertAlmostEqual(served['closeBrier'], 0.25)
        self.assertAlmostEqual(served['closeLogLoss'], -math.log(0.50), places=6)

    def test_saved_forecast_takes_precedence_over_consensus_on_the_same_line(self):
        base = {'season': 2026, 'week': 14, 'playerId': '00-1', 'metric': 'passing_yards', 'line': 208.5}
        live_close = {**base, 'actual': 240, 'prior': 0.55, 'source': 'prop-pricing'}
        consensus = {**base, 'coach': 0.53, 'source': 'prop-pricing'}
        saved = {**base, 'coach': 0.62}
        params = dict(closes=[], schedule=[], model={}, props=[live_close], now=NOW, season=2026)
        first = build_scorecard(**params, chances=[consensus], previous=None)
        [line] = first['lines']
        self.assertEqual(line['source'], 'one-hour-consensus')
        self.assertEqual(line['probability'], 0.53)
        self.assertNotIn('coach', line)

        legacy = {**line, 'source': 'prop-pricing', 'coach': line['probability']}
        del legacy['closeSource'], legacy['probability']
        for previous in (None, first, {'lines': [legacy]}):
            with self.subTest(previous=previous):
                card = build_scorecard(**params, chances=[saved, consensus], previous=previous)
                [line] = card['lines']
                self.assertEqual(line['coach'], 0.62)
                self.assertEqual(line['source'], 'served-prop')
                self.assertEqual(line['closeSource'], 'prop-pricing')
                self.assertEqual(line['book'], 0.55)
                [served] = card['propScoresBySeason']['2026']['markets']['passing_yards']
                self.assertEqual(served['sampleCount'], 1)
                self.assertEqual(served['source'], 'served-prop')
        rebuilt = build_scorecard(**params, chances=[consensus], previous=card)
        self.assertEqual(rebuilt['lines'], card['lines'])

    def test_prop_scores_exclude_missing_results_and_pushes(self):
        base = {'season': 2026, 'week': 14, 'metric': 'receptions', 'line': 5, 'prior': 0.55}
        served = {**base, 'playerId': '00-1', 'actual': 7, 'coach': 0.60}
        live = [
            {**base, 'playerId': player, 'actual': actual, 'coach': 0.40, 'source': 'prop-pricing'}
            for player, actual in [('00-2', None), ('00-3', 5), ('00-4', 6)]
        ]
        rows = [served, *live]
        card = build_scorecard(
            closes=[], schedule=[], model={}, props=rows, chances=rows,
            previous=None, now=NOW, season=2026,
        )
        self.assertEqual(len(card['lines']), 3)
        self.assertEqual(card['seasonToDate']['picks'], 1)
        season = card['propScoresBySeason']['2026']
        self.assertEqual(season['sampleCount'], 2)
        scores = {group['source']: group for group in season['markets']['receptions']}
        self.assertEqual(scores['served-prop']['sampleCount'], 1)
        self.assertEqual(scores['one-hour-consensus']['sampleCount'], 1)
        self.assertEqual(scores['one-hour-consensus']['sample'], card['sample']['one-hour-consensus'])
        self.assertEqual(scores['one-hour-consensus']['pushes'], 1)
        self.assertEqual(scores['one-hour-consensus']['brier'], 0.36)
        self.assertAlmostEqual(scores['one-hour-consensus']['logLoss'], -math.log(0.40), places=6)

    def test_two_closes_for_one_prop_count_once(self):
        base = {
            'season': 2026, 'week': 2, 'playerId': '00-1', 'metric': 'passing_yards',
            'line': 208.5,
        }
        props = [
            {**base, 'actual': 187, 'prior': 0.50, 'pinnacle': 0.49, 'books': 2, 'stale': 0},
            {**base, 'actual': 187, 'prior': 0.70, 'pinnacle': None, 'books': 4, 'stale': 0},
        ]
        legacy = {
            'id': 'prop:2026:2:00-1:passing_yards:208.5', 'season': 2026, 'week': 2,
            'family': 'props', 'market': 'passing_yards', 'result': 0, 'frozen': True,
            'source': 'served-prop', 'closeSource': 'propline', 'coach': 0.80, 'book': 0.50,
        }
        params = dict(
            closes=[], schedule=[], model=model(), props=props, now=NOW, season=2026,
        )
        for chances in (
            [{**base, 'coach': 0.40}, {**base, 'coach': 0.80}],
            [{**base, 'coach': 0.80, 'prior': 0.70}, {**base, 'coach': 0.40, 'prior': 0.50}],
            [{**base, 'coach': 0.40, 'prior': 0.50}],
        ):
            with self.subTest(chances=chances):
                card = build_scorecard(**params, chances=chances, previous={'lines': [legacy]})
                [row] = card['lines']
                self.assertEqual(row['coach'], 0.40)
                self.assertEqual(row['book'], 0.50)
                self.assertEqual(card['seasonToDate']['picks'], 1)
                [score] = card['propScoresBySeason']['2026']['markets']['passing_yards']
                self.assertEqual(score['brier'], 0.16)
                self.assertAlmostEqual(score['logLoss'], -math.log(0.60), places=6)
                self.assertEqual(
                    build_scorecard(**params, chances=[], previous=card)['lines'], card['lines'],
                )
        unavailable = build_scorecard(
            **params, chances=[{**base, 'coach': 0.40}], previous={'lines': [legacy]},
        )
        self.assertEqual(unavailable['lines'], [])
        self.assertEqual(unavailable['propScoresBySeason']['2026']['status'], 'unavailable')

    def test_legacy_close_labels_rebuild_overlapping_forecast_provenance(self):
        base = {'season': 2026, 'week': 14, 'playerId': '00-1', 'metric': 'passing_yards', 'line': 208.5}
        propline = {**base, 'actual': 240, 'prior': 0.61, 'pinnacle': 0.60}
        live_close = {**base, 'actual': 240, 'prior': 0.55, 'source': 'prop-pricing'}
        consensus = {**base, 'coach': 0.53, 'source': 'prop-pricing'}
        saved = {**base, 'coach': 0.62, 'prior': 0.61}
        missing = {
            'id': 'prop:2026:14:00-2:passing_yards:208.5', 'season': 2026, 'week': 14,
            'family': 'props', 'market': 'passing_yards', 'result': 1, 'frozen': True,
            'coach': 0.58, 'book': 0.59,
        }
        params = dict(
            closes=[], schedule=[], model={}, props=[propline, live_close], now=NOW, season=2026,
        )
        for label, book in (('served-prop', 0.61), ('prop-pricing', 0.55)):
            with self.subTest(label=label):
                previous = {'lines': [
                    {**missing, 'id': 'prop:2026:14:00-1:passing_yards:208.5',
                     'source': label, 'book': book, 'coach': 0.53},
                    {**missing, 'source': label},
                ]}
                card = build_scorecard(**params, chances=[consensus], previous=previous)
                [row] = card['lines']
                self.assertEqual(row['source'], 'one-hour-consensus')
                self.assertEqual(row['closeSource'], 'prop-pricing')
                self.assertNotIn('coach', row)
                self.assertEqual((row['probability'], row['book']), (0.53, 0.55))
                self.assertEqual(card['seasonToDate']['status'], 'unavailable')
                self.assertEqual(card['propScoresBySeason']['2026']['sampleCount'], 1)

                card = build_scorecard(**params, chances=[consensus, saved], previous=previous)
                [row] = card['lines']
                self.assertEqual(row['source'], 'served-prop')
                self.assertEqual(row['closeSource'], 'propline')
                self.assertEqual((row['coach'], row['book']), (0.62, 0.61))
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
        self.assertEqual(card['gameSampleStatus'], 'out-of-sample')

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
        self.assertEqual(card['gameSampleStatus'], 'in-sample-pending-refit')
        self.assertIn('in-sample', card['notice'])
        fresh = build_scorecard(
            closes=week10_closes(), schedule=[game(24, 17)], model=legacy,
            props=[], chances=[], previous=None, now=NOW, season=2026,
        )
        self.assertTrue(all(row['outOfSample'] is False for row in fresh['lines']))
        self.assertTrue(all(row['source'] == 'served-v2' for row in fresh['lines']))



class TotalFallbackCandidateTests(unittest.TestCase):
    """IDEA 1 Variant A: research branch, off by default. Points never change."""

    def lines(self, **kwargs):
        built = model()
        built['v2']['walkForward'] = {'folds': [fold((2026, 9), intercept=0.3, slope=0.9)]}
        closes = [close('totals', 'Over', 1.80, 44.5), close('totals', 'Under', 2.05, 44.5)]
        rows, _ = game_lines(closes, [game(24, 17)], built, NOW, season=2026, **kwargs)
        return next(row for row in rows if row['family'] == 'totals')

    def test_the_branch_is_off_by_default(self):
        self.assertFalse(accuracy_scorecard.TOTAL_FALLBACK_CANDIDATE)
        row = self.lines()
        self.assertNotAlmostEqual(row['coach'], row['book'], places=4)
        self.assertNotIn('totalFallback', row)

    def test_on_it_grades_the_no_vig_total_and_names_the_missing_inputs(self):
        row = self.lines(total_fallback=True)
        self.assertEqual(row['coach'], row['book'])
        self.assertEqual(row['totalFallback'], 'zeroWithUnavailableInputs')

    def test_the_residual_reports_unsaved_total_inputs_as_unavailable(self):
        bits = accuracy_scorecard._model_bits(model())
        missing = []
        residual, total = _margin_residual(bits, [game(24, 17)], 'BUF', 'KC', None, unavailable=missing)
        self.assertEqual(total, 0.0)
        self.assertEqual(missing, ['weather', 'injury', 'qb'])
        self.assertEqual(_margin_residual(bits, [game(24, 17)], 'BUF', 'KC', None), (residual, total))


if __name__ == '__main__':
    unittest.main()
