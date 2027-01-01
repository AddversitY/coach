# Coach accuracy-pipeline audit — Dec 5, 2026 (ET)

Repo: AddversitY/coach, `main` at `653469a` (cloned fresh; still the latest main when the patches were made).
Models used (all from the shell, on Vincent's own subscriptions):
- **Gemini 4 Neon** (`gemini-4-neon-high`, via Antigravity): read the code, workflows and big data files together.
- **Claude Opus 5.5** and **GPT-6.2 Astra**: each reviewed the statistics on its own, then each checked the other models' findings.
- **GPT-6.2 Sol**: wrote the first set of fixes. **Astra** reviewed them and asked for changes, which I made.
- **Opus**: wrote the proposed model-input fixes.

**What counts as a finding here:** a second model agreed after seeing the evidence, and in most cases I also re-ran it in code. The tag after each title says who found it and who confirmed it. Anything weaker is listed as unverified. Every number below came from running code on the repo's own files; none are estimates.

Deliverables:
- `/workspace/model-audit/fixes.patch` — 6 commits on top of main. These are safe fixes: no model weights, thresholds, promotions or data files change.
- `/workspace/model-audit/model-proposals.patch` — 2 commits that apply on top of fixes.patch. They change model inputs, so **don't merge them until the 2025 and 2026 walk-forward has been re-run.**
- Raw model reports are in `/workspace/model-audit/out/`.

Tests: `python -m unittest discover -s tools -t tools` and `python -m unittest discover -s model -t model`
- Before any change: 316 tools + 124 model tests, all pass.
- With fixes.patch: 335 + 124, all pass.
- With both patches: 339 + 133, all pass.
- The Flutter/Dart tests were not run, because there's no Flutter on this box. The Dart code wasn't changed.

---

## Ranked by impact on accuracy (or on how honestly accuracy is reported)

### 1. The 2026 "Coach vs the books" game scorecard is scored in-sample — HIGH
*Found by Opus, Astra and Neon independently. Reproduced in code.*

**What's wrong.** `tools/accuracy_scorecard.py` works out every 2026 game chance after the game. It uses the *current* Coach's Line v2 nudge weights and Platt calibration. Those are refit on every completed game, including the 2026 games being scored (`model/nfl_model_v2.py` `final_rows` / `fit_platt(cover_raw, …)`).

**The numbers.** On the 173 decided 2026 spread lines:
- Coach Brier 0.24838; the same chances with the calibration undone 0.24966; the book 0.24982.
- So about 89% of Coach's edge over the book on spreads comes from a calibration that has already seen these results. Home teams covered only 43.9% this year, and the calibration intercept (−0.055) leans the same way.
- Neon also found that all 180 spread and 180 total rows match today's model exactly. They are recomputed each run, not frozen before kickoff, even though each row is labelled `frozen: true, source: served-v2`.
- The calibration slope is pinned at its 0.25 floor. In practice that squeezes Coach's spread chance toward about 48–49% for nearly every game.

**What I fixed.** The note used to say "calibration fit through Nov 30, earlier weeks partly in-sample." It now gives the model's `asOf` date and says both the weights and the calibration are in-sample up to then.

**Needs your decision (not done).** Either save Coach's game chance before kickoff and freeze it, as priced props already do, or score each past week with the weights and calibration from that week's walk-forward fold. Until then, the season line "Coach 0.245564 vs books 0.245707" is not a forecast test.

### 2. The line-shopping "live CLV" evidence was mostly not real closes — HIGH
*Found by Neon. Confirmed by Opus and Astra. Reproduced.*

**What's wrong.** `assets/line-shop.json` reports live CLV of n=24, mean +6.7%, 90% low +4.7%, which reads as clearly beating the close. In that set:
- 7 of the 24 rows are games that hadn't kicked off yet.
- 23 of 24 "closes" were Pinnacle snapshots taken more than 3 hours before kickoff (median 6.2 h, max 48.4 h).
- Some bets were counted more than once from repeated snapshots: 24 rows, but only 16 distinct bets.

**What I fixed.** `history_clv` now skips games that haven't started. A close has to be within 180 minutes of kickoff, the same rule the scorecard and price history already use. Each bet counts once, at its first sighting, including when the same bet shows up in both Odds API snapshots and logged-out pages. On the same file, that leaves **1 valid scored bet**. The same 180-minute close now applies to the logged-out log, edge logs, QB news, weather watch and suggestion grading.

### 3. Sunday and Monday prop scorecard rows get thrown away every week — HIGH, and would first hit this Sunday
*Found by Neon. Confirmed by Opus; Astra partly confirmed it. Reproduced.*

**What's wrong.** `tools/prop_pricing.py _fill_results` marks a player "unavailable" as soon as the newest week in `nfl-player-stats.json` reaches that week. Thursday's box score (KC–LA, week 13) already makes week 13 "present." Each Sunday and Monday row of that week would therefore be dropped for good at kickoff, before its game is even played.

There are 0 scorecard rows today, so nothing has been lost yet, but the 11 week-13 Sunday games are queued.

**What I fixed.** A row becomes unavailable only when a later week is loaded, or when its own game already has box-score rows (LA and LAR count as the same team). Rows the old rule already dropped get looked at again.

### 4. Elo pass and run matchup features use the wrong sign for defense — HIGH (proposal, not merged)
*Found by Neon. Confirmed by Opus and Astra, who both traced the sign convention. I checked the code myself.*

**What's wrong.** Defense ratings are stored as EPA *allowed*, with sign +1 in the Kalman update. But `f_pass = (h_off − a_def) − (a_off − h_def)` subtracts them. That works out to (home offense + home defense) − (away offense + away defense), so a good offense and a bad defense cancel out. Example, MIN hosting DAL:
- Current formula: −0.421.
- Corrected formula: +0.041.

`f_run`, `f_pass_sum` and `f_run_sum` have the same problem. They feed `elo_backtest`, and a sign flip in the fitted weight can't fix it.

**The fix** is in `model-proposals.patch`. It changes the inputs to the Elo model, so it needs a refit and the 2025/2026 walk-forward first.

### 5. Every Rams moneyline and spread lost its side in the edge logs — MEDIUM-HIGH
*Found by Neon. Confirmed by Opus and Astra. Reproduced.*

**What's wrong.** `edge_log.normalize` renames LAR to LA, but `line_shop._side` only knows "Los Angeles Rams" under LAR. Result:
- All 264 normalized Rams-outcome rows lost their side.
- Pinnacle Rams closes went from 4 to 0.

This affected niche watch, book lag, slow book and public splits.

**What I fixed.** `_side` now looks codes up through an alias map (LA, STL, OAK, SD, JAC, WSH), and WSH was added to `_event_codes`.

### 6. Suggestion-log CLV counted the same bet up to 17 times — MEDIUM-HIGH
*Found by Opus. Confirmed by Astra and Neon. Reproduced.*

**What's wrong.** A row is added whenever the price changes, and every row was scored:
- 685 scored rows, but only 171 distinct bets; one bet appears 17 times.
- The 200-bet gate was "met" by row count.
- The 90% range was about 2.3× too narrow.
- The mean is negative today (−2.1%), so nothing was wrongly promoted.

**What I fixed.** The summary scores the first sighting per bet, ordered by real time, and reports rows and distinct bets separately. After the fix: n=166, mean −2.3%, 90% range −3.4% to −1.0%.

### 7. Kalshi comparisons were graded against non-closing or same-moment prices — MEDIUM-HIGH
*Found by Neon. Confirmed by Opus; Astra partly confirmed it. Reproduced.*

**What's wrong.** `prediction_markets.py` threw away the close timestamp. Three CAR@TB flags were "graded" against a Pinnacle snapshot taken at the same second as the flag, 28.9 hours before kickoff.

**What I fixed.** A flag is scored only against a close saved after it and within 180 minutes of kickoff. A score from a close that fails that rule is removed.

**Still open (your decision).** Book prices up to 12 hours old are compared with *live* Kalshi prices (`MAX_AGE_HOURS = 12`). Several books on the same side also count as separate bets. On the stricter closes the published number moves from n=28, +7.7% to n=18, +13.4%. **Don't read that as an edge**, because the stale-price and duplicate-book problems are still there.

### 8. The feature gate promotes on differences too small to tell from noise — MEDIUM (your decision)
*Found by Opus. Confirmed by Astra and Neon. Both Opus and Neon ran their own noise simulations.*

**What's wrong.** Promotion only needs both Brier and log loss to be lower in both seasons. There's no confidence range and no correction for testing 15 features. `travel_zones`, the one promoted feature, wins by Brier margins of 0.00006 to 0.00103, and its market-anchor ranges all include zero.

**The noise tests.** With pure-noise features, about 7–10% pass the win-only rule. The chance that at least one of 15 noise features gets promoted came out at roughly 10–14%.

**Why it's limited today.** The served weight is fit on the win market only, and it isn't currently applied to any served number.

**Not changed.** That would change the promotion rule. Suggested: require a paired, game-clustered range that excludes zero, plus a multiple-testing correction.

### 9. Neutral-site games move a team's "home" to London or Munich — MEDIUM (proposal)
*Found by Opus and Neon independently. Astra partly confirmed it. Reproduced.*

**What's wrong.** After a neutral-site "home" game, `feature_gate` and v2 treat the team as living at that stadium. Later domestic road games then get 3.5–7.5 time zones of travel: 2022_12_TB_CLE −6.22, 2023_12_NE_NYG −5.51, 2024_08_CHI_WAS −5.12, 2024_09_CHI_ARI −7.48, 2026_04_DAL_HOU −3.48. Separately, the Melbourne game computes +17.8 zones because the longitude doesn't wrap around the globe. These distort `travel_zones`, the promoted feature.

**The fix** is in `model-proposals.patch`.

### 10. Injured defenders count as zero in the injury feature — MEDIUM (proposal)
*Found by Neon. Confirmed by Opus and Astra. I checked the code.*

**What's wrong.** `feature_gate.load_snaps` reads only `offense_pct`, so defensive players have no snap history and add 0 injury points. `build_features` correctly uses the larger of offense and defense. This matters because `injury_points_diff` already beat the close on moneylines in both seasons and failed only on cover.

**The fix** is in `model-proposals.patch`. It needs the feature gate re-run.

### 11. The self-grade showed closing-line value with the wrong sign — MEDIUM
*Found by Neon. Confirmed by Opus and Astra. Reproduced.*

**What's wrong.** `price_history.build_grade` stored card minus close, but the app reads ≥ 0 as "the card's price was better." A card at 2.30 that closed at 1.83 showed as 11 points *worse*.

**What I fixed.** Positive now means the card beat the close. After the fix the h2h self-grade is +0.91 over 64 cards, where it used to show −0.91. That's still the same book's raw price with the vig left in.

### 12. The v2 backtest uses observed weather, not forecasts — MEDIUM (partly fixed)
*Found by Neon. Opus and Astra partly confirmed it.*

**What's wrong.** Training weather comes from the Open-Meteo *archive* (what actually happened) and sums rain over the game hours, while live predictions use forecasts. The feature gate already uses the previous-day forecast instead.

Also, for kickoffs at 9 PM ET or later, `weather._at_kickoff` read the morning of game day instead of after midnight. The fix for that is in `model-proposals.patch`.

**Not changed (your decision).** Switching v2 training to previous-day forecasts changes the model, so it needs the walk-forward.

**Unverified.** Neon's claim that the actual starting QB leaks into training is weak. v2 starts from the closing number, and the starter is almost always known by the close; only late scratches would leak.

### 13. v2 was adopted on pooled scores, not a win in each of 2025 and 2026 — MEDIUM (your decision)
*Found by Astra. Confirmed by Neon. I checked the code.*

**What's wrong.** `adopt_v2` compares pooled Brier and log loss across all walk-forward seasons. It never checks each test season separately, so a gain in one season can hide a loss in the other. Whether v2 actually loses either season is **unverified**, because those per-season numbers aren't saved.

**Suggested.** Save per-season paired scores and require both seasons to win.

### 14. Prop evidence counts copies of the same prop — MEDIUM (not fixed)
*Found by Astra and Opus. Confirmed by Neon.*

**What's wrong.**
- `prop-closes.json` has 32 duplicated (player, week, metric, line) rows: 1,004 rows for 972 props. The feature gate counts all of them; the scorecard already removes them.
- `prop_pricing.comparisons` logs one alert per book on the same prop. The live log is empty today, and the backtest's 303 bets have no per-prop breakdown.

**Suggested.** One row per prop (best price), and resample by game.

### 15. Workflow failures are hidden, and the freshness check passes when data is missing — MEDIUM (not fixed)
*Found by Neon. Confirmed by Opus and Astra.*

**What's wrong.**
- There are 9 `|| echo` steps in price-history, 4 in news-watch and 3 in niche-watch, so a failing step looks like success.
- `check_freshness.py` exits 0 when every input is "unavailable", and the workflow then closes the "data is behind" issue.

I didn't change the workflows. Suggest making "unavailable" a failure and logging skipped steps.

### Lower impact (confirmed, mostly no current effect)
- **Saved-close pairing** (Astra; Neon confirmed). Home −3 was accepted with away −3. **Fixed.** No current effect: there are 0 saved-snapshot fallback closes today, since nflverse covers every game.
- **`has_betting_edge` says 1 win, 0 losses "clears luck"** (Astra; Neon confirmed). In training it sits behind a 1,000-game floor for spreads but not for overs. Not fixed.
- **`clvBeatRate` isn't CLV** (Opus, Astra; Neon confirmed). It measures closeness to the final margin, and ties count as losses. Suggest renaming it.
- **Daylight-saving cutoff in `prediction_markets._kickoff`** (Neon; Opus and Astra confirmed). The 12 games on Nov 1, 2026 shift by an hour in the backtest. Not fixed.
- **American odds between −100 and +100 are accepted; integer prop lines fold pushes into the Under** (Neon; Opus and Astra partly confirmed). No current effect: every saved prop line is a half point. Not fixed.
- **`propCloses` total of 1,032 vs 198 unique props** (Neon; partly confirmed). Display only; no gate uses it.

## Checked and found correct (several models agreed)
- `gate_math.score_column` and `walk_forward_v2` fit on earlier weeks only, and the fold guards hold. Brier and log loss are computed correctly, and pushes are excluded everywhere.
- No-vig removal is proportional and needs both sides. Spread signs (home line = −spread_line) and the CLV sign in `line_shop.clv_of` are correct.
- The forecast lab picks its settings on seasons before 2025 and uses a paired week-block bootstrap.
- The scorecard uses Eastern time for kickoff dates.

## Needs your decision
1. How to make the game scorecard out-of-sample: freeze chances before kickoff, or score each week with its own walk-forward parameters (#1).
2. Whether to merge `model-proposals.patch` (#4, #9, #10, #12), after a refit and the 2025/2026 walk-forward.
3. Whether to tighten the feature-gate rule (#8) and the v2 adoption rule (#13). Both are rule changes.
4. Whether to shrink the 12-hour book-price window for Kalshi comparisons (#7).
