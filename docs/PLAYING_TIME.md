# Playing time

Checked again December 5, 2026, on the files through December 3. The question was whether free snap, route, and injury-role information should move the yard and reception projection. The card already uses the player's own recent target share, carry share, or dropback share. This test puts nflverse playing time on top of that card. It does not replace the card. A lower score is a closer chance or a closer yardage number. It is a comparison, not a pick, and it is not a betting edge.

## What the test added

The shares are the derived file `assets/prop-usage.json`, built from public nflverse releases (CC BY 4.0). No new feed and no account.

- Snap share, from snap counts.
- Route share: the share of team dropbacks on which the player was on the field. That file exists for 2023–2025. 2026 route share is unavailable because participation was not published. A receiver week with no route share uses snap share when a snap share exists. If neither share exists, the projection stays on the current card.
- Target share and carry share stay the card's own recent volume. They move only when a teammate is newly listed Out. The teammate has to have played the team's previous game and to have had a real target share or carry share. Part of that share is split by playing time and shrunk toward no extra share. A quarterback listed Out moves the other quarterback's dropback share part of the way toward a starter's share, then shrinks it. When that teammate is no longer listed Out, the recent share is pulled back toward the games they played.

The Out list is `assets/nfl-outs.json`, the nflverse weekly report, used as the pregame list. Doubtful and questionable are not Out. The box score of the week being scored is not an input. Every playing-time input is an earlier week.

The sizes were written down before this run. They are the constants in `lib/domain/playing_time.dart`. They were not searched on 2025 or 2026.

## The walk-forward

Same player-games as the card. To score a week, only earlier weeks are used. The line is last season's median. The anchor is a fair 50%, because this repo does not have two-sided 2025 prop prices. The shown chance is the card's curve, the 32-game shrink, and the gap cap. Projection error is the average of |projection − actual| divided by a fixed scale: passing yards 70, rushing yards 25, receiving yards 30, receptions 2. Each prop counts once. Lower is closer. 2024 is context. It is not the adoption test.

The current row is the card as it stands: recent games weighted more, lognormal yards, and the unit matchup. The November 22 check used a shorter 2026 file (3,972 games) and playing time was farther on projection error that week, so the flag stayed off. This table is the December 5 re-run.

| Season | Path | Games | Brier | Log loss | Projection error |
| --- | --- | ---: | ---: | ---: | ---: |
| 2024 | Current card | 6,996 | 0.234314 | 0.661476 | 0.855433 |
| 2024 | Playing time | 6,996 | 0.233493 | 0.659812 | 0.852838 |
| 2025 | Current card | 6,924 | 0.228907 | 0.650183 | 0.832633 |
| 2025 | Playing time | 6,924 | 0.227784 | 0.647891 | 0.828710 |
| 2026 | Current card | 4,722 | 0.235085 | 0.662898 | 0.855433 |
| 2026 | Playing time | 4,722 | 0.234517 | 0.661737 | 0.854062 |

Mean absolute error, in yards or catches:

| Season | Stat | Games | Current | Playing time |
| --- | --- | ---: | ---: | ---: |
| 2024 | Passing yards | 447 | 70.9864 | 70.7346 |
| 2024 | Rushing yards | 1,129 | 23.8526 | 23.7588 |
| 2024 | Receiving yards | 2,601 | 22.9927 | 22.9837 |
| 2024 | Receptions | 2,819 | 1.7458 | 1.7376 |
| 2025 | Passing yards | 477 | 69.2545 | 69.1718 |
| 2025 | Rushing yards | 1,142 | 23.0125 | 22.9468 |
| 2025 | Receiving yards | 2,640 | 22.4965 | 22.4289 |
| 2025 | Receptions | 2,665 | 1.6978 | 1.6846 |
| 2026 | Passing yards | 342 | 67.7391 | 67.5454 |
| 2026 | Rushing yards | 761 | 23.3916 | 23.1871 |
| 2026 | Receiving yards | 1,807 | 23.3748 | 23.3960 |
| 2026 | Receptions | 1,812 | 1.7532 | 1.7526 |

Playing time moved 3,214 of 6,924 games in 2025 and 2,265 of 4,722 games in 2026. Route share was the playing-time series on 5,286 games in 2025 and on 854 games in 2026. Snap share was the series on 1,580 games in 2025 and on 3,716 games in 2026. Playing time was unavailable on 58 games in 2025 and on 152 games in 2026; those projections stay on recent usage. Route share was unavailable on 19 games in 2025 and on 2,765 games in 2026.

Brier, log loss, and projection error were all lower in both 2025 and 2026. That is the rule, so the weekly refit turns `playingTimeAdopted` on. 2024 is context and was also closer. Receiving yards in 2026 were a little farther (23.3960 versus 23.3748). The rule is the three scores above, not every stat. A later week that stops winning both seasons turns the flag off again, and the card goes back to the current projection.

The prop card and Coach's answer read the flag. When it is on, the projection is multiplied by the playing-time factor before the chance is capped. When snap share and route share are missing, the card says unavailable and keeps the recent-usage number. This is a comparison, not a pick.

Re-run from the repository root:

```bash
flutter test test/playing_time_test.dart --name walk-forward
```

`tools/playing_time_walkforward.dart` prints the same report. The Tuesday, Wednesday, and Friday refit records the flag before the app tests, and only when it is not a pull request:

```bash
WRITE_PLAYING_TIME=1 flutter test test/playing_time_test.dart --name "records the playing-time flag"
```

That sets `playingTimeAdopted` and `assets/playing-time.json` from the result. The app imports Flutter, so this runs as a Flutter test rather than `dart run`.
