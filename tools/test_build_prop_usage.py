import tempfile
import unittest
from pathlib import Path

import build_prop_usage as bpu


class OnlyOneSeasonTests(unittest.TestCase):
    def test_other_seasons_are_kept_and_the_chosen_season_is_rebuilt(self):
        cache = Path(tempfile.mkdtemp())
        (cache / "stats_player_week_2026.csv").write_text(
            "season,season_type,week,player_id,player_display_name,position,team,air_yards_share\n"
            "2026,REG,3,00-1,Some Receiver,WR,KC,0.25\n",
            encoding="utf-8",
        )
        old_rows = [
            ["00-9", 2025, 17, "WR", 0.7, None, 0.2, 0.1],   # earlier season: kept as is
            ["00-1", 2026, 2, "WR", 0.5, None, 0.9, 0.0],     # same season: replaced
        ]
        payload = bpu.build(cache, (2026,), old_rows)
        ids = {(row[0], row[1], row[2]) for row in payload["rows"]}
        self.assertIn(("00-9", 2025, 17), ids)
        self.assertNotIn(("00-1", 2026, 2), ids)
        self.assertIn(("00-1", 2026, 3), ids)
        rebuilt = next(row for row in payload["rows"] if row[1] == 2026)
        self.assertEqual(rebuilt[6], 0.25)


if __name__ == "__main__":
    unittest.main()
