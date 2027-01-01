"""Build v2 features from the local cache (no downloads) and week-walk-forward."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

# This file is run with cwd = <repo>/model and that dir on sys.path.
from build_features import (
    attach_longitudes,
    contexts_for,
    load_outs as load_out_players,
    load_quarterbacks,
    load_snaps,
    weather_counts,
    weather_rows,
    _lookup,
)
from nfl_model import canon_team, bernoulli_log_loss
from nfl_model_v2 import assemble_v2, walk_forward_v2
from train import CACHE, FIRST_SEASON, assemble
from weather import historical_weather


def load_schedule_cached() -> pd.DataFrame:
    path = CACHE / "games.csv"
    if not path.exists() or path.stat().st_size == 0:
        raise SystemExit(f"Missing schedule cache: {path}")
    frame = pd.read_csv(path, low_memory=False)
    frame["season"] = frame["season"].astype(int)
    frame["week"] = frame["week"].astype(int)
    frame["home"] = frame["home_team"].map(canon_team)
    frame["away"] = frame["away_team"].map(canon_team)
    frame["played_on"] = pd.to_datetime(frame["gameday"]).dt.date
    return frame


def load_offense_cached(seasons: list[int]) -> pd.DataFrame:
    frames = []
    columns = [
        "game_id", "season", "week", "season_type", "play_type", "posteam", "epa",
        "success", "yards_gained", "interception", "fumble_lost", "qb_kneel", "qb_spike",
    ]
    for season in seasons:
        path = CACHE / f"play_by_play_{season}.parquet"
        if not path.exists() or path.stat().st_size == 0:
            raise SystemExit(f"Missing play-by-play cache: {path}")
        print(f"Reading play-by-play {season}", flush=True)
        schema = set(pq.read_schema(path).names)
        use = [name for name in columns if name in schema]
        table = pq.read_table(path, columns=use)
        frame = table.to_pandas()
        del table
        if "season_type" in frame.columns:
            frame = frame[frame["season_type"].isin(["REG", "POST"])]
        frame = frame[frame["play_type"].isin(["pass", "run"])]
        frame = frame[frame["epa"].notna() & frame["posteam"].notna()]
        frame = frame[frame["posteam"].astype(str).str.len() > 0]
        if "qb_kneel" in frame.columns:
            frame = frame[frame["qb_kneel"].fillna(0).astype(float) == 0]
        if "qb_spike" in frame.columns:
            frame = frame[frame["qb_spike"].fillna(0).astype(float) == 0]
        frame["team"] = frame["posteam"].map(canon_team)
        frame["explosive"] = (frame["yards_gained"].fillna(0).astype(float) >= 20).astype(float)
        turnover = frame["interception"].fillna(0).astype(float).eq(1)
        if "fumble_lost" in frame.columns:
            turnover = turnover | frame["fumble_lost"].fillna(0).astype(float).eq(1)
        frame["turnover"] = turnover.astype(float)
        frame["success"] = frame["success"].fillna(0).astype(float)
        grouped = frame.groupby(["game_id", "team"], as_index=False).agg(
            plays=("epa", "size"),
            epa_sum=("epa", "sum"),
            success_sum=("success", "sum"),
            explosive_sum=("explosive", "sum"),
            turnover_sum=("turnover", "sum"),
        )
        frames.append(grouped)
        del frame
    return pd.concat(frames, ignore_index=True)


def load_outs_cached(seasons: list[int]) -> pd.DataFrame:
    frames = []
    for season in seasons:
        path = CACHE / f"injuries_{season}.csv"
        if not path.exists():
            continue
        frame = pd.read_csv(path, low_memory=False)
        if "report_status" not in frame.columns or "team" not in frame.columns:
            continue
        status = frame["report_status"].fillna("").astype(str).str.strip().str.lower()
        frame = frame[status.eq("out")].copy()
        if frame.empty:
            continue
        frame["team"] = frame["team"].map(canon_team)
        frame["season"] = frame["season"].astype(int)
        frame["week"] = frame["week"].astype(int)
        if "game_type" not in frame.columns:
            frame["game_type"] = "REG"
        player = frame["gsis_id"] if "gsis_id" in frame.columns else frame.get("full_name")
        if player is None:
            frame["player"] = frame.index.astype(str)
        else:
            frame["player"] = player.astype(str)
        counts = (
            frame.groupby(["season", "week", "team", "game_type"], as_index=False)["player"]
            .nunique()
            .rename(columns={"player": "players_out"})
        )
        frames.append(counts)
    if not frames:
        return pd.DataFrame(columns=["season", "week", "team", "game_type", "players_out"])
    return pd.concat(frames, ignore_index=True)


def score_predictions(built, result) -> list[dict]:
    by_id = {row.game_id: row for row in built}
    rows = []
    for pred in result.predictions:
        game = by_id[pred.game_id]
        rec = {
            "season": pred.season,
            "week": pred.week,
            "game_id": pred.game_id,
            "projected_margin": pred.margin,
            "probability": pred.probability,
            "projected_total": pred.total,
            "over_probability": pred.over_probability,
            "actual_margin": game.margin,
            "market_margin": game.market_margin,
            "actual_total": game.total_points,
            "market_total": game.market_total,
        }
        if game.margin is not None and game.market_margin is not None:
            rec["projection_error"] = abs(game.margin - pred.margin)
            rec["market_error"] = abs(game.margin - game.market_margin)
            cover_gap = game.margin - game.market_margin
            if abs(cover_gap) >= 1e-6:
                y = 1.0 if cover_gap > 0 else 0.0
                rec["cover"] = y
                rec["brier"] = (pred.probability - y) ** 2
                rec["log_loss"] = bernoulli_log_loss(pred.probability, y)
            else:
                rec["cover"] = None
                rec["brier"] = None
                rec["log_loss"] = None
        if (
            pred.total is not None
            and game.total_points is not None
            and game.market_total is not None
        ):
            rec["total_projection_error"] = abs(game.total_points - pred.total)
            rec["total_market_error"] = abs(game.total_points - game.market_total)
            over_gap = game.total_points - game.market_total
            if abs(over_gap) >= 1e-6 and pred.over_probability is not None:
                y = 1.0 if over_gap > 0 else 0.0
                rec["over"] = y
                rec["over_brier"] = (pred.over_probability - y) ** 2
                rec["over_log_loss"] = bernoulli_log_loss(pred.over_probability, y)
            else:
                rec["over"] = None
                rec["over_brier"] = None
                rec["over_log_loss"] = None
        rows.append(rec)
    return rows


def summarize_season(rows: list[dict], season: int) -> dict:
    season_rows = [r for r in rows if r["season"] == season]
    decided = [r for r in season_rows if r.get("brier") is not None]
    proj = [r for r in season_rows if r.get("projection_error") is not None]
    over = [r for r in season_rows if r.get("over_brier") is not None]
    total_proj = [r for r in season_rows if r.get("total_projection_error") is not None]
    out = {
        "season": season,
        "scored_games": len(season_rows),
        "decided_covers": len(decided),
        "brier": None if not decided else sum(r["brier"] for r in decided) / len(decided),
        "log_loss": None if not decided else sum(r["log_loss"] for r in decided) / len(decided),
        "projection_error": None if not proj else sum(r["projection_error"] for r in proj) / len(proj),
        "market_error": None if not proj else sum(r["market_error"] for r in proj) / len(proj),
        "over_n": len(over),
        "over_brier": None if not over else sum(r["over_brier"] for r in over) / len(over),
        "over_log_loss": None if not over else sum(r["over_log_loss"] for r in over) / len(over),
        "total_projection_error": None
        if not total_proj
        else sum(r["total_projection_error"] for r in total_proj) / len(total_proj),
        "weeks": sorted({r["week"] for r in season_rows}),
        "game_ids": [r["game_id"] for r in season_rows],
    }
    return out


def main() -> None:
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("v2_walkforward.json")
    label = sys.argv[2] if len(sys.argv) > 2 else "run"
    print(f"Label={label} cache={CACHE}", flush=True)
    schedule = load_schedule_cached()
    latest = int(schedule["season"].max())
    seasons = list(range(FIRST_SEASON, latest + 1))
    print(f"Seasons {seasons[0]}–{seasons[-1]}", flush=True)
    offense = load_offense_cached(seasons)
    outs = load_outs_cached(seasons)
    team_games, games = assemble(schedule, offense, outs)
    print(f"Completed games with play-by-play: {len(games)}", flush=True)
    snaps = load_snaps(CACHE, seasons)
    for season in seasons:
        participants = {(row.team, row.name) for row in snaps if row.season == season}
        print(f"Snaps {season}: {len(participants)} players", flush=True)
        if len(participants) <= 200:
            raise SystemExit(f"Incomplete snap counts for {season}: {len(participants)} players.")
    extra = _lookup(schedule)
    kept = {game.game_id for game in games}
    print("Reading historical weather...", flush=True)
    weather = historical_weather(weather_rows(extra, kept), CACHE / "weather")
    print("Weather", weather_counts(weather), flush=True)
    contexts = attach_longitudes(contexts_for(games, extra, weather), extra, CACHE / "weather")
    quarterbacks = load_quarterbacks(CACHE, seasons)
    detailed_outs = load_out_players(CACHE, seasons)
    built, _live = assemble_v2(contexts, quarterbacks, snaps, detailed_outs)
    print(f"Version 2 rows: {len(built)}. Walking forward...", flush=True)
    result = walk_forward_v2(built)
    print(
        f"Walk-forward games={result.primary.games} decided={result.primary.decided} "
        f"brier={result.brier} log_loss={result.log_loss} "
        f"proj_err={result.mean_model_error} folds={len(result.folds)}",
        flush=True,
    )
    # Leakage check: last train week must be before test week.
    leaks = [fold for fold in result.folds if fold[2] >= (fold[0], fold[1])]
    if leaks:
        raise SystemExit(f"Walk-forward leakage in folds: {leaks[:5]}")
    rows = score_predictions(built, result)
    summary = {
        "label": label,
        "overall": {
            "brier": result.brier,
            "log_loss": result.log_loss,
            "brier_count": result.brier_count,
            "projection_error": result.mean_model_error,
            "market_error": result.mean_market_error,
            "clv_games": result.clv_games,
            "primary_games": result.primary.games,
            "seasons": result.seasons,
            "folds": len(result.folds),
        },
        "seasons": {
            str(season): {k: v for k, v in summarize_season(rows, season).items() if k != "game_ids"}
            | {"game_ids": summarize_season(rows, season)["game_ids"]}
            for season in (2025, 2026)
        },
        "rows": rows,
    }
    # Don't double-call summarize; already did. Fine for correctness.
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2, default=str) + "\n", encoding="utf-8")
    print("Wrote", out_path, flush=True)
    for season in (2025, 2026):
        block = summary["seasons"][str(season)]
        print(
            f"{season} n={block['decided_covers']} scored={block['scored_games']} "
            f"Brier={block['brier']} log_loss={block['log_loss']} "
            f"proj_err={block['projection_error']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
