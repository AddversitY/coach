import csv
import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nfl_model_v2 import QbAppearance, SnapAppearance, _shrunk_epa, injury_points, qb_swap_points
from pregame_availability import build_pregame_availability, main


GAME = {"game_id": "2025_02_BUF_KC", "season": 2025, "week": 2, "game_type": "REG",
        "home_team": "KC", "away_team": "BUF", "gameday": "2025-09-14", "gametime": "13:00",
        "home_qb_id": "eventual", "home_qb_name": "Eventual Starter"}
ALERT = {"team": "KC", "home": "KC", "away": "BUF", "kickoff": "2025-09-14T17:00Z",
         "starter": "Sam Starter", "backup": "Ben Backup", "status": "Out",
         "reportedAt": "2025-09-14T11:00-04:00", "loggedAt": "2025-09-14T16:00Z",
         "starterRating": 99, "backupRating": 40}
NEXT_GAME = dict(GAME, game_id="2025_03_KC_NYG", week=3, home_team="NYG", away_team="KC",
                 gameday="2025-09-21")
CARRIED_ALERT = dict(ALERT, home="NYG", away="KC", kickoff="2025-09-21T17:00Z")
INJURY = {"season": 2025, "week": 2, "team": "KC", "season_type": "REG", "full_name": "Will Receiver",
          "position": "WR", "report_status": "Out", "date_modified": "2025-09-14T16:30Z"}
OUT = [2025, 2, "KC", "Will Receiver", "WR"]
QBS = [QbAppearance(2024, 18, "KC", "starter", "S.Starter", 90, 18),
       QbAppearance(2025, 1, "KC", "backup", "B.Backup", 30, -3)]
SNAPS = [SnapAppearance(2024, 18, "KC", "Will Receiver", "WR", 0.6),
         SnapAppearance(2025, 1, "KC", "Will Receiver", "WR", 0.8)]


def build(*, schedule=(GAME,), alerts=(ALERT,), injuries=(INJURY,), outs=(OUT,), qbs=QBS, snaps=SNAPS,
          price_observations=()):
    return build_pregame_availability(
        schedule, seasons={2025, 2026}, qb_news={"alerts": alerts}, nfl_outs={"outs": outs},
        injury_rows=injuries, quarterbacks=qbs, snaps=snaps, price_observations=price_observations,
    )


class PregameAvailabilityTest(unittest.TestCase):
    def test_timely_reports_use_prior_qb_strength_and_snap_share(self):
        result = build()
        game = result["games"][0]
        self.assertEqual(game["kickoff"], "2025-09-14T17:00:00+00:00")
        kc = game["teams"]["KC"]
        qb = kc["quarterback"]
        self.assertEqual(qb["reportedStarter"], "Sam Starter")
        self.assertEqual(qb["projectedBackup"], "Ben Backup")
        starter = _shrunk_epa(90, 18, 120, 15)
        backup = _shrunk_epa(30, -3, 120, 15)
        self.assertEqual((qb["starterEpa"], qb["backupEpa"]), (starter, backup))
        self.assertEqual(qb["swapPoints"], qb_swap_points("backup", "starter", backup, starter))
        self.assertIsNone(kc["qbReason"])
        (injury,) = kc["injuries"]
        self.assertEqual(injury["player"], "Will Receiver")
        self.assertAlmostEqual(injury["snapShare"], 0.7)
        self.assertAlmostEqual(injury["injuryPoints"], injury_points("WR", 0.7))
        self.assertEqual(injury["sources"], ["nflverse", "nfl-outs"])
        self.assertIsNone(game["teams"]["BUF"]["injuries"])

    def test_rejects_late_untimed_or_inconsistent_reports(self):
        result = build(alerts=[dict(ALERT, loggedAt="2025-09-14T17:00Z"),
                               dict(ALERT, reportedAt="2025-09-14T17:01Z"),
                               dict(ALERT, reportedAt="2025-09-14T16:59Z"),
                               dict(ALERT, loggedAt="2025-09-14T16:00")],
                       injuries=[dict(INJURY, date_modified=stamp) for stamp in
                                 ("2025-09-14T17:00Z", "2025-09-14T17:01Z", "2025-09-14", "")])
        kc = result["games"][0]["teams"]["KC"]
        self.assertIsNone(kc["quarterback"])
        self.assertIsNone(kc["injuries"])
        rejected = result["coverage"][2025]["rejectedReports"]
        self.assertEqual(rejected["qb-news"], {"at_or_after_kickoff": 2, "report_after_observation": 1,
                                              "unverified_timestamp": 1})
        self.assertEqual(rejected["nflverse"], {"at_or_after_kickoff": 2, "unverified_timestamp": 2})
        self.assertEqual(rejected["nfl-outs"], {"unverified_timestamp": 1})

    def test_cli_prefers_cached_kickoff_and_rejects_unresolved_conflicts(self):
        game = dict(GAME, game_id="2026_12_NE_LAC", season=2026, week=12, home_team="LAC", away_team="NE",
                    gameday="2026-11-29", gametime="20:20")
        kickoff = "2026-11-29T21:05:00Z"
        price = {"eventId": "nflverse:2026_12_NE_LAC", "home": "LAC", "away": "NE", "kickoff": kickoff}
        alerts = [dict(ALERT, team=team, home="LAC", away="NE", kickoff=kickoff, starter=starter, backup=None,
                       reportedAt="2026-11-28T15:00Z", loggedAt="2026-11-28T16:00Z")
                  for team, starter in (("NE", "Drake Maye"), ("LAC", "Justin Herbert"))]
        late = dict(INJURY, season=2026, week=12, team="LAC", date_modified="2026-11-29T22:00Z")

        def write_csv(path, row):
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=row.keys())
                writer.writeheader()
                writer.writerow(row)

        def run_cli(root, cache, *args):
            stdout = StringIO()
            argv = ["pregame_availability.py", "--cache", str(cache), "--seasons", "2026", *args]
            with patch("pregame_availability.ROOT", root), patch("sys.argv", argv), redirect_stdout(stdout):
                main()
            return json.loads(stdout.getvalue())

        with TemporaryDirectory() as temp:
            root = Path(temp)
            for directory in ("tools", "assets", "cache"):
                (root / directory).mkdir()
            cache = root / "cache"
            bundled = root / "tools" / "nfl-games-source.csv"
            write_csv(bundled, game)
            write_csv(cache / "injuries_2026.csv", late)
            for filename, payload in (("qb-news.json", {"alerts": alerts}), ("nfl-outs.json", {"outs": []}),
                                      ("price-history.json", {"observations": [price]})):
                (root / "assets" / filename).write_text(json.dumps(payload), encoding="utf-8")
            no_cache = run_cli(root, cache)
            write_csv(cache / "games.csv", dict(game, gametime="16:05"))
            refreshed = run_cli(root, cache)
            explicit_bundled = run_cli(root, cache, "--schedule", str(bundled))

        self.assertEqual(no_cache, explicit_bundled)
        conflict = no_cache["games"][0]
        self.assertIsNone(conflict["kickoff"])
        for team in conflict["teams"].values():
            self.assertIsNone(team["quarterback"])
            self.assertEqual(team["qbReason"], "conflicting_kickoff")
            self.assertIsNone(team["injuries"])
            self.assertEqual(team["injuryReason"], "conflicting_kickoff")
        self.assertEqual(no_cache["coverage"]["2026"]["rejectedReports"]["nflverse"], {"conflicting_kickoff": 1})

        verified = refreshed["games"][0]
        self.assertEqual(verified["kickoff"], "2026-11-29T21:05:00+00:00")
        for team, starter in (("NE", "Drake Maye"), ("LAC", "Justin Herbert")):
            self.assertEqual(verified["teams"][team]["quarterback"]["reportedStarter"], starter)
            self.assertEqual(verified["teams"][team]["qbReason"], "missing_projected_backup")
        self.assertIsNone(verified["teams"]["LAC"]["injuries"])
        self.assertEqual(refreshed["coverage"]["2026"]["rejectedReports"]["nflverse"], {"at_or_after_kickoff": 1})

    def test_kickoff_comparison_requires_matching_event_and_consistent_saved_times(self):
        price = {"eventId": f"nflverse:{GAME['game_id']}", "home": "KC", "away": "BUF", "kickoff": ALERT["kickoff"]}
        conflicting = dict(price, kickoff="2025-09-14T18:00Z")
        unrelated = [dict(conflicting, away="NYJ"), dict(conflicting, eventId="nflverse:2025_03_BUF_KC")]
        verified = build(price_observations=[price, *unrelated])["games"][0]
        self.assertIsNotNone(verified["teams"]["KC"]["quarterback"])
        conflict = build(price_observations=[price, conflicting])["games"][0]
        self.assertIsNone(conflict["kickoff"])
        self.assertEqual(conflict["teams"]["KC"]["qbReason"], "conflicting_kickoff")

    def test_saved_event_with_its_own_id_must_agree_with_the_schedule_kickoff(self):
        # Saved Odds API event for 2026_11_PIT_PHI: 18:00 UTC; bundled schedule: 16:25 ET (21:25 UTC).
        game = dict(GAME, game_id="2026_11_PIT_PHI", season=2026, week=11, home_team="PHI", away_team="PIT",
                    gameday="2026-11-22", gametime="16:25")
        price = {"eventId": "cbe45bafcc2615fc1d96cbc12840377a", "home": "PHI", "away": "PIT",
                 "kickoff": "2026-11-22T18:00:00Z"}
        alert = dict(ALERT, team="PIT", home="PHI", away="PIT", kickoff="2026-11-22T21:25Z",
                     reportedAt="2026-11-22T20:00Z", loggedAt="2026-11-22T20:00Z")
        late = dict(INJURY, season=2026, week=11, team="PIT", date_modified="2026-11-22T20:00Z")
        qbs = [QbAppearance(2026, 10, "PIT", "starter", "S.Starter", 90, 18),
               QbAppearance(2026, 10, "PIT", "backup", "B.Backup", 30, -3)]

        def run(*prices):
            return build(schedule=[game], alerts=[alert], injuries=[late], outs=[], qbs=qbs,
                         price_observations=list(prices))

        # Without the saved event, the 20:00 UTC reports would look timely.
        self.assertIsNotNone(run()["games"][0]["teams"]["PIT"]["quarterback"])
        result = run(price, dict(price, kickoff="2026-11-22T18:05:00Z"))
        conflict = result["games"][0]
        self.assertIsNone(conflict["kickoff"])
        pit = conflict["teams"]["PIT"]
        self.assertIsNone(pit["quarterback"])
        self.assertEqual(pit["qbReason"], "conflicting_kickoff")
        self.assertIsNone(pit["injuries"])
        rejected = result["coverage"][2026]["rejectedReports"]
        # The alert's kickoff no longer identifies a verified fixture.
        self.assertEqual(rejected["qb-news"], {"wrong_or_ambiguous_game": 1})
        self.assertEqual(rejected["nflverse"], {"conflicting_kickoff": 1})
        # Agreeing times, another week's fixture or swapped teams do not create a conflict.
        for other in (dict(price, kickoff="2026-11-22T21:25:00Z"), dict(price, kickoff="2026-11-29T18:00:00Z"),
                      dict(price, home="PIT", away="PHI")):
            with self.subTest(price=other):
                self.assertEqual(run(other)["games"][0]["kickoff"], "2026-11-22T21:25:00+00:00")

    def test_saved_event_that_could_belong_to_two_fixtures_rejects_both(self):
        rematch = dict(GAME, game_id="2025_19_BUF_KC", week=19, game_type="WC", gameday="2025-09-20")
        midway = {"eventId": "odds-event", "home": "KC", "away": "BUF", "kickoff": "2025-09-17T17:00Z"}
        result = build(schedule=[GAME, rematch], alerts=[], injuries=[], outs=[], price_observations=[midway])
        self.assertEqual([game["kickoff"] for game in result["games"]], [None, None])
        untimed = dict(rematch, gameday="", gametime="")
        matching = dict(midway, kickoff=ALERT["kickoff"])
        result = build(schedule=[GAME, untimed], alerts=[], injuries=[], outs=[], price_observations=[matching])
        self.assertIsNone(result["games"][0]["kickoff"])
        self.assertEqual(result["games"][0]["teams"]["KC"]["qbReason"], "conflicting_kickoff")

    def test_wrong_fixture_or_team_never_matches(self):
        result = build(alerts=[dict(ALERT, team="NYJ"), dict(ALERT, away="NYJ"),
                               dict(ALERT, home="BUF", away="KC"), dict(ALERT, kickoff="2025-09-14T17:01Z")],
                       injuries=[dict(INJURY, team="NYJ"), dict(INJURY, week=1),
                                 dict(INJURY, season_type="POST"), dict(INJURY, game_id="2025_02_NYJ_KC")],
                       outs=[[2025, 3, "KC", "Will Receiver", "WR"]])
        kc = result["games"][0]["teams"]["KC"]
        self.assertIsNone(kc["quarterback"])
        self.assertIsNone(kc["injuries"])
        rejected = result["coverage"][2025]["rejectedReports"]
        self.assertEqual(rejected["qb-news"]["wrong_or_ambiguous_game"], 4)
        self.assertEqual(rejected["nflverse"]["wrong_or_ambiguous_game"], 4)
        self.assertEqual(rejected["nfl-outs"]["wrong_or_ambiguous_game"], 1)

    def test_postseason_reports_match_round_or_post_and_require_the_right_fixture(self):
        for week, round_type in enumerate(("WC", "DIV", "CON", "SB"), start=19):
            game = dict(GAME, game_id=f"2025_{week}_BUF_KC", week=week, game_type=round_type,
                        gameday="2026-01-25")
            report = dict(INJURY, week=week, game_id=game["game_id"], date_modified="2026-01-25T16:30Z")
            for game_type in (round_type, "POST"):
                with self.subTest(round_type=round_type, report_type=game_type):
                    result = build(schedule=[game], injuries=[dict(report, season_type="", game_type=game_type)],
                                   alerts=[], outs=[])
                    self.assertEqual(result["games"][0]["teams"]["KC"]["injuries"][0]["player"], "Will Receiver")
            wrong_round = "DIV" if round_type == "WC" else "WC"
            mismatched = [dict(report, season_type=wrong_round), dict(report, season_type="REG"),
                          dict(report, season_type=round_type, game_id=f"2025_{week}_NYJ_KC")]
            result = build(schedule=[game], injuries=mismatched, alerts=[], outs=[])
            self.assertIsNone(result["games"][0]["teams"]["KC"]["injuries"])
            self.assertEqual(result["coverage"][2025]["rejectedReports"]["nflverse"]["wrong_or_ambiguous_game"], 3)

    def test_weekly_report_requires_a_unique_game(self):
        other = dict(GAME, game_id="2025_02_NYJ_KC", away_team="NYJ", gameday="2025-09-15")
        result = build(schedule=[GAME, other], injuries=[INJURY, dict(INJURY, game_id=GAME["game_id"])])
        first, second = (game["teams"]["KC"] for game in result["games"])
        self.assertEqual(len(first["injuries"]), 1)
        self.assertIsNone(second["injuries"])
        self.assertEqual(result["coverage"][2025]["rejectedReports"]["nflverse"]["wrong_or_ambiguous_game"], 1)

    def test_qb_report_is_stale_after_an_intervening_game_even_if_logged_again(self):
        seen_again = dict(CARRIED_ALERT, loggedAt="2025-09-21T16:00Z")
        result = build(schedule=[NEXT_GAME, GAME], alerts=[ALERT, CARRIED_ALERT, seen_again])
        first, second = (game["teams"]["KC"] for game in result["games"])
        self.assertIsNone(first["qbReason"])
        self.assertIsNone(second["quarterback"])
        self.assertEqual(result["coverage"][2025]["rejectedReports"]["qb-news"]["stale_qb_report"], 2)

    def test_game_with_conflicting_kickoff_still_blocks_stale_alert_for_next_game(self):
        price = {"eventId": f"nflverse:{GAME['game_id']}", "home": "KC", "away": "BUF",
                 "kickoff": "2025-09-14T18:00Z"}
        alert = dict(CARRIED_ALERT, reportedAt="2025-09-14T17:30Z", loggedAt="2025-09-21T16:00Z")
        result = build(schedule=[GAME, NEXT_GAME], alerts=[alert], price_observations=[price])
        self.assertIsNone(result["games"][0]["kickoff"])
        self.assertIsNone(result["games"][1]["teams"]["KC"]["quarterback"])
        self.assertEqual(result["coverage"][2025]["rejectedReports"]["qb-news"], {"stale_qb_report": 1})

    def test_previous_game_without_a_kickoff_time_still_blocks_stale_alert(self):
        fresh = dict(CARRIED_ALERT, reportedAt="2025-09-18T15:00Z", loggedAt="2025-09-21T16:00Z")
        for previous, alert, stale in ((dict(GAME, gametime=""), CARRIED_ALERT, True),
                                       (dict(GAME, gametime=""), fresh, False),
                                       (dict(GAME, gameday="", gametime=""), fresh, True)):
            with self.subTest(previous=previous, alert=alert):
                result = build(schedule=[previous, NEXT_GAME], alerts=[alert], injuries=[], outs=[])
                kc = result["games"][1]["teams"]["KC"]
                rejected = result["coverage"][2025]["rejectedReports"]["qb-news"]
                if stale:
                    self.assertIsNone(kc["quarterback"])
                    self.assertEqual(rejected, {"stale_qb_report": 1})
                else:
                    self.assertIsNone(kc["qbReason"])
                    self.assertLess(kc["quarterback"]["swapPoints"], 0)

    def test_corroboration_and_qb_exclusion_require_qb_identity(self):
        report = dict(INJURY, week=3, full_name="S.Starter", position="QB", report_status="Doubtful",
                      game_id=NEXT_GAME["game_id"], date_modified="2025-09-20T16:30Z")
        for injury, credible in ((report, True), (dict(report, gsis_id="starter", position="RB"), True),
                                 (dict(report, position="WR"), False), (dict(report, gsis_id="other"), False),
                                 (dict(report, gsis_id="backup"), False)):
            with self.subTest(injury=injury):
                result = build(schedule=[GAME, NEXT_GAME], alerts=[CARRIED_ALERT], injuries=[injury], outs=[])
                kc = result["games"][1]["teams"]["KC"]
                if credible:
                    self.assertEqual(kc["quarterback"]["corroboratedAt"], "2025-09-20T16:30:00+00:00")
                else:
                    self.assertIsNone(kc["quarterback"])
                    self.assertEqual(result["coverage"][2025]["rejectedReports"]["qb-news"],
                                     {"stale_qb_report": 1})
        receiver = dict(INJURY, full_name="S.Starter", position="WR")
        for injury, kept in ((receiver, True), (dict(receiver, gsis_id="receiver"), True),
                             (dict(receiver, gsis_id="starter"), False)):
            with self.subTest(injury=injury):
                kc = build(injuries=[INJURY, injury], outs=[])["games"][0]["teams"]["KC"]
                self.assertEqual("S.Starter" in [row["player"] for row in kc["injuries"]], kept)
                self.assertLess(kc["quarterback"]["swapPoints"], 0)

    def test_later_game_requires_a_fresh_qb_alert_or_a_timely_matching_injury_report(self):
        report = dict(INJURY, week=3, full_name="Sam Starter", position="QB", report_status="Doubtful",
                      game_id=NEXT_GAME["game_id"], date_modified="2025-09-20T16:30Z")
        result = build(schedule=[GAME, NEXT_GAME], alerts=[CARRIED_ALERT], injuries=[report])
        kc = result["games"][1]["teams"]["KC"]
        self.assertIsNone(kc["qbReason"])
        self.assertEqual(kc["quarterback"]["corroboratedAt"], "2025-09-20T16:30:00+00:00")
        self.assertEqual(kc["quarterback"]["corroboratedStatus"], "doubtful")
        for other in (dict(report, date_modified="2025-09-14T16:30Z"),
                      dict(report, date_modified="2025-09-21T17:00Z"), dict(report, report_status="Active"),
                      dict(report, full_name="Some Other QB"), dict(report, game_id=GAME["game_id"])):
            with self.subTest(report=other):
                result = build(schedule=[GAME, NEXT_GAME], alerts=[CARRIED_ALERT], injuries=[other])
                self.assertIsNone(result["games"][1]["teams"]["KC"]["quarterback"])
        fresh = dict(CARRIED_ALERT, reportedAt="2025-09-21T15:00Z", loggedAt="2025-09-21T16:00Z")
        result = build(schedule=[GAME, NEXT_GAME], alerts=[fresh], injuries=[])
        self.assertIsNone(result["games"][1]["teams"]["KC"]["qbReason"])

    def test_ambiguous_starter_or_backup_is_unavailable(self):
        for other in (dict(ALERT, starter="Other Starter"), dict(ALERT, backup="Other Backup")):
            with self.subTest(other=other):
                result = build(alerts=[ALERT, other])
                kc = result["games"][0]["teams"]["KC"]
                self.assertIsNone(kc["quarterback"])
                self.assertEqual(kc["qbReason"], "ambiguous_starter")
        result = build(qbs=QBS + [QbAppearance(2025, 1, "KC", "other", "B.Backup", 5, 1)])
        self.assertEqual(result["games"][0]["teams"]["KC"]["qbReason"], "ambiguous_starter")

    def test_qb_suffix_matches_abbreviated_surname_and_requires_unique_history(self):
        game = dict(GAME, home_team="ATL", game_id="2025_02_BUF_ATL")
        alert = dict(ALERT, home="ATL", team="ATL", starter="Michael Penix Jr.", backup="Cooper Rush")
        penix = QbAppearance(2024, 18, "ATL", "penix", "M.Penix", 90, 18)
        rush = QbAppearance(2025, 1, "ATL", "rush", "C.Rush", 30, -3)
        jones = QbAppearance(2025, 1, "ATL", "jones", "M.Jones Jr.", 20, 0)
        for history, reason in (([penix, rush, jones], None), ([rush, jones], "missing_prior_qb_history"),
                                ([penix, rush, QbAppearance(2025, 1, "ATL", "other", "M.Penix Jr.", 20, 0)],
                                 "ambiguous_starter")):
            with self.subTest(reason=reason):
                result = build(schedule=[game], alerts=[alert], injuries=[], outs=[], qbs=history)
                atl = result["games"][0]["teams"]["ATL"]
                self.assertEqual(atl["qbReason"], reason)
                if reason is None:
                    self.assertEqual(atl["quarterback"]["starterEpa"], _shrunk_epa(90, 18, 140, 15))
                elif reason == "missing_prior_qb_history":
                    self.assertNotIn("swapPoints", atl["quarterback"])
                else:
                    self.assertIsNone(atl["quarterback"])
                    self.assertEqual(result["coverage"][2025]["qbProjected"], 0)

    def test_multi_initial_names_match_abbreviations_and_reject_ambiguity(self):
        for team, starter, backup, short in (("HOU", "C.J. Stroud", "Davis Mills", "C.Stroud"),
                                             ("MIN", "J.J. McCarthy", "Carson Wentz", "J.McCarthy")):
            game = dict(GAME, home_team=team, game_id=f"2025_02_BUF_{team}")
            alert = dict(ALERT, home=team, team=team, starter=starter, backup=backup)
            backup_short = f"{backup[0]}.{backup.split()[-1]}"
            history = [QbAppearance(2025, 1, team, "starter", short, 90, 18),
                       QbAppearance(2025, 1, team, "backup", backup_short, 30, -3)]
            other = QbAppearance(2025, 1, team, "other", starter, 5, 1)
            for alert_, qbs, reason in ((alert, history, None), (dict(alert, starter=short), history, None),
                                        (alert, [*history, other], "ambiguous_starter"),
                                        (dict(alert, backup=short), history, "ambiguous_starter")):
                with self.subTest(starter=alert_["starter"], backup=alert_["backup"], reason=reason):
                    result = build(schedule=[game], alerts=[alert_], injuries=[], outs=[], qbs=qbs)
                    side = result["games"][0]["teams"][team]
                    self.assertEqual(side["qbReason"], reason)
                    if reason is None:
                        self.assertEqual(side["quarterback"]["starterEpa"], _shrunk_epa(90, 18, 120, 15))
                    else:
                        self.assertIsNone(side["quarterback"])

    def test_partial_qb_projections_require_unambiguous_distinct_identities(self):
        ambiguous = [QbAppearance(2025, 1, "KC", "other", "S.Starter", 5, 1)]
        for backup, history in (("S.Starter", []), (None, QBS + ambiguous), ("Steve Starter", QBS)):
            with self.subTest(backup=backup):
                result = build(alerts=[dict(ALERT, backup=backup)], qbs=history)
                kc = result["games"][0]["teams"]["KC"]
                self.assertIsNone(kc["quarterback"])
                self.assertEqual(kc["qbReason"], "ambiguous_starter")
                self.assertEqual(result["coverage"][2025]["qbProjected"], 0)

    def test_eventual_starter_and_current_or_later_participation_have_no_effect(self):
        baseline = build()
        changed = build(
            schedule=[dict(GAME, home_qb_id="backup", home_qb_name="B.Backup", away_qb_id="other")],
            qbs=QBS + [QbAppearance(2025, 2, "KC", "backup", "Ben Backup", 100, 200),
                        QbAppearance(2025, 3, "BUF", "future", "New QB", 100, 100)],
            snaps=SNAPS + [SnapAppearance(2025, 2, "KC", "Will Receiver", "WR", 1.0),
                           SnapAppearance(2025, 3, "KC", "Will Receiver", "WR", 0.1)],
        )
        self.assertEqual(baseline, changed)
        kc = build(alerts=[], qbs=QBS)["games"][0]["teams"]["KC"]
        self.assertIsNone(kc["quarterback"])

    def test_qb_absences_and_duplicate_reports_do_not_add_injury_weights(self):
        qb = dict(INJURY, full_name="Sam Starter", position="QB")
        mislabeled = dict(INJURY, full_name="S.Starter", position="RB", gsis_id="starter")
        result = build(alerts=[ALERT, ALERT], injuries=[INJURY, INJURY, qb, mislabeled],
                       outs=[OUT, OUT, [2025, 2, "KC", "Sam Starter", "QB"]],
                       snaps=SNAPS + [SnapAppearance(2025, 1, "KC", "Sam Starter", "QB", 1.0)])
        kc = result["games"][0]["teams"]["KC"]
        self.assertLess(kc["quarterback"]["swapPoints"], 0)
        self.assertEqual([injury["player"] for injury in kc["injuries"]], ["Will Receiver"])
        self.assertEqual(result["coverage"][2025]["absences"], 1)

    def test_injured_receiver_who_threw_a_pass_keeps_his_injury_weight(self):
        passer = QbAppearance(2025, 1, "KC", "receiver", "W.Receiver", 1, 0.5)
        result = build(qbs=QBS + [passer])
        (injury,) = result["games"][0]["teams"]["KC"]["injuries"]
        self.assertEqual(injury["player"], "Will Receiver")
        self.assertAlmostEqual(injury["injuryPoints"], injury_points("WR", 0.7))

    def test_backup_with_an_absence_status_does_not_trigger_a_guess(self):
        for status in ("Out", "Doubtful", "Injured Reserve", "Suspension", "Physically Unable to Perform"):
            with self.subTest(status=status):
                backup = dict(INJURY, full_name="Ben Backup", position="QB", report_status=status)
                result = build(injuries=[INJURY, backup])
                kc = result["games"][0]["teams"]["KC"]
                self.assertIsNone(kc["quarterback"])
                self.assertEqual(kc["qbReason"], "projected_backup_out")

    def test_simultaneous_out_and_active_reports_block_either_quarterback(self):
        for player, reason in (("Sam Starter", "conflicting_starter_status"),
                               ("Ben Backup", "conflicting_backup_status")):
            with self.subTest(player=player):
                out = dict(INJURY, full_name=player, position="QB")
                result = build(injuries=[INJURY, out, dict(out, report_status="Active")])
                kc = result["games"][0]["teams"]["KC"]
                self.assertIsNone(kc["quarterback"])
                self.assertEqual(kc["qbReason"], reason)
                self.assertEqual([injury["player"] for injury in kc["injuries"]], ["Will Receiver"])
                self.assertEqual(result["coverage"][2025]["rejectedReports"]["nflverse"]["conflicting_player_status"], 1)

    def test_conflicting_pregame_starter_status_blocks_projection(self):
        active = dict(INJURY, full_name="Sam Starter", position="QB", report_status="Available")
        kc = build(injuries=[active])["games"][0]["teams"]["KC"]
        self.assertIsNone(kc["quarterback"])
        self.assertEqual(kc["qbReason"], "conflicting_starter_status")
        older = dict(active, date_modified="2025-09-14T14:00Z")
        kc = build(injuries=[older])["games"][0]["teams"]["KC"]
        self.assertIsNone(kc["qbReason"])

    def test_latest_eligible_status_controls_and_conflicts_are_unavailable(self):
        earlier = dict(INJURY, date_modified="2025-09-14T16:15Z")
        cleared = dict(INJURY, report_status="Questionable")
        late = dict(INJURY, date_modified="2025-09-14T17:01Z")
        kc = build(injuries=[earlier, cleared, late])["games"][0]["teams"]["KC"]
        self.assertEqual(kc["injuries"], [])
        result = build(injuries=[INJURY, cleared])
        self.assertIsNone(result["games"][0]["teams"]["KC"]["injuries"])
        self.assertEqual(result["coverage"][2025]["rejectedReports"]["nflverse"]["conflicting_player_status"], 1)

    def test_coverage_and_missing_reasons_are_season_specific(self):
        other = dict(GAME, game_id="2026_02_BUF_KC", season=2026, gameday="2026-09-13", gametime="")
        result = build(schedule=[GAME, other], qbs=[], snaps=[])
        kc = result["games"][0]["teams"]["KC"]
        self.assertEqual(kc["qbReason"], "missing_prior_qb_history")
        self.assertNotIn("swapPoints", kc["quarterback"])
        self.assertIsNone(kc["injuries"][0]["snapShare"])
        self.assertIsNone(kc["injuries"][0]["injuryPoints"])
        first, second = (result["coverage"][season] for season in (2025, 2026))
        self.assertEqual((first["teamGames"], second["teamGames"]), (2, 2))
        self.assertEqual((first["qbProjected"], first["qbRated"], first["injuryReports"]), (1, 0, 1))
        self.assertEqual(first["missing"]["missing_prior_snap_history"], 1)
        self.assertEqual(second["missing"], {"qb.missing_kickoff": 2, "injuries.missing_kickoff": 2})


if __name__ == "__main__":
    unittest.main()
