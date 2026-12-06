import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from accuracy_scorecard import (
    _saved_agreed,
    apply_platt,
    build_from_files,
    build_scorecard,
    fallback_closes,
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
        }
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

    def test_close_disclosure_uses_the_model_as_of_date(self):
        for model_file, date in [({'asOf': '2026-12-03'}, '2026-12-03'), ({}, 'an unknown date')]:
            with self.subTest(date=date), patch('accuracy_scorecard.load_json', side_effect=lambda path: model_file if path == 'model' else {}):
                card = build_from_files(
                    history_path='history', results_path='results', model_path='model',
                    props_path='props', chances_path='chances', output_path=None,
                    now=NOW, schedule=[], fetch=False,
                )
                self.assertIn(
                    f'Game weeks played on or before {date} are in-sample for both the nudge weights and the calibration.',
                    card['closeSourceNote'],
                )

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


if __name__ == '__main__':
    unittest.main()
