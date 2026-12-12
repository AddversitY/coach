"""Download free nflverse files, fit the Coach's Line, and write JSON.

No Odds API key and no Odds API request. Closing spreads and totals come
from the nflverse schedule file. Play-by-play supplies EPA, success rate,
turnover rate, and explosive-play rate. Injury reports, when the file is
there, are only a count of players listed Out.

Run from the repository root:

    python model/train.py
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from build_features import (
    attach_longitudes,
    contexts_for,
    load_outs as load_out_players,
    load_quarterbacks,
    load_snaps,
    upcoming_forecasts,
    weather_counts,
    weather_rows,
    _lookup,
)
from nfl_model import (
    HALF_LIFE_DAYS,
    LOGISTIC_C,
    MIN_EXPECTED_VALUE,
    PRIOR_PLAYS,
    SPREAD_EDGE_POINTS,
    TEAM_NAMES,
    TOTAL_EDGE_POINTS,
    OffenseLine,
    ScheduleGame,
    TeamGame,
    build_rated_games,
    canon_team,
    current_ratings,
    nflverse_home_spread,
    plain_english,
    walk_forward,
)
from nfl_model_v2 import (
    ADOPTION_MIN_GAMES,
    BACKUP_EPA,
    MARGIN_CAP,
    MARGIN_SIGMA,
    TOTAL_CAP,
    TOTAL_SIGMA,
    LiveQb,
    assemble_v2,
    v2_plain,
    walk_forward_v2,
)
from gate_math import MIN_SEASON, SIGNAL_BETS, TEST_SEASONS, decide_signal, season_scores_json
from paired_scores import distinct_pairs, paired_report, release_evidence, report_json
from weather import historical_weather

ROOT = Path(__file__).resolve().parents[1]
CACHE = Path(__file__).resolve().parent / ".cache"
OUTPUT = ROOT / "assets" / "nfl-model.json"
FIRST_SEASON = 2014
USER_AGENT = "odds-edge-coach-model"


def download(url: str, dest: Path, *, force: bool = False) -> bool:
    if not force and dest.exists() and dest.stat().st_size > 0:
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    temporary = dest.with_suffix(dest.suffix + ".part")
    attempts = 4
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=180) as response, temporary.open("wb") as handle:
                while True:
                    chunk = response.read(1024 * 256)
                    if not chunk:
                        break
                    handle.write(chunk)
            break
        except urllib.error.HTTPError as error:
            if error.code == 404:
                if temporary.exists():
                    temporary.unlink()
                return False
            # GitHub release links sometimes answer 618 (expired link) or 5xx
            # for a moment. Try again before failing the weekly refresh.
            if attempt == attempts - 1:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == attempts - 1:
                raise
        time.sleep(2 ** attempt * 3)
    temporary.replace(dest)
    return True


def _number(value) -> float | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    if text == "" or text.lower() == "nan":
        return None
    return float(text)


def load_schedule() -> pd.DataFrame:
    path = CACHE / "games.csv"
    available = download(
        "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv",
        path,
        force=True,
    )
    if not available:
        raise SystemExit("Schedule source missing; keeping the published report.")
    frame = pd.read_csv(path, low_memory=False)
    frame["season"] = frame["season"].astype(int)
    frame["week"] = frame["week"].astype(int)
    frame["home"] = frame["home_team"].map(canon_team)
    frame["away"] = frame["away_team"].map(canon_team)
    frame["played_on"] = pd.to_datetime(frame["gameday"]).dt.date
    return frame


def load_offense(seasons: list[int]) -> pd.DataFrame:
    frames = []
    columns = [
        "game_id",
        "season",
        "week",
        "season_type",
        "play_type",
        "posteam",
        "epa",
        "success",
        "yards_gained",
        "interception",
        "fumble_lost",
        "qb_kneel",
        "qb_spike",
    ]
    for season in seasons:
        path = CACHE / f"play_by_play_{season}.parquet"
        url = (
            "https://github.com/nflverse/nflverse-data/releases/download/pbp/"
            f"play_by_play_{season}.parquet"
        )
        if not download(url, path, force=season == max(seasons)):
            raise SystemExit(f"Play-by-play source missing for {season}; keeping the published report.")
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
    if not frames:
        raise SystemExit("No play-by-play files could be read.")
    return pd.concat(frames, ignore_index=True)


def load_outs(seasons: list[int]) -> pd.DataFrame:
    frames = []
    for season in seasons:
        path = CACHE / f"injuries_{season}.csv"
        url = (
            "https://github.com/nflverse/nflverse-data/releases/download/injuries/"
            f"injuries_{season}.csv"
        )
        if not download(url, path, force=season == max(seasons)):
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


def _rest(value) -> float:
    number = _number(value)
    # A blank rest day is treated as a normal week. Week 1 is usually filled in.
    return 7.0 if number is None else number


def assemble(schedule: pd.DataFrame, offense: pd.DataFrame, outs: pd.DataFrame):
    offense = offense[offense["plays"] >= 10]
    rates = {}
    for row in offense.itertuples(index=False):
        plays = int(row.plays)
        rates[(row.game_id, row.team)] = OffenseLine(
            plays=plays,
            epa=float(row.epa_sum) / plays,
            success=float(row.success_sum) / plays,
            explosive=float(row.explosive_sum) / plays,
            turnover=float(row.turnover_sum) / plays,
        )
    out_lookup = {}
    for row in outs.itertuples(index=False):
        out_lookup[(int(row.season), int(row.week), row.team, str(row.game_type))] = float(
            row.players_out
        )
    kept = schedule[schedule["season"] >= FIRST_SEASON].copy()
    kept = kept[kept["game_type"].isin(["REG", "WC", "DIV", "CON", "SB"])]
    team_games: list[TeamGame] = []
    games: list[ScheduleGame] = []
    for row in kept.itertuples(index=False):
        home_off = rates.get((row.game_id, row.home))
        away_off = rates.get((row.game_id, row.away))
        if home_off is None or away_off is None:
            continue
        kind = "REG" if row.game_type == "REG" else str(row.game_type)
        home_out = out_lookup.get((int(row.season), int(row.week), row.home, kind), 0.0)
        away_out = out_lookup.get((int(row.season), int(row.week), row.away, kind), 0.0)
        if kind != "REG":
            # Playoff reports use the playoff label when it exists, otherwise 0.
            home_out = out_lookup.get(
                (int(row.season), int(row.week), row.home, kind),
                out_lookup.get((int(row.season), int(row.week), row.home, "POST"), 0.0),
            )
            away_out = out_lookup.get(
                (int(row.season), int(row.week), row.away, kind),
                out_lookup.get((int(row.season), int(row.week), row.away, "POST"), 0.0),
            )
        home_score = _number(row.home_score)
        away_score = _number(row.away_score)
        raw_spread = _number(row.spread_line)
        played_on = row.played_on
        if not isinstance(played_on, date):
            played_on = pd.Timestamp(played_on).date()
        game = ScheduleGame(
            season=int(row.season),
            week=int(row.week),
            played_on=played_on,
            game_id=str(row.game_id),
            home=row.home,
            away=row.away,
            home_score=home_score,
            away_score=away_score,
            spread_line=None if raw_spread is None else nflverse_home_spread(raw_spread),
            total_line=_number(row.total_line),
            home_rest=_rest(row.home_rest),
            away_rest=_rest(row.away_rest),
            regular=row.game_type == "REG",
            home_out=home_out,
            away_out=away_out,
        )
        if home_score is None or away_score is None:
            continue
        games.append(game)
        team_games.append(
            TeamGame(
                season=game.season,
                week=game.week,
                played_on=played_on,
                game_id=game.game_id,
                team=game.home,
                off=home_off,
                defense=away_off,
            )
        )
        team_games.append(
            TeamGame(
                season=game.season,
                week=game.week,
                played_on=played_on,
                game_id=game.game_id,
                team=game.away,
                off=away_off,
                defense=home_off,
            )
        )
    return team_games, games


def _round(value: float, places: int = 6) -> float:
    return float(round(float(value), places))


def _fit_json(fit) -> dict | None:
    if fit is None:
        return None
    return {
        "features": list(fit.names),
        "mean": [_round(value) for value in fit.mean],
        "scale": [_round(value) for value in fit.scale],
        "coefficients": [_round(value) for value in fit.coefficients],
        "intercept": _round(fit.intercept),
    }


def _score_json(score) -> dict:
    return {
        "games": score.games,
        "decided": score.decided,
        "wins": score.wins,
        "losses": score.losses,
        "pushes": score.pushes,
        "hitRate": None if score.hit_rate is None else _round(score.hit_rate),
        "roi": None if score.roi is None else _round(score.roi),
    }


def upcoming_outs(schedule: pd.DataFrame, outs: pd.DataFrame) -> dict[str, float]:
    future = schedule[
        (schedule["season"] >= FIRST_SEASON)
        & (schedule["home_score"].isna())
        & (schedule["game_type"] == "REG")
    ]
    if future.empty or outs.empty:
        return {}
    season = int(future["season"].min())
    week = int(future.loc[future["season"] == season, "week"].min())
    slate = outs[(outs["season"] == season) & (outs["week"] == week) & (outs["game_type"] == "REG")]
    return {row.team: float(row.players_out) for row in slate.itertuples(index=False)}


def signal_flags(evidence: dict | None = None) -> dict:
    """``hasEdge`` and ``differsHelped`` for the published report.

    Each flag is on only when gate_math.decide_signal promotes it: at least
    SIGNAL_BETS scored bets that beat the close, with the low end of the
    closing-line-value range above zero. ``evidence`` maps a flag name to
    ``{"scoredBets": int, "clvLow": float}``. Hit rates and returns at -110 are
    never read. The nflverse history has only the closing number, so training
    has no such evidence and passes None: both flags stay off.
    """
    evidence = evidence or {}
    flags = {}
    for name in ("hasEdge", "differsHelped"):
        item = evidence.get(name) or {}
        flags[name] = (
            decide_signal(item.get("scoredBets"), item.get("clvLow"), SIGNAL_BETS) == "promoted"
        )
    return flags


def build_document(team_games, schedule_frame, outs, result, as_of: date) -> dict:
    ratings = current_ratings(team_games, as_of)
    out_counts = upcoming_outs(schedule_frame, outs)
    league_off = sum(rating.off_epa for rating in ratings.values()) / len(ratings)
    league_def = sum(rating.def_epa for rating in ratings.values()) / len(ratings)
    teams = []
    for abbreviation, rating in ratings.items():
        name = TEAM_NAMES.get(abbreviation)
        if name is None:
            continue
        offense_points = result.final_margin_scale * (rating.off_epa - league_off)
        defense_points = result.final_margin_scale * (league_def - rating.def_epa)
        teams.append(
            {
                "abbr": abbreviation,
                "name": name,
                "offEpa": _round(rating.off_epa),
                "defEpa": _round(rating.def_epa),
                "netEpa": _round(rating.net_epa),
                "strengthPoints": _round(result.final_margin_scale * rating.net_epa),
                "offensePoints": _round(offense_points),
                "defensePoints": _round(defense_points),
                "successRate": _round(rating.success),
                "explosiveRate": _round(rating.explosive),
                "turnoverRate": _round(rating.turnover),
                "formEpa": _round(rating.form_epa),
                "playersOut": int(out_counts.get(abbreviation, 0)),
                "lastGame": None if rating.last_game is None else rating.last_game.isoformat(),
                "samplePlays": _round(rating.sample_plays, 1),
            }
        )
    teams.sort(key=lambda team: team["strengthPoints"], reverse=True)
    for rank, team in enumerate(teams, start=1):
        team["rank"] = rank
    summary = plain_english(result)
    has_edge = signal_flags()["hasEdge"]
    favorite_rate = (
        None
        if result.favorite_decided == 0
        else _round(result.favorite_wins / result.favorite_decided)
    )
    home_rate = (
        None if result.home_decided == 0 else _round(result.home_wins / result.home_decided)
    )
    played = [game.played_on for game in team_games]
    through = max(played).isoformat() if played else None
    return {
        "version": 1,
        "generatedAt": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source": {
            "name": "nflverse",
            "license": "CC BY 4.0",
            "url": "https://github.com/nflverse/nflverse-data",
            "licenseUrl": "https://creativecommons.org/licenses/by/4.0/",
            "licenseFile": "assets/NFLVERSE-LICENSE.md",
            "changes": (
                "Play-by-play was summed into team rates for each game. "
                "Those rates were turned into team strength and the Coach's Line. "
                "Odds Edge is not affiliated with nflverse."
            ),
        },
        "asOf": through,
        "settings": {
            "spreadEdgePoints": SPREAD_EDGE_POINTS,
            "totalEdgePoints": TOTAL_EDGE_POINTS,
            "minExpectedValue": MIN_EXPECTED_VALUE,
            "halfLifeDays": HALF_LIFE_DAYS,
            "priorPlays": PRIOR_PLAYS,
            "logisticC": LOGISTIC_C,
        },
        "projection": {
            "marginScale": _round(result.final_margin_scale),
            "homeFieldAdvantage": _round(result.final_home_field),
            "totalIntercept": _round(result.final_total_intercept),
            "totalScale": _round(result.final_total_scale),
            "leagueOffEpa": _round(league_off),
            "leagueDefEpa": _round(league_def),
        },
        "coverModel": _fit_json(result.final_cover),
        "totalModel": _fit_json(result.final_total),
        "teams": teams,
        "backtest": {
            "method": (
                "Walk-forward by week. Each week is scored by a model trained only on "
                "earlier weeks. Same-week games are not used. The split is not random."
            ),
            "seasons": result.seasons,
            "games": result.primary.games,
            "decided": result.primary.decided,
            "wins": result.primary.wins,
            "losses": result.primary.losses,
            "pushes": result.primary.pushes,
            "hitRate": None if result.primary.hit_rate is None else _round(result.primary.hit_rate),
            "roi": None if result.primary.roi is None else _round(result.primary.roi),
            "brier": None if result.brier is None else _round(result.brier),
            "logLoss": None if result.log_loss is None else _round(result.log_loss),
            "calibration": [
                {
                    "from": _round(bin_["from"], 2),
                    "to": _round(bin_["to"], 2),
                    "games": int(bin_["games"]),
                    "predicted": _round(bin_["predicted"]),
                    "actual": _round(bin_["actual"]),
                }
                for bin_ in result.calibration
            ],
            "clvBeatRate": None if result.clv_beat_rate is None else _round(result.clv_beat_rate),
            "clvGames": result.clv_games,
            "meanModelError": None
            if result.mean_model_error is None
            else _round(result.mean_model_error),
            "meanMarketError": None
            if result.mean_market_error is None
            else _round(result.mean_market_error),
            "favoriteHitRate": favorite_rate,
            "homeHitRate": home_rate,
            "flagged": {
                **_score_json(result.flagged),
                "rule": (
                    f"Games where our number and the closing number differed by "
                    f"{SPREAD_EDGE_POINTS:.1f} points or more. A comparison, not a pick."
                ),
            },
            "totals": _score_json(result.overs),
            "hasEdge": has_edge,
            "plainEnglish": summary,
        },
    }


def validate(document: dict) -> None:
    players = document.get("v2", {}).get("players", [])
    if not 200 < len(players) < 2500:
        raise SystemExit(f"Expected a complete player list, found {len(players)}. Keeping the published report.")
    backtest = document["backtest"]
    if backtest["decided"] < 500:
        raise SystemExit(f"Backtest scored only {backtest['decided']} games. The download looks short.")
    hit = backtest["hitRate"]
    if hit is None or hit < 0.35 or hit > 0.65:
        raise SystemExit(
            f"ATS hit rate {hit} is outside 35–65%. That usually means a sign error, not a real result."
        )
    favorite = backtest.get("favoriteHitRate")
    if favorite is None or favorite < 0.45 or favorite > 0.55:
        raise SystemExit(
            f"Favorites covered {favorite} of games. A real closing line is near one half. "
            "The spread sign is probably backwards."
        )
    if len(document["teams"]) != 32:
        raise SystemExit(f"Expected 32 teams, found {len(document['teams'])}.")
    if document["coverModel"] is None or document["totalModel"] is None:
        raise SystemExit("The logistic models did not fit.")
    home_field = document["projection"]["homeFieldAdvantage"]
    print(f"Home field advantage fit at {home_field:.2f} points.")


def _qb_json(qb: LiveQb | None) -> dict | None:
    if qb is None:
        return None
    return {
        "id": qb.player_id,
        "name": qb.name,
        "epa": _round(qb.epa),
        "dropbacks": _round(qb.dropbacks, 1),
    }


def _planned_qb(
    info: dict,
    usual: LiveQb | None,
    replacements: list[LiveQb],
    known: dict[str, LiveQb],
) -> LiveQb | None:
    starter_id = info["home_qb_id"] if info["side"] == "home" else info["away_qb_id"]
    starter_name = info["home_qb_name"] if info["side"] == "home" else info["away_qb_name"]
    if not starter_id:
        return usual
    if usual is not None and starter_id == usual.player_id:
        return usual
    for qb in replacements:
        if qb.player_id == starter_id:
            return qb
    found = known.get(starter_id)
    if found is not None:
        return LiveQb(
            found.player_id,
            starter_name or found.name,
            found.epa,
            found.dropbacks,
        )
    return LiveQb(starter_id, starter_name or starter_id, BACKUP_EPA, 0.0)


def _gated_features() -> dict:
    from production_features import publication_block

    return publication_block()


def _required_slate(schedule, forecasts, snaps, outs, live) -> dict:
    """Injury, rest, and weather for the next slate. A gap is marked unavailable."""
    from required_inputs import injury_weeks_in_file, rest_days, slate_from_parts, team_injury_points, travel_zones
    from weather import STADIUMS, open_roof
    from nfl_model_v2 import names_match

    frame = schedule[(schedule["game_type"] == "REG") & schedule["home_score"].isna()]
    if frame.empty:
        return slate_from_parts([])
    season = int(frame["season"].min())
    week = int(frame.loc[frame["season"] == season, "week"].min())
    slate = frame[(frame["season"] == season) & (frame["week"] == week)]
    last_played: dict[str, date] = {}
    played = schedule[schedule["home_score"].notna()]
    for row in played.itertuples(index=False):
        played_on = row.played_on if isinstance(row.played_on, date) else pd.Timestamp(row.gameday).date()
        for team in (canon_team(str(row.home_team)), canon_team(str(row.away_team))):
            previous = last_played.get(team)
            if previous is None or played_on > previous:
                last_played[team] = played_on
    weeks = injury_weeks_in_file(CACHE / f"injuries_{season}.csv")
    report_ready = weeks is not None and week in weeks
    snap_rows = [
        {
            "season": snap.season,
            "week": snap.week,
            "team": snap.team,
            "name": snap.name,
            "position": snap.position,
            "share": snap.snap_share,
        }
        for snap in snaps
    ]
    out_rows = [
        {
            "season": out.season,
            "week": out.week,
            "team": out.team,
            "name": out.name,
            "position": out.position,
        }
        for out in outs
    ]
    forecasts_by_pair = {(item.get("home"), item.get("away")): item for item in forecasts}
    games = []
    for row in slate.itertuples(index=False):
        home = canon_team(str(row.home_team))
        away = canon_team(str(row.away_team))
        played_on = row.played_on if isinstance(row.played_on, date) else pd.Timestamp(row.gameday).date()
        forecast = forecasts_by_pair.get((home, away))
        stadium = "" if pd.isna(getattr(row, "stadium", None)) else str(row.stadium)
        point = STADIUMS.get(stadium)
        game_lon = None if point is None else point[1]
        if forecast and forecast.get("longitude") is not None:
            game_lon = forecast["longitude"]
        away_team = live.teams.get(away)
        zones = travel_zones(game_lon, None if away_team is None else away_team.home_lon)
        home_points = away_points = None
        home_qb = away_qb = None
        if report_ready:
            home_points = team_injury_points(
                snap_rows,
                [out for out in out_rows if out["team"] == home and out["season"] == season and out["week"] == week],
                home,
                season,
                week,
            )
            away_points = team_injury_points(
                snap_rows,
                [out for out in out_rows if out["team"] == away and out["season"] == season and out["week"] == week],
                away,
                season,
                week,
            )
            home_qb = _qb_out(live, home, out_rows, season, week, names_match)
            away_qb = _qb_out(live, away, out_rows, season, week, names_match)
        roof = "" if pd.isna(getattr(row, "roof", None)) else str(row.roof)
        if forecast and open_roof(roof):
            wind, temp, precip, source = forecast.get("windMph"), forecast.get("tempF"), forecast.get("precipMm"), forecast.get("source")
        else:
            wind = temp = precip = source = None
        games.append(
            {
                "game_id": str(row.game_id),
                "home": home,
                "away": away,
                "roof": roof,
                "wind": wind,
                "temp": temp,
                "precip": precip,
                "weather_source": source,
                "home_days": rest_days(_number(row.home_rest), last_played.get(home), played_on),
                "away_days": rest_days(_number(row.away_rest), last_played.get(away), played_on),
                "zones": zones,
                "report_ready": report_ready,
                "home_points": home_points,
                "away_points": away_points,
                "home_qb_out": home_qb,
                "away_qb_out": away_qb,
            }
        )
    return slate_from_parts(games)


def _qb_out(live, team: str, outs, season: int, week: int, names_match) -> float | None:
    side = live.teams.get(team)
    usual = None if side is None else side.usual
    if usual is None or not usual.name:
        return None
    listed = [
        out["name"]
        for out in outs
        if out["team"] == team and out["season"] == season and out["week"] == week
    ]
    return 1.0 if any(names_match(usual.name, name) for name in listed) else 0.0


def version_two(schedule, games, v1, incumbent_v2: bool) -> dict:
    """Fit version 2 on the same completed games and describe the next week.

    ``incumbent_v2`` is what the published report serves now, from
    ``incumbent_version``. It has to be read, never assumed.
    """
    print("Building version 2 features...", flush=True)
    seasons = list(range(FIRST_SEASON, int(schedule["season"].max()) + 1))
    snaps = acquire_snaps(seasons)
    extra = _lookup(schedule)
    kept = {game.game_id for game in games}
    print("Reading historical weather...", flush=True)
    weather = historical_weather(weather_rows(extra, kept), CACHE / "weather")
    counts = weather_counts(weather)
    print("Weather", counts, flush=True)
    contexts = attach_longitudes(contexts_for(games, extra, weather), extra, CACHE / "weather")
    quarterbacks = load_quarterbacks(CACHE, seasons)
    detailed_outs = load_out_players(CACHE, seasons)
    built, live = assemble_v2(contexts, quarterbacks, snaps, detailed_outs)
    print(f"Version 2 rows: {len(built)}. Walking forward...", flush=True)
    result = walk_forward_v2(built)
    if result.primary.games < ADOPTION_MIN_GAMES:
        raise SystemExit(
            f"Version 2 scored only {result.primary.games} games. The feature build looks short."
        )
    v1_seasons = season_scores_json(v1.season_scores)
    v2_seasons = season_scores_json(result.season_scores)
    adopted, paired, release = choose_version(v1, result, incumbent_v2=incumbent_v2)
    print_paired(paired, release)
    flags = signal_flags()
    helped = flags["differsHelped"]
    edge = flags["hasEdge"]
    future = [
        info
        for info in extra.values()
        if info["home_score"] is None and info["game_type"] == "REG"
    ]
    planned: dict[str, dict] = {}
    if future:
        season = min(info["season"] for info in future)
        week = min(info["week"] for info in future if info["season"] == season)
        for info in future:
            if info["season"] != season or info["week"] != week:
                continue
            for side, team in (("home", info["home"]), ("away", info["away"])):
                planned[team] = {**info, "side": side}
    teams = {}
    for abbr, team in live.teams.items():
        if abbr not in TEAM_NAMES:
            continue
        usual = team.usual
        plan_info = planned.get(abbr)
        plan = (
            _planned_qb(plan_info, usual, team.replacements, live.known_qbs)
            if plan_info
            else usual
        )
        teams[abbr] = {
            "homeLon": None if team.home_lon is None else _round(team.home_lon, 4),
            "usualQb": _qb_json(usual),
            "plannedQb": _qb_json(plan),
            "replacements": [_qb_json(qb) for qb in team.replacements if qb is not None],
        }
    players = [
        {
            "team": player.team,
            "name": player.name,
            "position": player.position,
            "points": _round(player.points, 3),
        }
        for player in live.players
        if player.team in TEAM_NAMES
    ]
    print("Reading forecasts...", flush=True)
    forecasts = upcoming_forecasts(extra, CACHE / "weather")
    required = _required_slate(schedule, forecasts, snaps, detailed_outs, live)
    scales = result.scales
    summary = v2_plain(result, adopted, release)
    block = {
        "adopted": adopted,
        "hasEdge": edge,
        "differsHelped": helped,
        "sigma": MARGIN_SIGMA,
        "totalSigma": TOTAL_SIGMA,
        "marginCap": MARGIN_CAP,
        "totalCap": TOTAL_CAP,
        "scales": {
            "qb": _round(scales.qb),
            "injury": _round(scales.injury),
            "rest": _round(scales.rest),
            "travel": _round(scales.travel),
            "weather": _round(scales.weather),
            "injuryTotal": _round(scales.injury_total),
            "qbTotal": _round(scales.qb_total),
        },
        "coverCalibration": {
            "intercept": _round(result.cover_platt[0]),
            "slope": _round(result.cover_platt[1]),
        },
        "totalCalibration": {
            "intercept": _round(result.total_platt[0]),
            "slope": _round(result.total_platt[1]),
        },
        "weather": {
            "backtest": "Open-Meteo archive, kickoff hour, Eastern time",
            "forecast": "National Weather Service, then Open-Meteo",
            "archiveGames": counts.get("open-meteo-archive", 0),
            "fallbackGames": counts.get("nflverse-fallback", 0),
            "missingGames": counts.get("missing", 0),
            "attribution": "Historical and forecast weather from Open-Meteo.com. US forecasts from the National Weather Service.",
        },
        "backtest": {
            "method": (
                "Walk-forward by week. The line starts at the closing number. "
                "Scales and the recalibration use only earlier weeks. Same-week games are not used."
            ),
            "seasons": result.seasons,
            "games": result.primary.games,
            "decided": result.primary.decided,
            "wins": result.primary.wins,
            "losses": result.primary.losses,
            "pushes": result.primary.pushes,
            "hitRate": None if result.primary.hit_rate is None else _round(result.primary.hit_rate),
            "roi": None if result.primary.roi is None else _round(result.primary.roi),
            "brier": None if result.brier is None else _round(result.brier),
            "logLoss": None if result.log_loss is None else _round(result.log_loss),
            "calibration": [
                {
                    "from": _round(bin_["from"], 2),
                    "to": _round(bin_["to"], 2),
                    "games": int(bin_["games"]),
                    "predicted": _round(bin_["predicted"]),
                    "actual": _round(bin_["actual"]),
                }
                for bin_ in result.calibration
            ],
            "clvBeatRate": None if result.clv_beat_rate is None else _round(result.clv_beat_rate),
            "clvGames": result.clv_games,
            "meanModelError": None
            if result.mean_model_error is None
            else _round(result.mean_model_error),
            "meanMarketError": None
            if result.mean_market_error is None
            else _round(result.mean_market_error),
            "favoriteHitRate": None,
            "homeHitRate": None,
            "flagged": {
                **_score_json(result.flagged),
                "rule": (
                    "The side version 2 liked, only when its number and the close "
                    f"differed by {SPREAD_EDGE_POINTS:.1f} points or more."
                ),
            },
            "totals": _score_json(result.overs),
            "hasEdge": edge,
            "plainEnglish": summary,
        },
        "walkForward": walk_forward_block(
            result, v1_seasons, v2_seasons, paired=paired, release=release
        ),
        "teams": teams,
        "players": players,
        "forecasts": forecasts,
        "gatedFeatures": _gated_features(),
        "requiredInputs": required,
    }
    print(
        "v2 games",
        result.primary.games,
        "hit",
        block["backtest"]["hitRate"],
        "roi",
        block["backtest"]["roi"],
        "brier",
        block["backtest"]["brier"],
        "logLoss",
        block["backtest"]["logLoss"],
        "closer",
        block["backtest"]["clvBeatRate"],
        "adopted",
        adopted,
        "edge",
        edge,
        "differs",
        helped,
    )
    print(summary)
    return block


def published_v2_adopted(path: Path = OUTPUT) -> bool | None:
    """Whether the committed report serves version 2 (the incumbent).

    True or False only when the report says so with a real boolean at
    ``v2.adopted``. A missing, unreadable or malformed report gives None:
    the incumbent is unknown, and it is never assumed to be version 1.
    """
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict):
        return None
    block = document.get("v2")
    if not isinstance(block, dict):
        return None
    adopted = block.get("adopted")
    return adopted if isinstance(adopted, bool) else None


def incumbent_version(path: Path = OUTPUT) -> bool:
    """The published version, or stop before anything is built or written.

    Defaulting to version 1 here could replace a published version 2 while the
    report says no switch happened, so an unknown incumbent blocks publication.
    """
    incumbent = published_v2_adopted(path)
    if incumbent is None:
        raise SystemExit(
            f"Cannot read which version {path} serves on the game cards "
            "(missing, unreadable, or no true/false v2.adopted). Keeping the published report."
        )
    return incumbent


def choose_version(v1, v2, incumbent_v2: bool) -> tuple[bool, dict, dict]:
    """(adopted, paired report, release evidence) for the game cards.

    Only the paired games are read: identical decided games, scored without
    rounding. Season scores built from different games play no part. Release
    evidence is unavailable while the paired scores are retrospective, so the
    incumbent stays and the paired numbers are reported alongside.
    """
    if not isinstance(incumbent_v2, bool):
        raise TypeError("incumbent_v2 must be read from the published report as True or False")
    paired = paired_report(v1.game_predictions, v2.game_predictions)
    release = release_evidence(paired, incumbent_v2)
    switch = release["passes"] is True
    adopted = (not incumbent_v2) if switch else incumbent_v2
    return adopted, paired, {**release, "switched": switch}


def print_paired(report: dict, release: dict | None = None) -> None:
    """Game-by-game v1 against v2 in the log. A comparison, not a pick."""
    print(report.get("label", "Retrospective comparison, not release evidence."))
    for market, block in report["markets"].items():
        for season, scores in block["seasons"].items():
            counts = (
                f"pushes {scores['pushes']} unmatched {scores['unmatched']} "
                f"excluded {scores['excluded']}"
            )
            if scores.get("status") != "scored":
                print(
                    f"Paired {market} {season}: unavailable (brier, logLoss), "
                    f"n 0 {counts}"
                )
                continue
            se = scores["standardError"]
            print(
                f"Paired {market} {season}: n {scores['n']} {counts} "
                f"brier v1 {scores['main']['brier']:.6f} v2 {scores['candidate']['brier']:.6f} "
                f"diff {scores['difference']['brier']:+.6f} se {_se_text(se['brier'])} "
                f"logLoss v1 {scores['main']['logLoss']:.6f} v2 {scores['candidate']['logLoss']:.6f} "
                f"diff {scores['difference']['logLoss']:+.6f} se {_se_text(se['logLoss'])}"
            )
    print(
        "Paired unmatched",
        len(report["unmatched"]),
        "excluded pairs",
        distinct_pairs(report["excluded"]),
        "pushes",
        report["pushes"],
    )
    if release is not None:
        markets = ", ".join(
            f"{market} {_better_text(info)}"
            for market, info in ((release.get("retrospective") or {}).get("markets") or {}).items()
        )
        print(
            f"Retrospective paired result ({release['challenger']} against "
            f"{release['incumbent']}, not a release pass): {markets or 'unavailable'}"
        )
        print(
            f"Release evidence: {release['status']}. {release['reason']} "
            f"Switched: {release.get('switched', False)}"
        )


def _better_text(info: dict) -> str:
    value = info.get("challengerBetter")
    if value is None:
        reason = info.get("reason")
        return f"unavailable ({reason})" if reason else "unavailable"
    return "better in each season" if value else "not better in each season"


def _se_text(value) -> str:
    return "unavailable" if value is None else f"{value:.6f}"


def walk_forward_block(
    result,
    v1_seasons: dict,
    v2_seasons: dict,
    keep_seasons: int = 2,
    paired: dict | None = None,
    release: dict | None = None,
) -> dict:
    """The weights each recent week was graded with, for the accuracy scorecard.

    Every fold was fit only on weeks up to ``trainedThrough``, so the
    scorecard can grade a game with the newest fold that ended before that
    game's week. The last fold is the published fit. Only folds for the
    newest ``keep_seasons`` test seasons are kept to hold the file size down;
    each test week has its own fold, so Week 1 needs nothing older.
    """
    folds = list(result.fold_params)
    newest = max((fold["season"] for fold in folds if fold["season"] is not None), default=None)
    floor = None if newest is None else newest - keep_seasons + 1
    kept = [
        {
            **fold,
            "scales": {key: _round(value) for key, value in fold["scales"].items()},
            "coverCalibration": {key: _round(value) for key, value in fold["coverCalibration"].items()},
            "totalCalibration": {key: _round(value) for key, value in fold["totalCalibration"].items()},
        }
        for fold in folds
        # A test week's own fold grades it; the published fit (season None) grades later weeks.
        if floor is None or fold["season"] is None or fold["season"] >= floor
    ]
    def rounded(blocks: dict) -> dict:
        return {
            season: {"n": block["n"], "brier": _round(block["brier"]), "logLoss": _round(block["logLoss"])}
            for season, block in blocks.items()
        }
    block = {
        "method": (
            "Week-based walk-forward. Each fold's scales and recalibration were fit only on "
            "games up to trainedThrough. Same-week games are never used."
        ),
        "folds": kept,
        "trainedThrough": kept[-1]["trainedThrough"] if kept else None,
        "seasonScores": {"v1": rounded(v1_seasons), "v2": rounded(v2_seasons)},
        "adoptionRule": (
            "A switch between version 1 and version 2 on the game cards needs the new one's "
            "Brier score and log loss to be strictly lower than the current one's in each of "
            f"{', '.join(str(s) for s in TEST_SEASONS)} on its own, on at least {MIN_SEASON} paired "
            "decided games each; a smaller season makes the verdict unavailable, not a loss. "
            "A pooled win does not count. The switch is decided on identical decided games only, paired game by game, "
            "for both the spread and the total, and needs a replay that checks each game's "
            "inputs were known before kickoff. That replay does not exist yet, so the paired "
            "scores are a retrospective comparison, release evidence is unavailable, and the "
            "current version stays."
        ),
    }
    if paired is not None:
        # Differences are v2 minus v1 on the same games. Retrospective, not release evidence.
        block["pairedScores"] = {"main": "v1", "candidate": "v2", **report_json(paired)}
    if release is not None:
        block["releaseEvidence"] = release
    return block


def acquire_snaps(seasons: list[int], cache: Path = CACHE, fetch=download):
    """Acquire required participation inputs; never fit silently without them."""
    for season in seasons:
        path = cache / f"snap_counts_{season}.csv"
        url = (
            "https://github.com/nflverse/nflverse-data/releases/download/snap_counts/"
            f"snap_counts_{season}.csv"
        )
        if not fetch(url, path, force=season == max(seasons)):
            raise SystemExit(f"Snap-count source missing for {season}; keeping the published report.")
    snaps = load_snaps(cache, seasons)
    for season in seasons:
        participants = {(row.team, row.name) for row in snaps if row.season == season}
        if len(participants) <= 200:
            raise SystemExit(f"Incomplete snap counts for {season}: {len(participants)} players.")
    return snaps


def write_document(document: dict, output: Path = OUTPUT) -> None:
    """Validate and serialize before replacing the previous published report."""
    validate(document)
    encoded = json.dumps(document, indent=2, allow_nan=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".part")
    temporary.write_text(encoded, encoding="utf-8")
    temporary.replace(output)


def main() -> None:
    # Read the published version first: if it is unknown, stop before any
    # download, and the published report is left as it is.
    incumbent_v2 = incumbent_version(OUTPUT)
    schedule = load_schedule()
    latest = int(schedule["season"].max())
    seasons = list(range(FIRST_SEASON, latest + 1))
    print(f"Seasons {seasons[0]}–{seasons[-1]}", flush=True)
    offense = load_offense(seasons)
    outs = load_outs(seasons)
    team_games, games = assemble(schedule, offense, outs)
    print(f"Completed games with play-by-play: {len(games)}", flush=True)
    rated = build_rated_games(team_games, games)
    print(f"Rated games: {len(rated)}. Walking forward...", flush=True)
    result = walk_forward(rated)
    document = build_document(team_games, schedule, outs, result, date.today())
    document["v2"] = version_two(schedule, games, result, incumbent_v2)
    document["version"] = 2
    write_document(document, OUTPUT)
    backtest = document["backtest"]
    print("Wrote", OUTPUT)
    print("Seasons", backtest["seasons"])
    print(
        "Games",
        backtest["games"],
        "decided",
        backtest["decided"],
        "hit",
        backtest["hitRate"],
        "roi",
        backtest["roi"],
        "clv",
        backtest["clvBeatRate"],
        "edge",
        backtest["hasEdge"],
    )
    print(backtest["plainEnglish"])


if __name__ == "__main__":
    main()
