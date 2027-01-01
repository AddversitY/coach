import unittest

import numpy as np
import pandas as pd

from elo_backtest import logistic_fit, logistic_predict, ridge_fit, ridge_predict
from elo_props import over_chance
from elo_ideas_backtest import beats_current, ship_decision
from elo_ratings import (
    Params, RatingBook, continuity_keep_factors, kalman_update, mismatch_margin,
    points_observation, run_team_ratings, week_index,
)


def tiny_schedule():
    rows = []
    teams = ["AAA", "BBB", "CCC", "DDD"]
    for season in (2020, 2021):
        for week in range(1, 5):
            for i in range(0, 4, 2):
                h, a = teams[(i + week) % 4], teams[(i + week + 1) % 4]
                rows.append({"game_id": f"{season}_{week:02d}_{a}_{h}", "season": season, "week": week,
                             "gameday": f"{season}-09-{week + 10}", "home_team": h, "away_team": a,
                             "home_score": 24, "away_score": 17, "result": 7, "total": 41, "location": "Home",
                             "home_qb_id": f"qb{h}", "away_qb_id": f"qb{a}", "home_rest": 7, "away_rest": 7,
                             "div_game": 0, "roof": "outdoors", "temp": 60, "wind": 5, "spread_line": 3.0,
                             "total_line": 44.0, "home_moneyline": -150, "away_moneyline": 130})
    return pd.DataFrame(rows)


def tiny_team_games(games, strong="AAA"):
    rows = []
    for g in games.itertuples():
        for t in (g.home_team, g.away_team):
            good = t == strong
            rows.append({"game_id": g.game_id, "team": t, "pass_epa": 30.0 * (0.3 if good else 0.0), "pass_n": 30,
                         "run_epa": 0.0, "run_n": 25, "passer": f"qb{t}", "st_epa": 0.0})
    return pd.DataFrame(rows)


class KalmanTest(unittest.TestCase):
    def test_update_moves_toward_observation_and_shrinks_variance(self):
        a, b = RatingBook(0.01, 0.0, 1.0), RatingBook(0.04, 0.0, 1.0)
        kalman_update([(a, "x", 1), (b, "y", 1)], 1.0, 0.0, 0.05, 2020, 1)
        ma, va = a.mean["x"], a.var["x"]
        mb, vb = b.mean["y"], b.var["y"]
        self.assertGreater(ma, 0)
        self.assertGreater(mb, ma)  # the less certain rating moves more
        self.assertLess(va, 0.01)
        self.assertAlmostEqual(ma / mb, 0.25, places=6)

    def test_opponent_sign(self):
        off, de = RatingBook(0.01, 0.0, 1.0), RatingBook(0.01, 0.0, 1.0)
        kalman_update([(off, "o", 1), (de, "d", -1)], 1.0, 0.0, 0.1, 2020, 1)
        self.assertGreater(off.mean["o"], 0)
        self.assertLess(de.mean["d"], 0)

    def test_season_regression(self):
        book = RatingBook(0.01, 0.0, 0.5)
        book.set("x", 2020, 1, 0.2, 0.001)
        m, v = book.get("x", 2021, 30)
        self.assertAlmostEqual(m, 0.1)
        self.assertGreater(v, 0.001)
        self.assertLessEqual(v, 0.01)


class NoLookaheadTest(unittest.TestCase):
    def test_week_features_ignore_that_week(self):
        games = tiny_schedule()
        tg = tiny_team_games(games)
        base, _ = run_team_ratings(games, tg, Params())
        changed = games.copy()
        target = changed.index[(changed.season == 2021) & (changed.week == 3)][0]
        changed.loc[target, ["home_score", "result"]] = [60, 43]
        after, _ = run_team_ratings(changed, tg, Params())
        cols = ["f_pass", "f_run", "f_pts", "f_qb"]
        same = base[(base.season < 2021) | (base.week <= 3)]
        np.testing.assert_allclose(same[cols].values, after.loc[same.index, cols].values)
        later = base.index[(base.season == 2021) & (base.week == 4)]
        self.assertFalse(np.allclose(base.loc[later, "f_pts"], after.loc[later, "f_pts"]))

    def test_strong_team_rates_higher(self):
        games = tiny_schedule()
        _, tr = run_team_ratings(games, tiny_team_games(games), Params())
        cast = {t: tr.cast.get(t, 2021, 0)[0] + tr.qb.get(f"qb{t}", 2021, 0)[0] for t in ("AAA", "BBB", "CCC", "DDD")}
        self.assertEqual(max(cast, key=cast.get), "AAA")


class FitTest(unittest.TestCase):
    def test_ridge_recovers_line(self):
        rng = np.random.default_rng(1)
        x = rng.normal(size=(500, 2))
        y = 3 + 2 * x[:, 0] - x[:, 1] + rng.normal(scale=0.1, size=500)
        beta = ridge_fit(x, y, lam=0.0)
        np.testing.assert_allclose(beta, [3, 2, -1], atol=0.05)
        self.assertAlmostEqual(float(ridge_predict(beta, np.array([[0.0, 0.0]]))[0]), 3, delta=0.05)

    def test_logistic_is_calibrated_on_coin(self):
        rng = np.random.default_rng(2)
        x = rng.normal(size=(2000, 1))
        y = (rng.random(2000) < 0.5).astype(float)
        p = logistic_predict(logistic_fit(x, y), x)
        self.assertLess(abs(p.mean() - 0.5), 0.03)

    def test_over_chance_falls_as_line_rises(self):
        rng = np.random.default_rng(3)
        hp = rng.uniform(20, 80, 3000)
        ha = hp * rng.gamma(4, 0.25, 3000)
        lo, hi = over_chance(50, 30.5, hp, ha), over_chance(50, 70.5, hp, ha)
        self.assertGreater(lo, 0.5)
        self.assertLess(hi, 0.5)
        self.assertTrue(0 < hi < lo < 1)


if __name__ == "__main__":
    unittest.main()


class SkillTest(unittest.TestCase):
    def test_features_use_only_earlier_games(self):
        import elo_skill as sk
        cols = sorted({c for n, d, _ in sk.RATES.values() for c in (n, d) if c} - {"routes"})
        rows = []
        for week, yards in ((1, 10.0), (2, 200.0), (3, 0.0)):
            row = {c: 0.0 for c in cols}
            row.update({"player": "p", "game_id": f"g{week}", "season": 2024, "week": week, "posteam": "AAA",
                        "defteam": "BBB", "rec_yds": yards, "targets": 5.0, "team_db": 30.0, "snap_pct": 1.0})
            for c in sk.NGS:
                row[c] = np.nan
            rows.append(row)
        f = sk.decayed_features(pd.DataFrame(rows))
        self.assertEqual(f.loc[0, "ypt_raw"], 0.0)          # nothing known before week 1
        self.assertAlmostEqual(f.loc[1, "ypt_raw"], 10.0)    # week 2 sees only week 1
        self.assertGreater(f.loc[2, "ypt_raw"], 200.0)       # week 3 sees weeks 1-2, not week 3

    def test_percentile_scale(self):
        import elo_skill as sk
        v = pd.Series([1.0, 2.0, 3.0, 4.0])
        grp = pd.Series(["WR"] * 4)
        self.assertEqual(list(sk.percentile_40_99(v, grp)), [55.0, 70.0, 84.0, 99.0])
        self.assertEqual(list(sk.percentile_40_99(v, grp, higher=False)), [99.0, 84.0, 70.0, 55.0])


class TrenchTest(unittest.TestCase):
    def test_good_blockers_and_rushers_rate_positive(self):
        from elo_trenches import TrenchRatings
        tr = TrenchRatings()
        good_ol = {"ol": [("ol_good", 1.0)], "qb": [("qb_a", 1.0)]}
        bad_ol = {"ol": [("ol_bad", 1.0)], "qb": [("qb_b", 1.0)]}
        for week in range(1, 9):
            # Few sacks+hits on the good line, many against the bad line, same rusher.
            tr.update(good_ol, [("rusher", 1.0)], "pass_pro", 1, 40, 2024, week)
            tr.update(bad_ol, [("rusher", 1.0)], "pass_pro", 12, 40, 2024, week)
        book = tr.books[("ol", "pass_pro")]
        self.assertGreater(book.get("ol_good", 2024, 9)[0], 0)
        self.assertLess(book.get("ol_bad", 2024, 9)[0], 0)


class AngleTest(unittest.TestCase):
    def test_pregame_walk_uses_only_earlier_weeks(self):
        import elo_angles as ea
        obs = pd.DataFrame({"season": [2024, 2024, 2024], "week": [1, 2, 3], "key": [("AAA", "o", "red")] * 3,
                            "s": [10.0, 10.0, -50.0], "n": [10.0, 10.0, 10.0]})
        obs = pd.concat([obs, pd.DataFrame({"season": [2024] * 3, "week": [1, 2, 3], "key": [("BBB", "o", "red")] * 3,
                                            "s": [0.0, 0.0, 0.0], "n": [10.0, 10.0, 10.0]})], ignore_index=True)
        q = pd.DataFrame({"season": [2024, 2024, 2024], "week": [1, 3, 4], "key": [("AAA", "o", "red")] * 3})
        v = ea.pregame_walk(obs, q, k=5)
        self.assertEqual(v[0], 0.0)          # nothing known before week 1
        self.assertGreater(v[1], 0.0)        # weeks 1-2 were good, week 3 not yet seen
        self.assertLess(v[2], v[1])          # week 3's bad game counts by week 4

    def test_priors_are_per_kind(self):
        import elo_angles as ea
        self.assertEqual(ea._group(("AAA", "o", "deep")), ("o", "deep"))
        self.assertEqual(ea._group(("qb", "x")), "qb")
        self.assertEqual(ea._group(("pair", "q", "r")), "all")

    def test_travel_and_body_clock(self):
        import elo_angles as ea
        self.assertAlmostEqual(ea.miles(ea.TEAM_SITE["NYG"], ea.TEAM_SITE["NYJ"]), 0.0)
        self.assertGreater(ea.miles(ea.TEAM_SITE["SEA"], ea.TEAM_SITE["MIA"]), 2500)
        g = pd.DataFrame([{"game_id": "2024_05_SEA_NYG", "home_team": "NYG", "away_team": "SEA", "stadium_id": "NYC01",
                           "location": "Home", "gametime": "13:00", "home_rest": 7, "away_rest": 4}])
        t = ea.travel_rows(g).iloc[0]
        self.assertEqual(t.away_early, 1.0)   # 10 AM on a West Coast body clock
        self.assertEqual(t.home_early, 0.0)
        self.assertEqual(t.away_tz, 3)
        london = pd.DataFrame([{"game_id": "x", "home_team": "JAX", "away_team": "BUF", "stadium_id": "LON02",
                                "location": "Neutral", "gametime": "09:30", "home_rest": 7, "away_rest": 7}])
        self.assertGreater(ea.travel_rows(london).iloc[0].home_miles, 3000)


def _score(ratings_brier, ratings_log, blend_brier, blend_log, cover_brier, cover_log):
    return {
        "win": {"ratingsBrier": ratings_brier, "ratingsLogLoss": ratings_log,
                "blendBrier": blend_brier, "blendLogLoss": blend_log},
        "cover": {"brier": cover_brier, "logLoss": cover_log},
    }


class NewIdeaTest(unittest.TestCase):
    def test_clip_still_caps_blowouts_and_curve_does_not(self):
        self.assertEqual(Params().mov_curve, "mismatch")
        self.assertEqual(Params().continuity_spread, 0.0)
        clip = Params(mov_curve="clip")
        self.assertEqual(points_observation(40, 0, clip), 28)
        self.assertEqual(points_observation(-40, 0, clip), -28)
        self.assertAlmostEqual(mismatch_margin(10, 0), 10)
        self.assertAlmostEqual(mismatch_margin(-10, 0), -10)
        # Same 28-point win. The upset (dog by 14) is a bigger surprise than the favorite's blowout.
        expected = mismatch_margin(28, 14)
        upset = mismatch_margin(28, -14)
        self.assertGreater(abs(upset - (-14)), abs(expected - 14))
        self.assertLess(abs(expected - 14), 28 - 14)

    def test_upset_moves_the_points_rating_more(self):
        def home_move(home_rating, margin):
            tr_params = Params(mov_curve="mismatch")
            from elo_ratings import TeamRatings
            tr = TeamRatings(tr_params)
            wi = week_index(2024, 1)
            tr.pts.set("H", 2024, wi, home_rating, 1.0)
            tr.pts.set("A", 2024, wi, 0.0, 1.0)
            tr.hfa_pts = 0.0
            row = {"home_score": 28, "away_score": 0} if margin > 0 else {"home_score": 0, "away_score": 28}
            side = {"pass_n": 0, "run_n": 0, "st_epa": 0.0, "passer": None}
            tr.update_game(row, {"team": "H", **side}, {"team": "A", **side}, 2024, wi, True)
            return tr.pts.mean["H"] - home_rating

        self.assertGreater(home_move(-14, 28), home_move(14, 28))

    def test_flat_keep_still_matches_a_fixed_carry(self):
        book = RatingBook(0.01, 0.0, 0.5)
        book.keep_for = lambda key, src, dest: 0.5
        book.set("x", 2020, 1, 0.2, 0.001)
        m, v = book.get("x", 2022, 1)
        self.assertAlmostEqual(m, 0.2 * 0.25)
        self.assertGreater(v, 0.001)

    def test_continuity_recenters_on_returning_coach_and_quarterback(self):
        def row(season, week, home, away, home_qb, away_qb, home_coach, away_coach):
            return {"season": season, "week": week, "gameday": f"{season}-09-{week:02d}",
                    "game_id": f"{season}_{week}_{away}_{home}", "game_type": "REG",
                    "home_team": home, "away_team": away, "home_qb_id": home_qb, "away_qb_id": away_qb,
                    "home_coach": home_coach, "away_coach": away_coach, "home_score": 30, "result": 7}

        games = pd.DataFrame([
            row(2024, 1, "AAA", "BBB", "qa", "qb", "ca", "cb"),
            row(2024, 2, "BBB", "AAA", "qb", "qa", "cb", "ca"),
            row(2025, 1, "AAA", "BBB", "qa", "qnew", "ca", "cnew"),
        ])
        scored = games.copy()
        scored["result"] = 40
        self.assertEqual(continuity_keep_factors(games, 0.5), continuity_keep_factors(scored, 0.5))
        factors = continuity_keep_factors(games, 0.5)
        # AAA brought the same coach and quarterback back. BBB changed both.
        self.assertGreater(factors[("AAA", 2025)], factors[("BBB", 2025)])
        self.assertAlmostEqual((factors[("AAA", 2025)] + factors[("BBB", 2025)]) / 2, 0.5)
        self.assertNotIn(("AAA", 2024), factors)

    def test_new_rules_do_not_look_ahead(self):
        games = tiny_schedule()
        games["game_type"] = "REG"
        params = Params(mov_curve="mismatch", continuity_spread=0.5)
        base, _ = run_team_ratings(games, tiny_team_games(games), params)
        changed = games.copy()
        target = changed.index[(changed.season == 2021) & (changed.week == 3)][0]
        changed.loc[target, ["home_score", "result"]] = [60, 43]
        after, _ = run_team_ratings(changed, tiny_team_games(games), params)
        cols = ["f_pass", "f_run", "f_pts", "f_qb"]
        same = base[(base.season < 2021) | (base.week <= 3)]
        np.testing.assert_allclose(same[cols].values, after.loc[same.index, cols].values)

    def test_player_rating_constants_stay_put(self):
        from elo_players import PlayerParams
        p = PlayerParams()
        self.assertEqual(p.prior_sd, 0.025)
        self.assertEqual(p.prior_sd_qb, 0.10)
        self.assertEqual(p.season_keep, 0.8)
        self.assertEqual(p.weekly_drift, 0.01)
        self.assertEqual(p.recent_games, 4)

    def test_ship_rule_needs_both_seasons_and_picks_one(self):
        current = {2025: _score(0.22, 0.64, 0.21, 0.61, 0.25, 0.70),
                   2026: _score(0.22, 0.64, 0.21, 0.61, 0.25, 0.70)}
        better = {2025: _score(0.21, 0.63, 0.20, 0.60, 0.24, 0.69),
                  2026: _score(0.21, 0.63, 0.20, 0.60, 0.24, 0.69)}
        # Wins 2025, loses 2026. Must not ship.
        one_season = {2025: _score(0.21, 0.63, 0.20, 0.60, 0.24, 0.69),
                      2026: _score(0.23, 0.63, 0.20, 0.60, 0.24, 0.69)}
        reports = {"current": current, "mismatch": one_season, "continuity": better}
        self.assertFalse(beats_current(reports, "mismatch"))
        self.assertTrue(beats_current(reports, "continuity"))
        self.assertEqual(ship_decision(reports), "continuity")
        reports["both"] = {2025: _score(0.20, 0.62, 0.19, 0.59, 0.23, 0.68),
                           2026: _score(0.20, 0.62, 0.19, 0.59, 0.23, 0.68)}
        self.assertEqual(ship_decision(reports), "both")


class DefenseSignTest(unittest.TestCase):
    """pass_def / run_def are EPA allowed, so a leakier away defense helps the home side."""

    def _one_game(self, away_pass_def, away_run_def=0.0):
        from unittest.mock import patch
        from elo_ratings import TeamRatings

        def snapshot(self, team, qb, season, wi):
            leaky = team == "AWY"
            return {"pass_off": 0.0, "qb": 0.0, "cast": 0.0,
                    "pass_def": away_pass_def if leaky else 0.0, "run_off": 0.0,
                    "run_def": away_run_def if leaky else 0.0, "st": 0.0, "pts": 0.0, "qb_var": 0.01}

        games = tiny_schedule().iloc[:1].copy()
        games["home_team"], games["away_team"] = "HOM", "AWY"
        with patch.object(TeamRatings, "snapshot", snapshot):
            feats, _ = run_team_ratings(games, tiny_team_games(games))
        return feats.iloc[0]

    def test_a_leaky_away_defense_raises_the_home_edge(self):
        base, leaky = self._one_game(0.0), self._one_game(0.2, 0.1)
        self.assertGreater(leaky["f_pass"], base["f_pass"])
        self.assertAlmostEqual(leaky["f_pass"], 0.2)
        self.assertAlmostEqual(leaky["f_run"], 0.1)
        # Expected EPA in the game also rises.
        self.assertAlmostEqual(leaky["f_pass_sum"], 0.2)
        self.assertAlmostEqual(leaky["f_run_sum"], 0.1)

    def test_learned_ratings_favor_the_team_facing_a_leaky_defense(self):
        games = tiny_schedule()
        team_games = tiny_team_games(games, strong="none")
        # Every offense facing BBB gains 0.3 EPA per pass.
        opponent = {}
        for g in games.itertuples():
            opponent[(g.game_id, g.home_team)] = g.away_team
            opponent[(g.game_id, g.away_team)] = g.home_team
        leak = [opponent[(r.game_id, r.team)] == "BBB" for r in team_games.itertuples()]
        team_games.loc[leak, "pass_epa"] = 30 * 0.3
        feats, tr = run_team_ratings(games, team_games)
        self.assertGreater(tr.dpass.mean["BBB"], 0)
        late = feats[feats.season == 2021]
        self.assertTrue((late[late.away_team == "BBB"].f_pass > 0).all())
        self.assertTrue((late[late.home_team == "BBB"].f_pass < 0).all())
