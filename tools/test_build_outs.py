import json
import tempfile
import unittest
from pathlib import Path

import build_outs

HEADER = "season,game_type,team,week,gsis_id,position,full_name,report_status\n"


class BuildOutsTests(unittest.TestCase):
    def cache(self, rows_by_season):
        directory = Path(tempfile.mkdtemp())
        for season, rows in rows_by_season.items():
            (directory / f"injuries_{season}.csv").write_text(HEADER + rows, encoding="utf-8")
        return directory

    def test_only_regular_season_out_rows_count(self):
        cache = self.cache({2022: (
            "2022,REG,KC,2,1,QB,A Player,Out\n"
            "2022,REG,KC,2,2,WR,B Player,Questionable\n"
            "2022,REG,KC,2,3,WR,C Player,Doubtful\n"
            "2022,WC,KC,19,4,WR,D Player,Out\n"
            "2022,REG,BUF,1,5,TE,E Player,Out\n"
        )})
        payload = build_outs.build(cache, 2022)
        self.assertEqual(payload["outs"], [
            [2022, 1, "BUF", "E Player", "TE"],
            [2022, 2, "KC", "A Player", "QB"],
        ])
        self.assertEqual(payload["sources"][0]["season"], 2022)

    def test_a_missing_or_empty_season_stops_instead_of_keeping_old_data(self):
        cache = self.cache({2022: "2022,REG,KC,2,1,QB,A Player,Out\n"})
        with self.assertRaises(SystemExit):
            build_outs.build(cache, 2023)  # 2023 file is not there
        cache = self.cache({2022: "2022,REG,KC,2,1,QB,A Player,Out\n", 2023: "2023,REG,KC,1,1,QB,A Player,Questionable\n"})
        with self.assertRaises(SystemExit):
            build_outs.build(cache, 2023)  # no Out rows at all

    def test_output_is_json_safe_and_sorted(self):
        cache = self.cache({2022: "2022,REG,ZZ,3,1,QB,Z Player,Out\n2022,REG,AA,3,2,QB,A Player,Out\n"})
        payload = build_outs.build(cache, 2022)
        json.dumps(payload, allow_nan=False)
        self.assertEqual([r[2] for r in payload["outs"]], ["AA", "ZZ"])

    def test_download_retries_a_moving_link_then_gives_up(self):
        import urllib.error
        import urllib.request
        calls = []

        def broken(request, timeout=0):
            calls.append(1)
            raise urllib.error.HTTPError(request.full_url, 618, "jwt:expired", {}, None)

        original = urllib.request.urlopen
        urllib.request.urlopen = broken
        try:
            with self.assertRaises(SystemExit):
                build_outs.download("https://example.invalid/x.csv", Path(tempfile.mkdtemp()) / "x.csv", pause=lambda _s: None)
        finally:
            urllib.request.urlopen = original
        self.assertEqual(len(calls), 4)


if __name__ == "__main__":
    unittest.main()
