#!/usr/bin/env python3
"""Fail loudly when a rating or data input has fallen behind the games.

Every game-data file in assets/ must cover the newest finished game, once the
free nflverse feeds have had two days to publish it. The scheduled jobs
(prices, news, evidence, the weekly ratings refresh) must have succeeded
recently. Out of season nothing is flagged. A missing number is reported as
unavailable. It is never filled in.

    python tools/check_freshness.py --schedule model/.cache/games.csv --repo AddversitY/coach

Exit code 1 means something is stale. --markdown writes the same table for a
GitHub issue. No key or login is needed (a token only lifts the API rate limit).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
GRACE_DAYS = 2          # nflverse has this long to publish a finished game
OFFSEASON_DAYS = 30     # no game within this many days either way = offseason
RUN_FAILURES = 3        # this many failed runs in a row is a flag by itself

# (workflow file, newest acceptable successful run in hours)
SCHEDULED_JOBS = (
    ("news-watch.yml", 3),
    ("price-history.yml", 3),
    ("niche-watch.yml", 6),
    ("refresh-evidence.yml", 36),
    ("nfl-model.yml", 8 * 24),
)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def schedule_state(schedule_csv: Path, today: date) -> dict:
    """Newest finished game, and the next unfinished one."""
    finished, upcoming = [], []
    with schedule_csv.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            try:
                season, week = int(row["season"]), int(row["week"])
                day = date.fromisoformat(row["gameday"])
            except (KeyError, ValueError):
                continue
            record = (season, week, day, row.get("game_type") or "REG")
            if (row.get("result") or "").strip() != "":
                finished.append(record)
            elif day >= today - timedelta(days=1):
                upcoming.append(record)
    if not finished:
        return {"offseason": True, "reason": "no finished games in the schedule file"}
    newest = max(finished, key=lambda r: (r[2], r[0], r[1]))
    season = newest[0]
    nxt = min(upcoming, key=lambda r: r[2]) if upcoming else None
    gap_back = (today - newest[2]).days
    gap_ahead = None if nxt is None else (nxt[2] - today).days
    offseason = gap_back > OFFSEASON_DAYS and (gap_ahead is None or gap_ahead > OFFSEASON_DAYS)
    return {
        "offseason": offseason,
        "reason": "no game within %d days" % OFFSEASON_DAYS if offseason else "",
        "season": season,
        "newestDate": newest[2],
        "newestWeek": newest[1],
        "finishedRegular": sum(1 for r in finished if r[0] == season and r[3] == "REG"),
        "nextWeek": None if nxt is None else nxt[1],
        "nextDate": None if nxt is None else nxt[2],
        "overdue": today > newest[2] + timedelta(days=GRACE_DAYS),
    }


def _day(text):
    if not text:
        return None
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _max_week(rows, season, season_at=0, week_at=1):
    weeks = [r[week_at] for r in rows if r[season_at] == season]
    return max(weeks) if weeks else None


def input_checks(assets: Path, research: Path, state: dict) -> list[dict]:
    """One row per input: what it covers, what it must cover."""
    newest, week, season = state["newestDate"], state["newestWeek"], state["season"]
    out: list[dict] = []

    def add(name, file, have, need, kind="date"):
        if have is None:
            status = "unavailable"
        elif have >= need:
            status = "ok"
        else:
            status = "stale" if state["overdue"] else "pending"
        out.append({"input": name, "file": file, "have": None if have is None else str(have),
                    "need": str(need), "kind": kind, "status": status})

    def load(rel, base=assets):
        path = base / rel
        try:
            return read_json(path)
        except (OSError, ValueError):
            return None

    def dated(label, rel, getter, base=assets):
        data = load(rel, base)
        try:
            have = _day(getter(data)) if data is not None else None
        except (KeyError, TypeError, ValueError, IndexError):
            have = None
        add(label, f"{base.name}/{rel}", have, newest)

    dated("Player box scores", "nfl-player-stats.json", lambda d: d["cutoff"])
    dated("Final scores and history", "nfl-history.json", lambda d: d["cutoff"])
    dated("Parlay dependence report", "parlay-calibration.json", lambda d: d["dataCutoff"])
    dated("Snap counts (matchup evidence)", "nfl-matchup.json", lambda d: d["provenance"]["snaps"]["cutoff"])
    dated("Coach's Line (team ratings, margin curve)", "nfl-model.json", lambda d: d["asOf"])
    dated("Team efficiency", "team-efficiency.json", lambda d: d["cutoff"])
    dated("Game score model", "game-forecast-model.json", lambda d: d["cutoff"])
    dated("Football features model", "football-research.json", lambda d: d["cutoff"])
    dated("Workload (usage) model", "workload-model.json", lambda d: d["cutoff"])
    dated("Player production model", "production-model.json", lambda d: d["cutoff"])
    dated("Challenger research", "forecast-lab.json", lambda d: d["cutoff"])
    dated("Points Elo and player ratings", "elo-ratings.json", lambda d: d["ratedThrough"])

    outs = load("nfl-outs.json")
    have = None
    if outs and outs.get("outs"):
        have = _max_week(outs["outs"], season)
    add("Injury Out lists (week)", "assets/nfl-outs.json", have, week, "week")

    usage = load("prop-usage.json")
    have = None
    if usage and usage.get("rows"):
        have = _max_week(usage["rows"], season, 1, 2)
    add("Usage and snap shares (week)", "assets/prop-usage.json", have, week, "week")

    registry = load("feature-registry.json", research)
    have = None
    try:
        have = int(registry["coverage"][str(season)]["games"])
    except (TypeError, KeyError, ValueError):
        pass
    add("Player efficiency, injury, rest, weather gate (games scored)",
        "research/feature-registry.json", have, state["finishedRegular"], "games")
    return out


def run_checks(repo: str, token: str | None, now: datetime, fetch=None) -> list[dict]:
    """The scheduled jobs: newest success and whether they keep failing."""
    fetch = fetch or _github_get
    out = []
    for workflow, hours in SCHEDULED_JOBS:
        url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs?per_page=10&status=completed"
        try:
            runs = json.loads(fetch(url, token)).get("workflow_runs", [])
        except (urllib.error.URLError, OSError, ValueError) as error:
            out.append({"job": workflow, "status": "unavailable", "detail": f"run list unavailable: {type(error).__name__}"})
            continue
        runs = [r for r in runs if r.get("event") in ("schedule", "workflow_dispatch")]
        if not runs:
            # A job that is not on the main branch yet has no runs. Say so; do not guess.
            out.append({"job": workflow, "status": "unavailable", "detail": "no completed runs yet"})
            continue
        good = [r for r in runs if r.get("conclusion") == "success"]
        newest_good = max((_parse_time(r["created_at"]) for r in good), default=None)
        failures = 0
        for r in runs:  # newest first
            if r.get("conclusion") == "success":
                break
            failures += 1
        age = None if newest_good is None else (now - newest_good).total_seconds() / 3600
        if newest_good is None or age > hours:
            status, detail = "stale", ("no successful run in the last 10" if age is None else f"last success {age:.0f} h ago, allowed {hours} h")
        elif failures >= RUN_FAILURES:
            status, detail = "stale", f"{failures} failed runs in a row"
        else:
            status, detail = "ok", f"last success {age:.1f} h ago"
        out.append({"job": workflow, "status": status, "detail": detail})
    return out


def _parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _github_get(url, token):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "coach-freshness"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
        return response.read().decode("utf-8")


def render(state: dict, inputs: list[dict], jobs: list[dict]) -> str:
    lines = ["# Coach data freshness", ""]
    if state.get("offseason"):
        lines.append(f"Off season ({state.get('reason')}). Nothing is flagged.")
        return "\n".join(lines) + "\n"
    lines.append(
        f"Newest finished game: {state['newestDate']} (week {state['newestWeek']}, season {state['season']}). "
        f"Free feeds get {GRACE_DAYS} days to publish it."
    )
    lines += ["", "| Input | File | Has | Needs | Status |", "| --- | --- | --- | --- | --- |"]
    for row in inputs:
        lines.append(f"| {row['input']} | {row['file']} | {row['have'] or 'unavailable'} | {row['need']} | {row['status']} |")
    if jobs:
        lines += ["", "| Scheduled job | Status | Detail |", "| --- | --- | --- |"]
        for row in jobs:
            lines.append(f"| {row['job']} | {row['status']} | {row['detail']} |")
    lines += ["", "A comparison, not a pick."]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schedule", type=Path, default=ROOT / "model" / ".cache" / "games.csv")
    parser.add_argument("--assets", type=Path, default=ROOT / "assets")
    parser.add_argument("--research", type=Path, default=ROOT / "research")
    parser.add_argument("--repo", default="", help="owner/name; checks the scheduled jobs when given")
    parser.add_argument("--now", help="ISO time with zone, for tests and replays")
    parser.add_argument("--markdown", type=Path)
    parser.add_argument("--skip-inputs", action="store_true")
    parser.add_argument("--warn-only", action="store_true")
    args = parser.parse_args()
    now = _parse_time(args.now) if args.now else datetime.now(timezone.utc)
    today = now.astimezone(ZoneInfo("America/New_York")).date()
    state = schedule_state(args.schedule, today)
    inputs = [] if state.get("offseason") or args.skip_inputs else input_checks(args.assets, args.research, state)
    jobs = []
    if args.repo and not state.get("offseason"):
        jobs = run_checks(args.repo, os.environ.get("GITHUB_TOKEN"), now)
    text = render(state, inputs, jobs)
    print(text)
    if args.markdown:
        args.markdown.write_text(text, encoding="utf-8")
    stale = [r for r in inputs if r["status"] == "stale"] + [r for r in jobs if r["status"] == "stale"]
    unavailable = [r for r in inputs if r["status"] == "unavailable"]
    if unavailable:
        print("Unavailable (not filled in): " + ", ".join(r["input"] for r in unavailable), file=sys.stderr)
    if stale:
        print(f"{len(stale)} stale item(s).", file=sys.stderr)
        return 0 if args.warn_only else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
