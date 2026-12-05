# Weather and popularity: do they beat the closing line?

Status: **research. Nothing promoted. A comparison, not a pick.** No bankroll,
units or edge claims. All data is free. Built Dec 5, 2026.

Files: `weather.json`, `popularity.json`, `bills-chiefs.json`, and the
`scripts/` that made them (see the bottom). Every range below is a 95% range.
"Break-even" is 52.4%, the win rate needed at -110.

## A. Weather

Outdoor games only (fixed-roof, retractable-roof and overseas stadiums left
out): 2,173 games from 2015 to 2026, plus 2010-2014 as training history.
Closing spread and total from nflverse. Weather from Open-Meteo (free).

**What the weather did (hindsight weather, 2015-2024):** windy and rainy games
finished well under the closing total.

| Outdoor games | Games | Under the close | Final minus close |
| --- | --- | --- | --- |
| All outdoor games | 1,869 | 52.2% | -0.1 |
| Wind 10+ mph (nflverse) | 612 | 58.8% (54.9 to 62.7) | -1.7 pts |
| Wind 15+ mph (nflverse) | 203 | 57.1% (50.3 to 63.8) | -2.1 pts |
| Wind 20+ mph (nflverse) | 42 | 47.6% | +0.5 pts |
| Rain 3+ mm in 3 hours | 75 | 66.7% (55.4 to 76.3) | -4.4 pts |
| Snow | 45 | 66.7% (52.1 to 78.6) | -4.0 pts |
| Cold, 32 F or less | 133 | 56.4% (47.9 to 64.5) | -0.9 pts (not clear) |
| Calm and mild | 518 | 46.3% | +1.4 pts |

Fit through 2026: each mph of wind above 8 takes off about 0.32 points
(0.16 to 0.50), each mm of rain about 0.94 points (0.50 to 1.40). Cold alone
does nothing once wind and rain are counted. Weather does **not** predict the
margin: in the walk-forward, underdogs covered 52.3% (107 windy games), which
is break-even.

**Do the books already move the total?** Yes, partly (2010-2021 openers):
from open to close the total drops 0.12 points per mph of wind above 8 and
0.21 per mm of rain, but the full effect is about 0.39 per mph. In games with
wind of 10 to 14 mph the books moved 0.5 points and the games still finished
1.5 points under the close (-2.8 to -0.2). Openers for 2022 onward are
unavailable for free, so this part stops at 2021.

**Week-by-week walk-forward** (each week uses only earlier weeks to pick the
wind threshold; hindsight weather):

| Test | 2015-2024 | 2025 | 2026 |
| --- | --- | --- | --- |
| Wind (Open-Meteo), under | 55.9%, 623 games (51.9 to 59.7) | 58.5%, 41 (43.4 to 72.2) | 62.5%, 24 (42.7 to 78.8) |
| Wind (nflverse), under | 56.8%, 155 | 55.6%, 18 | no bets: wind is blank in 2026 |
| Rain, under | 65.9%, 85 | 40.0%, 5 | 87.5%, 8 |
| Cold, under | no bets: never cleared break-even on earlier games | | |
| Underdog covers in windy games | 52.3%, 107 | 50.0%, 4 | no bets |

**The catch: a bettor does not have hindsight weather.** The free archive has
real day-before forecasts only from 2024. With the day-before forecast, wind
of 10+ mph went under 52.1% (48 games) in 2024, 61.9% (42) in 2025 and 52.4%
(21) in 2026; pooled 55.9% (46.6 to 64.7), 111 games. Wind of 15+ mph on the
forecast went under only 31.8% (22 games), which is worse than the 10 mph
version. Outdoor games as a whole went over 53.1% in 2024-2026, so these
unders are better than the base rate but not yet clear of 50%.

**Bills-Chiefs (Thanksgiving night, Nov 26, 2026, KC at BUF):** final BUF 13,
KC 10, so 23 points against a closing total of 46.5 (23.5 under). The first
total Coach saved on Nov 19 was 50.5; the books cut it 4.0 points, 3.5 of them
after Coach's last check on Nov 24 at 7:44 PM ET (it read 50.0). Weather:
about 17 mph wind (day-before forecast 17.2), gusts near 40, heavy rain (7.6 mm
forecast, 9.1 mm actual in the first three hours), 35 F. Of 19 earlier games
with 15+ mph wind and 3+ mm rain, 14 went under and the average was 7.1 points
under. This game was past all but one. It fits the pattern, and one game is
not a rule. The spread (BUF -3) pushed. (nflverse has no weather for this game
yet; the weather here is from Open-Meteo and Coach's own log.) The earlier
Bills-Chiefs game on Nov 2, 2025 was calm (about 6 mph, 54 F) and still ended
4.5 under.

**Verdict:** weather is real, and wind and rain explain a few points of
scoring that the closing total only partly includes. The live version is
unproven: with day-before forecasts the 10+ mph under is 55.9% over 111
games, the range includes 50%, and 2026 is exactly break-even. It does not
pass the 2025-and-2026 gate (2026 ROI is 0.0%) and is nowhere near 200 scored
bets. Calm, mild games leaning over (56.3%, 176 games) is not different from
the base rate (53.1%).

## B. Popularity

2015-2026 regular season, closing spread and total, pushes dropped. Popular
teams are the 8 with the most prime-time games (kickoff 7 pm ET or later) in
the previous 3 seasons, redone every season so nothing looks ahead. The fixed
list DAL, GB, PIT, KC, SF, PHI (named before testing) is a second definition.

| Test (share of games the named side wins) | 2015-2024 | 2025 | 2026 |
| --- | --- | --- | --- |
| Popular team covers (opponent not popular) | 53.0%, 989 (49.9 to 56.1) | 48.6%, 105 (39.2 to 58.0) | 50.0%, 68 (38.4 to 61.6) |
| Fixed-list team covers | 52.1%, 812 | 48.3%, 87 | 52.7%, 55 |
| Prime-time favorite covers | 48.8%, 519 | 48.3%, 60 | 40.5%, 37 (26.4 to 56.5) |
| Home favorite covers | 47.8%, 1,576 (45.3 to 50.3) | 48.4%, 157 | 46.7%, 105 |
| Popular home favorite covers | 52.9%, 367 | 53.3%, 45 | 48.3%, 29 |
| Prime-time games go under | 55.2%, 531 (50.9 to 59.4) | 51.7%, 60 | 48.7%, 39 |

Popular teams do not cover less; if anything they cover a little more. The
home-favorite fade is 52.2% (49.9 to 54.5 over 2015-2026), at break-even, and
prime-time favorites are not worse than other favorites. Prime-time unders
were good in 2015-2024 (8 of 12 seasons above 50%) but gone in 2025 and 2026
(50.5% on 99 games). About 20 tests were run, so one or two lucky-looking
rows are expected. None would pass a multiple-testing bar.

**Star-player props.** The committed PropLine sample (2026 weeks 2-3):
star-player overs hit 49.3% of 290 props (43.6 to 55.0) against a no-vig 50.1%,
so unders are 50.7%, below break-even. Stars on popular teams went over 56.3%
of 71, the opposite of the idea. Props overall lean under (47.1% overs, 1,004
props). A private run on Nov 22 (EndzoneAPI history, kept outside git) found
star overs at 63.6% of 110 in 2024, 47.9% of 424 in 2025 and 48.9% of 309 in
2026, so there is no steady star-over bias to fade. Public bet percentages:
the repo has only week-11 samples and 49 scored bets (CLV -2.3%), so a
multi-season test is unavailable.

## Logged candidate (not promoted)

`tools/weather_watch.py` now also logs the under when forecast wind at
kickoff is 10 to under 15 mph (`tier: wind10-15`), scored apart from the 15+
record and shown as `candidate` in `assets/weather-watch.json`. Nothing reads
it for a pick. It becomes a signal only after 200 scored bets beating the
close with the low end of the range above zero.

## Reproduce

`scripts/` expect a working folder holding nflverse `games.csv`
(`nflverse-data` schedules release) and `sbr_odds.csv` (built with
`model/opening_line_backtest.py`). Run `fetch_weather.py hist`, `fetch_weather.py fc`,
`fetch_prev.py`, `build_wx.py`, then `weather_analysis.py`, `forecast_test.py`,
`popularity_games.py` and `star_props.py`. Weather is from Open-Meteo
(free, non-commercial use); game data is CC BY 4.0 from nflverse.
