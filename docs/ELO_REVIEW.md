# Elo review (November 28, 2026)

This is a comparison, not a pick. No chance Coach serves was changed.
`hosting/worker.mjs` was not changed.

Coach is NFL only. Nothing here was checked on another sport.

The numbers below are from one week-based walk-forward on the free nflverse
schedule and play-by-play, seasons 2006 through the games already played in
2026 (168 games, through week 12). To score a week, ratings and the chance
fit use only earlier weeks. The full scores are in
`research/elo-ratings/ideas_walkforward.json`. They are not typed in.

## What was already in the code

Checked against the git history (rating work is PRs #39, #40, #41, #42, and
#46) and the current `model/elo_*.py` files.

| Piece | Where | What it already did |
| --- | --- | --- |
| Team points rating | `model/elo_ratings.py` | Kalman margin rating. Started at 0 with a prior spread of 5 points. Home field started at 2 points and moved a little after each home game. A margin past 28 points was treated as 28. Between seasons, 50% of the rating was kept. |
| Pass, run, special teams | same file | Separate ratings. Pass offense is split into the quarterback and the rest of the cast. Per-play noise 1.45 (pass) and 1.05 (run). Special teams prior spread 1 point per game. No weekly drift. Same 50% season keep. |
| Quarterback rating on the team model | same file | Prior spread 0.06 EPA per play. 80% kept between seasons, so a quarterback change moves the pass rating because the new passer brings his own number. |
| Rest | feature `f_rest` | Days of rest, home minus away, in the margin fit. Not inside the rating update. |
| Player snap ratings | `model/elo_players.py` | Every snap-taker. Prior spread 0.025 EPA (0.10 for quarterbacks). 80% season keep. 1% of the prior variance added per week. Expected snaps are the last 4 games. A team's pass and run number is the sum of the players expected to play. |
| Prop skills | `model/elo_props.py` | Yards and catch rate for receiver, passer, and defense. Season keep 0.7. No weekly drift. |
| Skill rating and traits | `model/elo_skill.py` | Recent games count more (half weight after 16 games, plus a 0.75 fade each new season). Small samples are pulled toward the position. Weights learned on seasons through 2022. |
| Line, kickers, punters | `model/elo_trenches.py` | Snap-weighted trench ratings. Season keep 0.6. Kickers and punters are measured against the league rate at that distance or field position. |
| Angles | `model/elo_angles.py` | Situations, coaching, chemistry, travel, referees, injuries. Only chemistry and offensive-line continuity was kept, and only on the spread side. The others were tested and left out. |
| Chance fit | `model/elo_backtest.py` | Week-by-week ridge for the margin, then a logistic blend of the closing price and the ratings gap. This is the blender. There is no XGBoost or LightGBM model in the repo. An older handoff lists that ensemble as future work. It was not built. |

Player ratings already exist. They were not given a new system. A team's
player sum and the injury list were already tried as add-ons, and they did
not beat the closing line. Opponent-adjusted decay (forgetting an old game
faster when that opponent's rating has since moved) was not in the code. It
was not built in this pass. Two other ideas were, and they are below.

The old constants (home field, rest, quarterback keep, the 50% team pull,
player spreads) were not searched again.

## The two new ideas

**Mismatch curve.** After a game, the points rating no longer caps the
margin at 28. It uses a fixed curve. A 10-point game that was rated even
still counts as 10 points. Bigger margins count less than the raw score.
The same margin counts less when the winner was already expected to win by
a lot, and more when the winner was expected to lose. The shape is the
published FiveThirtyEight margin curve (bend 2.2, 25 rating points per
point of spread). It was not fit on 2025 or 2026.

**Continuity pull.** The flat "keep half" between seasons was recentered,
not retuned. A team whose week-1 coach and quarterback both matched last
year's regulars keeps more than half. A team that changed both keeps less.
The average team in that offseason stays near half (measured keep: 2025
mean 0.5001, range 0.15 to 0.6484, 32 teams; 2026 mean 0.5031, range 0.15
to 0.6250, 32 teams). Scores are not used, only the listed coach and
quarterback. The quarterback's own rating still keeps 80%. This was tested
and not shipped.

## How a setting was allowed to ship

On both 2025 and 2026, all six of these had to be strictly lower than the
clipped, flat-pull ratings:

- Brier and log loss of the ratings-only home-win chance, against the result
- Brier and log loss of the closing price plus the ratings, against the result
- Brier and log loss of the cover chance against the closing spread

If more than one setting did that, the lowest sum of those six scores would
ship. One did.

## Walk-forward scores

Lower is better. "Ratings" is the ratings alone. "Blend" is the closing
moneyline plus the ratings. "Cover" is the chance of covering the closing
spread. "Market" is the closing moneyline with no ratings. Margin error is
root-mean-square points, ratings versus the final margin, next to the
closing spread's error.

| Setting | Season | Games | Ratings Brier | Ratings log loss | Blend Brier | Blend log loss | Cover Brier | Cover log loss | Margin error | Closing margin error |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Current (cap at 28, flat pull) | 2025 | 285 | 0.22424 | 0.63785 | 0.21165 | 0.60857 | 0.25125 | 0.69565 | 12.833 | 12.245 |
| Current | 2026 | 168 | 0.20972 | 0.60622 | 0.21264 | 0.61415 | 0.24883 | 0.69081 | 12.158 | 11.961 |
| Mismatch curve | 2025 | 285 | 0.22356 | 0.63656 | 0.21150 | 0.60817 | 0.25100 | 0.69514 | 12.830 | 12.245 |
| Mismatch curve | 2026 | 168 | 0.20816 | 0.60247 | 0.21260 | 0.61410 | 0.24872 | 0.69059 | 12.217 | 11.961 |
| Continuity pull | 2025 | 285 | 0.22507 | 0.63956 | 0.21158 | 0.60838 | 0.25121 | 0.69558 | 12.855 | 12.245 |
| Continuity pull | 2026 | 168 | 0.21084 | 0.60900 | 0.21279 | 0.61454 | 0.24887 | 0.69088 | 12.192 | 11.961 |
| Both | 2025 | 285 | 0.22424 | 0.63792 | 0.21137 | 0.60784 | 0.25094 | 0.69502 | 12.841 | 12.245 |
| Both | 2026 | 168 | 0.20868 | 0.60383 | 0.21284 | 0.61470 | 0.24874 | 0.69063 | 12.224 | 11.961 |

Market home-win scores, same games: 2025 Brier 0.21109 and log loss 0.60720
(284 games with a price). 2026 Brier 0.21308 and log loss 0.61532 (167 games).

The current 2025 margin error, 12.833, matches the earlier team-only figure
of 12.84 on the same 285 games. The 2026 file now has 168 played games, so
it is not the older week 1–11 slice.

## What shipped

The mismatch curve shipped. It was strictly better than the cap on all six
gated scores in both seasons.

Two limits, both measured:

- Point error in 2026 got a little worse (12.217 versus 12.158). The win
  chance still improved. The gate was Brier and log loss, not point error.
- It does not beat the closing price in both seasons. In 2025 the ratings
  alone (0.22356) and the blend (0.21150) are both worse than the price
  (0.21109). In 2026 the ratings alone (0.20816) and the blend (0.21260)
  are better than the price (0.21308). One season is not both. The ratings
  stay an extra number. They are not part of a chance.

The continuity pull did not ship. It was worse than the flat pull on the
gated scores in both seasons. Using both ideas together did not ship
either: in 2025 its ratings Brier was 0.224239 against the current
0.224238 (not better), and in 2026 its blend was worse.

Player rating constants were not changed.

## Where the curve lives

`Params.mov_curve` now defaults to `"mismatch"`. `"clip"` still caps the
margin at 28, so the old rule can be rerun. `continuity_spread` stays 0.
The next Tuesday ratings rebuild will write the curve into
`assets/elo-ratings.json`. Until that rebuild, the file already in the app
is the previous run.
