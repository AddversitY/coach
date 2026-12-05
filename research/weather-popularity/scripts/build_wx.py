"""Join nflverse outdoor games with Open-Meteo hourly weather (actual and archived forecast) and SBRO opening totals."""
import json, os, numpy as np, pandas as pd
from fetch_weather import COORDS
def load(kind):
    out={}
    d=f'cache_{kind}'
    for f in os.listdir(d):
        sid,season=f[:-5].split('_'); h=json.load(open(f'{d}/{f}'))
        t=pd.to_datetime(h['time'],utc=True)
        out[(sid,int(season))]=pd.DataFrame({k:h[k] for k in h if k!='time'},index=t)
    return out
def feats(df,when):
    # wind/temp over the 3 hours from kickoff hour; precip & snow over the 3 hours after (hourly totals cover the previous hour)
    h0=when.floor('h')
    w=df.loc[h0:h0+pd.Timedelta(hours=2)]; p=df.loc[h0+pd.Timedelta(hours=1):h0+pd.Timedelta(hours=3)]
    if len(w)<2: return [np.nan]*5
    return [w.wind_speed_10m.mean(),w.wind_gusts_10m.max(),w.temperature_2m.mean(),p.precipitation.sum(),p.snowfall.sum()]
def build():
    g=pd.read_csv('../games.csv')
    g=g[g.home_score.notna()&(g.season>=2010)&g.game_type.isin(['REG','WC','DIV','CON','SB'])&(g.roof=='outdoors')&g.stadium_id.isin(COORDS)].copy()
    g=g[g.total_line.notna()&g.spread_line.notna()]
    hist=load('hist'); fc=load('fc')
    rows=[]
    for r in g.itertuples():
        when=pd.Timestamp(f'{r.gameday} {r.gametime}').tz_localize('America/New_York').tz_convert('UTC')
        a=feats(hist[(r.stadium_id,r.season)],when) if (r.stadium_id,r.season) in hist else [np.nan]*5
        b=feats(fc[(r.stadium_id,r.season)],when) if (r.stadium_id,r.season) in fc else [np.nan]*5
        rows.append(a+b)
    cols=['om_wind','om_gust','om_temp','om_precip','om_snow','fc_wind','fc_gust','fc_temp','fc_precip','fc_snow']
    w=pd.DataFrame(rows,columns=cols,index=g.index)
    g=pd.concat([g,w],axis=1)
    g['final']=g.home_score+g.away_score
    g['resid']=g.final-g.total_line
    o=pd.read_csv('../sbr_odds.csv')[['game_id','openTotal','closeTotal']]
    g=g.merge(o,on='game_id',how='left')
    g['wkey']=g.season*100+g.week
    keep=['game_id','season','week','game_type','gameday','gametime','away_team','home_team','away_score','home_score','result','final','total_line','spread_line','resid','roof','temp','wind','openTotal','closeTotal']+cols
    g[keep].to_csv('wx.csv',index=False)
    return g
if __name__=='__main__':
    g=build(); print(len(g)); print(g[['om_wind','temp','om_temp','wind','fc_wind']].describe())
