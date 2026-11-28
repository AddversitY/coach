"""Which book has not followed a sharp move yet.

The price-history workflow saves a price about every 30 minutes, and the
Worker store adds its own timestamps. This reads those saved prices. A sharp
move is Pinnacle when Pinnacle posted both sides, otherwise Kalshi when a
Kalshi series is in the saved rows, otherwise the median of the other books
when at least 3 of them posted a number. A book "hasn't moved yet" when it
was on that number and its latest saved price is still there.

The hours in the follow table are measured. A missing series stays
unavailable. Nothing here is a pick. A logged price is graded by closing
line value, the same way as the other logs, and it stays a comparison until
200 scored bets clear that bar.
"""

import json
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import edge_log
import line_shop

SCHEMA = 'coach-slow-book-v1'
SIGNAL = 'slow-book'
SHARP = ('pinnacle', 'kalshi')
LINE_MOVE = 0.5
PROB_MOVE = 0.03
MIN_CONSENSUS = 3
FRESH_HOURS = 3
NICKNAMES = {
    'cardinals': 'ARI', 'falcons': 'ATL', 'ravens': 'BAL', 'bills': 'BUF', 'panthers': 'CAR',
    'bears': 'CHI', 'bengals': 'CIN', 'browns': 'CLE', 'cowboys': 'DAL', 'broncos': 'DEN',
    'lions': 'DET', 'packers': 'GB', 'texans': 'HOU', 'colts': 'IND', 'jaguars': 'JAX',
    'chiefs': 'KC', 'raiders': 'LV', 'chargers': 'LAC', 'rams': 'LAR', 'dolphins': 'MIA',
    'vikings': 'MIN', 'patriots': 'NE', 'saints': 'NO', 'giants': 'NYG', 'jets': 'NYJ',
    'eagles': 'PHI', 'steelers': 'PIT', '49ers': 'SF', 'seahawks': 'SEA', 'buccaneers': 'TB',
    'titans': 'TEN', 'commanders': 'WAS',
}
BOOK_NAMES = {
    'fanduel': 'FanDuel', 'bovada': 'Bovada', 'betrivers': 'BetRivers', 'draftkings': 'DraftKings',
    'betmgm': 'BetMGM', 'pinnacle': 'Pinnacle', 'kalshi': 'Kalshi', 'ballybet': 'Bally Bet',
    'hardrockbet': 'Hard Rock', 'espnbet': 'ESPN Bet', 'fliff': 'Fliff',
}
MARKET_LABELS = {
    'spreads': 'spread', 'totals': 'total', 'h2h': 'moneyline',
    'player_pass_yds': 'passing yards', 'player_rush_yds': 'rushing yards',
    'player_reception_yds': 'receiving yards', 'player_receptions': 'receptions',
    'player_pass_attempts': 'pass attempts', 'player_pass_completions': 'completions',
    'player_pass_tds': 'passing touchdowns',
}


def book_name(book):
    return BOOK_NAMES.get(book, book)


def _threshold(market):
    return PROB_MOVE if market == 'h2h' else LINE_MOVE


def _same(a, b, market):
    return abs(a - b) < (1e-4 if market == 'h2h' else 1e-6)


def _moved(old, new, market):
    return abs(new - old) + 1e-12 >= _threshold(market)


def _usable(market):
    return market in ('spreads', 'totals', 'h2h') or str(market or '').startswith('player_')


def _number(market, sides):
    if market == 'h2h':
        if 'home' not in sides or 'away' not in sides:
            return None
        return line_shop.no_vig(sides['home'].get('decimal'), sides['away'].get('decimal'))
    if market == 'spreads':
        if 'home' in sides and sides['home'].get('line') is not None:
            return float(sides['home']['line'])
        if 'away' in sides and sides['away'].get('line') is not None:
            return -float(sides['away']['line'])
        return None
    for side in ('over', 'under'):
        if side in sides and sides[side].get('line') is not None:
            return float(sides[side]['line'])
    return None


def build_series(rows):
    """{(game, market, player, book): [{'at', 'number', 'sides'}]} sorted by time."""
    buckets = defaultdict(lambda: defaultdict(dict))
    for row in rows or []:
        side = line_shop._side(row)
        market = row.get('market')
        if side is None or not _usable(market) or not row.get('book') or not row.get('at') or not row.get('decimal'):
            continue
        game = line_shop._game(row)
        if not game[0] or not game[1]:
            continue
        buckets[(game, market, row.get('player') or '', row['book'])][row['at']][side] = row
    series = {}
    for key, times in buckets.items():
        market = key[1]
        points = []
        for at in sorted(times, key=lambda value: line_shop._parse(value) or datetime.min.replace(tzinfo=timezone.utc)):
            number = _number(market, times[at])
            if number is None:
                continue
            points.append({'at': at, 'number': number, 'sides': times[at]})
        if points:
            series[key] = points
    return series


def _latest(points, at):
    cutoff = line_shop._parse(at)
    if cutoff is None:
        return None
    found = None
    for point in points:
        parsed = line_shop._parse(point['at'])
        if parsed is not None and parsed <= cutoff:
            found = point
    return found


def _moves(points, market):
    if len(points) < 2:
        return []
    found = []
    base = points[0]
    for point in points[1:]:
        if _moved(base['number'], point['number'], market):
            found.append({'at': point['at'], 'old': base['number'], 'new': point['number']})
            base = point
    return found


def _consensus(series, game, market, player, skip):
    books = [key for key in series if key[0] == game and key[1] == market and key[2] == player
             and key[3] not in SHARP and key[3] != skip]
    times = sorted({point['at'] for key in books for point in series[key]},
                   key=lambda value: line_shop._parse(value) or datetime.min.replace(tzinfo=timezone.utc))
    points = []
    for at in times:
        numbers = []
        for key in books:
            latest = _latest(series[key], at)
            if latest is not None:
                numbers.append(latest['number'])
        if len(numbers) >= MIN_CONSENSUS:
            points.append({'at': at, 'number': statistics.median(numbers), 'sides': {}})
    return points


def _reference_series(series, game, market, player, book):
    """(name, points) in sharpest-first order, skipping a missing series."""
    found = []
    for name in SHARP:
        points = series.get((game, market, player, name))
        if points:
            found.append((name, points))
    consensus = _consensus(series, game, market, player, book)
    if consensus:
        found.append(('consensus', consensus))
    return found


def _lag(book_points, ref_points, market):
    """The book is still on a number the reference has since left."""
    if not book_points or not ref_points:
        return None
    current = book_points[-1]['number']
    latest = ref_points[-1]
    if not _moved(current, latest['number'], market):
        return None
    agreed = [point for point in ref_points if _same(point['number'], current, market)]
    if not agreed:
        return None
    later = [point for point in ref_points if line_shop._parse(point['at']) > line_shop._parse(agreed[-1]['at'])
             and _moved(current, point['number'], market)]
    if not later:
        return None
    return {'at': later[0]['at'], 'old': current, 'new': latest['number']}


def _fresh(book_points, newest, now_unused=None):
    last = line_shop._parse(book_points[-1]['at']) if book_points else None
    latest = line_shop._parse(newest)
    if last is None or latest is None:
        return False
    return (latest - last).total_seconds() <= FRESH_HOURS * 3600


def _bet(point, market, direction):
    if market == 'h2h':
        side = 'home' if direction > 0 else 'away'
    elif market == 'spreads':
        side = 'home' if direction < 0 else 'away'
    else:
        side = 'over' if direction > 0 else 'under'
    row = point['sides'].get(side)
    if not row or not row.get('decimal'):
        return None
    return {'market': market, 'side': side, 'outcome': row.get('outcome'), 'line': row.get('line'),
            'book': row.get('book'), 'decimal': row['decimal'], 'priceAt': row.get('at'),
            'player': row.get('player') or ''}


def analyze(rows, now):
    series = build_series(rows)
    newest = {}
    for (game, market, _player, _book), points in series.items():
        key = (game, market)
        if key not in newest or points[-1]['at'] > newest[key]:
            newest[key] = points[-1]['at']
    hours = defaultdict(list)
    still = defaultdict(int)
    for (game, market, player, book), points in series.items():
        if book in SHARP:
            continue
        for name, ref in _reference_series(series, game, market, player, book):
            for move in _moves(ref, market):
                before = _latest(points, move['at'])
                if before is None or not _same(before['number'], move['old'], market):
                    continue
                followed = None
                left = False
                direction = move['new'] - move['old']
                for point in points:
                    if line_shop._parse(point['at']) <= line_shop._parse(move['at']):
                        continue
                    if _same(point['number'], move['old'], market):
                        continue
                    left = True
                    if (point['number'] - move['old']) * direction > 0:
                        start, end = line_shop._parse(move['at']), line_shop._parse(point['at'])
                        if start and end:
                            followed = (end - start).total_seconds() / 3600
                    break
                if followed is not None:
                    hours[(book, market, name)].append(followed)
                elif not left:
                    still[(book, market, name)] += 1
    follow = []
    for key in sorted(set(hours) | set(still)):
        samples = hours.get(key, [])
        follow.append({
            'book': key[0], 'market': key[1], 'reference': key[2],
            'moves': len(samples) + still.get(key, 0),
            'medianHours': round(statistics.median(samples), 2) if samples else None,
            'stillOpen': still.get(key, 0),
        })
    current = []
    for (game, market, player, book), points in series.items():
        if book in SHARP:
            continue
        kickoff = line_shop._parse(game[2])
        if kickoff is None or kickoff <= now or not _fresh(points, newest.get((game, market))):
            continue
        chosen = None
        for name, ref in _reference_series(series, game, market, player, book):
            lag = _lag(points, ref, market)
            if lag is not None:
                chosen = (name, lag)
                break
        if chosen is None:
            continue
        name, lag = chosen
        direction = lag['new'] - lag['old']
        row = {
            'away': game[0], 'home': game[1], 'kickoff': points[-1]['sides'][next(iter(points[-1]['sides']))].get('kickoff') or game[2],
            'market': market, 'player': player, 'book': book, 'reference': name,
            'old': lag['old'], 'new': lag['new'], 'movedAt': lag['at'], 'angle': SIGNAL,
        }
        bet = _bet(points[-1], market, direction)
        if bet:
            row['bet'] = bet
        current.append(row)
    current.sort(key=lambda row: (row['kickoff'], row['market'], row['book']))
    return {
        'follow': follow,
        'current': current,
        'kalshi': 'saved' if any(key[3] == 'kalshi' for key in series) else 'unavailable',
    }


def _fmt(market, value):
    if market == 'h2h':
        return f'{value * 100:.1f}%'
    return f'{value:.1f}'


def _hours_ago(moved_at, now):
    start, end = line_shop._parse(moved_at), line_shop._parse(now) if not isinstance(now, datetime) else now
    if start is None or end is None:
        return None
    return (end - start).total_seconds() / 3600


def flag_sentence(flag, now):
    subject = MARKET_LABELS.get(flag['market'], flag['market'])
    if flag.get('player'):
        subject = f"{flag['player']} {subject}"
    who = {'pinnacle': 'Pinnacle', 'kalshi': 'Kalshi'}.get(flag['reference'], 'The other books')
    moved = f"{who} moved to {_fmt(flag['market'], flag['new'])}"
    hours = _hours_ago(flag.get('movedAt'), now)
    if hours is not None and hours >= 0:
        moved += f', {hours:.1f} hours ago'
    return (f"This book hasn't moved yet: {book_name(flag['book'])} is still at {_fmt(flag['market'], flag['old'])} "
            f"on the {subject} ({flag['away']} at {flag['home']}). {moved}.")


def _codes(question):
    import re
    text = str(question or '')
    found = set()
    for nickname, code in NICKNAMES.items():
        if re.search(rf'\b{re.escape(nickname)}\b', text, re.I):
            found.add(code)
    for code in set(NICKNAMES.values()) | {'LA'}:
        if re.search(rf'\b{code}\b', text, re.I):
            found.add(code)
    if 'LAR' in found or 'LA' in found and 'rams' in text.lower():
        found.update(('LA', 'LAR'))
    if re.search(r'\bLA\b', text, re.I) or re.search(r'\bLAR\b', text, re.I):
        found.update(('LA', 'LAR'))
    return found


def _flag_codes(flag):
    codes = set()
    for code in (flag.get('away'), flag.get('home')):
        if not code:
            continue
        codes.add(code)
        if code in ('LA', 'LAR'):
            codes.update(('LA', 'LAR'))
    return codes


def matches(flag, question, home=None, away=None):
    codes = _flag_codes(flag)
    if home and away and _flag_codes({'away': away, 'home': home}) == codes:
        return True
    player = str(flag.get('player') or '').strip()
    if len(player) >= 3 and player.lower() in str(question or '').lower():
        return True
    return bool(_codes(question) & codes)


def asks_slow(question):
    import re
    return re.search(r"\b(slow|lag|lags|hasn't moved|has not moved|moved yet)\b", str(question or ''), re.I) is not None


def record_sentence(summary):
    clv = (summary or {}).get('clv') or {}
    scored = clv.get('n')
    if scored is None:
        return 'Slow-book closing-line record: unavailable.'
    gate = '200 scored bets, with the low end of the range above zero, are needed before this is a signal.'
    if scored <= 0 or clv.get('mean') is None:
        return f'Slow-book closing-line record: {scored} scored bets. {gate}'
    def pct(value):
        text = f'{value * 100:.1f}'
        return f'+{text}%' if value >= 0 else f'{text}%'
    low, high = clv.get('low'), clv.get('high')
    span = f' (90% range {pct(low)} to {pct(high)})' if low is not None and high is not None else ''
    cleared = ' The closing-line record has cleared the 200-bet bar.' if summary.get('passes') else f' {gate}'
    return f"Slow-book closing-line record: {scored} scored bets, average closing-line value {pct(clv['mean'])}{span}.{cleared}"


def slow_text(flags, question, summary, now, home=None, away=None):
    matched = [flag for flag in flags or [] if matches(flag, question, home, away)]
    if asks_slow(question) and not _codes(question) and not home:
        matched = list(flags or [])
    if not matched:
        if asks_slow(question):
            return f"This book hasn't moved yet: unavailable. This is a comparison, not a pick. {record_sentence(summary)}"
        return None
    shown = matched[:4]
    extra = f' {len(matched) - 4} more are not listed.' if len(matched) > 4 else ''
    body = ' '.join(flag_sentence(flag, now) for flag in shown)
    return f"{body}{extra} This is a comparison, not a pick. {record_sentence(summary)}"


def update_log(log, rows, now):
    result = analyze(rows, now)
    added = edge_log.merge(log, [row for row in result['current'] if row.get('bet')],
                           ('away', 'home', 'kickoff', 'market', 'player', 'book', 'reference', 'old', 'new'))
    summary = edge_log.score(log, rows, now)
    log.update({
        'schema': SCHEMA, 'signal': SIGNAL, 'adopted': False,
        'kalshi': result['kalshi'], 'follow': result['follow'], 'current': result['current'],
        'summary': summary,
        'notice': ('A book still on the number a sharp reference has left. Pinnacle when it is saved, '
                   'otherwise Kalshi when a Kalshi series is saved, otherwise the other books. '
                   'A comparison, not a pick.'),
    })
    return added


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='Log books that have not followed a sharp move.')
    parser.add_argument('--history', default='assets/price-history.json')
    parser.add_argument('--book-prices', default=None)
    parser.add_argument('--output', default='assets/slow-book.json')
    args = parser.parse_args(argv)
    now = datetime.now(timezone.utc)
    path = Path(args.output)
    log = json.loads(path.read_text()) if path.exists() else {'schema': SCHEMA, 'alerts': []}
    rows = []
    history = Path(args.history)
    if history.exists():
        rows += edge_log.normalize(json.loads(history.read_text()).get('observations'))
    else:
        print('price history unavailable')
        return 0
    prices = Path(args.book_prices) if args.book_prices else None
    if prices and prices.exists():
        rows += edge_log.normalize(json.loads(prices.read_text()).get('observations'))
    added = update_log(log, rows, now)
    path.write_text(json.dumps(log, indent=1) + '\n')
    summary = log['summary']['clv']
    print(json.dumps({'current': len(log['current']), 'new': added, 'kalshi': log['kalshi'],
                      'follow': len(log['follow']), 'scored': summary.get('n')}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
