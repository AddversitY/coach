"""Week-based walk-forward scores for one feature at a time.

The closing no-vig chance stays in the prediction. A fit may add the feature
using earlier weeks only. Same-week games are not used. The penalty and the
sample floors were set before the 2025 and 2026 scores were read.
"""

from __future__ import annotations

import math

import numpy as np

# At least this many earlier rows before a week is scored.
MIN_TRAIN = 120
# A season cannot pass on a smaller scored sample.
MIN_SEASON = 80
# Penalty on a standardized coefficient. Not tuned on 2025 or 2026.
RIDGE = 1.0
# A betting signal needs this many scored bets, and the low end of this
# interval has to be above zero. The repo's other logs use a 90% interval.
SIGNAL_BETS = 200
TEST_SEASONS = (2025, 2026)


def finite(value) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number)


def logit(probability) -> np.ndarray:
    clipped = np.clip(np.asarray(probability, dtype=float), 1e-6, 1.0 - 1e-6)
    return np.log(clipped / (1.0 - clipped))


def sigmoid(value) -> np.ndarray:
    raw = np.asarray(value, dtype=float)
    out = np.empty(raw.shape, dtype=float)
    positive = raw >= 0
    out[positive] = 1.0 / (1.0 + np.exp(-raw[positive]))
    exponential = np.exp(raw[~positive])
    out[~positive] = exponential / (1.0 + exponential)
    return out


def brier(outcome, probability) -> float:
    actual = np.asarray(outcome, dtype=float)
    chance = np.asarray(probability, dtype=float)
    return float(np.mean((chance - actual) ** 2))


def log_loss(outcome, probability) -> float:
    actual = np.asarray(outcome, dtype=float)
    chance = np.clip(np.asarray(probability, dtype=float), 1e-6, 1.0 - 1e-6)
    return float(-np.mean(actual * np.log(chance) + (1.0 - actual) * np.log(1.0 - chance)))


def fit_offset(outcome, baseline, features, ridge: float = RIDGE) -> np.ndarray:
    """Logistic coefficient with the closing log-odds held fixed.

    ``features`` is n by k and already standardized on the training rows.
    """
    actual = np.asarray(outcome, dtype=float)
    design = np.atleast_2d(np.asarray(features, dtype=float))
    if design.shape[0] != len(actual):
        design = design.T
    width = design.shape[1]
    beta = np.zeros(width)
    offset = logit(baseline)
    penalty = np.eye(width) * float(ridge)
    for _ in range(30):
        mean = sigmoid(offset + design @ beta)
        weight = np.clip(mean * (1.0 - mean), 1e-6, None)
        gradient = design.T @ (actual - mean) - float(ridge) * beta
        hessian = (design.T * weight) @ design + penalty
        try:
            step = np.linalg.solve(hessian, gradient)
        except np.linalg.LinAlgError:
            break
        largest = float(np.max(np.abs(step))) if step.size else 0.0
        if largest > 5.0:
            step = step * (5.0 / largest)
        beta = beta + step
        if largest < 1e-8:
            break
    return beta


def _week_key(row) -> int:
    return int(row["season"]) * 100 + int(row["week"])


def score_column(
    rows,
    value: str,
    baseline: str,
    outcome: str,
    seasons=TEST_SEASONS,
    min_train: int = MIN_TRAIN,
    ridge: float = RIDGE,
) -> dict:
    """Score one column. Rows with a missing value are left out, not filled in.

    Returns season blocks plus ``folds``, each of which records that the
    newest training week is strictly earlier than the test week.
    """
    usable = []
    for row in rows:
        if not finite(row.get(value)) or not finite(row.get(baseline)) or not finite(row.get(outcome)):
            continue
        usable.append(row)
    by_week: dict[int, list] = {}
    for row in usable:
        by_week.setdefault(_week_key(row), []).append(row)
    scored = {int(season): {"y": [], "model": [], "base": [], "betas": []} for season in seasons}
    folds = []
    for key in sorted(by_week):
        season = key // 100
        if season not in scored:
            continue
        train = [row for week, group in by_week.items() if week < key for row in group]
        test = by_week[key]
        if len(train) < min_train or not test:
            continue
        raw = np.array([float(row[value]) for row in train], dtype=float)
        center = float(np.mean(raw))
        scale = float(np.std(raw))
        if not math.isfinite(scale) or scale < 1e-8:
            continue
        design = ((raw - center) / scale).reshape(-1, 1)
        beta = fit_offset(
            [float(row[outcome]) for row in train],
            [float(row[baseline]) for row in train],
            design,
            ridge,
        )
        test_raw = np.array([float(row[value]) for row in test], dtype=float)
        test_base = np.array([float(row[baseline]) for row in test], dtype=float)
        prediction = sigmoid(logit(test_base) + ((test_raw - center) / scale) * float(beta[0]))
        bucket = scored[season]
        bucket["y"].extend(float(row[outcome]) for row in test)
        bucket["model"].extend(float(item) for item in prediction)
        bucket["base"].extend(float(item) for item in test_base)
        bucket["betas"].append(float(beta[0]))
        folds.append(
            {
                "testKey": int(key),
                "maxTrainKey": int(max(week for week in by_week if week < key)),
                "nTrain": len(train),
            }
        )
    return {
        "seasons": {str(season): _summarize(scored[season]) for season in seasons},
        "folds": folds,
    }


def _summarize(bucket: dict) -> dict:
    count = len(bucket["y"])
    if count == 0:
        return {"status": "unavailable", "n": 0}
    return {
        "status": "scored",
        "n": count,
        "brier": brier(bucket["y"], bucket["model"]),
        "brierBaseline": brier(bucket["y"], bucket["base"]),
        "logLoss": log_loss(bucket["y"], bucket["model"]),
        "logLossBaseline": log_loss(bucket["y"], bucket["base"]),
        "meanBeta": float(np.mean(bucket["betas"])) if bucket["betas"] else None,
    }


def served_fit(rows, value: str, baseline: str, outcome: str, min_rows: int = MIN_TRAIN) -> dict | None:
    """One coefficient for the next game, fit on every completed row.

    This is not the promotion test. Promotion uses the week-by-week scores.
    The weight for a later game uses only rows that are already finished.
    """
    usable = []
    for row in rows:
        if not finite(row.get(value)) or not finite(row.get(baseline)) or not finite(row.get(outcome)):
            continue
        usable.append(row)
    if len(usable) < min_rows:
        return None
    raw = np.array([float(row[value]) for row in usable], dtype=float)
    center = float(np.mean(raw))
    scale = float(np.std(raw))
    if not math.isfinite(scale) or scale < 1e-8:
        return None
    design = ((raw - center) / scale).reshape(-1, 1)
    beta = fit_offset(
        [float(row[outcome]) for row in usable],
        [float(row[baseline]) for row in usable],
        design,
    )
    coefficient = float(beta[0])
    if not math.isfinite(coefficient):
        return None
    return {"beta": coefficient, "trainMean": center, "trainSd": scale, "n": len(usable)}


def season_beats(block: dict | None, min_season: int = MIN_SEASON) -> bool:
    """True only when this season was scored and both scores are strictly lower."""
    if not block or block.get("status") != "scored":
        return False
    if int(block.get("n") or 0) < min_season:
        return False
    return (
        float(block["brier"]) < float(block["brierBaseline"])
        and float(block["logLoss"]) < float(block["logLossBaseline"])
    )


def season_scores_json(raw: dict | None) -> dict[str, dict]:
    """``{season: [brier sum, scored, log-loss sum]}`` as one plain block per season."""
    out: dict[str, dict] = {}
    for season, bucket in sorted((raw or {}).items()):
        try:
            total_brier, count, total_log = float(bucket[0]), int(bucket[1]), float(bucket[2])
        except (IndexError, TypeError, ValueError):
            continue
        if count <= 0:
            continue
        out[str(int(season))] = {
            "n": count,
            "brier": total_brier / count,
            "logLoss": total_log / count,
        }
    return out


def beats_main_each_season(
    candidate: dict | None,
    main: dict | None,
    seasons=TEST_SEASONS,
    min_n: int = MIN_SEASON,
) -> bool:
    """True only when the candidate beats main in every test season on its own.

    In each season both the Brier score and the log loss have to be strictly
    lower than main's, on at least ``min_n`` scored games each. A missing
    season, a missing score, or a tie fails. A pooled win across seasons never
    counts: one good season cannot carry a bad one.
    """
    if not candidate or not main or not seasons:
        return False
    for season in seasons:
        mine = candidate.get(str(season)) or candidate.get(season)
        theirs = main.get(str(season)) or main.get(season)
        if not mine or not theirs:
            return False
        try:
            n_mine, n_theirs = int(mine.get("n") or 0), int(theirs.get("n") or 0)
            values = [float(mine["brier"]), float(mine["logLoss"]), float(theirs["brier"]), float(theirs["logLoss"])]
        except (KeyError, TypeError, ValueError):
            return False
        if n_mine < min_n or n_theirs < min_n or not all(math.isfinite(v) for v in values):
            return False
        if not (values[0] < values[2] and values[1] < values[3]):
            return False
    return True


def decide_model(markets: dict, required: tuple[str, ...], seasons=TEST_SEASONS) -> str:
    """``promoted`` only when every required market wins in every test season.

    Anything else is ``rejected``. ``candidate`` is reserved for a feature
    that has not been run.
    """
    for season in seasons:
        season_markets = markets.get(str(season)) or markets.get(season) or {}
        for market in required:
            if not season_beats(season_markets.get(market)):
                return "rejected"
    return "promoted"


def decide_signal(scored_bets, clv_low, minimum: int = SIGNAL_BETS) -> str:
    """A signal is promoted only after enough bets beat the close.

    A missing count or a missing interval is rejected. The low end has to be
    above zero. This does not make the result a pick.
    """
    if scored_bets is None or clv_low is None:
        return "rejected"
    try:
        count = int(scored_bets)
        low = float(clv_low)
    except (TypeError, ValueError):
        return "rejected"
    if count < minimum or not math.isfinite(low) or low <= 0:
        return "rejected"
    return "promoted"
