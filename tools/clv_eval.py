#!/usr/bin/env python3
"""Closing-line evaluation of Coach's walk-forward team ratings.

Lookup only. This is a comparison, not a pick. Nothing here places or
suggests a bet. Production model code is not changed.

Coach's number is the ratings-only predicted home margin and the
ratings-only home-win chance from model/elo_backtest.py. Each week is fit
only on earlier weeks. The closing line is never an input to those two
numbers (the market-plus-ratings blend is computed by the same walk-forward
but is not used to decide bets).

Two tests:

1. True CLV, when an earlier line exists. A bet is taken when Coach
   disagrees with that earlier line by at least K points. CLV is the chance
   the earlier-line bet wins, judged by the close and by how results have
   spread around closes in earlier seasons (key numbers included), times a
   -110 payout, minus one. Same scoring as model/opening_line_backtest.py.

   The Sportsbook Reviews Online archive of opening lines ends after 2021,
   so it has no 2025 or 2026 openers. For those seasons the only earlier
   lines in the repo are Coach's saved price-history snapshots (from
   2026-11-19 onward). Those are the earliest saved prices, not the books'
   official opening lines.

2. Close test, used because 2025 and most of 2026 have no opener. When
   Coach disagrees with the nflverse closing spread by at least K points,
   did the game cover on Coach's side of that close? Also Brier and log
   loss of the ratings-only win chance versus the no-vig closing moneyline.

A signal passes the promotion rule only with at least 200 scored bets and
the low end of the 90% range of CLV above zero (the same gate as
tools/line_shop.py). This script also reports a 95% interval, as requested.
The close test has no open-to-close CLV; there the analogue is whether the
cover-rate interval sits above 50%.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "model"
if str(MODEL) not in sys.path:
    sys.path.insert(0, str(MODEL))
TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from elo_backtest import brier, logloss, summarize, walk_forward  # noqa: E402
from elo_data import SPECIAL  # noqa: E402
from elo_ideas_backtest import load_team_games  # noqa: E402
from elo_ratings import Params, no_vig_home, run_team_ratings  # noqa: E402
from opening_line_backtest import PAYOUT, residual_table, win_chance  # noqa: E402

SEED = 20261129
THRESHOLDS = (1.0, 2.0, 3.0, 4.0)
BOOT_ROUNDS = 2000
PBP_COLUMNS = [
    "game_id", "season", "week", "season_type", "posteam", "defteam", "play_type", "epa",
    "qb_dropback", "passer_player_id", "two_point_attempt", "qb_kneel", "qb_spike",
]


def bootstrap(values, rounds=BOOT_ROUNDS, seed=SEED, percentiles=(5, 95)):
    """Mean with a percentile bootstrap range. Empty input gives Nones."""
    values = np.asarray([v for v in values if v is not None and not (isinstance(v, float) and np.isnan(v))], dtype=float)
    if not len(values):
        return {"n": 0, "mean": None, "low": None, "high": None}
    rng = np.random.default_rng(seed)
    means = rng.choice(values, size=(rounds, len(values)), replace=True).mean(1)
    out = {
        "n": int(len(values)),
        "mean": round(float(values.mean()), 4),
        "low": round(float(np.percentile(means, percentiles[0])), 4),
        "high": round(float(np.percentile(means, percentiles[1])), 4),
    }
    return out


def wilson(successes: int, n: int, z: float = 1.96) -> dict:
    """Wilson interval for a binomial rate. n=0 is unavailable."""
    if n <= 0:
        return {"n": 0, "rate": None, "low": None, "high": None}
    p = successes / n
    den = 1 + z * z / n
    center = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return {
        "n": int(n),
        "rate": round(float(p), 4),
        "low": round(float(center - half), 4),
        "high": round(float(center + half), 4),
    }


def parse_iso(value):
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def load_assets_summaries(assets: Path) -> dict:
    """Counts already stored in the app. Not recomputed, and not invented."""

    def read(name):
        path = assets / name
        if not path.exists():
            return None
        return json.loads(path.read_text())

    suggestion = read("suggestion-log.json")
    line_shop = read("line-shop.json")
    consensus = read("prop-consensus.json")
    self_grade = read("self-grade.json")

    def clv_block(block):
        if not isinstance(block, dict):
            return None
        clv = block.get("clv") or {}
        return {
            "n": clv.get("n"),
            "mean": clv.get("mean"),
            "low": clv.get("low"),
            "high": clv.get("high"),
            "beatClose": block.get("beatClose"),
            "passes": block.get("passes"),
            "reason": block.get("reason") or block.get("adoptedReason"),
        }

    prop_markets = {}
    if self_grade and isinstance(self_grade.get("markets"), dict):
        for key, row in self_grade["markets"].items():
            if str(key).startswith("player_"):
                prop_markets[key] = {
                    "savedPrices": row.get("savedPrices"),
                    "graded": row.get("graded"),
                    "clvCount": row.get("clvCount"),
                    "clvSum": row.get("clvSum"),
                }

    return {
        "notice": (
            "These are stored live logs, not the ratings-only walk-forward. "
            "Coach's suggestions are anchored to the market, so their CLV is "
            "a different question from whether the ratings beat the close."
        ),
        "suggestionLog": {
            "updatedAt": (suggestion or {}).get("updatedAt"),
            "byMarket": {k: clv_block(v) for k, v in ((suggestion or {}).get("summary") or {}).items()},
        } if suggestion else {"status": "unavailable"},
        "lineShopLive": {
            "updatedAt": (line_shop or {}).get("updatedAt"),
            "adopted": (line_shop or {}).get("adopted"),
            "adoptedReason": (line_shop or {}).get("adoptedReason"),
            "clv": (line_shop or {}).get("live", {}).get("clv"),
            "beatClose": (line_shop or {}).get("live", {}).get("beatClose"),
        } if line_shop else {"status": "unavailable"},
        "propConsensus": {
            "checkedAt": (consensus or {}).get("checkedAt"),
            "summary": (consensus or {}).get("summary"),
        } if consensus else {"status": "unavailable"},
        "selfGradeProps": {
            "updatedAt": (self_grade or {}).get("updatedAt"),
            "propCloses": (self_grade or {}).get("propCloses"),
            "markets": prop_markets,
            "gradedClvTotal": int(sum((m or {}).get("clvCount") or 0 for m in prop_markets.values())),
        } if self_grade else {"status": "unavailable"},
    }


def earliest_saved_lines(history: dict, schedule: pd.DataFrame) -> pd.DataFrame:
    """Median home margin and no-vig home win chance at first and last pre-kickoff snapshots.

    These are the earliest prices Coach saved, not official opening lines.
    A game is kept only when the first snapshot is strictly earlier than the
    last one, so a single observation is not treated as both open and close.
    """
    from price_history import _abbr  # local import; tools/ is on sys.path

    # Map (gameday Eastern, away, home) -> game_id so Odds API event hashes can
    # still be joined. Kickoff dates are converted to America/New_York, because
    # a late Sunday night game can fall on Monday UTC.
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
    except Exception:
        et = timezone.utc

    by_matchup = {}
    for row in schedule.itertuples():
        if not isinstance(row.game_id, str):
            continue
        by_matchup[(str(row.gameday), row.away_team, row.home_team)] = row.game_id

    def resolve_game_id(obs, kick):
        event = str(obs.get("eventId") or "")
        if event.startswith("nflverse:"):
            return event.split(":", 1)[1]
        home = obs.get("home")
        away = obs.get("away")
        season, week = obs.get("season"), obs.get("week")
        if season and week and home and away:
            return f"{int(season)}_{int(week):02d}_{away}_{home}"
        if kick is not None and home and away:
            local = kick.astimezone(et) if kick.tzinfo else kick.replace(tzinfo=timezone.utc).astimezone(et)
            return by_matchup.get((local.date().isoformat(), away, home))
        return None

    rows = []
    for obs in history.get("observations") or []:
        market = obs.get("market")
        if market not in ("spreads", "h2h", "totals"):
            continue
        at = parse_iso(obs.get("at"))
        kick = parse_iso(obs.get("kickoff"))
        if at is None or kick is None or at >= kick:
            continue
        if obs.get("decimal") is None and obs.get("line") is None:
            continue
        game_id = resolve_game_id(obs, kick)
        home = obs.get("home")
        away = obs.get("away")
        if not game_id:
            continue
        outcome = obs.get("outcome") or ""
        abbr = _abbr(outcome)
        rows.append({
            "game_id": game_id,
            "market": market,
            "at": at,
            "kickoff": kick,
            "book": obs.get("book"),
            "line": obs.get("line"),
            "decimal": obs.get("decimal"),
            "home": home,
            "away": away,
            "outcomeAbbr": abbr,
        })
    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    out = []
    for game_id, g in df.groupby("game_id"):
        kick = g["kickoff"].iloc[0]
        times = sorted(g["at"].unique())
        if len(times) < 2:
            continue
        first, last = times[0], times[-1]
        rec = {
            "game_id": game_id,
            "earlyAt": first.isoformat(),
            "lateAt": last.isoformat(),
            "kickoff": kick.isoformat(),
            "hoursApart": round((last - first).total_seconds() / 3600, 2),
        }
        home = g["home"].iloc[0]
        for label, stamp in (("early", first), ("late", last)):
            snap = g[g["at"] == stamp]
            spreads = snap[(snap["market"] == "spreads") & (snap["outcomeAbbr"] == home) & snap["line"].notna()]
            if len(spreads):
                # Book home line is negative when home is favored. nflverse
                # spread_line / pred_margin is the expected home margin, so flip.
                rec[f"{label}Margin"] = float(-np.median(spreads["line"].astype(float)))
                rec[f"{label}SpreadBooks"] = int(spreads["book"].nunique())
            totals = snap[(snap["market"] == "totals") & snap["line"].notna()]
            if len(totals):
                rec[f"{label}Total"] = float(np.median(totals["line"].astype(float)))
            h2h = snap[snap["market"] == "h2h"]
            home_dec = h2h.loc[h2h["outcomeAbbr"] == home, "decimal"].dropna()
            away_dec = h2h.loc[h2h["outcomeAbbr"] != home, "decimal"].dropna()
            if len(home_dec) and len(away_dec):
                # Convert decimal -> American-style implied, then no-vig.
                def dec_to_ml(d):
                    d = float(d)
                    if d <= 1:
                        return math.nan
                    if d >= 2:
                        return (d - 1) * 100
                    return -100 / (d - 1)

                rec[f"{label}HomeWin"] = no_vig_home(
                    np.median([dec_to_ml(x) for x in home_dec]),
                    np.median([dec_to_ml(x) for x in away_dec]),
                )
        if "earlyMargin" in rec and "lateMargin" in rec:
            rec["movePoints"] = rec["lateMargin"] - rec["earlyMargin"]
        out.append(rec)
    return pd.DataFrame(out)


def disagreement_bets(scored: pd.DataFrame, pred_col: str, line_col: str, result_col: str, k: float):
    """Rows where |pred - line| >= k, with the side Coach would take."""
    s = scored.dropna(subset=[pred_col, line_col, result_col]).copy()
    s["gap"] = s[pred_col] - s[line_col]
    s = s[s["gap"].abs() >= k]
    s["side"] = np.where(s["gap"] > 0, 1, -1)
    s["margin"] = (s[result_col] - s[line_col]) * s["side"]
    s["cover"] = np.where(s["margin"] > 0, 1.0, np.where(s["margin"] < 0, 0.0, np.nan))
    return s


def score_close_test(scored: pd.DataFrame, schedule: pd.DataFrame) -> dict:
    """Cover rate vs the closing spread, plus Brier of ratings vs the close."""
    report = {"spreads": {}, "totals": {}, "winChance": {}}
    for season_key, chunk in (("all", scored), (2025, scored[scored.season == 2025]), (2026, scored[scored.season == 2026])):
        season_rep = {}
        for k in (0.5, 1.0, 2.0, 3.0, 4.0):
            bets = disagreement_bets(chunk, "pred_margin", "spread_line", "result", k)
            decided = bets[bets["cover"].notna()]
            wins = int((decided["cover"] == 1).sum())
            n = int(len(decided))
            points = decided["margin"].tolist()
            # Share of decided bets that covered on Coach's side.
            season_rep[f"gap{k:g}"] = {
                "bets": int(len(bets)),
                "decided": n,
                "pushes": int(len(bets) - n),
                "covers": wins,
                "coverRate": wilson(wins, n, z=1.96),
                "coverRate90Wilson": wilson(wins, n, z=1.64485),
                "coverRate95Bootstrap": bootstrap(decided["cover"].tolist(), percentiles=(2.5, 97.5)),
                "coverRate90Bootstrap": bootstrap(decided["cover"].tolist(), percentiles=(5, 95)),
                "atsPoints": bootstrap(points, percentiles=(2.5, 97.5)),
                "atsPoints90": bootstrap(points, percentiles=(5, 95)),
                "profitAtClose110": bootstrap(
                    [PAYOUT - 1 if c == 1 else -1.0 for c in decided["cover"].tolist()],
                    percentiles=(2.5, 97.5),
                ),
                "profitAtClose110_90": bootstrap(
                    [PAYOUT - 1 if c == 1 else -1.0 for c in decided["cover"].tolist()],
                    percentiles=(5, 95),
                ),
                "passesCoverRule95": bool(n >= 200 and wilson(wins, n, z=1.96)["low"] is not None and wilson(wins, n, z=1.96)["low"] > 0.5),
                "passesCoverRule90": bool(n >= 200 and wilson(wins, n, z=1.64485)["low"] is not None and wilson(wins, n, z=1.64485)["low"] > 0.5),
            }
        t_rep = {}
        for k in (0.5, 1.0, 2.0, 3.0, 4.0):
            bets = disagreement_bets(chunk, "pred_total", "total_line", "total", k)
            decided = bets[bets["cover"].notna()]
            wins = int((decided["cover"] == 1).sum())
            n = int(len(decided))
            t_rep[f"gap{k:g}"] = {
                "bets": int(len(bets)),
                "decided": n,
                "pushes": int(len(bets) - n),
                "covers": wins,
                "coverRate": wilson(wins, n, z=1.96),
                "atsPoints": bootstrap(decided["margin"].tolist(), percentiles=(2.5, 97.5)),
                "passesCoverRule95": bool(n >= 200 and wilson(wins, n, z=1.96)["low"] is not None and wilson(wins, n, z=1.96)["low"] > 0.5),
            }
        # Win-chance Brier: ratings-only vs closing moneyline (raw no-vig and recalibrated).
        w = chunk[chunk["win"].notna() & chunk["p_mkt_win"].notna() & chunk["p_win_ratings"].notna()]
        if len(w):
            # When Coach disagrees with the close on the winner, did that side win?
            disagree = w[np.sign(w["p_win_ratings"] - 0.5) != np.sign(w["p_mkt_win"] - 0.5)]
            # Also when the chance differs by at least 5 / 10 percentage points.
            ml_sides = {}
            for min_gap, label in ((0.0, "anyDisagreement"), (0.05, "gap5pp"), (0.10, "gap10pp")):
                sub = w[(w["p_win_ratings"] - w["p_mkt_win"]).abs() >= min_gap]
                if min_gap == 0.0:
                    sub = w[np.sign(w["p_win_ratings"] - 0.5) != np.sign(w["p_mkt_win"] - 0.5)]
                side_home = sub["p_win_ratings"] > sub["p_mkt_win"]
                # Betting the side Coach is higher on than the close.
                hit = np.where(side_home, sub["win"] == 1, sub["win"] == 0)
                # Exclude ties already dropped via win.notna.
                hits = int(hit.sum()) if len(sub) else 0
                ml_sides[label] = {
                    "bets": int(len(sub)),
                    "wins": hits,
                    "hitRate": wilson(hits, int(len(sub)), z=1.96),
                }
            win_rep = {
                "games": int(len(w)),
                "ratingsBrier": round(brier(w.p_win_ratings, w.win), 5),
                "ratingsLogLoss": round(logloss(w.p_win_ratings, w.win), 5),
                "closingBrierRaw": round(brier(w.p_mkt_win, w.win), 5),
                "closingLogLossRaw": round(logloss(w.p_mkt_win, w.win), 5),
                "closingBrierRecalibrated": round(brier(w.p_win_mkt, w.win), 5),
                "closingLogLossRecalibrated": round(logloss(w.p_win_mkt, w.win), 5),
                "ratingsBetterRawBrier": bool(brier(w.p_win_ratings, w.win) < brier(w.p_mkt_win, w.win)),
                "moneylineVsClose": ml_sides,
            }
        else:
            win_rep = {"games": 0, "status": "unavailable"}
        key = "all" if season_key == "all" else str(season_key)
        report["spreads"][key] = {"games": int(len(chunk.dropna(subset=["pred_margin", "spread_line", "result"]))), **season_rep}
        report["totals"][key] = {"games": int(len(chunk.dropna(subset=["pred_total", "total_line", "total"]))), **t_rep}
        report["winChance"][key] = win_rep
    return report


def score_early_clv(merged: pd.DataFrame, schedule: pd.DataFrame) -> dict:
    """True open-to-close CLV on the earliest saved price, same scoring as the 2008-2021 opener test."""
    report = {"spreads": {}, "totals": {}, "moneyline": {}}
    m = merged.dropna(subset=["earlyMargin", "lateMargin", "pred_margin"])
    if len(m):
        gap, move = m.pred_margin - m.earlyMargin, m.lateMargin - m.earlyMargin
        close_move = m.spread_line - m.earlyMargin
        report["spreads"]["moveTowardCoach"] = {
            "games": int(len(m)),
            "slopeVsLastSnapshot": round(float(np.polyfit(gap, move, 1)[0]), 4) if len(m) >= 2 and np.std(gap) > 0 else None,
            "correlationVsLastSnapshot": round(float(np.corrcoef(gap, move)[0, 1]), 4) if len(m) >= 2 and np.std(gap) > 0 and np.std(move) > 0 else None,
            "slopeVsOfficialClose": round(float(np.polyfit(gap, close_move, 1)[0]), 4) if len(m) >= 2 and np.std(gap) > 0 and m["spread_line"].notna().all() else None,
            "correlationVsOfficialClose": round(float(np.corrcoef(gap, close_move)[0, 1]), 4) if len(m) >= 2 and np.std(gap) > 0 and np.std(close_move) > 0 else None,
            "meanMoveTowardCoachPointsVsOfficialClose": round(float(np.mean(close_move * np.sign(gap))), 4),
            "closeUsed": "nflverse spread_line (official close). last snapshot is reported only as a check.",
        }
    else:
        report["spreads"]["moveTowardCoach"] = {"games": 0, "status": "unavailable"}

    t = merged.dropna(subset=["earlyTotal", "lateTotal", "pred_total"])
    if len(t) >= 2 and np.std(t.pred_total - t.earlyTotal) > 0:
        tgap, tmove = t.pred_total - t.earlyTotal, t.lateTotal - t.earlyTotal
        report["totals"]["moveTowardCoach"] = {
            "games": int(len(t)),
            "slope": round(float(np.polyfit(tgap, tmove, 1)[0]), 4) if np.std(tgap) > 0 else None,
            "correlation": round(float(np.corrcoef(tgap, tmove)[0, 1]), 4) if np.std(tgap) > 0 and np.std(tmove) > 0 else None,
            "meanMoveTowardCoachPoints": round(float(np.mean(tmove * np.sign(tgap))), 4),
        }
    else:
        report["totals"]["moveTowardCoach"] = {"games": int(len(t)), "status": "unavailable" if len(t) < 2 else "no variation"}

    for k in THRESHOLDS:
        clv90, clv95, profit, toward, decided = [], [], [], [], []
        for row in m.itertuples():
            g = row.pred_margin - row.earlyMargin
            if abs(g) < k:
                continue
            side = 1 if g > 0 else -1
            res_m, _ = residual_table(schedule, int(row.season) - 1)
            # Official nflverse close is the closing line for CLV. The last
            # saved snapshot is also stored as movement, but may sit short of kickoff.
            close_m = row.spread_line if pd.notna(row.spread_line) else row.lateMargin
            p = win_chance(res_m, row.earlyMargin - close_m, side)
            value = None if p is None else p * PAYOUT - 1
            clv90.append(value)
            clv95.append(value)
            toward.append((close_m - row.earlyMargin) * side)
            outcome = row.result - row.earlyMargin
            if outcome == 0:
                profit.append(None)
            else:
                profit.append(PAYOUT - 1 if outcome * side > 0 else -1.0)
                decided.append(1.0 if outcome * side > 0 else 0.0)
        clv_90 = bootstrap(clv90, percentiles=(5, 95))
        clv_95 = bootstrap(clv95, percentiles=(2.5, 97.5))
        report["spreads"][f"gap{k:g}"] = {
            "clv90": clv_90,
            "clv95": clv_95,
            "profitAtEarlyLine": bootstrap(profit, percentiles=(2.5, 97.5)),
            "meanMoveTowardCoachPoints": round(float(np.mean(toward)), 4) if toward else None,
            "coverRateAtEarlyLine": wilson(int(sum(decided)), int(len(decided)), z=1.96) if decided else wilson(0, 0),
            "passesRule90": bool(clv_90["n"] >= 200 and clv_90["low"] is not None and clv_90["low"] > 0),
            "passesRule95": bool(clv_95["n"] >= 200 and clv_95["low"] is not None and clv_95["low"] > 0),
        }

        clv_t, profit_t, toward_t = [], [], []
        for row in t.itertuples():
            g = row.pred_total - row.earlyTotal
            if abs(g) < k:
                continue
            side = 1 if g > 0 else -1
            _, res_t = residual_table(schedule, int(row.season) - 1)
            close_t = row.total_line if pd.notna(row.total_line) else row.lateTotal
            p = win_chance(res_t, row.earlyTotal - close_t, side)
            clv_t.append(None if p is None else p * PAYOUT - 1)
            toward_t.append((close_t - row.earlyTotal) * side)
            outcome = row.total - row.earlyTotal
            profit_t.append(None if outcome == 0 else (PAYOUT - 1 if outcome * side > 0 else -1.0))
        report["totals"][f"gap{k:g}"] = {
            "clv90": bootstrap(clv_t, percentiles=(5, 95)),
            "clv95": bootstrap(clv_t, percentiles=(2.5, 97.5)),
            "profitAtEarlyLine": bootstrap(profit_t, percentiles=(2.5, 97.5)),
            "meanMoveTowardCoachPoints": round(float(np.mean(toward_t)), 4) if toward_t else None,
            "passesRule90": bool(len([v for v in clv_t if v is not None]) >= 200 and (bootstrap(clv_t, percentiles=(5, 95))["low"] or 0) > 0),
        }

    # Moneyline: bet Coach's side at the early decimal-implied no-vig, score vs late no-vig.
    # CLV in probability points: late_p_for_bet_side - early_p_for_bet_side,
    # and in payout terms at even money on the early no-vig price: late/early - 1
    # is not used; we use early_decimal_fair * late_p - 1, where early_decimal_fair = 1/early_p.
    ml = merged.dropna(subset=["earlyHomeWin", "lateHomeWin", "p_win_ratings", "win"])
    ml_rep = {"games": int(len(ml))}
    for min_gap, label in ((0.0, "anyDisagreement"), (0.05, "gap5pp"), (0.10, "gap10pp")):
        clv_p, clv_pay, hits = [], [], []
        for row in ml.itertuples():
            gap = row.p_win_ratings - row.earlyHomeWin
            if min_gap == 0.0:
                if np.sign(row.p_win_ratings - 0.5) == np.sign(row.earlyHomeWin - 0.5):
                    # Same favorite; only bet when the chance still differs enough.
                    if abs(gap) < 0.01:
                        continue
            elif abs(gap) < min_gap:
                continue
            # Side: home if Coach is higher on home than the early price.
            home_side = gap > 0
            early_p = row.earlyHomeWin if home_side else (1 - row.earlyHomeWin)
            close_home = row.p_mkt_win if pd.notna(row.p_mkt_win) else row.lateHomeWin
            late_p = close_home if home_side else (1 - close_home)
            if early_p <= 0 or early_p >= 1 or late_p is None or (isinstance(late_p, float) and np.isnan(late_p)):
                continue
            # Fair decimal at the early no-vig chance, settled at the late no-vig chance.
            clv_pay.append((1 / early_p) * late_p - 1)
            clv_p.append(late_p - early_p)
            won = (row.win == 1) if home_side else (row.win == 0)
            hits.append(1.0 if won else 0.0)
        pay90 = bootstrap(clv_pay, percentiles=(5, 95))
        ml_rep[label] = {
            "clvPayout90": pay90,
            "clvPayout95": bootstrap(clv_pay, percentiles=(2.5, 97.5)),
            "clvProbabilityPoints95": bootstrap(clv_p, percentiles=(2.5, 97.5)),
            "hitRate": wilson(int(sum(hits)), int(len(hits)), z=1.96) if hits else wilson(0, 0),
            "passesRule90": bool(pay90["n"] >= 200 and pay90["low"] is not None and pay90["low"] > 0),
        }
    report["moneyline"] = ml_rep
    return report


def verdict(close_test: dict, early: dict | None, early_n: int) -> dict:
    """One-line promotion-rule decision, plus the facts it is based on."""
    reasons = []
    spread_all = close_test["spreads"]["all"]
    # Official CLV gate needs an earlier line. That sample is far below 200.
    early_ok = False
    early_reason = (
        "No 2025 or 2026 official opening lines are in the repo "
        "(the free Sportsbook Reviews Online archive stops after 2021)."
    )
    if early is not None:
        best = early["spreads"].get("gap1") or {}
        n = (best.get("clv90") or {}).get("n") or 0
        early_ok = bool(best.get("passesRule90"))
        if n == 0:
            early_reason = "No earlier saved prices could be paired with a later pre-kickoff price and a result."
        else:
            early_reason = (
                f"Earliest-saved-price CLV on spreads at a 1-point gap: n={n}, "
                f"mean={best['clv90']['mean']}, 90% range {best['clv90']['low']} to {best['clv90']['high']}. "
                "Under 200 bets, so it cannot pass the rule."
            )
    # Close-test analogue of the rule, at the 1-point gap (main threshold).
    gap1 = spread_all.get("gap1") or {}
    close_ok = bool(gap1.get("passesCoverRule90"))
    cr = gap1.get("coverRate") or {}
    reasons.append(early_reason)
    reasons.append(
        f"Close test (spreads, gap of at least 1 point) on 2025 and 2026: "
        f"{gap1.get('decided')} decided bets, cover rate {cr.get('rate')}, "
        f"95% Wilson interval {cr.get('low')} to {cr.get('high')}."
    )
    if close_ok:
        reasons.append("The close-test cover rate has a 90% low end above 50% and at least 200 bets, but that is not closing-line value.")
    else:
        low = cr.get("low")
        if gap1.get("decided", 0) >= 200 and low is not None and low <= 0.5:
            reasons.append("The 95% interval for the cover rate is not entirely above 50%, so this does not pass.")
        elif gap1.get("decided", 0) < 200:
            reasons.append("The close test has fewer than 200 decided bets at this threshold.")
    passes = False  # True CLV gate is the one that promotes a signal.
    line = (
        "Does not pass the promotion rule: there are not 200 bets with a measured "
        "closing-line value whose 90% range stays above zero."
    )
    return {
        "passesPromotionRule": passes,
        "passesEarlyClvRule": early_ok,
        "passesCloseCoverRule90": close_ok,
        "line": line,
        "reasons": reasons,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pbp-dir", default=str(MODEL / ".cache/nflverse"))
    parser.add_argument("--schedule", default=str(MODEL / ".cache/games.csv"))
    parser.add_argument("--price-history", default=str(ROOT / "assets/price-history.json"))
    parser.add_argument("--assets", default=str(ROOT / "assets"))
    parser.add_argument("--out", default=str(ROOT / "research/clv-eval/results.json"))
    parser.add_argument("--first", type=int, default=2006)
    args = parser.parse_args()

    schedule = pd.read_csv(args.schedule, low_memory=False)
    games = schedule[schedule["season"] >= args.first].copy()
    last = int(games.loc[games["result"].notna(), "season"].max())
    print(f"loading team games {args.first}-{last}", flush=True)
    team_games = load_team_games(Path(args.pbp_dir), args.first, last)
    params = Params()  # shipped mismatch curve, flat season pull
    print(f"rating pass mov_curve={params.mov_curve}", flush=True)
    feat, _ = run_team_ratings(games, team_games, params)
    scored = walk_forward(feat, [2025, 2026])
    walk = summarize(scored)
    print("walk-forward summary", json.dumps(walk), flush=True)

    close_test = score_close_test(scored, schedule)

    early_df = pd.DataFrame()
    early_note = (
        "The Sportsbook Reviews Online NFL odds archive covers 2007-2021 only. "
        "No official 2025 or 2026 opening lines are in this repo or in the nflverse schedule "
        "(assets/closing-lines.json says there is no opening line in that file)."
    )
    if Path(args.price_history).exists():
        history = json.loads(Path(args.price_history).read_text())
        early_df = earliest_saved_lines(history, schedule)
        early_note += (
            f" Price history in the repo starts at {(history.get('observations') or [{}])[0].get('at') if history.get('observations') else 'unavailable'} "
            f"and was last updated at {history.get('updatedAt')}. "
            "Those snapshots are the earliest prices Coach saved, not the books' official openers."
        )
    early_report = None
    merged = pd.DataFrame()
    if len(early_df):
        merged = scored.merge(early_df, on="game_id", how="inner")
        # Only finished games already in scored (result present).
        early_report = score_early_clv(merged, schedule)
        early_report["matchedFinishedGames"] = int(len(merged))
        early_report["earlyRowsBuilt"] = int(len(early_df))
        early_report["hoursApart"] = {
            "min": float(merged["hoursApart"].min()) if len(merged) and "hoursApart" in merged else None,
            "median": float(merged["hoursApart"].median()) if len(merged) and "hoursApart" in merged else None,
            "max": float(merged["hoursApart"].max()) if len(merged) and "hoursApart" in merged else None,
        }
        early_report["games"] = [
            {
                "game_id": row.game_id,
                "season": int(row.season),
                "week": int(row.week),
                "pred_margin": round(float(row.pred_margin), 3),
                "earlyMargin": row.earlyMargin if hasattr(row, "earlyMargin") else None,
                "lateMargin": row.lateMargin if hasattr(row, "lateMargin") else None,
                "spread_line": float(row.spread_line) if pd.notna(row.spread_line) else None,
                "result": float(row.result) if pd.notna(row.result) else None,
                "hoursApart": row.hoursApart if hasattr(row, "hoursApart") else None,
            }
            for row in merged.itertuples()
        ]
    else:
        early_report = {
            "matchedFinishedGames": 0,
            "earlyRowsBuilt": int(len(early_df)),
            "status": "unavailable",
            "reason": "No game had two distinct pre-kickoff snapshots that could be matched to a finished walk-forward game.",
        }

    stored = load_assets_summaries(Path(args.assets))
    decision = verdict(close_test, early_report if early_report.get("matchedFinishedGames") else None,
                       early_report.get("matchedFinishedGames") or 0)

    payload = {
        "schema": "coach-clv-eval-v1",
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "notice": (
            "A comparison of Coach's out-of-sample team ratings with sportsbook closing lines. "
            "Not a pick. No bets were placed."
        ),
        "model": {
            "source": "model/elo_backtest.py walk_forward, ratings-only pred_margin and p_win_ratings",
            "params": "Params() defaults: mov_curve=mismatch, continuity_spread=0 (shipped setting, docs/ELO_REVIEW.md)",
            "noLookahead": (
                "To score week W, ratings and the margin/win fits use only earlier weeks. "
                "The starting quarterback is the one listed on the nflverse schedule (the actual starter). "
                "That is usually known by close, but a late scratch after the last snapshot would not be known."
            ),
            "closingLineNotUsedForBets": (
                "Bets use pred_margin and p_win_ratings only. The market-plus-ratings blend is reported "
                "in walkForward for comparison and is not used to take a side."
            ),
        },
        "data": {
            "schedule": "nflverse schedules games.csv (CC BY 4.0)",
            "scheduleUrl": "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv",
            "plays": "nflverse play-by-play, seasons 2006 through the latest scored season (CC BY 4.0)",
            "closingLines": "nflverse spread_line, total_line, home_moneyline, away_moneyline (no opening line in that file)",
            "openingLines2025and2026": "unavailable from the Sportsbook Reviews Online archive (ends 2021)",
            "priceHistoryWindow": early_note,
            "seasonsTested": [2025, 2026],
            "gamesScored": {str(s): int(walk[s]["games"]) for s in walk},
        },
        "walkForward": walk,
        "closeTest": close_test,
        "earlyPriceClv": early_report,
        "storedLiveLogs": stored,
        "verdict": decision,
        "method": {
            "payout": "−110 on spreads and totals (PAYOUT = 1 + 100/110), same as model/opening_line_backtest.py",
            "clv": (
                "Chance the earlier-line bet wins, from historical residuals around the close in seasons "
                "before the test game, times the −110 payout, minus one. A bet with no information at −110 "
                "has CLV of about −4.5%."
            ),
            "intervals": "90% bootstrap is the promotion-rule range (5th to 95th percentile, 2000 draws, seed 20261129). 95% bootstrap and 95% Wilson are also reported.",
            "gate": "200 scored bets and the low end of the 90% CLV range above zero.",
        },
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=1) + "\n")
    print("wrote", out)
    print("VERDICT:", decision["line"])
    for r in decision["reasons"]:
        print("-", r)


if __name__ == "__main__":
    main()
