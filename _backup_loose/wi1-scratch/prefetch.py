"""Build main's v2 rows once (free nflverse + Open-Meteo archive) and pickle them."""
import pickle, sys, time
from pathlib import Path
ROOT = Path("/workspace/coach-devloop/wi1")
sys.path.insert(0, str(ROOT / "model"))
import train
from nfl_model import build_rated_games, walk_forward
from nfl_model_v2 import assemble_v2
from weather import historical_weather
t = time.time()
schedule = train.load_schedule()
latest = int(schedule["season"].max())
seasons = list(range(train.FIRST_SEASON, latest + 1))
offense = train.load_offense(seasons)
outs = train.load_outs(seasons)
team_games, games = train.assemble(schedule, offense, outs)
print("games", len(games), time.time() - t, flush=True)
snaps = train.acquire_snaps(seasons)
extra = train._lookup(schedule)
kept = {g.game_id for g in games}
weather = historical_weather(train.weather_rows(extra, kept), train.CACHE / "weather")
print("weather", train.weather_counts(weather), flush=True)
contexts = train.attach_longitudes(train.contexts_for(games, extra, weather), extra, train.CACHE / "weather")
quarterbacks = train.load_quarterbacks(train.CACHE, seasons)
detailed = train.load_out_players(train.CACHE, seasons)
built, live = assemble_v2(contexts, quarterbacks, snaps, detailed)
print("v2 rows", len(built), time.time() - t, flush=True)
with open("/workspace/coach-devloop/wi1-scratch/v2rows.pkl", "wb") as f:
    pickle.dump({"built": built, "extra": extra, "weather": weather}, f)
print("done", time.time() - t, flush=True)
