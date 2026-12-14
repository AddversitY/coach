"""Line-movement retest: does the way a line moved improve Coach's chance?

A comparison, not a pick. Nothing here changes a served chance.
``LINE_MOVEMENT_CANDIDATE`` stays False unless the gate below passes, and no
live code reads it yet.

Main
    Coach's served game chance as the weekly scorecard grades it
    (tools/accuracy_scorecard.game_lines): Coach's Line version 2 from the
    nflverse close, each week using a walk-forward fit trained only on
    earlier weeks. 2025 and 2026 only, because the walk-forward fits start
    after the 2024 season.

Candidate
    Main plus one fitted line-movement term on the log-odds scale. The
    week-by-week fit is ``model/gate_math.py``: ridge 1 on a standardized
    input, at least 120 earlier rows, same-week games never used. 2023 and
    2024 rows only train the fit. Their baseline is the nflverse no-vig close,
    because main has no out-of-sample forecast for them.

Features (one per market, chosen before any 2025 or 2026 score was read)
    spreads  open home line minus close home line (points toward home)
    totals   close total minus open total (points toward the over)
    h2h      no-vig home log-odds at the close minus at the open

The open and close come from ESPN's public odds API (logged out, no key),
cached by research/market-anchor/fetch_espn_openers.py in model/.cache (not
committed). ESPN gives no time stamp. ESPN BET posted weekly openers from
2024 through 2025 week 12. After that the provider is DraftKings, whose
"open" sits about 2.9 points from the 2026 close. That looks like a
look-ahead line, not a weekly opener, so a second variant uses ESPN BET opens
only.

Exploratory only. The target is the game result. The nflverse close sets
the grading threshold and main's input, and the ESPN open-to-close move is
the candidate's input. Nothing predicts the close or closing-line value.
ESPN gives no time stamp for its open or close, so it is not verified that
either was available by kickoff. A loss or a shuffled placebo cannot settle
that. The ESPN comparison is therefore reported as exploratory, and the
timing-verified result for 2025 and 2026 is unavailable.

Checkpoints (T-24h, T-6h, T-3h, T-90m, T-30m, T-10m)
    Only Coach's saved price snapshots (assets/price-history.json) have time
    stamps. They start on 2026-11-19. A snapshot time counts only where a
    book quoted both sides of a game market (both teams, or over and under at
    one line). A game has a checkpoint when such a snapshot was taken no
    later than the checkpoint and no more than ``window_minutes`` before it.
    It has a move only when the same book and market also quoted both sides
    at an earlier time. A missing checkpoint stays missing.

Gate
    ``gate_math.beats_main_each_season``: strictly lower Brier and log loss
    than main in 2025 and in 2026, at least 80 scored rows in each season.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from gate_math import (
    MIN_SEASON,
    MIN_TRAIN,
    RIDGE,
    TEST_SEASONS,
    beats_main_each_season,
    brier,
    finite,
    fit_offset,
    log_loss,
    logit,
    score_column,
    sigmoid,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import accuracy_scorecard as scorecard  # noqa: E402

# Off in every live path. It flips only if every required market passes.
LINE_MOVEMENT_CANDIDATE = False

MARKETS = ('spreads', 'totals', 'h2h')
FEATURES = {
    'spreads': 'spreadMoveHome',
    'totals': 'totalMove',
    'h2h': 'mlMoveHome',
}
TRAIN_ONLY_SEASONS = (2023, 2024)
VERIFIED_OPEN_PROVIDERS = ('ESPN BET',)
CHECKPOINTS = (
    ('T-24h', 24 * 60),
    ('T-6h', 6 * 60),
    ('T-3h', 3 * 60),
    ('T-90m', 90),
    ('T-30m', 30),
    ('T-10m', 10),
)
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 20261214
PLACEBO_SEED = 20261215
GAME_MARKETS = ('h2h', 'spreads', 'totals')


def window_minutes(checkpoint: int) -> float:
    """How stale a snapshot may be and still stand for this checkpoint.

    Half the checkpoint, at least 10 minutes. Set before any count was read.
    """
    return max(10.0, checkpoint / 2.0)


def _parse_time(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def american_chance(price):
    if not finite(price):
        return None
    value = float(price)
    if value == 0:
        return None
    if value < 0:
        return -value / (-value + 100.0)
    return 100.0 / (value + 100.0)


def no_vig_american(home, away):
    left, right = american_chance(home), american_chance(away)
    if left is None or right is None or left + right <= 0:
        return None
    return left / (left + right)


def espn_features(entry: dict | None) -> dict:
    """Open-to-close moves from one ESPN game. A missing number stays None."""
    out = {name: None for name in FEATURES.values()}
    out['provider'] = None
    out['espnCloseHomeSpread'] = None
    out['espnCloseTotal'] = None
    if not isinstance(entry, dict):
        return out
    opened = entry.get('open') or {}
    closed = entry.get('close') or {}
    out['provider'] = entry.get('provider')
    open_spread, close_spread = opened.get('homeSpread'), closed.get('homeSpread')
    if finite(open_spread) and finite(close_spread):
        out['spreadMoveHome'] = float(open_spread) - float(close_spread)
        out['espnCloseHomeSpread'] = float(close_spread)
    open_total, close_total = opened.get('total'), closed.get('total')
    if finite(open_total) and finite(close_total) and float(open_total) > 0 and float(close_total) > 0:
        out['totalMove'] = float(close_total) - float(open_total)
        out['espnCloseTotal'] = float(close_total)
    open_ml = no_vig_american(opened.get('homeMoneyline'), opened.get('awayMoneyline'))
    close_ml = no_vig_american(closed.get('homeMoneyline'), closed.get('awayMoneyline'))
    if open_ml is not None and close_ml is not None:
        out['mlMoveHome'] = float(logit(close_ml) - logit(open_ml))
    return out


def game_key_from_id(game_id: str):
    """nflverse game_id ``2025_01_AWAY_HOME`` as (season, week, away, home)."""
    parts = str(game_id).split('_')
    if len(parts) != 4:
        return None
    try:
        season, week = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    return season, week, scorecard.alias(parts[2]), scorecard.alias(parts[3])


def espn_table(document) -> dict:
    found = {}
    for game_id, entry in ((document or {}).get('games') or {}).items():
        key = game_key_from_id(game_id)
        if key is not None:
            found[key] = entry
    return found


def main_rows(official, schedule, model, closes, now, seasons=TEST_SEASONS):
    """Main's graded chance per game and market, exactly as the scorecard grades it."""
    rows = {}
    for season in seasons:
        lines, _ = scorecard.game_lines(closes, schedule, model, now, official=official, season=season)
        for line in lines:
            if line.get('result') not in (0, 1):
                continue
            parts = line['id'].split(':')
            key = (int(line['season']), int(line['week']), parts[3], parts[4])
            rows[(key, line['market'])] = {
                'main': float(line['coach']),
                'book': float(line['book']),
                'y': int(line['result']),
                'trainedThrough': tuple(line.get('trainedThrough') or ()),
                'closeSource': line.get('closeSource'),
            }
    return rows


def book_rows(official, seasons=TRAIN_ONLY_SEASONS):
    """The nflverse no-vig close for seasons main never forecast. Training only."""
    rows = {}
    for season in seasons:
        for key, game in scorecard.official_markets(official, season).items():
            home, away = game.get('home_score'), game.get('away_score')
            if home is None or away is None:
                continue
            margin = home - away
            points = home + away
            for market, agreed in (game.get('markets') or {}).items():
                if market == 'spreads':
                    edge = margin + agreed['line']
                elif market == 'totals':
                    edge = points - agreed['line']
                else:
                    edge = margin
                if abs(edge) <= 1e-9:
                    continue
                rows[(key, market)] = {
                    'main': None,
                    'book': float(agreed['chance']),
                    'y': 1 if edge > 0 else 0,
                    'trainedThrough': (),
                    'closeSource': 'nflverse',
                }
    return rows


def build_game_rows(espn, graded, *, verified_only=False):
    """One row per (game, market). ``base`` is main when main exists, else the book."""
    rows = []
    for (key, market), graded_row in sorted(graded.items()):
        season, week, away, home = key
        entry = espn.get(key)
        features = espn_features(entry)
        provider = features['provider']
        value = features[FEATURES[market]]
        if verified_only and provider not in VERIFIED_OPEN_PROVIDERS:
            value = None
        base = graded_row['main'] if graded_row['main'] is not None else graded_row['book']
        rows.append({
            'season': season,
            'week': week,
            'away': away,
            'home': home,
            'market': market,
            'base': base,
            'main': graded_row['main'],
            'book': graded_row['book'],
            'y': graded_row['y'],
            'move': value,
            'provider': provider,
            'trainedThrough': graded_row['trainedThrough'],
            'espnCloseHomeSpread': features['espnCloseHomeSpread'],
            'espnCloseTotal': features['espnCloseTotal'],
        })
    return rows


def walk_forward_rows(rows, value, baseline, outcome, seasons=TEST_SEASONS, min_train=MIN_TRAIN, ridge=RIDGE):
    """``gate_math.score_column`` that also returns every scored row.

    The fit, the folds and the sample floors are the same. A unit test checks
    that the season scores match score_column exactly.
    """
    usable = [
        row for row in rows
        if finite(row.get(value)) and finite(row.get(baseline)) and finite(row.get(outcome))
    ]
    by_week: dict[int, list] = {}
    for row in usable:
        by_week.setdefault(int(row['season']) * 100 + int(row['week']), []).append(row)
    scored = []
    folds = []
    for key in sorted(by_week):
        season = key // 100
        if season not in seasons:
            continue
        train = [row for week, group in by_week.items() if week < key for row in group]
        test = by_week[key]
        if len(train) < min_train or not test:
            continue
        raw = np.array([float(row[value]) for row in train], dtype=float)
        center = float(np.mean(raw))
        scale = float(np.std(raw))
        if not math.isfinite(scale) or scale < 1e-8:
            continue
        beta = fit_offset(
            [float(row[outcome]) for row in train],
            [float(row[baseline]) for row in train],
            ((raw - center) / scale).reshape(-1, 1),
            ridge,
        )
        test_raw = np.array([float(row[value]) for row in test], dtype=float)
        test_base = np.array([float(row[baseline]) for row in test], dtype=float)
        prediction = sigmoid(logit(test_base) + ((test_raw - center) / scale) * float(beta[0]))
        for row, chance in zip(test, prediction):
            scored.append({
                'season': season,
                'week': int(row['week']),
                'y': float(row[outcome]),
                'main': float(row[baseline]),
                'candidate': float(chance),
                'beta': float(beta[0]),
            })
        folds.append({
            'testKey': int(key),
            'maxTrainKey': int(max(week for week in by_week if week < key)),
            'nTrain': len(train),
        })
    return scored, folds


def season_blocks(scored, seasons=TEST_SEASONS):
    """Candidate and main blocks in the shape beats_main_each_season reads."""
    candidate, main = {}, {}
    for season in seasons:
        mine = [row for row in scored if row['season'] == season]
        if not mine:
            continue
        y = [row['y'] for row in mine]
        candidate[str(season)] = {
            'n': len(mine),
            'brier': brier(y, [row['candidate'] for row in mine]),
            'logLoss': log_loss(y, [row['candidate'] for row in mine]),
            # Mean over scored games, so a fold with more games counts more.
            # gate_math's meanBeta is a plain mean over folds instead.
            'meanBetaGameWeighted': float(np.mean([row['beta'] for row in mine])),
        }
        main[str(season)] = {
            'n': len(mine),
            'brier': brier(y, [row['main'] for row in mine]),
            'logLoss': log_loss(y, [row['main'] for row in mine]),
        }
    return candidate, main


def week_bootstrap(scored, season, draws=BOOTSTRAP_DRAWS, seed=BOOTSTRAP_SEED):
    """Standard error of candidate minus main, resampling whole weeks."""
    mine = [row for row in scored if row['season'] == season]
    weeks = sorted({row['week'] for row in mine})
    if len(weeks) < 2:
        return None
    by_week = {}
    for row in mine:
        by_week.setdefault(row['week'], []).append(row)
    sums = {}
    for week, group in by_week.items():
        y = np.array([row['y'] for row in group])
        cand = np.clip(np.array([row['candidate'] for row in group]), 1e-6, 1 - 1e-6)
        base = np.clip(np.array([row['main'] for row in group]), 1e-6, 1 - 1e-6)
        d_brier = float(np.sum((cand - y) ** 2 - (base - y) ** 2))
        d_log = float(np.sum(
            -(y * np.log(cand) + (1 - y) * np.log(1 - cand))
            + (y * np.log(base) + (1 - y) * np.log(1 - base))
        ))
        sums[week] = (d_brier, d_log, len(group))
    rng = np.random.default_rng(seed)
    out_b, out_l = [], []
    for _ in range(draws):
        picks = rng.choice(weeks, size=len(weeks), replace=True)
        total_b = sum(sums[week][0] for week in picks)
        total_l = sum(sums[week][1] for week in picks)
        count = sum(sums[week][2] for week in picks)
        out_b.append(total_b / count)
        out_l.append(total_l / count)
    return {'brierSE': float(np.std(out_b)), 'logLossSE': float(np.std(out_l)), 'weeks': len(weeks)}


def shuffled_within_week(rows, value, seed=PLACEBO_SEED):
    """Placebo: the same moves, shuffled among games of the same week."""
    rng = np.random.default_rng(seed)
    out = [dict(row) for row in rows]
    groups = {}
    for index, row in enumerate(out):
        if finite(row.get(value)):
            groups.setdefault((row['season'], row['week'], row['market']), []).append(index)
    for indexes in groups.values():
        values = [out[i][value] for i in indexes]
        rng.shuffle(values)
        for i, moved in zip(indexes, values):
            out[i][value] = moved
    return out


GATE_MATH_FIELDS = ('n', 'folds', 'brier', 'brierBaseline', 'logLoss', 'logLossBaseline')


def matches_score_column(official, candidate, main, folds, tolerance=1e-12):
    """True when every gate-math number this report relies on equals score_column's.

    Checks, per test season, the scored count, Brier and log loss for both
    the candidate and main, and the full fold list (test week, newest
    training week, training size).
    """
    if [dict(fold) for fold in official.get('folds') or []] != [dict(fold) for fold in folds]:
        return False
    for season in TEST_SEASONS:
        block = official['seasons'].get(str(season)) or {}
        mine, base = candidate.get(str(season)), main.get(str(season))
        if block.get('status') == 'unavailable' or block.get('n', 0) == 0:
            if mine is not None:
                return False
            continue
        if mine is None or base is None:
            return False
        if block['n'] != mine['n'] or block['n'] != base['n']:
            return False
        pairs = (
            (block['brier'], mine['brier']),
            (block['brierBaseline'], base['brier']),
            (block['logLoss'], mine['logLoss']),
            (block['logLossBaseline'], base['logLoss']),
        )
        if any(abs(left - right) >= tolerance for left, right in pairs):
            return False
    return True


def run_market(rows, market, *, label):
    mine = [row for row in rows if row['market'] == market]
    scored, folds = walk_forward_rows(mine, 'move', 'base', 'y')
    official = score_column(mine, 'move', 'base', 'y')
    candidate, main = season_blocks(scored)
    verdict = beats_main_each_season(candidate, main)
    seasons = {}
    for season in TEST_SEASONS:
        block = {'candidate': candidate.get(str(season)), 'main': main.get(str(season))}
        if block['candidate'] is None:
            block = {'status': 'unavailable', 'n': 0}
        else:
            block['status'] = 'scored'
            block['deltaBrier'] = block['candidate']['brier'] - block['main']['brier']
            block['deltaLogLoss'] = block['candidate']['logLoss'] - block['main']['logLoss']
            block['bootstrap'] = week_bootstrap(scored, season)
            block['meetsMinSeason'] = block['candidate']['n'] >= MIN_SEASON
        seasons[str(season)] = block
    matches = matches_score_column(official, candidate, main, folds)
    leaks = [fold for fold in folds if fold['maxTrainKey'] >= fold['testKey']]
    test_rows = [row for row in mine if row['season'] in TEST_SEASONS and finite(row.get('move'))]
    late_fit = [
        row for row in test_rows
        if not row['trainedThrough'] or tuple(row['trainedThrough']) >= (row['season'], row['week'])
    ]
    return {
        'label': label,
        'market': market,
        'feature': FEATURES[market],
        'rowsWithFeature': {
            str(season): sum(1 for row in mine if row['season'] == season and finite(row.get('move')))
            for season in (*TRAIN_ONLY_SEASONS, *TEST_SEASONS)
        },
        'mainRows': {
            str(season): sum(1 for row in mine if row['season'] == season and row['main'] is not None)
            for season in TEST_SEASONS
        },
        'seasons': seasons,
        'beatsMainEachSeason': bool(verdict),
        'matchesGateMathScoreColumn': bool(matches),
        'matchesGateMathScoreColumnFields': list(GATE_MATH_FIELDS),
        'folds': len(folds),
        'foldsTrainedOnSameOrLaterWeek': len(leaks),
        'mainForecastsFitOnSameOrLaterWeek': len(late_fit),
    }


def nflverse_lines(official):
    lines = {}
    for row in (official or {}).get('games') or []:
        try:
            key = (int(row['season']), int(row['week']), scorecard.alias(row['away']), scorecard.alias(row['home']))
        except (KeyError, TypeError, ValueError):
            continue
        lines[key] = (row.get('spreadLine'), row.get('totalLine'))
    return lines


def close_agreement_detail(espn, official, seasons=(*TRAIN_ONLY_SEASONS, *TEST_SEASONS)):
    lines = nflverse_lines(official)
    out = {}
    for season in seasons:
        same_spread = same_total = spread_n = total_n = 0
        for key, entry in espn.items():
            if key[0] != season or key not in lines:
                continue
            spread_line, total_line = lines[key]
            feats = espn_features(entry)
            if finite(spread_line) and finite(feats['espnCloseHomeSpread']):
                spread_n += 1
                same_spread += abs(feats['espnCloseHomeSpread'] + float(spread_line)) < 1e-9
            if finite(total_line) and finite(feats['espnCloseTotal']):
                total_n += 1
                same_total += abs(feats['espnCloseTotal'] - float(total_line)) < 1e-9
        out[str(season)] = {
            'spreadGames': spread_n,
            'spreadSameAsNflverse': same_spread,
            'totalGames': total_n,
            'totalSameAsNflverse': same_total,
        }
    return out


# ---------------------------------------------------------------- snapshots

def schedule_kickoffs(csv_path, schedule=None):
    """(season, away, home) -> (week, kickoff UTC, final score known).

    Kickoff times come from the nflverse CSV. A final score can also come
    from ``schedule`` (the merged schedule the scorecard grades with),
    because the CSV saved in the repo lags the results file.
    """
    finished = {
        (game['season'], game['week'], game['away'], game['home'])
        for game in (schedule or [])
        if game.get('home_score') is not None and game.get('away_score') is not None
    }
    found = {}
    text = Path(csv_path).read_text(encoding='utf-8')
    for game in scorecard.schedule_from_csv(text):
        final = game['home_score'] is not None and game['away_score'] is not None
        final = final or (game['season'], game['week'], game['away'], game['home']) in finished
        found[(game['season'], game['away'], game['home'])] = (game['week'], game['kickoff'], final)
    return found


def _season_of(kickoff):
    return kickoff.year if kickoff.month >= 3 else kickoff.year - 1


def two_sided(market, quotes):
    """True when one book's quotes at one time cover both sides of a game market.

    Two different outcomes with a usable price. Totals need the same line on
    both sides, and spreads need mirror lines (home -3 and away +3).
    """
    priced = [
        (outcome, line) for outcome, line, decimal in quotes
        if outcome and finite(decimal) and float(decimal) > 1.0
    ]
    for index, (left, left_line) in enumerate(priced):
        for right, right_line in priced[index + 1:]:
            if left == right:
                continue
            if market == 'h2h':
                return True
            if not finite(left_line) or not finite(right_line):
                continue
            if market == 'totals' and abs(float(left_line) - float(right_line)) < 1e-9:
                return True
            if market == 'spreads' and abs(float(left_line) + float(right_line)) < 1e-9:
                return True
    return False


def snapshot_times(observations, kickoffs, markets=GAME_MARKETS):
    """Per game: times strictly before the scheduled kickoff with a two-sided quote.

    ``times`` holds every such time. ``quotes`` maps (book, market) to the
    times that book quoted both sides of that market, so a move can be read
    from one book and market at two times. The kickoff is the schedule's,
    not the feed's, because the feed's start time drifts once a game begins.
    """
    raw = {}
    for row in observations or []:
        market = row.get('market')
        if market not in markets:
            continue
        at = _parse_time(row.get('at'))
        seen_kickoff = _parse_time(row.get('kickoff'))
        if at is None or seen_kickoff is None:
            continue
        away, home = scorecard.alias(row.get('away')), scorecard.alias(row.get('home'))
        season = _season_of(seen_kickoff)
        info = kickoffs.get((season, away, home))
        if info is None or info[1] is None:
            continue
        week, kickoff, final = info
        if abs((seen_kickoff - kickoff).total_seconds()) > 36 * 3600:
            continue
        if at >= kickoff:
            continue
        key = (season, week, away, home)
        raw.setdefault(key, {'kickoff': kickoff, 'final': final, 'quotes': {}})
        raw[key]['quotes'].setdefault((row.get('book'), market, at), []).append(
            (row.get('outcome'), row.get('line'), row.get('decimal'))
        )
    games = {}
    for key, bucket in raw.items():
        paired = {}
        for (book, market, at), quotes in bucket['quotes'].items():
            if two_sided(market, quotes):
                paired.setdefault((book, market), set()).add(at)
        if not paired:
            continue
        games[key] = {
            'kickoff': bucket['kickoff'],
            'final': bucket['final'],
            'times': sorted({at for times in paired.values() for at in times}),
            'quotes': {pair: sorted(times) for pair, times in paired.items()},
        }
    return games


def checkpoint_snapshot(times, kickoff, minutes):
    """The latest snapshot at or before kickoff - minutes, if inside the window."""
    cutoff = kickoff.timestamp() - minutes * 60
    eligible = [at for at in times if at.timestamp() <= cutoff]
    if not eligible:
        return None
    chosen = eligible[-1]
    if cutoff - chosen.timestamp() > window_minutes(minutes) * 60:
        return None
    return chosen


def paired_earlier(bucket, chosen):
    """(book, market, earlier time) pairs quoted both sides at ``chosen`` and earlier."""
    found = []
    for (book, market), times in sorted((bucket.get('quotes') or {}).items(), key=lambda item: str(item[0])):
        if chosen not in times:
            continue
        earlier = [at for at in times if at < chosen]
        if earlier:
            found.append((book, market, earlier[-1]))
    return found


def checkpoint_coverage(games, seasons=(2025, 2026)):
    """Games with a two-sided snapshot at each checkpoint, and a same-book move.

    A move needs one book and market with two-sided quotes both at the
    chosen snapshot and at an earlier time. The violation count checks only
    the selected snapshots: the chosen one must not be after the checkpoint,
    and its paired earlier one must be before it.
    """
    table = {}
    violations = 0
    for name, minutes in CHECKPOINTS:
        per = {}
        for season in seasons:
            have = move = graded = 0
            for (game_season, _week, _away, _home), bucket in games.items():
                if game_season != season:
                    continue
                chosen = checkpoint_snapshot(bucket['times'], bucket['kickoff'], minutes)
                if chosen is None:
                    continue
                if chosen.timestamp() > bucket['kickoff'].timestamp() - minutes * 60:
                    violations += 1
                have += 1
                pairs = paired_earlier(bucket, chosen)
                violations += sum(1 for _book, _market, earlier in pairs if earlier >= chosen)
                if pairs:
                    move += 1
                    if bucket['final']:
                        graded += 1
            per[str(season)] = {
                'gamesWithCheckpoint': have,
                'gamesWithSameBookMarketEarlierQuote': move,
                'gamesWithMoveAndResult': graded,
            }
        table[name] = per
    return table, violations


def prop_snapshot_coverage(observations, seasons=(2025, 2026)):
    """Prop sides with two or more saved prices before kickoff."""
    keys = {}
    for row in observations or []:
        market = str(row.get('market') or '')
        if not market.startswith('player_'):
            continue
        at, kickoff = _parse_time(row.get('at')), _parse_time(row.get('kickoff'))
        if at is None or kickoff is None or at >= kickoff:
            continue
        key = (_season_of(kickoff), row.get('eventId'), row.get('player'), market, row.get('outcome'), row.get('book'))
        keys.setdefault(key, set()).add(at)
    out = {}
    for season in seasons:
        mine = [times for key, times in keys.items() if key[0] == season]
        out[str(season)] = {
            'propSidesPriced': len(mine),
            'propSidesWithTwoOrMoreTimes': sum(1 for times in mine if len(times) >= 2),
        }
    return out


def prop_log_counts(asset_dir):
    """Logged prop alerts, and how many carry a scored closing-line comparison.

    ``prop-pricing`` saves ``closeChance`` and ``clv``. ``prop-consensus`` and
    ``prop-crossline`` save ``clv`` against the book consensus. A comparison
    counts when one of those is a number. No alert log stores a game result.
    """
    out = {}
    for name in ('prop-pricing', 'prop-consensus', 'prop-crossline'):
        path = Path(asset_dir) / f'{name}.json'
        try:
            alerts = json.loads(path.read_text()).get('alerts') or []
        except (OSError, ValueError):
            out[name] = 'unavailable'
            continue
        by_season = {}
        for alert in alerts:
            kickoff = _parse_time(alert.get('kickoff'))
            if kickoff is None:
                continue
            season = str(_season_of(kickoff))
            block = by_season.setdefault(season, {
                'alerts': 0, 'withScoredCloseComparison': 0, 'withGradedResult': 0,
            })
            block['alerts'] += 1
            bet = alert.get('bet') if isinstance(alert.get('bet'), dict) else {}
            if (
                finite(alert.get('clv')) or finite(alert.get('closeChance'))
                or finite(bet.get('closeChance')) or alert.get('clvStatus') == 'scored'
            ):
                block['withScoredCloseComparison'] += 1
            if any(key in alert for key in ('result', 'won', 'outcomeResult')):
                block['withGradedResult'] += 1
        out[name] = by_season
    return out


def prop_pricing_scorecard_counts(asset_dir):
    """``prop-pricing.json`` scorecard rows: one-hour chance, closing chance, result.

    ``coach`` is the no-vig consensus one hour before kickoff, ``prior`` the
    closing consensus at the same line, ``actual`` the final stat. Counted
    only. These rows cover 2026, so they cannot meet a two-season gate.
    """
    path = Path(asset_dir) / 'prop-pricing.json'
    try:
        rows = json.loads(path.read_text()).get('scorecardRows') or []
    except (OSError, ValueError):
        return 'unavailable'
    out = {}
    for row in rows:
        season = row.get('season')
        if season is None:
            continue
        block = out.setdefault(str(season), {
            'rows': 0, 'withOneHourChance': 0, 'withCloseChance': 0, 'withFinalResult': 0,
            'withAllThree': 0, 'allThreeAndOneHourDiffersFromClose': 0,
        })
        block['rows'] += 1
        hour, close = finite(row.get('coach')), finite(row.get('prior'))
        final = row.get('resultStatus') == 'final' and finite(row.get('actual'))
        block['withOneHourChance'] += hour
        block['withCloseChance'] += close
        block['withFinalResult'] += final
        if hour and close and final:
            block['withAllThree'] += 1
            if abs(float(row['coach']) - float(row['prior'])) > 1e-12:
                block['allThreeAndOneHourDiffersFromClose'] += 1
    return out


# ---------------------------------------------------------------- report

def build_report(*, espn_doc, official, model, history, schedule, kickoffs, now, asset_dir):
    espn = espn_table(espn_doc)
    graded = main_rows(official, schedule, model, history.get('closes') or [], now)
    graded.update(book_rows(official))
    variants = {}
    for label, verified_only in (('allEspnOpens', False), ('espnBetOpensOnly', True)):
        rows = build_game_rows(espn, graded, verified_only=verified_only)
        variants[label] = {market: run_market(rows, market, label=label) for market in MARKETS}
        for block in variants[label].values():
            block['timing'] = 'unverified'
            block['role'] = 'exploratory'
    rows = build_game_rows(espn, graded)
    placebo = {}
    for market in MARKETS:
        shuffled = shuffled_within_week([row for row in rows if row['market'] == market], 'move')
        placebo[market] = run_market(shuffled, market, label='placebo')
    providers = {}
    for key, entry in espn.items():
        if key[0] in (*TRAIN_ONLY_SEASONS, *TEST_SEASONS):
            name = (entry or {}).get('provider') or 'none'
            providers.setdefault(str(key[0]), {}).setdefault(name, 0)
            providers[str(key[0])][name] += 1
    snapshots = snapshot_times(history.get('observations'), kickoffs)
    coverage, violations = checkpoint_coverage(snapshots)
    main_counts = {}
    for season in TEST_SEASONS:
        main_counts[str(season)] = {
            market: sum(1 for (key, mk), row in graded.items() if key[0] == season and mk == market and row['main'] is not None)
            for market in MARKETS
        }
    open_close = {}
    for season in (*TRAIN_ONLY_SEASONS, *TEST_SEASONS):
        open_close[str(season)] = {
            market: sum(
                1 for row in rows
                if row['season'] == season and row['market'] == market and finite(row.get('move'))
            )
            for market in MARKETS
        }
    required_pass = all(variants['allEspnOpens'][market]['beatsMainEachSeason'] for market in MARKETS)
    return {
        'schema': 'coach-line-movement-retest-v1',
        'framing': 'A comparison, not a pick.',
        'candidateServed': LINE_MOVEMENT_CANDIDATE,
        'anyMarketPasses': {
            label: {market: block['beatsMainEachSeason'] for market, block in markets.items()}
            for label, markets in variants.items()
        },
        'allMarketsPass': required_pass,
        'espnComparison': 'exploratory: ESPN gives no time stamp for its open or close, so availability by kickoff is not verified',
        'timingVerifiedResult': {
            '2025': 'unavailable',
            '2026': 'unavailable',
            'reason': 'no time-stamped open and close for enough games; ESPN has no time stamps and Coach snapshots start 2026-11-19',
        },
        'gate': 'model/gate_math.py beats_main_each_season, seasons 2025 and 2026, min 80 per season',
        'main': 'tools/accuracy_scorecard.game_lines: Coach Line v2 from the nflverse close, walk-forward fit per week',
        'mainGradedRows': main_counts,
        'espnProviders': providers,
        'openToCloseRows': open_close,
        'espnCloseAgreement': close_agreement_detail(espn, official),
        'checkpointCoverage': coverage,
        'checkpointWindow': 'latest snapshot at or before the checkpoint, at most max(10, checkpoint/2) minutes older',
        'checkpointPairing': 'a move needs the same book and market quoting both sides at the chosen snapshot and at an earlier time',
        'selectedSnapshotTimestampViolations': violations,
        'snapshotGames': {
            str(season): sum(1 for key in snapshots if key[0] == season) for season in TEST_SEASONS
        },
        'snapshotGamesByWeek': {
            str(season): {
                str(week): sum(1 for key in snapshots if key[:2] == (season, week))
                for week in sorted({key[1] for key in snapshots if key[0] == season})
            }
            for season in TEST_SEASONS
        },
        'snapshotFirstAt': min((min(b['times']) for b in snapshots.values() if b['times']), default=None),
        'propSnapshotCoverage': prop_snapshot_coverage(history.get('observations')),
        'propAlertLogs': prop_log_counts(asset_dir),
        'propPricingScorecardRows': prop_pricing_scorecard_counts(asset_dir),
        'propGate': {
            '2025': 'unavailable',
            '2026': 'unavailable',
            'reason': 'no 2025 prop prices; the 2026 rows are counted, not scored against a two-season gate',
        },
        'variants': variants,
        'placeboShuffledWithinWeek': placebo,
    }


def _json_default(value):
    if isinstance(value, datetime):
        return value.isoformat().replace('+00:00', 'Z')
    if isinstance(value, tuple):
        return list(value)
    raise TypeError(type(value))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Line-movement retest against main. A comparison, not a pick.')
    parser.add_argument('--espn', default=str(ROOT / 'model' / '.cache' / 'espn-lines.json'))
    parser.add_argument('--closing-lines', default=str(ROOT / 'assets' / 'closing-lines.json'))
    parser.add_argument('--model', default=str(ROOT / 'assets' / 'nfl-model.json'))
    parser.add_argument('--history', default=str(ROOT / 'assets' / 'price-history.json'))
    parser.add_argument('--results', default=str(ROOT / 'assets' / 'nfl-history.json'))
    parser.add_argument('--schedule-csv', default=str(ROOT / 'tools' / 'nfl-games-source.csv'))
    parser.add_argument('--now', default='2026-12-14T00:00:00Z')
    parser.add_argument('--output', default=str(ROOT / 'research' / 'line-movement-retest' / 'results.json'))
    args = parser.parse_args(argv)
    espn_path = Path(args.espn)
    espn_doc = json.loads(espn_path.read_text()) if espn_path.exists() else {'games': {}}
    official = json.loads(Path(args.closing_lines).read_text())
    model = json.loads(Path(args.model).read_text())
    history = json.loads(Path(args.history).read_text())
    csv_schedule = scorecard.schedule_from_csv(Path(args.schedule_csv).read_text(encoding='utf-8'))
    results = scorecard.schedule_from_history(json.loads(Path(args.results).read_text()))
    schedule = scorecard.merge_schedule(csv_schedule, results)
    report = build_report(
        espn_doc=espn_doc,
        official=official,
        model=model,
        history=history,
        schedule=schedule,
        kickoffs=schedule_kickoffs(args.schedule_csv, schedule),
        now=_parse_time(args.now),
        asset_dir=ROOT / 'assets',
    )
    report['espnSource'] = 'unavailable' if not espn_doc.get('games') else espn_doc.get('source')
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, default=_json_default) + '\n')
    print(json.dumps({
        'allMarketsPass': report['allMarketsPass'],
        'anyMarketPasses': report['anyMarketPasses'],
        'candidateServed': report['candidateServed'],
    }, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
