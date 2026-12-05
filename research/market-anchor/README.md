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
  toward Coach's ratings line. The slope is 0.15 points per point of gap and
  the correlation is 0.29. When the gap was at least 1.5 points, 45% of lines
  moved toward Coach and 22% moved away. That movement was not enough to pay
  for the price. Closing-line value of taking Coach's side at the open was
  -0.6% on the spread (90% range -2.0% to +0.8%, n=123), +0.3% on the
  moneyline (-1.8% to +2.4%) and -4.2% on the total (-5.9% to -2.5%). Spread
  and total CLV is approximate: it moves the close back to the opening number
  with a normal curve.
- Scored by Brier, the ratings line hurt at the open by about the same amount
  as at the close. It is not more useful early.
- 2026: no time-stamped weekly opener, so **unavailable**. The DraftKings
  numbers in `results.json` (`unverifiedDraftKingsOpen`) look very strong,
  but they are probably look-ahead lines posted before games the ratings
  already used. Do not use them.
- Midweek: price snapshots exist only for 2026 weeks 11 to 13 (29 games),
  so midweek is **unavailable** in practice. Between the first and last saved
  snapshot, 41% of spreads moved toward the ratings line and 28% moved away.

Worth logging: in 2025 the opener drifted toward Coach's ratings line, but
not far enough to beat the vig. A live log of the open-to-close move,
starting next week with saved time stamps, is the only way to test this on
2026-style data.

## Caveats

- Coach v2 uses the actual starting QB and the final injury report. Both are
  normally known before kickoff.
- Many ideas were tried here (about 30 method-market pairs), so a two-season
  win with gains this small could be luck.
- The live 2026 scorecard (weeks 11 to 13) still shows Coach's totals behind
  the book over 25 lines.

## Registry

Every entry is under `research.marketAnchor` in
`research/feature-registry.json`. Each one is `candidate` or `rejected`, and
none is served. `tools/feature_gate.py` now keeps the `research` block when
it rewrites the file.
