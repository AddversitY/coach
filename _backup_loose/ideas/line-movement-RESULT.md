# Line-movement retest: result

*A comparison, not a pick.* Run on 2026-12-14 in worktree `wlm` (branch `linemove-1797260546`, base `599b4f8`). Nothing was committed or pushed. No Odds API call was made and no credits were spent. The candidate stays **OFF**: `LINE_MOVEMENT_CANDIDATE = False` in `model/line_movement_retest.py`, and no live code reads a line-movement term.

## Verdict

**Nothing ships. The timing-verified result is unavailable, and the exploratory ESPN comparison does not beat main on any market.**

| Variant | Spreads | Totals | Moneyline |
|---|---|---|---|
| **Timing-verified open-to-close move (2025 and 2026)** | **unavailable** | **unavailable** | **unavailable** |
| Exploratory: open-to-close move, all ESPN opens (no time stamps) | `beats_main_each_season` = **False** | **False** | **False** |
| Exploratory: open-to-close move, ESPN BET weekly opens only (no time stamps) | **False** (2026 unavailable) | **False** (2026 unavailable) | **False** (2026 unavailable) |
| Late moves at T-24h / 6h / 3h / 90m / 30m / 10m | **unavailable**: no 2025 snapshot exists, and 2026 has 1 to 14 games per checkpoint | same | same |
| Props (any movement) | **unavailable**: no 2025 prop prices, so no two-season test. 2026 counts are in the coverage table | | |

- **Why the ESPN rows are exploratory:** ESPN gives no time stamp for its open or its close, so it is not verified that either was available by kickoff. Losing to main, or a shuffled placebo, cannot establish that. No other free source in the repo has time-stamped opens and closes for 2025 or for most of 2026, so the timing-verified result is **unavailable** in both seasons.

- **Spreads (exploratory):** worse than main in both seasons on both scores. In 2025 it is worse by 2.6 bootstrap SEs.
- **Moneylines (exploratory):** worse than main in both seasons.
- **Totals (exploratory):** better in 2025 and clearly worse in 2026.
- **ESPN BET opens only (exploratory):** the totals move is better in 2025 by 0.8 SE. ESPN has no weekly 2026 opener, so 2026 is **unavailable** and the gate fails.

## What was tested

- **Main:** Coach's served game chance exactly as the weekly scorecard grades it.
  - `tools/accuracy_scorecard.game_lines`: Coach's Line v2 from the nflverse close, rest and travel only, with a walk-forward fit trained only on weeks before the game.
  - My replay matches the committed `assets/accuracy-scorecard.json` on **574 of 574** graded 2026 game rows.
  - Main's 2025 and 2026 rows: spreads 271 / 187, totals 272 / 194, moneylines 271 / 193.
- **Candidate:** main plus one fitted line-movement term on the log-odds scale.
  - The week-by-week fit is `model/gate_math.py` (`fit_offset`, ridge 1 on a standardized input, at least 120 earlier rows, same-week games never used).
  - 2023 and 2024 rows only train the fit. Main has no out-of-sample forecast for them, so their baseline is the nflverse no-vig close.
  - The candidate and main season scores match `gate_math.score_column`: the same scored counts, the same fold list, and Brier and log loss for both within 1e-12 (unit-tested, and checked on the real run).
- **Features:** one per market, fixed before any 2025 or 2026 score was read.
  - Spreads: open home line minus close home line (points toward home).
  - Totals: close total minus open total.
  - Moneyline: no-vig home log-odds at the close minus at the open.
- **Open and close source:** ESPN's public odds API (logged out, no key, free).
  - Fetched with the repo's own `research/market-anchor/fetch_espn_openers.py`: 1,010 requests, 1,009 games with lines.
  - The raw replies are cached in `model/.cache/` (gitignored) and are not committed, because ESPN odds carry no open license.
  - `research/line-movement-retest/results.json` holds only derived scores and counts.
- **Gate:** `gate_math.beats_main_each_season(candidate, main)` on unrounded per-season scores.
  - Strictly lower Brier **and** log loss in 2025 **and** in 2026, at least 80 rows per season.
  - Each comparison is paired: main and candidate are scored on the same games.

## Data coverage

### Timed checkpoints (Coach's saved price snapshots, `assets/price-history.json`)

The snapshots start on **2026-11-19T19:00:40Z** and cover 73 games in 2026 weeks 11 through 15: 12 in week 11, 16 in week 12, 14 in week 13, 15 in week 14 and 16 in week 15.

- A snapshot time counts only where a book quoted both sides of a game market at that time: both teams on the moneyline, mirror spread lines, or over and under at one total.
- A game counts for a checkpoint when such a snapshot was taken no later than the checkpoint and no more than max(10 min, half the checkpoint) before it.
- "Move" means the **same book and market** also quoted both sides at an earlier time.
- "Graded" means the game also has a final score.

| Checkpoint | 2025 games | 2026 games with checkpoint | 2026 with a same-book, same-market earlier quote (move) | 2026 move + result |
|---|---:|---:|---:|---:|
| T-24h | unavailable (0) | 14 | 14 | 14 |
| T-6h | unavailable (0) | 9 | 9 | 9 |
| T-3h | unavailable (0) | 8 | 8 | 8 |
| T-90m | unavailable (0) | 1 | 1 | 1 |
| T-30m | unavailable (0) | 1 | 1 | 1 |
| T-10m | unavailable (0) | 7 | 7 | 7 |

- No checkpoint was scored. The fit needs 120 earlier rows, a season needs 80 scored rows, and 2025 has none at all.
- **0** time-stamp violations among the selected snapshots: no chosen snapshot is after its checkpoint, and no paired earlier quote is at or after the chosen one. This covers only the snapshots the table selects, not every row in the file.

### Open-to-close (ESPN)

| Season | ESPN provider (games) | Rows with a move: spreads / totals / moneyline | Role |
|---|---|---|---|
| 2023 | Bet 365 238, Caesars 34 (no open spread) | 0 / 2 / 2 | train only |
| 2024 | ESPN BET 245, Bet 365 26 | 241 / 242 / 245 | train only |
| 2025 | ESPN BET 177 (weeks 1–12), DraftKings 95 (weeks 12–18) | 268 / 270 / 257 | test |
| 2026 | DraftKings 194 (weeks 1–14) | 187 / 194 / 193 | test |

- ESPN publishes no time stamp for any open.
- ESPN BET opens are weekly openers (`research/market-anchor/README.md`).
- The DraftKings "open" looks like a look-ahead line. It is a mean 2.89 points from the 2026 close, against 1.19 to 1.22 for ESPN BET in 2024 and 2025. 21 of the 194 DraftKings games in 2026 moved 7 or more points, against 1 ESPN BET game in 2024.

### Props

| Source | 2025 | 2026 |
|---|---|---|
| Saved Odds API prop prices (`price-history.json`) | unavailable (0) | 1,797 prop sides priced, **0** with two or more saved times |
| `prop-pricing.json` alerts | unavailable | 3 alerts, 3 with a scored closing-line comparison, 0 with a result in the alert |
| `prop-consensus.json` alerts | unavailable | 11 alerts, 11 with a scored closing-line comparison (`clv` against the book consensus), 0 with a result in the alert |
| `prop-crossline.json` alerts | unavailable | 13 alerts, 8 with a scored closing-line comparison, 0 with a result in the alert |
| `prop-pricing.json` scorecard rows (one-hour consensus chance, closing consensus chance, final stat) | unavailable | 43 rows: 43 with a one-hour chance, 36 with a closing chance, 32 with a final result, **32 with all three** (the one-hour and closing chances differ on all 32) |
| Two-sided prop closes (scorecard) | unavailable (`propScoresBySeason.2025` has 0) | 911 rows, but with no earlier price to move from |

- The alert counts are closing-line comparisons for logged alerts, not movement-versus-result tests.
- The 32 scorecard rows are the only saved prop sample with an earlier chance, a closing chance and a result. They are counted here, not scored. They are all from 2026, so the two-season prop gate stays **unavailable**.

## Per-season scores, main vs candidate (games)

- Values are shown to 7 decimals. The gate read the unrounded values.
- Δ is candidate minus main, so a negative Δ is better.
- SE is the whole-week bootstrap standard error (2,000 draws, fixed seed).
- β is the game-weighted mean of the fitted coefficient per standardized unit: each scored game's fold coefficient, averaged over games. (`score_column`'s `meanBeta` averages over folds instead.)
- Main is scored on the same rows as the candidate, so its n can be a little below main's full count.

### Exploratory: all ESPN opens (no time stamps)

| Market | Season | n | Main Brier | Candidate Brier | Main log loss | Candidate log loss | ΔBrier (SE) | Δlog loss (SE) | β |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Spreads | 2025 | 268 | 0.2501862 | 0.2518116 | 0.6935198 | 0.6967780 | +0.0016254 (0.0006284) | +0.0032582 (0.0012597) | −0.0147 |
| Spreads | 2026 | 187 | 0.2494365 | 0.2497432 | 0.6920198 | 0.6926495 | +0.0003068 (0.0012795) | +0.0006297 (0.0025687) | +0.0404 |
| Totals | 2025 | 270 | 0.2514148 | 0.2509575 | 0.6959776 | 0.6950667 | −0.0004573 (0.0018226) | −0.0009110 (0.0036668) | −0.1266 |
| Totals | 2026 | 194 | 0.2510308 | 0.2540257 | 0.6952123 | 0.7012740 | +0.0029949 (0.0016874) | +0.0060617 (0.0034124) | −0.0454 |
| Moneyline | 2025 | 257 | 0.2112749 | 0.2124390 | 0.6076196 | 0.6100110 | +0.0011640 (0.0007566) | +0.0023914 (0.0016959) | +0.0567 |
| Moneyline | 2026 | 193 | 0.2117546 | 0.2126017 | 0.6122203 | 0.6141877 | +0.0008471 (0.0006142) | +0.0019674 (0.0014497) | +0.0362 |

`beats_main_each_season`: spreads **False**, totals **False**, moneyline **False**.

### Exploratory sensitivity: ESPN BET weekly opens only (no time stamps)

| Market | Season | n | Main Brier | Candidate Brier | Main log loss | Candidate log loss | ΔBrier (SE) | Δlog loss (SE) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Spreads | 2025 | 176 | 0.2506792 | 0.2521562 | 0.6945063 | 0.6974685 | +0.0014770 (0.0008738) | +0.0029622 (0.0017516) |
| Totals | 2025 | 177 | 0.2513441 | 0.2498234 | 0.6958367 | 0.6927830 | −0.0015207 (0.0019221) | −0.0030537 (0.0038714) |
| Moneyline | 2025 | 176 | 0.2062656 | 0.2081960 | 0.5993163 | 0.6036078 | +0.0019304 (0.0008949) | +0.0042914 (0.0020926) |
| All three | 2026 | unavailable | | | | | | |

`beats_main_each_season`: **False** for all three, because 2026 is missing. The 2025 totals gain is inside one SE.

### Props

**Unavailable** in 2025 and 2026 for the gate. 2025 has no saved prop prices. 2026 has 32 `prop-pricing.json` rows with a one-hour chance, a closing chance and a final result, but no 2025 counterpart, so no two-season test can run. There are no main or candidate prop scores to report.

## Leakage checks

1. **Week order.** Each market has 32 walk-forward folds (12 for ESPN BET only). **0** folds trained on the test week or a later one.
2. **Main's own fits.** **0** of the 2025 and 2026 test rows use a v2 walk-forward fit trained through the game's week or later.
3. **What the close does here.**
   - The target is the game result: home cover at the nflverse closing line, over at the closing total, home win.
   - The nflverse close sets that grading threshold and is main's input. The ESPN close is half of the candidate's move input.
   - Nothing predicts the closing line or closing-line value. A CLV test of these moves was not run.
   - The move is meant to be known at kickoff, when main is made. ESPN gives no time stamps, so that is **not verified** (check 5). This is why the ESPN comparison is exploratory.
4. **Checkpoint selection** uses only two-sided snapshots taken at or before the checkpoint, paired with an earlier two-sided quote from the same book and market: **0** violations among the selected snapshots. Kickoff is the schedule's time, not the feed's, because the feed's start time drifts after kickoff.
5. **ESPN timing cannot be verified.**
   - ESPN gives no time stamp for its open or close. The in-game "Live Odds" provider is excluded.
   - ESPN's close matches the nflverse close on only some games:

     | Season | Spreads same as nflverse | Totals same as nflverse |
     |---|---:|---:|
     | 2024 | 105 of 245 | 108 of 245 |
     | 2025 | 164 of 269 | 179 of 270 |
     | 2026 | 155 of 194 | 160 of 194 |

   - If an ESPN open or close had been taken after kickoff, it could leak in the candidate's favor. The candidate's losses do not show that the inputs were available on time, and neither does the placebo. Timing is **unverified**, so the timing-verified result is **unavailable** in 2025 and 2026.
6. **Placebo.** The same moves were shuffled among games of the same week and rerun:

   | Market | 2025 ΔBrier | 2026 ΔBrier |
   |---|---:|---:|
   | Spreads | +0.0000182 | +0.0034749 |
   | Totals | +0.0008836 | +0.0009883 |
   | Moneyline | +0.0023927 | −0.0024070 |

   The shuffled moneyline "won" 2026 by more than the real move won anything. Season-level differences of this size are mostly noise, which is why the gate needs both seasons. A placebo checks noise, not timing.
7. **Gate math.** The scores were taken from a copy of `score_column` that keeps per-row predictions. `matchesGateMathScoreColumn` is true for every market and variant. That flag compares the scored count per season, the full fold list (test week, newest training week, training size), and Brier and log loss for both candidate and main, within 1e-12.

## Caveats

- The ESPN open-to-close comparison is exploratory: none of its opens or closes has a time stamp.
- 2026 open-to-close rows all use DraftKings "opens" with no time stamp. They are probably look-ahead lines, so the 2026 test is of "early line to close", not "weekly open to close".
- Main's history uses hindsight-free walk-forward weights. Its inputs are the close plus rest and travel, as the scorecard says.
- Only one feature per market was tried, to keep multiple testing low. Crossing 3 or 7, steam, Pinnacle-vs-retail gaps and reverse line movement were not scored.
  - Steam and Pinnacle-vs-retail exist only in the 2026 snapshots.
  - Public percentages are unavailable (`docs/PUBLIC_SHARP.md`).

## Recommendation (a comparison, not a pick)

- **Keep main as is.** `LINE_MOVEMENT_CANDIDATE` stays False, and the served chance does not use any movement term.
- The app can keep saying how a saved line moved, as context. That sentence does not change a chance.
- **Late checkpoint moves cannot pass the current gate:**
  - 2025 never had time-stamped snapshots.
  - 2026 has 1 to 14 games per checkpoint, starting in week 11.
  - Keeping the existing snapshot capture running (inside the free-plan caps in `tools/line_timing.py`) is the only way to build that sample.
- **Prop movement needs saved prices at two times plus graded results.** Today no prop side has two saved times.
- No betting signal is claimed. A signal would separately need 200 scored bets that beat the close, with the low end of the range above zero.

## Files (uncommitted, in `wlm`)

- `model/line_movement_retest.py`: the experiment. Re-run with `python research/market-anchor/fetch_espn_openers.py` (needs `model/.cache/games.csv`, the nflverse schedule), then `cd model && python line_movement_retest.py`.
- `model/test_line_movement_retest.py`: 26 unit tests (feature signs, missing values stay missing, equality with `score_column` on every compared field, fold order, checkpoint time stamps, two-sided same-book pairing, prop log and scorecard-row counts, placebo, default-off).
- `research/line-movement-retest/results.json`: every number above, including coverage.
- `docs/MATCHUPS.md`: a short section with this result.

Tests after the review fixes (`/workspace/coach-devloop/runtests.sh /workspace/coach-devloop/wlm`): tools 378/378 OK, model 220/220 OK, worker 241/241 OK. The rerun reproduced every earlier score, bootstrap SE, placebo result and checkpoint count exactly.

The new worktree had no `hosting/node_modules`, so the worker suite first showed 11 failures (`ERR_MODULE_NOT_FOUND: fast-xml-parser`). I symlinked `hosting/node_modules` to the main checkout's installed packages (same `package-lock.json`, same base commit). The devloop script already excludes `hosting/node_modules` from commits.
