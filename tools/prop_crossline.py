"""Compare a prop price with other books that post a different line.

Each saved two-sided price has the margin taken out. Yards, attempts and
completions are fit with a normal curve (over-probability versus line).
Receptions and passing touchdowns use a Poisson curve. A book with only one
yards price can use the spread measured on another book's ladder for that
same player. Nothing is filled in when no ladder measures that spread.

A price is listed when it pays at least 3% more than a fair payout at the
chance read off those curves, the chance is between 10% and 90%, and at
least 3 books can price that line. The same line with 3 books stays on the
prop-consensus log. This log is only the cross-line case, plus a book whose
main line disagrees with its own other lines.

Flags are ``prop-crossline``. They are graded like prop-consensus: Pinnacle's
no-vig close when that close exists, otherwise the median no-vig close.
This is a comparison, not a pick. The served chance does not change.

    python tools/prop_crossline.py --book-prices book-prices.json --history assets/price-history.json
"""

import math
import statistics
from datetime import datetime, timezone
from pathlib import Path

import edge_log
import line_shop

SCHEMA = 'coach-prop-crossline-v1'
SIGNAL = 'prop-crossline'
MIN_BOOKS = 3
MIN_EDGE = 0.03
MIN_FAIR = line_shop.MIN_FAIR
MAX_FAIR = line_shop.MAX_FAIR
EVEN = 1.909091
# A fitted curve whose probabilities miss the saved prices by more than this
# is not used. The chance stays unavailable rather than a forced number.
MAX_RESIDUAL = 0.08
# How far past a book's own lines a normal curve may be read, in spreads.
EXTRAPOLATE_SIGMAS = 1.5

NORMAL_MARKETS = {
    'player_pass_yds', 'player_rush_yds', 'player_reception_yds',
    'player_pass_attempts', 'player_pass_completions', 'player_kicking_points',
    'player_rush_attempts', 'player_longest_reception', 'player_longest_rush',
}
POISSON_MARKETS = {'player_pass_tds', 'player_receptions', 'player_field_goals', 'player_tackles_assists'}
# A fit outside this band is rejected. The band is not used as a default.
SIGMA_RANGE = {
    'player_pass_yds': (10, 160),
    'player_rush_yds': (4, 90),
    'player_reception_yds': (4, 90),
    'player_pass_attempts': (1.5, 25),
    'player_pass_completions': (1.5, 22),
    'player_kicking_points': (0.8, 8),
    'player_rush_attempts': (1.5, 30),
    'player_longest_reception': (4, 90),
    'player_longest_rush': (4, 90),
}
LAMBDA_RANGE = {
    'player_pass_tds': (0.05, 6),
    'player_receptions': (0.2, 15),
    'player_field_goals': (0.2, 6),
    'player_tackles_assists': (0.5, 20),
}
BOOK_NAMES = {
    'fanduel': 'FanDuel', 'bovada': 'Bovada', 'betrivers': 'BetRivers',
    'draftkings': 'DraftKings', 'betmgm': 'BetMGM', 'pinnacle': 'Pinnacle',
}
NOTICE = (
    'A comparison of a saved prop price with the no-vig chance read off other '
    'books at different lines, or with that book\'s own other lines. Not a pick. '
    'Listed only when the price pays at least 3% more than a fair payout and the '
    'chance is between 10% and 90%.'
)


def _erf(value):
    """Abramowitz and Stegun 7.1.26. Same coefficients in the Worker and the app."""
    sign = -1 if value < 0 else 1
    x = abs(value)
    t = 1 / (1 + 0.3275911 * x)
    y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * math.exp(-x * x)
    return sign * y


def norm_cdf(z):
    return 0.5 * (1 + _erf(z / math.sqrt(2)))


def norm_ppf(p):
    if p is None or not 0 < p < 1:
        return None
    lo, hi = -12.0, 12.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if norm_cdf(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def normal_over(line, mu, sigma):
    if not sigma or sigma <= 0:
        return None
    return 1 - norm_cdf((line - mu) / sigma)


def poisson_over(line, lam):
    """Chance of clearing a line. Over 4.5 is 5 or more. Over 4 is more than 4."""
    if lam is None or lam <= 0:
        return None
    k = math.floor(line) + 1
    if k <= 0:
        return 1.0
    term = math.exp(-lam)
    total = term
    for i in range(1, k):
        term *= lam / i
        total += term
        if total >= 1:
            return 0.0
    return max(0.0, 1 - min(1.0, total))


def _average_points(points):
    buckets = {}
    for line, chance in points:
        if not isinstance(line, (int, float)) or not isinstance(chance, (int, float)):
            continue
        if not 0 < chance < 1:
            continue
        buckets.setdefault(round(float(line), 4), []).append(float(chance))
    return sorted((line, sum(chances) / len(chances)) for line, chances in buckets.items())


def fit_normal(points, market):
    unique = [(line, p) for line, p in _average_points(points) if 0.02 < p < 0.98]
    if len(unique) < 2 or market not in SIGMA_RANGE:
        return None
    zs = []
    for line, chance in unique:
        z = norm_ppf(1 - chance)
        if z is None:
            return None
        zs.append((line, z))
    mean_x = sum(line for line, _ in zs) / len(zs)
    mean_z = sum(z for _, z in zs) / len(zs)
    var_x = sum((line - mean_x) ** 2 for line, _ in zs)
    if var_x < 1e-9:
        return None
    cov = sum((line - mean_x) * (z - mean_z) for line, z in zs)
    slope = cov / var_x
    if slope <= 1e-6:
        return None
    sigma = 1 / slope
    mu = mean_x - mean_z / slope
    low, high = SIGMA_RANGE[market]
    if not low <= sigma <= high:
        return None
    for line, chance in unique:
        pred = normal_over(line, mu, sigma)
        if pred is None or abs(pred - chance) > MAX_RESIDUAL:
            return None
    return mu, sigma


def fit_poisson(points, market):
    unique = [(line, p) for line, p in _average_points(points) if 0.02 < p < 0.98]
    low, high = LAMBDA_RANGE.get(market, (None, None))
    if not unique or low is None:
        return None
    best_lam, best_err = None, None
    steps = 400
    for step in range(steps + 1):
        lam = low + (high - low) * step / steps
        err = 0
        worst = 0
        for line, chance in unique:
            pred = poisson_over(line, lam)
            gap = abs(pred - chance)
            worst = max(worst, gap)
            err += gap * gap
        if best_err is None or err < best_err:
            best_lam, best_err, best_worst = lam, err, worst
    if best_lam is None or best_worst > MAX_RESIDUAL:
        return None
    return best_lam


def pin_mu(line, chance, sigma):
    if sigma is None or sigma <= 0 or not 0.02 < chance < 0.98:
        return None
    z = norm_ppf(1 - chance)
    if z is None:
        return None
    return line - z * sigma


def isotonic_curve(points):
    """Non-increasing over-chance versus line. A higher line is not a higher chance."""
    unique = _average_points(points)
    if len(unique) < 2:
        return []
    blocks = [[chance, 1, line, line] for line, chance in unique]
    index = 0
    while index < len(blocks) - 1:
        if blocks[index][0] + 1e-12 < blocks[index + 1][0]:
            weight = blocks[index][1] + blocks[index + 1][1]
            value = (blocks[index][0] * blocks[index][1] + blocks[index + 1][0] * blocks[index + 1][1]) / weight
            blocks[index:index + 2] = [[value, weight, blocks[index][2], blocks[index + 1][3]]]
            if index:
                index -= 1
        else:
            index += 1
    curve = []
    for value, _weight, left, right in blocks:
        for line, _chance in unique:
            if left - 1e-9 <= line <= right + 1e-9:
                curve.append((line, value))
    return curve


def isotonic_at(points, line):
    curve = isotonic_curve(points)
    if len(curve) < 2:
        return None
    if line <= curve[0][0] + 1e-9 or line >= curve[-1][0] - 1e-9:
        return None
    for (left, left_p), (right, right_p) in zip(curve, curve[1:]):
        if left <= line <= right and right > left:
            weight = (line - left) / (right - left)
            return left_p + weight * (right_p - left_p)
    return None


def _in_normal_window(points, line, sigma):
    lines = [item[0] for item in _average_points(points)]
    if not lines or not sigma or sigma <= 0:
        return False
    pad = EXTRAPOLATE_SIGMAS * sigma
    return min(lines) - pad <= line <= max(lines) + pad


def estimate_over(market, points, line, curve):
    """Fair over-chance at one line from one book's prices. None when it cannot be read."""
    for posted, chance in _average_points(points):
        if abs(posted - line) < 1e-6:
            return chance
    if curve and curve[0] == 'normal':
        mu, sigma = curve[1]
        if _in_normal_window(points, line, sigma):
            return normal_over(line, mu, sigma)
    elif curve and curve[0] == 'poisson':
        low, high = (-0.5, 10) if market in ('player_pass_tds', 'player_field_goals') else (-0.5, 40)
        if low <= line <= high:
            return poisson_over(line, curve[1])
    return isotonic_at(points, line)


def _fit_curve(market, points, borrow_sigma=None):
    if market in POISSON_MARKETS:
        lam = fit_poisson(points, market)
        return ('poisson', lam) if lam is not None else None
    if market not in NORMAL_MARKETS:
        return None
    fit = fit_normal(points, market)
    if fit:
        return ('normal', fit)
    unique = [(line, p) for line, p in _average_points(points) if 0.02 < p < 0.98]
    if borrow_sigma and len(unique) == 1:
        mu = pin_mu(unique[0][0], unique[0][1], borrow_sigma)
        if mu is not None:
            return ('normal', (mu, borrow_sigma))
    return None


def _newer(next_at, prev_at):
    a, b = line_shop._parse(next_at), line_shop._parse(prev_at)
    if a and b:
        return a >= b
    return str(next_at or '') >= str(prev_at or '')


def _side(outcome):
    text = str(outcome or '')
    if text.lower() == 'over':
        return 'Over'
    if text.lower() == 'under':
        return 'Under'
    return ''


def _identity(row):
    event = str(row.get('eventId') or '')
    away, home = row.get('away'), row.get('home')
    if event.startswith('nflverse:'):
        parts = event.split(':', 1)[1].split('_')
        if len(parts) >= 4 and parts[2] and parts[3]:
            away, home = parts[2], parts[3]
    if not away or not home:
        return None
    away = edge_log.CODES.get(away, away)
    home = edge_log.CODES.get(home, home)
    key = event or f"{away}|{home}|{str(row.get('kickoff') or '')[:16]}"
    return key, away, home


def _ladders(rows):
    """Newest two-sided price at each line, grouped by game, market and player."""
    latest = {}
    for row in rows or []:
        market = row.get('market')
        if market not in NORMAL_MARKETS and market not in POISSON_MARKETS:
            continue
        decimal = row.get('decimal')
        if not isinstance(decimal, (int, float)) or not 1 < decimal <= 100:
            continue
        try:
            line = float(row.get('line'))
        except (TypeError, ValueError):
            continue
        side = _side(row.get('outcome'))
        who = _identity(row)
        if not side or not who or not row.get('book') or not row.get('player'):
            continue
        key = (who[0], row.get('book'), market, row.get('player'), side, round(line, 4))
        prev = latest.get(key)
        if prev is None or _newer(row.get('at'), prev['row'].get('at')):
            latest[key] = {'row': row, 'who': who, 'side': side, 'line': line}
    grouped = {}
    for item in latest.values():
        board = grouped.setdefault((item['who'][0], item['row'].get('market'), item['row'].get('player')), {})
        book = board.setdefault(item['row'].get('book'), {})
        book.setdefault(item['line'], {})[item['side']] = item
    ladders = {}
    for key, books in grouped.items():
        priced = {}
        for book, lines in books.items():
            points = []
            for line, sides in lines.items():
                if 'Over' not in sides or 'Under' not in sides:
                    continue
                chance = line_shop.no_vig(sides['Over']['row'].get('decimal'), sides['Under']['row'].get('decimal'))
                if chance is None:
                    continue
                points.append({
                    'line': line, 'chance': chance, 'sides': sides, 'who': sides['Over']['who'],
                })
            if points:
                priced[book] = points
        if priced:
            ladders[key] = priced
    return ladders


def _main_point(points):
    def score(point):
        over = point['sides']['Over']['row'].get('decimal')
        return (abs(over - EVEN), point['line'])
    return min(points, key=score)


def _curves(market, books):
    own = {}
    sigmas = []
    for book, points in books.items():
        curve = _fit_curve(market, [(point['line'], point['chance']) for point in points])
        if curve and curve[0] == 'normal' and len(_average_points([(p['line'], p['chance']) for p in points])) >= 2:
            sigmas.append(curve[1][1])
        if curve:
            own[book] = curve
    borrowed = statistics.median(sigmas) if sigmas else None
    curves = dict(own)
    for book, points in books.items():
        if book in curves:
            continue
        curve = _fit_curve(market, [(point['line'], point['chance']) for point in points], borrow_sigma=borrowed)
        if curve:
            curves[book] = curve
    return curves


def _same_line_books(books, line):
    count = 0
    for points in books.values():
        if any(abs(point['line'] - line) < 1e-6 for point in points):
            count += 1
    return count


def crossline_flags(rows):
    flags = []
    for (event, market, player), books in _ladders(rows).items():
        curves = _curves(market, books)
        for book, points in books.items():
            for point in points:
                if _same_line_books(books, point['line']) >= MIN_BOOKS:
                    continue
                estimates = []
                used_other_line = False
                for other, other_points in books.items():
                    other_pairs = [(item['line'], item['chance']) for item in other_points]
                    exact = any(abs(item['line'] - point['line']) < 1e-6 for item in other_points)
                    chance = estimate_over(market, other_pairs, point['line'], curves.get(other))
                    if chance is None:
                        continue
                    estimates.append(chance)
                    if not exact:
                        used_other_line = True
                if not used_other_line or len(estimates) < MIN_BOOKS:
                    continue
                consensus = sum(estimates) / len(estimates)
                flags.extend(_price_flags(point, consensus, len(estimates), 'cross-line', market, player, event))
            main = _main_point(points)
            alts = [item for item in points if abs(item['line'] - main['line']) >= 1e-6]
            need = 2 if market in NORMAL_MARKETS else 1
            if len(alts) < need:
                continue
            alt_pairs = [(item['line'], item['chance']) for item in alts]
            curve = _fit_curve(market, alt_pairs)
            chance = estimate_over(market, alt_pairs, main['line'], curve)
            if chance is None:
                continue
            flags.extend(_price_flags(main, chance, len(alts), 'own-ladder', market, player, event))
    flags.sort(key=lambda flag: (-flag['edge'], str(flag['book']), flag['source']))
    return flags


def _price_flags(point, over_chance, count, source, market, player, event):
    found = []
    for side in ('Over', 'Under'):
        item = point['sides'].get(side)
        if not item:
            continue
        chance = over_chance if side == 'Over' else 1 - over_chance
        if chance is None or not (MIN_FAIR <= chance <= MAX_FAIR):
            continue
        decimal = item['row'].get('decimal')
        edge = line_shop.expected_value(chance, decimal)
        if edge is None or edge < MIN_EDGE:
            continue
        row = item['row']
        found.append({
            'book': row.get('book'), 'player': player, 'market': market,
            'outcome': side, 'side': side.lower(), 'line': point['line'], 'decimal': decimal,
            'at': row.get('at') or '', 'fairChance': chance, 'edge': edge, 'books': count,
            'away': point['who'][1], 'home': point['who'][2], 'kickoff': row.get('kickoff') or '',
            'eventId': event, 'source': source,
        })
    return found


def book_label(book):
    return BOOK_NAMES.get(str(book or '').lower(), book or 'unavailable')


def decimal_label(value):
    text = f'{float(value):.6f}'.rstrip('0').rstrip('.')
    return text if '.' in text else text + '.0'


def american_label(decimal):
    if not isinstance(decimal, (int, float)) or not decimal > 1:
        return 'unavailable'
    value = (decimal - 1) * 100 if decimal >= 2 else -100 / (decimal - 1)
    rounded = int(round(value))
    return f'+{rounded}' if rounded >= 0 else str(rounded)


def percent_label(chance):
    return f'{chance * 100:.1f}%'


def flag_sentence(flag):
    price = (
        f"{book_label(flag['book'])}, {flag['player']} {flag['outcome']} {flag['line']} at "
        f"{american_label(flag['decimal'])} (decimal {decimal_label(flag['decimal'])}), "
    )
    saved = flag['at'] or 'unavailable'
    if flag['source'] == 'own-ladder':
        return (
            f"{price}its other lines say {percent_label(flag['fairChance'])} "
            f"({flag['books']} lines), price saved {saved}."
        )
    return (
        f"{price}fair chance {percent_label(flag['fairChance'])} from {flag['books']} books "
        f"at other lines, price saved {saved}."
    )


def _wanted(flag, player='', market='', line=None, event_id=''):
    if player:
        name = str(flag['player']).lower()
        wanted = player.lower()
        if wanted not in name and name not in wanted:
            return False
    if market and flag['market'] != market:
        return False
    if line is not None and abs(flag['line'] - line) > 1e-6:
        return False
    if event_id and flag['eventId'] != event_id:
        return False
    return True


def consensus_at(market, books, curves, line, min_books=MIN_BOOKS):
    """Average no-vig over-chance at one line across every book that can price it.

    A book on that exact line uses its own no-vig chance. A book on other
    lines is read off its fitted curve, or not used. None when fewer than
    ``min_books`` books can price the line. Shared with tools/prop_pricing.py.
    """
    estimates = []
    used_other = False
    for book, points in books.items():
        pairs = [(item['line'], item['chance']) for item in points]
        exact = any(abs(item['line'] - line) < 1e-6 for item in points)
        chance = estimate_over(market, pairs, line, curves.get(book))
        if chance is None:
            continue
        estimates.append(chance)
        if not exact:
            used_other = True
    if len(estimates) < min_books:
        return None
    consensus = sum(estimates) / len(estimates)
    if not 0 < consensus < 1:
        return None
    return {'line': line, 'consensus': consensus, 'books': len(estimates), 'usedOtherLine': used_other}


def _quote_at(market, books, curves, line):
    quote = consensus_at(market, books, curves, line, MIN_BOOKS)
    if quote is None or not quote['usedOtherLine']:
        return None
    return {'line': quote['line'], 'consensus': quote['consensus'], 'books': quote['books']}


def _line_text(line):
    shown = round(float(line), 3)
    return f'{shown:.3f}'.rstrip('0').rstrip('.')


def _posted_prices(market, books, curves, line):
    parts = []
    for book in sorted(books):
        points = books[book]
        pairs = [(item['line'], item['chance']) for item in points]
        if estimate_over(market, pairs, line, curves.get(book)) is None:
            continue
        main = _main_point(points)
        decimal = main['sides']['Over']['row'].get('decimal')
        parts.append(
            f"{book_label(book)} Over {_line_text(main['line'])} at {american_label(decimal)} "
            f"(decimal {decimal_label(decimal)})"
        )
    return f"Saved prices: {'; '.join(parts)}." if parts else ''


def _fair_sentence(market, books, curves, quote, lead):
    text = _line_text(quote['line'])
    chance = (
        f"Consensus fair chance on the over at {text} is {percent_label(quote['consensus'])} "
        f"from {quote['books']} books at other lines."
    )
    if not lead:
        return chance
    prices = _posted_prices(market, books, curves, quote['line'])
    return f"no book currently pays meaningfully above the fair price. {chance}{(' ' + prices) if prices else ''}"


def _prepared(rows, player='', market=''):
    boards = []
    for (event, board_market, board_player), books in _ladders(rows).items():
        if player:
            name = str(board_player).lower()
            wanted = player.lower()
            if wanted not in name and name not in wanted:
                continue
        if market and board_market != market:
            continue
        boards.append((event, board_market, board_player, books, _curves(board_market, books)))
    return boards


def sentences(rows, player='', market='', line=None, event_id=''):
    boards = _prepared(rows, player, market)
    if event_id:
        scoped = [board for board in boards if board[0] == event_id]
        if scoped:
            boards = scoped
    flags = [flag for flag in crossline_flags(rows) if _wanted(flag, player, market)]
    if line is not None:
        def own_main(flag):
            for event, board_market, board_player, books, _curves_for in boards:
                if event != flag['eventId'] or board_player != flag['player'] or board_market != flag['market']:
                    continue
                points = books.get(flag['book'])
                if points and abs(_main_point(points)['line'] - flag['line']) < 1e-6:
                    return True
            return False
        flags = [flag for flag in flags if abs(flag['line'] - line) < 1e-6 or own_main(flag)]
    if event_id:
        scoped = [flag for flag in flags if flag['eventId'] == event_id]
        if scoped:
            flags = scoped
    found = []
    seen = set()
    named = bool(flags)
    for event, board_market, board_player, books, curves in boards:
        targets = [line] if line is not None else ([] if flags else [_main_point(points)['line'] for points in books.values()])
        for target in targets:
            if target is None:
                continue
            key = (event, board_player, board_market, round(float(target), 4))
            if key in seen:
                continue
            seen.add(key)
            if any(flag['eventId'] == event and flag['player'] == board_player and abs(flag['line'] - target) < 1e-6 for flag in flags):
                continue
            quote = _quote_at(board_market, books, curves, target)
            if quote is None:
                continue
            found.append(_fair_sentence(board_market, books, curves, quote, not named))
            named = True
    found.extend(flag_sentence(flag) for flag in flags)
    return found


def record_sentence(record):
    if not record or not isinstance(record.get('scored'), int):
        return 'Prop-crossline closing-line record: unavailable.'
    n = record['scored']
    gate = '200 scored bets, with the low end of the range above zero, are needed before this is a signal.'
    mean = record.get('mean')
    if n <= 0 or not isinstance(mean, (int, float)):
        return f'Prop-crossline closing-line record: {n} scored bets. {gate}'
    def pct(value):
        return f'{value * 100:+.1f}%'
    low, high = record.get('low'), record.get('high')
    spread = f' (90% range {pct(low)} to {pct(high)})' if isinstance(low, (int, float)) and isinstance(high, (int, float)) else ''
    cleared = ' The closing-line record has cleared the 200-bet bar.' if record.get('passes') else f' {gate}'
    return f'Prop-crossline closing-line record: {n} scored bets, average closing-line value {pct(mean)}{spread}.{cleared}'


def apply_cross_text(base, lines, record=None):
    """Add cross-line sentences to the same-line answer. The same-line words stay when there is nothing to add."""
    if not lines:
        return base
    framing = 'This is a comparison, not a pick.'
    if framing not in base:
        return base
    shown = ' '.join(lines[:4])
    extra = f' {len(lines) - 4} more are not listed.' if len(lines) > 4 else ''
    head, tail = base.split(framing, 1)
    prefix = 'Best price vs other books: '
    if head.startswith(prefix + 'unavailable.'):
        head = prefix
    else:
        head = head.rstrip() + ' '
    text = f'{head}{shown}{extra} {framing}{tail}'
    if record is not None:
        text += ' ' + record_sentence(record)
    return text


def _before_kick(flag):
    kick = line_shop._parse(flag.get('kickoff'))
    at = line_shop._parse(flag.get('at'))
    return bool(kick and at and at < kick)


def _alert(flag, now):
    return {
        'away': flag['away'], 'home': flag['home'], 'kickoff': flag['kickoff'],
        'player': flag['player'], 'market': flag['market'], 'side': flag['side'],
        'line': flag['line'], 'book': flag['book'], 'angle': SIGNAL, 'signal': SIGNAL,
        'source': flag['source'], 'checkedAt': edge_log.iso(now),
        'bet': {
            'market': flag['market'], 'side': flag['side'], 'outcome': flag['outcome'],
            'line': flag['line'], 'book': flag['book'], 'decimal': flag['decimal'],
            'priceAt': flag['at'], 'player': flag['player'],
            'fairChance': round(flag['fairChance'], 4), 'books': flag['books'],
            'edge': round(flag['edge'], 4), 'source': flag['source'],
        },
    }


def update_log(log, rows, grade_rows, now=None):
    """Add first-sighting flags and score them. The first price is kept."""
    now = now or datetime.now(timezone.utc)
    flags = [flag for flag in crossline_flags(rows) if _before_kick(flag)]
    alerts = [_alert(flag, now) for flag in flags]
    added = edge_log.merge(
        log, alerts,
        ('away', 'home', 'kickoff', 'player', 'market', 'side', 'line', 'book', 'angle', 'source'),
    )
    summary = edge_log.score(log, grade_rows, now, group_field='angle')
    log.update({
        'schema': SCHEMA,
        'signal': SIGNAL,
        'checkedAt': edge_log.iso(now),
        'notice': NOTICE,
        'rule': {
            'minBooks': MIN_BOOKS,
            'minEdge': MIN_EDGE,
            'fairRange': [MIN_FAIR, MAX_FAIR],
            'sameLineOnly': False,
            'why': (
                'Same-line prices with 3 books stay on prop-consensus. This log is a '
                'different line, read off a fitted curve, or a main line that disagrees '
                'with that book\'s own other lines. The 3% bar and the 10% to 90% window match prop-consensus.'
            ),
        },
        'adopted': False,
        'passes': summary['passes'],
        'summary': summary,
        'current': [
            {
                'book': flag['book'], 'player': flag['player'], 'market': flag['market'],
                'outcome': flag['outcome'], 'line': flag['line'], 'decimal': flag['decimal'],
                'fairChance': round(flag['fairChance'], 4), 'books': flag['books'],
                'source': flag['source'], 'at': flag['at'],
                'away': flag['away'], 'home': flag['home'], 'kickoff': flag['kickoff'],
            }
            for flag in flags
        ][:100],
    })
    return added


def _load_json(path):
    try:
        return __import__('json').loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def main(argv=None):
    import argparse
    import json
    parser = argparse.ArgumentParser(description='Log prop prices that pay more than a cross-line fair chance, and grade earlier flags.')
    parser.add_argument('--book-prices', required=True)
    parser.add_argument('--history', default='assets/price-history.json')
    parser.add_argument('--log', default='assets/prop-crossline.json')
    args = parser.parse_args(argv)
    raw = _load_json(args.book_prices)
    if not isinstance(raw, dict) or not isinstance(raw.get('observations'), list):
        print('book prices unavailable')
        return 0
    history = _load_json(args.history) or {}
    log_path = Path(args.log)
    log = _load_json(log_path) or {}
    if not isinstance(log, dict):
        log = {}
    log.setdefault('alerts', [])
    grade_rows = edge_log.normalize((history.get('observations') or []) + raw['observations'])
    added = update_log(log, edge_log.normalize(raw['observations']), grade_rows)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps(log, indent=2) + '\n')
    summary = log['summary']['clv']
    print(json.dumps({'added': added, 'current': len(log['current']), 'scored': summary['n'], 'passes': log['passes']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
