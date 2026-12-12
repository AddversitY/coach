"""Week-by-week replay that pairs main with a research candidate on identical games.

Research only (ideas/CONSENSUS.md, mandatory experiment protocol). Nothing
here changes a served chance, the published model, the scorecard or the app.

* ``build_asof_rows`` holds, per game, the two-sided price, the result, the
  inputs main had to read as zero, and the pregame forecast (when a receipt
  in hand by the prediction cutoff exists).
* ``walk_weeks`` reproduces main with ``walk_forward_v2`` and scores a
  candidate on the same games. Every fit uses earlier weeks only.
* ``compare_market`` pairs the two with ``paired_scores.paired_report`` and
  runs ``gate_math.beats_main_each_season`` on the unrounded scores.
* ``verified_result`` keeps only pairs whose pregame timing is proven for
  both sides. The nflverse consensus close carries no receipt time, so a
  replay on it is retrospective and its release evidence is unavailable.

Run the IDEA 1 experiment (free nflverse files and the Open-Meteo archive
already cached under model/.cache; no Odds API call):

    python model/accuracy_replay.py --out model/.cache/idea-1-results.json

A comparison, not a pick.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

from gate_math import MIN_SEASON, TEST_SEASONS, beats_main_each_season
from nfl_model import GamePrediction
from nfl_model_v2 import (
    TOTAL_INPUTS,
    V2Game,
    V2Scales,
    fit_forecast_weather,
    no_vig_probability,
    over_probability_asof,
    total_adjustments,
    walk_forward_v2,
)
from paired_scores import RETROSPECTIVE, gate_blocks, paired_report, report_json

QUOTE_SOURCE = "nflverse-consensus-close"
SENSITIVITY_SEASONS = (2023, 2024)
UNVERIFIED = (
    "The nflverse consensus close has no receipt time, so no prediction cutoff can be "
    "proven. Main's history also reads eventual starting quarterbacks, archived weather "
    "and injury reports whose timing is not checked."
)


def _number(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _iso(value) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


def kickoff_utc(info: dict) -> datetime | None:
    """Scheduled kickoff from nflverse ``gameday`` and Eastern ``gametime``."""
    from weather import EASTERN

    day = str(info.get("gameday") or info.get("date") or "").strip()
    clock = str(info.get("gametime") or "").strip()
    try:
        local = datetime.fromisoformat(f"{day[:10]}T{clock[:5]}").replace(tzinfo=EASTERN)
    except ValueError:
        return None
    return local.astimezone(timezone.utc)


def unavailable_inputs(context, out_weeks: set | None) -> list[str]:
    """Total inputs main had to read as zero for one game, not measured zeros.

    weather: an open roof with wind, temperature or precipitation missing.
    injury: no Out report for that week at all. qb: a starter ID missing.
    No context means nothing about the game can be checked.
    """
    if context is None:
        return list(TOTAL_INPUTS)
    missing = []
    if context.open_roof and (context.wind is None or context.temp_f is None or context.precip is None):
        missing.append("weather")
    if out_weeks is None or (context.season, context.week) not in out_weeks:
        missing.append("injury")
    if not context.home_qb_id or not context.away_qb_id:
        missing.append("qb")
    return missing


def build_asof_rows(
    v2_rows: Sequence[V2Game],
    schedule: dict[str, dict],
    *,
    contexts: dict | None = None,
    out_weeks: set | None = None,
    forecasts: dict[str, dict] | None = None,
    cutoffs: dict[str, datetime] | None = None,
) -> dict[str, dict]:
    """One as-of row per game ID for the total market.

    ``schedule`` maps a game ID to its nflverse row (``over_odds``,
    ``under_odds``, ``total_line``). ``p`` is the two-sided no-vig over chance
    or None when a price is missing. ``outcome`` is 1, 0, None for a push, and
    ``decided`` is False for a push or an unplayed game. ``forecast`` is the
    ``forecast_total_asof`` reading for the game or None.
    """
    rows: dict[str, dict] = {}
    for game in v2_rows:
        info = schedule.get(game.game_id) or {}
        over_odds = _number(info.get("over_odds"))
        under_odds = _number(info.get("under_odds"))
        p = None
        if over_odds is not None and under_odds is not None:
            p = no_vig_probability(over_odds, under_odds)
        outcome = None
        decided = False
        if game.total_points is not None and game.market_total is not None:
            diff = float(game.total_points) - float(game.market_total)
            if abs(diff) >= 1e-6:
                outcome = 1.0 if diff > 0 else 0.0
                decided = True
        cutoff = (cutoffs or {}).get(game.game_id)
        rows[game.game_id] = {
            "season": int(game.season),
            "week": int(game.week),
            "gameId": game.game_id,
            "regular": bool(game.regular),
            "line": None if game.market_total is None else float(game.market_total),
            "overOdds": over_odds,
            "underOdds": under_odds,
            "p": p,
            "outcome": outcome,
            "decided": decided,
            "quoteSource": QUOTE_SOURCE,
            "quoteReceivedAt": _iso(cutoff),
            "kickoff": _iso(kickoff_utc(info)),
            "unavailable": unavailable_inputs((contexts or {}).get(game.game_id), out_weeks),
            "forecast": (forecasts or {}).get(game.game_id),
        }
    return rows


def _fold_scales(result) -> dict[tuple[int, int], V2Scales]:
    """The scales main scored each week with, from ``fold_params``."""
    found = {}
    for entry in result.fold_params:
        if entry.get("season") is None:
            continue
        scales = entry["scales"]
        found[(int(entry["season"]), int(entry["week"]))] = V2Scales(
            qb=scales["qb"],
            injury=scales["injury"],
            rest=scales["rest"],
            travel=scales["travel"],
            weather=scales["weather"],
            injury_total=scales["injuryTotal"],
            qb_total=scales["qbTotal"],
        )
    return found


def _record(prediction: GamePrediction, probability: float, asof: dict | None, reason: str) -> dict:
    asof = asof or {}
    return {
        "season": int(prediction.season),
        "week": int(prediction.week),
        "gameId": prediction.game_id,
        "market": prediction.market,
        "line": float(prediction.line),
        "outcome": prediction.outcome,
        "probability": float(probability),
        "reason": reason,
        "quoteSource": asof.get("quoteSource"),
        "quoteReceivedAt": asof.get("quoteReceivedAt"),
        "kickoff": asof.get("kickoff"),
        "inputsVerified": False,
    }


def walk_weeks(
    v2_rows: Sequence[V2Game],
    asof: dict[str, dict],
    variant: str,
    *,
    main_result=None,
    min_train: int | None = None,
) -> dict:
    """Main's total forecasts and one candidate's, game by game, week by week.

    Main is ``walk_forward_v2`` unchanged. The fallback reads main's scales
    for that week from ``fold_params``. The weather candidate refits its one
    coefficient before each week on decided earlier games that had a
    qualifying forecast, then freezes it for the week.
    """
    result = main_result if main_result is not None else walk_forward_v2(v2_rows)
    by_id = {row.game_id: row for row in v2_rows}
    scales_by_week = _fold_scales(result)
    totals = [g for g in result.game_predictions if g.market == "total"]
    main_records = [_record(g, g.probability, asof.get(g.game_id), "main") for g in totals]
    candidate: list[dict] = []
    reasons: dict[str, Counter] = {}
    folds: list[dict] = []
    by_week: dict[tuple[int, int], list[GamePrediction]] = {}
    for g in totals:
        by_week.setdefault((g.season, g.week), []).append(g)
    for key in sorted(by_week):
        fit = None
        if variant == "forecast_weather":
            train = [
                row
                for row in asof.values()
                if (row["season"], row["week"]) < key
                and row["decided"]
                and row["p"] is not None
                and row["forecast"] is not None
            ]
            if train:
                newest = max((row["season"], row["week"]) for row in train)
                if newest >= key:
                    raise RuntimeError("Weather fit used a game from the test week")
            fit = fit_forecast_weather(
                [row["outcome"] for row in train],
                [row["p"] for row in train],
                [row["forecast"]["x"] for row in train],
                min_train=min_train,
            )
            folds.append(
                {
                    "testKey": [key[0], key[1]],
                    "maxTrainKey": None if not train else list(max((r["season"], r["week"]) for r in train)),
                    "nTrain": len(train),
                    "beta": None if fit is None else fit["beta"],
                    "sd": None if fit is None else fit["sd"],
                }
            )
        for g in by_week[key]:
            row = asof.get(g.game_id) or {}
            if variant == "fallback":
                scales = scales_by_week.get(key)
                adjustments = None if scales is None else total_adjustments(by_id[g.game_id], scales)
                probability, reason = over_probability_asof(
                    row.get("overOdds"),
                    row.get("underOdds"),
                    variant="fallback",
                    main_probability=g.probability,
                    adjustments=adjustments,
                    unavailable=row.get("unavailable") or (),
                )
            elif variant == "forecast_weather":
                forecast = row.get("forecast")
                probability, reason = over_probability_asof(
                    row.get("overOdds"),
                    row.get("underOdds"),
                    variant="forecast_weather",
                    weather_x=None if forecast is None else forecast.get("x"),
                    weather_fit=fit,
                )
            else:
                raise ValueError(f"unknown totals variant {variant!r}")
            reasons.setdefault(str(g.season), Counter())[reason] += 1
            if probability is None:
                continue
            candidate.append(_record(g, probability, row, reason))
    return {
        "variant": variant,
        "main": main_records,
        "candidate": candidate,
        "reasons": {season: dict(sorted(counts.items())) for season, counts in sorted(reasons.items())},
        "folds": folds,
    }


def _predictions(records: Iterable[dict]) -> list[GamePrediction]:
    return [
        GamePrediction(
            season=record["season"],
            week=record["week"],
            game_id=record["gameId"],
            market=record["market"],
            line=record["line"],
            outcome=record["outcome"],
            probability=record["probability"],
        )
        for record in records
    ]


def compare_market(
    main_records: Iterable[dict],
    candidate_records: Iterable[dict],
    market: str = "total",
    seasons=TEST_SEASONS,
) -> dict:
    """Paired scores on identical decided games and the gate verdict.

    Main stays on the left. The gate reads the unrounded per-season scores
    from ``paired_scores.gate_blocks``. Retrospective: never release evidence.
    """
    report = paired_report(_predictions(main_records), _predictions(candidate_records))
    candidate, main = gate_blocks(report, market)
    passes = beats_main_each_season(candidate, main, seasons=seasons)
    blocks = report["markets"][market]["seasons"]
    return {
        "market": market,
        "seasons": [int(season) for season in seasons],
        "passes": bool(passes),
        "verdict": "candidate beats main in every season" if passes else "does not beat main in every season",
        "blocks": blocks,
        "gateCandidate": candidate,
        "gateMain": main,
        "kind": "retrospective",
        "releaseEvidence": "unavailable",
        "report": report_json(report, seasons),
    }


def _verified(record: dict) -> str | None:
    """Why one record's pregame timing is not proven, or None when it is."""
    received = record.get("quoteReceivedAt")
    kickoff = record.get("kickoff")
    try:
        received_at = datetime.fromisoformat(received) if received else None
        kickoff_at = datetime.fromisoformat(kickoff) if kickoff else None
    except (TypeError, ValueError):
        return "bad_timestamp"
    if received_at is None or received_at.tzinfo is None:
        return "no_quote_receipt"
    if kickoff_at is None or kickoff_at.tzinfo is None:
        return "no_kickoff"
    if not received_at < kickoff_at:
        return "quote_not_before_kickoff"
    if record.get("inputsVerified") is not True:
        return "inputs_not_verified"
    for stamp in record.get("inputsAvailableAt") or []:
        try:
            available = datetime.fromisoformat(stamp)
        except (TypeError, ValueError):
            return "bad_timestamp"
        if available.tzinfo is None or available > received_at:
            return "input_after_cutoff"
    return None


def verified_result(
    main_records: Iterable[dict],
    candidate_records: Iterable[dict],
    market: str = "total",
    seasons=TEST_SEASONS,
    min_n: int = MIN_SEASON,
) -> dict:
    """The gate on verified pairs only. ``passes`` is True only on a verified win.

    A record counts when its quote receipt time is strictly before kickoff,
    its inputs are marked verified, and every input arrived by that receipt
    time. Both sides of a pair have to count. A season with fewer than
    ``min_n`` verified decided pairs leaves the result unavailable.
    """
    rejected: Counter = Counter()
    kept: dict[str, list[dict]] = {"main": [], "candidate": []}
    for side, records in (("main", main_records), ("candidate", candidate_records)):
        for record in records:
            reason = _verified(record)
            if reason is None:
                kept[side].append(record)
            else:
                rejected[f"{side}:{reason}"] += 1
    comparison = compare_market(kept["main"], kept["candidate"], market, seasons)
    blocks = comparison["blocks"]
    short = [
        int(season)
        for season in seasons
        if (blocks.get(str(season)) or {}).get("status") != "scored"
        or int((blocks.get(str(season)) or {}).get("n") or 0) < min_n
    ]
    if short:
        return {
            "status": "unavailable",
            "passes": False,
            "reason": (
                "Too few verified pregame pairs in "
                + ", ".join(str(season) for season in short)
                + f" (a season needs {min_n})."
            ),
            "rejected": dict(sorted(rejected.items())),
        }
    return {
        "status": "verified",
        "passes": comparison["passes"],
        "rejected": dict(sorted(rejected.items())),
        "blocks": blocks,
    }


# --------------------------------------------------------------------------
# IDEA 1 experiment
# --------------------------------------------------------------------------


def _frozen_download(original):
    """train.download without the forced refresh, so every arm reads the same files."""

    def fetch(url, dest, *, force=False):  # noqa: ARG001 - frozen inputs on purpose
        return original(url, dest, force=False)

    return fetch


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _season_summary(comparison: dict, seasons: Sequence[int]) -> dict:
    out = {}
    for season in seasons:
        block = comparison["blocks"].get(str(season)) or {}
        if block.get("status") != "scored":
            out[str(season)] = {"status": "unavailable", **{k: block.get(k) for k in ("n", "unmatched", "excluded")}}
            continue
        out[str(season)] = {
            "status": "scored",
            "n": block["n"],
            "pushes": block["pushes"],
            "unmatched": block["unmatched"],
            "excluded": block["excluded"],
            "mainBrier": block["main"]["brier"],
            "candidateBrier": block["candidate"]["brier"],
            "mainLogLoss": block["main"]["logLoss"],
            "candidateLogLoss": block["candidate"]["logLoss"],
            "diffBrier": block["difference"]["brier"],
            "diffLogLoss": block["difference"]["logLoss"],
            "seBrier": block["standardError"]["brier"],
            "seLogLoss": block["standardError"]["logLoss"],
        }
    return out


def run_idea1(cache: Path) -> dict:
    """Variant A and Variant B against main, and B against A, for the total.

    Reads the same cached files train.py reads (``cache`` is train.CACHE).
    """
    import pandas as pd

    import train
    from build_features import forecast_total_asof

    train.download = _frozen_download(train.download)
    schedule = train.load_schedule()
    latest = int(schedule["season"].max())
    seasons = list(range(train.FIRST_SEASON, latest + 1))
    offense = train.load_offense(seasons)
    outs = train.load_outs(seasons)
    _team_games, games = train.assemble(schedule, offense, outs)
    snaps = train.acquire_snaps(seasons, cache, fetch=train.download)
    extra = train._lookup(schedule)
    kept = {game.game_id for game in games}
    weather = train.historical_weather(train.weather_rows(extra, kept), cache / "weather")
    contexts = train.attach_longitudes(train.contexts_for(games, extra, weather), extra, cache / "weather")
    quarterbacks = train.load_quarterbacks(cache, seasons)
    detailed = train.load_out_players(cache, seasons)
    built, _live = train.assemble_v2(contexts, quarterbacks, snaps, detailed)

    frame = pd.read_csv(cache / "games.csv", low_memory=False)
    rows = {}
    for record in frame.to_dict("records"):
        clean = {key: (None if isinstance(value, float) and math.isnan(value) else value) for key, value in record.items()}
        rows[str(clean["game_id"])] = clean
    # nflverse closes carry no receipt time, so no game has a provable cutoff.
    cutoffs: dict[str, datetime] = {}
    forecasts = forecast_total_asof(list(rows.values()), cache, cutoffs)
    receipts = cache / "forecast-receipts"
    receipt_files = sorted(receipts.glob("*/*.json")) if receipts.exists() else []
    asof = build_asof_rows(
        built,
        rows,
        contexts={context.game_id: context for context in contexts},
        out_weeks={(out.season, out.week) for out in detailed},
        forecasts=forecasts,
        cutoffs=cutoffs,
    )
    main_result = walk_forward_v2(built)
    variant_a = walk_weeks(built, asof, "fallback", main_result=main_result)
    variant_b = walk_weeks(built, asof, "forecast_weather", main_result=main_result)
    shown = sorted(set(SENSITIVITY_SEASONS) | set(TEST_SEASONS))
    comparisons = {}
    for name, main_side, cand_side in (
        ("A_vs_main", variant_a["main"], variant_a["candidate"]),
        ("B_vs_main", variant_b["main"], variant_b["candidate"]),
        ("B_vs_A", variant_a["candidate"], variant_b["candidate"]),
    ):
        comparison = compare_market(main_side, cand_side, "total", TEST_SEASONS)
        comparisons[name] = {
            "passes": comparison["passes"],
            "seasons": _season_summary(comparison, shown),
            "verified": verified_result(main_side, cand_side, "total"),
        }
    weather_used = Counter(
        str(record["season"]) for record in variant_b["candidate"] if record["reason"] == "weather"
    )
    # Inputs main read as zero because they were missing, on the games main scored.
    missing: dict[str, Counter] = {}
    for record in variant_a["main"]:
        counts = missing.setdefault(str(record["season"]), Counter())
        counts["games"] += 1
        for name in (asof.get(record["gameId"]) or {}).get("unavailable") or []:
            counts[name] += 1
    return {
        "label": RETROSPECTIVE,
        "unverified": UNVERIFIED,
        "frozen": {
            "gamesCsvSha256": _sha256(cache / "games.csv"),
            "seasons": [seasons[0], seasons[-1]],
            "v2Rows": len(built),
            "trainedThrough": main_result.fold_params[-1]["trainedThrough"] if main_result.fold_params else None,
        },
        "forecastReceiptFiles": len(receipt_files),
        "gamesWithVerifiedForecast": len(forecasts),
        "weatherAdjustedGames": dict(sorted(weather_used.items())),
        "unavailableInputs": {season: dict(sorted(counts.items())) for season, counts in sorted(missing.items())},
        "reasons": {"A": variant_a["reasons"], "B": variant_b["reasons"]},
        "comparisons": comparisons,
        "bFolds": {
            "count": len(variant_b["folds"]),
            "withFit": sum(1 for fold in variant_b["folds"] if fold["beta"] is not None),
        },
    }


def main(argv=None) -> None:
    import train

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cache", type=Path, default=train.CACHE)
    parser.add_argument("--out", type=Path, default=train.CACHE / "idea-1-results.json")
    args = parser.parse_args(argv)
    result = run_idea1(args.cache)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    for name, block in result["comparisons"].items():
        print(name, "passes" if block["passes"] else "fails", json.dumps(block["seasons"], indent=1))
    print("Wrote", args.out)


if __name__ == "__main__":
    main()
