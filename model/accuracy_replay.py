"""Week-by-week replay that pairs main with a research candidate on identical games.

Research only (ideas/CONSENSUS.md, mandatory experiment protocol, IDEA 2).
Nothing here changes a served chance, the published model, the scorecard or
the app.

* ``build_asof_rows`` holds, per game, the two-sided spread price, the home
  betting line, the cover result and the quote timing that is known.
* ``walk_weeks`` reproduces main with ``walk_forward_v2`` on main's rows and
  refits the candidate the same way on its own rows. Every scale and every
  recalibration is fit on earlier weeks only (``walk_forward_v2`` raises if a
  fold ever reads its own week).
* ``compare_market`` pairs the two with ``paired_scores.paired_report`` and
  runs ``gate_math.beats_main_each_season`` on the unrounded scores.
* ``verified_result`` keeps only pairs whose pregame timing is proven for
  both sides. The nflverse consensus close carries no receipt time, so a
  replay on it is retrospective and its release evidence is unavailable.

Run the IDEA 2 experiment (free nflverse files and the Open-Meteo archive
already cached under model/.cache; no Odds API call, nothing downloaded):

    python model/accuracy_replay.py --out model/.cache/idea-2-results.json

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
from nfl_model_v2 import V2Game, no_vig_probability, walk_forward_v2
from paired_scores import RETROSPECTIVE, gate_blocks, paired_report, report_json

QUOTE_SOURCE = "nflverse-consensus-close"
SENSITIVITY_SEASONS = (2023, 2024)
MELBOURNE = "2026_01_SF_LA"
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


def build_asof_rows(
    v2_rows: Sequence[V2Game],
    schedule: dict[str, dict],
    *,
    cutoffs: dict[str, datetime] | None = None,
) -> dict[str, dict]:
    """One as-of row per game ID for the spread market.

    ``schedule`` maps a game ID to its nflverse row (``home_spread_odds``,
    ``away_spread_odds``, ``gameday``, ``gametime``). ``line`` is the home
    betting number, ``-market_margin``. ``p`` is the two-sided no-vig home
    cover chance, or None when a price is missing. ``outcome`` is 1, 0, or
    None for a push; ``decided`` is False for a push or an unplayed game.
    """
    rows: dict[str, dict] = {}
    for game in v2_rows:
        info = schedule.get(game.game_id) or {}
        home_odds = _number(info.get("home_spread_odds"))
        away_odds = _number(info.get("away_spread_odds"))
        p = None
        if home_odds is not None and away_odds is not None:
            p = no_vig_probability(home_odds, away_odds)
        outcome = None
        decided = False
        if game.margin is not None and game.market_margin is not None:
            diff = float(game.margin) - float(game.market_margin)
            if abs(diff) >= 1e-6:
                outcome = 1.0 if diff > 0 else 0.0
                decided = True
        cutoff = (cutoffs or {}).get(game.game_id)
        rows[game.game_id] = {
            "season": int(game.season),
            "week": int(game.week),
            "gameId": game.game_id,
            "regular": bool(game.regular),
            "line": None if game.market_margin is None else -float(game.market_margin),
            "homeOdds": home_odds,
            "awayOdds": away_odds,
            "p": p,
            "outcome": outcome,
            "decided": decided,
            "quoteSource": QUOTE_SOURCE,
            "quoteReceivedAt": _iso(cutoff),
            "kickoff": _iso(kickoff_utc(info)),
        }
    return rows


def _record(prediction: GamePrediction, asof: dict | None, side: str) -> dict:
    asof = asof or {}
    return {
        "season": int(prediction.season),
        "week": int(prediction.week),
        "gameId": prediction.game_id,
        "market": prediction.market,
        "line": float(prediction.line),
        "outcome": prediction.outcome,
        "probability": float(prediction.probability),
        "side": side,
        "quoteSource": asof.get("quoteSource"),
        "quoteReceivedAt": asof.get("quoteReceivedAt"),
        "kickoff": asof.get("kickoff"),
        "inputsVerified": False,
    }


def _check_folds(result, name: str) -> list:
    for season, week, last_train in result.folds:
        if tuple(last_train) >= (season, week):
            raise RuntimeError(f"{name} trained on its own test week {season} {week}")
    return result.folds


def walk_weeks(
    main_rows: Sequence[V2Game],
    candidate_rows: Sequence[V2Game],
    asof: dict[str, dict],
    *,
    market: str = "spread",
    main_result=None,
    candidate_result=None,
) -> dict:
    """Main's forecasts and the candidate's, game by game, week by week.

    Main is ``walk_forward_v2`` on main's rows, unchanged: its existing
    training minimum, its weekly ridge scales and its Platt recalibration.
    The candidate is the same procedure on its own rows, so its scales and
    cover calibration are refit on corrected earlier weeks only.
    """
    main_fit = main_result if main_result is not None else walk_forward_v2(main_rows)
    cand_fit = candidate_result if candidate_result is not None else walk_forward_v2(candidate_rows)
    _check_folds(main_fit, "main")
    _check_folds(cand_fit, "candidate")
    main_records = [
        _record(g, asof.get(g.game_id), "main") for g in main_fit.game_predictions if g.market == market
    ]
    candidate_records = [
        _record(g, asof.get(g.game_id), "candidate")
        for g in cand_fit.game_predictions
        if g.market == market
    ]
    return {
        "market": market,
        "main": main_records,
        "candidate": candidate_records,
        "mainFit": main_fit,
        "candidateFit": cand_fit,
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
    market: str = "spread",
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
    market: str = "spread",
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
# IDEA 2 experiment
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


def season_summary(comparison: dict, seasons: Sequence[int]) -> dict:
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
            "weeks": block["weeks"],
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


def _without(records: Iterable[dict], game_ids: set[str]) -> list[dict]:
    return [record for record in records if record["gameId"] not in game_ids]


def travel_differences(main_rows: Sequence[V2Game], other_rows: Sequence[V2Game]) -> dict:
    """Per season: how many games' travel points differ, and the largest gap."""
    other = {row.game_id: row for row in other_rows}
    out: dict[str, dict] = {}
    for row in main_rows:
        twin = other.get(row.game_id)
        if twin is None:
            continue
        bucket = out.setdefault(str(row.season), {"games": 0, "changed": 0, "mainNonzero": 0, "otherNonzero": 0})
        bucket["games"] += 1
        if abs(row.travel_margin) > 1e-12:
            bucket["mainNonzero"] += 1
        if abs(twin.travel_margin) > 1e-12:
            bucket["otherNonzero"] += 1
        if abs(row.travel_margin - twin.travel_margin) > 1e-12:
            bucket["changed"] += 1
    return dict(sorted(out.items()))


def registry_diagnostic(cache: Path) -> dict:
    """tools/feature_gate.py score_registry's travel test, main vs corrected rows.

    Offline: the schedule is the cached file, no forecast is fetched (travel
    does not read weather), and the registry file is not written. Cover and
    win are scored separately against the closing no-vig chance. A win here
    is not a reason to change the served model, and this coefficient is
    never stacked onto version 2.
    """
    import sys

    tools = Path(__file__).resolve().parents[1] / "tools"
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    import feature_gate
    from gate_math import score_column

    games = feature_gate.load_schedule(cache / "games.csv")
    out: dict = {"seasons": [feature_gate.FIRST_SEASON, feature_gate.LAST_SEASON]}
    for mode in ("main", "corrected"):
        log: dict = {}
        rows, _props, _coverage, _slate = feature_gate.walk_games(
            games, {}, {}, {}, {}, [], travel=mode, travel_log=log
        )
        markets = {}
        for market in ("cover", "win"):
            baseline, outcome = feature_gate.MARKETS[market]
            result = score_column(rows, "travel_zones", baseline, outcome)
            feature_gate._guard_folds(result, f"travel_zones {mode} {market}")
            markets[market] = result["seasons"]
        reasons: dict[str, Counter] = {}
        for row in rows:
            if mode == "corrected":
                reasons.setdefault(str(row["season"]), Counter())[log.get(row["game_id"], {}).get("reason", "missing")] += 1
        out[mode] = {
            "markets": markets,
            "promotedByRegistryRule": all(
                all(
                    (markets[m].get(str(s)) or {}).get("status") == "scored"
                    and markets[m][str(s)]["n"] >= MIN_SEASON
                    and markets[m][str(s)]["brier"] < markets[m][str(s)]["brierBaseline"]
                    and markets[m][str(s)]["logLoss"] < markets[m][str(s)]["logLossBaseline"]
                    for s in TEST_SEASONS
                )
                for m in ("win", "cover")
            ),
            "reasons": {season: dict(sorted(c.items())) for season, c in sorted(reasons.items())},
            "melbourneZones": next(
                (row["travel_zones"] for row in rows if row["game_id"] == MELBOURNE), None
            ),
        }
    return out


def run_idea2(cache: Path) -> dict:
    """Corrected travel against main for the spread, plus the diagnostics.

    Reads the same cached files train.py reads (``cache`` is train.CACHE).
    """
    import pandas as pd

    import train
    from nfl_model_v2 import assemble_v2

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

    main_rows, _ = assemble_v2(contexts, quarterbacks, snaps, detailed, travel="main")
    travel_log: dict = {}
    corrected_rows, _ = assemble_v2(
        contexts, quarterbacks, snaps, detailed, travel="corrected", travel_log=travel_log
    )
    no_travel_rows, _ = assemble_v2(contexts, quarterbacks, snaps, detailed, travel="none")

    frame = pd.read_csv(cache / "games.csv", low_memory=False)
    rows = {}
    for record in frame.to_dict("records"):
        clean = {key: (None if isinstance(value, float) and math.isnan(value) else value) for key, value in record.items()}
        rows[str(clean["game_id"])] = clean
    # nflverse closes carry no receipt time, so no game has a provable cutoff.
    asof = build_asof_rows(main_rows, rows, cutoffs={})

    main_fit = walk_forward_v2(main_rows)
    corrected = walk_weeks(main_rows, corrected_rows, asof, main_result=main_fit)
    no_travel = walk_weeks(main_rows, no_travel_rows, asof, main_result=main_fit)
    shown = sorted(set(SENSITIVITY_SEASONS) | set(TEST_SEASONS))
    comparisons = {}
    for name, main_side, cand_side in (
        ("corrected_vs_main", corrected["main"], corrected["candidate"]),
        ("no_travel_vs_main", no_travel["main"], no_travel["candidate"]),
        (
            "corrected_vs_main_without_melbourne",
            _without(corrected["main"], {MELBOURNE}),
            _without(corrected["candidate"], {MELBOURNE}),
        ),
        # Diagnostic only: the no-travel refit on the left, corrected on the right.
        ("corrected_vs_no_travel", no_travel["candidate"], corrected["candidate"]),
    ):
        comparison = compare_market(main_side, cand_side, "spread", TEST_SEASONS)
        comparisons[name] = {
            "passes": comparison["passes"],
            "seasons": season_summary(comparison, shown),
            "verified": verified_result(main_side, cand_side, "spread"),
            "unmatchedTest": [r for r in comparison["report"]["unmatched"]],
            "excludedTest": [r for r in comparison["report"]["excluded"]],
        }

    reasons: dict[str, Counter] = {}
    for row in corrected_rows:
        entry = travel_log.get(row.game_id) or {}
        reasons.setdefault(str(row.season), Counter())[entry.get("reason", "missing")] += 1
    by_id_main = {row.game_id: row for row in main_rows}
    by_id_corr = {row.game_id: row for row in corrected_rows}
    neutral_games = []
    for context in contexts:
        if context.neutral and context.season in shown:
            entry = travel_log.get(context.game_id) or {}
            neutral_games.append(
                {
                    "gameId": context.game_id,
                    "stadium": (extra.get(context.game_id) or {}).get("stadium"),
                    "mainTravelPoints": by_id_main[context.game_id].travel_margin,
                    "correctedZones": entry.get("zones"),
                    "correctedReason": entry.get("reason"),
                    "correctedTravelPoints": by_id_corr[context.game_id].travel_margin,
                }
            )
    final = lambda fit: fit.fold_params[-1] if fit.fold_params else None  # noqa: E731
    return {
        "label": RETROSPECTIVE,
        "unverified": UNVERIFIED,
        "frozen": {
            "gamesCsvSha256": _sha256(cache / "games.csv"),
            "seasons": [seasons[0], seasons[-1]],
            "v2Rows": len(main_rows),
            "trainedThrough": final(main_fit)["trainedThrough"] if main_fit.fold_params else None,
        },
        "comparisons": comparisons,
        "travelReasons": {season: dict(sorted(c.items())) for season, c in sorted(reasons.items())},
        "travelChanged": {
            "corrected": travel_differences(main_rows, corrected_rows),
            "none": travel_differences(main_rows, no_travel_rows),
        },
        "melbourne": {
            "mainTravelPoints": by_id_main[MELBOURNE].travel_margin if MELBOURNE in by_id_main else None,
            "correctedZones": (travel_log.get(MELBOURNE) or {}).get("zones"),
            "correctedReason": (travel_log.get(MELBOURNE) or {}).get("reason"),
            "correctedTravelPoints": by_id_corr[MELBOURNE].travel_margin if MELBOURNE in by_id_corr else None,
        },
        "neutralGames": neutral_games,
        "finalScales": {
            "main": final(main_fit)["scales"] if main_fit.fold_params else None,
            "corrected": final(corrected["candidateFit"])["scales"] if corrected["candidateFit"].fold_params else None,
            "none": final(no_travel["candidateFit"])["scales"] if no_travel["candidateFit"].fold_params else None,
        },
        "registry": registry_diagnostic(cache),
    }


def main(argv=None) -> None:
    import train

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cache", type=Path, default=train.CACHE)
    parser.add_argument("--out", type=Path, default=train.CACHE / "idea-2-results.json")
    args = parser.parse_args(argv)
    result = run_idea2(args.cache)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False, default=str) + "\n")
    for name, block in result["comparisons"].items():
        print(name, "passes" if block["passes"] else "fails", json.dumps(block["seasons"], indent=1))
    print("Wrote", args.out)


if __name__ == "__main__":
    main()
