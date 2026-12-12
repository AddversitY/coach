"""Publication safeguards; all inputs are small local fixtures."""

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from datetime import date

from nfl_model import GamePrediction
from train import (
    PAIRED_LABEL,
    acquire_snaps,
    choose_version,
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


class IncumbentTest(unittest.TestCase):
    def test_reads_whether_the_committed_report_serves_version_two(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nfl-model.json"
            self.assertFalse(published_v2_adopted(path))
            path.write_text(json.dumps({"v2": {"adopted": True}}), encoding="utf-8")
            self.assertTrue(published_v2_adopted(path))
            path.write_text(json.dumps({"v2": {"adopted": "yes"}}), encoding="utf-8")
            self.assertFalse(published_v2_adopted(path))
            path.write_text("not json", encoding="utf-8")
            self.assertFalse(published_v2_adopted(path))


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
        self.assertIn("not a release pass): spread unavailable, total unavailable", text)
        self.assertIn("Release evidence: unavailable", text)
        block = walk_forward_block(type("R", (), {"fold_params": []})(), {}, {}, paired=paired, release=release)
        self.assertEqual(block["pairedScores"]["kind"], "retrospective")
        self.assertEqual(block["pairedScores"]["releaseEvidence"], "unavailable")
        self.assertEqual(block["releaseEvidence"]["status"], "unavailable")
        json.dumps(block, allow_nan=False)

    def test_summary_label_says_retrospective(self):
        self.assertIn("retrospective", PAIRED_LABEL)
        self.assertIn("release evidence is unavailable", PAIRED_LABEL)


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
