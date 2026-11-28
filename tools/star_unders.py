"""Do unders on star and popular-team players beat the close?

The saved Endzone history (kept outside git) has a closing line, an opening
line, and one pair of American prices on the closing line. It does not have
the price that was available at the opening line, so closing-line value is
unavailable. What can be measured is the profit of betting the under at the
saved closing price, and how far the number moved from open to close.

Star means a prior-season fantasy rank: top 12 quarterbacks and tight ends,
top 24 running backs and receivers. Popular teams are Dallas, Green Bay,
Pittsburgh, Kansas City, San Francisco and Philadelphia, fixed before the
test. This is a logged comparison, not a pick.
"""

import json
import os
from collections import defaultdict
from pathlib import Path

import line_shop

SCHEMA = 'coach-star-unders-v1'
SIGNAL = 'star-unders'
STAR_N = {'QB': 12, 'RB': 24, 'WR': 24, 'TE': 12}
POPULAR = {'DAL', 'GB', 'PIT', 'KC', 'SF', 'PHI'}
MARKETS = {
    'player_pass_yds': 'passing_yards',
    'player_rush_yds': 'rushing_yards',
    'player_reception_yds': 'receiving_yards',
    'player_receptions': 'receptions',
    'player_pass_attempts': 'attempts',
    'player_pass_completions': 'completions',
    'player_pass_tds': 'passing_tds',
}
DEFAULT_RAW = os.environ.get(
    'ENDZONE_RAW_DIR',
    '/cursor/stores/store-007196c2-0690-4d6f-bc64-c5a888d555a2/endzone-raw',
)


def american_to_decimal(price):
    price = float(price)
    if price == 0:
        return None
    if price > 0:
        return 1 + price / 100
    return 1 + 100 / (-price)


def implied(price):
    price = float(price)
    if price == 0:
        return None
    if price > 0:
        return 100 / (price + 100)
    return (-price) / ((-price) + 100)


def ppr(stats):
    get = lambda key: stats.get(key) or 0
    return (
        0.04 * get('passing_yards') + 4 * get('passing_tds') - 2 * get('passing_interceptions')
        + 0.1 * get('rushing_yards') + 6 * get('rushing_tds')
        + 0.1 * get('receiving_yards') + 6 * get('receiving_tds') + get('receptions')
        - 2 * (get('rushing_fumbles_lost') + get('receiving_fumbles_lost'))
    )


def prior_ranks(rows, stat_keys):
    """Prior-season fantasy rank by position. A rank uses only that season's games."""
    points = defaultdict(float)
    position = {}
    for row in rows:
        if row.get('seasonType') != 'REG':
            continue
        stats = dict(zip(stat_keys, row.get('stats') or []))
        position[row['playerId']] = row.get('position')
        points[(row['playerId'], row['season'])] += ppr(stats)
    grouped = defaultdict(list)
    for (player_id, season), total in points.items():
        grouped[(season, position.get(player_id))].append((total, player_id))
    ranks = {}
    for key, values in grouped.items():
        values.sort(reverse=True)
        for index, (_, player_id) in enumerate(values, start=1):
            ranks[(player_id, key[0])] = index
    return ranks, position


def is_star(player_id, season, ranks, position):
    rank = ranks.get((player_id, season - 1))
    limit = STAR_N.get(position.get(player_id))
    if rank is None or limit is None:
        return False
    return rank <= limit


def score_under(actual, line, over_american, under_american, open_line=None):
    """One under bet at a saved price. None when the price or the result is missing."""
    if actual is None or line is None or over_american is None or under_american is None:
        return None
    actual, line = float(actual), float(line)
    if actual == line:
        return None
    over_p, under_p = implied(over_american), implied(under_american)
    decimal = american_to_decimal(under_american)
    if not over_p or not under_p or not decimal or over_p + under_p <= 0:
        return None
    fair = under_p / (over_p + under_p)
    hit = actual < line
    row = {
        'hit': hit,
        'fair': fair,
        'profit': (decimal - 1) if hit else -1,
    }
    if open_line is not None and open_line != '':
        row['closeMinusOpen'] = line - float(open_line)
    return row


def _blank():
    return {'hits': [], 'fairs': [], 'profits': [], 'moves': []}


def _finish(bucket):
    n = len(bucket['profits']) if bucket['profits'] else len(bucket['fairs'])
    if not n:
        return {
            'n': 0, 'underHitRate': None, 'meanUnderFair': None,
            'profitAtSavedUnderPrice': line_shop.summarize([]),
            'closeMinusOpen': line_shop.summarize([]),
        }
    return {
        'n': n,
        'underHitRate': round(sum(1 for hit in bucket['hits'] if hit) / n, 4),
        'meanUnderFair': round(sum(bucket['fairs']) / n, 4) if bucket['fairs'] else None,
        'profitAtSavedUnderPrice': line_shop.summarize(bucket['profits']),
        'closeMinusOpen': line_shop.summarize(bucket['moves']),
    }


def summarize_rows(scored):
    """scored items are dicts with season, star, popular, and score_under fields."""
    groups = {
        'stars': defaultdict(_blank),
        'popularTeams': defaultdict(_blank),
        'everyone': defaultdict(_blank),
    }
    for row in scored:
        score = row.get('score')
        if not score:
            continue
        targets = [('everyone', row['season']), ('everyone', 'all')]
        if row.get('star'):
            targets += [('stars', row['season']), ('stars', 'all')]
        if row.get('popular'):
            targets += [('popularTeams', row['season']), ('popularTeams', 'all')]
        for name, season in targets:
            bucket = groups[name][str(season)]
            bucket['hits'].append(score['hit'])
            bucket['fairs'].append(score['fair'])
            if 'profit' in score:
                bucket['profits'].append(score['profit'])
            if 'closeMinusOpen' in score:
                bucket['moves'].append(score['closeMinusOpen'])
    return {
        name: {season: _finish(bucket) for season, bucket in seasons.items()}
        for name, seasons in groups.items()
    }


def _stats_index(rows, stat_keys):
    index = {}
    teams = {}
    for row in rows:
        stats = dict(zip(stat_keys, row.get('stats') or []))
        index[(row['playerId'], row['season'], row['week'])] = stats
        teams[(row['playerId'], row['season'], row['week'])] = row.get('team')
    return index, teams


def _game_parts(game_id):
    text = str(game_id or '')
    if len(text) < 7:
        return None, None
    try:
        return int(text[:4]), int(text[5:7])
    except ValueError:
        return None, None


def load_saved(raw_dir, stats_rows, stat_keys, ranks, position):
    """Read saved history and fair-close files. Prices stay out of the return."""
    index, teams = _stats_index(stats_rows, stat_keys)
    priced, fair = [], []
    raw = Path(raw_dir)
    if not raw.is_dir():
        return priced, fair, 'saved prop files unavailable'
    for path in sorted(raw.glob('hist_*.json')):
        try:
            data = json.loads(path.read_text()).get('data') or {}
        except (OSError, json.JSONDecodeError):
            continue
        market = MARKETS.get(data.get('market'))
        player_id = data.get('player_id')
        if not market or not player_id:
            continue
        for game in data.get('games') or []:
            season, week = _game_parts(game.get('game_id'))
            stats = index.get((player_id, season, week))
            if season is None or not stats or stats.get(market) is None:
                continue
            score = score_under(
                stats.get(market), game.get('line'), game.get('over_odds'),
                game.get('under_odds'), game.get('open_line'),
            )
            if not score:
                continue
            team = teams.get((player_id, season, week))
            priced.append({
                'season': season,
                'star': is_star(player_id, season, ranks, position),
                'popular': team in POPULAR,
                'score': score,
            })
    for path in sorted(raw.glob('probs_*.json')):
        try:
            data = json.loads(path.read_text()).get('data') or {}
        except (OSError, json.JSONDecodeError):
            continue
        season, week = _game_parts(data.get('game_id'))
        if season is None:
            continue
        for prop in data.get('props') or []:
            market = MARKETS.get(prop.get('market'))
            player_id = prop.get('player_id')
            if not market or not player_id:
                continue
            stats = index.get((player_id, season, week))
            if not stats or stats.get(market) is None:
                continue
            line = prop.get('consensus_line')
            chosen = None
            for item in prop.get('lines') or []:
                if item.get('line') == line:
                    chosen = item
                    break
            if not chosen or line is None:
                continue
            under = (chosen.get('under') or {}).get('fair_prob')
            over = (chosen.get('over') or {}).get('fair_prob')
            if under is None and over is None:
                continue
            actual = float(stats[market])
            if float(line) == actual:
                continue
            under_fair = float(under) if under is not None else 1 - float(over)
            fair_rows = {
                'hit': actual < float(line),
                'fair': under_fair,
            }
            team = teams.get((player_id, season, week))
            fair.append({
                'season': season,
                'star': is_star(player_id, season, ranks, position),
                'popular': team in POPULAR,
                'score': fair_rows,
            })
    return priced, fair, None


def build_report(priced, fair, note=None):
    clv = {
        'n': 0, 'mean': None, 'low': None, 'high': None, 'passes': False,
        'reason': (
            'The saved quote is the closing price. An earlier price is unavailable, '
            'so closing-line value is unavailable.'
        ),
    }
    return {
        'schema': SCHEMA,
        'signal': SIGNAL,
        'adopted': False,
        'shown': False,
        'notice': 'Logged test only. Not shown as a pick. A comparison, not a pick.',
        'definition': (
            'Star: prior-season fantasy rank, top 12 QB and TE, top 24 RB and WR. '
            'Popular teams: DAL, GB, PIT, KC, SF, PHI.'
        ),
        'clv': clv,
        'lineShopPropUnders': 'unavailable',
        'lineShopNote': 'The line-shop log is game moneylines and spreads, not player-prop unders.',
        'savedClosingPrices': summarize_rows(priced),
        'fairCloses': summarize_rows(fair),
        'sourceNote': note or (
            'History files have a closing American price and an opening line. '
            'Fair-close files have a no-vig chance and no price. Raw rows are not stored here.'
        ),
    }


def measure(stats_path, raw_dir):
    stats = json.loads(Path(stats_path).read_text())
    rows = stats.get('rows') or []
    keys = stats.get('statKeys') or []
    ranks, position = prior_ranks(rows, keys)
    priced, fair, missing = load_saved(raw_dir, rows, keys, ranks, position)
    if missing:
        report = build_report([], [])
        report['savedClosingPrices'] = 'unavailable'
        report['fairCloses'] = 'unavailable'
        report['sourceNote'] = missing
        return report
    return build_report(priced, fair)


def main():
    root = Path(__file__).resolve().parents[1]
    out = root / 'assets' / 'star-unders.json'
    if not Path(DEFAULT_RAW).is_dir():
        print('saved prop files unavailable; the log was left as it is')
        return 0
    report = measure(root / 'assets' / 'nfl-player-stats.json', DEFAULT_RAW)
    out.write_text(json.dumps(report, indent=2) + '\n')
    clv = report['clv']
    print(f"star unders: closing-line value n={clv['n']} ({clv['reason']})")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
