"""What the closing price still misses. A comparison, not a pick.

For every settled NFL spread, total, moneyline, and saved player prop, the
baseline is the closing no-vig chance (Pinnacle when a saved close has it,
otherwise the book median, otherwise the nflverse consensus close). The
residual is the result (0 or 1) minus that chance. Each candidate is a number
known before kickoff. A week-based walk-forward fit, 2025 and 2026 scored
separately, asks whether adding that number to the closing chance improves
log loss and Brier on weeks the fit did not see.

Nothing here changes a chance Coach serves. A variable is promoted only when
it clears the bar below in both seasons. Promotion is a research log graded
later by closing line value, and it is not a pick.

The bar (chosen before looking at the results):
- Fit only on earlier weeks. Same-week games are not used, so Thursday is
  not used to fit Sunday.
- At least 80 scored rows in that season, and at least 120 earlier rows
  (250 for the combined model).
- Log loss and Brier both improve.
- The 95% bootstrap interval for the log-loss improvement is entirely above
  zero. Resamples are by game, so props in one game are not treated as
  independent.
- Benjamini-Hochberg q-value under 0.05 inside that market and season.
- The number has to be knowable before kickoff. Game-day weather observations
  are reported and cannot pass.
"""

from __future__ import annotations

import json
import math
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / 'model' / '.cache' / 'residual'
ENDZONE = Path('/cursor/stores/bot/endzone-raw')

TEST_SEASONS = (2025, 2026)
MIN_TRAIN = 120
MIN_TRAIN_COMBINED = 250
MIN_SCORED = 80
BOOTSTRAP = 2000
RIDGE = 1.0
ALPHA = 0.05
SEED = 20261128
PROP_METRICS = ('passing_yards', 'rushing_yards', 'receiving_yards', 'receptions')
MARKET_MAP = {
    'player_pass_yds': 'passing_yards',
    'player_rush_yds': 'rushing_yards',
    'player_reception_yds': 'receiving_yards',
    'player_receptions': 'receptions',
}

# Penalty on the sum of log-likelihoods. A coefficient of 1 logit per
# standard deviation is shrunk as if by a Normal prior with standard
# deviation 1. Not tuned on 2025 or 2026.
GAME_MARKETS = ('spread', 'total', 'h2h')

TEAM_SITE = {
    'ARI': (33.53, -112.26, -3), 'ATL': (33.76, -84.40, 0), 'BAL': (39.28, -76.62, 0), 'BUF': (42.77, -78.79, 0),
    'CAR': (35.23, -80.85, 0), 'CHI': (41.86, -87.62, -1), 'CIN': (39.10, -84.52, 0), 'CLE': (41.51, -81.70, 0),
    'DAL': (32.75, -97.09, -1), 'DEN': (39.74, -105.02, -2), 'DET': (42.34, -83.05, 0), 'GB': (44.50, -88.06, -1),
    'HOU': (29.68, -95.41, -1), 'IND': (39.76, -86.16, 0), 'JAX': (30.32, -81.64, 0), 'KC': (39.05, -94.48, -1),
    'LA': (33.95, -118.34, -3), 'LAC': (33.95, -118.34, -3), 'LV': (36.09, -115.18, -3), 'MIA': (25.96, -80.24, 0),
    'MIN': (44.97, -93.26, -1), 'NE': (42.09, -71.26, 0), 'NO': (29.95, -90.08, -1), 'NYG': (40.81, -74.07, 0),
    'NYJ': (40.81, -74.07, 0), 'PHI': (39.90, -75.17, 0), 'PIT': (40.45, -80.02, 0), 'SEA': (47.60, -122.33, -3),
    'SF': (37.40, -121.97, -3), 'TB': (27.98, -82.50, 0), 'TEN': (36.17, -86.77, -1), 'WAS': (38.91, -76.86, 0),
    'OAK': (37.75, -122.20, -3), 'SD': (32.78, -117.12, -3), 'STL': (38.63, -90.19, -1),
}
FOREIGN_SITE = {
    'LON': (51.56, -0.28, 5), 'MEX': (19.30, -99.15, -1), 'MUN': (48.22, 11.62, 6), 'GER': (48.22, 11.62, 6),
    'FRA': (48.92, 2.36, 6), 'PAR': (48.92, 2.36, 6), 'SAO': (-23.55, -46.63, 2), 'RIO': (-22.91, -43.23, 2),
    'MEL': (-37.82, 144.98, 16), 'MAD': (40.45, -3.69, 6),
}
NAME_SITE = {
    'Wembley Stadium': FOREIGN_SITE['LON'], 'Twickenham Stadium': (51.46, -0.34, 5),
    'Tottenham Hotspur Stadium': (51.60, -0.07, 5), 'Tottenham Stadium': (51.60, -0.07, 5),
    'FC Bayern Munich Stadium': FOREIGN_SITE['MUN'], 'Allianz Arena': FOREIGN_SITE['MUN'],
    'Deutsche Bank Park': (50.07, 8.65, 6), 'Bernabeu': FOREIGN_SITE['MAD'],
    'Stade de France': FOREIGN_SITE['PAR'], 'Arena Corinthians': FOREIGN_SITE['SAO'],
    'Maracana Stadium': FOREIGN_SITE['RIO'], 'Melbourne Cricket Ground': FOREIGN_SITE['MEL'],
    'Azteca Stadium': FOREIGN_SITE['MEX'],
}
AFC = {'BUF', 'MIA', 'NE', 'NYJ', 'BAL', 'CIN', 'CLE', 'PIT', 'HOU', 'IND', 'JAX', 'TEN', 'DEN', 'KC', 'LV', 'LAC', 'OAK', 'SD'}
NFC = {'DAL', 'NYG', 'PHI', 'WAS', 'CHI', 'DET', 'GB', 'MIN', 'ATL', 'CAR', 'NO', 'TB', 'ARI', 'LA', 'SF', 'SEA', 'STL'}
OL_POS = {'T', 'G', 'C', 'OL', 'LT', 'RT', 'LG', 'RG', 'OT', 'OG'}
SEC_POS = {'CB', 'S', 'DB', 'FS', 'SS'}
RUSH_POS = {'DE', 'DT', 'DL', 'NT', 'EDGE'}
SKILL_POS = {'WR', 'RB', 'TE', 'FB'}
GRASS = {'grass', 'dessograss'}
INDOOR = {'dome', 'closed'}
ALIAS = {'LAR': 'LA', 'WSH': 'WAS', 'JAC': 'JAX'}

UNAVAILABLE = [
    ('coordinator_or_play_caller_change',
     'No free week-by-week coordinator file. A current staff list would use 2026 knowledge on earlier seasons, so it is not used. Head-coach and quarterback former-team games are tested instead.'),
    ('qb_vs_former_coordinator',
     'Same gap: coordinator names are not in the saved schedule. Former team, for the quarterback and the head coach, is tested.'),
    ('slot_vs_outside_coverage',
     'Play-by-play has no receiver alignment and no man/zone or slot-coverage chart. Depth charts list a nickel back, which almost every defense has, and that does not say how the slot was covered.'),
    ('disguised_coverage',
     'No charted disguise or coverage shell. The rookie test uses the opponent\'s prior sack-or-hit rate as a pressure proxy, and the report names it that way.'),
    ('bet_limit_or_late_limit_change',
     'Nothing saved records a book\'s bet limit. Late line moves are tested only where a saved quote changed in the last three hours.'),
    ('public_vs_money_split',
     'The saved public splits are one fetch around November 22, 2026, not a week-by-week record for 2025 and 2026. One snapshot cannot be walk-forward tested.'),
    ('contract_year_incentives_beyond_final_year',
     'No free source of playing-time incentives. The final year of a contract signed in an earlier calendar year is tested. Deals signed in the same calendar year are ignored so a later extension is not read backward.'),
]


# ---------------------------------------------------------------- math

def american_implied(value):
    """Chance with the vig still in, from an American price."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    value = float(value)
    if value == 0:
        return None
    if value > 0:
        return 100.0 / (value + 100.0)
    return -value / (-value + 100.0)


def no_vig(first, second):
    """Fair chance of the first side. Each input is a vigged chance or None."""
    if first is None or second is None or first <= 0 or second <= 0:
        return None
    total = first + second
    if total <= 0:
        return None
    return first / total


def no_vig_american(first_american, second_american):
    return no_vig(american_implied(first_american), american_implied(second_american))


def no_vig_decimal(first_decimal, second_decimal):
    if not first_decimal or not second_decimal or first_decimal <= 1 or second_decimal <= 1:
        return None
    return no_vig(1.0 / first_decimal, 1.0 / second_decimal)


def logit(p):
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def sigmoid(eta):
    eta = np.clip(np.asarray(eta, dtype=float), -20, 20)
    return 1.0 / (1.0 + np.exp(-eta))


def log_loss(y, p):
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, dtype=float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def brier(y, p):
    y = np.asarray(y, dtype=float)
    p = np.asarray(p, dtype=float)
    return (p - y) ** 2


def home_cover(margin, spread_line):
    """True/False, or None on a push.

    ``spread_line`` is the home margin the close expected. Positive means the
    home team was favored. Home covers when the final margin is larger.
    """
    if margin is None or spread_line is None:
        return None
    gap = float(margin) - float(spread_line)
    if abs(gap) < 1e-9:
        return None
    return gap > 0


def last3_vs_earlier(values):
    """At each spot, mean of the last 3 earlier values minus the mean before those.

    The value at this spot is not used. Needs 4 earlier finite values.
    """
    values = np.asarray(values, dtype=float)
    out = np.full(len(values), np.nan)
    history = []
    total = 0.0
    for i, value in enumerate(values):
        if len(history) >= 4:
            last = history[-3:]
            earlier = total - sum(last)
            out[i] = float(np.mean(last) - earlier / (len(history) - 3))
        if np.isfinite(value):
            history.append(float(value))
            total += float(value)
    return out


def standings_flags(wins, remaining, playoff_spots=7):
    """Approximate elimination and clinch from wins so far. Ties are ignored.

    A team is out when its maximum wins are already below the current win
    total of the last playoff spot. A team is in when fewer than ``playoff_spots``
    other teams can still finish strictly ahead. Tiebreakers are not modeled.
    """
    wins = np.asarray(wins, dtype=float)
    remaining = np.asarray(remaining, dtype=float)
    n = len(wins)
    if n == 0:
        return np.array([], dtype=bool), np.array([], dtype=bool)
    order = np.sort(wins)[::-1]
    cutoff_at = min(playoff_spots, n) - 1
    seventh = order[cutoff_at]
    eliminated = wins + remaining < seventh - 1e-9
    clinched = np.zeros(n, dtype=bool)
    for i in range(n):
        can_pass = np.sum((wins + remaining > wins[i] + 1e-9) & (np.arange(n) != i))
        clinched[i] = can_pass < playoff_spots
    clinched = clinched & ~eliminated
    return eliminated, clinched


def benjamini_hochberg(pvalues):
    """Adjusted q-values, monotone, clipped to 1. NaNs stay NaN."""
    p = np.asarray(pvalues, dtype=float)
    q = np.full(len(p), np.nan)
    ok = np.isfinite(p)
    if ok.sum() == 0:
        return q
    idx = np.flatnonzero(ok)
    raw = p[idx]
    m = len(raw)
    order = np.argsort(raw)
    adj = np.empty(m)
    for rank, position in enumerate(order, start=1):
        adj[position] = raw[position] * m / rank
    running = 1.0
    out = np.empty(m)
    for position in order[::-1]:
        running = min(running, adj[position])
        out[position] = min(running, 1.0)
    q[idx] = out
    return q


def fit_offset_logit(y, p, x, ridge=RIDGE):
    """Logistic regression with the closing log-odds held fixed.

    ``x`` is n by k, already standardized on the training rows. The penalty
    is on the sum of log-likelihoods.
    """
    y = np.asarray(y, dtype=float)
    x = np.atleast_2d(np.asarray(x, dtype=float))
    if x.shape[0] != len(y):
        x = x.T
    k = x.shape[1]
    beta = np.zeros(k)
    offset = logit(p)
    eye = np.eye(k)
    for _ in range(30):
        mu = sigmoid(offset + x @ beta)
        weight = np.clip(mu * (1 - mu), 1e-6, None)
        grad = x.T @ (y - mu) - ridge * beta
        hess = (x.T * weight) @ x + ridge * eye
        try:
            step = np.linalg.solve(hess, grad)
        except np.linalg.LinAlgError:
            break
        if np.max(np.abs(step)) > 5:
            step = step * (5 / np.max(np.abs(step)))
        beta = beta + step
        if np.max(np.abs(step)) < 1e-8:
            break
    return beta


def predict_offset(p, x, beta):
    x = np.atleast_2d(np.asarray(x, dtype=float))
    if x.shape[0] != len(np.asarray(p)) and x.shape[1] == len(np.asarray(p)):
        x = x.T
    return sigmoid(logit(p) + x @ np.asarray(beta, dtype=float))


def _standardize_fit(train, test):
    """Median-fill, drop a column that is missing on more than half the training rows or has no spread."""
    train = np.asarray(train, dtype=float)
    if train.ndim == 1:
        train = train.reshape(-1, 1)
        test = np.asarray(test, dtype=float).reshape(-1, 1)
    missing = np.mean(~np.isfinite(train), axis=0)
    mu = np.nanmedian(train, axis=0)
    sd = np.nanstd(train, axis=0)
    keep = np.isfinite(mu) & np.isfinite(sd) & (sd > 1e-8) & (missing <= 0.5)
    if not np.any(keep):
        return None
    mu, sd = mu[keep], sd[keep]

    def apply(block):
        block = block[:, keep]
        filled = np.where(np.isfinite(block), block, mu)
        return (filled - mu) / sd

    return apply(train), apply(test), keep


def walk_forward(keys, y, p, x, min_train, seasons=TEST_SEASONS, ridge=RIDGE):
    """Out-of-sample chances. Training keys are strictly earlier than the test key.

    Returns predictions (nan where a week was not scored) and a list of
    (test_key, max_train_key, beta, n_train).
    """
    keys = np.asarray(keys)
    y = np.asarray(y, dtype=float)
    p = np.asarray(p, dtype=float)
    x = np.asarray(x, dtype=float)
    if x.ndim == 1:
        x = x.reshape(-1, 1)
    pred = np.full(len(y), np.nan)
    detail = []
    for key in sorted(set(keys.tolist())):
        season = int(key) // 100
        if season not in seasons:
            continue
        train = keys < key
        test = keys == key
        if int(train.sum()) < min_train or int(test.sum()) == 0:
            continue
        scaled = _standardize_fit(x[train], x[test])
        if scaled is None:
            continue
        x_train, x_test, _kept = scaled
        beta = fit_offset_logit(y[train], p[train], x_train, ridge)
        pred[test] = predict_offset(p[test], x_test, beta)
        detail.append((int(key), int(keys[train].max()), beta, int(train.sum())))
    return pred, detail


def bootstrap_improvement(base_loss, model_loss, clusters, rounds=BOOTSTRAP, seed=SEED):
    """Mean improvement (baseline minus model) with a game-clustered interval.

    The p-value is one-sided for an improvement above zero, from the bootstrap
    recentered at zero. Positive improvement means the model scored better.
    """
    base_loss = np.asarray(base_loss, dtype=float)
    model_loss = np.asarray(model_loss, dtype=float)
    delta = base_loss - model_loss
    clusters = np.asarray(clusters)
    frame = pd.DataFrame({'cluster': clusters, 'delta': delta})
    grouped = frame.groupby('cluster', sort=False)['delta'].agg(['sum', 'count'])
    sums = grouped['sum'].to_numpy()
    counts = grouped['count'].to_numpy()
    point = float(sums.sum() / counts.sum())
    rng = np.random.default_rng(seed)
    k = len(sums)
    draw = rng.integers(0, k, size=(rounds, k))
    means = sums[draw].sum(axis=1) / counts[draw].sum(axis=1)
    low = float(np.quantile(means, 0.025))
    high = float(np.quantile(means, 0.975))
    # Recentered: under a zero improvement, draws look like means - point.
    p_value = (1 + int(np.sum(means >= 2 * point))) / (rounds + 1)
    return {'delta': point, 'low': low, 'high': high, 'p': p_value, 'n': int(len(delta)),
            'games': int(k)}


def decide_season(scored):
    """One season's pass/fail. ``scored`` is None when the column was missing."""
    if scored is None:
        return 'unavailable'
    if scored.get('timing') == 'observed':
        return 'not pre-kickoff'
    if 'll_delta' not in scored:
        return 'too few' if scored.get('n', 0) < MIN_SCORED else 'fail'
    if scored['n'] < MIN_SCORED:
        return 'too few'
    improved = scored['ll_delta'] > 0 and scored['brier_delta'] > 0 and scored['ll_low'] > 0
    if improved and scored.get('q', 1) < ALPHA:
        return 'pass'
    return 'fail'


def season_key(season, week):
    return int(season) * 100 + int(week)


# ---------------------------------------------------------------- report

def render_markdown(summary):
    """Plain-words writeup. Every number comes from ``summary``."""
    passed = summary['passed']
    if passed:
        lead = 'These variables beat the closing price in both 2025 and 2026 after the correction: ' + ', '.join(
            f"{row['label']} on {row['market']}" for row in passed) + '.'
    else:
        lead = ('No variable beat the closing price in both 2025 and 2026 after the '
                'multiple-test correction. The closing line still wins.')
    lines = [
        '# What the books miss: residual search',
        '',
        'This is a comparison, not a pick. No bankroll, no units, no Kelly.',
        '',
        lead,
        '',
        summary['counts_sentence'],
        '',
        '## How a variable passes',
        '',
        'The closing no-vig chance is the baseline. A walk-forward fit may add one '
        'variable, using only earlier weeks, and is scored on 2025 and on 2026 separately. '
        'Thursday of a week is not used to fit Sunday of that week.',
        '',
        f"A season passes when there are at least {MIN_SCORED} scored rows, log loss and Brier both improve, "
        f"the 95% game-clustered bootstrap interval for the log-loss improvement is above zero "
        f"({BOOTSTRAP} resamples, seed {SEED}), and the Benjamini-Hochberg q-value is under {ALPHA}. "
        'The correction is inside one market and one season: a spread test is not charged for a prop test. '
        f"The fit needs {MIN_TRAIN} earlier rows ({MIN_TRAIN_COMBINED} for the combined model). "
        f"The penalty on the logistic fit is {RIDGE:g} on the sum of log-likelihoods "
        '(a Normal prior of standard deviation 1 on each standardized coefficient). It was not tuned on the test seasons.',
        '',
        'Game-day temperature, wind, and rain from the nflverse feed are observations, not the forecast that was available before kickoff. Those rows are labeled "not pre-kickoff" and cannot pass. '
        'Where a pre-kickoff stand-in exists (the stadium\'s weather in earlier seasons), that row is the one that can pass.',
        '',
        '## Self-check',
        '',
        summary['self_check_sentence'],
        '',
        '## Results',
        '',
        'Log-loss change is the closing price\'s log loss minus the model\'s. Positive means the variable helped. '
        'The interval is the 95% bootstrap range of that change. q is the Benjamini-Hochberg value. '
        'Beta is the average out-of-sample coefficient, in logits per training standard deviation.',
        '',
        '| Variable | Market | 2025 n | 2025 log loss | 2025 interval | 2025 Brier | 2025 q | 2026 n | 2026 log loss | 2026 interval | 2026 Brier | 2026 q | Result |',
        '| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | --- |',
    ]
    for row in summary['results']:
        lines.append('| ' + ' | '.join([
            row['label'], row['market'],
            _cell(row, 2025, 'n'), _cell(row, 2025, 'll'), _cell(row, 2025, 'ci'),
            _cell(row, 2025, 'brier'), _cell(row, 2025, 'q'),
            _cell(row, 2026, 'n'), _cell(row, 2026, 'll'), _cell(row, 2026, 'ci'),
            _cell(row, 2026, 'brier'), _cell(row, 2026, 'q'),
            row['verdict'],
        ]) + ' |')
    if summary.get('prop_notes'):
        lines += ['', '## Prop stat versus the line', '',
                  'This is the correlation of the variable with stat minus line on the scored weeks. It is a description. The pass/fail above is the probability test.', '']
        for note in summary['prop_notes']:
            lines.append(f'- {note}')
    lines += ['', '## Closest calls that still failed', '']
    if summary['closest']:
        lines.append('These had the smallest q-value in their market among rows with enough games. They did not pass.')
        lines.append('')
        for row in summary['closest']:
            lines.append(f"- {row}")
    else:
        lines.append('No tested row had enough scored games to rank a closest call.')
    lines += ['', '## Not testable with free saved data', '']
    for name, reason in summary['unavailable']:
        lines.append(f'- **{name}.** {reason}')
    lines += ['', '## Price used as the close', '', summary['price_sentence'], '']
    if summary['passed']:
        lines += [
            '## Research log',
            '',
            'Each variable that passed is logged in `assets/residual-watch.json` as a research comparison. '
            'It is not a pick and it does not change a served chance. It needs 200 scored bets and a closing-line '
            'value whose 90% range is above zero before it can be promoted, the same gate as the other research logs.',
            '',
        ]
    else:
        lines += [
            '## Research log',
            '',
            'Nothing passed, so no research log was added and no served chance was changed.',
            '',
        ]
    lines += [
        '## Rebuild',
        '',
        '```',
        'python tools/residual_search.py',
        '```',
        '',
        'The fit reads nflverse (CC BY 4.0) into `model/.cache/residual/`, the saved closes under `assets/`, '
        'and the Endzone prop pull already used for the 1,453-prop check when that folder is on the machine. '
        'It does not call The Odds API. `hosting/worker.mjs` is not part of this search.',
        '',
    ]
    return '\n'.join(lines)


def _fmt(value, digits=4):
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return '—'
    return f'{value:.{digits}f}'


def _cell(row, season, kind):
    block = row['seasons'].get(season)
    if block is None:
        return '—'
    if kind == 'n':
        return str(block.get('n', '—'))
    if 'll_delta' not in block and kind in ('ll', 'brier', 'ci'):
        return '—'
    if kind == 'll':
        return _fmt(block.get('ll_delta'))
    if kind == 'brier':
        return _fmt(block.get('brier_delta'))
    if kind == 'q':
        return _fmt(block.get('q'), 3)
    if kind == 'ci':
        return f"{_fmt(block.get('ll_low'))} to {_fmt(block.get('ll_high'))}"
    return '—'


# ---------------------------------------------------------------- geography and schedule features

def alias(team):
    if team is None or (isinstance(team, float) and math.isnan(team)):
        return None
    team = str(team)
    return ALIAS.get(team, team)


def conference(team):
    if team in AFC:
        return 'AFC'
    if team in NFC:
        return 'NFC'
    return None


def site_of(stadium_id, stadium, home, location):
    if isinstance(stadium, str) and stadium in NAME_SITE:
        return NAME_SITE[stadium]
    sid = stadium_id if isinstance(stadium_id, str) else ''
    if sid in FOREIGN_SITE:
        return FOREIGN_SITE[sid]
    if len(sid) >= 3 and sid[:3] in FOREIGN_SITE:
        return FOREIGN_SITE[sid[:3]]
    return TEAM_SITE.get(home, (39.0, -98.0, -1))


def miles(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 3958.8 * 2 * math.asin(min(1.0, math.sqrt(h)))


def kick_hour(value):
    if not isinstance(value, str) or ':' not in value:
        return None
    try:
        return int(value.split(':')[0]) + int(value.split(':')[1]) / 60
    except ValueError:
        return None


def body_penalty(hour, tz_from_eastern):
    """1 for a morning body-clock kick, 0.5 for a late-night one, else 0."""
    if hour is None:
        return None
    local = hour + tz_from_eastern
    if local <= 10:
        return 1.0
    if local >= 20:
        return 0.5
    return 0.0


def heat_index(temp_f, humidity):
    """NOAA Rothfusz heat index. Below 80F the index is the temperature."""
    if temp_f is None or humidity is None or not np.isfinite(temp_f) or not np.isfinite(humidity):
        return None
    t, r = float(temp_f), float(humidity)
    if t < 80:
        return t
    return (-42.379 + 2.04901523 * t + 10.14333127 * r - 0.22475541 * t * r
            - 0.00683783 * t * t - 0.05481717 * r * r + 0.00122874 * t * t * r
            + 0.00085282 * t * r * r - 0.00000199 * t * t * r * r)


def parse_weather(text):
    if not isinstance(text, str):
        return {}
    out = {}
    temp = re.search(r'Temp:\s*([0-9.]+)', text)
    hum = re.search(r'Humidity:\s*([0-9.]+)', text)
    wind = re.search(r'([0-9.]+)\s*mph', text)
    if temp:
        out['temp'] = float(temp.group(1))
    if hum:
        out['humidity'] = float(hum.group(1))
    if wind:
        out['wind'] = float(wind.group(1))
    if re.search(r'rain|snow|drizzle|shower|thunder', text, re.I):
        out['precip'] = 1.0
    else:
        out['precip'] = 0.0
    return out


def clock_to_seconds(value):
    if not isinstance(value, str) or ':' not in value:
        return np.nan
    minutes, seconds = value.split(':', 1)
    try:
        return int(minutes) * 60 + int(seconds)
    except ValueError:
        return np.nan


# ---------------------------------------------------------------- data

def _download(url, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 0:
        return path
    request = urllib.request.Request(url, headers={'User-Agent': 'CoachResearch/1.0 (residual search; free nflverse)'})
    with urllib.request.urlopen(request, timeout=120) as response:
        path.write_bytes(response.read())
    return path


def ensure_sources():
    """Free nflverse files only. No Odds API call."""
    CACHE.mkdir(parents=True, exist_ok=True)
    base = 'https://github.com/nflverse/nflverse-data/releases/download'
    _download(f'{base}/schedules/games.csv', CACHE / 'games.csv')
    for year in (2023, 2024, 2025, 2026):
        _download(f'{base}/pbp/play_by_play_{year}.parquet', CACHE / f'play_by_play_{year}.parquet')
        _download(f'{base}/injuries/injuries_{year}.csv', CACHE / f'injuries_{year}.csv')
        _download(f'{base}/stats_team/stats_team_week_{year}.csv', CACHE / f'stats_team_week_{year}.csv')
        _download(f'{base}/snap_counts/snap_counts_{year}.csv', CACHE / f'snap_counts_{year}.csv')
        _download(f'{base}/depth_charts/depth_charts_{year}.parquet', CACHE / f'depth_charts_{year}.parquet')
        _download(f'{base}/rosters/roster_{year}.csv', CACHE / f'roster_{year}.csv')
    _download(f'{base}/contracts/historical_contracts.parquet', CACHE / 'historical_contracts.parquet')


def load_games():
    games = pd.read_csv(CACHE / 'games.csv')
    games = games[(games.game_type == 'REG') & games.home_score.notna() & games.away_score.notna()].copy()
    for col in ('home_team', 'away_team'):
        games[col] = games[col].map(alias)
    games['season'] = games.season.astype(int)
    games['week'] = games.week.astype(int)
    games['margin'] = games.home_score - games.away_score
    games['points'] = games.home_score + games.away_score
    return games


def load_team_stats():
    frames = [pd.read_csv(CACHE / f'stats_team_week_{year}.csv') for year in (2023, 2024, 2025, 2026)]
    stats = pd.concat(frames, ignore_index=True)
    stats = stats[stats.season_type == 'REG'].copy()
    stats['team'] = stats.team.map(alias)
    stats['season'] = stats.season.astype(int)
    stats['week'] = stats.week.astype(int)
    return stats


def load_injuries():
    frames = [pd.read_csv(CACHE / f'injuries_{year}.csv') for year in (2023, 2024, 2025, 2026)]
    inj = pd.concat(frames, ignore_index=True)
    inj['team'] = inj.team.map(alias)
    inj['season'] = inj.season.astype(int)
    inj['week'] = inj.week.astype(int)
    return inj


def load_depth():
    """One row per charted quarterback, kicker, snapper, or holder.

    2025 and 2026 files are dated snapshots. Only a snapshot strictly before
    the game date is used. 2023 and 2024 files are weekly. Those are dated the
    day before that week's first game, which is before every game that week.
    """
    frames = []
    games = pd.read_csv(CACHE / 'games.csv', usecols=['season', 'week', 'gameday', 'game_type'])
    games = games[games.game_type == 'REG']
    week_date = pd.to_datetime(games.groupby(['season', 'week']).gameday.min()) - pd.Timedelta(days=1)
    week_date = week_date.rename('date').reset_index()
    for year in (2023, 2024):
        path = CACHE / f'depth_charts_{year}.parquet'
        if not path.exists():
            continue
        raw = pd.read_parquet(path, columns=['season', 'week', 'game_type', 'club_code', 'gsis_id', 'depth_position', 'depth_team'])
        raw = raw[raw.game_type == 'REG'].copy()
        raw['pos_abb'] = raw.depth_position.replace({'K': 'PK'})
        raw['pos_rank'] = pd.to_numeric(raw.depth_team, errors='coerce')
        raw['team'] = raw.club_code.map(alias)
        raw['season'] = raw.season.astype(int)
        raw['week'] = raw.week.astype(int)
        raw = raw.merge(week_date, on=['season', 'week'], how='left')
        frames.append(raw[['date', 'team', 'gsis_id', 'pos_abb', 'pos_rank']])
    for year in (2025, 2026):
        path = CACHE / f'depth_charts_{year}.parquet'
        if not path.exists():
            continue
        raw = pd.read_parquet(path, columns=['dt', 'team', 'gsis_id', 'pos_abb', 'pos_rank'])
        raw['team'] = raw.team.map(alias)
        raw['date'] = pd.to_datetime(raw['dt'], utc=True, errors='coerce').dt.tz_convert(None).dt.normalize()
        frames.append(raw[['date', 'team', 'gsis_id', 'pos_abb', 'pos_rank']])
    depth = pd.concat(frames, ignore_index=True)
    keep = ((depth.pos_abb == 'QB') & (depth.pos_rank <= 2)) | (depth.pos_abb.isin(['PK', 'LS', 'H']) & (depth.pos_rank == 1))
    depth = depth[keep & depth.date.notna() & depth.gsis_id.notna()].copy()
    depth = depth.sort_values('date').drop_duplicates(['team', 'date', 'pos_abb', 'pos_rank', 'gsis_id'])
    return depth


def load_roster_bridge():
    frames = [pd.read_csv(CACHE / f'roster_{year}.csv', usecols=['gsis_id', 'pfr_id', 'rookie_year', 'position']) for year in (2023, 2024, 2025, 2026)]
    roster = pd.concat(frames, ignore_index=True)
    bridge = roster.dropna(subset=['pfr_id', 'gsis_id']).drop_duplicates('pfr_id')
    rookie = roster.dropna(subset=['gsis_id', 'rookie_year']).drop_duplicates('gsis_id')
    return bridge.set_index('pfr_id')['gsis_id'].to_dict(), rookie.set_index('gsis_id')['rookie_year'].to_dict()


def load_snaps(bridge):
    frames = []
    for year in (2023, 2024, 2025, 2026):
        snap = pd.read_csv(CACHE / f'snap_counts_{year}.csv')
        snap = snap[snap.game_type == 'REG'].copy()
        snap['gsis_id'] = snap.pfr_player_id.map(bridge)
        snap['season'] = snap.season.astype(int)
        snap['week'] = snap.week.astype(int)
        snap['team'] = snap.team.map(alias)
        frames.append(snap.dropna(subset=['gsis_id'])[['gsis_id', 'season', 'week', 'team', 'position', 'offense_pct']])
    return pd.concat(frames, ignore_index=True)


def load_contracts():
    contracts = pd.read_parquet(CACHE / 'historical_contracts.parquet', columns=['gsis_id', 'contract_history'])
    out = {}
    for row in contracts.itertuples(index=False):
        if not isinstance(row.gsis_id, str):
            continue
        deals = []
        history = row.contract_history
        if history is None:
            continue
        for item in history:
            if not isinstance(item, dict):
                continue
            signed, years = item.get('year_signed'), item.get('yrs')
            if signed is None or years is None or not np.isfinite(signed) or not np.isfinite(years):
                continue
            deals.append((int(signed), int(signed + years - 1)))
        if deals:
            out[row.gsis_id] = deals
    return out


def contract_year(deals, season):
    """1 when the latest deal signed before this calendar year ends this season."""
    if not deals:
        return np.nan
    prior = [deal for deal in deals if deal[0] <= season - 1]
    if not prior:
        return np.nan
    latest = max(prior)
    return 1.0 if latest[1] == season else 0.0


def load_player_stats(root):
    payload = json.loads((root / 'assets' / 'nfl-player-stats.json').read_text())
    index = {name: i for i, name in enumerate(payload['statKeys'])}

    def value(stats, name):
        at = index.get(name)
        if at is None or at >= len(stats) or stats[at] is None:
            return np.nan
        return float(stats[at])

    rows = []
    for row in payload['rows']:
        if row.get('seasonType') != 'REG':
            continue
        stats = row['stats']
        rows.append({
            'player_id': row['playerId'], 'name': row['name'], 'position': row.get('position'),
            'team': alias(row['team']), 'opponent': alias(row.get('opponent')),
            'season': int(row['season']), 'week': int(row['week']),
            'targets': value(stats, 'targets'), 'receptions': value(stats, 'receptions'),
            'receiving_yards': value(stats, 'receiving_yards'),
            'yac': value(stats, 'receiving_yards_after_catch'),
            'carries': value(stats, 'carries'), 'rushing_yards': value(stats, 'rushing_yards'),
            'passing_yards': value(stats, 'passing_yards'),
            'attempts': value(stats, 'attempts'),
        })
    return pd.DataFrame(rows)


def load_prop_usage(root):
    path = root / 'assets' / 'prop-usage.json'
    if not path.exists():
        return pd.DataFrame(columns=['player_id', 'season', 'week', 'snap', 'route', 'air'])
    payload = json.loads(path.read_text())
    keys = payload['keys']
    at = {name: keys.index(name) for name in keys}
    rows = []
    for row in payload['rows']:
        def grab(name):
            value = row[at[name]]
            return np.nan if value is None else float(value) if name != 'id' else value
        rows.append({
            'player_id': row[at['id']], 'season': int(row[at['season']]), 'week': int(row[at['week']]),
            'snap': grab('snap'), 'route': grab('route'), 'air': grab('air'),
        })
    return pd.DataFrame(rows)


def _sized(block, team_col, name):
    if block is None or len(block) == 0 or team_col not in block.columns:
        return pd.DataFrame(columns=['game_id', 'team', name])
    counted = block.groupby(['game_id', team_col]).size().rename(name).reset_index()
    return counted.rename(columns={team_col: 'team'})


def aggregate_pbp():
    """Team-game and player-game totals. Callers shift them so the current game is excluded."""
    team_rows, recv_rows, rush_rows, qb_rows, kick_rows, weather_rows = [], [], [], [], [], []
    import pyarrow.parquet as pq
    columns = [
        'game_id', 'season', 'week', 'posteam', 'defteam', 'play_type', 'epa', 'down', 'yardline_100',
        'half_seconds_remaining', 'score_differential', 'penalty_type', 'penalty_team', 'qb_hit', 'sack',
        'qb_dropback', 'pass_attempt', 'rush_attempt', 'air_yards', 'yards_after_catch', 'receiver_player_id',
        'rusher_player_id', 'passer_player_id', 'fixed_drive', 'touchdown', 'complete_pass', 'weather',
        'field_goal_attempt', 'field_goal_result', 'kick_distance', 'kicker_player_id', 'drive_time_of_possession',
        'home_team', 'away_team',
    ]
    for year in (2023, 2024, 2025, 2026):
        path = CACHE / f'play_by_play_{year}.parquet'
        present = set(pq.read_schema(path).names)
        frame = pd.read_parquet(path, columns=[c for c in columns if c in present])
        for col in ('posteam', 'defteam', 'penalty_team', 'home_team', 'away_team'):
            if col in frame:
                frame[col] = frame[col].map(alias)
        scrimmage = frame[frame.play_type.isin(['pass', 'run'])].copy()
        neutral = scrimmage[scrimmage['down'].isin([1, 2]) & (scrimmage.half_seconds_remaining > 120) & (scrimmage.score_differential.abs() <= 8)]
        two_min = scrimmage[(scrimmage.half_seconds_remaining <= 120) & (scrimmage.half_seconds_remaining > 0)]
        drop = scrimmage[(scrimmage.qb_dropback == 1) & scrimmage.passer_player_id.notna()].copy()
        drop['pressure'] = ((drop.sack.fillna(0) > 0) | (drop.qb_hit.fillna(0) > 0)).astype(float)
        red = scrimmage[scrimmage.yardline_100 <= 20]
        games = frame.drop_duplicates('game_id')[['game_id', 'season', 'week', 'home_team', 'away_team']]
        base = pd.concat([
            games.rename(columns={'home_team': 'team'})[['game_id', 'season', 'week', 'team']],
            games.rename(columns={'away_team': 'team'})[['game_id', 'season', 'week', 'team']],
        ], ignore_index=True)
        base = base[base.team.notna()]
        plays = _sized(scrimmage, 'posteam', 'plays')
        neutral_n = _sized(neutral, 'posteam', 'neutral_n')
        neutral_pass = _sized(neutral[neutral.pass_attempt == 1], 'posteam', 'neutral_pass')
        two_n = _sized(two_min, 'posteam', 'two_n')
        two_epa = two_min.groupby(['game_id', 'posteam']).epa.sum().rename('two_epa').reset_index().rename(columns={'posteam': 'team'})
        trips = red.dropna(subset=['fixed_drive']).drop_duplicates(['game_id', 'posteam', 'fixed_drive'])
        trips = trips.groupby(['game_id', 'posteam']).size().rename('rz_trips').reset_index().rename(columns={'posteam': 'team'})
        tds = red[(red.touchdown == 1)].dropna(subset=['fixed_drive']).drop_duplicates(['game_id', 'posteam', 'fixed_drive'])
        tds = tds.groupby(['game_id', 'posteam']).size().rename('rz_td').reset_index().rename(columns={'posteam': 'team'})
        false_n = _sized(frame[frame.penalty_type == 'False Start'], 'penalty_team', 'false_starts')
        drives = frame.dropna(subset=['posteam', 'fixed_drive']).drop_duplicates(['game_id', 'posteam', 'fixed_drive']).copy()
        drives['top'] = drives.drive_time_of_possession.map(clock_to_seconds)
        top = drives.groupby(['game_id', 'posteam']).top.sum().rename('top_seconds').reset_index().rename(columns={'posteam': 'team'})
        drop_team = drop.groupby(['game_id', 'posteam']).agg(dropbacks=('pressure', 'size'), pressure=('pressure', 'sum')).reset_index().rename(columns={'posteam': 'team'})
        completed = scrimmage[scrimmage.complete_pass == 1]
        yac = completed.groupby(['game_id', 'defteam']).agg(yac_allowed=('yards_after_catch', 'sum'), completions_against=('complete_pass', 'size')).reset_index().rename(columns={'defteam': 'team'})
        merged = base
        for piece in (plays, neutral_n, neutral_pass, two_n, two_epa, trips, tds, false_n, top, drop_team, yac):
            merged = merged.merge(piece, on=['game_id', 'team'], how='left')
        team_rows.append(merged)

        recv = scrimmage[scrimmage.receiver_player_id.notna() & (scrimmage.pass_attempt == 1)]
        if len(recv):
            grouped = recv.groupby(['game_id', 'season', 'week', 'posteam', 'receiver_player_id'], as_index=False).agg(
                targets=('pass_attempt', 'sum'), air=('air_yards', 'sum'), receptions=('complete_pass', 'sum'), yac=('yards_after_catch', 'sum'))
            recv_rows.append(grouped.rename(columns={'posteam': 'team', 'receiver_player_id': 'player_id'}))
        rush = scrimmage[(scrimmage.rush_attempt == 1) & scrimmage.rusher_player_id.notna()]
        if len(rush):
            goal = rush[rush.yardline_100 <= 5]
            carries = rush.groupby(['game_id', 'rusher_player_id']).size().rename('carries_pbp').reset_index()
            goal_n = goal.groupby(['game_id', 'rusher_player_id']).size().rename('goal_carries').reset_index()
            team_goal = goal.groupby(['game_id', 'posteam']).size().rename('team_goal').reset_index()
            meta = rush[['game_id', 'season', 'week', 'posteam', 'rusher_player_id']].drop_duplicates()
            rush_out = meta.merge(carries, on=['game_id', 'rusher_player_id'], how='left').merge(goal_n, how='left')
            rush_out = rush_out.merge(team_goal, on=['game_id', 'posteam'], how='left')
            rush_rows.append(rush_out.rename(columns={'posteam': 'team', 'rusher_player_id': 'player_id'}))
        if len(drop):
            keys = ['game_id', 'season', 'week', 'posteam', 'passer_player_id']
            qb = drop.groupby(keys, as_index=False).agg(dropbacks=('pressure', 'size'), pressures=('pressure', 'sum'))
            pressed = drop[drop.pressure == 1].groupby(keys).epa.mean().rename('epa_pressure')
            clean = drop[drop.pressure == 0].groupby(keys).epa.mean().rename('epa_clean')
            qb = qb.merge(pressed.reset_index(), on=keys, how='left').merge(clean.reset_index(), on=keys, how='left')
            qb_rows.append(qb.rename(columns={'posteam': 'team', 'passer_player_id': 'player_id'}))
        kicks = frame[(frame.field_goal_attempt == 1) & frame.kicker_player_id.notna()]
        if len(kicks):
            kick_rows.append(kicks[['game_id', 'season', 'week', 'posteam', 'kicker_player_id', 'kick_distance', 'field_goal_result']].rename(
                columns={'posteam': 'team', 'kicker_player_id': 'player_id'}))
        if 'weather' in frame:
            wx = frame.dropna(subset=['weather']).drop_duplicates('game_id')
            parsed = list(wx.weather.map(parse_weather))
            weather_rows.append(pd.DataFrame({
                'game_id': wx.game_id.to_numpy(),
                'obs_humidity': [item.get('humidity', np.nan) for item in parsed],
                'obs_precip': [item.get('precip', np.nan) for item in parsed],
            }))
    team = pd.concat(team_rows, ignore_index=True)
    player = _concat_players(recv_rows, rush_rows, qb_rows)
    kicks = pd.concat(kick_rows, ignore_index=True) if kick_rows else pd.DataFrame()
    weather = pd.concat(weather_rows, ignore_index=True) if weather_rows else pd.DataFrame(columns=['game_id', 'obs_humidity', 'obs_precip'])
    return team, player, kicks, weather


def _concat_players(recv_rows, rush_rows, qb_rows):
    parts = []
    if recv_rows:
        parts.append(pd.concat(recv_rows, ignore_index=True))
    if rush_rows:
        parts.append(pd.concat(rush_rows, ignore_index=True))
    if qb_rows:
        parts.append(pd.concat(qb_rows, ignore_index=True))
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts, ignore_index=True)


def _prior_mean(frame, column, groups, minimum):
    """Mean of earlier rows in the group. The current row is not included."""
    ordered = frame.sort_values(groups + ['season', 'week', 'game_id'])
    prior = ordered.groupby(groups, sort=False)[column].transform(lambda s: s.shift(1).expanding().mean())
    count = ordered.groupby(groups, sort=False).cumcount()
    prior = prior.where(count >= minimum)
    ordered = ordered.copy()
    ordered['_prior'] = prior.to_numpy()
    return ordered


def _season_sums(frame, columns, groups):
    ordered = frame.sort_values(groups + ['season', 'week', 'game_id']).copy()
    count = ordered.groupby(groups, sort=False).cumcount()
    ordered['_n'] = count
    for column in columns:
        ordered[f'{column}_sum'] = ordered.groupby(groups, sort=False)[column].transform(lambda s: s.shift(1).expanding().sum())
    return ordered


# The list is fixed here, before any result is computed. A market in parentheses
# is the only place that variable is tested.
def feature_list():
    """(column, plain label, markets, timing). timing 'observed' cannot pass."""
    game = ('spread', 'total', 'h2h')
    side = ('spread', 'h2h')
    rows = [
        ('travel_edge', 'Travel, road miles minus home miles', game, 'prekickoff'),
        ('tz_edge', 'Time zones crossed, road minus home', game, 'prekickoff'),
        ('body_edge', 'Body clock, road penalty minus home', side, 'prekickoff'),
        ('body_sum', 'Body clock, both teams', ('total',), 'prekickoff'),
        ('rest_diff', 'Rest days, home minus road', game, 'prekickoff'),
        ('short_diff', 'Short week, home minus road', game, 'prekickoff'),
        ('bye_diff', 'Off a bye, home minus road', game, 'prekickoff'),
        ('altitude_site', 'Denver altitude', game, 'prekickoff'),
        ('turf', 'Turf instead of grass', game, 'prekickoff'),
        ('dome', 'Indoor roof', game, 'prekickoff'),
        ('divisional', 'Divisional game', game, 'prekickoff'),
        ('third_straight_road', 'Third straight road game', game, 'prekickoff'),
        ('early_week', 'Week 1 to 3', game, 'prekickoff'),
        ('early_x_short', 'Week 1 to 3 times the short-week gap', game, 'prekickoff'),
        ('elim_diff', 'Eliminated, road minus home', game, 'prekickoff'),
        ('clinch_diff', 'Clinched a playoff spot, road minus home', game, 'prekickoff'),
        ('qb_former_diff', 'Quarterback facing a former team', game, 'prekickoff'),
        ('coach_former_diff', 'Head coach facing a former team', game, 'prekickoff'),
        ('backup_first_diff', 'Backup quarterback, first start', game, 'prekickoff'),
        ('rookie_x_pressure', 'Rookie quarterback times opponent pressure rate', game, 'prekickoff'),
        ('qb_press_epa_matchup', 'Quarterback EPA under pressure times opponent pressure rate', game, 'prekickoff'),
        ('qb_contract_diff', 'Quarterback contract year, home minus road', game, 'prekickoff'),
        ('ol_out_diff', 'Offensive linemen out, road minus home', game, 'prekickoff'),
        ('center_out_diff', 'Center out, road minus home', game, 'prekickoff'),
        ('secondary_out_diff', 'Secondary out, road minus home', game, 'prekickoff'),
        ('passrush_out_diff', 'Pass rush out, road minus home', game, 'prekickoff'),
        ('pressure_allowed_diff', 'Pressure rate allowed, home minus road', game, 'prekickoff'),
        ('wr1_q_diff', 'WR1 questionable, road minus home', game, 'prekickoff'),
        ('wr1_out_diff', 'WR1 out, road minus home', game, 'prekickoff'),
        ('limited_return_diff', 'Snap limit after an injury return, road minus home', game, 'prekickoff'),
        ('rz_luck_diff', 'Red-zone touchdown rate, home minus road', game, 'prekickoff'),
        ('fumble_luck_diff', 'Own-fumble recovery rate, home minus road', game, 'prekickoff'),
        ('to_margin_diff', 'Turnover margin per game, home minus road', game, 'prekickoff'),
        ('pythag_diff', 'Wins minus Pythagorean wins, home minus road', game, 'prekickoff'),
        ('close_luck_diff', 'Close-game win rate minus a coin flip, home minus road', game, 'prekickoff'),
        ('two_min_diff', 'Two-minute EPA per play, home minus road', game, 'prekickoff'),
        ('top_diff', 'Time of possession, home minus road', game, 'prekickoff'),
        ('plays_diff', 'Play count, home minus road', game, 'prekickoff'),
        ('neutral_pass_diff', 'Neutral-situation pass rate, home minus road', game, 'prekickoff'),
        ('false_start_x_dome', 'Road false starts per game, in a dome', game, 'prekickoff'),
        ('thu_short_any', 'Thursday game after a Sunday game', game, 'prekickoff'),
        ('tz_short_diff', 'Two or more time zones on a short week, home minus road', game, 'prekickoff'),
        ('snapper_change_diff', 'Long snapper or holder changed, road minus home', side, 'prekickoff'),
        ('snapper_change_any', 'Long snapper or holder changed, either team', ('total',), 'prekickoff'),
        ('wind_climate', 'Stadium wind in earlier seasons, this month', ('total',), 'prekickoff'),
        ('temp_climate', 'Stadium temperature in earlier seasons, this month', ('total',), 'prekickoff'),
        ('precip_climate', 'Stadium rain rate in earlier seasons, this month', ('total',), 'prekickoff'),
        ('heat_north_south', 'Heat index, northern visitor in the south, weeks 1 to 4', ('total',), 'prekickoff'),
        ('kicker_long_rate', 'Home kicker make rate from 50 or more yards', ('total',), 'prekickoff'),
        ('kicker_x_wind_climate', 'Kicker long rate times stadium wind norm', ('total',), 'prekickoff'),
        ('props_vs_total', 'Prop yard lines divided by the game total', ('total',), 'prekickoff'),
        ('ref_pen', 'Referee penalty count, earlier games', ('total',), 'prekickoff'),
        ('ref_pace', 'Referee play count, earlier games', ('total',), 'prekickoff'),
        ('ref_total_bias', 'Referee total versus the close, earlier games', ('total',), 'prekickoff'),
        ('ref_home_bias', 'Referee home margin versus the close, earlier games', side, 'prekickoff'),
        ('line_move', 'Line move, close minus open', game, 'prekickoff'),
        ('line_freeze', 'Line unchanged from open to close', game, 'prekickoff'),
        ('quote_span_hours', 'Hours between the first and last saved quote', game, 'prekickoff'),
        ('late_line_move', 'Line move in the last three hours', game, 'prekickoff'),
        ('wind_observed', 'Observed wind, game day', ('total',), 'observed'),
        ('temp_observed', 'Observed temperature, game day', ('total',), 'observed'),
        ('obs_precip', 'Observed rain, game day', ('total',), 'observed'),
        ('kicker_x_wind_observed', 'Kicker long rate times observed wind', ('total',), 'observed'),
    ]
    props = [
        ('snap_trend', 'Snap share, last 3 games versus earlier', 'prekickoff'),
        ('route_trend', 'Route share, last 3 games versus earlier', 'prekickoff'),
        ('air_trend', 'Air-yard share, last 3 games versus earlier', 'prekickoff'),
        ('depth_level', 'Target depth, earlier games', 'prekickoff'),
        ('depth_trend', 'Target depth, last 3 versus earlier', 'prekickoff'),
        ('yac_matchup', 'Receiver YAC minus the defense YAC allowed', 'prekickoff'),
        ('gl_share', 'Running back share of goal-line carries', 'prekickoff'),
        ('book_count', 'Number of books posting the prop', 'prekickoff'),
        ('line_move', 'Prop line, close minus open', 'prekickoff'),
        ('line_freeze', 'Prop line unchanged from open to close', 'prekickoff'),
        ('quote_span_hours', 'Hours between the first and last saved prop quote', 'prekickoff'),
        ('late_line_move', 'Prop line move in the last three hours', 'prekickoff'),
        ('contract_year', 'Player contract year', 'prekickoff'),
        ('road_dome', 'Player on the road indoors', 'prekickoff'),
        ('altitude_visit', 'Player visiting Denver', 'prekickoff'),
        ('short_week', 'Player on a short week', 'prekickoff'),
        ('third_road', 'Player on a third straight road game', 'prekickoff'),
        ('tz_short', 'Player crossing two time zones on a short week', 'prekickoff'),
        ('early_week', 'Player in week 1 to 3', 'prekickoff'),
        ('pressure_matchup', 'Passer EPA under pressure times opponent pressure rate', 'prekickoff'),
        ('teammate_wr_out', 'Teammate receivers out', 'prekickoff'),
        ('wr1_questionable_self', 'This receiver is the questionable WR1', 'prekickoff'),
        ('limited_return_self', 'This player is on a snap limit after a return', 'prekickoff'),
        ('line_per_implied_point', 'Prop line divided by the implied team total', 'prekickoff'),
    ]
    specs = []
    for column, label, markets, timing in rows:
        for market in markets:
            specs.append({'column': column, 'columns': [column], 'label': label, 'market': market,
                          'timing': timing, 'min_train': MIN_TRAIN})
    for column, label, timing in props:
        specs.append({'column': column, 'columns': [column], 'label': label, 'market': 'prop',
                      'timing': timing, 'min_train': MIN_TRAIN})
    specs.append({'column': 'combined_spread', 'columns': [
        'travel_edge', 'tz_edge', 'rest_diff', 'bye_diff', 'short_diff', 'dome', 'turf',
        'third_straight_road', 'early_week', 'divisional', 'pythag_diff', 'to_margin_diff', 'ol_out_diff', 'secondary_out_diff'],
        'label': 'Combined spread model', 'market': 'spread', 'timing': 'prekickoff', 'min_train': MIN_TRAIN_COMBINED})
    specs.append({'column': 'combined_total', 'columns': [
        'dome', 'turf', 'altitude_site', 'wind_climate', 'temp_climate', 'early_week', 'plays_diff',
        'neutral_pass_diff', 'rz_luck_sum', 'thu_short_any', 'heat_north_south'],
        'label': 'Combined total model', 'market': 'total', 'timing': 'prekickoff', 'min_train': MIN_TRAIN_COMBINED})
    specs.append({'column': 'combined_prop', 'columns': [
        'snap_trend', 'air_trend', 'depth_trend', 'yac_matchup', 'book_count', 'contract_year', 'road_dome',
        'short_week', 'teammate_wr_out'],
        'label': 'Combined prop model', 'market': 'prop', 'timing': 'prekickoff', 'min_train': MIN_TRAIN_COMBINED})
    return specs


def _score_spec(frame, spec):
    missing = [column for column in spec['columns'] if column not in frame.columns]
    if missing:
        return None
    sub = frame[frame.market == spec['market']].copy()
    mask = sub.y.notna() & sub.p.notna() & (sub.p > 0) & (sub.p < 1)
    values = sub[spec['columns']]
    if len(spec['columns']) == 1:
        mask = mask & values.iloc[:, 0].notna()
    else:
        mask = mask & values.notna().any(axis=1)
    sub = sub.loc[mask]
    if len(sub) == 0:
        return None
    keys = np.array([season_key(s, w) for s, w in zip(sub.season, sub.week)])
    pred, detail = walk_forward(keys, sub.y.to_numpy(), sub.p.to_numpy(), sub[spec['columns']].to_numpy(dtype=float), spec['min_train'])
    for test_key, train_key, _beta, _n in detail:
        if train_key >= test_key:
            raise RuntimeError(f'leakage: trained through {train_key} and scored {test_key}')
    seasons = {}
    y = sub.y.to_numpy()
    p = sub.p.to_numpy()
    clusters = sub.cluster.astype(str).to_numpy()
    for season in TEST_SEASONS:
        chosen = (sub.season.to_numpy() == season) & np.isfinite(pred)
        block = {'n': int(chosen.sum()), 'timing': spec['timing']}
        if chosen.sum() == 0:
            # Rows that had the number, even when earlier weeks were too thin to fit.
            block['n'] = int((sub.season.to_numpy() == season).sum())
            seasons[season] = block
            continue
        ll = bootstrap_improvement(log_loss(y[chosen], p[chosen]), log_loss(y[chosen], pred[chosen]), clusters[chosen])
        br = bootstrap_improvement(brier(y[chosen], p[chosen]), brier(y[chosen], pred[chosen]), clusters[chosen])
        betas = [beta for key, _train, beta, _n in detail if int(key) // 100 == season]
        block.update({
            'n': ll['n'], 'll_delta': ll['delta'], 'll_low': ll['low'], 'll_high': ll['high'],
            'brier_delta': br['delta'], 'p': ll['p'], 'games': ll['games'],
            'beta': float(np.mean([np.mean(beta) for beta in betas])) if betas else None,
        })
        if spec['market'] == 'prop' and len(spec['columns']) == 1 and 'actual' in sub.columns:
            residual = sub.actual.to_numpy()[chosen] - sub.line.to_numpy()[chosen]
            feature = sub[spec['columns'][0]].to_numpy()[chosen]
            ok = np.isfinite(residual) & np.isfinite(feature)
            if ok.sum() >= 30 and np.std(feature[ok]) > 0 and np.std(residual[ok]) > 0:
                block['stat_r'] = float(np.corrcoef(feature[ok], residual[ok])[0, 1])
        seasons[season] = block
    return seasons


def _overall(seasons):
    if seasons is None:
        return 'unavailable'
    labels = [decide_season(seasons.get(season)) for season in TEST_SEASONS]
    if labels == ['pass', 'pass']:
        return 'pass'
    if 'not pre-kickoff' in labels:
        return 'not pre-kickoff'
    if all(label == 'unavailable' for label in labels):
        return 'unavailable'
    if all(label == 'too few' for label in labels):
        return 'too few'
    return 'fail'


def score_markets(markets):
    """Walk-forward every predeclared variable. Returns the report rows."""
    results = []
    for spec in feature_list():
        print(f"  score {spec['market']} {spec['label']}", flush=True)
        seasons = _score_spec(markets, spec)
        results.append({'label': spec['label'], 'market': spec['market'], 'column': spec['column'],
                        'seasons': seasons if seasons is not None else {2025: None, 2026: None},
                        'verdict': _overall(seasons)})
    families = {}
    for index, row in enumerate(results):
        for season, block in row['seasons'].items():
            if not block or block.get('timing') == 'observed' or block.get('n', 0) < MIN_SCORED or 'p' not in block:
                continue
            families.setdefault((row['market'], season), []).append((index, block['p']))
    for (market, season), items in families.items():
        adjusted = benjamini_hochberg([p for _index, p in items])
        for (index, _p), q in zip(items, adjusted):
            results[index]['seasons'][season]['q'] = float(q)
    for row in results:
        if row['verdict'] != 'unavailable':
            row['verdict'] = _overall(row['seasons'])
    return results


def _self_check(markets):
    spread = markets[(markets.market == 'spread') & markets.y.notna() & markets.p.notna()]
    cover = float(spread.y.mean())
    price = float(spread.p.mean())
    sentence = (f"Home teams covered the close on {cover:.3f} of {len(spread)} scored spreads. "
                f"The mean no-vig home price was {price:.3f}.")
    if not (0.42 <= cover <= 0.55 and 0.45 <= price <= 0.55):
        raise SystemExit(sentence + ' Self-check failed, so no report was written.')
    return sentence


def _counts_sentence(markets, counts):
    parts = []
    for season in TEST_SEASONS:
        for market in ('spread', 'total', 'h2h', 'prop'):
            n = int(((markets.season == season) & (markets.market == market)).sum())
            parts.append(f'{season} {market} {n}')
    sources = counts.get('by_source') or {}
    source_text = ', '.join(f'{name} {n}' for name, n in sorted(sources.items()))
    props = markets[(markets.market == 'prop') & (markets.season == 2026)]
    weeks = props.week.value_counts().sort_index()
    week_text = ', '.join(f'week {int(week)} {int(n)}' for week, n in weeks.items())
    return ('Scored rows: ' + ', '.join(parts) + f'. Price source: {source_text}. Kalshi was not used as a close (0 rows). '
            f'2026 props are the saved closes, not every game that season: {week_text}.')


def _price_sentence(counts):
    sources = counts.get('by_source') or {}
    bits = [f'{name}: {n}' for name, n in sorted(sources.items())]
    return ('Closing chance, in order: Pinnacle no-vig when a saved two-sided close exists, else the median saved book, '
            'else the nflverse consensus close for games and the Endzone consensus or fair price for props. '
            'Counts: ' + '; '.join(bits) + '. Kalshi: 0.')


def _jsonable(value):
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (np.floating, float)):
        if not np.isfinite(value):
            return None
        return float(value)
    if isinstance(value, (np.integer, int)):
        return int(value)
    return value


def write_report(markets, counts, results):
    check = _self_check(markets)
    passed = [{'label': row['label'], 'market': row['market']} for row in results if row['verdict'] == 'pass']
    closest = []
    for market in ('spread', 'total', 'h2h', 'prop'):
        best = None
        for row in results:
            if row['market'] != market or row['verdict'] == 'pass':
                continue
            for season in TEST_SEASONS:
                block = row['seasons'].get(season) or {}
                if block.get('n', 0) >= MIN_SCORED and 'q' in block:
                    if best is None or block['q'] < best[0]:
                        best = (block['q'], row['label'], season, block)
        if best:
            q, label, season, block = best
            closest.append(f"{label} on the {market}, {season}: q {_fmt(q, 3)}, log-loss change {_fmt(block['ll_delta'])}. Still a fail.")
    missing = []
    for row in results:
        if row['verdict'] == 'unavailable':
            missing.append((row['label'], f"No saved row had this number on the {row['market']} market."))
    notes = []
    for row in results:
        if row['market'] != 'prop':
            continue
        for season in TEST_SEASONS:
            block = row['seasons'].get(season) or {}
            if 'stat_r' in block:
                notes.append(f"{row['label']}, {season}: correlation with stat minus line {_fmt(block['stat_r'], 3)} on {block['n']} props.")
    summary = {
        'passed': passed,
        'counts_sentence': _counts_sentence(markets, counts),
        'self_check_sentence': check,
        'results': results,
        'closest': closest,
        'unavailable': list(UNAVAILABLE) + missing,
        'price_sentence': _price_sentence(counts),
        'prop_notes': notes,
    }
    text = render_markdown(summary)
    out = ROOT / 'docs' / 'RESIDUAL_SEARCH.md'
    out.write_text(text)
    folder = ROOT / 'research' / 'residual'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'results.json').write_text(json.dumps(_jsonable({
        'passed': passed, 'results': results, 'counts': counts, 'self_check': check,
    }), indent=2))
    props = markets[markets.market == 'prop']
    if len(props):
        keep = props[['player_id', 'season', 'week', 'metric', 'line', 'p', 'y', 'actual', 'price_source']].copy()
        (folder / 'props.json').write_text(keep.to_json(orient='records'))
    if passed:
        payload = {
            'schema': 'coach-residual-watch-v1',
            'adopted': False,
            'notice': 'A comparison, not a pick. This does not change a served chance.',
            'gate': {'minBets': 200, 'requireClvLowAboveZero': True},
            'angles': [{'name': row['label'], 'market': row['market'], 'column': row['column']} for row in results if row['verdict'] == 'pass'],
        }
        (ROOT / 'assets' / 'residual-watch.json').write_text(json.dumps(payload, indent=2) + '\n')
    return out, passed


def main():
    import residual_data
    markets, counts = residual_data.build_frame()
    print('scoring', flush=True)
    results = score_markets(markets)
    path, passed = write_report(markets, counts, results)
    print(path)
    print('passed', len(passed))


if __name__ == '__main__':
    main()
