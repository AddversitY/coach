Reading additional input from stdin...
WARNING: This thread is configured to ask a human for approval. `codex exec` runs non-interactively and immediately rejects approval requests it receives.
- To review requests yourself, run this turn from the TUI.
- To change the thread's saved reviewer, pass `--config 'approvals_reviewer="auto_review"'` to `codex exec resume`.
- To disable approval prompts for this and future turns, pass `--config 'approval_policy="never"'` to `codex exec resume`.
OpenAI Codex v0.177.3
--------
workdir: /workspace/coach-devloop/repo
model: gpt-6.3-astra
provider: openai
approval: on-request
sandbox: read-only
reasoning effort: high
reasoning summaries: none
session id: 01a26bd4-7034-7221-bcfa-bdd23f268958
--------
user
You are improving the ACCURACY of Coach, an NFL betting research app (repo = current dir; model code in model/, gate in model/gate_math.py beats_main_each_season: a change ships only if week-based walk-forward Brier AND log loss are strictly better than main in BOTH 2025 and 2026). Data available is only what is already saved in the repo or free sources (no paid APIs, no Odds API calls). No future information in any prediction. STANDING RULES (must follow): No paid services or signups; free data only. The Odds API stays on the free 500 plan - never burn its quota or make live odds calls. Never commit keys/secrets. Frame outputs as "a comparison, not a pick"; no bankroll, units, Kelly or edge claims. Never invent numbers; show "unavailable". A model change ships only if it wins week-based walk-forward on BOTH 2025 and 2026 with strictly better Brier AND log loss in each season (model/gate_math.py beats_main_each_season). A betting signal is promoted only after 200 scored bets that beat the close with the low end of the range above zero. Do not sign in to any sportsbook. Do not touch /workspace/home-collector. No Cloudflare deploys, no git push, no network calls that need credentials. The line-movement / opening-line retest is scheduled separately for Dec 14: do not do it.
You are the lead. Using the proposals and critiques below, pick the 3 ideas with the best expected accuracy gain per effort that all models can live with. Write CONSENSUS.md content: for each idea IDEA 1/2/3: title, exact implementation spec (files, functions), the walk-forward experiment to run with model/gate_math.py beats_main_each_season, and the leakage checks. New features must default OFF in live predictions unless they pass the gate.
=== OPUS ===
# Five ideas to make Coach's chances more accurate

I read the model code, the gate, and the saved results, and changed no files. Coach is about as accurate as the closing price today, so each idea below is a small gain at best. Every number I quote comes from a saved file in the repo. Anything I estimated is labelled as an estimate.

## Three things I found first

1. **The spread calibration has stopped working.** In every 2025 and 2026 fold, the slope of v2's cover calibration is stuck at its lower limit of 0.25 (`assets/nfl-model.json`). That throws away most of the raw chance and squeezes the output toward about 49%: 2,620 of 2,867 games land between 0.45 and 0.50. In the Dec 5 market-anchor study, the served spread chance **lost to the plain no-vig close in 2025**:
   - Brier 0.24995 vs 0.24959
   - log loss 0.69305 vs 0.69232

   It only won in 2026 (`research/market-anchor/results-table.md`).
2. **The totals calibration goes the other way.** Its slope sits at about 1.13–1.25, which means v2's over/under chances are too timid.
3. **Coach has no moneyline chance of its own.** In the scorecard, Coach's moneyline number is exactly the book's number.

## Summary

| # | Market | Idea | Evidence already in the repo | Effort |
|---|---|---|---|---|
| 1 | Spread | Replace the σ=13 shift and stuck calibration with close + travel | Beat the served line in both seasons, on both scores, on the study's games | Small |
| 2 | Total | Use the day-before weather forecast and let the fit size the nudge | Beat the served total in both seasons, on both scores | Small–medium |
| 3 | Moneyline | Coach's own win chance: no-vig + favorite/longshot slope + spread-implied read + travel | Travel already won on win chance in both seasons | Medium |
| 4 | Moneyline (later spread/total) | Blend in Kalshi/Polymarket prices from before kickoff | Kalshi 1h Brier 0.20687 vs close 0.20742 (2026 only, n=146) | Medium |
| 5 | Props | A per-stat over/under correction on the no-vig, plus 2025 prop rows so the gate can run | 2025 overs hit 46.5% against books' 49.8% | Medium |

---

### 1. Spreads: start from the close and add travel, instead of the shift and stuck calibration

- **What changes:** in `model/nfl_model_v2.py`, the cover chance stops being "no-vig cover + Φ(Δ/13) − 0.5, then calibrated". Instead it is `sigmoid(logit(no-vig close) + a_home + b·travel_zones)`, fit each week with `gate_math.fit_offset` on earlier weeks only. A variant also keeps v2's margin nudge as a third term, penalized, so the fit can set it to zero.
- **Why it should help:**
  - The stuck slope shows the current recipe treats its own input as mostly noise.
  - The market-anchor fit *fades* Coach's margin nudge on spreads: its weight comes out negative.
  - The close plus travel (`anchorPlus_travel_zones`) beat the served line on that study's games:

    | Season | Brier: travel vs served | Log loss: travel vs served |
    |---|---|---|
    | 2025 | 0.24925 vs 0.24995 | 0.69164 vs 0.69305 |
    | 2026 | 0.24937 vs 0.24969 | 0.69183 vs 0.69252 |

  - The home-cover term keeps what the current calibration gets right: home teams covered 0.487 of 5,097 games.
- **Data:** nflverse closing spreads and spread prices, which are already loaded. The `travel_zones` weight is already in `research/feature-registry.json`.
- **Leakage risks:**
  - The team home longitudes have to come from earlier weeks, as they do now.
  - Neutral-site games need a stadium entry. `2026_11_MIN_SF` (Estadio Banorte) is missing.
  - Main's own score uses hindsight QB and injury inputs. So the comparison must be rerun on exactly the same games with `paired_scores.py`. The study's 2026 sample was 172–173 games through week 13. Main's file now has 187 through week 14.
- **Expected gain (estimate):** on the study's games, the gap to the served line was about −0.0007 Brier and −0.0014 log loss in 2025, and −0.0003 and −0.0007 in 2026. The 90% ranges include zero, so this could fail on a rerun.
- **Effort:** small. The fitting math and the registry weight already exist.

### 2. Totals: day-before weather forecast, and let the fit size the nudge

- **What changes:**
  - v2's weather input for totals switches from the Open-Meteo archive at kickoff hour to the Open-Meteo forecast made the day before (`previous_day1`), which Step 2 already built in `tools/wind_forecast.py`.
  - The fixed σ=13 shift and its calibration are replaced by an offset-logistic fit on the total nudge, so the size comes from data.
- **Why it should help:** this is the only part of Coach that beat the market in both seasons. Compared with the served total today:

  | Version | 2025 Brier / log loss | 2026 Brier / log loss |
  |---|---|---|
  | Served total today (archive weather) | 0.24834 / 0.68996 | 0.24954 / 0.69215 |
  | Forecast weather, nudge size unchanged | 0.24660 / 0.68644 | 0.24807 / 0.68927 |
  | Forecast weather, nudge size refit | 0.24576 / 0.68521 | 0.24789 / 0.68894 |

  The refit nudge is about 0.19 log-odds per point, against the 0.12 served now. That matches the totals calibration slope sitting above 1. It also fixes a leak: the archived rain includes hours after kickoff.
- **Data:** the free Open-Meteo Historical Forecast API (no key), already saved in `assets/wind-forecast.json`. The forecast only goes back to 2024, so the weather weight trains on 2024 onward.
- **Leakage risks:**
  - Training and test must both use forecast weather. Mixing in observed weather would inflate the weight.
  - The total nudge also includes `qb_total` and `injury_total`, which use hindsight starters. Use `pregame_availability.py` from Step 3, or set those to zero.
- **Expected gain (estimate):** about −0.0015 Brier and −0.003 log loss against the served total. Two cautions: **it lost in 2024** (−0.0031 against the close), and the 90% ranges include zero.
- **Effort:** small to medium. Most of the work is wiring forecast rows into `V2Game` and adding per-season totals scores to the gate comparison.

### 3. Moneylines: give Coach its own win chance

- **What changes:** a new win model, `sigmoid(logit(no-vig moneyline) + terms)`, fit with `fit_offset` week by week. The terms are:
  - (a) a slope on the market's own log-odds, which corrects any favorite/longshot bias in the proportional no-vig;
  - (b) the gap between the win chance implied by the closing spread and the one implied by the moneyline. The spread-implied chance comes from a margin distribution around the spread with key numbers (3, 7, 10), fit on earlier seasons;
  - (c) `travel_zones`.
- **Why it should help:**
  - The spread market is usually the more liquid read, so the gap between the two markets may carry information. I found no earlier test of this in the repo.
  - `travel_zones` already won on win chance:

    | Season | Brier: travel vs close | Log loss: travel vs close |
    |---|---|---|
    | 2025 | 0.21208 vs 0.21214 | 0.60923 vs 0.60938 |
    | 2026 | 0.21049 vs 0.21083 | 0.60966 vs 0.61013 |

  - Injury points also won on win chance in both seasons, but the timing of those injury inputs has not been checked yet.
- **Data:** nflverse closing moneylines, spreads and totals. All free and already loaded.
- **Leakage risks:**
  - The margin distribution must be fit on earlier seasons only.
  - The nflverse moneyline and spread may have been taken at slightly different times. Some of any "gap" could be noise from that.
  - Leave injuries out until their timestamps are checked.
- **Gate note:** the model this has to beat is the no-vig close, because that is what Coach shows today.
- **Expected gain (estimate):** 0.0001–0.001 Brier. The spread-vs-moneyline term is untested and may come out at zero.
- **Effort:** medium.

### 4. Kalshi and Polymarket as a second market read

- **What changes:** `p = sigmoid((1−w)·logit(book) + w·logit(Kalshi))`, with `w` fit on earlier weeks only. The same could later be done for spreads and totals, if Kalshi or Polymarket list those.
- **Why it should help:** on 146 games in 2026, Kalshi one hour before kickoff had a Brier of 0.20687 against the book close's 0.20742 (`research/prediction-markets/backtest.json`). Kalshi 24 hours out was worse (0.20856).
- **Data:** the Kalshi public market data (no key) and Polymarket's public price history. **It is unconfirmed that 2025 history can be pulled**, and the gate needs 2025. That check comes first.
- **Leakage risks:**
  - These markets keep trading during the game. Use only the last price strictly before kickoff, and ideally no later than the book close.
  - Thin markets with wide spreads should be left out, not filled in.
- **Expected gain (estimate):** about 0.0005 Brier on moneylines if the 2026 gap holds. That rests on one partial season.
- **Effort:** medium, mostly fetching and matching history.

### 5. Props: correct the over/under lean, and make the prop gate runnable

- **What changes:**
  - A per-stat correction on the no-vig anchor: an intercept and slope on the log-odds, heavily penalized, fit week by week.
  - Load the 2025 Endzone prop closes into the scored rows. Today the scorecard's 2025 prop block is "unavailable", so **no prop change can pass the gate at all** until this is done.
- **Why it should help:** in 2025 the Endzone closes leaned toward the over (`research/endzone-eval/results_2026-11-22.txt`):

  | Stat | Overs hit | Books' average chance | n |
  |---|---|---|---|
  | All props | 46.5% | 49.8% | 1,092 |
  | Rushing yards | 42.6% | 49.7% | 223 |
  | Receiving yards | 45.6% | 50.2% | 388 |
  | Receptions | 46.3% | 49.2% | 369 |
  | Passing yards | 58.0% | 50.3% | 112 |

  Passing yards went the other way, which is why the correction has to be per stat. A small variant: compare proportional no-vig against power or Shin no-vig on the 2026 two-sided closes. The Endzone rows store a single chance, so the variant can't run on 2025.
- **Data:** what is already saved: `research/endzone-eval/`, `research/residual/props.json`, and the 2026 closes in `assets/accuracy-scorecard.json`.
- **Leakage risks:**
  - Confirm the Endzone quote was taken before kickoff.
  - The lean is not stable: in 2024, star unders hit only 44.4% against 50.2% (n=63). The penalty has to be strong.
- **Expected gain (estimate):** about 0.001 Brier if the 2025 lean continues. It could just as easily lose.
- **Effort:** medium, mostly data plumbing.

---

## What I would not spend time on

- More single variables against the close. Over 90 have already failed (`docs/RESIDUAL_SEARCH.md`).
- Elo, ratings or v1-style models without a market input. They lost every time.
- Line movement and opening lines, which are set for Dec 14.

**For every idea, run the comparison against main on the exact same games (`paired_scores.py`), using only inputs known before kickoff.** Main's current scores include hindsight starters and archived weather, so an honest candidate starts at a small disadvantage.

If you want one to start with, I'd do #1 and #2 together. They are the cheapest, and the saved results already show both beating the served line.
=== ASTRA ===
h market-specific weights

**Priority — Medium | Effort — Medium**

**What changes**

Coach currently assigns its projection a fixed weight of 5% in the log-odds blend. Fit separate weights for receiving yards, receptions, rushing yards and passing yards.

Shrink weights toward zero when earlier evidence is limited. Allow a market to retain the unadjusted no-vig probability when the projection consistently hurts accuracy.

**Why it should help**

The saved Endzone evaluation shows materially different behavior across prop types.

| Prop | Sample | Books Brier | Existing blend Brier |
|---|---:|---:|---:|
| Receiving yards | 515 | 0.2500 | **0.2495** |
| Receptions | 481 | 0.2399 | **0.2397** |
| Rushing yards | 299 | **0.2479** | 0.2481 |
| Passing yards | 158 | **0.2511** | 0.2514 |

A universal weight assumes the projection contributes equally useful information to every market. The saved results question that assumption.

**Expected gain:** Small. Existing improvements and deteriorations are measured in ten-thousandths of Brier. A reliable two-season improvement is unavailable.

**Data:** `research/residual/props.json`, saved player statistics, prop closes and served forecasts. The residual dataset contains 1,117 rows for 2025 and 1,093 for 2026, although price sources differ and require validation.

**Leakage risk:** Fit weights using earlier weeks exclusively. Keep the same player's game, alternate lines and duplicate sportsbook observations together. Separate actual two-sided prices from estimated fair prices. Never fit and grade the blend on the same sample.

**Code:** [prop_chance.dart](lib/domain/prop_chance.dart#L31), [Endzone results](research/endzone-eval/results_2026-11-22.txt).

## Recommended order

| Rank | Experiment | Potential | Effort |
|---|---|---|---|
| 1 | Missing-input calibration | Strongest immediately testable improvement | Low |
| 2 | Corrected travel model | Promising, with a confirmed data issue | Medium |
| 3 | Moneyline-specific injuries | Promising historical evidence | Medium |
| 4 | Pregame weather totals | Largest historical improvement, weakest timing evidence | Medium–high |
| 5 | Market-specific prop weights | Small incremental improvement | Medium |

## How I would validate all five

There is one important prerequisite. The latest [paired scoring implementation](model/paired_scores.py) explicitly marks historical comparisons as retrospective because pregame input timing has not been fully established. It currently supports spreads and totals.

I would extend that same paired evaluation to moneylines and props, then require every challenger to satisfy the standing rules.

- Identical games, markets, lines and outcomes for main and challenger.
- Training exclusively on earlier weeks.
- At least 80 scored observations per season under the existing gate.
- Strictly lower Brier **and** log loss in **both** 2025 and 2026 using [beats_main_each_season](model/gate_math.py#L236).
- Missing evidence remains unavailable.
- Separate betting-signal promotion requires 200 scored bets and a positive lower bound on the 90% closing-line-value interval.

**None of these five ideas is ready for promotion today.** I would start with the missing-input calibration because it addresses a measurable source of error using data Coach already has.

No files were edited. No network or odds calls were made. The December 14 opening-line and line-movement retest was left untouched.

*A comparison, not a pick.*
tokens used
93,401
# Coach accuracy review — December 12, 2026

**My recommendation is to improve how Coach adjusts sportsbook probabilities before adding more football statistics.** The strongest opportunities are correcting calibration, improving travel modeling, and separating moneyline injury effects from spread effects.

I reviewed the current model, recent changes, saved research and accuracy scorecard. I also ran two read-only calculations using the saved data.

## Where Coach stands today

The latest 2026 [accuracy scorecard](assets/accuracy-scorecard.json) shows the following. Lower scores are better.

| Market | Scored | Coach Brier | Books Brier | Coach log loss | Books log loss |
|---|---:|---:|---:|---:|---:|
| Spreads | 187 | 0.249436 | 0.249408 | 0.692020 | 0.691963 |
| Totals | 194 | 0.251031 | 0.250170 | 0.695212 | 0.693488 |
| Moneylines | 193 | 0.211755 | 0.211356 | 0.612220 | 0.611261 |
| Props | 879 | 0.251121 | 0.251110 | 0.695445 | 0.695456 |

Two important limitations affect these results.

- The game scorecard reconstructs historical forecasts using rest and travel. It sets quarterback, injury and weather adjustments to zero because those pregame inputs weren't saved.
- The served prop comparison is in-sample. The separate one-hour consensus comparison has only 32 scored observations.

## My five best ideas

### 1. Stop recalibrating totals when the supporting information is missing

**Priority — Highest | Effort — Low**

**What changes**

When Coach has no usable weather, injury or quarterback adjustment, preserve the sportsbook's no-vig probability. Apply recalibration only when Coach has supporting information, eventually fitting separate calibrations for different levels of data availability.

**Why it should help**

The current calibration can move a probability even when the model contributes no information. That's exactly what happens in the historical totals scorecard.

I checked this using the saved weekly model parameters and closing lines.

| Season | Games | Current Brier | Without recalibration | Current log loss | Without recalibration |
|---|---:|---:|---:|---:|---:|
| 2025 | 272 | 0.251407 | **0.250406** | 0.695963 | **0.693959** |
| 2026 | 194 | 0.251031 | **0.250170** | 0.695212 | **0.693488** |

**Expected gain:** The missing-input reconstruction improved Brier by approximately 0.00100 in 2025 and 0.00086 in 2026. The gain against the complete production model is unavailable.

**Data:** Already saved in `assets/nfl-model.json` and `assets/closing-lines.json`.

**Leakage risk:** Determine input availability at prediction time. Never use subsequently recovered information to decide which calibration would have applied.

**Code:** [nfl_model_v2.py](model/nfl_model_v2.py#L259), [accuracy_scorecard.py](tools/accuracy_scorecard.py#L833).

---

### 2. Correct the travel calculation and fit separate spread and moneyline effects

**Priority — Very high | Effort — Medium**

**What changes**

- Maintain each team's actual home stadium independently of neutral-site games.
- Correct longitude differences across the International Date Line.
- Measure travel for both teams at international games.
- Fit separate probability adjustments for spreads and moneylines, replacing the existing travel component.

**Why it should help**

I found a concrete issue in the saved research. The 2026 San Francisco–Los Angeles game has a travel value of **17.79688 time zones**. The calculation divides the raw longitude difference by 15.

The code also records a team's latest designated home stadium as its home location, even when that game was overseas.

Travel already has encouraging historical results, but my additional sensitivity check found substantial dependence on international games.

| 2026 spread sample | Games | Books Brier | Travel-adjusted Brier |
|---|---:|---:|---:|
| All available travel rows | 172 | 0.249737 | **0.248709** |
| Excluding seven rows with travel magnitude above four zones | 165 | **0.249844** | 0.250993 |

The second row is a diagnostic, not a proposed exclusion rule.

**Expected gain:** Uncertain. The existing feature registry shows spread Brier improvements against the market of 0.00034 in 2025 and 0.00128 in 2026. Correcting the geography could remove some or all of that apparent improvement.

**Data:** Saved schedules, stadium coordinates and `research/market-anchor/game-rows.csv`.

**Leakage risk:** Use only known scheduled venues and earlier travel history. Never apply the registry's full-sample coefficient to past weeks.

**Code:** [required_inputs.py](model/required_inputs.py#L63), [feature_gate.py](tools/feature_gate.py#L765), [nfl_model_v2.py](model/nfl_model_v2.py#L1030).

---

### 3. Give moneylines their own injury model

**Priority — High | Effort — Medium**

**What changes**

Build a moneyline-specific logistic adjustment using verified non-quarterback absences, weighted by position and prior snap share.

Keep quarterback changes separate. Compare the result directly with the existing moneyline forecast.

**Why it should help**

The current feature registry rejected injury points because they failed on spreads. However, the moneyline results improved on both metrics in both seasons against the market.

| Season | Games | Books Brier | Injury model Brier | Books log loss | Injury model log loss |
|---|---:|---:|---:|---:|---:|
| 2025 | 271 | 0.21214 | **0.21182** | 0.60938 | **0.60846** |
| 2026 | 193 | 0.21136 | **0.21017** | 0.61126 | **0.60815** |

The spread results went in the opposite direction. That is a good reason to evaluate the markets separately.

**Expected gain:** Small but promising. Historical Brier improvement against the market was 0.00032 and 0.00119. Verified improvement against main is unavailable.

**Data:** The newly added `pregame_availability.py`, free nflverse injury reports, prior snap counts and saved QB alerts.

**Leakage risk:** High. Require timestamped reports available before the prediction. Missing injury reports must remain unavailable. Never substitute the eventual starter or actual game participation.

**Code:** [pregame_availability.py](model/pregame_availability.py#L362), [feature registry](research/feature-registry.json).

---

### 4. Rebuild the totals adjustment around genuinely pregame weather

**Priority — High | Effort — Medium to high**

**What changes**

Fit one small adjustment to the market's total probability using the combined effect of forecast wind, temperature, precipitation and verified player availability.

Train the adjustment directly against the probability of going over, instead of first predicting a point difference and converting it using a fixed 13-point standard deviation.

**Why it should help**

The December 5 market-anchor research produced the largest historical improvement I found.

| Season | Games | Books Brier | Forecast-weather challenger Brier |
|---|---:|---:|---:|
| 2025 | 272 | 0.25041 | **0.24576** |
| 2026 | 180 | 0.25013 | **0.24789** |

Both log-loss scores improved too.

However, that research retained historical weather where forecast replacements were missing, used other inputs with unresolved timing, and lost in 2024. Its uncertainty ranges included zero.

**Expected gain:** Largest historical potential of these five ideas. The earlier study measured improvements of 0.00465 and 0.00224 against the market. A leakage-free reproduction is unavailable.

**Data:** The newly updated forecast receipt system, saved weather observations explicitly identified as forecasts, stadium roof information and verified pregame availability.

**Leakage risk:** Very high. Require forecast receipts available before the chosen cutoff. Exclude observed game weather, retrospectively retrieved forecasts without valid timing evidence, and roof decisions announced later.

**Code:** [wind_forecast.py](tools/wind_forecast.py#L396), [market-anchor research](research/market-anchor/README.md).

---

### 5. Replace the universal prop weight with market-specific weights

**Priority — Medium | Effort — Medium**

**What changes**

Coach currently assigns its projection a fixed weight of 5% in the log-odds blend. Fit separate weights for receiving yards, receptions, rushing yards and passing yards.

Shrink weights toward zero when earlier evidence is limited. Allow a market to retain the unadjusted no-vig probability when the projection consistently hurts accuracy.

**Why it should help**

The saved Endzone evaluation shows materially different behavior across prop types.

| Prop | Sample | Books Brier | Existing blend Brier |
|---|---:|---:|---:|
| Receiving yards | 515 | 0.2500 | **0.2495** |
| Receptions | 481 | 0.2399 | **0.2397** |
| Rushing yards | 299 | **0.2479** | 0.2481 |
| Passing yards | 158 | **0.2511** | 0.2514 |

A universal weight assumes the projection contributes equally useful information to every market. The saved results question that assumption.

**Expected gain:** Small. Existing improvements and deteriorations are measured in ten-thousandths of Brier. A reliable two-season improvement is unavailable.

**Data:** `research/residual/props.json`, saved player statistics, prop closes and served forecasts. The residual dataset contains 1,117 rows for 2025 and 1,093 for 2026, although price sources differ and require validation.

**Leakage risk:** Fit weights using earlier weeks exclusively. Keep the same player's game, alternate lines and duplicate sportsbook observations together. Separate actual two-sided prices from estimated fair prices. Never fit and grade the blend on the same sample.

**Code:** [prop_chance.dart](lib/domain/prop_chance.dart#L31), [Endzone results](research/endzone-eval/results_2026-11-22.txt).

## Recommended order

| Rank | Experiment | Potential | Effort |
|---|---|---|---|
| 1 | Missing-input calibration | Strongest immediately testable improvement | Low |
| 2 | Corrected travel model | Promising, with a confirmed data issue | Medium |
| 3 | Moneyline-specific injuries | Promising historical evidence | Medium |
| 4 | Pregame weather totals | Largest historical improvement, weakest timing evidence | Medium–high |
| 5 | Market-specific prop weights | Small incremental improvement | Medium |

## How I would validate all five

There is one important prerequisite. The latest [paired scoring implementation](model/paired_scores.py) explicitly marks historical comparisons as retrospective because pregame input timing has not been fully established. It currently supports spreads and totals.

I would extend that same paired evaluation to moneylines and props, then require every challenger to satisfy the standing rules.

- Identical games, markets, lines and outcomes for main and challenger.
- Training exclusively on earlier weeks.
- At least 80 scored observations per season under the existing gate.
- Strictly lower Brier **and** log loss in **both** 2025 and 2026 using [beats_main_each_season](model/gate_math.py#L236).
- Missing evidence remains unavailable.
- Separate betting-signal promotion requires 200 scored bets and a positive lower bound on the 90% closing-line-value interval.

**None of these five ideas is ready for promotion today.** I would start with the missing-input calibration because it addresses a measurable source of error using data Coach already has.

No files were edited. No network or odds calls were made. The December 14 opening-line and line-movement retest was left untouched.

*A comparison, not a pick.*
=== GEMINI ===
 - 0.5)`) with a **probit or log-odds offset**: `sigmoid(logit(market_prob) + X @ beta)` (same math as `fit_offset` in [model/gate_math.py](file:///workspace/coach-devloop/repo/model/gate_math.py#L61-L89)) or `Phi(Phi^-1(market_prob) + delta / sigma)`.
    2. Remove post-hoc `apply_platt` on the combined probability. Keep `logit(market_prob)` at fixed slope `1.0` and apply L2 shrinkage **only** to the residual weights `beta`.
    3. Fit `beta` directly on binary cover/over/win **log-loss** with standardized features inside each training fold, rather than unstandardized OLS ridge (`RIDGE_LAMBDA = 40.0`) on raw point residuals.
- **Why it should help:**
  - Fixes three concrete accuracy leaks visible in current outputs:
    1. `coverCalibration` in [assets/nfl-model.json](file:///workspace/coach-devloop/repo/assets/nfl-model.json) is pinned at the `PLATT_SLOPE_MIN = 0.25` floor with intercept `-0.0496` — shrinking the market's own vig-free shading (-115/-105, -120/+100) by 75% toward 0.50 and adding a constant home-underdog bias.
    2. Unstandardized point-residual ridge produces unstable, sign-flipped weights on totals (`injuryTotal = -1.057`, `qbTotal = -0.206`) and rest (`-0.585` in 2025w1 to `+0.052` in 2026w14), which directly drives Totals' `+0.00086` Brier loss in 2026.
    3. Additive `shifted_probability` on `h2h` over-shifts favorites/underdogs by up to 2x (a +3 pt shift moves an 85% favorite by +9.1% linearly vs +4.7% under a normal/probit CDF), directly explaining `h2h`'s `+0.00040` Brier loss.
  - Optimizing log-loss with a fixed market offset aligns training with the exact gate metric and guarantees graceful fallback to the closing line when residuals lack signal.
- **What data it uses:** Existing free data already in [model/train.py](file:///workspace/coach-devloop/repo/model/train.py) (nflverse schedules, PBP, snaps, injuries, weather). No new sources.
- **Leakage risks:** Low, provided feature means/scales and `beta` are fit strictly on `(season, week) < (test_season, test_week)` with a pre-set L2 penalty (not tuned on 2025–2026). Historical runs still inherit v2's retrospective input caveats until paired with Idea 2.
- **Expected size of gain:** **Medium–High** (highest-confidence win vs `main`): roughly `-0.0004` to `-0.0010` Brier on Totals, `-0.0003` to `-0.0005` on Moneylines, and `-0.0002` to `-0.0005` on Spreads (with corresponding `-0.0006` to `-0.0020` log loss gains).
- **Effort:** **Low–Medium** (1–2 days across Python model, scorecard, Dart mirror, and unit tests).

---

### 2. Wire Timestamped Pregame Availability & Previous-Day Weather into v2 + Prune/Sign-Constrain Noisy Residuals (Spreads, Totals, Moneylines)

- **What changes:**
  - Connect the newly built Step 2 (`previous_day1` Open-Meteo wind/temp/rain/snow + retractable roof receipts in [tools/wind_forecast.py](file:///workspace/coach-devloop/repo/tools/wind_forecast.py)) and Step 3 (timestamp-verified pregame QB/injury availability in [model/pregame_availability.py](file:///workspace/coach-devloop/repo/model/pregame_availability.py)) into [model/build_features.py](file:///workspace/coach-devloop/repo/model/build_features.py) and [model/nfl_model_v2.py](file:///workspace/coach-devloop/repo/model/nfl_model_v2.py).
  - Enforce **non-negative sign constraints** on domain priors (`qb_margin`, `injury_margin`, `travel_margin`, `weather_total`) or drop residual terms that fail pre-2025 walk-forward ablation (notably `injuryTotal` and `qbTotal`, which currently invert sign, while keeping `travel_zones` — the sole feature already promoted by [research/feature-registry.json](file:///workspace/coach-devloop/repo/research/feature-registry.json) in both 2025 and 2026).
  - Add the missing `Estadio Banorte` (Azteca rename, `2026_11_MIN_SF`) coordinates to `STADIUMS` in [model/weather.py](file:///workspace/coach-devloop/repo/model/weather.py#L33-L102).
- **Why it should help:**
  - Today, v2 trains on **eventual starting QBs** and **archived kickoff-hour weather** (which includes post-kickoff rain), inflating trained weights (`weather = 0.916`, `totalCalibration.slope = 1.156`) relative to what is actually known pregame. That train-serve mismatch causes overconfident shifts out of sample.
  - Eliminating sign-flipped `injuryTotal`/`qbTotal` terms removes pure variance from Totals, and wiring pregame timestamps is also required to turn [model/paired_scores.py](file:///workspace/coach-devloop/repo/model/paired_scores.py#L61-L72) from `retrospective` into valid release evidence.
- **What data it uses:** Free sources already in the repo: Open-Meteo Historical Forecast (`previous_day1`) receipts, nflverse schedules/injuries/snaps/PBP, `assets/qb-news.json`, and stadium coordinates.
- **Leakage risks:** **Reduces existing leakage**, provided: (a) every injury/QB report passes `_time_rejection` (`reportedAt < kickoff`), (b) retractable roof status is used only when received before kickoff, and (c) feature pruning/sign constraints are decided strictly on pre-2025 seasons.
- **Expected size of gain:** **Medium** (~`-0.0003` to `-0.0008` Brier on Totals; `-0.0001` to `-0.0004` on Spreads/Moneylines from removing train-serve skew and sign-flipped noise).
- **Effort:** **Medium** (2–4 days to integrate `pregame_availability.py` and `wind_forecast.py` into `train.py` and backfill pregame receipts where available).

---

### 3. Power-Devigged Sharp-Book + Kalshi Consensus Anchor (Moneylines, Spreads, Totals)

- **What changes:**
  - Upgrade the market anchor (`no_vig_probability` in [model/nfl_model_v2.py](file:///workspace/coach-devloop/repo/model/nfl_model_v2.py#L130-L136) and `_close_for` in [tools/accuracy_scorecard.py](file:///workspace/coach-devloop/repo/tools/accuracy_scorecard.py)):
    1. Replace simple multiplicative normalization (`p / (p + q)`) with **power / Shin devigging**, which accounts for favorite-longshot bias on asymmetric moneylines and heavily shaded spread/total juice.
    2. Where multi-book pre-kickoff snapshots exist (`assets/price-history.json`, `assets/closing-lines.json`), compute a **sharp-weighted log-odds consensus** (higher weight on Pinnacle than recreational books) instead of equal-weight medians.
    3. For **moneylines (`h2h`)**, pool the sportsbook no-vig log-odds with **Kalshi's pre-kickoff prediction-market midpoint** (`assets/prediction-markets.json`), learning the blend weight strictly walk-forward on earlier weeks.
- **Why it should help:**
  - [docs/HANDOFF_CURSOR.md](file:///workspace/coach-devloop/repo/docs/HANDOFF_CURSOR.md#L140-L142) already measured Kalshi at `T-1h` beating the sportsbook closing line on moneylines (Brier `0.2069` vs `0.2074`), and [assets/prediction-markets.json](file:///workspace/coach-devloop/repo/assets/prediction-markets.json) shows `+8.7%` mean CLV (`n=40`) against soft books.
  - Because v2 is anchored to the market probability, any improvement in the anchor immediately lowers Brier and log loss without adding team-feature overfitting. Power devigging specifically targets `large_favorite_7plus`, the highest-error moneyline slice in [assets/game-error-audit.json](file:///workspace/coach-devloop/repo/assets/game-error-audit.json).
- **What data it uses:** Free data already saved in the repo: [assets/prediction-markets.json](file:///workspace/coach-devloop/repo/assets/prediction-markets.json) (Kalshi public API, no key), `assets/price-history.json`, `assets/closing-lines.json`, and nflverse closing odds. Zero Odds API calls.
- **Leakage risks:** **Medium** — every Kalshi and sportsbook quote must be strictly pre-kickoff (`timestamp < kickoff`). Note that `assets/prediction-markets.json` only covers recent 2026 weeks, so passing the 2025+2026 gate for the Kalshi blend requires either free historical 2025 Kalshi candle data from its public API or gating power-devigging first on 2025+2026 and holding the Kalshi weight until two full seasons are available.
- **Expected size of gain:** **Medium** on Moneylines (`-0.0003` to `-0.0008` Brier from Kalshi pooling + power devigging); **Small–Medium** (`-0.0001` to `-0.0003`) on Spreads/Totals.
- **Effort:** **Medium** (2–3 days for power devigging + sharp-weighted consensus; +2 days if pulling historical 2025 Kalshi public candles).

---

### 4. Market-Anchored Empirical Discrete Margin/Total Distribution with Heteroskedastic Variance & Spread–ML Coherence (Spreads, Totals, Moneylines)

- **What changes:**
  - Replace the fixed-`13.0` Gaussian shift in [model/nfl_model_v2.py](file:///workspace/coach-devloop/repo/model/nfl_model_v2.py#L44-L45) with an **empirical discrete residual distribution** built strictly from earlier weeks' `(actual_margin - market_margin)` and `(actual_total - market_total)` (similar to the frozen earlier-week error pool in [model/game_forecast.py](file:///workspace/coach-devloop/repo/model/game_forecast.py#L60-L66), but anchored to the closing line rather than standalone ridge scores):
    1. Condition out exact pushes (`P(win) / (1 - P(push))`) so residual shifts across NFL key numbers (`3, 7, 6, 10, 14` on spreads; `41, 44, 47` on totals) reflect true local probability density instead of a flat Normal curve.
    2. Scale residual dispersion smoothly with `market_total` (fit strictly on earlier weeks) so low-total weather games aren't given the same `sigma = 13.0` as 54-point dome shootouts.
    3. Enforce **spread–moneyline coherence**: combine the market's closing spread and closing moneyline via the empirical key-number curve to form a single coherent implied margin, rather than shifting `spreads` and `h2h` independently.
- **Why it should help:**
  - A 0.5-point shift across `-3.0` or `-7.0` changes cover probability ~2–3x more than across `-5.5` or `-8.5`; a constant-`sigma` Normal curve systematically misprices both key-number games and extreme-total games (which [assets/game-error-audit.json](file:///workspace/coach-devloop/repo/assets/game-error-audit.json) flags as the largest residual-error slices).
  - Deriving `spreads` and `h2h` from one coherent margin distribution also eliminates cross-market probability contradictions on the same game card.
- **What data it uses:** Existing nflverse schedule history (`spread_line`, `total_line`, `home_moneyline`, `away_moneyline`, `result`, `total`, 2014–2026). No new data.
- **Leakage risks:** **Very Low.** Empirical error pools and total-to-sigma scaling are frozen strictly before each test week (`(season, week) < (test_season, test_week)`).
- **Expected size of gain:** **Small–Medium** (`-0.0001` to `-0.0004` Brier / `-0.0003` to `-0.0008` log loss across spreads, totals, and moneylines; strongest around key numbers 3/7 and extreme totals).
- **Effort:** **Medium** (2–3 days in Python + compact empirical lookup table mirrored in Dart).

---

### 5. Market-Anchored, Distribution-Matched Prop Residual Model with Game-Environment & Alt-Ladder Inputs (Props)

- **What changes:**
  - Reframe player props to mirror v2's market-anchored architecture instead of blending a standalone `0.2772`-Brier projection at a fixed `propModelWeight = 0.05`:
    1. Anchor to the pre-kickoff no-vig consensus and **alt-line ladder fair curve** (`prop-crossline`), but replace the symmetric Normal/Poisson curves with **Gamma / Log-Normal** for yards (right-skewed, zero-bounded) and **Negative Binomial** for receptions and TDs (over-dispersed counts).
    2. Fit a heavily regularized walk-forward **log-odds residual** (`gate_math.fit_offset`) on top of that market anchor using only pregame-verified features currently missing from [model/production_forecast.py](file:///workspace/coach-devloop/repo/model/production_forecast.py):
       - Shrunk projection gap from [model/workload_forecast.py](file:///workspace/coach-devloop/repo/model/workload_forecast.py) / [model/production_forecast.py](file:///workspace/coach-devloop/repo/model/production_forecast.py) vs posted line,
       - Closing implied team total and spread (game-script pass/run skew),
       - Open-Meteo `previous_day1` outdoor wind/precip (already beat the close on 2026 passing yards: `0.2444` vs `0.2500`, `n=47`),
       - Timestamp-verified teammate-out / backup step-in indicators ([model/pregame_availability.py](file:///workspace/coach-devloop/repo/model/pregame_availability.py)),
       - Visiting-player-at-Denver altitude flag (proxy-line lead in `NICHE_EDGES.md`).
- **Why it should help:**
  - Fixes the two main reasons standalone props lose (`0.2772` vs `0.2464`): ignoring the sharp market line and using symmetric Normal approximations on strongly skewed stats (e.g., QB rushing yards `0.5` or WR receiving yards).
  - Leverages Step 5's clean separation of Coach prop forecasts from book consensus ([tools/accuracy_scorecard.py](file:///workspace/coach-devloop/repo/tools/accuracy_scorecard.py)) so the model can safely add small, calibrated log-odds adjustments only where walk-forward evidence supports them.
- **What data it uses:** Existing free repo data: `assets/prop-closes.json`, `assets/prop-pricing.json`, `assets/prop-crossline.json`, `assets/nfl-player-stats.json`, `research/endzone-eval/`, [tools/wind_forecast.py](file:///workspace/coach-devloop/repo/tools/wind_forecast.py), [model/pregame_availability.py](file:///workspace/coach-devloop/repo/model/pregame_availability.py), and logged-out FanDuel/Bovada/BetRivers (and home DraftKings) ladders. Zero Odds API calls.
- **Leakage risks:** **Medium–High.** Must strictly use pre-kickoff `one-hour-consensus` / `prop-pricing` snapshots and pregame-only availability (never actual starters or game-day snap counts). Also note a **gate constraint**: `assets/accuracy-scorecard.json` currently has `0` scored 2025 two-sided prop closes (`2026` has `911`), so passing a two-season `beats_main_each_season` gate requires either pairing 2024–2025 EndzoneAPI closes (`research/endzone-eval/`) with strictly pregame features or waiting until two full live seasons are logged.
- **Expected size of gain:** **Medium–High** on Props (eliminating the `0.2772` standalone gap and targeting ~`-0.0005` to `-0.0020` Brier improvement over single-book / uncalibrated blends on weather, injury, and skewed-yardage markets).
- **Effort:** **High** (4–6 days: Gamma/NegBin alt-ladder curves, market-offset prop walk-forward pipeline, strict pregame feature pairing across 2024–2026).

---

### Recommended Order of Execution
1. **Idea 1** first (lowest effort, highest-confidence immediate Brier & log-loss win across all three game markets in both 2025 and 2026).
2. **Idea 2** second (pairs directly with Idea 1 to eliminate train-serve skew on Totals/Spreads and unlock valid release evidence in `paired_scores.py`).
3. **Idea 3** and **Idea 4** next (sharper market anchor + key-number/heteroskedastic margin distribution).
4. **Idea 5** once Step 5's separated prop scorecard accumulates sufficient two-sided closes (or alongside a strictly pregame 2024–2025 EndzoneAPI replay).
=== CRITIQUES ===
I didn't edit any files and made no network or odds calls. I checked the ASTRA and GEMINI claims against the code and saved data, and reran one walk-forward in memory. (OPUS is my own list; I review it at the end, because one finding below breaks two of its ideas.)

## The biggest finding: travel only "won" because of a bug

ASTRA is right, and the bug is wider than it said. `travel_zones()` (`model/required_inputs.py:63`) and `travel_margin_points()` (`model/nfl_model_v2.py:184`) both compute `(game_lon − home_lon)/15` with no date-line wrap. On top of that, `tools/feature_gate.py:765` overwrites a team's home longitude with its latest home venue, even when that venue was overseas.

- **Date line:** `2026_01_SF_LA` in Melbourne comes out at +17.8 zones. The true value is about −6.2.
- **Stuck home venue:** TB at CLE 2022 (−6.2), NE at NYG 2023 (−5.5), and CHI at WAS (−5.1) and CHI at ARI (−7.5) in 2024 are ordinary US games given huge travel values. All of these sit in the training data.
- **One game carries the 2026 win.** LAR were 65.7% home favorites in Melbourne and lost 27–7. With a +17.8 value and a negative weight (the registry's −0.057, the opposite of the jet-lag idea), that single game supplies the gain.

I reran `market_anchor.run_method` in memory and changed only that one row to −6.2:

| 2026, travel_zones vs close | Brier | Log loss | Wins? |
|---|---|---|---|
| Spread, as saved | 0.24871 vs 0.24974 | 0.69050 vs 0.69262 | yes |
| Spread, date line fixed | 0.24996 vs 0.24974 | 0.69306 vs 0.69262 | **no** |
| Moneyline, date line fixed | 0.21171 vs 0.21125 | 0.61211 vs 0.61101 | **no** |

ASTRA's "drop rows above 4 zones" figures also reproduce exactly. **`travel_zones` is listed as "promoted" in the registry, and that promotion doesn't hold up.** This also kills OPUS #1 (spreads = close + travel) and the travel term in OPUS #3.

## ASTRA

1. **Calibration when inputs are missing: correct, but it can only bring Coach level with the close.** I reproduced the numbers exactly: 2025 is 0.251407 vs 0.250406, and 2026 matches the scorecard. The cause is that the totals calibration (slope about 1.16, intercept −0.046) was fit on chances that include the nudge. The scorecard then applies it to un-nudged no-vig chances (`tools/accuracy_scorecard.py:833` zeroes QB, injury and weather). This is a real fix for serving and the scorecard. But "without recalibration" is just the book's chance, so the most it can do is tie the close. It also won't move the v2 walk-forward score that the gate compares, because that run has its inputs. Merge it into the totals rework below.
2. **Travel fix: confirmed, and more urgent than ASTRA ranked it.** One wording slip: the "SF–LA" game was played in Melbourne.
3. **Moneyline injuries: keep, with two cautions.**
   - It's chosen after the fact. Injury was tested on spread and moneyline, failed spread, and now the moneyline half is being kept. 2025–26 have been examined across 90+ features, so a win on both seasons is partly luck by now.
   - Input timing. The inputs are nflverse final Out/Doubtful reports (`feature_gate.py:358`), with no timestamp check. Rerun it only through Step 3's `pregame_availability.py`.
4. **Forecast-weather totals: agree.** This is the same idea as OPUS #2. ASTRA's caveats are fair: it lost in 2024, the ranges include zero, and the total nudge still contains hindsight `qbTotal` and `injuryTotal`. I didn't verify its claim that archive weather was kept where forecasts were missing.
5. **Per-stat prop weights: drop.**
   - The served-vs-book Brier gaps are about ±0.0003, and every bootstrap range crosses zero.
   - The 2026 walk-forward blend already lost (−0.00063).
   - There are 0 prop rows for 2025, so the gate can't run.
   - Four weights overfit more than one.

## GEMINI

1. **Offset model with the market's log-odds slope fixed at 1: the right shape, but the evidence and expected gains are wrong.**
   - The parameter values it quotes are correct: cover slope pinned at 0.25 with intercept −0.0496, `injuryTotal` −1.057, `qbTotal` −0.206, rest moving from −0.585 to +0.052.
   - **It blames the wrong thing for the totals loss.** The scorecard zeroes `qbTotal` and `injuryTotal`, so they can't drive the 2026 +0.00086. The calibration does (see ASTRA #1).
   - **The repo has already tested this design and it lost.** `anchorPlusAllAddOns` (standardized features, offset on the close) lost totals in both seasons (2025: −0.00696, range below zero). It also lost win and cover in 2025. `anchorPlusCoachV2` lost cover in 2025.
   - The forecast gains it lists for all three markets aren't backed by anything. Use the offset form with only one or two terms.
2. **Wire in Step 2/3 and prune sign-flipped terms: agree.** Every candidate needs this before the gate means anything. Pruning must be decided on seasons before 2025.
3. **Better de-vig and a sharp consensus: partly wrong.**
   - The scorecard's `_consensus` already prefers Pinnacle.
   - Saved Pinnacle snapshots cover only 2026 weeks 12–13, so a sharp-weighted consensus can't be gated on 2025.
   - The `large_favorite_7plus` slice in the error audit compares the standalone model with the market. It says nothing about de-vig error.
   - The "+8.7% CLV, n=40" figure is a betting-signal number, not accuracy. It has 40 of the 200 bets the rule requires.
   - Worth keeping: **power/Shin de-vig on nflverse moneylines**. It's cheap, can't leak, and can be gated today.
4. **Key-number distribution: sound but small.** The residuals are capped at 4 points and are usually tiny, so the shape of the curve rarely matters. Spread–moneyline coherence is the same idea as OPUS #3b.
5. **Prop overhaul: drop for now.**
   - The cost is high and there are no 2025 rows to gate on.
   - The "0.2772" gap is the standalone model, which is irrelevant at weight 0.05 (the served blend is 0.2462 vs 0.2464).
   - The wind-props evidence is cherry-picked: 2026 won (n=47) but 2025 lost, 0.2746 vs 0.25 (n=21).
   - "Home DraftKings ladders" risks touching `/workspace/home-collector`, which is off-limits.
   - One correct point: the additive moneyline shift (`shifted_probability`, used for moneylines with no calibration) over-moves favorites, and its +3-point example checks out. That fits the saved results: the served moneyline beats the close on Brier but is worse on log loss in both seasons.

## My own list (OPUS), honestly

- **#1 is withdrawn**, because its gain came from the travel bug. Serving the plain close on spreads would also fail, since the served spread beat the close in 2026 (0.24969 vs 0.25048). No spread idea currently has two-season support.
- **#3:** drop the travel term. Coherence between the spread and moneyline prices is still untested.
- **#4:** park until 2025 Kalshi history is confirmed.
- **#5:** drop. The over/under lean flips sign between years: rushing overs hit 0.623 in 2024 and 0.426 in 2025.

## Top 3, ranked

1. **Rebuild totals:**
   - Offset form, so a zero nudge serves exactly the close. This also fixes ASTRA's calibration bug.
   - Day-before forecast weather.
   - Step 3 pregame inputs, or `qbTotal` and `injuryTotal` set to zero.
   - Nudge size fit on earlier weeks.

   This has the strongest saved evidence (OPUS #2, ASTRA #4, GEMINI #2). Before shipping, also check 2024 and the new 2026 weeks, given the 2024 loss.
2. **Fix travel geography** (date-line wrap, a fixed home stadium per team, both teams' travel at neutral sites). Then rerun `feature_gate.py` and expect `travel_zones` to be demoted (ASTRA #2). It's cheap, and right now Coach's only promoted feature is an artifact.
3. **Coach's own moneyline chance:**
   - Shift in log-odds instead of adding to the chance (GEMINI's point).
   - Test proportional vs power vs Shin de-vig.
   - Optionally add the moneyline injury term, using only Step 3 timestamped inputs.

   Everything here can be gated on 2025–26 nflverse moneylines with no new data.

One more caution for all three: 2025 and 2026 have been looked at so many times that a win on both seasons is no longer clean evidence. Require the 2023–24 results to point the same way too.

*A comparison, not a pick.*
dence as unavailable. The betting-signal gate separately requires **200 scored bets** and a positive lower bound on the **90% closing-line-value interval**. Nothing reviewed here qualifies for promotion. [Model and signal gates](/workspace/coach-devloop/repo/model/gate_math.py:236) · [Paired release evidence](/workspace/coach-devloop/repo/model/paired_scores.py:486)

*A comparison, not a pick.* I used saved repo data and read-only calculations. No files changed, no network calls were made, and the December 14 retest was left untouched.
tokens used
125,639
I’d test **market-preserving calibration first, corrected travel second, and receipt-verified weather for totals third**. Release evidence is **unavailable** for all three. The strongest results use retrospective inputs, a different baseline, or a different set of games.

### 1. Preserve the market probability when Coach has no usable adjustment

**Merge Astra’s missing-input fallback with the narrow version of Gemini’s fixed market offset.** Keep the sportsbook’s no-vig probability when every usable adjustment is zero. Test a small, regularized adjustment separately for each market. Make the fallback explicit: a standardized feature can contribute a nonzero adjustment when its raw value is zero. Optimizing log loss also gives no guarantee of a Brier win. [Offset fit](/workspace/coach-devloop/repo/model/gate_math.py:61)

I reproduced Astra’s totals diagnostic from the saved weekly parameters and closes. On the scorecard’s zero-adjustment totals, passing through the book probability improved Brier from **0.251407 to 0.250406** in 2025 and **0.251031 to 0.250170** in 2026. Log loss improved from **0.695963 to 0.693959** and **0.695212 to 0.693488**, respectively. That supports the fallback. The scorecard sets every totals adjustment to zero while retaining calibration fitted on richer historical inputs, so the gain against the full game-card model is unavailable. I’d drop Astra’s separate calibrations by availability level for now. [Scorecard reconstruction](/workspace/coach-devloop/repo/tools/accuracy_scorecard.py:833)

Opus and Gemini correctly identify the **0.25 spread calibration floor** in every saved 2025 and 2026 fold. It compresses the combined market probability and Coach adjustment. The intercept applies to every home-cover forecast, so Gemini’s “home-underdog bias” diagnosis is too specific. The plain close beat retrospective v2 on spreads in 2025 and lost in 2026. Gemini’s claim of an immediate win across all three game markets goes beyond the evidence. I’d also drop the hard sign constraints. An injury can hurt a team while its effect *relative to the closing price* goes either way. [Saved model](/workspace/coach-devloop/repo/assets/nfl-model.json) · [Probability calculation](/workspace/coach-devloop/repo/model/nfl_model_v2.py:609) · [Spread results](/workspace/coach-devloop/repo/research/market-anchor/results-table.md:17)

### 2. Correct travel before fitting it for spreads or moneylines

**Merge Astra’s venue correction with Opus’s market-anchored travel test.** The raw longitude subtraction gives the 2026 San Francisco–Rams game in Melbourne **17.79688 zones**, and a neutral-site game can overwrite the designated home team’s home longitude. Use dated home venues, wrap longitude across the Date Line, and account for both teams at neutral sites. The registry’s published coefficient is a full-history **win** fit. Fit separate spread and moneyline coefficients on earlier weeks. [Travel calculation](/workspace/coach-devloop/repo/model/required_inputs.py:63) · [Venue update](/workspace/coach-devloop/repo/tools/feature_gate.py:753) · [Feature registry](/workspace/coach-devloop/repo/research/feature-registry.json)

I reproduced Astra’s sensitivity check on the saved nflverse rows. The 2026 spread Brier was **0.248709 for travel vs 0.249737 for the book** on 172 games. When the same predictions were scored without the seven rows above four zones in magnitude, travel lost **0.250993 vs 0.249844**. That shows how much the result depends on those games. Keep them in the corrected test. Opus’s quoted 2026 comparison also mixes **172 travel games with 173 v2 games**. For the replay, rebuild venue state as of each week. The scorecard copies the published home longitudes into its historical folds. [Saved game rows](/workspace/coach-devloop/repo/research/market-anchor/game-rows.csv) · [Study scores](/workspace/coach-devloop/repo/research/market-anchor/results-table.md:19) · [Scorecard fold state](/workspace/coach-devloop/repo/tools/accuracy_scorecard.py:662)

### 3. Test totals using only weather forecasts in hand by the cutoff

**Merge Opus’s fitted totals adjustment with Astra’s timing requirements and Gemini’s pregame input checks.** The December 5 totals challenger had the largest saved improvement of the proposals. Its Brier was **0.24576 vs 0.24834** for reconstructed v2 in 2025 and **0.24789 vs 0.24954** in 2026, with lower log loss in both. But the builder kept observed weather where forecast replacements were missing and still used eventual starters and injury reports with unchecked timing. It lost to the market in 2024, and both reported Brier intervals against the market include zero. The separate wind-only totals test also lost in 2025. [Totals results](/workspace/coach-devloop/repo/research/market-anchor/results-table.md:32) · [Weather substitution](/workspace/coach-devloop/repo/research/market-anchor/build_rows.py:56) · [Wind report](/workspace/coach-devloop/repo/assets/wind-forecast.json)

Start with a weather-only adjustment and the market fallback. Use forecasts and retractable-roof decisions received by the prediction cutoff. `assets/wind-forecast.json` contains aggregate scores and coverage, so it cannot supply the game-level receipts for that replay. Add QB and injury terms individually if verified inputs are available. The availability builder checks reports against kickoff; any earlier prediction cutoff needs its own check. [Weather receipts](/workspace/coach-devloop/repo/tools/wind_forecast.py:234) · [Availability checks](/workspace/coach-devloop/repo/model/pregame_availability.py:188)

### What I’d defer or drop

| Idea | Decision |
|---|---|
| **Moneyline injuries and spread-implied win chance** | **Defer.** Astra’s injury result is real against the market on the registry sample, but the reports used there lack verified timing. Opus is right about the game card, which has no separate Coach win probability. The scorecard does compute one by shifting the book chance with rest and travel, so the baseline depends on which output changes. Test a simple moneyline recalibration before combining injuries, travel and a spread-implied term. [Game card](/workspace/coach-devloop/repo/lib/domain/coach_model.dart:845) · [Scorecard moneyline](/workspace/coach-devloop/repo/tools/accuracy_scorecard.py:1097) · [Injury results](/workspace/coach-devloop/repo/research/feature-registry.json) |
| **Power/Shin, sharp-book consensus and Kalshi** | **Test devigging alone later. Defer the blend.** The game-card spread and total already prefer Pinnacle when a pair is available. The saved price snapshots are from 2026. On the 146 saved Kalshi games, I verified that the one-hour midpoint also had lower log loss, **0.60134 vs 0.60242** for the sportsbook close. That’s a one-season comparison of standalone prices. A fitted blend and comparable 2025 coverage are unavailable. [Game-card prices](/workspace/coach-devloop/repo/lib/domain/coach_model.dart:1083) · [Kalshi rows](/workspace/coach-devloop/repo/research/prediction-markets/backtest.json) |
| **Gemini’s discrete score distribution** | **Defer.** Explicit push probabilities and a shared margin distribution are worth testing after the simpler baselines. The error audit’s “extreme total” slice uses the **final** score. It cannot support a claim about errors at extreme **posted** totals. The claimed key-number improvements are unavailable in the saved tests. [Error audit code](/workspace/coach-devloop/repo/model/error_audit.py:8) |
| **Prop adjustments** | **Keep Astra’s shrunken per-stat weights as the first future test. Drop Opus’s intercept-and-slope bundle and Gemini’s distribution-and-ladder bundle for now.** The Endzone differences are small, every per-stat blend interval includes zero, and its 2026 sample covers four games. The current scorecard has **879 retrospective Coach prop rows** and **32 one-hour sportsbook consensus rows** in 2026. Its 2025 block is **unavailable**. The saved 2025 Endzone rows mix consensus closes and provider fair probabilities, so loading them alone does not establish a timestamped comparison against main. [Endzone results](/workspace/coach-devloop/repo/research/endzone-eval/results_2026-11-22.txt) · [Prop price sources](/workspace/coach-devloop/repo/docs/RESIDUAL_SEARCH.md:5) · [Scorecard](/workspace/coach-devloop/repo/assets/accuracy-scorecard.json) |

For release, freeze each candidate before rescoring and replay it against the actual main forecast on the **same games, lines, outcomes and prediction cutoff**, using earlier weeks only. `beats_main_each_season` requires at least **80 scored observations per side per season** and strictly lower **Brier and log loss** in **both 2025 and 2026**. The current paired scorer covers spreads and totals and hard-codes release evidence as unavailable. The betting-signal gate separately requires **200 scored bets** and a positive lower bound on the **90% closing-line-value interval**. Nothing reviewed here qualifies for promotion. [Model and signal gates](/workspace/coach-devloop/repo/model/gate_math.py:236) · [Paired release evidence](/workspace/coach-devloop/repo/model/paired_scores.py:486)

*A comparison, not a pick.* I used saved repo data and read-only calculations. No files changed, no network calls were made, and the December 14 retest was left untouched.
error: Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 3h31m55s.
AGY_ERROR: {"short_error":"RESOURCE_EXHAUSTED (code 429): Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 3h31m55s.","status":"RESOURCE_EXHAUSTED","error_code":429,"code_kind":"http","retryable":true,"error_id":"7fa91536-5a30-4029-ba91-db4997059773-1"}
codex
I’ll read the handoff and check the gate, scoring code, and live prediction paths before writing `CONSENSUS.md`. I’ll keep this to a research plan and leave the Dec 14 retest untouched.
exec
/bin/bash -lc 'cat docs/HANDOFF_CURSOR.md' in /workspace/coach-devloop/repo
 succeeded in 0ms:
# Handoff to Cursor (November 28, 2026)

Vincent Mamone (GitHub `AddversitY`) is handing Coach to Cursor. This page is
the starting point: what Coach is, how it is built, how to run and test it,
what has been measured against the sportsbooks, and what to do next. It is
[HANDOFF_CODEX.md](HANDOFF_CODEX.md) (Nov 23) brought up to date with `main`
on Nov 28. It links to the detailed docs instead of repeating them.

Where something could not be checked it says **unknown**.

## Who you are working for

- Vincent is not a programmer and mostly reads on his phone. Use plain words,
  short sentences, and one question at a time. He is in US Eastern time.
- He has said to push and merge on your own once tests pass (open a PR,
  let CI go green, merge it, then tell him in one or two plain sentences).
- Goal in his words: a simple chat interface with depth equal to or better
  than Outlier, OddsJam and PropsBot.AI. What matters most is the best
  parlays and straight bets, and suggestions that are more reliable than
  asking a standard AI.

## Rules (Vincent's, do not break)

1. **Free data only.** No paid data plans, trials or signups without his yes.
   The Odds API stays on the free 500-credit plan; don't add calls outside the
   caps in `tools/line_timing.py` and the backend quota.
2. **NFL only.**
3. **Never commit keys or passwords.** Only variable names go in the repo.
   Secrets live as Windows user env vars, Cloudflare Worker secrets and GitHub
   Actions secrets.
4. **Never invent numbers.** Missing data shows as "unavailable".
5. **Model changes ship only if they win a week-based walk-forward test in
   both the 2025 and 2026 seasons** (Brier and log loss), or for betting
   signals, only if they beat the **closing line** (positive CLV) out of
   sample. Otherwise write it up and leave it off. Elo ratings are shown as an
   extra metric only.
6. Scraping logged-out sportsbook and public-betting pages is allowed by
   Vincent. Signed-in scraping is not the plan.

## What Coach is

An NFL betting research assistant you chat with. Ask about a game, spread,
total, moneyline, player prop or parlay, and Coach answers with forecasts,
evidence, ratings and saved sportsbook prices, framed as "a comparison, not
a pick".

- Public app: https://addversity.github.io/coach/ (Flutter web on GitHub Pages)
- Repo: https://github.com/AddversitY/coach (default branch `main`)
- Worker: https://coach-research.dds-dge.workers.dev

## Architecture

| Part | Where | What it does |
| --- | --- | --- |
| Flutter app | `lib/`, `test/` | The chat UI (web, Windows, iOS from one codebase). Answers are built in Dart from bundled `assets/*.json` plus live Worker routes. Flutter **3.47.7**. |
| Cloudflare Worker | `hosting/` (`worker.mjs`, `wrangler.jsonc`, name `coach-research`) | Workers AI interprets questions, a SQLite Durable Object (`CoachState`) stores state, and a `*/2` cron collects logged-out props from FanDuel, Bovada and BetRivers. Serves `/v1/book-prices`, `/v1/ingest`, `/health`. |
| Odds API | `backend/` (local Dart server), `tools/price_history.py`, `tools/line_timing.py` | Game prices from 10 books incl. Pinnacle (one region, 3 credits per call) at T-24h/6h/3h/90m/30m/~10m. |
| Python models | `model/` | nflverse data (CC BY 4.0) into Coach's Line, prop projections, Elo ratings, backtests. Writes JSON into `assets/` and `research/`. |
| Python tools | `tools/` | Evidence refresh, price history, closing lines, self-grade, line shopping, QB news, weather and Kalshi watch, home DraftKings collector. |
| GitHub Actions | `.github/workflows/` | `price-history.yml` (every 30 min), `news-watch.yml` (every 10 min), `niche-watch.yml` (hourly), `refresh-evidence.yml` (daily), `nfl-model.yml` (PRs + weekly refit Tue/Wed/Fri, see [WEEKLY_REFRESH.md](WEEKLY_REFRESH.md)), `data-freshness.yml` (daily, opens an issue when a rating input is behind), `publish-preview.yml` (Pages on push to main), `ios-build.yml`. The bots commit refreshed `assets/*.json` straight to `main`. |

Key data files in `assets/`: `nfl-model.json` (Coach's Line), `price-history.json`,
`closing-lines.json`, `accuracy-scorecard.json`, `suggestion-log.json`,
`line-shop.json`, `qb-news.json`, `prediction-markets.json` (Kalshi),
`weather-watch.json`, `elo-ratings.json`, `prop-closes.json`, `self-grade.json`.

## Run, test, deploy

```bash
# Flutter (needs Flutter 3.47.7; not in a bare cloud box)
flutter pub get && flutter analyze && flutter test

# Worker tests (Node 22+)
cd hosting && npm ci && npm test

# Python tools and models (pip install -r model/requirements.txt first)
python -m unittest discover -s tools -t tools
python -m unittest discover -s model -t model
```

- Last run on `main` (Nov 28): tools 176/176 pass; hosting 155/157 pass.
  The 2 failures are in `hosting/answer-quality.test.mjs` and were already
  failing on Nov 23 (not yet fixed; a good first task). Flutter and model
  suites were not run in the cloud box (no Flutter 3.47.7 / model deps).
- Windows setup: `.\tools\setup.ps1` then `.\tools\flutter.ps1 run -d windows`.
  More in [DEVELOPMENT.md](../DEVELOPMENT.md).
- Web deploy: automatic. Merging to `main` runs `publish-preview.yml`.
- Worker deploy: manual with Vincent's Cloudflare login,
  `wrangler deploy --config hosting/wrangler.jsonc`. See
  [hosting/README.md](../hosting/README.md).
- CI on pull requests: `nfl-model.yml` and `ios-build.yml`.

## Ratings (Elo)

[ELO_RATINGS.md](ELO_RATINGS.md). Kalman-filter Elo for every team and every
snap-taking player (`model/elo_*.py`): QB vs supporting cast, pass/run offense
and defense, special teams, receiver vs passer vs the defense covering him,
offensive and defensive line play, kickers, punters, and line-vs-line
matchups. A 40-99 "overall" mixes the on-field rating with measured traits.
PR #46 added angles: situations (3rd down, red zone, blitz, play-action),
head-coach scheme, QB-receiver chemistry and O-line continuity, travel and
rest, referees, injuries.

**Result:** the ratings track the books closely but do **not** beat the
closing line on games (2015-2026) or on 1,404 2026 props. They show in answers
as "Coach ratings" only and do not change any chance Coach serves. Current
ratings: `research/elo-ratings/ratings_current.json`.

## What has been measured against the books

Short version: **no edge over the closing line has been shown yet.** Coach is
about as accurate as the closing price, not better.

| Test | Result | Doc |
| --- | --- | --- |
| 2026 season scorecard (922 lines, mostly props, as of Nov 28) | Coach Brier 0.25032 vs books 0.25030, log loss 0.69358 vs 0.69357, a tie | `assets/accuracy-scorecard.json`, [SELF_GRADING.md](SELF_GRADING.md) |
| Game model v2 cover chance | Brier 0.2502 vs flat 0.25, no edge | [MODEL.md](MODEL.md) |
| EndzoneAPI props 2024-26 (1,453) | Books 0.2464, model alone 0.2772, served blend 0.2462 | `research/endzone-eval/` |
| Served prop chance | Held near the no-vig price (`propModelWeight = 0.05`) because the model alone loses | [PROP_SPECIALIST.md](PROP_SPECIALIST.md) |
| Line shopping vs Pinnacle (PropLine sample) | Soft openers flagged +2% lost to the close, -1.6% CLV (n=69) | [LINE_SHOPPING.md](LINE_SHOPPING.md) |
| Coach suggestions, live log (Nov 28) | -3.4% CLV (n=269, 90% range -4.1% to -2.7%), beat the close 20% of the time | [SUGGESTION_CLV.md](SUGGESTION_CLV.md) |
| Opening lines 2008-21 | Model gap 4+ at opener +0.6% CLV (not significant) | [OPENING_LINES.md](OPENING_LINES.md) |
| Non-QB starter outs | Lines barely move (WR 0.5, OL 0.25, CB 0.2 pts); negative CLV | [FREE_SIGNALS.md](FREE_SIGNALS.md) |
| 18 public-bias tests | None passed | `research/endzone-eval/public_bias_results_2026-11-22.txt` |
| Niche angles (9 ideas, PR #48) | Mostly no edge; Denver visitor unders and wind/cold kicker unders are proxy-line leads | [NICHE_EDGES.md](NICHE_EDGES.md) |
| Backup projections (PR #49) | Beat backups' own averages; real-price sample too small (6 props) | [BACKUP_PLAYERS.md](BACKUP_PLAYERS.md) |
| Same-game parlay correlation | QB+WR1 lift 1.29, QB+TE1 1.21; no free SGP prices to test against | [SGP_CORRELATION.md](SGP_CORRELATION.md) |

Watch out for look-ahead: comparing to a Pinnacle open that was posted later
falsely showed +3.4%, and using the actual starter at the opener gave +3.0%.

### Leads worth chasing

1. **QB news.** Knowing the starting QB before the line moves is worth about
   +2.3% to +4.4% CLV (upper bound from the backtest). `tools/qb_news.py`
   logs ESPN injury changes with QB Elo and the price when first seen.
   [QB_NEWS.md](QB_NEWS.md).
2. **Early wind unders.** Forecast wind 15+ mph, under at the opener: +1-2%
   CLV, not yet significant. `tools/weather_watch.py`.
3. **Kalshi as a free sharp reference.** Public API, no key. One hour before
   kickoff its Brier was 0.2069 vs book close 0.2074. Saved in
   `assets/prediction-markets.json`. Polymarket is also reachable.
4. **Visiting players at Denver, unders** (yards and receptions). Under lift
   +6.3% (2007-14) and +2.9% (2015-21) on a proxy line (player's 10-game
   median); the same Denver defense away from altitude shows nothing. Not yet
   tested on real closing lines. [NICHE_EDGES.md](NICHE_EDGES.md).
5. **Kicking-points unders in 15+ mph wind or 32°F or colder.** Under lift
   +4.6% / +4.7% on a proxy line, strongest for strong-legged kickers. No free
   kicker prop prices yet, so live alerts are logged without a price.
6. Smaller leads: milestone overs in the last two weeks (+7.0% / +4.2% lift),
   and betting against a team likely to rest starters in the final week
   (+5.0% / +5.6% CLV, only 40 games).

### Niche edge tests (PR #48, Nov 23)

Nine ideas in [NICHE_EDGES.md](NICHE_EDGES.md) (`model/niche_backtest.py`,
`model/player_angles_backtest.py`). No edge: sticky prop lines (lost badly),
dome/turf/altitude game totals, revenge games, short weeks and Thanksgiving,
first-quarter/first-half scripting, teams out of the race. Slow books
(BetWay, Courtside, Dabble barely follow Pinnacle) still lose after the
margin at every real sportsbook. Leads are listed above. Live logs, hourly in
`niche-watch.yml`: `assets/niche-watch.json`, `assets/public-splits.json`
(signals only, never shown in the app), `assets/book-lag.json`, all scored by
`tools/edge_log.py`.

### Backup players stepping in (PR #49, Nov 23)

[BACKUP_PLAYERS.md](BACKUP_PLAYERS.md). When a starting QB/RB/WR/TE is newly
ruled out, Coach projects his backup (`model/backup_backtest.py`; fitted
share of the missing starter's volume: QB 0.72, RB carries 0.43, WR targets
0.20, TE targets 0.31). On 265 step-ins in 2021-25 the projection beat the
backup's own recent average in every market but one, but ran high for backup
QBs and RBs (207 vs 166 passing yards). Real-price test: only 6 props, says
nothing. `tools/backup_watch.py` runs in the 10-minute news watch, logs the
first price after the news to `assets/backup-watch.json`, and grades it by
CLV. Game answers show a "Next man up" line marked as research.

### Live grading toward ~200 bets

Every flagged bet (line shop, QB news, Coach suggestions) is saved with the
price and time shown, then graded by closing line value. A flag type becomes a
real pick only after **200 scored bets** with the low end of the 90% CLV range
above zero. As of Nov 23: suggestions have 97 graded (-2.8% CLV), line shop
and QB news have 0 live graded. Niche angles and backup step-ins started logging Nov 23.

Live counts on Nov 28 (from the files below):

| Log | Scored | CLV (90% range) | Status |
| --- | --- | --- | --- |
| Suggestions | 269 | -3.4% (-4.1 to -2.7) | fails, below zero |
| Line shop (soft book vs Pinnacle no-vig) | 11 | **+4.0% (+2.3 to +5.8)**, beat close 91% | most promising, needs 200 |
| Niche angles | 253 | -5.6% (-6.1 to -5.2) | fails (mostly Thanksgiving short-week rows) |
| Slow books (book-lag) | 10 | -1.8% (-3.7 to +0.1) | too few |
| QB news | 0 (4 alerts) | none yet | waiting |
| Backup step-ins | 0 (9 current) | none yet | waiting |

Files: `assets/suggestion-log.json`,
`assets/line-shop.json`, `assets/qb-news.json`, `assets/niche-watch.json`,
`assets/book-lag.json`, `assets/backup-watch.json`.

## Pending: desktop DraftKings collector

DraftKings, BetMGM and Caesars block every free server (Actions, Worker, cloud
boxes). Only Vincent's home connection works. `tools/home_collector.py`
([HOME_COLLECTOR.md](HOME_COLLECTOR.md)) runs on his always-on Windows desktop
every 5 minutes and pushes DraftKings props into the Worker's
`/v1/book-prices` store (it merges with the cron's FanDuel/Bovada/BetRivers
rows). A dry run there got 199 prices (DraftKings needs an `Accept-Language`
header). Caesars returns 403 even from home; BetMGM is untested.

**Still not running (checked Nov 28):** the Worker's `/v1/book-prices` has
1,120 rows, all FanDuel (467), Bovada (356) and BetRivers (297), and **no
DraftKings rows**. Vincent still needs to set `BOOK_PROPS_INGEST_SECRET` as
a Windows user variable and run the Coach setup script
(`Documents\Coach\finish_setup.ps1`, which creates the scheduled task, makes a
new secret and walks through pasting it into GitHub and Cloudflare). If the
secret is rotated, the GitHub Actions secret and the Worker secret must both
get the new value. Check: `/v1/book-prices` has no `draftkings` rows until this
is done.

## Open ideas (not started unless noted)

Backup players, prop line anchoring, public-money fade, turf/stadium splits,
revenge spots and slow books were all tested on Nov 23 (sections above).
What is left:

- **Public-money fade, properly:** `tools/public_splits.py` now saves free
  SportsBettingDime signals going forward; a real test needs a season of them.
- **Kicker prop prices:** needed to test the wind/cold kicking under.
- **Book blind spots:** niche props (longest reception, kicking points,
  tackles). `tools/book_props.py` now publishes `unmappedMarketLabels` so the
  labels can be mapped after a game-day run. [NICHE_PROPS.md](NICHE_PROPS.md).
- Show a fair same-game-parlay price in parlay answers.
- Refit `propModelWeight` as more two-sided closes arrive.

## Cross-line prop comparison (November 28, 2026)

`prop-consensus` still needs 3 books on the exact same line. `prop-crossline` reads main and alternate lines already saved in `/v1/book-prices`, takes the margin out, and fits a curve (normal for yards, attempts and completions; Poisson for receptions and passing touchdowns). It names a price that pays at least 3% more than the fair chance read off the other books, when that chance is between 10% and 90%. A yards price with no ladder for that player stays unavailable. A main line that disagrees with that book's own other lines is named too. The words stay "Best price vs other books". The log is `assets/prop-crossline.json`, graded like prop-consensus (Pinnacle no-vig close, otherwise the book median). Scored bets on November 28: 0. It is not a pick. The served chance does not change. Collectors now keep alternate lines (FanDuel, Bovada, BetRivers, and the home DraftKings/BetMGM script). This changes `hosting/worker.mjs`, so the live prices do not include the new lines until the Worker is deployed.

## Slow book (November 28, 2026)

`assets/book-lag.json` already measured a different rule: a book still on a number after any two other books moved. That log has 10 scored bets, closing-line value -1.8% (-3.7 to +0.1). It does not clear the bar.

`tools/slow_book.py` is the separate comparison. A sharp move is Pinnacle when Pinnacle posted both sides. Kalshi is used only when a Kalshi price series is in the saved rows. Otherwise the reference is the median of at least 3 other books. The sentence is "This book hasn't moved yet." It is a comparison, not a pick. The log is `assets/slow-book.json`, graded by closing line value the same way. This changes `hosting/worker.mjs`.

Measured on the price history saved through 2026-11-27T14:12:56.889530Z. Kalshi series: unavailable. Scored closing-line bets: 0. Pinnacle follow times were measured for 8 book-and-market rows (37 moves, 23 still open in that count). The median of those median hours is 10.93, shortest 8.32, longest 18.41. The other-books reference was measured for 14 rows. The median of those median hours is 13.23, shortest 4.47, longest 33.46. At that run, 13 current flags were against Pinnacle and 41 were against the other books. These hours are not a claim that the stale price wins.

## Star and popular-team unders (November 28, 2026)

Logged test only. Not shown as a pick. `assets/star-unders.json`. Closing-line value is unavailable: the saved Endzone history quote is the closing price, and there is no earlier price. The line-shop log is game moneylines and spreads, so prop-under closing-line value there is unavailable.

Profit of betting the under at the saved closing price. Stars (prior-season fantasy rank, top 12 QB and TE, top 24 RB and WR): 2024 n=67, mean -0.4084 (90% range -0.5812 to -0.2378), under hit rate 0.3134 against a no-vig under chance of 0.4943. 2025 n=200, mean -0.0761 (-0.1843 to 0.0372), hit rate 0.49 against 0.4972. No 2026 rows in those history-price files. All star rows n=267, mean -0.1595 (-0.2514 to -0.0624). The closing number was higher than the opening number (against the under): stars 2025 mean close-minus-open 0.3 (0.025 to 0.57).

Popular teams (DAL, GB, PIT, KC, SF, PHI): 2024 n=12, mean -0.048 (-0.5227 to 0.4202). 2025 n=32, mean -0.0101 (-0.2836 to 0.2698). All n=44, mean -0.0205 (-0.2611 to 0.1988).

Fair closes with no price, so profit is unavailable. Star under hit rate: 2024 n=63, 0.4444 against 0.5018. 2025 n=295, 0.5525 against 0.5031. 2026 n=36, 0.6389 against 0.5097. Popular teams: 2025 n=271, 0.4797 against 0.5024. 2026 n=19, 0.5789 against 0.5119. Unders on stars do not beat the close.

## Usage when a top player is out (November 28, 2026)

Week-by-week check on the free nflverse stats, 2025 and 2026. The share forecast is compared with the player's own recent average (Brier 0.25 and log loss 0.6931 for a coin flip at that average). It does not win both seasons, so it does not change a served number. `assets/usage-redistribution.json`. Closing-line value is unavailable: these games are not paired with a prop price.

Receiving targets when the top receiver is out: 2025 n=558, Brier 0.2667 against 0.25, log loss 0.7525 against 0.6931. 2026 n=455, Brier 0.2634 against 0.25, log loss 0.7452 against 0.6931. Carries when the top back is out: 2025 n=197, Brier 0.2819, log loss 0.802. 2026 n=101, Brier 0.2696, log loss 0.7852. Targets when the top tight end is out: 2025 n=846, Brier 0.3007, log loss 0.8414. 2026 n=205, Brier 0.2914, log loss 0.8035. Quarterback attempts when the top receiver is out: 2025 n=40, Brier 0.19 against 0.25, log loss 0.5458 against 0.6931. 2026 n=49, Brier 0.2394 against 0.25, log loss 0.7198 against 0.6931. The 2026 log loss did not win.

In past games without the top player, the next receiver averaged 20.8% of the remaining work over 388 games, the third receiver 13.9% over 367, the top tight end 18.2% over 197, and the next back 47.3% over 210. That sentence is context on an injury listing. It is a comparison, not a pick. This changes `hosting/worker.mjs`.

## Wind and kickers (November 28, 2026)

A passing, kicking, or game-total answer now carries the pre-kickoff forecast: wind, temperature, and rain. The sentence says the chance is not changed. A dome or a closed roof stays out. The live card reads Open-Meteo (wind, temperature, and rain). The National Weather Service hourly forecast still supplies wind and temperature when Open-Meteo is down; rain on that path stays unavailable.

The test uses the free Open-Meteo Historical Forecast API, the model run from about a day before kickoff (`previous_day1`). It does not use the archive and it does not use the wind recorded on game day. Outdoor games only. The closing number is scored as a 50% chance. A push is left out. Week-based walk-forward, trained only on earlier weeks, 2024 included so 2025 week 1 has history. A season wins only with at least 30 games and a better Brier score and a better log loss than 0.5.

Totals, 2025: n=180, Brier 0.2511 vs 0.25, log loss 0.6954 vs 0.6931, does not beat the close. Totals, 2026: n=115, Brier 0.2477 vs 0.25, log loss 0.6885 vs 0.6931, beats the close. Passing yards, 2025: n=21, Brier 0.2746 vs 0.25, log loss 0.7434 vs 0.6931, does not beat the close (also under 30 games). Passing yards, 2026: n=47, Brier 0.2444 vs 0.25, log loss 0.6818 vs 0.6931, beats the close. Field goals made: unavailable. No free closing line for field goals made is in the saved samples. It does not pass both seasons, so the served chance is not changed. The log is `assets/wind-forecast.json`. Going forward, `tools/weather_watch.py` keeps saving the pre-kickoff Open-Meteo forecast (wind, temperature, rain) for upcoming outdoor games. This changes `hosting/worker.mjs`. Book collectors are unchanged.

Saved price history through the current file has no kicker rows. Collectors now keep a posted "kicking points" or "field goals made" price (FanDuel, Bovada, BetRivers, and the home DraftKings/BetMGM script) and the prop comparison can read it. A longest-field-goal label is not that market. Until a book posts one, the kicker price is unavailable.

## Feature gate (November 29, 2026)

Player efficiency, injuries, rest, and weather were scored one at a time in `tools/feature_gate.py`. The write-up is `research/feature-registry.json`. This is a comparison, not a pick. A feature is promoted only when Brier and log loss both beat the closing no-vig chance in 2025 and in 2026. Closing-line value is unavailable, so nothing is a betting signal.

`travel_zones` is the only promotion. 2025 win n=271, Brier 0.21208 against 0.21214, log loss 0.60923 against 0.60938. 2025 cover n=271, Brier 0.24925 against 0.24959, log loss 0.69164 against 0.69232. 2026 win n=166, Brier 0.21369 against 0.21421, log loss 0.617 against 0.61782. 2026 cover n=160, Brier 0.24864 against 0.25025, log loss 0.69035 against 0.69365. The stored weight is -0.0544322 on the closing win chance (mean 0.08701186, scale 1.57739165, 1232 completed rows). It is not added on top of Coach's Line, which already has a travel term. The card number is unchanged.

Every other feature was rejected. Yards after contact and charted yards per route are unavailable: those columns are not in the free play-by-play files. 2025 prop closes are unavailable in the saved prop file. The full table is in the registry.

Required inputs, 2025: 272 played games, injury 272 available, rest 272 available, weather 180 available and 92 neutral, none unavailable. 2026: 168 played games, injury 168 available, rest 167 available and 1 unavailable (`2026_11_MIN_SF`, Estadio Banorte is not in the stadium list), weather 115 available, 52 neutral, 1 unavailable (same game). A missing input widens the shown band from 13 to 14.95 and does not change the served chance.

## Next steps (in order)

1. Fix the 2 failing tests in `hosting/answer-quality.test.mjs`.
2. Keep the line-shop log growing toward 200 scored bets; it is the only
   live log with CLV above zero so far (n=11). Don't promote it to a pick
   before the 200-bet gate.
3. Help Vincent finish the home DraftKings collector (section above), one
   step at a time, so prop prices include DraftKings.
4. When QB-news and backup step-in alerts get scored, check their CLV.
5. After a game-day run, map any new `unmappedMarketLabels`. Kicker labels
   that say "kicking points" or "field goals made" are already kept. A
   kicker price is still unavailable until a book posts one.
6. Refit `propModelWeight` as more two-sided closes arrive
   (`assets/self-grade.json` has 861 prop closes; gate is 1,000).

## GitHub state (checked Nov 28, 2026)

- Every branch on GitHub points at a commit that is already in `main`
  (checked each branch tip against merged PR heads). Nothing is waiting to
  be merged. Since PR #49 the only new commits on `main` are the bots' data
  refreshes.
- Old open PRs #7 and #8 were closed on Nov 28: their work went into `main`
  through PR #10.
- Old `claude/*`, `cursor/*` and `codex/*` branches are all merged; ignore
  them. Work on a new branch and open a PR into `main`.

## Other docs

- [HANDOFF_CODEX.md](HANDOFF_CODEX.md): the Nov 23 version of this page.
- [HANDOFF_CLAUDE.md](HANDOFF_CLAUDE.md): Cursor's Nov 22 handoff (book
  layouts, rules, EndzoneAPI and public-bias details).
- [COACH_WORKSPACE.md](COACH_WORKSPACE.md): current product shape.
- [HANDOFF.md](HANDOFF.md): older, long handoff from the first Codex era.
  Historical sections do not override this page.
- [BOOK_PROPS.md](BOOK_PROPS.md), [PROVIDERS.md](PROVIDERS.md),
  [GAME_ANALYSIS.md](GAME_ANALYSIS.md), [PROP_CHANCE.md](PROP_CHANCE.md).

exec
/bin/bash -lc 'git status --short --branch; ls -l CONSENSUS.md; cat model/gate_math.py; cat model/paired_scores.py' in /workspace/coach-devloop/repo
 succeeded in 0ms:
## main...origin/main
ls: cannot access 'CONSENSUS.md': No such file or directory
"""Week-based walk-forward scores for one feature at a time.

The closing no-vig chance stays in the prediction. A fit may add the feature
using earlier weeks only. Same-week games are not used. The penalty and the
sample floors were set before the 2025 and 2026 scores were read.
"""

from __future__ import annotations

import math

import numpy as np

# At least this many earlier rows before a week is scored.
MIN_TRAIN = 120
# A season cannot pass on a smaller scored sample.
MIN_SEASON = 80
# Penalty on a standardized coefficient. Not tuned on 2025 or 2026.
RIDGE = 1.0
# A betting signal needs this many scored bets, and the low end of this
# interval has to be above zero. The repo's other logs use a 90% interval.
SIGNAL_BETS = 200
TEST_SEASONS = (2025, 2026)


def finite(value) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number)


def logit(probability) -> np.ndarray:
    clipped = np.clip(np.asarray(probability, dtype=float), 1e-6, 1.0 - 1e-6)
    return np.log(clipped / (1.0 - clipped))


def sigmoid(value) -> np.ndarray:
    raw = np.asarray(value, dtype=float)
    out = np.empty(raw.shape, dtype=float)
    positive = raw >= 0
    out[positive] = 1.0 / (1.0 + np.exp(-raw[positive]))
    exponential = np.exp(raw[~positive])
    out[~positive] = exponential / (1.0 + exponential)
    return out


def brier(outcome, probability) -> float:
    actual = np.asarray(outcome, dtype=float)
    chance = np.asarray(probability, dtype=float)
    return float(np.mean((chance - actual) ** 2))


def log_loss(outcome, probability) -> float:
    actual = np.asarray(outcome, dtype=float)
    chance = np.clip(np.asarray(probability, dtype=float), 1e-6, 1.0 - 1e-6)
    return float(-np.mean(actual * np.log(chance) + (1.0 - actual) * np.log(1.0 - chance)))


def fit_offset(outcome, baseline, features, ridge: float = RIDGE) -> np.ndarray:
    """Logistic coefficient with the closing log-odds held fixed.

    ``features`` is n by k and already standardized on the training rows.
    """
    actual = np.asarray(outcome, dtype=float)
    design = np.atleast_2d(np.asarray(features, dtype=float))
    if design.shape[0] != len(actual):
        design = design.T
    width = design.shape[1]
    beta = np.zeros(width)
    offset = logit(baseline)
    penalty = np.eye(width) * float(ridge)
    for _ in range(30):
        mean = sigmoid(offset + design @ beta)
        weight = np.clip(mean * (1.0 - mean), 1e-6, None)
        gradient = design.T @ (actual - mean) - float(ridge) * beta
        hessian = (design.T * weight) @ design + penalty
        try:
            step = np.linalg.solve(hessian, gradient)
        except np.linalg.LinAlgError:
            break
        largest = float(np.max(np.abs(step))) if step.size else 0.0
        if largest > 5.0:
            step = step * (5.0 / largest)
        beta = beta + step
        if largest < 1e-8:
            break
    return beta


def _week_key(row) -> int:
    return int(row["season"]) * 100 + int(row["week"])


def score_column(
    rows,
    value: str,
    baseline: str,
    outcome: str,
    seasons=TEST_SEASONS,
    min_train: int = MIN_TRAIN,
    ridge: float = RIDGE,
) -> dict:
    """Score one column. Rows with a missing value are left out, not filled in.

    Returns season blocks plus ``folds``, each of which records that the
    newest training week is strictly earlier than the test week.
    """
    usable = []
    for row in rows:
        if not finite(row.get(value)) or not finite(row.get(baseline)) or not finite(row.get(outcome)):
            continue
        usable.append(row)
    by_week: dict[int, list] = {}
    for row in usable:
        by_week.setdefault(_week_key(row), []).append(row)
    scored = {int(season): {"y": [], "model": [], "base": [], "betas": []} for season in seasons}
    folds = []
    for key in sorted(by_week):
        season = key // 100
        if season not in scored:
            continue
        train = [row for week, group in by_week.items() if week < key for row in group]
        test = by_week[key]
        if len(train) < min_train or not test:
            continue
        raw = np.array([float(row[value]) for row in train], dtype=float)
        center = float(np.mean(raw))
        scale = float(np.std(raw))
        if not math.isfinite(scale) or scale < 1e-8:
            continue
        design = ((raw - center) / scale).reshape(-1, 1)
        beta = fit_offset(
            [float(row[outcome]) for row in train],
            [float(row[baseline]) for row in train],
            design,
            ridge,
        )
        test_raw = np.array([float(row[value]) for row in test], dtype=float)
        test_base = np.array([float(row[baseline]) for row in test], dtype=float)
        prediction = sigmoid(logit(test_base) + ((test_raw - center) / scale) * float(beta[0]))
        bucket = scored[season]
        bucket["y"].extend(float(row[outcome]) for row in test)
        bucket["model"].extend(float(item) for item in prediction)
        bucket["base"].extend(float(item) for item in test_base)
        bucket["betas"].append(float(beta[0]))
        folds.append(
            {
                "testKey": int(key),
                "maxTrainKey": int(max(week for week in by_week if week < key)),
                "nTrain": len(train),
            }
        )
    return {
        "seasons": {str(season): _summarize(scored[season]) for season in seasons},
        "folds": folds,
    }


def _summarize(bucket: dict) -> dict:
    count = len(bucket["y"])
    if count == 0:
        return {"status": "unavailable", "n": 0}
    return {
        "status": "scored",
        "n": count,
        "brier": brier(bucket["y"], bucket["model"]),
        "brierBaseline": brier(bucket["y"], bucket["base"]),
        "logLoss": log_loss(bucket["y"], bucket["model"]),
        "logLossBaseline": log_loss(bucket["y"], bucket["base"]),
        "meanBeta": float(np.mean(bucket["betas"])) if bucket["betas"] else None,
    }


def served_fit(rows, value: str, baseline: str, outcome: str, min_rows: int = MIN_TRAIN) -> dict | None:
    """One coefficient for the next game, fit on every completed row.

    This is not the promotion test. Promotion uses the week-by-week scores.
    The weight for a later game uses only rows that are already finished.
    """
    usable = []
    for row in rows:
        if not finite(row.get(value)) or not finite(row.get(baseline)) or not finite(row.get(outcome)):
            continue
        usable.append(row)
    if len(usable) < min_rows:
        return None
    raw = np.array([float(row[value]) for row in usable], dtype=float)
    center = float(np.mean(raw))
    scale = float(np.std(raw))
    if not math.isfinite(scale) or scale < 1e-8:
        return None
    design = ((raw - center) / scale).reshape(-1, 1)
    beta = fit_offset(
        [float(row[outcome]) for row in usable],
        [float(row[baseline]) for row in usable],
        design,
    )
    coefficient = float(beta[0])
    if not math.isfinite(coefficient):
        return None
    return {"beta": coefficient, "trainMean": center, "trainSd": scale, "n": len(usable)}


def season_beats(block: dict | None, min_season: int = MIN_SEASON) -> bool:
    """True only when this season was scored and both scores are strictly lower."""
    if not block or block.get("status") != "scored":
        return False
    if int(block.get("n") or 0) < min_season:
        return False
    return (
        float(block["brier"]) < float(block["brierBaseline"])
        and float(block["logLoss"]) < float(block["logLossBaseline"])
    )


def season_scores_json(raw: dict | None) -> dict[str, dict]:
    """``{season: [brier sum, scored, log-loss sum]}`` as one plain block per season."""
    out: dict[str, dict] = {}
    for season, bucket in sorted((raw or {}).items()):
        try:
            total_brier, count, total_log = float(bucket[0]), int(bucket[1]), float(bucket[2])
        except (IndexError, TypeError, ValueError):
            continue
        if count <= 0:
            continue
        out[str(int(season))] = {
            "n": count,
            "brier": total_brier / count,
            "logLoss": total_log / count,
        }
    return out


def beats_main_each_season(
    candidate: dict | None,
    main: dict | None,
    seasons=TEST_SEASONS,
    min_n: int = MIN_SEASON,
) -> bool:
    """True only when the candidate beats main in every test season on its own.

    In each season both the Brier score and the log loss have to be strictly
    lower than main's, on at least ``min_n`` scored games each. A missing
    season, a missing score, or a tie fails. A pooled win across seasons never
    counts: one good season cannot carry a bad one.
    """
    if not candidate or not main or not seasons:
        return False
    for season in seasons:
        mine = candidate.get(str(season)) or candidate.get(season)
        theirs = main.get(str(season)) or main.get(season)
        if not mine or not theirs:
            return False
        try:
            n_mine, n_theirs = int(mine.get("n") or 0), int(theirs.get("n") or 0)
            values = [float(mine["brier"]), float(mine["logLoss"]), float(theirs["brier"]), float(theirs["logLoss"])]
        except (KeyError, TypeError, ValueError):
            return False
        if n_mine < min_n or n_theirs < min_n or not all(math.isfinite(v) for v in values):
            return False
        if not (values[0] < values[2] and values[1] < values[3]):
            return False
    return True


def decide_model(markets: dict, required: tuple[str, ...], seasons=TEST_SEASONS) -> str:
    """``promoted`` only when every required market wins in every test season.

    Anything else is ``rejected``. ``candidate`` is reserved for a feature
    that has not been run.
    """
    for season in seasons:
        season_markets = markets.get(str(season)) or markets.get(season) or {}
        for market in required:
            if not season_beats(season_markets.get(market)):
                return "rejected"
    return "promoted"


def decide_signal(scored_bets, clv_low, minimum: int = SIGNAL_BETS) -> str:
    """A signal is promoted only after enough bets beat the close.

    A missing count or a missing interval is rejected. The low end has to be
    above zero. This does not make the result a pick.
    """
    if scored_bets is None or clv_low is None:
        return "rejected"
    try:
        count = int(scored_bets)
        low = float(clv_low)
    except (TypeError, ValueError):
        return "rejected"
    if count < minimum or not math.isfinite(low) or low <= 0:
        return "rejected"
    return "promoted"
"""Compare version 1 and version 2 game by game, not by season totals.

Two season scores with the same game count can still cover different games.
This pairs each walk-forward forecast by season, week, game ID and market,
and keeps a pair only when both versions saw the same closing line and the
same result. Everything else is reported, not dropped silently:

* unmatched: a forecast only one version made;
* excluded: a duplicate key, a blank or broken row (including a season or
  week that is not a whole number in range, and a probability, line or result
  given as True or False), or a line or result that differs between the two
  versions. Lines must be exactly equal; there is no tolerance. Each side keeps its own reason in the list, but a
  game and market counts once in the excluded totals however many sides or
  reasons it has;
* pushes: matched games with no cover or over result. They carry no Brier or
  log-loss score.

Every market reports both test seasons. A season with no usable pair says
``unavailable`` with its push, unmatched and excluded counts, instead of
disappearing from the report.

Differences are candidate minus main, so a negative number means the
candidate's error was lower. Standard errors come from a bootstrap that
resamples whole weeks, because games in one week share news and weather.
The draws use a fixed seed, so the same input gives the same numbers.

This is a comparison of two forecasts, not a pick.

Retrospective only. Version 2's historical rows use the eventual starting
quarterbacks without a pregame timestamp, archived rain that includes hours
after kickoff, and injury reports whose timing is not checked. Version 1's
rows use injury-report Out counts whose publication time was never checked
against kickoff either. Every report
built here is marked ``retrospective`` with release evidence ``unavailable``,
and ``release_evidence`` has no switch that turns it into a pass. Release
evidence needs a replay that checks each game's inputs were known before
kickoff, and that replay does not exist yet.
"""

from __future__ import annotations

import math
import numbers
from typing import Iterable

import numpy as np

from gate_math import MIN_SEASON, TEST_SEASONS, beats_main_each_season
from nfl_model import bernoulli_log_loss

MARKETS = ("spread", "total")
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 20251
# The first NFL season. A season key below this, or a week below 1, is broken.
FIRST_SEASON = 1920
# The last NFL week, the Super Bowl in an 18-game season. A week above this is broken.
LAST_WEEK = 22

# What a replay has to show for each game before paired scores can count as
# release evidence. None of it is checked yet.
PREGAME_INPUTS = (
    "Starting quarterbacks known before kickoff, with a timestamp",
    "Weather taken from hours before kickoff only",
    "Injury reports published before kickoff, with a timestamp, for both versions",
)
RETROSPECTIVE = (
    "Retrospective comparison, not release evidence. Version 2's history uses the "
    "eventual starting quarterbacks without a pregame timestamp, archived rain that "
    "includes hours after kickoff, and injury reports whose timing is not checked. "
    "Version 1's history uses injury-report Out counts whose publication time was "
    "never checked against kickoff."
)
# Missing attribute marker: a forecast with no ``outcome`` field is broken,
# while an explicit ``outcome=None`` is a push.
_MISSING = object()


def _whole(value) -> int | None:
    """A season or week as an int, or None when it is not a whole finite number.

    ``int()`` would turn week 1.9 into week 1 and raise on infinity, so a
    fractional, infinite, boolean or text value is refused instead.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        number = float(value)
        if math.isfinite(number) and number.is_integer():
            return int(number)
    return None


def _season_week(row) -> tuple[int | None, int | None]:
    season = _whole(getattr(row, "season", None))
    week = _whole(getattr(row, "week", None))
    if season is not None and season < FIRST_SEASON:
        season = None
    if week is not None and not 1 <= week <= LAST_WEEK:
        week = None
    return season, week


def _key(row) -> tuple:
    season, week = _season_week(row)
    return (season, week, str(getattr(row, "game_id", "") or ""), str(getattr(row, "market", "") or ""))


def _finite(value) -> bool:
    """A finite number. True and False are not numbers here."""
    if isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def invalid_reason(row) -> str | None:
    """Why one forecast cannot be paired, or None when it can."""
    season, week = _season_week(row)
    if season is None:
        return "bad_season"
    if week is None:
        return "bad_week"
    if not str(getattr(row, "game_id", "") or "").strip():
        return "missing_game_id"
    if getattr(row, "market", None) not in MARKETS:
        return "unknown_market"
    if not _finite(getattr(row, "line", None)):
        return "missing_line"
    probability = getattr(row, "probability", None)
    if not _finite(probability) or not 0.0 <= float(probability) <= 1.0:
        return "bad_probability"
    outcome = getattr(row, "outcome", _MISSING)
    if outcome is _MISSING:
        return "missing_outcome"
    if outcome is not None and (not _finite(outcome) or float(outcome) not in (0.0, 1.0)):
        return "bad_outcome"
    return None


def _entry(key, side: str, reason: str | None = None) -> dict:
    season, week, game_id, market = key
    out = {"season": season, "week": week, "gameId": game_id, "market": market, "side": side}
    if reason is not None:
        out["reason"] = reason
    return out


def _index(rows: Iterable, side: str, excluded: list[dict]) -> tuple[dict, set]:
    """Valid forecasts by key, and the keys that were thrown out.

    Invalid rows and every copy of a duplicate key are excluded.
    """
    found: dict[tuple, list] = {}
    dropped: set = set()
    for row in rows:
        reason = invalid_reason(row)
        key = _key(row)
        if reason is not None:
            excluded.append(_entry(key, side, reason))
            dropped.add(key)
            continue
        found.setdefault(key, []).append(row)
    kept = {}
    for key, group in found.items():
        if len(group) > 1:
            excluded.append(_entry(key, side, "duplicate"))
            dropped.add(key)
            continue
        if key not in dropped:
            kept[key] = group[0]
    return kept, dropped


def _line(row) -> float:
    """The closing line as a float, with -0.0 read as 0.0.

    Both versions record a spread as the home betting number (negative means
    the home team lays points), so only the sign of zero needs normalizing.
    Two lines pair only when they are then exactly equal.
    """
    return float(row.line) + 0.0


def pair_predictions(main: Iterable, candidate: Iterable) -> dict:
    """Pair two lists of forecasts. Returns pairs, pushes, unmatched and excluded rows."""
    excluded: list[dict] = []
    left, left_dropped = _index(main, "main", excluded)
    right, right_dropped = _index(candidate, "candidate", excluded)
    pairs: list[dict] = []
    pushes: list[dict] = []
    unmatched: list[dict] = []
    for key in sorted(set(left) | set(right)):
        if key not in right:
            if key in right_dropped:
                excluded.append(_entry(key, "main", "partner_excluded"))
            else:
                unmatched.append(_entry(key, "main"))
            continue
        if key not in left:
            if key in left_dropped:
                excluded.append(_entry(key, "candidate", "partner_excluded"))
            else:
                unmatched.append(_entry(key, "candidate"))
            continue
        a, b = left[key], right[key]
        if _line(a) != _line(b):
            excluded.append(_entry(key, "both", "line_mismatch"))
            continue
        if (a.outcome is None) != (b.outcome is None) or (
            a.outcome is not None and float(a.outcome) != float(b.outcome)
        ):
            excluded.append(_entry(key, "both", "outcome_mismatch"))
            continue
        season, week, game_id, market = key
        row = {
            "season": season,
            "week": week,
            "gameId": game_id,
            "market": market,
            "line": _line(a),
            "outcome": None if a.outcome is None else float(a.outcome),
            "main": float(a.probability),
            "candidate": float(b.probability),
        }
        (pushes if a.outcome is None else pairs).append(row)
    return {"pairs": pairs, "pushes": pushes, "unmatched": unmatched, "excluded": excluded}


def _losses(probability: float, outcome: float) -> tuple[float, float]:
    return (probability - outcome) ** 2, bernoulli_log_loss(probability, outcome)


def week_bootstrap(
    week_sums: dict[int, tuple[float, float, int]],
    draws: int = BOOTSTRAP_DRAWS,
    seed=BOOTSTRAP_SEED,
) -> tuple[float | None, float | None]:
    """Standard errors of the mean Brier and log-loss differences, resampling whole weeks.

    ``week_sums`` maps a week to (Brier difference sum, log-loss difference
    sum, games). Fewer than two weeks gives None: there is no spread to read.
    """
    weeks = sorted(week_sums)
    if len(weeks) < 2 or draws < 2:
        return None, None
    brier = np.array([week_sums[w][0] for w in weeks], dtype=float)
    log = np.array([week_sums[w][1] for w in weeks], dtype=float)
    count = np.array([week_sums[w][2] for w in weeks], dtype=float)
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(weeks), size=(int(draws), len(weeks)))
    games = count[picks].sum(axis=1)
    brier_means = brier[picks].sum(axis=1) / games
    log_means = log[picks].sum(axis=1) / games
    return float(np.std(brier_means, ddof=1)), float(np.std(log_means, ddof=1))


def _season_block(rows: list[dict], pushes: int, draws: int, seed) -> dict:
    main_brier = main_log = cand_brier = cand_log = 0.0
    by_week: dict[int, list[float]] = {}
    for row in rows:
        mb, ml = _losses(row["main"], row["outcome"])
        cb, cl = _losses(row["candidate"], row["outcome"])
        main_brier += mb
        main_log += ml
        cand_brier += cb
        cand_log += cl
        bucket = by_week.setdefault(row["week"], [0.0, 0.0, 0])
        bucket[0] += cb - mb
        bucket[1] += cl - ml
        bucket[2] += 1
    n = len(rows)
    brier_se, log_se = week_bootstrap({w: tuple(b) for w, b in by_week.items()}, draws, seed)
    return {
        "n": n,
        "pushes": pushes,
        "weeks": len(by_week),
        "main": {"brier": main_brier / n, "logLoss": main_log / n},
        "candidate": {"brier": cand_brier / n, "logLoss": cand_log / n},
        "difference": {"brier": (cand_brier - main_brier) / n, "logLoss": (cand_log - main_log) / n},
        "standardError": {"brier": brier_se, "logLoss": log_se},
    }


def _pair_key(row: dict) -> tuple:
    return (row.get("season"), row.get("week"), row.get("gameId"), row.get("market"))


def distinct_pairs(rows: list[dict]) -> int:
    """How many game-market pairs ``rows`` cover.

    One broken forecast leaves two entries, its own reason and the partner's
    ``partner_excluded``, and a pair can carry several reasons. Each pair
    counts once.
    """
    return len({_pair_key(row) for row in rows})


def _count(rows: list[dict], market: str, season: int) -> int:
    return distinct_pairs([row for row in rows if row.get("market") == market and row.get("season") == season])


def paired_report(
    main: Iterable,
    candidate: Iterable,
    draws: int = BOOTSTRAP_DRAWS,
    seed: int = BOOTSTRAP_SEED,
    required_seasons=TEST_SEASONS,
) -> dict:
    """Season-by-season paired scores for both markets.

    Every season in ``required_seasons`` is reported for every market, and so
    is any other season with a pair or a push. A season with no scored pair
    is ``unavailable``, never left out.
    """
    paired = pair_predictions(main, candidate)
    markets: dict[str, dict] = {}
    for index, market in enumerate(MARKETS):
        rows = [row for row in paired["pairs"] if row["market"] == market]
        push_rows = [row for row in paired["pushes"] if row["market"] == market]
        seasons = sorted(
            {row["season"] for row in rows}
            | {row["season"] for row in push_rows}
            | {int(season) for season in required_seasons}
        )
        blocks = {}
        for season in seasons:
            scored = [row for row in rows if row["season"] == season]
            counts = {
                "pushes": sum(1 for row in push_rows if row["season"] == season),
                "unmatched": _count(paired["unmatched"], market, season),
                "excluded": _count(paired["excluded"], market, season),
            }
            if not scored:
                blocks[str(season)] = {
                    "status": "unavailable",
                    "reason": "No game was decided and paired in both versions.",
                    "n": 0,
                    **counts,
                }
                continue
            # Each season and market has its own stream, so adding a season
            # does not change another season's standard errors.
            block = _season_block(scored, counts["pushes"], draws, [int(seed), int(season), index])
            blocks[str(season)] = {"status": "scored", **block, **counts}
        markets[market] = {"seasons": blocks}
    return {
        "kind": "retrospective",
        "label": RETROSPECTIVE,
        "releaseEvidence": "unavailable",
        "method": (
            "Paired by season, week, game ID and market. A pair needs the same closing "
            "line and the same result in both versions. Differences are candidate minus "
            "main. Standard errors resample whole weeks."
        ),
        "bootstrap": {"draws": int(draws), "seed": int(seed), "unit": "week"},
        "markets": markets,
        "pushes": len(paired["pushes"]),
        "unmatched": paired["unmatched"],
        "excluded": paired["excluded"],
        "excludedPairs": distinct_pairs(paired["excluded"]),
    }


def gate_blocks(report: dict, market: str = "spread") -> tuple[dict, dict]:
    """(candidate, main) season blocks in the shape gate_math.beats_main_each_season reads.

    Both sides are scored on exactly the same games, so the gate compares like
    with like. The scores are the unrounded ones in ``report``.
    """
    candidate: dict[str, dict] = {}
    main: dict[str, dict] = {}
    for season, block in ((report.get("markets") or {}).get(market) or {}).get("seasons", {}).items():
        if block.get("status") != "scored":
            continue
        candidate[season] = {"n": block["n"], **block["candidate"]}
        main[season] = {"n": block["n"], **block["main"]}
    return candidate, main


def _side_scores(block: dict) -> dict:
    return {"brier": block["brier"], "logLoss": block["logLoss"]}


def paired_comparison(
    report: dict | None,
    incumbent_v2: bool,
    seasons=TEST_SEASONS,
    min_games: int = MIN_SEASON,
) -> dict:
    """What the paired games say, market by market. Retrospective, not a release pass.

    ``report`` has version 1 as main and version 2 as candidate. The
    challenger is whichever version is not on the cards. For each market,
    ``challengerBetter`` is True when gate_math.beats_main_each_season says the
    challenger beat the incumbent in every season in ``seasons``, on the
    unrounded scores of identical decided games only; False when it did not;
    None (``verdict`` ``unavailable``) when a season has no paired decided game
    or fewer than ``min_games`` of them. A season that is too small cannot be
    read as a loss either, so the scores that were measured are kept under
    ``seasons`` and the verdict stays unavailable. Season scores built from
    different games are never read here.
    """
    if not isinstance(incumbent_v2, bool):
        raise TypeError("incumbent_v2 must be True or False")
    incumbent, challenger = ("v2", "v1") if incumbent_v2 else ("v1", "v2")
    markets: dict[str, dict] = {}
    for market in MARKETS:
        blocks = ((report or {}).get("markets") or {}).get(market, {}).get("seasons", {})
        unavailable: list[int] = []
        too_small: list[int] = []
        shown: dict[str, dict] = {}
        for season in seasons:
            block = blocks.get(str(season)) or {}
            if block.get("status") != "scored":
                unavailable.append(int(season))
                shown[str(int(season))] = {"status": "unavailable", "n": 0}
                continue
            n = int(block.get("n") or 0)
            if n < min_games:
                unavailable.append(int(season))
                too_small.append(int(season))
            v1, v2 = _side_scores(block["main"]), _side_scores(block["candidate"])
            shown[str(int(season))] = {
                "status": "scored",
                "n": n,
                incumbent: v2 if incumbent_v2 else v1,
                challenger: v1 if incumbent_v2 else v2,
            }
        if unavailable:
            better = None
        else:
            v2_blocks, v1_blocks = gate_blocks(report, market)
            if incumbent_v2:
                better = beats_main_each_season(v1_blocks, v2_blocks, seasons, min_games)
            else:
                better = beats_main_each_season(v2_blocks, v1_blocks, seasons, min_games)
        if better is None:
            verdict = "unavailable"
            parts = []
            missing = [s for s in unavailable if s not in too_small]
            if missing:
                parts.append(
                    "no paired decided game in " + ", ".join(str(s) for s in missing)
                )
            if too_small:
                parts.append(
                    ", ".join(f"{s} has {shown[str(s)]['n']}" for s in too_small)
                    + f" paired decided games, fewer than the {min_games} a season needs"
                )
            reason = "Unavailable: " + "; ".join(parts) + "."
        elif better:
            verdict = "better"
            reason = (
                f"{challenger} had a strictly lower Brier score and log loss than "
                f"{incumbent} in each season."
            )
        else:
            verdict = "notBetter"
            reason = (
                f"{challenger} did not have a strictly lower Brier score and log loss "
                f"than {incumbent} in every season."
            )
        markets[market] = {
            "challengerBetter": better,
            "verdict": verdict,
            "reason": reason,
            "unavailableSeasons": unavailable,
            "tooFewGames": too_small,
            "minGames": int(min_games),
            "seasons": shown,
        }
    return {
        "kind": "retrospective",
        "label": RETROSPECTIVE,
        "incumbent": incumbent,
        "challenger": challenger,
        "seasons": [int(season) for season in seasons],
        "markets": markets,
    }


def release_evidence(report: dict | None, incumbent_v2: bool, seasons=TEST_SEASONS) -> dict:
    """Whether the paired games let the version on the game cards change.

    Always ``unavailable`` for now, with ``passes`` False. Every report this
    module builds is retrospective, and there is no flag that makes one count.
    Release evidence needs a replay that checks, game by game, that each input
    was known before kickoff (``PREGAME_INPUTS``). When that replay exists, the
    decision should read only ``paired_comparison`` on its games: the
    challenger beats the incumbent in each season, for the spread and for the
    total, on identical decided games.

    What the retrospective paired games say is kept alongside under
    ``retrospective`` so the numbers are visible, labeled as not a release pass.
    """
    comparison = paired_comparison(report, incumbent_v2, seasons)
    return {
        "status": "unavailable",
        "passes": False,
        "incumbent": comparison["incumbent"],
        "challenger": comparison["challenger"],
        "seasons": comparison["seasons"],
        "pregameInputs": list(PREGAME_INPUTS),
        "pregameReplay": "unavailable",
        "reason": (
            RETROSPECTIVE
            + " No replay checks that each game's inputs were known before kickoff, "
            "so the version on the game cards does not change."
        ),
        "retrospective": comparison,
    }


def report_json(report: dict, seasons=TEST_SEASONS, places: int = 6) -> dict:
    """A compact, strict-JSON copy for the published report.

    Season scores are kept for every season. Unmatched games and excluded game-market
    pairs are counted for every season and listed only for ``seasons``.
    """

    def rounded(value):
        if isinstance(value, dict):
            return {key: rounded(item) for key, item in value.items()}
        if isinstance(value, float):
            return round(value, places) if math.isfinite(value) else None
        return value

    shown = {int(season) for season in seasons}

    def _distinct_rows(rows: list[dict]) -> list[dict]:
        return list({_pair_key(row): row for row in rows}.values())

    def counted(rows: list[dict]) -> dict:
        counts: dict[str, int] = {}
        for row in rows:
            label = str(row.get("season"))
            counts[label] = counts.get(label, 0) + 1
        return dict(sorted(counts.items()))

    return {
        "kind": "retrospective",
        "label": report.get("label", RETROSPECTIVE),
        "releaseEvidence": "unavailable",
        "method": report["method"],
        "bootstrap": report["bootstrap"],
        "markets": rounded(report["markets"]),
        "pushes": report["pushes"],
        "unmatchedBySeason": counted(report["unmatched"]),
        # Game-market pairs, each counted once; the list below keeps every side's reason.
        "excludedBySeason": counted(_distinct_rows(report["excluded"])),
        "excludedPairs": distinct_pairs(report["excluded"]),
        "unmatched": [row for row in report["unmatched"] if row.get("season") in shown],
        "excluded": [row for row in report["excluded"] if row.get("season") in shown],
    }

exec
/bin/bash -lc "rg -n '"'^(class |def |[A-Z_]+ = )'"' model/{nfl_model_v2,required_inputs,build_features,pregame_availability,weather}.py tools/{wind_forecast,feature_gate,accuracy_scorecard}.py; rg -n '(V2|ravel|[Cc]alibrat|h2h|[Mm]oneyline|[Nn]oVig)' lib/domain/coach_model.dart; git log -5 --oneline" in /workspace/coach-devloop/repo
 succeeded in 0ms:
tools/wind_forecast.py:30:SCHEMA = 'coach-wind-forecast-v1'
tools/wind_forecast.py:31:FORECAST = 'https://previous-runs-api.open-meteo.com/v1/forecast'
tools/wind_forecast.py:32:FIELDS = {
tools/wind_forecast.py:39:SHOWERS = 'showers_previous_day1'
tools/wind_forecast.py:40:WINDOW_HOURS = 4
tools/wind_forecast.py:41:MIN_TRAIN = 30
tools/wind_forecast.py:42:MIN_TEST = 30
tools/wind_forecast.py:43:USER_AGENT = 'Coach/1.0 (https://github.com/AddversitY/coach)'
tools/wind_forecast.py:45:RECEIPT_DIR = 'forecast-receipts'
tools/wind_forecast.py:46:ROOF_DECISIONS = 'roof-decisions.json'
tools/wind_forecast.py:49:FETCH_DAYS_AHEAD = 2
tools/wind_forecast.py:52:def _clip(chance):
tools/wind_forecast.py:56:def _sigmoid(value):
tools/wind_forecast.py:64:def fit_logistic(rows, min_train=MIN_TRAIN):
tools/wind_forecast.py:94:def _logloss(pairs):
tools/wind_forecast.py:102:def _brier(pairs):
tools/wind_forecast.py:106:def score_pairs(pairs, min_test=MIN_TEST):
tools/wind_forecast.py:123:def walk_forward(rows, seasons=(2025, 2026), min_train=MIN_TRAIN, min_test=MIN_TEST):
tools/wind_forecast.py:142:def passes(results):
tools/wind_forecast.py:146:def forecast_context(wind, temp, rain, roof=None):
tools/wind_forecast.py:169:def _utc_hour(day, hour):
tools/wind_forecast.py:175:def _timestamp(value):
tools/wind_forecast.py:184:def replay_cutoff(value):
tools/wind_forecast.py:192:def receipt_store(cache):
tools/wind_forecast.py:197:def _kickoff(game):
tools/wind_forecast.py:206:def load_roof_decisions(store):
tools/wind_forecast.py:219:def record_roof_decision(store, game_id, roof, source):
tools/wind_forecast.py:234:def replay_roof(game, cutoff_hours, decisions=None):
tools/wind_forecast.py:256:def forecast_roof(game, forecast):
tools/wind_forecast.py:261:def _receipts(store, lat, lon):
tools/wind_forecast.py:265:def _snapshots(path):
tools/wind_forecast.py:275:def _fetch(lat, lon, start, end, store):
tools/wind_forecast.py:301:def _index(payload):
tools/wind_forecast.py:329:def stack(snapshots):
tools/wind_forecast.py:338:def _saved_hours(store, point):
tools/wind_forecast.py:343:def kickoff_forecast(saved, day, hour, *, minute=0, require_wind=False, cutoff_hours=0):
tools/wind_forecast.py:396:def load_forecasts(games, store, *, fetch=True, cutoff_hours=0):
tools/wind_forecast.py:440:def count_weather(bucket, forecast, neutral):
tools/wind_forecast.py:448:def _outdoor_wind(game, forecasts):
tools/wind_forecast.py:455:def total_rows(schedule_rows, forecasts):
tools/wind_forecast.py:479:def _reason(totals, passing):
tools/wind_forecast.py:497:def build_report(totals, passing, coverage):
tools/wind_forecast.py:520:def _load_schedule(path):
tools/wind_forecast.py:525:def _passing_rows(schedule, forecasts, raw_dir, closes_path):
tools/wind_forecast.py:580:def measure(schedule_path, cache, raw_dir=None, closes_path=None, fetch=True, *, cutoff_hours=0):
tools/wind_forecast.py:626:def main(argv=None):
model/required_inputs.py:19:BASE_SIGMA = 13.0
model/required_inputs.py:20:MISSING_SIGMA_FACTOR = 1.15
model/required_inputs.py:21:COMPARISON = "A comparison, not a pick."
model/required_inputs.py:24:def _finite(value) -> float | None:
model/required_inputs.py:36:def rest_days(recorded, previous_date=None, this_date=None) -> float | None:
model/required_inputs.py:49:def short_week(days) -> bool | None:
model/required_inputs.py:56:def bye_week(days) -> bool | None:
model/required_inputs.py:63:def travel_zones(game_longitude, away_home_longitude) -> float | None:
model/required_inputs.py:72:def rest_record(home_days, away_days, zones) -> dict:
model/required_inputs.py:93:def _side_rest(days) -> dict:
model/required_inputs.py:105:def weather_record(roof, wind, temp, precip, source=None) -> dict:
model/required_inputs.py:139:def injury_weeks_in_file(path: Path) -> set[int] | None:
model/required_inputs.py:153:def team_injury_points(snaps, outs, team: str, season: int, week: int) -> float:
model/required_inputs.py:189:def injury_record(report_ready: bool, home_points, away_points, home_qb_out, away_qb_out) -> dict:
model/required_inputs.py:221:def uncertainty_band(injury: dict, rest: dict, weather: dict) -> dict:
model/required_inputs.py:253:def record_game(
model/required_inputs.py:287:def slate_from_parts(games: list[dict]) -> dict:
tools/accuracy_scorecard.py:47:SCHEMA = 'coach-accuracy-scorecard-v1'
tools/accuracy_scorecard.py:48:EASTERN = ZoneInfo('America/New_York')
tools/accuracy_scorecard.py:49:SCHEDULE_URL = (
tools/accuracy_scorecard.py:52:ALIASES = {'LA': 'LAR', 'OAK': 'LV', 'SD': 'LAC', 'STL': 'LAR', 'JAC': 'JAX', 'WSH': 'WAS'}
tools/accuracy_scorecard.py:55:MAX_SAVED_CLOSE_MINUTES = 180
tools/accuracy_scorecard.py:56:CLOSE_NFLVERSE = 'nflverse'
tools/accuracy_scorecard.py:58:GAME_SOURCE = 'walk-forward-v2'
tools/accuracy_scorecard.py:61:LEGACY_SOURCE = 'served-v2'
tools/accuracy_scorecard.py:62:SAMPLE_GAMES = 'out-of-sample: weights fit only on earlier weeks'
tools/accuracy_scorecard.py:63:SAMPLE_PROPS = (
tools/accuracy_scorecard.py:66:SAMPLE_CONSENSUS = 'no-vig sportsbook consensus as of one hour before kickoff'
tools/accuracy_scorecard.py:67:SAMPLE_LEGACY = 'in-sample: published weights refit on every finished game'
tools/accuracy_scorecard.py:68:LEAN_FAMILIES = ('spreads', 'totals')
tools/accuracy_scorecard.py:69:LEAN_KEYS = ('leanHits', 'leanMisses', 'leanHitRate')
tools/accuracy_scorecard.py:70:LEAN_NOTE = (
tools/accuracy_scorecard.py:76:CLOSE_SAVED = 'saved-pre-kickoff-snapshot'
tools/accuracy_scorecard.py:77:CLOSE_PROPLINE = 'propline'
tools/accuracy_scorecard.py:78:CLOSE_PROP_PRICING = 'prop-pricing'
tools/accuracy_scorecard.py:79:PROP_SOURCE = 'served-prop'
tools/accuracy_scorecard.py:80:CONSENSUS_SOURCE = 'one-hour-consensus'
tools/accuracy_scorecard.py:81:PROP_PAIRING_VERSION = 1
tools/accuracy_scorecard.py:82:FAMILIES = ('spreads', 'totals', 'h2h', 'props')
tools/accuracy_scorecard.py:83:FAMILY_LABELS = {
tools/accuracy_scorecard.py:91:NAMES = {
tools/accuracy_scorecard.py:106:def alias(team):
tools/accuracy_scorecard.py:113:def normal_cdf(x):
tools/accuracy_scorecard.py:130:def no_vig(decimal, other):
tools/accuracy_scorecard.py:147:def shifted_probability(market, delta_points, sigma):
tools/accuracy_scorecard.py:155:def apply_platt(probability, intercept, slope):
tools/accuracy_scorecard.py:164:def scale_and_cap(parts, scales, cap):
tools/accuracy_scorecard.py:175:def rest_points(days):
tools/accuracy_scorecard.py:185:def travel_points(away_lon, game_lon):
tools/accuracy_scorecard.py:194:def log_loss(probability, outcome):
tools/accuracy_scorecard.py:200:def _round(value):
tools/accuracy_scorecard.py:206:def _count(value):
tools/accuracy_scorecard.py:213:def _num(value):
tools/accuracy_scorecard.py:225:def _parse_time(value):
tools/accuracy_scorecard.py:240:def eastern_day(value):
tools/accuracy_scorecard.py:247:def blank_tally():
tools/accuracy_scorecard.py:264:def add_line(tally, line):
tools/accuracy_scorecard.py:295:def finish_tally(tally, *, status, season, week=None, families=None):
tools/accuracy_scorecard.py:330:def _loss_order(row):
tools/accuracy_scorecard.py:339:def sentence(row, *, season, week=None):
tools/accuracy_scorecard.py:450:def _missing_clause(families):
tools/accuracy_scorecard.py:467:def _half(point):
tools/accuracy_scorecard.py:471:def _family(market):
tools/accuracy_scorecard.py:481:def load_json(path):
tools/accuracy_scorecard.py:488:def schedule_from_history(payload):
tools/accuracy_scorecard.py:505:def schedule_from_csv(text):
tools/accuracy_scorecard.py:525:def _kickoff_utc(played_on, clock):
tools/accuracy_scorecard.py:535:def _schedule_game(*, season, week, day, away, home, home_score, away_score, clock=None):
tools/accuracy_scorecard.py:558:def _score(value):
tools/accuracy_scorecard.py:567:def fetch_schedule(url=SCHEDULE_URL, timeout=20):
tools/accuracy_scorecard.py:573:def merge_schedule(primary, fallback):
tools/accuracy_scorecard.py:592:def _result_index(schedule):
tools/accuracy_scorecard.py:599:def _rest_days(schedule, team, kickoff_day):
tools/accuracy_scorecard.py:612:def _model_bits(model):
tools/accuracy_scorecard.py:647:def _week_key(pair):
tools/accuracy_scorecard.py:656:def has_walk_forward(model):
tools/accuracy_scorecard.py:662:def _fold_bits(model):
tools/accuracy_scorecard.py:700:def _bits_for_week(folds, season, week):
tools/accuracy_scorecard.py:715:def _schedule_index(schedule):
tools/accuracy_scorecard.py:722:def _place_by_schedule(index, away, home, kickoff):
tools/accuracy_scorecard.py:734:def _group_games(closes, schedule=None):
tools/accuracy_scorecard.py:774:def _book_pairs(rows, left_name, right_name, *, lined, market=None):
tools/accuracy_scorecard.py:813:def _consensus(pairs):
tools/accuracy_scorecard.py:833:def _margin_residual(bits, schedule, away, home, kickoff_day):
tools/accuracy_scorecard.py:848:def american_to_decimal(odds):
tools/accuracy_scorecard.py:855:def official_markets(document, season):
tools/accuracy_scorecard.py:904:def fallback_markets(document, season):
tools/accuracy_scorecard.py:929:def _saved_agreed(game, kickoff, market, *, fresh_only):
tools/accuracy_scorecard.py:968:def _saved_games(closes, schedule):
tools/accuracy_scorecard.py:985:def _usable_close(agreed, market):
tools/accuracy_scorecard.py:999:def _close_for(verified, stored, saved, kickoff, market):
tools/accuracy_scorecard.py:1014:def game_lines(closes, schedule, model, now, official=None, season=None, no_fit=None):
tools/accuracy_scorecard.py:1128:def fallback_closes(closes, schedule, season, official=None, now=None):
tools/accuracy_scorecard.py:1169:def _prop_key(row):
tools/accuracy_scorecard.py:1185:def _prop_groups(rows):
tools/accuracy_scorecard.py:1197:def _prop_pairs(closes, forecasts):
tools/accuracy_scorecard.py:1220:def prop_lines(props, chances):
tools/accuracy_scorecard.py:1269:def _saved_weeks(closes, props, schedule=None):
tools/accuracy_scorecard.py:1281:def _logic_id(row):
tools/accuracy_scorecard.py:1291:def _unsourced_game_row(row):
tools/accuracy_scorecard.py:1295:def _in_sample_game_row(row):
tools/accuracy_scorecard.py:1306:def _newer_fit(fresh, prior):
tools/accuracy_scorecard.py:1321:def _freeze(previous, fresh, *, regrade_in_sample=True):
tools/accuracy_scorecard.py:1371:def build_scorecard(
tools/accuracy_scorecard.py:1570:def _prop_scores_by_season(lines):
tools/accuracy_scorecard.py:1603:def _close_sources(lines):
tools/accuracy_scorecard.py:1612:def _week_row(lines, *, status, season, week, open_families=()):
tools/accuracy_scorecard.py:1649:def add_live_props(props, chances, live):
tools/accuracy_scorecard.py:1663:def build_from_files(
tools/accuracy_scorecard.py:1715:def main():
tools/feature_gate.py:19:ROOT = Path(__file__).resolve().parents[1]
tools/feature_gate.py:26:FIRST_SEASON = 2022
tools/feature_gate.py:27:LAST_SEASON = 2026
tools/feature_gate.py:28:CACHE = ROOT / "model" / ".cache"
tools/feature_gate.py:29:SIGNAL = {
tools/feature_gate.py:39:GAME_SPECS = (
tools/feature_gate.py:56:PROP_SPECS = (
tools/feature_gate.py:67:SIGNAL_LOGS = {
tools/feature_gate.py:73:MARKETS = {
tools/feature_gate.py:80:def check(path: Path | None = None) -> None:
tools/feature_gate.py:104:def _read(path: Path):
tools/feature_gate.py:111:def betting_signals(logs: dict | None = None) -> dict:
tools/feature_gate.py:144:def signals_sentence(signals: dict) -> str:
tools/feature_gate.py:160:def update_signals(path: Path | None = None) -> dict:
tools/feature_gate.py:171:def carry_research(previous: dict | None, document: dict) -> dict:
tools/feature_gate.py:181:def _blank_coverage() -> dict:
tools/feature_gate.py:195:def _round_market(block: dict) -> dict:
tools/feature_gate.py:211:def _pack(raw_by_market: dict, required: tuple[str, ...]) -> tuple[str, dict]:
tools/feature_gate.py:224:def _feature(kind: str, model: str, status: str, evidence: dict, note: str | None = None) -> dict:
tools/feature_gate.py:240:def _unavailable_evidence(note: str) -> dict:
tools/feature_gate.py:247:def _finite(value):
tools/feature_gate.py:259:def _share(value) -> float:
tools/feature_gate.py:266:def load_schedule(path: Path) -> list[dict]:
tools/feature_gate.py:315:def load_snaps(cache: Path) -> dict:
tools/feature_gate.py:337:def load_outs(cache: Path) -> dict:
tools/feature_gate.py:374:def outs_for(reports: dict, season: int, week: int, team: str):
tools/feature_gate.py:381:def load_plays(cache: Path) -> tuple[dict, dict]:
tools/feature_gate.py:507:def load_forecasts(games: list[dict], cache: Path, *, cutoff_hours=0) -> dict:
tools/feature_gate.py:521:def load_props(path: Path) -> list[dict]:
tools/feature_gate.py:553:def _prices(game: dict) -> dict:
tools/feature_gate.py:586:def build_rows(games, plays, snaps, reports, forecasts):
tools/feature_gate.py:705:def _flag_diff(home_days, away_days, test):
tools/feature_gate.py:713:def walk_games(games, plays, snaps, reports, forecasts, props):
tools/feature_gate.py:772:def _guard_folds(result: dict, name: str) -> None:
tools/feature_gate.py:778:def score_registry(rows, prop_rows, flags) -> dict:
tools/feature_gate.py:832:def _attach_weight(row: dict, fit: dict | None) -> None:
tools/feature_gate.py:850:def _missing_games(bucket: dict) -> str:
tools/feature_gate.py:865:def plain_language(features: dict, coverage: dict) -> str:
tools/feature_gate.py:914:def run(cache: Path = CACHE, write: bool = True) -> dict:
tools/feature_gate.py:966:def main() -> None:
model/pregame_availability.py:32:ROOT = Path(__file__).resolve().parents[1]
model/pregame_availability.py:33:EASTERN = ZoneInfo("America/New_York")
model/pregame_availability.py:34:QB_ABSENCE_STATUSES = {"out", "doubtful", "injured reserve", "suspension", "physically unable to perform"}
model/pregame_availability.py:35:GAME_STATUSES = QB_ABSENCE_STATUSES | {"questionable", "probable", "available", "active"}
model/pregame_availability.py:36:POSTSEASON_ROUNDS = {"WC", "DIV", "CON", "SB"}
model/pregame_availability.py:37:GAME_TYPES = {"REG", "POST"} | POSTSEASON_ROUNDS
model/pregame_availability.py:38:NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v", "vi"}
model/pregame_availability.py:41:ARCHIVE_MATCH_WINDOW = timedelta(hours=84)
model/pregame_availability.py:44:def _game_phase(game_type: str) -> str:
model/pregame_availability.py:48:def _timestamp(value: str) -> datetime | None:
model/pregame_availability.py:60:def _nfl_season(stamp: datetime) -> int:
model/pregame_availability.py:66:def _qb_name(name: str | None) -> str:
model/pregame_availability.py:79:def _qb_names_match(left: str | None, right: str | None) -> bool:
model/pregame_availability.py:91:def _same_qb(name: str, injury: dict, history: dict) -> bool:
model/pregame_availability.py:103:class Fixture:
model/pregame_availability.py:150:def _with_archived_kickoffs(fixtures: list[Fixture], observations) -> list[Fixture]:
model/pregame_availability.py:188:def _time_rejection(game: Fixture, *stamps: datetime | None) -> str | None:
model/pregame_availability.py:198:def _qb_reports(fixtures, alerts, injuries, audit):
model/pregame_availability.py:259:def _injury_reports(fixtures, rows, bundled_outs, audit):
model/pregame_availability.py:323:def _quarterback(reports, injuries, history, league):
model/pregame_availability.py:362:def build_pregame_availability(
model/pregame_availability.py:465:def _csv(path: Path):
model/pregame_availability.py:470:def main() -> None:
model/nfl_model_v2.py:34:QB_POINTS_PER_EPA = 18.0
model/nfl_model_v2.py:35:QB_SWAP_CAP = 6.0
model/nfl_model_v2.py:37:BACKUP_EPA = -0.10
model/nfl_model_v2.py:38:INJURY_TEAM_CAP = 6.0
model/nfl_model_v2.py:40:INJURY_TOTAL_FACTOR = 0.35
model/nfl_model_v2.py:42:QB_TOTAL_FACTOR = 0.25
model/nfl_model_v2.py:44:MARGIN_SIGMA = 13.0
model/nfl_model_v2.py:45:TOTAL_SIGMA = 13.0
model/nfl_model_v2.py:46:MARGIN_CAP = 4.0
model/nfl_model_v2.py:47:TOTAL_CAP = 6.0
model/nfl_model_v2.py:49:RIDGE_LAMBDA = 40.0
model/nfl_model_v2.py:51:PLATT_MIN_ROWS = 80
model/nfl_model_v2.py:52:PLATT_INTERCEPT_LIMIT = 1.5
model/nfl_model_v2.py:53:PLATT_SLOPE_MIN = 0.25
model/nfl_model_v2.py:54:PLATT_SLOPE_MAX = 1.5
model/nfl_model_v2.py:56:ADOPTION_MIN_GAMES = 1000
model/nfl_model_v2.py:57:PRIOR_DROPBACKS = 200.0
model/nfl_model_v2.py:61:POSITION_WEIGHTS = {
model/nfl_model_v2.py:95:DEFAULT_POSITION_WEIGHT = 0.4
model/nfl_model_v2.py:96:QB_POSITIONS = {"QB", "QUARTERBACK"}
model/nfl_model_v2.py:99:def normal_cdf(x: float) -> float:
model/nfl_model_v2.py:122:def implied_probability(american: float) -> float | None:
model/nfl_model_v2.py:130:def no_vig_probability(american: float, other_american: float) -> float | None:
model/nfl_model_v2.py:139:def position_weight(position: str) -> float:
model/nfl_model_v2.py:146:def injury_points(position: str, snap_share: float) -> float:
model/nfl_model_v2.py:158:def qb_swap_points(
model/nfl_model_v2.py:175:def rest_side_points(days: float) -> float:
model/nfl_model_v2.py:184:def travel_margin_points(away_home_lon: float | None, game_lon: float | None) -> float:
model/nfl_model_v2.py:197:def weather_total_points(
model/nfl_model_v2.py:220:def qb_total_points(home_qb: float, away_qb: float) -> float:
model/nfl_model_v2.py:224:def injury_total_points(home_injury: float, away_injury: float) -> float:
model/nfl_model_v2.py:228:def scale_and_cap(parts: Sequence[float], scales: Sequence[float], cap: float) -> list[float]:
model/nfl_model_v2.py:244:def shifted_probability(market_probability: float | None, delta_points: float, sigma: float) -> float:
model/nfl_model_v2.py:254:def logit(probability: float) -> float:
model/nfl_model_v2.py:259:def apply_platt(probability: float, intercept: float, slope: float) -> float:
model/nfl_model_v2.py:263:def fit_platt(probabilities: Sequence[float], outcomes: Sequence[int]) -> tuple[float, float] | None:
model/nfl_model_v2.py:301:def _clamp_platt(intercept: float, slope: float) -> tuple[float, float]:
model/nfl_model_v2.py:308:def ridge_scales(features: np.ndarray, target: np.ndarray, lam: float = RIDGE_LAMBDA) -> np.ndarray:
model/nfl_model_v2.py:324:class V2Scales:
model/nfl_model_v2.py:355:class V2Game:
model/nfl_model_v2.py:376:class V2Prediction:
model/nfl_model_v2.py:387:class V2Result:
model/nfl_model_v2.py:446:def margin_parts(game: V2Game) -> list[float]:
model/nfl_model_v2.py:450:def total_parts(game: V2Game) -> list[float]:
model/nfl_model_v2.py:454:def project_margin(
model/nfl_model_v2.py:472:def project_total(game: V2Game, scales: V2Scales) -> float | None:
model/nfl_model_v2.py:479:def _fit_scales(rows: Sequence[V2Game]) -> V2Scales:
model/nfl_model_v2.py:501:def _calibration(rows: Sequence[tuple[float, int]]) -> list[dict[str, float]]:
model/nfl_model_v2.py:523:def walk_forward_v2(rows: Sequence[V2Game], min_train: int = 400) -> V2Result:
model/nfl_model_v2.py:740:def _params_entry(season, week, trained_through, train_games, scales, cover, total) -> dict:
model/nfl_model_v2.py:761:def adopt_v2(
model/nfl_model_v2.py:796:def norm_name(name: str) -> str:
model/nfl_model_v2.py:802:def names_match(left: str, right: str) -> bool:
model/nfl_model_v2.py:823:class GameContext:
model/nfl_model_v2.py:850:class QbAppearance:
model/nfl_model_v2.py:861:class SnapAppearance:
model/nfl_model_v2.py:871:class OutAppearance:
model/nfl_model_v2.py:880:class LiveQb:
model/nfl_model_v2.py:888:class LiveTeam:
model/nfl_model_v2.py:895:class LivePlayer:
model/nfl_model_v2.py:903:class LiveState:
model/nfl_model_v2.py:909:def _shrunk_epa(dropbacks: float, epa_sum: float, league_drop: float, league_epa: float) -> float:
model/nfl_model_v2.py:914:def assemble_v2(
model/nfl_model_v2.py:1116:def choose_quarterback(
model/nfl_model_v2.py:1138:HINDSIGHT_INPUTS = (
model/nfl_model_v2.py:1145:def _paired_text(comparison: dict | None) -> str:
model/nfl_model_v2.py:1170:def v2_plain(result: V2Result, adopted: bool, release: dict | None = None) -> str:
model/weather.py:24:USER_AGENT = "odds-edge/1.0 (https://github.com/AddversitY/odds-edge)"
model/weather.py:25:ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
model/weather.py:26:FORECAST = "https://api.open-meteo.com/v1/forecast"
model/weather.py:27:GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
model/weather.py:28:NWS = "https://api.weather.gov"
model/weather.py:29:EASTERN = ZoneInfo("America/New_York")
model/weather.py:106:class WeatherObs:
model/weather.py:113:def open_roof(value) -> bool:
model/weather.py:117:def _request(url: str, accept: str | None = None, timeout: int = 15) -> dict | None:
model/weather.py:129:def _cache_file(directory: Path, lat: float, lon: float) -> Path:
model/weather.py:134:def stadium_point(name: str, cache: Path) -> tuple[float, float] | None:
model/weather.py:160:def _archive(lat: float, lon: float, cache: Path, *, fetch: bool = True) -> dict | None:
model/weather.py:196:def _index_hours(payload: dict) -> dict[str, tuple[float | None, float | None, float | None]]:
model/weather.py:213:def _at_kickoff(indexed: dict, played_on: date, hour: int) -> WeatherObs | None:
model/weather.py:237:def historical_weather(games: list[dict], cache: Path) -> dict[str, WeatherObs]:
model/weather.py:284:def _parse_wind(text: str) -> float | None:
model/weather.py:291:def _precip_from_words(summary: str, chance: float | None) -> float:
model/weather.py:304:def _kickoff(played_on: date, hour: int, minute: int) -> datetime:
model/weather.py:315:def _nws(lat: float, lon: float, when: datetime) -> WeatherObs | None:
model/weather.py:356:def _open_meteo_forecast(lat: float, lon: float, when: datetime) -> WeatherObs | None:
model/weather.py:379:def forecast_at(lat: float, lon: float, when: datetime) -> WeatherObs | None:
model/weather.py:388:def forecast_games(games: list[dict], cache: Path) -> list[dict]:
model/build_features.py:25:FIRST_SEASON = 2014
model/build_features.py:28:def _clock(value) -> tuple[int, int]:
model/build_features.py:39:def _finite(value) -> float | None:
model/build_features.py:54:def load_quarterbacks(cache: Path, seasons: list[int]) -> list[QbAppearance]:
model/build_features.py:107:def load_snaps(cache: Path, seasons: list[int]) -> list[SnapAppearance]:
model/build_features.py:137:def load_outs(cache: Path, seasons: list[int]) -> list[OutAppearance]:
model/build_features.py:164:def _lookup(schedule: pd.DataFrame) -> dict[str, dict]:
model/build_features.py:205:def contexts_for(schedule_games, extra: dict[str, dict], weather: dict) -> list[GameContext]:
model/build_features.py:253:def attach_longitudes(contexts: list[GameContext], extra: dict[str, dict], cache: Path) -> list[GameContext]:
model/build_features.py:297:def weather_rows(extra: dict[str, dict], kept: set[str]) -> list[dict]:
model/build_features.py:316:def upcoming_forecasts(extra: dict[str, dict], cache: Path) -> list[dict]:
model/build_features.py:363:def weather_counts(weather: dict) -> dict[str, int]:
270:class CalibrationBin {
271:  const CalibrationBin({
298:    required this.calibration,
329:  final List<CalibrationBin> calibration;
403:  bool get usesV2 => lineVersion?.adopted == true;
406:      usesV2 ? lineVersion!.report : backtest;
477:    if (usesV2 && breakdown != null) {
526:      differsAllowed: usesV2 ? version!.differsHelped : true,
528:      breakdownIsLive: usesV2 && breakdown != null,
600:  final bins = backtest['calibration'];
613:    calibration: [
617:            CalibrationBin(
649:  final teams = <String, V2TeamContext>{};
655:      final replacements = <V2Quarterback>[];
659:          if (item is Map) replacements.add(V2Quarterback.fromJson(item));
663:      teams['${entry.key}'] = V2TeamContext(
667:            : V2Quarterback.fromJson(team['usualQb']),
670:            : V2Quarterback.fromJson(team['plannedQb']),
675:  final players = <V2PlayerWeight>[];
681:        V2PlayerWeight(
726:    scales: V2Scales.fromJson(Map<String, dynamic>.from(scales)),
727:    cover: PlattFit.fromJson(raw['coverCalibration']),
728:    total: PlattFit.fromJson(raw['totalCalibration']),
763:  final V2Scales scales;
767:  final Map<String, V2TeamContext> teams;
768:  final List<V2PlayerWeight> players;
1125:      ? (noVigChance(pinSpread.homeDecimal, pinSpread.awayDecimal) ?? 0.5)
1126:      : _averageNoVig(
1136:      ? (noVigChance(pinTotal.homeDecimal, pinTotal.awayDecimal) ?? 0.5)
1137:      : _averageNoVig(
1231:double _averageNoVig(
1257:    final fair = noVigChance(entry.value, away[entry.key]);
599b4f8 Step 5: score Coach prop forecasts apart from book consensus (#80)
bcd55fc Step 3: pregame quarterback and injury inputs (#79)
1fac765 Step 2: previous-day wind, cold, rain and snow forecasts (#78)
24c45bd Step 1: compare v1 and v2 game by game (#77)
4be8bd9 Niche watch: angles, public splits and slow books

exec
/bin/bash -lc "sed -n '180,220p;355,389p;523,644p;984,1070p' model/nfl_model_v2.py; sed -n '177,258p;301,440p' tools/wind_forecast.py; sed -n '458,510p;813,889p' lib/domain/coach_model.dart; rg -n 'travelMargin|travelPoints|shiftedProbability|applyPlatt|travelZones' lib; sed -n '1020,1127p' tools/accuracy_scorecard.py; ls docs | grep -Ei 'plan|gate|accura|replay|weather|model'; ls research/market-anchor; git ls-files '*forecast-receipts*' '*roof-decisions*' | head" in /workspace/coach-devloop/repo
 succeeded in 0ms:
        return float(min(0.8, (days - 7.0) * 0.15))
    return 0.0


def travel_margin_points(away_home_lon: float | None, game_lon: float | None) -> float:
    """Points added to the home margin when the away team crossed time zones.

    Positive means the away team traveled east. A trip under 1.5 zones is zero.
    """
    if away_home_lon is None or game_lon is None:
        return 0.0
    zones = (float(game_lon) - float(away_home_lon)) / 15.0
    if abs(zones) < 1.5:
        return 0.0
    return float(max(-1.0, min(1.0, 0.35 * zones)))


def weather_total_points(
    wind_mph: float | None,
    temp_f: float | None,
    precip_mm: float | None,
    open_roof: bool,
) -> float:
    """Points added to the total. A closed roof is zero. Wind, cold, and rain lower it."""
    if not open_roof:
        return 0.0
    wind = 0.0 if wind_mph is None else min(8.0, max(0.0, float(wind_mph) - 8.0) * 0.35)
    cold = 0.0 if temp_f is None else min(3.0, max(0.0, 35.0 - float(temp_f)) * 0.05)
    rain = 0.0
    if precip_mm is not None:
        amount = float(precip_mm)
        if amount >= 4:
            rain = 2.5
        elif amount >= 1:
            rain = 1.2
        elif amount >= 0.3:
            rain = 0.5
    return float(max(-10.0, -(wind + cold + rain)))


def qb_total_points(home_qb: float, away_qb: float) -> float:
class V2Game:
    season: int
    week: int
    game_id: str
    regular: bool
    margin: float | None
    total_points: float | None
    market_margin: float | None
    market_total: float | None
    market_cover: float
    market_over: float
    qb_margin: float
    injury_margin: float
    rest_margin: float
    travel_margin: float
    weather_total: float
    injury_total: float
    qb_total: float


@dataclass(frozen=True)
class V2Prediction:
    season: int
    week: int
    game_id: str
    margin: float
    probability: float
    total: float | None
    over_probability: float | None


@dataclass
class V2Result:
    primary: ScoreLine
    flagged: ScoreLine
def walk_forward_v2(rows: Sequence[V2Game], min_train: int = 400) -> V2Result:
    """Score each later week with scales and a recalibration fit only on earlier weeks."""
    ordered = sorted(rows, key=lambda row: (row.season, row.week, row.game_id))
    weeks = sorted(
        {
            (row.season, row.week)
            for row in ordered
            if row.regular and row.market_margin is not None and row.margin is not None
        }
    )
    primary = ScoreLine()
    flagged = ScoreLine()
    overs = ScoreLine()
    brier_sum = 0.0
    brier_count = 0
    log_loss_sum = 0.0
    log_loss_count = 0
    clv_beats = 0
    clv_games = 0
    model_error_sum = 0.0
    market_error_sum = 0.0
    seasons: set[int] = set()
    calibration_rows: list[tuple[float, int]] = []
    predictions: list[V2Prediction] = []
    folds: list[tuple[int, int, tuple[int, int]]] = []
    cover_raw: list[float] = []
    cover_y: list[int] = []
    total_raw: list[float] = []
    total_y: list[int] = []
    season_scores: dict[int, list[float]] = {}
    fold_params: list[dict] = []
    game_predictions: list[GamePrediction] = []
    # Playoff weeks are not scored, but a fit is still written for them so a
    # playoff game is graded with the newest fit from before its own week.
    every_week = sorted(
        {(row.season, row.week) for row in ordered if row.market_margin is not None and row.margin is not None}
        | set(weeks)
    )
    test_weeks = set(weeks)

    for season, week in every_week:
        train = [
            row
            for row in ordered
            if is_before(row.season, row.week, season, week)
            and row.margin is not None
            and row.market_margin is not None
        ]
        if len(train) < min_train:
            continue
        if (season, week) not in test_weeks:
            last_train = max((row.season, row.week) for row in train)
            entry = _params_entry(
                season,
                week,
                last_train,
                len(train),
                _fit_scales(train),
                fit_platt(cover_raw, cover_y) or (0.0, 1.0),
                fit_platt(total_raw, total_y) or (0.0, 1.0),
            )
            entry["scored"] = False
            fold_params.append(entry)
            continue
        test = [
            row
            for row in ordered
            if row.season == season
            and row.week == week
            and row.regular
            and row.margin is not None
            and row.market_margin is not None
        ]
        if not test:
            continue
        last_train = max((row.season, row.week) for row in train)
        if last_train >= (season, week):
            raise RuntimeError("Walk-forward used a game from the test week")
        folds.append((season, week, last_train))
        scales = _fit_scales(train)
        cover_fit = fit_platt(cover_raw, cover_y) or (0.0, 1.0)
        total_fit = fit_platt(total_raw, total_y) or (0.0, 1.0)
        seasons.add(season)
        fold_params.append(
            _params_entry(season, week, last_train, len(train), scales, cover_fit, total_fit)
        )
        for row in test:
            assert row.margin is not None and row.market_margin is not None
            projected = project_margin(row, scales)
            assert projected is not None
            raw = shifted_probability(
                row.market_cover,
                projected - row.market_margin,
                MARGIN_SIGMA,
            )
            probability = apply_platt(raw, cover_fit[0], cover_fit[1])
            covered = None
            result = row.margin - row.market_margin
            # Home covers when the margin beats the market margin. A tie is a push.
            # market_margin is the expected home margin, so home covers when
            # margin > market_margin. The betting number is the negative of that.
            if abs(result) >= 1e-6:
                covered = result > 0
            game_predictions.append(
                GamePrediction(
                    season=season,
                    week=week,
                    game_id=row.game_id,
                    market="spread",
                    # Version 1's home betting number is the negative of market_margin.
                    line=-float(row.market_margin),
                    outcome=None if covered is None else (1.0 if covered else 0.0),
                    probability=float(probability),
                )
            )
            if covered is not None:
                outcome = 1.0 if covered else 0.0
                brier_sum += (probability - outcome) ** 2
                brier_count += 1
                log_loss_sum += bernoulli_log_loss(probability, outcome)
                log_loss_count += 1
                bucket = season_scores.setdefault(season, [0.0, 0, 0.0])
            away_qb = side_qb(game.away, game.away_qb_id)
            home_inj = side_injury(game.home, week_outs)
            away_inj = side_injury(game.away, week_outs)
            if game.home_qb_id and game.home_qb_name:
                starter_name[(game.home, game.home_qb_id)] = game.home_qb_name
            if game.away_qb_id and game.away_qb_name:
                starter_name[(game.away, game.away_qb_id)] = game.away_qb_name
            built.append(
                V2Game(
                    season=season,
                    week=week,
                    game_id=game.game_id,
                    regular=game.regular,
                    margin=game.margin,
                    total_points=game.total_points,
                    market_margin=game.market_margin,
                    market_total=game.market_total,
                    market_cover=game.market_cover,
                    market_over=game.market_over,
                    qb_margin=home_qb - away_qb,
                    injury_margin=away_inj - home_inj,
                    rest_margin=rest_side_points(game.home_rest) - rest_side_points(game.away_rest),
                    travel_margin=travel_margin_points(team_lon.get(game.away), game.game_lon),
                    weather_total=weather_total_points(
                        game.wind, game.temp_f, game.precip, game.open_roof
                    ),
                    injury_total=injury_total_points(home_inj, away_inj),
                    qb_total=qb_total_points(home_qb, away_qb),
                )
            )
        for row in qb_by_week.get((season, week), []):
            if not row.player_id:
                continue
            player_drop[row.player_id] = player_drop.get(row.player_id, 0.0) + row.dropbacks
            player_epa[row.player_id] = player_epa.get(row.player_id, 0.0) + row.epa_sum
            league_drop += row.dropbacks
            league_epa += row.epa_sum
            if row.name:
                player_name[row.player_id] = row.name
            player_team[row.player_id] = row.team
        for game in slate:
            if game.home_qb_id:
                last_starter[game.home] = game.home_qb_id
            if game.away_qb_id:
                last_starter[game.away] = game.away_qb_id
            if game.game_lon is not None:
                team_lon[game.home] = game.game_lon
        for row in snap_by_week.get((season, week), []):
            key_name = norm_name(row.name)
            if not key_name or row.snap_share <= 0:
                continue
            key = (key_name, row.team)
            snap_hist.setdefault(key, []).append(min(row.snap_share, 1.0))
            snap_season[key] = season
            if row.position:
                snap_pos[key] = row.position
            snap_display[key] = row.name

    teams: dict[str, LiveTeam] = {}
    seen_teams = set(last_starter) | set(team_lon)
    by_team_qbs: dict[str, list[LiveQb]] = {}
    for player_id, team in player_team.items():
        dropbacks = player_drop.get(player_id, 0.0)
        if dropbacks < 10:
            continue
        name = starter_name.get((team, player_id)) or player_name.get(player_id) or player_id
        by_team_qbs.setdefault(team, []).append(
            LiveQb(
                player_id=player_id,
                name=name,
                epa=_shrunk_epa(dropbacks, player_epa.get(player_id, 0.0), league_drop, league_epa),
                dropbacks=dropbacks,
            )
        )
        seen_teams.add(team)
    for team in seen_teams:
        usual_id = last_starter.get(team, "")
        pool = sorted(by_team_qbs.get(team, []), key=lambda qb: qb.dropbacks, reverse=True)
        usual = next((qb for qb in pool if qb.player_id == usual_id), None)
        if usual is None and usual_id:
            usual = LiveQb(
                player_id=usual_id,
                name=starter_name.get((team, usual_id), usual_id),
                epa=epa_of(usual_id),
                dropbacks=player_drop.get(usual_id, 0.0),
            )
        replacements = [qb for qb in pool if qb.player_id != usual_id][:3]
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else None


def replay_cutoff(value):
    """Hours before kickoff. A negative or non-finite cutoff would admit
    evidence received after kickoff, so it is rejected, not clamped."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f'replay cutoff must be a finite number of hours >= 0, got {value!r}')
    return value


def receipt_store(cache):
    """The one directory both entry points read and write."""
    return Path(cache) / RECEIPT_DIR


def _kickoff(game):
    try:
        kickoff = clock_time.fromisoformat(game.get('gametime') or '')
        start = _utc_hour(game.get('date') or game.get('gameday'), kickoff.hour)
    except (ValueError, TypeError):
        return None
    return start + timedelta(minutes=kickoff.minute)


def load_roof_decisions(store):
    """Roof receipts by game: roof, recordedAt (our clock at receipt), source."""
    try:
        records = json.loads((Path(store) / ROOF_DECISIONS).read_text())
    except (OSError, ValueError):
        return {}
    decisions = {}
    for record in records if isinstance(records, list) else []:
        if isinstance(record, dict) and record.get('roof') in {'open', 'closed'} and record.get('source'):
            decisions.setdefault(record.get('game_id'), []).append(record)
    return decisions


def record_roof_decision(store, game_id, roof, source):
    """Save a team or league roof announcement as it is read. The receipt
    time is the only timestamp trusted; an announcement cannot be backdated."""
    if roof not in {'open', 'closed'} or not game_id or not source:
        raise ValueError('need a game id, open or closed, and the announcement source')
    path = Path(store) / ROOF_DECISIONS
    path.parent.mkdir(parents=True, exist_ok=True)
    records = _snapshots(path)
    record = {'game_id': game_id, 'roof': roof, 'source': source,
              'recordedAt': datetime.now(timezone.utc).isoformat()}
    records.append(record)
    path.write_text(json.dumps(records, indent=1))
    return record


def replay_roof(game, cutoff_hours, decisions=None):
    """nflverse dome/outdoors are fixed. Its open/closed (or blank, before
    the decision) is recorded after the fact, so a retractable roof needs
    a saved decision received by the cutoff."""
    roof = str(game.get('roof') or '').strip().lower()
    if roof in {'dome', 'outdoors'}:
        return roof
    if cutoff_hours is None:
        return 'unavailable'
    cutoff_hours = replay_cutoff(cutoff_hours)
    kickoff = _kickoff(game)
    if kickoff is None:
        return 'unavailable'
    cutoff = kickoff - timedelta(hours=cutoff_hours)
    latest = decided = None
    for record in (decisions or {}).get(game.get('game_id'), []):
        received = _timestamp(record.get('recordedAt'))
        if received and received <= cutoff and (latest is None or received > latest):
            latest, decided = received, record['roof']
    return decided or 'unavailable'


def forecast_roof(game, forecast):
    """The roof the forecast was replayed under, else the fixed schedule roof."""
    return (forecast or {}).get('roof') or replay_roof(game, None)
def _index(payload):
    """Index UTC hours. Every row is available as of the receipt time."""
    if (payload or {}).get('utc_offset_seconds', 0) != 0:
        return {}
    hourly = (payload or {}).get('hourly') or {}
    times = hourly.get('time') or []
    indexed = {}
    for i, stamp in enumerate(times):
        def cell(key):
            values = hourly.get(key) or []
            if i >= len(values) or values[i] is None:
                return None
            try:
                value = float(values[i])
            except (ValueError, TypeError):
                return None
            return value if math.isfinite(value) else None
        row = {name: cell(key) for name, key in FIELDS.items()}
        showers = cell(SHOWERS)
        if row['rain'] is None or showers is None:
            row['rain'] = None
        else:
            row['rain'] += showers
        row['availableAt'] = payload.get('fetchedAt')
        indexed[stamp] = row
    return indexed


def stack(snapshots):
    """Every saved receipt of every valid hour."""
    saved = {}
    for snapshot in snapshots:
        for stamp, row in _index(snapshot).items():
            saved.setdefault(stamp, []).append(row)
    return saved


def _saved_hours(store, point):
    return stack([snapshot for path in sorted(_receipts(store, *point).glob('*.json'))
                  for snapshot in _snapshots(path)])


def kickoff_forecast(saved, day, hour, *, minute=0, require_wind=False, cutoff_hours=0):
    """Use only receipts in hand at least cutoff_hours before scheduled kickoff.

    `saved` maps a UTC valid hour to its receipts. leadHours measures time
    from receipt to kickoff.
    """
    cutoff_hours = replay_cutoff(cutoff_hours)
    if hour is None or not day:
        return None
    start = _utc_hour(day, hour)
    kickoff = start + timedelta(minutes=minute)
    cutoff = kickoff - timedelta(hours=cutoff_hours)
    leads = {}

    def at(valid):
        stamp = valid.strftime('%Y-%m-%dT%H:%M')
        latest = selected = None
        for row in saved.get(stamp, []):
            # The provider returns null rows for runs it does not have yet.
            if all(row.get(name) is None for name in FIELDS):
                continue
            available = _timestamp(row.get('availableAt'))
            if available and available <= cutoff and (latest is None or available > latest):
                latest, selected = available, row
        if latest is None:
            return None
        leads[valid.isoformat(timespec='minutes')] = (kickoff - latest).total_seconds() / 3600
        return selected

    reading = at(start) or {}
    # Accumulation timestamps mark interval ends. The anchor covers pregame.
    window = [at(start + timedelta(hours=i)) for i in range(1, WINDOW_HOURS + 1)]

    def total(name):
        values = [row.get(name) if row else None for row in window]
        return None if None in values else round(sum(values), 2)

    values = {
        'wind': reading.get('wind'), 'temp': reading.get('temp'),
        'rain': total('rain'), 'snow': total('snow'), 'precip': total('precip'),
    }
    if (require_wind and values['wind'] is None) or all(value is None for value in values.values()):
        return None
    return {
        **values,
        'source': 'open-meteo-previous-day',
        'forecastHour': start.isoformat(timespec='minutes'),
        'leadHours': leads,
        'cutoffHours': cutoff_hours,
        'windowHours': sum(row is not None for row in window),
    }


def load_forecasts(games, store, *, fetch=True, cutoff_hours=0):
    """Save receipts for games that have not kicked off, then replay every
    game from saved receipts. A download after kickoff is never evidence,
    and observed weather is never a fallback."""
    cutoff_hours = replay_cutoff(cutoff_hours)
    store = Path(store)
    decisions = load_roof_decisions(store)
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=FETCH_DAYS_AHEAD)
    groups = {}
    for game in games:
        point = STADIUMS.get(game.get('stadium'))
        day = game.get('date')
        kickoff = _kickoff(game) if day else None
        if not point or kickoff is None:
            continue
        groups.setdefault(point, []).append((game, kickoff))

    forecasts = {}
    failed = 0
    for point, rows in groups.items():
        # A retractable roof may be decided after the day-ahead receipt.
        upcoming = [kickoff for game, kickoff in rows
                    if now < kickoff <= horizon and str(game.get('roof') or '').strip().lower() != 'dome']
        if fetch and upcoming:
            first = min(upcoming) - timedelta(minutes=min(upcoming).minute)
            last = max(upcoming) + timedelta(hours=WINDOW_HOURS)
            try:
                _fetch(*point, first.date().isoformat(), last.date().isoformat(), store)
            except (OSError, ValueError):
                failed += 1
        saved = _saved_hours(store, point)
        for game, kickoff in rows:
            roof = replay_roof(game, cutoff_hours, decisions)
            if not open_roof(roof):
                continue
            local = kickoff.astimezone(EASTERN)
            reading = kickoff_forecast(saved, local.date(), local.hour, minute=local.minute,
                                       cutoff_hours=cutoff_hours)
            if reading:
                forecasts[game['game_id']] = {**reading, 'roof': roof}
    return forecasts, failed


def count_weather(bucket, forecast, neutral):
        sigma: version.sigma,
        totalSigma: version.totalSigma,
        marginCap: version.marginCap,
        totalCap: version.totalCap,
        teams: version.teams,
        players: version.players,
        forecasts: version.forecasts,
        home: homeAbbr,
        away: awayAbbr,
        marketMargin: -market.homeSpread!,
        marketTotal: market.total,
        marketCover: market.homeCoverFair,
        marketOver: market.overFair,
        marketSource: market.sourceLabel,
        homeRest: homeRest,
        awayRest: awayRest,
        injuries: injuries,
      );
    }
    if (usesV2 && breakdown != null) {
      ourMargin = breakdown.finalMargin;
      if (breakdown.finalTotal != null) ourTotal = breakdown.finalTotal!;
      homeCover = breakdown.homeCover;
      overChance = breakdown.overChance;
    } else {
      if (homeRest != null && awayRest != null && market.homeSpread != null) {
        final marketMargin = -market.homeSpread!;
        homeCover = cover.probability({
          'spread_edge': ourMargin - marketMargin,
          'off_diff': home.offEpa - away.offEpa,
          'def_diff': away.defEpa - home.defEpa,
          'form_diff': home.formEpa - away.formEpa,
          'rest_diff': (homeRest - awayRest).toDouble(),
          'success_diff': home.successRate - away.successRate,
          'explosive_diff': home.explosiveRate - away.explosiveRate,
          'turnover_diff': away.turnoverRate - home.turnoverRate,
          'out_diff': (away.playersOut - home.playersOut).toDouble(),
        });
      }
      if (homeRest != null && awayRest != null && market.total != null) {
        overChance = total.probability({
          'total_edge': ourTotal - market.total!,
          'off_sum': home.offEpa + away.offEpa,
          'def_sum': home.defEpa + away.defEpa,
          'explosive_sum': home.explosiveRate + away.explosiveRate,
          'success_sum': home.successRate + away.successRate,
          'rest_sum': (homeRest + awayRest).toDouble(),
          'out_sum': (home.playersOut + away.playersOut).toDouble(),
        });
      }
    }
    return CoachLine(
      event: event,
  final String label;
  final double pointGap;
  final double probability;
  final bool flagged;
  final String reason;
  final OddsQuote? quote;
  final double? expectedProfit;
}

class CoachLine {
  const CoachLine({
    required this.event,
    required this.away,
    required this.home,
    required this.projectedMargin,
    required this.projectedTotal,
    required this.marketHomeSpread,
    required this.marketTotal,
    required this.homeCoverProbability,
    required this.overProbability,
    required this.homeSpreadPrice,
    required this.awaySpreadPrice,
    required this.overPrice,
    required this.underPrice,
    required this.settings,
    this.marketSource = 'Books',
    this.marketFirst = false,
    this.differsAllowed = true,
    this.breakdown,
    this.breakdownIsLive = false,
  });

  final SportEvent event;
  final TeamStrength away;
  final TeamStrength home;
  final double projectedMargin;
  final double projectedTotal;
  final double? marketHomeSpread;
  final double? marketTotal;
  final double? homeCoverProbability;
  final double? overProbability;
  final OddsQuote? homeSpreadPrice;
  final OddsQuote? awaySpreadPrice;
  final OddsQuote? overPrice;
  final OddsQuote? underPrice;
  final EdgeSettings settings;
  final String marketSource;
  final bool marketFirst;
  final bool differsAllowed;
  final LineBreakdown? breakdown;
  final bool breakdownIsLive;

  double? get marketMargin =>
      marketHomeSpread == null ? null : -marketHomeSpread!;

  double? get favoriteCover =>
      homeCoverProbability == null || marketMargin == null
      ? null
      : favoriteCoverProbability(homeCoverProbability!, marketMargin!);

  String get ourSpread => spreadLabel(away.name, home.name, projectedMargin);

  String? get booksSpread => marketMargin == null
      ? null
      : spreadLabel(away.name, home.name, marketMargin!);

  String get ourTotal => projectedTotal.toStringAsFixed(1);

  String? get booksTotal => marketTotal?.toStringAsFixed(1);

  SideEdge? get homeSpreadEdge => _spreadEdge(homeSide: true);

  SideEdge? get awaySpreadEdge => _spreadEdge(homeSide: false);

  SideEdge? get overEdge => _totalEdge(over: true);

  SideEdge? get underEdge => _totalEdge(over: false);
lib/domain/coach_line_v2.dart:98:double travelMarginPoints(double? awayHomeLon, double? gameLon) {
lib/domain/coach_line_v2.dart:154:  const travelZones = 'travel_zones';
lib/domain/coach_line_v2.dart:155:  if (feature != travelZones || value == null || beta == null || mean == null || scale == null) {
lib/domain/coach_line_v2.dart:162:double shiftedProbability(double? marketProbability, double deltaPoints, double sigma) {
lib/domain/coach_line_v2.dart:174:double applyPlatt(double probability, double intercept, double slope) {
lib/domain/coach_line_v2.dart:247:  double apply(double probability) => applyPlatt(probability, intercept, slope);
lib/domain/coach_line_v2.dart:517:      travelMarginPoints(awayTeam?.homeLon, gameLon),
lib/domain/coach_line_v2.dart:586:    shiftedProbability(marketCover, finalMargin - marketMargin, sigma),
lib/domain/coach_line_v2.dart:591:          shiftedProbability(marketOver, finalTotal - marketTotal, totalSigma),
    left ungraded rather than graded by a fit that already saw them.
    """
    legacy = not has_walk_forward(model)
    folds = _fold_bits(model)
    published = _model_bits(model) if legacy else None
    results = _result_index(schedule)
    saved_games = _saved_games(closes, schedule)
    official_games = official_markets(official, season)
    fallback_games = fallback_markets(official, season)
    lines = []
    waiting_keys = set()
    keys = set(saved_games) | set(official_games) | set(fallback_games)
    for key in sorted(keys):
        season_id, week, away, home = key
        saved = saved_games.get(key)
        verified = official_games.get(key)
        stored = fallback_games.get(key)
        final = results.get(key) or {}
        home_score = final.get('home_score')
        away_score = final.get('away_score')
        if home_score is None or away_score is None:
            home_score = (verified or {}).get('home_score')
            away_score = (verified or {}).get('away_score')
        kickoff = final.get('kickoff') or (saved or {}).get('kickoff')
        if kickoff is None and final.get('date') is not None:
            kickoff = datetime.combine(final['date'], time(0, 0), tzinfo=timezone.utc)
        played = home_score is not None and away_score is not None
        finished = played and (kickoff is None or kickoff <= now)
        # An older model file has no walk-forward fits. Until the trainer
        # reruns, grade with the published fit and label the line in-sample.
        bits = published if legacy else _bits_for_week(folds, season_id, week)
        if bits is None:
            if not finished and saved:
                waiting_keys.add((season_id, week))
            elif finished and no_fit is not None:
                for market in ('spreads', 'totals', 'h2h'):
                    if _close_for(verified, stored, saved, kickoff, market)[0] is not None:
                        no_fit.add((season_id, week, market))
            continue
        specs = (
            ('spreads', NAMES[home], NAMES[away], True),
            ('totals', 'Over', 'Under', True),
            ('h2h', NAMES[home], NAMES[away], False),
        )
        day = final.get('date') or (eastern_day(kickoff) if kickoff else None)
        residual, total_residual = _margin_residual(bits, schedule, away, home, day)
        for market, _left, _right, _lined in specs:
            if not finished:
                if saved and _saved_agreed(saved, kickoff, market, fresh_only=False):
                    waiting_keys.add((season_id, week, market))
                continue
            agreed, close_source = _close_for(verified, stored, saved, kickoff, market)
            if agreed is None:
                continue
            if market == 'spreads':
                margin = home_score - away_score
                cover = margin + agreed['line']
                if abs(cover) <= 1e-9:
                    result = 'push'
                else:
                    result = 1 if cover > 0 else 0
                coach = apply_platt(
                    shifted_probability(agreed['chance'], residual, bits['sigma']),
                    bits['cover'][0],
                    bits['cover'][1],
                )
            elif market == 'totals':
                total = home_score + away_score - agreed['line']
                if abs(total) <= 1e-9:
                    result = 'push'
                else:
                    result = 1 if total > 0 else 0
                coach = apply_platt(
                    shifted_probability(agreed['chance'], total_residual, bits['totalSigma']),
                    bits['total'][0],
                    bits['total'][1],
                )
            else:
                if home_score == away_score:
                    result = 'push'
                else:
                    result = 1 if home_score > away_score else 0
                coach = shifted_probability(agreed['chance'], residual, bits['sigma'])
            if coach is None:
                continue
            line_label = 'ml' if agreed['line'] is None else f'{agreed["line"]:.1f}'
            row = {
                'id': f'game:{season_id}:{week}:{away}:{home}:{market}:{line_label}',
                'season': season_id,
                'week': week,
                'family': market,
                'market': market,
                'coach': _round(coach),
                'book': _round(agreed['chance']),
                'result': result,
                'frozen': True,
                'source': LEGACY_SOURCE if legacy else GAME_SOURCE,
                'outOfSample': not legacy,
                'trainedThrough': None if legacy else list(bits['trainedThrough']),
                'closeSource': close_source,
            }
            if close_source == CLOSE_SAVED:
                row['closeBook'] = agreed.get('source')
                row['closeMinutesBeforeKickoff'] = agreed.get('minutes')
            lines.append(row)
    return lines, waiting_keys


ACCURACY_AUDIT.md
MODEL.md
MODEL_ERROR_REVIEW.md
README.md
__pycache__
build_rows.py
fetch_espn_openers.py
game-rows.csv
market_anchor.py
registry_entry.py
results-table.md
results.json
table.py
test_market_anchor.py

exec
/bin/bash -lc "cat docs/ACCURACY_AUDIT.md | head -90; sed -n '263,316p;553,626p;713,772p' tools/feature_gate.py; sed -n '350,466p' model/pregame_availability.py; sed -n '160,296p' model/build_features.py; sed -n '429,473p;496,521p;580,603p' lib/domain/coach_line_v2.dart; head -45 research/market-anchor/results-table.md; head -110 research/market-anchor/build_rows.py; head -c 1050 assets/closing-lines.json; ls -al model/.cache | head; rg -n 'Gate|gate|paired|adopted|incumbent' model/train.py" in /workspace/coach-devloop/repo
 succeeded in 0ms:
# Accuracy audit — 2026-11-16

Source: the public `/v1/evaluation` endpoint. The captured public figures and response hash are saved in [the audit record](audits/2026-11-16.json). This is an internal model audit, not a personal bet history.

## Findings

The serving model and each of the three background cohorts had one game captured and zero games with published results. There is no prospective accuracy or profit conclusion yet. Captured games must finish and the normal source pipeline must publish final outcomes before grading can proceed.

The historical game-model challenger lost to its market/reference baseline on both probability scores in all three game categories. Lower error is better:

| Market | Games | Challenger Brier | Market Brier | Challenger log loss | Market log loss |
| --- | ---: | ---: | ---: | ---: | ---: |
| Moneyline | 407 | 0.2257 | 0.2133 | 0.6419 | 0.6140 |
| Spread | 402 | 0.2677 | 0.2498 | 0.7316 | 0.6927 |
| Total | 409 | 0.2596 | 0.2504 | 0.7133 | 0.6939 |

These are retrospective challenger results, not scores for the current market-anchored serving forecast. Keeping the challenger out of recommendations remains warranted.

Player results are mixed. QB passing-yard MAE was 61.64 versus 64.66 for its baseline on 624 recorded appearances. RB rushing yards, RB receiving yards, RB receptions and WR receptions did not beat their point baselines. Several central 80% intervals covered substantially more than 80% historically, so their width is not evidence of precise future probabilities. Point improvements alone do not prove a sportsbook-line advantage.

## Implemented response

The performance view now separates prospective sample size from historical comparisons, and includes all four market groups even when no results exist. The public report cannot present an empty prospective sample as model superiority.

A single fixed calibration candidate, `temperature-080-v1`, is registered for NEW frozen forecasts: conditional non-push log odds are multiplied by 0.80, with push mass and structural zero/one probabilities retained. This is a conservative test of less extreme probabilities, not a fitted calibrator or an established improvement. There is no parameter search. Serving values stay unchanged. Old saved captures are not backfilled with trial probabilities. Game-level matched Brier and log-loss differences are reported after actual outcomes; negative differences favor the trial. All candidates remain unadopted; 1,000 matched games triggers review rather than automatic promotion. No confidence or profitability claim is made from that threshold.

Existing result records are regraded once for the new report schema. Corrections remove prior contributions before adding replacements. Pushes do not enter conditional probability scores and missing appearances remain unresolved. Prospective comparisons remain separated by model version. The calibration trial consumes no extra AI or sportsbook calls.

Participation evidence now explicitly states that official active lists and confirmed starting roles are unavailable. Unofficial reports retain their dates and status. No report or an Active label establishes next-game participation. No fabricated injury/role probability penalty was introduced.

Each decision exposes “What would change this answer?”: a fresh price for the exact selection, official participation/role confirmation, and better future probability performance versus matched market baselines. Completing a single condition does not authorize a bet or establish an edge.

## Limits and next evidence

We cannot fit or validate a learned calibrator from zero graded games. A dependable official availability source is still needed before Coach can confirm starters or active lists. Existing free usage limits and collection cadence remain unchanged. Next, review actual matched results as they arrive and compare the fixed calibration trial with its original frozen forecasts. Do not tune the trial after seeing a favorable or unfavorable result.
    return number


def load_schedule(path: Path) -> list[dict]:
    from nfl_model import canon_team

    games = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("game_type") != "REG":
                continue
            try:
                season = int(row["season"])
                week = int(row["week"])
            except (TypeError, ValueError, KeyError):
                continue
            if season < FIRST_SEASON or season > LAST_SEASON:
                continue
            played_on = None
            if row.get("gameday"):
                try:
                    played_on = date.fromisoformat(row["gameday"])
                except ValueError:
                    played_on = None
            games.append(
                {
                    "game_id": row["game_id"],
                    "season": season,
                    "week": week,
                    "date": played_on,
                    "home": canon_team(row.get("home_team") or ""),
                    "away": canon_team(row.get("away_team") or ""),
                    "home_score": _finite(row.get("home_score")),
                    "away_score": _finite(row.get("away_score")),
                    "home_rest": row.get("home_rest"),
                    "away_rest": row.get("away_rest"),
                    "spread_line": _finite(row.get("spread_line")),
                    "total_line": _finite(row.get("total_line")),
                    "home_moneyline": _finite(row.get("home_moneyline")),
                    "away_moneyline": _finite(row.get("away_moneyline")),
                    "home_spread_odds": _finite(row.get("home_spread_odds")),
                    "away_spread_odds": _finite(row.get("away_spread_odds")),
                    "over_odds": _finite(row.get("over_odds")),
                    "under_odds": _finite(row.get("under_odds")),
                    "roof": row.get("roof") or "",
                    "stadium": row.get("stadium") or "",
                    "gametime": row.get("gametime") or "",
                }
            )
    return games


def load_snaps(cache: Path) -> dict:
    from nfl_model import canon_team
def _prices(game: dict) -> dict:
    from nfl_model import home_covered, nflverse_home_spread, over_hit
    from nfl_model_v2 import no_vig_probability

    result = {
        "win_y": None,
        "win_p": None,
        "cover_y": None,
        "cover_p": None,
        "total_y": None,
        "total_p": None,
    }
    home = game["home_score"]
    away = game["away_score"]
    if home is None or away is None:
        return result
    if home != away:
        result["win_y"] = 1.0 if home > away else 0.0
        result["win_p"] = no_vig_probability(game["home_moneyline"], game["away_moneyline"])
    if game["spread_line"] is not None:
        number = nflverse_home_spread(game["spread_line"])
        covered = home_covered(home - away, number)
        if covered is not None:
            result["cover_y"] = 1.0 if covered else 0.0
            result["cover_p"] = no_vig_probability(game["home_spread_odds"], game["away_spread_odds"])
    if game["total_line"] is not None:
        over = over_hit(home + away, game["total_line"])
        if over is not None:
            result["total_y"] = 1.0 if over else 0.0
            result["total_p"] = no_vig_probability(game["over_odds"], game["under_odds"])
    return result


def build_rows(games, plays, snaps, reports, forecasts):
    from player_efficiency import difference, side_rates
    from player_efficiency import EfficiencyBook
    from required_inputs import record_game, rest_days, travel_zones
    from weather import STADIUMS, open_roof

    book = EfficiencyBook()
    last_date = {}
    home_lon = {}
    rows = []
    prop_ready = []
    coverage = {2025: _blank_coverage(), 2026: _blank_coverage()}
    slate = []
    order = sorted({(game["season"], game["week"]) for game in games})
    by_week = {}
    for game in games:
        by_week.setdefault((game["season"], game["week"]), []).append(game)
    props_by_week = {}
    for prop in prop_ready:
        props_by_week.setdefault((prop["season"], prop["week"]), []).append(prop)

    def project(game):
        home_outs = outs_for(reports, game["season"], game["week"], game["home"])
        away_outs = outs_for(reports, game["season"], game["week"], game["away"])
        report_ready = home_outs is not None and away_outs is not None
        home = side_rates(book, game["home"], home_outs)
        away = side_rates(book, game["away"], away_outs)
        home_days = rest_days(game["home_rest"], last_date.get(game["home"]), game["date"])
        away_days = rest_days(game["away_rest"], last_date.get(game["away"]), game["date"])
        stadium = STADIUMS.get(game["stadium"])
        game_lon = None if stadium is None else stadium[1]
        zones = travel_zones(game_lon, home_lon.get(game["away"]))
        forecast = forecasts.get(game["game_id"], {})
        roof = wind_forecast.forecast_roof(game, forecast)
        if not open_roof(roof):
            forecast = {}
        wind, temp, precip = forecast.get("wind"), forecast.get("temp"), forecast.get("precip")
        recorded = record_game(
            game_id=game["game_id"],
            home=game["home"],
            away=game["away"],
def walk_games(games, plays, snaps, reports, forecasts, props):
    from weather import STADIUMS

    book, by_week, order, rows, _unused, coverage, slate, project, last_date, home_lon = build_rows(
        games, plays, snaps, reports, forecasts
    )
    del _unused
    props_by_week = {}
    for prop in props:
        props_by_week.setdefault((prop["season"], prop["week"]), []).append(prop)
    prop_rows = []
    upcoming = []
    print(f"Walking {len(order)} weeks", flush=True)
    for season, week in order:
        projected = []
        for game in by_week[(season, week)]:
            feature_row, recorded, played = project(game)
            projected.append((game, feature_row, recorded, played))
            if played:
                rows.append(feature_row)
            else:
                upcoming.append((season, week, recorded))
        for prop in props_by_week.get((season, week), []):
            if not prop["playerId"]:
                continue
            prop_rows.append(
                {
                    "season": season,
                    "week": week,
                    "metric": prop["metric"],
                    "y": prop["y"],
                    "p": prop["p"],
                    "qb_epa": book.shrunk(prop["playerId"], "qb_epa"),
                    "qb_anya": book.shrunk(prop["playerId"], "qb_anya"),
                    "qb_success": book.shrunk(prop["playerId"], "qb_success"),
                    "rush_success": book.shrunk(prop["playerId"], "rush_success"),
                    "recv_ypt": book.shrunk(prop["playerId"], "recv_ypt"),
                    "recv_target_share": book.player_target_share(prop["team"], prop["playerId"]),
                }
            )
        for game, _feature, _recorded, played in projected:
            if not played:
                continue
            for team in (game["home"], game["away"]):
                book.observe(
                    {"team": team, "players": plays.get((game["game_id"], team), [])},
                    snaps.get((game["game_id"], team), []),
                )
                if game["date"] is not None:
                    last_date[team] = game["date"]
            point = STADIUMS.get(game["stadium"])
            if point is not None:
                home_lon[game["home"]] = point[1]
    if upcoming:
        soonest = min(item[0] * 100 + item[1] for item in upcoming)
        slate = [record for season, week, record in upcoming if season * 100 + week == soonest]
    return rows, prop_rows, coverage, slate


def _guard_folds(result: dict, name: str) -> None:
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
    fixtures = _with_archived_kickoffs(
        [Fixture.from_schedule(row) for row in schedule
         if int(row["season"]) in seasons and row["game_type"].strip().upper() in GAME_TYPES],
        price_observations)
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
                history = {pid: (name, *qb_totals[pid]) for pid, name in qb_history[team].items()}
                qb_alerts = []
                for alert in alerts.get((game.game_id, team), []):
                    alert = dict(alert)
                    candidates = alert.pop("_corroboration", None)
                    if candidates is not None:
                        credible = [row for row in candidates if _same_qb(alert["reportedStarter"], row, history)]
                        if not credible:
                            audit[game.season]["qb-news"]["stale_qb_report"] += 1
                            continue
                        latest = max(credible, key=lambda row: row["reportedAt"])
                        alert.update(corroboratedAt=latest["reportedAt"], corroboratedStatus=latest["status"])
                    qb_alerts.append(alert)
                qb, reason = _quarterback(qb_alerts, reports.values(), history, (league_dropbacks, league_epa))
                qb_names = [name for row in qb_alerts for name in (row["reportedStarter"], row["projectedBackup"]) if name]
                non_qb = []
                for row in sorted(outs, key=lambda row: norm_name(row["player"])):
                    key = norm_name(row["player"])
                    prior = snap_history.get((team, key), ())
                    if (row["position"] in QB_POSITIONS or any(pos in QB_POSITIONS for _, pos in prior)
                            or any(_same_qb(name, row, history) for name in qb_names)):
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
            )
    return rows


def _lookup(schedule: pd.DataFrame) -> dict[str, dict]:
    extra = {}
    for row in schedule.itertuples(index=False):
        if int(row.season) < FIRST_SEASON:
            continue
        hour, minute = _clock(getattr(row, "gametime", None))
        played = row.played_on if isinstance(row.played_on, date) else pd.Timestamp(row.gameday).date()
        home_odds = _finite(getattr(row, "home_spread_odds", None))
        away_odds = _finite(getattr(row, "away_spread_odds", None))
        over_odds = _finite(getattr(row, "over_odds", None))
        under_odds = _finite(getattr(row, "under_odds", None))
        cover = None
        over = None
        if home_odds is not None and away_odds is not None:
            cover = no_vig_probability(home_odds, away_odds)
        if over_odds is not None and under_odds is not None:
            over = no_vig_probability(over_odds, under_odds)
        extra[str(row.game_id)] = {
            "home_qb_id": "" if pd.isna(getattr(row, "home_qb_id", None)) else str(row.home_qb_id),
            "away_qb_id": "" if pd.isna(getattr(row, "away_qb_id", None)) else str(row.away_qb_id),
            "home_qb_name": "" if pd.isna(getattr(row, "home_qb_name", None)) else str(row.home_qb_name),
            "away_qb_name": "" if pd.isna(getattr(row, "away_qb_name", None)) else str(row.away_qb_name),
            "roof": "" if pd.isna(getattr(row, "roof", None)) else str(row.roof),
            "stadium": "" if pd.isna(getattr(row, "stadium", None)) else str(row.stadium),
            "temp": _finite(getattr(row, "temp", None)),
            "wind": _finite(getattr(row, "wind", None)),
            "date": played,
            "hour": hour,
            "minute": minute,
            "cover": 0.5 if cover is None else cover,
            "over": 0.5 if over is None else over,
            "home": canon_team(str(row.home_team)),
            "away": canon_team(str(row.away_team)),
            "week": int(row.week),
            "season": int(row.season),
            "game_type": str(row.game_type),
            "home_score": _finite(getattr(row, "home_score", None)),
        }
    return extra


def contexts_for(schedule_games, extra: dict[str, dict], weather: dict) -> list[GameContext]:
    rows = []
    for game in schedule_games:
        info = extra.get(game.game_id)
        if info is None or game.spread_line is None:
            continue
        reading = weather.get(game.game_id)
        wind = info["wind"]
        temp = info["temp"]
        precip = None
        if reading is not None and reading.source != "missing":
            wind = reading.wind if reading.wind is not None else wind
            temp = reading.temp_f if reading.temp_f is not None else temp
            precip = reading.precip
        rows.append(
            GameContext(
                season=game.season,
                week=game.week,
                game_id=game.game_id,
                home=game.home,
                away=game.away,
                regular=game.regular,
                margin=None
                if game.home_score is None or game.away_score is None
                else float(game.home_score - game.away_score),
                total_points=None
                if game.home_score is None or game.away_score is None
                else float(game.home_score + game.away_score),
                market_margin=-float(game.spread_line),
                market_total=None if game.total_line is None else float(game.total_line),
                market_cover=float(info["cover"]),
                market_over=float(info["over"]),
                home_qb_id=info["home_qb_id"],
                away_qb_id=info["away_qb_id"],
                home_qb_name=info["home_qb_name"],
                away_qb_name=info["away_qb_name"],
                home_rest=float(game.home_rest),
                away_rest=float(game.away_rest),
                open_roof=open_roof(info["roof"]),
                wind=wind,
                temp_f=temp,
                precip=precip,
                game_lon=None,
            )
        )
    return rows


def attach_longitudes(contexts: list[GameContext], extra: dict[str, dict], cache: Path) -> list[GameContext]:
    from weather import stadium_point

    points: dict[str, float] = {}
    for info in extra.values():
        if info["stadium"] in points or not info["stadium"]:
            continue
        found = stadium_point(info["stadium"], cache)
        if found is not None:
            points[info["stadium"]] = found[1]
    updated = []
    for game in contexts:
        info = extra.get(game.game_id) or {}
        lon = points.get(info.get("stadium") or "")
        updated.append(
            GameContext(
                season=game.season,
                week=game.week,
                game_id=game.game_id,
                home=game.home,
                away=game.away,
                regular=game.regular,
                margin=game.margin,
                total_points=game.total_points,
                market_margin=game.market_margin,
                market_total=game.market_total,
                market_cover=game.market_cover,
                market_over=game.market_over,
                home_qb_id=game.home_qb_id,
                away_qb_id=game.away_qb_id,
                home_qb_name=game.home_qb_name,
                away_qb_name=game.away_qb_name,
                home_rest=game.home_rest,
                away_rest=game.away_rest,
                open_roof=game.open_roof,
                wind=game.wind,
                temp_f=game.temp_f,
                precip=game.precip,
                game_lon=lon,
            )
        )
    return updated


  GameForecast? homeOnly;
  for (final forecast in forecasts) {
    if (forecast.home != home) continue;
    if (forecast.away == away) return forecast;
    homeOnly ??= forecast;
  }
  return homeOnly;
}

List<String> _outsFor(InjuryReport? injuries, String team) {
  if (injuries == null) return const [];
  final abbr = canonicalTeam(team) ?? team;
  final names = <String>[];
  for (final entry in injuries.entries) {
    if (!entry.outLike) continue;
    final entryTeam = canonicalTeam(entry.team) ?? entry.team;
    if (entryTeam != abbr && entry.team.toUpperCase() != abbr) continue;
    if (entry.player.trim().isEmpty) continue;
    names.add(entry.player);
  }
  return names;
}

double _injurySide(List<V2PlayerWeight> players, String team, List<String> outs) {
  if (outs.isEmpty) return 0;
  var total = 0.0;
  final seen = <String>{};
  for (final player in players) {
    if (player.team != team) continue;
    final key = normName(player.name);
    if (key.isEmpty || seen.contains(key)) continue;
    if (!outs.any((out) => namesMatch(player.name, out))) continue;
    seen.add(key);
    total += player.points;
  }
  return math.min(injuryTeamCap, total);
}

/// The line for one game. [marketMargin] is the home side's expected margin
/// (the home spread with the sign flipped). Positive nudges favor the home team.
LineBreakdown projectVersion2({
  required V2Scales scales,
  required PlattFit cover,
  required PlattFit totalFit,
  required double sigma,
    usual: homeTeam?.usual,
    planned: homeTeam?.planned,
    replacements: homeTeam?.replacements ?? const [],
    outNames: homeOuts,
  );
  final awayQb = chooseQuarterback(
    usual: awayTeam?.usual,
    planned: awayTeam?.planned,
    replacements: awayTeam?.replacements ?? const [],
    outNames: awayOuts,
  );
  final homeInjury = _injurySide(players, home, homeOuts);
  final awayInjury = _injurySide(players, away, awayOuts);
  final forecast = forecastFor(forecasts, home, away);
  final gameLon = forecast?.longitude ?? homeTeam?.homeLon;
  final spreadParts = scaleAndCap(
    [
      homeQb - awayQb,
      awayInjury - homeInjury,
      (homeRest == null ? 0 : restSidePoints(homeRest.toDouble())) -
          (awayRest == null ? 0 : restSidePoints(awayRest.toDouble())),
      travelMarginPoints(awayTeam?.homeLon, gameLon),
    ],
    scales.margin,
    marginCap,
  );
      LineNudge(label: 'Injuries', points: totalParts[1]),
      LineNudge(label: 'Quarterback', points: totalParts[2]),
    ];
    finalTotal = marketTotal + totalParts.fold<double>(0, (sum, part) => sum + part);
  }
  final homeCover = cover.apply(
    shiftedProbability(marketCover, finalMargin - marketMargin, sigma),
  );
  final over = finalTotal == null || marketTotal == null
      ? null
      : totalFit.apply(
          shiftedProbability(marketOver, finalTotal - marketTotal, totalSigma),
        );
  return LineBreakdown(
    marketSource: marketSource,
    marketMargin: finalMargin - spread.fold<double>(0, (sum, nudge) => sum + nudge.points),
    finalMargin: finalMargin,
    spread: spread,
    marketTotal: marketTotal,
    finalTotal: finalTotal,
    total: totalNudges,
    homeCover: homeCover,
    overChance: over,
  );

### win (anchor: Pinnacle latest pre-kickoff where saved, else nflverse consensus close)

| method | 2025 n | 2025 Brier (vs anchor) | 2025 log loss | 2025 Brier gain [90%] | 2026 n | 2026 Brier | 2026 log loss | 2026 Brier gain [90%] | both? |
|---|---|---|---|---|---|---|---|---|---|
| anchorOnly | 271 | 0.21214 vs 0.21214 | 0.60938 vs 0.60938 | +0.00000 [+0.00000,+0.00000]  | 179 | 0.21036 vs 0.21036 | 0.60918 vs 0.60918 | +0.00000 [+0.00000,+0.00000]  | no |
| servedCoachLine | 271 | 0.21202 vs 0.21214 | 0.60946 vs 0.60938 | +0.00012 [-0.00134,+0.00165]  | 179 | 0.21023 vs 0.21036 | 0.60935 vs 0.60918 | +0.00013 [-0.00148,+0.00175]  | no |
| anchorPlusCoachV2 | 271 | 0.21237 vs 0.21214 | 0.60981 vs 0.60938 | -0.00023 [-0.00055,+0.00009]  | 179 | 0.21031 vs 0.21036 | 0.60915 vs 0.60918 | +0.00005 [-0.00048,+0.00057] WIN | no |
| anchorPlusCoachV1Ratings | 271 | 0.21449 vs 0.21214 | 0.61369 vs 0.60938 | -0.00235 [-0.00547,+0.00064]  | 179 | 0.20939 vs 0.21036 | 0.60776 vs 0.60918 | +0.00097 [-0.00190,+0.00376] WIN | no |
| anchorPlus_travel_zones | 271 | 0.21208 vs 0.21214 | 0.60923 vs 0.60938 | +0.00006 [-0.00040,+0.00050] WIN | 178 | 0.21049 vs 0.21083 | 0.60966 vs 0.61013 | +0.00034 [-0.00137,+0.00228] WIN | YES |
| anchorPlus_rest_days_diff | 271 | 0.21277 vs 0.21214 | 0.61076 vs 0.60938 | -0.00064 [-0.00169,+0.00037]  | 179 | 0.20949 vs 0.21036 | 0.60702 vs 0.60918 | +0.00087 [-0.00068,+0.00238] WIN | no |
| anchorPlus_injury | 271 | 0.21182 vs 0.21214 | 0.60846 vs 0.60938 | +0.00032 [-0.00166,+0.00230] WIN | 179 | 0.20920 vs 0.21036 | 0.60612 vs 0.60918 | +0.00116 [-0.00131,+0.00361] WIN | YES |
| anchorPlus_qb_out | 271 | 0.21477 vs 0.21214 | 0.61524 vs 0.60938 | -0.00263 [-0.00476,-0.00068]  | 179 | 0.21104 vs 0.21036 | 0.61092 vs 0.60918 | -0.00068 [-0.00158,+0.00006]  | no |
| anchorPlusAllAddOns | 271 | 0.21240 vs 0.21214 | 0.60972 vs 0.60938 | -0.00026 [-0.00257,+0.00208]  | 178 | 0.20851 vs 0.21083 | 0.60450 vs 0.61013 | +0.00232 [-0.00076,+0.00548] WIN | no |
| anchorPlusCoachV2PlusAddOns | 271 | 0.21259 vs 0.21214 | 0.61022 vs 0.60938 | -0.00045 [-0.00299,+0.00216]  | 178 | 0.20821 vs 0.21083 | 0.60415 vs 0.61013 | +0.00262 [-0.00124,+0.00674] WIN | no |

### cover (anchor: Pinnacle latest pre-kickoff where saved, else nflverse consensus close)

| method | 2025 n | 2025 Brier (vs anchor) | 2025 log loss | 2025 Brier gain [90%] | 2026 n | 2026 Brier | 2026 log loss | 2026 Brier gain [90%] | both? |
|---|---|---|---|---|---|---|---|---|---|
| anchorOnly | 271 | 0.24959 vs 0.24959 | 0.69232 vs 0.69232 | +0.00000 [+0.00000,+0.00000]  | 173 | 0.25048 vs 0.25048 | 0.69411 vs 0.69411 | +0.00000 [+0.00000,+0.00000]  | no |
| servedCoachLine | 271 | 0.24995 vs 0.24959 | 0.69305 vs 0.69232 | -0.00037 [-0.00195,+0.00118]  | 173 | 0.24969 vs 0.25048 | 0.69252 vs 0.69411 | +0.00079 [-0.00114,+0.00270] WIN | no |
| anchorPlusCoachV2 | 271 | 0.25039 vs 0.24959 | 0.69394 vs 0.69232 | -0.00081 [-0.00254,+0.00079]  | 173 | 0.25029 vs 0.25048 | 0.69374 vs 0.69411 | +0.00019 [-0.00075,+0.00109] WIN | no |
| anchorPlusCoachV1Ratings | 271 | 0.25026 vs 0.24959 | 0.69366 vs 0.69232 | -0.00067 [-0.00170,+0.00034]  | 173 | 0.25103 vs 0.25048 | 0.69521 vs 0.69411 | -0.00055 [-0.00149,+0.00039]  | no |
| anchorPlus_travel_zones | 271 | 0.24925 vs 0.24959 | 0.69164 vs 0.69232 | +0.00034 [-0.00068,+0.00140] WIN | 172 | 0.24937 vs 0.25040 | 0.69183 vs 0.69395 | +0.00103 [-0.00177,+0.00382] WIN | YES |
| anchorPlus_rest_days_diff | 271 | 0.24991 vs 0.24959 | 0.69297 vs 0.69232 | -0.00032 [-0.00071,+0.00007]  | 173 | 0.25063 vs 0.25048 | 0.69441 vs 0.69411 | -0.00015 [-0.00102,+0.00068]  | no |
| anchorPlus_injury | 271 | 0.24983 vs 0.24959 | 0.69280 vs 0.69232 | -0.00024 [-0.00110,+0.00064]  | 173 | 0.25070 vs 0.25048 | 0.69456 vs 0.69411 | -0.00022 [-0.00160,+0.00110]  | no |
| anchorPlus_qb_out | 271 | 0.25012 vs 0.24959 | 0.69338 vs 0.69232 | -0.00053 [-0.00143,+0.00031]  | 173 | 0.25066 vs 0.25048 | 0.69447 vs 0.69411 | -0.00018 [-0.00043,+0.00005]  | no |
| anchorPlusAllAddOns | 271 | 0.24981 vs 0.24959 | 0.69276 vs 0.69232 | -0.00022 [-0.00153,+0.00117]  | 172 | 0.24964 vs 0.25040 | 0.69237 vs 0.69395 | +0.00076 [-0.00227,+0.00390] WIN | no |
| anchorPlusCoachV2PlusAddOns | 271 | 0.25091 vs 0.24959 | 0.69498 vs 0.69232 | -0.00132 [-0.00309,+0.00046]  | 172 | 0.25003 vs 0.25040 | 0.69317 vs 0.69395 | +0.00037 [-0.00287,+0.00368] WIN | no |

### total (anchor: Pinnacle latest pre-kickoff where saved, else nflverse consensus close)

| method | 2025 n | 2025 Brier (vs anchor) | 2025 log loss | 2025 Brier gain [90%] | 2026 n | 2026 Brier | 2026 log loss | 2026 Brier gain [90%] | both? |
|---|---|---|---|---|---|---|---|---|---|
| anchorOnly | 272 | 0.25041 vs 0.25041 | 0.69396 vs 0.69396 | +0.00000 [+0.00000,+0.00000]  | 180 | 0.25013 vs 0.25013 | 0.69341 vs 0.69341 | +0.00000 [+0.00000,+0.00000]  | no |
| servedCoachLine | 272 | 0.24834 vs 0.25041 | 0.68996 vs 0.69396 | +0.00206 [-0.00210,+0.00594] WIN | 180 | 0.24954 vs 0.25013 | 0.69215 vs 0.69341 | +0.00059 [-0.00356,+0.00493] WIN | YES |
| anchorPlusCoachV2 | 272 | 0.24818 vs 0.25041 | 0.68997 vs 0.69396 | +0.00223 [-0.00435,+0.00828] WIN | 180 | 0.25001 vs 0.25013 | 0.69301 vs 0.69341 | +0.00013 [-0.00560,+0.00599] WIN | YES |
| anchorPlusCoachV1Ratings | 272 | 0.25055 vs 0.25041 | 0.69425 vs 0.69396 | -0.00015 [-0.00046,+0.00019]  | 180 | 0.24911 vs 0.25013 | 0.69136 vs 0.69341 | +0.00103 [-0.00088,+0.00289] WIN | no |
| anchorPlus_weather_wind | 180 | 0.25122 vs 0.25012 | 0.69564 vs 0.69339 | -0.00111 [-0.00440,+0.00191]  | 122 | 0.24611 vs 0.25017 | 0.68531 vs 0.69348 | +0.00406 [-0.00006,+0.00822] WIN | no |
| anchorPlus_weather_precip | 180 | 0.25323 vs 0.25012 | 0.70109 vs 0.69339 | -0.00311 [-0.00876,+0.00108]  | 122 | 0.24966 vs 0.25017 | 0.69248 vs 0.69348 | +0.00051 [-0.00279,+0.00341] WIN | no |
| servedCoachLineForecastWeather | 272 | 0.24660 vs 0.25041 | 0.68644 vs 0.69396 | +0.00381 [-0.00095,+0.00817] WIN | 180 | 0.24807 vs 0.25013 | 0.68927 vs 0.69341 | +0.00206 [-0.00284,+0.00699] WIN | YES |
| anchorPlusCoachV2ForecastWeather | 272 | 0.24576 vs 0.25041 | 0.68521 vs 0.69396 | +0.00465 [-0.00298,+0.01165] WIN | 180 | 0.24789 vs 0.25013 | 0.68894 vs 0.69341 | +0.00224 [-0.00495,+0.00947] WIN | YES |
| anchorPlusAllAddOns | 272 | 0.25737 vs 0.25041 | 0.71025 vs 0.69396 | -0.00696 [-0.01320,-0.00082]  | 180 | 0.25319 vs 0.25013 | 0.69955 vs 0.69341 | -0.00305 [-0.00597,-0.00000]  | no |
| anchorPlusCoachV2PlusAddOns | 272 | 0.25597 vs 0.25041 | 0.71004 vs 0.69396 | -0.00557 [-0.01525,+0.00370]  | 180 | 0.25613 vs 0.25013 | 0.70595 vs 0.69341 | -0.00600 [-0.01361,+0.00147]  | no |
"""Build one row per completed regular-season game, 2022-2026, for the
market-anchor study. Free nflverse data only (CC BY 4.0) plus the repo's
own walk-forward Coach's Line.

Each row holds
  * the closing no-vig chances (nflverse consensus close) and outcomes,
  * the gate's add-on inputs (travel, forecast wind and rain, rest, injuries),
  * Coach's Line v2 (close plus capped nudges, scales fit on earlier weeks), as
    backtested (observed archive weather) and with the previous-day forecast
    swapped in where one is saved (v2f),
  * Coach's Line v1 (team ratings only, scales fit on earlier weeks).

Output: model/.cache/market-anchor-rows.json (rebuildable, gitignored) and a
compact copy research/market-anchor/game-rows.csv.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "model"))
sys.path.insert(0, str(ROOT / "tools"))

CACHE = ROOT / "model" / ".cache"
OUT = CACHE / "market-anchor-rows.json"
CSV_OUT = ROOT / "research" / "market-anchor" / "game-rows.csv"


def coach_v1(games_rated):
    """Walk-forward v1 margin and total: scales fit on earlier weeks only."""
    from nfl_model import _scale_pair, combined_scoring_rate, is_before, projected_margin

    ordered = sorted(games_rated, key=lambda row: (row.season, row.week, row.played_on, row.game_id))
    weeks = sorted({(row.season, row.week) for row in ordered if row.season >= 2022})
    out = {}
    for season, week in weeks:
        train = [row for row in ordered if is_before(row.season, row.week, season, week) and row.margin is not None]
        if len(train) < 400:
            continue
        margin_scale, home_field, total_intercept, total_scale = _scale_pair(train)
        for row in ordered:
            if row.season != season or row.week != week:
                continue
            out[row.game_id] = {
                "v1_margin": projected_margin(row.home_net, row.away_net, margin_scale, home_field),
                "v1_total": total_intercept
                + total_scale * combined_scoring_rate(row.home_off, row.home_def, row.away_off, row.away_def),
            }
    return out


def coach_v2(schedule, games, forecasts=None, prefix="v2"):
    """Walk-forward Coach's Line v2. With ``forecasts`` the kickoff weather of a
    game that has a saved previous-day forecast is replaced by that forecast
    (the backtest otherwise reads observed archive weather)."""
    import train
    from nfl_model_v2 import assemble_v2, walk_forward_v2
    from weather import WeatherObs, historical_weather

    seasons = list(range(train.FIRST_SEASON, int(schedule["season"].max()) + 1))
    snaps = train.acquire_snaps(seasons)
    extra = train._lookup(schedule)
    kept = {game.game_id for game in games}
    weather = historical_weather(train.weather_rows(extra, kept), CACHE / "weather")
    swapped = 0
    if forecasts:
        weather = dict(weather)
        for game_id, reading in forecasts.items():
            if game_id in weather and reading.get("wind") is not None:
                weather[game_id] = WeatherObs(
                    wind=reading.get("wind"), temp_f=reading.get("temp"), precip=reading.get("rain"), source="forecast"
                )
                swapped += 1
        print(f"{prefix}: forecast weather swapped in for {swapped} games", flush=True)
    contexts = train.attach_longitudes(train.contexts_for(games, extra, weather), extra, CACHE / "weather")
    quarterbacks = train.load_quarterbacks(CACHE, seasons)
    detailed = train.load_out_players(CACHE, seasons)
    built, _live = assemble_v2(contexts, quarterbacks, snaps, detailed)
    result = walk_forward_v2(built)
    by_id = {row.game_id: row for row in built}
    out = {}
    for pred in result.predictions:
        row = by_id.get(pred.game_id)
        if row is None or row.market_margin is None:
            continue
        out[pred.game_id] = {
            f"{prefix}_margin": pred.margin,
            f"{prefix}_market_margin": row.market_margin,
            f"{prefix}_cover_p": pred.probability,
            f"{prefix}_total": pred.total,
            f"{prefix}_market_total": row.market_total,
            f"{prefix}_over_p": pred.over_probability,
        }
    return out


def main() -> None:
    import train
    import feature_gate as gate
    from nfl_model import build_rated_games

    schedule = train.load_schedule()
    seasons = list(range(train.FIRST_SEASON, int(schedule["season"].max()) + 1))
    offense = train.load_offense(seasons)
    outs = train.load_outs(seasons)
    team_games, games = train.assemble(schedule, offense, outs)
{"schema":"coach-closing-lines-v1","license":"CC BY 4.0","licenseUrl":"https://creativecommons.org/licenses/by/4.0/","source":"nflverse schedules games.csv","sourceUrl":"https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv","sourceSha256":"8cb109f450c8c1df09339cc56125bfb43b03a0e8b4170a0d52f1c13ff02b8d91","note":"Regular-season games from 2015 through the latest scored game in the nflverse file. spreadLine is the home margin the close expected. There is no opening line in this file. `games` is nflverse only. `fallbackCloses` lists the markets of completed games that nflverse has no price for, taken from Coach's own saved pre-kickoff book prices and labeled closeSource: saved-pre-kickoff-snapshot. `coverage` counts both by week.","coverage":{"season":2026,"weeks":[{"week":1,"completedGames":16,"marketsFromNflverse":48,"marketsFromSavedSnapshots":0,"marketsUnavailable":0},{"week":2,"completedGames":16,"marketsFromNflverse":48,"marketsFromSavedSnapshots":0,"marketsUnavailable":0},{"week":3,"completedGames":16,"mls: cannot access 'model/.cache': No such file or directory
66:from gate_math import MIN_SEASON, SIGNAL_BETS, TEST_SEASONS, decide_signal, season_scores_json
67:from paired_scores import distinct_pairs, paired_report, release_evidence, report_json
377:    Each flag is on only when gate_math.decide_signal promotes it: at least
587:def _gated_features() -> dict:
710:def version_two(schedule, games, v1, incumbent_v2: bool) -> dict:
713:    ``incumbent_v2`` is what the published report serves now, from
714:    ``incumbent_version``. It has to be read, never assumed.
737:    adopted, paired, release = choose_version(v1, result, incumbent_v2=incumbent_v2)
738:    print_paired(paired, release)
787:    summary = v2_plain(result, adopted, release)
789:        "adopted": adopted,
868:            result, v1_seasons, v2_seasons, paired=paired, release=release
873:        "gatedFeatures": _gated_features(),
889:        "adopted",
890:        adopted,
900:def published_v2_adopted(path: Path = OUTPUT) -> bool | None:
901:    """Whether the committed report serves version 2 (the incumbent).
904:    ``v2.adopted``. A missing, unreadable or malformed report gives None:
905:    the incumbent is unknown, and it is never assumed to be version 1.
916:    adopted = block.get("adopted")
917:    return adopted if isinstance(adopted, bool) else None
920:def incumbent_version(path: Path = OUTPUT) -> bool:
924:    report says no switch happened, so an unknown incumbent blocks publication.
926:    incumbent = published_v2_adopted(path)
927:    if incumbent is None:
930:            "(missing, unreadable, or no true/false v2.adopted). Keeping the published report."
932:    return incumbent
935:def choose_version(v1, v2, incumbent_v2: bool) -> tuple[bool, dict, dict]:
936:    """(adopted, paired report, release evidence) for the game cards.
938:    Only the paired games are read: identical decided games, scored without
940:    evidence is unavailable while the paired scores are retrospective, so the
941:    incumbent stays and the paired numbers are reported alongside.
943:    if not isinstance(incumbent_v2, bool):
944:        raise TypeError("incumbent_v2 must be read from the published report as True or False")
945:    paired = paired_report(v1.game_predictions, v2.game_predictions)
946:    release = release_evidence(paired, incumbent_v2)
948:    adopted = (not incumbent_v2) if switch else incumbent_v2
949:    return adopted, paired, {**release, "switched": switch}
952:def print_paired(report: dict, release: dict | None = None) -> None:
989:            f"Retrospective paired result ({release['challenger']} against "
990:            f"{release['incumbent']}, not a release pass): {markets or 'unavailable'}"
1015:    paired: dict | None = None,
1056:            f"{', '.join(str(s) for s in TEST_SEASONS)} on its own, on at least {MIN_SEASON} paired "
1058:            "A pooled win does not count. The switch is decided on identical decided games only, paired game by game, "
1060:            "inputs were known before kickoff. That replay does not exist yet, so the paired "
1065:    if paired is not None:
1067:        block["pairedScores"] = {"main": "v1", "candidate": "v2", **report_json(paired)}
1104:    incumbent_v2 = incumbent_version(OUTPUT)
1117:    document["v2"] = version_two(schedule, games, result, incumbent_v2)

exec
/bin/bash -lc "python -B - <<'PY'
import json
for name in ['closing-lines','nfl-model','wind-forecast','price-history']:
 d=json.load(open('assets/'+name+'.json'))
 print(name,list(d))
 if 'games' in d:print(str(d['games'][-1])[:500])
 if 'v2' in d:print(d['v2']['adopted'],list(d['v2']))
PY
sed -n '575,632p' model/train.py; sed -n '180,201p;822,900p' tools/accuracy_scorecard.py; rg -n 'STADIUMS|Azteca|Banorte|Melbourne' model/weather.py; rg -n 'class GamePrediction' model/nfl_model.py -A14; sed -n '24,43p;276,299p' tools/wind_forecast.py; cat research/market-anchor/README.md | head -85; git status --porcelain" in /workspace/coach-devloop/repo
 succeeded in 0ms:
/bin/bash: line 1: python: command not found
            return qb
    found = known.get(starter_id)
    if found is not None:
        return LiveQb(
            found.player_id,
            starter_name or found.name,
            found.epa,
            found.dropbacks,
        )
    return LiveQb(starter_id, starter_name or starter_id, BACKUP_EPA, 0.0)


def _gated_features() -> dict:
    from production_features import publication_block

    return publication_block()


def _required_slate(schedule, forecasts, snaps, outs, live) -> dict:
    """Injury, rest, and weather for the next slate. A gap is marked unavailable."""
    from required_inputs import injury_weeks_in_file, rest_days, slate_from_parts, team_injury_points, travel_zones
    from weather import STADIUMS, open_roof
    from nfl_model_v2 import names_match

    frame = schedule[(schedule["game_type"] == "REG") & schedule["home_score"].isna()]
    if frame.empty:
        return slate_from_parts([])
    season = int(frame["season"].min())
    week = int(frame.loc[frame["season"] == season, "week"].min())
    slate = frame[(frame["season"] == season) & (frame["week"] == week)]
    last_played: dict[str, date] = {}
    played = schedule[schedule["home_score"].notna()]
    for row in played.itertuples(index=False):
        played_on = row.played_on if isinstance(row.played_on, date) else pd.Timestamp(row.gameday).date()
        for team in (canon_team(str(row.home_team)), canon_team(str(row.away_team))):
            previous = last_played.get(team)
            if previous is None or played_on > previous:
                last_played[team] = played_on
    weeks = injury_weeks_in_file(CACHE / f"injuries_{season}.csv")
    report_ready = weeks is not None and week in weeks
    snap_rows = [
        {
            "season": snap.season,
            "week": snap.week,
            "team": snap.team,
            "name": snap.name,
            "position": snap.position,
            "share": snap.snap_share,
        }
        for snap in snaps
    ]
    out_rows = [
        {
            "season": out.season,
            "week": out.week,
            "team": out.team,
            "name": out.name,
            "position": out.position,
    if days >= 10:
        return min(0.8, (days - 7) * 0.15)
    return 0.0


def travel_points(away_lon, game_lon):
    if away_lon is None or game_lon is None:
        return 0.0
    zones = (game_lon - away_lon) / 15.0
    if abs(zones) < 1.5:
        return 0.0
    return max(-1.0, min(1.0, 0.35 * zones))


def log_loss(probability, outcome):
    p = min(1.0 - 1e-6, max(1e-6, float(probability)))
    y = float(outcome)
    return -(y * math.log(p) + (1.0 - y) * math.log(1.0 - p))


def _round(value):
    if value is None:
        chance = sum(row['chance'] for row in pairs) / len(pairs)
        return {'line': None, 'chance': chance, 'source': 'books'}
    counts = {}
    for row in pairs:
        counts.setdefault(row['line'], []).append(row)
    best = max(counts, key=lambda line: (len(counts[line]), -abs(line)))
    chosen = counts[best]
    chance = sum(row['chance'] for row in chosen) / len(chosen)
    return {'line': best, 'chance': chance, 'source': 'books'}


def _margin_residual(bits, schedule, away, home, kickoff_day):
    home_rest = rest_points(_rest_days(schedule, home, kickoff_day))
    away_rest = rest_points(_rest_days(schedule, away, kickoff_day))
    travel = travel_points(bits['lon'].get(away), bits['lon'].get(home))
    # Quarterback and injuries stay zero: those snapshots were not saved.
    # Weather stays zero: no pre-kickoff forecast was saved for the total.
    parts = scale_and_cap(
        [0.0, 0.0, home_rest - away_rest, travel],
        bits['scales'],
        bits['marginCap'],
    )
    total_parts = scale_and_cap([0.0, 0.0, 0.0], bits['totalScales'], bits['totalCap'])
    return sum(parts), sum(total_parts)


def american_to_decimal(odds):
    value = _num(odds)
    if value is None or abs(value) < 100:
        return None
    return 1.0 + value / 100.0 if value > 0 else 1.0 + 100.0 / abs(value)


def official_markets(document, season):
    """No-vig closes from nflverse rows. A market with a missing price is left out.

    nflverse spread_line is the home margin the close expected, so the home
    line (the number added to the home margin) is its negative.
    """
    found = {}
    if season is None:
        return found
    for row in (document or {}).get('games') or []:
        try:
            if int(row['season']) != int(season):
                continue
            week = int(row['week'])
        except (KeyError, TypeError, ValueError):
            continue
        away = alias(row.get('away'))
        home = alias(row.get('home'))
        if away not in NAMES or home not in NAMES:
            continue
        markets = {}
        spread = _num(row.get('spreadLine'))
        chance = no_vig(
            american_to_decimal(row.get('homeSpreadOdds')),
            american_to_decimal(row.get('awaySpreadOdds')),
        )
        if spread is not None and chance is not None:
            markets['spreads'] = {'line': 0.0 - spread, 'chance': chance, 'source': CLOSE_NFLVERSE}
        total = _num(row.get('totalLine'))
        chance = no_vig(
            american_to_decimal(row.get('overOdds')),
            american_to_decimal(row.get('underOdds')),
        )
        if total is not None and chance is not None:
            markets['totals'] = {'line': total, 'chance': chance, 'source': CLOSE_NFLVERSE}
        chance = no_vig(
            american_to_decimal(row.get('homeMoneyline')),
            american_to_decimal(row.get('awayMoneyline')),
        )
        if chance is not None:
            markets['h2h'] = {'line': None, 'chance': chance, 'source': CLOSE_NFLVERSE}
        found[(int(season), week, away, home)] = {
            'home_score': _score(row.get('homeScore')),
            'away_score': _score(row.get('awayScore')),
            'markets': markets,
        }
33:STADIUMS: dict[str, tuple[float, float]] = {
43:    "Azteca Stadium": (19.3029, -99.1505),
76:    "Melbourne Cricket Ground": (-37.8200, 144.9834),
135:    if name in STADIUMS:
136:        return STADIUMS[name]
759:class GamePrediction:
760-    """One walk-forward forecast, kept so two versions can be paired game by game.
761-
762-    ``market`` is ``spread`` or ``total``. ``line`` is the home betting number
763-    for a spread (negative means the home team lays points) and the closing
764-    number for a total. ``probability`` is the home-cover or over chance.
765-    ``outcome`` is 1.0, 0.0, or None for a push.
766-    """
767-
768-    season: int
769-    week: int
770-    game_id: str
771-    market: str
772-    line: float
773-    outcome: float | None
from datetime import date, datetime, time as clock_time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'model'))
from weather import EASTERN, STADIUMS, open_roof  # noqa: E402

SCHEMA = 'coach-wind-forecast-v1'
FORECAST = 'https://previous-runs-api.open-meteo.com/v1/forecast'
FIELDS = {
    'wind': 'wind_speed_10m_previous_day1',
    'temp': 'temperature_2m_previous_day1',
    'rain': 'rain_previous_day1',
    'snow': 'snowfall_previous_day1',
    'precip': 'precipitation_previous_day1',
}
SHOWERS = 'showers_previous_day1'
WINDOW_HOURS = 4
MIN_TRAIN = 30
MIN_TEST = 30
USER_AGENT = 'Coach/1.0 (https://github.com/AddversitY/coach)'
    """One pregame request, saved as a receipt. Open-Meteo states no
    publication time, so fetchedAt is the only availability evidence."""
    query = urllib.parse.urlencode({
        'latitude': lat, 'longitude': lon, 'start_date': start, 'end_date': end,
        'hourly': ','.join([*FIELDS.values(), SHOWERS]), 'precipitation_unit': 'mm',
        'temperature_unit': 'fahrenheit', 'wind_speed_unit': 'mph', 'timezone': 'UTC',
    })
    request = urllib.request.Request(f'{FORECAST}?{query}', headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=40) as response:
        payload = json.loads(response.read().decode())
    payload['fetchedAt'] = datetime.now(timezone.utc).isoformat()
    # Keep the earlier receipt when nothing changed; append when a refresh
    # fills a gap so each replay sees what had arrived by its cutoff.
    path = _receipts(store, lat, lon) / f'{start}_{end}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    snapshots = _snapshots(path)
    if snapshots and all(snapshots[-1].get(key) == payload.get(key) for key in ('hourly', 'utc_offset_seconds')):
        payload = snapshots[-1]
    else:
        snapshots.append(payload)
        path.write_text(json.dumps(snapshots))
    time.sleep(0.25)
    return payload

# Market-anchored line (December 5, 2026)

A comparison, not a pick. Nothing here changes a served chance or a card.

## Question

Can Coach be more accurate than the market alone if it starts from the
market's no-vig chance and adds only a small, fitted piece of its own view?

## How it was tested

- **Seasons:** 2025 and 2026 (2026 through week 13). Every week is scored
  with weights fit on earlier weeks only, starting in 2022. That is the
  repo's gate math (`model/gate_math.py`): at least 120 earlier rows, ridge 1
  on a standardized input, at least 80 scored rows per season.
- **Pass rule:** Brier **and** log loss strictly lower than the anchor in
  **both** 2025 and 2026. We also ran the same fits on 2023 and 2024 as
  extra context. Those seasons do not count toward the rule.
- **Anchor:** the Pinnacle no-vig price at the last saved pre-kickoff
  snapshot, when one exists. That is only 18 games, in 2026 weeks 12 and 13.
  Every other game uses the nflverse consensus close.
- **Coach's Line v2:** the served line. It is the close plus capped nudges
  for QB, injuries, rest, travel and weather. The backtest reads observed
  weather. A second version swaps in the saved previous-day forecast
  (2024 to 2026), because that is what Coach actually has before kickoff.
- **Coach's Line v1:** team ratings only, with no market input.
- **Openers:** ESPN's public odds API (logged out, no key, free). ESPN BET
  posted true weekly openers from 2024 through 2025 week 12. ESPN's 2026
  provider is DraftKings. Its "open" moved 2 to 4.4 points a game, which
  looks like a look-ahead line, and ESPN gives no time stamp. So 2026
  open-time tests are **unavailable**. The DraftKings rows are kept apart and
  not counted. The ESPN data is cached locally and not committed.
- **Props:** the scorecard's priced props, 2026 weeks 2 and 3 (879 lines).
  The book side is the no-vig consensus of two books. 2025 two-sided prop
  closes are **unavailable**.

Re-run: `python research/market-anchor/fetch_espn_openers.py`, then
`python research/market-anchor/build_rows.py`, then
`python research/market-anchor/market_anchor.py`,
`python research/market-anchor/table.py results-table.md` and
`python research/market-anchor/registry_entry.py`. The full numbers are in
`results.json` and `results-table.md`.

## Results (Brier gain = anchor Brier minus method Brier; positive is better)

| Idea | Market | 2025 n | 2025 Brier gain | 2026 n | 2026 Brier gain | Both seasons? |
|---|---|---|---|---|---|---|
| Anchor + Coach v2 nudge, forecast weather | total | 272 | +0.00465 | 180 | +0.00224 | **yes** (2024: lost) |
| Anchor + Coach v2 nudge, observed weather | total | 272 | +0.00223 | 180 | +0.00013 | yes, barely |
| Served Coach total as is, forecast weather | total | 272 | +0.00381 | 180 | +0.00206 | yes |
| Anchor + travel_zones (already promoted) | moneyline / spread | 271 / 271 | +0.00006 / +0.00034 | 178 / 172 | +0.00034 / +0.00103 | yes (2023-24: mostly lost) |
| Anchor + injury points | moneyline / spread | 271 / 271 | +0.00032 / -0.00024 | 179 / 173 | +0.00116 / -0.00022 | no (spread loses) |
| Anchor + Coach v2 nudge | moneyline | 271 | -0.00023 | 179 | +0.00005 | no |
| Anchor + Coach v2 nudge | spread | 271 | -0.00081 | 173 | +0.00019 | no |
| Anchor + Coach v1 ratings | any | | loses 2025 everywhere | | | no |
| Anchor + forecast wind | total (open air) | 180 | -0.00111 | 122 | +0.00406 | no |
| Anchor + forecast rain | total (open air) | 180 | -0.00311 | 122 | +0.00051 | no |
| Anchor + rest days, or QB out | sides | | loses 2025 | | | no |
| All add-ons together | any | | loses 2025 | | | no |
| Ratings line vs weekly open (ESPN BET) | spread / total | 176 / 177 | -0.00147 / -0.00077 | unavailable | unavailable | no |
| Prop blend (consensus + projection) | props | unavailable | | 449 | -0.00063 | no |

For every winner, the 90% range of the Brier gain includes zero in both
seasons. These gains are small.

What the fits say:

- **Totals:** the fit keeps Coach's total nudge and makes it bigger. It is
  about 0.19 log-odds per point, while the served line moves about 0.12.
  This is the only Coach-specific piece that beat the market in both
  seasons. With forecast weather it is the biggest gain in this study: about
  0.0047 Brier in 2025 and 0.0022 in 2026, or 1.9% and 0.9% of the anchor's
  Brier. But it **lost in 2024** (-0.0031). Treat it as a candidate to log,
  not something to switch on.
- **Spreads and moneylines:** the fitted weight on Coach's margin nudge is
  about zero on the moneyline and negative on the spread, so the fit fades
  Coach. The market already prices QB, injury and rest news better than
  Coach's nudges do.
- **Pinnacle vs consensus:** only 18 games have both. Pinnacle Brier: 0.2313
  vs 0.2355 on the moneyline, 0.2542 vs 0.2475 on the spread, 0.2478 vs
  0.2475 on the total. That is too few games to choose between them.

## Timing (line movement)

- 2025, ESPN BET weekly openers (n=177): the spread moved from the open

exec
/bin/bash -lc "python3 -B - <<'PY'
import json
for name in ['closing-lines','nfl-model','wind-forecast','price-history']:
 d=json.load(open('assets/'+name+'.json'))
 print(name,list(d))
 if 'games' in d:print(str(d['games'][-1])[:500])
 if 'v2' in d:print(d['v2']['adopted'],list(d['v2']))
PY
cat model/production_features.py | head -170; sed -n '142,163p' lib/domain/coach_line_v2.dart; ls model/*pregame*; git rev-parse --short HEAD" in /workspace/coach-devloop/repo
 succeeded in 34ms:
closing-lines ['schema', 'license', 'licenseUrl', 'source', 'sourceUrl', 'sourceSha256', 'note', 'coverage', 'fallbackCloses', 'games']
{'season': 2026, 'week': 14, 'home': 'NE', 'away': 'MIN', 'homeScore': 9, 'awayScore': 10, 'spreadLine': -4.5, 'totalLine': 39.5, 'divisional': False, 'roof': 'outdoors', 'temp': None, 'wind': None, 'homeRest': 4.0, 'awayRest': 4.0, 'homeSpreadOdds': -103.0, 'awaySpreadOdds': -116.0, 'overOdds': -114.0, 'underOdds': -105.0, 'homeMoneyline': 195.0, 'awayMoneyline': -235.0}
nfl-model ['version', 'generatedAt', 'source', 'asOf', 'settings', 'projection', 'coverModel', 'totalModel', 'teams', 'backtest', 'v2']
True ['adopted', 'hasEdge', 'differsHelped', 'sigma', 'totalSigma', 'marginCap', 'totalCap', 'scales', 'coverCalibration', 'totalCalibration', 'weather', 'backtest', 'walkForward', 'teams', 'players', 'forecasts', 'gatedFeatures', 'requiredInputs']
wind-forecast ['schema', 'affectsServedNumber', 'adopted', 'shownAsPick', 'passesBothSeasons', 'reason', 'source', 'baseline', 'totals', 'passingYards', 'fieldGoals', 'fieldGoalsNote', 'coverage', 'notice']
price-history ['schema', 'updatedAt', 'retentionDays', 'notice', 'sources', 'observations', 'closes', 'cards', 'opens', 'moves', 'cadence', 'budget']
"""What the served model is allowed to load.

A feature moves Coach's Line only when the registry marks it promoted and
``SERVED_FEATURES`` names it. A feature may also carry a log-odds weight on
the closing chance when ``CLOSE_FEATURES`` names it. Anything else has weight
zero. The check in tools/feature_gate.py fails when those lists disagree
with the registry.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "research" / "feature-registry.json"

# Names that may add points to Coach's Line. Empty: the line's own residual
# was adopted earlier, and this gate's coefficients are not in those units.
SERVED_FEATURES: tuple[str, ...] = ()

# Names whose validated weight is a log-odds change on the closing chance.
# They are not added on top of Coach's Line. That stack was not the test.
CLOSE_FEATURES: tuple[str, ...] = ("travel_zones",)


def load_registry(path: Path | None = None) -> dict:
    chosen = Path(path) if path is not None else REGISTRY
    return json.loads(chosen.read_text(encoding="utf-8"))


def promoted_names(registry: dict) -> set[str]:
    features = registry.get("features") or {}
    return {name for name, row in features.items() if row.get("status") == "promoted"}


def margin_points(values: dict | None, registry: dict | None = None, served: tuple[str, ...] | None = None) -> float:
    """Points added to the margin. Unpromoted names add nothing."""
    if not values:
        return 0.0
    document = registry if registry is not None else load_registry()
    features = document.get("features") or {}
    allowed = set(SERVED_FEATURES if served is None else served)
    total = 0.0
    for name, raw in values.items():
        if name not in allowed or raw is None:
            continue
        row = features.get(name) or {}
        if row.get("status") != "promoted" or row.get("application") == "logit_on_close":
            continue
        beta = row.get("beta")
        center = row.get("trainMean")
        scale = row.get("trainSd")
        try:
            beta_value = float(beta)
            center_value = float(center)
            scale_value = float(scale)
            raw_value = float(raw)
        except (TypeError, ValueError):
            continue
        if scale_value == 0.0:
            continue
        total += beta_value * ((raw_value - center_value) / scale_value)
    return float(total)


def _logit(probability: float) -> float:
    clipped = min(1.0 - 1e-6, max(1e-6, float(probability)))
    return math.log(clipped / (1.0 - clipped))


def adjust_probability(probability, values: dict | None, registry: dict | None = None, served: tuple[str, ...] | None = None) -> float | None:
    """Closing chance plus promoted log-odds weights. Unpromoted names add nothing.

    This is the formula the gate scored. It is not added on top of Coach's Line.
    """
    if probability is None:
        return None
    try:
        base = float(probability)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(base):
        return None
    document = registry if registry is not None else load_registry()
    features = document.get("features") or {}
    allowed = set(CLOSE_FEATURES if served is None else served)
    shift = 0.0
    if values:
        for name, raw in values.items():
            if name not in allowed or raw is None:
                continue
            row = features.get(name) or {}
            if row.get("status") != "promoted" or row.get("application") != "logit_on_close":
                continue
            if row.get("stackedOnServedLine") is True:
                continue
            try:
                beta = float(row["beta"])
                center = float(row["trainMean"])
                scale = float(row["trainSd"])
                raw_value = float(raw)
            except (TypeError, ValueError, KeyError):
                continue
            if scale == 0.0 or not math.isfinite(raw_value):
                continue
            shift += beta * ((raw_value - center) / scale)
    linear = _logit(base) + shift
    if linear >= 0:
        chance = 1.0 / (1.0 + math.exp(-linear))
    else:
        exponential = math.exp(linear)
        chance = exponential / (1.0 + exponential)
    return float(chance)


def publication_block(path: Path | None = None) -> dict:
    """The note written next to a served model. It does not change the chance by itself."""
    document = load_registry(path)
    features = document.get("features") or {}
    promoted = promoted_names(document)
    loaded = [name for name in SERVED_FEATURES if name in promoted]
    close = [
        name
        for name in CLOSE_FEATURES
        if name in promoted
        and features.get(name, {}).get("application") == "logit_on_close"
        and features.get(name, {}).get("stackedOnServedLine") is not True
    ]
    if loaded:
        note = "Loaded on Coach's Line: " + ", ".join(loaded) + "."
    elif close:
        note = (
            "Coach's Line is unchanged. "
            + ", ".join(close)
            + " beat the closing chance, and that weight is a log-odds change on the close. "
            "It is not added on top of Coach's Line, because that stack was not the test."
        )
    else:
        note = "None are loaded, so these inputs do not move the chance."
    return {
        "loaded": loaded,
        "closeAdjustments": close,
        "servedChanceChanged": bool(loaded),
        "comparison": "A comparison, not a pick.",
        "registry": "research/feature-registry.json",
        "note": note,
    }


def assert_served(
    registry: dict,
    served: tuple[str, ...] | None = None,
    close: tuple[str, ...] | None = None,
) -> None:
    """Fail when production names a feature the registry has not promoted."""
    features = registry.get("features") or {}
    used = tuple(SERVED_FEATURES if served is None else served)
    close_used = tuple(CLOSE_FEATURES if close is None else close)
    promoted = promoted_names(registry)
    extra = sorted({name for name in (*used, *close_used) if name not in promoted})
    if extra:
        raise SystemExit(
            "Production uses features that are not promoted: " + ", ".join(extra)
        )
    missing = sorted(name for name in promoted if name not in used and name not in close_used)
    if missing:
        raise SystemExit(
            "Promoted features are not loaded by production: " + ", ".join(missing)
/// Log-odds change for a feature the gate scored against the closing chance.
///
/// `travel_zones` is the one name this list currently holds. The shift is
/// `beta * (value - mean) / scale`. It is not added on top of Coach's Line.
/// That line already has its own travel points, and the two were not tested together.
double closeFeatureLogit(
  String feature,
  double? value,
  double? beta,
  double? mean,
  double? scale,
) {
  const travelZones = 'travel_zones';
  if (feature != travelZones || value == null || beta == null || mean == null || scale == null) {
    return 0;
  }
  if (scale == 0) return 0;
  return beta * ((value - mean) / scale);
}

double shiftedProbability(double? marketProbability, double deltaPoints, double sigma) {
  if (sigma <= 0) throw ArgumentError('sigma must be positive.');
model/pregame_availability.py
model/test_pregame_availability.py
599b4f8

codex
I confirmed that the scorecard applies totals calibration even when all three adjustments are zero. I also found that the saved weather report contains summaries, and the paired scorer marks historical results as retrospective. I’ll separate the fallback test from the weather test so a gain from one can’t count as evidence for the other.
exec
/bin/bash -lc "sed -n '53,73p' model/required_inputs.py; sed -n '228,255p;446,500p' model/nfl_model_v2.py; sed -n '658,715p' tools/accuracy_scorecard.py; sed -n '184,203p' model/pregame_availability.py; head -6 research/market-anchor/game-rows.csv | cut -c1-300; rg -n '2026_01_SF_LA' research/market-anchor/game-rows.csv | cut -c1-360; git ls-files '*CONSENSUS.md' 'AGENTS.md'; ls -l AGENTS.md" in /workspace/coach-devloop/repo
 succeeded in 0ms:
    return bool(number <= 6)


def bye_week(days) -> bool | None:
    number = _finite(days)
    if number is None:
        return None
    return bool(number >= 13)


def travel_zones(game_longitude, away_home_longitude) -> float | None:
    """Time zones the away team crossed. Positive means the trip ran east."""
    game = _finite(game_longitude)
    home = _finite(away_home_longitude)
    if game is None or home is None:
        return None
    return (game - home) / 15.0


def rest_record(home_days, away_days, zones) -> dict:
    home = _side_rest(home_days)
def scale_and_cap(parts: Sequence[float], scales: Sequence[float], cap: float) -> list[float]:
    """Multiply each prior by its scale, then shrink the group so the sum stays inside the cap.

    The bars shown in the app are these returned values, so they add up to the
    residual on the line.
    """
    if len(parts) != len(scales):
        raise ValueError("Each nudge needs one scale")
    scaled = [float(part) * float(scale) for part, scale in zip(parts, scales)]
    total = sum(scaled)
    if abs(total) > cap and abs(total) > 1e-12:
        factor = cap / abs(total)
        scaled = [part * factor for part in scaled]
    return scaled


def shifted_probability(market_probability: float | None, delta_points: float, sigma: float) -> float:
    """Market chance, moved by a point residual. A zero residual leaves the market chance."""
    if sigma <= 0:
        raise ValueError("sigma must be positive")
    base = 0.5 if market_probability is None or not math.isfinite(market_probability) else market_probability
    base = min(0.98, max(0.02, base))
    shift = normal_cdf(delta_points / sigma) - 0.5
    return float(min(0.98, max(0.02, base + shift)))


def logit(probability: float) -> float:
    p = min(1.0 - 1e-6, max(1e-6, probability))
def margin_parts(game: V2Game) -> list[float]:
    return [game.qb_margin, game.injury_margin, game.rest_margin, game.travel_margin]


def total_parts(game: V2Game) -> list[float]:
    return [game.weather_total, game.injury_total, game.qb_total]


def project_margin(
    game: V2Game,
    scales: V2Scales,
    promoted: dict | None = None,
    registry: dict | None = None,
) -> float | None:
    """The closing number, plus version 2, plus a feature only when it was promoted."""
    if game.market_margin is None:
        return None
    nudges = scale_and_cap(margin_parts(game), scales.margin_vector(), MARGIN_CAP)
    extra = 0.0
    if promoted:
        from production_features import margin_points

        extra = margin_points(promoted, registry)
    return float(game.market_margin + sum(nudges) + extra)


def project_total(game: V2Game, scales: V2Scales) -> float | None:
    if game.market_total is None:
        return None
    nudges = scale_and_cap(total_parts(game), scales.total_vector(), TOTAL_CAP)
    return float(game.market_total + sum(nudges))


def _fit_scales(rows: Sequence[V2Game]) -> V2Scales:
    margin_rows = [row for row in rows if row.margin is not None and row.market_margin is not None]
    total_rows = [row for row in rows if row.total_points is not None and row.market_total is not None]
    margin = np.zeros(4, dtype=float)
    total = np.zeros(3, dtype=float)
    if len(margin_rows) >= 2:
        features = np.asarray([margin_parts(row) for row in margin_rows], dtype=float)
        target = np.asarray(
            [float(row.margin) - float(row.market_margin) for row in margin_rows],
            dtype=float,
        )
        margin = ridge_scales(features, target)
    if len(total_rows) >= 2:
        features = np.asarray([total_parts(row) for row in total_rows], dtype=float)
        target = np.asarray(
            [float(row.total_points) - float(row.market_total) for row in total_rows],
            dtype=float,
        )
        total = ridge_scales(features, target)
    return V2Scales.from_vectors(margin, total)


    block = ((model or {}).get('v2') or {}).get('walkForward')
    return isinstance(block, dict)


def _fold_bits(model):
    """Walk-forward weights, oldest first, as ``[(trainedThrough, bits)]``.

    Each entry is one fit from model/nfl_model_v2.walk_forward_v2. It saw
    only games up to and including ``trainedThrough``. An entry that cannot
    be read is skipped, never guessed.
    """
    base = _model_bits(model)
    if base is None:
        return []
    block = ((model or {}).get('v2') or {}).get('walkForward') or {}
    folds = []
    for entry in block.get('folds') or []:
        if not isinstance(entry, dict):
            continue
        through = _week_key(entry.get('trainedThrough'))
        scales = entry.get('scales') or {}
        cover = entry.get('coverCalibration') or {}
        total = entry.get('totalCalibration') or {}
        try:
            bits = dict(base)
            bits['scales'] = [float(scales[key]) for key in ('qb', 'injury', 'rest', 'travel')]
            bits['totalScales'] = [
                float(scales[key]) for key in ('weather', 'injuryTotal', 'qbTotal')
            ]
            bits['cover'] = (float(cover['intercept']), float(cover['slope']))
            bits['total'] = (float(total['intercept']), float(total['slope']))
        except (KeyError, TypeError, ValueError):
            continue
        numbers = bits['scales'] + bits['totalScales'] + list(bits['cover']) + list(bits['total'])
        if through is None or not all(math.isfinite(value) for value in numbers):
            continue
        bits['trainedThrough'] = through
        folds.append((through, bits))
    folds.sort(key=lambda item: item[0])
    return folds


def _bits_for_week(folds, season, week):
    """The newest fit that ended before this game's week, or None.

    Weeks sort as (season, week), so a fit trained through Week 12 can grade
    Week 13 and later, and never Week 12 itself.
    """
    chosen = None
    for through, bits in folds:
        if through < (int(season), int(week)):
            chosen = bits
        else:
            break
    return chosen


def _schedule_index(schedule):
        checked.append(replace(game, kickoff_conflict_until=conflict_until, latest_kickoff=latest))
    return checked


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
    last_game = {}
    previous_game = {}
    # A team plays at most once a week, so week order holds even without kickoff times.
    for game in sorted(fixtures, key=lambda game: (game.season, game.week)):
away,away_moneyline,away_score,away_spread_odds,bye_diff,cover_p,cover_y,game_id,gameday,gametime,home,home_moneyline,home_score,home_spread_odds,injury,over_odds,qb_anya,qb_epa,qb_out,qb_success,recv_target_share,recv_ypt,rest_days_diff,rush_success,season,short_week_diff,spread_line,total_line,tot
BUF,-117.0,31.0,-112.0,0.0,0.484993,0.0,2022_01_BUF_LA,2022-09-08,20:20,LAR,106.0,10.0,101.0,0.0,-111.0,,,,,,,0.0,,2022,0.0,-1.0,51.5,0.511462,0.0,,-101.0,1.391457,46.242324,0.471742,-1.865463,-1.0,51.5,0.509373,51.758584,0.471742,-1.865463,-1.0,51.5,0.509373,51.758584,,,,1,0.473778,0.0
NO,-228.0,27.0,-103.0,0.0,0.504647,1.0,2022_01_NO_ATL,2022-09-11,13:00,ATL,201.0,26.0,-107.0,0.0,-108.0,,,,,,,0.0,,2022,0.0,-6.0,43.5,0.50458,1.0,,-104.0,1.217981,45.870107,0.474721,-7.119153,-6.0,43.5,0.508277,43.941556,0.474721,-7.119153,-6.0,43.5,0.508277,43.941556,,,,1,0.323382,0.0
CLE,114.0,26.0,-112.0,0.0,0.483753,0.0,2022_01_CLE_CAR,2022-09-11,13:00,CAR,-125.0,24.0,102.0,0.0,100.0,,,,,,,0.0,,2022,0.0,2.5,42.5,0.485194,1.0,,-113.0,1.246548,45.902107,0.486859,3.647682,2.5,42.5,0.481938,42.578852,0.486859,3.647682,2.5,42.5,0.481938,42.578852,,,,1,0.543147,0.0
SF,-248.0,10.0,100.0,0.0,0.512702,1.0,2022_01_SF_CHI,2022-09-11,13:00,CHI,217.0,19.0,-111.0,0.0,-109.0,,,,,,,0.0,,2022,0.0,-6.5,38.0,0.506872,0.0,,-103.0,1.200346,45.988441,0.488222,-6.119748,-6.5,38.0,0.46611,36.772567,0.488222,-6.119748,-6.5,38.0,0.46611,36.772567,,,,1,0.306835,1.0
PIT,264.0,23.0,-119.0,0.0,0.470634,0.0,2022_01_PIT_CIN,2022-09-11,13:00,CIN,-308.0,20.0,107.0,0.0,-113.0,,,,,,,0.0,,2022,0.0,7.5,44.5,0.516052,0.0,,101.0,2.073721,46.023388,0.480409,8.232703,7.5,44.5,0.430994,41.626275,0.480409,8.232703,7.5,44.5,0.430994,41.626275,,,,1,0.73318,0.0
1090:SF,180.0,27.0,-105.0,0.0,0.510834,0.0,2026_01_SF_LA,2026-09-10,20:35,LAR,-218.0,7.0,-115.0,0.0,-115.0,-0.726689,-0.080971,0.0,-0.013383,0.039991,-0.714871,0.0,-0.002831,2026,0.0,3.5,47.5,0.510834,0.0,17.79688,-105.0,2.3485,46.052821,0.49583,4.016366,3.5,47.5,0.520075,48.046691,0.49583,4.016366,3.5,47.5,0.522286,48.065238,,,,1,0.657475,0.0
AGENTS.md
-rw-r--r-- 1 box box 449 Dec 12 05:31 AGENTS.md

exec
/bin/bash -lc "cat AGENTS.md; rg -n '("'^def |''^class |''^    def )'"' model/test_paired_scores.py | head -65; sed -n '57,100p' tools/feature_gate.py; git ls-files '*schedule*' | head -40; rg '"'^(class |def )'"' model/train.py | tail -35" in /workspace/coach-devloop/repo
 succeeded in 0ms:
# Agent notes

Start with [docs/HANDOFF_CURSOR.md](docs/HANDOFF_CURSOR.md) (newest, Nov 28):
what Coach is, how to run and test it, what has been measured against the
sportsbooks, and what is open. [docs/HANDOFF_CODEX.md](docs/HANDOFF_CODEX.md)
is the Nov 23 version.

Rules: free data only, NFL only, never commit secrets, never invent numbers,
and ship a model change only if it beats the current one (or the closing line)
in out-of-sample tests.
24:def _p(game_id, probability=0.5, *, season=2025, week=1, market="spread", line=-3.0, outcome=1.0):
36:def _season(season, weeks=10, per_week=10, seed=0, push_every=0):
56:class PairingTest(unittest.TestCase):
57:    def test_equal_counts_with_different_games_pair_only_the_shared_games(self):
71:    def test_same_id_in_another_week_or_market_is_not_the_same_forecast(self):
81:    def test_pushes_are_counted_and_never_scored(self):
93:    def test_invalid_rows_are_excluded_with_a_reason(self):
144:    def test_a_row_with_no_outcome_field_is_excluded_not_a_push(self):
168:    def test_fractional_week_is_refused_not_truncated(self):
178:    def test_broken_season_and_week_keys_are_excluded_without_crashing(self):
214:class MalformedInputTest(unittest.TestCase):
230:    def _clean(self):
239:    def test_each_case_is_excluded_from_the_sample_and_both_scores(self):
265:    def test_spread_sign_of_zero_is_normalized_and_exact_lines_pair(self):
275:class ExcludedCountTest(unittest.TestCase):
276:    def test_each_excluded_game_market_pair_counts_once(self):
325:class ScoreTest(unittest.TestCase):
326:    def test_identical_predictions_give_zero_differences(self):
339:    def test_season_scores_match_a_direct_calculation(self):
353:    def test_bootstrap_is_reproducible_and_seeded_per_season(self):
370:    def test_bootstrap_resamples_whole_weeks(self):
378:    def test_one_scored_week_reports_the_error_as_unavailable(self):
382:    def test_a_season_of_only_pushes_is_unavailable(self):
391:    def test_a_test_season_with_zero_overlap_is_reported_unavailable(self):
414:    def test_gate_reads_the_paired_blocks(self):
425:    def test_published_copy_is_strict_json_and_lists_only_test_seasons(self):
438:def _both_markets(season, seed, sharp=False):
447:class ReleaseEvidenceTest(unittest.TestCase):
448:    def setUp(self):
452:    def test_a_retrospective_report_cannot_pass(self):
474:    def test_both_markets_must_win_in_both_seasons(self):
484:    def test_a_missing_season_is_unavailable(self):
491:    def test_too_few_paired_games_is_unavailable_not_worse(self):
532:    def test_unmatched_games_that_reverse_the_aggregate_are_ignored(self):
562:def _shared_games():
602:class WalkForwardRecordsTest(unittest.TestCase):
603:    def test_both_versions_keep_every_forecast_and_pair_on_the_same_lines(self):
630:    def test_both_versions_record_every_total_with_its_pushes(self):
653:    def test_a_same_week_final_score_does_not_change_that_weeks_forecasts(self):
    ("qb_epa_prop", "passing_yards", "qb_epa"),
    ("qb_anya_prop", "passing_yards", "qb_anya"),
    ("qb_success_prop", "passing_yards", "qb_success"),
    ("rush_success_prop", "rushing_yards", "rush_success"),
    ("recv_ypt_prop", "receiving_yards", "recv_ypt"),
    ("recv_target_share_prop", "receiving_yards", "recv_target_share"),
)
# Price-comparison logs that are graded by closing-line value. Each one stays
# unpromoted until 200 scored comparisons beat the close with the low end of
# the 90% range above zero. A backtest is shown as evidence and never promotes.
SIGNAL_LOGS = {
    "prop-pricing": (
        ROOT / "assets" / "prop-pricing.json",
        ROOT / "research" / "prop-pricing" / "propline-backtest.json",
    ),
}
MARKETS = {
    "win": ("win_p", "win_y"),
    "cover": ("cover_p", "cover_y"),
    "total": ("total_p", "total_y"),
}


def check(path: Path | None = None) -> None:
    """Fail if production names a feature that is not promoted."""
    registry = load_registry(path)
    assert_served(registry)
    from nfl_model_v2 import margin_parts, total_parts
    import inspect

    source = inspect.getsource(margin_parts) + inspect.getsource(total_parts)
    features = registry.get("features") or {}
    for name, row in features.items():
        if name in source and row.get("status") != "promoted":
            raise SystemExit(f"{name} is in the production margin and is not promoted")
    dart = ROOT / "lib" / "domain" / "coach_line_v2.dart"
    text = dart.read_text(encoding="utf-8") if dart.exists() else ""
    from production_features import CLOSE_FEATURES, SERVED_FEATURES

    for name in (*SERVED_FEATURES, *CLOSE_FEATURES):
        if name not in text:
            raise SystemExit(f"{name} is served in Python and missing from the app line")
    for name, row in (registry.get("signals") or {}).items():
        if row.get("status") == "promoted" and decide_signal(row.get("scoredBets"), row.get("clvLow")) != "promoted":
lib/ui/schedule_browser.dart
test/schedule_browser_test.dart
def download(url: str, dest: Path, *, force: bool = False) -> bool:
def _number(value) -> float | None:
def load_schedule() -> pd.DataFrame:
def load_offense(seasons: list[int]) -> pd.DataFrame:
def load_outs(seasons: list[int]) -> pd.DataFrame:
def _rest(value) -> float:
def assemble(schedule: pd.DataFrame, offense: pd.DataFrame, outs: pd.DataFrame):
def _round(value: float, places: int = 6) -> float:
def _fit_json(fit) -> dict | None:
def _score_json(score) -> dict:
def upcoming_outs(schedule: pd.DataFrame, outs: pd.DataFrame) -> dict[str, float]:
def signal_flags(evidence: dict | None = None) -> dict:
def build_document(team_games, schedule_frame, outs, result, as_of: date) -> dict:
def validate(document: dict) -> None:
def _qb_json(qb: LiveQb | None) -> dict | None:
def _planned_qb(
def _gated_features() -> dict:
def _required_slate(schedule, forecasts, snaps, outs, live) -> dict:
def _qb_out(live, team: str, outs, season: int, week: int, names_match) -> float | None:
def version_two(schedule, games, v1, incumbent_v2: bool) -> dict:
def published_v2_adopted(path: Path = OUTPUT) -> bool | None:
def incumbent_version(path: Path = OUTPUT) -> bool:
def choose_version(v1, v2, incumbent_v2: bool) -> tuple[bool, dict, dict]:
def print_paired(report: dict, release: dict | None = None) -> None:
def _better_text(info: dict) -> str:
def _se_text(value) -> str:
def walk_forward_block(
def acquire_snaps(seasons: list[int], cache: Path = CACHE, fetch=download):
def write_document(document: dict, output: Path = OUTPUT) -> None:
def main() -> None:

exec
/bin/bash -lc "set -C
cat > CONSENSUS.md <<'EOF'
# Coach accuracy consensus

*A comparison, not a pick.* NFL regular season only. **All three experiments are OFF in live predictions.** Verified gains against main are **unavailable**. This is the test plan, with no change to forecasts, registry weights or published scores.

| Order | Experiment | Why spend the effort here |
| --- | --- | --- |
| 1 | Preserve the totals price when inputs are missing, then test forecast weather | A cheap fallback addresses a known scorecard problem. A single weather term tests the strongest lead in the [saved comparison](research/market-anchor/results-table.md) separately. |
| 2 | Correct travel geography and retest home cover | One bad international trip can change the conclusion. Correcting the inputs also tests whether the existing travel adjustment helps at all. |
| 3 | Remove the moneyline margin with the power method | Both prices already exist in [saved closes](assets/closing-lines.json). A deterministic test isolates how the book margin is divided between favorites and underdogs. |

Defer larger combinations. The [market study](research/market-anchor/README.md) found weak results when adding many features together. Comparable 2025 prop prices and prediction-market snapshots with verified timing are unavailable. An injury-only win model would depend on reports whose timing still needs checking.

## One comparison protocol for all three

1. **Freeze the baseline.** Record main's commit, input hashes, feature definitions and cutoff before scoring. At review, main is "'`599b4f8` and [the published model](assets/nfl-model.json) serves v2. Read `model/train.py::incumbent_version()` on each run. Use the actual incumbent for the output under test. The book alone is a diagnostic unless it is the incumbent. Keep frozen main isolated from candidate helpers and state.
2. **Build a verified replay.** Add `model/accuracy_replay.py::build_asof_rows()` and `walk_weeks()`. For each fixture use the last valid two-sided quote strictly before the scheduled kickoff known then. Use its timestamp as the prediction cutoff. Require the same source, sides, prices, line and cutoff for both versions. Accept inputs only when their availability time is at or before cutoff and strictly before kickoff. Reject ambiguous fixtures, conflicting times and missing price pairs. A historical close without proof of timing supports only a separate retrospective comparison. Never put it into an earlier forecast.
3. **Replay main faithfully.** Use a matching frozen pregame prediction or reproduce main with its original fitting and serving rules on verified inputs. For v2, feed as-of rows into `model/nfl_model_v2.py::walk_forward_v2()` and read `game_predictions`. Build those rows separately from the hindsight path in `assemble_v2()`. Filter `model/pregame_availability.py::build_pregame_availability()` inputs, including corroborations, **before** selecting the latest report. Extend `_time_rejection()` to enforce the quote cutoff. Use prior-week snaps and QB history only. Apply main'"'s documented missing-input behavior only for known absence. If historical main inputs or training provenance cannot be established, mark release evidence **unavailable**.
4. **Walk whole weeks.** Fit once per test week on completed games with "'`(season, week) < test_week` whose results were known before the first prediction in that week. Freeze all scales, weights, calibration and historical state for that week. Keep main'"'s existing training minimum. Score every eligible week of 2025 and 2026, including newly completed weeks. Save the last training week, training count, inputs and fallback reasons. Attach final outcomes only after both predictions are frozen. Changing same-week or later results must leave predictions unchanged.
5. **Compare identical games.** Add "'`accuracy_replay.py::compare_market()`. Verify quote identity first, then use the following calls with unrounded probabilities and the specified market. Keep the incumbent on the left. No pooling across seasons or markets.

   ```python
   import gate_math
   import paired_scores

   report = paired_scores.paired_report(main_rows, candidate_rows)
   candidate, main = paired_scores.gate_blocks(report, market)
   wins = gate_math.beats_main_each_season(candidate, main, seasons=(2025, 2026))
   ```

   Each season needs at least **80 paired decisions** and strictly lower **both Brier and log loss** than main. Ties fail. Missing or insufficient evidence stays **unavailable**. Exclude pushes from both scores. Report per-season counts, scores, candidate minus main differences, whole-week bootstrap standard errors, unmatched rows, duplicates, exclusions and fallback counts. Show 2023 and 2024 separately where feasible as sensitivity checks. Repeated review of 2025 and 2026 makes further tuning on them unreliable.
6. **Keep release separate.** [The paired scorer](model/paired_scores.py) deliberately returns retrospective evidence. Reuse its pairing and arithmetic. Leave `release_evidence()` and `train.choose_version()` unchanged. Add `accuracy_replay.py::verified_result()` to check both sides'"' training and prediction records and run the gate on verified pairs only. Never relabel an old report. A numeric win alone cannot authorize a switch. Keep candidate code out of default Python and Dart predictions, registry allowlists and asset exports. Require a verified pass for the exact market and version plus matching Python and Dart fixture tests before any opt-in.

## IDEA 1 — Keep the no-vig total when evidence is absent and test weather separately

**Implementation.** In "'`model/nfl_model_v2.py` add a research-only `over_probability_asof()`. Take the two-sided no-vig over probability `p` from `no_vig_probability(over_odds, under_odds)`. A missing price means unavailable. Test two fixed steps.

- **Fallback control.** If the sum of main'"'s usable, scaled and capped total adjustments is zero, return "'`p` exactly, before clipping or `apply_platt()`. Otherwise keep main'"'s over probability. Record missing inputs separately from measured zeros. Mirror the branch in a test of "'`tools/accuracy_scorecard.py::_margin_residual()` and `game_lines()`. That reconstruction zeros weather, injuries and QB adjustments, so improvement there measures only the calibration effect.
- **Weather candidate.** Add `model/build_features.py::forecast_total_asof()`. Call `tools/wind_forecast.py::load_forecasts(games, receipt_store(cache), fetch=False, cutoff_hours=...)` grouped by kickoff-to-cutoff lead. Use `previous_day1` wind, temperature and the complete four-hour forecast precipitation sum in `weather_total_points(wind, temp, precip, True)` to form one raw input `x`. Omit QB and injury terms. On earlier decided games with complete open-air forecasts, fit `gate_math.fit_offset(y, p, (x / sd).reshape(-1, 1), ridge=gate_math.RIDGE)` using the training standard deviation. Use no intercept, mean subtraction or final Platt fit. Predict `sigmoid(logit(p) + beta[0] * x / sd)`. Return `p` exactly for zero input, missing data, a dome or closed roof, fewer than `MIN_TRAIN` (120) usable rows, or invalid scale or fit.

**Walk-forward experiment.** Run the shared gate with `market="total"` for the fallback control versus main and for the weather candidate versus main. Score over the posted total. Keep indoor and fallback rows. Also compare weather against the fallback control and report how often weather actually changed a probability. Require improvement over that control before crediting weather. If forecasts never qualify, weather evidence is unavailable. Keep point projections unchanged. The eventual Dart probability branch belongs in `lib/domain/coach_line_v2.dart::projectVersion2()`.

**Leakage checks.** Audit every hourly `fetchedAt` selected by `kickoff_forecast()` and every retractable-roof `recordedAt` used by `replay_roof()`. Test a late receipt, incomplete precipitation and unknown roof. Never fill a gap with observations, eventual starters or postgame reports. [The old study builder](research/market-anchor/build_rows.py) retained archive weather on misses. Its forecast variant lost in 2024 and the reported uncertainty ranges included zero. [The wind report](assets/wind-forecast.json) contains summaries. No game-level forecast receipt directory is present in this checkout.

## IDEA 2 — Correct both teams'"' travel before retesting spread accuracy

**Implementation.** Add a candidate path in "'`model/required_inputs.py` with `wrapped_zones(site, base)` and `relative_travel(game, bases)`. Compute each team'"'s signed longitude change as "'`((site - base + 180) % 360 - 180) / 15`. Use away change minus home change, including at neutral sites. This measures longitude in 15-degree increments. It does not measure clock changes.

- In `model/build_features.py::_lookup()` and `tools/feature_gate.py::load_schedule()`, retain the scheduled stadium and neutral-site marker. Resolve sites from `model/weather.py::STADIUMS`. Verify the Estadio Banorte alias before mapping it to Azteca Stadium. Leave unresolved sites unavailable.
- Build dated team bases from confirmed earlier non-neutral home venues. Apply moves only from their known effective dates. Never update a base from a designated home game overseas or at a temporary site. Freeze bases before each week in the candidate paths of `assemble_v2()` and `tools/feature_gate.py::build_rows()/walk_games()`.
- In `model/nfl_model_v2.py` extract the existing threshold, multiplier and cap from `travel_margin_points()` into `points_from_zones()`. Replace only the candidate'"'s travel input with "'`points_from_zones(relative_travel(...))`. Missing geography contributes no travel adjustment and gets a reason. Refit v2 scales and cover calibration on the corrected earlier rows. Keep all other inputs and fitting rules fixed.

**Walk-forward experiment.** Gate home cover with `market="spread"` against unchanged main, using the home betting line `-market_margin`. Keep all international games. Show a no-travel refit and a leave-Melbourne-out score as diagnostics only. Separately rerun `tools/feature_gate.py::score_registry()` offline on corrected rows for cover and win with distinct earlier-week fits. Record whether the old registry result survives. A registry win against the market cannot pass the main gate. Never stack the registry'"'s win coefficient on v2 or change moneylines from this test.

**Leakage checks.** Test the date-line crossing in ["'`2026_01_SF_LA`](research/market-anchor/game-rows.csv), both teams at a neutral site, a subsequent domestic trip, relocation and missing coordinates. The saved away value of `17.79688` exceeds the wrapped range for one team. Check that a later venue edit cannot affect earlier weeks. In scorecard tests supply weekly bases and actual game longitude to `_margin_residual()` and `travel_points()` instead of reusing current team longitudes from `_fold_bits()`. Check parity with Dart `travelMarginPoints()` and `projectVersion2()`. Preserve the existing live path while testing.

## IDEA 3 — Test power de-vigging on moneylines alone

**Implementation.** Add `model/nfl_model_v2.py::power_home_probability(home_odds, away_odds)`. Validate both American prices and convert via `implied_probability()` to raw probabilities `h, a` strictly inside (0, 1). Solve `h**k + a**k = 1` for positive `k` by bisection, doubling the upper bound from one until bracketed. Return `h**k` for the home win. Reject malformed prices and non-finite results. No fitted parameters, travel, injuries, spread inputs or additional calibration.

In `tools/accuracy_scorecard.py::official_markets()` preserve the original price pair for replay before normalization. Extend `model/nfl_model.py::GamePrediction` and `model/paired_scores.py::invalid_reason()/_line()` to accept `line=None` only for `h2h`. Make the market list in `pair_predictions()` and `paired_report()` opt-in for `h2h`, preserving spread and total defaults. Verify both raw prices and their source before pairing.

**Walk-forward experiment.** Use the same weekly loop with `market="h2h"` and pass `markets=("h2h",)` to the extended scorer. Grade home wins and exclude tied games. Gate against the current `game_lines()` moneyline calculation, which applies `shifted_probability()` to the rest and travel residual with earlier-week weights. Also run the gate against proportional `no_vig_probability()` on the same rows. [CoachLine](lib/domain/coach_model.dart) has no separate home-win forecast. Require both comparisons to pass before proposing one. A scorecard check alone leaves the game card unchanged.

**Leakage checks.** Use the same two sides from one snapshot. Never recover the prices from rounded probabilities or select a book after seeing results. Reconstruct main'"'s longitude state as of each week. If only the latest state is available, main's release comparison is unavailable. Test reversed sides, equal prices, zero margin, one missing side, a late quote and a tied game. Keep the current book probability intact for display.

## Boundaries

Use saved files and free NFL data only. No live odds requests, signups, paid services, credentials, sportsbook logins, collector changes, deployments or pushes. Leave the Dec 14 opening-line and line-movement retest separate. No betting signal is proposed. That gate independently requires at least 200 scored bets that beat the close and a 90% closing-line-value interval with its lower bound above zero.
EOF" in /workspace/coach-devloop/repo
2026-12-12T19:59:11.453639Z ERROR codex_app_server::bespoke_event_handling: client approval request failed
 exited 1:
2026-12-12T19:59:11.457052Z ERROR codex_core::tools::router: error=exec_command failed: CreateProcess { message: "Rejected(\"approval request failed\")" }
exec
/bin/bash -lc 'git status --short; ls -ld .; test -e CONSENSUS.md && wc -l CONSENSUS.md' in /workspace/coach-devloop/repo
 exited 1 in 0ms:
drwxr-xr-x 17 box box 4096 Dec 12 05:45 .

codex
I’ve drafted the three experiments. The workspace is read-only, and the approval request to create `CONSENSUS.md` failed. I’ll check whether a scoped file addition is available. If the workspace still blocks it, I’ll provide the complete Markdown here.
apply patch
2026-12-12T20:00:16.808165Z ERROR codex_app_server::bespoke_event_handling: request failed with client error: JSONRPCErrorError { code: -32000, data: None, message: "file change approval is not supported in exec mode for thread `01a26bd4-7034-7221-bcfa-bdd23f268958`" }
2026-12-12T20:00:16.810542Z ERROR codex_core::tools::router: error=approval request failed
patch: declined
/workspace/coach-devloop/repo/CONSENSUS.md
exec
/bin/bash -lc 'git status --short; test ! -e CONSENSUS.md && echo '"'CONSENSUS.md absent'" in /workspace/coach-devloop/repo
 succeeded in 0ms:
CONSENSUS.md absent

ERROR: Reconnecting... 2/5
ERROR: Reconnecting... 3/5
codex
I selected the three experiments below. The workspace is read-only, and both approval requests to create `CONSENSUS.md` failed. The repository remains unchanged. Here is the complete proposed file content.

# CONSENSUS.md

## Coach accuracy consensus — December 12, 2026

*A comparison, not a pick.*

**All three candidates default OFF in live predictions.** Verified accuracy improvements against main are unavailable until the experiments below pass.

### Priority order

| Rank | Idea | Expected potential | Effort |
|---|---|---|---|
| 1 | Market-preserving totals calibration with verified forecast weather | Highest historical potential | Medium |
| 2 | Correct travel geography and retest spread accuracy | Corrects a confirmed defect | Low–medium |
| 3 | Power de-vigging for moneyline probabilities | Small, inexpensive improvement to test | Low–medium |

These rankings reflect the available evidence and implementation effort. Quantified improvements from leakage-free comparisons remain unavailable.

## Mandatory experiment protocol

Apply this protocol to every candidate.

### Baseline and replay

- Freeze main's commit, input files, feature definitions and prediction cutoff before running experiments.
- Read the incumbent using `model/train.py::incumbent_version()`. The current published model serves v2.
- Add `model/accuracy_replay.py` with `build_asof_rows()`, `walk_weeks()`, `compare_market()` and `verified_result()`.
- Use the last valid two-sided quote strictly before kickoff from a source selected in advance. Its receipt time establishes the prediction cutoff.
- Pair forecasts by season, week, game ID, market, exact line, prices, source, cutoff and outcome.
- Reproduce main using its original rules and verified pregame inputs. Preserve its existing training minimum.
- Historical closes without verified timing may support retrospective diagnostics only.

### Walk-forward gate

Train exclusively on completed games satisfying:

```python
(train_season, train_week) < (test_season, test_week)
```

Freeze coefficients, scales, calibration and historical state before predicting each week. Exclude pushes from both sides.

Use the existing unrounded paired scoring functions.

```python
import gate_math
import paired_scores

report = paired_scores.paired_report(
    main_rows,
    candidate_rows,
)

candidate, main = paired_scores.gate_blocks(
    report,
    market,
)

passes = gate_math.beats_main_each_season(
    candidate,
    main,
    seasons=(2025, 2026),
)
```

| Requirement | 2025 | 2026 |
|---|---|---|
| Paired scored games | ≥80 | ≥80 |
| Candidate Brier | Strictly lower | Strictly lower |
| Candidate log loss | Strictly lower | Strictly lower |

Every requirement must pass. Ties fail. Missing or insufficient evidence remains unavailable.

Report sample sizes, both scores, paired differences, week-bootstrap standard errors, exclusions, unmatched games and fallback counts. Include 2023 and 2024 sensitivity results wherever available.

### Release safeguards

`model/paired_scores.py::release_evidence()` currently marks historical comparisons as retrospective. Preserve that safeguard.

The new `verified_result()` must validate pregame provenance for both sides before accepting gate results.

Keep candidate code disabled in Python and Dart, outside production allowlists and published assets, until its exact implementation passes the verified gate.

---

## IDEA 1 — Market-preserving totals calibration with verified forecast weather

### Why this ranks first

This combines Opus's totals research, Astra's missing-input correction and Gemini's narrow logistic-offset design.

The [December 5 market-anchor study](research/market-anchor/results-table.md) reported the following retrospective results.

| Season | Served v2 Brier | Forecast challenger Brier | Served log loss | Challenger log loss |
|---|---:|---:|---:|---:|
| 2025 | 0.24834 | 0.24576 | 0.68996 | 0.68521 |
| 2026 | 0.24954 | 0.24789 | 0.69215 | 0.68894 |

The study retained archived weather on missing forecasts, contained unresolved player-input timing, lost in 2024 and reported uncertainty intervals spanning zero.

The historical gain therefore needs an independent replay.

### Implementation specification

**`model/nfl_model_v2.py`**

Add research-only `over_probability_asof()`.

Obtain `p` using the existing `no_vig_probability(over_odds, under_odds)`.

Implement two separately scored variants.

**Variant A — Zero-adjustment fallback**

When all usable totals adjustments sum to zero, return `p` exactly before applying `shifted_probability()` or `apply_platt()`.

Otherwise preserve main's existing probability.

Track unavailable inputs separately from genuine zero adjustments.

**Variant B — Forecast-weather offset**

Use one combined weather feature.

```python
x = weather_total_points(
    wind_mph,
    temp_f,
    precip_mm,
    True,
)
```

Fit a single coefficient using `model/gate_math.py::fit_offset()`.

```python
sd = np.std(train_x)

beta = gate_math.fit_offset(
    train_y,
    train_market_probability,
    (train_x / sd).reshape(-1, 1),
    ridge=gate_math.RIDGE,
)

probability = gate_math.sigmoid(
    gate_math.logit(p) + beta[0] * x / sd
)
```

- Keep the market log-odds coefficient fixed at one.
- Use training-only standard deviation without mean subtraction.
- Omit the intercept and subsequent Platt calibration.
- Omit QB and injury adjustments from this initial candidate.
- Return `p` exactly for missing weather, zero input, indoor games, unknown roofs, invalid fits or fewer than `MIN_TRAIN` eligible training rows.
- A missing two-sided market price remains unavailable.

**`model/build_features.py`**

Add `forecast_total_asof()` using:

- `tools/wind_forecast.py::load_forecasts()`
- `receipt_store()`
- `kickoff_forecast()`
- `replay_roof()`

Use `fetch=False` and calculate `cutoff_hours` from the prediction cutoff.

Require previous-day forecast wind, temperature and complete four-hour precipitation accumulation.

**Serving and scorecard parity**

Prepare disabled candidate branches in:

- `tools/accuracy_scorecard.py::_margin_residual()`
- `tools/accuracy_scorecard.py::game_lines()`
- `lib/domain/coach_line_v2.dart::projectVersion2()`

Keep projected point totals unchanged during this probability experiment.

### Walk-forward experiment

Run three paired comparisons using `market="total"`.

1. Variant A against main.
2. Variant B against main.
3. Variant B against Variant A.

Each candidate must independently pass the mandatory gate against main. Require the incremental comparison before attributing an improvement to weather.

Include fallback and indoor games in the primary sample. Report weather-adjusted games separately.

If Variant A passes while Variant B fails, only the fallback qualifies for consideration.

### Leakage checks

- Verify every forecast receipt's `fetchedAt` against the prediction cutoff.
- Verify retractable-roof `recordedAt` timestamps.
- Reject incomplete precipitation windows.
- Never substitute archived observations or subsequently retrieved forecasts.
- Never use eventual starting quarterbacks or game-day participation.
- Apply identical weather availability rules to training and testing.
- Confirm that changing future weather receipts cannot change historical predictions.

`assets/wind-forecast.json` contains aggregate results. Game-level receipt history is absent from this checkout. Weather release evidence remains unavailable until sufficient verified receipts exist.

---

## IDEA 2 — Correct travel geography and retest spread accuracy

### Why this ranks second

The previously promoted travel feature contains two confirmed defects.

- Longitude subtraction fails across the International Date Line.
- Neutral-site games can overwrite a team's normal home location.

The saved Melbourne game `2026_01_SF_LA` has a travel value of `17.79688` zones. The supplied sensitivity analysis found that correcting this game alone reversed the apparent 2026 improvement.

The existing travel promotion must therefore be reassessed.

### Implementation specification

**`model/required_inputs.py`**

Add `wrapped_zones()` and `relative_travel()` alongside `travel_zones()`.

```python
def wrapped_zones(site, base):
    if site is None or base is None:
        return None
    return ((site - base + 180) % 360 - 180) / 15
```

Calculate the signed trip for each team.

```python
away_trip = wrapped_zones(game_lon, away_base)
home_trip = wrapped_zones(game_lon, home_base)

relative_travel = away_trip - home_trip
```

Return unavailable when required coordinates are missing.

**`model/build_features.py` and `tools/feature_gate.py`**

Update candidate paths through:

- `_lookup()`
- `load_schedule()`
- `build_rows()`
- `walk_games()`

Retain scheduled venue and neutral-site status.

Maintain dated team home locations using confirmed earlier non-neutral home venues. Apply relocations only from their known effective dates.

Never replace a team's home location following a temporary international appearance.

**`model/weather.py`**

Use `STADIUMS` for scheduled venues. Verify the Estadio Banorte alias before mapping it to Azteca Stadium.

**`model/nfl_model_v2.py`**

Extract the existing threshold, multiplier and cap from `travel_margin_points()` into `points_from_zones()`.

Replace only the candidate's travel input in `assemble_v2()` with the corrected relative travel calculation.

Refit existing v2 scales and cover calibration on corrected earlier weeks. Keep other fitting rules unchanged.

**Other affected paths**

- `tools/accuracy_scorecard.py::_fold_bits()`
- `tools/accuracy_scorecard.py::_margin_residual()`
- `tools/accuracy_scorecard.py::travel_points()`
- `lib/domain/coach_line_v2.dart::travelMarginPoints()`
- `lib/domain/coach_line_v2.dart::projectVersion2()`

Ensure each replay uses historical home locations and the actual scheduled game venue.

### Walk-forward experiment

Primary comparison using `market="spread"`:

- Main with its unchanged travel calculation.
- Candidate with corrected travel geography.

Use the home betting line `-market_margin`.

Include every eligible international game.

Additional diagnostics:

- Refit with travel removed entirely.
- Report results excluding Melbourne to assess dependence on one game.
- Rerun `tools/feature_gate.py::score_registry()` offline using corrected travel rows for cover and win separately.

A registry improvement against the closing probability cannot authorize a change to the served model.

Never stack the existing registry coefficient on v2. If corrected travel fails, record the failed replication and keep the candidate disabled.

### Leakage checks

- Freeze home-location state before each week.
- Never infer historical bases from the final published team map.
- Verify date-line wrapping using Melbourne.
- Test both teams' travel at neutral venues.
- Test subsequent domestic games after international appearances.
- Test relocations and missing stadium coordinates.
- Confirm future venue changes cannot alter earlier predictions.
- Verify identical calculations in Python and Dart.

---

## IDEA 3 — Power de-vigging for moneyline probabilities

### Why this ranks third

The moneyline market offers a low-cost experiment that requires no additional football statistics, injury reports or external market feeds.

The current scorecard shifts market probabilities using rest and travel. The game card has no separate Coach home-win forecast.

Testing a different method of removing the sportsbook margin establishes whether a better starting probability is available before adding more features.

### Implementation specification

**`model/nfl_model_v2.py`**

Add `power_home_probability(home_odds, away_odds)`.

Use the existing `implied_probability()` to calculate raw probabilities `h` and `a`.

Find the positive exponent `k` satisfying:

```text
h^k + a^k = 1
```

Return:

```text
P(home win) = h^k
P(away win) = a^k
```

Use deterministic bisection, expanding the upper bound until the solution is bracketed.

Reject malformed odds, missing sides and non-finite probabilities.

Exclude travel, injuries, spread-implied probabilities, fitted coefficients and additional calibration from this experiment.

**`tools/accuracy_scorecard.py`**

Preserve both original moneyline prices through `official_markets()` before proportional normalization.

Use the saved `homeMoneyline` and `awayMoneyline` fields in `assets/closing-lines.json` for retrospective testing.

**`model/nfl_model.py` and `model/paired_scores.py`**

Extend:

- `GamePrediction`
- `invalid_reason()`
- `_line()`
- `_index()`
- `pair_predictions()`
- `paired_report()`

Support `market="h2h"` and permit `line=None` only for moneylines.

Provide an optional market list while retaining the existing spread and total defaults.

Verify both original prices and their source before pairing.

### Walk-forward experiment

Use the same weekly replay and mandatory gate with `market="h2h"`.

Grade home wins and exclude tied games.

Run two comparisons:

1. Power probability against main's existing `game_lines()` moneyline forecast.
2. Power probability against proportional `no_vig_probability()` on identical games.

Require both comparisons to pass before introducing a separate Coach home-win probability into `lib/domain/coach_model.dart`.

Keep the displayed sportsbook probability intact.

### Leakage checks

- Use both prices from one pregame snapshot.
- Never combine opposite sides recorded at different times.
- Never reconstruct original prices from rounded probabilities.
- Rebuild main's travel state using earlier weeks.
- Never select a sportsbook based on subsequent results.
- Test reversed home and away prices, equal prices, zero margin, missing sides, late quotes and tied games.
- Treat unverified historical price timing as retrospective evidence only.

---

## Deferred ideas

| Idea | Reason |
|---|---|
| Moneyline injuries | Historical results need timestamp-verified replication. |
| Spread-implied moneyline probabilities | Establish the simpler moneyline baseline first. |
| Kalshi and Polymarket blending | Comparable 2025 coverage remains unverified. |
| Market-specific prop weights | Verified 2025 paired prop coverage is unavailable. |
| Discrete margin distributions | Greater implementation effort with uncertain incremental value. |
| Broad multifeature residual models | Previous combined-feature experiments performed poorly. |

## Standing safeguards

- NFL only. Free data only.
- No live odds calls, paid services, signups or sportsbook logins.
- No credentials or secrets in repository files.
- No future information in training or predictions.
- No changes to the home collector.
- No deployments or git pushes.
- Leave the December 14 opening-line and line-movement retest untouched.
- Betting-signal promotion independently requires at least 200 scored bets beating the close, with the lower bound of the 90% closing-line-value interval above zero.

**Current decision: all three ideas remain research candidates. No production model or betting signal is promoted.**

*A comparison, not a pick.*
tokens used
180,595
I selected the three experiments below. The workspace is read-only, and both approval requests to create `CONSENSUS.md` failed. The repository remains unchanged. Here is the complete proposed file content.

# CONSENSUS.md

## Coach accuracy consensus — December 12, 2026

*A comparison, not a pick.*

**All three candidates default OFF in live predictions.** Verified accuracy improvements against main are unavailable until the experiments below pass.

### Priority order

| Rank | Idea | Expected potential | Effort |
|---|---|---|---|
| 1 | Market-preserving totals calibration with verified forecast weather | Highest historical potential | Medium |
| 2 | Correct travel geography and retest spread accuracy | Corrects a confirmed defect | Low–medium |
| 3 | Power de-vigging for moneyline probabilities | Small, inexpensive improvement to test | Low–medium |

These rankings reflect the available evidence and implementation effort. Quantified improvements from leakage-free comparisons remain unavailable.

## Mandatory experiment protocol

Apply this protocol to every candidate.

### Baseline and replay

- Freeze main's commit, input files, feature definitions and prediction cutoff before running experiments.
- Read the incumbent using `model/train.py::incumbent_version()`. The current published model serves v2.
- Add `model/accuracy_replay.py` with `build_asof_rows()`, `walk_weeks()`, `compare_market()` and `verified_result()`.
- Use the last valid two-sided quote strictly before kickoff from a source selected in advance. Its receipt time establishes the prediction cutoff.
- Pair forecasts by season, week, game ID, market, exact line, prices, source, cutoff and outcome.
- Reproduce main using its original rules and verified pregame inputs. Preserve its existing training minimum.
- Historical closes without verified timing may support retrospective diagnostics only.

### Walk-forward gate

Train exclusively on completed games satisfying:

```python
(train_season, train_week) < (test_season, test_week)
```

Freeze coefficients, scales, calibration and historical state before predicting each week. Exclude pushes from both sides.

Use the existing unrounded paired scoring functions.

```python
import gate_math
import paired_scores

report = paired_scores.paired_report(
    main_rows,
    candidate_rows,
)

candidate, main = paired_scores.gate_blocks(
    report,
    market,
)

passes = gate_math.beats_main_each_season(
    candidate,
    main,
    seasons=(2025, 2026),
)
```

| Requirement | 2025 | 2026 |
|---|---|---|
| Paired scored games | ≥80 | ≥80 |
| Candidate Brier | Strictly lower | Strictly lower |
| Candidate log loss | Strictly lower | Strictly lower |

Every requirement must pass. Ties fail. Missing or insufficient evidence remains unavailable.

Report sample sizes, both scores, paired differences, week-bootstrap standard errors, exclusions, unmatched games and fallback counts. Include 2023 and 2024 sensitivity results wherever available.

### Release safeguards

`model/paired_scores.py::release_evidence()` currently marks historical comparisons as retrospective. Preserve that safeguard.

The new `verified_result()` must validate pregame provenance for both sides before accepting gate results.

Keep candidate code disabled in Python and Dart, outside production allowlists and published assets, until its exact implementation passes the verified gate.

---

## IDEA 1 — Market-preserving totals calibration with verified forecast weather

### Why this ranks first

This combines Opus's totals research, Astra's missing-input correction and Gemini's narrow logistic-offset design.

The [December 5 market-anchor study](research/market-anchor/results-table.md) reported the following retrospective results.

| Season | Served v2 Brier | Forecast challenger Brier | Served log loss | Challenger log loss |
|---|---:|---:|---:|---:|
| 2025 | 0.24834 | 0.24576 | 0.68996 | 0.68521 |
| 2026 | 0.24954 | 0.24789 | 0.69215 | 0.68894 |

The study retained archived weather on missing forecasts, contained unresolved player-input timing, lost in 2024 and reported uncertainty intervals spanning zero.

The historical gain therefore needs an independent replay.

### Implementation specification

**`model/nfl_model_v2.py`**

Add research-only `over_probability_asof()`.

Obtain `p` using the existing `no_vig_probability(over_odds, under_odds)`.

Implement two separately scored variants.

**Variant A — Zero-adjustment fallback**

When all usable totals adjustments sum to zero, return `p` exactly before applying `shifted_probability()` or `apply_platt()`.

Otherwise preserve main's existing probability.

Track unavailable inputs separately from genuine zero adjustments.

**Variant B — Forecast-weather offset**

Use one combined weather feature.

```python
x = weather_total_points(
    wind_mph,
    temp_f,
    precip_mm,
    True,
)
```

Fit a single coefficient using `model/gate_math.py::fit_offset()`.

```python
sd = np.std(train_x)

beta = gate_math.fit_offset(
    train_y,
    train_market_probability,
    (train_x / sd).reshape(-1, 1),
    ridge=gate_math.RIDGE,
)

probability = gate_math.sigmoid(
    gate_math.logit(p) + beta[0] * x / sd
)
```

- Keep the market log-odds coefficient fixed at one.
- Use training-only standard deviation without mean subtraction.
- Omit the intercept and subsequent Platt calibration.
- Omit QB and injury adjustments from this initial candidate.
- Return `p` exactly for missing weather, zero input, indoor games, unknown roofs, invalid fits or fewer than `MIN_TRAIN` eligible training rows.
- A missing two-sided market price remains unavailable.

**`model/build_features.py`**

Add `forecast_total_asof()` using:

- `tools/wind_forecast.py::load_forecasts()`
- `receipt_store()`
- `kickoff_forecast()`
- `replay_roof()`

Use `fetch=False` and calculate `cutoff_hours` from the prediction cutoff.

Require previous-day forecast wind, temperature and complete four-hour precipitation accumulation.

**Serving and scorecard parity**

Prepare disabled candidate branches in:

- `tools/accuracy_scorecard.py::_margin_residual()`
- `tools/accuracy_scorecard.py::game_lines()`
- `lib/domain/coach_line_v2.dart::projectVersion2()`

Keep projected point totals unchanged during this probability experiment.

### Walk-forward experiment

Run three paired comparisons using `market="total"`.

1. Variant A against main.
2. Variant B against main.
3. Variant B against Variant A.

Each candidate must independently pass the mandatory gate against main. Require the incremental comparison before attributing an improvement to weather.

Include fallback and indoor games in the primary sample. Report weather-adjusted games separately.

If Variant A passes while Variant B fails, only the fallback qualifies for consideration.

### Leakage checks

- Verify every forecast receipt's `fetchedAt` against the prediction cutoff.
- Verify retractable-roof `recordedAt` timestamps.
- Reject incomplete precipitation windows.
- Never substitute archived observations or subsequently retrieved forecasts.
- Never use eventual starting quarterbacks or game-day participation.
- Apply identical weather availability rules to training and testing.
- Confirm that changing future weather receipts cannot change historical predictions.

`assets/wind-forecast.json` contains aggregate results. Game-level receipt history is absent from this checkout. Weather release evidence remains unavailable until sufficient verified receipts exist.

---

## IDEA 2 — Correct travel geography and retest spread accuracy

### Why this ranks second

The previously promoted travel feature contains two confirmed defects.

- Longitude subtraction fails across the International Date Line.
- Neutral-site games can overwrite a team's normal home location.

The saved Melbourne game `2026_01_SF_LA` has a travel value of `17.79688` zones. The supplied sensitivity analysis found that correcting this game alone reversed the apparent 2026 improvement.

The existing travel promotion must therefore be reassessed.

### Implementation specification

**`model/required_inputs.py`**

Add `wrapped_zones()` and `relative_travel()` alongside `travel_zones()`.

```python
def wrapped_zones(site, base):
    if site is None or base is None:
        return None
    return ((site - base + 180) % 360 - 180) / 15
```

Calculate the signed trip for each team.

```python
away_trip = wrapped_zones(game_lon, away_base)
home_trip = wrapped_zones(game_lon, home_base)

relative_travel = away_trip - home_trip
```

Return unavailable when required coordinates are missing.

**`model/build_features.py` and `tools/feature_gate.py`**

Update candidate paths through:

- `_lookup()`
- `load_schedule()`
- `build_rows()`
- `walk_games()`

Retain scheduled venue and neutral-site status.

Maintain dated team home locations using confirmed earlier non-neutral home venues. Apply relocations only from their known effective dates.

Never replace a team's home location following a temporary international appearance.

**`model/weather.py`**

Use `STADIUMS` for scheduled venues. Verify the Estadio Banorte alias before mapping it to Azteca Stadium.

**`model/nfl_model_v2.py`**

Extract the existing threshold, multiplier and cap from `travel_margin_points()` into `points_from_zones()`.

Replace only the candidate's travel input in `assemble_v2()` with the corrected relative travel calculation.

Refit existing v2 scales and cover calibration on corrected earlier weeks. Keep other fitting rules unchanged.

**Other affected paths**

- `tools/accuracy_scorecard.py::_fold_bits()`
- `tools/accuracy_scorecard.py::_margin_residual()`
- `tools/accuracy_scorecard.py::travel_points()`
- `lib/domain/coach_line_v2.dart::travelMarginPoints()`
- `lib/domain/coach_line_v2.dart::projectVersion2()`

Ensure each replay uses historical home locations and the actual scheduled game venue.

### Walk-forward experiment

Primary comparison using `market="spread"`:

- Main with its unchanged travel calculation.
- Candidate with corrected travel geography.

Use the home betting line `-market_margin`.

Include every eligible international game.

Additional diagnostics:

- Refit with travel removed entirely.
- Report results excluding Melbourne to assess dependence on one game.
- Rerun `tools/feature_gate.py::score_registry()` offline using corrected travel rows for cover and win separately.

A registry improvement against the closing probability cannot authorize a change to the served model.

Never stack the existing registry coefficient on v2. If corrected travel fails, record the failed replication and keep the candidate disabled.

### Leakage checks

- Freeze home-location state before each week.
- Never infer historical bases from the final published team map.
- Verify date-line wrapping using Melbourne.
- Test both teams' travel at neutral venues.
- Test subsequent domestic games after international appearances.
- Test relocations and missing stadium coordinates.
- Confirm future venue changes cannot alter earlier predictions.
- Verify identical calculations in Python and Dart.

---

## IDEA 3 — Power de-vigging for moneyline probabilities

### Why this ranks third

The moneyline market offers a low-cost experiment that requires no additional football statistics, injury reports or external market feeds.

The current scorecard shifts market probabilities using rest and travel. The game card has no separate Coach home-win forecast.

Testing a different method of removing the sportsbook margin establishes whether a better starting probability is available before adding more features.

### Implementation specification

**`model/nfl_model_v2.py`**

Add `power_home_probability(home_odds, away_odds)`.

Use the existing `implied_probability()` to calculate raw probabilities `h` and `a`.

Find the positive exponent `k` satisfying:

```text
h^k + a^k = 1
```

Return:

```text
P(home win) = h^k
P(away win) = a^k
```

Use deterministic bisection, expanding the upper bound until the solution is bracketed.

Reject malformed odds, missing sides and non-finite probabilities.

Exclude travel, injuries, spread-implied probabilities, fitted coefficients and additional calibration from this experiment.

**`tools/accuracy_scorecard.py`**

Preserve both original moneyline prices through `official_markets()` before proportional normalization.

Use the saved `homeMoneyline` and `awayMoneyline` fields in `assets/closing-lines.json` for retrospective testing.

**`model/nfl_model.py` and `model/paired_scores.py`**

Extend:

- `GamePrediction`
- `invalid_reason()`
- `_line()`
- `_index()`
- `pair_predictions()`
- `paired_report()`

Support `market="h2h"` and permit `line=None` only for moneylines.

Provide an optional market list while retaining the existing spread and total defaults.

Verify both original prices and their source before pairing.

### Walk-forward experiment

Use the same weekly replay and mandatory gate with `market="h2h"`.

Grade home wins and exclude tied games.

Run two comparisons:

1. Power probability against main's existing `game_lines()` moneyline forecast.
2. Power probability against proportional `no_vig_probability()` on identical games.

Require both comparisons to pass before introducing a separate Coach home-win probability into `lib/domain/coach_model.dart`.

Keep the displayed sportsbook probability intact.

### Leakage checks

- Use both prices from one pregame snapshot.
- Never combine opposite sides recorded at different times.
- Never reconstruct original prices from rounded probabilities.
- Rebuild main's travel state using earlier weeks.
- Never select a sportsbook based on subsequent results.
- Test reversed home and away prices, equal prices, zero margin, missing sides, late quotes and tied games.
- Treat unverified historical price timing as retrospective evidence only.

---

## Deferred ideas

| Idea | Reason |
|---|---|
| Moneyline injuries | Historical results need timestamp-verified replication. |
| Spread-implied moneyline probabilities | Establish the simpler moneyline baseline first. |
| Kalshi and Polymarket blending | Comparable 2025 coverage remains unverified. |
| Market-specific prop weights | Verified 2025 paired prop coverage is unavailable. |
| Discrete margin distributions | Greater implementation effort with uncertain incremental value. |
| Broad multifeature residual models | Previous combined-feature experiments performed poorly. |

## Standing safeguards

- NFL only. Free data only.
- No live odds calls, paid services, signups or sportsbook logins.
- No credentials or secrets in repository files.
- No future information in training or predictions.
- No changes to the home collector.
- No deployments or git pushes.
- Leave the December 14 opening-line and line-movement retest untouched.
- Betting-signal promotion independently requires at least 200 scored bets beating the close, with the lower bound of the 90% closing-line-value interval above zero.

**Current decision: all three ideas remain research candidates. No production model or betting signal is promoted.**

*A comparison, not a pick.*
