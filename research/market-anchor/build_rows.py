"""Build one row per completed regular-season game, 2022-2026, for the
market-anchor study. Free nflverse data only (CC BY 4.0) plus the repo's
own walk-forward Coach's Line.

Each row holds
  * the closing no-vig chances (nflverse consensus close) and outcomes,
  * the gate's add-on inputs (travel, forecast wind and rain, rest, injuries),
  * Coach's Line v2 (close plus capped nudges, scales fit on earlier weeks), as
    backtested (observed archive weather) and with the previous-day forecast
    swapped in where one is saved (v2f),
  * Coach's Line v1 (team ratings only, scales fit on earlier weeks).

Output: model/.cache/market-anchor-rows.json (rebuildable, gitignored) and a
compact copy research/market-anchor/game-rows.csv.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "model"))
sys.path.insert(0, str(ROOT / "tools"))

CACHE = ROOT / "model" / ".cache"
OUT = CACHE / "market-anchor-rows.json"
CSV_OUT = ROOT / "research" / "market-anchor" / "game-rows.csv"


def coach_v1(games_rated):
    """Walk-forward v1 margin and total: scales fit on earlier weeks only."""
    from nfl_model import _scale_pair, combined_scoring_rate, is_before, projected_margin

    ordered = sorted(games_rated, key=lambda row: (row.season, row.week, row.played_on, row.game_id))
    weeks = sorted({(row.season, row.week) for row in ordered if row.season >= 2022})
    out = {}
    for season, week in weeks:
        train = [row for row in ordered if is_before(row.season, row.week, season, week) and row.margin is not None]
        if len(train) < 400:
            continue
        margin_scale, home_field, total_intercept, total_scale = _scale_pair(train)
        for row in ordered:
            if row.season != season or row.week != week:
                continue
            out[row.game_id] = {
                "v1_margin": projected_margin(row.home_net, row.away_net, margin_scale, home_field),
                "v1_total": total_intercept
                + total_scale * combined_scoring_rate(row.home_off, row.home_def, row.away_off, row.away_def),
            }
    return out


def coach_v2(schedule, games, forecasts=None, prefix="v2"):
    """Walk-forward Coach's Line v2. With ``forecasts`` the kickoff weather of a
    game that has a saved previous-day forecast is replaced by that forecast
    (the backtest otherwise reads observed archive weather)."""
    import train
    from nfl_model_v2 import assemble_v2, walk_forward_v2
    from weather import WeatherObs, historical_weather

    seasons = list(range(train.FIRST_SEASON, int(schedule["season"].max()) + 1))
    snaps = train.acquire_snaps(seasons)
    extra = train._lookup(schedule)
    kept = {game.game_id for game in games}
    weather = historical_weather(train.weather_rows(extra, kept), CACHE / "weather")
    swapped = 0
    if forecasts:
        weather = dict(weather)
        for game_id, reading in forecasts.items():
            if game_id in weather and reading.get("wind") is not None:
                weather[game_id] = WeatherObs(
                    wind=reading.get("wind"), temp_f=reading.get("temp"), precip=reading.get("rain"), source="forecast"
                )
                swapped += 1
        print(f"{prefix}: forecast weather swapped in for {swapped} games", flush=True)
    contexts = train.attach_longitudes(train.contexts_for(games, extra, weather), extra, CACHE / "weather")
    quarterbacks = train.load_quarterbacks(CACHE, seasons)
    detailed = train.load_out_players(CACHE, seasons)
    built, _live = assemble_v2(contexts, quarterbacks, snaps, detailed)
    result = walk_forward_v2(built)
    by_id = {row.game_id: row for row in built}
    out = {}
    for pred in result.predictions:
        row = by_id.get(pred.game_id)
        if row is None or row.market_margin is None:
            continue
        out[pred.game_id] = {
            f"{prefix}_margin": pred.margin,
            f"{prefix}_market_margin": row.market_margin,
            f"{prefix}_cover_p": pred.probability,
            f"{prefix}_total": pred.total,
            f"{prefix}_market_total": row.market_total,
            f"{prefix}_over_p": pred.over_probability,
        }
    return out


def main() -> None:
    import train
    import feature_gate as gate
    from nfl_model import build_rated_games

    schedule = train.load_schedule()
    seasons = list(range(train.FIRST_SEASON, int(schedule["season"].max()) + 1))
    offense = train.load_offense(seasons)
    outs = train.load_outs(seasons)
    team_games, games = train.assemble(schedule, offense, outs)
    rated = build_rated_games(team_games, games)
    print("rated", len(rated), flush=True)
    v1 = coach_v1(rated)
    print("v1", len(v1), flush=True)
    sched = gate.load_schedule(CACHE / "games.csv")
    forecasts = gate.load_forecasts(sched, CACHE)
    v2 = coach_v2(schedule, games)
    print("v2", len(v2), flush=True)
    v2f = coach_v2(schedule, games, forecasts, prefix="v2f")
    print("v2f", len(v2f), flush=True)

    snaps = gate.load_snaps(CACHE)
    reports = gate.load_outs(CACHE)
    plays, _flags = gate.load_plays(CACHE)
    rows, _props, _coverage, _slate = gate.walk_games(sched, plays, snaps, reports, forecasts, [])
    meta = {game["game_id"]: game for game in sched}
    merged = []
    for row in rows:
        game = meta[row["game_id"]]
        item = dict(row)
        item.update(
            {
                "home": game["home"],
                "away": game["away"],
                "gameday": game["date"].isoformat() if game["date"] else None,
                "gametime": game["gametime"],
                "home_score": game["home_score"],
                "away_score": game["away_score"],
                "spread_line": game["spread_line"],
                "total_line": game["total_line"],
                "home_moneyline": game["home_moneyline"],
                "away_moneyline": game["away_moneyline"],
                "home_spread_odds": game["home_spread_odds"],
                "away_spread_odds": game["away_spread_odds"],
                "over_odds": game["over_odds"],
                "under_odds": game["under_odds"],
            }
        )
        item.update(v1.get(row["game_id"], {}))
        item.update(v2.get(row["game_id"], {}))
        item.update(v2f.get(row["game_id"], {}))
        merged.append(item)
    OUT.write_text(json.dumps(merged))
    keys = sorted({key for row in merged for key in row})
    with CSV_OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=keys)
        writer.writeheader()
        for row in merged:
            writer.writerow({key: (round(v, 6) if isinstance(v, float) else v) for key, v in row.items()})
    print("rows", len(merged), "with v2", sum(1 for r in merged if "v2_margin" in r))


if __name__ == "__main__":
    main()
