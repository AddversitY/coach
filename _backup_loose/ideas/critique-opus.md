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
