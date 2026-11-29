"""Shrunk, lineup-weighted player rates. No downloads."""

import unittest

from player_efficiency import EfficiencyBook, difference, side_rates


def _player(player_id, name, **stats):
    base = {
        "id": player_id,
        "name": name,
        "qb_dropbacks": 0,
        "qb_epa": 0,
        "qb_success": 0,
        "qb_anya_num": 0,
        "qb_anya_den": 0,
        "rush_att": 0,
        "rush_success": 0,
        "targets": 0,
        "rec_yards": 0,
    }
    base.update(stats)
    return base


def _fill(book, weeks=6, dropbacks=40, epa=0.1):
    for week in range(1, weeks + 1):
        players = []
        for index in range(8):
            players.append(
                _player(
                    f"p{index}",
                    f"Player {index}",
                    qb_dropbacks=dropbacks if index == 0 else 0,
                    qb_epa=epa * dropbacks if index == 0 else 0,
                    qb_success=20 if index == 0 else 0,
                    qb_anya_num=280 if index == 0 else 0,
                    qb_anya_den=dropbacks if index == 0 else 0,
                    rush_att=10 if index == 1 else 0,
                    rush_success=5 if index == 1 else 0,
                    targets=8 if index == 2 else 0,
                    rec_yards=80 if index == 2 else 0,
                )
            )
        book.observe({"team": "BUF", "players": players}, [{"name": "Player 1", "position": "RB", "share": 0.7}])
        book.observe(
            {
                "team": "MIA",
                "players": [
                    _player("q0", "Other 0", qb_dropbacks=dropbacks, qb_epa=-0.05 * dropbacks, qb_success=16, qb_anya_num=200, qb_anya_den=dropbacks)
                ],
            },
            [],
        )


class PlayerEfficiencyTests(unittest.TestCase):
    def test_a_short_sample_moves_toward_the_earlier_league_rate(self):
        book = EfficiencyBook()
        _fill(book)
        before = book.shrunk("p0", "qb_epa")
        book.observe(
            {"team": "BUF", "players": [_player("p0", "Player 0", qb_dropbacks=5, qb_epa=5)]},
            [],
        )
        after = book.shrunk("p0", "qb_epa")
        self.assertIsNotNone(before)
        self.assertLess(after, 1.0)
        self.assertGreater(after, before)

    def test_the_current_game_is_not_in_the_rate_until_it_is_observed(self):
        book = EfficiencyBook()
        _fill(book, weeks=4, dropbacks=30, epa=0.0)
        outs = []
        before = side_rates(book, "BUF", outs)["qb_epa"]
        huge = {"team": "BUF", "players": [_player("p0", "Player 0", qb_dropbacks=40, qb_epa=40)]}
        untouched = side_rates(book, "BUF", outs)["qb_epa"]
        self.assertEqual(before, untouched)
        book.observe(huge, [])
        self.assertNotEqual(side_rates(book, "BUF", outs)["qb_epa"], before)

    def test_an_out_player_is_dropped_and_the_weights_move(self):
        book = EfficiencyBook()
        for week in range(1, 8):
            book.observe(
                {
                    "team": "BUF",
                    "players": [
                        _player("starter", "Starter", qb_dropbacks=30, qb_epa=6),
                        _player("backup", "Backup", qb_dropbacks=10, qb_epa=-2),
                    ],
                },
                [],
            )
            book.observe(
                {"team": "MIA", "players": [_player(f"m{week}", f"M {week}", qb_dropbacks=20, qb_epa=0)]},
                [],
            )
        healthy = side_rates(book, "BUF", [])["qb_epa"]
        without = side_rates(book, "BUF", [{"team": "BUF", "name": "Starter", "id": "starter", "position": "QB"}])["qb_epa"]
        self.assertNotEqual(healthy, without)
        self.assertLess(without, healthy)

    def test_no_earlier_plays_stays_unavailable(self):
        book = EfficiencyBook()
        self.assertIsNone(book.shrunk("nobody", "qb_epa"))
        self.assertIsNone(difference(None, 0.1))

    def test_a_missing_injury_report_does_not_invent_a_lineup(self):
        book = EfficiencyBook()
        _fill(book)
        rates = side_rates(book, "BUF", None)
        self.assertIsNone(rates["qb_epa"])
        self.assertIsNone(rates["injury"])
        self.assertIsNone(rates["qb_out"])


if __name__ == "__main__":
    unittest.main()
