"""Week-based Elo walk-forward for 2025 and 2026, with per-game rows."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from elo_backtest import summarize, walk_forward
from elo_data import load_games, load_plays
from elo_ratings import run_team_ratings, team_game_table


def main() -> None:
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("elo_walkforward.json")
    label = sys.argv[2] if len(sys.argv) > 2 else "run"
    repo = Path(sys.argv[3]) if len(sys.argv) > 3 else Path(".").resolve()
    cache = repo / "model" / ".cache" / "nflverse"
    schedule = repo / "model" / ".cache" / "games.csv"
    print(f"Label={label} cache={cache}", flush=True)
    games = load_games(schedule)
    last = int(games.loc[games.result.notna(), "season"].max())
    print(f"Loading plays 2006–{last}", flush=True)
    plays, st = load_plays(cache, range(2006, last + 1))
    print("Running team ratings...", flush=True)
    feat, _ = run_team_ratings(games, team_game_table(plays, st))
    print("Walking forward 2025–2026...", flush=True)
    scored = walk_forward(feat, [2025, 2026])
    # Leakage check
    # walk_forward trains on season < test or (same season and week < test)
    report = summarize(scored)
    cols = [
        "game_id", "season", "week", "home_team", "away_team",
        "result", "spread_line", "total", "total_line",
        "pred_margin", "pred_total", "cover", "over", "win",
        "p_cover", "p_over", "p_win_blend", "p_win_ratings", "p_win_mkt",
    ]
    use = [c for c in cols if c in scored.columns]
    rows = json.loads(scored[use].to_json(orient="records"))
    payload = {
        "label": label,
        "report": {str(k): v for k, v in report.items()},
        "game_ids": {
            str(int(season)): scored.loc[scored.season == season, "game_id"].astype(str).tolist()
            for season in (2025, 2026)
        },
        "rows": rows,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print("Wrote", out_path, flush=True)
    for season, block in report.items():
        print(
            season,
            "games", block["games"],
            "rmse %.4f vs mkt %.4f" % (block["marginRmse"]["ratings"], block["marginRmse"]["closingLine"]),
            "cover brier %.6f logloss %.6f n=%s" % (block["cover"]["brier"], block["cover"]["logLoss"], block["cover"]["n"]),
            "over brier %.6f logloss %.6f" % (block["over"]["brier"], block["over"]["logLoss"]),
            flush=True,
        )


if __name__ == "__main__":
    main()
