"""Compare version 1 and version 2 game by game, not by season totals.

Two season scores with the same game count can still cover different games.
This pairs each walk-forward forecast by season, week, game ID and market,
and keeps a pair only when both versions saw the same closing line and the
same result. Everything else is reported, not dropped silently:

* unmatched: a forecast only one version made;
* excluded: a duplicate key, a blank or broken row (including a season or
  week that is not a whole number in range), or a line or result that differs
  between the two versions;
* pushes: matched games with no cover or over result. They carry no Brier or
  log-loss score.

Every market reports both test seasons. A season with no usable pair says
``unavailable`` with its push, unmatched and excluded counts, instead of
disappearing from the report.

Differences are candidate minus main, so a negative number means the
candidate's error was lower. Standard errors come from a bootstrap that
resamples whole weeks, because games in one week share news and weather.
The draws use a fixed seed, so the same input gives the same numbers.

This is a comparison of two forecasts, not a pick.

Retrospective only, for now. Version 2's historical rows use the eventual
starting quarterbacks without a pregame timestamp, and archived rain that
includes hours after kickoff. Until both inputs are checked as known before
kickoff (``PREGAME_INPUTS_CHECKED``), ``release_evidence`` reports the release
evidence as unavailable, and the version on the game cards does not change.
"""

from __future__ import annotations

import math
import numbers
from typing import Iterable

import numpy as np

from gate_math import TEST_SEASONS, beats_main_each_season
from nfl_model import bernoulli_log_loss

MARKETS = ("spread", "total")
# A closing line or result closer than this counts as the same number.
TOLERANCE = 1e-6
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 20251
# The first NFL season. A season key below this, or a week below 1, is broken.
FIRST_SEASON = 1920

# The pregame input checks the release gate waits for. Version 2's history
# uses (1) the eventual starting quarterbacks, with no timestamp showing they
# were known before kickoff, and (2) archived rain summed over hours after
# kickoff. Until both are checked, the paired scores are a retrospective
# comparison and cannot authorize a switch.
PREGAME_INPUTS_CHECKED = False
PREGAME_INPUTS = (
    "Starting quarterbacks known before kickoff, with a timestamp",
    "Weather taken from hours before kickoff only",
)
RETROSPECTIVE = (
    "Retrospective comparison, not release evidence. Version 2's history uses the "
    "eventual starting quarterbacks without a pregame timestamp and archived rain that "
    "includes hours after kickoff."
)


def _whole(value) -> int | None:
    """A season or week as an int, or None when it is not a whole finite number.

    ``int()`` would turn week 1.9 into week 1 and raise on infinity, so a
    fractional, infinite, boolean or text value is refused instead.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        number = float(value)
        if math.isfinite(number) and number.is_integer():
            return int(number)
    return None


def _season_week(row) -> tuple[int | None, int | None]:
    season = _whole(getattr(row, "season", None))
    week = _whole(getattr(row, "week", None))
    if season is not None and season < FIRST_SEASON:
        season = None
    if week is not None and week < 1:
        week = None
    return season, week


def _key(row) -> tuple:
    season, week = _season_week(row)
    return (season, week, str(getattr(row, "game_id", "") or ""), str(getattr(row, "market", "") or ""))


def _finite(value) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def invalid_reason(row) -> str | None:
    """Why one forecast cannot be paired, or None when it can."""
    season, week = _season_week(row)
    if season is None:
        return "bad_season"
    if week is None:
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
        key = _key(row)
        if reason is not None:
            excluded.append(_entry(key, side, reason))
            dropped.add(key)
            continue
        found.setdefault(key, []).append(row)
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


def _count(rows: list[dict], market: str, season: int) -> int:
    return sum(1 for row in rows if row.get("market") == market and row.get("season") == season)


def paired_report(
    main: Iterable,
    candidate: Iterable,
    draws: int = BOOTSTRAP_DRAWS,
    seed: int = BOOTSTRAP_SEED,
    required_seasons=TEST_SEASONS,
) -> dict:
    """Season-by-season paired scores for both markets.

    Every season in ``required_seasons`` is reported for every market, and so
    is any other season with a pair or a push. A season with no scored pair
    is ``unavailable``, never left out.
    """
    paired = pair_predictions(main, candidate)
    markets: dict[str, dict] = {}
    for index, market in enumerate(MARKETS):
        rows = [row for row in paired["pairs"] if row["market"] == market]
        push_rows = [row for row in paired["pushes"] if row["market"] == market]
        seasons = sorted(
            {row["season"] for row in rows}
            | {row["season"] for row in push_rows}
            | {int(season) for season in required_seasons}
        )
        blocks = {}
        for season in seasons:
            scored = [row for row in rows if row["season"] == season]
            counts = {
                "pushes": sum(1 for row in push_rows if row["season"] == season),
                "unmatched": _count(paired["unmatched"], market, season),
                "excluded": _count(paired["excluded"], market, season),
            }
            if not scored:
                blocks[str(season)] = {
                    "status": "unavailable",
                    "reason": "No game was decided and paired in both versions.",
                    "n": 0,
                    **counts,
                }
                continue
            # Each season and market has its own stream, so adding a season
            # does not change another season's standard errors.
            block = _season_block(scored, counts["pushes"], draws, [int(seed), int(season), index])
            blocks[str(season)] = {"status": "scored", **block, **counts}
        markets[market] = {"seasons": blocks}
    return {
        "kind": "retrospective",
        "label": RETROSPECTIVE,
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

    Both sides are scored on exactly the same games, so the gate compares like
    with like. The scores are the unrounded ones in ``report``.
    """
    candidate: dict[str, dict] = {}
    main: dict[str, dict] = {}
    for season, block in ((report.get("markets") or {}).get(market) or {}).get("seasons", {}).items():
        if block.get("status") != "scored":
            continue
        candidate[season] = {"n": block["n"], **block["candidate"]}
        main[season] = {"n": block["n"], **block["main"]}
    return candidate, main


def release_evidence(
    report: dict | None,
    incumbent_v2: bool,
    pregame_checked: bool = PREGAME_INPUTS_CHECKED,
    seasons=TEST_SEASONS,
) -> dict:
    """Whether the paired games let the version on the game cards change.

    ``report`` has version 1 as main and version 2 as candidate. The
    challenger is whichever version is not on the cards. It passes only when
    it beats the incumbent with gate_math.beats_main_each_season on the
    unrounded paired scores in every season in ``seasons``, for the spread and
    for the total: the served version sets both, so one market cannot carry
    the other. Missing evidence keeps the incumbent.

    ``status`` is ``passed``, ``failed`` or ``unavailable``. Until the pregame
    input checks are in place it is always ``unavailable``.
    """
    incumbent = "v2" if incumbent_v2 else "v1"
    challenger = "v1" if incumbent_v2 else "v2"
    out = {
        "incumbent": incumbent,
        "challenger": challenger,
        "seasons": [int(season) for season in seasons],
        "markets": {},
        "pregameInputs": list(PREGAME_INPUTS),
        "pregameInputsChecked": bool(pregame_checked),
    }
    if not pregame_checked:
        return {
            **out,
            "status": "unavailable",
            "passes": False,
            "reason": RETROSPECTIVE + " The pregame input checks are not in place yet.",
        }
    if not report:
        return {**out, "status": "unavailable", "passes": False, "reason": "No paired report."}
    missing = False
    passes = True
    for market in MARKETS:
        v2_blocks, v1_blocks = gate_blocks(report, market)
        blocks = (report.get("markets") or {}).get(market, {}).get("seasons", {})
        unavailable = [
            int(season)
            for season in seasons
            if (blocks.get(str(season)) or {}).get("status") != "scored"
        ]
        if incumbent_v2:
            wins = beats_main_each_season(v1_blocks, v2_blocks, seasons)
        else:
            wins = beats_main_each_season(v2_blocks, v1_blocks, seasons)
        if unavailable:
            status = "unavailable"
            missing = True
        else:
            status = "passed" if wins else "failed"
        passes = passes and wins and not unavailable
        out["markets"][market] = {"status": status, "unavailableSeasons": unavailable}
    if passes:
        return {**out, "status": "passed", "passes": True, "reason": f"{challenger} beat {incumbent} on paired games."}
    if missing:
        return {
            **out,
            "status": "unavailable",
            "passes": False,
            "reason": "A required season has no paired decided games, so the incumbent stays.",
        }
    return {
        **out,
        "status": "failed",
        "passes": False,
        "reason": f"{challenger} did not beat {incumbent} in every season and market, so the incumbent stays.",
    }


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
        "kind": report.get("kind", "retrospective"),
        "label": report.get("label", RETROSPECTIVE),
        "method": report["method"],
        "bootstrap": report["bootstrap"],
        "markets": rounded(report["markets"]),
        "pushes": report["pushes"],
        "unmatchedBySeason": counted(report["unmatched"]),
        "excludedBySeason": counted(report["excluded"]),
        "unmatched": [row for row in report["unmatched"] if row.get("season") in shown],
        "excluded": [row for row in report["excluded"] if row.get("season") in shown],
    }
