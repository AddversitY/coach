"""Backtest gate for a feature that wants to move a served chance.

Run ``python tools/feature_gate.py`` to score the player, injury, rest, and
weather inputs on 2025 and 2026 and write research/feature-registry.json.
Run ``python tools/feature_gate.py --check`` to fail when production loads a
feature the registry has not promoted.

This is a comparison, not a pick. No bankroll, units, or Kelly.
"""

from __future__ import annotations

import csv
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "model"))

from gate_math import decide_model, decide_signal, score_column, season_beats, served_fit  # noqa: E402
from production_features import REGISTRY, assert_served, load_registry  # noqa: E402
import wind_forecast  # noqa: E402

FIRST_SEASON = 2022
LAST_SEASON = 2026
CACHE = ROOT / "model" / ".cache"
SIGNAL = {
    "status": "rejected",
    "scoredBets": None,
    "clvLow": None,
    "note": (
        "Closing-line value is unavailable. The free schedule and the saved prop file "
        "record the closing price, not an earlier price. A signal needs 200 scored bets "
        "with the low end of the 90% interval above zero. This is a comparison, not a pick."
    ),
}
GAME_SPECS = (
    ("qb_epa_diff", "player_efficiency", "game", ("win", "cover"), "qb_epa"),
    ("qb_anya_diff", "player_efficiency", "game", ("win", "cover"), "qb_anya"),
    ("qb_success_diff", "player_efficiency", "game", ("win", "cover"), "qb_success"),
    ("rush_success_diff", "player_efficiency", "game", ("win", "cover"), "rush_success"),
    ("recv_ypt_diff", "player_efficiency", "game", ("win", "cover"), "recv_ypt"),
    ("recv_target_share_diff", "player_efficiency", "game", ("win", "cover"), "recv_target_share"),
    ("injury_points_diff", "injury", "game", ("win", "cover"), "injury"),
    ("qb_out_diff", "injury", "game", ("win", "cover"), "qb_out"),
    ("rest_days_diff", "rest", "game", ("win", "cover"), "rest_days_diff"),
    ("short_week_diff", "rest", "game", ("win", "cover"), "short_week_diff"),
    ("bye_diff", "rest", "game", ("win", "cover"), "bye_diff"),
    ("travel_zones", "rest", "game", ("win", "cover"), "travel_zones"),
    ("weather_wind", "weather", "game", ("win", "total"), "weather_wind"),
    ("weather_temp", "weather", "game", ("win", "total"), "weather_temp"),
    ("weather_precip", "weather", "game", ("win", "total"), "weather_precip"),
)
PROP_SPECS = (
    ("qb_epa_prop", "passing_yards", "qb_epa"),
    ("qb_anya_prop", "passing_yards", "qb_anya"),
    ("qb_success_prop", "passing_yards", "qb_success"),
    ("rush_success_prop", "rushing_yards", "rush_success"),
    ("recv_ypt_prop", "receiving_yards", "recv_ypt"),
    ("recv_target_share_prop", "receiving_yards", "recv_target_share"),
)
# Price-comparison logs that are graded by closing-line value. Each one stays
# unpromoted until 200 scored comparisons beat the close with the low end of
# the 90% range above zero. A backtest is shown as evidence and never promotes.
SIGNAL_LOGS = {
    "prop-pricing": (
        ROOT / "assets" / "prop-pricing.json",
        ROOT / "research" / "prop-pricing" / "propline-backtest.json",
    ),
}
MARKETS = {
    "win": ("win_p", "win_y"),
    "cover": ("cover_p", "cover_y"),
    "total": ("total_p", "total_y"),
}


def check(path: Path | None = None) -> None:
    """Fail if production names a feature that is not promoted."""
    registry = load_registry(path)
    assert_served(registry)
    from nfl_model_v2 import margin_parts, total_parts
    import inspect

    source = inspect.getsource(margin_parts) + inspect.getsource(total_parts)
    features = registry.get("features") or {}
    for name, row in features.items():
        if name in source and row.get("status") != "promoted":
            raise SystemExit(f"{name} is in the production margin and is not promoted")
    dart = ROOT / "lib" / "domain" / "coach_line_v2.dart"
    text = dart.read_text(encoding="utf-8") if dart.exists() else ""
    from production_features import CLOSE_FEATURES, SERVED_FEATURES

    for name in (*SERVED_FEATURES, *CLOSE_FEATURES):
        if name not in text:
            raise SystemExit(f"{name} is served in Python and missing from the app line")
    for name, row in (registry.get("signals") or {}).items():
        if row.get("status") == "promoted" and decide_signal(row.get("scoredBets"), row.get("clvLow")) != "promoted":
            raise SystemExit(f"{name} is a promoted signal without 200 scored bets above the close")


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def betting_signals(logs: dict | None = None) -> dict:
    """Gate each price-comparison log on its live closing-line record."""
    out = {}
    for name, (log_path, backtest_path) in (logs or SIGNAL_LOGS).items():
        log = _read(log_path) or {}
        clv = (log.get("summary") or {}).get("clv") or {}
        n = clv.get("n") if isinstance(clv.get("n"), int) else None
        low = clv.get("low") if isinstance(clv.get("low"), (int, float)) else None
        backtest = _read(backtest_path) if backtest_path else None
        evidence = None
        if isinstance(backtest, dict) and isinstance(backtest.get("clv"), dict):
            evidence = {
                "logged": backtest.get("logged"),
                "clv": backtest["clv"],
                "beatClose": backtest.get("beatClose"),
                "limits": backtest.get("limits"),
            }
        out[name] = {
            "status": decide_signal(n, low),
            "kind": "price_comparison",
            "scoredBets": n,
            "clvMean": clv.get("mean"),
            "clvLow": low,
            "clvHigh": clv.get("high"),
            "backtest": evidence or "unavailable",
            "note": (
                "Promoted only after 200 scored comparisons beat the closing line with the low end "
                "of the 90% range above zero. The backtest is evidence only. This is a comparison, not a pick."
            ),
        }
    return out


def signals_sentence(signals: dict) -> str:
    parts = []
    for name, row in signals.items():
        n = row.get("scoredBets")
        if n is None:
            parts.append(f"{name} is {row['status']}: closing-line record unavailable.")
        elif row.get("clvMean") is None:
            parts.append(f"{name} is {row['status']}: {n} scored comparisons.")
        else:
            parts.append(
                f"{name} is {row['status']}: {n} scored comparisons, average closing-line value "
                f"{row['clvMean'] * 100:+.1f}% (low end {row['clvLow'] * 100:+.1f}%), 200 are needed."
            )
    return " ".join(parts) if parts else "No price-comparison signals are logged."


def update_signals(path: Path | None = None) -> dict:
    """Refresh only the signals block of the saved registry."""
    target = path or REGISTRY
    document = _read(target) or {}
    document["signals"] = betting_signals()
    document["signalsPlainLanguage"] = signals_sentence(document["signals"])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return document


def carry_research(previous: dict | None, document: dict) -> dict:
    """Keep the hand-written ``research`` block (candidate and rejected
    research entries such as research/market-anchor) when the gate rewrites
    the file. Nothing in it is served."""
    block = (previous or {}).get("research") if isinstance(previous, dict) else None
    if isinstance(block, dict):
        document["research"] = block
    return document


def _blank_coverage() -> dict:
    return {
        "games": 0,
        "injuryAvailable": 0,
        "injuryUnavailable": 0,
        "restAvailable": 0,
        "restUnavailable": 0,
        "weatherAvailable": 0,
        "weatherNeutral": 0,
        "weatherUnavailable": 0,
        "uncertaintyFlagged": 0,
    }


def _round_market(block: dict) -> dict:
    if not block or block.get("status") != "scored":
        return {"status": "unavailable", "n": int((block or {}).get("n") or 0), "beats": False}
    rounded = {
        "status": "scored",
        "n": int(block["n"]),
        "brier": round(float(block["brier"]), 5),
        "brierBaseline": round(float(block["brierBaseline"]), 5),
        "logLoss": round(float(block["logLoss"]), 5),
        "logLossBaseline": round(float(block["logLossBaseline"]), 5),
        "meanBeta": None if block.get("meanBeta") is None else round(float(block["meanBeta"]), 5),
    }
    rounded["beats"] = bool(season_beats(block))
    return rounded


def _pack(raw_by_market: dict, required: tuple[str, ...]) -> tuple[str, dict]:
    raw_seasons = {
        season: {market: result["seasons"][season] for market, result in raw_by_market.items()}
        for season in ("2025", "2026")
    }
    status = decide_model(raw_seasons, required)
    evidence = {
        season: {"markets": {market: _round_market(block) for market, block in markets.items()}}
        for season, markets in raw_seasons.items()
    }
    return status, evidence


def _feature(kind: str, model: str, status: str, evidence: dict, note: str | None = None) -> dict:
    signal = dict(SIGNAL)
    signal["status"] = decide_signal(signal["scoredBets"], signal["clvLow"])
    row = {
        "status": status,
        "kind": kind,
        "model": model,
        "weight": 0.0,
        "evidence": evidence,
        "bettingSignal": signal,
    }
    if note:
        row["note"] = note
    return row


def _unavailable_evidence(note: str) -> dict:
    return {
        "2025": {"markets": {}, "note": note},
        "2026": {"markets": {}, "note": note},
    }


def _finite(value):
    try:
        if value is None or value == "":
            return None
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def _share(value) -> float:
    number = _finite(value) or 0.0
    if number > 1.5:
        number = number / 100.0
    return number


def _neutral(location) -> bool | None:
    """nflverse ``location``: True for Neutral, False for Home, None otherwise."""
    text = str(location or "").strip().lower()
    if text == "neutral":
        return True
    if text == "home":
        return False
    return None


def load_schedule(path: Path) -> list[dict]:
    from nfl_model import canon_team

    games = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("game_type") != "REG":
                continue
            try:
                season = int(row["season"])
                week = int(row["week"])
            except (TypeError, ValueError, KeyError):
                continue
            if season < FIRST_SEASON or season > LAST_SEASON:
                continue
            played_on = None
            if row.get("gameday"):
                try:
                    played_on = date.fromisoformat(row["gameday"])
                except ValueError:
                    played_on = None
            games.append(
                {
                    "game_id": row["game_id"],
                    "season": season,
                    "week": week,
                    "date": played_on,
                    "home": canon_team(row.get("home_team") or ""),
                    "away": canon_team(row.get("away_team") or ""),
                    "home_score": _finite(row.get("home_score")),
                    "away_score": _finite(row.get("away_score")),
                    "home_rest": row.get("home_rest"),
                    "away_rest": row.get("away_rest"),
                    "spread_line": _finite(row.get("spread_line")),
                    "total_line": _finite(row.get("total_line")),
                    "home_moneyline": _finite(row.get("home_moneyline")),
                    "away_moneyline": _finite(row.get("away_moneyline")),
                    "home_spread_odds": _finite(row.get("home_spread_odds")),
                    "away_spread_odds": _finite(row.get("away_spread_odds")),
                    "over_odds": _finite(row.get("over_odds")),
                    "under_odds": _finite(row.get("under_odds")),
                    "roof": row.get("roof") or "",
                    "stadium": row.get("stadium") or "",
                    "stadium_id": row.get("stadium_id") or "",
                    "neutral": _neutral(row.get("location")),
                    "gametime": row.get("gametime") or "",
                }
            )
    return games


def load_snaps(cache: Path) -> dict:
    from nfl_model import canon_team

    indexed = {}
    for season in range(FIRST_SEASON, LAST_SEASON + 1):
        path = cache / f"snap_counts_{season}.csv"
        if not path.exists():
            continue
        with path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row.get("game_type") not in (None, "", "REG"):
                    continue
                team = canon_team(row.get("team") or "")
                share = _share(row.get("offense_pct"))
                if share <= 0:
                    continue
                indexed.setdefault((row.get("game_id"), team), []).append(
                    {"name": row.get("player") or "", "position": row.get("position") or "", "share": share}
                )
    return indexed


def load_outs(cache: Path) -> dict:
    """``None`` for a season whose file is missing. Otherwise week/team lists."""
    from nfl_model import canon_team

    seasons = {}
    for season in range(FIRST_SEASON, LAST_SEASON + 1):
        path = cache / f"injuries_{season}.csv"
        if not path.exists():
            seasons[season] = None
            continue
        weeks = {}
        present = set()
        with path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if row.get("game_type") not in (None, "", "REG"):
                    continue
                try:
                    week = int(row["week"])
                except (TypeError, ValueError, KeyError):
                    continue
                present.add(week)
                status = str(row.get("report_status") or "").strip().lower()
                if status not in {"out", "doubtful"}:
                    continue
                team = canon_team(row.get("team") or "")
                weeks.setdefault((week, team), []).append(
                    {
                        "team": team,
                        "name": row.get("full_name") or "",
                        "id": str(row.get("gsis_id") or ""),
                        "position": row.get("position") or "",
                    }
                )
        seasons[season] = {"weeks": weeks, "present": present}
    return seasons


def outs_for(reports: dict, season: int, week: int, team: str):
    season_report = reports.get(season)
    if not season_report or week not in season_report["present"]:
        return None
    return list(season_report["weeks"].get((week, team), []))


def load_plays(cache: Path) -> tuple[dict, dict]:
    import pyarrow.parquet as pq
    import pandas as pd

    from nfl_model import canon_team

    columns = [
        "game_id", "season", "week", "season_type", "posteam", "epa", "success", "yards_gained",
        "qb_dropback", "qb_kneel", "qb_spike", "passer_player_id", "passer_player_name",
        "passing_yards", "pass_touchdown", "interception", "sack", "pass_attempt",
        "rush_attempt", "rusher_player_id", "rusher_player_name", "yards_after_contact",
        "receiver_player_id", "receiver_player_name", "receiving_yards", "route",
    ]
    bundled = {}
    flags = {"yards_after_contact": True, "route": True}
    for season in range(FIRST_SEASON, LAST_SEASON + 1):
        path = cache / f"play_by_play_{season}.parquet"
        if not path.exists():
            raise SystemExit(f"Play-by-play file missing for {season}.")
        schema = set(pq.read_schema(path).names)
        flags["yards_after_contact"] = flags["yards_after_contact"] and "yards_after_contact" in schema
        flags["route"] = flags["route"] and "route" in schema
        frame = pq.read_table(path, columns=[name for name in columns if name in schema]).to_pandas()
        if "season_type" in frame.columns:
            frame = frame[frame["season_type"].eq("REG")]
        frame = frame[frame["posteam"].notna()].copy()
        frame["posteam"] = frame["posteam"].map(canon_team)
        players: dict[tuple, dict] = {}

        def slot(game_id, team, player_id, name):
            key = (str(game_id), team, str(player_id))
            row = players.get(key)
            if row is None:
                row = {
                    "id": str(player_id),
                    "name": str(name or ""),
                    "qb_dropbacks": 0.0,
                    "qb_epa": 0.0,
                    "qb_success": 0.0,
                    "qb_anya_num": 0.0,
                    "qb_anya_den": 0.0,
                    "rush_att": 0.0,
                    "rush_success": 0.0,
                    "targets": 0.0,
                    "rec_yards": 0.0,
                }
                players[key] = row
            elif name and not row["name"]:
                row["name"] = str(name)
            return row

        qb = frame[(frame["qb_dropback"].fillna(0).astype(float) == 1) & frame["passer_player_id"].notna() & frame["epa"].notna()]
        for column in ("qb_kneel", "qb_spike"):
            if column in qb.columns:
                qb = qb[qb[column].fillna(0).astype(float) == 0]
        if not qb.empty:
            grouped = qb.groupby(["game_id", "posteam", "passer_player_id"], as_index=False).agg(
                dropbacks=("epa", "size"),
                epa_sum=("epa", "sum"),
                success_sum=("success", "sum"),
                name=("passer_player_name", "first"),
            )
            for item in grouped.itertuples(index=False):
                row = slot(item.game_id, item.posteam, item.passer_player_id, item.name)
                row["qb_dropbacks"] = float(item.dropbacks)
                row["qb_epa"] = float(item.epa_sum)
                row["qb_success"] = float(item.success_sum)

        anya_source = frame[frame["passer_player_id"].notna()].copy()
        if not anya_source.empty and "pass_attempt" in anya_source.columns:
            anya_source["pass_attempt"] = anya_source["pass_attempt"].fillna(0).astype(float)
            anya_source["sack"] = anya_source["sack"].fillna(0).astype(float) if "sack" in anya_source.columns else 0.0
            anya_source = anya_source[(anya_source["pass_attempt"] == 1) | (anya_source["sack"] == 1)]
            if not anya_source.empty:
                yards = anya_source["yards_gained"].fillna(0).astype(float) if "yards_gained" in anya_source.columns else 0.0
                anya_source = anya_source.assign(
                    anya_num=(
                        anya_source["passing_yards"].fillna(0).astype(float)
                        + 20.0 * anya_source["pass_touchdown"].fillna(0).astype(float)
                        - 45.0 * anya_source["interception"].fillna(0).astype(float)
                        - (yards.where(anya_source["sack"] == 1, 0.0) * -1.0).clip(lower=0)
                    ),
                    anya_den=anya_source["pass_attempt"] + anya_source["sack"],
                )
                grouped = anya_source.groupby(["game_id", "posteam", "passer_player_id"], as_index=False).agg(
                    anya_num=("anya_num", "sum"),
                    anya_den=("anya_den", "sum"),
                    name=("passer_player_name", "first"),
                )
                for item in grouped.itertuples(index=False):
                    row = slot(item.game_id, item.posteam, item.passer_player_id, item.name)
                    row["qb_anya_num"] = float(item.anya_num)
                    row["qb_anya_den"] = float(item.anya_den)

        rush = frame[(frame["rush_attempt"].fillna(0).astype(float) == 1) & frame["rusher_player_id"].notna()].copy()
        if not rush.empty:
            rush["success"] = rush["success"].fillna(0).astype(float)
            grouped = rush.groupby(["game_id", "posteam", "rusher_player_id"], as_index=False).agg(
                rush_att=("epa", "size") if "epa" in rush.columns else ("rush_attempt", "size"),
                rush_success=("success", "sum"),
                name=("rusher_player_name", "first"),
            )
            for item in grouped.itertuples(index=False):
                row = slot(item.game_id, item.posteam, item.rusher_player_id, item.name)
                row["rush_att"] = float(item.rush_att)
                row["rush_success"] = float(item.rush_success)

        if "receiver_player_id" in frame.columns and "pass_attempt" in frame.columns:
            recv = frame[(frame["pass_attempt"].fillna(0).astype(float) == 1) & frame["receiver_player_id"].notna()]
            if not recv.empty:
                grouped = recv.groupby(["game_id", "posteam", "receiver_player_id"], as_index=False).agg(
                    targets=("pass_attempt", "size"),
                    rec_yards=("receiving_yards", "sum"),
                    name=("receiver_player_name", "first"),
                )
                for item in grouped.itertuples(index=False):
                    row = slot(item.game_id, item.posteam, item.receiver_player_id, item.name)
                    row["targets"] = float(item.targets)
                    row["rec_yards"] = float(item.rec_yards)
        del frame
        for (game_id, team, _player), row in players.items():
            bundled.setdefault((game_id, team), []).append(row)
        print(f"Play-by-play {season}: {len(players)} player-games", flush=True)
    return bundled, flags


def load_forecasts(games: list[dict], cache: Path, *, cutoff_hours=0) -> dict:
    """The close uses kickoff. Earlier replays can require a longer lead."""
    store = wind_forecast.receipt_store(cache)
    forecasts, failed = wind_forecast.load_forecasts(games, store, cutoff_hours=cutoff_hours)
    print(f"Previous-day forecasts: {len(forecasts)} games, {failed} stadiums skipped", flush=True)
    # A confirmed closure has no forecast, but the projection still needs
    # to tell it apart from a missing or late roof decision.
    decisions = wind_forecast.load_roof_decisions(store)
    for game in games:
        if wind_forecast.replay_roof(game, cutoff_hours, decisions) == "closed":
            forecasts[game["game_id"]] = {"cutoffHours": cutoff_hours, "roof": "closed"}
    return forecasts


def load_props(path: Path) -> list[dict]:
    from nfl_model import canon_team

    if not path.exists():
        return []
    document = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    for row in document.get("rows") or []:
        actual = _finite(row.get("actual"))
        line = _finite(row.get("line"))
        prior = _finite(row.get("prior"))
        try:
            season = int(row["season"])
            week = int(row["week"])
        except (TypeError, ValueError, KeyError):
            continue
        if actual is None or line is None or prior is None or actual == line or not 0 < prior < 1:
            continue
        rows.append(
            {
                "season": season,
                "week": week,
                "playerId": str(row.get("playerId") or ""),
                "team": canon_team(str(row.get("team") or "")),
                "metric": str(row.get("metric") or ""),
                "y": 1.0 if actual > line else 0.0,
                "p": prior,
            }
        )
    return rows


def _prices(game: dict) -> dict:
    from nfl_model import home_covered, nflverse_home_spread, over_hit
    from nfl_model_v2 import no_vig_probability

    result = {
        "win_y": None,
        "win_p": None,
        "cover_y": None,
        "cover_p": None,
        "total_y": None,
        "total_p": None,
    }
    home = game["home_score"]
    away = game["away_score"]
    if home is None or away is None:
        return result
    if home != away:
        result["win_y"] = 1.0 if home > away else 0.0
        result["win_p"] = no_vig_probability(game["home_moneyline"], game["away_moneyline"])
    if game["spread_line"] is not None:
        number = nflverse_home_spread(game["spread_line"])
        covered = home_covered(home - away, number)
        if covered is not None:
            result["cover_y"] = 1.0 if covered else 0.0
            result["cover_p"] = no_vig_probability(game["home_spread_odds"], game["away_spread_odds"])
    if game["total_line"] is not None:
        over = over_hit(home + away, game["total_line"])
        if over is not None:
            result["total_y"] = 1.0 if over else 0.0
            result["total_p"] = no_vig_probability(game["over_odds"], game["under_odds"])
    return result


def build_rows(games, plays, snaps, reports, forecasts, travel="main", bases=None, travel_log=None):
    """Feature rows and the closure that projects one game.

    ``travel`` is ``main`` (the away team's unwrapped trip from the last
    stadium it hosted at) or ``corrected``, the research candidate: the away
    trip minus the home trip, wrapped across the date line, from dated home
    bases in ``bases`` (a ``required_inputs.HomeBases`` that ``walk_games``
    updates after each week), at the scheduled venue.
    """
    from player_efficiency import difference, side_rates
    from player_efficiency import EfficiencyBook
    from required_inputs import corrected_travel, record_game, rest_days, travel_zones
    from weather import STADIUMS, open_roof, scheduled_venue

    if travel not in ("main", "corrected"):
        raise ValueError(f"unknown travel mode {travel!r}")
    if travel == "corrected" and bases is None:
        raise ValueError("corrected travel needs dated home bases")

    book = EfficiencyBook()
    last_date = {}
    home_lon = {}
    rows = []
    prop_ready = []
    coverage = {2025: _blank_coverage(), 2026: _blank_coverage()}
    slate = []
    order = sorted({(game["season"], game["week"]) for game in games})
    by_week = {}
    for game in games:
        by_week.setdefault((game["season"], game["week"]), []).append(game)
    props_by_week = {}
    for prop in prop_ready:
        props_by_week.setdefault((prop["season"], prop["week"]), []).append(prop)

    def project(game):
        home_outs = outs_for(reports, game["season"], game["week"], game["home"])
        away_outs = outs_for(reports, game["season"], game["week"], game["away"])
        report_ready = home_outs is not None and away_outs is not None
        home = side_rates(book, game["home"], home_outs)
        away = side_rates(book, game["away"], away_outs)
        home_days = rest_days(game["home_rest"], last_date.get(game["home"]), game["date"])
        away_days = rest_days(game["away_rest"], last_date.get(game["away"]), game["date"])
        if travel == "main":
            stadium = STADIUMS.get(game["stadium"])
            game_lon = None if stadium is None else stadium[1]
            zones = travel_zones(game_lon, home_lon.get(game["away"]))
        else:
            zones, reason = corrected_travel(
                scheduled_venue(game["stadium"], game.get("stadium_id")),
                game.get("neutral"),
                bases.base(game["away"], game["date"]),
                bases.base(game["home"], game["date"]),
            )
            if travel_log is not None:
                travel_log[game["game_id"]] = {"zones": zones, "reason": reason}
        forecast = forecasts.get(game["game_id"], {})
        roof = wind_forecast.forecast_roof(game, forecast)
        if not open_roof(roof):
            forecast = {}
        wind, temp, precip = forecast.get("wind"), forecast.get("temp"), forecast.get("precip")
        recorded = record_game(
            game_id=game["game_id"],
            home=game["home"],
            away=game["away"],
            roof=roof,
            wind=wind,
            temp=temp,
            precip=precip,
            weather_source=forecast.get("source"),
            home_days=home_days,
            away_days=away_days,
            zones=zones,
            report_ready=report_ready,
            home_points=home["injury"],
            away_points=away["injury"],
            home_qb_out=home["qb_out"],
            away_qb_out=away["qb_out"],
        )
        recorded["weather"].update(
            rainMm=forecast.get("rain"),
            snowCm=forecast.get("snow"),
            forecastHour=forecast.get("forecastHour"),
            leadHours=forecast.get("leadHours"),
            cutoffHours=forecast.get("cutoffHours"),
        )
        played = game["home_score"] is not None and game["away_score"] is not None
        if played and game["season"] in coverage:
            bucket = coverage[game["season"]]
            bucket["games"] += 1
            bucket["injuryAvailable" if recorded["injury"]["status"] == "available" else "injuryUnavailable"] += 1
            bucket["restAvailable" if recorded["rest"]["status"] == "available" else "restUnavailable"] += 1
            weather_status = recorded["weather"]["status"]
            wind_forecast.count_weather(bucket, forecast, weather_status == "neutral")
            if weather_status == "neutral":
                bucket["weatherNeutral"] += 1
            elif weather_status == "available":
                bucket["weatherAvailable"] += 1
            else:
                bucket["weatherUnavailable"] += 1
            if recorded["uncertainty"]["flag"]:
                bucket["uncertaintyFlagged"] += 1
            for key, label in (
                ("injury", "injuryUnavailableGames"),
                ("rest", "restUnavailableGames"),
                ("weather", "weatherUnavailableGames"),
            ):
                status = recorded[key]["status"]
                if status not in {"available", "neutral"}:
                    bucket.setdefault(label, []).append(game["game_id"])
        feature_row = {
            "season": game["season"],
            "week": game["week"],
            "game_id": game["game_id"],
            "qb_epa": difference(home["qb_epa"], away["qb_epa"]),
            "qb_anya": difference(home["qb_anya"], away["qb_anya"]),
            "qb_success": difference(home["qb_success"], away["qb_success"]),
            "rush_success": difference(home["rush_success"], away["rush_success"]),
            "recv_ypt": difference(home["recv_ypt"], away["recv_ypt"]),
            "recv_target_share": difference(home["recv_target_share"], away["recv_target_share"]),
            "injury": difference(home["injury"], away["injury"]),
            "qb_out": difference(home["qb_out"], away["qb_out"]),
            "rest_days_diff": None if home_days is None or away_days is None else (home_days - away_days) / 7.0,
            "short_week_diff": _flag_diff(home_days, away_days, lambda days: days <= 6),
            "bye_diff": _flag_diff(home_days, away_days, lambda days: days >= 13),
            "travel_zones": zones,
            "weather_wind": wind,
            "weather_temp": temp,
            "weather_precip": precip,
            "weather_rain": forecast.get("rain"),
            "weather_snow": forecast.get("snow"),
            "weather_source": recorded["weather"]["source"],
            "weather_forecast_hour": forecast.get("forecastHour"),
            "weather_lead_hours": forecast.get("leadHours"),
            "weather_cutoff_hours": forecast.get("cutoffHours"),
        }
        feature_row.update(_prices(game) if played else {})
        return feature_row, recorded, played

    # prop_list is filled by the caller via a closure reassignment below.
    return book, by_week, order, rows, prop_ready, coverage, slate, project, last_date, home_lon


def _flag_diff(home_days, away_days, test):
    if home_days is None or away_days is None:
        return None
    home_flag = 1.0 if test(home_days) else 0.0
    away_flag = 1.0 if test(away_days) else 0.0
    return home_flag - away_flag


def walk_games(games, plays, snaps, reports, forecasts, props, travel="main", travel_log=None):
    """Walk the weeks in order. Every state update happens after its week.

    ``travel="corrected"`` builds the research candidate's travel column from
    dated home bases; see ``build_rows``. ``travel_log`` collects each
    game's corrected zones and reason.
    """
    from required_inputs import HomeBases
    from weather import STADIUMS, scheduled_venue

    bases = HomeBases() if travel == "corrected" else None
    book, by_week, order, rows, _unused, coverage, slate, project, last_date, home_lon = build_rows(
        games, plays, snaps, reports, forecasts, travel=travel, bases=bases, travel_log=travel_log
    )
    del _unused
    props_by_week = {}
    for prop in props:
        props_by_week.setdefault((prop["season"], prop["week"]), []).append(prop)
    prop_rows = []
    upcoming = []
    print(f"Walking {len(order)} weeks", flush=True)
    for season, week in order:
        projected = []
        for game in by_week[(season, week)]:
            feature_row, recorded, played = project(game)
            projected.append((game, feature_row, recorded, played))
            if played:
                rows.append(feature_row)
            else:
                upcoming.append((season, week, recorded))
        for prop in props_by_week.get((season, week), []):
            if not prop["playerId"]:
                continue
            prop_rows.append(
                {
                    "season": season,
                    "week": week,
                    "metric": prop["metric"],
                    "y": prop["y"],
                    "p": prop["p"],
                    "qb_epa": book.shrunk(prop["playerId"], "qb_epa"),
                    "qb_anya": book.shrunk(prop["playerId"], "qb_anya"),
                    "qb_success": book.shrunk(prop["playerId"], "qb_success"),
                    "rush_success": book.shrunk(prop["playerId"], "rush_success"),
                    "recv_ypt": book.shrunk(prop["playerId"], "recv_ypt"),
                    "recv_target_share": book.player_target_share(prop["team"], prop["playerId"]),
                }
            )
        for game, _feature, _recorded, played in projected:
            if not played:
                continue
            for team in (game["home"], game["away"]):
                book.observe(
                    {"team": team, "players": plays.get((game["game_id"], team), [])},
                    snaps.get((game["game_id"], team), []),
                )
                if game["date"] is not None:
                    last_date[team] = game["date"]
            point = STADIUMS.get(game["stadium"])
            if point is not None:
                home_lon[game["home"]] = point[1]
            if bases is not None:
                bases.observe(
                    game["home"],
                    scheduled_venue(game["stadium"], game.get("stadium_id")),
                    game["date"],
                    game.get("neutral"),
                )
    if upcoming:
        soonest = min(item[0] * 100 + item[1] for item in upcoming)
        slate = [record for season, week, record in upcoming if season * 100 + week == soonest]
    return rows, prop_rows, coverage, slate


def _guard_folds(result: dict, name: str) -> None:
    for fold in result["folds"]:
        if fold["maxTrainKey"] >= fold["testKey"]:
            raise SystemExit(f"{name} trained on its test week.")


def score_registry(rows, prop_rows, flags) -> dict:
    features = {}
    for name, kind, model, markets, column in GAME_SPECS:
        raw = {}
        for market in markets:
            baseline, outcome = MARKETS[market]
            result = score_column(rows, column, baseline, outcome)
            _guard_folds(result, name)
            raw[market] = result
        status, evidence = _pack(raw, markets)
        features[name] = _feature(kind, model, status, evidence)
        if status == "promoted":
            baseline, outcome = MARKETS[markets[0]]
            _attach_weight(features[name], served_fit(rows, column, baseline, outcome))

    missing_note = (
        "yards_after_contact is not in the free nflverse play-by-play files read for "
        f"{FIRST_SEASON}-{LAST_SEASON}. Rush success is the scored stand-in. No number was filled in."
    )
    if flags.get("yards_after_contact"):
        raise SystemExit("yards_after_contact is in the play-by-play file. Score it before writing the registry.")
    features["rush_yac_diff"] = _feature(
        "player_efficiency", "game", "rejected", _unavailable_evidence(missing_note), missing_note
    )
    route_note = (
        "Charted routes are not in the free play-by-play files read for "
        f"{FIRST_SEASON}-{LAST_SEASON}. Yards per target and target share are the scored proxies."
    )
    if flags.get("route"):
        raise SystemExit("A route column is in the play-by-play file. Score yards per route before writing the registry.")
    features["recv_yprr_diff"] = _feature(
        "player_efficiency", "game", "rejected", _unavailable_evidence(route_note), route_note
    )

    prop_note = "2025 prop closing prices are not in the saved prop file, so that season is unavailable."
    for name, metric, column in PROP_SPECS:
        subset = [row for row in prop_rows if row["metric"] == metric]
        result = score_column(subset, column, "p", "y")
        _guard_folds(result, name)
        status, evidence = _pack({"prop": result}, ("prop",))
        for season in evidence.values():
            season["note"] = prop_note
        features[name] = _feature("player_efficiency", "prop", status, evidence, prop_note)
        if status == "promoted":
            _attach_weight(features[name], served_fit(subset, column, "p", "y"))
    features["rush_yac_prop"] = _feature(
        "player_efficiency", "prop", "rejected", _unavailable_evidence(missing_note), missing_note
    )
    features["recv_yprr_prop"] = _feature(
        "player_efficiency", "prop", "rejected", _unavailable_evidence(route_note), route_note
    )
    return features


def _attach_weight(row: dict, fit: dict | None) -> None:
    """Store the closing-chance coefficient. It does not stack onto Coach's Line."""
    if not fit:
        raise SystemExit("A promoted feature has no coefficient from the completed rows.")
    row["weight"] = round(float(fit["beta"]), 8)
    row["beta"] = round(float(fit["beta"]), 8)
    row["trainMean"] = round(float(fit["trainMean"]), 8)
    row["trainSd"] = round(float(fit["trainSd"]), 8)
    row["trainRows"] = int(fit["n"])
    row["application"] = "logit_on_close"
    row["stackedOnServedLine"] = False
    row["note"] = (
        "The weight is the logistic coefficient on the closing win chance, "
        "fit on the completed rows only. It is not added on top of Coach's Line. "
        "That line already has its own residual, and this test did not score the two together."
    )


def _missing_games(bucket: dict) -> str:
    parts = []
    for key, label in (
        ("injuryUnavailableGames", "injury unavailable"),
        ("restUnavailableGames", "rest unavailable"),
        ("weatherUnavailableGames", "weather unavailable"),
    ):
        ids = bucket.get(key) or []
        if ids:
            parts.append(label + " " + ", ".join(ids))
    if not parts:
        return ""
    return " " + "; ".join(parts) + "."


def plain_language(features: dict, coverage: dict) -> str:
    promoted = [name for name, row in features.items() if row["status"] == "promoted"]
    lines = [
        "This is a comparison, not a pick.",
        "A feature is promoted only when its Brier score and its log loss are both lower than the closing price in 2025 and in 2026.",
        "Closing-line value is unavailable, so nothing is a betting signal.",
        (
            "Promoted against the closing chance: " + ", ".join(promoted) + ". "
            "That weight is not added on top of Coach's Line, so the card number is unchanged."
            if promoted
            else "Promoted: none. No feature moved the served chance."
        ),
    ]
    for name, row in features.items():
        bits = [f"{name} is {row['status']}."]
        for season in ("2025", "2026"):
            markets = ((row.get("evidence") or {}).get(season) or {}).get("markets") or {}
            if not markets:
                bits.append(f"{season} unavailable.")
                continue
            parts = []
            for market, block in markets.items():
                if block.get("status") != "scored":
                    parts.append(f"{market} unavailable")
                    continue
                parts.append(
                    f"{market} n={block['n']} Brier {block['brier']} against {block['brierBaseline']}, "
                    f"log loss {block['logLoss']} against {block['logLossBaseline']}"
                )
            bits.append(f"{season}: " + "; ".join(parts) + ".")
        lines.append(" ".join(bits))
    for season, bucket in coverage.items():
        lines.append(
            f"{season} required inputs: {bucket['games']} played games, "
            f"injury available {bucket['injuryAvailable']}, injury unavailable {bucket['injuryUnavailable']}, "
            f"rest available {bucket['restAvailable']}, rest unavailable {bucket['restUnavailable']}, "
            f"weather available {bucket['weatherAvailable']}, weather neutral {bucket['weatherNeutral']}, "
            f"weather unavailable {bucket['weatherUnavailable']}, "
            f"uncertainty flagged {bucket['uncertaintyFlagged']}."
            + _missing_games(bucket)
        )
        for name, counts in bucket.get("weatherByVariable", {}).items():
            lines.append(
                f"{season} {name} forecast available for {counts['available']} games, "
                f"unavailable for {counts['unavailable']}, neutral for {counts['neutral']}."
            )
    return "\n".join(lines)


def run(cache: Path = CACHE, write: bool = True) -> dict:
    print("Reading schedule", flush=True)
    games = load_schedule(cache / "games.csv")
    snaps = load_snaps(cache)
    reports = load_outs(cache)
    plays, flags = load_plays(cache)
    forecasts = load_forecasts(games, cache)
    props = load_props(ROOT / "assets" / "prop-closes.json")
    rows, prop_rows, coverage, slate = walk_games(games, plays, snaps, reports, forecasts, props)
    features = score_registry(rows, prop_rows, flags)
    text = plain_language(features, coverage)
    document = {
        "schema": "coach-feature-registry-v1",
        "framing": "A comparison, not a pick.",
        "rules": {
            "model": (
                "Promoted only when a week-based walk-forward, using earlier weeks only, "
                "has a strictly lower Brier score and a strictly lower log loss than the closing "
                "no-vig chance in both 2025 and 2026, on every market that feature is allowed to move. "
                "A season needs at least 80 scored rows. The fit needs at least 120 earlier rows. "
                "The penalty is 1 on a standardized coefficient and was not tuned on 2025 or 2026."
            ),
            "signal": (
                "A betting signal is promoted only after 200 scored bets beat the closing line "
                "and the low end of the 90% interval is above zero."
            ),
            "production": (
                "The served chance loads only features listed in production and marked promoted. "
                "Every other weight is zero."
            ),
            "requiredInputs": (
                "Injury, rest, and weather are computed for every scored game. A missing input is unavailable. "
                "The shown uncertainty band uses sigma 13 widened by 1.15 when one is missing. "
                "That wider band does not change the served chance."
            ),
        },
        "features": features,
        "signals": betting_signals(),
        "coverage": {str(season): bucket for season, bucket in coverage.items()},
        "latestSlate": slate,
        "plainLanguage": text,
    }
    document["signalsPlainLanguage"] = signals_sentence(document["signals"])
    carry_research(_read(REGISTRY), document)
    if write:
        REGISTRY.parent.mkdir(parents=True, exist_ok=True)
        REGISTRY.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {REGISTRY}", flush=True)
    print(text, flush=True)
    return document


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--signals", action="store_true", help="Refresh only the price-comparison signals.")
    parser.add_argument("--cache", type=Path, default=CACHE)
    args = parser.parse_args()
    if args.signals:
        document = update_signals()
        print(document["signalsPlainLanguage"])
        return
    if args.check:
        check()
        print("Production features match the registry.")
        return
    run(args.cache)


if __name__ == "__main__":
    main()
