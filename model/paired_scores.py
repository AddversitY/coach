"""Compare version 1 and version 2 game by game, not by season totals.

Two season scores with the same game count can still cover different games.
This pairs each walk-forward forecast by season, week, game ID and market,
and keeps a pair only when both versions saw the same closing line and the
same result. Everything else is reported, not dropped silently:

* unmatched: a forecast only one version made;
* excluded: a duplicate key, a blank or broken row, or a line or result that
  differs between the two versions;
* pushes: matched games with no cover or over result. They carry no Brier or
  log-loss score.

Differences are candidate minus main, so a negative number means the
candidate's error was lower. Standard errors come from a bootstrap that
resamples whole weeks, because games in one week share news and weather.
The draws use a fixed seed, so the same input gives the same numbers.

This is a comparison of two forecasts, not a pick. It does not decide which
version ships; that rule stays in nfl_model_v2.adopt_v2.
"""

from __future__ import annotations

import math
from typing import Iterable

import numpy as np

from gate_math import TEST_SEASONS
from nfl_model import bernoulli_log_loss

MARKETS = ("spread", "total")
# A closing line or result closer than this counts as the same number.
TOLERANCE = 1e-6
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 20251


def _key(row) -> tuple[int, int, str, str]:
    return (int(row.season), int(row.week), str(row.game_id), str(row.market))


def _finite(value) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def invalid_reason(row) -> str | None:
    """Why one forecast cannot be paired, or None when it can."""
    try:
        int(row.season), int(row.week)
    except (AttributeError, TypeError, ValueError):
        return "bad_week"
    if not str(getattr(row, "game_id", "") or "").strip():
        return "missing_game_id"
    if getattr(row, "market", None) not in MARKETS:
        return "unknown_market"
    if not _finite(getattr(row, "line", None)):
        return "missing_line"
    probability = getattr(row, "probability", None)
    if not _finite(probability) or not 0.0 <= float(probability) <= 1.0:
        return "bad_probability"
    outcome = getattr(row, "outcome", None)
    if outcome is not None and (not _finite(outcome) or float(outcome) not in (0.0, 1.0)):
        return "bad_outcome"
    return None


def _entry(key, side: str, reason: str | None = None) -> dict:
    season, week, game_id, market = key
    out = {"season": season, "week": week, "gameId": game_id, "market": market, "side": side}
    if reason is not None:
        out["reason"] = reason
    return out


def _index(rows: Iterable, side: str, excluded: list[dict]) -> tuple[dict, set]:
    """Valid forecasts by key, and the keys that were thrown out.

    Invalid rows and every copy of a duplicate key are excluded.
    """
    found: dict[tuple, list] = {}
    dropped: set = set()
    for row in rows:
        reason = invalid_reason(row)
        if reason is not None:
            try:
                key = _key(row)
            except (AttributeError, TypeError, ValueError):
                key = (None, None, str(getattr(row, "game_id", "")), str(getattr(row, "market", "")))
            excluded.append(_entry(key, side, reason))
            dropped.add(key)
            continue
        found.setdefault(_key(row), []).append(row)
    kept = {}
    for key, group in found.items():
        if len(group) > 1:
            excluded.append(_entry(key, side, "duplicate"))
            dropped.add(key)
            continue
        if key not in dropped:
            kept[key] = group[0]
    return kept, dropped


def pair_predictions(main: Iterable, candidate: Iterable) -> dict:
    """Pair two lists of forecasts. Returns pairs, pushes, unmatched and excluded rows."""
    excluded: list[dict] = []
    left, left_dropped = _index(main, "main", excluded)
    right, right_dropped = _index(candidate, "candidate", excluded)
    pairs: list[dict] = []
    pushes: list[dict] = []
    unmatched: list[dict] = []
    for key in sorted(set(left) | set(right)):
        if key not in right:
            if key in right_dropped:
                excluded.append(_entry(key, "main", "partner_excluded"))
            else:
                unmatched.append(_entry(key, "main"))
            continue
        if key not in left:
            if key in left_dropped:
                excluded.append(_entry(key, "candidate", "partner_excluded"))
            else:
                unmatched.append(_entry(key, "candidate"))
            continue
        a, b = left[key], right[key]
        if abs(float(a.line) - float(b.line)) > TOLERANCE:
            excluded.append(_entry(key, "both", "line_mismatch"))
            continue
        if (a.outcome is None) != (b.outcome is None) or (
            a.outcome is not None and float(a.outcome) != float(b.outcome)
        ):
            excluded.append(_entry(key, "both", "outcome_mismatch"))
            continue
        season, week, game_id, market = key
        row = {
            "season": season,
            "week": week,
            "gameId": game_id,
            "market": market,
            "line": float(a.line),
            "outcome": None if a.outcome is None else float(a.outcome),
            "main": float(a.probability),
            "candidate": float(b.probability),
        }
        (pushes if a.outcome is None else pairs).append(row)
    return {"pairs": pairs, "pushes": pushes, "unmatched": unmatched, "excluded": excluded}


def _losses(probability: float, outcome: float) -> tuple[float, float]:
    return (probability - outcome) ** 2, bernoulli_log_loss(probability, outcome)


def week_bootstrap(
    week_sums: dict[int, tuple[float, float, int]],
    draws: int = BOOTSTRAP_DRAWS,
    seed=BOOTSTRAP_SEED,
) -> tuple[float | None, float | None]:
    """Standard errors of the mean Brier and log-loss differences, resampling whole weeks.

    ``week_sums`` maps a week to (Brier difference sum, log-loss difference
    sum, games). Fewer than two weeks gives None: there is no spread to read.
    """
    weeks = sorted(week_sums)
    if len(weeks) < 2 or draws < 2:
        return None, None
    brier = np.array([week_sums[w][0] for w in weeks], dtype=float)
    log = np.array([week_sums[w][1] for w in weeks], dtype=float)
    count = np.array([week_sums[w][2] for w in weeks], dtype=float)
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(weeks), size=(int(draws), len(weeks)))
    games = count[picks].sum(axis=1)
    brier_means = brier[picks].sum(axis=1) / games
    log_means = log[picks].sum(axis=1) / games
    return float(np.std(brier_means, ddof=1)), float(np.std(log_means, ddof=1))


def _season_block(rows: list[dict], pushes: int, draws: int, seed) -> dict:
    main_brier = main_log = cand_brier = cand_log = 0.0
    by_week: dict[int, list[float]] = {}
    for row in rows:
        mb, ml = _losses(row["main"], row["outcome"])
        cb, cl = _losses(row["candidate"], row["outcome"])
        main_brier += mb
        main_log += ml
        cand_brier += cb
        cand_log += cl
        bucket = by_week.setdefault(row["week"], [0.0, 0.0, 0])
        bucket[0] += cb - mb
        bucket[1] += cl - ml
        bucket[2] += 1
    n = len(rows)
    brier_se, log_se = week_bootstrap({w: tuple(b) for w, b in by_week.items()}, draws, seed)
    return {
        "n": n,
        "pushes": pushes,
        "weeks": len(by_week),
        "main": {"brier": main_brier / n, "logLoss": main_log / n},
        "candidate": {"brier": cand_brier / n, "logLoss": cand_log / n},
        "difference": {"brier": (cand_brier - main_brier) / n, "logLoss": (cand_log - main_log) / n},
        "standardError": {"brier": brier_se, "logLoss": log_se},
    }


def paired_report(
    main: Iterable,
    candidate: Iterable,
    draws: int = BOOTSTRAP_DRAWS,
    seed: int = BOOTSTRAP_SEED,
) -> dict:
    """Season-by-season paired scores for every market both versions forecast."""
    paired = pair_predictions(main, candidate)
    markets: dict[str, dict] = {}
    for index, market in enumerate(MARKETS):
        rows = [row for row in paired["pairs"] if row["market"] == market]
        push_rows = [row for row in paired["pushes"] if row["market"] == market]
        seasons = sorted({row["season"] for row in rows} | {row["season"] for row in push_rows})
        blocks = {}
        for season in seasons:
            scored = [row for row in rows if row["season"] == season]
            pushes = sum(1 for row in push_rows if row["season"] == season)
            if not scored:
                blocks[str(season)] = {"n": 0, "pushes": pushes, "status": "unavailable"}
                continue
            # Each season and market has its own stream, so adding a season
            # does not change another season's standard errors.
            block = _season_block(scored, pushes, draws, [int(seed), int(season), index])
            blocks[str(season)] = {"status": "scored", **block}
        if blocks:
            markets[market] = {"seasons": blocks}
    return {
        "method": (
            "Paired by season, week, game ID and market. A pair needs the same closing "
            "line and the same result in both versions. Differences are candidate minus "
            "main. Standard errors resample whole weeks."
        ),
        "bootstrap": {"draws": int(draws), "seed": int(seed), "unit": "week"},
        "markets": markets,
        "pushes": len(paired["pushes"]),
        "unmatched": paired["unmatched"],
        "excluded": paired["excluded"],
    }


def gate_blocks(report: dict, market: str = "spread") -> tuple[dict, dict]:
    """(candidate, main) season blocks in the shape gate_math.beats_main_each_season reads.

    Both sides are scored on exactly the same games, so the gate compares like with like.
    """
    candidate: dict[str, dict] = {}
    main: dict[str, dict] = {}
    for season, block in ((report.get("markets") or {}).get(market) or {}).get("seasons", {}).items():
        if block.get("status") != "scored":
            continue
        candidate[season] = {"n": block["n"], **block["candidate"]}
        main[season] = {"n": block["n"], **block["main"]}
    return candidate, main


def report_json(report: dict, seasons=TEST_SEASONS, places: int = 6) -> dict:
    """A compact, strict-JSON copy for the published report.

    Season scores are kept for every season. Unmatched and excluded games are
    counted for every season and listed only for ``seasons``.
    """

    def rounded(value):
        if isinstance(value, dict):
            return {key: rounded(item) for key, item in value.items()}
        if isinstance(value, float):
            return round(value, places) if math.isfinite(value) else None
        return value

    shown = {int(season) for season in seasons}

    def counted(rows: list[dict]) -> dict:
        counts: dict[str, int] = {}
        for row in rows:
            label = str(row.get("season"))
            counts[label] = counts.get(label, 0) + 1
        return dict(sorted(counts.items()))

    return {
        "method": report["method"],
        "bootstrap": report["bootstrap"],
        "markets": rounded(report["markets"]),
        "pushes": report["pushes"],
        "unmatchedBySeason": counted(report["unmatched"]),
        "excludedBySeason": counted(report["excluded"]),
        "unmatched": [row for row in report["unmatched"] if row.get("season") in shown],
        "excluded": [row for row in report["excluded"] if row.get("season") in shown],
    }
