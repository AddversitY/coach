"""What the served model is allowed to load.

A feature moves Coach's Line only when the registry marks it promoted and
``SERVED_FEATURES`` names it. A feature may also carry a log-odds weight on
the closing chance when ``CLOSE_FEATURES`` names it. Anything else has weight
zero. The check in tools/feature_gate.py fails when those lists disagree
with the registry.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "research" / "feature-registry.json"

# Names that may add points to Coach's Line. Empty: the line's own residual
# was adopted earlier, and this gate's coefficients are not in those units.
SERVED_FEATURES: tuple[str, ...] = ()

# Names whose validated weight is a log-odds change on the closing chance.
# They are not added on top of Coach's Line. That stack was not the test.
CLOSE_FEATURES: tuple[str, ...] = ("travel_zones",)


def load_registry(path: Path | None = None) -> dict:
    chosen = Path(path) if path is not None else REGISTRY
    return json.loads(chosen.read_text(encoding="utf-8"))


def promoted_names(registry: dict) -> set[str]:
    features = registry.get("features") or {}
    return {name for name, row in features.items() if row.get("status") == "promoted"}


def margin_points(values: dict | None, registry: dict | None = None, served: tuple[str, ...] | None = None) -> float:
    """Points added to the margin. Unpromoted names add nothing."""
    if not values:
        return 0.0
    document = registry if registry is not None else load_registry()
    features = document.get("features") or {}
    allowed = set(SERVED_FEATURES if served is None else served)
    total = 0.0
    for name, raw in values.items():
        if name not in allowed or raw is None:
            continue
        row = features.get(name) or {}
        if row.get("status") != "promoted" or row.get("application") == "logit_on_close":
            continue
        beta = row.get("beta")
        center = row.get("trainMean")
        scale = row.get("trainSd")
        try:
            beta_value = float(beta)
            center_value = float(center)
            scale_value = float(scale)
            raw_value = float(raw)
        except (TypeError, ValueError):
            continue
        if scale_value == 0.0:
            continue
        total += beta_value * ((raw_value - center_value) / scale_value)
    return float(total)


def _logit(probability: float) -> float:
    clipped = min(1.0 - 1e-6, max(1e-6, float(probability)))
    return math.log(clipped / (1.0 - clipped))


def adjust_probability(probability, values: dict | None, registry: dict | None = None, served: tuple[str, ...] | None = None) -> float | None:
    """Closing chance plus promoted log-odds weights. Unpromoted names add nothing.

    This is the formula the gate scored. It is not added on top of Coach's Line.
    """
    if probability is None:
        return None
    try:
        base = float(probability)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(base):
        return None
    document = registry if registry is not None else load_registry()
    features = document.get("features") or {}
    allowed = set(CLOSE_FEATURES if served is None else served)
    shift = 0.0
    if values:
        for name, raw in values.items():
            if name not in allowed or raw is None:
                continue
            row = features.get(name) or {}
            if row.get("status") != "promoted" or row.get("application") != "logit_on_close":
                continue
            if row.get("stackedOnServedLine") is True:
                continue
            try:
                beta = float(row["beta"])
                center = float(row["trainMean"])
                scale = float(row["trainSd"])
                raw_value = float(raw)
            except (TypeError, ValueError, KeyError):
                continue
            if scale == 0.0 or not math.isfinite(raw_value):
                continue
            shift += beta * ((raw_value - center) / scale)
    linear = _logit(base) + shift
    if linear >= 0:
        chance = 1.0 / (1.0 + math.exp(-linear))
    else:
        exponential = math.exp(linear)
        chance = exponential / (1.0 + exponential)
    return float(chance)


def publication_block(path: Path | None = None) -> dict:
    """The note written next to a served model. It does not change the chance by itself."""
    document = load_registry(path)
    features = document.get("features") or {}
    promoted = promoted_names(document)
    loaded = [name for name in SERVED_FEATURES if name in promoted]
    close = [
        name
        for name in CLOSE_FEATURES
        if name in promoted
        and features.get(name, {}).get("application") == "logit_on_close"
        and features.get(name, {}).get("stackedOnServedLine") is not True
    ]
    if loaded:
        note = "Loaded on Coach's Line: " + ", ".join(loaded) + "."
    elif close:
        note = (
            "Coach's Line is unchanged. "
            + ", ".join(close)
            + " beat the closing chance, and that weight is a log-odds change on the close. "
            "It is not added on top of Coach's Line, because that stack was not the test."
        )
    else:
        note = "None are loaded, so these inputs do not move the chance."
    return {
        "loaded": loaded,
        "closeAdjustments": close,
        "servedChanceChanged": bool(loaded),
        "comparison": "A comparison, not a pick.",
        "registry": "research/feature-registry.json",
        "note": note,
    }


def assert_served(
    registry: dict,
    served: tuple[str, ...] | None = None,
    close: tuple[str, ...] | None = None,
) -> None:
    """Fail when production names a feature the registry has not promoted."""
    features = registry.get("features") or {}
    used = tuple(SERVED_FEATURES if served is None else served)
    close_used = tuple(CLOSE_FEATURES if close is None else close)
    promoted = promoted_names(registry)
    extra = sorted({name for name in (*used, *close_used) if name not in promoted})
    if extra:
        raise SystemExit(
            "Production uses features that are not promoted: " + ", ".join(extra)
        )
    missing = sorted(name for name in promoted if name not in used and name not in close_used)
    if missing:
        raise SystemExit(
            "Promoted features are not loaded by production: " + ", ".join(missing)
        )
    for name, row in features.items():
        status = row.get("status")
        if status not in {"candidate", "promoted", "rejected"}:
            raise SystemExit(f"{name} has an unknown status: {status}")
        if status == "promoted":
            evidence = row.get("evidence") or {}
            for season in ("2025", "2026"):
                block = evidence.get(season) or {}
                markets = block.get("markets") or {}
                if not markets or not all(item.get("beats") for item in markets.values()):
                    raise SystemExit(f"{name} is promoted without a {season} win")
            for key in ("beta", "trainMean", "trainSd"):
                if row.get(key) is None:
                    raise SystemExit(f"{name} is promoted without {key}")
            if name in close_used:
                if row.get("application") != "logit_on_close":
                    raise SystemExit(f"{name} is on the closing-chance list without that formula")
                if row.get("stackedOnServedLine") is True:
                    raise SystemExit(f"{name} is stacked on Coach's Line without that being the test")
            if name in used and row.get("application") == "logit_on_close":
                raise SystemExit(f"{name} is a closing-chance weight and is also added to the line")
        signal = (row.get("bettingSignal") or {}).get("status")
        if signal == "promoted":
            bets = (row.get("bettingSignal") or {}).get("scoredBets")
            low = (row.get("bettingSignal") or {}).get("clvLow")
            try:
                count = int(bets)
                floor = float(low)
            except (TypeError, ValueError):
                raise SystemExit(f"{name} is a promoted signal without a closing-line result")
            if count < 200 or floor <= 0:
                raise SystemExit(f"{name} is a promoted signal without 200 bets above zero")
    for name in (*used, *close_used):
        if features.get(name, {}).get("status") != "promoted":
            raise SystemExit(f"{name} is served and not promoted")
