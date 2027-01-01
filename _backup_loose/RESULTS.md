# Model-proposal walk-forward (2025 and 2026)

Date: Saturday, December 5, 2026 (America/New_York)

Repo: AddversitY/coach, current GitHub main `aad69c7` (PR 72 scoring fixes, already merged). Fresh clone at `/workspace/model-proposals-wf/repo`. The proposals were applied only on a local worktree at `/workspace/model-proposals-wf/patched`. Nothing was merged, pushed, or promoted, and feature-gate thresholds were not changed.

The patch under test is `/workspace/model-audit/model-proposals.patch`. It changes Elo pass/run matchup signs, stops neutral-site games from overwriting a team's home longitude, wraps travel across the date line, counts defender snaps in the feature-gate injury input, and reads late-kickoff weather from the next calendar day.

## Recommendation

**Leave the patch off.** Do not merge it. There is no `/workspace/model-proposals-wf/ready.patch`.

The shipping rule is that a change goes in only if week-based walk-forward Brier and log loss are both strictly better than current main in 2025 and in 2026. Coach's Line v2 (the number on the game cards) meets that bar in 2025 and misses it in 2026, by a very small amount. Claude Opus 5.5 reviewed the numbers and agreed the test is out of sample and the leave-it-off call is right under that rule. Opus also said the v2 difference is smaller than the noise in both seasons, so this should not be read as proof that the patch is meaningfully worse — only that it did not clear the rule.

## How the test was run

Both sides used the same local nflverse cache (no downloads). 2026 is a partial season: regular-season weeks 1–13, 180 completed games.

- **Coach's Line v2** uses `walk_forward_v2`. To score a week, ridge scales and Platt calibration are fit only on earlier weeks. Same-week games are not in the training set. The function raises an error if a test-week game leaks into training. Scoring starts after 400 training games, in 2015. There were 195 folds on both paths.
- **Elo ratings** use `elo_backtest.walk_forward`. Ratings and the weekly fits use only earlier weeks. 2025 and 2026 were the test seasons.
- Metrics were recomputed from per-game rows on the **same game IDs** in both paths. In every season the two sides scored exactly the same games, and the cover/over labels matched.
- Brier and log loss are on decided covers only (pushes left out). v2 projection error is the mean absolute error of the projected home margin. Elo projection error is reported as both RMSE and MAE.

Python tests on the patched tree: 339 tools tests and 133 model tests, all passed.

Claude Opus 5.5 reviewed the design and recomputed the figures from the per-game files. Full notes: `/workspace/model-proposals-wf/out/opus_review.txt`.

## Coach's Line v2 (game cards)

Same games on both paths. 2025: weeks 1–18, regular season only. 2026: weeks 1–13.

| Season | Games (decided covers) | Metric | Current main | Patch | Patch minus main | Winner |
| --- | ---: | --- | ---: | ---: | ---: | --- |
| 2025 | 272 (271) | Brier | 0.24995385 | 0.24993690 | −0.00001695 | Patch |
| 2025 | 272 (271) | Log loss | 0.69305476 | 0.69302084 | −0.00003392 | Patch |
| 2025 | 272 | Projection error (MAE, points) | 9.71996 | 9.71787 | −0.00209 | Patch |
| 2025 | 272 | Closing-line MAE | 9.72243 | 9.72243 | 0 | Tie |
| 2026 | 180 (173) | Brier | 0.24896741 | 0.24896809 | +0.00000067 | Main |
| 2026 | 180 (173) | Log loss | 0.69108143 | 0.69108280 | +0.00000137 | Main |
| 2026 | 180 | Projection error (MAE, points) | 9.34973 | 9.34951 | −0.00023 | Patch |
| 2026 | 180 | Closing-line MAE | 9.30556 | 9.30556 | 0 | Tie |

Totals (over Brier, over log loss, and total MAE) were identical in both seasons. The late-kickoff weather fix only matters when the four-hour kickoff window crosses midnight, which almost never happens, so this test did not really evaluate that fix.

Every 2025 and 2026 margin prediction moved a little (average absolute change about 0.03 points). No game's cover chance moved by more than about 0.004. Opus estimated the standard error of the Brier difference at about 0.000025 in 2025 and 0.000036 in 2026, larger than the observed gaps.

Pooled 2015–2026 v2 scores (2,853 decided covers) slightly favor the patch (Brier 0.25023 → 0.25020, log loss 0.69361 → 0.69356, MAE 9.812 → 9.808). That is not the shipping rule, which requires both individual seasons.

## Elo ratings (pass/run sign fix)

Same games on both paths. 2025 includes the playoffs (weeks 19–22), which is why Elo has 285 games and v2 has 272. The two tables should not be compared to each other.

| Season | Games (decided covers) | Metric | Current main | Patch | Patch minus main | Winner |
| --- | ---: | --- | ---: | ---: | ---: | --- |
| 2025 | 285 (284) | Cover Brier | 0.25099215 | 0.25127788 | +0.00028573 | Main |
| 2025 | 285 (284) | Cover log loss | 0.69513351 | 0.69570627 | +0.00057276 | Main |
| 2025 | 285 | Over Brier | 0.25165562 | 0.24996008 | −0.00169554 | Patch |
| 2025 | 285 | Over log loss | 0.69647072 | 0.69306658 | −0.00340414 | Patch |
| 2025 | 285 | Margin RMSE | 12.83622 | 12.79754 | −0.03868 | Patch |
| 2025 | 285 | Margin MAE | 10.12439 | 10.11554 | −0.00885 | Patch |
| 2025 | 285 | Total RMSE | 13.70037 | 13.31523 | −0.38514 | Patch |
| 2026 | 180 (173) | Cover Brier | 0.24850404 | 0.24863204 | +0.00012800 | Main |
| 2026 | 180 (173) | Cover log loss | 0.69015415 | 0.69041044 | +0.00025628 | Main |
| 2026 | 180 | Over Brier | 0.25459387 | 0.25337367 | −0.00122020 | Patch |
| 2026 | 180 | Over log loss | 0.70236833 | 0.69990029 | −0.00246803 | Patch |
| 2026 | 180 | Margin RMSE | 12.03765 | 12.00771 | −0.02993 | Patch |
| 2026 | 180 | Margin MAE | 9.40684 | 9.47292 | +0.06608 | Main |
| 2026 | 180 | Total RMSE | 14.38694 | 13.84598 | −0.54096 | Patch |

Cover Brier and log loss got worse in both seasons, so the Elo sign fix also fails the shipping rule. Overs and total RMSE improved in both seasons, which is the clearest real effect in the test (the old sum features had the wrong sign). In 2026, margin RMSE improved and margin MAE got worse; Opus said that split is expected because the margin model is fit by least squares, and the MAE swing is within noise.

## Opus's review

Opus confirmed:

- The walk-forward is out of sample and free of week leakage for both v2 and Elo.
- The metrics and the same-game comparison recompute correctly from the per-game files.
- Leaving the patch unmerged is the right call under the both-seasons Brier-and-log-loss rule.
- The v2 gaps are smaller than the noise in both seasons, so the write-up should not treat 2026 as a meaningful loss.
- Identical totals mean the weather fix was not really tested.
- The patch was tested as a bundle, so this run cannot assign credit to one part. The defender-snap change also affects only the feature gate, not the v2 card number.

One caveat Opus flagged and that still applies to both sides: v2's historical walk-forward uses archived weather at kickoff, which is slightly more information than a live card has from a forecast.

## Files

- Results: `/workspace/model-proposals-wf/RESULTS.md` (this file)
- Compact numbers: `/workspace/model-proposals-wf/out/comparison.json`
- Per-game rows: `/workspace/model-proposals-wf/out/v2_baseline.json`, `v2_patched.json`, `elo_baseline.json`, `elo_patched.json`
- Opus review: `/workspace/model-proposals-wf/out/opus_review.txt`
- Tests: `/workspace/model-proposals-wf/out/test_tools.log`, `test_model.log`
- No ready-to-merge patch was written.
