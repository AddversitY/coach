"""The spread replay that pairs main with the travel candidate. No downloads."""

import random
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from accuracy_replay import (
    MELBOURNE,
    _check_folds,
    _without,
    build_asof_rows,
    compare_market,
    kickoff_utc,
    travel_differences,
    verified_result,
    walk_weeks,
)
from nfl_model_v2 import V2Game, walk_forward_v2


def _row(season, week, game_id, margin=3.0, market_margin=2.5, travel=0.0, rest=0.0) -> V2Game:
    return V2Game(
        season=season,
        week=week,
        game_id=game_id,
        regular=True,
        margin=margin,
        total_points=44.0,
        market_margin=market_margin,
        market_total=44.5,
        market_cover=0.5,
        market_over=0.5,
        qb_margin=0.0,
        injury_margin=0.0,
        rest_margin=rest,
        travel_margin=travel,
        weather_total=0.0,
        injury_total=0.0,
        qb_total=0.0,
    )


def _league(seed=7):
    """Three seasons of 16 games a week, enough for main's 400-row minimum."""
    rng = random.Random(seed)
    rows = []
    for season in (2024, 2025, 2026):
        for week in range(1, 18):
            for game in range(16):
                travel = rng.choice([0.0, 0.0, 0.0, 0.6, -0.6, 1.0])
                market = rng.choice([-7.0, -3.0, 1.0, 2.5, 3.5, 6.5])
                margin = market + rng.gauss(0.0, 13.0) + 1.5 * travel
                rows.append(_row(season, week, f"{season}_{week:02d}_{game}", round(margin), market, travel))
    return rows


def _record(season, week, game_id, probability, outcome, **extra):
    base = {
        "season": season,
        "week": week,
        "gameId": game_id,
        "market": "spread",
        "line": -3.0,
        "outcome": outcome,
        "probability": probability,
        "quoteSource": "test",
        "quoteReceivedAt": None,
        "kickoff": "2026-09-13T17:00:00+00:00",
        "inputsVerified": False,
    }
    base.update(extra)
    return base


def _season_records(season, probability, n=90):
    out = []
    for index in range(n):
        outcome = 1.0 if index % 2 == 0 else 0.0
        chance = probability if outcome == 1.0 else 1.0 - probability
        out.append(_record(season, 1 + index % 17, f"{season}_{index}", chance, outcome))
    return out


class AsOfTests(unittest.TestCase):
    def test_spread_rows_use_the_home_betting_line_and_grade_pushes(self):
        rows = [
            _row(2026, 1, "cover", margin=7.0, market_margin=3.0),
            _row(2026, 1, "miss", margin=-2.0, market_margin=3.0),
            _row(2026, 1, "push", margin=3.0, market_margin=3.0),
            replace(_row(2026, 1, "unplayed"), margin=None),
        ]
        schedule = {
            "cover": {"home_spread_odds": -110, "away_spread_odds": -110, "gameday": "2026-09-13", "gametime": "13:00"},
            "miss": {"home_spread_odds": -120, "away_spread_odds": 100},
        }
        asof = build_asof_rows(rows, schedule)
        self.assertEqual(asof["cover"]["line"], -3.0)
        self.assertEqual(asof["cover"]["outcome"], 1.0)
        self.assertAlmostEqual(asof["cover"]["p"], 0.5)
        self.assertEqual(asof["cover"]["kickoff"], "2026-09-13T17:00:00+00:00")
        self.assertEqual(asof["miss"]["outcome"], 0.0)
        self.assertGreater(asof["miss"]["p"], 0.5)
        self.assertIsNone(asof["push"]["outcome"])
        self.assertFalse(asof["push"]["decided"])
        self.assertIsNone(asof["push"]["p"])
        self.assertFalse(asof["unplayed"]["decided"])
        self.assertIsNone(asof["cover"]["quoteReceivedAt"])

    def test_kickoff_needs_a_clock(self):
        self.assertIsNone(kickoff_utc({"gameday": "2026-09-13"}))


class WalkWeeksTests(unittest.TestCase):
    def test_identical_rows_tie_and_a_tie_fails(self):
        rows = _league()
        asof = build_asof_rows(rows, {})
        walked = walk_weeks(rows, list(rows), asof)
        self.assertEqual(
            [r["probability"] for r in walked["main"]], [r["probability"] for r in walked["candidate"]]
        )
        comparison = compare_market(walked["main"], walked["candidate"])
        self.assertFalse(comparison["passes"])
        self.assertEqual(comparison["kind"], "retrospective")
        self.assertEqual(comparison["releaseEvidence"], "unavailable")

    def test_candidate_refits_on_earlier_weeks_only(self):
        rows = _league()
        changed = [replace(r, travel_margin=0.0) for r in rows]
        asof = build_asof_rows(rows, {})
        walked = walk_weeks(rows, changed, asof)
        for season, week, last in walked["candidateFit"].folds:
            self.assertLess(tuple(last), (season, week))
        # Changing a later week cannot move an earlier forecast.
        later = [replace(r, margin=-40.0) if (r.season, r.week) == (2026, 10) else r for r in changed]
        again = walk_weeks(rows, later, asof)
        early = {r["gameId"]: r["probability"] for r in walked["candidate"] if (r["season"], r["week"]) <= (2026, 10)}
        for record in again["candidate"]:
            if record["gameId"] in early:
                self.assertEqual(record["probability"], early[record["gameId"]])

    def test_a_fold_that_saw_its_own_week_is_refused(self):
        fit = walk_forward_v2(_league())
        fit.folds.append((2026, 5, (2026, 5)))
        with self.assertRaises(RuntimeError):
            _check_folds(fit, "test")

    def test_travel_differences_counts_changed_games(self):
        rows = [_row(2026, 1, "a", travel=1.0), _row(2026, 1, "b", travel=0.0)]
        other = [_row(2026, 1, "a", travel=0.0), _row(2026, 1, "b", travel=0.0)]
        self.assertEqual(
            travel_differences(rows, other)["2026"],
            {"games": 2, "changed": 1, "mainNonzero": 1, "otherNonzero": 0},
        )

    def test_without_melbourne(self):
        records = [_record(2026, 1, MELBOURNE, 0.6, 1.0), _record(2026, 1, "x", 0.6, 1.0)]
        self.assertEqual([r["gameId"] for r in _without(records, {MELBOURNE})], ["x"])


class GateTests(unittest.TestCase):
    def test_better_in_both_seasons_passes(self):
        main = _season_records(2025, 0.55) + _season_records(2026, 0.55)
        candidate = _season_records(2025, 0.56) + _season_records(2026, 0.56)
        self.assertTrue(compare_market(main, candidate)["passes"])

    def test_one_bad_season_fails(self):
        main = _season_records(2025, 0.55) + _season_records(2026, 0.55)
        candidate = _season_records(2025, 0.56) + _season_records(2026, 0.54)
        self.assertFalse(compare_market(main, candidate)["passes"])

    def test_a_short_season_fails(self):
        main = _season_records(2025, 0.55) + _season_records(2026, 0.55, n=79)
        candidate = _season_records(2025, 0.56) + _season_records(2026, 0.56, n=79)
        self.assertFalse(compare_market(main, candidate)["passes"])

    def test_an_unverified_win_stays_unavailable(self):
        main = _season_records(2025, 0.55) + _season_records(2026, 0.55)
        candidate = _season_records(2025, 0.56) + _season_records(2026, 0.56)
        result = verified_result(main, candidate)
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(result["passes"])
        self.assertEqual(result["rejected"]["main:no_quote_receipt"], 180)

    def test_a_verified_win_needs_receipts_before_kickoff_on_both_sides(self):
        kickoff = datetime(2026, 9, 13, 17, tzinfo=timezone.utc)

        def stamp(records, received):
            return [
                {**r, "quoteReceivedAt": received.isoformat(), "kickoff": kickoff.isoformat(), "inputsVerified": True}
                for r in records
            ]

        main = _season_records(2025, 0.55) + _season_records(2026, 0.55)
        candidate = _season_records(2025, 0.56) + _season_records(2026, 0.56)
        early = kickoff - timedelta(hours=1)
        result = verified_result(stamp(main, early), stamp(candidate, early))
        self.assertEqual(result["status"], "verified")
        self.assertTrue(result["passes"])
        late = verified_result(stamp(main, early), stamp(candidate, kickoff))
        self.assertEqual(late["status"], "unavailable")
        self.assertIn("candidate:quote_not_before_kickoff", late["rejected"])


if __name__ == "__main__":
    unittest.main()
