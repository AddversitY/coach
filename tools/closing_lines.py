"""Keep assets/closing-lines.json current, one source labeled per close.

The file holds the official closing lines and prices nflverse publishes for
every completed regular-season game since 2015 (CC BY 4.0). Nothing wrote it
after it was first saved on Nov 21, so every later week stayed blank. The
price-history workflow now runs this script before the accuracy scorecard.

`games` is nflverse only. A completed game of the current season that nflverse
has no price for, on a market, gets a labeled stand-in in `fallbackCloses`:
Coach's own saved book prices (assets/price-history.json), used only when the
last one was saved within MAX_SAVED_CLOSE_MINUTES of kickoff
(`closeSource: saved-pre-kickoff-snapshot`). A market with neither stays
unavailable. A price is never made up.

The file is rewritten only when a game or a stand-in changed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import accuracy_scorecard as scorecard

SCHEMA = 'coach-closing-lines-v1'
FIRST_SEASON = 2015
SOURCE_URL = scorecard.SCHEDULE_URL
NOTE = (
    'Regular-season games from 2015 through the latest scored game in the nflverse file. '
    'spreadLine is the home margin the close expected. There is no opening line in this file. '
    '`games` is nflverse only. `fallbackCloses` lists the markets of completed games that '
    "nflverse has no price for, taken from Coach's own saved pre-kickoff book prices and "
    'labeled closeSource: saved-pre-kickoff-snapshot. `coverage` counts both by week.'
)


def _number(value):
    if value is None or str(value).strip() == '':
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _whole(value):
    number = _number(value)
    if number is None or abs(number - round(number)) > 1e-9:
        return None
    return int(round(number))


def official_games(csv_text, first_season=FIRST_SEASON):
    """Completed regular-season games that have a close, in the file's row shape."""
    games = []
    for row in csv.DictReader(io.StringIO(csv_text)):
        if row.get('game_type') != 'REG':
            continue
        season = _whole(row.get('season'))
        week = _whole(row.get('week'))
        home_score = _whole(row.get('home_score'))
        away_score = _whole(row.get('away_score'))
        spread = _number(row.get('spread_line'))
        total = _number(row.get('total_line'))
        if None in (season, week, home_score, away_score, spread, total):
            continue
        if season < first_season:
            continue
        games.append({
            'season': season,
            'week': week,
            'home': row['home_team'],
            'away': row['away_team'],
            'homeScore': home_score,
            'awayScore': away_score,
            'spreadLine': spread,
            'totalLine': total,
            'divisional': row.get('div_game') == '1',
            'roof': row.get('roof') or None,
            'temp': _number(row.get('temp')),
            'wind': _number(row.get('wind')),
            'homeRest': _number(row.get('home_rest')),
            'awayRest': _number(row.get('away_rest')),
            'homeSpreadOdds': _number(row.get('home_spread_odds')),
            'awaySpreadOdds': _number(row.get('away_spread_odds')),
            'overOdds': _number(row.get('over_odds')),
            'underOdds': _number(row.get('under_odds')),
            'homeMoneyline': _number(row.get('home_moneyline')),
            'awayMoneyline': _number(row.get('away_moneyline')),
        })
    return games


def _fallback_key(row):
    return (row['season'], row['week'], row['away'], row['home'], row['market'])


def coverage(games, schedule, season, fallbacks):
    """Per week of [season]: completed games and where each market's close came from."""
    verified = scorecard.official_markets({'games': games}, season)
    saved = {}
    for row in fallbacks:
        if row['season'] == season:
            saved[row['week']] = saved.get(row['week'], 0) + 1
    completed = {}
    for game in schedule:
        if game['season'] == season and game['home_score'] is not None and game['away_score'] is not None:
            completed[game['week']] = completed.get(game['week'], 0) + 1
    official = {}
    for (_season, week, _away, _home), found in verified.items():
        official[week] = official.get(week, 0) + len(found['markets'])
    weeks = []
    for week in sorted(completed):
        total = completed[week] * 3
        weeks.append({
            'week': week,
            'completedGames': completed[week],
            'marketsFromNflverse': official.get(week, 0),
            'marketsFromSavedSnapshots': saved.get(week, 0),
            'marketsUnavailable': max(0, total - official.get(week, 0) - saved.get(week, 0)),
        })
    return {'season': season, 'weeks': weeks}


def build_document(csv_text, history, previous=None, now=None, sha=None):
    now = now or datetime.now(timezone.utc)
    games = official_games(csv_text)
    schedule = scorecard.schedule_from_csv(csv_text)
    scored = [game['season'] for game in schedule if game['home_score'] is not None]
    season = max(scored) if scored else None
    fresh = []
    if season is not None:
        fresh = scorecard.fallback_closes(
            (history or {}).get('closes') or [],
            schedule,
            season,
            official={'games': games},
            now=now,
        )
    covered = set()
    for key, found in scorecard.official_markets({'games': games}, season).items():
        for market in found['markets']:
            covered.add((key[0], key[1], key[2], key[3], market))
    merged = {}
    # A stand-in stored earlier stays after its saved prices age out, until
    # nflverse publishes the real close for that market.
    for row in (previous or {}).get('fallbackCloses') or []:
        try:
            key = _fallback_key(row)
        except KeyError:
            continue
        if key not in covered:
            merged[key] = row
    for row in fresh:
        key = _fallback_key(row)
        if key not in covered:
            merged[key] = row
    fallbacks = [merged[key] for key in sorted(merged, key=lambda item: (item[0], item[1], item[2], item[3], item[4]))]
    return {
        'schema': SCHEMA,
        'license': 'CC BY 4.0',
        'licenseUrl': 'https://creativecommons.org/licenses/by/4.0/',
        'source': 'nflverse schedules games.csv',
        'sourceUrl': SOURCE_URL,
        'sourceSha256': sha,
        'note': NOTE,
        'coverage': coverage(games, schedule, season, fallbacks) if season is not None else None,
        'fallbackCloses': fallbacks,
        'games': games,
    }


def _same(left, right):
    def strip(document):
        return {key: value for key, value in (document or {}).items() if key != 'sourceSha256'}
    return strip(left) == strip(right)


def refresh(csv_text, history_path, output_path, now=None):
    """Write the file when something changed. Returns (changed, document)."""
    path = Path(output_path)
    previous = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else None
    history = json.loads(Path(history_path).read_text()) if history_path and Path(history_path).exists() else {}
    sha = hashlib.sha256(csv_text.encode('utf-8')).hexdigest()
    document = build_document(csv_text, history, previous=previous, now=now, sha=sha)
    if previous is not None and _same(previous, document):
        return False, previous
    path.write_text(json.dumps(document, separators=(',', ':')) + '\n', encoding='utf-8')
    return True, document


def fetch_csv(url=SOURCE_URL, timeout=60):
    request = urllib.request.Request(url, headers={'User-Agent': 'CoachResearch/1.0'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode('utf-8', 'replace')


def main(argv=None):
    parser = argparse.ArgumentParser(description='Refresh assets/closing-lines.json from nflverse.')
    parser.add_argument('--history', default='assets/price-history.json')
    parser.add_argument('--output', default='assets/closing-lines.json')
    parser.add_argument('--source', help='A local games.csv instead of the download.')
    args = parser.parse_args(argv)
    try:
        text = Path(args.source).read_text(encoding='utf-8') if args.source else fetch_csv()
    except Exception as error:  # The old file stays.
        print(f'Closing lines not refreshed: {error}')
        return 1
    if 'game_id' not in text.split('\n', 1)[0]:
        print('Closing lines not refreshed: the schedule file looked wrong.')
        return 1
    changed, document = refresh(text, args.history, args.output)
    weeks = (document.get('coverage') or {}).get('weeks') or []
    print(('Updated' if changed else 'Unchanged') + f': {len(document["games"])} games, '
          f'{len(document["fallbackCloses"])} saved-snapshot stand-ins, {len(weeks)} weeks counted.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
