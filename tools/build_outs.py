#!/usr/bin/env python3
"""Rebuild assets/nfl-outs.json (players ruled Out each week) from nflverse injuries.

One row is [season, week, team, player, position] for a regular-season weekly
report with report_status "Out". Doubtful and Questionable are not Out. The
box score of that week is never used. Downloads come from the free nflverse
release (CC BY 4.0). A season that cannot be downloaded, or that has no rows,
stops the run so an old file is never presented as a new one.

    python tools/build_outs.py --cache model/.cache
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIRST_SEASON = 2022
RELEASE = "https://github.com/nflverse/nflverse-data/releases/download/injuries"


def download(url: str, path: Path, attempts: int = 4, pause=time.sleep) -> None:
    """Fetch one release file. GitHub sometimes answers HTTP 618 (expired link) or 5xx
    for a moment, so try a few times. Any final failure stops the run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "coach-weekly-refresh"})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                data = response.read(50_000_000)
            path.write_bytes(data)
            return
        except urllib.error.HTTPError as error:
            if error.code == 404 or attempt == attempts - 1:
                raise SystemExit(f"Could not download {url}: HTTP {error.code}")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if attempt == attempts - 1:
                raise SystemExit(f"Could not download {url}: {type(error).__name__}")
        pause(2 ** attempt * 3)


def read_outs(path: Path, season: int) -> list[list]:
    rows = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if (row.get("game_type") or row.get("season_type")) != "REG":
                continue
            if (row.get("report_status") or "").strip() != "Out":
                continue
            name = (row.get("full_name") or "").strip()
            team = (row.get("team") or "").strip()
            position = (row.get("position") or "").strip()
            try:
                week = int(float(row.get("week") or ""))
            except ValueError:
                continue
            if name and team:
                rows.append([season, week, team, name, position])
    return rows


def build(cache: Path, last_season: int, fetch=None) -> dict:
    sources, outs = [], []
    for season in range(FIRST_SEASON, last_season + 1):
        path = cache / f"injuries_{season}.csv"
        url = f"{RELEASE}/injuries_{season}.csv"
        if fetch is not None:
            fetch(url, path)
        if not path.exists() or path.stat().st_size == 0:
            raise SystemExit(f"Injury report for {season} is missing; nfl-outs.json was not changed.")
        season_rows = read_outs(path, season)
        if not season_rows:
            raise SystemExit(f"Injury report for {season} has no Out rows; nfl-outs.json was not changed.")
        outs.extend(season_rows)
        sources.append({"season": season, "url": url, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    outs.sort(key=lambda r: (r[0], r[1], r[2], r[3], r[4]))
    return {
        "schema": "coach-outs-v1",
        "license": "CC BY 4.0",
        "licenseUrl": "https://creativecommons.org/licenses/by/4.0/",
        "source": "nflverse injuries",
        "sources": sources,
        "note": (
            "Regular-season report_status Out only. Doubtful and Questionable are not Out. "
            "A row is the weekly report, used as the pregame list for that week. "
            "The box score of that week is not used."
        ),
        "outs": outs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "model" / ".cache")
    parser.add_argument("--season", type=int, required=True, help="Latest season to include.")
    parser.add_argument("--out", type=Path, default=ROOT / "assets" / "nfl-outs.json")
    parser.add_argument("--download", action="store_true", help="Fetch fresh CSVs for the latest season first.")
    args = parser.parse_args()

    def fetch(url: str, path: Path) -> None:
        if not args.download:
            return
        # Only the latest season changes. Earlier seasons stay as cached.
        season = int(path.stem.rsplit("_", 1)[1])
        if season != args.season and path.exists() and path.stat().st_size:
            return
        download(url, path)

    payload = build(args.cache, args.season, fetch)
    args.out.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")
    last = payload["outs"][-1]
    print(json.dumps({"rows": len(payload["outs"]), "latestSeason": last[0], "latestWeek": last[1]}))


if __name__ == "__main__":
    main()
