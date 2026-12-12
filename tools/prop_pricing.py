"""Player props as a first-class price comparison.

One hour before each kickoff (``LEAD_MINUTES``), every two-sided player prop
that at least 2 books price is given a no-vig consensus fair chance:

* each book's margin is taken out of its own Over and Under,
* a book on a different line is moved onto the line with the curves in
  tools/prop_crossline.py (normal for yards, attempts and completions,
  Poisson for counts), and is left out when no curve fits,
* the fair chances of the books that can price that line are averaged.

Every saved book price that pays more than a fair payout at that chance, with
the chance between 10% and 90%, is logged as a comparison. The price, the
time it was saved and the consensus are kept as first seen. After kickoff each
comparison is scored against the closing consensus built the same way from
the last prices saved before kickoff (closing line value: closing fair chance
times the logged decimal, minus 1).

Nothing here is a pick. There is no bankroll, unit or staking advice, and no
claim that a price beats the book. The signal stays unpromoted until 200
scored comparisons beat the close with the low end of the 90% range above
zero (line_shop.gate, the same rule tools/feature_gate.py records).

Each prop also leaves one scorecard row: the pre-kickoff consensus at the
line most books posted, the closing consensus at that line, and the box-score
result once assets/nfl-player-stats.json has it. tools/accuracy_scorecard.py
reads those rows as priced props.

    python tools/prop_pricing.py --book-prices book-prices.json --log assets/prop-pricing.json
    python tools/prop_pricing.py --book-prices book-prices.json --preview
    python tools/prop_pricing.py --backtest propline.csv.gz --backtest-output research/prop-pricing/propline-backtest.json
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import edge_log
import line_shop
import prop_consensus
import prop_crossline

SCHEMA = 'coach-prop-pricing-v1'
SIGNAL = 'prop-pricing'
MIN_BOOKS = 2
LEAD_MINUTES = 60
# A book whose newest price is this much older than the newest book on that
# prop is left out. A board whose newest price is this far before the cutoff
# is not a snapshot of that moment.
FRESH_HOURS = 3
# A close needs a price saved within this many hours of kickoff.
CLOSE_HOURS = 3
KEEP_DAYS = 35
MIN_FAIR = line_shop.MIN_FAIR
MAX_FAIR = line_shop.MAX_FAIR
MARKETS = frozenset(prop_consensus.TWO_SIDED)
NOTICE = (
    'A comparison of saved prop prices with the no-vig consensus of at least 2 '
    'books, taken one hour before kickoff. A book on another line is moved onto '
    'the line with a fitted curve, or left out. Not a pick. Listed when a price '
    'pays more than a fair payout at that chance.'
)


def _stat(*names, scale=None):
    def read(stats):
        values = [stats.get(name) for name in names]
        if any(value is None for value in values):
            return None
        if scale:
            return sum(value * weight for value, weight in zip(values, scale))
        return sum(values)
    return read


# Scorecard metric and box-score value. Longest reception and longest rush
# are not in the free box scores, so they are not scored there.
STATS = {
    'player_pass_yds': ('passing_yards', _stat('passing_yards')),
    'player_rush_yds': ('rushing_yards', _stat('rushing_yards')),
    'player_reception_yds': ('receiving_yards', _stat('receiving_yards')),
    'player_receptions': ('receptions', _stat('receptions')),
    'player_pass_attempts': ('pass_attempts', _stat('attempts')),
    'player_pass_completions': ('pass_completions', _stat('completions')),
    'player_pass_tds': ('passing_tds', _stat('passing_tds')),
    'player_rush_attempts': ('rush_attempts', _stat('carries')),
    'player_field_goals': ('field_goals', _stat('fg_made')),
    'player_kicking_points': ('kicking_points', _stat('fg_made', 'pat_made', scale=(3, 1))),
    'player_tackles_assists': ('tackles_assists', _stat('def_tackles_solo', 'def_tackle_assists')),
}


def _parse(value):
    return line_shop._parse(value)


def _iso(when):
    return edge_log.iso(when)


def _key(event, market, player):
    return f'{event}|{market}|{player}'


def _split(key):
    event, market, player = key.split('|', 2)
    return event, market, player


def _season_week(event):
    """(season, week, away, home) from an nflverse event id, else None."""
    text = str(event or '')
    if not text.startswith('nflverse:'):
        return None
    parts = text.split(':', 1)[1].split('_')
    if len(parts) < 4:
        return None
    try:
        return int(parts[0]), int(parts[1]), parts[2], parts[3]
    except ValueError:
        return None


def event_kickoffs(rows):
    """Earliest kickoff per event. Books can disagree by a minute."""
    kicks = {}
    for row in rows or []:
        who = prop_consensus._identity(row)
        kick = _parse(row.get('kickoff'))
        if not who or not kick:
            continue
        if who[0] not in kicks or kick < kicks[who[0]]['kickoff']:
            kicks[who[0]] = {'kickoff': kick, 'away': who[1], 'home': who[2]}
    return kicks


def _points_newest(points):
    newest = None
    for point in points:
        for item in point['sides'].values():
            at = _parse(item['row'].get('at'))
            if at and (newest is None or at > newest):
                newest = at
    return newest


def boards(rows, cutoff=None, kicks=None):
    """Two-sided prices per game, market and player, saved before kickoff.

    With ``cutoff`` only prices saved at or before it count, and the board is
    dropped when its newest price is more than FRESH_HOURS before the cutoff.
    A book more than FRESH_HOURS behind the newest book on that prop is left
    out. Uses prop_crossline's ladders, so each book keeps its newest price
    at each line.
    """
    kicks = kicks if kicks is not None else event_kickoffs(rows)
    kept = []
    for row in rows or []:
        if row.get('market') not in MARKETS:
            continue
        who = prop_consensus._identity(row)
        at = _parse(row.get('at'))
        if not who or not at or who[0] not in kicks:
            continue
        kick = kicks[who[0]]['kickoff']
        if at >= kick or (cutoff is not None and at > cutoff):
            continue
        kept.append({**row, 'kickoff': _iso(kick)})
    fresh = timedelta(hours=FRESH_HOURS)
    out = {}
    for (event, market, player), books in prop_crossline._ladders(kept).items():
        newest = {book: _points_newest(points) for book, points in books.items()}
        stamps = [at for at in newest.values() if at]
        if not stamps:
            continue
        top = max(stamps)
        if cutoff is not None and cutoff - top > fresh:
            continue
        live = {book: points for book, points in books.items() if newest[book] and top - newest[book] <= fresh}
        if len(live) < MIN_BOOKS:
            continue
        player_id = ''
        for points in live.values():
            for point in points:
                for item in point['sides'].values():
                    player_id = player_id or str(item['row'].get('playerId') or '')
        out[_key(event, market, player)] = {
            'books': live, 'at': top, 'playerId': player_id,
            'away': kicks[event]['away'], 'home': kicks[event]['home'], 'kickoff': kicks[event]['kickoff'],
        }
    return out


def _compact(board):
    return {
        'at': _iso(board['at']),
        'books': {
            book: sorted([round(point['line'], 4), round(point['chance'], 6)] for point in points)
            for book, points in sorted(board['books'].items())
        },
    }


def _expand(stored):
    return {
        book: [{'line': float(line), 'chance': float(chance)} for line, chance in points]
        for book, points in (stored.get('books') or {}).items()
    }


def fair_at(market, books, line):
    """No-vig consensus over-chance at a line from at least MIN_BOOKS books. None when unavailable."""
    curves = prop_crossline._curves(market, books)
    return prop_crossline.consensus_at(market, books, curves, line, MIN_BOOKS)


def comparisons(key, board):
    """Every saved price on one prop that pays more than a fair payout at the consensus chance."""
    event, market, player = _split(key)
    books = board['books']
    curves = prop_crossline._curves(market, books)
    found = []
    quoted = 0
    for book, points in sorted(books.items()):
        for point in points:
            quote = prop_crossline.consensus_at(market, books, curves, point['line'], MIN_BOOKS)
            if quote is None:
                continue
            quoted += 1
            for side in ('Over', 'Under'):
                item = point['sides'].get(side)
                if not item:
                    continue
                chance = quote['consensus'] if side == 'Over' else 1 - quote['consensus']
                if not MIN_FAIR <= chance <= MAX_FAIR:
                    continue
                decimal = item['row'].get('decimal')
                gap = line_shop.expected_value(chance, decimal)
                if gap is None or gap <= 0:
                    continue
                found.append({
                    'eventId': event, 'away': board['away'], 'home': board['home'],
                    'kickoff': _iso(board['kickoff']), 'player': player, 'playerId': board['playerId'],
                    'market': market, 'side': side.lower(), 'outcome': side, 'line': point['line'],
                    'book': book, 'decimal': decimal, 'priceAt': item['row'].get('at') or '',
                    'fairChance': round(chance, 4), 'books': quote['books'],
                    'otherLine': quote['usedOtherLine'], 'paysAboveFair': round(gap, 4),
                })
    return found, quoted


def _scorecard_line(key, board):
    """The line most books posted, and the consensus there. None when unavailable."""
    _event, market, _player = _split(key)
    if market not in STATS:
        return None
    counts = {}
    for points in board['books'].values():
        for point in points:
            counts[round(point['line'], 4)] = counts.get(round(point['line'], 4), 0) + 1
    best = None
    for line, count in counts.items():
        quote = fair_at(market, board['books'], line)
        if quote is None:
            continue
        rank = (-count, abs(quote['consensus'] - 0.5), line)
        if best is None or rank < best[0]:
            best = (rank, line, quote)
    if best is None:
        return None
    return {'line': best[1], 'coach': round(best[2]['consensus'], 6), 'books': best[2]['books']}


def take_snapshot(rows, event, kicks):
    cutoff = kicks[event]['kickoff'] - timedelta(minutes=LEAD_MINUTES)
    found = {key: board for key, board in boards(rows, cutoff, kicks).items() if _split(key)[0] == event}
    alerts, quoted, lines = [], 0, {}
    for key, board in sorted(found.items()):
        flagged, count = comparisons(key, board)
        alerts.extend(flagged)
        quoted += count
        line = _scorecard_line(key, board)
        if line:
            lines[key] = {**line, 'playerId': board['playerId']}
    return cutoff, found, alerts, quoted, lines


def preview(rows, as_of=None):
    """What the logger would log if the snapshot were the newest saved prices. Nothing is written."""
    kicks = event_kickoffs(rows)
    stamps = [_parse(row.get('at')) for row in rows or []]
    as_of = as_of or max((at for at in stamps if at), default=None)
    if as_of is None:
        return {'props': 0, 'pricedLines': 0, 'logged': 0, 'byMarket': {}}
    found = boards(rows, as_of, kicks)
    logged, quoted, by_market, props = [], 0, {}, 0
    for key, board in sorted(found.items()):
        flagged, count = comparisons(key, board)
        if count:
            props += 1
        quoted += count
        logged.extend(flagged)
        market = _split(key)[1]
        bucket = by_market.setdefault(market, {'props': 0, 'logged': 0})
        bucket['props'] += 1 if count else 0
        bucket['logged'] += len(flagged)
    one_sided = len({
        (row.get('eventId'), row.get('player')) for row in rows or []
        if row.get('market') == 'player_anytime_td'
    })
    return {
        'asOf': _iso(as_of), 'events': len({_split(key)[0] for key in found}), 'props': props,
        'pricedLines': quoted, 'logged': len(logged), 'otherLine': sum(1 for item in logged if item['otherLine']),
        'byMarket': dict(sorted(by_market.items())), 'anytimeTdUnavailable': one_sided,
        'examples': sorted(logged, key=lambda item: -item['paysAboveFair'])[:5],
    }


def _stats_index(stats):
    by_id, by_name, latest = {}, {}, None
    if not isinstance(stats, dict):
        return by_id, by_name, latest
    keys = stats.get('statKeys') or []
    for row in stats.get('rows') or []:
        if row.get('seasonType') not in (None, 'REG'):
            continue
        values = dict(zip(keys, row.get('stats') or []))
        try:
            when = (int(row['season']), int(row['week']))
        except (KeyError, TypeError, ValueError):
            continue
        latest = when if latest is None or when > latest else latest
        by_id[(when[0], when[1], str(row.get('playerId') or ''))] = values
        name = prop_consensus_name(row.get('name'))
        team = str(row.get('team') or '')
        team = 'LA' if team == 'LAR' else team
        by_name[(*when, name, team)] = (str(row.get('playerId') or ''), values)
    return by_id, by_name, latest


def prop_consensus_name(name):
    text = str(name or '').lower().replace('.', '').replace("'", '').replace('-', ' ')
    text = ''.join(ch if ch.isalnum() or ch == ' ' else ' ' for ch in text)
    text = ' '.join(text.split())
    for suffix in (' jr', ' sr', ' iii', ' ii', ' iv'):
        if text.endswith(suffix):
            text = text[: -len(suffix)].strip()
    return text


def _fill_results(log, stats):
    by_id, by_name, latest = _stats_index(stats)
    played = {(season, week, team) for season, week, _, team in by_name if team}
    for row in log.get('scorecardRows') or []:
        # A priced row marked unavailable without a result is looked at again:
        # the old rule dropped Sunday rows after a Thursday box score.
        retry = row.get('resultStatus') == 'unavailable' and row.get('prior') is not None \
            and row.get('actual') is None
        if row.get('resultStatus') != 'waiting' and not retry:
            continue
        when = (row['season'], row['week'])
        values = by_id.get((when[0], when[1], row.get('playerId') or ''))
        teams = tuple('LA' if team == 'LAR' else team for team in (row.get('away'), row.get('home')))
        if values is None:
            for team in teams:
                hit = by_name.get((*when, prop_consensus_name(row.get('player')), str(team or '')))
                if hit:
                    row['playerId'] = row.get('playerId') or hit[0]
                    values = hit[1]
                    break
        if values is None:
            if (latest is not None and when < latest) or any((*when, team) in played for team in teams):
                row['resultStatus'] = 'unavailable'
            else:
                row['resultStatus'] = 'waiting'
            continue
        actual = STATS[row['market']][1](values)
        if actual is None:
            row['resultStatus'] = 'unavailable'
            continue
        row['actual'] = actual
        row['resultStatus'] = 'final'


def scorecard_export(log):
    """Rows in the shape of prop-closes.json and prop-served-chances.json."""
    closes, chances = [], []
    for row in log.get('scorecardRows') or []:
        if row.get('resultStatus') not in ('final', 'waiting') or row.get('prior') is None:
            continue
        player_id = row.get('playerId') or f"name:{prop_consensus_name(row.get('player'))}"
        metric = STATS[row['market']][0]
        closes.append({
            'season': row['season'], 'week': row['week'], 'playerId': player_id, 'metric': metric,
            'line': row['line'], 'actual': row.get('actual'), 'prior': row['prior'], 'consensus': row['prior'],
            'pinnacle': None, 'books': row['closeBooks'], 'stale': 0, 'source': SIGNAL,
            'player': row.get('player'), 'eventId': row.get('eventId'),
        })
        chances.append({
            'season': row['season'], 'week': row['week'], 'playerId': player_id, 'metric': metric,
            'line': row['line'], 'coach': row['coach'], 'source': SIGNAL,
            'prior': row['prior'], 'player': row.get('player'), 'eventId': row.get('eventId'),
        })
    return {
        'note': (
            'Forecast is the no-vig consensus of at least 2 books as of one hour before kickoff. '
            'The comparison uses the closing consensus at the same line. A missing result or close '
            'is unavailable. This is a comparison, not a pick.'
        ),
        'closes': closes,
        'chances': chances,
    }


def _finalize(log, event, now):
    """Score every comparison on a game that has kicked off, once, from the saved close."""
    closes = (log.get('closes') or {}).get(event) or {}
    kick = _parse((log.get('events') or {}).get(event, {}).get('kickoff'))
    usable = {}
    for key, stored in closes.items():
        at = _parse(stored.get('at'))
        if kick and at and kick - at <= timedelta(hours=CLOSE_HOURS):
            usable[key] = _expand(stored)
    for alert in log.get('alerts') or []:
        if alert.get('eventId') != event or alert.get('clvStatus') in ('scored', 'unavailable'):
            continue
        key = _key(event, alert['market'], alert['player'])
        quote = fair_at(alert['market'], usable[key], alert['line']) if key in usable else None
        if quote is None:
            alert['clvStatus'] = 'unavailable'
            continue
        chance = quote['consensus'] if alert['side'] == 'over' else 1 - quote['consensus']
        alert['closeChance'] = round(chance, 4)
        alert['closeBooks'] = quote['books']
        alert['clv'] = round(line_shop.expected_value(chance, alert['decimal']), 4)
        alert['clvStatus'] = 'scored'
    for row in log.get('scorecardRows') or []:
        if row.get('eventId') != event or row.get('resultStatus') != 'open':
            continue
        key = _key(event, row['market'], row['player'])
        quote = fair_at(row['market'], usable[key], row['line']) if key in usable else None
        if quote is None:
            row['resultStatus'] = 'unavailable'
            continue
        row['prior'] = round(quote['consensus'], 6)
        row['closeBooks'] = quote['books']
        row['resultStatus'] = 'waiting'
    log.setdefault('events', {}).setdefault(event, {})['finalizedAt'] = _iso(now)
    (log.get('closes') or {}).pop(event, None)


def _summary(alerts):
    values = [alert['clv'] for alert in alerts if alert.get('clvStatus') == 'scored']
    summary = line_shop.summarize(values)
    passes, reason = line_shop.gate(summary)
    beat = sum(1 for value in values if value > 0)
    return {'clv': summary, 'beatClose': beat, 'passes': passes, 'reason': reason}


def update_log(log, rows, now=None, stats=None):
    """One pass: snapshots due, closes saved, kicked-off games scored, results filled. Returns comparisons added."""
    now = now or datetime.now(timezone.utc)
    rows = [row for row in rows or [] if row.get('market') in MARKETS]
    kicks = event_kickoffs(rows)
    events = log.setdefault('events', {})
    alerts = log.setdefault('alerts', [])
    log.setdefault('closes', {})
    log.setdefault('scorecardRows', [])
    added = 0
    for event, info in sorted(kicks.items()):
        state = events.setdefault(event, {
            'kickoff': _iso(info['kickoff']), 'away': info['away'], 'home': info['home'],
        })
        if state.get('snapshot') or state.get('finalizedAt'):
            continue
        if now < info['kickoff'] - timedelta(minutes=LEAD_MINUTES):
            continue
        cutoff, found, flagged, quoted, lines = take_snapshot(rows, event, kicks)
        if not found:
            continue
        state['snapshot'] = {
            'cutoff': _iso(cutoff), 'takenAt': _iso(now), 'props': len(found),
            'pricedLines': quoted, 'logged': len(flagged),
        }
        alerts.extend(flagged)
        added += len(flagged)
        season_week = _season_week(event)
        for key, line in sorted(lines.items()):
            if not season_week:
                continue
            _event, market, player = _split(key)
            log['scorecardRows'].append({
                'eventId': event, 'season': season_week[0], 'week': season_week[1],
                'away': info['away'], 'home': info['home'], 'player': player, 'playerId': line['playerId'],
                'market': market, 'line': line['line'], 'coach': line['coach'], 'coachBooks': line['books'],
                'prior': None, 'closeBooks': None, 'actual': None, 'resultStatus': 'open',
            })
    for key, board in boards(rows, None, kicks).items():
        event = _split(key)[0]
        if events.get(event, {}).get('finalizedAt'):
            continue
        saved = log['closes'].setdefault(event, {}).get(key)
        if saved is None or _parse(saved.get('at')) <= board['at']:
            log['closes'][event][key] = _compact(board)
    for event, state in sorted(events.items()):
        kick = _parse(state.get('kickoff'))
        if kick and kick <= now and not state.get('finalizedAt'):
            if not state.get('snapshot'):
                state['snapshot'] = {'status': 'unavailable', 'reason': 'no fresh prices from 2 books at the cutoff'}
            _finalize(log, event, now)
    if stats is not None:
        _fill_results(log, stats)
    _prune(log, now)
    summary = _summary(alerts)
    by_market = {}
    for market in sorted({alert['market'] for alert in alerts}):
        by_market[market] = _summary([alert for alert in alerts if alert['market'] == market])
    log.update({
        'schema': SCHEMA,
        'signal': SIGNAL,
        'checkedAt': _iso(now),
        'notice': NOTICE,
        'rule': {
            'minBooks': MIN_BOOKS,
            'leadMinutes': LEAD_MINUTES,
            'freshHours': FRESH_HOURS,
            'closeHours': CLOSE_HOURS,
            'fairRange': [MIN_FAIR, MAX_FAIR],
            'logged': 'every saved price that pays more than a fair payout at the consensus chance',
            'otherLines': 'moved onto the line with the prop_crossline curves, or left out',
            'grade': 'closing consensus of at least 2 books at the logged line, from prices saved within 3 hours of kickoff',
            'gate': '200 scored comparisons with the low end of the 90% range above zero',
        },
        'adopted': False,
        'passes': summary['passes'],
        'summary': summary,
        'byMarket': by_market,
        'current': sorted(
            (alert for alert in alerts if (_parse(alert.get('kickoff')) or now) > now),
            key=lambda alert: (-alert['paysAboveFair'], alert['book'], alert['player']),
        )[:100],
        'scorecard': scorecard_export(log),
    })
    return added


def _prune(log, now):
    old = now - timedelta(days=KEEP_DAYS)
    gone = {
        event for event, state in (log.get('events') or {}).items()
        if (_parse(state.get('kickoff')) or now) < old and state.get('finalizedAt')
    }
    for event in gone:
        log['events'].pop(event, None)
    # Scored comparisons and scorecard rows are kept. Only the working state of old games goes.
    del log['alerts'][:-20000]


def record_sentence(log):
    summary = (log or {}).get('summary') or {}
    clv = summary.get('clv') or {}
    n = clv.get('n')
    gate = '200 scored comparisons, with the low end of the range above zero, are needed before this is a signal.'
    if not isinstance(n, int):
        return 'Prop-pricing closing-line record: unavailable.'
    if n <= 0 or clv.get('mean') is None:
        return f'Prop-pricing closing-line record: {n} scored comparisons. {gate}'
    pct = lambda value: f'{value * 100:+.1f}%'
    spread = f" (90% range {pct(clv['low'])} to {pct(clv['high'])})" if clv.get('low') is not None else ''
    cleared = ' The closing-line record has cleared the 200-bet bar.' if summary.get('passes') else f' {gate}'
    return f"Prop-pricing closing-line record: {n} scored comparisons, average closing-line value {pct(clv['mean'])}{spread}.{cleared}"


# ------------------------------------------------------------ backtest

PROPLINE_BOOKS = tuple(book for book in line_shop.PROPLINE_SOFT)


def backtest_propline(rows, books=PROPLINE_BOOKS):
    """The same rule on PropLine's saved open and close prices.

    The free sample keeps each book's opening and closing price, not a price
    one hour before kickoff, so the snapshot is each book's opening price. A
    book is compared only with books whose opening price was saved at or
    before its own (no look-ahead). It is scored against the closing consensus
    of the same books at its line. Pinnacle is left out of both, because the
    live feed has no Pinnacle props. There is nothing fitted, so the result is
    reported week by week rather than fitted on earlier weeks.
    """
    quotes = line_shop.propline_quotes(rows)
    props = {(event, market, player) for (event, _book, market, player, _side) in quotes if market in MARKETS}
    bets, baseline = [], []
    for event, market, player in sorted(props):
        opens, closes, prices = {}, {}, {}
        kickoff = None
        for book in books:
            opened = line_shop._book_fair(quotes, event, book, market, player, 'open')
            closed = line_shop._book_fair(quotes, event, book, market, player, 'close')
            over = quotes.get((event, book, market, player, 'over'))
            under = quotes.get((event, book, market, player, 'under'))
            if over:
                kickoff = kickoff or over.get('kickoff')
            if opened and opened[2] and (kickoff is None or opened[2] < kickoff):
                opens[book] = opened
                prices[book] = (
                    line_shop.decimal_from_american(over['openPrice']),
                    line_shop.decimal_from_american(under['openPrice']),
                )
            if closed:
                closes[book] = closed
        if len(closes) < MIN_BOOKS:
            continue
        close_books = {book: [{'line': line, 'chance': chance}] for book, (line, chance, _at) in closes.items()}
        week = _propline_week(kickoff)
        for book, (line, _chance, at) in opens.items():
            seen = {other: [{'line': o_line, 'chance': o_chance}] for other, (o_line, o_chance, o_at) in opens.items() if o_at <= at}
            quote = fair_at(market, seen, line)
            close = fair_at(market, close_books, line)
            if quote is None or close is None:
                continue
            for index, side in enumerate(('over', 'under')):
                chance = quote['consensus'] if side == 'over' else 1 - quote['consensus']
                closing = close['consensus'] if side == 'over' else 1 - close['consensus']
                decimal = prices[book][index]
                if not MIN_FAIR <= chance <= MAX_FAIR:
                    continue
                clv = line_shop.expected_value(closing, decimal)
                baseline.append(clv)
                if line_shop.expected_value(chance, decimal) > 0:
                    bets.append({'week': week, 'market': market, 'book': book, 'clv': clv})
    summary = line_shop.summarize([bet['clv'] for bet in bets])
    passes, reason = line_shop.gate(summary)
    by_week = {}
    for week in sorted({bet['week'] for bet in bets}):
        values = [bet['clv'] for bet in bets if bet['week'] == week]
        by_week[week] = line_shop.summarize(values, rounds=500)
    by_market = {}
    for market in sorted({bet['market'] for bet in bets}):
        values = [bet['clv'] for bet in bets if bet['market'] == market]
        by_market[market] = line_shop.summarize(values, rounds=500)
    return {
        'schema': 'coach-prop-pricing-backtest-v1',
        'source': 'PropLine graded player props sample (CC BY 4.0)',
        'sourceUrl': 'https://huggingface.co/datasets/propline/graded-player-props-sample',
        'books': list(books),
        'rule': (
            'Opening price of each book against the no-vig consensus of at least 2 books that had '
            'opened by then, other lines moved with the prop_crossline curves. Logged when the price '
            'pays more than a fair payout. Scored against the closing consensus of the same books.'
        ),
        'limits': (
            'The sample keeps open and close only, so this is an opening-price test, not the one-hour '
            'snapshot used live. About two weeks of games. Nothing is fitted.'
        ),
        'framing': 'A comparison, not a pick.',
        'logged': len(bets),
        'clv': summary,
        'beatClose': sum(1 for bet in bets if bet['clv'] > 0),
        'passes': passes,
        'reason': reason,
        'allOpensClv': line_shop.summarize(baseline, rounds=500),
        'byWeek': by_week,
        'byMarket': by_market,
    }


def _propline_week(kickoff):
    if not kickoff:
        return 'unavailable'
    eastern = kickoff - timedelta(hours=5)
    # NFL weeks run Thursday to Monday. Week 1 of 2026 opens Thursday Sep 10.
    start = datetime(2026, 9, 8, tzinfo=timezone.utc)
    days = (eastern - start).days
    return f'2026 week {days // 7 + 1}' if days >= 0 else f'{eastern.date().isoformat()}'


# ------------------------------------------------------------ files

def _load_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError, TypeError):
        return None


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='Log prop prices that pay more than the no-vig consensus, and score them at the close.')
    parser.add_argument('--book-prices')
    parser.add_argument('--log', default='assets/prop-pricing.json')
    parser.add_argument('--player-stats', default='assets/nfl-player-stats.json')
    parser.add_argument('--preview', action='store_true', help='Print what would be logged from the newest prices. Writes nothing.')
    parser.add_argument('--backtest', help='PropLine CSV (gzip is fine).')
    parser.add_argument('--backtest-output', default='research/prop-pricing/propline-backtest.json')
    args = parser.parse_args(argv)
    if args.backtest:
        report = backtest_propline(line_shop.load_propline(args.backtest))
        out = Path(args.backtest_output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps({key: report[key] for key in ('logged', 'clv', 'beatClose', 'passes', 'reason')}))
        return 0
    raw = _load_json(args.book_prices) if args.book_prices else None
    rows = raw.get('observations') if isinstance(raw, dict) and isinstance(raw.get('observations'), list) else None
    if args.preview:
        print(json.dumps(preview(rows or []), indent=2) if rows else 'book prices unavailable')
        return 0
    if rows is None:
        print('book prices unavailable; scoring saved comparisons only')
    log_path = Path(args.log)
    log = _load_json(log_path)
    if not isinstance(log, dict):
        log = {}
    added = update_log(log, rows or [], stats=_load_json(args.player_stats))
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps(log, indent=1) + '\n')
    clv = log['summary']['clv']
    print(json.dumps({'added': added, 'alerts': len(log['alerts']), 'scored': clv['n'], 'passes': log['passes']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
