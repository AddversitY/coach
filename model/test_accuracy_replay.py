"""IDEA 1 totals candidates: market-preserving fallback and forecast weather.

Research only. These tests pin the variant math, the week-by-week fits, the
pairing with main, and the timing checks on forecast receipts.
"""

import json
import math
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

import accuracy_replay as replay
import nfl_model_v2 as v2
from build_features import forecast_total_asof
from gate_math import logit, sigmoid
from nfl_model_v2 import (
    TOTAL_CANDIDATE,
    V2Game,
    fit_forecast_weather,
    no_vig_probability,
    over_probability_asof,
    walk_forward_v2,
    weather_total_points,
)
from weather import STADIUMS

LAMBEAU = STADIUMS["Lambeau Field"]


def synthetic_rows(seed=7, seasons=(2022, 2023, 2024, 2025, 2026), weeks=17, per_week=8):
    """Games on half-point totals (no pushes). Every fourth game has no total nudge."""
    rng = np.random.default_rng(seed)
    rows, schedule = [], {}
    for season in seasons:
        for week in range(1, weeks + 1):
            for index in range(per_week):
                game_id = f"{season}_{week:02d}_G{index}"
                line = 44.5 + float(rng.integers(-6, 7))
                quiet = index % 4 == 0
                weather = 0.0 if quiet else -float(rng.uniform(0, 3))
                injury = 0.0 if quiet else -float(rng.uniform(0, 1))
                total = line + weather + float(rng.normal(0, 10))
                total = math.floor(total) if total != line else total + 1
                over_odds = float(rng.choice([-120, -110, -105, 100, 105]))
                under_odds = -110.0 if over_odds != 100 else -120.0
                rows.append(
                    V2Game(
                        season=season,
                        week=week,
                        game_id=game_id,
                        regular=True,
                        margin=float(rng.normal(0, 13)),
                        total_points=float(total),
                        market_margin=float(rng.normal(0, 5)),
                        market_total=line,
                        market_cover=0.5,
                        market_over=float(no_vig_probability(over_odds, under_odds)),
                        qb_margin=0.0,
                        injury_margin=0.0,
                        rest_margin=0.0,
                        travel_margin=0.0,
                        weather_total=weather,
                        injury_total=injury,
                        qb_total=0.0,
                    )
                )
                schedule[game_id] = {
                    "over_odds": over_odds,
                    "under_odds": under_odds,
                    "gameday": f"{season}-10-01",
                    "gametime": "13:00",
                }
    return rows, schedule


def with_forecasts(rows, asof, seed=3):
    rng = np.random.default_rng(seed)
    for row in rows:
        x = 0.0 if rng.random() < 0.3 else -float(rng.uniform(0, 4))
        asof[row.game_id]["forecast"] = {"x": x}
    return asof


class OverProbabilityAsofTests(unittest.TestCase):
    def test_both_variants_are_off_in_live_predictions(self):
        self.assertIsNone(TOTAL_CANDIDATE)
        self.assertIsNone(v2.TOTAL_CANDIDATE)

    def test_a_missing_or_broken_price_is_unavailable_not_half(self):
        for over, under in ((None, -110), (-110, None), (-110, 50), ("x", -110), (float("nan"), -110)):
            for variant in v2.TOTAL_VARIANTS:
                with self.subTest(over=over, under=under, variant=variant):
                    self.assertEqual(
                        over_probability_asof(over, under, variant=variant, main_probability=0.5, adjustments=[0, 0, 0]),
                        (None, "price_unavailable"),
                    )

    def test_zero_adjustment_returns_the_no_vig_chance_exactly(self):
        p = no_vig_probability(-125, 105)
        chance, reason = over_probability_asof(
            -125, 105, variant="fallback", main_probability=0.61, adjustments=[0.0, -0.0, 0.0]
        )
        self.assertEqual(chance, p)
        self.assertEqual(reason, "zero_adjustment")

    def test_an_unavailable_input_is_counted_apart_from_a_measured_zero(self):
        p = no_vig_probability(-110, -110)
        self.assertEqual(
            over_probability_asof(-110, -110, variant="fallback", main_probability=0.6,
                                  adjustments=[0.0, 0.0, 0.0], unavailable=["weather"]),
            (p, "zero_with_unavailable_inputs"),
        )

    def test_a_nonzero_adjustment_keeps_mains_chance(self):
        self.assertEqual(
            over_probability_asof(-110, -110, variant="fallback", main_probability=0.4321,
                                  adjustments=[-0.3, 0.0, 0.0]),
            (0.4321, "main"),
        )
        # Nudges that cancel still sum to zero: nothing moves the total.
        self.assertEqual(
            over_probability_asof(-110, -110, variant="fallback", main_probability=0.4321,
                                  adjustments=[-0.5, 0.25, 0.25])[1],
            "zero_adjustment",
        )

    def test_weather_returns_p_without_a_forecast_a_zero_input_or_a_fit(self):
        p = no_vig_probability(-115, -105)
        fit = {"beta": 0.2, "sd": 1.5}
        self.assertEqual(over_probability_asof(-115, -105, variant="forecast_weather", weather_x=None, weather_fit=fit),
                         (p, "weather_unavailable"))
        self.assertEqual(over_probability_asof(-115, -105, variant="forecast_weather", weather_x=0.0, weather_fit=fit),
                         (p, "zero_weather"))
        self.assertEqual(over_probability_asof(-115, -105, variant="forecast_weather", weather_x=-2.0, weather_fit=None),
                         (p, "no_fit"))
        self.assertEqual(
            over_probability_asof(-115, -105, variant="forecast_weather", weather_x=-2.0,
                                  weather_fit={"beta": float("nan"), "sd": 1.0}),
            (p, "no_fit"),
        )

    def test_weather_moves_the_log_odds_by_beta_times_scaled_x(self):
        p = no_vig_probability(-115, -105)
        chance, reason = over_probability_asof(
            -115, -105, variant="forecast_weather", weather_x=-2.0, weather_fit={"beta": 0.3, "sd": 1.5}
        )
        self.assertEqual(reason, "weather")
        self.assertAlmostEqual(chance, float(sigmoid(logit(p) + 0.3 * -2.0 / 1.5)), places=12)
        self.assertLess(chance, p)

    def test_unknown_variant_raises(self):
        with self.assertRaises(ValueError):
            over_probability_asof(-110, -110, variant="all_add_ons")


class ForecastWeatherFitTests(unittest.TestCase):
    def test_fewer_than_min_train_rows_gives_no_fit(self):
        self.assertIsNone(fit_forecast_weather([1, 0] * 59, [0.5] * 118, [-1.0, 0.0] * 59))
        self.assertIsNotNone(fit_forecast_weather([1, 0] * 60, [0.5] * 120, [-1.0, 0.0] * 60))

    def test_a_constant_input_has_no_scale_and_no_fit(self):
        self.assertIsNone(fit_forecast_weather([1, 0] * 100, [0.5] * 200, [0.0] * 200))

    def test_unders_in_bad_weather_give_a_positive_coefficient(self):
        rng = np.random.default_rng(1)
        x = -rng.uniform(0, 4, size=600)
        truth = sigmoid(0.4 * x)
        y = (rng.random(600) < truth).astype(float)
        fit = fit_forecast_weather(y, [0.5] * 600, x)
        self.assertGreater(fit["beta"], 0)
        self.assertAlmostEqual(fit["sd"], float(np.std(x)))
        self.assertEqual(fit["n"], 600)


class WalkWeeksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.schedule = synthetic_rows()
        cls.main = walk_forward_v2(cls.rows)

    def asof(self):
        return replay.build_asof_rows(self.rows, self.schedule, out_weeks=set(), contexts={})

    def test_main_side_is_walk_forward_v2_unchanged(self):
        out = replay.walk_weeks(self.rows, self.asof(), "fallback", main_result=self.main)
        expected = [g for g in self.main.game_predictions if g.market == "total"]
        self.assertEqual(len(out["main"]), len(expected))
        for record, g in zip(out["main"], expected):
            self.assertEqual((record["gameId"], record["probability"], record["line"]),
                             (g.game_id, g.probability, g.line))

    def test_fallback_serves_p_only_where_mains_nudges_sum_to_zero(self):
        asof = self.asof()
        out = replay.walk_weeks(self.rows, asof, "fallback", main_result=self.main)
        main = {record["gameId"]: record["probability"] for record in out["main"]}
        zero = 0
        for record in out["candidate"]:
            row = asof[record["gameId"]]
            if record["reason"].startswith("zero"):
                zero += 1
                self.assertEqual(record["probability"], row["p"])
            else:
                self.assertEqual(record["reason"], "main")
                self.assertEqual(record["probability"], main[record["gameId"]])
        self.assertGreater(zero, 0)
        # contexts={} means nothing could be checked, so every zero is counted as one with missing inputs.
        counted = sum(counts.get("zero_with_unavailable_inputs", 0) for counts in out["reasons"].values())
        self.assertEqual(counted, zero)

    def test_weather_fits_only_on_earlier_weeks(self):
        asof = with_forecasts(self.rows, self.asof())
        out = replay.walk_weeks(self.rows, asof, "forecast_weather", main_result=self.main, min_train=40)
        self.assertTrue(out["folds"])
        for fold in out["folds"]:
            if fold["maxTrainKey"] is not None:
                self.assertLess(tuple(fold["maxTrainKey"]), tuple(fold["testKey"]))
        self.assertTrue(any(record["reason"] == "weather" for record in out["candidate"]))

    def test_changing_later_forecasts_and_results_leaves_earlier_weeks_unchanged(self):
        asof = with_forecasts(self.rows, self.asof())
        before = replay.walk_weeks(self.rows, asof, "forecast_weather", main_result=self.main, min_train=40)
        changed = json.loads(json.dumps(asof))
        for row in changed.values():
            if (row["season"], row["week"]) >= (2026, 5):
                row["forecast"] = {"x": -9.0}
                if row["decided"]:
                    row["outcome"] = 1.0 - row["outcome"]
        after = replay.walk_weeks(self.rows, changed, "forecast_weather", main_result=self.main, min_train=40)
        early = lambda out: [(r["gameId"], r["probability"]) for r in out["candidate"]
                             if (r["season"], r["week"]) < (2026, 5)]
        self.assertEqual(early(before), early(after))
        self.assertNotEqual(before["candidate"], after["candidate"])

    def test_a_missing_price_leaves_the_candidate_unmatched(self):
        schedule = dict(self.schedule)
        target = next(g.game_id for g in self.main.game_predictions if g.market == "total" and g.season == 2025)
        schedule[target] = {**schedule[target], "over_odds": None}
        asof = replay.build_asof_rows(self.rows, schedule)
        self.assertIsNone(asof[target]["p"])
        out = replay.walk_weeks(self.rows, asof, "fallback", main_result=self.main)
        self.assertNotIn(target, {record["gameId"] for record in out["candidate"]})
        self.assertEqual(out["reasons"]["2025"]["price_unavailable"], 1)
        comparison = replay.compare_market(out["main"], out["candidate"])
        self.assertEqual(comparison["blocks"]["2025"]["unmatched"], 1)


class CompareMarketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.schedule = synthetic_rows()
        cls.out = replay.walk_weeks(cls.rows, replay.build_asof_rows(cls.rows, cls.schedule), "fallback")

    def test_a_tie_with_main_fails_the_gate(self):
        comparison = replay.compare_market(self.out["main"], self.out["main"])
        self.assertFalse(comparison["passes"])
        self.assertEqual(comparison["releaseEvidence"], "unavailable")

    def test_a_candidate_closer_to_every_result_passes_and_the_reverse_fails(self):
        better = [
            {**record, "probability": record["probability"] + 0.01 * (1 if record["outcome"] == 1.0 else -1)}
            for record in self.out["main"]
            if record["outcome"] is not None
        ]
        self.assertTrue(replay.compare_market(self.out["main"], better)["passes"])
        self.assertFalse(replay.compare_market(better, self.out["main"])["passes"])

    def test_one_short_season_fails(self):
        better = [
            {**record, "probability": record["probability"] + 0.01 * (1 if record["outcome"] == 1.0 else -1)}
            for record in self.out["main"]
            if record["outcome"] is not None and (record["season"] != 2026 or record["week"] <= 5)
        ]
        comparison = replay.compare_market(self.out["main"], better)
        self.assertLess(comparison["blocks"]["2026"]["n"], 80)
        self.assertFalse(comparison["passes"])


class VerifiedResultTests(unittest.TestCase):
    def records(self, shift=0.0, received="2025-10-05T16:00:00+00:00", inputs=("2025-10-05T15:00:00+00:00",)):
        out = []
        for season in (2025, 2026):
            for index in range(90):
                outcome = float(index % 2)
                out.append({
                    "season": season, "week": 1 + index // 10, "gameId": f"{season}_{index}",
                    "market": "total", "line": 44.5, "outcome": outcome,
                    "probability": 0.5 + (shift if outcome else -shift),
                    "quoteReceivedAt": received, "kickoff": "2025-10-05T17:00:00+00:00",
                    "inputsVerified": True, "inputsAvailableAt": list(inputs),
                })
        return out

    def test_retrospective_records_are_unavailable_even_when_the_numbers_win(self):
        main = [{**record, "quoteReceivedAt": None, "inputsVerified": False} for record in self.records()]
        candidate = [{**record, "quoteReceivedAt": None, "inputsVerified": False} for record in self.records(0.05)]
        self.assertTrue(replay.compare_market(main, candidate)["passes"])
        result = replay.verified_result(main, candidate)
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(result["passes"])
        self.assertEqual(result["rejected"]["main:no_quote_receipt"], 180)

    def test_verified_pregame_pairs_run_the_gate(self):
        result = replay.verified_result(self.records(), self.records(0.05))
        self.assertEqual(result["status"], "verified")
        self.assertTrue(result["passes"])

    def test_an_input_after_the_cutoff_or_a_quote_at_kickoff_is_rejected(self):
        late = self.records(0.05, inputs=("2025-10-05T16:30:00+00:00",))
        result = replay.verified_result(self.records(), late)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["rejected"]["candidate:input_after_cutoff"], 180)
        at_kickoff = self.records(0.05, received="2025-10-05T17:00:00+00:00")
        result = replay.verified_result(self.records(), at_kickoff)
        self.assertEqual(result["rejected"]["candidate:quote_not_before_kickoff"], 180)


def provider(times, wind, temp, precip, fetched):
    return {
        "latitude": LAMBEAU[0], "longitude": LAMBEAU[1], "utc_offset_seconds": 0,
        "hourly": {
            "time": times,
            "wind_speed_10m_previous_day1": wind,
            "temperature_2m_previous_day1": temp,
            "rain_previous_day1": precip,
            "showers_previous_day1": [0.0] * len(times),
            "snowfall_previous_day1": [0.0] * len(times),
            "precipitation_previous_day1": precip,
        },
        "fetchedAt": fetched,
    }


# Lambeau, 1:00 PM Eastern on Dec 7 2025 is 18:00 UTC.
TIMES = ["2025-12-07T18:00", "2025-12-07T19:00", "2025-12-07T20:00", "2025-12-07T21:00", "2025-12-07T22:00"]
KICKOFF = datetime(2025, 12, 7, 18, tzinfo=timezone.utc)


def game(game_id="2025_14_CHI_GB", roof="outdoors", stadium="Lambeau Field"):
    return {"game_id": game_id, "gameday": "2025-12-07", "gametime": "13:00", "stadium": stadium, "roof": roof}


class ForecastTotalAsofTests(unittest.TestCase):
    def store(self, root, *payloads):
        folder = Path(root) / "forecast-receipts" / f"{LAMBEAU[0]:.4f}_{LAMBEAU[1]:.4f}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "2025-12-07_2025-12-07.json").write_text(json.dumps(list(payloads)))

    def test_a_receipt_in_hand_by_the_cutoff_gives_weather_points(self):
        with TemporaryDirectory() as root:
            self.store(root, provider(TIMES, [20] * 5, [30] * 5, [0.5, 0.5, 0.5, 0.5, 0.5], "2025-12-06T12:00:00+00:00"))
            found = forecast_total_asof([game()], Path(root), {"2025_14_CHI_GB": KICKOFF - timedelta(hours=2)})
        reading = found["2025_14_CHI_GB"]
        self.assertEqual((reading["wind"], reading["temp"], reading["precip"]), (20, 30, 2.0))
        self.assertAlmostEqual(reading["x"], weather_total_points(20, 30, 2.0, True))
        self.assertEqual(reading["cutoffHours"], 2.0)
        self.assertTrue(all(lead >= 2.0 for lead in reading["leadHours"].values()))

    def test_a_receipt_after_the_cutoff_is_never_read(self):
        with TemporaryDirectory() as root:
            self.store(root, provider(TIMES, [20] * 5, [30] * 5, [0.5] * 5, "2025-12-07T17:00:00+00:00"))
            found = forecast_total_asof([game()], Path(root), {"2025_14_CHI_GB": KICKOFF - timedelta(hours=2)})
        self.assertEqual(found, {})

    def test_a_later_receipt_does_not_change_an_earlier_prediction(self):
        early = provider(TIMES, [20] * 5, [30] * 5, [0.5] * 5, "2025-12-06T12:00:00+00:00")
        late = provider(TIMES, [40] * 5, [10] * 5, [9.0] * 5, "2025-12-07T17:30:00+00:00")
        cutoff = {"2025_14_CHI_GB": KICKOFF - timedelta(hours=2)}
        with TemporaryDirectory() as root:
            self.store(root, early)
            first = forecast_total_asof([game()], Path(root), cutoff)
            self.store(root, early, late)
            second = forecast_total_asof([game()], Path(root), cutoff)
        self.assertEqual(first, second)

    def test_incomplete_precipitation_is_rejected(self):
        with TemporaryDirectory() as root:
            self.store(root, provider(TIMES, [20] * 5, [30] * 5, [0.5, 0.5, None, 0.5, 0.5], "2025-12-06T12:00:00+00:00"))
            found = forecast_total_asof([game()], Path(root), {"2025_14_CHI_GB": KICKOFF - timedelta(hours=2)})
        self.assertEqual(found, {})

    def test_a_dome_an_undecided_roof_or_no_cutoff_gives_nothing(self):
        cutoff = KICKOFF - timedelta(hours=2)
        with TemporaryDirectory() as root:
            self.store(root, provider(TIMES, [20] * 5, [30] * 5, [0.5] * 5, "2025-12-06T12:00:00+00:00"))
            self.assertEqual(forecast_total_asof([game(roof="dome")], Path(root), {"2025_14_CHI_GB": cutoff}), {})
            # nflverse "open" is recorded after the fact; no saved decision means unknown.
            self.assertEqual(forecast_total_asof([game(roof="open")], Path(root), {"2025_14_CHI_GB": cutoff}), {})
            self.assertEqual(forecast_total_asof([game()], Path(root), {}), {})
            self.assertEqual(forecast_total_asof([game()], Path(root), {"2025_14_CHI_GB": KICKOFF}), {})
            naive = datetime(2025, 12, 7, 16)
            self.assertEqual(forecast_total_asof([game()], Path(root), {"2025_14_CHI_GB": naive}), {})

    def test_nothing_is_downloaded(self):
        import wind_forecast

        original = wind_forecast._fetch
        wind_forecast._fetch = lambda *args, **kwargs: self.fail("forecast_total_asof downloaded")
        try:
            with TemporaryDirectory() as root:
                future = {"game_id": "x", "gameday": (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat(),
                          "gametime": "13:00", "stadium": "Lambeau Field", "roof": "outdoors"}
                forecast_total_asof([future], Path(root), {"x": datetime.now(timezone.utc)})
        finally:
            wind_forecast._fetch = original


if __name__ == "__main__":
    unittest.main()
