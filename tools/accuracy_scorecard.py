"""Weekly accuracy scorecard.

After a game finishes, the forecast and the sportsbook's no-vig closing
chance are scored on the same line. A lower Brier score or log loss is closer
to what happened.

Where game closes come from, best first. Each line records the provider in
`closeSource`:

1. ``nflverse``: the official nflverse closing line and prices
   (assets/closing-lines.json, refreshed by tools/closing_lines.py).
2. ``saved-pre-kickoff-snapshot``: Coach's own saved book prices, only when
   the last one was saved no more than MAX_SAVED_CLOSE_MINUTES before kickoff.
   An older price is not a close and is not used.

A week with no saved close stays unavailable. A chance that was not saved,
and cannot be computed from the served model and the saved close, is left
out. Nothing here is a bet, a unit, a bankroll, or an edge.

Game chances use Coach's Line version 2: the no-vig close, plus rest and
travel when the schedule and the stadium longitude were knowable before
kickoff, then the recalibration. Every game is graded out of sample: the
nudge weights and the recalibration come from the walk-forward fit for that
game's week (assets/nfl-model.json ``v2.walkForward``), which saw only weeks
before it. A game with no such fit is not graded. Each game line records
``trainedThrough``, the last week its weights were allowed to see. A usual quarterback, no weighted
outs, and no saved weather forecast add zero, which is what version 2
already does on an ordinary week. Coach's saved prop chances use closing
prices and a blend weight fitted on the same sample. The one-hour sportsbook
consensus is reported under its own source. Prop closes come from the PropLine
sample or the prop-pricing log.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import urllib.request
from collections import defaultdict
from datetime import date, datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SCHEMA = 'coach-accuracy-scorecard-v1'
EASTERN = ZoneInfo('America/New_York')
SCHEDULE_URL = (
    'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv'
)
ALIASES = {'LA': 'LAR', 'OAK': 'LV', 'SD': 'LAC', 'STL': 'LAR', 'JAC': 'JAX', 'WSH': 'WAS'}
# A saved snapshot is only a stand-in for the close when it was taken this
# close to kickoff. The T-3h capture slot is the earliest one that qualifies.
MAX_SAVED_CLOSE_MINUTES = 180
CLOSE_NFLVERSE = 'nflverse'
# Game lines graded with weights fit only on earlier weeks.
GAME_SOURCE = 'walk-forward-v2'
# Graded with the published fit, which had already seen the game. Only used
# while assets/nfl-model.json predates the walk-forward block.
LEGACY_SOURCE = 'served-v2'
SAMPLE_GAMES = 'out-of-sample: weights fit only on earlier weeks'
SAMPLE_PROPS = (
    'retrospective, in-sample comparison using closing prices and a blend weight fitted on the same sample'
)
SAMPLE_CONSENSUS = 'no-vig sportsbook consensus as of one hour before kickoff'
SAMPLE_LEGACY = 'in-sample: published weights refit on every finished game'
LEAN_FAMILIES = ('spreads', 'totals')
LEAN_KEYS = ('leanHits', 'leanMisses', 'leanHitRate')
LEAN_NOTE = (
    'Spreads and totals only: the side Coach\'s chance put above 50%, graded at '
    'the closing line. On a spread the no-vig close is usually near 50%, so this '
    'is mostly the small nudges and the calibration. It is not a betting record '
    '(a -110 price needs about 52.4% to break even). This is a comparison, not a pick.'
)
CLOSE_SAVED = 'saved-pre-kickoff-snapshot'
CLOSE_PROPLINE = 'propline'
CLOSE_PROP_PRICING = 'prop-pricing'
PROP_SOURCE = 'served-prop'
CONSENSUS_SOURCE = 'one-hour-consensus'
PROP_PAIRING_VERSION = 1
FAMILIES = ('spreads', 'totals', 'h2h', 'props')
FAMILY_LABELS = {
    'spreads': 'spreads',
    'totals': 'totals',
    'h2h': 'moneylines',
    'props': 'priced props',
}

# Full names match the prices The Odds API stores on a side.
NAMES = {
    'ARI': 'Arizona Cardinals', 'ATL': 'Atlanta Falcons', 'BAL': 'Baltimore Ravens',
    'BUF': 'Buffalo Bills', 'CAR': 'Carolina Panthers', 'CHI': 'Chicago Bears',
    'CIN': 'Cincinnati Bengals', 'CLE': 'Cleveland Browns', 'DAL': 'Dallas Cowboys',
    'DEN': 'Denver Broncos', 'DET': 'Detroit Lions', 'GB': 'Green Bay Packers',
    'HOU': 'Houston Texans', 'IND': 'Indianapolis Colts', 'JAX': 'Jacksonville Jaguars',
    'KC': 'Kansas City Chiefs', 'LV': 'Las Vegas Raiders', 'LAC': 'Los Angeles Chargers',
    'LAR': 'Los Angeles Rams', 'MIA': 'Miami Dolphins', 'MIN': 'Minnesota Vikings',
    'NE': 'New England Patriots', 'NO': 'New Orleans Saints', 'NYG': 'New York Giants',
    'NYJ': 'New York Jets', 'PHI': 'Philadelphia Eagles', 'PIT': 'Pittsburgh Steelers',
    'SF': 'San Francisco 49ers', 'SEA': 'Seattle Seahawks', 'TB': 'Tampa Bay Buccaneers',
    'TEN': 'Tennessee Titans', 'WAS': 'Washington Commanders',
}


def alias(team):
    if not team:
        return None
    text = str(team).strip().upper()
    return ALIASES.get(text, text)


def normal_cdf(x):
    """Same Abramowitz-Stegun approximation as Coach's Line version 2."""
    if x >= 8:
        return 1.0
    if x <= -8:
        return 0.0
    z = abs(x)
    t = 1.0 / (1.0 + 0.2316419 * z)
    density = 0.3989422804014327 * math.exp(-0.5 * z * z)
    poly = t * (
        0.319381530
        + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429)))
    )
    tail = density * poly
    return 1.0 - tail if x >= 0 else tail


def no_vig(decimal, other):
    """Proportional no-vig chance of the first price. Missing side stays missing."""
    try:
        left = float(decimal)
        right = float(other)
    except (TypeError, ValueError):
        return None
    if left <= 1 or right <= 1:
        return None
    implied_left = 1.0 / left
    implied_right = 1.0 / right
    total = implied_left + implied_right
    if total <= 0:
        return None
    return implied_left / total


def shifted_probability(market, delta_points, sigma):
    if sigma <= 0 or market is None or not math.isfinite(market):
        return None
    base = min(0.98, max(0.02, market))
    shift = normal_cdf(delta_points / sigma) - 0.5
    return min(0.98, max(0.02, base + shift))


def apply_platt(probability, intercept, slope):
    if probability is None:
        return None
    p = min(1.0 - 1e-6, max(1e-6, probability))
    logit = math.log(p / (1.0 - p))
    linear = max(-20.0, min(20.0, intercept + slope * logit))
    return 1.0 / (1.0 + math.exp(-linear))


def scale_and_cap(parts, scales, cap):
    if len(parts) != len(scales):
        raise ValueError('Each nudge needs one scale')
    scaled = [float(part) * float(scale) for part, scale in zip(parts, scales)]
    total = sum(scaled)
    if abs(total) > cap and abs(total) > 1e-12:
        factor = cap / abs(total)
        scaled = [part * factor for part in scaled]
    return scaled


def rest_points(days):
    if days is None:
        return 0.0
    if days <= 5:
        return max(-2.0, (days - 7) * 0.45)
    if days >= 10:
        return min(0.8, (days - 7) * 0.15)
    return 0.0


# Research candidate from ideas/CONSENSUS.md IDEA 2, disabled. When True,
# game lines would grade travel from dated home bases at the scheduled venue
# (corrected_travel_points) instead of the published final team map. It stays
# False until the corrected model passes the verified gate in both seasons.
TRAVEL_CANDIDATE = False


def points_from_zones(zones):
    """Same shape as model/nfl_model_v2.points_from_zones."""
    if zones is None or not math.isfinite(float(zones)):
        return 0.0
    if abs(zones) < 1.5:
        return 0.0
    return max(-1.0, min(1.0, 0.35 * zones))


def travel_points(away_lon, game_lon):
    """Main's travel: the away team's unwrapped trip. Unchanged."""
    if away_lon is None or game_lon is None:
        return 0.0
    return points_from_zones((game_lon - away_lon) / 15.0)


def corrected_travel_points(schedule, away, home, kickoff_day, game=None):
    """Candidate travel points for one game, or (0.0, reason) when unavailable.

    Home bases come only from schedule rows played before ``kickoff_day``:
    finished, non-neutral home games at a domestic venue, plus relocations
    from their known dates (model/required_inputs.HomeBases). The venue is the
    game's own scheduled stadium. The published final team map is not read.
    Returns (points, reason).
    """
    import sys as _sys

    model_dir = str(Path(__file__).resolve().parents[1] / 'model')
    if model_dir not in _sys.path:
        _sys.path.insert(0, model_dir)
    from required_inputs import HomeBases, corrected_travel
    from weather import scheduled_venue

    if kickoff_day is None or game is None:
        return 0.0, 'venue_unknown'
    bases = HomeBases()
    earlier = sorted(
        (row for row in schedule if row.get('date') is not None and row['date'] < kickoff_day),
        key=lambda row: row['date'],
    )
    for row in earlier:
        if row.get('home_score') is None or row.get('away_score') is None:
            continue
        bases.observe(
            row['home'],
            scheduled_venue(row.get('stadium'), row.get('stadium_id')),
            row['date'],
            row.get('neutral'),
        )
    zones, reason = corrected_travel(
        scheduled_venue(game.get('stadium'), game.get('stadium_id')),
        game.get('neutral'),
        bases.base(away, kickoff_day),
        bases.base(home, kickoff_day),
    )
    return points_from_zones(zones), reason


def log_loss(probability, outcome):
    p = min(1.0 - 1e-6, max(1e-6, float(probability)))
    y = float(outcome)
    return -(y * math.log(p) + (1.0 - y) * math.log(1.0 - p))


def _round(value):
    if value is None:
        return None
    return round(float(value), 6)


def _count(value):
    number = _num(value)
    if number is None:
        return 0
    return int(number)


def _num(value):
    if value is None or value == '':
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _parse_time(value):
    if not value:
        return None
    text = str(value).strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def eastern_day(value):
    parsed = _parse_time(value) if not isinstance(value, datetime) else value
    if parsed is None:
        return None
    return parsed.astimezone(EASTERN).date()


def blank_tally():
    return {
        'picks': 0,
        'pushes': 0,
        'coachBrier': 0.0,
        'bookBrier': 0.0,
        'coachLogLoss': 0.0,
        'bookLogLoss': 0.0,
        'coachCloser': 0,
        'bookCloser': 0,
        'same': 0,
        'waiting': 0,
        'leanHits': 0,
        'leanMisses': 0,
    }


def add_line(tally, line):
    result = line.get('result')
    if result == 'push':
        tally['pushes'] += 1
        return
    if result not in (0, 1):
        tally['waiting'] += 1
        return
    probability = line.get('probability', line.get('coach'))
    book = line.get('book')
    if probability is None or book is None:
        return
    tally['picks'] += 1
    tally['coachBrier'] += (probability - result) ** 2
    tally['bookBrier'] += (book - result) ** 2
    tally['coachLogLoss'] += log_loss(probability, result)
    tally['bookLogLoss'] += log_loss(book, result)
    if probability > 0.5:
        tally['leanHits' if result == 1 else 'leanMisses'] += 1
    elif probability < 0.5:
        tally['leanHits' if result == 0 else 'leanMisses'] += 1
    forecast_error = abs(probability - result)
    book_error = abs(book - result)
    if abs(forecast_error - book_error) <= 1e-12:
        tally['same'] += 1
    elif forecast_error < book_error:
        tally['coachCloser'] += 1
    else:
        tally['bookCloser'] += 1


def finish_tally(tally, *, status, season, week=None, families=None):
    picks = tally['picks']
    row = {
        'picks': picks,
        'pushes': tally['pushes'],
        'coachCloser': tally['coachCloser'],
        'bookCloser': tally['bookCloser'],
        'same': tally['same'],
        'waiting': tally['waiting'],
        'coachBrier': _round(tally['coachBrier'] / picks) if picks else None,
        'bookBrier': _round(tally['bookBrier'] / picks) if picks else None,
        'coachLogLoss': _round(tally['coachLogLoss'] / picks) if picks else None,
        'bookLogLoss': _round(tally['bookLogLoss'] / picks) if picks else None,
        # The side Coach's chance leaned to (above 50%), graded at the close.
        # A record, not a pick: it is not a bet and says nothing about price.
        'leanHits': tally['leanHits'],
        'leanMisses': tally['leanMisses'],
        'leanHitRate': (
            _round(tally['leanHits'] / (tally['leanHits'] + tally['leanMisses']))
            if tally['leanHits'] + tally['leanMisses']
            else None
        ),
    }
    if families is not None:
        row['families'] = families
    if picks:
        row['status'] = 'scored'
    elif status == 'pending':
        row['status'] = 'pending'
    else:
        row['status'] = 'unavailable'
    row['sentence'] = sentence(row, season=season, week=week)
    return row


def _loss_order(row):
    """Put the lower log loss first. Equal values stay side by side."""
    coach = row.get('coachLogLoss')
    book = row.get('bookLogLoss')
    if coach is None or book is None or book <= coach:
        return (book, coach, 'books', 'Coach')
    return (coach, book, 'Coach', 'books')


def sentence(row, *, season, week=None):
    """Plain language. The first number is the closer chance. Lower is better."""
    status = row.get('status')
    scope = 'This season' if week is None else f'Week {week}'
    if status == 'unavailable':
        if row.get('reason') == 'push':
            if week is None:
                return 'This season is unavailable. Every saved line pushed, so there is no score.'
            return f'Week {week} is unavailable. Every saved line pushed, so there is no score.'
        if row.get('reason') == 'no-chance':
            if week is None:
                return (
                    'This season is unavailable. Closing prices are saved, and '
                    "Coach's chance on those lines was not saved."
                )
            return (
                f'Week {week} is unavailable. Closing prices are saved, and '
                "Coach's chance on those lines was not saved."
            )
        if row.get('reason') == 'no-fit':
            if week is None:
                return (
                    'This season is unavailable. Closing prices are saved, and '
                    'no fit from earlier weeks is published yet to grade those games fairly.'
                )
            return (
                f'Week {week} is unavailable. Closing prices are saved, and no fit '
                'from earlier weeks is published yet to grade those games fairly.'
            )
        if week is None:
            return (
                'This season is unavailable. No finished week has a saved '
                'closing price and a final result.'
            )
        return (
            f'Week {week} is unavailable. No closing prices were saved for that week.'
        )
    if status == 'pending' or not row.get('picks'):
        if week is None:
            return (
                'This season is unavailable. Closing prices are saved, and '
                'no final result is in yet.'
            )
        return (
            f'Week {week} is unavailable until those games finish. Closing '
            'prices are saved, and no final result is in yet.'
        )
    coach = row['coachBrier']
    book = row['bookBrier']
    if coach is None or book is None:
        if week is None:
            return 'This season is unavailable.'
        return f'Week {week} is unavailable.'
    coach_text = f'{coach:.3f}'
    book_text = f'{book:.3f}'
    gap = abs(coach - book)
    if coach_text == book_text:
        lead = f'{scope} Coach and the books were equally accurate: {coach_text} (lower is better).'
    elif book < coach:
        word = 'slightly ' if gap < 0.01 else ''
        lead = (
            f'{scope} the books were {word}more accurate: {book_text} vs {coach_text} '
            '(lower is better).'
        )
    else:
        word = 'slightly ' if gap < 0.01 else ''
        lead = (
            f'{scope} Coach was {word}more accurate: {coach_text} vs {book_text} '
            '(lower is better).'
        )
    loss_order = _loss_order(row)
    loss = ''
    if loss_order[0] is not None and loss_order[1] is not None:
        first = f'{loss_order[0]:.3f}'
        second = f'{loss_order[1]:.3f}'
        if first == second:
            loss = f' Log loss was {first} for both.'
        else:
            loss = f' Log loss was {first} vs {second}, {loss_order[2]} first.'
    lines = (
        f' {row["picks"]} lines. Coach was closer on {row["coachCloser"]} '
        f'and the books on {row["bookCloser"]}.'
    )
    tied = ''
    if row.get('same'):
        tied = f' They matched on {row["same"]}.'
    missing = _missing_clause(row.get('families'))
    waiting = ''
    families = row.get('families') or {}
    pending = [
        FAMILY_LABELS[key]
        for key in FAMILIES
        if families.get(key, {}).get('status') == 'pending'
    ]
    if pending:
        if len(pending) == 1:
            names = pending[0]
        else:
            names = ', '.join(pending[:-1]) + ' and ' + pending[-1]
        waiting = f' {names[0].upper()}{names[1:]} are still waiting on a final result.'
    elif row.get('waiting'):
        waiting = ' Some saved prices are still waiting on a final result.'
    prop_note = ''
    if families.get('props', {}).get('picks'):
        prop_note = " Coach's prop scores are in-sample and use closing prices."
    return (
        f'{lead}{loss}{lines}{tied}{missing}{waiting}{prop_note} '
        'This compares chances with the closing price. It is not a pick.'
    )


def _missing_clause(families):
    if not families:
        return ''
    missing = [
        FAMILY_LABELS[key]
        for key in FAMILIES
        if families.get(key, {}).get('status') == 'unavailable'
    ]
    if not missing or len(missing) == len(FAMILIES):
        return ''
    if len(missing) == 1:
        names = missing[0]
    else:
        names = ', '.join(missing[:-1]) + ' and ' + missing[-1]
    return f' {names[0].upper()}{names[1:]} are unavailable.'


def _half(point):
    return round(float(point) * 2.0) / 2.0


def _family(market):
    if market in ('spreads', 'totals', 'h2h'):
        return market
    if str(market).startswith('player_') or market in (
        'passing_yards', 'rushing_yards', 'receiving_yards', 'receptions',
    ):
        return 'props'
    return None


def load_json(path):
    file = Path(path)
    if not file.exists():
        return None
    return json.loads(file.read_text())


def schedule_from_history(payload):
    games = []
    for row in (payload or {}).get('games') or []:
        played = _schedule_game(
            season=row.get('season'),
            week=row.get('week'),
            day=row.get('date'),
            away=row.get('away'),
            home=row.get('home'),
            home_score=row.get('homeScore'),
            away_score=row.get('awayScore'),
        )
        if played:
            games.append(played)
    return games


def schedule_from_csv(text):
    games = []
    for row in csv.DictReader(io.StringIO(text)):
        if row.get('game_type') not in (None, '', 'REG'):
            continue
        played = _schedule_game(
            season=row.get('season'),
            week=row.get('week'),
            day=row.get('gameday'),
            away=row.get('away_team'),
            home=row.get('home_team'),
            home_score=row.get('home_score'),
            away_score=row.get('away_score'),
            clock=row.get('gametime'),
        )
        if played:
            # Venue and neutral-site flag, read only by the travel candidate.
            played['stadium'] = row.get('stadium') or None
            played['stadium_id'] = row.get('stadium_id') or None
            location = str(row.get('location') or '').strip().lower()
            played['neutral'] = True if location == 'neutral' else False if location == 'home' else None
            games.append(played)
    return games


def _kickoff_utc(played_on, clock):
    """nflverse gameday and gametime are Eastern. Unknown stays None."""
    try:
        hour, minute = str(clock).strip().split(':')[:2]
        local = datetime.combine(played_on, time(int(hour), int(minute)), tzinfo=EASTERN)
    except (TypeError, ValueError):
        return None
    return local.astimezone(timezone.utc)


def _schedule_game(*, season, week, day, away, home, home_score, away_score, clock=None):
    try:
        season = int(season)
        week = int(week)
        played_on = date.fromisoformat(str(day)[:10])
    except (TypeError, ValueError):
        return None
    away_code = alias(away)
    home_code = alias(home)
    if away_code not in NAMES or home_code not in NAMES:
        return None
    return {
        'season': season,
        'week': week,
        'date': played_on,
        'away': away_code,
        'home': home_code,
        'home_score': _score(home_score),
        'away_score': _score(away_score),
        'kickoff': _kickoff_utc(played_on, clock),
    }


def _score(value):
    number = _num(value)
    if number is None:
        return None
    if abs(number - round(number)) > 1e-6 or number < 0 or number > 100:
        return None
    return int(round(number))


def fetch_schedule(url=SCHEDULE_URL, timeout=20):
    request = urllib.request.Request(url, headers={'User-Agent': 'CoachResearch/1.0'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return schedule_from_csv(response.read().decode('utf-8', 'replace'))


def merge_schedule(primary, fallback):
    """Prefer a row that has a final score. Do not invent one."""
    merged = {}
    for source in (fallback or [], primary or []):
        for game in source:
            key = (game['season'], game['week'], game['away'], game['home'])
            current = merged.get(key)
            if current is None:
                merged[key] = dict(game)
                continue
            if current['home_score'] is None and game['home_score'] is not None:
                merged[key] = dict(game)
            elif current['date'] != game['date'] and game['home_score'] is not None:
                merged[key] = dict(game)
            if merged[key].get('kickoff') is None:
                merged[key]['kickoff'] = current.get('kickoff') or game.get('kickoff')
    return list(merged.values())


def _result_index(schedule):
    found = {}
    for game in schedule:
        found[(game['season'], game['week'], game['away'], game['home'])] = game
    return found


def _rest_days(schedule, team, kickoff_day):
    earlier = [
        game['date']
        for game in schedule
        if kickoff_day is not None
        and game['date'] < kickoff_day
        and team in (game['away'], game['home'])
    ]
    if not earlier:
        return None
    return (kickoff_day - max(earlier)).days


def _model_bits(model):
    version = (model or {}).get('v2') or {}
    scales = version.get('scales') or {}
    cover = version.get('coverCalibration') or {}
    total = version.get('totalCalibration') or {}
    try:
        parsed = {
            'sigma': float(version['sigma']),
            'totalSigma': float(version.get('totalSigma') or version['sigma']),
            'marginCap': float(version.get('marginCap') or 4),
            'totalCap': float(version.get('totalCap') or 6),
            'scales': [float(scales[key]) for key in ('qb', 'injury', 'rest', 'travel')],
            'totalScales': [
                float(scales[key]) for key in ('weather', 'injuryTotal', 'qbTotal')
            ],
            'cover': (float(cover.get('intercept') or 0), float(cover.get('slope') or 1)),
            'total': (float(total.get('intercept') or 0), float(total.get('slope') or 1)),
            'lon': {
                team: _num((context or {}).get('homeLon'))
                for team, context in (version.get('teams') or {}).items()
            },
        }
    except (KeyError, TypeError, ValueError):
        return None
    numbers = [
        parsed['sigma'], parsed['totalSigma'], parsed['marginCap'], parsed['totalCap'],
        *parsed['scales'], *parsed['totalScales'], *parsed['cover'], *parsed['total'],
    ]
    if not all(math.isfinite(value) for value in numbers):
        return None
    if parsed['sigma'] <= 0 or parsed['totalSigma'] <= 0:
        return None
    return parsed


def _week_key(pair):
    """A ``[season, week]`` pair of whole numbers, or None. Nothing else is read."""
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        return None
    if not all(isinstance(value, int) and not isinstance(value, bool) for value in pair):
        return None
    return int(pair[0]), int(pair[1])


def has_walk_forward(model):
    """True when the model file publishes walk-forward fits (any newer trainer does)."""
    block = ((model or {}).get('v2') or {}).get('walkForward')
    return isinstance(block, dict)


def _fold_bits(model, travel_candidate=False):
    """Walk-forward weights, oldest first, as ``[(trainedThrough, bits)]``.

    Each entry is one fit from model/nfl_model_v2.walk_forward_v2. It saw
    only games up to and including ``trainedThrough``. An entry that cannot
    be read is skipped, never guessed.

    With ``travel_candidate`` the published final team longitudes are left
    out (``lon`` is empty): they were fit after every graded week, so the
    candidate rebuilds each week's home bases from the schedule instead.
    """
    base = _model_bits(model)
    if base is None:
        return []
    if travel_candidate:
        base = dict(base)
        base['lon'] = {}
    block = ((model or {}).get('v2') or {}).get('walkForward') or {}
    folds = []
    for entry in block.get('folds') or []:
        if not isinstance(entry, dict):
            continue
        through = _week_key(entry.get('trainedThrough'))
        scales = entry.get('scales') or {}
        cover = entry.get('coverCalibration') or {}
        total = entry.get('totalCalibration') or {}
        try:
            bits = dict(base)
            bits['scales'] = [float(scales[key]) for key in ('qb', 'injury', 'rest', 'travel')]
            bits['totalScales'] = [
                float(scales[key]) for key in ('weather', 'injuryTotal', 'qbTotal')
            ]
            bits['cover'] = (float(cover['intercept']), float(cover['slope']))
            bits['total'] = (float(total['intercept']), float(total['slope']))
        except (KeyError, TypeError, ValueError):
            continue
        numbers = bits['scales'] + bits['totalScales'] + list(bits['cover']) + list(bits['total'])
        if through is None or not all(math.isfinite(value) for value in numbers):
            continue
        bits['trainedThrough'] = through
        folds.append((through, bits))
    folds.sort(key=lambda item: item[0])
    return folds


def _bits_for_week(folds, season, week):
    """The newest fit that ended before this game's week, or None.

    Weeks sort as (season, week), so a fit trained through Week 12 can grade
    Week 13 and later, and never Week 12 itself.
    """
    chosen = None
    for through, bits in folds:
        if through < (int(season), int(week)):
            chosen = bits
        else:
            break
    return chosen


def _schedule_index(schedule):
    index = {}
    for game in schedule or []:
        index.setdefault((game['away'], game['home']), []).append(game)
    return index


def _place_by_schedule(index, away, home, kickoff):
    """A saved price with no week label belongs to the scheduled game it kicks off in."""
    candidates = index.get((away, home))
    day = eastern_day(kickoff)
    if not candidates or day is None:
        return None
    best = min(candidates, key=lambda game: abs((game['date'] - day).days))
    if abs((best['date'] - day).days) > 1:
        return None
    return best['season'], best['week']


def _group_games(closes, schedule=None):
    """Group saved prices by game. A price with no week label is placed by team and date.

    The Odds API rows carry a hash event id, not nflverse:season_week_away_home,
    so most saved prices have no season or week. Without the schedule match
    they were dropped, and a finished week looked as if no price was saved.
    """
    index = _schedule_index(schedule)
    labeled = {}
    for row in closes:
        away = alias(row.get('away'))
        home = alias(row.get('home'))
        kick = row.get('kickoff')
        if row.get('season') and row.get('week') and away and home and kick:
            labeled[(away, home, kick)] = (int(row['season']), int(row['week']))
    games = {}
    for row in closes:
        if row.get('market') not in ('spreads', 'totals', 'h2h'):
            continue
        away = alias(row.get('away'))
        home = alias(row.get('home'))
        kick = row.get('kickoff')
        if not away or not home or not kick:
            continue
        placed = labeled.get((away, home, kick))
        if placed is None and row.get('season') and row.get('week'):
            placed = (int(row['season']), int(row['week']))
        if placed is None:
            placed = _place_by_schedule(index, away, home, kick)
        if placed is None:
            continue
        season, week = placed
        key = (season, week, away, home)
        bucket = games.setdefault(key, {'kickoff': kick, 'rows': []})
        bucket['rows'].append(row)
        if kick < bucket['kickoff']:
            bucket['kickoff'] = kick
    return games


def _book_pairs(rows, left_name, right_name, *, lined, market=None):
    if market is None:
        market = 'totals' if (left_name, right_name) == ('Over', 'Under') else 'spreads'
    books = {}
    for row in rows:
        outcome = str(row.get('outcome') or '')
        if outcome not in (left_name, right_name):
            continue
        decimal = _num(row.get('decimal'))
        if decimal is None or decimal <= 1:
            continue
        side = books.setdefault(str(row.get('book') or '').lower(), {})
        current = side.get(outcome)
        if current is None or str(row.get('at') or '') >= str(current.get('at') or ''):
            side[outcome] = row
    pairs = []
    for book, sides in books.items():
        left = sides.get(left_name)
        right = sides.get(right_name)
        if left is None or right is None:
            continue
        left_line = _num(left.get('line'))
        right_line = _num(right.get('line'))
        if lined:
            if left_line is None or right_line is None:
                continue
            difference = left_line + right_line if market == 'spreads' else left_line - right_line
            if abs(difference) > 0.11:
                continue
            point = _half(left_line)
        else:
            point = None
        chance = no_vig(left.get('decimal'), right.get('decimal'))
        if chance is None:
            continue
        pairs.append({'book': book, 'line': point, 'chance': chance})
    return pairs


def _consensus(pairs):
    if not pairs:
        return None
    pinnacle = [row for row in pairs if row['book'] == 'pinnacle']
    if pinnacle:
        pinnacle.sort(key=lambda row: (row['line'] is None, row['line'] or 0, row['book']))
        chosen = pinnacle[0]
        return {'line': chosen['line'], 'chance': chosen['chance'], 'source': 'pinnacle'}
    if pairs[0]['line'] is None:
        chance = sum(row['chance'] for row in pairs) / len(pairs)
        return {'line': None, 'chance': chance, 'source': 'books'}
    counts = {}
    for row in pairs:
        counts.setdefault(row['line'], []).append(row)
    best = max(counts, key=lambda line: (len(counts[line]), -abs(line)))
    chosen = counts[best]
    chance = sum(row['chance'] for row in chosen) / len(chosen)
    return {'line': best, 'chance': chance, 'source': 'books'}


def _margin_residual(bits, schedule, away, home, kickoff_day, travel_game=None):
    """Margin and total residuals. ``travel_game`` (the scheduled game row)
    switches travel to the corrected candidate; None keeps main's travel."""
    home_rest = rest_points(_rest_days(schedule, home, kickoff_day))
    away_rest = rest_points(_rest_days(schedule, away, kickoff_day))
    if travel_game is None:
        travel = travel_points(bits['lon'].get(away), bits['lon'].get(home))
    else:
        travel, _reason = corrected_travel_points(schedule, away, home, kickoff_day, travel_game)
    # Quarterback and injuries stay zero: those snapshots were not saved.
    # Weather stays zero: no pre-kickoff forecast was saved for the total.
    parts = scale_and_cap(
        [0.0, 0.0, home_rest - away_rest, travel],
        bits['scales'],
        bits['marginCap'],
    )
    total_parts = scale_and_cap([0.0, 0.0, 0.0], bits['totalScales'], bits['totalCap'])
    return sum(parts), sum(total_parts)


def american_to_decimal(odds):
    value = _num(odds)
    if value is None or abs(value) < 100:
        return None
    return 1.0 + value / 100.0 if value > 0 else 1.0 + 100.0 / abs(value)


def official_markets(document, season):
    """No-vig closes from nflverse rows. A market with a missing price is left out.

    nflverse spread_line is the home margin the close expected, so the home
    line (the number added to the home margin) is its negative.
    """
    found = {}
    if season is None:
        return found
    for row in (document or {}).get('games') or []:
        try:
            if int(row['season']) != int(season):
                continue
            week = int(row['week'])
        except (KeyError, TypeError, ValueError):
            continue
        away = alias(row.get('away'))
        home = alias(row.get('home'))
        if away not in NAMES or home not in NAMES:
            continue
        markets = {}
        spread = _num(row.get('spreadLine'))
        chance = no_vig(
            american_to_decimal(row.get('homeSpreadOdds')),
            american_to_decimal(row.get('awaySpreadOdds')),
        )
        if spread is not None and chance is not None:
            markets['spreads'] = {'line': 0.0 - spread, 'chance': chance, 'source': CLOSE_NFLVERSE}
        total = _num(row.get('totalLine'))
        chance = no_vig(
            american_to_decimal(row.get('overOdds')),
            american_to_decimal(row.get('underOdds')),
        )
        if total is not None and chance is not None:
            markets['totals'] = {'line': total, 'chance': chance, 'source': CLOSE_NFLVERSE}
        chance = no_vig(
            american_to_decimal(row.get('homeMoneyline')),
            american_to_decimal(row.get('awayMoneyline')),
        )
        if chance is not None:
            markets['h2h'] = {'line': None, 'chance': chance, 'source': CLOSE_NFLVERSE}
        found[(int(season), week, away, home)] = {
            'home_score': _score(row.get('homeScore')),
            'away_score': _score(row.get('awayScore')),
            'markets': markets,
        }
    return found


def fallback_markets(document, season):
    """Saved-snapshot closes that tools/closing_lines.py stored in the file."""
    found = {}
    if season is None:
        return found
    for row in (document or {}).get('fallbackCloses') or []:
        try:
            if int(row['season']) != int(season):
                continue
            key = (int(season), int(row['week']), alias(row['away']), alias(row['home']))
            market = row['market']
        except (KeyError, TypeError, ValueError):
            continue
        chance = _num(row.get('chance'))
        if market not in ('spreads', 'totals', 'h2h') or chance is None or not 0 < chance < 1:
            continue
        found.setdefault(key, {})[market] = {
            'line': _num(row.get('line')),
            'chance': chance,
            'source': row.get('closeBook') or 'books',
            'minutes': _num(row.get('minutesBeforeKickoff')),
        }
    return found


def _saved_agreed(game, kickoff, market, *, fresh_only):
    """The saved books' consensus close for one market, with how old it was.

    [fresh_only] keeps prices saved before kickoff and no more than
    MAX_SAVED_CLOSE_MINUTES earlier. A game that has not been played yet is
    read without that limit, only to know a close is coming.
    """
    rows = [row for row in game['rows'] if row.get('market') == market]
    if fresh_only:
        if kickoff is None:
            return None
        fresh = []
        for row in rows:
            at = _parse_time(row.get('at'))
            if at is None or at >= kickoff:
                continue
            if (kickoff - at).total_seconds() / 60.0 > MAX_SAVED_CLOSE_MINUTES:
                continue
            fresh.append(row)
        rows = fresh
    home = game['home']
    away = game['away']
    if market == 'totals':
        left, right, lined = 'Over', 'Under', True
    elif market == 'spreads':
        left, right, lined = NAMES[home], NAMES[away], True
    else:
        left, right, lined = NAMES[home], NAMES[away], False
    agreed = _consensus(_book_pairs(rows, left, right, lined=lined, market=market))
    if agreed is None:
        return None
    latest = max((_parse_time(row.get('at')) for row in rows if _parse_time(row.get('at'))), default=None)
    if kickoff is not None and latest is not None:
        agreed['minutes'] = round((kickoff - latest).total_seconds() / 60.0, 1)
    else:
        agreed['minutes'] = None
    return agreed


def _saved_games(closes, schedule):
    """Saved-price groups with the game's own home and away codes and real kickoff."""
    results = _result_index(schedule)
    games = {}
    for key, bucket in _group_games(closes, schedule).items():
        season, week, away, home = key
        scheduled = results.get(key) or {}
        kickoff = scheduled.get('kickoff') or _parse_time(bucket['kickoff'])
        games[key] = {
            'rows': bucket['rows'],
            'home': home,
            'away': away,
            'kickoff': kickoff,
        }
    return games


def _usable_close(agreed, market):
    """A close needs a chance strictly between 0 and 1, and a line on spreads and totals."""
    if not isinstance(agreed, dict):
        return False
    chance = _num(agreed.get('chance'))
    if chance is None or not math.isfinite(chance) or not 0 < chance < 1:
        return False
    if market in ('spreads', 'totals'):
        line = _num(agreed.get('line'))
        if line is None or not math.isfinite(line):
            return False
    return True


def _close_for(verified, stored, saved, kickoff, market):
    """The close for one market, best source first, as (close, closeSource) or (None, None)."""
    agreed = ((verified or {}).get('markets') or {}).get(market)
    if _usable_close(agreed, market):
        return agreed, CLOSE_NFLVERSE
    agreed = (stored or {}).get(market)
    if _usable_close(agreed, market):
        return agreed, CLOSE_SAVED
    if saved:
        agreed = _saved_agreed(saved, kickoff, market, fresh_only=True)
        if _usable_close(agreed, market):
            return agreed, CLOSE_SAVED
    return None, None


def game_lines(
    closes, schedule, model, now, official=None, season=None, no_fit=None,
    travel_candidate=TRAVEL_CANDIDATE,
):
    """Graded game lines and the weeks still waiting on a result.

    ``no_fit``, when given, collects (season, week, market) for finished
    games that have a usable close but no walk-forward fit from before their
    week. Those are
    left ungraded rather than graded by a fit that already saw them.
    """
    legacy = not has_walk_forward(model)
    folds = _fold_bits(model, travel_candidate=travel_candidate)
    published = _model_bits(model) if legacy else None
    results = _result_index(schedule)
    saved_games = _saved_games(closes, schedule)
    official_games = official_markets(official, season)
    fallback_games = fallback_markets(official, season)
    lines = []
    waiting_keys = set()
    keys = set(saved_games) | set(official_games) | set(fallback_games)
    for key in sorted(keys):
        season_id, week, away, home = key
        saved = saved_games.get(key)
        verified = official_games.get(key)
        stored = fallback_games.get(key)
        final = results.get(key) or {}
        home_score = final.get('home_score')
        away_score = final.get('away_score')
        if home_score is None or away_score is None:
            home_score = (verified or {}).get('home_score')
            away_score = (verified or {}).get('away_score')
        kickoff = final.get('kickoff') or (saved or {}).get('kickoff')
        if kickoff is None and final.get('date') is not None:
            kickoff = datetime.combine(final['date'], time(0, 0), tzinfo=timezone.utc)
        played = home_score is not None and away_score is not None
        finished = played and (kickoff is None or kickoff <= now)
        # An older model file has no walk-forward fits. Until the trainer
        # reruns, grade with the published fit and label the line in-sample.
        bits = published if legacy else _bits_for_week(folds, season_id, week)
        if bits is None:
            if not finished and saved:
                waiting_keys.add((season_id, week))
            elif finished and no_fit is not None:
                for market in ('spreads', 'totals', 'h2h'):
                    if _close_for(verified, stored, saved, kickoff, market)[0] is not None:
                        no_fit.add((season_id, week, market))
            continue
        specs = (
            ('spreads', NAMES[home], NAMES[away], True),
            ('totals', 'Over', 'Under', True),
            ('h2h', NAMES[home], NAMES[away], False),
        )
        day = final.get('date') or (eastern_day(kickoff) if kickoff else None)
        residual, total_residual = _margin_residual(
            bits, schedule, away, home, day,
            travel_game=(final or {'neutral': None}) if travel_candidate and not legacy else None,
        )
        for market, _left, _right, _lined in specs:
            if not finished:
                if saved and _saved_agreed(saved, kickoff, market, fresh_only=False):
                    waiting_keys.add((season_id, week, market))
                continue
            agreed, close_source = _close_for(verified, stored, saved, kickoff, market)
            if agreed is None:
                continue
            if market == 'spreads':
                margin = home_score - away_score
                cover = margin + agreed['line']
                if abs(cover) <= 1e-9:
                    result = 'push'
                else:
                    result = 1 if cover > 0 else 0
                coach = apply_platt(
                    shifted_probability(agreed['chance'], residual, bits['sigma']),
                    bits['cover'][0],
                    bits['cover'][1],
                )
            elif market == 'totals':
                total = home_score + away_score - agreed['line']
                if abs(total) <= 1e-9:
                    result = 'push'
                else:
                    result = 1 if total > 0 else 0
                coach = apply_platt(
                    shifted_probability(agreed['chance'], total_residual, bits['totalSigma']),
                    bits['total'][0],
                    bits['total'][1],
                )
            else:
                if home_score == away_score:
                    result = 'push'
                else:
                    result = 1 if home_score > away_score else 0
                coach = shifted_probability(agreed['chance'], residual, bits['sigma'])
            if coach is None:
                continue
            line_label = 'ml' if agreed['line'] is None else f'{agreed["line"]:.1f}'
            row = {
                'id': f'game:{season_id}:{week}:{away}:{home}:{market}:{line_label}',
                'season': season_id,
                'week': week,
                'family': market,
                'market': market,
                'coach': _round(coach),
                'book': _round(agreed['chance']),
                'result': result,
                'frozen': True,
                'source': LEGACY_SOURCE if legacy else GAME_SOURCE,
                'outOfSample': not legacy,
                'trainedThrough': None if legacy else list(bits['trainedThrough']),
                'closeSource': close_source,
            }
            if close_source == CLOSE_SAVED:
                row['closeBook'] = agreed.get('source')
                row['closeMinutesBeforeKickoff'] = agreed.get('minutes')
            lines.append(row)
    return lines, waiting_keys


def fallback_closes(closes, schedule, season, official=None, now=None):
    """Saved-snapshot closes for finished games that nflverse has no close for.

    One row per game and market. Used by tools/closing_lines.py to keep the
    fallback in the file, clearly labeled, after the saved prices age out.
    """
    results = _result_index(schedule)
    official_games = official_markets(official, season)
    rows = []
    for key, saved in sorted(_saved_games(closes, schedule).items()):
        season_id, week, away, home = key
        if season_id != season:
            continue
        final = results.get(key) or {}
        if final.get('home_score') is None or final.get('away_score') is None:
            continue
        kickoff = saved['kickoff']
        if kickoff is None or kickoff > (now or datetime.now(timezone.utc)):
            continue
        have = ((official_games.get(key) or {}).get('markets')) or {}
        for market in ('spreads', 'totals', 'h2h'):
            if market in have:
                continue
            agreed = _saved_agreed(saved, kickoff, market, fresh_only=True)
            if agreed is None:
                continue
            rows.append({
                'season': season_id,
                'week': week,
                'away': away,
                'home': home,
                'market': market,
                'line': agreed['line'],
                'chance': _round(agreed['chance']),
                'closeSource': CLOSE_SAVED,
                'closeBook': agreed['source'],
                'minutesBeforeKickoff': agreed.get('minutes'),
            })
    return rows


def _prop_key(row):
    try:
        line = float(row['line'])
        if not math.isfinite(line):
            return None
        return (
            int(row['season']),
            int(row['week']),
            str(row['playerId']),
            str(row['metric']),
            line,
        )
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _prop_groups(rows):
    groups = defaultdict(list)
    for row in rows or []:
        key = _prop_key(row)
        if key is not None and key[3] != 'anytime_td':
            live = row.get('source') == CLOSE_PROP_PRICING
            group = groups[key, live]
            if row not in group:
                group.append(row)
    return groups


def _prop_pairs(closes, forecasts):
    """Match saved references or recover the order from a complete legacy group."""
    fields = ('prior', 'eventId', 'team', 'opponent', 'player')
    references = [
        {field: forecast[field] for field in fields if forecast.get(field) is not None}
        for forecast in forecasts
    ]
    if not any(references):
        # Both legacy exporters write forecasts in close order. A partial
        # group cannot identify which duplicate close a forecast used.
        if len(closes) == len(forecasts):
            yield from zip(closes, forecasts)
        return
    for forecast, reference in zip(forecasts, references):
        if reference:
            matches = [
                close for close in closes
                if all(close.get(field) == value for field, value in reference.items())
            ]
            if len(matches) == 1:
                yield matches[0], forecast


def prop_lines(props, chances):
    closes_by_key = _prop_groups(props)
    chosen = {}
    for (key, live), forecasts in _prop_groups(chances).items():
        closes = closes_by_key.get((key, live), [])
        pairs = _prop_pairs(closes, forecasts)
        if not live and not closes:
            # Export-specific references describe the original close. For a
            # cross-source comparison, the exact line must match uniquely.
            live_closes = closes_by_key.get((key, True), [])
            if len(live_closes) == len(forecasts) == 1:
                pairs = zip(live_closes, forecasts)
        season, week, player, metric, line = key
        row_id = f'prop:{season}:{week}:{player}:{metric}:{_half(line):.1f}'
        for close, forecast in pairs:
            probability = _num(forecast.get('coach'))
            book = _num(close.get('prior'))
            actual = _num(close.get('actual'))
            if probability is None or not 0 < probability < 1 or book is None or not 0 < book < 1:
                continue
            if actual is None or not math.isfinite(actual):
                continue
            result = 'push' if abs(actual - line) <= 1e-9 else int(actual > line)
            # Each line counts once. Prefer a paired Coach forecast, then
            # a close with Pinnacle, more books, and fewer stale quotes.
            rank = (
                not live,
                close.get('pinnacle') is not None,
                _count(close.get('books')),
                -_count(close.get('stale')),
            )
            current = chosen.get(row_id)
            if current is None or rank >= current[0]:
                chosen[row_id] = (rank, {
                    'id': row_id,
                    'season': season,
                    'week': week,
                    'family': 'props',
                    'market': metric,
                    ('probability' if live else 'coach'): _round(probability),
                    'book': _round(book),
                    'result': result,
                    'frozen': True,
                    'source': CONSENSUS_SOURCE if live else PROP_SOURCE,
                    'closeSource': close.get('source') or CLOSE_PROPLINE,
                })
    return [built for _, built in chosen.values()]


def _saved_weeks(closes, props, schedule=None):
    weeks = set()
    for season, week, _away, _home in _group_games(closes, schedule):
        weeks.add((season, week))
    for row in props or []:
        try:
            weeks.add((int(row['season']), int(row['week'])))
        except (KeyError, TypeError, ValueError):
            continue
    return weeks


def _logic_id(row):
    """One game market is one line, even if a later close reprint moves the number."""
    text = str(row.get('id') or '')
    if text.startswith('game:'):
        parts = text.split(':')
        if len(parts) >= 6:
            return ':'.join(parts[:6])
    return text


def _unsourced_game_row(row):
    return str(row.get('id') or '').startswith('game:') and not row.get('closeSource')


def _in_sample_game_row(row):
    """A game line graded before the walk-forward weights existed.

    Those used the published weights, refit on every finished game, so a past
    week was graded by a fit that had already seen it. Grade them again.
    """
    if not str(row.get('id') or '').startswith('game:'):
        return False
    return row.get('source') != GAME_SOURCE or row.get('outOfSample') is not True


def _newer_fit(fresh, prior):
    """True when the fresh game line was graded by a newer earlier-weeks fit.

    Both are out of sample. The newest fit allowed for the week is the one the
    scorecard documents, so a line graded while a refit was late is redone.
    """
    if not str(fresh.get('id') or '').startswith('game:'):
        return False
    new_cut = _week_key(fresh.get('trainedThrough'))
    old_cut = _week_key(prior.get('trainedThrough'))
    if new_cut is None:
        return False
    return old_cut is None or new_cut > old_cut


def _freeze(previous, fresh, *, regrade_in_sample=True):
    """A stored chance stays. A corrected result may replace a missing one.

    Once walk-forward fits exist, a stored in-sample game line is graded again.
    Old prop rows are rebuilt from the saved forecast and close inputs.
    """
    previous = previous or {}
    rebuild_props = previous.get('propPairingVersion') != PROP_PAIRING_VERSION
    stored = {}
    for row in previous.get('lines') or []:
        if _unsourced_game_row(row):
            # Written before closeSource existed. Those closes were whatever
            # was saved last, sometimes days before kickoff. Grade them again.
            continue
        if regrade_in_sample and _in_sample_game_row(row):
            continue
        if row.get('family') == 'props' and (rebuild_props or not row.get('closeSource')):
            continue
        key = _logic_id(row)
        if key and row.get('probability', row.get('coach')) is not None and row.get('book') is not None:
            stored[key] = row
    kept = []
    seen = set()
    for row in fresh:
        key = _logic_id(row)
        prior = stored.get(key)
        if prior is not None and not (
            _newer_fit(row, prior)
            or (row.get('source') == PROP_SOURCE and prior.get('source') == CONSENSUS_SOURCE)
        ):
            merged = dict(prior)
            merged['frozen'] = True
            if str(merged.get('id') or '').startswith('game:') and merged.get('source') != GAME_SOURCE:
                # Kept only while the model file has no walk-forward fits.
                merged['outOfSample'] = False
            if prior.get('result') not in (0, 1, 'push'):
                merged['result'] = row['result']
            kept.append(merged)
        else:
            kept.append(row)
        seen.add(key)
    for key, prior in stored.items():
        if key not in seen and prior.get('result') in (0, 1, 'push'):
            if str(prior.get('id') or '').startswith('game:') and prior.get('source') != GAME_SOURCE:
                prior = {**prior, 'outOfSample': False}
            kept.append(prior)
    kept.sort(key=lambda row: (row['season'], row['week'], row['id']))
    return kept


def build_scorecard(
    *, closes, schedule, model, props, chances, previous, now, season, official=None,
):
    if season is None:
        dated = [game['season'] for game in schedule]
        season = max(dated) if dated else None
    fresh = []
    no_fit = set()
    game_rows, waiting = game_lines(
        closes, schedule, model, now, official=official, season=season, no_fit=no_fit,
    )
    fresh.extend(game_rows)
    fresh.extend(prop_lines(props, chances))
    out_of_sample = has_walk_forward(model)
    lines = _freeze(previous, fresh, regrade_in_sample=out_of_sample)
    saved = _saved_weeks(closes, props, schedule)
    open_families = {}
    for key in waiting:
        if len(key) == 2:
            open_families.setdefault(key, set()).update(FAMILIES)
        elif len(key) == 3:
            open_families.setdefault((key[0], key[1]), set()).add(key[2])
    settled_props = set()
    for row in props or []:
        if row.get('actual') is None:
            # A live priced prop with a saved close waits for its box score.
            if row.get('source') == CLOSE_PROP_PRICING:
                try:
                    open_families.setdefault((int(row['season']), int(row['week'])), set()).add('props')
                except (KeyError, TypeError, ValueError):
                    pass
            continue
        try:
            settled_props.add((int(row['season']), int(row['week'])))
        except (KeyError, TypeError, ValueError):
            continue
    seasons = {row[0] for row in saved}
    seasons.update(row['season'] for row in lines)
    if season is None:
        season = max(seasons) if seasons else None
    # The weekly and season-to-date sentences describe Coach's accuracy.
    season_lines = [
        row for row in lines
        if (season is None or row['season'] == season) and row.get('source') != CONSENSUS_SOURCE
    ]
    weeks_present = {row[1] for row in saved if row[0] == season}
    weeks_present.update(row['week'] for row in season_lines)
    no_fit_weeks = {}
    for key in no_fit:
        no_fit_weeks.setdefault((key[0], key[1]), set()).add(key[2])
    weeks_present.update(week for season_id, week in no_fit_weeks if season_id == season)
    schedule_weeks = [
        game['week']
        for game in schedule
        if game['season'] == season and game['home_score'] is not None
    ]
    upper = max(schedule_weeks + list(weeks_present), default=0)
    if upper:
        weeks_present.update(range(1, upper + 1))
    week_rows = []
    for week in sorted(weeks_present):
        week_lines = [row for row in season_lines if row['week'] == week]
        opened = open_families.get((season, week), set())
        waiting_week = any(key[0] == season and key[1] == week for key in waiting)
        decided = any(row.get('result') in (0, 1) for row in week_lines)
        pushed = any(row.get('result') == 'push' for row in week_lines)
        if decided:
            status, reason = 'pending', 'no-result'
        elif waiting_week:
            status, reason = 'pending', 'no-result'
        elif pushed:
            status, reason = 'unavailable', 'push'
        elif (season, week) in settled_props and not week_lines:
            status, reason = 'unavailable', 'no-chance'
        elif opened:
            status, reason = 'pending', 'no-result'
        elif (season, week) in no_fit_weeks:
            status, reason = 'unavailable', 'no-fit'
        else:
            status, reason = 'unavailable', 'no-close'
        built = _week_row(
            week_lines,
            status=status,
            season=season,
            week=week,
            open_families=opened,
        )
        built['reason'] = reason
        for family in no_fit_weeks.get((season, week), ()):
            block = built['families'].get(family) or {}
            if not block.get('picks'):
                # A close is saved, but no fit from earlier weeks exists to grade it.
                block['reason'] = 'no-fit'
        built['sentence'] = sentence(built, season=season, week=week)
        skipped = sorted(
            family for family in no_fit_weeks.get((season, week), ())
            if not (built['families'].get(family) or {}).get('picks')
        )
        if built.get('status') == 'scored' and skipped:
            labels = [FAMILY_LABELS[family] for family in skipped]
            names = labels[0] if len(labels) == 1 else ', '.join(labels[:-1]) + ' and ' + labels[-1]
            built['sentence'] += (
                f' {names[0].upper()}{names[1:]} are not graded yet: no fit from earlier weeks is published.'
            )
        built['closeSources'] = _close_sources(week_lines)
        week_rows.append(built)
    season_open = set()
    for (season_id, _week), families in open_families.items():
        if season_id == season:
            season_open.update(families)
    season_row = _week_row(
        [row for row in season_lines if row.get('result') in (0, 1, 'push')],
        status='pending' if season_open else 'unavailable',
        season=season,
        week=None,
        open_families=season_open,
    )
    season_row['closeSources'] = _close_sources(season_lines)
    if season_row['status'] != 'scored':
        if any(row['status'] == 'pending' for row in week_rows):
            season_row['reason'] = 'no-result'
            season_row['status'] = 'pending'
        elif any(row.get('reason') == 'no-chance' for row in week_rows):
            season_row['reason'] = 'no-chance'
            season_row['status'] = 'unavailable'
        elif any(row.get('reason') == 'no-fit' for row in week_rows):
            season_row['reason'] = 'no-fit'
            season_row['status'] = 'unavailable'
        else:
            season_row['reason'] = 'no-close'
        season_row['sentence'] = sentence(season_row, season=season, week=None)
    elif any(row['status'] == 'pending' for row in week_rows):
        if 'waiting on a final result' not in season_row['sentence']:
            season_row['sentence'] = season_row['sentence'].replace(
                ' This compares',
                ' Later weeks with a saved close are still waiting on a final result. This compares',
                1,
            )
    return {
        'schema': SCHEMA,
        'propPairingVersion': PROP_PAIRING_VERSION,
        'updatedAt': now.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z'),
        'season': season,
        'notice': (
            'Brier and log loss compare Coach\'s chance with the book\'s no-vig '
            'closing chance on the same line. Lower is better. '
            + (
                'Game lines are a walk-forward backtest: each game is graded with '
                'weights fit only on earlier weeks (the model design itself was set '
                'in November 2026), using rest and travel only. '
                if out_of_sample
                else 'Game lines are still graded with the published weights, which '
                'already saw those games, so past weeks are in-sample until the '
                'model is refit. '
            )
            + 'A week with no saved close, or no fit from earlier weeks, is '
            'unavailable. Coach\'s prop scores are retrospective, in-sample '
            'comparisons using closing prices and a blend weight fitted on the '
            'same sample. The prop tables also score the no-vig sportsbook '
            'consensus as of one hour before kickoff. This is a comparison, not a pick.'
        ),
        'gameSampleStatus': 'out-of-sample' if out_of_sample else 'in-sample-pending-refit',
        'modelAsOf': (model or {}).get('asOf'),
        'sample': {
            'spreads': SAMPLE_GAMES if out_of_sample else SAMPLE_LEGACY,
            'totals': SAMPLE_GAMES if out_of_sample else SAMPLE_LEGACY,
            'h2h': SAMPLE_GAMES if out_of_sample else SAMPLE_LEGACY,
            'props': SAMPLE_PROPS,
            'one-hour-consensus': SAMPLE_CONSENSUS,
        },
        'leanNote': LEAN_NOTE,
        'closeSourceNote': (
            'Each game line says where its close came from: nflverse (the '
            'official closing line and prices) or a saved pre-kickoff snapshot '
            'of the books, used only when that snapshot was taken within '
            f'{MAX_SAVED_CLOSE_MINUTES} minutes of kickoff. Game chances are '
            "Coach's Line version 2 worked out from the close after the game, "
            'with rest and travel only (quarterback, injury and weather nudges '
            'are zero because those pre-kickoff inputs were not saved). '
            + (
                'They are out of sample: the nudge weights and calibration for each '
                "game come from the walk-forward fit for that game's week, which saw "
                'only earlier weeks. Each game line lists trainedThrough, the last '
                'week its fit was allowed to see. A game with no such fit is not '
                'graded. This is a backtest of a design chosen in November 2026, '
                'not a record of live forecasts.'
                if out_of_sample
                else 'The model file has no walk-forward fits yet, so these use the '
                f"published weights (as of {(model or {}).get('asOf') or 'an unknown date'}), "
                'refit on every completed game: treat them as in-sample.'
            )
        ),
        'lines': lines,
        'weeks': week_rows,
        'seasonToDate': season_row,
        'propScoresBySeason': _prop_scores_by_season(lines),
    }


def _prop_scores_by_season(lines):
    tallies = defaultdict(blank_tally)
    for row in lines:
        if row.get('family') == 'props':
            key = (row['season'], row['market'], row['source'], row['closeSource'])
            add_line(tallies[key], row)

    seasons = {2025, 2026} | {key[0] for key in tallies}
    scores = {
        str(season): {'status': 'unavailable', 'sampleCount': 0, 'markets': {}}
        for season in sorted(seasons)
    }
    for (season, market, source, close_source), tally in sorted(tallies.items()):
        count = tally['picks']
        summary = scores[str(season)]
        if count:
            summary['status'] = 'scored'
            summary['sampleCount'] += count
        summary['markets'].setdefault(market, []).append({
            'source': source,
            'closeSource': close_source,
            'sample': SAMPLE_PROPS if source == PROP_SOURCE else SAMPLE_CONSENSUS,
            'status': 'scored' if count else 'unavailable',
            'sampleCount': count,
            'pushes': tally['pushes'],
            'brier': _round(tally['coachBrier'] / count) if count else None,
            'logLoss': _round(tally['coachLogLoss'] / count) if count else None,
            'closeBrier': _round(tally['bookBrier'] / count) if count else None,
            'closeLogLoss': _round(tally['bookLogLoss'] / count) if count else None,
        })
    return scores


def _close_sources(lines):
    counts = {}
    for row in lines:
        source = row.get('closeSource')
        if source and row.get('result') in (0, 1, 'push'):
            counts[source] = counts.get(source, 0) + 1
    return counts


def _week_row(lines, *, status, season, week, open_families=()):
    families = {}
    for key in FAMILIES:
        group = [row for row in lines if row.get('family') == key]
        tally = blank_tally()
        for row in group:
            add_line(tally, row)
        if tally['picks']:
            family_status = 'scored'
        elif key in open_families:
            family_status = 'pending'
        else:
            family_status = 'unavailable'
        families[key] = finish_tally(tally, status=family_status, season=season, week=week)
        families[key].pop('sentence', None)
        families[key].pop('families', None)
        if key not in LEAN_FAMILIES:
            # Lean counts are reported only for spreads and totals.
            for lean in LEAN_KEYS:
                families[key].pop(lean, None)
    tally = blank_tally()
    for row in lines:
        add_line(tally, row)
    overall = 'scored' if tally['picks'] else status
    finished = finish_tally(
        tally, status=overall, season=season, week=week, families=families,
    )
    for lean in LEAN_KEYS:
        # Not blended across families.
        finished.pop(lean, None)
    if week is not None:
        finished['season'] = season
        finished['week'] = week
    finished['families'] = families
    return finished


def add_live_props(props, chances, live):
    """Add the priced props logged by tools/prop_pricing.py.

    The export includes the one-hour no-vig consensus and the closing
    consensus at that line. Coach's saved chance takes precedence when present.
    """
    scorecard = (live or {}).get('scorecard') if isinstance(live, dict) else None
    if not isinstance(scorecard, dict):
        return list(props or []), list(chances or [])
    closes = [row for row in scorecard.get('closes') or [] if isinstance(row, dict)]
    extra = [row for row in scorecard.get('chances') or [] if isinstance(row, dict)]
    return list(props or []) + closes, extra + list(chances or [])


def build_from_files(
    *,
    history_path,
    results_path,
    model_path,
    props_path,
    chances_path,
    output_path,
    now=None,
    schedule=None,
    fetch=True,
    closing_path=None,
    live_props_path=None,
):
    now = now or datetime.now(timezone.utc)
    history = load_json(history_path) or {}
    results = schedule_from_history(load_json(results_path) or {})
    fetched = []
    if fetch and schedule is None:
        try:
            fetched = fetch_schedule()
        except Exception:
            fetched = []
    games = merge_schedule(schedule if schedule is not None else fetched, results)
    model = load_json(model_path) or {}
    props_file = load_json(props_path) or {}
    props = props_file.get('rows') if isinstance(props_file, dict) else []
    chances_file = load_json(chances_path) or {}
    chances = chances_file.get('rows') if isinstance(chances_file, dict) else []
    props, chances = add_live_props(props, chances, load_json(live_props_path) if live_props_path else None)
    previous = load_json(output_path) if output_path else None
    official = load_json(closing_path) if closing_path else None
    season = None
    dated = [game['season'] for game in games]
    if dated:
        season = max(dated)
    card = build_scorecard(
        closes=history.get('closes') or [],
        schedule=games,
        model=model,
        props=props,
        chances=chances,
        previous=previous,
        now=now,
        season=season,
        official=official,
    )
    if output_path:
        Path(output_path).write_text(json.dumps(card, indent=2) + '\n')
    return card


def main():
    parser = argparse.ArgumentParser(description='Build the weekly accuracy scorecard')
    parser.add_argument('--history', default='assets/price-history.json')
    parser.add_argument('--history-results', default='assets/nfl-history.json')
    parser.add_argument('--model', default='assets/nfl-model.json')
    parser.add_argument('--props', default='assets/prop-closes.json')
    parser.add_argument('--prop-chances', default='assets/prop-served-chances.json')
    parser.add_argument('--closing-lines', default='assets/closing-lines.json')
    parser.add_argument('--live-props', default='assets/prop-pricing.json')
    parser.add_argument('--output', default='assets/accuracy-scorecard.json')
    parser.add_argument('--no-fetch', action='store_true')
    args = parser.parse_args()
    card = build_from_files(
        history_path=args.history,
        results_path=args.history_results,
        model_path=args.model,
        props_path=args.props,
        chances_path=args.prop_chances,
        live_props_path=args.live_props,
        output_path=args.output,
        fetch=not args.no_fetch,
        closing_path=args.closing_lines,
    )
    season = card['seasonToDate']
    print(
        f"season {card['season']}: {season['status']} "
        f"picks={season['picks']} coach={season['coachBrier']} book={season['bookBrier']}"
    )


if __name__ == '__main__':
    main()
