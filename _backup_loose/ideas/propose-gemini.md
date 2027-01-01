### Current Baseline (from repo files)

- **Walk-forward spreads (`v2` vs `v1`)** in [assets/nfl-model.json](file:///workspace/coach-devloop/repo/assets/nfl-model.json):
  - **2025** (`n=271`): `v2` Brier `0.249954` / log loss `0.693055` (vs `v1` `0.251254` / `0.695675`).
  - **2026** (`n=187`): `v2` Brier `0.249547` / log loss `0.692241` (vs `v1` `0.250314` / `0.693833`).
- **2026 out-of-sample scorecard** in [assets/accuracy-scorecard.json](file:///workspace/coach-devloop/repo/assets/accuracy-scorecard.json) (Coach vs closing no-vig book):
  - **Spreads** (`n=187`): Coach `0.249436` / `0.692020` vs Book `0.249408` / `0.691963` (essentially tied, slightly behind).
  - **Totals** (`n=194`): Coach `0.251031` / `0.695212` vs Book `0.250170` / `0.693488` (**+0.00086 Brier / +0.00172 log loss worse**).
  - **Moneylines (`h2h`)** (`n=193`): Coach `0.211755` / `0.612220` vs Book `0.211356` / `0.611261` (**+0.00040 Brier / +0.00096 log loss worse**; `coachCloser 35` vs `bookCloser 44`).
  - **Props** (`n=879` in 2026; 2025 closes unavailable): Coach `0.251121` / `0.695445` vs Book `0.251110` / `0.695456` (pinned near no-vig close via `propModelWeight = 0.05` because standalone prop model Brier is `0.2772` vs books `0.2464`).

Every proposed change below is evaluated as a probability-accuracy comparison (not a pick) and must pass `beats_main_each_season` in [model/gate_math.py](file:///workspace/coach-devloop/repo/model/gate_math.py#L236-L265) (strictly lower Brier **and** log loss in both 2025 and 2026).

---

### 1. Fixed-Market-Offset Log-Odds / Probit Residual Model (Spreads, Totals, Moneylines)

- **What changes:**
  - In [model/nfl_model_v2.py](file:///workspace/coach-devloop/repo/model/nfl_model_v2.py#L244-L320) (`shifted_probability`, `apply_platt`, `_fit_scales`, `walk_forward_v2`), [tools/accuracy_scorecard.py](file:///workspace/coach-devloop/repo/tools/accuracy_scorecard.py#L1081-L1103), and the Dart mirror (`lib/domain/coach_line_v2.dart`):
    1. Replace additive probability shifting (`base + (normal_cdf(delta / sigma) - 0.5)`) with a **probit or log-odds offset**: `sigmoid(logit(market_prob) + X @ beta)` (same math as `fit_offset` in [model/gate_math.py](file:///workspace/coach-devloop/repo/model/gate_math.py#L61-L89)) or `Phi(Phi^-1(market_prob) + delta / sigma)`.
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
