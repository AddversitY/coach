"""Bettable version: use the day-before forecast (ECMWF, Open-Meteo previous-runs archive) instead of the weather that actually happened.
Thresholds are frozen from 2010-2023 actual-weather history; the forecast archive only exists from 2024, so 2024, 2025 and 2026 are all out of sample."""
import json, os, numpy as np, pandas as pd
from common import *
from build_wx import feats
g=pd.read_csv('wx.csv'); g['under']=np.sign(g.total_line-g.final)
prev={}
for f in os.listdir('cache_prev'):
    sid,season=f[:-5].split('_'); h=json.load(open(f'cache_prev/{f}'))
    prev[(sid,int(season))]=pd.DataFrame({'wind_speed_10m':h['wind_speed_10m_previous_day1'],'wind_gusts_10m':h['wind_gusts_10m_previous_day1'],'temperature_2m':h['temperature_2m_previous_day1'],'precipitation':h['precipitation_previous_day1'],'snowfall':0.0},index=pd.to_datetime(h['time'],utc=True))
raw=pd.read_csv('../games.csv')[['game_id','stadium_id']]
g=g.merge(raw,on='game_id')
rows=[]
for r in g.itertuples():
    k=(r.stadium_id,r.season)
    if k in prev:
        when=pd.Timestamp(f'{r.gameday} {r.gametime}').tz_localize('America/New_York').tz_convert('UTC'); rows.append(feats(prev[k],when)[:4])
    else: rows.append([np.nan]*4)
g[['pf_wind','pf_gust','pf_temp','pf_precip']]=rows
g=g[g.season>=2024]
g['period']=g.season.astype(str)
ok=g.dropna(subset=['pf_wind'])
cmp=dict(n=int(len(ok)),corrDayBeforeVsActualWind=round(float(ok.pf_wind.corr(ok.om_wind)),3),meanDayBeforeWind=round(float(ok.pf_wind.mean()),2),meanActualWind=round(float(ok.om_wind.mean()),2),
  corrTemp=round(float(ok.pf_temp.corr(ok.om_temp)),3),corrPrecip=round(float(ok.pf_precip.corr(ok.om_precip)),3))
RULES={'day-before forecast wind >= 8 mph':lambda d:d.pf_wind>=8,'day-before forecast wind >= 10 mph':lambda d:d.pf_wind>=10,'day-before forecast wind >= 12 mph':lambda d:d.pf_wind>=12,'day-before forecast wind >= 15 mph':lambda d:d.pf_wind>=15,
 'day-before forecast gust >= 25 mph':lambda d:d.pf_gust>=25,'day-before forecast gust >= 30 mph':lambda d:d.pf_gust>=30,
 'day-before forecast rain >= 1 mm in 3h':lambda d:d.pf_precip>=1,'day-before forecast rain >= 3 mm in 3h':lambda d:d.pf_precip>=3,
 'day-before forecast cold <= 32 F':lambda d:d.pf_temp<=32,
 'day-before forecast calm (wind < 6, dry)':lambda d:(d.pf_wind<6)&(d.pf_precip<0.1),
 'ALL outdoor games with a day-before forecast':lambda d:d.pf_wind>=0}
def ur(d):
    r=rate_row((d.under==1).sum(),(d.under==-1).sum(),(d.under==0).sum()); r['resid']=boot_mean(d.resid); return r
def ov(d):
    r=rate_row((d.under==-1).sum(),(d.under==1).sum(),(d.under==0).sum()); return r
res={}
for k,f in RULES.items():
    res[k]={}
    for per in ['2024','2025','2026','2025+2026','2024-2026']:
        d=ok[ok.period.isin(per.replace('+',' ').replace('2024-2026','2024 2025 2026').split())] if per!='2025+2026' else ok[ok.season>=2025]
        d=d[f(d).fillna(False)]
        res[k][per]={'under':ur(d),'over':ov(d)}
# season-by-season walk-forward inside the forecast archive: pick wind threshold on prior weeks only (min 40 games)
d=ok.sort_values(['season','week']).copy(); d['wkey']=d.season*100+d.week
grid=[8,10,12,14,16]; bets=[]
for wk in sorted(d.wkey.unique()):
    tr=d[d.wkey<wk]; te=d[d.wkey==wk]; best=None
    for T in grid:
        s=tr[tr.pf_wind>=T]; w=(s.under==1).sum(); l=(s.under==-1).sum()
        if w+l<40: continue
        if best is None or w/(w+l)>best[1]: best=(T,w/(w+l))
    if best is None or best[1]<=BE: continue
    b=te[te.pf_wind>=best[0]].copy(); bets.append(b)
wfres={}
if bets:
    b=pd.concat(bets)
    for per,x in [('2025',b[b.season==2025]),('2026',b[b.season==2026]),('2024 (after first 40 bets of history)',b[b.season==2024]),('2024-2026',b)]:
        wfres[per]=ur(x)
out=dict(comparison=cmp,fixedRules=res,walkForwardWindFromForecast=wfres)
json.dump(out,open('forecast_results.json','w'),indent=1,default=float)
print(cmp)
for k,v in res.items():
    print(k)
    for per,x in v.items():
        u=x['under']; print('   ',per,'n',u['n'],'under',u['rate'],(u['low'],u['high']),'roi',u['roi'],'resid',u['resid']['mean'])
print(json.dumps(wfres,indent=0)[:2000])
