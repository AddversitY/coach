"""Walk-forward test of two pre-set Elo ideas against the current ratings.

The ideas are fixed before this run. Nothing here searches their constants
on 2025 or 2026.

1. mismatch: a log margin curve. Expected blowouts move the points rating
   less. Upsets move it more.
2. continuity: between seasons, team ratings (not the quarterback's own
   rating) are pulled toward average by whether the coach and quarterback
   returned. The average team keeps the current 0.5 pull.

Week-based: to score week W, the ratings use only earlier games, and the
margin and win fits use only earlier weeks. A setting is shipped only when
it beats the current setting on both 2025 and 2026, on every score below.

Scores, each must be strictly lower:
- home-win Brier and log loss from the ratings alone (against the result)
- home-win Brier and log loss from the ratings added to the closing price
- cover Brier and log loss against the closing spread

If more than one setting does that, the one with the lowest sum of those
six scores over the two seasons is the one that ships.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from elo_backtest import summarize, walk_forward
from elo_data import SPECIAL
from elo_ratings import Params, continuity_keep_factors, run_team_ratings, team_game_table

PBP_COLUMNS = [
    "game_id", "season", "week", "season_type", "posteam", "defteam", "play_type", "epa",
    "qb_dropback", "passer_player_id", "two_point_attempt", "qb_kneel", "qb_spike",
]

# "current" is the pre-review rule (margin clipped at 28, one flat offseason
# pull), not whatever Params() defaults to after a shipped change.
CONFIGS = (
    ("current", Params(mov_curve="clip", continuity_spread=0.0)),
    ("mismatch", Params(mov_curve="mismatch", continuity_spread=0.0)),
    ("continuity", Params(mov_curve="clip", continuity_spread=0.5)),
    ("both", Params(mov_curve="mismatch", continuity_spread=0.5)),
)

# Order is the ship rule. Do not sort these by the test seasons.
GATES = (
    ("win", "ratingsBrier"),
    ("win", "ratingsLogLoss"),
    ("win", "blendBrier"),
    ("win", "blendLogLoss"),
    ("cover", "brier"),
    ("cover", "logLoss"),
)


def beats_current(reports: dict, name: str, seasons=(2025, 2026)) -> bool:
    """True when every gated score is strictly better than current in every season."""
    for season in seasons:
        for group, key in GATES:
            if reports[name][season][group][key] >= reports["current"][season][group][key]:
                return False
    return True


def gate_total(reports: dict, name: str, seasons=(2025, 2026)) -> float:
    total = 0.0
    for season in seasons:
        for group, key in GATES:
            total += reports[name][season][group][key]
    return total


def ship_decision(reports: dict, seasons=(2025, 2026)) -> str | None:
    """The one setting that ships, or None. See the module docstring."""
    winners = [name for name in reports if name != "current" and beats_current(reports, name, seasons)]
    if not winners:
        return None
    return min(winners, key=lambda name: (gate_total(reports, name, seasons), name))


def season_team_games(path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Scrimmage and special-teams tables for one season, matching elo_data.reduce_season.

    Participation charts are not required for the team ratings.
    """
    raw = pd.read_parquet(path, columns=PBP_COLUMNS)
    raw = raw[raw["season_type"].isin(["REG", "POST"])]
    st = raw[raw["play_type"].isin(SPECIAL) & raw["epa"].notna()]
    st_for = st.groupby(["game_id", "posteam"])["epa"].sum()
    st_against = st.groupby(["game_id", "defteam"])["epa"].sum()
    st_for.index.names = st_against.index.names = ["game_id", "team"]
    st_net = st_for.sub(st_against, fill_value=0).rename("st_epa").reset_index()
    plays = raw[
        raw["play_type"].isin(["pass", "run"])
        & raw["epa"].notna()
        & (raw["two_point_attempt"] != 1)
        & (raw["qb_kneel"] != 1)
        & (raw["qb_spike"] != 1)
        & raw["posteam"].notna()
    ].copy()
    plays["is_pass"] = (plays["qb_dropback"] == 1).astype(np.int8)
    return plays, st_net


def load_team_games(pbp_dir: Path, first: int, last: int) -> pd.DataFrame:
    frames = []
    for season in range(first, last + 1):
        path = pbp_dir / f"pbp_{season}.parquet"
        if not path.exists():
            raise FileNotFoundError(path)
        plays, st = season_team_games(path)
        frames.append(team_game_table(plays, st))
        print(f"loaded {season} team-games {len(frames[-1])}", flush=True)
    return pd.concat(frames, ignore_index=True)


def continuity_summary(games: pd.DataFrame, seasons) -> dict:
    factors = continuity_keep_factors(games, 0.5)
    out = {}
    for season in seasons:
        values = [value for (team, dest), value in factors.items() if dest == season]
        if not values:
            out[str(season)] = {"teams": 0}
            continue
        out[str(season)] = {
            "teams": len(values),
            "meanKeep": float(np.mean(values)),
            "minKeep": float(np.min(values)),
            "maxKeep": float(np.max(values)),
        }
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pbp-dir", required=True)
    parser.add_argument("--schedule", required=True)
    parser.add_argument("--out", default="")
    parser.add_argument("--first", type=int, default=2006)
    args = parser.parse_args()
    games = pd.read_csv(args.schedule, low_memory=False)
    games = games[games["season"] >= args.first].copy()
    last = int(games.loc[games["result"].notna(), "season"].max())
    team_games = load_team_games(Path(args.pbp_dir), args.first, last)
    reports = {}
    for name, params in CONFIGS:
        print(f"rating pass {name}", flush=True)
        feat, _ = run_team_ratings(games, team_games, params)
        scored = walk_forward(feat, [2025, 2026])
        reports[name] = summarize(scored)
        for season, row in reports[name].items():
            print(name, season, "games", row["games"],
                  "win", round(row["win"]["ratingsBrier"], 5), round(row["win"]["ratingsLogLoss"], 5),
                  "blend", round(row["win"]["blendBrier"], 5), round(row["win"]["blendLogLoss"], 5),
                  "cover", round(row["cover"]["brier"], 5), round(row["cover"]["logLoss"], 5),
                  "rmse", round(row["marginRmse"]["ratings"], 3), round(row["marginRmse"]["closingLine"], 3),
                  flush=True)
    shipped = ship_decision(reports)
    payload = {
        "shipped": shipped,
        "continuityKeep": continuity_summary(games, [2025, 2026]),
        "reports": reports,
    }
    text = json.dumps(payload, indent=1)
    if args.out:
        Path(args.out).write_text(text + "\n")
    print("shipped", shipped)


if __name__ == "__main__":
    main()
