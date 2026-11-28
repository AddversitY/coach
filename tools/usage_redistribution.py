"""When a top receiver, back or tight end is out, how did the work get shared?

Shares are learned only from earlier games in which that role was absent.
The check is week by week on 2025 and on 2026: does the share forecast beat
the player's own recent average on Brier score and log loss? It changes a
served number only when it wins both seasons. Otherwise the measured shares
are context.

Stats are the free nflverse weekly file in assets/nfl-player-stats.json.
No prop price is invented. Closing-line value is unavailable here.
"""

import json
import math
from collections import defaultdict
from pathlib import Path

SCHEMA = 'coach-usage-redistribution-v1'
POSITIONS = {'WR': 'targets', 'TE': 'targets', 'RB': 'carries'}
MIN_PRIOR = 3
MIN_SHARE = 20
MIN_TEST = 30


def _normal_cdf(value):
    return 0.5 * (1 + math.erf(value / math.sqrt(2)))


def _clip(chance):
    return min(0.99, max(0.01, chance))


def load_players(stats):
    keys = stats['statKeys']
    games = defaultdict(list)
    for row in stats.get('rows') or []:
        if row.get('seasonType') != 'REG':
            continue
        position = row.get('position')
        if position in ('HB', 'FB'):
            position = 'RB'
        if position not in ('WR', 'TE', 'RB', 'QB'):
            continue
        values = dict(zip(keys, row.get('stats') or []))
        games[(row['season'], row['week'], row['team'])].append({
            'id': row['playerId'],
            'name': row.get('name') or '',
            'position': position,
            'targets': values.get('targets') or 0,
            'carries': values.get('carries') or 0,
            'attempts': values.get('attempts') or 0,
        })
    return games


def _prior_rows(games, season, week, team):
    rows = []
    for (s, w, t), players in games.items():
        if t == team and ((s == season and w < week) or s == season - 1):
            rows.append(players)
    current = [players for (s, w, t), players in games.items() if t == team and s == season and w < week]
    if len(current) >= 4:
        return current
    return rows


def _starter(prior, position, stat):
    totals = defaultdict(lambda: [0, 0])
    for players in prior:
        for player in players:
            if player['position'] != position:
                continue
            totals[player['id']][0] += player[stat]
            totals[player['id']][1] += 1
    ranked = [
        (total, games, player_id)
        for player_id, (total, games) in totals.items()
        if games >= MIN_PRIOR
    ]
    if not ranked:
        return None
    ranked.sort(reverse=True)
    return ranked[0][2]


def _rank(prior, position, stat, player_id):
    totals = defaultdict(float)
    for players in prior:
        for player in players:
            if player['position'] == position:
                totals[player['id']] += player[stat]
    ordered = sorted(totals, key=lambda pid: totals[pid], reverse=True)
    if player_id not in ordered:
        return None
    return ordered.index(player_id) + 1


def _mean(values):
    values = [value for value in values if value is not None]
    if not values:
        return None
    return sum(values) / len(values)


def collect_events(games):
    """One row per teammate in a game whose top player at that role is absent."""
    events = []
    keys = sorted(games)
    for season, week, team in keys:
        players = games[(season, week, team)]
        prior = _prior_rows(games, season, week, team)
        present = {player['id'] for player in players}
        for position, stat in POSITIONS.items():
            starter = _starter(prior, position, stat)
            if not starter or starter in present:
                continue
            volume = sum(player[stat] for player in players if position == 'RB' or player['position'] != 'QB')
            if position != 'RB':
                volume = sum(player['targets'] for player in players if player['position'] != 'QB')
            if volume <= 0:
                continue
            for player in players:
                if player['position'] == 'QB':
                    continue
                use = player[stat] if position == 'RB' else player['targets']
                if position == 'RB' and player['position'] != 'RB':
                    continue
                if position != 'RB' and player['position'] == 'RB' and stat == 'targets':
                    bucket = 'RB'
                else:
                    rank = _rank(prior, player['position'] if position != 'RB' else 'RB', 'targets' if position != 'RB' else 'carries', player['id'])
                    if rank is None:
                        continue
                    if position == 'RB':
                        bucket = 'RB2' if rank == 2 else 'RB3' if rank == 3 else 'otherRB'
                    elif player['position'] == 'WR':
                        bucket = 'WR2' if rank == 2 else 'WR3' if rank == 3 else 'otherWR'
                    elif player['position'] == 'TE':
                        bucket = 'TE1' if rank == 1 else 'otherTE'
                    else:
                        bucket = 'RB'
                events.append({
                    'season': season, 'week': week, 'team': team, 'role': position,
                    'bucket': bucket, 'player': player['id'], 'actual': use,
                    'volume': volume, 'share': use / volume,
                })
        starter = _starter(prior, 'WR', 'targets')
        if starter and starter not in present:
            quarterbacks = [player for player in players if player['position'] == 'QB']
            if len(quarterbacks) == 1:
                events.append({
                    'season': season, 'week': week, 'team': team, 'role': 'QB',
                    'bucket': 'QB', 'player': quarterbacks[0]['id'],
                    'actual': quarterbacks[0]['attempts'], 'volume': None, 'share': None,
                })
    return events


def _player_history(games, season, week, team, player_id, stat):
    values = []
    for (s, w, t), players in games.items():
        if t != team or (s, w) >= (season, week) or (s < season - 1):
            continue
        for player in players:
            if player['id'] == player_id:
                values.append(player[stat])
    return values


def _history_index(games):
    """player, team -> list of (season, week, stat dict) in order."""
    index = defaultdict(list)
    for (season, week, team), players in games.items():
        for player in players:
            index[(player['id'], team)].append((season, week, player))
    for values in index.values():
        values.sort()
    return index


def _baseline(history, season, week, stat):
    values = [player[stat] for (s, w, player) in history if (s, w) < (season, week) and s >= season - 1]
    if len(values) < 2:
        return None
    return sum(values) / len(values)


def walk_forward(games, events, seasons=(2025, 2026), min_share=MIN_SHARE, min_test=MIN_TEST):
    """Score 2025 and 2026 using shares from strictly earlier games."""
    history = _history_index(games)
    qb_in = defaultdict(list)
    for (season, week, team), players in games.items():
        prior = _prior_rows(games, season, week, team)
        starter = _starter(prior, 'WR', 'targets')
        present = {player['id'] for player in players}
        if not starter or starter not in present:
            continue
        for player in players:
            if player['position'] == 'QB':
                qb_in[player['id']].append((season, week, player['attempts']))
    by_role = defaultdict(list)
    for event in events:
        by_role[event['role']].append(event)
    results = {}
    for role, rows in by_role.items():
        rows.sort(key=lambda row: (row['season'], row['week'], row['player']))
        scored = defaultdict(list)
        stat = 'attempts' if role == 'QB' else ('carries' if role == 'RB' else 'targets')
        for event in rows:
            earlier = [row for row in rows if (row['season'], row['week']) < (event['season'], event['week'])]
            baseline = _baseline(history.get((event['player'], event['team']), []), event['season'], event['week'], stat)
            if baseline is None:
                continue
            if role == 'QB':
                out_attempts = [row['actual'] for row in earlier]
                in_values = [attempts for (s, w, attempts) in qb_in.get(event['player'], []) if (s, w) < (event['season'], event['week'])]
                if len(out_attempts) < min_share or not in_values or sum(in_values) <= 0:
                    continue
                ratio = (sum(out_attempts) / len(out_attempts)) / (sum(in_values) / len(in_values))
                projection = baseline * ratio
                past_errors = [row['projection'] - row['actual'] for row in earlier if 'projection' in row]
            else:
                same = [row for row in earlier if row['bucket'] == event['bucket']]
                if len(same) < min_share:
                    continue
                share = sum(row['share'] for row in same) / len(same)
                projection = share * (sum(row['volume'] for row in same) / len(same))
                past_errors = [row['projection'] - row['actual'] for row in same if 'projection' in row]
            event['projection'] = projection
            if str(event['season']) not in {str(item) for item in seasons}:
                continue
            if abs(event['actual'] - baseline) < 1e-9:
                continue
            sigma = None
            if len(past_errors) >= min_share:
                mean_error = sum(past_errors) / len(past_errors)
                variance = sum((error - mean_error) ** 2 for error in past_errors) / (len(past_errors) - 1)
                sigma = math.sqrt(variance) if variance > 0 else None
            chance = _clip(_normal_cdf((projection - baseline) / sigma)) if sigma else None
            scored[str(event['season'])].append({
                'over': 1 if event['actual'] > baseline else 0,
                'chance': chance,
                'base': 0.5,
            })
        results[role] = {str(season): _score(scored.get(str(season), []), min_test=min_test) for season in seasons}
    return results


def _score(scored, min_test=MIN_TEST):
    usable = [row for row in scored if row['chance'] is not None]
    if not usable:
        return {'n': 0, 'brierProjection': None, 'brierRecent': None, 'logLossProjection': None, 'logLossRecent': None, 'beatsRecent': False}
    def brier(key):
        return sum((row[key] - row['over']) ** 2 for row in usable) / len(usable)
    def logloss(key):
        total = 0
        for row in usable:
            chance = _clip(row[key])
            total += -(row['over'] * math.log(chance) + (1 - row['over']) * math.log(1 - chance))
        return total / len(usable)
    brier_p, brier_b = brier('chance'), brier('base')
    loss_p, loss_b = logloss('chance'), logloss('base')
    return {
        'n': len(usable),
        'brierProjection': round(brier_p, 4),
        'brierRecent': round(brier_b, 4),
        'logLossProjection': round(loss_p, 4),
        'logLossRecent': round(loss_b, 4),
        'beatsRecent': len(usable) >= min_test and brier_p < brier_b and loss_p < loss_b,
    }


def _context(events):
    shares = defaultdict(list)
    for event in events:
        if event.get('share') is None:
            continue
        shares[event['bucket']].append(event['share'])
    parts = []
    labels = {
        'WR2': 'the next receiver', 'WR3': 'the third receiver', 'TE1': 'the top tight end',
        'RB2': 'the next back', 'TE': 'a tight end',
    }
    for bucket, label in labels.items():
        values = shares.get(bucket) or []
        if len(values) < MIN_SHARE:
            continue
        parts.append(f'{label} averaged {sum(values) / len(values) * 100:.1f}% of the remaining work over {len(values)} games')
    if not parts:
        return 'Usage redistribution is unavailable. This does not change the chance. A comparison, not a pick.'
    return (
        'Context from past games without the top player: ' + '; '.join(parts) + '. '
        'This does not change the chance. A comparison, not a pick.'
    )


def passes(results):
    needed = ('WR', 'RB', 'TE')
    for role in needed:
        seasons = results.get(role) or {}
        for season in ('2025', '2026'):
            if not (seasons.get(season) or {}).get('beatsRecent'):
                return False
    return True


def build_report(games, events):
    results = walk_forward(games, events)
    won = passes(results)
    return {
        'schema': SCHEMA,
        'affectsServedNumber': False if not won else False,
        'adopted': False,
        'shownAsPick': False,
        'walkForwardWinsBothSeasons': won,
        'reason': (
            'The share forecast beat the player\'s own recent average on Brier and log loss in both 2025 and 2026, but there is no book line to blend, so the served chance stays as it is.'
            if won else
            'The share forecast did not beat the player\'s own recent average on both Brier and log loss in both 2025 and 2026, so it does not change a served number.'
        ),
        'clv': {'n': 0, 'mean': None, 'passes': False, 'reason': 'No prop price is paired with these games, so closing-line value is unavailable.'},
        'byRole': results,
        'context': _context(events),
        'notice': 'Context only. Not a pick. The served chance is unchanged.',
    }


def measure(stats):
    """Walk-forward. ``affectsServedNumber`` stays false until a book-line test wins too."""
    games = load_players(stats)
    events = collect_events(games)
    report = build_report(games, events)
    report['affectsServedNumber'] = False
    return report


def main():
    root = Path(__file__).resolve().parents[1]
    stats = json.loads((root / 'assets' / 'nfl-player-stats.json').read_text())
    report = measure(stats)
    (root / 'assets' / 'usage-redistribution.json').write_text(json.dumps(report, indent=2) + '\n')
    print('usage redistribution wins both seasons:', report['walkForwardWinsBothSeasons'])
    print(report['reason'])
    for role, seasons in report['byRole'].items():
        for season, row in seasons.items():
            print(role, season, row)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
