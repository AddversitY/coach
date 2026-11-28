"""Cross-line prop comparison: fitted chances, the 3% bar, and closing-line grading."""

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import edge_log
import prop_consensus
import prop_crossline

AT = '2026-11-28T18:00:00Z'
KICK = '2026-11-29T18:00:00Z'
EVENT = 'nflverse:2026_13_SF_SEA'
NOW = datetime(2026, 11, 28, 18, tzinfo=timezone.utc)


def pair(chance, vig=1.045):
    return 1 / (chance * vig), 1 / ((1 - chance) * vig)


def row(book, outcome, decimal, line, market='player_pass_yds', player='Brock Purdy'):
    return {
        'book': book, 'eventId': EVENT, 'market': market, 'outcome': outcome,
        'player': player, 'decimal': decimal, 'line': line, 'at': AT, 'kickoff': KICK,
    }


def ladder(book, points, market='player_pass_yds', player='Brock Purdy'):
    rows = []
    for line, chance in points:
        over, under = pair(chance)
        rows.append(row(book, 'Over', over, line, market, player))
        rows.append(row(book, 'Under', under, line, market, player))
    return rows


class CurveTests(unittest.TestCase):
    def test_normal_roundtrip_and_fit(self):
        self.assertAlmostEqual(prop_crossline.norm_cdf(0), 0.5, places=4)
        self.assertAlmostEqual(prop_crossline.norm_ppf(0.5), 0, places=3)
        self.assertAlmostEqual(prop_crossline.norm_cdf(prop_crossline.norm_ppf(0.8)), 0.8, places=3)
        points = [(line, prop_crossline.normal_over(line, 240, 40)) for line in (200.5, 240.5, 280.5)]
        mu, sigma = prop_crossline.fit_normal(points, 'player_pass_yds')
        self.assertAlmostEqual(mu, 240, delta=1)
        self.assertAlmostEqual(sigma, 40, delta=1)
        self.assertIsNone(prop_crossline.fit_normal(points[:1], 'player_pass_yds'))
        self.assertIsNone(prop_crossline.fit_normal([(200.5, 0.2), (240.5, 0.8)], 'player_pass_yds'))

    def test_poisson_fit_recovers_the_rate(self):
        points = [(line, prop_crossline.poisson_over(line, 4.5)) for line in (3.5, 4.5, 5.5)]
        lam = prop_crossline.fit_poisson(points, 'player_receptions')
        self.assertAlmostEqual(lam, 4.5, delta=0.08)
        one = prop_crossline.fit_poisson([(4.5, points[1][1])], 'player_receptions')
        self.assertAlmostEqual(one, 4.5, delta=0.08)

    def test_a_chance_outside_the_ladder_is_not_invented(self):
        points = [(220.5, 0.62), (260.5, 0.38)]
        self.assertIsNone(prop_crossline.isotonic_at(points, 300.5))
        self.assertAlmostEqual(prop_crossline.isotonic_at(points, 240.5), 0.5, places=2)


class FlagTests(unittest.TestCase):
    def yards_board(self, rich=True):
        fanduel = [(line, prop_crossline.normal_over(line, 240, 40)) for line in (200.5, 240.5, 280.5)]
        bovada = [(230.5, prop_crossline.normal_over(230.5, 242, 40))]
        # DraftKings posts 250.5. A rich under is the soft side when the other
        # books' curves put the median near 240.
        chance = prop_crossline.normal_over(250.5, 250, 40)
        rows = ladder('fanduel', fanduel) + ladder('bovada', bovada)
        if rich:
            rows += [
                row('draftkings', 'Over', 1.7, 250.5),
                row('draftkings', 'Under', 2.3, 250.5),
            ]
        else:
            rows += ladder('draftkings', [(250.5, chance)])
        return rows

    def test_different_yard_lines_are_compared_when_a_ladder_exists(self):
        flags = prop_crossline.crossline_flags(self.yards_board())
        kinds = {(flag['book'], flag['outcome'], flag['source']) for flag in flags}
        self.assertIn(('draftkings', 'Under', 'cross-line'), kinds)
        flagged = next(flag for flag in flags if flag['book'] == 'draftkings' and flag['source'] == 'cross-line')
        self.assertGreaterEqual(flagged['edge'], 0.03)
        self.assertGreaterEqual(flagged['fairChance'], 0.10)
        self.assertLessEqual(flagged['fairChance'], 0.90)
        self.assertGreaterEqual(flagged['books'], 3)
        text = ' '.join(prop_crossline.sentences(self.yards_board(), player='Brock Purdy'))
        self.assertIn('DraftKings, Brock Purdy Under 250.5', text)
        self.assertIn('at other lines', text)
        self.assertNotIn('own-ladder', text)

    def test_yards_without_a_ladder_stay_unpriced(self):
        rows = []
        for book, line in (('fanduel', 241.5), ('bovada', 241.5), ('draftkings', 250.5)):
            rows += [row(book, 'Over', 1.91, line), row(book, 'Under', 1.91, line)]
        self.assertEqual(prop_crossline.crossline_flags(rows), [])

    def test_the_same_line_with_three_books_is_not_logged_here(self):
        rows = []
        for book, over in (('fanduel', 1.91), ('bovada', 1.91), ('draftkings', 2.2)):
            under = 1.91 if over == 1.91 else 1.74
            rows += [row(book, 'Over', over, 241.5), row(book, 'Under', under, 241.5)]
        self.assertEqual(prop_crossline.crossline_flags(rows), [])

    def test_a_main_line_that_disagrees_with_its_own_ladder_is_flagged(self):
        alts = [(line, prop_crossline.normal_over(line, 230, 40)) for line in (200.5, 260.5)]
        rows = ladder('draftkings', alts)
        rows += [row('draftkings', 'Over', 2.8, 240.5), row('draftkings', 'Under', 1.45, 240.5)]
        flags = [flag for flag in prop_crossline.crossline_flags(rows) if flag['source'] == 'own-ladder']
        self.assertTrue(flags)
        self.assertEqual(flags[0]['book'], 'draftkings')
        self.assertGreaterEqual(flags[0]['edge'], 0.03)
        self.assertIn('its other lines say', prop_crossline.flag_sentence(flags[0]))

    def test_a_consistent_ladder_is_not_flagged(self):
        points = [(line, prop_crossline.normal_over(line, 240, 40)) for line in (200.5, 240.5, 280.5)]
        self.assertEqual(
            [flag for flag in prop_crossline.crossline_flags(ladder('draftkings', points)) if flag['source'] == 'own-ladder'],
            [],
        )

    def test_receptions_move_across_lines_from_one_price_each(self):
        rows = []
        for book, line, chance in (
            ('fanduel', 4.5, prop_crossline.poisson_over(4.5, 4.2)),
            ('bovada', 5.5, prop_crossline.poisson_over(5.5, 4.4)),
            ('betrivers', 3.5, prop_crossline.poisson_over(3.5, 4.0)),
        ):
            rows += ladder(book, [(line, chance)], market='player_receptions')
        # A fourth price far above those curves.
        rows += [
            row('draftkings', 'Over', 2.6, 6.5, market='player_receptions'),
            row('draftkings', 'Under', 1.55, 6.5, market='player_receptions'),
        ]
        flags = prop_crossline.crossline_flags(rows)
        self.assertTrue(any(flag['book'] == 'draftkings' and flag['market'] == 'player_receptions' for flag in flags))
        self.assertTrue(all(0.10 <= flag['fairChance'] <= 0.90 for flag in flags))

    def test_outside_10_to_90_or_under_3_percent_is_left_out(self):
        tiny = ladder('fanduel', [(200.5, 0.7), (240.5, 0.5), (280.5, 0.3)])
        tiny += ladder('bovada', [(240.5, 0.5)])
        tiny += ladder('draftkings', [(241.5, 0.49)])
        self.assertEqual(prop_crossline.crossline_flags(tiny), [])

    def test_the_answer_keeps_the_same_line_words_until_a_cross_line_price_exists(self):
        base = (
            'Best price vs other books: unavailable. Fewer than 3 books have a two-sided price on the same line. '
            'A different line is not treated as the same chance. This is a comparison, not a pick. '
            'Prop-consensus closing-line record: 0 scored bets. 200 scored bets, with the low end of the range above zero, are needed before this is a signal.'
        )
        self.assertEqual(prop_crossline.apply_cross_text(base, []), base)
        text = prop_crossline.apply_cross_text(base, ['DraftKings, Brock Purdy Under 250.5 at +130 (decimal 2.3), fair chance 60.0% from 3 books at other lines, price saved 2026-11-28T18:00:00Z.'], {'scored': 0})
        self.assertTrue(text.startswith('Best price vs other books: DraftKings, Brock Purdy Under 250.5'))
        self.assertNotIn('A different line is not treated as the same chance', text)
        self.assertIn('This is a comparison, not a pick.', text)
        self.assertIn('Prop-consensus closing-line record: 0 scored bets.', text)
        self.assertIn('Prop-crossline closing-line record: 0 scored bets.', text)

    def test_first_sighting_is_kept_and_scored_like_prop_consensus(self):
        rows = edge_log.normalize(self.yards_board())
        log = {'alerts': []}
        added = prop_crossline.update_log(log, rows, [], NOW)
        self.assertGreaterEqual(added, 1)
        self.assertFalse(log['adopted'])
        self.assertEqual(log['signal'], 'prop-crossline')
        self.assertEqual(log['alerts'][0]['angle'], 'prop-crossline')
        again = prop_crossline.update_log(log, rows, [], NOW)
        self.assertEqual(again, 0)
        close_at = '2026-11-29T17:00:00Z'
        closes = []
        for flag in log['alerts']:
            bet = flag['bet']
            closes += [
                row(bet['book'], 'Over', 1.91, bet['line']),
                row(bet['book'], 'Under', 1.91, bet['line']),
            ]
            closes[-2]['at'] = close_at
            closes[-1]['at'] = close_at
            for book in ('fanduel', 'bovada', 'betrivers'):
                closes += [
                    {**closes[-2], 'book': book},
                    {**closes[-1], 'book': book},
                ]
        later = datetime(2026, 11, 30, 18, tzinfo=timezone.utc)
        prop_crossline.update_log(log, rows, edge_log.normalize(closes), later)
        self.assertGreaterEqual(log['summary']['clv']['n'], 1)
        self.assertFalse(log['passes'])
        self.assertIn(log['alerts'][0]['clvReference'], ('book consensus', 'pinnacle'))

    def test_staggered_mains_compare_through_one_ladder(self):
        event = 'nflverse:2026_13_NO_CIN'
        lines = (252.5, 262.5, 272.5, 282.5, 292.5, 302.5, 312.5)
        rows = ladder('bovada', [(line, prop_crossline.normal_over(line, 283, 55)) for line in lines], player='Joe Burrow')
        for book, line in (('fanduel', 281.5), ('draftkings', 283.5), ('betmgm', 286.5), ('betrivers', 287.5)):
            rows += ladder(book, [(line, 0.5)], player='Joe Burrow')
        for item in rows:
            item['eventId'] = event
        text = prop_consensus.format_consensus(rows, player='Joe Burrow', market='player_pass_yds', line=282.5, record={'scored': 0})
        self.assertIn('no book currently pays meaningfully above the fair price', text)
        self.assertIn('from 5 books at other lines', text)
        self.assertIn('282.5', text)
        self.assertIn('Saved prices:', text)
        self.assertIn('FanDuel Over 281.5', text)
        self.assertIn('DraftKings Over 283.5', text)
        self.assertNotIn('A different line is not treated as the same chance', text)
        self.assertNotIn('unavailable', text)
        rich = [dict(item, decimal=2.3) if item['book'] == 'draftkings' and item['outcome'] == 'Over' else item for item in rows]
        named = prop_consensus.format_consensus(rich, player='Joe Burrow', market='player_pass_yds', line=282.5, record={'scored': 0})
        self.assertIn('DraftKings, Joe Burrow Over 283.5', named)
        self.assertNotIn('A different line is not treated as the same chance', named)

    def test_a_bad_price_file_does_not_wipe_the_log(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / 'prop-crossline.json'
            log.write_text(json.dumps({'alerts': [{'keep': True}]}))
            bad = Path(folder) / 'bad.json'
            bad.write_text('not json')
            self.assertEqual(prop_crossline.main(['--book-prices', str(bad), '--log', str(log)]), 0)
            self.assertIn('keep', log.read_text())


if __name__ == '__main__':
    unittest.main()
