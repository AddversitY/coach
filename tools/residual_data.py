"""Build the settled-market table and pre-kickoff columns for the residual search.

Imported by residual_search.main. Numbers come from nflverse and the saved
closes. Nothing in here is a fitted result.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime

import numpy as np
import pandas as pd

import residual_search as rs

NICK = {
    'ARI': 'Cardinals', 'ATL': 'Falcons', 'BAL': 'Ravens', 'BUF': 'Bills', 'CAR': 'Panthers',
    'CHI': 'Bears', 'CIN': 'Bengals', 'CLE': 'Browns', 'DAL': 'Cowboys', 'DEN': 'Broncos',
    'DET': 'Lions', 'GB': 'Packers', 'HOU': 'Texans', 'IND': 'Colts', 'JAX': 'Jaguars',
    'KC': 'Chiefs', 'LA': 'Rams', 'LAC': 'Chargers', 'LV': 'Raiders', 'MIA': 'Dolphins',
    'MIN': 'Vikings', 'NE': 'Patriots', 'NO': 'Saints', 'NYG': 'Giants', 'NYJ': 'Jets',
    'PHI': 'Eagles', 'PIT': 'Steelers', 'SEA': 'Seahawks', 'SF': '49ers', 'TB': 'Buccaneers',
    'TEN': 'Titans', 'WAS': 'Commanders', 'OAK': 'Raiders', 'SD': 'Chargers', 'STL': 'Rams',
}
PYTHAG = 2.37


def _num(value):
    if value is None or value == '':
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(number):
        return None
    return number


def schedule_columns(games):
    """Columns that are on the schedule before kickoff."""
    rows = []
    order = defaultdict(list)
    ordered = games.sort_values(['season', 'week', 'game_id'])
    for row in ordered.itertuples(index=False):
        order[row.home_team].append((row.game_id, False))
        order[row.away_team].append((row.game_id, True))
    streak = {}
    for team, appearances in order.items():
        run = 0
        for game_id, away in appearances:
            streak[(team, game_id)] = run
            run = run + 1 if away else 0
    for row in ordered.itertuples(index=False):
        site = rs.site_of(row.stadium_id, row.stadium, row.home_team, row.location)
        hour = rs.kick_hour(row.gametime if isinstance(row.gametime, str) else None)
        home_city = rs.TEAM_SITE.get(row.home_team, site)
        away_city = rs.TEAM_SITE.get(row.away_team, site)
        home_miles = 0.0 if row.location == 'Home' else rs.miles(home_city, site)
        away_miles = rs.miles(away_city, site)
        home_cross = site[2] - home_city[2]
        away_cross = site[2] - away_city[2]
        home_pen = rs.body_penalty(hour, home_city[2])
        away_pen = rs.body_penalty(hour, away_city[2])
        home_rest = _num(row.home_rest)
        away_rest = _num(row.away_rest)

        def short(rest):
            return rest is not None and 0 < rest <= 6

        def bye(rest):
            return rest is not None and rest >= 13

        dome = 1.0 if isinstance(row.roof, str) and row.roof in rs.INDOOR else 0.0
        if isinstance(row.surface, str) and row.surface:
            turf = 0.0 if row.surface.lower() in rs.GRASS else 1.0
        else:
            turf = np.nan
        altitude = 1.0 if row.home_team == 'DEN' and row.location == 'Home' else 0.0
        early = 1.0 if row.week <= 3 else 0.0
        home_short = 1.0 if short(home_rest) else 0.0
        away_short = 1.0 if short(away_rest) else 0.0
        thu = 1.0 if row.weekday == 'Thursday' else 0.0
        home_thu = 1.0 if thu and short(home_rest) else 0.0
        away_thu = 1.0 if thu and short(away_rest) else 0.0
        home_tz_short = 1.0 if short(home_rest) and abs(home_cross) >= 2 else 0.0
        away_tz_short = 1.0 if short(away_rest) and abs(away_cross) >= 2 else 0.0
        third = 1.0 if streak.get((row.away_team, row.game_id), 0) >= 2 else 0.0
        rows.append({
            'game_id': row.game_id,
            'travel_edge': (away_miles - home_miles) / 1000.0,
            'tz_edge': abs(away_cross) - abs(home_cross),
            'body_edge': None if home_pen is None or away_pen is None else away_pen - home_pen,
            'body_sum': None if home_pen is None or away_pen is None else home_pen + away_pen,
            'rest_diff': None if home_rest is None or away_rest is None else home_rest - away_rest,
            'short_diff': home_short - away_short,
            'bye_diff': (1.0 if bye(home_rest) else 0.0) - (1.0 if bye(away_rest) else 0.0),
            'dome': dome, 'turf': turf, 'altitude_site': altitude, 'divisional': 1.0 if row.div_game == 1 else 0.0,
            'road_in_dome': dome,
            'home_tz_short': home_tz_short, 'away_tz_short': away_tz_short,
            'third_straight_road': third, 'early_week': early,
            'early_x_short': early * (home_short - away_short),
            'thu_short_diff': home_thu - away_thu, 'thu_short_any': max(home_thu, away_thu),
            'tz_short_diff': home_tz_short - away_tz_short,
            'wind_observed': _num(row.wind), 'temp_observed': _num(row.temp),
            'month': int(str(row.gameday)[5:7]) if isinstance(row.gameday, str) and len(str(row.gameday)) >= 7 else np.nan,
            'site_lat': site[0], 'away_lat': away_city[0], 'stadium_id': row.stadium_id,
            'home_short': home_short, 'away_short': away_short,
        })
    return pd.DataFrame(rows)


def motivation_columns(games):
    """Approximate elimination and clinch from wins before this week."""
    out = []
    for season, season_games in games.groupby('season'):
        season_games = season_games.sort_values(['week', 'game_id'])
        teams = set(season_games.home_team) | set(season_games.away_team)
        length = {}
        for team in teams:
            played = ((season_games.home_team == team) | (season_games.away_team == team)).sum()
            length[team] = int(played)
        wins = defaultdict(float)
        played = defaultdict(int)
        for week, week_games in season_games.groupby('week', sort=True):
            flags = {}
            for conf in ('AFC', 'NFC'):
                side = [team for team in teams if rs.conference(team) == conf]
                if not side:
                    continue
                eliminated, clinched = rs.standings_flags(
                    [wins[team] for team in side],
                    [max(length[team] - played[team], 0) for team in side])
                for team, out_flag, in_flag in zip(side, eliminated, clinched):
                    flags[team] = (float(out_flag), float(in_flag))
            for row in week_games.itertuples(index=False):
                home = flags.get(row.home_team, (0.0, 0.0))
                away = flags.get(row.away_team, (0.0, 0.0))
                out.append({'game_id': row.game_id, 'elim_diff': away[0] - home[0], 'clinch_diff': away[1] - home[1]})
            for row in week_games.itertuples(index=False):
                played[row.home_team] += 1
                played[row.away_team] += 1
                if row.home_score > row.away_score:
                    wins[row.home_team] += 1
                elif row.home_score < row.away_score:
                    wins[row.away_team] += 1
                else:
                    wins[row.home_team] += 0.5
                    wins[row.away_team] += 0.5
    return pd.DataFrame(out)


def coach_revenge(games):
    """Head coach facing a team he coached for 16 or more games in an earlier season."""
    counts = defaultdict(lambda: defaultdict(int))
    rows = []
    for season, season_games in games.groupby('season', sort=True):
        for row in season_games.itertuples(index=False):
            home = counts[row.home_coach][row.away_team] >= 16 if isinstance(row.home_coach, str) else False
            away = counts[row.away_coach][row.home_team] >= 16 if isinstance(row.away_coach, str) else False
            rows.append({'game_id': row.game_id, 'coach_former_diff': float(home) - float(away)})
        for row in season_games.itertuples(index=False):
            if isinstance(row.home_coach, str):
                counts[row.home_coach][row.home_team] += 1
            if isinstance(row.away_coach, str):
                counts[row.away_coach][row.away_team] += 1
    return pd.DataFrame(rows)


def _chart_index(depth):
    """team -> list of (date, pos, rank, gsis) sorted by date."""
    index = defaultdict(list)
    for row in depth.sort_values('date').itertuples(index=False):
        index[row.team].append((row.date, row.pos_abb, int(row.pos_rank), row.gsis_id))
    return index


def _latest(entries, date, pos, rank):
    chosen = None
    for item_date, item_pos, item_rank, gsis in entries:
        if item_date >= date:
            break
        if item_pos == pos and item_rank == rank:
            chosen = (item_date, gsis)
    return chosen


def depth_features(games, depth, injuries):
    """Expected quarterback, backup first start, long-snapper and holder changes.

    The expected starter is the depth-chart quarterback published before the
    game date. If that player is Out or Doubtful, the chart's second quarterback
    is used. The player who actually took the snaps is not used.
    """
    index = _chart_index(depth)
    inactive = set()
    for row in injuries.itertuples(index=False):
        if row.report_status in ('Out', 'Doubtful') and isinstance(row.gsis_id, str):
            inactive.add((int(row.season), int(row.week), row.team, row.gsis_id))
    starts = defaultdict(int)
    team_starts = defaultdict(lambda: defaultdict(int))
    rows = []
    ordered = games.sort_values(['season', 'week', 'game_id'])
    previous_date = {}
    for season, season_games in ordered.groupby('season', sort=True):
        for row in season_games.itertuples(index=False):
            game_date = pd.Timestamp(row.gameday)
            record = {'game_id': row.game_id}
            for side, team, opponent in (('home', row.home_team, row.away_team), ('away', row.away_team, row.home_team)):
                entries = index.get(team, [])
                first = _latest(entries, game_date, 'QB', 1)
                second = _latest(entries, game_date, 'QB', 2)
                expected, backup = None, False
                if first and (season, row.week, team, first[1]) not in inactive:
                    expected = first[1]
                elif second and (season, row.week, team, second[1]) not in inactive:
                    expected, backup = second[1], True
                record[f'{side}_qb'] = expected
                record[f'{side}_backup'] = backup
                record[f'{side}_first'] = bool(expected) and starts[expected] == 0 and backup
                record[f'{side}_rookie_id'] = expected
                record[f'{side}_revenge'] = bool(expected) and team_starts[expected][opponent] >= 8
                pk = _latest(entries, game_date, 'PK', 1)
                record[f'{side}_pk'] = pk[1] if pk else None
                changed = []
                for pos in ('LS', 'H'):
                    current = _latest(entries, game_date, pos, 1)
                    prior_date = previous_date.get((team, pos))
                    previous = _latest(entries, prior_date, pos, 1) if prior_date is not None else None
                    if current and previous:
                        changed.append(float(current[1] != previous[1]))
                record[f'{side}_snapper_change'] = float(np.mean(changed)) if changed else np.nan
            rows.append(record)
            for side, team in (('home', row.home_team), ('away', row.away_team)):
                previous_date[(team, 'LS')] = pd.Timestamp(row.gameday)
                previous_date[(team, 'H')] = pd.Timestamp(row.gameday)
                if isinstance(getattr(row, f'{side}_qb_id'), str):
                    starts[getattr(row, f'{side}_qb_id')] += 1
        for row in season_games.itertuples(index=False):
            for side, team in (('home', row.home_team), ('away', row.away_team)):
                qb = getattr(row, f'{side}_qb_id')
                if isinstance(qb, str):
                    team_starts[qb][team] += 1
    frame = pd.DataFrame(rows)
    frame['backup_first_diff'] = frame.home_first.astype(float) - frame.away_first.astype(float)
    frame['qb_former_diff'] = frame.home_revenge.astype(float) - frame.away_revenge.astype(float)
    frame['snapper_change_diff'] = frame.away_snapper_change - frame.home_snapper_change
    frame['snapper_change_any'] = ((frame.home_snapper_change.fillna(0) + frame.away_snapper_change.fillna(0)) > 0).astype(float)
    frame.loc[frame.home_snapper_change.isna() & frame.away_snapper_change.isna(), 'snapper_change_any'] = np.nan
    return frame


def _shift_mean(frame, column, groups, minimum):
    ordered = frame.sort_values(groups + ['season', 'week']).copy()
    prior = ordered.groupby(groups, sort=False)[column].transform(lambda s: s.shift(1).expanding().mean())
    prior = prior.where(ordered.groupby(groups, sort=False).cumcount() >= minimum)
    ordered[f'{column}_prior'] = prior
    return ordered


def team_style(team_pbp, team_stats):
    """Prior style and luck. Style uses every earlier game. Luck stays inside the season."""
    pbp = team_pbp.copy()
    pbp['season'] = pbp.season.astype(int)
    pbp['week'] = pbp.week.astype(int)
    for column in ('plays', 'neutral_n', 'neutral_pass', 'two_n', 'two_epa', 'rz_trips', 'rz_td', 'false_starts',
                   'top_seconds', 'dropbacks', 'pressure', 'yac_allowed', 'completions_against'):
        if column not in pbp:
            pbp[column] = np.nan
        pbp[column] = pbp[column].fillna(0)
    pbp['neutral_rate'] = np.where(pbp.neutral_n >= 8, pbp.neutral_pass / pbp.neutral_n, np.nan)
    pbp['two_rate'] = np.where(pbp.two_n >= 4, pbp.two_epa / pbp.two_n, np.nan)
    pbp['pressure_rate'] = np.where(pbp.dropbacks >= 10, pbp.pressure / pbp.dropbacks, np.nan)
    pbp['yac_rate'] = np.where(pbp.completions_against >= 5, pbp.yac_allowed / pbp.completions_against, np.nan)
    pbp['false_rate'] = pbp.false_starts
    pbp['top_rate'] = pbp.top_seconds
    pbp['play_rate'] = pbp.plays
    kept = pbp[['game_id', 'season', 'week', 'team']].copy()
    for column, minimum in (
        ('neutral_rate', 4), ('two_rate', 4), ('pressure_rate', 4), ('yac_rate', 4),
        ('false_rate', 4), ('top_rate', 4), ('play_rate', 4),
    ):
        shifted = _shift_mean(pbp[['game_id', 'season', 'week', 'team', column]].dropna(subset=[column]), column, ['team'], minimum)
        kept = kept.merge(shifted[['game_id', 'team', f'{column}_prior']], on=['game_id', 'team'], how='left')
    # Seasonal red-zone luck and the box score.
    stats = team_stats.copy()
    stats['takeaways'] = stats.def_interceptions.fillna(0) + stats.fumble_recovery_opp.fillna(0)
    stats['giveaways'] = stats.passing_interceptions.fillna(0) + stats.fumbles_lost_total.fillna(0)
    stats['to_margin'] = stats.takeaways - stats.giveaways
    stats['fumble_rate'] = np.where(stats.fumbles_total.fillna(0) >= 1, stats.fumble_recovery_own.fillna(0) / stats.fumbles_total, np.nan)
    stats['dropbacks_box'] = stats.attempts.fillna(0) + stats.sacks_suffered.fillna(0)
    stats['sack_rate'] = np.where(stats.dropbacks_box >= 10, stats.sacks_suffered.fillna(0) / stats.dropbacks_box, np.nan)
    box = stats[['game_id', 'team', 'to_margin', 'fumble_rate', 'sack_rate', 'penalties']].copy()
    pbp = pbp.merge(box, on=['game_id', 'team'], how='left')
    pbp['rz_rate'] = np.where(pbp.rz_trips >= 1, pbp.rz_td / pbp.rz_trips, np.nan)
    seasonal = pbp[['game_id', 'season', 'week', 'team', 'rz_trips', 'rz_td', 'to_margin', 'fumble_rate', 'sack_rate', 'penalties']].copy()
    seasonal = seasonal.sort_values(['team', 'season', 'week'])
    count = seasonal.groupby(['team', 'season'], sort=False).cumcount()
    for column in ('rz_trips', 'rz_td', 'to_margin', 'penalties'):
        seasonal[f'{column}_sum'] = seasonal.groupby(['team', 'season'], sort=False)[column].transform(lambda s: s.shift(1).expanding().sum())
    seasonal['fumble_prior'] = seasonal.groupby(['team', 'season'], sort=False).fumble_rate.transform(lambda s: s.shift(1).expanding().mean())
    seasonal['sack_prior'] = seasonal.groupby(['team', 'season'], sort=False).sack_rate.transform(lambda s: s.shift(1).expanding().mean())
    seasonal.loc[count < 4, ['fumble_prior', 'sack_prior', 'to_margin_sum']] = np.nan
    seasonal['rz_prior'] = np.where(seasonal.rz_trips_sum >= 10, seasonal.rz_td_sum / seasonal.rz_trips_sum, np.nan)
    seasonal['to_prior'] = np.where(count >= 4, seasonal.to_margin_sum / count, np.nan)
    seasonal['pen_prior'] = np.where(count >= 4, seasonal.penalties_sum / count, np.nan)
    keep_cols = ['game_id', 'team', 'neutral_rate_prior', 'two_rate_prior', 'pressure_rate_prior', 'yac_rate_prior',
                 'false_rate_prior', 'top_rate_prior', 'play_rate_prior']
    style = kept[keep_cols].merge(
        seasonal[['game_id', 'team', 'rz_prior', 'to_prior', 'fumble_prior', 'sack_prior', 'pen_prior']],
        on=['game_id', 'team'], how='left')
    return style


def result_luck(games):
    """Pythagorean luck and one-score luck from earlier games this season only."""
    rows = []
    for row in games.itertuples(index=False):
        rows.append({'game_id': row.game_id, 'season': row.season, 'week': row.week, 'team': row.home_team,
                     'pf': row.home_score, 'pa': row.away_score, 'win': 1.0 if row.margin > 0 else (0.5 if row.margin == 0 else 0.0),
                     'close': abs(row.margin) <= 8})
        rows.append({'game_id': row.game_id, 'season': row.season, 'week': row.week, 'team': row.away_team,
                     'pf': row.away_score, 'pa': row.home_score, 'win': 1.0 if row.margin < 0 else (0.5 if row.margin == 0 else 0.0),
                     'close': abs(row.margin) <= 8})
    panel = pd.DataFrame(rows).sort_values(['team', 'season', 'week', 'game_id'])
    panel['close_win'] = np.where(panel.close, panel.win, np.nan)
    grouped = panel.groupby(['team', 'season'], sort=False)
    count = grouped.cumcount()
    for column in ('pf', 'pa', 'win'):
        panel[f'{column}_sum'] = grouped[column].transform(lambda s: s.shift(1).expanding().sum())
    panel['close_n'] = grouped['close_win'].transform(lambda s: s.shift(1).expanding().count())
    panel['close_sum'] = grouped['close_win'].transform(lambda s: s.shift(1).expanding().sum())
    pf, pa, n = panel.pf_sum, panel.pa_sum, count
    exp = np.where((n >= 4) & (pf + pa > 0), pf ** PYTHAG / (pf ** PYTHAG + pa ** PYTHAG), np.nan)
    actual = np.where(n >= 4, panel.win_sum / n, np.nan)
    panel['pythag_luck'] = actual - exp
    panel['close_luck'] = np.where(panel.close_n >= 4, panel.close_sum / panel.close_n - 0.5, np.nan)
    return panel[['game_id', 'team', 'pythag_luck', 'close_luck']]


def _diff(frame, column, out):
    home = frame[['game_id', 'team', column]].rename(columns={'team': 'home_team', column: 'home'})
    away = frame[['game_id', 'team', column]].rename(columns={'team': 'away_team', column: 'away'})
    # caller merges
    return home, away


def pair_diff(games, panel, column, name, flip=False):
    home = panel.loc[panel.team.notna(), ['game_id', 'team', column]].rename(columns={'team': 'home_team', column: 'h'})
    away = panel.loc[panel.team.notna(), ['game_id', 'team', column]].rename(columns={'team': 'away_team', column: 'a'})
    merged = games[['game_id', 'home_team', 'away_team']].merge(home, on=['game_id', 'home_team'], how='left')
    merged = merged.merge(away, on=['game_id', 'away_team'], how='left')
    diff = merged.h - merged.a
    if flip:
        diff = -diff
    both = merged.h + merged.a
    out = pd.DataFrame({
        'game_id': merged.game_id, name: diff, f'{name}_sum': both,
        f'{name}_home': merged.h, f'{name}_away': merged.a,
    })
    return out.drop_duplicates('game_id')


def injury_columns(games, injuries, players):
    """Out and questionable clusters, and the top receiver's tag. Counts use the weekly report."""
    buckets = defaultdict(list)
    for row in injuries.itertuples(index=False):
        if row.report_status in ('Out', 'Doubtful', 'Questionable') and isinstance(row.gsis_id, str):
            buckets[(int(row.season), int(row.week), row.team)].append((row.position, row.report_status, row.gsis_id))
    wr = players[players.position == 'WR'][['player_id', 'season', 'week', 'team', 'targets']].copy()
    wr = wr.sort_values(['player_id', 'season', 'week'])
    wr['prior_targets'] = wr.groupby(['player_id', 'season'], sort=False).targets.transform(lambda s: s.shift(1).expanding().sum())
    leaders = {}
    game_weeks = games.groupby(['season', 'home_team']).week.apply(lambda s: set(s)).to_dict()
    away_weeks = games.groupby(['season', 'away_team']).week.apply(lambda s: set(s)).to_dict()
    for (season, team), group in wr.groupby(['season', 'team'], sort=False):
        weeks = set(game_weeks.get((season, team), ())) | set(away_weeks.get((season, team), ()))
        rows_here = list(group.itertuples(index=False))
        latest, index = {}, 0
        for week in sorted(weeks):
            while index < len(rows_here) and rows_here[index].week < week:
                target = rows_here[index].prior_targets
                if target == target:
                    latest[rows_here[index].player_id] = target
                index += 1
            eligible = [item for item in latest.items() if item[1] >= 8]
            if eligible:
                leaders[(int(season), int(week), team)] = max(eligible, key=lambda item: item[1])[0]
    rows = []
    for row in games.itertuples(index=False):
        record = {'game_id': row.game_id}
        for side, team in (('home', row.home_team), ('away', row.away_team)):
            tagged = buckets.get((int(row.season), int(row.week), team), [])
            out = [item for item in tagged if item[1] in ('Out', 'Doubtful')]
            record[f'{side}_ol'] = float(sum(item[0] in rs.OL_POS for item in out))
            record[f'{side}_sec'] = float(sum(item[0] in rs.SEC_POS for item in out))
            record[f'{side}_rush'] = float(sum(item[0] in rs.RUSH_POS for item in out))
            record[f'{side}_center'] = float(any(item[0] == 'C' for item in out))
            record[f'{side}_wr_out'] = float(sum(item[0] == 'WR' for item in out))
            leader = leaders.get((int(row.season), int(row.week), team))
            record[f'{side}_wr1'] = leader
            tag = next((item[1] for item in tagged if item[2] == leader), None) if leader else None
            record[f'{side}_wr1_q'] = 1.0 if tag == 'Questionable' else 0.0
            record[f'{side}_wr1_out'] = 1.0 if tag in ('Out', 'Doubtful') else 0.0
        rows.append(record)
    frame = pd.DataFrame(rows)
    frame['ol_out_diff'] = frame.away_ol - frame.home_ol
    frame['secondary_out_diff'] = frame.away_sec - frame.home_sec
    frame['passrush_out_diff'] = frame.away_rush - frame.home_rush
    frame['center_out_diff'] = frame.away_center - frame.home_center
    frame['wr1_q_diff'] = frame.away_wr1_q - frame.home_wr1_q
    frame['wr1_out_diff'] = frame.away_wr1_out - frame.home_wr1_out
    return frame


def limited_return_columns(games, snaps):
    """A skill player whose last game was a short snap count after missing at least a week."""
    if snaps is None or len(snaps) == 0:
        empty = pd.DataFrame(columns=['season', 'week', 'team', 'player_id', 'limited'])
        return pd.DataFrame({'game_id': games.game_id, 'limited_return_diff': np.nan}), empty
    flags = []
    for (player, season), group in snaps.groupby(['gsis_id', 'season'], sort=False):
        group = group.sort_values('week')
        weeks = group.week.to_numpy()
        pcts = group.offense_pct.to_numpy()
        teams = group.team.to_numpy()
        positions = group.position.to_numpy()
        for index in range(len(group)):
            week = int(weeks[index])
            prior = [(weeks[j], pcts[j], teams[j], positions[j]) for j in range(index)]
            if len(prior) < 2:
                continue
            if prior[-1][1] < 0.40 and prior[-1][0] - prior[-2][0] >= 2 and prior[-1][3] in rs.SKILL_POS:
                flags.append({'season': int(season), 'week': week, 'team': prior[-1][2], 'player_id': player, 'limited': 1.0})
    flag_frame = pd.DataFrame(flags) if flags else pd.DataFrame(columns=['season', 'week', 'team', 'player_id', 'limited'])
    counts = flag_frame.groupby(['season', 'week', 'team']).size().rename('n').reset_index() if len(flag_frame) else pd.DataFrame(columns=['season', 'week', 'team', 'n'])
    home = games[['game_id', 'season', 'week', 'home_team']].merge(
        counts.rename(columns={'team': 'home_team', 'n': 'h'}), on=['season', 'week', 'home_team'], how='left')
    away = games[['game_id', 'season', 'week', 'away_team']].merge(
        counts.rename(columns={'team': 'away_team', 'n': 'a'}), on=['season', 'week', 'away_team'], how='left')
    merged = home[['game_id', 'h']].merge(away[['game_id', 'a']], on='game_id')
    merged['limited_return_diff'] = merged.a.fillna(0) - merged.h.fillna(0)
    return merged[['game_id', 'limited_return_diff']], flag_frame


def climate_columns(games, weather):
    """Stadium norms from earlier seasons only, plus this game's observed rain flag."""
    base = games[['game_id', 'season', 'stadium_id', 'gameday', 'wind', 'temp']].copy()
    if len(weather):
        base = base.merge(weather.drop_duplicates('game_id'), on='game_id', how='left')
    else:
        base['obs_humidity'] = np.nan
        base['obs_precip'] = np.nan
    base['month'] = pd.to_datetime(base.gameday, errors='coerce').dt.month
    base['heat'] = [rs.heat_index(t, h) for t, h in zip(base.temp, base.obs_humidity)]
    rows = []
    history = defaultdict(list)
    for row in base.sort_values(['season', 'gameday']).itertuples(index=False):
        key = (row.stadium_id, row.month)
        past = [item for item in history[key] if item[0] < row.season]
        def median(slot):
            vals = [item[slot] for item in past if item[slot] is not None and np.isfinite(item[slot])]
            return float(np.median(vals)) if len(vals) >= 8 else np.nan
        rows.append({'game_id': row.game_id, 'wind_climate': median(1), 'temp_climate': median(2),
                     'heat_climate': median(3), 'precip_climate': median(4), 'obs_precip': row.obs_precip})
        history[key].append((row.season, _num(row.wind), _num(row.temp), _num(row.heat) if row.heat is not None else None, _num(row.obs_precip)))
    return pd.DataFrame(rows)


def kicker_columns(games, kicks, depth_frame):
    """Career make rate from 50 or more yards, using only earlier kicks."""
    if kicks is None or len(kicks) == 0:
        return pd.DataFrame({'game_id': games.game_id, 'kicker_long_rate': np.nan})
    kicks = kicks.copy()
    kicks['made'] = (kicks.field_goal_result == 'made').astype(float)
    kicks['long'] = kicks.kick_distance >= 50
    # Map each team-game to the charted kicker when we have one.
    chart = depth_frame[['game_id', 'home_qb', 'away_qb']].copy() if 'home_qb' in depth_frame.columns else None
    # Recompute kicker ids from the same depth rules stored on the game via a join of PK.
    # depth_features did not keep the kicker id. Compute from kicks of the team's prior primary kicker:
    # the player with the most prior attempts for that team.
    history = defaultdict(lambda: defaultdict(lambda: [0, 0]))  # (team, player) -> [att, made] before this season-week
    # Walk in order and assign the team's kicker as the player with the most prior attempts.
    rate = {}
    ordered_kicks = kicks.sort_values(['season', 'week', 'game_id'])
    by_game = {game_id: group for game_id, group in ordered_kicks.groupby('game_id', sort=False)}
    for row in games.sort_values(['season', 'week', 'game_id']).itertuples(index=False):
        rates = {}
        for team in (row.home_team, row.away_team):
            best, best_n, best_rate = None, 0, np.nan
            for (club, player), (attempts, made) in history.items():
                if club == team and attempts >= best_n:
                    best, best_n, best_rate = player, attempts, (made / attempts if attempts >= 8 else np.nan)
            rates[team] = best_rate
        rate[row.game_id] = rates.get(row.home_team, np.nan)
        group = by_game.get(row.game_id)
        if group is not None:
            for kick in group.itertuples(index=False):
                if not bool(kick.long):
                    continue
                slot = history[(kick.team, kick.player_id)]
                slot[0] += 1
                slot[1] += kick.made
    frame = pd.DataFrame({'game_id': list(rate), 'kicker_long_rate': [rate[g] for g in rate]})
    # The loop above only kept the home kicker. Rebuild both and use the home kicker, which is the one kicking in the home stadium wind.
    return frame


def referee_columns(games, team_style_frame):
    penalties = team_style_frame[['game_id', 'team', 'pen_prior']].copy() if 'pen_prior' in team_style_frame.columns else None
    panel = games[['game_id', 'season', 'week', 'referee', 'total', 'total_line', 'margin', 'spread_line']].copy()
    if penalties is not None:
        both = penalties.groupby('game_id').pen_prior.mean()
        # pen_prior is already a prior. For the referee's own history we need the game's actual penalty count.
    stats_pen = None
    return panel


def player_trends(snaps, usage, pbp_player):
    """Last-three versus earlier-this-season, and prior levels, for prop rows."""
    trends = []
    if snaps is not None and len(snaps):
        for (player, season), group in snaps.groupby(['gsis_id', 'season'], sort=False):
            group = group.sort_values('week')
            values = last_values = group.offense_pct.to_numpy()
            weeks = group.week.to_numpy()
            trend = rs.last3_vs_earlier(values)
            level = pd.Series(values).shift(1).expanding().mean().to_numpy()
            for week, snap_trend, snap_level in zip(weeks, trend, level):
                trends.append({'player_id': player, 'season': int(season), 'week': int(week), 'snap_trend': snap_trend, 'snap_level': snap_level})
    trend_frame = pd.DataFrame(trends) if trends else pd.DataFrame(columns=['player_id', 'season', 'week', 'snap_trend'])
    route_rows = []
    if usage is not None and len(usage):
        for (player, season), group in usage.groupby(['player_id', 'season'], sort=False):
            group = group.sort_values('week')
            for column, out_name in (('route', 'route_trend'), ('air', 'air_trend')):
                if column not in group:
                    continue
                trend = rs.last3_vs_earlier(group[column].to_numpy())
                for week, value in zip(group.week.to_numpy(), trend):
                    route_rows.append({'player_id': player, 'season': int(season), 'week': int(week), out_name: value})
    if route_rows:
        route = pd.DataFrame(route_rows).groupby(['player_id', 'season', 'week'], as_index=False).first()
        trend_frame = trend_frame.merge(route, on=['player_id', 'season', 'week'], how='outer')
    return trend_frame


def depth_and_yac(pbp_player):
    """Prior target depth, goal-line share, YAC style, and pressure EPA."""
    if pbp_player is None or len(pbp_player) == 0:
        return pd.DataFrame(columns=['player_id', 'season', 'week'])
    frame = pbp_player.copy()
    frame['season'] = frame.season.astype(int)
    frame['week'] = frame.week.astype(int)
    if 'targets' in frame and 'air' in frame:
        recv = frame.dropna(subset=['player_id', 'targets']).copy()
        recv['depth'] = np.where(recv.targets > 0, recv.air / recv.targets, np.nan)
        recv['yac_each'] = np.where(recv.receptions > 0, recv.yac / recv.receptions, np.nan)
        recv = recv.sort_values(['player_id', 'season', 'week'])
        recv['depth_level'] = recv.groupby(['player_id', 'season'], sort=False).depth.transform(lambda s: s.shift(1).expanding().mean())
        recv['depth_trend'] = recv.groupby(['player_id', 'season'], sort=False).depth.transform(
            lambda s: pd.Series(rs.last3_vs_earlier(s.to_numpy()), index=s.index))
        recv['yac_level'] = recv.groupby(['player_id', 'season'], sort=False).yac_each.transform(lambda s: s.shift(1).expanding().mean())
        recv_out = recv[['player_id', 'season', 'week', 'team', 'depth_level', 'depth_trend', 'yac_level']]
    else:
        recv_out = pd.DataFrame(columns=['player_id', 'season', 'week', 'depth_level', 'depth_trend', 'yac_level'])
    if 'goal_carries' in frame:
        rush = frame.dropna(subset=['goal_carries']).copy()
        rush['share'] = np.where(rush.team_goal > 0, rush.goal_carries.fillna(0) / rush.team_goal, np.nan)
        rush = rush.sort_values(['player_id', 'season', 'week'])
        rush['gl_share'] = rush.groupby(['player_id', 'season'], sort=False).share.transform(lambda s: s.shift(1).expanding().mean())
        rush_out = rush[['player_id', 'season', 'week', 'gl_share']]
    else:
        rush_out = pd.DataFrame(columns=['player_id', 'season', 'week', 'gl_share'])
    if 'epa_pressure' in frame:
        qb = frame.dropna(subset=['dropbacks']).copy().sort_values(['player_id', 'season', 'week'])
        qb['epa_gap'] = qb.epa_pressure - qb.epa_clean
        count = qb.groupby('player_id', sort=False).cumcount()
        qb['pressure_epa_prior'] = qb.groupby('player_id', sort=False).epa_gap.transform(lambda s: s.shift(1).expanding().mean())
        qb.loc[count < 4, 'pressure_epa_prior'] = np.nan
        qb_out = qb[['player_id', 'season', 'week', 'pressure_epa_prior']]
    else:
        qb_out = pd.DataFrame(columns=['player_id', 'season', 'week', 'pressure_epa_prior'])
    out = recv_out
    for extra in (rush_out, qb_out):
        if len(extra):
            out = out.merge(extra, on=['player_id', 'season', 'week'], how='outer')
    return out


# ---------------------------------------------------------------- markets

def _as_count(value):
    if isinstance(value, (list, tuple)):
        return float(len(value))
    if isinstance(value, (int, float)) and np.isfinite(value):
        return float(value)
    return np.nan


def _prop_row(player, season, week, metric, line, actual, chance, source, books, open_line, team, opponent):
    if chance is None or line is None or actual is None:
        return None
    if not np.isfinite(float(actual)) or not np.isfinite(float(line)) or not np.isfinite(float(chance)):
        return None
    if float(actual) == float(line):
        return None
    if not 0 < float(chance) < 1:
        return None
    return {
        'player_id': player, 'season': int(season), 'week': int(week), 'metric': metric,
        'line': float(line), 'actual': float(actual), 'p': float(chance), 'y': 1.0 if float(actual) > float(line) else 0.0,
        'source': source, 'book_count': _as_count(books), 'open_line': _num(open_line) if not isinstance(open_line, (int, float)) else open_line,
        'team': team, 'opponent': opponent,
    }


def load_endzone(folder, player_index):
    rows = {}
    if not folder.exists():
        return rows
    for path in sorted(folder.glob('hist_*.json')):
        payload = json.loads(path.read_text())['data']
        metric = rs.MARKET_MAP.get(payload.get('market'))
        if metric is None:
            continue
        for game in payload.get('games') or []:
            odds = rs.no_vig_american(game.get('over_odds'), game.get('under_odds'))
            game_id = game.get('game_id') or ''
            parts = game_id.split('_')
            if len(parts) < 3:
                continue
            season, week = int(parts[0]), int(parts[1])
            info = player_index.get((payload.get('player_id'), season, week))
            row = _prop_row(payload.get('player_id'), season, week, metric, game.get('line'), game.get('actual'), odds,
                            'endzone consensus', game.get('books'), game.get('open_line'),
                            info[0] if info else None, info[1] if info else None)
            if row:
                rows[(row['player_id'], season, week, metric)] = row
    for path in sorted(folder.glob('probs_*.json')):
        payload = json.loads(path.read_text())['data']
        game_id = payload.get('game_id') or ''
        parts = game_id.split('_')
        if len(parts) < 3:
            continue
        season, week = int(parts[0]), int(parts[1])
        for prop in payload.get('props') or []:
            metric = rs.MARKET_MAP.get(prop.get('market'))
            if metric is None or not prop.get('player_id'):
                continue
            key = (prop['player_id'], season, week, metric)
            if key in rows:
                continue
            lines = [item for item in prop.get('lines') or [] if item.get('line') is not None
                     and (item.get('over') or {}).get('fair_prob') and (item.get('under') or {}).get('fair_prob')]
            if not lines:
                continue
            best = sorted(lines, key=lambda item: (-(item.get('fair_books') or 0), item.get('line') != prop.get('consensus_line')))[0]
            over, under = best['over']['fair_prob'], best['under']['fair_prob']
            chance = over / (over + under) if over and under else None
            info = player_index.get((prop['player_id'], season, week))
            if info is None:
                continue
            actual = info[2].get(metric)
            row = _prop_row(prop['player_id'], season, week, metric, best['line'], actual, chance,
                            'endzone fair', best.get('fair_books'), None, info[0], info[1])
            if row:
                rows[key] = row
    return rows


def load_prop_closes(path, rows):
    if not path.exists():
        return
    payload = json.loads(path.read_text())
    for row in payload.get('rows') or []:
        key = (row.get('playerId'), int(row['season']), int(row['week']), row.get('metric'))
        chance = row.get('pinnacle') if row.get('pinnacle') is not None else row.get('prior')
        source = 'pinnacle' if row.get('pinnacle') is not None else 'book median'
        existing = rows.get(key)
        if existing and existing['source'] == 'pinnacle':
            continue
        if existing and source != 'pinnacle':
            continue
        built = _prop_row(row.get('playerId'), row['season'], row['week'], row['metric'], row.get('line'), row.get('actual'),
                          chance, source, row.get('books'), None, row.get('team'), row.get('opponent'))
        if built:
            rows[key] = built


def _which_side(outcome, home, away):
    text = outcome or ''
    if text.lower() == 'over':
        return 'over'
    if text.lower() == 'under':
        return 'under'
    home_nick = NICK.get(home, '')
    away_nick = NICK.get(away, '')
    if home_nick and home_nick in text:
        return 'home'
    if away_nick and away_nick in text:
        return 'away'
    return None


def price_history_closes(path):
    """Pinnacle no-vig when that book has both sides, else the median book."""
    if not path.exists():
        return {}, {}
    payload = json.loads(path.read_text())
    closes = payload.get('closes') or []
    game_best = defaultdict(dict)
    prop_groups = defaultdict(lambda: defaultdict(dict))
    for row in closes:
        if not row.get('decimal') or not row.get('close'):
            continue
        kick = row.get('kickoff')
        at = row.get('at')
        if kick and at and at >= kick:
            continue
        home, away = rs.alias(row.get('home')), rs.alias(row.get('away'))
        side = _which_side(row.get('outcome'), home, away)
        if side is None:
            continue
        market = row.get('market')
        book = row.get('book')
        if row.get('player'):
            slot = prop_groups[(home, away, kick, row['player'], market, book)]
        else:
            slot = game_best[(home, away, str(kick)[:10], market, book)]
        current = slot.get(side)
        if current is None or str(at) > str(current.get('at')):
            slot[side] = {'decimal': row['decimal'], 'line': row.get('line'), 'at': at, 'books': book}
    game_prices = {}
    for (home, away, day, market, book), sides in game_best.items():
        pair = ('home', 'away') if market in ('h2h', 'spreads') else ('over', 'under')
        if pair[0] not in sides or pair[1] not in sides:
            continue
        chance = rs.no_vig_decimal(sides[pair[0]]['decimal'], sides[pair[1]]['decimal'])
        if chance is None:
            continue
        key = (home, away, day, market)
        game_prices.setdefault(key, []).append((book, chance, sides[pair[0]].get('line')))
    game_final = {}
    for key, books in game_prices.items():
        pinnacle = [item for item in books if item[0] == 'pinnacle']
        if pinnacle:
            game_final[key] = {'p': pinnacle[-1][1], 'source': 'pinnacle', 'line': pinnacle[-1][2]}
        else:
            chances = [item[1] for item in books]
            game_final[key] = {'p': float(np.median(chances)), 'source': 'book median', 'line': books[0][2], 'books': len(books)}
    return game_final, prop_groups


def _rookie(rookie_year, qb, season):
    if not isinstance(qb, str) or qb not in rookie_year:
        return np.nan
    year = rookie_year.get(qb)
    if year is None or not np.isfinite(year):
        return np.nan
    return 1.0 if int(year) == int(season) else 0.0


def _contract_diff(contracts, home, away, season):
    if not isinstance(home, str) or not isinstance(away, str):
        return np.nan
    home_flag = rs.contract_year(contracts.get(home), season)
    away_flag = rs.contract_year(contracts.get(away), season)
    if not np.isfinite(home_flag) or not np.isfinite(away_flag):
        return np.nan
    return home_flag - away_flag


def defense_pressure(team_pbp, games):
    """Prior rate at which a defense pressures the quarterback. Built from the opponent's dropbacks."""
    off = team_pbp[['game_id', 'team', 'dropbacks', 'pressure']].drop_duplicates(['game_id', 'team'])
    links = []
    for row in games.itertuples(index=False):
        links.append((row.game_id, int(row.season), int(row.week), row.home_team, row.away_team))
        links.append((row.game_id, int(row.season), int(row.week), row.away_team, row.home_team))
    link = pd.DataFrame(links, columns=['game_id', 'season', 'week', 'team', 'opp'])
    merged = link.merge(off.rename(columns={'team': 'opp'}), on=['game_id', 'opp'], how='left')
    merged['def_pressure_rate'] = np.where(merged.dropbacks >= 10, merged.pressure / merged.dropbacks, np.nan)
    shifted = _shift_mean(merged[['game_id', 'season', 'week', 'team', 'def_pressure_rate']], 'def_pressure_rate', ['team'], 4)
    return shifted[['game_id', 'team', 'def_pressure_rate_prior']].drop_duplicates(['game_id', 'team'])


def qb_pressure_gap(player_pbp):
    """Prior EPA on pressured dropbacks minus EPA on clean dropbacks, for the expected quarterback."""
    if player_pbp is None or len(player_pbp) == 0 or 'dropbacks' not in player_pbp.columns:
        return pd.DataFrame(columns=['player_id', 'season', 'week', 'gap_prior'])
    qb = player_pbp.dropna(subset=['dropbacks']).copy()
    qb['gap'] = qb.epa_pressure - qb.epa_clean
    qb['season'] = qb.season.astype(int)
    qb['week'] = qb.week.astype(int)
    qb = qb.sort_values(['player_id', 'season', 'week', 'game_id'])
    qb['gap_prior'] = qb.groupby('player_id', sort=False).gap.transform(lambda s: s.shift(1).expanding().mean())
    finite = qb.groupby('player_id', sort=False).gap.transform(lambda s: s.shift(1).expanding().count())
    qb.loc[finite < 4, 'gap_prior'] = np.nan
    return qb[['player_id', 'season', 'week', 'gap_prior']].drop_duplicates(['player_id', 'season', 'week'])


def kicker_rates(games, kicks, depth_frame):
    """Home kicker's make rate from 50 or more yards, using only earlier kicks."""
    career = defaultdict(lambda: [0.0, 0.0])
    by_game = {game_id: group for game_id, group in kicks.groupby('game_id')} if kicks is not None and len(kicks) else {}
    chart = depth_frame.drop_duplicates('game_id').set_index('game_id')
    rows = []
    for row in games.sort_values(['season', 'week', 'game_id']).itertuples(index=False):
        pk = chart.at[row.game_id, 'home_pk'] if row.game_id in chart.index else None
        attempts, made = career[pk] if isinstance(pk, str) else (0.0, 0.0)
        rows.append({'game_id': row.game_id, 'kicker_long_rate': (made / attempts) if attempts >= 8 else np.nan})
        group = by_game.get(row.game_id)
        if group is None:
            continue
        for kick in group.itertuples(index=False):
            if not (kick.kick_distance >= 50) or not isinstance(kick.player_id, str):
                continue
            slot = career[kick.player_id]
            slot[0] += 1
            slot[1] += 1.0 if kick.field_goal_result == 'made' else 0.0
    return pd.DataFrame(rows)


def load_line_moves(path):
    """Saved open-to-close moves. A single snapshot has no span and no freeze flag."""
    if not path.exists():
        return {}
    payload = json.loads(path.read_text())
    out = {}
    for move in payload.get('moves') or []:
        if move.get('player'):
            continue
        market = {'spreads': 'spread', 'totals': 'total', 'h2h': 'h2h'}.get(move.get('market'))
        home, away = rs.alias(move.get('home')), rs.alias(move.get('away'))
        day = str(move.get('kickoff') or '')[:10]
        if market is None or not home or not away or len(day) < 10:
            continue
        open_at, close_at = move.get('openAt'), move.get('closeAt')
        span = np.nan
        if open_at and close_at and open_at != close_at:
            span = (pd.Timestamp(close_at) - pd.Timestamp(open_at)).total_seconds() / 3600.0
        # A single snapshot is not a freeze and not a move.
        change = np.nan
        freeze = np.nan
        if np.isfinite(span):
            if move.get('openToClose') is not None:
                change = float(move['openToClose'])
            elif move.get('openLine') is not None and move.get('closeLine') is not None:
                change = float(move['closeLine']) - float(move['openLine'])
            if move.get('openLine') is not None and move.get('closeLine') is not None:
                freeze = 1.0 if float(move['openLine']) == float(move['closeLine']) else 0.0
        late = np.nan if move.get('lateMove') is None else float(move['lateMove'])
        candidate = {'line_move': change, 'line_freeze': freeze, 'quote_span_hours': span, 'late_line_move': late}
        key = (home, away, day, market)
        current = out.get(key)
        if current is None or (not np.isfinite(current['quote_span_hours']) and np.isfinite(span)):
            out[key] = candidate
    return out


def build_frame(root=rs.ROOT):
    """Settled markets with pre-kickoff columns. One row per market."""
    print('loading sources')
    rs.ensure_sources()
    games = rs.load_games()
    games['gameday'] = games.gameday.astype(str)
    print(f'  games {len(games)}')
    team_pbp, player_pbp, kicks, weather = rs.aggregate_pbp()
    print(f'  pbp team rows {len(team_pbp)}')
    stats = rs.load_team_stats()
    injuries = rs.load_injuries()
    depth = rs.load_depth()
    contracts = rs.load_contracts()
    bridge, rookie_year = rs.load_roster_bridge()
    snaps = rs.load_snaps(bridge)
    players = rs.load_player_stats(root)
    usage = rs.load_prop_usage(root)
    print('  features')
    sched = schedule_columns(games)
    motive = motivation_columns(games)
    coaches = coach_revenge(games)
    depth_frame = depth_features(games, depth, injuries)
    style = team_style(team_pbp, stats)
    luck = result_luck(games)
    inj = injury_columns(games, injuries, players)
    limited, limited_players = limited_return_columns(games, snaps)
    climate = climate_columns(games, weather)
    wide = games[['game_id', 'season', 'week', 'home_team', 'away_team', 'gameday', 'margin', 'points',
                  'spread_line', 'total_line', 'home_spread_odds', 'away_spread_odds', 'over_odds', 'under_odds',
                  'home_moneyline', 'away_moneyline', 'referee', 'total', 'home_score', 'away_score']].copy()
    for piece in (sched, motive, coaches, depth_frame, inj, limited, climate):
        wide = wide.merge(piece, on='game_id', how='left')
    for column, name in (
        ('neutral_rate_prior', 'neutral_pass_diff'),
        ('play_rate_prior', 'plays_diff'),
        ('top_rate_prior', 'top_diff'),
        ('two_rate_prior', 'two_min_diff'),
        ('pressure_rate_prior', 'pressure_diff'),
        ('false_rate_prior', 'false_start_diff'),
        ('rz_prior', 'rz_luck_diff'),
        ('to_prior', 'to_margin_diff'),
        ('fumble_prior', 'fumble_luck_diff'),
        ('sack_prior', 'pressure_allowed_diff'),
        ('yac_rate_prior', 'yac_allowed_diff'),
        ('pythag_luck', 'pythag_diff'),
        ('close_luck', 'close_luck_diff'),
    ):
        source = style if column.endswith('prior') or column in style.columns else luck
        if column not in source.columns:
            source = luck if column in luck.columns else style
        panel = source.drop_duplicates(['game_id', 'team'])
        paired = pair_diff(games, panel, column, name)
        wide = wide.merge(paired, on='game_id', how='left')
    defense = defense_pressure(team_pbp, games)
    paired = pair_diff(games, defense, 'def_pressure_rate_prior', 'def_pressure_diff')
    wide = wide.merge(paired, on='game_id', how='left')
    wide['false_start_x_dome'] = wide.road_in_dome * wide.false_start_diff_away
    if 'rz_luck_diff_sum' in wide.columns:
        wide['rz_luck_sum'] = wide.rz_luck_diff_sum
    level = wide.heat_climate.where(wide.heat_climate.notna(), wide.temp_climate)
    situation = (wide.week <= 4) & (wide.dome == 0) & (wide.away_lat >= 39) & (wide.site_lat <= 33.5)
    wide['heat_north_south'] = np.where(situation, level, 0.0)
    wide.loc[situation & level.isna(), 'heat_north_south'] = np.nan
    wide['home_rookie'] = [_rookie(rookie_year, qb, season) for qb, season in zip(wide.home_qb, wide.season)]
    wide['away_rookie'] = [_rookie(rookie_year, qb, season) for qb, season in zip(wide.away_qb, wide.season)]
    wide['qb_contract_diff'] = [
        _contract_diff(contracts, home, away, season)
        for home, away, season in zip(wide.home_qb, wide.away_qb, wide.season)]
    # Home rookie faces the away defense's prior pressure rate.
    wide['rookie_x_pressure'] = wide.home_rookie * wide.def_pressure_diff_away - wide.away_rookie * wide.def_pressure_diff_home
    gaps = qb_pressure_gap(player_pbp)
    wide = wide.merge(gaps.rename(columns={'player_id': 'home_qb', 'gap_prior': 'home_gap'}), on=['home_qb', 'season', 'week'], how='left')
    wide = wide.merge(gaps.rename(columns={'player_id': 'away_qb', 'gap_prior': 'away_gap'}), on=['away_qb', 'season', 'week'], how='left')
    wide['qb_press_epa_matchup'] = wide.home_gap * wide.def_pressure_diff_away - wide.away_gap * wide.def_pressure_diff_home
    wide = wide.merge(kicker_rates(games, kicks, depth_frame), on='game_id', how='left')
    wide['kicker_x_wind_climate'] = wide.kicker_long_rate * wide.wind_climate
    wide['kicker_x_wind_observed'] = wide.kicker_long_rate * wide.wind_observed
    plays = team_pbp.groupby('game_id').plays.sum().rename('play_count')
    wide = wide.merge(plays, on='game_id', how='left')
    wide = wide.drop_duplicates('game_id')
    # Referee prior, from earlier games with the same crew.
    wide = _referee(wide, stats)
    game_prices, prop_groups = price_history_closes(root / 'assets' / 'price-history.json')
    moves = load_line_moves(root / 'assets' / 'price-history.json')
    markets = _game_markets(wide, game_prices, moves)
    lookup = _player_lookup(players)
    props = load_endzone(rs.ENDZONE, lookup)
    load_prop_closes(root / 'assets' / 'prop-closes.json', props)
    _add_price_history_props(prop_groups, props, lookup, games, _name_index(players))
    prop_frame = pd.DataFrame(props.values()) if props else pd.DataFrame()
    print(f'  props {len(prop_frame)}')
    if len(prop_frame):
        prop_frame = _attach_prop_features(prop_frame, wide, snaps, usage, player_pbp, players, contracts, rookie_year, limited_players, inj)
        prop_markets = _prop_markets(prop_frame)
        markets = pd.concat([markets, prop_markets], ignore_index=True)
        markets = _attach_props_vs_total(markets, prop_frame, wide)
    else:
        markets['props_vs_total'] = np.nan
    print(f'  market rows {len(markets)}')
    return markets, _price_counts(markets)


def _player_lookup(players):
    lookup = {}
    rushing = 'rushing_yards' in players.columns
    for row in players.itertuples(index=False):
        lookup[(row.player_id, int(row.season), int(row.week))] = (row.team, row.opponent, {
            'passing_yards': row.passing_yards,
            'receiving_yards': row.receiving_yards,
            'receptions': row.receptions,
            'rushing_yards': row.rushing_yards if rushing else np.nan,
        })
    return lookup


def _referee(wide, stats):
    penalties = stats.groupby('game_id').penalties.sum().rename('penalties')
    frame = wide.merge(penalties, on='game_id', how='left')
    frame['total_miss'] = frame['total'] - frame.total_line
    frame['home_miss'] = frame.margin - frame.spread_line
    frame = frame.sort_values(['referee', 'season', 'week'])
    count = frame.groupby('referee', sort=False).cumcount()
    for column, name in (('penalties', 'ref_pen'), ('total_miss', 'ref_total_bias'), ('home_miss', 'ref_home_bias'), ('plays_diff', 'ref_pace')):
        if column not in frame:
            frame[name] = np.nan
            continue
        # plays_diff is already a prior diff, not a game total. Use penalties and the two misses only.
    frame['ref_pen'] = frame.groupby('referee', sort=False).penalties.transform(lambda s: s.shift(1).expanding().mean())
    frame['ref_total_bias'] = frame.groupby('referee', sort=False).total_miss.transform(lambda s: s.shift(1).expanding().mean())
    frame['ref_home_bias'] = frame.groupby('referee', sort=False).home_miss.transform(lambda s: s.shift(1).expanding().mean())
    if 'play_count' in frame.columns:
        frame['ref_pace'] = frame.groupby('referee', sort=False).play_count.transform(lambda s: s.shift(1).expanding().mean())
    else:
        frame['ref_pace'] = np.nan
    small = count < 8
    frame.loc[small, ['ref_pen', 'ref_total_bias', 'ref_home_bias', 'ref_pace']] = np.nan
    frame.loc[frame.referee.isna(), ['ref_pen', 'ref_total_bias', 'ref_home_bias', 'ref_pace']] = np.nan
    return frame


def _game_markets(wide, game_prices, moves):
    wide = wide.loc[:, ~wide.columns.duplicated()].copy()
    rows = []
    for row in wide.itertuples(index=False):
        day = str(row.gameday)[:10]
        specs = [
            ('spread', rs.home_cover(row.margin, row.spread_line), rs.no_vig_american(row.home_spread_odds, row.away_spread_odds), 'spreads'),
            ('total', None if row.points == row.total_line else (1.0 if row.points > row.total_line else 0.0),
             rs.no_vig_american(row.over_odds, row.under_odds), 'totals'),
            ('h2h', None if row.margin == 0 else (1.0 if row.margin > 0 else 0.0),
             rs.no_vig_american(row.home_moneyline, row.away_moneyline), 'h2h'),
        ]
        base = row._asdict()
        for market, outcome, chance, price_market in specs:
            if outcome is None or chance is None:
                continue
            saved = game_prices.get((row.home_team, row.away_team, day, price_market))
            source = 'nflverse consensus'
            probability = chance
            if saved and saved.get('p') is not None:
                probability = saved['p']
                source = saved['source']
            move = moves.get((row.home_team, row.away_team, day, market), {})
            item = dict(base)
            item.update({'market': market, 'y': float(outcome), 'p': float(probability), 'price_source': source,
                         'cluster': row.game_id, 'metric': '', 'player_id': '', 'actual': np.nan, 'line': np.nan,
                         'line_move': move.get('line_move', np.nan), 'line_freeze': move.get('line_freeze', np.nan),
                         'quote_span_hours': move.get('quote_span_hours', np.nan),
                         'late_line_move': move.get('late_line_move', np.nan)})
            rows.append(item)
    return pd.DataFrame(rows)


def _name_index(players):
    index = defaultdict(list)
    for row in players.itertuples(index=False):
        index[(row.name, int(row.season), int(row.week), row.team)].append(row.player_id)
    return index


def _add_price_history_props(groups, rows, lookup, games, names):
    """Add a prop only when the player name matches exactly one stat row on the two teams."""
    day_game = {}
    for row in games.itertuples(index=False):
        day_game[(row.home_team, row.away_team, str(row.gameday)[:10])] = row
    pooled = defaultdict(list)
    for (home, away, kick, player, market, book), sides in groups.items():
        if 'over' not in sides or 'under' not in sides:
            continue
        if abs((sides['over'].get('line') or 0) - (sides['under'].get('line') or 0)) > 0.11:
            continue
        chance = rs.no_vig_decimal(sides['over']['decimal'], sides['under']['decimal'])
        if chance is None:
            continue
        pooled[(home, away, str(kick)[:10], player, market)].append((book, chance, sides['over'].get('line')))
    for key, books in pooled.items():
        home, away, day, name, market = key
        metric = rs.MARKET_MAP.get(market)
        game = day_game.get((home, away, day))
        if metric is None or game is None or name is None:
            continue
        ids = []
        for team in (home, away):
            ids.extend(names.get((name, int(game.season), int(game.week), team), []))
        ids = list(dict.fromkeys(ids))
        if len(ids) != 1:
            continue
        player_id = ids[0]
        info = lookup.get((player_id, int(game.season), int(game.week)))
        if info is None:
            continue
        pinnacle = [item for item in books if item[0] == 'pinnacle']
        if pinnacle:
            chance, line, source = pinnacle[-1][1], pinnacle[-1][2], 'pinnacle'
        else:
            chance, line, source = float(np.median([item[1] for item in books])), books[0][2], 'book median'
        prop_key = (player_id, int(game.season), int(game.week), metric)
        existing = rows.get(prop_key)
        if existing:
            existing['book_count'] = max(existing.get('book_count') or 0, len(books))
            if source == 'pinnacle' and existing.get('line') is not None and line is not None and abs(existing['line'] - float(line)) <= 0.51:
                existing['p'] = chance
                existing['source'] = 'pinnacle'
            continue
        built = _prop_row(player_id, game.season, game.week, metric, line, info[2].get(metric), chance,
                          source, len(books), None, info[0], info[1])
        if built:
            rows[prop_key] = built


def _attach_prop_features(props, wide, snaps, usage, player_pbp, players, contracts, rookie_year, limited_players, inj):
    game_cols = ['game_id', 'season', 'week', 'home_team', 'away_team', 'dome', 'altitude_site', 'early_week',
                 'wind_observed', 'temp_observed', 'wind_climate', 'temp_climate', 'yac_allowed_diff']
    # wide may be the game feature table. props need a game_id.
    props = props.copy()
    id_map = {(row.season, row.week, row.home_team, row.away_team): row.game_id for row in wide.itertuples(index=False)}
    # Props store team and opponent, not home/away. Join through the game list.
    game_of = {}
    for row in wide.itertuples(index=False):
        game_of[(row.season, row.week, row.home_team)] = (row.game_id, 'home')
        game_of[(row.season, row.week, row.away_team)] = (row.game_id, 'away')
    props['game_id'] = [game_of.get((int(s), int(w), t), (None, None))[0] for s, w, t in zip(props.season, props.week, props.team)]
    props['side'] = [game_of.get((int(s), int(w), t), (None, None))[1] for s, w, t in zip(props.season, props.week, props.team)]
    keep = [c for c in (
        'dome', 'altitude_site', 'early_week', 'road_in_dome', 'third_straight_road', 'home_short', 'away_short',
        'home_tz_short', 'away_tz_short', 'total_line', 'spread_line',
        'yac_allowed_diff_home', 'yac_allowed_diff_away', 'def_pressure_diff_home', 'def_pressure_diff_away',
    ) if c in wide.columns]
    props = props.merge(wide[['game_id'] + keep].drop_duplicates('game_id'), on='game_id', how='left')
    trends = player_trends(snaps, usage, player_pbp)
    if len(trends):
        props = props.merge(trends, on=['player_id', 'season', 'week'], how='left')
    levels = depth_and_yac(player_pbp)
    if len(levels):
        level_cols = [c for c in levels.columns if c not in ('team',)]
        props = props.merge(levels[level_cols], on=['player_id', 'season', 'week'], how='left')
    if 'yac_level' in props.columns and 'yac_allowed_diff_away' in props.columns:
        opponent_yac = np.where(props.side == 'home', props.yac_allowed_diff_away, props.yac_allowed_diff_home)
        props['yac_matchup'] = np.where(props.metric.isin(['receiving_yards', 'receptions']), props.yac_level - opponent_yac, np.nan)
    else:
        props['yac_matchup'] = np.nan
    if 'gl_share' in props.columns:
        props.loc[props.metric != 'rushing_yards', 'gl_share'] = np.nan
    if 'pressure_epa_prior' in props.columns and 'def_pressure_diff_away' in props.columns:
        opponent_pressure = np.where(props.side == 'home', props.def_pressure_diff_away, props.def_pressure_diff_home)
        props['pressure_matchup'] = np.where(props.metric == 'passing_yards', props.pressure_epa_prior * opponent_pressure, np.nan)
    else:
        props['pressure_matchup'] = np.nan
    if 'total_line' in props.columns and 'spread_line' in props.columns:
        implied = np.where(props.side == 'home', (props.total_line + props.spread_line) / 2, (props.total_line - props.spread_line) / 2)
        props['line_per_implied_point'] = np.where(implied > 0, props.line / implied, np.nan)
    else:
        props['line_per_implied_point'] = np.nan
    props['contract_year'] = [rs.contract_year(contracts.get(pid), int(season)) for pid, season in zip(props.player_id, props.season)]
    props['road_dome'] = np.where(props.side == 'away', props.dome, 0.0) if 'dome' in props.columns else np.nan
    props['altitude_visit'] = np.where((props.side == 'away') & (props.altitude_site == 1), 1.0, 0.0) if 'altitude_site' in props.columns else np.nan
    if 'home_short' in props.columns:
        props['short_week'] = np.where(props.side == 'home', props.home_short, props.away_short)
    else:
        props['short_week'] = np.nan
    props['third_road'] = np.where(props.side == 'away', props.third_straight_road, 0.0) if 'third_straight_road' in props.columns else np.nan
    if 'home_tz_short' in props.columns:
        props['tz_short'] = np.where(props.side == 'home', props.home_tz_short, props.away_tz_short)
    else:
        props['tz_short'] = np.nan
    props['line_move'] = np.where(props.open_line.notna(), props.line - props.open_line, np.nan)
    props['line_freeze'] = np.where(props.open_line.notna(), (props.line == props.open_line).astype(float), np.nan)
    if len(limited_players):
        flags = limited_players.rename(columns={'limited': 'limited_return_self'})
        props = props.merge(flags[['player_id', 'season', 'week', 'limited_return_self']], on=['player_id', 'season', 'week'], how='left')
        props['limited_return_self'] = props.limited_return_self.fillna(0)
    else:
        props['limited_return_self'] = np.nan
    # Teammate receivers out, and whether this player is the questionable WR1.
    props['teammate_wr_out'] = 0.0
    props['wr1_questionable_self'] = 0.0
    if 'home_wr1' in inj.columns:
        named = inj[['game_id', 'home_wr1', 'away_wr1', 'home_wr1_q', 'away_wr1_q', 'home_wr1_out', 'away_wr1_out',
                     'home_wr_out', 'away_wr_out']].drop_duplicates('game_id')
        props = props.merge(named, on='game_id', how='left')
        props['wr1_questionable_self'] = np.where(
            ((props.side == 'home') & (props.player_id == props.home_wr1) & (props.home_wr1_q == 1))
            | ((props.side == 'away') & (props.player_id == props.away_wr1) & (props.away_wr1_q == 1)),
            1.0, 0.0)
        props['teammate_wr_out'] = np.where(props.side == 'home', props.home_wr_out, props.away_wr_out).astype(float)
        home_self = (props.side == 'home') & (props.player_id == props.home_wr1) & (props.home_wr1_out == 1)
        away_self = (props.side == 'away') & (props.player_id == props.away_wr1) & (props.away_wr1_out == 1)
        props.loc[home_self | away_self, 'teammate_wr_out'] = props.loc[home_self | away_self, 'teammate_wr_out'] - 1
    return props


def _attach_props_vs_total(markets, props, wide):
    """Highest pass-yard line plus the rush-yard lines, divided by the game total. Both teams required."""
    markets = markets.copy()
    markets['props_vs_total'] = np.nan
    if props is None or len(props) == 0 or 'game_id' not in props.columns:
        return markets
    chunks = []
    usable = props.dropna(subset=['game_id', 'team', 'line'])
    for (game_id, team), group in usable.groupby(['game_id', 'team']):
        passes = group.loc[group.metric == 'passing_yards', 'line']
        rushes = group.loc[group.metric == 'rushing_yards', 'line']
        if len(passes) == 0 or len(rushes) == 0:
            continue
        chunks.append((game_id, float(passes.max() + rushes.sum())))
    if not chunks:
        return markets
    summed = pd.DataFrame(chunks, columns=['game_id', 'chunk']).groupby('game_id').agg(chunk=('chunk', 'sum'), teams=('chunk', 'size'))
    summed = summed[summed.teams == 2]
    totals = wide[['game_id', 'total_line']].drop_duplicates('game_id')
    summed = summed.join(totals.set_index('game_id'), how='left')
    summed['props_vs_total'] = np.where(summed.total_line > 0, summed.chunk / summed.total_line, np.nan)
    value = markets.game_id.map(summed.props_vs_total)
    markets.loc[markets.market == 'total', 'props_vs_total'] = value[markets.market == 'total'].to_numpy()
    return markets


def _prop_markets(props):
    rows = []
    for row in props.itertuples(index=False):
        item = row._asdict()
        item.update({
            'market': 'prop', 'cluster': item.get('game_id') or f"{item['season']}_{item['week']}_{item['player_id']}",
            'price_source': item.get('source'), 'metric': item.get('metric'),
        })
        rows.append(item)
    return pd.DataFrame(rows)


def _price_counts(markets):
    counts = markets.price_source.value_counts().to_dict() if 'price_source' in markets else {}
    by_market = markets.groupby('market').size().to_dict()
    by_season = markets[markets.season.isin(rs.TEST_SEASONS)].groupby(['season', 'market']).size().to_dict()
    return {'by_source': {str(k): int(v) for k, v in counts.items()},
            'by_market': {str(k): int(v) for k, v in by_market.items()},
            'by_season_market': {f'{a}-{b}': int(c) for (a, b), c in by_season.items()}}
