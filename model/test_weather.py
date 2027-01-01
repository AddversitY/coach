"""Kickoff-hour weather lookup. No downloads."""

import unittest
from datetime import date

from weather import _at_kickoff


class KickoffWindowTest(unittest.TestCase):
    def test_hours_past_midnight_read_the_next_day(self):
        indexed = {
            "2026-12-06T23:00": (30.0, 10.0, 0.1),
            "2026-12-07T00:00": (29.0, 11.0, 0.2),
            "2026-12-07T01:00": (28.0, 12.0, 0.3),
            "2026-12-07T02:00": (27.0, 13.0, 0.4),
            # The morning of game day must not be read for a late kickoff.
            "2026-12-06T00:00": (50.0, 1.0, 9.0),
            "2026-12-06T01:00": (50.0, 1.0, 9.0),
            "2026-12-06T02:00": (50.0, 1.0, 9.0),
        }
        reading = _at_kickoff(indexed, date(2026, 12, 6), 23)
        self.assertEqual(reading.temp_f, 30.0)
        self.assertEqual(reading.wind, 10.0)
        self.assertAlmostEqual(reading.precip, 1.0)

    def test_an_afternoon_kickoff_reads_the_same_day(self):
        indexed = {f"2026-12-06T{hour:02d}:00": (40.0, 5.0, 0.5) for hour in range(13, 17)}
        reading = _at_kickoff(indexed, date(2026, 12, 6), 13)
        self.assertEqual(reading.temp_f, 40.0)
        self.assertAlmostEqual(reading.precip, 2.0)


if __name__ == "__main__":
    unittest.main()
