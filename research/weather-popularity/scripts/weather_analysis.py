import json, numpy as np, pandas as pd
from common import *
g=pd.read_csv('wx.csv')
g['under']=np.sign(g.total_line-g.final)   # +1 under wins, -1 over wins, 0 push
g['wkey']=g.season*100+g.week
g['favside']=np.sign(g.spread_line)        # +1 home favored
g['favcover']=np.where(g.favside==0,np.nan,g.favside*np.sign(g.result-g.spread_line))  # +1 favorite covers
g['favmargin']=g.favside*(g.result-g.spread_line)
g['period']=np.where(g.season<=2024,'2015-2024',g.season.astype(str))
g.loc[g.season<2015,'period']='2010-2014 (training only)'
POST=g.game_type!='REG'
def ur(d):
    w=(d.under==1).sum(); l=(d.under==-1).sum(); return rate_row(w,l,(d.under==0).sum())
def desc(d):
    r=ur(d); r['resid']=boot_mean(d.resid); return r
def cover(d):
    w=(d.favcover==-1).sum(); l=(d.favcover==1).sum()   # bet underdog
    r=rate_row(w,l,(d.favcover==0).sum()); r['favMargin']=boot_mean(d.favmargin); return r
# ---------- fixed-threshold descriptive tables ----------
RULES={
 'nflverse wind >= 10 mph':lambda d:d.wind>=10,
 'nflverse wind >= 15 mph':lambda d:d.wind>=15,
 'nflverse wind >= 20 mph':lambda d:d.wind>=20,
 'Open-Meteo wind >= 10 mph':lambda d:d.om_wind>=10,
 'Open-Meteo wind >= 15 mph':lambda d:d.om_wind>=15,
 'Open-Meteo wind >= 20 mph':lambda d:d.om_wind>=20,
 'Open-Meteo gust >= 30 mph':lambda d:d.om_gust>=30,
 'Open-Meteo gust >= 40 mph':lambda d:d.om_gust>=40,
 'cold: temp <= 32 F':lambda d:d.om_temp<=32,
 'cold: temp <= 25 F':lambda d:d.om_temp<=25,
 'hot/mild: temp >= 70 F':lambda d:d.om_temp>=70,
 'rain: >= 1 mm in 3h (temp > 34 F)':lambda d:(d.om_precip>=1)&(d.om_temp>34),
 'rain: >= 3 mm in 3h (temp > 34 F)':lambda d:(d.om_precip>=3)&(d.om_temp>34),
 'snow: any snowfall (>= 0.1 cm in 3h)':lambda d:d.om_snow>=0.1,
 'calm and mild (wind < 8, 45-80 F, dry)':lambda d:(d.om_wind<8)&(d.om_temp.between(45,80))&(d.om_precip<0.1),
 'bad weather (wind>=15 or snow or rain>=3mm)':lambda d:(d.om_wind>=15)|(d.om_snow>=0.1)|(d.om_precip>=3),
}
PER=['2015-2024','2025','2026','all 2015-2026']
def sel(per):
    d=g[g.season>=2015]
    return d if per.startswith('all') else d[d.period==per]
fixed={}; fixed_margin={}
for name,f in RULES.items():
    fixed[name]={}; fixed_margin[name]={}
    for per in PER:
        d=sel(per); d=d[f(d).fillna(False)]
        fixed[name][per]=desc(d); fixed_margin[name][per]=cover(d)
fixed['ALL outdoor games (baseline)']={per:desc(sel(per)) for per in PER}
fixed_margin['ALL outdoor games (baseline)']={per:cover(sel(per)) for per in PER}
# ---------- data coverage ----------
cov={str(s):dict(outdoorGames=int(len(d)),nflverseWind=int(d.wind.notna().sum()),openMeteo=int(d.om_wind.notna().sum()),archivedForecast=int(d.fc_wind.notna().sum())) for s,d in g.groupby('season')}
c=g.dropna(subset=['wind','om_wind'])
agree=dict(n=int(len(c)),corrWind=round(float(c.wind.corr(c.om_wind)),3),meanNflverseWind=round(float(c.wind.mean()),2),meanOpenMeteoWind=round(float(c.om_wind.mean()),2),
  corrTemp=round(float(g.dropna(subset=['temp','om_temp']).temp.corr(g.dropna(subset=['temp','om_temp']).om_temp)),3))
# ---------- walk-forward by week ----------
GRID={
 'wind (nflverse mph)':('wind',[8,10,12,14,15,16,18,20],'ge'),
 'wind (Open-Meteo mph)':('om_wind',[6,8,10,12,14,16,18,20],'ge'),
 'gust (Open-Meteo mph)':('om_gust',[20,25,30,35,40,45],'ge'),
 'cold (temp F)':('om_temp',[15,20,25,30,32,35,40],'le'),
 'rain (mm in 3h)':('om_precip',[0.5,1,2,3,5],'ge'),
 'snow (cm in 3h)':('om_snow',[0.1,0.5,1,2],'ge'),
}
MINTRAIN=60
def wf_family(col,grid,direction,outcome):
    """outcome: column with +1 win/-1 loss/0 push for the candidate bet. Walk-forward: each week uses only earlier weeks."""
    d=g.dropna(subset=[col]).sort_values('wkey').copy()
    weeks=sorted(d.wkey.unique()); bets=[]; chosen=[]
    for wk in weeks:
        if wk<201501: continue
        tr=d[d.wkey<wk]; te=d[d.wkey==wk]
        best=None
        for T in grid:
            m=(tr[col]>=T) if direction=='ge' else (tr[col]<=T)
            s=tr[m]; w=(s[outcome]==1).sum(); l=(s[outcome]==-1).sum()
            if w+l<MINTRAIN: continue
            rate=w/(w+l)
            if best is None or rate>best[1]: best=(T,rate,w+l)
        if best is None or best[1]<=BE: continue
        T=best[0]
        m=(te[col]>=T) if direction=='ge' else (te[col]<=T)
        s=te[m].copy(); s['T']=T; bets.append(s); chosen.append((wk,T,best[1],best[2]))
    if not bets: return None
    b=pd.concat(bets)
    out={}
    for per in PER:
        x=b[b.season>=2015] if per.startswith('all') else b[b.period==per]
        w=(x[outcome]==1).sum(); l=(x[outcome]==-1).sum()
        out[per]=rate_row(w,l,(x[outcome]==0).sum())
        if outcome=='under': out[per]['resid']=boot_mean(x.resid)
    out['lastThreshold']=dict(season=int(chosen[-1][0]//100),week=int(chosen[-1][0]%100),threshold=chosen[-1][1],trainRate=round(chosen[-1][2],4),trainN=int(chosen[-1][3]))
    out['weeksWithABet']=len(chosen)
    return out
wf_total={k:wf_family(c_,gr,dr,'under') for k,(c_,gr,dr) in GRID.items()}
g['dogcover']=-g.favcover   # +1 when underdog covers
wf_margin={k:wf_family(c_,gr,dr,'dogcover') for k,(c_,gr,dr) in GRID.items()}
# ---------- walk-forward regression of the total residual ----------
def design(d):
    return np.column_stack([np.ones(len(d)),np.maximum(d.om_wind.values-8,0),np.maximum(40-d.om_temp.values,0),np.minimum(d.om_precip.values,6),np.minimum(d.om_snow.values,3)])
d=g.dropna(subset=['om_wind','om_temp','om_precip','om_snow']).sort_values('wkey').copy()
pred=pd.Series(np.nan,index=d.index)
for wk in sorted(d.wkey.unique()):
    if wk<201501: continue
    tr=d[d.wkey<wk]; te=d[d.wkey==wk]
    X=design(tr); y=tr.resid.values
    beta=np.linalg.solve(X.T@X+np.diag([0,5,5,5,5]),X.T@y)
    pred.loc[te.index]=design(te)@beta
d['pred']=pred
oos=d.dropna(subset=['pred'])
reg={}
for per in PER:
    x=oos if per.startswith('all') else oos[oos.period==per]
    r={'n':int(len(x)),'corrPredVsActualResid':round(float(x.pred.corr(x.resid)),3) if len(x)>2 else None}
    # bet under when model says total should be >=1 pt lower, over when >=1 pt higher
    for lab,s,cond in [('under when predicted residual <= -1.0',1,x.pred<=-1.0),('over when predicted residual >= +1.0',-1,x.pred>=1.0)]:
        y=x[cond]; w=(y.under==s).sum(); l=(y.under==-s).sum()
        r[lab]=rate_row(w,l,(y.under==0).sum())
    r['meanPredictedResid(all)']=round(float(x.pred.mean()),3)
    reg[per]=r
# final-fit coefficients (all data through 2026)
Xa=design(d); ya=d.resid.values; beta=np.linalg.solve(Xa.T@Xa+np.diag([0,5,5,5,5]),Xa.T@ya)
# bootstrap CI on coefficients
rng=np.random.default_rng(3); bs=[]
for _ in range(1000):
    i=rng.integers(0,len(d),len(d)); Xb,yb=Xa[i],ya[i]
    bs.append(np.linalg.solve(Xb.T@Xb+np.diag([0,5,5,5,5]),Xb.T@yb))
bs=np.array(bs)
names=['intercept','points per mph of wind above 8','points per degree F below 40','points per mm rain (cap 6)','points per cm snow (cap 3)']
coef={n:dict(coef=round(float(beta[i]),3),low=round(float(np.percentile(bs[:,i],2.5)),3),high=round(float(np.percentile(bs[:,i],97.5)),3)) for i,n in enumerate(names)}
# ---------- do books already move the total? (opening vs closing, SBRO 2010-2021) ----------
o=g[(g.season<=2021)&g.openTotal.notna()&g.closeTotal.notna()&g.om_wind.notna()].copy()
o['move']=o.closeTotal-o.openTotal
o['openResid']=o.final-o.openTotal
o['closeResid']=o.final-o.closeTotal
buckets={'calm and mild':(o.om_wind<8)&(o.om_temp.between(45,80))&(o.om_precip<0.1),
 'Open-Meteo wind 10-14':(o.om_wind>=10)&(o.om_wind<15),'Open-Meteo wind >= 15':o.om_wind>=15,'Open-Meteo wind >= 20':o.om_wind>=20,
 'snow':o.om_snow>=0.1,'rain >= 3mm':(o.om_precip>=3)&(o.om_temp>34),'cold <= 25 F':o.om_temp<=25,'all outdoor games':o.om_wind>=0}
move={}
for k,m in buckets.items():
    x=o[m]
    mv=boot_mean(x.move); orr=boot_mean(x.openResid); cr=boot_mean(x.closeResid)
    move[k]=dict(n=int(len(x)),closeMinusOpen=mv,finalMinusOpen=orr,finalMinusClose=cr)
Xo=design(o)
def ols(y,X):
    return np.linalg.lstsq(X,y,rcond=None)[0]
beta_move=ols(o.move.values,Xo); beta_open=ols(o.openResid.values,Xo); beta_close=ols(o.closeResid.values,Xo)
def bootcoef(y):
    rng=np.random.default_rng(5); r=[]
    for _ in range(800):
        i=rng.integers(0,len(o),len(o)); r.append(ols(y[i],Xo[i]))
    r=np.array(r); return {n:dict(coef=round(float(ols(y,Xo)[j]),3),low=round(float(np.percentile(r[:,j],2.5)),3),high=round(float(np.percentile(r[:,j],97.5)),3)) for j,n in enumerate(names)}
movereg={'books moved total (close - open)':bootcoef(o.move.values),'final - open (weather effect vs opener)':bootcoef(o.openResid.values),'final - close (weather effect still left at close)':bootcoef(o.closeResid.values)}
# ---------- forecast-vs-actual (2022+ archived forecasts) ----------
f=g[(g.season>=2022)&g.fc_wind.notna()&g.om_wind.notna()]
fcm={'n':int(len(f)),'corrForecastVsActualWind':round(float(f.fc_wind.corr(f.om_wind)),3),
 'forecastWind>=15 under':desc(f[f.fc_wind>=15]),'forecastWind>=10 under':desc(f[f.fc_wind>=10]),'actualWind>=15 under (same games)':desc(f[f.om_wind>=15])}
json.dump(dict(coverage=cov,agreement=agree,fixed=fixed,fixedMargin=fixed_margin,walkForwardTotals=wf_total,walkForwardUnderdog=wf_margin,walkForwardRegression=reg,regressionCoefficients=coef,
  booksMove=move,booksMoveRegression=movereg,archivedForecast=fcm),open('weather_results.json','w'),indent=1,default=float)
print('done',len(g))
