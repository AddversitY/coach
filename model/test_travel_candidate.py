"""IDEA 2: corrected travel geography. No downloads.

Covers the date-line wrap, both teams' trips at a neutral site, dated home
bases (neutral and international appearances, relocations), the verified
venue alias, and that later information cannot move an earlier prediction.
"""

import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

import weather
from build_features import _lookup, _neutral, attach_longitudes, contexts_for
from nfl_model_v2 import (
    TRAVEL_CANDIDATE,
    GameContext,
    V2Game,
    assemble_v2,
    points_from_zones,
    travel_margin_points,
)
from required_inputs import (
    RELOCATIONS,
    HomeBases,
    corrected_travel,
    is_international,
    relative_travel,
    wrapped_zones,
)

LEVIS = weather.STADIUMS["Levi's Stadium"]
SOFI = weather.STADIUMS["SoFi Stadium"]
MCG = weather.STADIUMS["Melbourne Cricket Ground"]
WEMBLEY = weather.STADIUMS["Wembley Stadium"]
METLIFE = weather.STADIUMS["MetLife Stadium"]
ARROWHEAD = weather.STADIUMS["Arrowhead Stadium"]
LAMBEAU = weather.STADIUMS["Lambeau Field"]
OAKLAND = weather.STADIUMS["Oakland-Alameda County Coliseum"]
ALLEGIANT = weather.STADIUMS["Allegiant Stadium"]
BANK_OF_AMERICA = weather.STADIUMS["Bank of America Stadium"]

# The saved Melbourne game, 2026_01_SF_LA: SF away from Levi's, LA home from SoFi.
MELBOURNE_AWAY_TRIP = ((MCG[1] - LEVIS[1] + 180) % 360 - 180) / 15
MELBOURNE_HOME_TRIP = ((MCG[1] - SOFI[1] + 180) % 360 - 180) / 15


class WrappedZonesTests(unittest.TestCase):
    def test_melbourne_wraps_across_the_date_line(self):
        # Main's unwrapped number is the 17.79688 zones in CONSENSUS.md.
        self.assertAlmostEqual((MCG[1] - LEVIS[1]) / 15, 17.79688, places=5)
        away = wrapped_zones(MCG[1], LEVIS[1])
        self.assertAlmostEqual(away, -6.203120, places=5)
        self.assertLess(abs(away), 12)
        self.assertAlmostEqual(wrapped_zones(MCG[1], SOFI[1]), -6.445173, places=5)

    def test_domestic_trips_match_the_plain_difference(self):
        for site, base in ((METLIFE[1], LEVIS[1]), (LEVIS[1], METLIFE[1]), (LAMBEAU[1], ARROWHEAD[1])):
            self.assertAlmostEqual(wrapped_zones(site, base), (site - base) / 15, places=12)

    def test_wrapped_range_and_missing(self):
        self.assertEqual(wrapped_zones(0.0, 0.0), 0.0)
        self.assertAlmostEqual(wrapped_zones(180.0, 0.0), -12.0)
        self.assertAlmostEqual(wrapped_zones(-179.0, 179.0), 2 / 15)
        self.assertIsNone(wrapped_zones(None, 10.0))
        self.assertIsNone(wrapped_zones(10.0, None))
        self.assertIsNone(wrapped_zones(float("nan"), 10.0))

    def test_relative_travel_is_the_away_trip_at_the_home_stadium(self):
        self.assertAlmostEqual(
            relative_travel(METLIFE[1], LEVIS[1], METLIFE[1]), (METLIFE[1] - LEVIS[1]) / 15
        )

    def test_both_teams_travel_at_a_neutral_venue(self):
        relative = relative_travel(MCG[1], LEVIS[1], SOFI[1])
        self.assertAlmostEqual(relative, MELBOURNE_AWAY_TRIP - MELBOURNE_HOME_TRIP)
        self.assertAlmostEqual(relative, 0.242053, places=5)
        # Under the 1.5-zone threshold: no travel points, where main gave the cap.
        self.assertEqual(points_from_zones(relative), 0.0)
        self.assertEqual(travel_margin_points(LEVIS[1], MCG[1]), 1.0)
        # London: two US teams both fly east; only the difference counts.
        rel = relative_travel(WEMBLEY[1], LEVIS[1], METLIFE[1])
        self.assertAlmostEqual(rel, (METLIFE[1] - LEVIS[1]) / 15)
        self.assertIsNone(relative_travel(WEMBLEY[1], None, METLIFE[1]))
        self.assertIsNone(relative_travel(None, LEVIS[1], METLIFE[1]))

    def test_points_from_zones_keeps_mains_shape(self):
        for away in (-160.0, -122.0, -100.0, -90.0, -80.0, -74.0, 0.0, 145.0):
            for site in (-122.0, -97.0, -87.6, -80.0, -74.0, -0.3, 11.6, 145.0):
                zones = (site - away) / 15.0
                old = 0.0 if abs(zones) < 1.5 else max(-1.0, min(1.0, 0.35 * zones))
                self.assertEqual(travel_margin_points(away, site), old)
                self.assertEqual(points_from_zones(zones), old)
        self.assertEqual(points_from_zones(None), 0.0)
        self.assertEqual(points_from_zones(float("nan")), 0.0)
        self.assertEqual(points_from_zones(1.49), 0.0)
        self.assertAlmostEqual(points_from_zones(-2.0), -0.7)

    def test_candidate_is_off(self):
        self.assertIsNone(TRAVEL_CANDIDATE)


class HomeBaseTests(unittest.TestCase):
    def test_neutral_and_international_appearances_never_move_a_base(self):
        bases = HomeBases(relocations=())
        self.assertTrue(bases.observe("JAX", METLIFE, date(2025, 9, 7), False))
        self.assertFalse(bases.observe("JAX", WEMBLEY, date(2025, 10, 5), True))
        # Even a game the schedule calls a home game abroad is not a base.
        self.assertFalse(bases.observe("JAX", WEMBLEY, date(2025, 10, 12), False))
        self.assertFalse(bases.observe("JAX", METLIFE, date(2025, 10, 19), None))
        self.assertFalse(bases.observe("JAX", None, date(2025, 10, 19), False))
        self.assertFalse(bases.observe("JAX", METLIFE, None, False))
        self.assertEqual(bases.base("JAX", date(2025, 11, 1)), METLIFE[1])

    def test_a_domestic_neutral_site_is_not_a_base_either(self):
        bases = HomeBases(relocations=())
        bases.observe("BUF", weather.STADIUMS["Highmark Stadium"], date(2022, 11, 6), False)
        bases.observe("BUF", weather.STADIUMS["Ford Field"], date(2022, 11, 20), True)
        self.assertEqual(bases.base("BUF", date(2022, 11, 27)), weather.STADIUMS["Highmark Stadium"][1])

    def test_base_reads_only_entries_dated_on_or_before_the_day(self):
        bases = HomeBases(relocations=())
        self.assertIsNone(bases.base("KC", date(2025, 9, 1)))
        bases.observe("KC", ARROWHEAD, date(2025, 9, 14), False)
        self.assertIsNone(bases.base("KC", date(2025, 9, 13)))
        self.assertEqual(bases.base("KC", date(2025, 9, 14)), ARROWHEAD[1])
        self.assertIsNone(bases.base("KC", None))
        # A later home game somewhere else does not change an earlier day.
        bases.observe("KC", LAMBEAU, date(2025, 10, 1), False)
        self.assertEqual(bases.base("KC", date(2025, 9, 20)), ARROWHEAD[1])
        self.assertEqual(bases.base("KC", date(2025, 10, 2)), LAMBEAU[1])

    def test_relocation_applies_from_its_known_date(self):
        bases = HomeBases()
        bases.observe("LV", OAKLAND, date(2019, 12, 15), False)
        self.assertEqual(bases.base("LV", date(2020, 1, 21)), OAKLAND[1])
        self.assertEqual(bases.base("LV", date(2020, 1, 22)), ALLEGIANT[1])
        # Week 1 2020 was a road game; the base is already Las Vegas.
        self.assertEqual(bases.base("LV", date(2020, 9, 13)), ALLEGIANT[1])
        teams = {team for team, _day, _stadium in RELOCATIONS}
        self.assertEqual(teams, {"LAR", "LAC", "LV"})
        for _team, _day, stadium in RELOCATIONS:
            self.assertIn(stadium, weather.STADIUMS)

    def test_relocation_before_the_first_home_game_in_the_new_city(self):
        bases = HomeBases()
        bases.observe("LAR", weather.STADIUMS["Edward Jones Dome"], date(2015, 12, 17), False)
        self.assertEqual(bases.base("LAR", date(2015, 12, 31)), weather.STADIUMS["Edward Jones Dome"][1])
        self.assertEqual(
            bases.base("LAR", date(2016, 9, 12)), weather.STADIUMS["Los Angeles Memorial Coliseum"][1]
        )

    def test_international(self):
        self.assertTrue(is_international(MCG))
        self.assertTrue(is_international(WEMBLEY))
        self.assertTrue(is_international(weather.STADIUMS["Azteca Stadium"]))
        self.assertFalse(is_international(LEVIS))
        self.assertFalse(is_international(METLIFE))
        self.assertIsNone(is_international(None))

    def test_corrected_travel_reasons(self):
        self.assertEqual(corrected_travel(None, False, 1.0, 2.0), (None, "venue_unknown"))
        self.assertEqual(corrected_travel(MCG, None, 1.0, 2.0), (None, "neutral_unknown"))
        self.assertEqual(corrected_travel(MCG, True, None, SOFI[1]), (None, "base_unknown"))
        self.assertEqual(corrected_travel(MCG, True, LEVIS[1], None), (None, "base_unknown"))
        # Flagged neutral, but the recorded venue is the home team's own base.
        self.assertEqual(corrected_travel(SOFI, True, ARROWHEAD[1], SOFI[1]), (None, "venue_conflict"))
        zones, reason = corrected_travel(MCG, True, LEVIS[1], SOFI[1])
        self.assertEqual(reason, "ok")
        self.assertAlmostEqual(zones, 0.242053, places=5)
        zones, reason = corrected_travel(SOFI, False, ARROWHEAD[1], SOFI[1])
        self.assertEqual(reason, "ok")
        self.assertAlmostEqual(zones, (SOFI[1] - ARROWHEAD[1]) / 15)


class VenueAliasTests(unittest.TestCase):
    def test_banorte_maps_to_azteca_only_with_the_verified_id(self):
        azteca = weather.STADIUMS["Azteca Stadium"]
        self.assertEqual(weather.scheduled_venue("Estadio Banorte", "MEX00"), azteca)
        self.assertIsNone(weather.scheduled_venue("Estadio Banorte", "MEX01"))
        self.assertIsNone(weather.scheduled_venue("Estadio Banorte", None))
        self.assertIsNone(weather.scheduled_venue("Somewhere New", "MEX00"))
        self.assertIsNone(weather.scheduled_venue("", None))
        self.assertEqual(weather.scheduled_venue("Wembley Stadium", None), WEMBLEY)

    def test_stadiums_table_is_unchanged_for_main(self):
        # Main's weather and travel read STADIUMS; the alias must not leak there.
        self.assertNotIn("Estadio Banorte", weather.STADIUMS)


def _context(game_id, season, week, home, away, day, venue, neutral, **extra) -> GameContext:
    base = dict(
        season=season,
        week=week,
        game_id=game_id,
        home=home,
        away=away,
        regular=True,
        margin=3.0,
        total_points=44.0,
        market_margin=2.5,
        market_total=44.5,
        market_cover=0.5,
        market_over=0.5,
        home_qb_id="",
        away_qb_id="",
        home_qb_name="",
        away_qb_name="",
        home_rest=7.0,
        away_rest=7.0,
        open_roof=False,
        wind=None,
        temp_f=None,
        precip=None,
        game_lon=None if venue is None else venue[1],
        played_on=day,
        neutral=neutral,
        venue=venue,
    )
    base.update(extra)
    return GameContext(**base)


def _season():
    """SF and LAR set bases, LAR hosts SF in Melbourne, then LAR plays at NYG."""
    return [
        _context("w1a", 2026, 1, "SF", "ARI", date(2026, 9, 6), LEVIS, False),
        _context("w1b", 2026, 1, "LAR", "SEA", date(2026, 9, 6), SOFI, False),
        _context("w1c", 2026, 1, "NYG", "DAL", date(2026, 9, 6), METLIFE, False),
        _context("mel", 2026, 2, "LAR", "SF", date(2026, 9, 11), MCG, True),
        _context("w3", 2026, 3, "NYG", "LAR", date(2026, 9, 20), METLIFE, False),
    ]


def _travel(rows: list[V2Game]) -> dict[str, float]:
    return {row.game_id: row.travel_margin for row in rows}


class AssembleTravelTests(unittest.TestCase):
    def build(self, games, travel, log=None):
        rows, _ = assemble_v2(games, [], [], [], travel=travel, travel_log=log)
        return _travel(rows)

    def test_main_is_unchanged_and_ignores_the_new_fields(self):
        games = _season()
        stripped = [replace(g, played_on=None, neutral=None, venue=None) for g in games]
        self.assertEqual(self.build(games, "main"), self.build(stripped, "main"))
        main = self.build(games, "main")
        # The defects: Melbourne counted the long way, and LAR's base moved there.
        self.assertEqual(main["mel"], 1.0)
        self.assertEqual(main["w3"], travel_margin_points(MCG[1], METLIFE[1]))
        self.assertEqual(main["w3"], -1.0)

    def test_corrected_fixes_both_defects(self):
        log = {}
        corrected = self.build(_season(), "corrected", log)
        self.assertEqual(corrected["mel"], 0.0)
        self.assertEqual(log["mel"]["reason"], "ok")
        self.assertAlmostEqual(log["mel"]["zones"], 0.242053, places=5)
        # The next domestic game uses LAR's real home, not Melbourne.
        expected = (METLIFE[1] - SOFI[1]) / 15
        self.assertAlmostEqual(log["w3"]["zones"], expected)
        self.assertAlmostEqual(corrected["w3"], points_from_zones(expected))
        self.assertGreater(corrected["w3"], 0)
        # Week 1: no team had a known base yet.
        self.assertEqual(log["w1a"]["reason"], "base_unknown")
        self.assertEqual(corrected["w1a"], 0.0)

    def test_none_removes_travel(self):
        self.assertTrue(all(value == 0.0 for value in self.build(_season(), "none").values()))
        with self.assertRaises(ValueError):
            self.build(_season(), "sideways")

    def test_home_state_is_frozen_within_a_week(self):
        games = [
            _context("a", 2026, 1, "NYG", "DAL", date(2026, 9, 6), METLIFE, False),
            # Same week, later day: NYG's week-1 home game is not known yet.
            _context("b", 2026, 1, "SF", "NYG", date(2026, 9, 8), LEVIS, False),
        ]
        log = {}
        self.build(games, "corrected", log)
        self.assertEqual(log["b"]["reason"], "base_unknown")

    def test_later_venue_changes_cannot_move_earlier_predictions(self):
        games = _season()
        later = games[:-1] + [
            replace(games[-1], venue=WEMBLEY, neutral=True, game_lon=WEMBLEY[1]),
            _context("w4", 2026, 4, "LAR", "NYG", date(2026, 9, 27), MCG, False),
        ]
        before = self.build(games, "corrected")
        after = self.build(later, "corrected")
        for game_id in ("w1a", "w1b", "w1c", "mel"):
            self.assertEqual(before[game_id], after[game_id])
        # A later result also cannot change anything.
        changed = [replace(g, margin=-30.0) if g.game_id == "w3" else g for g in games]
        self.assertEqual(self.build(changed, "corrected"), before)

    def test_unplayed_games_do_not_confirm_a_base(self):
        games = [
            _context("a", 2026, 1, "NYG", "DAL", date(2026, 9, 6), METLIFE, False, margin=None, total_points=None),
            _context("b", 2026, 2, "SF", "NYG", date(2026, 9, 13), LEVIS, False),
        ]
        log = {}
        self.build(games, "corrected", log)
        self.assertEqual(log["b"]["reason"], "base_unknown")

    def test_missing_coordinates_are_unavailable_not_invented(self):
        games = _season()
        games[-1] = replace(games[-1], venue=None, game_lon=None)
        log = {}
        corrected = self.build(games, "corrected", log)
        self.assertEqual(log["w3"]["reason"], "venue_unknown")
        self.assertIsNone(log["w3"]["zones"])
        self.assertEqual(corrected["w3"], 0.0)

    def test_relocation_reaches_assemble(self):
        games = [
            _context("o", 2019, 15, "LV", "DEN", date(2019, 12, 15), OAKLAND, False),
            _context("c", 2020, 1, "CAR", "LV", date(2020, 9, 13), BANK_OF_AMERICA, False),
            _context("c0", 2019, 16, "CAR", "SEA", date(2019, 12, 22), BANK_OF_AMERICA, False),
        ]
        log = {}
        self.build(games, "corrected", log)
        self.assertAlmostEqual(log["c"]["zones"], (BANK_OF_AMERICA[1] - ALLEGIANT[1]) / 15)

    def test_live_base_ignores_the_neutral_site(self):
        _rows, live = assemble_v2(_season(), [], [], [], travel="corrected")
        self.assertEqual(live.teams["LAR"].home_lon, SOFI[1])
        # Main's defect: the neutral-site game overwrote LAR's home longitude.
        _rows, main_live = assemble_v2(_season(), [], [], [], travel="main")
        self.assertEqual(main_live.teams["LAR"].home_lon, MCG[1])


class BuildFeaturesTests(unittest.TestCase):
    def schedule(self):
        return pd.DataFrame(
            [
                {
                    "game_id": "2026_01_SF_LA",
                    "season": 2026,
                    "week": 1,
                    "game_type": "REG",
                    "gameday": "2026-09-11",
                    "gametime": "05:35",
                    "home_team": "LA",
                    "away_team": "SF",
                    "home_score": 20.0,
                    "location": "Neutral",
                    "stadium": "Melbourne Cricket Ground",
                    "stadium_id": "MEL00",
                    "roof": "dome",
                    "played_on": date(2026, 9, 11),
                },
                {
                    "game_id": "2026_11_MIN_SF",
                    "season": 2026,
                    "week": 11,
                    "game_type": "REG",
                    "gameday": "2026-11-22",
                    "gametime": "16:25",
                    "home_team": "SF",
                    "away_team": "MIN",
                    "home_score": float("nan"),
                    "location": "Neutral",
                    "stadium": "Estadio Banorte",
                    "stadium_id": "MEX00",
                    "roof": "outdoors",
                    "played_on": date(2026, 11, 22),
                },
            ]
        )

    def test_neutral_flag(self):
        self.assertTrue(_neutral("Neutral"))
        self.assertFalse(_neutral("Home"))
        self.assertIsNone(_neutral(None))
        self.assertIsNone(_neutral(float("nan")))
        self.assertIsNone(_neutral("Away"))

    def test_lookup_keeps_venue_and_neutral_status(self):
        extra = _lookup(self.schedule())
        self.assertTrue(extra["2026_01_SF_LA"]["neutral"])
        self.assertEqual(extra["2026_01_SF_LA"]["stadium_id"], "MEL00")
        self.assertEqual(extra["2026_11_MIN_SF"]["stadium"], "Estadio Banorte")

    def test_contexts_carry_the_scheduled_venue_through_attach_longitudes(self):
        from nfl_model import ScheduleGame

        extra = _lookup(self.schedule())
        game = ScheduleGame(
            season=2026, week=1, played_on=date(2026, 9, 11), game_id="2026_01_SF_LA",
            home="LAR", away="SF", home_score=20.0, away_score=17.0, spread_line=3.0,
            total_line=44.0, home_rest=7.0, away_rest=7.0, regular=True, home_out=0.0, away_out=0.0,
        )
        contexts = contexts_for([game], extra, {})
        self.assertEqual(contexts[0].venue, MCG)
        self.assertTrue(contexts[0].neutral)
        self.assertEqual(contexts[0].played_on, date(2026, 9, 11))
        with TemporaryDirectory() as directory:
            # An empty geocode file means "looked up, not found": nothing is downloaded.
            (Path(directory) / "geocode_estadio-banorte.json").write_text("", encoding="utf-8")
            with patch.object(weather, "_request", side_effect=AssertionError("no downloads")):
                attached = attach_longitudes(contexts, extra, Path(directory))
        self.assertEqual(attached[0].venue, MCG)
        self.assertTrue(attached[0].neutral)
        self.assertEqual(attached[0].game_lon, MCG[1])


if __name__ == "__main__":
    unittest.main()
