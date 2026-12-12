"""Publication safeguards; all inputs are small local fixtures."""

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from datetime import date

import train
from nfl_model import GamePrediction, ScoreLine
from nfl_model_v2 import v2_plain
from train import (
    acquire_snaps,
    choose_version,
    incumbent_version,
    load_offense,
    load_schedule,
    print_paired,
    published_v2_adopted,
    walk_forward_block,
    write_document,
)
from weather import historical_weather


def valid_document():
    return {
        "v2": {"players": [{"name": str(i)} for i in range(201)]},
        "backtest": {"decided": 600, "hitRate": .5, "favoriteHitRate": .5},
        "teams": {str(i): {} for i in range(32)},
        "coverModel": {}, "totalModel": {},
        "projection": {"homeFieldAdvantage": 2.0},
    }


class TrainingPublicationTest(unittest.TestCase):
    def test_missing_core_sources_cannot_silently_use_a_partial_fit(self):
        with patch("train.download", return_value=False):
            with self.assertRaisesRegex(SystemExit, "Schedule source missing"):
                load_schedule()
            with self.assertRaisesRegex(SystemExit, "Play-by-play source missing for 2026"):
                load_offense([2026])

    def test_archive_outage_stops_remote_retries_and_labels_fallbacks(self):
        stadiums = ["Lambeau Field", "Highmark Stadium", "MetLife Stadium",
                    "Soldier Field", "Gillette Stadium"]
        games = [{"id": str(i), "stadium": stadium, "roof": "outdoors",
                  "date": date(2026, 11, 1), "hour": 13,
                  "temp": 40 if i else None, "wind": None}
                 for i, stadium in enumerate(stadiums)]
        with TemporaryDirectory() as directory, patch("weather._archive", return_value=None) as archive:
            result = historical_weather(games, Path(directory))
        self.assertEqual([call.kwargs["fetch"] for call in archive.call_args_list],
                         [True, True, True, False, False])
        self.assertEqual(result["0"].source, "missing")
        self.assertEqual(result["1"].source, "nflverse-fallback")
        self.assertIsNone(result["1"].precip)

    def test_clean_checkout_acquires_each_season_and_refreshes_latest(self):
        with TemporaryDirectory() as directory:
            calls = []

            def fetch(url, path, *, force):
                season = int(path.stem.rsplit("_", 1)[1])
                calls.append((season, force, url))
                path.write_text(
                    "player,team,season,week,offense_pct,defense_pct,position\n" +
                    "".join(f"Player {i},BUF,{season},1,0.8,0,WR\n" for i in range(201)),
                    encoding="utf-8",
                )
                return True

            rows = acquire_snaps([2025, 2026], Path(directory), fetch)
            self.assertEqual(len(rows), 402)
            self.assertEqual([(season, force) for season, force, _ in calls],
                             [(2025, False), (2026, True)])
            self.assertTrue(all("/snap_counts/" in url for _, _, url in calls))

    def test_missing_or_short_season_aborts(self):
        with TemporaryDirectory() as directory:
            cache = Path(directory)
            with self.assertRaisesRegex(SystemExit, "missing for 2026"):
                acquire_snaps([2026], cache, lambda *args, **kwargs: False)
            (cache / "snap_counts_2026.csv").write_text(
                "player,team,season,week,offense_pct\nOne,BUF,2026,1,0.8\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(SystemExit, "Incomplete snap counts"):
                acquire_snaps([2026], cache, lambda *args, **kwargs: True)

    def test_bad_reports_cannot_replace_previous_report(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            output.write_text('{"previous":true}', encoding="utf-8")
            document = valid_document()
            document["v2"]["players"] = []
            with self.assertRaises(SystemExit):
                write_document(document, output)
            self.assertEqual(json.loads(output.read_text()), {"previous": True})
            document = valid_document()
            document["badFloat"] = float("nan")
            with self.assertRaises(ValueError):
                write_document(document, output)
            self.assertEqual(json.loads(output.read_text()), {"previous": True})
            write_document(valid_document(), output)
            self.assertEqual(len(json.loads(output.read_text())["v2"]["players"]), 201)
            self.assertFalse(output.with_suffix(".json.part").exists())


def _fold(season, week, through):
    return {
        "season": season, "week": week, "trainedThrough": list(through), "trainGames": 500,
        "scales": {k: 0.1234567891 for k in ("qb", "injury", "rest", "travel", "weather", "injuryTotal", "qbTotal")},
        "coverCalibration": {"intercept": -0.05, "slope": 0.25},
        "totalCalibration": {"intercept": 0.0, "slope": 1.0},
    }


# Ways the published report can fail to say which version it serves.
UNREADABLE = (
    None,  # file missing
    "not json",
    '{"v2": {"adopted": tru',  # cut off mid-write
    json.dumps({"v2": {"adopted": "yes"}}),
    json.dumps({"v2": {"adopted": 1}}),
    json.dumps({"v2": {}}),
    json.dumps({"v2": None}),
    json.dumps({"version": 2}),
    json.dumps([{"v2": {"adopted": True}}]),
)


class IncumbentTest(unittest.TestCase):
    def test_reads_whether_the_committed_report_serves_version_two(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nfl-model.json"
            path.write_text(json.dumps({"v2": {"adopted": True}}), encoding="utf-8")
            self.assertIs(published_v2_adopted(path), True)
            self.assertIs(incumbent_version(path), True)
            path.write_text(json.dumps({"v2": {"adopted": False}}), encoding="utf-8")
            self.assertIs(published_v2_adopted(path), False)
            self.assertIs(incumbent_version(path), False)

    def test_an_unknown_incumbent_is_never_read_as_version_one(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nfl-model.json"
            for text in UNREADABLE:
                with self.subTest(text=text):
                    path.unlink(missing_ok=True)
                    if text is not None:
                        path.write_text(text, encoding="utf-8")
                    self.assertIsNone(published_v2_adopted(path))
                    with self.assertRaises(SystemExit):
                        incumbent_version(path)

    def test_a_published_version_two_is_not_replaced_when_the_report_is_unreadable(self):
        # Start from a published report that serves version 2.
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nfl-model.json"
            path.write_text(json.dumps({"v2": {"adopted": True}, "version": 2}), encoding="utf-8")
            self.assertIs(incumbent_version(path), True)
            # With version 2 readable as the incumbent, a retrospective paired
            # win for version 1 still keeps version 2 on the cards.
            adopted, _, release = choose_version(_Run("g", sharp=True), _Run("g"), incumbent_v2=True)
            self.assertEqual((adopted, release["incumbent"], release["switched"]), (True, "v2", False))

            def must_not_run(*args, **kwargs):
                raise AssertionError("publication went ahead with an unknown incumbent")

            for text in UNREADABLE:
                with self.subTest(text=text):
                    path.unlink(missing_ok=True)
                    if text is not None:
                        path.write_text(text, encoding="utf-8")
                    before = path.read_bytes() if path.exists() else None
                    with patch.object(train, "OUTPUT", path), patch.object(
                        train, "load_schedule", must_not_run
                    ), patch.object(train, "write_document", must_not_run):
                        with self.assertRaises(SystemExit) as stopped:
                            train.main()
                    self.assertIn("Keeping the published report", str(stopped.exception.code))
                    self.assertEqual(path.read_bytes() if path.exists() else None, before)
            # The old default: an unknown incumbent is refused, not taken as version 1.
            for unknown in (None, "yes", 1):
                with self.assertRaises(TypeError):
                    choose_version(_Run("g"), _Run("g", sharp=True), incumbent_v2=unknown)


class _Run:
    """Only the game-by-game forecasts: choose_version must not read season aggregates."""

    def __init__(self, prefix, sharp=False, seasons=(2025, 2026), per_season=600):
        self.game_predictions = []
        for season in seasons:
            for i in range(per_season):
                outcome = float(i % 2)
                for market, line in (("spread", -3.0), ("total", 44.5)):
                    self.game_predictions.append(
                        GamePrediction(
                            season=season, week=1 + i % 17, game_id=f"{prefix}{season}_{i}", market=market,
                            line=line, outcome=outcome,
                            probability=(0.8 if outcome else 0.2) if sharp else 0.5,
                        )
                    )


class ChooseVersionTest(unittest.TestCase):
    def test_retrospective_paired_win_keeps_the_incumbent(self):
        # The challenger is better on every paired game in both markets and
        # seasons. The report is retrospective, so the cards do not change.
        for incumbent_v2, v1, v2 in ((False, _Run("g"), _Run("g", sharp=True)), (True, _Run("g", sharp=True), _Run("g"))):
            adopted, paired, release = choose_version(v1, v2, incumbent_v2=incumbent_v2)
            self.assertEqual(adopted, incumbent_v2)
            self.assertEqual((release["status"], release["passes"], release["switched"]), ("unavailable", False, False))
            self.assertEqual(paired["releaseEvidence"], "unavailable")
            self.assertEqual(
                {m: b["challengerBetter"] for m, b in release["retrospective"]["markets"].items()},
                {"spread": True, "total": True},
            )
        with self.assertRaises(TypeError):
            choose_version(v1, v2, incumbent_v2=False, pregame_checked=True)

    def test_reads_only_paired_games_and_reports_them(self):
        # The runs carry no brier, log_loss or season_scores: an aggregate
        # read would raise. Disjoint games leave every season unavailable.
        adopted, paired, release = choose_version(_Run("x", sharp=True), _Run("y"), incumbent_v2=True)
        self.assertTrue(adopted)
        self.assertNotIn("seasonScoresAskForSwitch", release)
        self.assertEqual(paired["markets"]["spread"]["seasons"]["2025"]["status"], "unavailable")
        self.assertEqual(release["retrospective"]["markets"]["spread"]["unavailableSeasons"], [2025, 2026])
        self.assertIsNone(release["retrospective"]["markets"]["total"]["challengerBetter"])
        log = io.StringIO()
        with redirect_stdout(log):
            print_paired(paired, release)
        text = log.getvalue()
        self.assertIn("Retrospective comparison, not release evidence.", text)
        self.assertIn("Paired spread 2026: unavailable", text)
        self.assertIn(
            "not a release pass): spread unavailable (Unavailable: no paired decided game in 2025, 2026.)",
            text,
        )
        self.assertIn("Release evidence: unavailable", text)
        block = walk_forward_block(type("R", (), {"fold_params": []})(), {}, {}, paired=paired, release=release)
        self.assertEqual(block["pairedScores"]["kind"], "retrospective")
        self.assertEqual(block["pairedScores"]["releaseEvidence"], "unavailable")
        self.assertEqual(block["releaseEvidence"]["status"], "unavailable")
        json.dumps(block, allow_nan=False)



class _V2Result:
    """The fields v2_plain reads, with made-up but fixed values."""

    def __init__(self):
        self.primary = ScoreLine(wins=1450, losses=1417, pushes=76)
        self.seasons = [2015, 2026]
        self.brier = 0.25012
        self.log_loss = 0.69361
        self.clv_beat_rate = 0.469
        self.mean_model_error = 9.84
        self.mean_market_error = 9.81


STAKING_WORDS = ("-110", "stake", "profit", "return", "hit ", "wins", "edge", "break even", "break-even", "bet")


class V2SummaryTest(unittest.TestCase):
    def test_kept_version_two_is_a_comparison_not_a_claim_it_won(self):
        # Version 2 is the incumbent and version 1 does better on the paired
        # games: the summary must not say version 2 earned its place.
        adopted, _, release = choose_version(_Run("g", sharp=True), _Run("g"), incumbent_v2=True)
        text = v2_plain(_V2Result(), adopted, release)
        self.assertEqual(
            text,
            "This is a comparison of two forecasts, not a pick. "
            "Version 2 was tested on 2943 regular-season games from 2015–2026, one week at a time. "
            "Its chance starts at the closing line and moves only for a quarterback change, outs "
            "weighted by snaps, weather on an open roof, and rest or travel. Earlier weeks set how far "
            "each of those moves it and the recalibration; the test game's own inputs include its "
            "eventual starting quarterbacks and weather recorded after kickoff. "
            "Over those games its cover chances scored Brier 0.2501 and log loss 0.6936. "
            "Its margin was closer to the final margin than the closing line's in 46.9% of these games "
            "(average miss 9.8 points, the closing line 9.8). "
            "On identical decided games, paired game by game: "
            "spread covers 2025, 600 games: Brier 0.0400 for version 1 and 0.2500 for version 2, "
            "log loss 0.2231 and 0.6931. "
            "spread covers 2026, 600 games: Brier 0.0400 for version 1 and 0.2500 for version 2, "
            "log loss 0.2231 and 0.6931. "
            "Spread covers verdict: v1 had a strictly lower Brier score and log loss than v2 in each season. "
            "totals 2025, 600 games: Brier 0.0400 for version 1 and 0.2500 for version 2, "
            "log loss 0.2231 and 0.6931. "
            "totals 2026, 600 games: Brier 0.0400 for version 1 and 0.2500 for version 2, "
            "log loss 0.2231 and 0.6931. "
            "Totals verdict: v1 had a strictly lower Brier score and log loss than v2 in each season. "
            "These scores are retrospective, not release evidence. Version 2's past games use "
            "the quarterbacks who ended up starting, with no pregame timestamp; archived weather that "
            "includes hours after kickoff; injury reports whose publication time is not checked against "
            "kickoff. Version 1's past games use injury-report Out counts whose publication time was "
            "never checked against kickoff. A game card made before kickoff would not have had all of that. "
            "The game cards show version 2 because it was already the published version. "
            "This run kept it and did not test it again for release: release evidence is unavailable "
            "until a replay checks that each game's inputs were known before kickoff.",
        )
        lowered = text.lower()
        for word in STAKING_WORDS:
            self.assertNotIn(word, lowered)
        self.assertNotIn("closer to what happened than version 1", text)
        self.assertNotIn("Only earlier weeks can move it", text)

    def test_too_few_games_and_version_one_kept(self):
        adopted, _, release = choose_version(
            _Run("g", per_season=50), _Run("g", sharp=True, per_season=50), incumbent_v2=False
        )
        self.assertFalse(adopted)
        text = v2_plain(_V2Result(), adopted, release)
        self.assertIn(
            "spread covers 2025, 50 games: Brier 0.2500 for version 1 and 0.0400 for version 2, "
            "log loss 0.6931 and 0.2231. ",
            text,
        )
        self.assertIn(
            "Spread covers verdict: Unavailable: 2025 has 50, 2026 has 50 paired decided games, "
            "fewer than the 80 a season needs.",
            text,
        )
        self.assertTrue(text.endswith(
            "The game cards show version 1 because it was already the published version. "
            "This run kept it and did not test it again for release: release evidence is unavailable "
            "until a replay checks that each game's inputs were known before kickoff."
        ))
        for word in STAKING_WORDS:
            self.assertNotIn(word, text.lower())
        empty = _V2Result()
        empty.brier = empty.log_loss = empty.clv_beat_rate = None
        text = v2_plain(empty, True, None)
        self.assertIn("Its Brier score and log loss are unavailable.", text)
        self.assertIn("The game-by-game comparison of version 1 and version 2 is unavailable.", text)


class _ProfitableV1:
    """A v1 walk-forward that looks profitable at -110, with no closing-line evidence."""

    def __init__(self):
        # 640-400 is 61.5%, far above 52.4% and two standard errors clear.
        self.primary = ScoreLine(wins=640, losses=400, pushes=30)
        self.flagged = ScoreLine(wins=300, losses=180, pushes=10)
        self.overs = ScoreLine(wins=560, losses=440, pushes=20)
        self.seasons = [2015, 2026]
        self.brier = 0.2312
        self.log_loss = 0.6543
        self.clv_beat_rate = 0.531
        self.mean_model_error = 9.71
        self.mean_market_error = 9.81


class SignalGateTest(unittest.TestCase):
    def test_profitable_sample_without_closing_line_evidence_leaves_both_flags_off(self):
        result = _ProfitableV1()
        for score in (result.primary, result.flagged):
            self.assertGreater(score.roi, 0.1)
            self.assertGreaterEqual(score.decided, 200)
        self.assertEqual(train.signal_flags(), {"hasEdge": False, "differsHelped": False})
        self.assertEqual(train.signal_flags(None), {"hasEdge": False, "differsHelped": False})
        # Not enough bets, a range touching zero, or a missing range: still off.
        for evidence in (
            {"scoredBets": 199, "clvLow": 0.01},
            {"scoredBets": 500, "clvLow": 0.0},
            {"scoredBets": 500, "clvLow": -0.002},
            {"scoredBets": 500, "clvLow": None},
            {"scoredBets": None, "clvLow": 0.01},
            {"scoredBets": 500, "clvLow": float("nan")},
        ):
            flags = train.signal_flags({"hasEdge": evidence, "differsHelped": evidence})
            self.assertEqual(flags, {"hasEdge": False, "differsHelped": False}, evidence)
        # Only qualifying closing-line evidence turns a flag on, and only its own.
        flags = train.signal_flags({"hasEdge": {"scoredBets": 200, "clvLow": 0.004}})
        self.assertEqual(flags, {"hasEdge": True, "differsHelped": False})
        # The old -110 rules are gone from the model code.
        import nfl_model_v2
        self.assertFalse(hasattr(nfl_model_v2, "has_betting_edge"))
        self.assertFalse(hasattr(nfl_model_v2, "differs_helped"))

    def test_v1_summary_has_no_staking_instruction_or_edge_claim(self):
        text = train.plain_english(_ProfitableV1())
        self.assertIsInstance(text, str)
        lowered = text.lower()
        for word in ("-110", "stake", "profit", "return", "edge", "break even", "break-even"):
            self.assertNotIn(word, lowered)
        self.assertIn("not a pick", text)
        self.assertIn("640 games", text)
        self.assertIn("Closing-line value is unavailable", text)
        self.assertIn("publication time was never checked against kickoff", text)

    def test_published_backtest_has_no_staking_instruction(self):
        import inspect
        source = inspect.getsource(train.build_document) + inspect.getsource(train.version_two)
        for phrase in ("staked to win", "Bet only when", "breakEvenHitRate", "has_betting_edge", "differs_helped"):
            self.assertNotIn(phrase, source)
        self.assertIn("signal_flags()", inspect.getsource(train.build_document))
        self.assertIn("signal_flags()", inspect.getsource(train.version_two))


class WalkForwardBlockTest(unittest.TestCase):
    def test_keeps_the_newest_two_test_seasons_and_the_published_fit(self):
        class Result:
            fold_params = [
                _fold(2024, 17, (2024, 16)),
                _fold(2025, 1, (2024, 22)),
                _fold(2025, 18, (2025, 17)),
                _fold(2026, 1, (2025, 22)),
                _fold(2026, 13, (2026, 12)),
                _fold(None, None, (2026, 13)),
            ]
        v2 = {"2025": {"n": 271, "brier": 0.2499538, "logLoss": 0.6930547}}
        block = walk_forward_block(Result(), {}, v2)
        kept = [(f["season"], f["week"]) for f in block["folds"]]
        self.assertEqual(kept, [(2025, 1), (2025, 18), (2026, 1), (2026, 13), (None, None)])
        self.assertEqual(block["trainedThrough"], [2026, 13])
        self.assertEqual(block["folds"][0]["scales"]["qb"], 0.123457)
        self.assertEqual(block["seasonScores"]["v2"]["2025"]["brier"], 0.249954)
        self.assertIn("each of 2025, 2026 on its own", block["adoptionRule"])
        # Strict JSON, the same way write_document encodes the report.
        encoded = json.dumps(block, allow_nan=False)
        self.assertEqual(json.loads(encoded)["folds"][-1]["trainedThrough"], [2026, 13])


if __name__ == "__main__":
    unittest.main()
