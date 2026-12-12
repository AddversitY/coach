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
from dataclasses import dataclass
from datetime import datetime, timezone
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


def _qb_name(name: str | None) -> str:
    parts = norm_name(name or "").split()
    if len(parts) > 2 and parts[-1] in NAME_SUFFIXES:
        parts.pop()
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


@dataclass(frozen=True)
class Fixture:
    game_id: str
    season: int
    week: int
    game_type: str
    home: str
    away: str
    scheduled_kickoff: datetime | None
    kickoff_conflict_until: datetime | None = None

    @classmethod
    def from_schedule(cls, row: dict, archived_kickoffs) -> Fixture:
        game_id = row["game_id"]
        home, away = canon_team(row["home_team"]), canon_team(row["away_team"])
        try:
            kickoff = datetime.strptime(f"{row['gameday']} {row['gametime']}", "%Y-%m-%d %H:%M")
            kickoff = kickoff.replace(tzinfo=EASTERN).astimezone(timezone.utc)
        except (KeyError, ValueError):
            kickoff = None
        conflict_until = None
        saved = archived_kickoffs.get((f"nflverse:{game_id}", home, away))
        if kickoff is not None and saved and saved != {kickoff}:
            # Require agreement. Keep the latest candidate only as a bound for
            # rejecting stale reports carried over to the next fixture.
            conflict_until = max(kickoff, max(saved))
        return cls(game_id, int(row["season"]), int(row["week"]), row["game_type"].strip().upper(),
                   home, away, kickoff, conflict_until)

    @property
    def kickoff(self) -> datetime | None:
        return self.scheduled_kickoff if self.kickoff_conflict_until is None else None

    def missing_kickoff_reason(self) -> str:
        return "conflicting_kickoff" if self.kickoff_conflict_until is not None else "missing_kickoff"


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
    last_kickoff = {}
    previous_kickoff = {}
    timed_fixtures = (game for game in fixtures if game.scheduled_kickoff is not None)
    for game in sorted(timed_fixtures, key=lambda game: game.scheduled_kickoff):
        if game.kickoff is not None:
            match[game.home, game.away, game.kickoff].append(game)
        for team in (game.home, game.away):
            previous_kickoff[game.game_id, team] = last_kickoff.get(team)
            last_kickoff[team] = game.kickoff_conflict_until or game.scheduled_kickoff
    reports = defaultdict(list)
    for alert in alerts:
        kickoff = _timestamp(alert.get("kickoff") or "")
        if kickoff is None:
            audit["unknown"]["qb-news"]["unverified_fixture"] += 1
            continue
        home, away, team = (canon_team(alert.get(key) or "") for key in ("home", "away", "team"))
        games = match.get((home, away, kickoff), [])
        if len(games) != 1 or team not in (home, away) or alert.get("game_id") not in (None, games[0].game_id):
            # NFL regular and postseason games in January and February belong to the prior season.
            day = kickoff.astimezone(EASTERN).date()
            audit[day.year - (day.month <= 2)]["qb-news"]["wrong_or_ambiguous_game"] += 1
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
        previous = previous_kickoff[key]
        if previous is not None and reported <= previous:
            # The collector can attach one team-level status to several price fixtures.
            # Only a newer injury report for this game can corroborate that carryover.
            corroborated = max((injury for injury in injuries.get(key, {}).values()
                                if injury["status"] in QB_ABSENCE_STATUSES
                                and injury["reportedAt"] > previous.isoformat()
                                and _qb_names_match(starter, injury["player"])),
                               key=lambda injury: injury["reportedAt"], default=None)
            if corroborated is None:
                audit[game.season]["qb-news"]["stale_qb_report"] += 1
                continue
            report.update(corroboratedAt=corroborated["reportedAt"], corroboratedStatus=corroborated["status"])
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
        by_player[season, game.game_id, team, norm_name(name)].append((stamp, status, position, name))

    reports = defaultdict(dict)
    for (season, game_id, team, key), entries in by_player.items():
        stamp = max(row[0] for row in entries)
        latest = {row[1:] for row in entries if row[0] == stamp}
        status, position, name = min(latest)
        if len({(status, position) for status, position, _ in latest}) != 1:
            audit[season]["nflverse"]["conflicting_player_status"] += 1
            status = None  # Keep unresolved evidence for the quarterback checks.
        reports[game_id, team][key] = {
            "player": name, "position": position, "status": status,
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
    archived_kickoffs = defaultdict(set)
    for row in price_observations:
        stamp = _timestamp(row.get("kickoff") or "")
        if stamp is not None:
            key = row.get("eventId"), canon_team(row.get("home")), canon_team(row.get("away"))
            archived_kickoffs[key].add(stamp)
    fixtures = [Fixture.from_schedule(row, archived_kickoffs) for row in schedule
                if int(row["season"]) in seasons and row["game_type"].strip().upper() in GAME_TYPES]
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
                qb_alerts = alerts.get((game.game_id, team), [])
                history = {pid: (name, *qb_totals[pid]) for pid, name in qb_history[team].items()}
                qb, reason = _quarterback(qb_alerts, reports.values(), history, (league_dropbacks, league_epa))
                qb_names = [name for row in qb_alerts for name in (row["reportedStarter"], row["projectedBackup"]) if name]
                non_qb = []
                for row in sorted(outs, key=lambda row: norm_name(row["player"])):
                    key = norm_name(row["player"])
                    prior = snap_history.get((team, key), ())
                    if (row["position"] in QB_POSITIONS or any(pos in QB_POSITIONS for _, pos in prior)
                            or any(_qb_names_match(row["player"], name) for name in qb_names)):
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
