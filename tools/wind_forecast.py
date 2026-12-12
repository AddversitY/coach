"""Does a pre-kickoff forecast explain closing-line misses?

The weather is the Open-Meteo previous-day forecast for the kickoff hour:
the model run from about a day earlier, not the archive and not the wind
recorded after the game. A dome stays out. The served chance changes only
when that forecast beats the closing line on Brier score and log loss in
both 2025 and 2026. Otherwise it is context.

Closing lines for totals come from the free nflverse schedule. Passing-yard
closes come from the saved samples that actually have a line. Field-goal
closes are unavailable until a book posts them.
"""

import csv
import json
import math
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'model'))
from weather import EASTERN, STADIUMS, open_roof  # noqa: E402

SCHEMA = 'coach-wind-forecast-v1'
FORECAST = 'https://previous-runs-api.open-meteo.com/v1/forecast'
FIELDS = {
    'wind': 'wind_speed_10m_previous_day1',
    'temp': 'temperature_2m_previous_day1',
    'rain': 'rain_previous_day1',
    'snow': 'snowfall_previous_day1',
    'precip': 'precipitation_previous_day1',
}
WINDOW_HOURS = 4
MIN_TRAIN = 30
MIN_TEST = 30
USER_AGENT = 'Coach/1.0 (https://github.com/AddversitY/coach)'


def _clip(chance):
    return min(0.99, max(0.01, chance))


def _sigmoid(value):
    if value > 30:
        return 1.0
    if value < -30:
        return 0.0
    return 1 / (1 + math.exp(-value))


def fit_logistic(rows, min_train=MIN_TRAIN):
    """P(over) = sigmoid(a + b * wind). None when the fit is too small."""
    usable = [row for row in rows if row.get('wind') is not None and row.get('over') is not None]
    if len(usable) < min_train:
        return None
    a = b = 0.0
    for _ in range(25):
        g0 = g1 = h00 = h01 = h11 = 0.0
        for row in usable:
            wind = row['wind']
            chance = _sigmoid(a + b * wind)
            weight = chance * (1 - chance)
            error = chance - row['over']
            g0 += error
            g1 += error * wind
            h00 += weight
            h01 += weight * wind
            h11 += weight * wind * wind
        det = h00 * h11 - h01 * h01
        if abs(det) < 1e-12:
            break
        da = (h11 * g0 - h01 * g1) / det
        db = (h00 * g1 - h01 * g0) / det
        a -= da
        b -= db
        if abs(da) + abs(db) < 1e-8:
            break
    return a, b


def _logloss(pairs):
    total = 0.0
    for over, chance in pairs:
        chance = _clip(chance)
        total += -(over * math.log(chance) + (1 - over) * math.log(1 - chance))
    return total / len(pairs)


def _brier(pairs):
    return sum((chance - over) ** 2 for over, chance in pairs) / len(pairs)


def score_pairs(pairs, min_test=MIN_TEST):
    if not pairs:
        return {'n': 0, 'brierForecast': None, 'brierClose': None, 'logLossForecast': None, 'logLossClose': None, 'beatsClose': False}
    forecast = [(over, chance) for over, chance in pairs]
    close = [(over, 0.5) for over, _ in pairs]
    brier_f, brier_c = _brier(forecast), _brier(close)
    loss_f, loss_c = _logloss(forecast), _logloss(close)
    return {
        'n': len(pairs),
        'brierForecast': round(brier_f, 4),
        'brierClose': round(brier_c, 4),
        'logLossForecast': round(loss_f, 4),
        'logLossClose': round(loss_c, 4),
        'beatsClose': len(pairs) >= min_test and brier_f < brier_c and loss_f < loss_c,
    }


def walk_forward(rows, seasons=(2025, 2026), min_train=MIN_TRAIN, min_test=MIN_TEST):
    """Week by week. Training uses only earlier weeks. The close is a 50% chance."""
    rows = [row for row in rows if row.get('wind') is not None and row.get('over') is not None]
    rows.sort(key=lambda row: (row['season'], row['week']))
    scored = {season: [] for season in seasons}
    weeks = sorted({(row['season'], row['week']) for row in rows if row['season'] in seasons})
    for season, week in weeks:
        train = [row for row in rows if (row['season'], row['week']) < (season, week)]
        fit = fit_logistic(train, min_train=min_train)
        if not fit:
            continue
        a, b = fit
        for row in rows:
            if row['season'] != season or row['week'] != week:
                continue
            scored[season].append((row['over'], _clip(_sigmoid(a + b * row['wind']))))
    return {str(season): score_pairs(scored[season], min_test=min_test) for season in seasons}


def passes(results):
    return all((results.get(str(season)) or {}).get('beatsClose') for season in (2025, 2026))


def forecast_context(wind, temp, rain, roof=None):
    """One sentence. A missing number stays unavailable. A dome stays out."""
    if str(roof or '').strip().lower() in {'dome', 'closed'}:
        return None
    if wind is None and temp is None and rain is None:
        return None

    def show(value):
        number = float(value)
        return str(int(number)) if number == int(number) else f'{number:.1f}'

    parts = [
        'wind unavailable' if wind is None else f'{show(wind)} mph wind',
        'temperature unavailable' if temp is None else f'{show(temp)} F',
        'rain unavailable' if rain is None else f'{show(rain)} mm rain',
    ]
    return (
        'Forecast context: ' + ', '.join(parts) + ' at kickoff. '
        'Passing, kicking, and the game total are being read against that forecast. '
        'This is a comparison, not a pick. The chance is not changed.'
    )


def _hour(gametime):
    text = str(gametime or '')
    if len(text) < 2 or not text[:2].isdigit():
        return None
    hour = int(text[:2])
    if hour > 23:
        return None
    return hour


def _fetch(lat, lon, start, end, cache):
    key = f'previous-day-v2_{lat:.4f}_{lon:.4f}_{start}_{end}.json'
    path = cache / key
    if path.exists():
        return json.loads(path.read_text())
    query = urllib.parse.urlencode({
        'latitude': lat, 'longitude': lon, 'start_date': start, 'end_date': end,
        'hourly': ','.join(FIELDS.values()), 'precipitation_unit': 'mm',
        'temperature_unit': 'fahrenheit', 'wind_speed_unit': 'mph', 'timezone': EASTERN.key,
    })
    request = urllib.request.Request(f'{FORECAST}?{query}', headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=40) as response:
        payload = json.loads(response.read().decode())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload))
    time.sleep(0.25)
    return payload


def _index(payload):
    hourly = (payload or {}).get('hourly') or {}
    times = hourly.get('time') or []
    indexed = {}
    for i, stamp in enumerate(times):
        def cell(key):
            values = hourly.get(key) or []
            if i >= len(values) or values[i] is None:
                return None
            try:
                value = float(values[i])
            except (ValueError, TypeError):
                return None
            return value if math.isfinite(value) else None
        indexed[stamp] = {name: cell(key) for name, key in FIELDS.items()}
    return indexed


def kickoff_forecast(indexed, day, hour, *, require_wind=True):
    """Kickoff mph and F, then rain/precipitation (mm) and snowfall (cm) over four hours."""
    if hour is None or not day:
        return None
    stamp = f'{day}T{hour:02d}:00'
    reading = indexed.get(stamp)
    if not reading or (require_wind and reading.get('wind') is None):
        return None
    start = datetime.fromisoformat(stamp)
    window = [indexed.get((start + timedelta(hours=i)).isoformat(timespec='minutes'))
              for i in range(WINDOW_HOURS)]

    def total(name):
        values = [row.get(name) for row in window if row]
        return None if None in values else round(sum(values), 2)

    return {
        'wind': reading.get('wind'), 'temp': reading.get('temp'),
        'rain': total('rain'), 'snow': total('snow'), 'precip': total('precip'),
        'source': 'open-meteo-previous-day',
        'forecastHour': start.replace(tzinfo=EASTERN).isoformat(timespec='minutes'),
        'leadHours': 24,
        'windowHours': sum(row is not None for row in window),
    }


def load_forecasts(games, cache, *, fetch=True):
    """Group regular-season games by venue. Never fall back to observed weather."""
    groups = {}
    today = datetime.now(EASTERN).date()
    for game in games:
        point = STADIUMS.get(game.get('stadium'))
        hour = _hour(game.get('gametime'))
        day = game.get('date')
        if not open_roof(game.get('roof')) or not point or not day or day > today or hour is None:
            continue
        groups.setdefault(point, []).append((game['game_id'], day, hour))

    def pull(point, start, end):
        if not fetch or start > end:
            return {}
        try:
            return _index(_fetch(*point, start.isoformat(), end.isoformat(), Path(cache)))
        except (OSError, ValueError):
            return {}

    forecasts = {}
    failed = 0
    for point, rows in groups.items():
        start = min(day for _, day, _ in rows)
        end = max(day + timedelta(days=(hour + WINDOW_HOURS - 1) // 24) for _, day, hour in rows)
        # Keep today's request separate so an outage cannot discard history.
        indexed = pull(point, start, min(end, today - timedelta(days=1)))
        if end >= today:
            indexed.update(pull(point, today, today))
        if not indexed and fetch:
            failed += 1
        for game_id, day, hour in rows:
            reading = kickoff_forecast(indexed, day, hour, require_wind=False)
            if not reading:
                continue
            # A partial sum cannot stand in for a full game window.
            if reading['windowHours'] < WINDOW_HOURS:
                reading['rain'] = reading['snow'] = reading['precip'] = None
            if any(reading[name] is not None for name in FIELDS):
                forecasts[game_id] = reading
    return forecasts, failed


def count_weather(bucket, forecast, neutral):
    variables = bucket.setdefault('weatherByVariable', {})
    for name in FIELDS:
        counts = variables.setdefault(name, {'available': 0, 'unavailable': 0, 'neutral': 0})
        status = 'available' if forecast.get(name) is not None else 'unavailable'
        counts['neutral' if neutral else status] += 1


def total_rows(schedule_rows, forecasts):
    """Outdoor games with a closing total and a previous-day forecast."""
    out = []
    for row in schedule_rows:
        if row.get('game_type') != 'REG' or not open_roof(row.get('roof')):
            continue
        try:
            season, week = int(row['season']), int(row['week'])
            home, away = float(row['home_score']), float(row['away_score'])
            line = float(row['total_line'])
        except (TypeError, ValueError, KeyError):
            continue
        if home + away == line:
            continue
        forecast = forecasts.get(row.get('game_id'))
        if not forecast or forecast.get('wind') is None:
            continue
        out.append({
            'season': season, 'week': week, 'wind': forecast['wind'],
            'over': 1 if home + away > line else 0,
        })
    return out


def _reason(totals, passing):
    if passes(totals) and passes(passing):
        return (
            'The previous-day wind forecast beat the closing line on Brier and log loss '
            'in both 2025 and 2026. It is still a comparison, not a pick, until 200 scored bets clear closing-line value.'
        )
    missing = []
    if not passes(totals):
        missing.append('totals')
    if not passes(passing):
        missing.append('passing yards')
    return (
        'The previous-day wind forecast did not beat the closing line on both Brier and log loss '
        f"in both 2025 and 2026 for {', '.join(missing)}. Field-goal closing lines are unavailable. "
        'The served chance is not changed.'
    )


def build_report(totals, passing, coverage):
    won = passes(totals) and passes(passing)
    return {
        'schema': SCHEMA,
        'affectsServedNumber': False,
        'adopted': False,
        'shownAsPick': False,
        'passesBothSeasons': won,
        'reason': _reason(totals, passing),
        'source': (
            'Open-Meteo Previous Runs API, previous_day1 at outdoor stadiums. '
            'Not the archive and not the wind recorded on game day. Open-Meteo.com.'
        ),
        'baseline': 'The closing number is scored as a 50% chance. A push is left out.',
        'totals': totals,
        'passingYards': passing,
        'fieldGoals': 'unavailable',
        'fieldGoalsNote': 'No free closing line for field goals made is in the saved samples.',
        'coverage': coverage,
        'notice': 'Context only unless the forecast beats the close on both seasons. A comparison, not a pick. The chance is not changed.',
    }


def _load_schedule(path):
    with open(path, newline='') as handle:
        return list(csv.DictReader(handle))


def _passing_rows(schedule, forecasts, raw_dir, closes_path):
    roofs = {row['game_id']: row for row in schedule}
    rows = []
    raw = Path(raw_dir) if raw_dir else None
    if raw and raw.is_dir():
        for path in sorted(raw.glob('hist_*.json')):
            try:
                data = json.loads(path.read_text()).get('data') or {}
            except (OSError, json.JSONDecodeError):
                continue
            if data.get('market') != 'player_pass_yds':
                continue
            for game in data.get('games') or []:
                game_id = game.get('game_id')
                info = roofs.get(game_id)
                forecast = forecasts.get(game_id)
                if not info or not open_roof(info.get('roof')) or not forecast or forecast.get('wind') is None:
                    continue
                try:
                    actual, line = float(game['actual']), float(game['line'])
                    season, week = int(info['season']), int(info['week'])
                except (TypeError, ValueError, KeyError):
                    continue
                if actual == line:
                    continue
                rows.append({'season': season, 'week': week, 'wind': forecast['wind'], 'over': 1 if actual > line else 0})
    if closes_path and Path(closes_path).exists():
        document = json.loads(Path(closes_path).read_text())
        by_teams = {}
        for row in schedule:
            by_teams.setdefault((row.get('season'), row.get('week'), row.get('home_team'), row.get('away_team')), row)
        for row in document.get('rows') or []:
            if row.get('metric') != 'passing_yards':
                continue
            match = None
            for home_away in ((row.get('team'), row.get('opponent')), (row.get('opponent'), row.get('team'))):
                match = by_teams.get((str(row.get('season')), str(row.get('week')), home_away[0], home_away[1]))
                if match:
                    break
            if not match or not open_roof(match.get('roof')):
                continue
            forecast = forecasts.get(match.get('game_id'))
            if not forecast or forecast.get('wind') is None:
                continue
            try:
                actual, line = float(row['actual']), float(row['line'])
            except (TypeError, ValueError, KeyError):
                continue
            if actual == line:
                continue
            rows.append({
                'season': int(row['season']), 'week': int(row['week']),
                'wind': forecast['wind'], 'over': 1 if actual > line else 0,
            })
    return rows


def measure(schedule_path, cache, raw_dir=None, closes_path=None, fetch=True):
    schedule = _load_schedule(schedule_path)
    games = []
    today = datetime.now(EASTERN).date()
    for row in schedule:
        if row.get('game_type') != 'REG' or row.get('season') not in {'2024', '2025', '2026'}:
            continue
        try:
            day = date.fromisoformat(row.get('gameday') or '')
        except ValueError:
            day = None
        if day and day > today:
            continue
        games.append({**row, 'date': day})
    forecasts, failed = load_forecasts(games, cache, fetch=fetch)
    seasons = {}
    for game in games:
        bucket = seasons.setdefault(game['season'], {'games': 0})
        bucket['games'] += 1
        neutral = str(game.get('roof') or '').strip().lower() in {'closed', 'dome'}
        count_weather(bucket, forecasts.get(game['game_id'], {}), neutral)
    totals = walk_forward(total_rows(schedule, forecasts))
    passing = walk_forward(_passing_rows(schedule, forecasts, raw_dir, closes_path))
    outdoor = [row for row in games if row['season'] in {'2025', '2026'} and open_roof(row.get('roof'))
               and row.get('total_line') and row.get('home_score')]
    coverage = {
        'outdoorGamesWithAClosingTotal': len(outdoor),
        'gamesWithAPreviousDayForecast': len(forecasts),
        'stadiumsSkipped': failed,
        'bySeason': seasons,
    }
    report = build_report(totals, passing, coverage)
    report['forecastUnits'] = {'wind': 'mph', 'temp': 'F', 'rain': 'mm', 'snow': 'cm', 'precip': 'mm'}
    unavailable = dict.fromkeys(FIELDS)
    unavailable.update(source='unavailable', forecastHour=None, leadHours=None, windowHours=None)
    report['forecasts'] = {
        game['game_id']: forecasts.get(game['game_id'], unavailable)
        for game in games if open_roof(game.get('roof'))
    }
    return report


def main():
    root = Path(__file__).resolve().parents[1]
    schedule = root / 'model' / '.cache' / 'games.csv'
    if not schedule.exists():
        schedule.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(
            'https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv',
            schedule,
        )
    raw = Path('/cursor/stores/store-007196c2-0690-4d6f-bc64-c5a888d555a2/endzone-raw')
    report = measure(schedule, root / 'model' / '.cache' / 'forecast-weather', raw_dir=raw, closes_path=root / 'assets' / 'prop-closes.json')
    out = root / 'assets' / 'wind-forecast.json'
    out.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'passes': report['passesBothSeasons'], 'totals': report['totals'], 'passing': report['passingYards'], 'fieldGoals': report['fieldGoals']}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
