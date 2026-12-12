"""Game-by-game pairing of version 1 and version 2. No downloads."""

import json
import math
import random
import unittest
from dataclasses import replace
from datetime import date

from gate_math import beats_main_each_season
from nfl_model import GamePrediction, RatedGame, walk_forward
from nfl_model_v2 import V2Game, walk_forward_v2
from paired_scores import (
    gate_blocks,
    pair_predictions,
    paired_comparison,
    paired_report,
    release_evidence,
    report_json,
    week_bootstrap,
)


def _p(game_id, probability=0.5, *, season=2025, week=1, market="spread", line=-3.0, outcome=1.0):
    return GamePrediction(
        season=season,
        week=week,
        game_id=game_id,
        market=market,
        line=line,
        outcome=outcome,
        probability=probability,
    )


def _season(season, weeks=10, per_week=10, seed=0, push_every=0):
    """Synthetic forecasts: several games in every week, some pushes."""
    rng = random.Random(seed)
    rows = []
    for week in range(1, weeks + 1):
        for index in range(per_week):
            push = push_every and index % push_every == 0
            rows.append(
                _p(
                    f"{season}_{week:02d}_{index}",
                    round(rng.uniform(0.3, 0.7), 6),
                    season=season,
                    week=week,
                    line=-float(index % 7),
                    outcome=None if push else float(rng.random() < 0.5),
                )
            )
    return rows


class PairingTest(unittest.TestCase):
    def test_equal_counts_with_different_games_pair_only_the_shared_games(self):
        main = [_p("A", 0.6), _p("B", 0.4), _p("C", 0.55)]
        candidate = [_p("A", 0.7), _p("B", 0.3), _p("D", 0.5)]
        self.assertEqual(len(main), len(candidate))
        paired = pair_predictions(main, candidate)
        self.assertEqual([row["gameId"] for row in paired["pairs"]], ["A", "B"])
        self.assertEqual(
            [(row["gameId"], row["side"]) for row in paired["unmatched"]],
            [("C", "main"), ("D", "candidate")],
        )
        self.assertEqual(paired["excluded"], [])
        a = paired["pairs"][0]
        self.assertEqual((a["main"], a["candidate"], a["outcome"], a["line"]), (0.6, 0.7, 1.0, -3.0))

    def test_same_id_in_another_week_or_market_is_not_the_same_forecast(self):
        main = [_p("G", week=1), _p("G", market="total", line=44.5)]
        candidate = [_p("G", week=2), _p("G", market="total", line=44.5)]
        paired = pair_predictions(main, candidate)
        self.assertEqual([(r["market"], r["week"]) for r in paired["pairs"]], [("total", 1)])
        self.assertEqual(
            sorted((r["week"], r["side"]) for r in paired["unmatched"]),
            [(1, "main"), (2, "candidate")],
        )

    def test_pushes_are_counted_and_never_scored(self):
        main = [_p("A", 0.6), _p("P", 0.9, outcome=None)]
        candidate = [_p("A", 0.6), _p("P", 0.1, outcome=None)]
        paired = pair_predictions(main, candidate)
        self.assertEqual([r["gameId"] for r in paired["pairs"]], ["A"])
        self.assertEqual([r["gameId"] for r in paired["pushes"]], ["P"])
        report = paired_report(main, candidate)
        block = report["markets"]["spread"]["seasons"]["2025"]
        self.assertEqual((block["n"], block["pushes"]), (1, 1))
        self.assertEqual(report["pushes"], 1)
        self.assertEqual(block["difference"]["brier"], 0.0)

    def test_invalid_rows_are_excluded_with_a_reason(self):
        main = [
            _p("ok", 0.6),
            _p("line", 0.6, line=-3.0),
            _p("result", 0.6, outcome=1.0),
            _p("pushdiff", 0.6, outcome=None),
            _p("nan", float("nan")),
            _p("dup", 0.5),
            _p("dup", 0.6),
            _p("", 0.5),
            _p("wide", 1.5),
            _p("nolin", 0.5, line=float("nan")),
            _p("odd", 0.5, outcome=0.5),
            _p("mkt", 0.5, market="moneyline"),
        ]
        candidate = [
            _p("ok", 0.6),
            _p("line", 0.6, line=-3.5),
            _p("result", 0.6, outcome=0.0),
            _p("pushdiff", 0.6, outcome=0.0),
            _p("nan", 0.5),
            _p("dup", 0.5),
            _p("wide", 0.5),
            _p("nolin", 0.5),
            _p("odd", 0.5),
        ]
        paired = pair_predictions(main, candidate)
        self.assertEqual([r["gameId"] for r in paired["pairs"]], ["ok"])
        self.assertEqual(paired["unmatched"], [])
        reasons = sorted((r["gameId"], r["side"], r["reason"]) for r in paired["excluded"])
        self.assertEqual(
            reasons,
            [
                ("", "main", "missing_game_id"),
                ("dup", "candidate", "partner_excluded"),
                ("dup", "main", "duplicate"),
                ("line", "both", "line_mismatch"),
                ("mkt", "main", "unknown_market"),
                ("nan", "candidate", "partner_excluded"),
                ("nan", "main", "bad_probability"),
                ("nolin", "candidate", "partner_excluded"),
                ("nolin", "main", "missing_line"),
                ("odd", "candidate", "partner_excluded"),
                ("odd", "main", "bad_outcome"),
                ("pushdiff", "both", "outcome_mismatch"),
                ("result", "both", "outcome_mismatch"),
                ("wide", "candidate", "partner_excluded"),
                ("wide", "main", "bad_probability"),
            ],
        )

    def test_a_row_with_no_outcome_field_is_excluded_not_a_push(self):
        class NoOutcome:
            season, week, game_id, market, line, probability = 2025, 1, "G", "spread", -3.0, 0.6

        for main, candidate, side in (
            ([NoOutcome()], [_p("G", 0.6)], "main"),
            ([_p("G", 0.6)], [NoOutcome()], "candidate"),
        ):
            paired = pair_predictions(main + [_p("ok")], candidate + [_p("ok")])
            self.assertEqual([r["gameId"] for r in paired["pairs"]], ["ok"])
            self.assertEqual(paired["pushes"], [])
            self.assertIn(
                ("G", side, "missing_outcome"),
                [(r["gameId"], r["side"], r["reason"]) for r in paired["excluded"]],
            )
            report = paired_report(main, candidate)
            self.assertEqual(report["pushes"], 0)
            # Two entries (the reason and partner_excluded), one game-market pair.
            self.assertEqual(len(report["excluded"]), 2)
            self.assertEqual(report["markets"]["spread"]["seasons"]["2025"]["excluded"], 1)
            self.assertEqual(report["excludedPairs"], 1)
        # An explicit None is still a push.
        self.assertEqual(len(pair_predictions([_p("P", outcome=None)], [_p("P", outcome=None)])["pushes"]), 1)

    def test_fractional_week_is_refused_not_truncated(self):
        # int(1.9) is 1, which would pair this with the real week 1 game.
        paired = pair_predictions([_p("G", week=1)], [_p("G", week=1.9)])
        self.assertEqual(paired["pairs"], [])
        self.assertEqual(
            [(r["side"], r["reason"], r["week"]) for r in paired["excluded"]],
            [("candidate", "bad_week", None)],
        )
        self.assertEqual([(r["side"], r["week"]) for r in paired["unmatched"]], [("main", 1)])

    def test_broken_season_and_week_keys_are_excluded_without_crashing(self):
        broken = [
            _p("inf_week", week=float("inf")),
            _p("nan_week", week=float("nan")),
            _p("zero_week", week=0),
            _p("text_week", week="1"),
            _p("bool_week", week=True),
            _p("neg_season", season=-2025),
            _p("inf_season", season=float("-inf")),
            _p("frac_season", season=2025.5),
        ]
        good = [replace(row, season=2025, week=1) for row in broken]
        paired = pair_predictions(broken, good)
        self.assertEqual(paired["pairs"], [])
        reasons = sorted((r["gameId"], r["reason"]) for r in paired["excluded"] if r["side"] == "main")
        self.assertEqual(
            reasons,
            [
                ("bool_week", "bad_week"),
                ("frac_season", "bad_season"),
                ("inf_season", "bad_season"),
                ("inf_week", "bad_week"),
                ("nan_week", "bad_week"),
                ("neg_season", "bad_season"),
                ("text_week", "bad_week"),
                ("zero_week", "bad_week"),
            ],
        )
        # The full report, bootstrap included, still runs and stays strict JSON.
        report = paired_report(broken + _season(2025, seed=2), good + _season(2025, seed=2))
        self.assertEqual(report["markets"]["spread"]["seasons"]["2025"]["status"], "scored")
        json.dumps(report_json(report), allow_nan=False)
        # A whole-number float is the same week.
        self.assertEqual(len(pair_predictions([_p("G", week=3.0)], [_p("G", week=3)])["pairs"]), 1)


class MalformedInputTest(unittest.TestCase):
    """Each broken or mismatched pair is left out of the sample and of both scores."""

    CASES = (
        # (name, main override, candidate override, side, reason)
        ("near_line", {}, {"line": -3.0 + 5e-7}, "both", "line_mismatch"),
        ("near_total", {"market": "total", "line": 44.5}, {"market": "total", "line": 44.5 - 1e-9},
         "both", "line_mismatch"),
        ("bool_prob_main", {"probability": True}, {}, "main", "bad_probability"),
        ("bool_prob_cand", {}, {"probability": False}, "candidate", "bad_probability"),
        ("bool_line", {"line": False}, {"line": 0.0}, "main", "missing_line"),
        ("bool_outcome", {}, {"outcome": True}, "candidate", "bad_outcome"),
        ("week_99", {"week": 99}, {"week": 99}, "main", "bad_week"),
        ("week_23", {"week": 23}, {}, "main", "bad_week"),
    )

    def _clean(self):
        # Two weeks of good games in both markets, so every block is scored.
        rows = []
        for week in (1, 2):
            for index, (p, outcome) in enumerate(((0.6, 1.0), (0.35, 0.0), (0.55, 0.0))):
                rows.append(_p(f"s{week}{index}", p, week=week, outcome=outcome))
                rows.append(_p(f"t{week}{index}", p, week=week, market="total", line=44.5, outcome=outcome))
        return rows

    def test_each_case_is_excluded_from_the_sample_and_both_scores(self):
        clean_main = self._clean()
        clean_candidate = [replace(row, probability=round(1.0 - row.probability, 6)) for row in clean_main]
        baseline = paired_report(clean_main, clean_candidate)
        for name, main_change, candidate_change, side, reason in self.CASES:
            with self.subTest(name):
                base = {"week": 1, "outcome": 1.0}
                main_row = replace(_p(name, 0.9, **base), **main_change)
                candidate_row = replace(_p(name, 0.1, **base), **candidate_change)
                paired = pair_predictions(clean_main + [main_row], clean_candidate + [candidate_row])
                kept = [r["gameId"] for r in paired["pairs"] + paired["pushes"]]
                self.assertNotIn(name, kept)
                self.assertIn(
                    (name, side, reason),
                    [(r["gameId"], r["side"], r["reason"]) for r in paired["excluded"]],
                )
                report = paired_report(clean_main + [main_row], clean_candidate + [candidate_row])
                self.assertEqual(report["excludedPairs"], 1)
                for market in ("spread", "total"):
                    got = report["markets"][market]["seasons"]["2025"]
                    want = baseline["markets"][market]["seasons"]["2025"]
                    self.assertEqual(got["n"], want["n"])
                    self.assertEqual(got["main"], want["main"])
                    self.assertEqual(got["candidate"], want["candidate"])
                    self.assertEqual(got["difference"], want["difference"])

    def test_spread_sign_of_zero_is_normalized_and_exact_lines_pair(self):
        paired = pair_predictions(
            [_p("pk", line=-0.0), _p("same", line=-3.5)],
            [_p("pk", line=0.0), _p("same", line=-3.5)],
        )
        self.assertEqual([(r["gameId"], r["line"]) for r in paired["pairs"]], [("pk", 0.0), ("same", -3.5)])
        self.assertEqual(math.copysign(1.0, paired["pairs"][0]["line"]), 1.0)
        self.assertEqual(paired["excluded"], [])


class ExcludedCountTest(unittest.TestCase):
    def test_each_excluded_game_market_pair_counts_once(self):
        main = [
            _p("bad_main", float("nan")),  # one bad side: two entries
            _p("bad_both", 1.5),  # both sides bad: two entries
            _p("dup", 0.6),
            _p("dup", 0.6),  # duplicate on one side: two entries
            _p("line", 0.6, line=-3.0),  # line mismatch: one entry
            _p("bad_total", float("nan"), market="total", line=44.5),  # same game, other market
            _p("ok", 0.6),
        ]
        candidate = [
            _p("bad_main", 0.6),
            _p("bad_both", -0.1),
            _p("dup", 0.6),
            _p("line", 0.6, line=-3.5),
            _p("bad_total", 0.6, market="total", line=44.5),
            _p("bad_main", 0.6, market="total", line=44.5, week=2),  # a different pair, unmatched
            _p("ok", 0.6),
        ]
        report = paired_report(main, candidate)
        # Every side keeps its own reason in the list.
        reasons = sorted((r["gameId"], r["market"], r["side"], r["reason"]) for r in report["excluded"])
        self.assertEqual(
            reasons,
            [
                ("bad_both", "spread", "candidate", "bad_probability"),
                ("bad_both", "spread", "main", "bad_probability"),
                ("bad_main", "spread", "candidate", "partner_excluded"),
                ("bad_main", "spread", "main", "bad_probability"),
                ("bad_total", "total", "candidate", "partner_excluded"),
                ("bad_total", "total", "main", "bad_probability"),
                ("dup", "spread", "candidate", "partner_excluded"),
                ("dup", "spread", "main", "duplicate"),
                ("line", "spread", "both", "line_mismatch"),
            ],
        )
        # The counts are pairs: bad_main, bad_both, dup and line for the spread,
        # bad_total for the total.
        self.assertEqual(report["excludedPairs"], 5)
        spread = report["markets"]["spread"]["seasons"]["2025"]
        total = report["markets"]["total"]["seasons"]["2025"]
        self.assertEqual((spread["excluded"], spread["n"]), (4, 1))
        self.assertEqual((total["excluded"], total["unmatched"]), (1, 1))
        published = report_json(report)
        self.assertEqual(published["excludedBySeason"], {"2025": 5})
        self.assertEqual(published["excludedPairs"], 5)
        self.assertEqual(len(published["excluded"]), 9)


class ScoreTest(unittest.TestCase):
    def test_identical_predictions_give_zero_differences(self):
        rows = _season(2025, push_every=4) + _season(2026, seed=1, push_every=5)
        report = paired_report(rows, list(rows))
        for season in ("2025", "2026"):
            block = report["markets"]["spread"]["seasons"][season]
            self.assertEqual(block["status"], "scored")
            self.assertEqual(block["difference"], {"brier": 0.0, "logLoss": 0.0})
            self.assertEqual(block["standardError"], {"brier": 0.0, "logLoss": 0.0})
            self.assertEqual(block["main"], block["candidate"])
        self.assertEqual(report["unmatched"], [])
        self.assertEqual(report["excluded"], [])
        self.assertEqual(report["pushes"], 30 + 20)

    def test_season_scores_match_a_direct_calculation(self):
        main = [_p("A", 0.6, outcome=1.0), _p("B", 0.3, week=2, outcome=0.0)]
        candidate = [_p("A", 0.8, outcome=1.0), _p("B", 0.4, week=2, outcome=0.0)]
        block = paired_report(main, candidate)["markets"]["spread"]["seasons"]["2025"]
        main_brier = ((0.4) ** 2 + (0.3) ** 2) / 2
        cand_brier = ((0.2) ** 2 + (0.4) ** 2) / 2
        main_log = -(math.log(0.6) + math.log(0.7)) / 2
        cand_log = -(math.log(0.8) + math.log(0.6)) / 2
        self.assertAlmostEqual(block["main"]["brier"], main_brier)
        self.assertAlmostEqual(block["candidate"]["brier"], cand_brier)
        self.assertAlmostEqual(block["difference"]["brier"], cand_brier - main_brier)
        self.assertAlmostEqual(block["difference"]["logLoss"], cand_log - main_log)
        self.assertEqual(block["weeks"], 2)

    def test_bootstrap_is_reproducible_and_seeded_per_season(self):
        main = _season(2025, seed=3) + _season(2026, seed=4)
        candidate = [replace(row, probability=min(1.0, row.probability + 0.05 * (row.week % 3))) for row in main]
        first = paired_report(main, candidate)
        second = paired_report(main, candidate)
        self.assertEqual(first, second)
        se = first["markets"]["spread"]["seasons"]["2025"]["standardError"]
        self.assertGreater(se["brier"], 0.0)
        self.assertGreater(se["logLoss"], 0.0)
        # Another seed moves the estimate; dropping 2026 does not move 2025's.
        other = paired_report(main, candidate, seed=7)
        self.assertNotEqual(other["markets"]["spread"]["seasons"]["2025"]["standardError"], se)
        alone = paired_report(
            [r for r in main if r.season == 2025], [r for r in candidate if r.season == 2025]
        )
        self.assertEqual(alone["markets"]["spread"]["seasons"]["2025"]["standardError"], se)

    def test_bootstrap_resamples_whole_weeks(self):
        # Doubling every game inside its own week leaves the week totals in the
        # same proportion, so a week-level bootstrap gives the same answer.
        weeks = {1: (0.02, 0.05, 10), 2: (-0.01, -0.03, 8), 3: (0.04, 0.06, 12), 4: (0.0, 0.01, 9)}
        doubled = {w: (b * 2, l * 2, n * 2) for w, (b, l, n) in weeks.items()}
        self.assertEqual(week_bootstrap(weeks, seed=11), week_bootstrap(doubled, seed=11))
        self.assertEqual(week_bootstrap({1: (0.1, 0.1, 5)}), (None, None))

    def test_one_scored_week_reports_the_error_as_unavailable(self):
        block = paired_report([_p("A", 0.6)], [_p("A", 0.7)])["markets"]["spread"]["seasons"]["2025"]
        self.assertEqual(block["standardError"], {"brier": None, "logLoss": None})

    def test_a_season_of_only_pushes_is_unavailable(self):
        report = paired_report([_p("P", 0.6, outcome=None)], [_p("P", 0.7, outcome=None)])
        block = report["markets"]["spread"]["seasons"]["2025"]
        self.assertEqual(
            {k: block[k] for k in ("status", "n", "pushes", "unmatched", "excluded")},
            {"status": "unavailable", "n": 0, "pushes": 1, "unmatched": 0, "excluded": 0},
        )
        self.assertEqual(gate_blocks(report), ({}, {}))

    def test_a_test_season_with_zero_overlap_is_reported_unavailable(self):
        # Equal game counts in 2026, but not one shared game.
        main = _season(2025, seed=1) + [_p(f"m{i}", season=2026, week=1 + i % 9) for i in range(90)]
        candidate = _season(2025, seed=1) + [_p(f"c{i}", season=2026, week=1 + i % 9) for i in range(90)]
        candidate.append(replace(_season(2026, weeks=1, per_week=1)[0], game_id="m0", line=-9.5))
        report = paired_report(main, candidate)
        for market in ("spread", "total"):
            self.assertEqual(sorted(report["markets"][market]["seasons"]), ["2025", "2026"])
        spread_2026 = report["markets"]["spread"]["seasons"]["2026"]
        self.assertEqual(spread_2026["status"], "unavailable")
        self.assertEqual((spread_2026["n"], spread_2026["unmatched"], spread_2026["excluded"]), (0, 179, 1))
        self.assertEqual(report["markets"]["spread"]["seasons"]["2025"]["status"], "scored")
        # No total forecasts at all: both seasons say so.
        for season in ("2025", "2026"):
            self.assertEqual(report["markets"]["total"]["seasons"][season]["status"], "unavailable")
        published = report_json(report)
        self.assertIsNone(published["markets"]["spread"]["seasons"]["2026"].get("candidate"))
        self.assertEqual(published["markets"]["spread"]["seasons"]["2026"]["status"], "unavailable")
        json.dumps(published, allow_nan=False)
        candidate_blocks, main_blocks = gate_blocks(report)
        self.assertNotIn("2026", candidate_blocks)
        self.assertFalse(beats_main_each_season(candidate_blocks, main_blocks))

    def test_gate_reads_the_paired_blocks(self):
        main = _season(2025, seed=5) + _season(2026, seed=6)
        sharper = [replace(r, probability=0.9 if r.outcome == 1.0 else 0.1) for r in main]
        report = paired_report(main, sharper)
        candidate, base = gate_blocks(report)
        self.assertEqual(candidate["2025"]["n"], 100)
        self.assertTrue(beats_main_each_season(candidate, base))
        self.assertFalse(beats_main_each_season(base, candidate))
        same, again = gate_blocks(paired_report(main, list(main)))
        self.assertFalse(beats_main_each_season(same, again))

    def test_published_copy_is_strict_json_and_lists_only_test_seasons(self):
        main = _season(2024, weeks=2, per_week=3) + _season(2025, weeks=2, per_week=3) + [
            _p("only_v1_2024", season=2024),
            _p("only_v1_2025", season=2025),
        ]
        report = paired_report(main, _season(2024, weeks=2, per_week=3) + _season(2025, weeks=2, per_week=3))
        published = report_json(report)
        json.dumps(published, allow_nan=False)
        self.assertEqual(published["unmatchedBySeason"], {"2024": 1, "2025": 1})
        self.assertEqual([r["gameId"] for r in published["unmatched"]], ["only_v1_2025"])
        self.assertIn("2024", published["markets"]["spread"]["seasons"])


def _both_markets(season, seed, sharp=False):
    rows = _season(season, seed=seed) + [
        replace(r, market="total", line=44.5) for r in _season(season, seed=seed + 50)
    ]
    if sharp:
        rows = [replace(r, probability=0.9 if r.outcome == 1.0 else 0.1) for r in rows]
    return rows


class ReleaseEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.v1 = _both_markets(2025, 1) + _both_markets(2026, 2)
        self.sharp = _both_markets(2025, 1, sharp=True) + _both_markets(2026, 2, sharp=True)

    def test_a_retrospective_report_cannot_pass(self):
        # The challenger is far better on every paired game, in both markets and
        # both seasons, and it still is not release evidence.
        report = paired_report(self.v1, self.sharp)
        self.assertEqual((report["kind"], report["releaseEvidence"]), ("retrospective", "unavailable"))
        self.assertEqual(report_json(report)["releaseEvidence"], "unavailable")
        for incumbent_v2, main, candidate in ((False, self.v1, self.sharp), (True, self.sharp, self.v1)):
            release = release_evidence(paired_report(main, candidate), incumbent_v2)
            self.assertEqual((release["status"], release["passes"]), ("unavailable", False))
            self.assertEqual(release["pregameReplay"], "unavailable")
            self.assertIn("Retrospective", release["reason"])
            retro = release["retrospective"]
            self.assertEqual(retro["kind"], "retrospective")
            self.assertEqual(
                {m: b["challengerBetter"] for m, b in retro["markets"].items()},
                {"spread": True, "total": True},
            )
        # There is no argument that turns a retrospective report into a pass.
        with self.assertRaises(TypeError):
            release_evidence(report, False, pregame_checked=True)
        self.assertEqual(release_evidence(None, False)["status"], "unavailable")

    def test_both_markets_must_win_in_both_seasons(self):
        report = paired_report(self.v1, self.sharp)
        self.assertEqual(paired_comparison(report, False)["markets"]["total"]["challengerBetter"], True)
        # The incumbent v2 is better, so challenger v1 is not.
        markets = paired_comparison(report, True)["markets"]
        self.assertEqual({m: b["challengerBetter"] for m, b in markets.items()}, {"spread": False, "total": False})
        spread_only = [r if r.market == "spread" else self.v1[i] for i, r in enumerate(self.sharp)]
        markets = paired_comparison(paired_report(self.v1, spread_only), False)["markets"]
        self.assertEqual({m: b["challengerBetter"] for m, b in markets.items()}, {"spread": True, "total": False})

    def test_a_missing_season_is_unavailable(self):
        only_2025 = [r for r in self.sharp if r.season == 2025]
        markets = paired_comparison(paired_report(self.v1, only_2025), False)["markets"]
        self.assertIsNone(markets["spread"]["challengerBetter"])
        self.assertEqual(markets["spread"]["unavailableSeasons"], [2026])
        self.assertIsNone(paired_comparison(None, False)["markets"]["total"]["challengerBetter"])

    def test_too_few_paired_games_is_unavailable_not_worse(self):
        # The challenger has a lower Brier score and log loss in both seasons
        # and both markets, but 2026 has only 40 paired decided games.
        v1 = _both_markets(2025, 1) + [r for r in _both_markets(2026, 2) if r.week <= 4]
        sharp = _both_markets(2025, 1, sharp=True) + [
            r for r in _both_markets(2026, 2, sharp=True) if r.week <= 4
        ]
        for incumbent_v2, main, candidate in ((False, v1, sharp), (True, sharp, v1)):
            report = paired_report(main, candidate)
            comparison = paired_comparison(report, incumbent_v2)
            for market in ("spread", "total"):
                info = comparison["markets"][market]
                with self.subTest(incumbent_v2=incumbent_v2, market=market):
                    self.assertIsNone(info["challengerBetter"])
                    self.assertEqual(info["verdict"], "unavailable")
                    self.assertEqual((info["unavailableSeasons"], info["tooFewGames"]), ([2026], [2026]))
                    self.assertEqual(
                        info["reason"],
                        "Unavailable: 2026 has 40 paired decided games, fewer than the 80 a season needs.",
                    )
                    self.assertNotIn("not", info["verdict"])
                    # The measured scores stay visible, and both seasons did improve.
                    block = report["markets"][market]["seasons"]["2026"]
                    shown = info["seasons"]["2026"]
                    challenger = comparison["challenger"]
                    incumbent = comparison["incumbent"]
                    self.assertEqual((shown["status"], shown["n"]), ("scored", 40))
                    for season in ("2025", "2026"):
                        scores = info["seasons"][season]
                        self.assertLess(scores[challenger]["brier"], scores[incumbent]["brier"])
                        self.assertLess(scores[challenger]["logLoss"], scores[incumbent]["logLoss"])
                    # The report always holds v1 as main and v2 as candidate.
                    self.assertEqual((shown["v1"], shown["v2"]), (block["main"], block["candidate"]))
            release = release_evidence(report, incumbent_v2)
            self.assertEqual((release["status"], release["passes"]), ("unavailable", False))
        # The same games with enough of them give a real verdict.
        full = paired_comparison(paired_report(self.v1, self.sharp), False)["markets"]["spread"]
        self.assertEqual((full["challengerBetter"], full["verdict"], full["tooFewGames"]), (True, "better", []))
        with self.assertRaises(TypeError):
            paired_comparison(report, None)

    def test_unmatched_games_that_reverse_the_aggregate_are_ignored(self):
        # On the shared games v2 is better in each season and market. Version 1
        # also has many extra, perfectly forecast games that v2 never made, so
        # v1's season scores over all its own games beat v2's. Only the shared
        # games may count.
        extra = [
            replace(r, game_id="extra_" + r.game_id, probability=1.0 if r.outcome == 1.0 else 0.0)
            for r in _both_markets(2025, 7) + _both_markets(2026, 8)
        ]
        middling = [replace(r, probability=0.7 if r.outcome == 1.0 else 0.3) for r in self.v1]
        v1_rows = self.v1 + [replace(r, game_id=f"{r.game_id}_{k}") for k in range(3) for r in extra]
        report = paired_report(v1_rows, middling)

        def aggregate(rows, season, market):
            scored = [r for r in rows if r.season == season and r.market == market and r.outcome is not None]
            return sum((r.probability - r.outcome) ** 2 for r in scored) / len(scored)

        for season in (2025, 2026):
            for market in ("spread", "total"):
                # Aggregates over each version's own games say v1 is better.
                self.assertLess(aggregate(v1_rows, season, market), aggregate(middling, season, market))
                block = report["markets"][market]["seasons"][str(season)]
                self.assertEqual(block["unmatched"], 300)
                self.assertLess(block["candidate"]["brier"], block["main"]["brier"])
        markets = paired_comparison(report, False)["markets"]
        self.assertEqual({m: b["challengerBetter"] for m, b in markets.items()}, {"spread": True, "total": True})
        markets = paired_comparison(report, True)["markets"]
        self.assertEqual({m: b["challengerBetter"] for m, b in markets.items()}, {"spread": False, "total": False})


def _shared_games():
    """One slate for both versions, several games a week, with pushes in every week."""
    rng = random.Random(9)
    rated, v2 = [], []
    for season in (2024, 2025):
        for week in range(1, 13):
            for index in range(8):
                game_id = f"{season}_{week:02d}_{index}"
                home_net = rng.uniform(-0.2, 0.2)
                spread_line = -float(rng.choice((1, 2.5, 3, 3.5, 6, 7)))
                margin = -spread_line if index == 0 else round(rng.gauss(-spread_line, 10.0))
                # Game 1 of every week lands exactly on a whole-number total: a push.
                step = rng.choice((-7, -3, 3, 10))
                total_line = 44.0 if index == 1 else 44.5
                total = total_line if index == 1 else total_line + step
                rated.append(
                    RatedGame(
                        season=season, week=week, played_on=date(season, 9, 1), game_id=game_id,
                        home="H", away="A", regular=True,
                        home_off=home_net, away_off=-home_net, home_def=0.0, away_def=0.0,
                        home_net=home_net, away_net=-home_net, home_form=0.0, away_form=0.0,
                        home_success=0.45, away_success=0.45, home_explosive=0.1, away_explosive=0.1,
                        home_turnover=0.02, away_turnover=0.02, home_rest=7, away_rest=7,
                        home_out=0, away_out=0, margin=float(margin), total=float(total),
                        spread_line=spread_line, total_line=total_line,
                    )
                )
                v2.append(
                    V2Game(
                        season=season, week=week, game_id=game_id, regular=True,
                        margin=float(margin), total_points=float(total),
                        market_margin=-spread_line, market_total=total_line,
                        market_cover=0.5, market_over=0.5, qb_margin=rng.uniform(-1, 1),
                        injury_margin=0.0, rest_margin=0.0, travel_margin=0.0,
                        weather_total=0.0, injury_total=0.0, qb_total=0.0,
                    )
                )
    return rated, v2


class WalkForwardRecordsTest(unittest.TestCase):
    def test_both_versions_keep_every_forecast_and_pair_on_the_same_lines(self):
        rated, v2 = _shared_games()
        first = walk_forward(rated, min_train=80)
        second = walk_forward_v2(v2, min_train=80)
        spreads_v1 = [p for p in first.game_predictions if p.market == "spread"]
        spreads_v2 = [p for p in second.game_predictions if p.market == "spread"]
        # Every scored cover plus every push is kept, and the season blocks still add up.
        self.assertEqual(sum(1 for p in spreads_v1 if p.outcome is not None), first.brier_count)
        self.assertEqual(sum(1 for p in spreads_v2 if p.outcome is not None), second.brier_count)
        self.assertTrue(any(p.outcome is None for p in spreads_v1))
        report = paired_report(first.game_predictions, second.game_predictions)
        # Version 1 and version 2 describe the same closing line and result.
        self.assertEqual(
            [r for r in report["excluded"] if r["reason"] in ("line_mismatch", "outcome_mismatch")], []
        )
        block = report["markets"]["spread"]["seasons"]["2025"]
        self.assertEqual(block["n"] + block["pushes"], 12 * 8)
        expected_pushes = sum(1 for g in rated if g.season == 2025 and g.margin + g.spread_line == 0)
        self.assertGreaterEqual(expected_pushes, 12)
        self.assertEqual(block["pushes"], expected_pushes)
        # Paired season scores reproduce each version's own season score on the same games.
        v1_2025 = first.season_scores[2025]
        self.assertAlmostEqual(block["main"]["brier"], v1_2025[0] / v1_2025[1])
        self.assertAlmostEqual(block["main"]["logLoss"], v1_2025[2] / v1_2025[1])
        v2_2025 = second.season_scores[2025]
        self.assertAlmostEqual(block["candidate"]["brier"], v2_2025[0] / v2_2025[1])

    def test_both_versions_record_every_total_with_its_pushes(self):
        rated, v2 = _shared_games()
        first = walk_forward(rated, min_train=80)
        second = walk_forward_v2(v2, min_train=80)
        expected = {g.game_id: g for g in rated if g.season == 2025}
        expected_pushes = sorted(gid for gid, g in expected.items() if g.total == g.total_line)
        self.assertEqual(len(expected_pushes), 12)
        for result in (first, second):
            totals = {p.game_id: p for p in result.game_predictions if p.market == "total" and p.season == 2025}
            # Every 2025 game has a total forecast on its own closing total.
            self.assertEqual(sorted(totals), sorted(expected))
            for game_id, p in totals.items():
                game = expected[game_id]
                self.assertEqual(p.line, game.total_line)
                self.assertEqual(p.outcome, None if game.total == game.total_line else float(game.total > game.total_line))
                self.assertTrue(0.0 <= p.probability <= 1.0)
            self.assertEqual(sorted(g for g, p in totals.items() if p.outcome is None), expected_pushes)
        report = paired_report(first.game_predictions, second.game_predictions)
        block = report["markets"]["total"]["seasons"]["2025"]
        self.assertEqual(block["status"], "scored")
        self.assertEqual((block["n"], block["pushes"], block["unmatched"], block["excluded"]), (12 * 8 - 12, 12, 0, 0))
        self.assertEqual([r for r in report["excluded"] if r["market"] == "total"], [])

    def test_a_same_week_final_score_does_not_change_that_weeks_forecasts(self):
        # This only checks that a week's own results are not fit on. The rows
        # are built before the walk, so it cannot catch an input that was not
        # known before kickoff (eventual starters, rain after kickoff). That is
        # why the paired scores are a retrospective comparison for now.
        rated, v2 = _shared_games()
        target = ("2025_06_3",)

        def changed(rows, **fields):
            return [replace(g, **{k: getattr(g, k) + d for k, d in fields.items()}) if g.game_id in target else g for g in rows]

        cases = (
            ("margin", changed(rated, margin=40.0), changed(v2, margin=40.0)),
            # A final total far over the line flips that game's over result.
            ("total", changed(rated, total=30.0), changed(v2, total_points=30.0)),
        )
        runs = (
            (lambda rows: walk_forward(rows, min_train=80), rated, 0),
            (lambda rows: walk_forward_v2(rows, min_train=80), v2, 1),
        )
        for label, *versions in cases:
            for run, before, which in runs:
                after = versions[which]
                with self.subTest(change=label, version=which + 1):
                    old_rows = [p for p in run(before).game_predictions if p.week == 6 and p.season == 2025]
                    old = {(p.game_id, p.market): p.probability for p in old_rows}
                    new_rows = [p for p in run(after).game_predictions if p.week == 6 and p.season == 2025]
                    new = {(p.game_id, p.market): p.probability for p in new_rows}
                    self.assertEqual(old, new)
                    self.assertEqual(sum(1 for key in old if key[1] == "total"), 8)
                    self.assertEqual(sum(1 for key in old if key[1] == "spread"), 8)
                    if label == "total":
                        # The changed result really reached the record; only the forecast held.
                        def outcomes(rows):
                            return [p.outcome for p in rows if p.game_id == target[0] and p.market == "total"]

                        self.assertEqual((outcomes(old_rows), outcomes(new_rows)), ([0.0], [1.0]))


if __name__ == "__main__":
    unittest.main()
