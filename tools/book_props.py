"""Logged-out NFL player-prop prices from public sportsbook pages.

No account, no paid proxy, and no Odds API credit. A book that does not
answer is unavailable. A price that was not in the response is not stored.

Normalized prices go to a private file (gitignored backend/data/). The
public coverage file keeps counts only. Raw vendor payloads are not stored.
"""

import csv
import io
import json
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import price_history

# The logged-out FanDuel page sends this client id. It is not an account key.
# The page is read first; this is only the fallback when that page is blocked.
FANDUEL_PUBLIC_CLIENT = 'FhMFpcPWXMeyZxOx'
SCHEDULE_URL = 'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv'
EASTERN = ZoneInfo('America/New_York')
PROP_MARKETS = tuple(price_history.PROP_MARKETS)
EVEN_DECIMAL = 1.909091
MAX_GAMES = 16
PROBE_HOURS = 20

NICKNAMES = {
    'cardinals': 'ARI', 'falcons': 'ATL', 'ravens': 'BAL', 'bills': 'BUF',
    'panthers': 'CAR', 'bears': 'CHI', 'bengals': 'CIN', 'browns': 'CLE',
    'cowboys': 'DAL', 'broncos': 'DEN', 'lions': 'DET', 'packers': 'GB',
    'texans': 'HOU', 'colts': 'IND', 'jaguars': 'JAX', 'chiefs': 'KC',
    'raiders': 'LV', 'chargers': 'LAC', 'rams': 'LAR', 'dolphins': 'MIA',
    'vikings': 'MIN', 'patriots': 'NE', 'saints': 'NO', 'giants': 'NYG',
    'jets': 'NYJ', 'eagles': 'PHI', 'steelers': 'PIT', '49ers': 'SF',
    'seahawks': 'SEA', 'buccaneers': 'TB', 'titans': 'TEN', 'commanders': 'WAS',
}

KAMBI_MARKETS = {
    'Total Passing Yards by the Player - Including Overtime': 'player_pass_yds',
    'Total Rushing Yards by the Player - Including Overtime': 'player_rush_yds',
    'Total Receiving Yards by the Player - Including Overtime': 'player_reception_yds',
    'Total Receptions by the Player - Including Overtime': 'player_receptions',
    'Total Pass Attempts by the Player - Including Overtime': 'player_pass_attempts',
    'Total Pass Completions by the Player - Including Overtime': 'player_pass_completions',
    'Total Touchdown Passes Thrown by the Player - Including Overtime': 'player_pass_tds',
    'Touchdown Scorer': 'player_anytime_td',
}

BOVADA_MARKETS = (
    ('Total Player Passing Yards O/U', 'player_pass_yds'),
    ('Total Rushing Yards O/U', 'player_rush_yds'),
    ('Total Receiving Yards O/U', 'player_reception_yds'),
    ('Total Receptions O/U', 'player_receptions'),
    ('Total Player Passing Attempts O/U', 'player_pass_attempts'),
    ('Total Passing Completions O/U', 'player_pass_completions'),
    ('Total Passing Touchdowns O/U', 'player_pass_tds'),
)

FANDUEL_TABS = ('passing-props', 'rushing-props', 'receiving-props', 'td-scorer-props', 'kicking-props')

# Market names a public feed offered that Coach does not parse yet, counted per
# run. Published in the coverage file so niche markets (longest reception,
# kicking points, tackles) can be mapped from the real labels later.
UNMAPPED_LABELS = {}


_PERIOD_SUFFIX = re.compile(r'(?i)^(including overtime|inc\.?\s*ot|regular time)$')


def _note_unmapped(book, label):
    label = re.sub(r'\s+', ' ', str(label or '')).strip()
    if not label:
        return
    # Drop a leading player name ("Joe Smith - Longest Field Goal"). Keep the
    # full Kambi label when the suffix is only a period, such as Including Overtime.
    if ' - ' in label:
        left, right = label.split(' - ', 1)
        if not _PERIOD_SUFFIX.match(right.strip()):
            label = right
    key = f'{book}: {label[:80]}'
    UNMAPPED_LABELS[key] = UNMAPPED_LABELS.get(key, 0) + 1

# One polite request. These hosts did not return a logged-out prop feed.
PROBES = (
    ('draftkings-public', 'https://sportsbook-nash.draftkings.com/api/sportscontent/dkuspa/v1/leagues/88808'),
    ('betmgm-public', 'https://sports.nj.betmgm.com/en/sports/football-11'),
    ('caesars-public', 'https://api.americanwagering.com/regions/us/locations/nj/brands/czr/sb/v3/sports/americanfootball/events/schedule/'),
    ('espnbet-public', 'https://sportsbook-espnbet.us-default.thescore.bet/graphql'),
    ('fanatics-public', 'https://sportsbook.fanatics.com/'),
    ('hardrock-public', 'https://app.hardrock.bet/sportsbook'),
)


def normalize_person(name):
    text = str(name or '').lower()
    text = re.sub(r'\([^)]*\)', ' ', text)
    text = text.replace('.', ' ')
    text = re.sub(r"[^a-z\s'-]", ' ', text)
    text = re.sub(r'\b(jr|sr|ii|iii|iv|v)\b', ' ', text)
    parts = re.sub(r'\s+', ' ', text).strip().split()
    collapsed = []
    for part in parts:
        if collapsed and len(collapsed[-1]) == 1 and len(part) == 1:
            collapsed[-1] += part
        else:
            collapsed.append(part)
    return ' '.join(collapsed)


def team_abbr(label):
    text = str(label or '').strip()
    if not text:
        return None
    if text in price_history.ABBR:
        return text
    found = price_history.TEAMS.get(text)
    if found:
        return found
    nickname = re.sub(r'[^a-z0-9]', '', text.lower().split()[-1])
    return NICKNAMES.get(nickname)


def _iso(value):
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')
    if isinstance(value, (int, float)) and value > 10_000_000_000:
        return _iso(datetime.fromtimestamp(value / 1000, timezone.utc))
    return price_history._iso(value)


def _now(now=None):
    return now or datetime.now(timezone.utc)


def event_wanted(kickoff, windows, now, hours=26):
    start = price_history._parse_time(kickoff)
    if start is None or start <= now:
        return False
    if windows:
        return any(abs((start - window).total_seconds()) <= 45 * 60 for window in windows)
    return start <= now + timedelta(hours=hours)


def select_main_lines(rows):
    """Every two-sided posted line. One-sided prices are dropped.

    Anytime touchdowns stay as posted. No line is created. The comparison
    treats the closest-to-even over as the main line and the rest as alternates.
    """
    singles = []
    groups = {}
    for row in rows:
        if row.get('market') == 'player_anytime_td':
            singles.append(row)
            continue
        if row.get('line') is None or row.get('outcome') not in ('Over', 'Under'):
            continue
        key = (row['book'], row['eventId'], row['market'], row['player'], row['line'])
        groups.setdefault(key, []).append(row)
    kept = list(singles)
    for sides in groups.values():
        outcomes = {row['outcome'] for row in sides}
        if 'Over' not in outcomes or 'Under' not in outcomes:
            continue
        kept.extend(sides)
    return kept


def build_roster(rows):
    latest = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        player_id = str(row.get('playerId') or '')
        name = str(row.get('name') or '').strip()
        if not re.fullmatch(r'00-\d{7}', player_id) or not name:
            continue
        stamp = (int(row.get('season') or 0), int(row.get('week') or 0), str(row.get('date') or ''))
        previous = latest.get(player_id)
        if previous is not None and stamp <= previous['stamp']:
            continue
        latest[player_id] = {
            'stamp': stamp,
            'playerId': player_id,
            'name': name,
            'norm': normalize_person(name),
            'team': str(row.get('team') or '').upper(),
        }
    by_name = {}
    for item in latest.values():
        by_name.setdefault(item['norm'], []).append(item)
    return by_name


def match_player(name, teams, roster):
    hits = (roster or {}).get(normalize_person(name)) or []
    if len(hits) == 1:
        return hits[0]
    clubs = {team for team in teams if team}
    narrowed = [hit for hit in hits if hit['team'] in clubs]
    if len(narrowed) == 1:
        return narrowed[0]
    return None


def load_schedule_text(text):
    games = []
    for row in csv.DictReader(io.StringIO(text)):
        if row.get('game_type') not in (None, '', 'REG'):
            continue
        away = price_history.ABBR_ALIASES.get(row.get('away_team') or '', row.get('away_team'))
        home = price_history.ABBR_ALIASES.get(row.get('home_team') or '', row.get('home_team'))
        away, home = team_abbr(away), team_abbr(home)
        try:
            season, week = int(row['season']), int(row['week'])
        except (KeyError, TypeError, ValueError):
            continue
        if not away or not home:
            continue
        kickoff = _schedule_kickoff(row.get('gameday'), row.get('gametime'))
        games.append({
            'season': season,
            'week': week,
            'away': away,
            'home': home,
            'kickoff': kickoff,
            'eventId': f'nflverse:{season}_{week}_{away}_{home}',
        })
    return games


def _schedule_kickoff(day, clock):
    if not day:
        return None
    clock = clock or '12:00'
    try:
        local = datetime.strptime(f'{day} {clock}', '%Y-%m-%d %H:%M').replace(tzinfo=EASTERN)
    except ValueError:
        return None
    return _iso(local)


def match_event(away, home, kickoff, schedule):
    start = price_history._parse_time(kickoff)
    candidates = [
        game for game in schedule or []
        if {game['away'], game['home']} == {away, home} and away and home
    ]
    if not candidates or start is None:
        return None
    def distance(game):
        parsed = price_history._parse_time(game.get('kickoff'))
        if parsed is None:
            return timedelta(days=999)
        return abs(parsed - start)
    best = min(candidates, key=distance)
    if distance(best) > timedelta(hours=36):
        return None
    # Keep the book's home/away order only when it matches the schedule.
    if best['away'] != away or best['home'] != home:
        return None
    return best


def attach_identity(rows, roster, schedule):
    attached = []
    for row in rows:
        item = dict(row)
        away, home = team_abbr(item.get('away')), team_abbr(item.get('home'))
        item['away'], item['home'] = away, home
        game = match_event(away, home, item.get('kickoff'), schedule)
        if game:
            item['eventId'] = game['eventId']
            item['season'] = game['season']
            item['week'] = game['week']
            item['kickoff'] = item.get('kickoff') or game['kickoff']
        elif away and home and item.get('kickoff'):
            item['eventId'] = f"unmatched:{away}:{home}:{item['kickoff']}"
        else:
            continue
        player = match_player(item.get('player'), (away, home), roster)
        if player:
            item['player'] = player['name']
            item['playerId'] = player['playerId']
        attached.append(item)
    return attached


def consensus_adoption(scores):
    """Use a no-vig consensus only when it wins both scores in both seasons.

    A missing season stays off. This does not invent a score.
    """
    missing = []
    for year in (2025, 2026):
        row = (scores or {}).get(year)
        if not row or not row.get('games'):
            missing.append(str(year))
    if missing:
        return {
            'adopted': False,
            'reason': 'unavailable',
            'detail': 'Two-sided closes are unavailable for ' + ' and '.join(missing) + '.',
        }
    for year in (2025, 2026):
        row = scores[year]
        try:
            better = (
                float(row['consensusBrier']) < float(row['modelBrier'])
                and float(row['consensusLogLoss']) < float(row['modelLogLoss'])
            )
        except (KeyError, TypeError, ValueError):
            return {'adopted': False, 'reason': 'unavailable', 'detail': f'{year} scores are unavailable.'}
        if not better:
            return {
                'adopted': False,
                'reason': 'did-not-beat',
                'detail': f'The consensus did not beat the current chance on both scores in {year}.',
            }
    return {
        'adopted': True,
        'reason': 'both-seasons',
        'detail': 'The consensus was closer on Brier and log loss in both 2025 and 2026.',
    }


def _checked_recently(history, source, now):
    for row in (history or {}).get('sources') or []:
        if row.get('source') != source:
            continue
        checked = price_history._parse_time(row.get('checkedAt'))
        if checked is None:
            return False
        return now - checked < timedelta(hours=PROBE_HOURS)
    return False


def _named_kicker(name):
    text = str(name or '').strip()
    if not _one_player(text):
        return False
    return text.lower() not in ('over', 'under', 'yes', 'no')


def _row(book, source, event_id, kickoff, away, home, market, outcome, player, line, decimal, now):
    if decimal is None or decimal <= 1 or not outcome or not market:
        return None
    if market in ('player_field_goals', 'player_kicking_points') and not _named_kicker(player):
        return None
    return {
        'at': _iso(now),
        'source': source,
        'book': book,
        'eventId': event_id,
        'kickoff': kickoff,
        'away': away,
        'home': home,
        'market': market,
        'outcome': outcome,
        'player': player or '',
        'line': line,
        'decimal': round(float(decimal), 6),
        'status': 'open',
    }


def _kambi_number(value):
    number = price_history._number(value)
    if number is None:
        return None
    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        return number / 1000
    if number >= 100:
        return number / 1000
    return number


def parse_kambi_event(payload, now=None):
    now = _now(now)
    rows = []
    events = {
        event.get('id'): event
        for event in (payload or {}).get('events') or []
        if isinstance(event, dict)
    }
    for offer in (payload or {}).get('betOffers') or []:
        if not isinstance(offer, dict):
            continue
        market = _kambi_market((offer.get('criterion') or {}).get('englishLabel') or '')
        event = events.get(offer.get('eventId')) or {}
        if market is None and event:
            _note_unmapped('betrivers', (offer.get('criterion') or {}).get('englishLabel'))
        if market is None or not event:
            continue
        for outcome in offer.get('outcomes') or []:
            if str(outcome.get('status') or 'OPEN').upper() in ('SUSPENDED', 'CLOSED', 'REMOVED'):
                continue
            label = outcome.get('englishLabel') or outcome.get('label') or ''
            if market == 'player_anytime_td':
                side, player = 'Yes', outcome.get('participant') or label
                line = 0.5
            elif label in ('Over', 'Under'):
                side, player = label, outcome.get('participant') or ''
                line = _kambi_number(outcome.get('line'))
            else:
                continue
            decimal = _kambi_number(outcome.get('odds'))
            if decimal is not None and decimal <= 1:
                decimal = price_history.decimal_from_american(outcome.get('oddsAmerican'))
            row = _row(
                'betrivers', 'betrivers-public', str(event.get('id')),
                event.get('start'), event.get('awayName'), event.get('homeName'),
                market, side, player, line, decimal, now,
            )
            if row and (market == 'player_anytime_td' or row['line'] is not None):
                rows.append(row)
    return select_main_lines(rows)


def parse_bovada(payload, now=None):
    now = _now(now)
    rows = []
    blocks = payload if isinstance(payload, list) else [payload or {}]
    for block in blocks:
        for event in (block or {}).get('events') or []:
            if not isinstance(event, dict) or event.get('type') not in (None, 'GAMEEVENT'):
                continue
            away, home = _split_matchup(event.get('description'))
            kickoff = _iso(event.get('startTime'))
            for group in event.get('displayGroups') or []:
                for market in group.get('markets') or []:
                    kind = _bovada_market(market.get('descriptionKey') or market.get('description') or '')
                    period = (market.get('period') or {}).get('description') or 'Game'
                    if kind is None:
                        _note_unmapped('bovada', market.get('description') or market.get('descriptionKey'))
                    if kind is None or period not in ('Game', 'G') or str(market.get('status') or 'O').upper() in ('S', 'SUSPENDED', 'CLOSED'):
                        continue
                    player = _bovada_player(market.get('descriptionKey') or market.get('description') or '')
                    for outcome in market.get('outcomes') or []:
                        if str(outcome.get('status') or 'O').upper() in ('S', 'SUSPENDED', 'CLOSED'):
                            continue
                        side = outcome.get('description') or ''
                        price = outcome.get('price') or {}
                        if kind == 'player_anytime_td':
                            who = side if side not in ('Yes', 'No', 'Over', 'Under') else player
                            if side in ('No', 'Under') or not _one_player(who):
                                continue
                            row = _row(
                                'bovada', 'bovada-public', str(event.get('id')),
                                kickoff, away, home, kind, 'Yes', who, 0.5,
                                price_history._number(price.get('decimal')),
                                now,
                            )
                            if row:
                                rows.append(row)
                            continue
                        if side not in ('Over', 'Under'):
                            continue
                        row = _row(
                            'bovada', 'bovada-public', str(event.get('id')),
                            kickoff, away, home, kind, side, player,
                            price_history._number(price.get('handicap')),
                            price_history._number(price.get('decimal')),
                            now,
                        )
                        if row and row['line'] is not None:
                            rows.append(row)
    return select_main_lines(rows)


def prop_kind(label):
    """Map a book market name to a Coach player-prop key, or None if unclear."""
    text = re.sub(r'\s+', ' ', str(label or '')).strip()
    lowered = re.sub(r'^alternate\s+', '', text.lower())
    if not lowered:
        return None
    if any(word in lowered for word in (
        'quarter', 'half', '1st', '2nd', '3rd', '4th',
        'first touchdown', 'first td', 'last touchdown', 'last td',
        'most ', 'combined', 'team total', 'milestone',
    )):
        return None
    if re.search(r'\bto score \d', lowered) or re.search(r'\d\+\s*touchdowns?', lowered):
        return None
    if 'longest' in lowered:
        if 'reception' in lowered:
            return 'player_longest_reception'
        if 'rush' in lowered:
            return 'player_longest_rush'
        return None
    if 'tackle' in lowered and 'assist' in lowered:
        return 'player_tackles_assists'
    kick = kicker_kind(lowered)
    if kick:
        return kick
    yards = 'yard' in lowered or re.search(r'\byds?\b', lowered)
    if 'pass' in lowered and yards and 'rush' not in lowered:
        return 'player_pass_yds'
    if 'rush' in lowered and yards and 'receiv' not in lowered and 'pass' not in lowered:
        return 'player_rush_yds'
    if 'receiv' in lowered and yards:
        return 'player_reception_yds'
    if 'reception' in lowered:
        return 'player_receptions'
    if 'rush' in lowered and 'attempt' in lowered:
        return 'player_rush_attempts'
    if 'attempt' in lowered:
        return 'player_pass_attempts'
    if 'completion' in lowered:
        return 'player_pass_completions'
    if 'pass' in lowered and ('touchdown' in lowered or re.search(r'\btds?\b', lowered)):
        return 'player_pass_tds'
    if 'anytime' in lowered or 'any time' in lowered:
        return 'player_anytime_td'
    if re.search(r'\bto score a (td|touchdown)\b', lowered):
        return 'player_anytime_td'
    if re.search(r'\b(anytime )?touchdown scorer\b', lowered):
        return 'player_anytime_td'
    for key, market in KAMBI_MARKETS.items():
        if key.lower() == lowered:
            return market
    for prefix, market in BOVADA_MARKETS:
        if text.startswith(prefix) or lowered.startswith(prefix.lower()):
            return market
    return None


def _kambi_market(label):
    return prop_kind(label)


def _bovada_market(label):
    return prop_kind(label)


def _bovada_player(label):
    parts = str(label).split(' - ', 1)
    return parts[1].strip() if len(parts) == 2 else ''


def _split_matchup(name):
    parts = re.split(r'\s+@\s+|\s+v\s+|\s+vs\.?\s+', str(name or ''), maxsplit=1)
    if len(parts) != 2:
        return None, None
    return parts[0].strip(), parts[1].strip()


def parse_fanduel_page(payload, now=None):
    now = _now(now)
    attachments = (payload or {}).get('attachments') or {}
    events = attachments.get('events') or {}
    rows = []
    for market in (attachments.get('markets') or {}).values():
        if not isinstance(market, dict):
            continue
        event = events.get(str(market.get('eventId'))) or {}
        kind, player = _fanduel_market(market.get('marketName') or '')
        if kind is None and event:
            _note_unmapped('fanduel', market.get('marketName'))
        if kind is None or not event:
            continue
        away, home = _split_matchup(event.get('name'))
        for runner in market.get('runners') or []:
            if str(runner.get('runnerStatus') or 'ACTIVE').upper() in ('SUSPENDED', 'CLOSED', 'REMOVED'):
                continue
            name = runner.get('runnerName') or ''
            side = 'Over' if name == 'Over' or name.endswith(' Over') else 'Under' if name == 'Under' or name.endswith(' Under') else None
            if kind == 'player_anytime_td' and side is None:
                if name in ('Yes', 'No'):
                    if name == 'No' or not _one_player(player):
                        continue
                    side, who, line = 'Yes', player, 0.5
                elif _one_player(name):
                    side, who, line = 'Yes', name, 0.5
                else:
                    continue
            elif side:
                who, line = player, price_history._number(runner.get('handicap'))
            else:
                continue
            odds = ((runner.get('winRunnerOdds') or {}).get('trueOdds') or {}).get('decimalOdds') or {}
            decimal = price_history._number(odds.get('decimalOdds'))
            if decimal is None or decimal <= 1:
                american = ((runner.get('winRunnerOdds') or {}).get('americanDisplayOdds') or {}).get('americanOdds')
                decimal = price_history.decimal_from_american(american)
            row = _row(
                'fanduel', 'fanduel-public', str(market.get('eventId')),
                event.get('openDate'), away, home, kind, side, who, line, decimal, now,
            )
            if row and (kind == 'player_anytime_td' or row['line'] is not None):
                rows.append(row)
    return select_main_lines(rows)


def _one_player(name):
    text = str(name or '').strip()
    lowered = text.lower()
    if not text or ' or ' in lowered or '/' in text:
        return False
    if lowered.endswith(' defense') or 'd/st' in lowered:
        return False
    return True


def _mentions_yards(text):
    return 'yard' in text or re.search(r'\byds?\b', text) is not None


def kicker_kind(label):
    """Field goals and kicking points, including a tab or group named only that.

    A game total such as "Total Successful Field Goals - Including Overtime"
    is not a kicker. A player prop says "by the player". A tab named only
    "Field Goals" or "Kicking" stays a player market.
    """
    lowered = str(label or '').lower()
    if any(word in lowered for word in ('longest', 'first', 'most', 'milestone', 'quarter', 'half', '1st', '2nd', '3rd', '4th')):
        return None
    kicking = 'kicking point' in lowered or 'kicker point' in lowered or re.search(r'\bkicking\b', lowered)
    field_goals = 'field goals made' in lowered or 'fg made' in lowered or re.search(r'\bfield goals\b', lowered)
    if not kicking and not field_goals:
        return None
    if re.search(r'\btotal\b', lowered) and 'player' not in lowered:
        return None
    if kicking:
        return 'player_kicking_points'
    return 'player_field_goals'


def _fanduel_market(label):
    text = str(label or '')
    player = text.split(' - ', 1)[0].strip() if ' - ' in text else ''
    return prop_kind(text), player


def _json(body):
    if not body:
        return None
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return None


def _pick_games(events, windows, now, hours):
    chosen = []
    for event in events:
        if event_wanted(event.get('kickoff'), windows, now, hours):
            chosen.append(event)
    chosen.sort(key=lambda event: event.get('kickoff') or '')
    return chosen[:MAX_GAMES]


def collect_betrivers(fetch, pause, windows, now, hours):
    listed = fetch(
        'https://eu-offering-api.kambicdn.com/offering/v2018/rsiusnj/listView/american_football/nfl.json?lang=en_US&market=US',
        price_history._headers(),
    )
    if listed.status != 200:
        return 'unavailable', [], f'HTTP {listed.status or "none"}'
    payload = _json(listed.body) or {}
    events = []
    for wrapper in payload.get('events') or []:
        event = (wrapper or {}).get('event') or wrapper
        if not isinstance(event, dict) or event.get('state') not in (None, 'NOT_STARTED'):
            continue
        events.append({
            'id': event.get('id'),
            'kickoff': event.get('start'),
            'away': event.get('awayName'),
            'home': event.get('homeName'),
        })
    games = _pick_games(events, windows, now, hours)
    if not games:
        return 'unavailable', [], 'no game in the capture window'
    rows = []
    for index, game in enumerate(games):
        if index:
            pause(1)
        result = fetch(
            f"https://eu-offering-api.kambicdn.com/offering/v2018/rsiusnj/betoffer/event/{game['id']}.json?lang=en_US&market=US",
            price_history._headers(),
        )
        if result.status != 200:
            continue
        event_payload = _json(result.body)
        rows.extend(parse_kambi_event(event_payload, now))
        rows.extend(parse_kambi_games(event_payload, now))
    if not rows:
        return 'unavailable', [], 'the public response had no prop prices'
    return 'ok', rows, f'{len(rows)} prices across {len(games)} games'


def collect_bovada(fetch, windows, now, hours):
    result = fetch(
        'https://www.bovada.lv/services/sports/event/v2/events/A/description/football/nfl',
        price_history._headers(),
    )
    if result.status != 200:
        return 'unavailable', [], f'HTTP {result.status or "none"}'
    payload = _json(result.body)
    rows = parse_bovada(payload, now) + parse_bovada_games(payload, now)
    kept = []
    games = set()
    for row in rows:
        if event_wanted(row.get('kickoff'), windows, now, hours):
            kept.append(row)
            games.add(row.get('eventId'))
    if not kept:
        return 'unavailable', [], 'the public response had no prop prices in the capture window'
    if len(games) > MAX_GAMES:
        soonest = sorted(games)[:MAX_GAMES]
        kept = [row for row in kept if row.get('eventId') in set(soonest)]
    return 'ok', kept, f'{len(kept)} prices across {len({row.get("eventId") for row in kept})} games'


def _fanduel_list(fetch, client):
    return fetch(
        'https://sbapi.nj.sportsbook.fanduel.com/api/content-managed-page'
        f'?page=CUSTOM&customPageId=nfl&pbHorizontal=false&_ak={client}&timezone=America/New_York',
        price_history._headers({'x-sportsbook-region': 'NJ'}),
    )


def collect_fanduel(fetch, pause, windows, now, hours):
    page = fetch('https://sportsbook.fanduel.com/navigation/nfl', price_history._headers({'Accept': 'text/html'}))
    client = FANDUEL_PUBLIC_CLIENT
    if page.status == 200 and page.body:
        # The page also embeds a longer id that is not the odds-feed client.
        found = re.search(r'"clientId":"([A-Za-z0-9]{16})"', page.body)
        if found:
            client = found.group(1)
    listed = _fanduel_list(fetch, client)
    if listed.status != 200 and client != FANDUEL_PUBLIC_CLIENT:
        client = FANDUEL_PUBLIC_CLIENT
        listed = _fanduel_list(fetch, client)
    if listed.status != 200:
        return 'unavailable', [], f'HTTP {listed.status or "none"}'
    events = []
    for event in (( _json(listed.body) or {}).get('attachments') or {}).get('events', {}).values():
        if not isinstance(event, dict) or '@' not in str(event.get('name') or ''):
            continue
        events.append({'id': event.get('eventId'), 'kickoff': event.get('openDate'), 'name': event.get('name')})
    games = _pick_games(events, windows, now, hours)
    if not games:
        return 'unavailable', [], 'no game in the capture window'
    wanted = {str(game['id']) for game in games}
    # Game lines come from the list page already read: no extra request.
    rows = [row for row in parse_fanduel_games(_json(listed.body), now) if row['eventId'] in wanted]
    calls = 0
    for game in games:
        for tab in FANDUEL_TABS:
            pause(0.75)
            calls += 1
            result = fetch(
                'https://sbapi.nj.sportsbook.fanduel.com/api/event-page'
                f"?_ak={client}&eventId={game['id']}&tab={tab}",
                price_history._headers({'x-sportsbook-region': 'NJ'}),
            )
            if result.status != 200:
                continue
            rows.extend(parse_fanduel_page(_json(result.body), now))
    if not rows:
        return 'unavailable', [], 'the public response had no prop prices'
    return 'ok', rows, f'{len(rows)} prices across {len(games)} games'


def collect_probes(history, fetch, pause, now):
    """One request for each book that has not returned a logged-out feed."""
    first = True
    for source, url in PROBES:
        if _checked_recently(history, source, now):
            continue
        if not first:
            pause(price_history.PAUSE_SECONDS)
        first = False
        try:
            result = fetch(url, price_history._headers())
            status = 'unavailable'
            detail = f'HTTP {result.status or "none"}'
            if result.status == 200:
                detail = 'the public page had no prop prices'
        except Exception:
            status, detail = 'unavailable', 'the public page could not be read'
        price_history.record_source(history, source, status, detail)


# ------------------------------------------------------------ game lines

GAME_LINE_MARKETS = ('h2h', 'spreads', 'totals')


def _game_row(book, source, event_id, kickoff, away, home, market, side, line, decimal, now):
    """One side of a moneyline, spread or total, in the Odds API shape.

    side is 'home', 'away', 'Over' or 'Under'. Team outcomes use the full team
    name, as The Odds API does, so line_shop reads them the same way.
    """
    away_code, home_code = team_abbr(away), team_abbr(home)
    if not away_code or not home_code or market not in GAME_LINE_MARKETS:
        return None
    if market in ('h2h', 'spreads'):
        if side not in ('home', 'away'):
            return None
        code = home_code if side == 'home' else away_code
        outcome = price_history.ABBR.get(code) or code
    else:
        if side not in ('Over', 'Under'):
            return None
        outcome = side
    if market == 'h2h':
        line = None
    elif line is None:
        return None
    return _row(book, source, event_id, kickoff, away_code, home_code, market, outcome, '', line, decimal, now)


def select_game_pairs(rows):
    """Two-sided game prices only. A spread pairs the home line with the opposite away line."""
    groups = {}
    for row in rows:
        market = row.get('market')
        if market not in GAME_LINE_MARKETS:
            continue
        line = row.get('line')
        if market == 'spreads':
            home_side = row['outcome'] == price_history.ABBR.get(row.get('home'))
            key_line = line if home_side else (-line if line is not None else None)
            side = 'home' if home_side else 'away'
        elif market == 'totals':
            key_line, side = line, row['outcome']
        else:
            key_line = None
            side = 'home' if row['outcome'] == price_history.ABBR.get(row.get('home')) else 'away'
        key = (row['book'], row['eventId'], market, key_line)
        groups.setdefault(key, {})[side] = row
    kept = []
    for sides in groups.values():
        if len(sides) == 2:
            kept.extend(sides.values())
    return kept


def parse_bovada_games(payload, now=None):
    """Full-game moneyline, spread and total prices, main and alternate, from the Bovada list."""
    now = _now(now)
    rows = []
    blocks = payload if isinstance(payload, list) else [payload or {}]
    for block in blocks:
        for event in (block or {}).get('events') or []:
            if not isinstance(event, dict) or event.get('type') not in (None, 'GAMEEVENT'):
                continue
            if event.get('live') is True:
                continue
            away, home = _split_matchup(event.get('description'))
            kickoff = _iso(event.get('startTime'))
            for group in event.get('displayGroups') or []:
                if (group.get('description') or '') not in ('Game Lines', 'Alternate Lines'):
                    continue
                for market in group.get('markets') or []:
                    period = (market.get('period') or {}).get('description') or 'Game'
                    if period not in ('Game', 'G') or str(market.get('status') or 'O').upper() in ('S', 'SUSPENDED', 'CLOSED'):
                        continue
                    label = str(market.get('description') or '').lower()
                    if label.startswith('moneyline'):
                        kind = 'h2h'
                    elif 'spread' in label and 'team' not in label:
                        kind = 'spreads'
                    elif label.startswith('total') and 'team' not in label and ' - ' not in label:
                        kind = 'totals'
                    else:
                        continue
                    for outcome in market.get('outcomes') or []:
                        if str(outcome.get('status') or 'O').upper() in ('S', 'SUSPENDED', 'CLOSED'):
                            continue
                        side = {'H': 'home', 'A': 'away', 'O': 'Over', 'U': 'Under'}.get(str(outcome.get('type') or ''))
                        price = outcome.get('price') or {}
                        row = _game_row(
                            'bovada', 'bovada-public', str(event.get('id')), kickoff, away, home, kind, side,
                            price_history._number(price.get('handicap')),
                            price_history._number(price.get('decimal')), now,
                        )
                        if row:
                            rows.append(row)
    return select_game_pairs(rows)


def parse_kambi_games(payload, now=None):
    """Full-game moneyline, spread and total prices from one BetRivers (Kambi) event page."""
    now = _now(now)
    rows = []
    events = {
        event.get('id'): event
        for event in (payload or {}).get('events') or []
        if isinstance(event, dict)
    }
    for offer in (payload or {}).get('betOffers') or []:
        if not isinstance(offer, dict):
            continue
        label = (offer.get('criterion') or {}).get('englishLabel') or ''
        kind = {
            'Moneyline - Including Overtime': 'h2h',
            'Point Spread - Including Overtime': 'spreads',
            'Total Points - Including Overtime': 'totals',
        }.get(label)
        event = events.get(offer.get('eventId')) or {}
        if kind is None or not event or event.get('state') not in (None, 'NOT_STARTED'):
            continue
        for outcome in offer.get('outcomes') or []:
            if str(outcome.get('status') or 'OPEN').upper() in ('SUSPENDED', 'CLOSED', 'REMOVED'):
                continue
            kind_of = str(outcome.get('type') or '')
            if kind in ('h2h', 'spreads'):
                # OT_ONE is the home team on Kambi's US feed; check by name too.
                who = team_abbr(outcome.get('participant') or '')
                if who and who == team_abbr(event.get('homeName')):
                    side = 'home'
                elif who and who == team_abbr(event.get('awayName')):
                    side = 'away'
                else:
                    continue
            else:
                side = {'OT_OVER': 'Over', 'OT_UNDER': 'Under'}.get(kind_of)
            decimal = _kambi_number(outcome.get('odds'))
            line = _kambi_number(outcome.get('line')) if outcome.get('line') is not None else None
            row = _game_row(
                'betrivers', 'betrivers-public', str(event.get('id')), event.get('start'),
                event.get('awayName'), event.get('homeName'), kind, side, line, decimal, now,
            )
            if row:
                rows.append(row)
    return select_game_pairs(rows)


def parse_fanduel_games(payload, now=None):
    """Full-game moneyline, spread and total prices from the FanDuel NFL list page."""
    now = _now(now)
    attachments = (payload or {}).get('attachments') or {}
    events = attachments.get('events') or {}
    rows = []
    for market in (attachments.get('markets') or {}).values():
        if not isinstance(market, dict):
            continue
        kind = {
            'MONEY_LINE': 'h2h',
            'MATCH_HANDICAP_(2-WAY)': 'spreads',
            'TOTAL_POINTS_(OVER/UNDER)': 'totals',
        }.get(str(market.get('marketType') or ''))
        event = events.get(str(market.get('eventId'))) or {}
        if kind is None or not event or event.get('inPlay') is True:
            continue
        if str(market.get('marketStatus') or 'OPEN').upper() not in ('OPEN',):
            continue
        away, home = _split_matchup(event.get('name'))
        for runner in market.get('runners') or []:
            if str(runner.get('runnerStatus') or 'ACTIVE').upper() in ('SUSPENDED', 'CLOSED', 'REMOVED'):
                continue
            side = {'HOME': 'home', 'AWAY': 'away', 'OVER': 'Over', 'UNDER': 'Under'}.get(
                str((runner.get('result') or {}).get('type') or '').upper())
            odds = ((runner.get('winRunnerOdds') or {}).get('trueOdds') or {}).get('decimalOdds') or {}
            decimal = price_history._number(odds.get('decimalOdds'))
            if decimal is None or decimal <= 1:
                american = ((runner.get('winRunnerOdds') or {}).get('americanDisplayOdds') or {}).get('americanOdds')
                decimal = price_history.decimal_from_american(american)
            row = _game_row(
                'fanduel', 'fanduel-public', str(market.get('eventId')), event.get('openDate'),
                away, home, kind, side, price_history._number(runner.get('handicap')), decimal, now,
            )
            if row:
                rows.append(row)
    return select_game_pairs(rows)


# ------------------------------------------------------------ Pinnacle

# Pinnacle's own site reads this logged-out guest API. The key is published in
# the site's public config and is re-read on every run; it is not an account
# key and is never written. Passing brandId=0 makes the API answer 403 or an
# empty 204, which is why the earlier probe failed since mid-November.
PINNACLE_CONFIG = 'https://www.pinnacle.com/config/app.json'
PINNACLE_GUEST = 'https://guest.api.arcadia.pinnacle.com'
PINNACLE_NFL_LEAGUE = 889
PINNACLE_PROP_UNITS = {
    'Passing Yards': 'player_pass_yds',
    'Rushing Yards': 'player_rush_yds',
    'Receiving Yards': 'player_reception_yds',
    'Receptions': 'player_receptions',
    'Rush Attempts': 'player_rush_attempts',
    'Pass Attempts': 'player_pass_attempts',
    'Pass Completions': 'player_pass_completions',
    'Touchdown Passes': 'player_pass_tds',
    'Field Goals': 'player_field_goals',
}


def _american_to_decimal(value):
    number = price_history._number(value)
    if number is None or -100 < number < 100:
        return None
    return round(1 + number / 100, 6) if number > 0 else round(1 + 100 / -number, 6)


def pinnacle_access(fetch):
    """(guest root, version, key) from Pinnacle's public config, or None."""
    config = fetch(PINNACLE_CONFIG, price_history._headers())
    if config.status != 200:
        return None, f'HTTP {config.status or "none"}'
    haywire = (((_json(config.body) or {}).get('api') or {}).get('haywire') or {})
    key = haywire.get('apiKey')
    routes = haywire.get('routes') or {}
    guest = ((routes.get('nolicense') or {}).get('guestRoot')) or PINNACLE_GUEST
    if not key:
        return None, 'the public page had no logged-out feed'
    return (str(guest).rstrip('/'), haywire.get('apiVersion') or '0.1', key), ''


def parse_pinnacle(matchups, markets, now=None):
    """Full-game lines and player props from Pinnacle's guest matchups and straight markets.

    Prices are American. Every posted full-game line is kept (main and
    alternate), and each player prop's posted line. A one-sided price is dropped.
    """
    now = _now(now)
    games = {}
    props = {}
    for row in matchups or []:
        if not isinstance(row, dict) or row.get('isLive'):
            continue
        if row.get('type') == 'matchup' and not row.get('parentId') and str(row.get('units') or 'Regular') == 'Regular':
            sides = {p.get('alignment'): p.get('name') for p in row.get('participants') or []}
            if sides.get('home') and sides.get('away'):
                games[row.get('id')] = {'away': sides['away'], 'home': sides['home'], 'kickoff': row.get('startTime')}
    for row in matchups or []:
        if not isinstance(row, dict) or row.get('type') != 'special':
            continue
        special = row.get('special') or {}
        if special.get('category') != 'Player Props':
            continue
        kind = PINNACLE_PROP_UNITS.get(str(row.get('units') or ''))
        description = str(special.get('description') or '')
        found = re.match(r'^(.*?)\s+Total\s+', description)
        parent = games.get(row.get('parentId')) or games.get((row.get('parent') or {}).get('id'))
        if not kind or not found or not parent:
            if parent and not kind:
                _note_unmapped('pinnacle', row.get('units'))
            continue
        names = {p.get('id'): p.get('name') for p in row.get('participants') or []}
        props[row.get('id')] = {'kind': kind, 'player': found.group(1).strip(), 'names': names, **parent}
    rows = []
    for market in markets or []:
        if not isinstance(market, dict) or market.get('period') != 0:
            continue
        if str(market.get('status') or 'open') != 'open':
            continue
        matchup = market.get('matchupId')
        kind = str(market.get('type') or '')
        if matchup in games and kind in ('moneyline', 'spread', 'total'):
            game = games[matchup]
            coach = {'moneyline': 'h2h', 'spread': 'spreads', 'total': 'totals'}[kind]
            for price in market.get('prices') or []:
                side = {'home': 'home', 'away': 'away', 'over': 'Over', 'under': 'Under'}.get(str(price.get('designation') or ''))
                row = _game_row(
                    'pinnacle', 'pinnacle-public', str(matchup), game['kickoff'], game['away'], game['home'],
                    coach, side, price_history._number(price.get('points')),
                    _american_to_decimal(price.get('price')), now,
                )
                if row:
                    rows.append(row)
        elif matchup in props and kind == 'total':
            prop = props[matchup]
            for price in market.get('prices') or []:
                side = prop['names'].get(price.get('participantId'))
                if side not in ('Over', 'Under'):
                    continue
                row = _row(
                    'pinnacle', 'pinnacle-public', str(matchup), prop['kickoff'], team_abbr(prop['away']),
                    team_abbr(prop['home']), prop['kind'], side, prop['player'],
                    price_history._number(price.get('points')), _american_to_decimal(price.get('price')), now,
                )
                if row and row['line'] is not None and row['away'] and row['home']:
                    rows.append(row)
    return select_game_pairs(rows) + select_main_lines([row for row in rows if row['market'].startswith('player_')])


def collect_pinnacle(fetch, windows, now, hours):
    """Logged-out Pinnacle NFL game lines and player props. Two requests after the config."""
    access, detail = pinnacle_access(fetch)
    if access is None:
        return 'unavailable', [], detail
    guest, version, key = access
    headers = price_history._headers({'X-API-Key': key, 'Referer': 'https://www.pinnacle.com/'})
    # The key stays in these requests. It is not returned and not written.
    matchups = fetch(f'{guest}/{version}/leagues/{PINNACLE_NFL_LEAGUE}/matchups', headers)
    markets = fetch(f'{guest}/{version}/leagues/{PINNACLE_NFL_LEAGUE}/markets/straight', headers)
    if matchups.status != 200 or markets.status != 200:
        return 'unavailable', [], f'HTTP {matchups.status if matchups.status != 200 else markets.status or "none"}'
    rows = [
        row for row in parse_pinnacle(_json(matchups.body), _json(markets.body), now)
        if event_wanted(row.get('kickoff'), windows, now, hours)
    ]
    if not rows:
        return 'unavailable', [], 'the public response had no prices in the capture window'
    games = len({(row['away'], row['home']) for row in rows})
    return 'ok', rows, f'{len(rows)} prices across {games} games'


def collect_books(fetch, pause, windows, now, hours=26):
    jobs = (
        ('bovada-public', lambda: collect_bovada(fetch, windows, now, hours)),
        ('betrivers-public', lambda: collect_betrivers(fetch, pause, windows, now, hours)),
        ('fanduel-public', lambda: collect_fanduel(fetch, pause, windows, now, hours)),
        ('pinnacle-public', lambda: collect_pinnacle(fetch, windows, now, hours)),
    )
    found = []
    for index, (source, reader) in enumerate(jobs):
        if index:
            pause(price_history.PAUSE_SECONDS)
        try:
            status, rows, detail = reader()
        except Exception:
            status, rows, detail = 'unavailable', [], 'the public page could not be read'
        found.append((source, status, rows, detail))
    return found


def apply_collection(history, private, found, roster, schedule):
    """Prices go to the private history. The public file keeps the status only."""
    added = 0
    for source, status, rows, detail in found:
        target = private if private is not None else history
        if status != 'ok':
            price_history.record_source(history, source, 'unavailable', detail or 'unavailable')
            if private is not None:
                price_history.record_source(private, source, 'unavailable', detail or 'unavailable')
            continue
        tagged = attach_identity(rows, roster, schedule)
        count = price_history.add_observations(target, tagged)
        added += count
        matched = sum(1 for row in tagged if row.get('playerId'))
        text = f'{count} new prices, {matched} with a player id'
        state = 'ok' if count or tagged else 'unavailable'
        if not tagged:
            text = 'the public page had no prices'
        price_history.record_source(history, source, state, text)
        if private is not None and private is not history:
            price_history.record_source(private, source, state, text)
    return added


def coverage_document(history, consensus=None):
    consensus = consensus or consensus_adoption({2025: None, 2026: None})
    books = {}
    markets = {}
    games = set()
    matched, unmatched = set(), set()
    for row in history.get('observations') or []:
        if not str(row.get('market') or '').startswith('player_'):
            continue
        book = books.setdefault(row['book'], {
            'book': row['book'], 'status': 'ok', 'prices': 0, 'closes': 0,
            'matchedPlayers': 0, 'unmatchedPlayers': 0,
        })
        book['prices'] += 1
        market = markets.setdefault(row['market'], {'market': row['market'], 'prices': 0, 'closes': 0})
        market['prices'] += 1
        games.add(row.get('eventId'))
        if row.get('playerId'):
            matched.add((row['book'], row['playerId']))
        elif row.get('player'):
            unmatched.add((row['book'], row['player']))
    for row in history.get('closes') or []:
        if not str(row.get('market') or '').startswith('player_'):
            continue
        if row['book'] in books:
            books[row['book']]['closes'] += 1
        if row['market'] in markets:
            markets[row['market']]['closes'] += 1
    for book, people in _people_by_book(matched, unmatched):
        if book in books:
            books[book]['matchedPlayers'] = people[0]
            books[book]['unmatchedPlayers'] = people[1]
    for source in history.get('sources') or []:
        name = str(source.get('source') or '')
        book = name.replace('-public', '')
        if source.get('status') == 'unavailable':
            books.setdefault(book, {
                'book': book, 'status': 'unavailable', 'prices': 0, 'closes': 0,
                'matchedPlayers': 0, 'unmatchedPlayers': 0, 'detail': source.get('detail') or 'unavailable',
            })
    return {
        'schema': 'coach-book-price-coverage-v1',
        'updatedAt': history.get('updatedAt'),
        'store': (
            'Normalized prices are in the gitignored file backend/data/book-props.json, '
            'kept between runs by the GitHub Actions cache. The Worker durable object '
            'keeps the latest snapshot when BOOK_PROPS_INGEST_SECRET is set. '
            'Raw book payloads are not stored. This public file has counts only.'
        ),
        'consensusAdopted': bool(consensus.get('adopted')),
        'consensusReason': consensus.get('detail') or 'unavailable',
        'games': len([game for game in games if game]),
        'prices': sum(book['prices'] for book in books.values()),
        'closes': sum(book['closes'] for book in books.values()),
        'books': sorted(books.values(), key=lambda row: row['book']),
        'markets': markets,
        'unmappedMarketLabels': [
            {'label': label, 'count': count}
            for label, count in sorted(UNMAPPED_LABELS.items(), key=lambda item: -item[1])[:150]
        ],
        'notice': (
            'A price that is not in the private store is unavailable. '
            'The no-vig consensus is not on the card. This is a comparison, not a pick.'
        ),
    }


def _people_by_book(matched, unmatched):
    books = {}
    for book, _player in matched:
        books.setdefault(book, [set(), set()])[0].add(_player)
    for book, player in unmatched:
        books.setdefault(book, [set(), set()])[1].add(player)
    for book, (yes, no) in books.items():
        yield book, (len(yes), len(no))


def load_roster_file(path):
    file = Path(path)
    if not file.exists():
        return {}
    payload = json.loads(file.read_text())
    rows = payload.get('rows') if isinstance(payload, dict) else payload
    return build_roster(rows)


def ensure_schedule(path, fetch):
    file = Path(path)
    if file.exists() and file.stat().st_size > 1000:
        return load_schedule_text(file.read_text())
    result = fetch(SCHEDULE_URL, price_history._headers())
    if result.status != 200 or not result.body or 'game_id' not in result.body[:200]:
        return []
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(result.body)
    return load_schedule_text(result.body)


def latest_snapshot(history):
    """The newest timestamp for each book. Older rows stay in the private file."""
    newest = {}
    for row in history.get('observations') or []:
        if not str(row.get('market') or '').startswith('player_'):
            continue
        newest[row['book']] = max(newest.get(row['book']) or '', row['at'])
    rows = [
        row for row in history.get('observations') or []
        if str(row.get('market') or '').startswith('player_') and row['at'] == newest.get(row['book'])
    ]
    return {
        'schema': 'coach-book-prices-v1',
        'updatedAt': history.get('updatedAt'),
        'observations': rows,
        'notice': 'Logged-out prices. A missing price is unavailable. This is a comparison, not a pick.',
    }


def _read_store(target):
    try:
        request = urllib.request.Request(target, headers={'User-Agent': price_history.USER_AGENT, 'Accept': 'application/json'})
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.loads(response.read().decode('utf-8'))
    except Exception:
        return None
    return body if isinstance(body, dict) and isinstance(body.get('observations'), list) else None


def push_latest(history, url, secret, fetch):
    if not url or not secret:
        return False
    target = url.rstrip('/')
    if not target.endswith('/v1/book-prices'):
        target = target + '/v1/book-prices'
    snapshot = latest_snapshot(history)
    current = _read_store(target)
    if current is not None:
        # Keep prices other collectors saved (the Worker cron, the home computer).
        import home_collector
        merged = home_collector.merge_store(current, snapshot['observations'], _now())
        snapshot = {**snapshot, 'observations': merged['observations']}
    payload = json.dumps(snapshot).encode()
    request = urllib.request.Request(
        target,
        data=payload,
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {secret}',
            'User-Agent': price_history.USER_AGENT,
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return 200 <= response.status < 300
    except Exception:
        return False
