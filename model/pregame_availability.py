"""Build offline NFL availability inputs and coverage from saved reports.

Run `python model/pregame_availability.py --cache model/.cache` for 2025 and
2026. The cache can contain the nflverse schedule, injuries, play-by-play and
snap counts. Saved prices are used only to check kickoff timestamps.
JSON null means unavailable. Injury lists contain the observed non-QB Out
reports and may be incomplete. Coverage counts team-games, with separate
counts for rejected report rows and missing player history.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict, deque
from contextlib import redirect_stdout
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
from pathlib import Path
from zoneinfo import ZoneInfo

from build_features import FIRST_SEASON, load_quarterbacks, load_snaps
from nfl_model import canon_team
from nfl_model_v2 import (
    QB_POSITIONS, QbAppearance, SnapAppearance, _shrunk_epa, injury_points,
    norm_name, qb_swap_points,
)

ROOT = Path(__file__).resolve().parents[1]
EASTERN = ZoneInfo("America/New_York")
QB_ABSENCE_STATUSES = {"out", "doubtful", "injured reserve", "suspension", "physically unable to perform"}
GAME_STATUSES = QB_ABSENCE_STATUSES | {"questionable", "probable", "available", "active"}
POSTSEASON_ROUNDS = {"WC", "DIV", "CON", "SB"}
GAME_TYPES = {"REG", "POST"} | POSTSEASON_ROUNDS
NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v", "vi"}
# Fixtures with the same home and away teams are at least six days apart, so a
# saved event within half a week of two of them cannot be assigned to either.
ARCHIVE_MATCH_WINDOW = timedelta(hours=84)


def _game_phase(game_type: str) -> str:
    return "POST" if game_type in POSTSEASON_ROUNDS else game_type


def _timestamp(value: str) -> datetime | None:
    """Require an explicit timezone and at least minute-level precision."""
    value = value.strip()
    if value[13:14] != ":":
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp.astimezone(timezone.utc) if stamp.tzinfo is not None else None


def _nfl_season(stamp: datetime) -> int:
    """NFL regular and postseason games in January and February belong to the prior season."""
    day = stamp.astimezone(EASTERN).date()
    return day.year - (day.month <= 2)


def _qb_name(name: str | None) -> str:
    """Normalize, dropping a suffix and joining leading initials ("C.J. Stroud" -> "cj stroud")."""
    parts = norm_name(name or "").split()
    if len(parts) > 2 and parts[-1] in NAME_SUFFIXES:
        parts.pop()
    initials = 0
    while initials < len(parts) - 1 and len(parts[initials]) == 1:
        initials += 1
    if initials > 1:
        parts[:initials] = ["".join(parts[:initials])]
    return " ".join(parts)


def _qb_names_match(left: str | None, right: str | None) -> bool:
    a, b = _qb_name(left), _qb_name(right)
    if not a or not b:
        return False
    if a == b:
        return True
    first_a, _, surname_a = a.partition(" ")
    first_b, _, surname_b = b.partition(" ")
    return (bool(surname_a) and surname_a == surname_b and first_a[0] == first_b[0]
            and (len(first_a) == 1 or len(first_b) == 1))


def _same_qb(name: str, injury: dict, history: dict) -> bool:
    """A same-name injury row is this quarterback only with matching IDs or, without them, a QB position."""
    if not _qb_names_match(name, injury["player"]):
        return False
    known = {pid for pid, (other, *_) in history.items() if _qb_names_match(name, other)}
    player_id = injury.get("playerId")
    if player_id and (known or player_id in history):
        return player_id in known
    return injury["position"] in QB_POSITIONS


@dataclass(frozen=True)
class Fixture:
    game_id: str
    season: int
    week: int
    game_type: str
    home: str
    away: str
    scheduled_kickoff: datetime | None
    gameday_end: datetime | None = None
    kickoff_conflict_until: datetime | None = None
    # Latest time this game could have started, or None if the schedule gives no date.
    latest_kickoff: datetime | None = None

    @classmethod
    def from_schedule(cls, row: dict) -> Fixture:
        home, away = canon_team(row["home_team"]), canon_team(row["away_team"])
        try:
            day = date.fromisoformat((row.get("gameday") or "").strip())
        except ValueError:
            day = None
        gameday_end = None if day is None else (
            datetime.combine(day + timedelta(days=1), time(), EASTERN).astimezone(timezone.utc))
        try:
            kickoff = datetime.strptime(f"{row['gameday']} {row['gametime']}", "%Y-%m-%d %H:%M")
            kickoff = kickoff.replace(tzinfo=EASTERN).astimezone(timezone.utc)
        except (KeyError, ValueError):
            kickoff = None
        return cls(row["game_id"], int(row["season"]), int(row["week"]), row["game_type"].strip().upper(),
                   home, away, kickoff, gameday_end, latest_kickoff=kickoff or gameday_end)

    def could_start_near(self, stamps) -> bool:
        if self.scheduled_kickoff is not None:
            earliest = latest = self.scheduled_kickoff
        elif self.gameday_end is not None:
            earliest, latest = self.gameday_end - timedelta(days=1), self.gameday_end
        else:
            return any(_nfl_season(stamp) == self.season for stamp in stamps)
        return any(earliest - ARCHIVE_MATCH_WINDOW <= stamp <= latest + ARCHIVE_MATCH_WINDOW for stamp in stamps)

    @property
    def kickoff(self) -> datetime | None:
        return self.scheduled_kickoff if self.kickoff_conflict_until is None else None

    def missing_kickoff_reason(self) -> str:
        return "conflicting_kickoff" if self.kickoff_conflict_until is not None else "missing_kickoff"


def _with_archived_kickoffs(fixtures: list[Fixture], observations) -> list[Fixture]:
    """Check each schedule kickoff against saved price events for the same fixture."""
    events = defaultdict(set)
    for row in observations:
        stamp = _timestamp(row.get("kickoff") or "")
        if stamp is not None:
            key = str(row.get("eventId") or ""), canon_team(row.get("home") or ""), canon_team(row.get("away") or "")
            events[key].add(stamp)
    by_id = {game.game_id: game for game in fixtures}
    by_teams = defaultdict(list)
    for game in fixtures:
        by_teams[game.home, game.away].append(game)
    saved, ambiguous = defaultdict(set), set()
    for (event_id, home, away), stamps in events.items():
        if event_id.startswith("nflverse:"):
            game = by_id.get(event_id.removeprefix("nflverse:"))
            games = [game] if game is not None and (game.home, game.away) == (home, away) else []
        else:
            # Other feeds use their own IDs. Match by teams and time.
            games = [game for game in by_teams[home, away] if game.could_start_near(stamps)]
        for game in games:
            saved[game.game_id] |= stamps
        if len(games) > 1:
            ambiguous.update(game.game_id for game in games)
    checked = []
    for game in fixtures:
        stamps = saved.get(game.game_id, set())
        kickoff = game.scheduled_kickoff
        conflict_until = None
        if kickoff is not None and (game.game_id in ambiguous or stamps - {kickoff}):
            # Require agreement. Keep the latest candidate only as a bound for
            # rejecting stale reports carried over to the next fixture.
            conflict_until = max([kickoff, *stamps])
        latest = game.latest_kickoff and max([game.latest_kickoff, *stamps])
        checked.append(replace(game, kickoff_conflict_until=conflict_until, latest_kickoff=latest))
    return checked


def _time_rejection(game: Fixture, *stamps: datetime | None) -> str | None:
    if game.kickoff is None:
        return game.missing_kickoff_reason()
    if any(stamp is None for stamp in stamps):
        return "unverified_timestamp"
    if any(stamp >= game.kickoff for stamp in stamps):
        return "at_or_after_kickoff"
    return None


def _qb_reports(fixtures, alerts, injuries, audit):
    match = defaultdict(list)
    last_game = {}
    previous_game = {}
    # A team plays at most once a week, so week order holds even without kickoff times.
    for game in sorted(fixtures, key=lambda game: (game.season, game.week)):
        if game.kickoff is not None:
            match[game.home, game.away, game.kickoff].append(game)
        for team in (game.home, game.away):
            previous_game[game.game_id, team] = last_game.get(team)
            last_game[team] = game
    reports = defaultdict(list)
    for alert in alerts:
        kickoff = _timestamp(alert.get("kickoff") or "")
        if kickoff is None:
            audit["unknown"]["qb-news"]["unverified_fixture"] += 1
            continue
        home, away, team = (canon_team(alert.get(key) or "") for key in ("home", "away", "team"))
        games = match.get((home, away, kickoff), [])
        if len(games) != 1 or team not in (home, away) or alert.get("game_id") not in (None, games[0].game_id):
            audit[_nfl_season(kickoff)]["qb-news"]["wrong_or_ambiguous_game"] += 1
            continue
        game = games[0]
        logged = _timestamp(alert.get("loggedAt") or "")
        reported = _timestamp(alert.get("reportedAt") or "")
        reason = _time_rejection(game, logged, reported)
        if reason is None and reported > logged:
            reason = "report_after_observation"
        starter = (alert.get("starter") or "").strip()
        status = (alert.get("status") or "").strip().lower()
        if reason is None and (not starter or status not in QB_ABSENCE_STATUSES):
            reason = "missing_starter_absence"
        if reason:
            audit[game.season]["qb-news"][reason] += 1
            continue
        key = game.game_id, team
        report = {
            "reportedStarter": starter, "projectedBackup": (alert.get("backup") or "").strip() or None,
            "status": status, "reportedAt": reported.isoformat(), "observedAt": logged.isoformat(),
            "source": "qb-news",
        }
        previous = previous_game[key]
        previous_kickoff = previous and previous.latest_kickoff
        if previous is not None and (previous_kickoff is None or reported <= previous_kickoff):
            # The collector can attach one team-level status to several price fixtures.
            # Only a newer injury report for this game can corroborate that carryover.
            # If the previous game has no date, no report can be shown to be newer.
            candidates = [] if previous_kickoff is None else [
                injury for injury in injuries.get(key, {}).values()
                if injury["status"] in QB_ABSENCE_STATUSES
                and injury["reportedAt"] > previous_kickoff.isoformat()
                and _qb_names_match(starter, injury["player"])]
            if not candidates:
                audit[game.season]["qb-news"]["stale_qb_report"] += 1
                continue
            # Identity is checked against prior QB history when the game is built.
            report["_corroboration"] = candidates
        reports[key].append(report)
    return reports


def _injury_reports(fixtures, rows, bundled_outs, audit):
    by_week = defaultdict(list)
    for game in fixtures:
        for team in (game.home, game.away):
            by_week[game.season, game.week, team, _game_phase(game.game_type)].append(game)

    by_player = defaultdict(list)
    for row in rows:
        season, week = int(row["season"]), int(row["week"])
        team = canon_team(row["team"])
        game_type = (row.get("season_type") or row.get("game_type") or "").strip().upper()
        games = by_week.get((season, week, team, _game_phase(game_type)), [])
        game_id = row.get("game_id")
        games = [game for game in games if (not game_id or game.game_id == game_id)
                 and (game_type == game.game_type or "POST" in (game_type, game.game_type))]
        if len(games) != 1:
            audit[season]["nflverse"]["wrong_or_ambiguous_game"] += 1
            continue
        game = games[0]
        # nflverse date_modified is the source's update time for this report.
        stamp = _timestamp(row.get("date_modified") or "")
        reason = _time_rejection(game, stamp)
        name = (row.get("full_name") or "").strip()
        status = (row.get("report_status") or "").strip().lower()
        if reason is None and (not name or status not in GAME_STATUSES):
            reason = "missing_player_or_game_status"
        if reason:
            audit[season]["nflverse"][reason] += 1
            continue
        position = (row.get("position") or "").strip().upper()
        player_id = (row.get("gsis_id") or "").strip()
        by_player[season, game.game_id, team, norm_name(name)].append((stamp, status, position, name, player_id))

    reports = defaultdict(dict)
    for (season, game_id, team, key), entries in by_player.items():
        stamp = max(row[0] for row in entries)
        latest = {row[1:4] for row in entries if row[0] == stamp}
        status, position, name = min(latest)
        if len({(status, position) for status, position, _ in latest}) != 1:
            audit[season]["nflverse"]["conflicting_player_status"] += 1
            status = None  # Keep unresolved evidence for the quarterback checks.
        player_ids = {row[4] for row in entries if row[4]}
        reports[game_id, team][key] = {
            "player": name, "position": position, "status": status,
            "playerId": player_ids.pop() if len(player_ids) == 1 else None,
            "reportedAt": stamp.isoformat(), "sources": ["nflverse"],
        }

    # The bundled weekly list strips timestamps. Only an independently timed
    # version of the same record can establish when that status was available.
    for season, week, team, name, position in bundled_outs:
        team = canon_team(team)
        games = by_week.get((season, week, team, "REG"), [])
        if len(games) != 1:
            audit[season]["nfl-outs"]["wrong_or_ambiguous_game"] += 1
            continue
        report = reports[games[0].game_id, team].get(norm_name(name))
        if not report or report["status"] != "out" or report["position"] != position.strip().upper():
            audit[season]["nfl-outs"]["unverified_timestamp"] += 1
        elif "nfl-outs" not in report["sources"]:
            report["sources"].append("nfl-outs")
    return reports


def _quarterback(reports, injuries, history, league):
    if not reports:
        return None, "no_timely_qb_alert"
    starters = {_qb_name(row["reportedStarter"]) for row in reports}
    paired = [row for row in reports if row["projectedBackup"]]
    backups = {_qb_name(row["projectedBackup"]) for row in paired}
    if len(starters) != 1 or len(backups) > 1 or "" in starters or "" in backups:
        return None, "ambiguous_starter"
    report = min(paired or reports, key=lambda row: max(row["observedAt"], row.get("corroboratedAt", "")))
    starter_name, backup_name = report["reportedStarter"], report["projectedBackup"]
    if _qb_names_match(starter_name, backup_name):
        return None, "ambiguous_starter"
    starter_ids = {pid for pid, (name, _, _) in history.items() if _qb_names_match(starter_name, name)}
    backup_ids = {pid for pid, (name, _, _) in history.items() if _qb_names_match(backup_name, name)}
    if len(starter_ids) > 1 or len(backup_ids) > 1 or starter_ids & backup_ids:
        return None, "ambiguous_starter"
    starter_reported_at = report.get("corroboratedAt", report["reportedAt"])
    for injury in injuries:
        status = injury["status"]
        if _qb_names_match(backup_name, injury["player"]):
            if status is None:
                return None, "conflicting_backup_status"
            if status in QB_ABSENCE_STATUSES:
                return None, "projected_backup_out"
        if (_qb_names_match(starter_name, injury["player"])
                and (status is None or (status not in QB_ABSENCE_STATUSES
                                        and injury["reportedAt"] >= starter_reported_at))):
            return None, "conflicting_starter_status"
    if not paired:
        return report, "missing_projected_backup"
    if not starter_ids or not backup_ids:
        return report, "missing_prior_qb_history"
    (starter,), (backup,) = starter_ids, backup_ids
    starter_epa = _shrunk_epa(*history[starter][1:], *league)
    backup_epa = _shrunk_epa(*history[backup][1:], *league)
    return dict(report, starterEpa=starter_epa, backupEpa=backup_epa,
                swapPoints=qb_swap_points(backup, starter, backup_epa, starter_epa)), None


def build_pregame_availability(
    schedule, *, seasons, qb_news: dict, nfl_outs: dict, injury_rows,
    quarterbacks: list[QbAppearance], snaps: list[SnapAppearance], price_observations=(),
) -> dict:
    """Build by schedule identity and kickoff, advancing participation one week at a time."""
    weeks = defaultdict(list)
    fixtures = _with_archived_kickoffs(
        [Fixture.from_schedule(row) for row in schedule
         if int(row["season"]) in seasons and row["game_type"].strip().upper() in GAME_TYPES],
        price_observations)
    for game in fixtures:
        weeks[game.season, game.week].append(game)

    audit = defaultdict(lambda: defaultdict(Counter))
    # The other QB-news sections are current snapshots. Only the archived
    # alerts identify a fixture and preserve an observation time per entry.
    injuries = _injury_reports(fixtures, (row for row in injury_rows if int(row["season"]) in seasons),
                               (row for row in nfl_outs.get("outs", []) if row[0] in seasons), audit)
    alerts = _qb_reports(fixtures, qb_news.get("alerts", []), injuries, audit)

    qb_weeks, snap_weeks = defaultdict(list), defaultdict(list)
    for row in quarterbacks:
        if row.player_id and row.dropbacks > 0 and isfinite(row.dropbacks) and isfinite(row.epa_sum):
            qb_weeks[row.season, row.week].append(row)
    for row in snaps:
        if norm_name(row.name) and row.snap_share > 0 and isfinite(row.snap_share):
            snap_weeks[row.season, row.week].append(row)

    qb_history = defaultdict(dict)
    qb_totals = defaultdict(lambda: (0.0, 0.0))
    snap_history = defaultdict(lambda: deque(maxlen=8))
    league_dropbacks = league_epa = 0.0
    coverage = {season: {"teamGames": 0, "qbProjected": 0, "qbRated": 0, "injuryReports": 0, "absences": 0,
                         "absencesWithSnapHistory": 0, "missing": Counter(),
                         "rejectedReports": audit[season]} for season in sorted(seasons)}
    output = []
    for week in sorted(weeks.keys() | qb_weeks.keys() | snap_weeks.keys()):
        for game in weeks.get(week, []):
            summary = coverage[game.season]
            teams = {}
            for team in (game.home, game.away):
                summary["teamGames"] += 1
                reports = injuries.get((game.game_id, team), {})
                outs = [row for row in reports.values() if row["status"] == "out"]
                history = {pid: (name, *qb_totals[pid]) for pid, name in qb_history[team].items()}
                qb_alerts = []
                for alert in alerts.get((game.game_id, team), []):
                    alert = dict(alert)
                    candidates = alert.pop("_corroboration", None)
                    if candidates is not None:
                        credible = [row for row in candidates if _same_qb(alert["reportedStarter"], row, history)]
                        if not credible:
                            audit[game.season]["qb-news"]["stale_qb_report"] += 1
                            continue
                        latest = max(credible, key=lambda row: row["reportedAt"])
                        alert.update(corroboratedAt=latest["reportedAt"], corroboratedStatus=latest["status"])
                    qb_alerts.append(alert)
                qb, reason = _quarterback(qb_alerts, reports.values(), history, (league_dropbacks, league_epa))
                qb_names = [name for row in qb_alerts for name in (row["reportedStarter"], row["projectedBackup"]) if name]
                non_qb = []
                for row in sorted(outs, key=lambda row: norm_name(row["player"])):
                    key = norm_name(row["player"])
                    prior = snap_history.get((team, key), ())
                    if (row["position"] in QB_POSITIONS or any(pos in QB_POSITIONS for _, pos in prior)
                            or any(_same_qb(name, row, history) for name in qb_names)):
                        continue
                    share = sum(value for value, _ in prior) / len(prior) if prior else None
                    position = row["position"] or next((pos for _, pos in reversed(prior) if pos), "")
                    non_qb.append(dict(row, position=position, snapShare=share,
                                       injuryPoints=injury_points(position, share) if share is not None else None))
                    summary["absences"] += 1
                    summary["absencesWithSnapHistory"] += share is not None
                    if share is None:
                        summary["missing"]["missing_prior_snap_history"] += 1
                has_injury_report = any(row["status"] is not None for row in reports.values())
                injury_reason = None if has_injury_report else "no_timely_injury_report"
                if game.kickoff is None:
                    reason = injury_reason = game.missing_kickoff_reason()
                summary["qbProjected"] += bool(qb and qb["projectedBackup"])
                summary["qbRated"] += reason is None
                summary["injuryReports"] += injury_reason is None
                for field, missing in (("qb", reason), ("injuries", injury_reason)):
                    if missing:
                        summary["missing"][f"{field}.{missing}"] += 1
                teams[team] = {"quarterback": qb, "qbReason": reason, "injuries": non_qb if has_injury_report else None,
                               "injuryReason": injury_reason}
            output.append({"gameId": game.game_id, "season": game.season, "week": game.week,
                           "kickoff": game.kickoff.isoformat() if game.kickoff else None, "teams": teams})

        for row in qb_weeks.get(week, []):
            dropbacks, epa_sum = qb_totals[row.player_id]
            qb_totals[row.player_id] = dropbacks + row.dropbacks, epa_sum + row.epa_sum
            league_dropbacks += row.dropbacks
            league_epa += row.epa_sum
            if row.name:
                qb_history[canon_team(row.team)][row.player_id] = row.name
        for row in snap_weeks.get(week, []):
            snap_history[canon_team(row.team), norm_name(row.name)].append(
                (min(row.snap_share, 1.0), row.position.strip().upper()))

    return {"games": output, "coverage": coverage, "unassignedRejectedReports": audit.get("unknown", {})}


def _csv(path: Path):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        yield from csv.DictReader(handle)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schedule", type=Path, help="Override the cached or bundled nflverse schedule")
    parser.add_argument("--cache", type=Path, default=ROOT / "model" / ".cache")
    parser.add_argument("--seasons", type=int, nargs="+", default=[2025, 2026])
    args = parser.parse_args()
    cached_schedule = args.cache / "games.csv"
    default_schedule = cached_schedule if cached_schedule.is_file() else ROOT / "tools" / "nfl-games-source.csv"
    price_history = json.loads((ROOT / "assets" / "price-history.json").read_text(encoding="utf-8"))
    injury_paths = [args.cache / f"injuries_{year}.csv" for year in sorted(set(args.seasons))]
    history_seasons = list(range(FIRST_SEASON, max(args.seasons) + 1))
    with redirect_stdout(sys.stderr):
        quarterbacks = load_quarterbacks(args.cache, history_seasons)
        snaps = load_snaps(args.cache, history_seasons)
    result = build_pregame_availability(
        _csv(args.schedule or default_schedule), seasons=set(args.seasons),
        qb_news=json.loads((ROOT / "assets" / "qb-news.json").read_text(encoding="utf-8")),
        nfl_outs=json.loads((ROOT / "assets" / "nfl-outs.json").read_text(encoding="utf-8")),
        injury_rows=(row for path in injury_paths if path.exists() for row in _csv(path)),
        quarterbacks=quarterbacks, snaps=snaps,
        price_observations=price_history["observations"],
    )
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
