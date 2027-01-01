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
