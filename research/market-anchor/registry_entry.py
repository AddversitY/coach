"""Write the market-anchor entries into research/feature-registry.json under
"research" (tools/feature_gate.py keeps that block when it rewrites the file).
Numbers are copied from research/market-anchor/results.json. Nothing here is
served: every entry is "candidate" or "rejected"."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = json.loads((ROOT / "research" / "market-anchor" / "results.json").read_text())
REGISTRY = ROOT / "research" / "feature-registry.json"


def ev(market, method):
    block = RESULTS["markets"][market][method]
    return {s: {k: b.get(k) for k in ("n", "brier", "brierAnchor", "logLoss", "logLossAnchor", "brierGain", "brierGain90", "beatsAnchor")}
            for s, b in block["seasons"].items()} | {"winsBothSeasons": block["winsBothSeasons"]}


def status(*blocks):
    return "candidate" if all(RESULTS["markets"][m][k]["winsBothSeasons"] for m, k in blocks) else "rejected"


ctx = RESULTS.get("contextSeasons2023_2024", {})
entries = {
    "market_anchor_coach_v2_total": {
        "status": status(("total", "anchorPlusCoachV2ForecastWeather")),
        "what": "Total: no-vig anchor (Pinnacle latest pre-kickoff when saved, else consensus close) plus Coach's Line v2 total nudge, weight fit walk-forward. Weather is the previous-day forecast where one is saved.",
        "evidence": {"total": ev("total", "anchorPlusCoachV2ForecastWeather"),
                     "observedWeatherVersion": ev("total", "anchorPlusCoachV2"),
                     "context2023_2024": ctx.get("total.anchorPlusCoachV2ForecastWeather")},
        "note": "Wins 2025 and 2026, but the 90% range of the Brier gain includes zero in both seasons and the same fit lost in 2024. Log it; do not serve it yet.",
    },
    "market_anchor_coach_v2_margin": {
        "status": status(("win", "anchorPlusCoachV2"), ("cover", "anchorPlusCoachV2")),
        "what": "Moneyline and spread: anchor plus Coach's Line v2 margin nudge, weight fit walk-forward.",
        "evidence": {"win": ev("win", "anchorPlusCoachV2"), "cover": ev("cover", "anchorPlusCoachV2")},
        "note": "Loses 2025 on both markets. The fitted spread weight is negative (the fit fades Coach's margin nudges).",
    },
    "market_anchor_coach_v1_ratings": {
        "status": status(("win", "anchorPlusCoachV1Ratings"), ("cover", "anchorPlusCoachV1Ratings"), ("total", "anchorPlusCoachV1Ratings")),
        "what": "Anchor plus the ratings-only line (v1) gap, weight fit walk-forward.",
        "evidence": {m: ev(m, "anchorPlusCoachV1Ratings") for m in ("win", "cover", "total")},
    },
    "market_anchor_injury_points": {
        "status": status(("win", "anchorPlus_injury"), ("cover", "anchorPlus_injury")),
        "what": "Anchor plus the injury-points difference.",
        "evidence": {"win": ev("win", "anchorPlus_injury"), "cover": ev("cover", "anchorPlus_injury"),
                     "context2023_2024": ctx.get("win.anchorPlus_injury")},
        "note": "Wins the moneyline in both seasons but loses the spread in both, so it fails the every-market rule.",
    },
    "market_anchor_weather_total": {
        "status": status(("total", "anchorPlus_weather_wind"), ("total", "anchorPlus_weather_precip")),
        "what": "Anchor plus forecast wind, or forecast rain, on totals (open-air games).",
        "evidence": {"wind": ev("total", "anchorPlus_weather_wind"), "rain": ev("total", "anchorPlus_weather_precip")},
    },
    "market_anchor_rest_qb_out": {
        "status": status(("win", "anchorPlus_rest_days_diff"), ("cover", "anchorPlus_rest_days_diff")),
        "what": "Anchor plus rest-days difference; anchor plus QB-out difference.",
        "evidence": {"rest_win": ev("win", "anchorPlus_rest_days_diff"), "rest_cover": ev("cover", "anchorPlus_rest_days_diff"),
                     "qb_out_win": ev("win", "anchorPlus_qb_out"), "qb_out_cover": ev("cover", "anchorPlus_qb_out")},
    },
    "market_anchor_all_add_ons": {
        "status": status(("win", "anchorPlusAllAddOns"), ("cover", "anchorPlusAllAddOns"), ("total", "anchorPlusAllAddOns")),
        "what": "Anchor plus travel, rest and injury (sides) or wind and rain (totals) together.",
        "evidence": {m: ev(m, "anchorPlusAllAddOns") for m in ("win", "cover", "total")},
    },
    "market_anchor_travel_zones": {
        "status": "candidate" if RESULTS["markets"]["win"]["anchorPlus_travel_zones"]["winsBothSeasons"] and RESULTS["markets"]["cover"]["anchorPlus_travel_zones"]["winsBothSeasons"] else "rejected",
        "what": "Re-check of the already promoted travel_zones on the same anchor. Its promotion lives in features.travel_zones and is not changed here.",
        "evidence": {"win": ev("win", "anchorPlus_travel_zones"), "cover": ev("cover", "anchorPlus_travel_zones"),
                     "context2023_2024": {"win": ctx.get("win.anchorPlus_travel_zones"), "cover": ctx.get("cover.anchorPlus_travel_zones")}},
        "note": "Same numbers as the gate in 2025 and 2026. It lost in 2023 and 2024 on the moneyline, so the edge is small and fragile.",
    },
    "timing_coach_vs_open": {
        "status": "rejected",
        "what": "Coach's ratings line against the weekly opener (ESPN BET open, ESPN public API) versus against the close; CLV of taking Coach's side at the open.",
        "evidence": {"cover": RESULTS["timing"]["cover"]["openPlusCoachV1"]["seasons"], "clvBetAtOpen": RESULTS["timing"]["clvBetAtOpen"],
                     "movement": RESULTS["timing"]["movement"]},
        "note": "2026 weekly openers are unavailable (ESPN's 2026 open is a DraftKings look-ahead line with no time stamp). 2025 lost at the open and at the close.",
    },
    "prop_consensus_projection_blend": {
        "status": "rejected",
        "what": "Player props: two-book no-vig consensus versus Coach's projection and a walk-forward blend.",
        "evidence": RESULTS["props"]["seasons"],
        "note": RESULTS["props"]["verdict"],
    },
}
doc = json.loads(REGISTRY.read_text())
research = doc.get("research") or {}
research["marketAnchor"] = {
    "source": "research/market-anchor/ (results.json, README.md)",
    "rule": RESULTS["rule"],
    "framing": "A comparison, not a pick. Nothing here is served.",
    "entries": entries,
}
doc["research"] = research
REGISTRY.write_text(json.dumps(doc, indent=2) + "\n")
print({k: v["status"] for k, v in entries.items()})
