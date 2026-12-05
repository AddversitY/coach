import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import closing_lines

HEADER = (
    'game_id,season,game_type,week,gameday,gametime,away_team,away_score,home_team,home_score,'
    'away_rest,home_rest,away_moneyline,home_moneyline,spread_line,away_spread_odds,home_spread_odds,'
    'total_line,under_odds,over_odds,div_game,roof,temp,wind\n'
)
NOW = datetime(2026, 12, 5, 20, tzinfo=timezone.utc)


def line(week, away, home, scores=('17', '24'), spread='3.5', total='44.5', odds='-110', game_type='REG', season='2026', day='2026-11-15'):
    away_score, home_score = scores
    away_ml, home_ml = ('170', '-200') if odds else ('', '')
    return (
        f'{season}_{week}_{away}_{home},{season},{game_type},{week},{day},13:00,{away},{away_score},{home},{home_score},'
        f'7,7,{away_ml},{home_ml},{spread},{odds},{odds},{total},{odds},{odds},0,outdoors,60,5\n'
    )


def history_close(away, home, market, outcome, decimal, point, at, kickoff):
    return {
        'at': at, 'book': 'draftkings', 'eventId': 'hash', 'kickoff': kickoff, 'season': None,
        'week': None, 'away': away, 'home': home, 'market': market, 'outcome': outcome,
        'line': point, 'decimal': decimal, 'close': True,
    }


class ClosingLinesTests(unittest.TestCase):
    def test_only_completed_regular_season_games_with_a_close_are_kept(self):
        text = HEADER + line(10, 'BUF', 'KC') + line(11, 'BUF', 'KC', scores=('', '')) \
            + line(10, 'BUF', 'KC', game_type='POST') + line(10, 'BUF', 'KC', spread='') \
            + line(10, 'BUF', 'KC', season='2012')
        games = closing_lines.official_games(text)
        self.assertEqual(len(games), 1)
        row = games[0]
        self.assertEqual((row['season'], row['week'], row['home'], row['away']), (2026, 10, 'KC', 'BUF'))
        self.assertEqual(row['spreadLine'], 3.5)
        self.assertEqual(row['homeMoneyline'], -200.0)
        self.assertIs(row['divisional'], False)

    def test_blank_prices_stay_unknown_not_zero(self):
        games = closing_lines.official_games(HEADER + line(10, 'BUF', 'KC', odds=''))
        self.assertIsNone(games[0]['homeSpreadOdds'])
        self.assertIsNone(games[0]['overOdds'])

    def test_coverage_counts_each_source_and_what_is_missing(self):
        text = HEADER + line(10, 'BUF', 'KC') + line(10, 'DEN', 'LV', odds='')
        history = {'closes': [
            history_close('DEN', 'LV', 'spreads', 'Las Vegas Raiders', 1.91, -3.5, '2026-11-15T17:30:00Z', '2026-11-15T18:00:00Z'),
            history_close('DEN', 'LV', 'spreads', 'Denver Broncos', 1.91, 3.5, '2026-11-15T17:30:00Z', '2026-11-15T18:00:00Z'),
        ]}
        document = closing_lines.build_document(text, history, now=NOW, sha='x')
        week = document['coverage']['weeks'][0]
        self.assertEqual(week['completedGames'], 2)
        # KC game: 3 from nflverse. LV game has a line but no prices, so nothing from nflverse.
        self.assertEqual(week['marketsFromNflverse'], 3)
        self.assertEqual(week['marketsFromSavedSnapshots'], 1)
        self.assertEqual(week['marketsUnavailable'], 2)
        self.assertEqual([row['market'] for row in document['fallbackCloses']], ['spreads'])
        self.assertEqual(document['fallbackCloses'][0]['closeSource'], 'saved-pre-kickoff-snapshot')

    def test_a_stored_fallback_stays_until_nflverse_has_the_close(self):
        text = HEADER + line(10, 'DEN', 'LV', odds='')
        previous = {'fallbackCloses': [{
            'season': 2026, 'week': 10, 'away': 'DEN', 'home': 'LV', 'market': 'h2h',
            'line': None, 'chance': 0.55, 'closeSource': 'saved-pre-kickoff-snapshot',
        }]}
        kept = closing_lines.build_document(text, {}, previous=previous, now=NOW)
        self.assertEqual(len(kept['fallbackCloses']), 1)
        replaced = closing_lines.build_document(HEADER + line(10, 'DEN', 'LV'), {}, previous=previous, now=NOW)
        self.assertEqual(replaced['fallbackCloses'], [])

    def test_the_file_is_rewritten_only_when_something_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'closing-lines.json'
            text = HEADER + line(10, 'BUF', 'KC')
            changed, _ = closing_lines.refresh(text, None, output, now=NOW)
            self.assertTrue(changed)
            first = output.read_text()
            # A different download hash with the same games is not a change.
            changed, _ = closing_lines.refresh(text + line(14, 'BUF', 'KC', scores=('', '')), None, output, now=NOW)
            self.assertFalse(changed)
            self.assertEqual(output.read_text(), first)
            changed, document = closing_lines.refresh(text + line(11, 'BUF', 'KC'), None, output, now=NOW)
            self.assertTrue(changed)
            self.assertEqual(len(document['games']), 2)
            self.assertEqual(json.loads(output.read_text())['schema'], 'coach-closing-lines-v1')

    def test_a_failed_download_leaves_the_file_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'closing-lines.json'
            output.write_text('{"keep": true}')
            code = closing_lines.main(['--source', str(Path(folder) / 'missing.csv'), '--output', str(output)])
            self.assertEqual(code, 1)
            self.assertEqual(output.read_text(), '{"keep": true}')
            bad = Path(folder) / 'bad.csv'
            bad.write_text('<html>rate limited</html>')
            self.assertEqual(closing_lines.main(['--source', str(bad), '--output', str(output)]), 1)
            self.assertEqual(output.read_text(), '{"keep": true}')


if __name__ == '__main__':
    unittest.main()
