import unittest

from nfl_model_v2 import QbAppearance, SnapAppearance, _shrunk_epa, injury_points, qb_swap_points
from pregame_availability import build_pregame_availability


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


def build(*, schedule=(GAME,), alerts=(ALERT,), injuries=(INJURY,), outs=(OUT,), qbs=QBS, snaps=SNAPS):
    return build_pregame_availability(
        schedule, seasons={2025, 2026}, qb_news={"alerts": alerts}, nfl_outs={"outs": outs},
        injury_rows=injuries, quarterbacks=qbs, snaps=snaps,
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
        mislabeled = dict(INJURY, full_name="S.Starter", position="RB")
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
