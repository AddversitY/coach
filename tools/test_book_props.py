import json
import unittest
from datetime import datetime, timezone

from book_props import (
    attach_identity,
    build_roster,
    consensus_adoption,
    coverage_document,
    kicker_kind,
    match_player,
    parse_bovada,
    parse_fanduel_page,
    parse_kambi_event,
    prop_kind,
    select_main_lines,
    load_schedule_text,
)
from price_history import add_observations, empty_history, scrape_public_books


NOW = datetime(2026, 11, 21, 22, 0, tzinfo=timezone.utc)


class BookPropTests(unittest.TestCase):
    def test_kambi_keeps_every_two_sided_line_and_scales_milli_odds(self):
        rows = parse_kambi_event({
            'events': [{
                'id': 7,
                'start': '2026-11-22T18:00:00Z',
                'awayName': 'IND Colts',
                'homeName': 'HOU Texans',
            }],
            'betOffers': [{
                'eventId': 7,
                'criterion': {'englishLabel': 'Total Passing Yards by the Player - Including Overtime'},
                'outcomes': [
                    {'englishLabel': 'Over', 'participant': 'C. J. Stroud', 'odds': 1400, 'line': 199500, 'status': 'OPEN'},
                    {'englishLabel': 'Under', 'participant': 'C. J. Stroud', 'odds': 2700, 'line': 199500, 'status': 'OPEN'},
                    {'englishLabel': 'Over', 'participant': 'C. J. Stroud', 'odds': 1910, 'line': 242500, 'status': 'OPEN'},
                    {'englishLabel': 'Under', 'participant': 'C. J. Stroud', 'odds': 1910, 'line': 242500, 'status': 'OPEN'},
                    {'englishLabel': 'Over', 'participant': 'C. J. Stroud', 'odds': 0, 'line': 300500, 'status': 'OPEN'},
                ],
            }],
        }, NOW)
        self.assertEqual({row['line'] for row in rows}, {199.5, 242.5})
        main = next(row for row in rows if row['line'] == 242.5)
        self.assertEqual(main['decimal'], 1.91)
        self.assertEqual(main['market'], 'player_pass_yds')
        self.assertEqual({row['outcome'] for row in rows}, {'Over', 'Under'})
        self.assertEqual(len(rows), 4)

    def test_bovada_and_fanduel_keep_posted_props_only(self):
        bovada = parse_bovada([{
            'events': [{
                'id': '1',
                'type': 'GAMEEVENT',
                'description': 'Indianapolis Colts @ Houston Texans',
                'startTime': 1795370400000,
                'displayGroups': [{'markets': [{
                    'descriptionKey': 'Total Receptions O/U - Nico Collins',
                    'status': 'O',
                    'period': {'description': 'Game'},
                    'outcomes': [
                        {'description': 'Over', 'status': 'O', 'price': {'handicap': '5.5', 'decimal': '1.87'}},
                        {'description': 'Under', 'status': 'O', 'price': {'handicap': '5.5', 'decimal': '1.95'}},
                    ],
                }, {
                    'descriptionKey': 'Total Longest Reception O/U - Nico Collins',
                    'status': 'O',
                    'period': {'description': 'Game'},
                    'outcomes': [
                        {'description': 'Over', 'status': 'O', 'price': {'handicap': '22.5', 'decimal': '1.90'}},
                        {'description': 'Under', 'status': 'O', 'price': {'handicap': '22.5', 'decimal': '1.90'}},
                    ],
                }]}],
            }],
        }], NOW)
        self.assertEqual(len(bovada), 4)
        self.assertEqual({row['market'] for row in bovada}, {'player_receptions', 'player_longest_reception'})
        self.assertEqual(bovada[0]['player'], 'Nico Collins')

        fanduel = parse_fanduel_page({
            'attachments': {
                'events': {'9': {'name': 'Indianapolis Colts @ Houston Texans', 'openDate': '2026-11-22T18:00:00Z'}},
                'markets': {'1': {
                    'eventId': '9',
                    'marketName': 'Nico Collins - Alt Receiving Yds',
                    'runners': [{
                        'runnerName': 'Over',
                        'handicap': 80.5,
                        'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 2.4}}},
                    }],
                },                 '2': {
                    'eventId': '9',
                    'marketName': 'Nico Collins - Receiving Yds',
                    'runners': [
                        {'runnerName': 'Nico Collins Over', 'handicap': 74.5, 'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 1.87}}}},
                        {'runnerName': 'Nico Collins Under', 'handicap': 74.5, 'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 1.95}}}},
                    ],
                }},
            },
        }, NOW)
        self.assertEqual(len(fanduel), 2)
        self.assertEqual(fanduel[0]['line'], 74.5)
        self.assertEqual(fanduel[0]['player'], 'Nico Collins')
        combos = parse_fanduel_page({
            'attachments': {
                'events': {'9': {'name': 'Indianapolis Colts @ Houston Texans', 'openDate': '2026-11-22T18:00:00Z'}},
                'markets': {'3': {
                    'eventId': '9',
                    'marketName': 'Anytime Touchdown Scorer',
                    'runners': [
                        {'runnerName': 'Nico Collins', 'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 1.8}}}},
                        {'runnerName': 'Nico Collins or C.J. Stroud', 'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 1.4}}}},
                        {'runnerName': 'Houston Defense', 'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 3.2}}}},
                    ],
                }},
            },
        }, NOW)
        self.assertEqual([row['player'] for row in combos], ['Nico Collins'])
        self.assertEqual(parse_bovada({'events': []}, NOW), [])
        alternate = parse_bovada([{
            'events': [{
                'id': '1',
                'type': 'GAMEEVENT',
                'description': 'Indianapolis Colts @ Houston Texans',
                'startTime': 1795370400000,
                'displayGroups': [{'markets': [{
                    'descriptionKey': 'Alternate Total Receptions O/U - Nico Collins',
                    'status': 'O',
                    'period': {'description': 'Game'},
                    'outcomes': [
                        {'description': 'Over', 'status': 'O', 'price': {'handicap': '6.5', 'decimal': '2.10'}},
                        {'description': 'Under', 'status': 'O', 'price': {'handicap': '6.5', 'decimal': '1.74'}},
                    ],
                }]}],
            }],
        }], NOW)
        self.assertEqual(alternate[0]['market'], 'player_receptions')
        self.assertEqual(alternate[0]['line'], 6.5)
        alt_yards = parse_fanduel_page({
            'attachments': {
                'events': {'9': {'name': 'Indianapolis Colts @ Houston Texans', 'openDate': '2026-11-22T18:00:00Z'}},
                'markets': {'4': {
                    'eventId': '9',
                    'marketName': 'Nico Collins - Alt Receiving Yds',
                    'runners': [
                        {'runnerName': 'Over', 'handicap': 80.5, 'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 2.4}}}},
                        {'runnerName': 'Under', 'handicap': 80.5, 'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 1.57}}}},
                    ],
                }},
            },
        }, NOW)
        self.assertEqual({row['line'] for row in alt_yards}, {80.5})
        self.assertEqual(alt_yards[0]['market'], 'player_reception_yds')

    def test_player_id_uses_the_team_when_names_collide(self):
        roster = build_roster([
            {'playerId': '00-0034857', 'name': 'Josh Allen', 'team': 'BUF', 'season': 2026, 'week': 10},
            {'playerId': '00-0037001', 'name': 'Josh Allen', 'team': 'JAX', 'season': 2025, 'week': 1},
            {'playerId': '00-0039000', 'name': 'Josh Allen', 'team': 'JAX', 'season': 2026, 'week': 8},
        ])
        self.assertEqual(match_player('Josh Allen', ('BUF', 'HOU'), roster)['playerId'], '00-0034857')
        self.assertIsNone(match_player('Josh Allen', ('NYJ', 'NE'), roster))
        self.assertEqual(match_player('C.J. Stroud', ('HOU',), build_roster([
            {'playerId': '00-0039163', 'name': 'C.J. Stroud', 'team': 'HOU', 'season': 2026, 'week': 1},
        ]))['playerId'], '00-0039163')

    def test_schedule_match_and_private_store_keep_the_gsis_id(self):
        schedule = load_schedule_text(
            'game_id,season,game_type,week,gameday,gametime,away_team,home_team\n'
            '1,2026,REG,12,2026-11-22,13:00,IND,HOU\n'
        )
        roster = build_roster([
            {'playerId': '00-0039163', 'name': 'C.J. Stroud', 'team': 'HOU', 'season': 2026, 'week': 11},
        ])
        rows = attach_identity([{
            'book': 'bovada', 'source': 'bovada-public', 'eventId': 'book-1',
            'kickoff': '2026-11-22T18:00:00Z', 'away': 'Indianapolis Colts', 'home': 'Houston Texans',
            'at': '2026-11-21T22:00:00Z',
            'market': 'player_pass_yds', 'outcome': 'Over', 'player': 'C. J. Stroud',
            'line': 242.5, 'decimal': 1.91,
        }], roster, schedule)
        self.assertEqual(rows[0]['eventId'], 'nflverse:2026_12_IND_HOU')
        self.assertEqual(rows[0]['playerId'], '00-0039163')
        self.assertEqual(rows[0]['player'], 'C.J. Stroud')
        history = empty_history()
        private = empty_history()
        add_observations(private, rows)
        self.assertEqual(private['observations'][0]['playerId'], '00-0039163')
        self.assertEqual(private['closes'][0]['line'], 242.5)
        self.assertEqual(history['observations'], [])

    def test_consensus_stays_off_when_either_season_is_missing(self):
        missing = consensus_adoption({
            2025: None,
            2026: {'games': 10, 'modelBrier': 0.3, 'consensusBrier': 0.2, 'modelLogLoss': 0.8, 'consensusLogLoss': 0.6},
        })
        self.assertFalse(missing['adopted'])
        self.assertIn('2025', missing['detail'])
        self.assertEqual(consensus_adoption({2025: None, 2026: None})['reason'], 'unavailable')
        adopted = consensus_adoption({
            2025: {'games': 4, 'modelBrier': 0.3, 'consensusBrier': 0.2, 'modelLogLoss': 0.8, 'consensusLogLoss': 0.6},
            2026: {'games': 4, 'modelBrier': 0.3, 'consensusBrier': 0.2, 'modelLogLoss': 0.8, 'consensusLogLoss': 0.6},
        })
        self.assertTrue(adopted['adopted'])
        tied = consensus_adoption({
            2025: {'games': 4, 'modelBrier': 0.2, 'consensusBrier': 0.2, 'modelLogLoss': 0.6, 'consensusLogLoss': 0.6},
            2026: {'games': 4, 'modelBrier': 0.3, 'consensusBrier': 0.2, 'modelLogLoss': 0.8, 'consensusLogLoss': 0.6},
        })
        self.assertFalse(tied['adopted'])

    def test_public_history_does_not_keep_scraped_prices_or_secrets(self):
        secret = 'super-secret-value'

        def fetch(url, headers):
            return type('R', (), {'status': 403, 'body': json.dumps({'apiKey': secret})})()

        history = empty_history()
        private = empty_history()
        scrape_public_books(
            history, fetch=fetch, pause=lambda _seconds: None, private=private, now=NOW,
        )
        text = json.dumps({'public': history, 'private': private})
        self.assertNotIn(secret, text)
        self.assertEqual(history['observations'], [])
        self.assertEqual(private['observations'], [])
        self.assertTrue(any(row['source'] == 'bovada-public' for row in history['sources']))
        self.assertTrue(all(row['status'] == 'unavailable' for row in history['sources']))
        coverage = coverage_document(private)
        self.assertFalse(coverage['consensusAdopted'])
        self.assertNotIn(secret, json.dumps(coverage))

    def test_kicker_labels_are_kept_when_posted(self):
        self.assertEqual(kicker_kind('Kicking Points'), 'player_kicking_points')
        self.assertEqual(kicker_kind('Field Goals Made'), 'player_field_goals')
        self.assertEqual(kicker_kind('Field Goals'), 'player_field_goals')
        self.assertEqual(kicker_kind('Kicking'), 'player_kicking_points')
        self.assertEqual(kicker_kind('Total Successful Field Goals by the Player - Including Overtime'), 'player_field_goals')
        self.assertEqual(kicker_kind('Total Kicking points by the Player - Including Overtime'), 'player_kicking_points')
        self.assertIsNone(kicker_kind('Total Successful Field Goals - Including Overtime'))
        self.assertIsNone(kicker_kind('Longest Field Goal'))

    def test_betrivers_field_goal_game_totals_are_not_nameless_player_props(self):
        import book_props

        def side(label, odds, line, participant=None):
            row = {'englishLabel': label, 'odds': odds, 'line': line, 'status': 'OPEN'}
            if participant is not None:
                row['participant'] = participant
            return row

        def offer(label, outcomes):
            return {'eventId': 1028824942, 'criterion': {'englishLabel': label}, 'outcomes': outcomes}

        payload = {
            'events': [{
                'id': 1028824942,
                'start': '2026-12-06T18:00:00Z',
                'awayName': 'DET Lions',
                'homeName': 'ATL Falcons',
                'state': 'NOT_STARTED',
            }],
            'betOffers': [
                offer('Total Points - Including Overtime', [
                    {'type': 'OT_OVER', 'line': 44500, 'odds': 1910, 'status': 'OPEN'},
                    {'type': 'OT_UNDER', 'line': 44500, 'odds': 1910, 'status': 'OPEN'},
                ]),
                offer('Moneyline - Including Overtime', [
                    {'participant': 'ATL Falcons', 'odds': 1600, 'status': 'OPEN'},
                    {'participant': 'DET Lions', 'odds': 2450, 'status': 'OPEN'},
                ]),
                offer('Total Passing Yards by the Player - Including Overtime', [
                    side('Over', 1910, 242500, 'Jared Goff'),
                    side('Under', 1910, 242500, 'Jared Goff'),
                ]),
                offer('Total Successful Field Goals - Including Overtime', [
                    side('Over', 1500, 2500),
                    side('Under', 2350, 2500),
                ]),
                offer('Total Successful Field Goals by the Player - Including Overtime', [
                    side('Over', 1830, 1500, 'Jake Bates'),
                    side('Under', 1910, 1500, 'Jake Bates'),
                ]),
                offer('Total Successful Field Goals by the Player - Including Overtime', [
                    side('Over', 2070, 1500, 'Jake Moody'),
                ]),
                offer('Total Successful Field Goals by the Player - Including Overtime', [
                    side('Over', 1830, 1500, ''),
                    side('Under', 1910, 1500, ''),
                ]),
                offer('Total Kicking points by the Player - Including Overtime', [
                    side('Over', 2050, 8500, 'Jake Bates'),
                    side('Under', 1760, 8500, 'Jake Bates'),
                ]),
                offer('Total Kicking points by the Player - Including Overtime', [
                    side('Over', 1930, 6500),
                    side('Under', 1870, 6500),
                ]),
                offer('Total Successful Field Goals by the Player - First Half', [
                    side('Over', 1450, 500, 'Jake Moody'),
                    side('Under', 2500, 500, 'Jake Moody'),
                ]),
            ],
        }
        rows = parse_kambi_event(payload, NOW)
        kickers = [row for row in rows if row['market'] in ('player_field_goals', 'player_kicking_points')]
        self.assertEqual(len(kickers), 4)
        self.assertEqual(sorted(f"{row['market']}:{row['player']}:{row['outcome']}:{row['line']}" for row in kickers), [
            'player_field_goals:Jake Bates:Over:1.5',
            'player_field_goals:Jake Bates:Under:1.5',
            'player_kicking_points:Jake Bates:Over:8.5',
            'player_kicking_points:Jake Bates:Under:8.5',
        ])
        self.assertTrue(all(row['player'].strip() for row in kickers))
        self.assertFalse(any(row['market'] == 'player_field_goals' and row['line'] == 2.5 for row in rows))
        self.assertFalse(any(row['player'] == '' for row in rows))
        self.assertEqual(sum(row['market'] == 'player_pass_yds' for row in rows), 2)
        games = book_props.parse_kambi_games(payload, NOW)
        self.assertIn(('totals', 'Over', 44.5), {(row['market'], row['outcome'], row['line']) for row in games})
        self.assertIn(('h2h', 'Atlanta Falcons'), {(row['market'], row['outcome']) for row in games})
        self.assertFalse(any(row['market'] in ('player_field_goals', 'player_kicking_points') for row in games))

    def test_fanduel_requests_the_kicking_tab(self):
        import book_props
        urls = []
        now = datetime(2026, 11, 22, 12, tzinfo=timezone.utc)

        def fetch(url, headers):
            urls.append(url)
            if 'navigation/nfl' in url:
                return type('R', (), {'status': 200, 'body': ''})()
            if 'content-managed-page' in url:
                body = json.dumps({'attachments': {'events': {'1': {
                    'eventId': 9, 'name': 'Tennessee Titans @ Jacksonville Jaguars',
                    'openDate': '2026-11-22T18:00:00Z',
                }}}})
                return type('R', (), {'status': 200, 'body': body})()
            return type('R', (), {'status': 200, 'body': '{"attachments":{"events":{},"markets":{}}}'})()

        book_props.collect_fanduel(fetch, lambda _seconds: None, None, now, 26)
        self.assertTrue(any('tab=kicking-props' in url for url in urls))
        self.assertTrue(any('tab=passing-props' in url for url in urls))

    def test_a_one_sided_price_is_not_turned_into_a_pair(self):
        self.assertEqual(select_main_lines([{
            'book': 'bovada', 'eventId': 'e', 'market': 'player_rush_yds', 'player': 'A',
            'outcome': 'Over', 'line': 40.5, 'decimal': 1.91,
        }]), [])


if __name__ == '__main__':
    unittest.main()


class UnmappedLabelTests(unittest.TestCase):
    def test_unparsed_markets_are_counted_without_player_names(self):
        import book_props
        book_props.UNMAPPED_LABELS.clear()
        book_props.parse_fanduel_page({'attachments': {
            'events': {'1': {'name': 'A @ B'}},
            'markets': {'m': {'eventId': '1', 'marketName': 'Joe Smith - First Touchdown Scorer', 'runners': []}},
        }})
        self.assertEqual(book_props.UNMAPPED_LABELS, {'fanduel: First Touchdown Scorer': 1})
        document = book_props.coverage_document({'observations': [], 'sources': []})
        self.assertEqual(document['unmappedMarketLabels'][0]['count'], 1)
        book_props.UNMAPPED_LABELS.clear()

class NewlyMappedPropTests(unittest.TestCase):
    def test_unambiguous_labels_map_and_period_markets_stay_out(self):
        self.assertEqual(prop_kind('Total Rushing Attempts by the Player - Including Overtime'), 'player_rush_attempts')
        self.assertEqual(prop_kind('Total Tackles and Assists by the Player - Including Overtime'), 'player_tackles_assists')
        self.assertEqual(prop_kind('Longest Reception by the Player - Including Overtime'), 'player_longest_reception')
        self.assertEqual(prop_kind('Longest Rush O/U - Bijan Robinson'), 'player_longest_rush')
        self.assertEqual(prop_kind('Anytime Touchdown Scorer'), 'player_anytime_td')
        self.assertEqual(prop_kind('Joe Burrow - To Score a TD'), 'player_anytime_td')
        self.assertEqual(prop_kind('Rushing Attempts O/U'), 'player_rush_attempts')
        self.assertIsNone(prop_kind('Player to score a touchdown in the 1st half'))
        self.assertIsNone(prop_kind('First Touchdown Scorer'))
        self.assertIsNone(prop_kind('To Score 2+ Touchdowns'))
        self.assertIsNone(prop_kind('Longest Field Goal'))
        self.assertIsNone(prop_kind('Passing Rushing Yards'))
        self.assertEqual(prop_kind('Pass Attempts O/U'), 'player_pass_attempts')

    def test_kambi_overtime_suffix_is_kept_on_unmapped_labels(self):
        import book_props
        book_props.UNMAPPED_LABELS.clear()
        book_props.parse_kambi_event({
            'events': [{'id': 7, 'start': '2026-11-22T18:00:00Z', 'awayName': 'IND', 'homeName': 'HOU'}],
            'betOffers': [
                {'eventId': 7, 'criterion': {'englishLabel': 'Total Interceptions Thrown by the Player - Including Overtime'}, 'outcomes': []},
                {'eventId': 7, 'criterion': {'englishLabel': 'First Touchdown Scorer'}, 'outcomes': []},
            ],
        }, NOW)
        self.assertEqual(book_props.UNMAPPED_LABELS.get('betrivers: Total Interceptions Thrown by the Player - Including Overtime'), 1)
        self.assertEqual(book_props.UNMAPPED_LABELS.get('betrivers: First Touchdown Scorer'), 1)
        self.assertNotIn('betrivers: Including Overtime', book_props.UNMAPPED_LABELS)
        book_props.UNMAPPED_LABELS.clear()

    def test_bovada_anytime_td_and_kambi_new_markets_are_kept(self):
        bovada = parse_bovada([{
            'events': [{
                'id': '1', 'type': 'GAMEEVENT',
                'description': 'Tennessee Titans @ Jacksonville Jaguars',
                'startTime': 1795370400000,
                'displayGroups': [{'markets': [{
                    'descriptionKey': 'Anytime Touchdown Scorer',
                    'status': 'O', 'period': {'description': 'Game'},
                    'outcomes': [
                        {'description': 'Tony Pollard', 'status': 'O', 'price': {'decimal': '1.80'}},
                        {'description': 'Tony Pollard or Trevor Lawrence', 'status': 'O', 'price': {'decimal': '1.40'}},
                    ],
                }]}],
            }],
        }], NOW)
        self.assertEqual([(row['market'], row['player'], row['line'], row['outcome']) for row in bovada], [
            ('player_anytime_td', 'Tony Pollard', 0.5, 'Yes'),
        ])

        rows = parse_kambi_event({
            'events': [{'id': 7, 'start': '2026-11-22T18:00:00Z', 'awayName': 'TEN', 'homeName': 'JAX'}],
            'betOffers': [{
                'eventId': 7,
                'criterion': {'englishLabel': 'Total Rushing Attempts by the Player - Including Overtime'},
                'outcomes': [
                    {'englishLabel': 'Over', 'participant': 'Tony Pollard', 'odds': 1910, 'line': 14500, 'status': 'OPEN'},
                    {'englishLabel': 'Under', 'participant': 'Tony Pollard', 'odds': 1910, 'line': 14500, 'status': 'OPEN'},
                ],
            }],
        }, NOW)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['market'], 'player_rush_attempts')
        self.assertEqual(rows[0]['line'], 14.5)

        fanduel = parse_fanduel_page({
            'attachments': {
                'events': {'9': {'name': 'Tennessee Titans @ Jacksonville Jaguars', 'openDate': '2026-11-22T18:00:00Z'}},
                'markets': {'1': {
                    'eventId': '9',
                    'marketName': 'Tony Pollard - To Score a TD',
                    'runners': [
                        {'runnerName': 'Yes', 'winRunnerOdds': {'trueOdds': {'decimalOdds': {'decimalOdds': 1.7}}}},
                    ],
                }},
            },
        }, NOW)
        self.assertEqual([(row['market'], row['player'], row['outcome']) for row in fanduel], [
            ('player_anytime_td', 'Tony Pollard', 'Yes'),
        ])

