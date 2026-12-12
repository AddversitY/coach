"""Injury, rest, and weather for every game.

These inputs are always written down. A missing piece is marked unavailable.
The uncertainty band is wider when one is missing. The wider band is shown.
It is not a fitted coefficient, and it does not by itself move the served chance.
A dome or a closed roof is neutral: no wind, temperature, or rain is invented.
"""

from __future__ import annotations

import csv
import math
from datetime import date
from pathlib import Path

from nfl_model_v2 import INJURY_TEAM_CAP, injury_points, norm_name

# The served margin already uses sigma 13. The wider band is 15 percent larger.
# That factor was set before the 2025 and 2026 scores. It is a label, not a weight.
BASE_SIGMA = 13.0
MISSING_SIGMA_FACTOR = 1.15
COMPARISON = "A comparison, not a pick."


def _finite(value) -> float | None:
    try:
        if value is None:
            return None
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def rest_days(recorded, previous_date=None, this_date=None) -> float | None:
    """Days since the previous game. A blank cell is not turned into 7."""
    number = _finite(recorded)
    if number is not None and 0 < number <= 40:
        return number
    if previous_date is None or this_date is None:
        return None
    delta = (this_date - previous_date).days
    if 0 < delta <= 40:
        return float(delta)
    return None


def short_week(days) -> bool | None:
    number = _finite(days)
    if number is None:
        return None
    return bool(number <= 6)


def bye_week(days) -> bool | None:
    number = _finite(days)
    if number is None:
        return None
    return bool(number >= 13)


def travel_zones(game_longitude, away_home_longitude) -> float | None:
    """Time zones the away team crossed. Positive means the trip ran east."""
    game = _finite(game_longitude)
    home = _finite(away_home_longitude)
    if game is None or home is None:
        return None
    return (game - home) / 15.0


def wrapped_zones(site, base) -> float | None:
    """Signed time zones from ``base`` to ``site`` longitude, the short way round.

    Positive means east. The difference is wrapped into [-180, 180) degrees
    first, so a trip across the International Date Line is not counted as
    going nearly all the way round the world. Missing coordinates give None.
    """
    site_lon = _finite(site)
    base_lon = _finite(base)
    if site_lon is None or base_lon is None:
        return None
    return ((site_lon - base_lon + 180.0) % 360.0 - 180.0) / 15.0


def relative_travel(game_lon, away_base, home_base) -> float | None:
    """Away team's signed trip minus the home team's, in time zones.

    At the home team's own stadium the home trip is zero, so this is the away
    team's trip. At a neutral site both teams travel and only the difference
    counts. Unavailable (None) when any coordinate is missing.
    """
    away_trip = wrapped_zones(game_lon, away_base)
    home_trip = wrapped_zones(game_lon, home_base)
    if away_trip is None or home_trip is None:
        return None
    return away_trip - home_trip


# A home base moves on the day a relocation took effect, not when the team
# first happens to play a home game in the new city. Dates are the league's
# public approval or announcement dates; each stadium is the club's first
# home venue in its new market, read from weather.STADIUMS.
RELOCATIONS: tuple[tuple[str, date, str], ...] = (
    ("LAR", date(2016, 1, 12), "Los Angeles Memorial Coliseum"),  # owners approved the Rams' move
    ("LAC", date(2017, 1, 12), "StubHub Center"),  # Chargers announced the move
    ("LV", date(2020, 1, 22), "Allegiant Stadium"),  # Raiders became Las Vegas
)

# Continental United States, roughly. A venue outside it is international
# and never becomes a team's home base, whatever the schedule's flag says.
_US_LAT = (24.0, 50.0)
_US_LON = (-125.0, -66.0)


def is_international(point) -> bool | None:
    """True outside the continental United States, None without a point."""
    if point is None:
        return None
    lat, lon = _finite(point[0]), _finite(point[1])
    if lat is None or lon is None:
        return None
    return not (_US_LAT[0] <= lat <= _US_LAT[1] and _US_LON[0] <= lon <= _US_LON[1])


class HomeBases:
    """Dated home longitudes, built only from what was known earlier.

    A team's base is the longitude of its latest confirmed home venue: a game
    the schedule lists as a home game (not neutral), at a domestic stadium
    with known coordinates. A neutral-site or international appearance never
    replaces it. A relocation takes effect from its known date. The caller
    feeds games in with ``observe`` only after the week they were played, so
    a week's predictions read the state frozen before that week.
    """

    def __init__(self, relocations=RELOCATIONS, points: dict | None = None):
        self._history: dict[str, list[tuple[date, int, float]]] = {}
        self._order = 0
        if points is None:
            from weather import STADIUMS

            points = STADIUMS
        for team, effective, stadium in relocations:
            point = points.get(stadium)
            if point is not None:
                self._add(team, effective, float(point[1]))

    def _add(self, team: str, effective: date, lon: float) -> None:
        self._order += 1
        self._history.setdefault(team, []).append((effective, self._order, lon))

    def base(self, team: str, on: date | None) -> float | None:
        """Longitude in effect for ``team`` on day ``on``, or None when unknown.

        Only entries dated on or before ``on`` count. Without a date nothing
        can be shown to be earlier, so the answer is None.
        """
        if on is None:
            return None
        known = [entry for entry in self._history.get(team, []) if entry[0] <= on]
        if not known:
            return None
        return max(known, key=lambda entry: (entry[0], entry[1]))[2]

    def observe(self, team: str, point, played_on: date | None, neutral) -> bool:
        """Record a finished game at ``team``'s venue. True when it set the base.

        A neutral site, an unknown neutral flag, an international venue, a
        missing date or missing coordinates leave the base alone.
        """
        if neutral is not False or played_on is None:
            return False
        if is_international(point) is not False:
            return False
        self._add(team, played_on, float(point[1]))
        return True

    def snapshot(self, on: date | None) -> dict[str, float]:
        """Every team's base on day ``on``."""
        out = {}
        for team in self._history:
            value = self.base(team, on)
            if value is not None:
                out[team] = value
        return out


def corrected_travel(venue, neutral, away_base, home_base) -> tuple[float | None, str]:
    """Relative travel in zones and a reason, for one scheduled game.

    ``venue`` is the scheduled venue's (lat, lon). The reason is ``ok``,
    ``venue_unknown``, ``neutral_unknown``, ``base_unknown`` or
    ``venue_conflict``: a game flagged neutral whose recorded venue is the
    home team's own base cannot both be true, so its travel is unavailable.
    """
    if venue is None or _finite(venue[1]) is None:
        return None, "venue_unknown"
    if neutral is None:
        return None, "neutral_unknown"
    if away_base is None or home_base is None:
        return None, "base_unknown"
    lon = float(venue[1])
    if neutral and abs(lon - float(home_base)) < 0.01:
        return None, "venue_conflict"
    return relative_travel(lon, away_base, home_base), "ok"


def rest_record(home_days, away_days, zones) -> dict:
    home = _side_rest(home_days)
    away = _side_rest(away_days)
    travel_known = zones is not None and math.isfinite(float(zones))
    missing = []
    if home["status"] != "available":
        missing.append("homeDays")
    if away["status"] != "available":
        missing.append("awayDays")
    if not travel_known:
        missing.append("travel")
    return {
        "status": "unavailable" if missing else "available",
        "missing": missing,
        "home": home,
        "away": away,
        "travelZones": None if not travel_known else float(zones),
        "travelStatus": "available" if travel_known else "unavailable",
    }


def _side_rest(days) -> dict:
    number = _finite(days)
    if number is None:
        return {"status": "unavailable", "days": None, "shortWeek": None, "bye": None}
    return {
        "status": "available",
        "days": number,
        "shortWeek": bool(number <= 6),
        "bye": bool(number >= 13),
    }


def weather_record(roof, wind, temp, precip, source=None) -> dict:
    """A closed roof is neutral. An outdoor gap is unavailable, not zero."""
    closed = str(roof or "").strip().lower() in {"dome", "closed"}
    if closed:
        return {
            "status": "neutral",
            "missing": [],
            "windMph": None,
            "tempF": None,
            "precipMm": None,
            "source": "dome",
            "note": "Dome or closed roof. Weather is neutral.",
        }
    wind_value = _finite(wind)
    temp_value = _finite(temp)
    precip_value = _finite(precip)
    missing = []
    if wind_value is None:
        missing.append("wind")
    if temp_value is None:
        missing.append("temperature")
    if precip_value is None:
        missing.append("precipitation")
    return {
        "status": "unavailable" if missing else "available",
        "missing": missing,
        "windMph": wind_value,
        "tempF": temp_value,
        "precipMm": precip_value,
        "source": source or "unavailable",
        "note": None if not missing else "Pre-kickoff forecast is incomplete.",
    }


def injury_weeks_in_file(path: Path) -> set[int] | None:
    """Weeks present in the injury file. None when the file itself is missing."""
    if not path.exists():
        return None
    weeks: set[int] = set()
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            try:
                weeks.add(int(row["week"]))
            except (TypeError, ValueError, KeyError):
                continue
    return weeks


def team_injury_points(snaps, outs, team: str, season: int, week: int) -> float:
    """Snap-weighted outs. Snaps from this week are not used.

    ``outs`` is the list for this team and week only. An empty list is a real
    zero. The caller marks a missing report before calling this.
    """
    history: dict[str, list] = {}
    positions: dict[str, str] = {}
    for snap in snaps:
        if snap.get("team") != team:
            continue
        if (int(snap["season"]), int(snap["week"])) >= (int(season), int(week)):
            continue
        key = norm_name(str(snap.get("name") or ""))
        if not key:
            continue
        share = _finite(snap.get("share"))
        if share is None or share <= 0:
            continue
        history.setdefault(key, []).append(min(share, 1.0))
        if snap.get("position"):
            positions[key] = str(snap["position"])
    total = 0.0
    seen: set[str] = set()
    for out in outs:
        key = norm_name(str(out.get("name") or ""))
        if not key or key in seen:
            continue
        seen.add(key)
        shares = history.get(key, [])[-8:]
        share = sum(shares) / len(shares) if shares else 0.0
        position = str(out.get("position") or positions.get(key) or "")
        total += injury_points(position, share)
    return float(min(INJURY_TEAM_CAP, total))


def injury_record(report_ready: bool, home_points, away_points, home_qb_out, away_qb_out) -> dict:
    """Quarterback availability is part of the injury input.

    ``home_qb_out`` is 1 when the prior starter is out, 0 when he is not, and
    None when that cannot be told. A missing report does not become zero outs.
    """
    if not report_ready:
        return {
            "status": "unavailable",
            "missing": ["injuryReport"],
            "homePoints": None,
            "awayPoints": None,
            "homeQbOut": None,
            "awayQbOut": None,
        }
    missing = []
    if home_points is None or away_points is None:
        missing.append("lineup")
    if home_qb_out is None:
        missing.append("homeQuarterback")
    if away_qb_out is None:
        missing.append("awayQuarterback")
    return {
        "status": "unavailable" if missing else "available",
        "missing": missing,
        "homePoints": None if home_points is None else float(home_points),
        "awayPoints": None if away_points is None else float(away_points),
        "homeQbOut": None if home_qb_out is None else int(home_qb_out),
        "awayQbOut": None if away_qb_out is None else int(away_qb_out),
    }


def uncertainty_band(injury: dict, rest: dict, weather: dict) -> dict:
    """Widen the shown band when a required input is missing.

    Neutral weather is present. The served chance is a separate decision and
    stays unchanged here.
    """
    missing = []
    if injury.get("status") == "unavailable":
        missing.append("injury")
    if rest.get("status") == "unavailable":
        missing.append("rest")
    if weather.get("status") == "unavailable":
        missing.append("weather")
    if not missing:
        return {
            "flag": False,
            "sigma": BASE_SIGMA,
            "missing": [],
            "servedChanceChanged": False,
        }
    return {
        "flag": True,
        "sigma": round(BASE_SIGMA * MISSING_SIGMA_FACTOR, 2),
        "missing": missing,
        "servedChanceChanged": False,
        "note": (
            "A required input is unavailable. The uncertainty band is wider. "
            "The served chance is not changed."
        ),
    }


def record_game(
    *,
    game_id: str,
    home: str,
    away: str,
    roof,
    wind,
    temp,
    precip,
    weather_source,
    home_days,
    away_days,
    zones,
    report_ready: bool,
    home_points,
    away_points,
    home_qb_out,
    away_qb_out,
) -> dict:
    injury = injury_record(report_ready, home_points, away_points, home_qb_out, away_qb_out)
    rest = rest_record(home_days, away_days, zones)
    weather = weather_record(roof, wind, temp, precip, weather_source)
    return {
        "gameId": game_id,
        "home": home,
        "away": away,
        "injury": injury,
        "rest": rest,
        "weather": weather,
        "uncertainty": uncertainty_band(injury, rest, weather),
        "comparison": COMPARISON,
    }


def slate_from_parts(games: list[dict]) -> dict:
    return {
        "comparison": COMPARISON,
        "sigma": BASE_SIGMA,
        "missingSigmaFactor": MISSING_SIGMA_FACTOR,
        "rule": (
            "Injury, rest, and weather are computed for every game. "
            "A missing input is marked unavailable and the shown uncertainty band is wider. "
            "The served chance uses a weight only when the feature registry marks that input promoted. "
            "Otherwise the weight is zero."
        ),
        "games": [record_game(**game) for game in games],
    }
