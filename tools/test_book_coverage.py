"""Logged-out Pinnacle, soft-book game lines, and the line-shop and Kalshi logs that use them."""

import json
import unittest
from datetime import datetime, timezone

import book_props
import home_collector
import line_shop
import prediction_markets
from price_history import FetchResult

NOW = datetime(2026, 12, 5, 20, 0, tzinfo=timezone.utc)
KICK = '2026-12-06T18:00:00Z'

PIN_MATCHUPS = [
    {'id': 1, 'type': 'matchup', 'parentId': None, 'units': 'Regular', 'isLive': False, 'startTime': KICK,
     'participants': [{'alignment': 'home', 'name': 'Chicago Bears'}, {'alignment': 'away', 'name': 'Jacksonville Jaguars'}]},
    {'id': 2, 'type': 'special', 'parentId': 1, 'units': 'Receptions', 'isLive': False, 'startTime': KICK,
     'special': {'category': 'Player Props', 'description': 'Brian Thomas Total Receptions'},
     'participants': [{'id': 21, 'name': 'Over'}, {'id': 22, 'name': 'Under'}]},
    {'id': 3, 'type': 'special', 'parentId': 1, 'units': 'Interceptions', 'isLive': False, 'startTime': KICK,
     'special': {'category': 'Player Props', 'description': 'Caleb Williams Total Interceptions'},
     'participants': [{'id': 31, 'name': 'Over'}, {'id': 32, 'name': 'Under'}]},
]
PIN_MARKETS = [
    {'matchupId': 1, 'period': 0, 'type': 'moneyline', 'status': 'open',
     'prices': [{'designation': 'home', 'price': -167}, {'designation': 'away', 'price': 147}]},
    {'matchupId': 1, 'period': 0, 'type': 'spread', 'status': 'open',
     'prices': [{'designation': 'home', 'points': -3, 'price': -107}, {'designation': 'away', 'points': 3, 'price': -105}]},
    {'matchupId': 1, 'period': 1, 'type': 'total', 'status': 'open',
     'prices': [{'designation': 'over', 'points': 21.5, 'price': -110}, {'designation': 'under', 'points': 21.5, 'price': -110}]},
    {'matchupId': 1, 'period': 0, 'type': 'total', 'status': 'open',
     'prices': [{'designation': 'over', 'points': 44.5, 'price': -110}]},
    {'matchupId': 2, 'period': 0, 'type': 'total', 'status': 'open',
     'prices': [{'participantId': 21, 'points': 4.5, 'price': -131}, {'participantId': 22, 'points': 4.5, 'price': 101}]},
    {'matchupId': 3, 'period': 0, 'type': 'total', 'status': 'open',
     'prices': [{'participantId': 31, 'points': 0.5, 'price': -120}, {'participantId': 32, 'points': 0.5, 'price': 100}]},
]


class PinnacleTests(unittest.TestCase):
    def test_american_prices_full_game_lines_and_props(self):
        rows = book_props.parse_pinnacle(PIN_MATCHUPS, PIN_MARKETS, NOW)
        kinds = sorted((r['market'], r['outcome'], r['line']) for r in rows)
        self.assertIn(('h2h', 'Chicago Bears', None), kinds)
        self.assertIn(('spreads', 'Jacksonville Jaguars', 3.0), kinds)
        self.assertIn(('player_receptions', 'Over', 4.5), kinds)
        # First half, a one-sided total, and an unmapped prop are left out.
        self.assertFalse(any(r['market'] == 'totals' for r in rows))
        self.assertFalse(any('Williams' in r['player'] for r in rows))
        home = next(r for r in rows if r['market'] == 'h2h' and r['outcome'] == 'Chicago Bears')
        self.assertAlmostEqual(home['decimal'], 1 + 100 / 167, places=5)
        self.assertEqual((home['away'], home['home']), ('JAX', 'CHI'))
        over = next(r for r in rows if r['market'] == 'player_receptions' and r['outcome'] == 'Over')
        self.assertEqual(over['player'], 'Brian Thomas')

    def test_collector_skips_brand_id_and_never_keeps_the_key(self):
        secret = 'public-guest-key-value'
        urls = []

        def fetch(url, headers):
            urls.append(url)
            if url.endswith('app.json'):
                return FetchResult(200, json.dumps({'api': {'haywire': {'apiKey': secret, 'apiVersion': '0.1', 'routes': {
                    'nolicense': {'guestRoot': 'https://guest.api.arcadia.pinnacle.com'}}}}}))
            self.assertEqual(headers.get('X-API-Key'), secret)
            if url.endswith('/matchups'):
                return FetchResult(200, json.dumps(PIN_MATCHUPS))
            return FetchResult(200, json.dumps(PIN_MARKETS))

        status, rows, detail = book_props.collect_pinnacle(fetch, None, NOW, 26)
        self.assertEqual(status, 'ok')
        self.assertFalse(any('brandId' in url for url in urls))
        self.assertNotIn(secret, json.dumps({'rows': rows, 'detail': detail}))

    def test_home_collector_reads_pinnacle_props(self):
        rows = home_collector.parse_pinnacle(PIN_MATCHUPS, PIN_MARKETS, NOW)
        self.assertEqual({(r['market'], r['outcome']) for r in rows}, {('player_receptions', 'Over'), ('player_receptions', 'Under')})
        self.assertEqual({r['book'] for r in rows}, {'pinnacle'})
        self.assertEqual(rows[0]['away'], 'JAX')
        self.assertIsNone(home_collector.american_decimal(50))


class SoftGameLineTests(unittest.TestCase):
    def test_bovada_game_lines(self):
        payload = [{'events': [{'id': 'b1', 'type': 'GAMEEVENT', 'description': 'Jacksonville Jaguars @ Chicago Bears',
                                'startTime': 1765044000000, 'displayGroups': [{'description': 'Game Lines', 'markets': [
            {'description': 'Moneyline', 'period': {'description': 'Game'}, 'outcomes': [
                {'type': 'A', 'price': {'decimal': '2.5'}}, {'type': 'H', 'price': {'decimal': '1.55'}}]},
            {'description': 'Point Spread', 'period': {'description': 'Game'}, 'outcomes': [
                {'type': 'A', 'price': {'handicap': '3.0', 'decimal': '1.91'}}, {'type': 'H', 'price': {'handicap': '-3.0', 'decimal': '1.91'}}]},
            {'description': 'Total', 'period': {'description': 'First Half'}, 'outcomes': [
                {'type': 'O', 'price': {'handicap': '21.5', 'decimal': '1.91'}}, {'type': 'U', 'price': {'handicap': '21.5', 'decimal': '1.91'}}]},
        ]}]}]}]
        rows = book_props.parse_bovada_games(payload, NOW)
        self.assertEqual(sorted({r['market'] for r in rows}), ['h2h', 'spreads'])
        self.assertIn(('Chicago Bears', -3.0), {(r['outcome'], r['line']) for r in rows})

    def test_kambi_and_fanduel_game_lines(self):
        kambi = {'events': [{'id': 7, 'awayName': 'JAX Jaguars', 'homeName': 'CHI Bears', 'start': KICK, 'state': 'NOT_STARTED'}],
                 'betOffers': [
                     {'eventId': 7, 'criterion': {'englishLabel': 'Total Points - Including Overtime'}, 'outcomes': [
                         {'type': 'OT_OVER', 'line': 44500, 'odds': 1910}, {'type': 'OT_UNDER', 'line': 44500, 'odds': 1910}]},
                     {'eventId': 7, 'criterion': {'englishLabel': 'Moneyline - Including Overtime'}, 'outcomes': [
                         {'participant': 'CHI Bears', 'odds': 1600}, {'participant': 'JAX Jaguars', 'odds': 2450}]},
                 ]}
        rows = book_props.parse_kambi_games(kambi, NOW)
        self.assertIn(('totals', 'Over', 44.5), {(r['market'], r['outcome'], r['line']) for r in rows})
        self.assertIn(('h2h', 'Chicago Bears'), {(r['market'], r['outcome']) for r in rows})
        fanduel = {'attachments': {'events': {'5': {'eventId': 5, 'name': 'Jacksonville Jaguars @ Chicago Bears', 'openDate': KICK}},
                                   'markets': {'m': {'eventId': 5, 'marketType': 'MATCH_HANDICAP_(2-WAY)', 'marketStatus': 'OPEN', 'runners': [
                                       {'handicap': 3, 'result': {'type': 'AWAY'}, 'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 1.95}}}},
                                       {'handicap': -3, 'result': {'type': 'HOME'}, 'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 1.87}}}},
                                   ]}}}}
        rows = book_props.parse_fanduel_games(fanduel, NOW)
        self.assertEqual({(r['outcome'], r['line']) for r in rows}, {('Jacksonville Jaguars', 3.0), ('Chicago Bears', -3.0)})


def row(book, at, market, outcome, decimal, line=None, player='', kickoff=KICK, away='JAX', home='CHI', event=None):
    item = {'at': at, 'book': book, 'kickoff': kickoff, 'market': market, 'outcome': outcome,
            'decimal': decimal, 'line': line, 'player': player}
    if event:
        item['eventId'] = event
    else:
        item.update({'away': away, 'home': home})
    return item


class LoggedOutLineShopTests(unittest.TestCase):
    def store(self, soft_at, sharp_at, close_at=None):
        event = 'nflverse:2026_14_JAX_CHI'
        rows = [
            # Worker store rows carry only the schedule id; teams come from it.
            row('draftkings', soft_at, 'player_receptions', 'Over', 2.2, 4.5, 'Brian Thomas Jr.', event=event),
            row('draftkings', soft_at, 'player_receptions', 'Under', 1.65, 4.5, 'Brian Thomas Jr.', event=event),
            row('pinnacle', sharp_at, 'player_receptions', 'Over', 1.95, 4.5, 'Brian Thomas', event=event),
            row('pinnacle', sharp_at, 'player_receptions', 'Under', 1.95, 4.5, 'Brian Thomas', event=event),
        ]
        if close_at:
            rows += [
                row('pinnacle', close_at, 'player_receptions', 'Over', 1.80, 4.5, 'Brian Thomas', event=event),
                row('pinnacle', close_at, 'player_receptions', 'Under', 2.10, 4.5, 'Brian Thomas', event=event),
            ]
        return rows

    def test_soft_price_is_paired_with_a_close_pinnacle_snapshot(self):
        history = {'observations': []}
        flags = line_shop.logged_out_log([], history, self.store('2026-12-05T19:50:00Z', '2026-12-05T20:05:00Z'), now=NOW)
        self.assertEqual(len(flags), 1)
        self.assertEqual((flags[0]['book'], flags[0]['side'], flags[0]['line']), ('draftkings', 'over', 4.5))
        self.assertEqual((flags[0]['away'], flags[0]['home']), ('JAX', 'CHI'))
        far = line_shop.logged_out_log([], history, self.store('2026-12-05T19:00:00Z', '2026-12-05T20:05:00Z'), now=NOW)
        self.assertEqual(far, [])

    def test_flag_is_kept_and_scored_after_the_close(self):
        history = {'observations': []}
        first = line_shop.logged_out_log([], history, self.store('2026-12-05T19:50:00Z', '2026-12-05T20:05:00Z'), now=NOW)
        self.assertIsNone(first[0].get('clv'))
        after = datetime(2026, 12, 6, 19, 0, tzinfo=timezone.utc)
        # The soft snapshot has rolled out of the store; the close is there.
        later_rows = self.store('2026-12-05T19:50:00Z', '2026-12-05T20:05:00Z', close_at='2026-12-06T17:50:00Z')[2:]
        scored = line_shop.logged_out_log(first, history, later_rows, now=after)
        self.assertEqual(len(scored), 1)
        self.assertAlmostEqual(scored[0]['clv'], round(line_shop.no_vig(1.80, 2.10) * 2.2 - 1, 4), places=4)
        summary = line_shop.summarize_flags(scored)
        self.assertEqual(summary['clv']['n'], 1)
        self.assertIn('props', summary['byGroup'])

    def test_report_counts_logged_out_bets_in_the_gate(self):
        history = {'observations': []}
        report = line_shop.build_report(history, now=NOW, extra_rows=self.store('2026-12-05T19:50:00Z', '2026-12-05T20:05:00Z'))
        self.assertEqual(report['loggedOut']['logged'], 1)
        self.assertEqual(report['combined']['clv']['n'], 0)
        self.assertFalse(report['adopted'])

    def test_missing_extra_file_adds_nothing(self):
        self.assertEqual(line_shop.load_extra_rows(['/nonexistent/book-prices.json']), [])


class KalshiLineTests(unittest.TestCase):
    def test_spread_and_total_sides_map_to_kalshi_strikes(self):
        prices = {('spreads', 'CHI', 3.5): 0.40, ('totals', None, 44.5): 0.55}
        base = {'away': 'JAX', 'home': 'CHI'}
        self.assertAlmostEqual(prediction_markets._line_fair({**base, 'market': 'spreads', 'line': -3.5}, 'home', prices), 0.40)
        self.assertAlmostEqual(prediction_markets._line_fair({**base, 'market': 'spreads', 'line': 3.5}, 'away', prices), 0.60)
        self.assertAlmostEqual(prediction_markets._line_fair({**base, 'market': 'totals', 'line': 44.5}, 'under', prices), 0.45)
        self.assertIsNone(prediction_markets._line_fair({**base, 'market': 'totals', 'line': 45.5}, 'over', prices))

    def test_compare_uses_logged_out_rows_and_kalshi_lines(self):
        at = '2026-12-05T19:30:00Z'
        extra = [
            row('bovada', at, 'totals', 'Over', 2.0, 44.5, event='nflverse:2026_14_JAX_CHI'),
            row('bovada', at, 'totals', 'Under', 1.8, 44.5, event='nflverse:2026_14_JAX_CHI'),
            row('bovada', '2026-12-04T01:00:00Z', 'h2h', 'Chicago Bears', 3.0, event='nflverse:2026_14_JAX_CHI'),
        ]
        lines = {('JAX', 'CHI', '2026-12-06'): {('totals', None, 44.5): 0.52}}
        flags = prediction_markets.compare({}, {'observations': []}, NOW, lines=lines, extra_rows=extra)
        self.assertEqual([(f['market'], f['side'], f['book']) for f in flags], [('totals', 'over', 'bovada')])


class StoreTrimTests(unittest.TestCase):
    def test_trim_keeps_main_lines_before_alternates(self):
        cap = home_collector.STORE_CAP
        home_collector.STORE_CAP = 4
        try:
            base = {'book': 'pinnacle', 'eventId': 'e', 'market': 'player_pass_yds', 'player': 'p',
                    'at': '2026-12-05T20:00:00Z', 'kickoff': KICK}
            rows = [
                {**base, 'outcome': 'Over', 'line': 240.5, 'decimal': 1.91},
                {**base, 'outcome': 'Under', 'line': 240.5, 'decimal': 1.91},
                {**base, 'outcome': 'Over', 'line': 260.5, 'decimal': 2.6},
                {**base, 'outcome': 'Under', 'line': 260.5, 'decimal': 1.5},
            ]
            other = [{**base, 'book': 'bovada', 'outcome': o, 'line': 239.5, 'decimal': 1.9, 'at': '2026-12-05T19:00:00Z'}
                     for o in ('Over', 'Under')]
            merged = home_collector.merge_store({'observations': other}, rows, NOW)['observations']
            self.assertEqual(len(merged), 4)
            self.assertEqual(sorted((r['book'], r['line']) for r in merged),
                             [('bovada', 239.5), ('bovada', 239.5), ('pinnacle', 240.5), ('pinnacle', 240.5)])
        finally:
            home_collector.STORE_CAP = cap


if __name__ == '__main__':
    unittest.main()
