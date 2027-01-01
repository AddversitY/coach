# Closing-line evaluation of Coach's team ratings

A comparison, not a pick. No bets were placed. Generated 5:54 AM Eastern
(America/New_York) on Sunday, November 29, 2026.

Script: `tools/clv_eval.py`. Numbers: `research/clv-eval/results.json`.
Production code was not changed, and nothing was pushed.

## Verdict

**Does not pass the promotion rule.** The rule needs at least 200 scored
bets whose closing-line value has a 90% range entirely above zero. This
run does not have that.

## What was tested

Coach's number is the ratings-only predicted home margin and the
ratings-only home-win chance from a week-by-week walk-forward
(`model/elo_backtest.py`). To score a week, ratings and the chance fit
use only earlier weeks. The closing line is never an input to those two
numbers. The market-plus-ratings blend was computed for comparison and
was not used to take a side.

The setting is the one already shipped: the mismatch margin curve and a
flat half-keep between seasons (`Params()` defaults). The walk-forward
scores match `docs/ELO_REVIEW.md` on the same 285 games in 2025 and 168
games in 2026 (through Friday, November 27, 2026; Sunday week-12 games
had not been played yet).

Closing spreads, totals, and moneylines come from the free nflverse
schedule (CC BY 4.0). Official opening lines for 2025 and 2026 are
unavailable: the Sportsbook Reviews Online archive stops after 2021, and
nflverse has no opener. The only earlier prices in the repo are Coach's
saved snapshots, which start November 19, 2026. Those are the earliest
prices Coach saved, not the books' official openers.

The starting quarterback is the one listed on the schedule (the actual
starter). That is usually known by close. A late scratch after the last
snapshot would not be known.

## 1. True closing-line value (earliest saved price vs the official close)

16 finished games from 2026 weeks 11–12 had two distinct pre-kickoff
snapshots and a result. Across all 16, the official close moved 0.05
points toward Coach on average (correlation 0.12). That is a very small
sample.

When Coach disagreed with the earliest saved spread by at least 1 point,
there were **8 bets**:

- Average CLV: **−2.16%** (90% range −6.71% to +2.83%; 95% range −7.50%
  to +3.85%)
- The official close moved **0.31 points** toward Coach on those 8 bets
- 2 of 8 covered at the early line (25%; 95% Wilson 7% to 59%)

Totals in the same window (15 bets at a 1-point gap) had average CLV of
−6.61% (90% range −10.66% to −2.63%). Moneyline CLV on 13 disagreements
was about 0% (90% range −3.47% to +5.69%), or +0.47 percentage points of
implied probability (95% range −1.73 to +3.52). All of these counts are
far below 200, so none can pass the rule. Treat them as a first look,
not a result.

## 2. Close test (no opener available for 2025 and most of 2026)

When Coach's predicted spread disagreed with the nflverse closing spread
by at least 1 point, did the game cover on Coach's side of that close?
This is not closing-line value, because the bet is placed at the close
itself. A fair −110 bet with no information needs about 52.4% covers to
break even, and has CLV of about −4.5% if the close is efficient.

Spreads, gap of at least 1 point (pushes removed):

| Season | Decided bets | Cover rate | 95% Wilson interval | ATS points (95% bootstrap) | Profit at −110 close (95% bootstrap) |
| --- | ---: | ---: | --- | --- | --- |
| 2025 and 2026 | 303 | 49.17% | 43.59% to 54.78% | −0.55 (−1.96 to +0.81) | −6.12% (−16.85% to +4.59%) |
| 2025 | 189 | 47.09% | 40.10% to 54.19% | −1.33 (−3.12 to +0.41) | −10.10% (−24.24% to +3.06%) |
| 2026 | 114 | 52.63% | 43.53% to 61.56% | +0.73 (−1.62 to +3.11) | +0.48% (−16.27% to +17.22%) |

303 decided bets is enough for the 200-bet count, but the 95% interval
for the cover rate includes 50%, and the 90% and 95% intervals for
profit at the close include numbers below zero. Larger gaps were worse,
not better (45.05% covers at a 3-point gap, 111 bets). 2026 is a bit
above 50% and 2025 is a bit below; neither season's interval sits
entirely above 50%, and 2026 alone has fewer than 200 bets.

Totals were also at or below 50% covers (47.88% at a 1-point gap, 353
decided bets, 95% interval 42.72% to 53.08%).

## 3. Win-chance Brier: ratings vs the closing moneyline

Lower Brier is better. "Raw close" is the no-vig closing moneyline.
"Recalibrated close" uses the same walk-forward logistic fit as the
ratings, so the comparison is fair.

| Season | Games | Ratings Brier | Closing Brier (raw) | Closing Brier (recalibrated) | Ratings better than the raw close? |
| --- | ---: | ---: | ---: | ---: | --- |
| 2025 and 2026 | 451 | 0.21786 | 0.21194 | 0.21183 | No |
| 2025 | 284 | 0.22356 | 0.21091 | 0.21109 | No |
| 2026 | 167 | 0.20816 | 0.21369 | 0.21308 | Yes |

Same split already reported in the Elo review: the ratings beat the
closing moneyline in 2026 and lose to it in 2025, so they stay an extra
number, not a chance Coach serves.

When Coach's home-win chance differed from the close by at least 5
percentage points, betting the side Coach was higher on won **42.25%**
of 213 games (95% Wilson 35.81% to 48.97%). That interval is entirely
below 50%. The 2025 slice was 34.65% of 127 (26.93% to 43.26%); the 2026
slice was 53.49% of 86 (43.02% to 63.65%).

## 4. Stored prop and suggestion logs (not the ratings model)

These are already in the app. They are a different question from the
ratings-only walk-forward above. Coach's live suggestions are anchored
to the market.

- Suggestion log (updated 9:57 PM Eastern, November 28, 2026): **269**
  graded suggestions, average CLV **−3.35%** (90% range −4.07% to
  −2.70%), 20.45% beat the close. Does not pass (the range is below
  zero). Props in that log: **18** graded, average CLV −4.62%. Under 200.
- Prop-consensus signal: **0** scored bets.
- Self-grade prop cards: **861** saved two-sided closes, **0** graded
  with a CLV (cards were not saved against a later close).
- Line shopping (a soft book paying more than Pinnacle, not the ratings
  model): **12** scored bets, average CLV +6.40% (90% range +3.99% to
  +8.61%). The range is above zero, but 12 is far short of 200, so it is
  not promoted.

## How to rerun

```bash
python3 tools/clv_eval.py \
  --schedule model/.cache/games.csv \
  --pbp-dir model/.cache/nflverse \
  --out research/clv-eval/results.json
```

Needs a current nflverse `games.csv` and play-by-play files for 2006
through the latest scored season in `model/.cache/nflverse/` (ignored by
git).
