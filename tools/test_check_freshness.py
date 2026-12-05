import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

import check_freshness as cf

SCHEDULE = (
    "season,week,gameday,game_type,result\n"
    "2026,12,2026-11-30,REG,3\n"
    "2026,13,2026-12-03,REG,-7\n"
    "2026,13,2026-12-06,REG,\n"
)


def write(directory, name, value):
    path = Path(directory) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "games.csv").write_text(SCHEDULE, encoding="utf-8")

    def assets(self, cutoff, outs_week=13, usage_week=13, scored=2, rated="2026-12-03"):
        a, r = self.dir / "assets", self.dir / "research"
        for name, key in (("nfl-player-stats.json", "cutoff"), ("nfl-history.json", "cutoff"),
                          ("team-efficiency.json", "cutoff"), ("game-forecast-model.json", "cutoff"),
                          ("football-research.json", "cutoff"), ("workload-model.json", "cutoff"),
                          ("production-model.json", "cutoff"), ("forecast-lab.json", "cutoff"),
                          ("parlay-calibration.json", "dataCutoff"), ("nfl-model.json", "asOf")):
            write(a, name, {key: cutoff})
        write(a, "nfl-matchup.json", {"provenance": {"snaps": {"cutoff": cutoff}}})
        write(a, "elo-ratings.json", {"ratedThrough": rated})
        write(a, "nfl-outs.json", {"outs": [[2026, outs_week, "KC", "A", "QB"]]})
        write(a, "prop-usage.json", {"rows": [["id", 2026, usage_week, "WR", 0.5, None, None, None]]})
        write(r, "feature-registry.json", {"coverage": {"2026": {"games": scored}}})
        return a, r

    def state(self, today):
        return cf.schedule_state(self.dir / "games.csv", today)

    def test_state_finds_the_newest_finished_game(self):
        state = self.state(date(2026, 12, 5))
        self.assertEqual(state["newestDate"], date(2026, 12, 3))
        self.assertEqual(state["newestWeek"], 13)
        self.assertEqual(state["finishedRegular"], 2)
        self.assertFalse(state["overdue"])
        self.assertTrue(self.state(date(2026, 12, 6))["overdue"])

    def test_everything_current_is_ok(self):
        a, r = self.assets("2026-12-03")
        rows = cf.input_checks(a, r, self.state(date(2026, 12, 9)))
        self.assertEqual({row["status"] for row in rows}, {"ok"})

    def test_old_box_scores_are_pending_then_stale(self):
        a, r = self.assets("2026-11-19")
        early = cf.input_checks(a, r, self.state(date(2026, 12, 5)))
        self.assertIn("pending", {row["status"] for row in early})
        self.assertNotIn("stale", {row["status"] for row in early})
        late = cf.input_checks(a, r, self.state(date(2026, 12, 8)))
        stale = {row["input"] for row in late if row["status"] == "stale"}
        self.assertIn("Player box scores", stale)

    def test_a_missing_value_is_unavailable_not_filled_in(self):
        a, r = self.assets("2026-12-03")
        (a / "elo-ratings.json").write_text("{}", encoding="utf-8")
        rows = cf.input_checks(a, r, self.state(date(2026, 12, 9)))
        elo = next(row for row in rows if row["input"].startswith("Points Elo"))
        self.assertEqual(elo["status"], "unavailable")
        self.assertIsNone(elo["have"])

    def test_week_and_game_counts_are_checked(self):
        a, r = self.assets("2026-12-03", outs_week=12, usage_week=12, scored=1)
        rows = {row["input"]: row["status"] for row in cf.input_checks(a, r, self.state(date(2026, 12, 9)))}
        self.assertEqual(rows["Injury Out lists (week)"], "stale")
        self.assertEqual(rows["Usage and snap shares (week)"], "stale")
        self.assertEqual(rows["Player efficiency, injury, rest, weather gate (games scored)"], "stale")

    def test_offseason_flags_nothing(self):
        state = self.state(date(2027, 5, 1))
        self.assertTrue(state["offseason"])
        self.assertIn("Off season", cf.render(state, [], []))

    def test_scheduled_job_failing_or_silent_is_flagged(self):
        now = datetime(2026, 12, 5, 20, 0, tzinfo=timezone.utc)

        def runs(hours_ago_list):
            def fetch(url, token):
                rows = []
                for hours, conclusion in hours_ago_list:
                    at = datetime(2026, 12, 5, 20, 0, tzinfo=timezone.utc).timestamp() - hours * 3600
                    rows.append({"event": "schedule", "conclusion": conclusion,
                                 "created_at": datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")})
                return json.dumps({"workflow_runs": rows})
            return fetch

        ok = cf.run_checks("o/r", None, now, runs([(0.5, "success"), (1, "success")]))
        self.assertEqual({row["status"] for row in ok}, {"ok"})
        old = cf.run_checks("o/r", None, now, runs([(500, "success")]))
        self.assertEqual({row["status"] for row in old}, {"stale"})
        failing = cf.run_checks("o/r", None, now, runs([(0.5, "failure"), (1, "failure"), (1.5, "failure"), (2, "success")]))
        self.assertTrue(all(row["status"] == "stale" and "failed" in row["detail"] for row in failing))


if __name__ == "__main__":
    unittest.main()
