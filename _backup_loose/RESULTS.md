# Out-of-sample game scorecard, per-season model gate, Week 13 grades

Date: Wednesday, December 9, 2026 (America/New_York)
Repo: AddversitY/coach, latest `main` = `22ee81a` (includes PR 74 / `51fc0fe`).
Patch: `/workspace/oos-scorecard/ready.patch` (11 files, +982 / −51). `git apply --check` is clean on `22ee81a`, and every test passes with the patch applied to a fresh copy of main.
Nothing was pushed or merged. Box git push is not authenticated.

Everything here is a comparison with the books' closing prices. It is not a pick. No bankroll, units, Kelly or edge claims.

## 1. Honest out-of-sample game numbers

Method: week-based walk-forward. Each game in week W is graded with the Coach's Line v2 nudge weights and recalibration from the fit that saw only weeks before W (`trainedThrough` < W). The closes are nflverse closes (every graded game in both seasons used `closeSource: nflverse`). The scores are decided games only (pushes are left out). Book = no-vig close on the same line. Lower Brier and log loss are better. The data is the nflverse cache refreshed Dec 9 (2026 = Weeks 1–13, through Monday night).

"Lean" means the side Coach's chance put above 50%, graded at the closing line. It is a record, not a betting result: at −110 a side needs about 52.4% to break even.

### 2025 (Weeks 1–18)

| Market | Games | Coach Brier | Book Brier | Coach log loss | Book log loss | Lean record | Closer (Coach / book) |
|---|---:|---:|---:|---:|---:|---|---|
| Spreads | 271 (+1 push) | 0.2502 | 0.2496 | 0.6935 | 0.6923 | 136–135 (50.2%) | 133 / 138 |
| Totals | 272 | 0.2511 | 0.2504 | 0.6953 | 0.6940 | 121–151 (44.5%) | 130 / 142 |
| Moneyline | 271 (+1 push) | 0.2124 | 0.2121 | 0.6100 | 0.6094 | n/a | 51 / 66 |

### 2026 (Weeks 1–13)

| Market | Games | Coach Brier | Book Brier | Coach log loss | Book log loss | Lean record | Closer (Coach / book) |
|---|---:|---:|---:|---:|---:|---|---|
| Spreads | 186 (+7 pushes) | 0.24935 | 0.24933 | 0.69184 | 0.69180 | 100–86 (53.8%) | 97 / 89 |
| Totals | 193 | 0.2507 | 0.2501 | 0.6945 | 0.6934 | 100–93 (51.8%) | 91 / 102 |
| Moneyline | 192 (+1 push) | 0.2123 | 0.2119 | 0.6134 | 0.6124 | n/a | 35 / 44 |

Priced props for the 2026 season: 879 lines, Coach Brier 0.25112 vs book 0.25111. The props are not affected by this change: their chance was saved before kickoff.

**Bottom line:** graded honestly, Coach is slightly behind the books' no-vig close in every market in both seasons, on both Brier and log loss. The 2026 spreads gap is tiny (0.00002 Brier). Every gap is far smaller than the week-to-week noise. Coach has not beaten the close yet.

### What the old in-sample scorecard showed (same games, main code)

| Season / market | Old Coach Brier (in-sample) | New Coach Brier (out-of-sample) | Book |
|---|---:|---:|---:|
| 2026 spreads | 0.24903 (looked better than the book) | 0.24935 | 0.24933 |
| 2026 moneyline | 0.21187 (looked better than the book) | 0.21231 | 0.21190 |
| 2026 totals | 0.25061 | 0.25069 | 0.25012 |
| 2025 spreads | 0.25003 | 0.25016 | 0.24959 |

The leak was real, and it flattered Coach. The "Coach beat the book on 2026 spreads and moneylines" impression goes away once the grading is honest.

## 2. Model gate: each season on its own

- `gate_math.beats_main_each_season(candidate, main)` is new. It passes only when, in each of 2025 and 2026 on its own, the candidate's Brier and log loss are both strictly lower than main's. Each season needs at least 80 scored games, finite values and no ties. A pooled win never counts.
- `adopt_v2` (v1 vs v2 on the game cards) used one pooled 2015–2026 comparison. It now needs the per-season win as well. Switching back is also a model change: once v2 is on the cards (read from the committed `assets/nfl-model.json`), it stays unless v1 beats it the same way in each season.
- The feature gate (`decide_model`) was already per-season against the close. Its tests now also cover the "pooled win, one season loses" case.
- Result on today's data (v2 cover-chance walk-forward vs v1):
  - 2025: v1 Brier 0.25125 / LL 0.69567; v2 0.24995 / 0.69306 (271 games each).
  - 2026: v1 0.25032 / 0.69384; v2 0.24946 / 0.69207 (186 games each).
  - v2 wins both seasons, so the game cards do not change.
- `nfl-model.json` will publish `v2.walkForward.seasonScores` for v1 and v2 per season, plus the rule text.

## 3. Week 13 (Thu Dec 3 – Mon Dec 7, 2026; 14 games)

Game lines are out-of-sample, at the nflverse close.
- **Sunday only (12 games):** spreads lean 3–9, books closer on 10. Totals lean 7–5, books closer on 7. This matches the Sunday report.
- **Full week (14 games):** spreads lean 4–10, Coach Brier 0.2546 vs book 0.2421, books closer on 11. Totals lean 8–6, Brier 0.2491 vs 0.2491 (a tie), closer 7 / 7.

**Monday night, Cowboys 10 at Seahawks 36** (graded with the fit through Week 12). The nflverse close was Seattle −5.5, total 50.5. Pre-game snapshots had shown −6.5 / 51.5, but those were not the close.
- Spread: Coach gave Seattle a 48.4% chance to cover, the book 50.5%. Coach leaned Dallas +5.5. Seattle won by 26, so the lean missed and the book was closer.
- Total: Coach gave the over 51.0%, the book 51.6%. Coach leaned over. The total was 46, so the lean missed. The book's chance was further off than Coach's here.
- Moneyline: Coach gave Seattle 67.2%, the book 68.5%. Seattle won, and the book was closer.
- In the separate suggestion log, the "under 51.5" row (chance 50.3%) is graded a win, and its closing-line value against the market was −0.026.

**Props from the suggestion log** (Coach's chance as saved; graded against nflverse box scores):

| Game | Player / market | Lines logged | Actual | Result |
|---|---|---|---:|---|
| JAX at CHI | Chris Rodriguez Jr. rush yds UNDER 46.5 / 47.5 / 49.5 | 3 | 17 | 3 hits |
| DET at ATL | Jared Goff pass yds: OVER 255.5 / 256.5 / 257.5, UNDER 256.5 / 257.5 / 259.5 (across books, both sides) | 6 | 258 | 4 hits, 2 misses |
| HOU at PIT | Nico Collins receptions OVER 4.5 | 1 | 3 | miss (CLV −0.032) |
| HOU at PIT | Woody Marks receptions OVER 1.5 / OVER 2.5 | 2 | 2 | 1 hit (CLV −0.041), 1 miss (CLV −0.057) |
| DAL at SEA (MNF) | Dak Prescott pass yds OVER 248.5 / 257.5 / 258.5 | 3 | 193 | 3 misses |
| DAL at SEA (MNF) | Sam Darnold rush yds OVER 6.5 / 7.5 / 9.5 | 3 | 8 | 2 hits (CLV −0.050, −0.042), 1 miss (CLV −0.060) |

- **Totals:** 18 logged lines, 10 hits and 8 misses.
- **Closing-line value:** it is available on 6 rows, and all 6 are negative: each price was worse than the close.
- **Goff:** the log suggested both sides of nearly the same number. That is worth a look later.
- **Priced-prop scorecard rows:** Keon Coleman (BUF at NE) receptions 1.5 and receiving yards 19.5 are **unavailable**. He has no Week 13 box-score row in nflverse.
- These are 18 rows, far short of the 200 needed. Nothing is promoted.

Script: `scripts/grade_week13_props.py`. Output: `out/week13_props.json`.

## 4. What changed in code (`ready.patch`)

- `model/nfl_model_v2.py`:
  - `walk_forward_v2` records each fold's scales and Platt fit (`fold_params`, with `trainedThrough`) and the per-season Brier and log-loss sums.
  - Playoff weeks get unscored folds, and the scored numbers are unchanged.
  - The final published fit is recorded as the last fold.
  - `adopt_v2` uses the per-season gate and the incumbent rule.
  - The plain-language summary text is updated.
- `model/nfl_model.py`: v1 walk-forward per-season sums.
- `model/gate_math.py`: `season_scores_json` and `beats_main_each_season`.
- `model/train.py`:
  - Publishes `v2.walkForward`: the folds for the newest 2 test seasons plus the published fit (about 15 KB), `trainedThrough`, `seasonScores` and `adoptionRule`.
  - Passes the per-season scores and the incumbent to `adopt_v2`.
- `tools/accuracy_scorecard.py`:
  - Each game uses the newest fit with `trainedThrough` before its week. Rows carry `source: walk-forward-v2`, `outOfSample: true` and `trainedThrough`.
  - Old `served-v2` rows are regraded once fits exist. A newer eligible fit regrades a stored row.
  - A finished game with a usable close but no eligible fit is not graded (`reason: no-fit`, with a plain sentence, also named on mixed weeks).
  - Malformed or non-finite fits and sigma are skipped. A close needs a valid chance, and a line on spreads and totals.
  - The lean record covers spreads and totals only, with a `leanNote`.
  - The notices say "walk-forward backtest … rest and travel only … comparison, not a pick". `sampleStatus` and `modelAsOf` are added.
  - **Safe rollout:** while `assets/nfl-model.json` has no `walkForward` block (the committed file today), the scorecard keeps grading the old way. Lines are labelled `outOfSample: false` and `sampleStatus: in-sample-pending-refit`, so nothing goes blank.
- `docs/SELF_GRADING.md`: the method and the gate rule are updated.
- Tests: new and updated tests across the scorecard, v2, v1, gate and train.
- No change to assets, the Dart app, or the Worker. The Flutter parser ignores the new fields; Flutter is not installed on the box, so CI checks the app.

## 5. Tests (box, with the patch)

- Python tools: **357 / 357 pass** (`python3 -m unittest discover -s tools -t tools`)
- Python model: **133 / 133 pass** (`python3 -m unittest discover -s model -t model`)
- Worker (hosting): **241 / 241 pass** (`node --test *.test.mjs`)
- `tools/feature_gate.py --check`: "Production features match the registry."
- End-to-end check:
  - With the committed model file, the scorecard keeps all 1,458 lines and is labelled in-sample-pending-refit.
  - With a model file that has the walk-forward block, all 579 game lines are regraded out-of-sample and match the tables above.

## 6. Reviews and which model did what

- **Grok 4.7 (this executor):**
  - Design and all coding.
  - Data refresh (nflverse 2026 files), the walk-forward runs, the scorecard recomputation and Week 13 grading.
  - Applying the review fixes, the tests and the patch.
- **Claude Opus 5.5, high effort: leakage and stats review** (`reviews/opus_review.txt`).
  - Verdict: no leak. Every graded game uses weights fit only on earlier weeks, on every path (regular weeks, Week 1, Thursday refits, Platt, rest, sigma and caps, close revisions).
  - Fixed from its notes:
    - The merge order would have blanked the scorecard (now legacy mode).
    - "Out of sample" overclaimed (the wording now says walk-forward backtest, design set Nov 2026, rest and travel only).
    - The lean record was misleading (now spreads and totals only, never blended, with a note).
    - Playoff weeks had no folds (added).
    - The retention comment, the v2 summary wording and missing tests.
  - Not fixed (follow-ups):
    - Compare v1 and v2 on paired game ids with a bootstrap SE. Today both have 271 and 186 decided games per season, but the ids were not cross-checked.
    - The graded chance is a cut-down v2 (QB, injury and weather are zero) while the Platt fit was learned with them. This may push totals slightly; a better fix is to publish the walk-forward per-game predictions.
    - Totals are not gated (this predates the change).
    - The longitude issue for international games is not a leak and predates the change.
- **GPT-6.2 Sol, high effort, code review round 1** (`reviews/sol_review.txt`): 7 items, all fixed except the longitude note:
  - A stale fit was kept frozen.
  - The migration dropped all grades.
  - No-fit was raised without a usable close, and the reason was hidden on mixed weeks.
  - Malformed or NaN fits were accepted.
  - The fold retention was off.
  - Test gaps.
- **GPT-6.2 Sol, medium effort, round 2** (`reviews/sol_review2.txt`): 5 items, all fixed:
  - The gate could flip v2 back to v1 without v1 winning (now the incumbent rule).
  - NaN sigma.
  - A stored close with no line.
  - Legacy rows were not labelled.
  - The no-fit reason did not reach the app sentence.
  - Its sandbox could not run the full suites because temp files were blocked. I ran them here.
- **Gemini 4 Neon:** not used. No file or log was big enough to need it.

## 7. After merge (needed for the honest numbers to show in the app)

1. Run the **"Coach's Line"** workflow (`.github/workflows/nfl-model.yml`, workflow_dispatch) on main. It refits and commits `assets/nfl-model.json` with the new `v2.walkForward` block.
2. The next price-history run (every 30 minutes) then regrades every game line out-of-sample.
3. Until step 1 runs, the scorecard shows the old grades, clearly labelled in-sample. If nobody dispatches it, the next scheduled refit is Friday Dec 11 at 9 AM ET (if the Thursday game is behind) or Tuesday Dec 15 at 9 AM ET.

## 8. Suggested PR

**Title:** Scorecard: grade every game out of sample (week walk-forward) and require a per-season win to switch models

**Description:**
> The accuracy scorecard graded past games with Coach's Line v2 weights that were refit on every finished game, so past weeks were in-sample (noted in PR 72). The trainer now publishes the weights each week was graded with in the week-based walk-forward (`v2.walkForward.folds`, each with `trainedThrough`), including playoff weeks and the published fit. The scorecard grades each game with the newest fit that ended before its week, labels every game line `outOfSample` / `trainedThrough`, regrades old in-sample lines, and leaves a game ungraded (`no-fit`) rather than use a fit that saw it. Until the model file has the new block, the scorecard keeps the old lines labelled `in-sample-pending-refit`.
>
> Honest numbers (nflverse closes, decided games; Coach vs book no-vig close, Brier): 2025 spreads 0.2502 vs 0.2496, totals 0.2511 vs 0.2504, moneylines 0.2124 vs 0.2121. 2026 (Weeks 1–13): spreads 0.24935 vs 0.24933, totals 0.2507 vs 0.2501, moneylines 0.2123 vs 0.2119. Log loss tells the same story. Coach is slightly behind the close everywhere; the earlier in-sample view made 2026 spreads and moneylines look better than the book.
>
> Model gate: `adopt_v2` now needs v2's Brier and log loss to be strictly lower than v1's in 2025 and in 2026 each on its own (`gate_math.beats_main_each_season`). A pooled win never counts, and switching back needs v1 to win the same way. On today's data v2 wins both seasons, so the cards are unchanged.
>
> The lean record (side above 50%) is added for spreads and totals only, labelled as not a betting record. Docs updated. Tests: tools 357/357, model 133/133, worker 241/241. Reviewed by Claude Opus 5.5 (leakage: none found) and GPT-6.2 Sol (two rounds; all real issues fixed).
>
> After merge, run the "Coach's Line" workflow once so the model file gains the walk-forward block.
>
> This is a comparison, not a pick.

## Files

- `ready.patch`: the change
- `scripts/run_fits.py`, `scripts/base_loaders.py`: local v1/v2 walk-forward from the cache
- `scripts/honest_numbers.py`: rebuilds the 2025 and 2026 scorecard numbers
- `scripts/grade_week13_props.py`: Week 13 prop grades
- `out/fits2.json`, `out/honest_final.json`, `out/insample_main.json`, `out/week13_props.json`: raw results
- `reviews/`: the helper-model reviews
