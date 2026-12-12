"""Compare version 1 and version 2 game by game, not by season totals.

Two season scores with the same game count can still cover different games.
This pairs each walk-forward forecast by season, week, game ID and market,
and keeps a pair only when both versions saw the same closing line and the
same result. Everything else is reported, not dropped silently:

* unmatched: a forecast only one version made;
* excluded: a duplicate key, a blank or broken row (including a season or
  week that is not a whole number in range, and a probability, line or result
  given as True or False), or a line or result that differs between the two
  versions. Lines must be exactly equal; there is no tolerance. Each side keeps its own reason in the list, but a
  game and market counts once in the excluded totals however many sides or
  reasons it has;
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

Retrospective only. Version 2's historical rows use the eventual starting
quarterbacks without a pregame timestamp, archived rain that includes hours
after kickoff, and injury reports whose timing is not checked. Version 1's
rows use injury-report Out counts whose publication time was never checked
against kickoff either. Every report
built here is marked ``retrospective`` with release evidence ``unavailable``,
and ``release_evidence`` has no switch that turns it into a pass. Release
evidence needs a replay that checks each game's inputs were known before
kickoff, and that replay does not exist yet.
"""

from __future__ import annotations

import math
import numbers
from typing import Iterable

import numpy as np

from gate_math import MIN_SEASON, TEST_SEASONS, beats_main_each_season
from nfl_model import bernoulli_log_loss

MARKETS = ("spread", "total")
# The moneyline (research only, ideas/CONSENSUS.md IDEA 3). It is paired only
# when a caller asks for it; the defaults above are unchanged. A moneyline has
# no line, so it pairs on both original prices and their source instead.
MONEYLINE = "h2h"
KNOWN_MARKETS = ("spread", "total", MONEYLINE)
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 20251
# The first NFL season. A season key below this, or a week below 1, is broken.
FIRST_SEASON = 1920
# The last NFL week, the Super Bowl in an 18-game season. A week above this is broken.
LAST_WEEK = 22

# What a replay has to show for each game before paired scores can count as
# release evidence. None of it is checked yet.
PREGAME_INPUTS = (
    "Starting quarterbacks known before kickoff, with a timestamp",
    "Weather taken from hours before kickoff only",
    "Injury reports published before kickoff, with a timestamp, for both versions",
)
RETROSPECTIVE = (
    "Retrospective comparison, not release evidence. Version 2's history uses the "
    "eventual starting quarterbacks without a pregame timestamp, archived rain that "
    "includes hours after kickoff, and injury reports whose timing is not checked. "
    "Version 1's history uses injury-report Out counts whose publication time was "
    "never checked against kickoff."
)
# Missing attribute marker: a forecast with no ``outcome`` field is broken,
# while an explicit ``outcome=None`` is a push.
_MISSING = object()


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
    if week is not None and not 1 <= week <= LAST_WEEK:
        week = None
    return season, week


def _key(row) -> tuple:
    season, week = _season_week(row)
    return (season, week, str(getattr(row, "game_id", "") or ""), str(getattr(row, "market", "") or ""))


def _finite(value) -> bool:
    """A finite number. True and False are not numbers here."""
    if isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _american(value) -> bool:
    """An original American price: finite, not True or False, and at least 100 either way."""
    return _finite(value) and abs(float(value)) >= 100.0


def invalid_reason(row, markets=MARKETS) -> str | None:
    """Why one forecast cannot be paired, or None when it can.

    ``markets`` lists the markets this pairing reads (spread and total by
    default). Only a moneyline may have no line, and it must have none; it
    needs both original American prices and their source instead.
    """
    season, week = _season_week(row)
    if season is None:
        return "bad_season"
    if week is None:
        return "bad_week"
    if not str(getattr(row, "game_id", "") or "").strip():
        return "missing_game_id"
    market = getattr(row, "market", None)
    if market not in markets or market not in KNOWN_MARKETS:
        return "unknown_market"
    if market == MONEYLINE:
        if getattr(row, "line", None) is not None:
            return "line_on_moneyline"
        if not _american(getattr(row, "home_price", None)) or not _american(
            getattr(row, "away_price", None)
        ):
            return "missing_price"
        source = getattr(row, "source", None)
        if not isinstance(source, str) or not source.strip():
            return "missing_source"
    elif not _finite(getattr(row, "line", None)):
        return "missing_line"
    probability = getattr(row, "probability", None)
    if not _finite(probability) or not 0.0 <= float(probability) <= 1.0:
        return "bad_probability"
    outcome = getattr(row, "outcome", _MISSING)
    if outcome is _MISSING:
        return "missing_outcome"
    if outcome is not None and (not _finite(outcome) or float(outcome) not in (0.0, 1.0)):
        return "bad_outcome"
    return None


def _entry(key, side: str, reason: str | None = None) -> dict:
    season, week, game_id, market = key
    out = {"season": season, "week": week, "gameId": game_id, "market": market, "side": side}
    if reason is not None:
        out["reason"] = reason
    return out


def _index(rows: Iterable, side: str, excluded: list[dict], markets=MARKETS) -> tuple[dict, set]:
    """Valid forecasts by key, and the keys that were thrown out.

    Invalid rows and every copy of a duplicate key are excluded.
    """
    found: dict[tuple, list] = {}
    dropped: set = set()
    for row in rows:
        reason = invalid_reason(row, markets)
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


def _line(row) -> float | None:
    """The closing line as a float, with -0.0 read as 0.0. None for a moneyline.

    Both versions record a spread as the home betting number (negative means
    the home team lays points), so only the sign of zero needs normalizing.
    Two lines pair only when they are then exactly equal.
    """
    if getattr(row, "market", None) == MONEYLINE:
        return None
    return float(row.line) + 0.0


def _price(value) -> float | None:
    return None if value is None else float(value) + 0.0


def _snapshot(row) -> tuple:
    """Both original prices, their source and the cutoff, as one comparable tuple.

    Spreads and totals leave all four None, so they pair exactly as before.
    """
    return (
        _price(getattr(row, "home_price", None)),
        _price(getattr(row, "away_price", None)),
        getattr(row, "source", None),
        getattr(row, "cutoff", None),
    )


def pair_predictions(main: Iterable, candidate: Iterable, markets=MARKETS) -> dict:
    """Pair two lists of forecasts. Returns pairs, pushes, unmatched and excluded rows.

    ``markets`` defaults to spread and total. Pass ``KNOWN_MARKETS`` or
    ``("h2h",)`` to pair moneylines, which must agree on both original prices,
    their source and the cutoff.
    """
    excluded: list[dict] = []
    left, left_dropped = _index(main, "main", excluded, markets)
    right, right_dropped = _index(candidate, "candidate", excluded, markets)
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
        if _line(a) != _line(b):
            excluded.append(_entry(key, "both", "line_mismatch"))
            continue
        snap_a, snap_b = _snapshot(a), _snapshot(b)
        if snap_a[:2] != snap_b[:2]:
            excluded.append(_entry(key, "both", "price_mismatch"))
            continue
        if snap_a[2] != snap_b[2]:
            excluded.append(_entry(key, "both", "source_mismatch"))
            continue
        if snap_a[3] != snap_b[3]:
            excluded.append(_entry(key, "both", "cutoff_mismatch"))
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
            "line": _line(a),
            "outcome": None if a.outcome is None else float(a.outcome),
            "main": float(a.probability),
            "candidate": float(b.probability),
        }
        if market == MONEYLINE:
            row["homePrice"], row["awayPrice"], row["source"], row["cutoff"] = snap_a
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


def _pair_key(row: dict) -> tuple:
    return (row.get("season"), row.get("week"), row.get("gameId"), row.get("market"))


def distinct_pairs(rows: list[dict]) -> int:
    """How many game-market pairs ``rows`` cover.

    One broken forecast leaves two entries, its own reason and the partner's
    ``partner_excluded``, and a pair can carry several reasons. Each pair
    counts once.
    """
    return len({_pair_key(row) for row in rows})


def _count(rows: list[dict], market: str, season: int) -> int:
    return distinct_pairs([row for row in rows if row.get("market") == market and row.get("season") == season])


def paired_report(
    main: Iterable,
    candidate: Iterable,
    draws: int = BOOTSTRAP_DRAWS,
    seed: int = BOOTSTRAP_SEED,
    required_seasons=TEST_SEASONS,
    markets=MARKETS,
) -> dict:
    """Season-by-season paired scores for each market in ``markets``.

    ``markets`` defaults to spread and total; pass ``("h2h",)`` for the
    moneyline. Every season in ``required_seasons`` is reported for every
    market, and so is any other season with a pair or a push. A season with
    no scored pair is ``unavailable``, never left out.
    """
    wanted = tuple(markets)
    paired = pair_predictions(main, candidate, wanted)
    markets: dict[str, dict] = {}
    for market in wanted:
        # A market keeps its own bootstrap stream whatever else is asked for.
        index = KNOWN_MARKETS.index(market) if market in KNOWN_MARKETS else len(KNOWN_MARKETS)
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
        "releaseEvidence": "unavailable",
        "method": (
            "Paired by season, week, game ID and market. A pair needs the same closing "
            "line and the same result in both versions. Differences are candidate minus "
            "main. Standard errors resample whole weeks."
            + (
                " A moneyline has no line: a pair needs the same two original prices, "
                "the same source and the same cutoff, and a tie is a push."
                if MONEYLINE in wanted
                else ""
            )
        ),
        "bootstrap": {"draws": int(draws), "seed": int(seed), "unit": "week"},
        "markets": markets,
        "pushes": len(paired["pushes"]),
        "unmatched": paired["unmatched"],
        "excluded": paired["excluded"],
        "excludedPairs": distinct_pairs(paired["excluded"]),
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


def _side_scores(block: dict) -> dict:
    return {"brier": block["brier"], "logLoss": block["logLoss"]}


def paired_comparison(
    report: dict | None,
    incumbent_v2: bool,
    seasons=TEST_SEASONS,
    min_games: int = MIN_SEASON,
) -> dict:
    """What the paired games say, market by market. Retrospective, not a release pass.

    ``report`` has version 1 as main and version 2 as candidate. The
    challenger is whichever version is not on the cards. For each market,
    ``challengerBetter`` is True when gate_math.beats_main_each_season says the
    challenger beat the incumbent in every season in ``seasons``, on the
    unrounded scores of identical decided games only; False when it did not;
    None (``verdict`` ``unavailable``) when a season has no paired decided game
    or fewer than ``min_games`` of them. A season that is too small cannot be
    read as a loss either, so the scores that were measured are kept under
    ``seasons`` and the verdict stays unavailable. Season scores built from
    different games are never read here.
    """
    if not isinstance(incumbent_v2, bool):
        raise TypeError("incumbent_v2 must be True or False")
    incumbent, challenger = ("v2", "v1") if incumbent_v2 else ("v1", "v2")
    markets: dict[str, dict] = {}
    for market in MARKETS:
        blocks = ((report or {}).get("markets") or {}).get(market, {}).get("seasons", {})
        unavailable: list[int] = []
        too_small: list[int] = []
        shown: dict[str, dict] = {}
        for season in seasons:
            block = blocks.get(str(season)) or {}
            if block.get("status") != "scored":
                unavailable.append(int(season))
                shown[str(int(season))] = {"status": "unavailable", "n": 0}
                continue
            n = int(block.get("n") or 0)
            if n < min_games:
                unavailable.append(int(season))
                too_small.append(int(season))
            v1, v2 = _side_scores(block["main"]), _side_scores(block["candidate"])
            shown[str(int(season))] = {
                "status": "scored",
                "n": n,
                incumbent: v2 if incumbent_v2 else v1,
                challenger: v1 if incumbent_v2 else v2,
            }
        if unavailable:
            better = None
        else:
            v2_blocks, v1_blocks = gate_blocks(report, market)
            if incumbent_v2:
                better = beats_main_each_season(v1_blocks, v2_blocks, seasons, min_games)
            else:
                better = beats_main_each_season(v2_blocks, v1_blocks, seasons, min_games)
        if better is None:
            verdict = "unavailable"
            parts = []
            missing = [s for s in unavailable if s not in too_small]
            if missing:
                parts.append(
                    "no paired decided game in " + ", ".join(str(s) for s in missing)
                )
            if too_small:
                parts.append(
                    ", ".join(f"{s} has {shown[str(s)]['n']}" for s in too_small)
                    + f" paired decided games, fewer than the {min_games} a season needs"
                )
            reason = "Unavailable: " + "; ".join(parts) + "."
        elif better:
            verdict = "better"
            reason = (
                f"{challenger} had a strictly lower Brier score and log loss than "
                f"{incumbent} in each season."
            )
        else:
            verdict = "notBetter"
            reason = (
                f"{challenger} did not have a strictly lower Brier score and log loss "
                f"than {incumbent} in every season."
            )
        markets[market] = {
            "challengerBetter": better,
            "verdict": verdict,
            "reason": reason,
            "unavailableSeasons": unavailable,
            "tooFewGames": too_small,
            "minGames": int(min_games),
            "seasons": shown,
        }
    return {
        "kind": "retrospective",
        "label": RETROSPECTIVE,
        "incumbent": incumbent,
        "challenger": challenger,
        "seasons": [int(season) for season in seasons],
        "markets": markets,
    }


def release_evidence(report: dict | None, incumbent_v2: bool, seasons=TEST_SEASONS) -> dict:
    """Whether the paired games let the version on the game cards change.

    Always ``unavailable`` for now, with ``passes`` False. Every report this
    module builds is retrospective, and there is no flag that makes one count.
    Release evidence needs a replay that checks, game by game, that each input
    was known before kickoff (``PREGAME_INPUTS``). When that replay exists, the
    decision should read only ``paired_comparison`` on its games: the
    challenger beats the incumbent in each season, for the spread and for the
    total, on identical decided games.

    What the retrospective paired games say is kept alongside under
    ``retrospective`` so the numbers are visible, labeled as not a release pass.
    """
    comparison = paired_comparison(report, incumbent_v2, seasons)
    return {
        "status": "unavailable",
        "passes": False,
        "incumbent": comparison["incumbent"],
        "challenger": comparison["challenger"],
        "seasons": comparison["seasons"],
        "pregameInputs": list(PREGAME_INPUTS),
        "pregameReplay": "unavailable",
        "reason": (
            RETROSPECTIVE
            + " No replay checks that each game's inputs were known before kickoff, "
            "so the version on the game cards does not change."
        ),
        "retrospective": comparison,
    }


def report_json(report: dict, seasons=TEST_SEASONS, places: int = 6) -> dict:
    """A compact, strict-JSON copy for the published report.

    Season scores are kept for every season. Unmatched games and excluded game-market
    pairs are counted for every season and listed only for ``seasons``.
    """

    def rounded(value):
        if isinstance(value, dict):
            return {key: rounded(item) for key, item in value.items()}
        if isinstance(value, float):
            return round(value, places) if math.isfinite(value) else None
        return value

    shown = {int(season) for season in seasons}

    def _distinct_rows(rows: list[dict]) -> list[dict]:
        return list({_pair_key(row): row for row in rows}.values())

    def counted(rows: list[dict]) -> dict:
        counts: dict[str, int] = {}
        for row in rows:
            label = str(row.get("season"))
            counts[label] = counts.get(label, 0) + 1
        return dict(sorted(counts.items()))

    return {
        "kind": "retrospective",
        "label": report.get("label", RETROSPECTIVE),
        "releaseEvidence": "unavailable",
        "method": report["method"],
        "bootstrap": report["bootstrap"],
        "markets": rounded(report["markets"]),
        "pushes": report["pushes"],
        "unmatchedBySeason": counted(report["unmatched"]),
        # Game-market pairs, each counted once; the list below keeps every side's reason.
        "excludedBySeason": counted(_distinct_rows(report["excluded"])),
        "excludedPairs": distinct_pairs(report["excluded"]),
        "unmatched": [row for row in report["unmatched"] if row.get("season") in shown],
        "excluded": [row for row in report["excluded"] if row.get("season") in shown],
    }
