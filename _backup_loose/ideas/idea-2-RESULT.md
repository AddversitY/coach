# IDEA 2 result: correct travel geography and retest spread accuracy

*A comparison, not a pick.* Run on 2026-12-12 in worktree `wi2` (branch `idea-2-1797115100`, base `599b4f8`). Nothing was committed or pushed. The candidate stays **OFF** everywhere: `TRAVEL_CANDIDATE = None` in Python, `TRAVEL_CANDIDATE = False` in the scorecard, and `correctedTravelCandidate = false` in Dart.

## Verdict

| Comparison (market = spread, home line = `-market_margin`) | `beats_main_each_season` on the retrospective replay | `verified_result` (pregame provenance) |
|---|---|---|
| **Corrected travel vs main** (the primary test) | **True**: Brier and log loss strictly lower in 2025 and 2026 | **unavailable**: 0 verified pairs |
| Corrected vs main, Melbourne excluded (diagnostic) | True | unavailable |
| Travel removed entirely vs main (diagnostic) | True | unavailable |
| Corrected vs travel removed (diagnostic) | False: corrected is worse in 2025, better by a hair in 2026 | unavailable |
| `feature_gate` registry rule, corrected `travel_zones` (cover and win vs the close) | False: fails 2026 cover, and win in both 2025 and 2026 | n/a |

**Decision: nothing ships. The candidate stays disabled.**

- **The numeric gate passes, but this is not release evidence.**
  - The spec requires `verified_result()` to accept both sides. It returns **unavailable**: nflverse closes have no quote receipt time, so every record (2,943 per side) was rejected as `no_quote_receipt`. Main's history also uses hindsight QB, weather and injury inputs.
- **The margins are tiny and inside the noise.**
  - 2025: ΔBrier −0.0000171 with SE 0.0000246.
  - 2026: ΔBrier −0.0000611 with SE 0.0000541.
  - Both are under about 1.1 bootstrap standard errors.
  - Corrected travel **loses 2024** on both scores and wins 2023.
- **Removing travel entirely does as well or better.**
  - Against main, "travel removed" also passes the gate in 2025 and 2026, with larger 2025 gains.
  - Head to head, corrected travel is worse than no travel in 2023, 2024 and 2025. It is better only in 2026, by 0.0000030 Brier (SE 0.0002923).
  - The data does not show that correctly measured travel adds accuracy.
- **The registry promotion of `travel_zones` does not replicate.**
  - With main's buggy geography, `travel_zones` passes the registry rule (cover and win, 2025 and 2026, against the close).
  - With corrected geography it fails three of the four blocks. This confirms CONSENSUS.md's finding that the promotion came from the defect.
  - Per the spec, that registry coefficient was never stacked on v2, and this result does not change the served model.
- **Melbourne alone does not drive the v2 result.** With `2026_01_SF_LA` dropped from both sides, the gate still passes (2026 ΔBrier −0.0000363, SE 0.0000508).

## Per-season scores, main vs corrected travel (primary comparison)

Paired on identical decided games, pushes excluded. Values are shown to 7 decimals; the gate read the unrounded values. Differences are candidate minus main, so negative means the candidate is better. SE is the whole-week bootstrap standard error (2,000 draws, fixed seed).

| Season | n | Main Brier | Corrected Brier | Main log loss | Corrected log loss | ΔBrier (SE) | Δlog loss (SE) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **2025** | 271 | 0.2499538 | 0.2499368 | 0.6930548 | 0.6930206 | −0.0000171 (0.0000246) | −0.0000342 (0.0000491) |
| **2026** | 187 | 0.2495470 | 0.2494859 | 0.6922409 | 0.6921186 | −0.0000611 (0.0000541) | −0.0001223 (0.0001082) |
| 2023 (sensitivity) | 258 | 0.2505661 | 0.2505425 | 0.6942803 | 0.6942332 | −0.0000236 (0.0000580) | −0.0000471 (0.0001161) |
| 2024 (sensitivity) | 268 | 0.2505417 | 0.2506001 | 0.6942315 | 0.6943482 | +0.0000584 (0.0000426) | +0.0001168 (0.0000853) |

Pushes: 2025 had 1, 2026 had 7, 2023 had 14 and 2024 had 4. Unmatched and excluded games were 0 in every season. The 2026 data runs through week 14.

`gate_math.beats_main_each_season(candidate, main, seasons=(2025, 2026))` = **True** (each test season has n ≥ 80, with Brier and log loss both strictly lower).

## Diagnostics

### Travel removed entirely, refit vs main

| Season | n | Main Brier | No-travel Brier | Main log loss | No-travel log loss | ΔBrier (SE) | Δlog loss (SE) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025 | 271 | 0.2499538 | 0.2498532 | 0.6930548 | 0.6928535 | −0.0001006 (0.0000978) | −0.0002013 (0.0001957) |
| 2026 | 187 | 0.2495470 | 0.2494888 | 0.6922409 | 0.6921239 | −0.0000582 (0.0002813) | −0.0001170 (0.0005631) |
| 2023 | 258 | 0.2505661 | 0.2504259 | 0.6942803 | 0.6939997 | −0.0001402 (0.0001538) | −0.0002807 (0.0003077) |
| 2024 | 268 | 0.2505417 | 0.2505923 | 0.6942315 | 0.6943327 | +0.0000506 (0.0001072) | +0.0001012 (0.0002145) |

### Corrected vs travel removed (travel removed on the left)

| Season | n | No-travel Brier | Corrected Brier | No-travel log loss | Corrected log loss | ΔBrier (SE) | Δlog loss (SE) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025 | 271 | 0.2498532 | 0.2499368 | 0.6928535 | 0.6930206 | +0.0000836 (0.0000886) | +0.0001671 (0.0001773) |
| 2026 | 187 | 0.2494888 | 0.2494859 | 0.6921239 | 0.6921186 | −0.0000030 (0.0002923) | −0.0000053 (0.0005851) |
| 2023 | 258 | 0.2504259 | 0.2505425 | 0.6939997 | 0.6942332 | +0.0001166 (0.0001358) | +0.0002336 (0.0002718) |
| 2024 | 268 | 0.2505923 | 0.2506001 | 0.6943327 | 0.6943482 | +0.0000078 (0.0000837) | +0.0000156 (0.0001676) |

### Melbourne excluded (corrected vs main)

2023, 2024 and 2025 are identical to the primary table; Melbourne is a 2026 game.

| Season | n | Main Brier | Corrected Brier | Main log loss | Corrected log loss | ΔBrier (SE) | Δlog loss (SE) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2026 | 186 | 0.2495669 | 0.2495305 | 0.6922807 | 0.6922079 | −0.0000363 (0.0000508) | −0.0000728 (0.0001017) |

Gate: True.

### `tools/feature_gate.py` registry test, rerun offline (2022–2026 rows)

`score_column(rows, "travel_zones", baseline, outcome)` is the same call `score_registry` makes for this feature, with `_guard_folds`. Cover and win were scored separately against the closing no-vig chance. The registry file was not written.

| Travel | Market | Season | n | Brier | Close Brier | Log loss | Close log loss |
|---|---|---|---:|---:|---:|---:|---:|
| main | cover | 2025 | 271 | 0.249247 | 0.249587 | 0.691639 | 0.692321 |
| main | cover | 2026 | 186 | 0.248046 | 0.249327 | 0.689178 | 0.691802 |
| main | win | 2025 | 271 | 0.212082 | 0.212139 | 0.609231 | 0.609383 |
| main | win | 2026 | 192 | 0.211276 | 0.211797 | 0.611229 | 0.612153 |
| corrected | cover | 2025 | 264 | 0.249183 | 0.249583 | 0.691510 | 0.692312 |
| corrected | cover | 2026 | 187 | **0.249817** | 0.249408 | **0.692782** | 0.691963 |
| corrected | win | 2025 | 264 | **0.212997** | 0.212826 | **0.611134** | 0.610781 |
| corrected | win | 2026 | 193 | **0.211567** | 0.211356 | **0.611772** | 0.611261 |

Main passes all four blocks. Corrected fails three (bold = worse than the close). In main's rows, `travel_zones` for Melbourne is 17.79688; corrected, it is 0.24205. The corrected sample is 7 rows smaller in 2025 because of the venue conflicts described below.

## Counts

- **Melbourne `2026_01_SF_LA`**:
  - Main: 17.79688 zones, capped at +1.0 point.
  - Corrected: SF trip −6.2031 zones, LA trip −6.4452 zones, relative +0.24205 zones, which is under the 1.5-zone threshold, so 0 points.
  - Main also set LA's home longitude to Melbourne after this game.
- **v2 regular and postseason games whose travel input changed (corrected vs main)**:

  | Season | Changed | Out of |
  |---|---:|---:|
  | 2014 | 11 | 267 |
  | 2015 | 11 | 267 |
  | 2016 | 8 | 267 |
  | 2017 | 9 | 267 |
  | 2018 | 7 | 267 |
  | 2019 | 15 | 267 |
  | 2020 | 5 | 269 |
  | 2021 | 7 | 285 |
  | 2022 | 6 | 284 |
  | 2023 | 7 | 285 |
  | 2024 | 9 | 285 |
  | 2025 | 4 | 285 |
  | 2026 | 11 | 194 |

  Every scored forecast can still move, because the scales and calibration are refit.
- **Corrected travel status**:
  - `ok` for every game except these:
    - 2014: 32 `base_unknown`. These are the first weeks of the data, before a team's first recorded home game. They get 0 points, never a guess.
    - 2020: 1 `venue_conflict`.
    - 2025: 7 `venue_conflict`.
  - No `venue_unknown`: the verified Estadio Banorte alias covers the one name missing from `STADIUMS`.
- **Venue conflicts** (game flagged Neutral, but the recorded stadium is the home team's own base, so travel is unavailable):
  - **All 7 of 2025's international regular-season games**: `2025_01_KC_LAC`, `04_MIN_PIT`, `05_MIN_CLE`, `06_DEN_NYJ`, `07_LA_JAX`, `10_ATL_IND`, `11_WAS_MIA`.
    - The free nflverse file names the home team's own stadium for each of them, so the real venue is **unavailable** from the saved data.
    - I did not fill it in from memory.
    - Main read them as ordinary home games (non-zero travel on 3 of them: −0.557, +0.722, +0.856).
  - **Super Bowl LV `2020_21_KC_TB`** was really played at Tampa Bay's own stadium, so this label is a false positive of the rule. It is unscored postseason, and Kansas City's 0.80-zone trip would have given 0 points anyway.
- **2026 international games**:
  - Main gave +1.0 (the cap) on 7 of them: London ×3, Paris, Madrid, Munich and Melbourne.
  - It also gave +0.78 on the Rio game.
  - Corrected gives 0 on all 8: relative trips are −1.36 to +0.92 zones.
  - Mexico City `2026_11_MIN_SF` gives −0.67 under corrected. Main gave 0 there, because the geocoder had no "Estadio Banorte".
- **Final published-style margin scales** (trained through 2026 wk 14):

  | Fit | QB | Injury | Rest | Travel |
  |---|---:|---:|---:|---:|
  | Main | 0.27657 | 0.24182 | 0.05227 | 0.59668 |
  | Corrected | 0.27676 | 0.24507 | 0.07290 | 0.62160 |
  | Travel removed | 0.26898 | 0.24262 | 0.09385 | 0 |

  Total scales are unchanged, because travel is not a total input.

## What was implemented (all research-only, default off)

- **`model/required_inputs.py`**:
  - `wrapped_zones(site, base)`: `((site − base + 180) % 360 − 180) / 15`, or None when a coordinate is missing.
  - `relative_travel(game_lon, away_base, home_base)`: the away trip minus the home trip, or None.
  - `HomeBases`: dated home longitudes.
    - Only finished, non-neutral home games at a domestic venue set a base.
    - Neutral and international games never set one, nor does an unknown neutral flag.
    - `base(team, day)` reads only entries dated on or before that day.
    - `RELOCATIONS` applies the Rams (2016-01-12), Chargers (2017-01-12) and Raiders (2020-01-22) moves from those dates. These are the public league approval or announcement dates; they are hard-coded facts, not repo data.
  - `corrected_travel()` returns the zones plus a reason: `ok`, `venue_unknown`, `neutral_unknown`, `base_unknown` or `venue_conflict`.
- **`model/weather.py`**:
  - `VENUE_ALIASES` and `scheduled_venue(name, stadium_id)`.
  - Estadio Banorte maps to Azteca Stadium only when the stadium ID is `MEX00`. That is verified: all four earlier Azteca games and the Banorte game carry `MEX00` in games.csv.
  - `STADIUMS` itself is unchanged, so main's weather and travel do not move.
- **`model/nfl_model_v2.py`**:
  - `points_from_zones()`: the same 1.5-zone threshold, 0.35 multiplier and ±1 cap, extracted. `travel_margin_points()` now calls it, and gives the same output, which is tested on a grid.
  - `GameContext` gains `played_on`, `neutral` and `venue`. They default to None, and main never reads them.
  - `assemble_v2(..., travel="main" | "corrected" | "none", travel_log=)` replaces only the travel input.
  - The home-base state updates only after each week. Live team bases use `HomeBases` under the candidate.
- **`model/build_features.py`**:
  - `_lookup()` keeps `stadium_id` and the neutral flag from nflverse `location`.
  - `contexts_for()` attaches the date, neutral flag and scheduled venue.
  - `attach_longitudes()` now uses `dataclasses.replace`, so the new fields survive. Main's `game_lon` is unchanged.
- **`tools/feature_gate.py`**:
  - `load_schedule()` keeps `stadium_id` and the neutral flag.
  - `build_rows()` and `walk_games()` take `travel="main" | "corrected"` and a `travel_log`; bases update after each week. The default is main.
- **`tools/accuracy_scorecard.py`** (`TRAVEL_CANDIDATE = False`):
  - `points_from_zones`, with `travel_points` refactored to use it, unchanged in output.
  - `corrected_travel_points()` rebuilds home bases from schedule rows before kickoff, at the game's scheduled venue.
  - `schedule_from_csv` keeps stadium and neutral status.
  - `_fold_bits(travel_candidate=True)` drops the published final team map.
  - `_margin_residual(travel_game=)` and `game_lines(travel_candidate=)` complete the disabled branch.
- **`lib/domain/coach_line_v2.dart`** (`correctedTravelCandidate = false`):
  - `pointsFromZones`, `wrappedZones`, `relativeTravel` and `correctedTravelZones`.
  - `travelMarginPoints` is refactored onto `pointsFromZones`.
  - `projectVersion2(venueLongitude:, neutralSite:, correctedTravel:)` holds the disabled branch.
- **`model/accuracy_replay.py`** (new):
  - `build_asof_rows()` (spread), `walk_weeks()`, `compare_market()`, `verified_result()`, `registry_diagnostic()` and `run_idea2()`.
  - The chain is `paired_scores.paired_report` → `gate_blocks(report, "spread")` → `gate_math.beats_main_each_season(candidate, main, seasons=(2025, 2026))`.
  - `walk_weeks` also refuses any fold whose newest training week is not strictly before its test week.
  - `paired_scores.release_evidence()` and `train.choose_version()` are unchanged.
- **Tests**:
  - `model/test_travel_candidate.py` (28):
    - The date-line wrap on Melbourne (17.79688 → 0.24205).
    - Both teams' travel at neutral venues.
    - Neutral, international and domestic-neutral appearances do not move a base.
    - Domestic games after an international game use the real base.
    - Relocations, including before the first home game in the new city.
    - Missing coordinates are unavailable.
    - The week freeze.
    - Later venue changes or results do not alter earlier rows.
    - Unplayed games do not confirm a base.
    - The alias needs the verified ID, and `STADIUMS` is untouched.
    - Main ignores the new fields.
    - Venue fields survive `attach_longitudes`, with no download.
  - `model/test_accuracy_replay.py` (12): the spread as-of rows; ties fail; a short season fails; one bad season fails; an unverified win stays unavailable; a late receipt is rejected; folds see earlier weeks only; changing a later week leaves earlier forecasts unchanged.
  - `tools/test_travel_gate.py` (11): the feature-gate and scorecard candidate paths, including the defects main keeps.
  - `test/coach_line_v2_test.dart` (+5): the same fixture numbers as Python.
- **Test run** (`/workspace/coach-devloop/runtests.sh /workspace/coach-devloop/wi2`):

  ```
  TOOLS: Ran 389 tests OK
  MODEL: Ran 234 tests OK
  WORKER: tests 241, pass 241, fail 0
  ```

  `python3 tools/feature_gate.py --check` also passes: production features match the registry.

## How it was run

`cd model && python3 accuracy_replay.py --out …`

- **Data**: the same frozen cache as IDEA 1. `model/.cache` is hard-linked from `wi1`, and `train.download` is wrapped so nothing is re-downloaded. These are free nflverse files plus the Open-Meteo archive. No Odds API call, no credentials, and no forecast fetch.
- **Frozen inputs**:
  - `games.csv` sha256 `b06ee353a1440a3c120ac0e79a6cd61203be9c6165d9476ab2964b048ed3bd6c`.
  - 3,489 v2 rows for 2014–2026, trained through 2026 week 14.
  - All three arms (main, corrected, removed) are built from the same contexts. Only the travel input differs.
- **Main**: `walk_forward_v2` unchanged, with a minimum of 400 training rows and weekly ridge scales and Platt cover calibration fit on earlier weeks only. Its final margin scales match the published `assets/nfl-model.json` v2 scales exactly (qb 0.276572, injury 0.241823, rest 0.052267, travel 0.596683), with the same trained-through week.
- **Candidate**: the same `walk_forward_v2` on corrected rows, so the scales and cover calibration are refit on corrected earlier weeks.
- **Determinism**: the run was repeated, and every number was identical.
- **Raw output**: `/workspace/coach-devloop/ideas/idea-2-results.json`.

## Caveats (read before using any number above)

- **All seasons are retrospective, not release evidence.** The nflverse consensus close has no receipt time. Main and the candidate both use eventual starting QBs, archived weather and unchecked injury timing.
- **2025 international venues are unavailable in the free schedule.**
  - The file flags 7 games Neutral but names the home team's stadium.
  - The candidate marks their travel unavailable (0 points) rather than guess.
  - Which venues they were really played at is not in the repo or the cache, so an "as actually played" 2025 result is **unavailable**.
  - The rule also mislabels Super Bowl LV, which has no effect on points.
- **Scorecard branch**: it rebuilds bases only from the schedule rows the scorecard loads (the season's regular-season games). If enabled, early-season games would read `base_unknown`, which gives 0 points, until a team's first home game. It was not run on the published scorecard; it is disabled and unit-tested only.
- **Dart**: no Dart or Flutter SDK is on this box. The Dart branch and its five tests were written to the same numbers as the Python tests, but they were **not compiled or run**. Python–Dart parity is therefore unverified.
- **Worker tests**: this worktree had no `hosting/node_modules`. I symlinked the main checkout's installed modules, as `wi1` does, with no install and no network.
- **The standard errors are large relative to every difference here.** No single comparison is more than about 1.4 SE from zero.

## Leakage checks done

- Home-base state is frozen before each week and updated only after the week's games. A same-week game cannot see a base set that week (tested).
- Bases are never read from the final published team map: the scorecard candidate drops `lon`, and the v2 candidate builds `HomeBases` from earlier games.
- Date-line wrapping was verified on Melbourne in Python and (unrun) Dart.
- Both teams' trips are counted at neutral venues (tested).
- Domestic games after international appearances use the real base (tested in `assemble_v2` and `feature_gate`).
- Relocations take effect from their dates. Missing stadium coordinates are unavailable, not filled in (tested).
- Future venue changes and later results do not alter earlier rows or forecasts (tested in `assemble_v2`, `feature_gate` and `walk_weeks`).
- Every fold's newest training week is strictly before its test week. `walk_forward_v2` raises otherwise, and `walk_weeks` re-checks.
- The registry coefficient was never stacked on v2.

## Next evidence needed (not done here)

- Release evidence needs quote receipt times and verified pregame inputs on both sides. Until then, `verified_result` stays unavailable and the candidate stays off.
- The "travel removed" diagnostic suggests the travel term itself may not earn its place. Any follow-up should test dropping travel as its own candidate under the same gate, rather than promoting corrected travel.
