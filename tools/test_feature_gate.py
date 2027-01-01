"""The production check. No downloads."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import feature_gate


class FeatureGateCheckTests(unittest.TestCase):
    def test_check_accepts_the_empty_production_list(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text(
                json.dumps(
                    {
                        "features": {
                            "qb_epa_diff": {"status": "rejected", "bettingSignal": {"status": "rejected"}}
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch("production_features.CLOSE_FEATURES", ()):
                feature_gate.check(path)

    def test_check_rejects_a_promoted_signal_without_the_bet_floor(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            path.write_text(
                json.dumps(
                    {
                        "features": {
                            "qb_epa_diff": {
                                "status": "rejected",
                                "bettingSignal": {"status": "promoted", "scoredBets": 10, "clvLow": 0.01},
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch("production_features.CLOSE_FEATURES", ()):
                with self.assertRaises(SystemExit):
                    feature_gate.check(path)


class CarryResearchTests(unittest.TestCase):
    def test_research_block_survives_a_rewrite(self):
        previous = {"features": {}, "research": {"market_anchor_total": {"status": "candidate"}}}
        document = {"features": {"travel_zones": {"status": "promoted"}}}
        feature_gate.carry_research(previous, document)
        self.assertEqual(document["research"]["market_anchor_total"]["status"], "candidate")
        self.assertEqual(document["features"]["travel_zones"]["status"], "promoted")

    def test_missing_research_block_adds_nothing(self):
        document = {"features": {}}
        feature_gate.carry_research(None, document)
        feature_gate.carry_research({"features": {}}, document)
        self.assertNotIn("research", document)


if __name__ == "__main__":
    unittest.main()


SCHEDULE_HEADER = "game_id,season,week,game_type,gameday,home_team,away_team,home_score,away_score,location,stadium,roof\n"


class NeutralSiteTravelTests(unittest.TestCase):
    def _walk(self, schedule_text):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "games.csv"
            path.write_text(SCHEDULE_HEADER + schedule_text, encoding="utf-8")
            games = feature_gate.load_schedule(path)
        with patch("builtins.print"):
            rows, _props, _coverage, _slate = feature_gate.walk_games(games, {}, {}, {}, {}, [])
        return {row["game_id"]: row for row in rows}

    def test_load_schedule_keeps_location(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "games.csv"
            path.write_text(
                SCHEDULE_HEADER + "g,2023,1,REG,2023-09-10,TB,MIN,20,17,Neutral,Wembley Stadium,outdoors\n",
                encoding="utf-8",
            )
            games = feature_gate.load_schedule(path)
        self.assertEqual(games[0]["location"], "Neutral")

    def test_a_london_home_game_does_not_move_the_home_team_to_europe(self):
        rows = self._walk(
            "w1,2023,1,REG,2023-09-10,TB,MIN,20,17,Home,Raymond James Stadium,outdoors\n"
            "w2,2023,2,REG,2023-09-17,TB,CHI,20,17,Neutral,Wembley Stadium,outdoors\n"
            "w3,2023,3,REG,2023-09-24,CLE,TB,20,17,Home,Huntington Bank Field,outdoors\n"
        )
        # Tampa to Cleveland is under one zone, not the five-plus from London.
        zones = rows["w3"]["travel_zones"]
        self.assertIsNotNone(zones)
        self.assertLess(abs(zones), 1.0)

    def test_a_true_home_game_still_sets_the_home_longitude(self):
        rows = self._walk(
            "w1,2023,1,REG,2023-09-10,GB,MIN,20,17,Home,Lambeau Field,outdoors\n"
            "w2,2023,2,REG,2023-09-17,NYG,GB,20,17,Home,MetLife Stadium,outdoors\n"
        )
        self.assertAlmostEqual(rows["w2"]["travel_zones"], (-74.0745 + 88.0622) / 15.0, places=6)


class SnapShareTests(unittest.TestCase):
    def test_a_defensive_player_gets_his_defense_share(self):
        with TemporaryDirectory() as directory:
            cache = Path(directory)
            (cache / "snap_counts_2023.csv").write_text(
                "game_id,game_type,team,player,position,offense_pct,defense_pct\n"
                "g1,REG,KC,Chris Jones,DT,0.0,0.82\n"
                "g1,REG,KC,Kicker Guy,K,0.0,0.0\n"
                "g1,REG,KC,Travis Kelce,TE,0.91,0.0\n",
                encoding="utf-8",
            )
            snaps = feature_gate.load_snaps(cache)
        players = {row["name"]: row["share"] for row in snaps[("g1", "KC")]}
        self.assertAlmostEqual(players["Chris Jones"], 0.82)
        self.assertAlmostEqual(players["Travis Kelce"], 0.91)
        self.assertNotIn("Kicker Guy", players)
