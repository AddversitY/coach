"""Fetch hourly archived weather (Open-Meteo, free, non-commercial) for each outdoor NFL stadium-season."""
import json, os, sys, time, urllib.request, urllib.parse
import pandas as pd
COORDS={'BAL00':(39.2780,-76.6227),'BOS00':(42.0909,-71.2643),'BUF00':(42.7738,-78.7870),'CAR00':(35.2258,-80.8528),
'CHI98':(41.8623,-87.6167),'CIN00':(39.0954,-84.5160),'CLE00':(41.5061,-81.6995),'DEN00':(39.7439,-105.0201),
'GNB00':(44.5013,-88.0622),'JAX00':(30.3239,-81.6373),'KAN00':(39.0489,-94.4839),'LAX97':(33.8644,-118.2611),
'LAX99':(34.0141,-118.2879),'MIA00':(25.9580,-80.2389),'MIN98':(44.9764,-93.2247),'NAS00':(36.1665,-86.7713),
'NYC01':(40.8135,-74.0745),'OAK00':(37.7516,-122.2005),'PHI00':(39.9008,-75.1675),'PIT00':(40.4468,-80.0158),
'SDG00':(32.7831,-117.1196),'SEA00':(47.5952,-122.3316),'SFO00':(37.7136,-122.3862),'SFO01':(37.4030,-121.9700),
'TAM00':(27.9759,-82.5033),'WAS00':(38.9076,-76.8645)}
HIST='https://archive-api.open-meteo.com/v1/archive'
FCST='https://historical-forecast-api.open-meteo.com/v1/forecast'
VARS='temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation,snowfall'
def get(url,params,tries=6):
    q=url+'?'+urllib.parse.urlencode(params)
    for i in range(tries):
        try:
            return json.load(urllib.request.urlopen(q,timeout=90))
        except Exception as e:
            time.sleep(5*(i+1)); err=e
    raise err
def main(kind):
    g=pd.read_csv('../games.csv')
    g=g[g.home_score.notna()&(g.season>=2010)&g.game_type.isin(['REG','WC','DIV','CON','SB'])&(g.roof=='outdoors')&g.stadium_id.isin(COORDS)]
    os.makedirs(f'cache_{kind}',exist_ok=True)
    for (sid,season),d in g.groupby(['stadium_id','season']):
        path=f'cache_{kind}/{sid}_{season}.json'
        if os.path.exists(path): continue
        a=d.gameday.min(); b=d.gameday.max()
        lat,lon=COORDS[sid]
        p=dict(latitude=lat,longitude=lon,start_date=a,end_date=b,hourly=VARS,temperature_unit='fahrenheit',wind_speed_unit='mph',timezone='UTC')
        if kind=='fc':
            if season<2022: continue
            b2=(pd.Timestamp(b)+pd.Timedelta(days=1)).strftime('%Y-%m-%d'); p['end_date']=b2
        else:
            p['end_date']=(pd.Timestamp(b)+pd.Timedelta(days=1)).strftime('%Y-%m-%d')
        # skip dates not yet available
        try:
            r=get(HIST if kind=='hist' else FCST,p)
        except Exception as e:
            print('fail',sid,season,e); continue
        json.dump(r['hourly'],open(path,'w')); time.sleep(0.4)
    print('done',kind)
if __name__=='__main__': main(sys.argv[1])
