"""IDEA 2 travel candidate in the feature gate and the scorecard. No downloads."""

import csv
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import accuracy_scorecard as card
import feature_gate
from weather import STADIUMS

FIELDS = [
    "game_id", "season", "game_type", "week", "gameday", "gametime", "away_team", "away_score",
    "home_team", "home_score", "location", "spread_line", "total_line", "home_spread_odds",
    "away_spread_odds", "over_odds", "under_odds", "home_moneyline", "away_moneyline",
    "roof", "stadium_id", "stadium", "home_rest", "away_rest",
]
LEVIS = STADIUMS["Levi's Stadium"][1]
SOFI = STADIUMS["SoFi Stadium"][1]
MCG = STADIUMS["Melbourne Cricket Ground"][1]
METLIFE = STADIUMS["MetLife Stadium"][1]


def _game(game_id, week, day, away, home, stadium, location, stadium_id="X00", scores=("17", "20")):
    return {
        "game_id": game_id, "season": "2026", "game_type": "REG", "week": str(week), "gameday": day,
        "gametime": "13:00", "away_team": away, "away_score": scores[0], "home_team": home,
        "home_score": scores[1], "location": location, "spread_line": "3", "total_line": "44",
        "home_spread_odds": "-110", "away_spread_odds": "-110", "over_odds": "-110",
        "under_odds": "-110", "home_moneyline": "-150", "away_moneyline": "130", "roof": "dome",
        "stadium_id": stadium_id, "stadium": stadium, "home_rest": "7", "away_rest": "7",
    }


def _season():
    return [
        _game("w1a", 1, "2026-09-06", "ARI", "SF", "Levi's Stadium", "Home"),
        _game("w1b", 1, "2026-09-06", "SEA", "LA", "SoFi Stadium", "Home"),
        _game("w1c", 1, "2026-09-06", "DAL", "NYG", "MetLife Stadium", "Home"),
        _game("mel", 2, "2026-09-11", "SF", "LA", "Melbourne Cricket Ground", "Neutral", "MEL00"),
        _game("w3", 3, "2026-09-20", "LA", "NYG", "MetLife Stadium", "Home"),
    ]


def _write(directory, rows):
    path = Path(directory) / "games.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return path


class FeatureGateTravelTests(unittest.TestCase):
    def walk(self, rows, travel):
        with TemporaryDirectory() as directory:
            games = feature_gate.load_schedule(_write(directory, rows))
        log = {}
        walked, _props, _coverage, _slate = feature_gate.walk_games(
            games, {}, {}, {}, {}, [], travel=travel, travel_log=log
        )
        return {row["game_id"]: row["travel_zones"] for row in walked}, log, games

    def test_schedule_keeps_venue_and_neutral_status(self):
        _zones, _log, games = self.walk(_season(), "main")
        by_id = {game["game_id"]: game for game in games}
        self.assertTrue(by_id["mel"]["neutral"])
        self.assertFalse(by_id["w1a"]["neutral"])
        self.assertEqual(by_id["mel"]["stadium_id"], "MEL00")

    def test_main_keeps_both_defects(self):
        zones, _log, _games = self.walk(_season(), "main")
        self.assertAlmostEqual(zones["mel"], (MCG - LEVIS) / 15)
        self.assertAlmostEqual(zones["mel"], 17.79688, places=5)
        # LA's base moved to Melbourne after the neutral-site game.
        self.assertAlmostEqual(zones["w3"], (METLIFE - MCG) / 15)

    def test_corrected_wraps_and_counts_both_teams(self):
        zones, log, _games = self.walk(_season(), "corrected")
        away = ((MCG - LEVIS + 180) % 360 - 180) / 15
        home = ((MCG - SOFI + 180) % 360 - 180) / 15
        self.assertAlmostEqual(zones["mel"], away - home)
        self.assertAlmostEqual(zones["w3"], (METLIFE - SOFI) / 15)
        self.assertIsNone(zones["w1a"])
        self.assertEqual(log["w1a"]["reason"], "base_unknown")

    def test_later_venues_cannot_move_earlier_rows(self):
        before, _log, _games = self.walk(_season(), "corrected")
        later = _season()
        later[-1] = _game("w3", 3, "2026-09-20", "LA", "NYG", "Wembley Stadium", "Neutral")
        later.append(_game("w4", 4, "2026-09-27", "NYG", "LA", "Melbourne Cricket Ground", "Home"))
        after, _log, _games = self.walk(later, "corrected")
        for game_id in ("w1a", "w1b", "w1c", "mel"):
            self.assertEqual(before[game_id], after[game_id])

    def test_an_unknown_mode_is_refused(self):
        with self.assertRaises(ValueError):
            self.walk(_season(), "sideways")
        with self.assertRaises(ValueError):
            feature_gate.build_rows([], {}, {}, {}, {}, travel="corrected")


def _schedule_csv(rows):
    with TemporaryDirectory() as directory:
        return card.schedule_from_csv(_write(directory, rows).read_text(encoding="utf-8"))


class ScorecardTravelTests(unittest.TestCase):
    def test_the_candidate_is_off(self):
        self.assertFalse(card.TRAVEL_CANDIDATE)

    def test_schedule_keeps_venue_and_neutral_status(self):
        schedule = _schedule_csv(_season())
        by_week = {(g["week"], g["home"]): g for g in schedule}
        self.assertTrue(by_week[(2, "LAR")]["neutral"])
        self.assertEqual(by_week[(2, "LAR")]["stadium"], "Melbourne Cricket Ground")
        self.assertFalse(by_week[(1, "SF")]["neutral"])

    def test_corrected_points_use_bases_from_earlier_games_only(self):
        schedule = _schedule_csv(_season())
        melbourne = next(g for g in schedule if g["week"] == 2)
        points, reason = card.corrected_travel_points(schedule, "SF", "LAR", melbourne["date"], melbourne)
        self.assertEqual((points, reason), (0.0, "ok"))
        # Main's travel on the same game, from the published map, is the cap.
        self.assertEqual(card.travel_points(LEVIS, MCG), 1.0)
        later = next(g for g in schedule if g["week"] == 3)
        points, reason = card.corrected_travel_points(schedule, "LAR", "NYG", later["date"], later)
        self.assertEqual(reason, "ok")
        self.assertAlmostEqual(points, card.points_from_zones((METLIFE - SOFI) / 15))
        first = next(g for g in schedule if g["week"] == 1 and g["home"] == "SF")
        self.assertEqual(
            card.corrected_travel_points(schedule, "ARI", "SF", first["date"], first), (0.0, "base_unknown")
        )
        self.assertEqual(card.corrected_travel_points(schedule, "ARI", "SF", None, first), (0.0, "venue_unknown"))

    def test_points_from_zones_matches_mains_travel(self):
        for away, site in ((-122.0, -74.0), (-88.0, -80.0), (-74.0, -122.0), (LEVIS, MCG)):
            zones = (site - away) / 15.0
            old = 0.0 if abs(zones) < 1.5 else max(-1.0, min(1.0, 0.35 * zones))
            self.assertEqual(card.travel_points(away, site), old)

    def test_fold_bits_drop_the_final_team_map_for_the_candidate(self):
        model = {
            "v2": {
                "sigma": 13, "scales": {"qb": 0, "injury": 0, "rest": 0, "travel": 1, "weather": 0,
                                         "injuryTotal": 0, "qbTotal": 0},
                "teams": {"LAR": {"homeLon": MCG}},
                "walkForward": {"folds": [{
                    "trainedThrough": [2026, 1],
                    "scales": {"qb": 0, "injury": 0, "rest": 0, "travel": 1, "weather": 0,
                               "injuryTotal": 0, "qbTotal": 0},
                    "coverCalibration": {"intercept": 0, "slope": 1},
                    "totalCalibration": {"intercept": 0, "slope": 1},
                }]},
            }
        }
        self.assertEqual(card._fold_bits(model)[0][1]["lon"], {"LAR": MCG})
        self.assertEqual(card._fold_bits(model, travel_candidate=True)[0][1]["lon"], {})

    def test_margin_residual_switches_only_with_a_game(self):
        schedule = _schedule_csv(_season())
        melbourne = next(g for g in schedule if g["week"] == 2)
        bits = {"lon": {"SF": LEVIS, "LAR": MCG}, "scales": [0, 0, 0, 1], "marginCap": 4,
                "totalScales": [0, 0, 0], "totalCap": 6}
        main, _ = card._margin_residual(bits, schedule, "SF", "LAR", melbourne["date"])
        corrected, _ = card._margin_residual(
            bits, schedule, "SF", "LAR", melbourne["date"], travel_game=melbourne
        )
        self.assertEqual(main, 1.0)
        self.assertEqual(corrected, 0.0)


if __name__ == "__main__":
    unittest.main()
