"""Save ESPN's public opening and closing game lines for 2023-2026.

Logged-out, free, no key: sports.core.api.espn.com competition odds.
Raw replies are cached in model/.cache/espn-odds/. The compact table is
research/market-anchor/espn-lines.json. A game with no reply stays missing.
"""

from __future__ import annotations

import csv
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "model" / ".cache"
RAW = CACHE / "espn-odds"
OUT = CACHE / "espn-lines.json"  # not committed: ESPN odds have no open license
URL = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{id}/competitions/{id}/odds"
SEASONS = range(2023, 2027)


def _num(text):
    try:
        if text is None:
            return None
        value = str(text).strip().replace("+", "")
        if value.upper() in {"EVEN", "EV"}:
            return 100.0
        return float(value)
    except ValueError:
        return None


def _am(block, key):
    """American value of block[key] (alternateDisplayValue is American)."""
    if not isinstance(block, dict):
        return None
    item = block.get(key)
    if not isinstance(item, dict):
        return None
    return _num(item.get("american") or item.get("alternateDisplayValue"))


def fetch(espn_id: str) -> dict | None:
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / f"{espn_id}.json"
    if path.exists():
        try:
            return json.loads(path.read_text())
        except ValueError:
            pass
    request = urllib.request.Request(URL.format(id=espn_id), headers={"User-Agent": "coach-research"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                data = json.loads(response.read())
            path.write_text(json.dumps(data))
            time.sleep(0.15)
            return data
        except Exception:  # noqa: BLE001 - a miss stays missing
            time.sleep(2 * (attempt + 1))
    return None


def parse(data: dict) -> dict | None:
    """Pre-game provider only (the 'Live Odds' item is in-game)."""
    for item in (data or {}).get("items") or []:
        name = str((item.get("provider") or {}).get("name") or "")
        if "live" in name.lower():
            continue
        home = item.get("homeTeamOdds") or {}
        away = item.get("awayTeamOdds") or {}
        out = {"provider": name}
        for stage in ("open", "close"):
            h, a = home.get(stage) or {}, away.get(stage) or {}
            out[stage] = {
                "homeSpread": _am(h, "pointSpread"),
                "homeSpreadOdds": _am(h, "spread"),
                "awaySpreadOdds": _am(a, "spread"),
                "homeMoneyline": _am(h, "moneyLine"),
                "awayMoneyline": _am(a, "moneyLine"),
                "total": _am(item.get(stage) or {}, "total"),
                "overOdds": _am(item.get(stage) or {}, "over"),
                "underOdds": _am(item.get(stage) or {}, "under"),
            }
        return out
    return None


def main() -> None:
    games = []
    with (CACHE / "games.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("game_type") != "REG" or int(row["season"]) not in SEASONS:
                continue
            if not row.get("home_score") or not row.get("espn"):
                continue
            games.append(row)
    from concurrent.futures import ThreadPoolExecutor

    table = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        replies = list(pool.map(lambda row: fetch(row["espn"]), games))
    for row, data in zip(games, replies):
        parsed = parse(data) if data else None
        if parsed:
            table[row["game_id"]] = parsed
    OUT.write_text(
        json.dumps(
            {
                "schema": "coach-espn-lines-v1",
                "source": "ESPN public odds API (logged out, no key): " + URL,
                "note": "Opening and closing spread, total and moneyline from the single pre-game provider ESPN lists. Missing games are left out.",
                "games": table,
            },
            indent=0,
            sort_keys=True,
        )
        + "\n"
    )
    print("games", len(games), "with lines", len(table))


if __name__ == "__main__":
    sys.exit(main())
