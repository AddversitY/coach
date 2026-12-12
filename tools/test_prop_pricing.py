"""Prop pricing: 2-book no-vig consensus one hour before kickoff, scored at the close."""

import gzip
import io
import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import accuracy_scorecard
import feature_gate
import line_shop
import prop_crossline
import prop_pricing

EVENT = 'nflverse:2026_13_SF_SEA'
KICK = datetime(2026, 12, 6, 18, 0, tzinfo=timezone.utc)


def iso(when):
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


def row(book, outcome, decimal, line=241.5, at=None, market='player_pass_yds', player='Brock Purdy', kickoff=KICK, **extra):
    return {
        'book': book, 'eventId': EVENT, 'market': market, 'outcome': outcome, 'player': player,
        'decimal': decimal, 'line': line, 'at': iso(at or KICK - timedelta(minutes=90)), 'kickoff': iso(kickoff),
        **extra,
    }


def pair(book, over, under, **kw):
    return [row(book, 'Over', over, **kw), row(book, 'Under', under, **kw)]


def two_books(at=None):
    # FanDuel is a 50/50 with vig. DraftKings pays +120 on the over.
    return pair('fanduel', 1.87, 1.87, at=at) + pair('draftkings', 2.2, 1.74, at=at, playerId='00-0033357')


class ConsensusTests(unittest.TestCase):
    def test_two_books_on_one_line_are_enough(self):
        rows = two_books()
        boards = prop_pricing.boards(rows, KICK - timedelta(minutes=60))
        self.assertEqual(len(boards), 1)
        key, board = next(iter(boards.items()))
        found, quoted = prop_pricing.comparisons(key, board)
        self.assertEqual(quoted, 2)
        self.assertEqual([(item['book'], item['side']) for item in found], [('draftkings', 'over')])
        item = found[0]
        fair = (line_shop.no_vig(1.87, 1.87) + line_shop.no_vig(2.2, 1.74)) / 2
        self.assertAlmostEqual(item['fairChance'], round(fair, 4))
        self.assertAlmostEqual(item['paysAboveFair'], round(fair * 2.2 - 1, 4))
        self.assertEqual(item['books'], 2)
        self.assertFalse(item['otherLine'])
        self.assertEqual(item['playerId'], '00-0033357')

    def test_one_book_is_unavailable_and_nothing_is_invented(self):
        self.assertEqual(prop_pricing.boards(pair('fanduel', 1.91, 1.91)), {})

    def test_one_sided_anytime_td_is_not_priced(self):
        rows = [row(book, 'Yes', 3.0, line=0.5, market='player_anytime_td') for book in ('fanduel', 'draftkings')]
        self.assertEqual(prop_pricing.boards(rows), {})

    def test_a_book_on_another_line_is_moved_with_the_cross_line_curve(self):
        lam = 4.3
        def priced(line, lean=0.0):
            over = prop_crossline.poisson_over(line, lam) + lean
            vig = 1.045
            return 1 / (over * vig), 1 / ((1 - over) * vig)
        rows = []
        for book, line, lean in (('fanduel', 4.5, 0.0), ('bovada', 3.5, 0.0), ('draftkings', 5.5, -0.12)):
            over, under = priced(line, lean)
            rows += pair(book, round(over, 3), round(under, 3), line=line, market='player_receptions', player='Puka Nacua')
        key, board = next(iter(prop_pricing.boards(rows, KICK - timedelta(minutes=60)).items()))
        found, quoted = prop_pricing.comparisons(key, board)
        self.assertEqual(quoted, 3)
        self.assertTrue(found)
        self.assertTrue(all(item['otherLine'] for item in found))
        self.assertIn(('draftkings', 'over'), {(item['book'], item['side']) for item in found})

    def test_a_book_far_behind_the_others_is_left_out(self):
        old = KICK - timedelta(hours=8)
        rows = pair('fanduel', 1.91, 1.91, at=KICK - timedelta(minutes=70)) + pair('draftkings', 2.2, 1.74, at=old)
        self.assertEqual(prop_pricing.boards(rows, KICK - timedelta(minutes=60)), {})

    def test_preview_counts_without_writing(self):
        rows = two_books()
        report = prop_pricing.preview(rows)
        self.assertEqual((report['props'], report['logged'], report['pricedLines']), (1, 1, 2))


class LogTests(unittest.TestCase):
    def test_snapshot_waits_for_the_cutoff_and_ignores_later_prices(self):
        log = {}
        early = two_books(at=KICK - timedelta(minutes=90))
        self.assertEqual(prop_pricing.update_log(log, early, now=KICK - timedelta(minutes=80)), 0)
        self.assertNotIn('snapshot', log['events'][EVENT])
        # A later, better price at T-30 is not part of the T-60 snapshot.
        later = pair('fanduel', 2.5, 1.55, at=KICK - timedelta(minutes=30))
        added = prop_pricing.update_log(log, early + later, now=KICK - timedelta(minutes=20))
        self.assertEqual(added, 1)
        self.assertEqual(log['alerts'][0]['book'], 'draftkings')
        self.assertEqual(log['alerts'][0]['priceAt'], iso(KICK - timedelta(minutes=90)))
        self.assertEqual(log['events'][EVENT]['snapshot']['cutoff'], iso(KICK - timedelta(minutes=60)))
        # The same snapshot is not logged twice.
        self.assertEqual(prop_pricing.update_log(log, early + later, now=KICK - timedelta(minutes=10)), 0)
        self.assertEqual(log['adopted'], False)
        self.assertIn('Not a pick', log['notice'])

    def test_comparisons_are_scored_against_the_closing_consensus(self):
        log = {}
        prop_pricing.update_log(log, two_books(), now=KICK - timedelta(minutes=55))
        close = pair('fanduel', 1.8, 2.02, at=KICK - timedelta(minutes=5)) + pair('draftkings', 1.83, 1.98, at=KICK - timedelta(minutes=5))
        prop_pricing.update_log(log, two_books() + close, now=KICK - timedelta(minutes=2))
        self.assertNotIn('clv', log['alerts'][0])
        prop_pricing.update_log(log, two_books() + close, now=KICK + timedelta(minutes=5))
        alert = log['alerts'][0]
        closing = (line_shop.no_vig(1.8, 2.02) + line_shop.no_vig(1.83, 1.98)) / 2
        self.assertEqual(alert['clvStatus'], 'scored')
        self.assertAlmostEqual(alert['clv'], round(closing * 2.2 - 1, 4))
        self.assertEqual(log['summary']['clv']['n'], 1)
        self.assertFalse(log['passes'])
        self.assertNotIn(EVENT, log['closes'])
        # Scored once. A second pass after kickoff does not change it.
        prop_pricing.update_log(log, [], now=KICK + timedelta(hours=3))
        self.assertAlmostEqual(log['alerts'][0]['clv'], round(closing * 2.2 - 1, 4))

    def test_a_stale_close_is_unavailable(self):
        log = {}
        prop_pricing.update_log(log, two_books(), now=KICK - timedelta(minutes=55))
        log['closes'][EVENT][next(iter(log['closes'][EVENT]))]['at'] = iso(KICK - timedelta(hours=5))
        prop_pricing.update_log(log, [], now=KICK + timedelta(minutes=5))
        self.assertEqual(log['alerts'][0]['clvStatus'], 'unavailable')
        self.assertNotIn('clv', log['alerts'][0])
        self.assertEqual(log['summary']['clv']['n'], 0)

    def test_no_fresh_prices_at_the_cutoff_leaves_the_game_unavailable(self):
        log = {}
        stale = two_books(at=KICK - timedelta(hours=9))
        prop_pricing.update_log(log, stale, now=KICK - timedelta(minutes=50))
        prop_pricing.update_log(log, stale, now=KICK + timedelta(minutes=5))
        self.assertEqual(log['events'][EVENT]['snapshot']['status'], 'unavailable')
        self.assertEqual(log['alerts'], [])

    def test_gate_needs_200_scored_with_the_low_end_above_zero(self):
        def alerts(n, value):
            return [{'clv': value + (i % 3) * 0.001, 'clvStatus': 'scored'} for i in range(n)]
        self.assertFalse(prop_pricing._summary(alerts(199, 0.02))['passes'])
        self.assertTrue(prop_pricing._summary(alerts(200, 0.02))['passes'])
        self.assertFalse(prop_pricing._summary(alerts(400, -0.01))['passes'])


class ScorecardTests(unittest.TestCase):
    def stats(self, yards):
        return {
            'statKeys': ['passing_yards', 'receptions'],
            'rows': [{'playerId': '00-0033357', 'name': 'Brock Purdy', 'team': 'SF', 'season': 2026, 'week': 13,
                      'seasonType': 'REG', 'stats': [yards, 0]}],
        }

    def logged(self):
        log = {}
        prop_pricing.update_log(log, two_books(), now=KICK - timedelta(minutes=55))
        close = pair('fanduel', 1.8, 2.02, at=KICK - timedelta(minutes=5)) + pair('draftkings', 1.83, 1.98, at=KICK - timedelta(minutes=5))
        prop_pricing.update_log(log, two_books() + close, now=KICK + timedelta(minutes=5), stats={'statKeys': [], 'rows': []})
        return log

    def test_a_priced_prop_waits_for_its_box_score_then_is_scored(self):
        log = self.logged()
        export = log['scorecard']
        self.assertEqual(len(export['closes']), 1)
        self.assertIsNone(export['closes'][0]['actual'])
        for field in ('prior', 'player', 'eventId'):
            self.assertEqual(export['chances'][0][field], export['closes'][0][field])
        props, chances = accuracy_scorecard.add_live_props([], [], log)
        card = accuracy_scorecard.build_scorecard(
            closes=[], schedule=[], model={}, props=props, chances=chances, previous=None,
            now=KICK + timedelta(hours=4), season=2026,
        )
        week = [w for w in card['weeks'] if w['week'] == 13][0]
        self.assertEqual(week['families']['props']['status'], 'pending')
        self.assertEqual(card['propScoresBySeason']['2026']['status'], 'unavailable')
        prop_pricing.update_log(log, [], now=KICK + timedelta(days=2), stats=self.stats(260))
        props, chances = accuracy_scorecard.add_live_props([], [], log)
        card = accuracy_scorecard.build_scorecard(
            closes=[], schedule=[], model={}, props=props, chances=chances, previous=card,
            now=KICK + timedelta(days=2), season=2026,
        )
        week = [w for w in card['weeks'] if w['week'] == 13][0]
        self.assertEqual(week['families']['props']['status'], 'unavailable')
        [line] = card['lines']
        self.assertEqual(line['source'], 'one-hour-consensus')
        self.assertEqual(line['closeSource'], 'prop-pricing')
        self.assertEqual(line['result'], 1)
        self.assertEqual(line['market'], 'passing_yards')
        self.assertEqual(card['propScoresBySeason']['2026']['sampleCount'], 1)

    def test_processing_the_same_settlement_twice_counts_it_once(self):
        log = self.logged()
        now = KICK + timedelta(days=2)
        previous = None
        for _ in range(2):
            prop_pricing.update_log(log, two_books(), now=now, stats=self.stats(260))
            self.assertEqual(len(log['scorecard']['closes']), 1)
            props, chances = accuracy_scorecard.add_live_props([], [], log)
            card = accuracy_scorecard.build_scorecard(
                closes=[], schedule=[], model={}, props=props, chances=chances,
                previous=previous, now=now, season=2026,
            )
            self.assertEqual(len(card['lines']), 1)
            self.assertEqual(card['propScoresBySeason']['2026']['sampleCount'], 1)
            if previous is not None:
                self.assertEqual(card, previous)
            previous = card

    def test_replayed_export_rows_score_once_on_a_fresh_build(self):
        log = self.logged()
        now = KICK + timedelta(days=2)
        prop_pricing.update_log(log, [], now=now, stats=self.stats(260))
        props, chances = accuracy_scorecard.add_live_props([], [], log)
        replayed_props, replayed_chances = accuracy_scorecard.add_live_props(props, chances, log)
        params = dict(closes=[], schedule=[], model={}, previous=None, now=now, season=2026)
        expected = accuracy_scorecard.build_scorecard(**params, props=props, chances=chances)
        self.assertEqual(expected['propScoresBySeason']['2026']['sampleCount'], 1)
        self.assertEqual(
            accuracy_scorecard.build_scorecard(**params, props=replayed_props, chances=replayed_chances),
            expected,
        )

    def test_dart_forecast_uses_the_only_close_when_only_prop_pricing_export_has_one(self):
        log = self.logged()
        now = KICK + timedelta(days=2)
        prop_pricing.update_log(log, [], now=now, stats=self.stats(260))
        [live_close] = log['scorecard']['closes']
        # Shape written by test/export_prop_chances_test.dart from PropLine.
        # Its prior describes the original PropLine close.
        saved = {
            'season': 2026, 'week': 13, 'playerId': '00-0033357',
            'metric': 'passing_yards', 'line': live_close['line'],
            'prior': 0.49, 'team': 'SF', 'opponent': 'SEA', 'coach': 0.57,
        }
        props, chances = accuracy_scorecard.add_live_props([], [saved], log)
        params = dict(closes=[], schedule=[], model={}, previous=None, now=now, season=2026)
        card = accuracy_scorecard.build_scorecard(**params, props=props, chances=chances)
        [row] = card['lines']
        self.assertEqual((row['source'], row['closeSource']), ('served-prop', 'prop-pricing'))
        self.assertEqual((row['coach'], row['book']), (saved['coach'], live_close['prior']))

        other_close = {**live_close, 'eventId': 'other-event'}
        ambiguous = accuracy_scorecard.build_scorecard(**params, props=[*props, other_close], chances=chances)
        [row] = ambiguous['lines']
        self.assertEqual(row['source'], 'one-hour-consensus')
        self.assertEqual(row['book'], live_close['prior'])

    def test_partial_week_stats_only_settle_games_with_box_scores(self):
        stats = self.stats(260)
        stats['rows'][0]['team'] = 'LAR'
        waiting = {'season': 2026, 'week': 13, 'away': 'SEA', 'home': 'SF',
                   'player': 'Missing Player', 'resultStatus': 'waiting'}
        rows = [waiting, {**waiting, 'away': 'LA', 'home': 'ARI'}, {**waiting, 'week': 12}]
        prop_pricing._fill_results({'scorecardRows': rows}, stats)
        self.assertEqual([row['resultStatus'] for row in rows],
                         ['waiting', 'unavailable', 'unavailable'])

    def test_a_row_dropped_by_the_old_rule_is_looked_at_again(self):
        stats = self.stats(260)
        dropped = {'season': 2026, 'week': 13, 'away': 'DAL', 'home': 'NYG', 'player': 'Later Player',
                   'market': 'player_pass_yds', 'prior': 0.5, 'actual': None, 'resultStatus': 'unavailable'}
        unpriced = {**dropped, 'prior': None}
        prop_pricing._fill_results({'scorecardRows': [dropped, unpriced]}, stats)
        self.assertEqual(dropped['resultStatus'], 'waiting')
        self.assertEqual(unpriced['resultStatus'], 'unavailable')

    def test_a_player_missing_from_loaded_box_scores_is_not_scored(self):
        log = self.logged()
        empty = {'statKeys': ['passing_yards'], 'rows': [
            {'playerId': 'x', 'name': 'Someone Else', 'team': 'SEA', 'season': 2026, 'week': 13, 'seasonType': 'REG', 'stats': [10]},
        ]}
        prop_pricing.update_log(log, [], now=KICK + timedelta(days=2), stats=empty)
        self.assertEqual(log['scorecard']['closes'], [])

    def test_the_file_reader_adds_live_props(self):
        log = self.logged()
        prop_pricing.update_log(log, [], now=KICK + timedelta(days=2), stats=self.stats(200))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'prop-pricing.json'
            path.write_text(json.dumps(log))
            empty = Path(folder) / 'empty.json'
            empty.write_text('{}')
            card = accuracy_scorecard.build_from_files(
                history_path=empty, results_path=empty, model_path=empty, props_path=empty,
                chances_path=empty, output_path=None, now=KICK + timedelta(days=2), schedule=[],
                fetch=False, live_props_path=path,
            )
        line = [l for l in card['lines'] if l['family'] == 'props'][0]
        self.assertEqual(line['result'], 0)


class SignalTests(unittest.TestCase):
    def test_registry_signal_stays_unpromoted_below_200(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / 'log.json'
            log.write_text(json.dumps({'summary': {'clv': {'n': 150, 'mean': 0.03, 'low': 0.01, 'high': 0.05}}}))
            signals = feature_gate.betting_signals({'prop-pricing': (log, None)})
            self.assertEqual(signals['prop-pricing']['status'], 'rejected')
            log.write_text(json.dumps({'summary': {'clv': {'n': 220, 'mean': 0.03, 'low': 0.01, 'high': 0.05}}}))
            self.assertEqual(feature_gate.betting_signals({'prop-pricing': (log, None)})['prop-pricing']['status'], 'promoted')
            log.write_text(json.dumps({'summary': {'clv': {'n': 220, 'mean': 0.01, 'low': -0.01, 'high': 0.03}}}))
            self.assertEqual(feature_gate.betting_signals({'prop-pricing': (log, None)})['prop-pricing']['status'], 'rejected')
            missing = feature_gate.betting_signals({'prop-pricing': (Path(folder) / 'none.json', None)})
            self.assertEqual(missing['prop-pricing']['status'], 'rejected')
            self.assertIsNone(missing['prop-pricing']['scoredBets'])


class BacktestTests(unittest.TestCase):
    def test_no_look_ahead_and_scored_at_the_close(self):
        fields = ['event_id', 'commence_time', 'market', 'bookmaker', 'player_name', 'outcome_name', 'actual_value',
                  'opening_point', 'opening_price', 'opening_at', 'closing_point', 'closing_price', 'closing_at']
        kick = '2026-09-20T17:00:00+00:00'
        def quote(book, side, open_price, close_price, opened):
            return {'event_id': '1', 'commence_time': kick, 'market': 'player_receptions', 'bookmaker': book,
                    'player_name': 'Puka Nacua', 'outcome_name': side, 'actual_value': '6',
                    'opening_point': '5.5', 'opening_price': open_price, 'opening_at': opened,
                    'closing_point': '5.5', 'closing_price': close_price, 'closing_at': '2026-09-20T16:55:00+00:00'}
        rows = [
            quote('fanduel', 'Over', '-110', '-125', '2026-09-18T10:00:00+00:00'),
            quote('fanduel', 'Under', '-110', '+105', '2026-09-18T10:00:00+00:00'),
            # DraftKings opens later at +120. FanDuel is already open, so it is compared.
            quote('draftkings', 'Over', '+120', '-120', '2026-09-18T12:00:00+00:00'),
            quote('draftkings', 'Under', '-145', '+100', '2026-09-18T12:00:00+00:00'),
        ]
        report = prop_pricing.backtest_propline(rows, books=('fanduel', 'draftkings'))
        # FanDuel opened first. It has only itself to compare with, so it is not logged.
        self.assertEqual(report['logged'], 1)
        # The close moved toward the over, so that opening price beat the close.
        closing = (line_shop.no_vig(1.8, 1 + 105 / 100) + line_shop.no_vig(1 + 100 / 120, 2.0)) / 2
        self.assertAlmostEqual(report['clv']['mean'], round(closing * 2.2 - 1, 4), places=3)
        self.assertFalse(report['passes'])
        self.assertEqual(report['framing'], 'A comparison, not a pick.')


if __name__ == '__main__':
    unittest.main()
