import json
import unittest

from price_history import (
    REAL_CLOSE_GATE,
    add_observations,
    build_grade,
    card_results,
    decimal_from_american,
    empty_history,
    ingest_cards,
    ingest_snapshot,
    median_or_close,
    parse_betmgm,
    parse_draftkings,
    parse_fanduel,
    parse_pinnacle,
    record_card,
    record_source,
    scrape_public_books,
)


class PriceHistoryTests(unittest.TestCase):
    def test_american_prices_convert_and_zero_is_rejected(self):
        self.assertEqual(decimal_from_american(-110), 1.909091)
        self.assertEqual(decimal_from_american(150), 2.5)
        self.assertIsNone(decimal_from_american(0))
        self.assertIsNone(decimal_from_american('nope'))

    def test_close_is_the_last_price_before_kickoff(self):
        history = empty_history()
        added = add_observations(history, [
            self.row('2026-11-22T12:00:00Z', 1.91, line=-3.5),
            self.row('2026-11-22T17:00:00Z', 1.87, line=-3.0),
            self.row('2026-11-22T18:30:00Z', 1.50, line=-1.0),
        ])
        self.assertEqual(added, 3)
        self.assertEqual(len(history['closes']), 1)
        self.assertEqual(history['closes'][0]['decimal'], 1.87)
        self.assertEqual(history['closes'][0]['line'], -3.0)
        self.assertEqual(add_observations(history, [self.row('2026-11-22T17:00:00Z', 1.87, line=-3.0)]), 0)

    def test_missing_kickoff_has_no_close(self):
        history = empty_history()
        add_observations(history, [self.row('2026-11-22T12:00:00Z', 1.91, kickoff=None)])
        self.assertEqual(history['closes'], [])

    def test_walk_forward_keeps_the_median_until_the_gate(self):
        self.assertEqual(median_or_close(64.5, 71.5, REAL_CLOSE_GATE - 1), 64.5)
        self.assertEqual(median_or_close(64.5, None, REAL_CLOSE_GATE), 64.5)
        self.assertEqual(median_or_close(64.5, 71.5, REAL_CLOSE_GATE), 71.5)

    def test_published_snapshot_is_stored_without_demo_rows(self):
        history = empty_history()
        added = ingest_snapshot(history, {
            'generatedAt': '2026-11-20T12:00:00Z',
            'board': {'events': [{
                'id': 'nflverse:2026_12_GB_LA',
                'away': 'Green Bay Packers',
                'home': 'Los Angeles Rams',
                'startsAt': '2026-11-23T01:20:00Z',
            }], 'quotes': []},
            'props': {'quotes': [
                {
                    'selection': {
                        'eventId': 'nflverse:2026_12_GB_LA',
                        'market': 'player_reception_yds',
                        'outcome': 'Over',
                        'participant': 'Puka Nacua',
                        'point': 76.5,
                    },
                    'bookId': 'draftkings',
                    'provider': 'the-odds-api',
                    'decimal': 1.87,
                    'collectedAt': '2026-11-20T12:00:00Z',
                    'status': 'open',
                    'demo': False,
                },
                {
                    'selection': {'eventId': 'nflverse:2026_12_GB_LA', 'market': 'h2h', 'outcome': 'Los Angeles Rams', 'point': None},
                    'bookId': 'sample', 'decimal': 1.5, 'collectedAt': '2026-11-20T12:00:00Z', 'demo': True,
                },
            ]},
        })
        self.assertEqual(added, 1)
        saved = history['observations'][0]
        self.assertEqual(saved['player'], 'Puka Nacua')
        self.assertEqual(saved['away'], 'GB')
        self.assertEqual(saved['home'], 'LAR')
        self.assertEqual(saved['line'], 76.5)
        self.assertEqual(history['closes'][0]['market'], 'player_reception_yds')

    def test_grade_needs_a_chance_and_a_later_close(self):
        history = empty_history()
        add_observations(history, [
            self.row('2026-11-22T12:00:00Z', 1.91, market='player_reception_yds', outcome='Over', player='Nico Collins', line=74.5),
            self.row('2026-11-22T17:00:00Z', 1.80, market='player_reception_yds', outcome='Over', player='Nico Collins', line=74.5),
        ])
        self.assertTrue(record_card(history, {
            'at': '2026-11-22T12:00:00Z',
            'eventId': 'nflverse:2026_11_IND_HOU',
            'market': 'player_reception_yds',
            'player': 'Nico Collins',
            'side': 'over',
            'outcome': 'Over',
            'line': 74.5,
            'decimal': 1.91,
            'book': 'draftkings',
            'chance': 0.54,
        }))
        self.assertFalse(record_card(history, {'at': '2026-11-22T12:00:00Z', 'chance': 2}))
        grade = build_grade(history, {('nflverse:2026_11_IND_HOU', 'player_reception_yds', 'Nico Collins', 'over'): 'hit'})
        market = grade['markets']['player_reception_yds']
        self.assertEqual(market['graded'], 1)
        self.assertEqual(market['hits'], 1)
        self.assertEqual(market['clvCount'], 1)
        self.assertAlmostEqual(market['clvSum'], (1 / 1.91) - (1 / 1.80), places=6)
        empty = build_grade(empty_history())
        self.assertEqual(empty['markets']['player_reception_yds']['graded'], 0)

    def log_row(self, **changes):
        row = {
            'at': '2026-11-22T12:00:00Z',
            'eventId': 'nflverse:2026_11_IND_HOU',
            'away': 'IND', 'home': 'HOU',
            'kickoff': '2026-11-22T18:00:00Z',
            'market': 'spreads', 'player': '', 'side': 'home',
            'outcome': 'Houston Texans', 'line': -3.5, 'book': 'draftkings',
            'decimal': 1.91, 'chance': 0.52,
        }
        row.update(changes)
        return row

    def test_suggestion_rows_become_cards_once(self):
        history = empty_history()
        rows = [self.log_row(), self.log_row(), self.log_row(chance=None), self.log_row(side='push')]
        self.assertEqual(ingest_cards(history, rows), 1)
        self.assertEqual(ingest_cards(history, rows), 0)
        card = history['cards'][0]
        self.assertEqual((card['away'], card['home']), ('IND', 'HOU'))
        self.assertEqual(card['kickoff'], '2026-11-22T18:00:00Z')

    def test_an_old_card_is_dropped_with_the_retention_window(self):
        history = empty_history()
        self.assertEqual(ingest_cards(history, [self.log_row(at='2026-01-02T12:00:00Z')]), 0)
        self.assertEqual(history['cards'], [])

    def test_card_finds_its_close_under_another_event_id(self):
        # The Odds API saves a hash id. The card carries the nflverse id.
        history = empty_history()
        later = self.row('2026-11-22T17:40:00Z', 1.80, line=-3.5)
        later.update({'eventId': 'f8a92363', 'away': 'IND', 'home': 'HOU'})
        add_observations(history, [later])
        ingest_cards(history, [self.log_row()])
        market = build_grade(history)['markets']['spreads']
        self.assertEqual(market['cards'], 1)
        self.assertEqual(market['laterCount'], 1)
        self.assertEqual(market['clvCount'], 1)
        self.assertAlmostEqual(market['clvSum'], 1 / 1.91 - 1 / 1.80, places=6)
        # No result was supplied, so nothing is graded. CLV does not wait for it.
        self.assertEqual(market['graded'], 0)

    def test_a_close_at_another_line_is_not_scored(self):
        history = empty_history()
        later = self.row('2026-11-22T17:40:00Z', 1.80, line=-4.5)
        later.update({'eventId': 'f8a92363', 'away': 'IND', 'home': 'HOU'})
        add_observations(history, [later])
        ingest_cards(history, [self.log_row()])
        market = build_grade(history)['markets']['spreads']
        self.assertEqual(market['clvCount'], 0)
        self.assertEqual(market['clvLineMoved'], 1)
        self.assertEqual(market['laterClvCount'], 0)

    def test_an_old_last_price_is_a_later_price_not_a_close(self):
        history = empty_history()
        later = self.row('2026-11-22T12:30:00Z', 1.80, line=-3.5)
        later.update({'eventId': 'f8a92363', 'away': 'IND', 'home': 'HOU'})
        add_observations(history, [later])
        ingest_cards(history, [self.log_row()])
        market = build_grade(history)['markets']['spreads']
        self.assertEqual(market['clvCount'], 0)
        self.assertEqual(market['staleClose'], 1)
        self.assertEqual(market['laterClvCount'], 1)
        self.assertAlmostEqual(market['laterClvSum'], 1 / 1.91 - 1 / 1.80, places=6)

    def test_a_card_with_no_later_price_is_not_its_own_close(self):
        history = empty_history()
        add_observations(history, [self.row('2026-11-22T12:00:00Z', 1.91, line=-3.5)])
        ingest_cards(history, [self.log_row()])
        market = build_grade(history)['markets']['spreads']
        self.assertEqual((market['laterCount'], market['clvCount'], market['staleClose']), (0, 0, 0))

    def test_game_cards_are_settled_from_the_final_score(self):
        history = empty_history()
        ingest_cards(history, [
            self.log_row(),                                                    # home -3.5, wins by 7
            self.log_row(line=-7.0, book='fanduel'),                           # exactly a push
            self.log_row(side='away', outcome='Indianapolis Colts', line=7.0, book='betmgm'),
            self.log_row(market='totals', side='over', outcome='Over', line=43.5, book='a'),
            self.log_row(market='totals', side='under', outcome='Under', line=44.0, book='b'),
            self.log_row(market='h2h', side='away', outcome='Indianapolis Colts', line=None, book='c'),
            self.log_row(eventId='nflverse:2026_11_AAA_BBB', away='AAA', home='BBB', book='d'),
        ])
        games = [[{'season': 2026, 'week': 11, 'away': 'IND', 'home': 'HOU', 'homeScore': 27, 'awayScore': 20}]]
        results = card_results(history, games)
        self.assertEqual(len(results), 6)
        spread = [value for (event, market, _p, side, line), value in results.items() if market == 'spreads']
        self.assertEqual(sorted(spread), ['hit', 'push', 'push'])  # the away +7 also pushes
        totals = {side: value for (_e, market, _p, side, _l), value in results.items() if market == 'totals'}
        self.assertEqual(totals, {'over': 'hit', 'under': 'miss'})
        h2h = [value for (_e, market, *_rest), value in results.items() if market == 'h2h']
        self.assertEqual(h2h, ['miss'])
        grade = build_grade(history, results)
        self.assertEqual(grade['markets']['spreads']['graded'], 3)
        self.assertEqual(grade['markets']['spreads']['hits'], 1)
        self.assertEqual(grade['markets']['spreads']['pushes'], 2)
        self.assertEqual(grade['markets']['totals']['graded'], 2)
        self.assertAlmostEqual(grade['markets']['totals']['chanceSum'], 1.04)

    def test_a_prop_card_is_settled_only_from_one_matching_box_score(self):
        history = empty_history()
        ingest_cards(history, [
            self.log_row(market='player_reception_yds', player='Nico Collins', side='over', outcome='Over', line=74.5),
            self.log_row(market='player_reception_yds', player='Nico Collins', side='under', outcome='Under', line=74.5, book='b'),
            self.log_row(market='player_receptions', player='Unknown Player', side='over', outcome='Over', line=4.5, book='c'),
        ])
        stats = {
            'statKeys': ['receptions', 'receiving_yards'],
            'rows': [
                {'name': 'Nico Collins', 'team': 'HOU', 'season': 2026, 'week': 11, 'seasonType': 'REG', 'stats': [6, 81]},
                {'name': 'Nico Collins', 'team': 'DEN', 'season': 2026, 'week': 11, 'seasonType': 'REG', 'stats': [1, 9]},
            ],
        }
        results = card_results(history, [], stats)
        self.assertEqual(sorted(results.values()), ['hit', 'miss'])
        self.assertEqual(card_results(history, [], None), {})

    def test_scraper_records_unavailable_and_drops_secrets(self):
        secret = 'super-secret-value'
        calls = []

        def fetch(url, headers):
            calls.append(url)
            body = json.dumps({'apiKey': secret, 'detail': 'blocked'})
            return type('R', (), {'status': 403, 'body': body})()

        history = empty_history()
        scrape_public_books(history, fetch=fetch, pause=lambda seconds: None)
        text = json.dumps(history)
        self.assertNotIn(secret, text)
        self.assertTrue(all(row['status'] == 'unavailable' for row in history['sources']))
        self.assertEqual(history['observations'], [])
        self.assertGreaterEqual(len(calls), 4)

    def test_source_status_is_not_rewritten_when_nothing_changed(self):
        history = empty_history()
        self.assertTrue(record_source(history, 'draftkings-public', 'unavailable', 'HTTP 403'))
        self.assertFalse(record_source(history, 'draftkings-public', 'unavailable', 'HTTP 403'))

    def test_public_payloads_parse_without_inventing_a_price(self):
        draftkings = parse_draftkings({
            'eventGroup': {
                'events': [{
                    'eventId': 10,
                    'teamName1': 'Indianapolis Colts',
                    'teamName2': 'Houston Texans',
                    'startDate': '2026-11-22T18:00:00Z',
                }],
                'offerCategories': [{
                    'name': 'Receiving Props',
                    'offerSubcategoryDescriptors': [{
                        'offerSubcategory': {
                            'offers': [[{
                                'eventId': 10,
                                'label': 'Nico Collins Receiving Yards',
                                'outcomes': [
                                    {'label': 'Over', 'oddsAmerican': '-115', 'line': 74.5},
                                    {'label': 'Under', 'oddsAmerican': '-105', 'line': 74.5},
                                    {'label': 'Over', 'oddsAmerican': 0, 'line': 80.5},
                                ],
                            }]],
                        },
                    }],
                }],
            },
        })
        self.assertEqual(len(draftkings), 2)
        self.assertEqual(draftkings[0]['market'], 'player_reception_yds')
        self.assertEqual(draftkings[0]['home'], 'HOU')
        self.assertEqual(draftkings[0]['player'], 'Nico Collins Receiving Yards')

        fanduel = parse_fanduel({
            'attachments': {
                'events': {'9': {'name': 'Indianapolis Colts @ Houston Texans', 'openDate': '2026-11-22T18:00:00Z'}},
                'markets': {'1': {
                    'eventId': '9',
                    'marketName': 'Total Points',
                    'runners': [{
                        'runnerName': 'Over',
                        'handicap': 44.5,
                        'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 1.91}}},
                    }],
                }},
            },
        })
        self.assertEqual(fanduel[0]['market'], 'totals')
        self.assertEqual(fanduel[0]['decimal'], 1.91)

        betmgm = parse_betmgm({'fixtures': [{
            'id': 'g',
            'startDate': '2026-11-22T18:00:00Z',
            'games': [{'name': 'Moneyline', 'results': [{'name': 'Houston Texans', 'americanOdds': -180}]}],
        }]})
        self.assertEqual(betmgm[0]['market'], 'h2h')
        self.assertGreater(betmgm[0]['decimal'], 1)

        pinnacle = parse_pinnacle(
            [{'id': 3, 'startTime': '2026-11-22T18:00:00Z'}],
            [{'matchupId': 3, 'type': 'spread', 'prices': [{'designation': 'home', 'price': 1.95, 'points': -3.5}, {'designation': 'away', 'price': 0}]}],
        )
        self.assertEqual(len(pinnacle), 1)
        self.assertEqual(pinnacle[0]['line'], -3.5)
        self.assertEqual(parse_draftkings({'nope': True}), [])

    def row(self, at, decimal, line=-3.5, kickoff='2026-11-22T18:00:00Z', market='spreads', outcome='Houston Texans', player=''):
        return {
            'at': at,
            'source': 'the-odds-api',
            'book': 'draftkings',
            'eventId': 'nflverse:2026_11_IND_HOU',
            'kickoff': kickoff,
            'market': market,
            'outcome': outcome,
            'player': player,
            'line': line,
            'decimal': decimal,
            'status': 'open',
        }


if __name__ == '__main__':
    unittest.main()
