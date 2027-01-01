# IDEA 1 result: market-preserving totals calibration with verified forecast weather

*A comparison, not a pick.* Run on 2026-12-12 in worktree `wi1` (branch `idea-1-1797111641`, base `599b4f8`). Nothing was committed or pushed. Both variants stay **OFF** in live predictions.

## Verdict

| Comparison (market = total) | `beats_main_each_season` on the retrospective replay | `verified_result` (pregame provenance) |
|---|---|---|
| Variant A (zero-adjustment fallback) vs main | **True**: Brier and log loss strictly lower in 2025 and 2026 | **unavailable**: 0 verified pairs |
| Variant B (forecast-weather offset) vs main | **False**: worse in both seasons | **unavailable**: 0 verified pairs |
| Variant B vs Variant A (incremental) | **False**: worse in both seasons | **unavailable** |

**Decision: nothing ships.**

- **Variant A** clears the numeric gate, but the margin is tiny. It changes 2 of 272 games in 2025 and 1 of 194 in 2026. Each difference is about one bootstrap standard error. It **loses** in both sensitivity seasons, 2023 and 2024.
- The spec requires `verified_result()` to accept the result before any switch. It returns **unavailable** here: nflverse closes have no quote receipt time, and main's history uses hindsight inputs. Under the spec rule "if Variant A passes while Variant B fails, only the fallback qualifies for consideration", A is a candidate for consideration only. It is not promoted.
- **Variant B** fails. There are no forecast receipts anywhere on this machine, so every game fell back to the no-vig close, and B became "the book alone". **Weather evidence is unavailable**: no game was weather-adjusted.

## Per-season scores, 2025 and 2026 (paired, identical decided games, pushes excluded)

Unrounded values went to the gate. They are shown here to 7 decimals. Differences are candidate minus main, so negative means the candidate is better. SE is the whole-week bootstrap standard error (2,000 draws, fixed seed).

### Variant A vs main

| Season | n | Main Brier | A Brier | Main log loss | A log loss | ΔBrier (SE) | Δlog loss (SE) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025 | 272 | 0.2483439 | 0.2483433 | 0.6899584 | 0.6899572 | −0.0000006 (0.0000006) | −0.0000011 (0.0000011) |
| 2026 | 194 | 0.2489899 | 0.2489447 | 0.6910031 | 0.6909125 | −0.0000453 (0.0000443) | −0.0000905 (0.0000886) |

### Variant B vs main

| Season | n | Main Brier | B Brier | Main log loss | B log loss | ΔBrier (SE) | Δlog loss (SE) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025 | 272 | 0.2483439 | 0.2504056 | 0.6899584 | 0.6939591 | +0.0020618 (0.0024527) | +0.0040007 (0.0050326) |
| 2026 | 194 | 0.2489899 | 0.2501704 | 0.6910031 | 0.6934879 | +0.0011805 (0.0035428) | +0.0024848 (0.0072017) |

### Variant B vs Variant A (Variant A on the left)

| Season | n | A Brier | B Brier | A log loss | B log loss | ΔBrier (SE) | Δlog loss (SE) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2025 | 272 | 0.2483433 | 0.2504056 | 0.6899572 | 0.6939591 | +0.0020624 (0.0024527) | +0.0040019 (0.0050327) |
| 2026 | 194 | 0.2489447 | 0.2501704 | 0.6909125 | 0.6934879 | +0.0012257 (0.0035391) | +0.0025754 (0.0071942) |

All three comparisons had pushes 0, unmatched 0 and excluded 0 in both 2025 and 2026.

### Sensitivity, 2023 and 2024 (not part of the gate)

| Comparison | Season | n | Main Brier | Candidate Brier | Main log loss | Candidate log loss |
|---|---|---:|---:|---:|---:|---:|
| A vs main | 2023 | 270 | 0.243325 | 0.243612 | 0.679582 | 0.680156 |
| A vs main | 2024 | 269 | 0.251775 | 0.251822 | 0.696954 | 0.697046 |
| B vs main | 2023 | 270 | 0.243325 | 0.250069 | 0.679582 | 0.693286 |
| B vs main | 2024 | 269 | 0.251775 | 0.249779 | 0.696954 | 0.692706 |

Variant A loses both 2023 and 2024 on both scores. Pushes: 2 in 2023, 3 in 2024.

## Counts

- **Variant A**: probabilities replaced by the exact no-vig price on "zero adjustment" games:
  - 2023: 8 of 272
  - 2024: 5 of 272
  - 2025: 2 of 272
  - 2026: 1 of 194

  Every other game kept main's probability. Of those zero-sum games, 0 had an unavailable input (`zero_with_unavailable_inputs` = 0).
- **Inputs main read as zero because they were missing, on scored games**: one weather input in 2026, none in the other seasons. These are counted separately from measured zeros.
- **Variant B**:
  - Forecast receipt files: 0.
  - Games with a verified pregame forecast: 0.
  - Weather-adjusted games: 0 in every season.
  - B fits: 196 test weeks, 0 with a fit, because there were fewer than `MIN_TRAIN` = 120 eligible rows.
  - Every game's reason was `weather_unavailable`, so B returned the no-vig price.
- **Price unavailable**: 1 game in 2017 had no two-sided total price. Main used its 0.5 stand-in; both variants left it unavailable, so it is unmatched. There were none in 2023–2026.
- **`verified_result` rejections**: every record in every comparison was rejected as `no_quote_receipt`: 2,943 main records and 2,942 candidate records.

## What was implemented

- **`model/nfl_model_v2.py`** (research only, `TOTAL_CANDIDATE = None`):
  - `total_adjustments()`
  - `fit_forecast_weather()`: `gate_math.fit_offset` with the market log-odds fixed at one, training-only SD, no mean subtraction, no intercept and no Platt. It returns None below `MIN_TRAIN` rows or for an invalid scale or fit.
  - `over_probability_asof(variant="fallback" | "forecast_weather")`: `p` comes from `no_vig_probability(over_odds, under_odds)`. A missing price gives `None`, never 0.5. Variant A returns `p` exactly when the scaled and capped total nudges sum to zero, and labels the zero `zero_adjustment` or `zero_with_unavailable_inputs`. Variant B returns `p` exactly for a missing forecast, a zero input or no fit.
- **`model/build_features.py`** — `forecast_total_asof(games, cache, cutoffs)`:
  - Reads `tools/wind_forecast.py` `load_forecasts(receipt_store(cache), fetch=False, cutoff_hours=…)`. Games are grouped by kickoff-to-cutoff hours, and each game's prediction cutoff must be strictly before kickoff.
  - Uses `kickoff_forecast()` and `replay_roof()` underneath.
  - Requires wind, temperature and a complete four-hour precipitation total, and checks every lead time against the cutoff.
  - Produces `x = weather_total_points(wind, temp, precip, True)`.
  - A game with no cutoff gets no forecast.
- **`model/accuracy_replay.py`** (new): `build_asof_rows()`, `walk_weeks()`, `compare_market()`, `verified_result()`, and the `run_idea1()` experiment runner.
  - `compare_market` uses `paired_scores.paired_report` → `gate_blocks(report, "total")` → `gate_math.beats_main_each_season(candidate, main, seasons=(2025, 2026))`.
  - `paired_scores.release_evidence()` and `train.choose_version()` are unchanged.
- **`tools/accuracy_scorecard.py`**: a disabled branch, `TOTAL_FALLBACK_CANDIDATE = False`.
  - `_margin_residual(..., unavailable=)` names the unsaved total inputs: weather, injury and QB.
  - `game_lines(..., total_fallback=)` grades the no-vig total when the total residual is zero.
  - Points are unchanged.
- **`lib/domain/coach_line_v2.dart`**: a disabled branch in `projectVersion2()` (`totalFallbackCandidate = false`, `totalFallback`, `marketOverNoVig`). With a missing price, the branch leaves the over chance null instead of reading 0.5.
- **Tests**:
  - `model/test_accuracy_replay.py` (28 tests): variant math; fits on earlier weeks only; changing later forecasts and results leaves earlier predictions unchanged; a late receipt is ignored; a later receipt does not change an earlier prediction; incomplete precipitation, a dome, an undecided retractable roof, no cutoff, a cutoff at kickoff and a naive cutoff are all rejected; nothing is downloaded; ties fail; a short season fails; an unverified win stays unavailable.
  - `tools/test_accuracy_scorecard.py` (+3 tests).
  - `test/coach_line_v2_test.dart` (+3 tests).
- **Test run** (`/workspace/coach-devloop/runtests.sh /workspace/coach-devloop/wi1`):

  ```
  TOOLS: Ran 381 tests OK
  MODEL: Ran 222 tests OK
  WORKER: tests 241, pass 241, fail 0
  ```

## How it was run

`cd model && python3 accuracy_replay.py --out …`

- **Data**: free nflverse files (schedule, play-by-play, snap counts, injuries) and the free Open-Meteo archive, cached under `model/.cache` (gitignored). No Odds API call and no credentials were used.
- **Frozen inputs**: one download, then every arm read the same files. `games.csv` sha256 `b06ee353a1440a3c120ac0e79a6cd61203be9c6165d9476ab2964b048ed3bd6c`.
- **Rows**: 3,489 v2 rows for 2014–2026, trained through 2026 week 14.
- **Main**: `walk_forward_v2` unchanged (minimum 400 training rows; weekly scales and Platt fits from earlier weeks only).
- **Determinism**: the run was repeated, and both runs gave identical numbers.
- **Raw output**: `/workspace/coach-devloop/ideas/idea-1-results.json`.

## Caveats (read before using any number above)

- **All four seasons are retrospective, not release evidence.**
  - The nflverse consensus close has no receipt time, so no prediction cutoff can be proven.
  - Main's history uses the eventual starting quarterbacks, archived weather that includes hours after kickoff, and injury reports whose timing is not checked.
  - Variant A inherits those inputs, because it keeps main's probability except on zero-sum games.
- **The main reproduction is today's rerun of main's code, not the published file's predictions.**
  - Its margin scales match the published final fit in `assets/nfl-model.json` exactly (same 3,489 games).
  - Its total scales do not. Weather is 1.1330 here vs 0.9155 published; injuryTotal is −1.2663 vs −1.0568. The total calibration also differs.
  - The likely cause is different archived weather between today's fetch and the published run. That was not confirmed, so the cause is **unavailable**.
  - Both arms used the same frozen rows, so the paired comparison is like-for-like.
  - Cross-check: main's 2025 total score here (Brier 0.248344, log loss 0.689958, n=272) matches the Dec 5 market-anchor study's served v2 total (0.24834, 0.68996).
  - Cross-check: B's book-only scores (2025 Brier 0.250406 / log loss 0.693959; 2026 0.250170 / 0.693488) match the scorecard diagnostic quoted in CONSENSUS.md.
- **No game-level forecast receipts or roof decisions exist in this checkout or on this machine.** Receipts cannot be backfilled: a forecast downloaded now is after kickoff for every finished game, and the spec forbids substituting archived observations or later-retrieved forecasts. **The forecast-weather effect is unmeasured (unavailable)**, not shown to be zero. The Dec 5 study's forecast-weather gain still has no leakage-free replication.
- **Dart**: no Dart or Flutter SDK is installed on this box. The Dart branch and its three tests were written to match the Python, but they were **not compiled or run**.
- **Worker tests**: the worker suite needed `hosting/node_modules`. This worktree had none, and 11 tests failed with `ERR_MODULE_NOT_FOUND: fast-xml-parser`. I linked the main checkout's installed modules, as the other worktrees do, with no install and no network. With that link, all 241 tests pass.

## Leakage checks done

- Every week's weather fit uses only games with `(season, week)` strictly before the test week. This is asserted in code and tested.
- Main's per-week scales come from `walk_forward_v2`'s own `fold_params`.
- Forecast receipts:
  - Lead hours are checked against the cutoff, and a receipt after the cutoff is never read.
  - Adding a later receipt does not change an earlier prediction.
  - Incomplete four-hour precipitation is rejected.
- Roofs: a retractable roof without a saved decision received by the cutoff is unknown, and the game gets `p`.
- No observed-weather fallback; the code is `fetch=False` and a test fails if anything downloads.
- Training and testing use the same weather availability rule.
- Changing later forecasts and results does not change earlier weeks' Variant B predictions (tested).
- A missing two-sided price stays unavailable; main's 0.5 stand-in is never read.

## Next evidence needed (not done here)

- Variant B can only be tested after `tools/weather_watch.py` / `wind_forecast.load_forecasts` have saved pregame receipts, and retractable-roof decisions, for at least 80 decided games per test season. This is weeks of collection, not a backfill.
- Variant A needs `verified_result` to accept both sides: a quote source with receipt times, and main's inputs with verified timing. Until then it stays a research branch.
