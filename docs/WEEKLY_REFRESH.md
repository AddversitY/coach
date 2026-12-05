# Weekly refresh of every rating (Dec 5, 2026)

Vincent's rule: Coach adjusts its rating of every team and player each week, when the games say it should. This page says what runs, when, and how a stale file gets noticed. Everything here is free (nflverse, GitHub Actions, the built-in GitHub token). No key is used. This is a comparison, not a pick.

## What was wrong (found Dec 5)

- `Refresh research evidence` (daily) failed on every run from Nov 23 to Dec 5. First the app's Flutter tests failed after the data was built, so nothing was saved. Then one GitHub download answered `HTTP 618 jwt:expired` (Nov 30). From Dec 1 a price test that depended on today's calendar month failed (`test_line_timing`). Nobody was told. Box scores, final scores, snaps and the parlay report stayed at Nov 19.
- The Tuesday `Coach's Line` refit read those stale files, so the game score, workload, production and team efficiency models were all fit through Nov 19. Only `train.py` and the Elo ratings read fresh nflverse files.
- Four inputs were never on a schedule: `nfl-outs.json` and `prop-usage.json` (hand built, last Nov 21), the player efficiency / injury / rest / weather gate (`research/feature-registry.json`, run by hand), and nothing watched whether any of it was current.
- `model/elo_data.py` swallowed every download error, so one bad download could silently drop the newest season from the Elo ratings.

## Schedule now

| Job | When (UTC) | What |
| --- | --- | --- |
| `refresh-evidence.yml` | daily 10:00, Tuesday 22:00 | Box scores, final scores, snaps, injuries, parlay report, Out lists. Saves right after the batch checks pass; the app checks run after. Only the refresh tests gate it. |
| `nfl-model.yml` (Coach's Line) | Tuesday 14:00 always; Wednesday and Friday 14:00 only if a file is behind | Refresh evidence, refit Coach's Line and the margin curve, game / workload / production / team efficiency models, points Elo and player ratings, Out lists, usage shares, and the feature gate. Then `tools/check_freshness.py`. |
| `news-watch.yml` | every 10 min | Starters out (ESPN), backups, Kalshi, hourly wind. |
| `price-history.yml`, `niche-watch.yml` | every 30 min, hourly | Prices, closes, scorecard, signals. |
| `data-freshness.yml` (new) | daily 11:30 | Compares every file with the newest finished game and checks the jobs above. Opens one issue, "Coach data is behind", and turns red. Closes it when current. |

Walk-forward: Coach's Line, the margin curve, the points Elo and every player rate use only games before the game being rated (see `docs/MODEL.md`, `docs/ELO_RATINGS.md`, `model/player_efficiency.py`). A weekly refit refits the same promoted parameters on one more week. It does not add or promote anything.

After the Out list and the usage shares are rebuilt, the same refit runs the playing-time walk-forward and sets `playingTimeAdopted` from it (`WRITE_PLAYING_TIME=1 flutter test test/playing_time_test.dart --name "records the playing-time flag"`). The flag is on only when playing time is closer on Brier, log loss, and projection error in both 2025 and 2026. If a later week stops winning both seasons, the flag turns off and the prop card goes back to the current projection. See `docs/PLAYING_TIME.md`.

## The gate still decides

`tools/feature_gate.py` now re-runs every week. If a feature's status (promoted or rejected) would change, the job stops with an error and saves nothing, so a person reads the result first. On Dec 5 the promoted list was unchanged: only `travel_zones`. Player efficiency, injury, rest (other than travel zones) and weather features stay rejected and have zero weight in the served chance. They are still computed every week and shown with a wider band when one is missing.

## What counts as stale

After a game finishes the free feeds get two days. After that, a file whose date is older than that game is stale (before that it shows "pending"). Out of season nothing is flagged. A value that cannot be read is "unavailable", never filled in. The jobs are flagged if their last success is older than: 3 h (news, prices), 6 h (niche), 36 h (evidence), 8 days (weekly refit), or if three runs in a row failed.

## Not covered (by design)

- Depth charts are not stored or used by Coach. Starters come from recent snaps (Elo ratings, usage shares) and the live ESPN injury feed.
- `assets/wind-forecast.json` is a one-time backtest report, not a live input. Live wind is `assets/weather-watch.json`.
- Practice reports arrive inside the nflverse injury file (`nfl-matchup.json`) and the ESPN feed; they are refreshed with those.
