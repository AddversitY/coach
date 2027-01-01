"""Local cache only: v1 and v2 week walk-forward, per-season scores and fold params."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from base_loaders import load_schedule_cached, load_offense_cached, load_outs_cached
from build_features import attach_longitudes, contexts_for, load_outs as load_out_players, load_quarterbacks, load_snaps, weather_rows, _lookup
from nfl_model_v2 import assemble_v2, walk_forward_v2, adopt_v2
from nfl_model import walk_forward
from gate_math import season_scores_json
from train import CACHE, FIRST_SEASON, assemble, build_rated_games
from weather import historical_weather

out = Path(sys.argv[1])
schedule = load_schedule_cached()
seasons = list(range(FIRST_SEASON, int(schedule["season"].max()) + 1))
offense = load_offense_cached(seasons)
outs = load_outs_cached(seasons)
team_games, games = assemble(schedule, offense, outs)
rated = build_rated_games(team_games, games)
v1 = walk_forward(rated)
snaps = load_snaps(CACHE, seasons)
extra = _lookup(schedule)
kept = {g.game_id for g in games}
weather = historical_weather(weather_rows(extra, kept), CACHE / "weather")
contexts = attach_longitudes(contexts_for(games, extra, weather), extra, CACHE / "weather")
built, _ = assemble_v2(contexts, load_quarterbacks(CACHE, seasons), snaps, load_out_players(CACHE, seasons))
v2 = walk_forward_v2(built)
v1s, v2s = season_scores_json(v1.season_scores), season_scores_json(v2.season_scores)
adopt = adopt_v2(v1_brier=v1.brier, v1_log_loss=v1.log_loss, v2_brier=v2.brier, v2_log_loss=v2.log_loss,
                 games=v2.brier_count, v1_seasons=v1s, v2_seasons=v2s)
adopt_pooled = adopt_v2(v1_brier=v1.brier, v1_log_loss=v1.log_loss, v2_brier=v2.brier, v2_log_loss=v2.log_loss,
                 games=v2.brier_count, v1_seasons=v2s and {k: {**v, 'brier': 1, 'logLoss': 9} for k, v in v2s.items()}, v2_seasons=v2s)
doc = {"v1": {"brier": v1.brier, "logLoss": v1.log_loss, "seasons": v1s},
       "v2": {"brier": v2.brier, "logLoss": v2.log_loss, "n": v2.brier_count, "seasons": v2s},
       "adoptEachSeason": adopt, "adoptPooledOnly": adopt_pooled,
       "finalScales": v2.scales.__dict__, "coverPlatt": v2.cover_platt, "totalPlatt": v2.total_platt,
       "foldParams": v2.fold_params,
       "predictions": [p.__dict__ for p in v2.predictions if p.season >= 2025]}
out.write_text(json.dumps(doc, indent=1, default=str))
print(json.dumps({k: doc[k] for k in ("v1", "v2", "adoptEachSeason", "adoptPooledOnly", "finalScales", "coverPlatt", "totalPlatt")}, indent=1, default=str))
