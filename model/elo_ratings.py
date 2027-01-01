"""Coach ratings: Elo-style strength numbers for every team and player.

Each rating is a mean and a variance (a Kalman filter, which is Elo with an
uncertainty attached). After every game, each rating that took part moves
toward what happened, by an amount set by how unsure we were about it and
how many plays the game gave us. Between weeks every variance grows a
little, and between seasons ratings are pulled part of the way back to
average, so old seasons fade.

Team pieces, all in EPA per play unless stated:
- pass offense "cast" (everything but the quarterback), plus the
  quarterback's own rating, against the opponent's pass defense
- run offense against run defense
- special teams EPA per game
- a points rating (margin Elo, in points)

Ratings interact: a pass play's result updates the passer, the team's cast
and the opposing pass defense together, each by its own share.

Only data from before a game is used to predict that game.

The points rating uses a log margin curve (mov_curve "mismatch"). A blowout
the ratings already expected moves them less, and an upset moves them more.
That replaced a flat cap at 28 points after it beat the cap on both the 2025
and 2026 seasons. The cap remains available as mov_curve "clip".

continuity_spread recenters the flat between-season pull on whether the
coach and the quarterback returned. It stays at 0: the same test did not
beat the flat pull. The quarterback's own rating is never recentered; that
number belongs to the player. See docs/ELO_REVIEW.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class Params:
    # Tuned on 2009-2014 margin error only (later seasons untouched).
    # Starting (unknown team) spread of each rating.
    prior_sd_pass: float = 0.09
    prior_sd_run: float = 0.12
    prior_sd_qb: float = 0.06
    prior_sd_st: float = 1.0
    prior_sd_pts: float = 5.0
    # Per-play noise (EPA standard deviation of a single play).
    play_sd_pass: float = 1.45
    play_sd_run: float = 1.05
    st_game_sd: float = 4.0
    margin_sd: float = 13.0
    # Variance added per week, as a share of the prior variance.
    weekly_drift: float = 0.0
    # Share of a rating kept from one season to the next.
    season_keep: float = 0.5
    qb_season_keep: float = 0.8
    # "mismatch" is the shipped log curve (docs/ELO_REVIEW.md). "clip" is
    # the old ±28 cap. Curve constants are the published FiveThirtyEight
    # shape, not a fit on 2025 or 2026.
    mov_curve: str = "mismatch"
    mov_bend: float = 2.2
    mov_elo_per_point: float = 25.0
    # 0 keeps season_keep flat. 0.5 recenters it on coach and quarterback
    # continuity (see continuity_keep_factors). Not fit on 2025 or 2026.
    continuity_spread: float = 0.0


class RatingBook:
    """Ratings keyed by name, each a (mean, variance) with time drift."""

    def __init__(self, prior_var: float, drift: float, keep: float):
        self.prior_var = prior_var
        self.drift = drift * prior_var
        self.keep = keep
        self.mean: dict = {}
        self.var: dict = {}
        self.week: dict = {}
        self.season: dict = {}
        # Optional (key, from_season, to_season) -> keep. None uses self.keep.
        self.keep_for = None

    def _carry(self, key, gap: int, season: int) -> float:
        if self.keep_for is None:
            return self.keep ** (season - gap)
        factor = 1.0
        for year in range(gap, season):
            factor *= float(self.keep_for(key, year, year + 1))
        return factor

    def get(self, key, season: int, week_index: int) -> tuple[float, float]:
        if key not in self.mean:
            return 0.0, self.prior_var
        m, v = self.mean[key], self.var[key]
        gap = self.season.get(key, season)
        if gap < season:
            factor = self._carry(key, gap, season)
            m *= factor
            # Shrink toward the prior variance as the rating is regressed.
            kept = factor ** 2
            v = kept * v + (1 - kept) * self.prior_var
        weeks = max(0, week_index - self.week.get(key, week_index))
        v = min(self.prior_var, v + self.drift * min(weeks, 4))
        return m, v

    def set(self, key, season: int, week_index: int, m: float, v: float) -> None:
        self.mean[key], self.var[key] = m, v
        self.season[key], self.week[key] = season, week_index


def mismatch_margin(raw: float, predicted: float, bend: float = 2.2, elo_per_point: float = 25.0) -> float:
    """Points observation after a log margin curve and a mismatch discount.

    A 10-point win in a toss-up stays 10 points, so the rating stays in
    points. Larger margins grow slower than the raw score. The same margin
    counts less when the winner was already expected to win by a lot, and
    more when the winner was expected to lose. `bend` and the 0.001 elo
    term are the published FiveThirtyEight margin curve, not a fit on
    later seasons. `elo_per_point` is the usual 25 rating points per point
    of spread.
    """
    if not math.isfinite(raw) or raw == 0:
        return 0.0
    if not math.isfinite(predicted):
        predicted = 0.0
    sign = 1.0 if raw > 0 else -1.0
    winner_elo = (predicted * sign) * elo_per_point
    denom = winner_elo * 0.001 + bend
    if denom < 0.05:
        denom = 0.05
    auto = bend / denom
    gap = abs(raw)
    # Weight is 1 when the game was a toss-up decided by 10 points.
    weight = auto * (math.log(gap + 1.0) / math.log(11.0)) * (10.0 / gap)
    return predicted + (raw - predicted) * weight


def points_observation(raw: float, predicted: float, params: Params) -> float:
    """The margin the points rating treats as the result."""
    if params.mov_curve == "clip":
        return float(np.clip(raw, -28, 28))
    if params.mov_curve == "mismatch":
        return mismatch_margin(raw, predicted, params.mov_bend, params.mov_elo_per_point)
    raise ValueError(f"unknown mov_curve {params.mov_curve!r}")


def _clean_id(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return None
    return text


def _mode(values) -> str | None:
    """Most common id. A tie uses the one that appeared first."""
    counts: dict[str, int] = {}
    first: dict[str, int] = {}
    for i, value in enumerate(values):
        cleaned = _clean_id(value)
        if cleaned is None:
            continue
        counts[cleaned] = counts.get(cleaned, 0) + 1
        first.setdefault(cleaned, i)
    if not counts:
        return None
    return max(counts, key=lambda name: (counts[name], -first[name]))


def continuity_keep_factors(games: pd.DataFrame, spread: float = 0.5) -> dict:
    """(team, season) -> share of the rating kept into that season.

    The flat keep is 0.5. This recenters it. A team whose week-1 coach and
    quarterback both match last year's regular-season regulars keeps more.
    A team that changed both keeps less. The average team in that offseason
    stays at 0.5, except where the 0.15 to 0.85 cap binds.

    Uses listed identities only. Scores are not read. Last year's regular
    is the regular-season mode. This year's identity is that team's first
    regular-season game, which is known before the result. Spread was not
    fit on 2025 or 2026.
    """
    if spread < 0:
        raise ValueError("continuity spread must be >= 0")
    frame = games
    if "game_type" in frame.columns:
        frame = frame[frame["game_type"].isin(["REG"])]
    if frame.empty:
        return {}
    pieces = []
    for side in ("home", "away"):
        item = {
            "season": frame["season"].astype(int),
            "week": frame["week"].astype(int),
            "gameday": frame["gameday"].astype(str),
            "game_id": frame["game_id"].astype(str),
            "team": frame[f"{side}_team"].astype(str),
            "qb": frame[f"{side}_qb_id"] if f"{side}_qb_id" in frame.columns else None,
        }
        if f"{side}_coach" in frame.columns:
            item["coach"] = frame[f"{side}_coach"]
        else:
            item["coach"] = None
        pieces.append(pd.DataFrame(item))
    ident = pd.concat(pieces, ignore_index=True)
    ident = ident.sort_values(["season", "week", "gameday", "game_id", "team"])
    primary: dict[tuple[int, str], tuple] = {}
    first: dict[tuple[int, str], tuple] = {}
    for (season, team), block in ident.groupby(["season", "team"], sort=False):
        key = (int(season), str(team))
        primary[key] = (_mode(block["qb"]), _mode(block["coach"]))
        row = block.iloc[0]
        first[key] = (_clean_id(row["qb"]), _clean_id(row["coach"]))
    factors: dict[tuple[str, int], float] = {}
    seasons = sorted({season for season, _team in first})
    for dest in seasons:
        measured = []
        for team in {team for season, team in first if season == dest}:
            prev = primary.get((dest - 1, team))
            if prev is None:
                continue
            arrived = first[(dest, team)]
            parts = []
            if prev[0] and arrived[0]:
                parts.append(1.0 if prev[0] == arrived[0] else 0.0)
            if prev[1] and arrived[1]:
                parts.append(1.0 if prev[1] == arrived[1] else 0.0)
            if parts:
                measured.append((team, sum(parts) / len(parts)))
        if not measured:
            continue
        center = sum(value for _team, value in measured) / len(measured)
        for team, value in measured:
            keep = 0.5 + spread * (value - center)
            keep = min(0.85, max(0.15, keep))
            factors[(team, dest)] = float(keep)
    return factors


def kalman_update(books_keys_signs, y: float, base: float, noise_var: float, season: int, week_index: int):
    """One observation y = base + sum(sign * rating) + noise; update every rating in it."""
    states = []
    pred = base
    total_var = noise_var
    for book, key, sign in books_keys_signs:
        m, v = book.get(key, season, week_index)
        states.append((book, key, sign, m, v))
        pred += sign * m
        total_var += v
    err = y - pred
    for book, key, sign, m, v in states:
        gain = v / total_var
        book.set(key, season, week_index, m + sign * gain * err, v * (1 - gain))
    return pred


def team_game_table(plays: pd.DataFrame, st: pd.DataFrame) -> pd.DataFrame:
    """One row per (game, offense): pass and run EPA sums and counts, passer."""
    p = plays
    pass_ = p[p["is_pass"] == 1]
    run = p[p["is_pass"] == 0]
    g = pd.DataFrame({
        "pass_epa": pass_.groupby(["game_id", "posteam"])["epa"].sum(),
        "pass_n": pass_.groupby(["game_id", "posteam"])["epa"].size(),
        "run_epa": run.groupby(["game_id", "posteam"])["epa"].sum(),
        "run_n": run.groupby(["game_id", "posteam"])["epa"].size(),
    }).fillna(0)
    # Main passer = most dropbacks with a named passer.
    named = pass_.dropna(subset=["passer_player_id"])
    counts = named.groupby(["game_id", "posteam", "passer_player_id"]).size().rename("n").reset_index()
    counts = counts.sort_values("n").drop_duplicates(["game_id", "posteam"], keep="last")
    g = g.reset_index().rename(columns={"posteam": "team"})
    g = g.merge(counts.rename(columns={"posteam": "team", "passer_player_id": "passer"})[["game_id", "team", "passer"]],
                on=["game_id", "team"], how="left")
    g = g.merge(st, on=["game_id", "team"], how="left").fillna({"st_epa": 0.0})
    return g


@dataclass
class TeamRatings:
    params: Params = field(default_factory=Params)

    def __post_init__(self):
        p = self.params
        self.cast = RatingBook(p.prior_sd_pass**2, p.weekly_drift, p.season_keep)
        self.qb = RatingBook(p.prior_sd_qb**2, p.weekly_drift, p.qb_season_keep)
        self.dpass = RatingBook(p.prior_sd_pass**2, p.weekly_drift, p.season_keep)
        self.orun = RatingBook(p.prior_sd_run**2, p.weekly_drift, p.season_keep)
        self.drun = RatingBook(p.prior_sd_run**2, p.weekly_drift, p.season_keep)
        self.st = RatingBook(p.prior_sd_st**2, p.weekly_drift, p.season_keep)
        self.pts = RatingBook(p.prior_sd_pts**2, p.weekly_drift, p.season_keep)
        # League averages, updated slowly.
        self.mu_pass = 0.05
        self.mu_run = -0.05
        self.hfa_pts = 2.0

    def snapshot(self, team: str, qb, season: int, wi: int) -> dict:
        cast, cv = self.cast.get(team, season, wi)
        q, qv = self.qb.get(qb, season, wi) if qb else (0.0, self.params.prior_sd_qb**2)
        return {
            "pass_off": cast + q, "qb": q, "cast": cast,
            "pass_def": self.dpass.get(team, season, wi)[0],
            "run_off": self.orun.get(team, season, wi)[0],
            "run_def": self.drun.get(team, season, wi)[0],
            "st": self.st.get(team, season, wi)[0],
            "pts": self.pts.get(team, season, wi)[0],
            "qb_var": qv,
        }

    def update_game(self, row: dict, home: dict, away: dict, season: int, wi: int, neutral: bool) -> None:
        p = self.params
        for off, de, stats in ((home["team"], away["team"], home), (away["team"], home["team"], away)):
            if stats["pass_n"] > 0:
                y = stats["pass_epa"] / stats["pass_n"]
                keys = [(self.cast, off, 1), (self.dpass, de, 1)]
                if isinstance(stats.get("passer"), str):
                    keys.append((self.qb, stats["passer"], 1))
                kalman_update(keys, y, self.mu_pass, p.play_sd_pass**2 / stats["pass_n"], season, wi)
                self.mu_pass += 0.002 * (y - self.mu_pass)
            if stats["run_n"] > 0:
                y = stats["run_epa"] / stats["run_n"]
                kalman_update([(self.orun, off, 1), (self.drun, de, 1)], y, self.mu_run,
                              p.play_sd_run**2 / stats["run_n"], season, wi)
                self.mu_run += 0.002 * (y - self.mu_run)
        # Special teams: net EPA, home minus away is two-sided; update each side.
        kalman_update([(self.st, home["team"], 1), (self.st, away["team"], -1)],
                      home["st_epa"], 0.0, p.st_game_sd**2, season, wi)
        hfa = 0.0 if neutral else self.hfa_pts
        raw = float(row["home_score"] - row["away_score"])
        predicted = hfa + self.pts.get(home["team"], season, wi)[0] - self.pts.get(away["team"], season, wi)[0]
        # Log curve by default. "clip" keeps the old ±28 cap.
        margin = points_observation(raw, predicted, p)
        pred = kalman_update([(self.pts, home["team"], 1), (self.pts, away["team"], -1)],
                             margin, hfa, p.margin_sd**2, season, wi)
        if not neutral:
            self.hfa_pts += 0.003 * (margin - pred)


def week_index(season: int, week: int) -> int:
    return season * 25 + week


def run_team_ratings(games: pd.DataFrame, team_games: pd.DataFrame, params: Params | None = None):
    """Walk the schedule in order. Returns one pregame feature row per game, and the final ratings."""
    params = params or Params()
    tr = TeamRatings(params)
    if params.continuity_spread:
        factors = continuity_keep_factors(games, params.continuity_spread)
        default = params.season_keep

        def keep_for(key, _src, dest, factors=factors, default=default):
            return factors.get((str(key), int(dest)), default)

        # Team ratings regress with the roster. The quarterback book does not:
        # a new starter brings his own rating, already kept at qb_season_keep.
        for book in (tr.cast, tr.dpass, tr.orun, tr.drun, tr.st, tr.pts):
            book.keep_for = keep_for
    tg = {(r.game_id, r.team): r._asdict() for r in team_games.itertuples(index=False)}
    games = games.sort_values(["season", "week", "gameday", "game_id"])
    rows = []
    for (season, week), block in games.groupby(["season", "week"], sort=True):
        wi = week_index(int(season), int(week))
        pending = []
        for g in block.itertuples(index=False):
            neutral = str(g.location) == "Neutral"
            h = tr.snapshot(g.home_team, g.home_qb_id if isinstance(g.home_qb_id, str) else None, season, wi)
            a = tr.snapshot(g.away_team, g.away_qb_id if isinstance(g.away_qb_id, str) else None, season, wi)
            # pass_def / run_def are EPA allowed (update_game adds them with sign +1),
            # so a side's expected EPA is its offense plus the opposing defense.
            feat = {
                "game_id": g.game_id, "season": int(season), "week": int(week),
                "home_team": g.home_team, "away_team": g.away_team,
                "home": 0.0 if neutral else 1.0,
                "f_pass": (h["pass_off"] + a["pass_def"]) - (a["pass_off"] + h["pass_def"]),
                "f_run": (h["run_off"] + a["run_def"]) - (a["run_off"] + h["run_def"]),
                "f_pass_sum": (h["pass_off"] + a["pass_def"]) + (a["pass_off"] + h["pass_def"]),
                "f_run_sum": (h["run_off"] + a["run_def"]) + (a["run_off"] + h["run_def"]),
                "f_qb": h["qb"] - a["qb"],
                "f_st": h["st"] - a["st"],
                "f_pts": h["pts"] - a["pts"] + (0.0 if neutral else tr.hfa_pts),
                "f_rest": float((g.home_rest or 7) - (g.away_rest or 7)) if not pd.isna(g.home_rest) else 0.0,
                "div": float(g.div_game or 0),
                "dome": 1.0 if str(g.roof) in ("dome", "closed") else 0.0,
                "wind": 0.0 if str(g.roof) in ("dome", "closed") or pd.isna(g.wind) else float(g.wind),
                "temp": 60.0 if str(g.roof) in ("dome", "closed") or pd.isna(g.temp) else float(g.temp),
                "spread_line": g.spread_line, "total_line": g.total_line,
                "home_ml": g.home_moneyline, "away_ml": g.away_moneyline,
                "result": g.result, "total": g.total,
                "home_score": g.home_score, "away_score": g.away_score,
            }
            rows.append(feat)
            if pd.notna(g.result):
                hs, as_ = tg.get((g.game_id, g.home_team)), tg.get((g.game_id, g.away_team))
                if hs and as_:
                    pending.append((g._asdict(), hs, as_, neutral))
        # Update only after the whole week is predicted (no same-week leakage).
        for row, hs, as_, neutral in pending:
            tr.update_game(row, hs, as_, int(season), wi, neutral)
    return pd.DataFrame(rows), tr


def no_vig_home(home_ml, away_ml):
    def implied(ml):
        return 100 / (ml + 100) if ml > 0 else -ml / (-ml + 100)
    if pd.isna(home_ml) or pd.isna(away_ml):
        return math.nan
    h, a = implied(home_ml), implied(away_ml)
    return h / (h + a)
