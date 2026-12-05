import json, os, time, pandas as pd
from fetch_weather import COORDS, get
URL='https://previous-runs-api.open-meteo.com/v1/forecast'
V=['wind_speed_10m','wind_gusts_10m','temperature_2m','precipitation']
g=pd.read_csv('../games.csv')
g=g[g.home_score.notna()&(g.season>=2024)&g.game_type.isin(['REG','WC','DIV','CON','SB'])&(g.roof=='outdoors')&g.stadium_id.isin(COORDS)]
os.makedirs('cache_prev',exist_ok=True)
for (sid,season),d in g.groupby(['stadium_id','season']):
    path=f'cache_prev/{sid}_{season}.json'
    if os.path.exists(path): continue
    lat,lon=COORDS[sid]
    p=dict(latitude=lat,longitude=lon,start_date=d.gameday.min(),end_date=(pd.Timestamp(d.gameday.max())+pd.Timedelta(days=1)).strftime('%Y-%m-%d'),
      hourly=','.join(f'{v}_previous_day1' for v in V)+','+','.join(V),models='ecmwf_ifs025',temperature_unit='fahrenheit',wind_speed_unit='mph',timezone='UTC')
    try: r=get(URL,p)
    except Exception as e: print('fail',sid,season,e); continue
    json.dump(r['hourly'],open(path,'w')); time.sleep(0.5)
print('done')
