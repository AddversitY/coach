# Step 6 — International travel

**Rejected for both markets.** Both scores improved in 2025 and worsened in 2026. The incumbent remains in place. This is a comparison, not a pick.

| Market | Season | Paired games | Candidate Brier | Main Brier | Candidate log loss | Main log loss |
|---|---:|---:|---:|---:|---:|---:|
| Spread | 2025 | 271 | 0.2501282302487863 | 0.25015903589901256 | 0.6934038325658481 | 0.693465499329157 |
| Spread | 2026 | 187 | 0.24953453715161647 | 0.24943647745906175 | 0.6922160670944868 | 0.69201989305747 |
| Moneyline | 2025 | 271 | 0.21228645087246029 | 0.21240649353330568 | 0.6098022315035276 | 0.610043383595863 |
| Moneyline | 2026 | 193 | 0.21209106849711326 | 0.21175458255989643 | 0.6129162982283094 | 0.6122203433772233 |

Run `python3 tools/accuracy_scorecard.py --travel-experiment` at base e22fe9d with the step 6 changes. The offline replay uses tools/nfl-games-source.csv, assets/closing-lines.json and the saved weekly v2 fits in assets/nfl-model.json. It holds the published scales, calibration and caps fixed to isolate travel in the main scorecard's rest-and-travel forecasts. No retraining or changes to published outputs. Each fit trained only on earlier weeks. The test checks identical decided game IDs and outcomes within each market and excludes pushes. It calls model/gate_math.py beats_main_each_season on unrounded scores with the default 80-game minimum.

The candidate uses the visitor's earlier domestic home base and the game venue. A neutral site cannot update a base. The nflverse CSV lists domestic stadiums for the seven 2025 neutral games, so their venue names come from the [NFL's pre-season schedule](https://media.nfl.com/news-and-releases/international/nfl-announces-schedule-for-2025-international-games). Only existing stadium coordinates were used. Dublin and Berlin coordinates were unavailable and received no travel adjustment, as in main. Estadio Banorte shares nflverse ID MEX00 with Azteca Stadium. The travel input changed for five games in 2025 and nine in 2026.
