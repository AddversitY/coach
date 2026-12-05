"""Market-anchored line study (2025 and 2026, week-based walk-forward).

Run after build_rows.py and fetch_espn_openers.py:
    python research/market-anchor/market_anchor.py

Every fit uses earlier weeks only (tools' gate_math rules: 120 earlier rows,
ridge 1 on a standardized coefficient, 80 scored rows per season). A method
counts as better only when Brier AND log loss are strictly lower than its
anchor in BOTH 2025 and 2026. Missing data stays "unavailable".
This is a comparison, not a pick.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "model"))
from gate_math import MIN_SEASON, MIN_TRAIN, RIDGE, brier, fit_offset, log_loss, logit, season_beats, sigmoid  # noqa: E402

HERE = ROOT / "research" / "market-anchor"
ROWS = ROOT / "model" / ".cache" / "market-anchor-rows.json"
ESPN = ROOT / "model" / ".cache" / "espn-lines.json"  # from fetch_espn_openers.py
PRICES = ROOT / "assets" / "price-history.json"
SCORECARD = ROOT / "assets" / "accuracy-scorecard.json"
OUT = HERE / "results.json"
SEASONS = (2025, 2026)
SIGMA = 13.0
BOOT = 2000


# ----------------------------------------------------------------- helpers
def implied(american):
    if american is None or not math.isfinite(american) or american == 0:
        return None
    return 100.0 / (american + 100.0) if american > 0 else -american / (-american + 100.0)


def no_vig(left, right):
    a, b = implied(left), implied(right)
    if a is None or b is None or a + b <= 0:
        return None
    return a / (a + b)


def decimal_of(american):
    if american is None or american == 0:
        return None
    return 1.0 + (american / 100.0 if american > 0 else 100.0 / -american)


def ncdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def shifted(p, points, sigma=SIGMA):
    if p is None:
        return None
    return min(0.98, max(0.02, min(0.98, max(0.02, p)) + ncdf(points / sigma) - 0.5))


def finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def key(row):
    return int(row["season"]) * 100 + int(row["week"])


# --------------------------------------------------------- walk-forward core
def walk(rows, columns, base, outcome, min_train=MIN_TRAIN, ridge=RIDGE, seasons_scored=None):
    """Anchor log-odds held fixed; add standardized columns fit on earlier weeks.

    ``columns`` may be empty (anchor alone). Rows missing any column, the anchor
    or the outcome are dropped, so the anchor is scored on the same rows.
    Returns per-season arrays and the fitted coefficients per fold.
    """
    usable = [r for r in rows if finite(r.get(base)) and finite(r.get(outcome)) and all(finite(r.get(c)) for c in columns)]
    weeks = sorted({key(r) for r in usable})
    seasons = {s: {"y": [], "m": [], "b": [], "betas": [], "keys": []} for s in (seasons_scored or SEASONS)}
    for wk in weeks:
        season = wk // 100
        if season not in seasons:
            continue
        train = [r for r in usable if key(r) < wk]
        test = [r for r in usable if key(r) == wk]
        if len(train) < min_train or not test:
            continue
        if max(key(r) for r in train) >= wk:
            raise RuntimeError("walk-forward leak")
        tb = np.array([r[base] for r in test], dtype=float)
        if columns:
            raw = np.array([[r[c] for c in columns] for r in train], dtype=float)
            center, scale = raw.mean(axis=0), raw.std(axis=0)
            scale = np.where(scale < 1e-8, 1.0, scale)
            beta = fit_offset([r[outcome] for r in train], [r[base] for r in train], (raw - center) / scale, ridge)
            traw = np.array([[r[c] for c in columns] for r in test], dtype=float)
            pred = sigmoid(logit(tb) + ((traw - center) / scale) @ beta)
            seasons[season]["betas"].append((beta / scale).tolist())
        else:
            pred = tb
        seasons[season]["y"].extend(r[outcome] for r in test)
        seasons[season]["m"].extend(pred.tolist())
        seasons[season]["b"].extend(tb.tolist())
        seasons[season]["keys"].extend(r["game_id"] for r in test)
    return seasons


def summarize(bucket):
    n = len(bucket["y"])
    if n == 0:
        return {"status": "unavailable", "n": 0}
    y, m, b = (np.array(bucket[k], dtype=float) for k in ("y", "m", "b"))
    out = {
        "status": "scored",
        "n": n,
        "brier": round(brier(y, m), 5),
        "brierAnchor": round(brier(y, b), 5),
        "logLoss": round(log_loss(y, m), 5),
        "logLossAnchor": round(log_loss(y, b), 5),
    }
    # Paired bootstrap of the Brier gain (anchor minus method), 90% range.
    rng = np.random.default_rng(7)
    gain = (b - y) ** 2 - (m - y) ** 2
    if np.any(gain != 0):
        draws = gain[rng.integers(0, n, size=(BOOT, n))].mean(axis=1)
        out["brierGain"] = round(float(gain.mean()), 5)
        out["brierGain90"] = [round(float(np.percentile(draws, 5)), 5), round(float(np.percentile(draws, 95)), 5)]
    else:
        out["brierGain"] = 0.0
        out["brierGain90"] = [0.0, 0.0]
    if bucket["betas"]:
        arr = np.array(bucket["betas"], dtype=float)
        out["meanWeightPerUnit"] = [round(float(v), 5) for v in arr.mean(axis=0)]
    beats = season_beats(
        {"status": "scored", "n": n, "brier": out["brier"], "brierBaseline": out["brierAnchor"],
         "logLoss": out["logLoss"], "logLossBaseline": out["logLossAnchor"]},
        MIN_SEASON,
    )
    out["beatsAnchor"] = bool(beats) if out["brier"] != out["brierAnchor"] else False
    return out


def run_method(rows, columns, base, outcome, seasons_scored=None):
    scored = seasons_scored or SEASONS
    raw = walk(rows, columns, base, outcome, seasons_scored=scored)
    seasons = {str(s): summarize(raw[s]) for s in scored}
    both = all(seasons[str(s)].get("beatsAnchor") for s in scored)
    return {"columns": list(columns), "anchor": base, "seasons": seasons, "winsBothSeasons": both}


# ------------------------------------------------------------- data shaping
def team_names():
    sys.path.insert(0, str(ROOT / "model"))
    from nfl_model import TEAM_NAMES, canon_team

    return {name: canon_team(abbr) for abbr, name in TEAM_NAMES.items()}, canon_team


def pinnacle_and_consensus(rows):
    """Latest pre-kickoff Pinnacle no-vig (and the median of all books) per game.

    Only 2026 weeks 11 onward exist in the saved price history.
    """
    names, canon = team_names()
    doc = json.loads(PRICES.read_text())
    index = {}
    for r in rows:
        index[(canon(r["home"]), canon(r["away"]), r["gameday"])] = r
    from datetime import timedelta

    by = {}
    first = {}
    for o in doc.get("observations") or []:
        if o.get("player") or o.get("market") not in ("h2h", "spreads", "totals"):
            continue
        try:
            at = datetime.fromisoformat(o["at"].replace("Z", "+00:00"))
            ko = datetime.fromisoformat(o["kickoff"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if at >= ko:
            continue
        # nflverse gameday is US Eastern; kickoff is UTC.
        local = (ko - timedelta(hours=5)).date().isoformat()
        row = index.get((canon(o["home"]), canon(o["away"]), local))
        if row is None:
            continue
        k = (row["game_id"], o["market"], o["book"])
        by.setdefault(k, {}).setdefault(o["at"], []).append(o)
    snaps = {}
    for (gid, market, book), stamps in by.items():
        latest = max(stamps)
        earliest = min(stamps)
        for tag, stamp in (("late", latest), ("early", earliest)):
            group = stamps[stamp]
            parsed = parse_snapshot(group, market, names, canon, index_row=None)
            if parsed:
                parsed["at"] = stamp
                snaps.setdefault((gid, market, tag), {})[book] = parsed
    return snaps


def parse_snapshot(group, market, names, canon, index_row=None):
    sides = {}
    for o in group:
        sides[o["outcome"]] = o
    if market == "totals":
        over, under = sides.get("Over"), sides.get("Under")
        if not over or not under or over.get("line") != under.get("line"):
            return None
        a, b = 1 / over["decimal"], 1 / under["decimal"]
        return {"line": over["line"], "p": a / (a + b), "overDecimal": over["decimal"], "underDecimal": under["decimal"]}
    if len(sides) != 2:
        return None
    items = list(sides.values())
    home_abbr = canon(items[0]["home"])
    home = [o for o in items if names.get(o["outcome"]) == home_abbr]
    away = [o for o in items if o is not (home[0] if home else None)]
    if len(home) != 1 or len(away) != 1:
        return None
    h, a = home[0], away[0]
    p = (1 / h["decimal"]) / (1 / h["decimal"] + 1 / a["decimal"])
    return {"line": h.get("line"), "p": p, "homeDecimal": h["decimal"], "awayDecimal": a["decimal"]}


def attach_anchor(rows, snaps):
    """anchor_* = Pinnacle latest pre-kickoff if saved, else nflverse consensus close."""
    counts = {"pinnacle": 0, "consensusClose": 0}
    for r in rows:
        margin = r["home_score"] - r["away_score"]
        total = r["home_score"] + r["away_score"]
        r["anchor_source"] = "nflverse-consensus-close"
        r["anchor_win_p"], r["anchor_win_y"] = r.get("win_p"), r.get("win_y")
        r["anchor_cover_p"], r["anchor_cover_y"] = r.get("cover_p"), r.get("cover_y")
        r["anchor_total_p"], r["anchor_total_y"] = r.get("total_p"), r.get("total_y")
        r["anchor_margin"] = r.get("spread_line")
        r["anchor_total_line"] = r.get("total_line")
        pin = {m: (snaps.get((r["game_id"], m, "late")) or {}).get("pinnacle") for m in ("h2h", "spreads", "totals")}
        if any(pin.values()):
            r["anchor_source"] = "pinnacle-latest-pre-kickoff"
            counts["pinnacle"] += 1
        else:
            counts["consensusClose"] += 1
        if pin["h2h"] and margin != 0:
            r["anchor_win_p"] = pin["h2h"]["p"]
        if pin["spreads"] and pin["spreads"]["line"] is not None:
            line = pin["spreads"]["line"]
            res = margin + line
            r["anchor_cover_p"] = pin["spreads"]["p"]
            r["anchor_cover_y"] = None if abs(res) < 1e-9 else float(res > 0)
            r["anchor_margin"] = -line
        if pin["totals"]:
            line = pin["totals"]["line"]
            res = total - line
            r["anchor_total_p"] = pin["totals"]["p"]
            r["anchor_total_y"] = None if abs(res) < 1e-9 else float(res > 0)
            r["anchor_total_line"] = line
    return counts


def attach_coach(rows):
    for r in rows:
        m = r.get("anchor_margin")
        t = r.get("anchor_total_line")
        # Coach's Line v2: its nudges on top of the close (points).
        if finite(r.get("v2_margin")) and finite(r.get("v2_market_margin")):
            r["coach_v2_margin_gap"] = r["v2_margin"] - r["v2_market_margin"]
        if finite(r.get("v2_total")) and finite(r.get("v2_market_total")):
            r["coach_v2_total_gap"] = r["v2_total"] - r["v2_market_total"]
        # Same line with the previous-day forecast instead of observed weather.
        if finite(r.get("v2f_total")) and finite(r.get("v2f_market_total")):
            r["coach_v2f_total_gap"] = r["v2f_total"] - r["v2f_market_total"]
        # Coach's Line v1: team ratings only, against the anchor's number.
        if finite(r.get("v1_margin")) and finite(m):
            r["coach_v1_margin_gap"] = r["v1_margin"] - m
        if finite(r.get("v1_total")) and finite(t):
            r["coach_v1_total_gap"] = r["v1_total"] - t
        # Served chance as is (no refit): the current scorecard method.
        gap = r.get("coach_v2_margin_gap")
        if finite(gap) and finite(r.get("anchor_win_p")):
            r["served_win_p"] = shifted(r["anchor_win_p"], gap)
        if finite(gap) and finite(r.get("anchor_cover_p")):
            r["served_cover_p"] = r["v2_cover_p"] if r["anchor_source"].startswith("nflverse") else shifted(r["anchor_cover_p"], gap)
        tgap = r.get("coach_v2_total_gap")
        if finite(tgap) and finite(r.get("anchor_total_p")):
            r["served_total_p"] = r["v2_over_p"] if r["anchor_source"].startswith("nflverse") else shifted(r["anchor_total_p"], tgap)
        fgap = r.get("coach_v2f_total_gap")
        if finite(fgap) and finite(r.get("anchor_total_p")):
            r["served_total_f_p"] = r["v2f_over_p"] if r["anchor_source"].startswith("nflverse") else shifted(r["anchor_total_p"], fgap)
        # Dome games: weather is neutral (0) for the combined fit only.
        roofed = r.get("weather_wind") is None and r.get("weather_precip") is None
        r["wind_or_0"] = 0.0 if roofed else r.get("weather_wind")
        r["rain_or_0"] = 0.0 if roofed else r.get("weather_precip")


def served_score(rows, served, base, outcome):
    """Coach's served chance with no refit, against the same anchor rows."""
    out = {}
    for s in SEASONS:
        use = [r for r in rows if r["season"] == s and finite(r.get(served)) and finite(r.get(base)) and finite(r.get(outcome))
               and key(r) >= 0]
        bucket = {"y": [r[outcome] for r in use], "m": [r[served] for r in use], "b": [r[base] for r in use], "betas": []}
        out[str(s)] = summarize(bucket)
    return {"columns": ["served chance, no refit"], "anchor": base, "seasons": out,
            "winsBothSeasons": all(out[str(s)].get("beatsAnchor") for s in SEASONS)}


# ------------------------------------------------------------------ timing
def espn_rows(rows):
    doc = json.loads(ESPN.read_text())["games"]
    out = []
    for r in rows:
        e = doc.get(r["game_id"])
        if not e:
            continue
        o, c = e.get("open") or {}, e.get("close") or {}
        margin = r["home_score"] - r["away_score"]
        total = r["home_score"] + r["away_score"]
        item = {k: r.get(k) for k in ("season", "week", "game_id", "v1_margin", "v1_total", "coach_v2_margin_gap", "coach_v2_total_gap")}
        item["provider"] = e.get("provider")
        # ESPN BET posted the week's opener (about 1.2 points of movement a game).
        # The DraftKings "open" moves 2-4 points a game in 2026 and looks like a
        # look-ahead line posted before the previous week was played, so a
        # ratings line built through last week could be using later games.
        item["weekly_open"] = e.get("provider") == "ESPN BET"
        for stage, block in (("open", o), ("close", c)):
            hs = block.get("homeSpread")
            if finite(hs) and finite(block.get("homeSpreadOdds")) and finite(block.get("awaySpreadOdds")):
                res = margin + hs
                item[f"{stage}_cover_p"] = no_vig(block["homeSpreadOdds"], block["awaySpreadOdds"])
                item[f"{stage}_cover_y"] = None if abs(res) < 1e-9 else float(res > 0)
                item[f"{stage}_margin"] = -hs
                item[f"{stage}_home_spread"] = hs
                item[f"{stage}_home_spread_dec"] = decimal_of(block["homeSpreadOdds"])
                item[f"{stage}_away_spread_dec"] = decimal_of(block["awaySpreadOdds"])
            if finite(block.get("homeMoneyline")) and finite(block.get("awayMoneyline")) and margin != 0:
                item[f"{stage}_win_p"] = no_vig(block["homeMoneyline"], block["awayMoneyline"])
                item[f"{stage}_win_y"] = float(margin > 0)
                item[f"{stage}_home_ml_dec"] = decimal_of(block["homeMoneyline"])
                item[f"{stage}_away_ml_dec"] = decimal_of(block["awayMoneyline"])
            tl = block.get("total")
            if finite(tl) and finite(block.get("overOdds")) and finite(block.get("underOdds")):
                res = total - tl
                item[f"{stage}_total_p"] = no_vig(block["overOdds"], block["underOdds"])
                item[f"{stage}_total_y"] = None if abs(res) < 1e-9 else float(res > 0)
                item[f"{stage}_total_line"] = tl
                item[f"{stage}_over_dec"] = decimal_of(block["overOdds"])
                item[f"{stage}_under_dec"] = decimal_of(block["underOdds"])
        for stage in ("open", "close"):
            if finite(item.get(f"{stage}_margin")) and finite(item.get("v1_margin")):
                item[f"v1_gap_{stage}"] = item["v1_margin"] - item[f"{stage}_margin"]
            if finite(item.get(f"{stage}_total_line")) and finite(item.get("v1_total")):
                item[f"v1_tgap_{stage}"] = item["v1_total"] - item[f"{stage}_total_line"]
        out.append(item)
    return out


def clv_summary(values):
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": "unavailable"}
    mean = statistics.fmean(values)
    if n < 2:
        return {"n": n, "mean": round(mean, 4)}
    se = statistics.stdev(values) / math.sqrt(n)
    return {"n": n, "mean": round(mean, 4), "low90": round(mean - 1.645 * se, 4), "high90": round(mean + 1.645 * se, 4)}


def timing_clv(erows, gap_col, threshold, market):
    """Take Coach's side at the open when |gap| >= threshold. CLV is the open
    decimal price times the closing no-vig chance of that bet, minus 1.

    Moneyline uses the closing no-vig chance directly. Spread and total use the
    closing no-vig chance moved to the opening number with a normal curve
    (sigma 13 margin, 13 total) because the line moved; that part is approximate.
    """
    out = {}
    for s in SEASONS:
        vals, toward = [], []
        for r in erows:
            if r["season"] != s or not finite(r.get(gap_col)) or abs(r[gap_col]) < threshold:
                continue
            side_home = r[gap_col] > 0
            if market == "win":
                if not all(finite(r.get(k)) for k in ("open_home_ml_dec", "open_away_ml_dec", "close_win_p")):
                    continue
                pc = r["close_win_p"] if side_home else 1 - r["close_win_p"]
                dec = r["open_home_ml_dec"] if side_home else r["open_away_ml_dec"]
            elif market == "cover":
                if not all(finite(r.get(k)) for k in ("open_margin", "close_margin", "close_cover_p", "open_home_spread_dec")):
                    continue
                # Chance home covers the OPEN number, from the close.
                p_home = shifted(r["close_cover_p"], r["close_margin"] - r["open_margin"])
                pc = p_home if side_home else 1 - p_home
                dec = r["open_home_spread_dec"] if side_home else r["open_away_spread_dec"]
                toward.append(float((r["close_margin"] - r["open_margin"]) * (1 if side_home else -1)))
            else:
                if not all(finite(r.get(k)) for k in ("open_total_line", "close_total_line", "close_total_p", "open_over_dec")):
                    continue
                p_over = shifted(r["close_total_p"], r["close_total_line"] - r["open_total_line"])
                pc = p_over if side_home else 1 - p_over
                dec = r["open_over_dec"] if side_home else r["open_under_dec"]
                toward.append(float((r["close_total_line"] - r["open_total_line"]) * (1 if side_home else -1)))
            vals.append(dec * pc - 1.0)
        block = clv_summary(vals)
        if toward:
            block["meanPointsTowardCoach"] = round(statistics.fmean(toward), 3)
            block["shareMovedTowardCoach"] = round(sum(1 for t in toward if t > 0) / len(toward), 3)
            block["shareMovedAway"] = round(sum(1 for t in toward if t < 0) / len(toward), 3)
        out[str(s)] = block
    return out


def movement_fit(erows, gap, open_col, close_col):
    """Slope of (close - open) on Coach's gap at the open, per season."""
    out = {}
    for s in SEASONS:
        pts = [(r[gap], r[close_col] - r[open_col]) for r in erows if r["season"] == s
               and all(finite(r.get(k)) for k in (gap, open_col, close_col))]
        if len(pts) < 20:
            out[str(s)] = {"n": len(pts), "slope": "unavailable"}
            continue
        x = np.array([p[0] for p in pts]); y = np.array([p[1] for p in pts])
        slope = float(np.polyfit(x, y, 1)[0])
        out[str(s)] = {"n": len(pts), "slope": round(slope, 4), "correlation": round(float(np.corrcoef(x, y)[0, 1]), 4)}
    return out


def midweek(rows, snaps):
    """Earliest vs latest saved pre-kickoff consensus (2026 weeks 11+ only)."""
    from statistics import median

    vals = {"cover": [], "total": []}
    games = set()
    for r in rows:
        for market, mk, gapc in (("cover", "spreads", "coach_v1_margin_gap"), ("total", "totals", "coach_v1_total_gap")):
            early = snaps.get((r["game_id"], mk, "early")) or {}
            late = snaps.get((r["game_id"], mk, "late")) or {}
            if len(early) < 2 or len(late) < 2:
                continue
            el = median(v["line"] for v in early.values() if v["line"] is not None)
            ll = median(v["line"] for v in late.values() if v["line"] is not None)
            if market == "cover":
                em, lm = -el, -ll
                g = (r.get("v1_margin") - em) if finite(r.get("v1_margin")) else None
            else:
                em, lm = el, ll
                g = (r.get("v1_total") - em) if finite(r.get("v1_total")) else None
            if g is None:
                continue
            games.add(r["game_id"])
            vals[market].append({"gap": g, "move": lm - em})
    out = {"games": len(games), "seasonsAvailable": ["2026 (weeks 11+)"], "2025": "unavailable"}
    for market, items in vals.items():
        if len(items) < 20:
            out[market] = {"n": len(items), "slope": "unavailable", "shareMovedTowardCoach": "unavailable" if not items else
                           round(sum(1 for i in items if i["gap"] * i["move"] > 0) / len(items), 3)}
            continue
        x = np.array([i["gap"] for i in items]); y = np.array([i["move"] for i in items])
        out[market] = {"n": len(items), "slope": round(float(np.polyfit(x, y, 1)[0]), 4),
                       "shareMovedTowardCoach": round(sum(1 for i in items if i["gap"] * i["move"] > 0) / len(items), 3),
                       "shareMovedAway": round(sum(1 for i in items if i["gap"] * i["move"] < 0) / len(items), 3)}
    return out


# ------------------------------------------------------------------- props
def props():
    doc = json.loads(SCORECARD.read_text())
    rows = []
    for line in doc.get("lines") or []:
        if line.get("family") != "props" or line.get("result") not in (0, 1):
            continue
        c, b = line.get("coach"), line.get("book")
        if not (finite(c) and finite(b) and 0 < c < 1 and 0 < b < 1):
            continue
        rows.append({"season": line["season"], "week": line["week"], "game_id": line["id"], "y": float(line["result"]),
                     "book": b, "coach": c, "gap": float(logit(c) - logit(b))})
    weeks = sorted({(r["season"], r["week"]) for r in rows})
    out = {"source": "assets/accuracy-scorecard.json prop lines (book = two-book no-vig close from the PropLine sample)",
           "weeks": [f"{s} week {w}" for s, w in weeks], "2025": "unavailable: no 2025 two-sided prop closes are saved"}
    by_season = {}
    for s in SEASONS:
        cur = [r for r in rows if r["season"] == s]
        if not cur:
            by_season[str(s)] = {"status": "unavailable", "n": 0}
            continue
        y = np.array([r["y"] for r in cur]); bk = np.array([r["book"] for r in cur]); co = np.array([r["coach"] for r in cur])
        block = {"n": len(cur), "consensus": {"brier": round(brier(y, bk), 5), "logLoss": round(log_loss(y, bk), 5)},
                 "projection": {"brier": round(brier(y, co), 5), "logLoss": round(log_loss(y, co), 5)}}
        # Walk-forward blend: train on earlier weeks only (min 120 rows).
        raw = walk([r for r in rows], ["gap"], "book", "y", min_train=MIN_TRAIN)
        blend = summarize(raw[s]) if s in raw else {"status": "unavailable"}
        block["blendWalkForward"] = blend
        by_season[str(s)] = block
    out["seasons"] = by_season
    out["winsBothSeasons"] = False
    out["verdict"] = "rejected for now: 2025 is unavailable, so the both-seasons rule cannot pass"
    return out


# -------------------------------------------------------------------- main
MARKET_COLS = {
    "win": ("anchor_win_p", "anchor_win_y", "coach_v2_margin_gap", "coach_v1_margin_gap", "served_win_p"),
    "cover": ("anchor_cover_p", "anchor_cover_y", "coach_v2_margin_gap", "coach_v1_margin_gap", "served_cover_p"),
    "total": ("anchor_total_p", "anchor_total_y", "coach_v2_total_gap", "coach_v1_total_gap", "served_total_p"),
}
ADDONS = {
    "win": ("travel_zones", "rest_days_diff", "injury", "qb_out"),
    "cover": ("travel_zones", "rest_days_diff", "injury", "qb_out"),
    "total": ("weather_wind", "weather_precip"),
}
ALL_ADDONS = {"win": ("travel_zones", "rest_days_diff", "injury"), "cover": ("travel_zones", "rest_days_diff", "injury"),
              "total": ("wind_or_0", "rain_or_0")}


def main():
    rows = [r for r in json.loads(ROWS.read_text()) if r.get("home_score") is not None]
    snaps = pinnacle_and_consensus(rows)
    counts = attach_anchor(rows, snaps)
    attach_coach(rows)
    results = {"schema": "coach-market-anchor-v1", "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "framing": "A comparison, not a pick.",
               "rule": "Better only when Brier and log loss are strictly lower than the anchor in both 2025 and 2026 (>=80 rows each), week-based walk-forward, earlier weeks only, ridge 1 on standardized inputs, >=120 earlier rows.",
               "anchorCounts": {s: {k: sum(1 for r in rows if r["season"] == s and (r["anchor_source"].startswith("pinnacle") == (k == "pinnacle"))) for k in ("pinnacle", "consensusClose")} for s in SEASONS},
               "markets": {}}
    for market, (base, y, v2, v1, served) in MARKET_COLS.items():
        block = {
            "anchorOnly": run_method(rows, [], base, y),
            "servedCoachLine": served_score(rows, served, base, y),
            "anchorPlusCoachV2": run_method(rows, [v2], base, y),
            "anchorPlusCoachV1Ratings": run_method(rows, [v1], base, y),
        }
        for add in ADDONS[market]:
            block[f"anchorPlus_{add}"] = run_method(rows, [add], base, y)
        if market == "total":
            block["servedCoachLineForecastWeather"] = served_score(rows, "served_total_f_p", base, y)
            block["anchorPlusCoachV2ForecastWeather"] = run_method(rows, ["coach_v2f_total_gap"], base, y)
        block["anchorPlusAllAddOns"] = run_method(rows, list(ALL_ADDONS[market]), base, y)
        block["anchorPlusCoachV2PlusAddOns"] = run_method(rows, [v2, *ALL_ADDONS[market]], base, y)
        results["markets"][market] = block

    # Context only (not part of the rule): the same walk-forward on 2023 and 2024
    # for every method that won both test seasons.
    context = {}
    for market, block in results["markets"].items():
        for name, method in block.items():
            if not method.get("winsBothSeasons") or not method["columns"] or "served" in name:
                continue
            base, y = MARKET_COLS[market][0], MARKET_COLS[market][1]
            extra = run_method(rows, method["columns"], base, y, seasons_scored=(2023, 2024))
            context[f"{market}.{name}"] = {s: {k: b.get(k) for k in ("n", "brier", "brierAnchor", "logLoss", "logLossAnchor", "brierGain", "beatsAnchor")}
                                           for s, b in extra["seasons"].items()}
    results["contextSeasons2023_2024"] = context

    # Pinnacle vs consensus close on the games where both exist.
    both = [r for r in rows if r["anchor_source"].startswith("pinnacle")]
    pin = {}
    for market in ("win", "cover", "total"):
        use = [r for r in both if finite(r.get(f"anchor_{market}_p")) and finite(r.get(f"anchor_{market}_y")) and finite(r.get(f"{market}_p")) and finite(r.get(f"{market}_y"))]
        if not use:
            pin[market] = {"n": 0, "status": "unavailable"}
            continue
        pin[market] = {
            "n": len(use),
            "pinnacleBrier": round(brier([r[f"anchor_{market}_y"] for r in use], [r[f"anchor_{market}_p"] for r in use]), 5),
            "consensusCloseBrier": round(brier([r[f"{market}_y"] for r in use], [r[f"{market}_p"] for r in use]), 5),
            "note": "2026 weeks 12-13 only; too few games to decide anything.",
        }
    results["pinnacleVsConsensus"] = pin

    # Timing: Coach vs the open and vs the close, same provider (ESPN).
    all_erows = espn_rows(rows)
    erows = [r for r in all_erows if r["weekly_open"]]
    dk_rows = [r for r in all_erows if not r["weekly_open"]]
    timing = {"source": "ESPN public odds API, logged out, no key. Open and close from the one pre-game provider ESPN lists.",
              "gamesWithOpen": {str(s): {"weeklyOpenEspnBet": sum(1 for r in erows if r["season"] == s and finite(r.get("open_margin"))),
                                          "draftKingsLookAhead": sum(1 for r in dk_rows if r["season"] == s and finite(r.get("open_margin")))}
                                for s in (2024, 2025, 2026)},
              "openerNote": ("Only ESPN BET openers (2024 to 2025 week 12) are treated as weekly opens. ESPN's 2026 provider is DraftKings, "
                             "whose 'open' moved 2 to 4.4 points a game on average, which fits a look-ahead line posted before the "
                             "previous week was played. ESPN gives no time for the open, so 2026 open-time tests are unavailable. "
                             "DraftKings rows are shown separately as unverified and do not count.")}
    for market, gap_open, gap_close in (("cover", "v1_gap_open", "v1_gap_close"), ("win", "v1_gap_open", "v1_gap_close"), ("total", "v1_tgap_open", "v1_tgap_close")):
        timing[market] = {
            "openAnchorOnly": run_method(erows, [], f"open_{market}_p", f"open_{market}_y"),
            "openPlusCoachV1": run_method(erows, [gap_open], f"open_{market}_p", f"open_{market}_y"),
            "closeAnchorOnly": run_method(erows, [], f"close_{market}_p", f"close_{market}_y"),
            "closePlusCoachV1": run_method(erows, [gap_close], f"close_{market}_p", f"close_{market}_y"),
        }
    timing["movement"] = {
        "spreadCloseMinusOpenOnV1Gap": movement_fit(erows, "v1_gap_open", "open_margin", "close_margin"),
        "totalCloseMinusOpenOnV1Gap": movement_fit(erows, "v1_tgap_open", "open_total_line", "close_total_line"),
    }
    timing["clvBetAtOpen"] = {}
    for thr in (1.5, 3.0):
        timing["clvBetAtOpen"][f"v1gap>={thr}"] = {
            "cover": timing_clv(erows, "v1_gap_open", thr, "cover"),
            "win": timing_clv(erows, "v1_gap_open", thr, "win"),
            "total": timing_clv(erows, "v1_tgap_open", thr, "total"),
        }
    timing["unverifiedDraftKingsOpen"] = {
        "note": "Not counted: the posting time of this open is unknown and may come before games the ratings line already used.",
        "movement": {
            "spreadCloseMinusOpenOnV1Gap": movement_fit(dk_rows, "v1_gap_open", "open_margin", "close_margin"),
            "totalCloseMinusOpenOnV1Gap": movement_fit(dk_rows, "v1_tgap_open", "open_total_line", "close_total_line"),
        },
        "clvBetAtOpen_v1gap>=1.5": {
            "cover": timing_clv(dk_rows, "v1_gap_open", 1.5, "cover"),
            "win": timing_clv(dk_rows, "v1_gap_open", 1.5, "win"),
            "total": timing_clv(dk_rows, "v1_tgap_open", 1.5, "total"),
        },
    }
    timing["v2NudgeCaveat"] = ("Coach's Line v2 is built on the closing number and uses final injury reports, so it is not tested "
                               "against the open. Only the ratings line (v1) is a fair open-time test.")
    timing["midweekSnapshots"] = midweek(rows, snaps)
    results["timing"] = timing
    results["props"] = props()
    OUT.write_text(json.dumps(results, indent=1) + "\n")
    print("wrote", OUT)
    return results


if __name__ == "__main__":
    main()
