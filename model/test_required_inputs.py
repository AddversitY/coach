"""Required injury, rest, and weather inputs. No downloads."""

import unittest
from datetime import date

from required_inputs import (
    BASE_SIGMA,
    MISSING_SIGMA_FACTOR,
    record_game,
    rest_days,
    travel_zones,
    uncertainty_band,
    weather_record,
)


class RequiredInputTests(unittest.TestCase):
    def test_a_blank_rest_cell_is_not_turned_into_a_normal_week(self):
        self.assertIsNone(rest_days(None))
        self.assertIsNone(rest_days(""))
        self.assertEqual(rest_days(None, date(2026, 9, 7), date(2026, 9, 14)), 7.0)

    def test_a_dome_is_neutral_and_does_not_invent_weather(self):
        record = weather_record("dome", None, None, None)
        self.assertEqual(record["status"], "neutral")
        self.assertIsNone(record["windMph"])
        self.assertIsNone(record["tempF"])
        self.assertIsNone(record["precipMm"])
        closed = weather_record("closed", 20, 10, 5)
        self.assertEqual(closed["status"], "neutral")
        self.assertIsNone(closed["windMph"])

    def test_a_missing_outdoor_forecast_is_unavailable_and_widens_the_band(self):
        record = record_game(
            game_id="g",
            home="BUF",
            away="MIA",
            roof="outdoors",
            wind=None,
            temp=40,
            precip=0,
            weather_source=None,
            home_days=7,
            away_days=7,
            zones=0.0,
            report_ready=False,
            home_points=None,
            away_points=None,
            home_qb_out=None,
            away_qb_out=None,
        )
        self.assertEqual(record["weather"]["status"], "unavailable")
        self.assertIn("wind", record["weather"]["missing"])
        self.assertEqual(record["injury"]["status"], "unavailable")
        self.assertIsNone(record["injury"]["homePoints"])
        self.assertTrue(record["uncertainty"]["flag"])
        self.assertAlmostEqual(record["uncertainty"]["sigma"], round(BASE_SIGMA * MISSING_SIGMA_FACTOR, 2))
        self.assertFalse(record["uncertainty"]["servedChanceChanged"])

    def test_a_complete_game_is_not_flagged(self):
        record = record_game(
            game_id="g",
            home="BUF",
            away="MIA",
            roof="outdoors",
            wind=12,
            temp=40,
            precip=0,
            weather_source="open-meteo-previous-day",
            home_days=7,
            away_days=10,
            zones=1.0,
            report_ready=True,
            home_points=1.2,
            away_points=0.0,
            home_qb_out=0,
            away_qb_out=1,
        )
        self.assertEqual(record["injury"]["status"], "available")
        self.assertEqual(record["rest"]["status"], "available")
        self.assertEqual(record["weather"]["status"], "available")
        self.assertFalse(record["uncertainty"]["flag"])
        self.assertEqual(record["uncertainty"]["sigma"], BASE_SIGMA)
        self.assertTrue(record["rest"]["away"]["bye"] is False)
        self.assertTrue(record["rest"]["away"]["shortWeek"] is False)

    def test_missing_travel_flags_rest_even_when_the_days_are_known(self):
        band = record_game(
            game_id="g",
            home="BUF",
            away="MIA",
            roof="dome",
            wind=None,
            temp=None,
            precip=None,
            weather_source=None,
            home_days=4,
            away_days=7,
            zones=None,
            report_ready=True,
            home_points=0,
            away_points=0,
            home_qb_out=0,
            away_qb_out=0,
        )
        self.assertEqual(band["rest"]["status"], "unavailable")
        self.assertIn("travel", band["rest"]["missing"])
        self.assertEqual(band["rest"]["home"]["days"], 4)
        self.assertTrue(band["rest"]["home"]["shortWeek"])
        self.assertEqual(band["weather"]["status"], "neutral")
        self.assertTrue(band["uncertainty"]["flag"])
        self.assertIn("rest", band["uncertainty"]["missing"])
        self.assertNotIn("weather", band["uncertainty"]["missing"])


class TravelZoneTests(unittest.TestCase):
    def test_a_domestic_trip_is_unchanged(self):
        self.assertAlmostEqual(travel_zones(-74.0, -122.0), 48.0 / 15.0)
        self.assertAlmostEqual(travel_zones(-122.0, -74.0), -48.0 / 15.0)

    def test_a_trip_across_the_date_line_goes_the_short_way(self):
        # San Francisco to Melbourne: about 92 degrees west, not 267 east.
        zones = travel_zones(144.98, -122.39)
        self.assertAlmostEqual(zones, (144.98 + 122.39 - 360.0) / 15.0)
        self.assertGreaterEqual(zones, -12.0)
        self.assertLess(zones, 12.0)

    def test_missing_longitude_is_none(self):
        self.assertIsNone(travel_zones(None, -74.0))


if __name__ == "__main__":
    unittest.main()
