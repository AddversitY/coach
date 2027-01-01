# Coach — Next six development patches

The December 9 scorecard found Coach slightly behind closing prices across all three game markets, within statistical noise. PR 75 is active, and the committed model already contains walk-forward fits through Week 14.

One important finding changes the priorities. The v2 trainer and Flutter app already use quarterback, injury and weather inputs. The historical accuracy scorecard sets all three to zero while applying calibration learned with them.

## 1. Compare v1 and v2 game by game

**Implementer — Opus**  
**Type — Plain evaluation tooling**

**Files**
- `model/nfl_model.py`
- `model/nfl_model_v2.py`
- `model/train.py`
- New `model/paired_scores.py`
- New `model/test_paired_scores.py`

Retain v1's individual walk-forward predictions and match them against v2 by season, week, game ID and market. Require identical closing lines and outcomes. Report unmatched games, pushes, seasonal Brier and log-loss differences, and bootstrap standard errors using whole weeks.

The current adoption comparison uses aggregate spread scores. Equal game counts do not guarantee identical games.

**Automated test** — Use fixtures with equal counts but different game IDs, pushes and same-week training data. Verify correct pairing, exclusion of invalid rows and reproducible bootstrap results. Identical predictions must produce zero differences.

## 2. Establish reliable wind, cold, rain and snow forecasts

**Implementer — Astra**  
**Type — Plain data change**

**Files**
- `tools/wind_forecast.py`
- `tools/feature_gate.py`
- `tools/test_wind_forecast.py`

Extend the existing free Open-Meteo previous-day forecast loader. Reuse stadium coordinates and roof rules from `model/weather.py`.

Record wind speed, temperature, rain, snowfall, forecast timing and source for each eligible game. Distinguish rain from total precipitation. Report coverage separately for each season and weather variable.

Closed roofs remain neutral. Missing forecasts stay unavailable. Exclude observed game-day weather and the opening-line study in `model/wind_backtest.py`.

**Automated test** — Feed local forecast fixtures containing snow without rain, freezing temperatures, missing values, closed roofs and conflicting observed weather. Verify the previous-day forecast wins, midnight rollover works and missing snow remains unavailable.

## 3. Establish trustworthy pregame quarterback and injury inputs

**Implementer — Sol**  
**Type — Plain data change**

**Files**
- New `model/pregame_availability.py`
- New `model/test_pregame_availability.py`

Reuse `model/build_features.py` and the existing v2 player helpers. Match `assets/qb-news.json`, `assets/nfl-outs.json` and eligible free nflverse reports to the correct game and team.

Require evidence that reports were available before kickoff. Calculate player strength and snap shares from earlier weeks only. Record coverage and reasons for missing data separately for each season.

Never substitute the eventual starting quarterback or that game's participation.

**Automated test** — Accept timely reports and reject late reports, ambiguous starters and wrong-game records. Changing the eventual starter or current-week snaps must leave pregame inputs unchanged. Prevent double-counting quarterback absences.

## 4. Test forecast-based totals under a dedicated gate

**Implementer — Opus**  
**Type — Model change requiring the per-season gate**

**Files**
- `model/nfl_model_v2.py`
- `model/train.py`
- `model/test_model_v2.py`
- New `model/totals_replay.py`
- New `model/test_totals_replay.py`

After patches 1–3, test one controlled change. Replace historical observed weather in totals training with eligible previous-day forecasts. Keep quarterback, injury and other model assumptions fixed between candidates.

Refit coefficients and calibration using earlier weeks only. Export individual over probabilities, input provenance, closing prices and `trainedThrough`.

Compare the candidate with incumbent v2, the existing reduced scorecard calculation and the actual two-sided no-vig close. Report rain and snow diagnostics separately without inventing weights.

Require a separate totals gate. Any version switch affecting spreads and totals must pass both markets.

**Automated test** — Confirm outdoor weather reaches the calculated probability, closed roofs remove the weather adjustment and later results cannot change earlier forecasts. Reject a spread-only improvement, a pooled improvement with one losing season, ties and missing seasons.

## 5. Separate Coach prop forecasts from sportsbook consensus

**Implementer — Sol**  
**Type — Plain scoring and workflow change**

**Files**
- `.github/workflows/price-history.yml`
- `tools/accuracy_scorecard.py`
- `tools/test_accuracy_scorecard.py`
- `tools/test_prop_pricing.py`

The workflow currently grades the scorecard before updating prop results. An offline rebuild confirmed **32 additional settled Week 14 prop rows** missing from the committed scorecard.

Move grading after the existing prop update without adding calls. Track probability source independently from closing-price source. Report Brier, log loss and sample counts by season, market and source.

Separate Coach's saved forecasts from one-hour sportsbook consensus. The bundled served-chance and prop-close datasets contain only 2026 rows, so 2025 remains unavailable. Leave the existing prop blend unchanged.

**Automated test** — Process the same settlement twice and count it once. Preserve Coach's served probability when sources overlap. Exclude missing results and pushes from decided comparisons.

This patch can proceed independently of the first four.

## 6. Correct international travel in isolation

**Implementer — Astra**  
**Type — Model change requiring the per-season gate**

**Files**
- `model/build_features.py`
- `model/nfl_model_v2.py`
- `model/test_model_v2.py`
- `tools/accuracy_scorecard.py`
- `tools/test_accuracy_scorecard.py`

Keep each team's usual home longitude separate from the actual game venue. An international game designated as a home game must never overwrite the team's normal base.

Use free nflverse venue information and existing stadium coordinates. Preserve current travel coefficients and caps. Compare the isolated correction against main for spreads and moneylines.

**Automated test** — Simulate a domestic home game, a designated home game at Wembley and a subsequent road game. Verify the home base persists, trainer and scorecard agree, and future venue changes cannot alter previous predictions.

## Release requirements

Every model change must pass `model/gate_math.py::beats_main_each_season` using identical decided games and unrounded scores.

| Requirement | 2025 | 2026 |
|---|---|---|
| Minimum paired games | 80 | 80 |
| Brier score | Strictly lower | Strictly lower |
| Log loss | Strictly lower | Strictly lower |
| Training cutoff | Earlier weeks only | Earlier weeks only |

A tie, missing evidence or pooled-only improvement fails. Retain the incumbent on failure.

A betting signal separately requires at least 200 scored bets with the lower bound of its 90% closing-line-value range above zero.

All outputs remain **“a comparison, not a pick.”** Use saved or free public NFL data only. No live odds calls, quota consumption, signups, secrets, deployments, pushes or collector changes. Leave the December 14 retest separate.

## Verification

```bash
python3 -m unittest discover -s tools -t tools
python3 -m unittest discover -s model -t model
(cd hosting && node --test *.test.mjs)
python3 tools/feature_gate.py --check
```

During this review, 102 focused Python tests passed and the production feature registry check passed. Full Python suites encountered the sandbox's temporary-directory restrictions. Worker testing was blocked by the missing `fast-xml-parser` dependency. No live odds calls were made.

## Summary

Prioritize trustworthy game-by-game comparisons and pregame weather evidence, followed by quarterback and injury verification. Then test whether forecast-based totals improve both seasons under a dedicated gate. Correct prop grading independently so Coach's forecasts can be evaluated separately from market consensus. Address international travel last as an isolated experiment. Keep current probabilities unchanged until a candidate passes every applicable requirement.
