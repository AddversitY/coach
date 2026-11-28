# What the books miss: residual search

This is a comparison, not a pick. No bankroll, no units, no Kelly.

No variable beat the closing price in both 2025 and 2026 after the multiple-test correction. The closing line still wins.

Scored rows: 2025 spread 271, 2025 total 272, 2025 h2h 271, 2025 prop 1117, 2026 spread 161, 2026 total 168, 2026 h2h 167, 2026 prop 1093. Price source: book median 245, endzone consensus 357, endzone fair 1134, nflverse consensus 15436, pinnacle 752. Kalshi was not used as a close (0 rows). 2026 props are the saved closes, not every game that season: week 1 30, week 2 470, week 3 488, week 4 35, week 8 33, week 11 37.

## How a variable passes

The closing no-vig chance is the baseline. A walk-forward fit may add one variable, using only earlier weeks, and is scored on 2025 and on 2026 separately. Thursday of a week is not used to fit Sunday of that week.

A season passes when there are at least 80 scored rows, log loss and Brier both improve, the 95% game-clustered bootstrap interval for the log-loss improvement is above zero (2000 resamples, seed 20261128), and the Benjamini-Hochberg q-value is under 0.05. The correction is inside one market and one season: a spread test is not charged for a prop test. The fit needs 120 earlier rows (250 for the combined model). The penalty on the logistic fit is 1 on the sum of log-likelihoods (a Normal prior of standard deviation 1 on each standardized coefficient). It was not tuned on the test seasons.

Game-day temperature, wind, and rain from the nflverse feed are observations, not the forecast that was available before kickoff. Those rows are labeled "not pre-kickoff" and cannot pass. Where a pre-kickoff stand-in exists (the stadium's weather in earlier seasons), that row is the one that can pass.

## Self-check

Home teams covered the close on 0.487 of 5097 scored spreads. The mean no-vig home price was 0.500.

## Results

Log-loss change is the closing price's log loss minus the model's. Positive means the variable helped. The interval is the 95% bootstrap range of that change. q is the Benjamini-Hochberg value. Beta is the average out-of-sample coefficient, in logits per training standard deviation.

| Variable | Market | 2025 n | 2025 log loss | 2025 interval | 2025 Brier | 2025 q | 2026 n | 2026 log loss | 2026 interval | 2026 Brier | 2026 q | Result |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | --- |
| Travel, road miles minus home miles | spread | 271 | -0.0002 | -0.0011 to 0.0007 | -0.0001 | 0.963 | 161 | -0.0004 | -0.0009 to 0.0001 | -0.0002 | 0.994 | fail |
| Travel, road miles minus home miles | total | 272 | 0.0002 | -0.0023 to 0.0028 | 0.0001 | 0.992 | 168 | 0.0015 | -0.0014 to 0.0046 | 0.0007 | 0.972 | fail |
| Travel, road miles minus home miles | h2h | 271 | -0.0002 | -0.0021 to 0.0017 | 0.0000 | 0.979 | 167 | -0.0002 | -0.0020 to 0.0017 | -0.0000 | 0.954 | fail |
| Time zones crossed, road minus home | spread | 271 | -0.0001 | -0.0003 to 0.0001 | -0.0000 | 0.963 | 161 | -0.0002 | -0.0005 to 0.0001 | -0.0001 | 0.994 | fail |
| Time zones crossed, road minus home | total | 272 | -0.0011 | -0.0036 to 0.0014 | -0.0005 | 0.992 | 168 | 0.0008 | -0.0017 to 0.0032 | 0.0004 | 0.972 | fail |
| Time zones crossed, road minus home | h2h | 271 | 0.0001 | -0.0008 to 0.0010 | 0.0001 | 0.979 | 167 | -0.0003 | -0.0011 to 0.0005 | -0.0001 | 0.954 | fail |
| Body clock, road penalty minus home | spread | 271 | -0.0001 | -0.0004 to 0.0002 | -0.0001 | 0.963 | 161 | -0.0001 | -0.0004 to 0.0003 | -0.0000 | 0.994 | fail |
| Body clock, road penalty minus home | h2h | 271 | -0.0001 | -0.0003 to 0.0000 | -0.0001 | 0.979 | 167 | -0.0001 | -0.0003 to 0.0001 | -0.0000 | 0.954 | fail |
| Body clock, both teams | total | 272 | -0.0003 | -0.0018 to 0.0011 | -0.0002 | 0.992 | 168 | -0.0003 | -0.0019 to 0.0013 | -0.0001 | 0.972 | fail |
| Rest days, home minus road | spread | 271 | 0.0001 | -0.0009 to 0.0011 | 0.0000 | 0.963 | 161 | 0.0014 | -0.0006 to 0.0034 | 0.0007 | 0.864 | fail |
| Rest days, home minus road | total | 272 | 0.0007 | -0.0000 to 0.0015 | 0.0004 | 0.567 | 168 | -0.0009 | -0.0025 to 0.0005 | -0.0005 | 0.972 | fail |
| Rest days, home minus road | h2h | 271 | -0.0008 | -0.0026 to 0.0012 | -0.0004 | 0.979 | 167 | 0.0039 | 0.0018 to 0.0062 | 0.0017 | 0.020 | fail |
| Short week, home minus road | spread | 271 | 0.0001 | -0.0011 to 0.0013 | 0.0001 | 0.963 | 161 | 0.0007 | -0.0007 to 0.0022 | 0.0004 | 0.864 | fail |
| Short week, home minus road | total | 272 | -0.0009 | -0.0021 to 0.0003 | -0.0004 | 0.992 | 168 | 0.0000 | -0.0010 to 0.0010 | 0.0000 | 0.972 | fail |
| Short week, home minus road | h2h | 271 | -0.0003 | -0.0016 to 0.0010 | -0.0000 | 0.979 | 167 | 0.0006 | -0.0006 to 0.0018 | 0.0002 | 0.777 | fail |
| Off a bye, home minus road | spread | 271 | 0.0000 | -0.0008 to 0.0009 | 0.0000 | 0.963 | 161 | 0.0005 | -0.0009 to 0.0019 | 0.0002 | 0.864 | fail |
| Off a bye, home minus road | total | 272 | 0.0001 | -0.0001 to 0.0004 | 0.0001 | 0.754 | 168 | -0.0004 | -0.0010 to 0.0001 | -0.0002 | 0.972 | fail |
| Off a bye, home minus road | h2h | 271 | -0.0007 | -0.0031 to 0.0016 | -0.0003 | 0.979 | 167 | 0.0031 | 0.0008 to 0.0056 | 0.0013 | 0.087 | fail |
| Denver altitude | spread | 271 | -0.0006 | -0.0027 to 0.0014 | -0.0003 | 0.963 | 161 | -0.0021 | -0.0041 to -0.0004 | -0.0011 | 0.994 | fail |
| Denver altitude | total | 272 | -0.0002 | -0.0006 to 0.0002 | -0.0001 | 0.992 | 168 | 0.0000 | -0.0004 to 0.0004 | 0.0000 | 0.972 | fail |
| Denver altitude | h2h | 271 | -0.0005 | -0.0010 to -0.0001 | -0.0002 | 0.984 | 167 | -0.0001 | -0.0003 to 0.0001 | -0.0000 | 0.954 | fail |
| Turf instead of grass | spread | 270 | -0.0001 | -0.0006 to 0.0004 | -0.0001 | 0.963 | 60 | -0.0003 | -0.0010 to 0.0005 | -0.0001 | — | fail |
| Turf instead of grass | total | 271 | 0.0001 | -0.0004 to 0.0007 | 0.0001 | 0.992 | 65 | -0.0002 | -0.0018 to 0.0013 | -0.0001 | — | fail |
| Turf instead of grass | h2h | 270 | -0.0001 | -0.0004 to 0.0002 | -0.0001 | 0.979 | 65 | -0.0002 | -0.0008 to 0.0004 | -0.0001 | — | fail |
| Indoor roof | spread | 271 | 0.0000 | -0.0006 to 0.0006 | 0.0000 | 0.963 | 161 | 0.0031 | 0.0014 to 0.0048 | 0.0015 | 0.041 | fail |
| Indoor roof | total | 272 | -0.0003 | -0.0023 to 0.0017 | -0.0001 | 0.992 | 168 | 0.0005 | -0.0019 to 0.0029 | 0.0003 | 0.972 | fail |
| Indoor roof | h2h | 271 | 0.0003 | -0.0022 to 0.0027 | 0.0002 | 0.979 | 167 | 0.0064 | 0.0027 to 0.0101 | 0.0027 | 0.020 | fail |
| Divisional game | spread | 271 | -0.0005 | -0.0042 to 0.0030 | -0.0002 | 0.963 | 161 | 0.0018 | -0.0027 to 0.0064 | 0.0009 | 0.864 | fail |
| Divisional game | total | 272 | 0.0002 | -0.0031 to 0.0036 | 0.0001 | 0.992 | 168 | -0.0014 | -0.0052 to 0.0023 | -0.0007 | 0.972 | fail |
| Divisional game | h2h | 271 | -0.0002 | -0.0038 to 0.0030 | -0.0001 | 0.979 | 167 | 0.0023 | -0.0016 to 0.0062 | 0.0009 | 0.777 | fail |
| Third straight road game | spread | 271 | -0.0006 | -0.0022 to 0.0008 | -0.0003 | 0.963 | 161 | 0.0002 | -0.0027 to 0.0031 | 0.0001 | 0.994 | fail |
| Third straight road game | total | 272 | -0.0008 | -0.0021 to 0.0006 | -0.0004 | 0.992 | 168 | -0.0007 | -0.0018 to 0.0003 | -0.0003 | 0.972 | fail |
| Third straight road game | h2h | 271 | 0.0002 | -0.0003 to 0.0008 | 0.0001 | 0.979 | 167 | -0.0006 | -0.0022 to 0.0008 | -0.0002 | 0.954 | fail |
| Week 1 to 3 | spread | 271 | 0.0001 | -0.0014 to 0.0015 | 0.0000 | 0.963 | 161 | -0.0007 | -0.0032 to 0.0020 | -0.0003 | 0.994 | fail |
| Week 1 to 3 | total | 272 | 0.0001 | -0.0011 to 0.0014 | 0.0001 | 0.992 | 168 | 0.0001 | -0.0018 to 0.0021 | 0.0001 | 0.972 | fail |
| Week 1 to 3 | h2h | 271 | -0.0003 | -0.0009 to 0.0003 | -0.0001 | 0.979 | 167 | -0.0003 | -0.0010 to 0.0004 | -0.0001 | 0.954 | fail |
| Week 1 to 3 times the short-week gap | spread | 271 | 0.0010 | -0.0002 to 0.0023 | 0.0005 | 0.963 | 161 | -0.0001 | -0.0025 to 0.0023 | -0.0000 | 0.994 | fail |
| Week 1 to 3 times the short-week gap | total | 272 | -0.0012 | -0.0036 to 0.0008 | -0.0006 | 0.992 | 168 | -0.0014 | -0.0040 to 0.0012 | -0.0007 | 0.972 | fail |
| Week 1 to 3 times the short-week gap | h2h | 271 | 0.0001 | -0.0002 to 0.0005 | 0.0000 | 0.979 | 167 | -0.0003 | -0.0008 to 0.0002 | -0.0001 | 0.983 | fail |
| Eliminated, road minus home | spread | 271 | -0.0002 | -0.0016 to 0.0012 | -0.0001 | 0.963 | 161 | -0.0009 | -0.0025 to 0.0006 | -0.0005 | 0.994 | fail |
| Eliminated, road minus home | total | 272 | 0.0006 | -0.0001 to 0.0013 | 0.0003 | 0.567 | 168 | 0.0012 | -0.0004 to 0.0027 | 0.0006 | 0.972 | fail |
| Eliminated, road minus home | h2h | 271 | -0.0001 | -0.0002 to 0.0001 | -0.0000 | 0.979 | 167 | -0.0000 | -0.0001 to 0.0001 | -0.0000 | 0.954 | fail |
| Clinched a playoff spot, road minus home | spread | 271 | 0.0001 | -0.0002 to 0.0005 | 0.0001 | 0.963 | 161 | 0.0004 | -0.0006 to 0.0013 | 0.0002 | 0.864 | fail |
| Clinched a playoff spot, road minus home | total | 272 | -0.0002 | -0.0004 to -0.0000 | -0.0001 | 0.992 | 168 | 0.0000 | -0.0003 to 0.0004 | 0.0000 | 0.972 | fail |
| Clinched a playoff spot, road minus home | h2h | 271 | -0.0002 | -0.0007 to 0.0003 | -0.0001 | 0.979 | 167 | -0.0001 | -0.0004 to 0.0003 | -0.0000 | 0.954 | fail |
| Quarterback facing a former team | spread | 271 | -0.0016 | -0.0041 to 0.0004 | -0.0008 | 0.963 | 161 | 0.0006 | -0.0031 to 0.0039 | 0.0003 | 0.973 | fail |
| Quarterback facing a former team | total | 272 | -0.0016 | -0.0105 to 0.0059 | -0.0007 | 0.992 | 168 | -0.0046 | -0.0101 to -0.0005 | -0.0023 | 0.972 | fail |
| Quarterback facing a former team | h2h | 271 | -0.0021 | -0.0054 to 0.0006 | -0.0009 | 0.979 | 167 | -0.0008 | -0.0043 to 0.0018 | -0.0002 | 0.954 | fail |
| Head coach facing a former team | spread | 271 | -0.0002 | -0.0005 to 0.0001 | -0.0001 | 0.963 | 161 | -0.0000 | -0.0001 to 0.0000 | -0.0000 | 0.994 | fail |
| Head coach facing a former team | total | 272 | 0.0016 | -0.0018 to 0.0052 | 0.0008 | 0.860 | 168 | 0.0011 | -0.0000 to 0.0034 | 0.0006 | 0.972 | fail |
| Head coach facing a former team | h2h | 271 | -0.0002 | -0.0008 to 0.0004 | -0.0001 | 0.979 | 167 | 0.0001 | -0.0000 to 0.0002 | 0.0000 | 0.777 | fail |
| Backup quarterback, first start | spread | 271 | -0.0010 | -0.0045 to 0.0014 | -0.0005 | 0.963 | 161 | 0.0013 | -0.0000 to 0.0038 | 0.0006 | 0.864 | fail |
| Backup quarterback, first start | total | 272 | 0.0024 | -0.0000 to 0.0061 | 0.0012 | 0.754 | 168 | -0.0025 | -0.0126 to 0.0035 | -0.0010 | 0.972 | fail |
| Backup quarterback, first start | h2h | 271 | -0.0027 | -0.0087 to 0.0005 | -0.0011 | 0.979 | 167 | 0.0017 | -0.0000 to 0.0044 | 0.0007 | 0.777 | fail |
| Rookie quarterback times opponent pressure rate | spread | 270 | -0.0019 | -0.0089 to 0.0054 | -0.0009 | 0.963 | 159 | -0.0045 | -0.0094 to -0.0001 | -0.0022 | 0.994 | fail |
| Rookie quarterback times opponent pressure rate | total | 271 | -0.0002 | -0.0033 to 0.0029 | -0.0001 | 0.992 | 166 | -0.0003 | -0.0020 to 0.0010 | -0.0002 | 0.972 | fail |
| Rookie quarterback times opponent pressure rate | h2h | 270 | -0.0008 | -0.0020 to 0.0003 | -0.0003 | 0.979 | 165 | -0.0001 | -0.0003 to 0.0000 | -0.0001 | 0.983 | fail |
| Quarterback EPA under pressure times opponent pressure rate | spread | 219 | 0.0008 | -0.0071 to 0.0091 | 0.0004 | 0.963 | 143 | -0.0070 | -0.0142 to 0.0003 | -0.0035 | 0.994 | fail |
| Quarterback EPA under pressure times opponent pressure rate | total | 219 | -0.0006 | -0.0020 to 0.0008 | -0.0003 | 0.992 | 149 | 0.0007 | -0.0011 to 0.0025 | 0.0003 | 0.972 | fail |
| Quarterback EPA under pressure times opponent pressure rate | h2h | 218 | -0.0010 | -0.0039 to 0.0018 | -0.0005 | 0.979 | 148 | -0.0004 | -0.0022 to 0.0015 | -0.0001 | 0.954 | fail |
| Quarterback contract year, home minus road | spread | 212 | -0.0006 | -0.0021 to 0.0010 | -0.0003 | 0.963 | 152 | 0.0001 | -0.0043 to 0.0043 | 0.0001 | 0.994 | fail |
| Quarterback contract year, home minus road | total | 213 | -0.0018 | -0.0072 to 0.0032 | -0.0009 | 0.992 | 158 | -0.0022 | -0.0058 to 0.0015 | -0.0011 | 0.972 | fail |
| Quarterback contract year, home minus road | h2h | 212 | -0.0012 | -0.0046 to 0.0022 | -0.0007 | 0.979 | 157 | -0.0003 | -0.0038 to 0.0033 | -0.0001 | 0.954 | fail |
| Offensive linemen out, road minus home | spread | 271 | -0.0000 | -0.0034 to 0.0033 | -0.0000 | 0.963 | 161 | 0.0009 | -0.0055 to 0.0072 | 0.0005 | 0.989 | fail |
| Offensive linemen out, road minus home | total | 272 | 0.0007 | -0.0010 to 0.0024 | 0.0003 | 0.992 | 168 | 0.0000 | -0.0048 to 0.0051 | 0.0000 | 0.972 | fail |
| Offensive linemen out, road minus home | h2h | 271 | 0.0020 | -0.0027 to 0.0065 | 0.0009 | 0.979 | 167 | 0.0011 | -0.0066 to 0.0080 | 0.0003 | 0.954 | fail |
| Center out, road minus home | spread | 271 | -0.0006 | -0.0032 to 0.0019 | -0.0003 | 0.963 | 161 | 0.0016 | -0.0026 to 0.0059 | 0.0008 | 0.864 | fail |
| Center out, road minus home | total | 272 | -0.0014 | -0.0046 to 0.0017 | -0.0007 | 0.992 | 168 | -0.0015 | -0.0043 to 0.0013 | -0.0008 | 0.972 | fail |
| Center out, road minus home | h2h | 271 | -0.0017 | -0.0043 to 0.0009 | -0.0009 | 0.979 | 167 | -0.0003 | -0.0040 to 0.0038 | -0.0000 | 0.954 | fail |
| Secondary out, road minus home | spread | 271 | 0.0023 | -0.0014 to 0.0060 | 0.0012 | 0.963 | 161 | -0.0011 | -0.0092 to 0.0063 | -0.0005 | 0.994 | fail |
| Secondary out, road minus home | total | 272 | -0.0007 | -0.0026 to 0.0012 | -0.0004 | 0.992 | 168 | 0.0014 | -0.0009 to 0.0038 | 0.0007 | 0.972 | fail |
| Secondary out, road minus home | h2h | 271 | -0.0022 | -0.0056 to 0.0011 | -0.0010 | 0.979 | 167 | -0.0007 | -0.0016 to 0.0002 | -0.0003 | 0.983 | fail |
| Pass rush out, road minus home | spread | 271 | -0.0004 | -0.0017 to 0.0012 | -0.0002 | 0.963 | 161 | -0.0004 | -0.0018 to 0.0010 | -0.0002 | 0.994 | fail |
| Pass rush out, road minus home | total | 272 | -0.0009 | -0.0032 to 0.0013 | -0.0004 | 0.992 | 168 | 0.0022 | -0.0010 to 0.0054 | 0.0011 | 0.972 | fail |
| Pass rush out, road minus home | h2h | 271 | -0.0006 | -0.0015 to 0.0003 | -0.0003 | 0.979 | 167 | -0.0005 | -0.0017 to 0.0007 | -0.0003 | 0.954 | fail |
| Pressure rate allowed, home minus road | spread | 207 | -0.0011 | -0.0071 to 0.0054 | -0.0005 | 0.963 | 102 | -0.0018 | -0.0065 to 0.0026 | -0.0009 | 0.994 | fail |
| Pressure rate allowed, home minus road | total | 208 | 0.0002 | -0.0099 to 0.0092 | 0.0001 | 0.992 | 104 | -0.0005 | -0.0130 to 0.0117 | -0.0003 | 0.972 | fail |
| Pressure rate allowed, home minus road | h2h | 208 | -0.0017 | -0.0038 to 0.0003 | -0.0008 | 0.979 | 103 | -0.0016 | -0.0027 to -0.0005 | -0.0007 | 0.998 | fail |
| WR1 questionable, road minus home | spread | 271 | -0.0000 | -0.0025 to 0.0023 | -0.0000 | 0.963 | 161 | 0.0002 | -0.0040 to 0.0042 | 0.0001 | 0.994 | fail |
| WR1 questionable, road minus home | total | 272 | -0.0031 | -0.0116 to 0.0055 | -0.0015 | 0.992 | 168 | -0.0045 | -0.0155 to 0.0055 | -0.0022 | 0.972 | fail |
| WR1 questionable, road minus home | h2h | 271 | -0.0012 | -0.0042 to 0.0015 | -0.0006 | 0.979 | 167 | -0.0009 | -0.0038 to 0.0020 | -0.0004 | 0.954 | fail |
| WR1 out, road minus home | spread | 271 | -0.0002 | -0.0028 to 0.0022 | -0.0001 | 0.963 | 161 | -0.0004 | -0.0020 to 0.0008 | -0.0002 | 0.994 | fail |
| WR1 out, road minus home | total | 272 | -0.0023 | -0.0060 to 0.0009 | -0.0011 | 0.992 | 168 | -0.0009 | -0.0022 to 0.0000 | -0.0005 | 0.972 | fail |
| WR1 out, road minus home | h2h | 271 | 0.0003 | -0.0032 to 0.0037 | 0.0001 | 0.979 | 167 | -0.0006 | -0.0028 to 0.0010 | -0.0004 | 0.954 | fail |
| Snap limit after an injury return, road minus home | spread | 271 | -0.0006 | -0.0017 to 0.0004 | -0.0003 | 0.963 | 161 | -0.0012 | -0.0027 to 0.0001 | -0.0006 | 0.994 | fail |
| Snap limit after an injury return, road minus home | total | 272 | 0.0069 | -0.0012 to 0.0148 | 0.0035 | 0.567 | 168 | -0.0071 | -0.0168 to 0.0021 | -0.0035 | 0.972 | fail |
| Snap limit after an injury return, road minus home | h2h | 271 | -0.0020 | -0.0050 to 0.0011 | -0.0009 | 0.979 | 167 | 0.0008 | -0.0025 to 0.0040 | 0.0005 | 0.954 | fail |
| Red-zone touchdown rate, home minus road | spread | 208 | -0.0025 | -0.0092 to 0.0039 | -0.0012 | 0.963 | 104 | -0.0040 | -0.0088 to 0.0008 | -0.0020 | 0.994 | fail |
| Red-zone touchdown rate, home minus road | total | 209 | -0.0019 | -0.0037 to -0.0001 | -0.0009 | 0.992 | 106 | -0.0017 | -0.0046 to 0.0014 | -0.0008 | 0.972 | fail |
| Red-zone touchdown rate, home minus road | h2h | 208 | 0.0011 | -0.0023 to 0.0047 | 0.0005 | 0.979 | 105 | -0.0002 | -0.0086 to 0.0084 | 0.0000 | 0.954 | fail |
| Own-fumble recovery rate, home minus road | spread | 207 | -0.0092 | -0.0242 to 0.0036 | -0.0045 | 0.963 | 100 | 0.0108 | -0.0031 to 0.0240 | 0.0054 | 0.864 | fail |
| Own-fumble recovery rate, home minus road | total | 208 | 0.0047 | -0.0057 to 0.0146 | 0.0023 | 0.860 | 102 | 0.0086 | -0.0097 to 0.0258 | 0.0043 | 0.972 | fail |
| Own-fumble recovery rate, home minus road | h2h | 208 | -0.0042 | -0.0106 to 0.0020 | -0.0018 | 0.979 | 101 | 0.0001 | -0.0027 to 0.0028 | 0.0000 | 0.954 | fail |
| Turnover margin per game, home minus road | spread | 207 | -0.0055 | -0.0134 to 0.0024 | -0.0028 | 0.963 | 102 | 0.0026 | -0.0052 to 0.0103 | 0.0013 | 0.864 | fail |
| Turnover margin per game, home minus road | total | 208 | -0.0041 | -0.0090 to 0.0009 | -0.0020 | 0.992 | 104 | -0.0027 | -0.0076 to 0.0021 | -0.0013 | 0.972 | fail |
| Turnover margin per game, home minus road | h2h | 208 | -0.0024 | -0.0059 to 0.0007 | -0.0009 | 0.979 | 103 | -0.0006 | -0.0020 to 0.0007 | -0.0003 | 0.954 | fail |
| Wins minus Pythagorean wins, home minus road | spread | 207 | -0.0003 | -0.0007 to 0.0002 | -0.0001 | 0.963 | 102 | 0.0001 | -0.0003 to 0.0005 | 0.0000 | 0.973 | fail |
| Wins minus Pythagorean wins, home minus road | total | 208 | -0.0004 | -0.0009 to 0.0003 | -0.0002 | 0.992 | 104 | 0.0002 | -0.0006 to 0.0009 | 0.0001 | 0.972 | fail |
| Wins minus Pythagorean wins, home minus road | h2h | 208 | -0.0001 | -0.0031 to 0.0028 | -0.0001 | 0.979 | 103 | 0.0028 | -0.0026 to 0.0077 | 0.0011 | 0.777 | fail |
| Close-game win rate minus a coin flip, home minus road | spread | 125 | 0.0021 | -0.0012 to 0.0051 | 0.0010 | 0.963 | 46 | 0.0045 | -0.0018 to 0.0104 | 0.0023 | — | fail |
| Close-game win rate minus a coin flip, home minus road | total | 126 | -0.0001 | -0.0010 to 0.0008 | -0.0001 | 0.992 | 46 | 0.0014 | -0.0005 to 0.0036 | 0.0007 | — | fail |
| Close-game win rate minus a coin flip, home minus road | h2h | 126 | 0.0025 | -0.0021 to 0.0069 | 0.0008 | 0.979 | 46 | 0.0025 | -0.0048 to 0.0092 | 0.0006 | — | fail |
| Two-minute EPA per play, home minus road | spread | 176 | -0.0049 | -0.0102 to 0.0002 | -0.0024 | 0.963 | 114 | -0.0018 | -0.0031 to -0.0004 | -0.0009 | 0.994 | fail |
| Two-minute EPA per play, home minus road | total | 177 | -0.0001 | -0.0022 to 0.0020 | -0.0001 | 0.992 | 119 | -0.0008 | -0.0029 to 0.0012 | -0.0004 | 0.972 | fail |
| Two-minute EPA per play, home minus road | h2h | 176 | -0.0097 | -0.0208 to 0.0013 | -0.0040 | 0.979 | 118 | -0.0053 | -0.0114 to 0.0008 | -0.0024 | 0.983 | fail |
| Time of possession, home minus road | spread | 271 | 0.0021 | -0.0003 to 0.0043 | 0.0011 | 0.963 | 161 | -0.0019 | -0.0070 to 0.0030 | -0.0010 | 0.994 | fail |
| Time of possession, home minus road | total | 272 | -0.0002 | -0.0012 to 0.0007 | -0.0001 | 0.992 | 168 | -0.0004 | -0.0009 to 0.0001 | -0.0002 | 0.972 | fail |
| Time of possession, home minus road | h2h | 271 | 0.0020 | -0.0010 to 0.0051 | 0.0008 | 0.979 | 167 | -0.0036 | -0.0083 to 0.0012 | -0.0016 | 0.983 | fail |
| Play count, home minus road | spread | 271 | 0.0001 | -0.0007 to 0.0009 | 0.0000 | 0.963 | 161 | -0.0005 | -0.0032 to 0.0021 | -0.0003 | 0.994 | fail |
| Play count, home minus road | total | 272 | -0.0004 | -0.0010 to 0.0002 | -0.0002 | 0.992 | 168 | -0.0003 | -0.0010 to 0.0004 | -0.0001 | 0.972 | fail |
| Play count, home minus road | h2h | 271 | 0.0008 | -0.0008 to 0.0025 | 0.0004 | 0.979 | 167 | -0.0016 | -0.0052 to 0.0020 | -0.0007 | 0.954 | fail |
| Neutral-situation pass rate, home minus road | spread | 242 | -0.0015 | -0.0080 to 0.0050 | -0.0008 | 0.963 | 147 | -0.0031 | -0.0084 to 0.0022 | -0.0015 | 0.994 | fail |
| Neutral-situation pass rate, home minus road | total | 243 | -0.0009 | -0.0034 to 0.0016 | -0.0005 | 0.992 | 154 | -0.0006 | -0.0017 to 0.0005 | -0.0003 | 0.972 | fail |
| Neutral-situation pass rate, home minus road | h2h | 242 | 0.0017 | -0.0029 to 0.0064 | 0.0008 | 0.979 | 153 | -0.0018 | -0.0076 to 0.0037 | -0.0008 | 0.954 | fail |
| Road false starts per game, in a dome | spread | 271 | -0.0026 | -0.0073 to 0.0019 | -0.0013 | 0.963 | 161 | 0.0007 | -0.0018 to 0.0033 | 0.0004 | 0.894 | fail |
| Road false starts per game, in a dome | total | 272 | -0.0004 | -0.0021 to 0.0012 | -0.0002 | 0.992 | 168 | -0.0007 | -0.0019 to 0.0005 | -0.0003 | 0.972 | fail |
| Road false starts per game, in a dome | h2h | 271 | -0.0028 | -0.0074 to 0.0015 | -0.0012 | 0.979 | 167 | 0.0007 | -0.0018 to 0.0033 | 0.0002 | 0.954 | fail |
| Thursday game after a Sunday game | spread | 271 | -0.0001 | -0.0006 to 0.0003 | -0.0001 | 0.963 | 161 | -0.0002 | -0.0011 to 0.0008 | -0.0001 | 0.994 | fail |
| Thursday game after a Sunday game | total | 272 | -0.0002 | -0.0006 to 0.0003 | -0.0001 | 0.992 | 168 | -0.0002 | -0.0004 to -0.0000 | -0.0001 | 0.972 | fail |
| Thursday game after a Sunday game | h2h | 271 | 0.0001 | -0.0007 to 0.0008 | 0.0000 | 0.979 | 167 | -0.0004 | -0.0015 to 0.0008 | -0.0001 | 0.954 | fail |
| Two or more time zones on a short week, home minus road | spread | 271 | -0.0001 | -0.0003 to 0.0001 | -0.0000 | 0.963 | 161 | 0.0000 | -0.0001 to 0.0002 | 0.0000 | 0.864 | fail |
| Two or more time zones on a short week, home minus road | total | 272 | -0.0003 | -0.0008 to 0.0002 | -0.0001 | 0.992 | 168 | -0.0001 | -0.0003 to 0.0001 | -0.0000 | 0.972 | fail |
| Two or more time zones on a short week, home minus road | h2h | 271 | -0.0004 | -0.0012 to 0.0004 | -0.0001 | 0.979 | 167 | 0.0003 | -0.0002 to 0.0009 | 0.0001 | 0.777 | fail |
| Long snapper or holder changed, road minus home | spread | 271 | -0.0004 | -0.0013 to 0.0004 | -0.0002 | 0.963 | 161 | -0.0002 | -0.0025 to 0.0019 | -0.0001 | 0.994 | fail |
| Long snapper or holder changed, road minus home | h2h | 271 | -0.0018 | -0.0069 to 0.0031 | -0.0008 | 0.979 | 167 | 0.0026 | -0.0039 to 0.0096 | 0.0012 | 0.888 | fail |
| Long snapper or holder changed, either team | total | 272 | 0.0029 | -0.0030 to 0.0083 | 0.0014 | 0.860 | 168 | -0.0056 | -0.0158 to 0.0043 | -0.0028 | 0.972 | fail |
| Stadium wind in earlier seasons, this month | total | 175 | -0.0009 | -0.0017 to -0.0001 | -0.0005 | 0.992 | 106 | -0.0001 | -0.0004 to 0.0002 | -0.0000 | 0.972 | fail |
| Stadium temperature in earlier seasons, this month | total | 175 | -0.0001 | -0.0009 to 0.0008 | -0.0000 | 0.992 | 106 | -0.0003 | -0.0014 to 0.0008 | -0.0001 | 0.972 | fail |
| Stadium rain rate in earlier seasons, this month | total | 20 | — | — | — | — | 25 | — | — | — | — | too few |
| Heat index, northern visitor in the south, weeks 1 to 4 | total | 272 | 0.0025 | 0.0006 to 0.0053 | 0.0012 | 0.567 | 167 | -0.0036 | -0.0108 to 0.0028 | -0.0017 | 0.972 | fail |
| Home kicker make rate from 50 or more yards | total | 202 | -0.0050 | -0.0099 to -0.0001 | -0.0025 | 0.992 | 135 | 0.0031 | -0.0019 to 0.0080 | 0.0015 | 0.972 | fail |
| Kicker long rate times stadium wind norm | total | 116 | 0.0009 | -0.0146 to 0.0153 | 0.0005 | 0.992 | 81 | 0.0141 | -0.0016 to 0.0309 | 0.0070 | 0.972 | fail |
| Prop yard lines divided by the game total | total | 26 | — | — | — | — | 34 | — | — | — | — | too few |
| Referee penalty count, earlier games | total | 264 | -0.0006 | -0.0018 to 0.0004 | -0.0003 | 0.992 | 65 | 0.0020 | -0.0005 to 0.0049 | 0.0010 | — | fail |
| Referee play count, earlier games | total | 264 | 0.0014 | -0.0008 to 0.0035 | 0.0007 | 0.754 | 65 | 0.0007 | -0.0047 to 0.0063 | 0.0004 | — | fail |
| Referee total versus the close, earlier games | total | 264 | -0.0008 | -0.0020 to 0.0004 | -0.0004 | 0.992 | 65 | -0.0014 | -0.0042 to 0.0011 | -0.0007 | — | fail |
| Referee home margin versus the close, earlier games | spread | 263 | -0.0002 | -0.0005 to 0.0000 | -0.0001 | 0.963 | 60 | 0.0001 | -0.0003 to 0.0006 | 0.0001 | — | fail |
| Referee home margin versus the close, earlier games | h2h | 263 | -0.0009 | -0.0025 to 0.0008 | -0.0004 | 0.979 | 65 | -0.0008 | -0.0030 to 0.0014 | -0.0003 | — | fail |
| Line move, close minus open | spread | 0 | — | — | — | — | 13 | — | — | — | — | too few |
| Line move, close minus open | total | 0 | — | — | — | — | 13 | — | — | — | — | too few |
| Line move, close minus open | h2h | 0 | — | — | — | — | 13 | — | — | — | — | too few |
| Line unchanged from open to close | spread | 0 | — | — | — | — | 13 | — | — | — | — | too few |
| Line unchanged from open to close | total | 0 | — | — | — | — | 13 | — | — | — | — | too few |
| Line unchanged from open to close | h2h | 0 | — | — | — | — | 13 | — | — | — | — | too few |
| Hours between the first and last saved quote | spread | 0 | — | — | — | — | 13 | — | — | — | — | too few |
| Hours between the first and last saved quote | total | 0 | — | — | — | — | 13 | — | — | — | — | too few |
| Hours between the first and last saved quote | h2h | 0 | — | — | — | — | 13 | — | — | — | — | too few |
| Line move in the last three hours | spread | 0 | — | — | — | — | 7 | — | — | — | — | too few |
| Line move in the last three hours | total | 0 | — | — | — | — | 7 | — | — | — | — | too few |
| Line move in the last three hours | h2h | 0 | — | — | — | — | 7 | — | — | — | — | too few |
| Observed wind, game day | total | 177 | 0.0038 | -0.0033 to 0.0108 | 0.0019 | — | 45 | -0.0012 | -0.0122 to 0.0095 | -0.0006 | — | not pre-kickoff |
| Observed temperature, game day | total | 177 | -0.0003 | -0.0026 to 0.0019 | -0.0002 | — | 45 | -0.0002 | -0.0039 to 0.0036 | -0.0001 | — | not pre-kickoff |
| Observed rain, game day | total | 252 | -0.0022 | -0.0120 to 0.0074 | -0.0010 | — | 153 | -0.0018 | -0.0142 to 0.0100 | -0.0009 | — | not pre-kickoff |
| Kicker long rate times observed wind | total | 126 | -0.0023 | -0.0068 to 0.0023 | -0.0011 | — | 31 | -0.0018 | -0.0074 to 0.0036 | -0.0009 | — | not pre-kickoff |
| Snap share, last 3 games versus earlier | prop | 928 | -0.0011 | -0.0038 to 0.0009 | -0.0006 | 0.994 | 62 | -0.0005 | -0.0008 to -0.0002 | -0.0003 | — | fail |
| Route share, last 3 games versus earlier | prop | 913 | -0.0001 | -0.0017 to 0.0014 | -0.0001 | 0.994 | 0 | — | — | — | — | fail |
| Air-yard share, last 3 games versus earlier | prop | 809 | -0.0009 | -0.0031 to 0.0008 | -0.0005 | 0.994 | 55 | -0.0056 | -0.0057 to -0.0055 | -0.0028 | — | fail |
| Target depth, earlier games | prop | 876 | -0.0029 | -0.0056 to -0.0005 | -0.0014 | 0.994 | 838 | -0.0004 | -0.0016 to 0.0008 | -0.0002 | 0.886 | fail |
| Target depth, last 3 versus earlier | prop | 703 | 0.0016 | -0.0040 to 0.0068 | 0.0008 | 0.994 | 43 | -0.0420 | -0.0902 to 0.0133 | -0.0197 | — | fail |
| Receiver YAC minus the defense YAC allowed | prop | 726 | -0.0085 | -0.0167 to -0.0017 | -0.0040 | 0.994 | 710 | 0.0024 | -0.0021 to 0.0074 | 0.0012 | 0.886 | fail |
| Running back share of goal-line carries | prop | 67 | — | — | — | — | 3 | 0.0547 | 0.0474 to 0.0584 | 0.0272 | — | too few |
| Number of books posting the prop | prop | 1117 | 0.0013 | -0.0013 to 0.0040 | 0.0007 | 0.994 | 1093 | -0.0006 | -0.0032 to 0.0019 | -0.0003 | 0.886 | fail |
| Prop line, close minus open | prop | 234 | -0.0015 | -0.0026 to -0.0003 | -0.0007 | 0.994 | 0 | — | — | — | — | fail |
| Prop line unchanged from open to close | prop | 234 | 0.0034 | -0.0065 to 0.0133 | 0.0016 | 0.994 | 0 | — | — | — | — | fail |
| Hours between the first and last saved prop quote | prop | — | — | — | — | — | — | — | — | — | — | unavailable |
| Prop line move in the last three hours | prop | — | — | — | — | — | — | — | — | — | — | unavailable |
| Player contract year | prop | 976 | -0.0009 | -0.0037 to 0.0021 | -0.0005 | 0.994 | 1008 | 0.0004 | -0.0003 to 0.0011 | 0.0002 | 0.886 | fail |
| Player on the road indoors | prop | 1117 | -0.0019 | -0.0058 to 0.0006 | -0.0009 | 0.994 | 1093 | -0.0005 | -0.0016 to 0.0004 | -0.0002 | 0.886 | fail |
| Player visiting Denver | prop | 1117 | -0.0033 | -0.0114 to 0.0000 | -0.0006 | 0.994 | 1093 | -0.0011 | -0.0033 to 0.0000 | -0.0005 | 0.886 | fail |
| Player on a short week | prop | 1117 | -0.0025 | -0.0081 to 0.0024 | -0.0012 | 0.994 | 1093 | -0.0002 | -0.0013 to 0.0005 | -0.0001 | 0.886 | fail |
| Player on a third straight road game | prop | 1117 | -0.0000 | -0.0000 to 0.0000 | -0.0000 | 0.994 | 1093 | -0.0069 | -0.0155 to -0.0008 | -0.0033 | 0.952 | fail |
| Player crossing two time zones on a short week | prop | 1117 | 0.0007 | 0.0000 to 0.0018 | 0.0003 | 0.994 | 1093 | -0.0000 | -0.0000 to 0.0000 | 0.0000 | 0.886 | fail |
| Player in week 1 to 3 | prop | 1102 | -0.0064 | -0.0130 to -0.0013 | -0.0029 | 0.994 | 1093 | -0.0000 | -0.0042 to 0.0039 | 0.0000 | 0.886 | fail |
| Passer EPA under pressure times opponent pressure rate | prop | 26 | -0.0044 | -0.0141 to 0.0048 | -0.0022 | — | 68 | -0.0010 | -0.0046 to 0.0025 | -0.0005 | — | too few |
| Teammate receivers out | prop | 1117 | -0.0015 | -0.0059 to 0.0015 | -0.0008 | 0.994 | 1093 | -0.0002 | -0.0011 to 0.0008 | -0.0001 | 0.886 | fail |
| This receiver is the questionable WR1 | prop | 1117 | — | — | — | — | 1093 | — | — | — | — | fail |
| This player is on a snap limit after a return | prop | 1117 | -0.0050 | -0.0189 to 0.0054 | -0.0006 | 0.994 | 1093 | -0.0000 | -0.0000 to 0.0000 | 0.0000 | 0.886 | fail |
| Prop line divided by the implied team total | prop | 1117 | -0.0006 | -0.0029 to 0.0014 | -0.0003 | 0.994 | 1093 | -0.0005 | -0.0017 to 0.0007 | -0.0003 | 0.886 | fail |
| Combined spread model | spread | 271 | 0.0002 | -0.0068 to 0.0071 | 0.0001 | 0.963 | 161 | 0.0049 | -0.0073 to 0.0176 | 0.0024 | 0.864 | fail |
| Combined total model | total | 272 | 0.0021 | -0.0022 to 0.0068 | 0.0010 | 0.860 | 168 | -0.0033 | -0.0116 to 0.0043 | -0.0016 | 0.972 | fail |
| Combined prop model | prop | 1102 | -0.0120 | -0.0223 to -0.0031 | -0.0058 | 0.994 | 1093 | 0.0000 | -0.0048 to 0.0050 | 0.0000 | 0.886 | fail |

## Prop stat versus the line

This is the correlation of the variable with stat minus line on the scored weeks. It is a description. The pass/fail above is the probability test.

- Snap share, last 3 games versus earlier, 2025: correlation with stat minus line -0.018 on 928 props.
- Snap share, last 3 games versus earlier, 2026: correlation with stat minus line 0.055 on 62 props.
- Route share, last 3 games versus earlier, 2025: correlation with stat minus line -0.002 on 913 props.
- Air-yard share, last 3 games versus earlier, 2025: correlation with stat minus line -0.068 on 809 props.
- Air-yard share, last 3 games versus earlier, 2026: correlation with stat minus line 0.165 on 55 props.
- Target depth, earlier games, 2025: correlation with stat minus line -0.025 on 876 props.
- Target depth, earlier games, 2026: correlation with stat minus line 0.028 on 838 props.
- Target depth, last 3 versus earlier, 2025: correlation with stat minus line -0.075 on 703 props.
- Target depth, last 3 versus earlier, 2026: correlation with stat minus line 0.177 on 43 props.
- Receiver YAC minus the defense YAC allowed, 2025: correlation with stat minus line -0.004 on 726 props.
- Receiver YAC minus the defense YAC allowed, 2026: correlation with stat minus line 0.052 on 710 props.
- Number of books posting the prop, 2025: correlation with stat minus line -0.018 on 1117 props.
- Number of books posting the prop, 2026: correlation with stat minus line -0.037 on 1093 props.
- Prop line, close minus open, 2025: correlation with stat minus line 0.001 on 234 props.
- Prop line unchanged from open to close, 2025: correlation with stat minus line 0.015 on 234 props.
- Player contract year, 2025: correlation with stat minus line 0.001 on 976 props.
- Player contract year, 2026: correlation with stat minus line 0.008 on 1008 props.
- Player on the road indoors, 2025: correlation with stat minus line -0.026 on 1117 props.
- Player on the road indoors, 2026: correlation with stat minus line 0.014 on 1093 props.
- Player visiting Denver, 2025: correlation with stat minus line -0.031 on 1117 props.
- Player visiting Denver, 2026: correlation with stat minus line -0.018 on 1093 props.
- Player on a short week, 2025: correlation with stat minus line -0.011 on 1117 props.
- Player on a short week, 2026: correlation with stat minus line 0.061 on 1093 props.
- Player on a third straight road game, 2025: correlation with stat minus line 0.021 on 1117 props.
- Player on a third straight road game, 2026: correlation with stat minus line -0.049 on 1093 props.
- Player crossing two time zones on a short week, 2025: correlation with stat minus line -0.032 on 1117 props.
- Player in week 1 to 3, 2025: correlation with stat minus line 0.027 on 1102 props.
- Player in week 1 to 3, 2026: correlation with stat minus line 0.054 on 1093 props.
- Passer EPA under pressure times opponent pressure rate, 2026: correlation with stat minus line 0.018 on 68 props.
- Teammate receivers out, 2025: correlation with stat minus line 0.006 on 1117 props.
- Teammate receivers out, 2026: correlation with stat minus line 0.023 on 1093 props.
- This player is on a snap limit after a return, 2025: correlation with stat minus line 0.007 on 1117 props.
- Prop line divided by the implied team total, 2025: correlation with stat minus line 0.064 on 1117 props.
- Prop line divided by the implied team total, 2026: correlation with stat minus line 0.006 on 1093 props.

## Closest calls that still failed

These had the smallest q-value in their market among rows with enough games. They did not pass.

- Indoor roof on the spread, 2026: q 0.041, log-loss change 0.0031. Still a fail.
- Rest days, home minus road on the total, 2025: q 0.567, log-loss change 0.0007. Still a fail.
- Rest days, home minus road on the h2h, 2026: q 0.020, log-loss change 0.0039. Still a fail.
- Target depth, earlier games on the prop, 2026: q 0.886, log-loss change -0.0004. Still a fail.

## Not testable with free saved data

- **coordinator_or_play_caller_change.** No free week-by-week coordinator file. A current staff list would use 2026 knowledge on earlier seasons, so it is not used. Head-coach and quarterback former-team games are tested instead.
- **qb_vs_former_coordinator.** Same gap: coordinator names are not in the saved schedule. Former team, for the quarterback and the head coach, is tested.
- **slot_vs_outside_coverage.** Play-by-play has no receiver alignment and no man/zone or slot-coverage chart. Depth charts list a nickel back, which almost every defense has, and that does not say how the slot was covered.
- **disguised_coverage.** No charted disguise or coverage shell. The rookie test uses the opponent's prior sack-or-hit rate as a pressure proxy, and the report names it that way.
- **bet_limit_or_late_limit_change.** Nothing saved records a book's bet limit. Late line moves are tested only where a saved quote changed in the last three hours.
- **public_vs_money_split.** The saved public splits are one fetch around November 22, 2026, not a week-by-week record for 2025 and 2026. One snapshot cannot be walk-forward tested.
- **contract_year_incentives_beyond_final_year.** No free source of playing-time incentives. The final year of a contract signed in an earlier calendar year is tested. Deals signed in the same calendar year are ignored so a later extension is not read backward.
- **Hours between the first and last saved prop quote.** No saved row had this number on the prop market.
- **Prop line move in the last three hours.** No saved row had this number on the prop market.

## Price used as the close

Closing chance, in order: Pinnacle no-vig when a saved two-sided close exists, else the median saved book, else the nflverse consensus close for games and the Endzone consensus or fair price for props. Counts: book median: 245; endzone consensus: 357; endzone fair: 1134; nflverse consensus: 15436; pinnacle: 752. Kalshi: 0.

## Research log

Nothing passed, so no research log was added and no served chance was changed.

## Rebuild

```
python tools/residual_search.py
```

The fit reads nflverse (CC BY 4.0) into `model/.cache/residual/`, the saved closes under `assets/`, and the Endzone prop pull already used for the 1,453-prop check when that folder is on the machine. It does not call The Odds API. `hosting/worker.mjs` is not part of this search.
