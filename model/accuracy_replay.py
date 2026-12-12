"""Week-by-week moneyline replay: power de-vig against main on identical games.

Research only (ideas/CONSENSUS.md, mandatory experiment protocol, IDEA 3).
Nothing here changes a served chance, the published model, the scorecard or
the app.

* ``build_asof_rows`` holds, per game, both original moneyline prices from
  one snapshot (``assets/closing-lines.json`` through
  ``tools/accuracy_scorecard.official_markets``), the home-win result (a tie
  is a push) and whatever quote timing is known.
* ``walk_weeks`` builds three forecasts for every game:
  - ``main``: the scorecard's existing moneyline forecast (``game_lines``),
    the proportional no-vig chance shifted by version 2's rest and travel
    points, using the walk-forward fold that ended before the game's week.
    Travel reads team home grounds rebuilt from earlier weeks only, never
    the published final team map.
  - ``power``: ``nfl_model_v2.power_home_probability``. Nothing is fitted.
  - ``proportional``: ``nfl_model_v2.no_vig_probability``. Nothing is fitted.
* ``compare_market`` pairs two of them with ``paired_scores.paired_report``
  (``market="h2h"``) and runs ``gate_math.beats_main_each_season`` on the
  unrounded scores.
* ``verified_result`` keeps only pairs whose pregame timing is proven for
  both sides. The nflverse consensus close carries no receipt time, so a
  replay on it is retrospective and its release evidence is unavailable.

Run the IDEA 3 experiment (free nflverse files already cached under
model/.cache; no Odds API call, nothing downloaded):

    python model/accuracy_replay.py --out /tmp/idea-3-results.json

A comparison, not a pick.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Sequence

from gate_math import MIN_SEASON, TEST_SEASONS, beats_main_each_season
from nfl_model import GamePrediction
from nfl_model_v2 import no_vig_probability, power_home_probability
from paired_scores import MONEYLINE, gate_blocks, paired_report, report_json

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import accuracy_scorecard as scorecard  # noqa: E402

QUOTE_SOURCE = "nflverse-consensus-close"
SENSITIVITY_SEASONS = (2023, 2024)
ARMS = ("main", "power", "proportional")
UNVERIFIED = (
    "The nflverse consensus close has no receipt time, so no prediction cutoff can be "
    "proven. Main's walk-forward scales were also fit on rows that read eventual "
    "starting quarterbacks, archived weather and injury reports whose timing is not checked."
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


def _parse(value) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Rows
# --------------------------------------------------------------------------


def build_asof_rows(
    official: dict,
    schedule: Sequence[dict],
    seasons: Iterable[int],
    *,
    game_ids: dict[tuple, str] | None = None,
    receipts: dict[tuple, dict] | None = None,
) -> dict[tuple, dict]:
    """One as-of moneyline row per game, keyed ``(season, week, away, home)``.

    ``official`` is the ``assets/closing-lines.json`` document; prices come
    from ``scorecard.official_markets`` so both originals are read from the
    same row, before the proportional step. ``schedule`` is the scorecard's
    schedule (``schedule_from_csv``) for dates and kickoffs. ``receipts``
    may give ``homeAt`` and ``awayAt`` per game; two sides recorded at
    different times are never combined (``split_snapshot``). A row with no
    usable pair of prices is kept with ``unavailable`` set, never filled in.
    """
    index = {
        (game["season"], game["week"], game["away"], game["home"]): game for game in schedule or []
    }
    rows: dict[tuple, dict] = {}
    for season in seasons:
        for key, game in scorecard.official_markets(official, season).items():
            market = (game.get("markets") or {}).get("h2h") or {}
            home_price = _number(market.get("homePrice"))
            away_price = _number(market.get("awayPrice"))
            unavailable = None
            if home_price is None or away_price is None:
                unavailable = "missing_price"
            stamp = (receipts or {}).get(key) or {}
            home_at, away_at = _parse(stamp.get("homeAt")), _parse(stamp.get("awayAt"))
            received = None
            if home_at is not None or away_at is not None:
                if home_at is None or away_at is None or home_at != away_at:
                    unavailable = unavailable or "split_snapshot"
                else:
                    received = home_at
            home_score, away_score = game.get("home_score"), game.get("away_score")
            outcome = None
            decided = False
            if home_score is not None and away_score is not None and home_score != away_score:
                outcome = 1.0 if home_score > away_score else 0.0
                decided = True
            scheduled = index.get(key) or {}
            season_id, week, away, home = key
            rows[key] = {
                "season": int(season_id),
                "week": int(week),
                "away": away,
                "home": home,
                "gameId": (game_ids or {}).get(key) or f"{season_id}_{week:02d}_{away}_{home}",
                "homePrice": home_price,
                "awayPrice": away_price,
                "source": QUOTE_SOURCE,
                "quoteReceivedAt": _iso(received),
                "kickoff": _iso(scheduled.get("kickoff")),
                "date": scheduled.get("date"),
                "played": home_score is not None and away_score is not None,
                "outcome": outcome,
                "decided": decided,
                "unavailable": unavailable,
            }
    return rows


def home_longitudes_by_week(contexts: Sequence) -> dict[tuple[int, int], dict[str, float]]:
    """Each week's team home longitudes, built from earlier weeks only.

    The same rule as ``nfl_model_v2.assemble_v2``: after a week is played,
    a team's home longitude becomes the stadium of its latest home game in
    that week, when the stadium is known. The map for ``(season, week)``
    holds only games from weeks before it. ``contexts`` are version 2's game
    contexts (``season``, ``week``, ``home``, ``game_lon``).
    """
    weeks: dict[tuple[int, int], list] = {}
    for game in contexts:
        weeks.setdefault((int(game.season), int(game.week)), []).append(game)
    state: dict[str, float] = {}
    out: dict[tuple[int, int], dict[str, float]] = {}
    for key in sorted(weeks):
        out[key] = dict(state)
        for game in weeks[key]:
            if game.game_lon is not None:
                state[game.home] = float(game.game_lon)
    out[(10**6, 0)] = dict(state)
    return out


def lons_before(by_week: dict[tuple[int, int], dict[str, float]], season: int, week: int) -> dict[str, float]:
    """The home longitudes known before ``(season, week)``.

    A week with no version 2 game reads the map of the next week that has
    one: nothing was played in between.
    """
    target = (int(season), int(week))
    later = [key for key in by_week if key >= target]
    return dict(by_week[min(later)]) if later else {}


def main_probability(row: dict, bits: dict, schedule: Sequence[dict], home_lons: dict[str, float]) -> float | None:
    """Main's existing moneyline forecast, unrounded.

    Exactly the ``h2h`` branch of ``scorecard.game_lines``: the proportional
    no-vig chance shifted by the fold's rest and travel points, no
    calibration. Only the travel map differs: home grounds known before the
    week instead of the published final map.
    """
    chance = scorecard.no_vig(
        scorecard.american_to_decimal(row["homePrice"]),
        scorecard.american_to_decimal(row["awayPrice"]),
    )
    if chance is None:
        return None
    residual, _total = scorecard._margin_residual(
        bits, schedule, row["away"], row["home"], row["date"], home_lons=home_lons
    )
    return scorecard.shifted_probability(chance, residual, bits["sigma"])


def walk_weeks(
    asof: dict[tuple, dict],
    folds: list,
    schedule: Sequence[dict],
    home_lons: dict[tuple[int, int], dict[str, float]],
    seasons: Iterable[int],
) -> dict:
    """Main, power and proportional forecasts for every played game in ``seasons``.

    ``folds`` is ``scorecard._fold_bits(model)``. Each game reads the newest
    fold trained through a week strictly before its own, and that fold is
    checked again here. A game with no such fold, or no usable prices, gets
    no forecast on any side and is counted.
    """
    wanted = {int(season) for season in seasons}
    records: dict[str, list[dict]] = {arm: [] for arm in ARMS}
    skipped: Counter = Counter()
    clamped = Counter()
    for key in sorted(asof):
        row = asof[key]
        if row["season"] not in wanted or not row["played"]:
            continue
        label = str(row["season"])
        if row["unavailable"]:
            skipped[f"{label}:{row['unavailable']}"] += 1
            continue
        bits = scorecard._bits_for_week(folds, row["season"], row["week"])
        if bits is None:
            skipped[f"{label}:no_fold"] += 1
            continue
        if tuple(bits["trainedThrough"]) >= (row["season"], row["week"]):
            raise RuntimeError(f"fold for {row['gameId']} saw its own week")
        lons = lons_before(home_lons, row["season"], row["week"])
        main = main_probability(row, bits, schedule, lons)
        power = power_home_probability(row["homePrice"], row["awayPrice"])
        proportional = no_vig_probability(row["homePrice"], row["awayPrice"])
        if main is None or power is None or proportional is None:
            skipped[f"{label}:no_forecast"] += 1
            continue
        if main in (0.02, 0.98):
            clamped[label] += 1
        for arm, probability in (("main", main), ("power", power[0]), ("proportional", proportional)):
            records[arm].append(
                {
                    "season": row["season"],
                    "week": row["week"],
                    "gameId": row["gameId"],
                    "market": MONEYLINE,
                    "line": None,
                    "outcome": row["outcome"],
                    "probability": float(probability),
                    "homePrice": row["homePrice"],
                    "awayPrice": row["awayPrice"],
                    "source": row["source"],
                    "cutoff": row["quoteReceivedAt"],
                    "quoteReceivedAt": row["quoteReceivedAt"],
                    "kickoff": row["kickoff"],
                    "trainedThrough": list(bits["trainedThrough"]) if arm == "main" else None,
                    "inputsVerified": False,
                    "side": arm,
                }
            )
    return {
        "records": records,
        "skipped": dict(sorted(skipped.items())),
        "mainClampedAt2or98": dict(sorted(clamped.items())),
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
            home_price=record.get("homePrice"),
            away_price=record.get("awayPrice"),
            source=record.get("source"),
            cutoff=record.get("cutoff"),
        )
        for record in records
    ]


def compare_market(
    main_records: Iterable[dict],
    candidate_records: Iterable[dict],
    market: str = MONEYLINE,
    seasons=TEST_SEASONS,
) -> dict:
    """Paired scores on identical decided games and the gate verdict.

    Main stays on the left. The gate reads the unrounded per-season scores
    from ``paired_scores.gate_blocks``. Retrospective: never release evidence.
    """
    report = paired_report(
        _predictions(main_records), _predictions(candidate_records), markets=(market,)
    )
    candidate, main = gate_blocks(report, market)
    passes = beats_main_each_season(candidate, main, seasons=seasons)
    return {
        "market": market,
        "seasons": [int(season) for season in seasons],
        "passes": bool(passes),
        "blocks": report["markets"][market]["seasons"],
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
    market: str = MONEYLINE,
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


def season_summary(comparison: dict, seasons: Sequence[int]) -> dict:
    out = {}
    for season in seasons:
        block = comparison["blocks"].get(str(season)) or {}
        if block.get("status") != "scored":
            out[str(season)] = {"status": "unavailable", **{k: block.get(k) for k in ("n", "pushes", "unmatched", "excluded")}}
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


# --------------------------------------------------------------------------
# IDEA 3 experiment
# --------------------------------------------------------------------------


def _frozen_download(original: Callable):
    """train.download without the forced refresh, so every arm reads the same files."""

    def fetch(url, dest, *, force=False):  # noqa: ARG001 - frozen inputs on purpose
        return original(url, dest, force=False)

    return fetch


def _no_network(*_args, **_kwargs):
    raise RuntimeError("accuracy_replay is offline: a cached file was missing")


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _v2_contexts_and_fit(cache: Path):
    """Version 2's contexts and walk-forward fit, from the cached files only."""
    import train
    import weather
    from nfl_model_v2 import assemble_v2, walk_forward_v2

    train.download = _frozen_download(train.download)
    weather._request = _no_network
    schedule = train.load_schedule()
    latest = int(schedule["season"].max())
    seasons = list(range(train.FIRST_SEASON, latest + 1))
    offense = train.load_offense(seasons)
    outs = train.load_outs(seasons)
    _team_games, games = train.assemble(schedule, offense, outs)
    snaps = train.acquire_snaps(seasons, cache, fetch=train.download)
    extra = train._lookup(schedule)
    kept = {game.game_id for game in games}
    weather_obs = train.historical_weather(train.weather_rows(extra, kept), cache / "weather")
    contexts = train.attach_longitudes(train.contexts_for(games, extra, weather_obs), extra, cache / "weather")
    quarterbacks = train.load_quarterbacks(cache, seasons)
    detailed = train.load_out_players(cache, seasons)
    rows, live = assemble_v2(contexts, quarterbacks, snaps, detailed)
    fit = walk_forward_v2(rows)
    return contexts, rows, live, fit


def _fold_document(published: dict, fit) -> dict:
    """A model document whose walk-forward folds are every fold of ``fit``.

    Rounded exactly as ``train.walk_forward_block`` rounds published folds,
    so the scorecard reads them through the same ``_fold_bits`` path.
    """
    from train import _round

    folds = [
        {
            **fold,
            "scales": {key: _round(value) for key, value in fold["scales"].items()},
            "coverCalibration": {key: _round(value) for key, value in fold["coverCalibration"].items()},
            "totalCalibration": {key: _round(value) for key, value in fold["totalCalibration"].items()},
        }
        for fold in fit.fold_params
    ]
    v2 = dict(published["v2"])
    v2["walkForward"] = {"folds": folds}
    return {**published, "v2": v2}


def run_idea3(cache: Path) -> dict:
    """Power de-vig against main and against proportional, on the moneyline."""
    model_path = ROOT / "assets" / "nfl-model.json"
    closing_path = ROOT / "assets" / "closing-lines.json"
    published = json.loads(model_path.read_text())
    official = json.loads(closing_path.read_text())
    games_csv = cache / "games.csv"
    schedule = scorecard.schedule_from_csv(games_csv.read_text())

    contexts, v2_rows, live, fit = _v2_contexts_and_fit(cache)
    home_lons = home_longitudes_by_week(contexts)
    game_ids = {}
    for game in contexts:
        game_ids[(int(game.season), int(game.week), scorecard.alias(game.away), scorecard.alias(game.home))] = game.game_id

    # Reproduction checks: the rebuilt final map and the regenerated folds
    # against what main publishes.
    final_map = home_lons[(10**6, 0)]
    published_map = {team: (row or {}).get("homeLon") for team, row in published["v2"]["teams"].items()}
    map_diffs = {
        team: [published_map.get(team), None if final_map.get(team) is None else round(final_map[team], 4)]
        for team in sorted(set(published_map) | set(final_map))
        if published_map.get(team) != (None if final_map.get(team) is None else round(final_map[team], 4))
    }
    regenerated_doc = _fold_document(published, fit)
    published_folds = scorecard._fold_bits(published)
    regenerated_folds = scorecard._fold_bits(regenerated_doc)
    regen_by_week = {through: bits for through, bits in regenerated_folds}
    fold_mismatch = 0
    keys = ("scales", "totalScales", "cover", "total")
    for through, bits in published_folds:
        other = regen_by_week.get(through)
        if other is None or any(list(bits[k]) != list(other[k]) for k in keys):
            fold_mismatch += 1

    all_seasons = sorted(set(SENSITIVITY_SEASONS) | set(TEST_SEASONS))
    asof = build_asof_rows(official, schedule, all_seasons, game_ids=game_ids)

    # Primary: main exactly as the scorecard grades it, from the published folds.
    primary = walk_weeks(asof, published_folds, schedule, home_lons, TEST_SEASONS)
    # Sensitivity: the same rule with folds regenerated from the cached files.
    sensitivity = walk_weeks(asof, regenerated_folds, schedule, home_lons, all_seasons)

    def comparisons(walked: dict, seasons_shown) -> dict:
        records = walked["records"]
        out = {}
        for name, left, right in (
            ("power_vs_main", "main", "power"),
            ("power_vs_proportional", "proportional", "power"),
            ("proportional_vs_main", "main", "proportional"),
        ):
            result = compare_market(records[left], records[right], MONEYLINE, TEST_SEASONS)
            full = paired_report(
                _predictions(records[left]),
                _predictions(records[right]),
                markets=(MONEYLINE,),
                required_seasons=seasons_shown,
            )
            out[name] = {
                "main": left,
                "candidate": right,
                "gatePasses": result["passes"],
                "seasons": season_summary(
                    {"blocks": full["markets"][MONEYLINE]["seasons"]}, seasons_shown
                ),
                "verified": verified_result(records[left], records[right], MONEYLINE, TEST_SEASONS),
                "excludedPairs": full["excludedPairs"],
                "unmatched": len(full["unmatched"]),
            }
        return out

    return {
        "idea": 3,
        "kind": "retrospective",
        "releaseEvidence": "unavailable",
        "note": UNVERIFIED,
        "frozenInputs": {
            "gamesCsvSha256": _sha256(games_csv),
            "closingLinesSha256": _sha256(closing_path),
            "modelSha256": _sha256(model_path),
            "v2Rows": len(v2_rows),
            "publishedTrainedThrough": published["v2"]["walkForward"].get("trainedThrough"),
            "publishedFolds": len(published_folds),
            "regeneratedFolds": len(regenerated_folds),
            "publishedFoldsNotReproduced": fold_mismatch,
            "homeLonFinalMapDifferences": map_diffs,
        },
        "primary": {
            "folds": "published assets/nfl-model.json walkForward folds",
            "skipped": primary["skipped"],
            "mainClampedAt2or98": primary["mainClampedAt2or98"],
            "comparisons": comparisons(primary, list(TEST_SEASONS)),
        },
        "sensitivity": {
            "folds": "regenerated with walk_forward_v2 from the cached files",
            "skipped": sensitivity["skipped"],
            "mainClampedAt2or98": sensitivity["mainClampedAt2or98"],
            "comparisons": comparisons(sensitivity, all_seasons),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="IDEA 3 moneyline replay (research only)")
    parser.add_argument("--cache", default=str(Path(__file__).resolve().parent / ".cache"))
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    result = run_idea3(Path(args.cache))
    text = json.dumps(result, indent=2, default=str)
    if args.out:
        Path(args.out).write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
