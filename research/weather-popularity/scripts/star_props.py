import json, pandas as pd, numpy as np
from collections import defaultdict
from common import *
p=json.load(open('../coach/assets/prop-closes.json'))['rows']
df=pd.DataFrame(p)
src=pd.read_csv('../coach/tools/nfl-player-source-2025.csv',low_memory=False)
src=src[src.season_type=='REG']
def ppr(r): return r.fantasy_points_ppr
pts=src.groupby(['player_id','position']).fantasy_points_ppr.sum().reset_index()
pts['rank']=pts.groupby('position').fantasy_points_ppr.rank(ascending=False,method='first')
LIM={'QB':12,'TE':12,'RB':24,'WR':24}
pos=dict(zip(pts.player_id,pts.position))
stars={r.player_id for r in pts.itertuples() if r.position in LIM and r.rank<=LIM[r.position]}
df['star']=df.playerId.isin(stars)
POP={'DAL','GB','PIT','KC','SF','PHI'}
df['popteam']=df.team.isin(POP)
df=df[df.actual.notna()&df.line.notna()]
df['over']=np.sign(df.actual-df.line)
def row(d):
    w=(d.over==1).sum(); l=(d.over==-1).sum()
    r=rate_row(w,l,(d.over==0).sum())
    r['meanFairOver']=None if d.consensus.isna().all() else round(float(d.consensus.mean()),4)
    return r
out={}
for name,d in [('all props',df),('star players',df[df.star]),('non-star',df[~df.star]),('star on popular team',df[df.star&df.popteam]),('any player on popular team',df[df.popteam])]:
    out[name]={'over':row(d)}
    # under rate = 1 - over rate counted on same decisions
    w=(d.over==-1).sum(); l=(d.over==1).sum()
    out[name]['under']=rate_row(w,l,(d.over==0).sum())
for m,d in df[df.star].groupby('metric'): out[f'star players, {m}']={'over':row(d)}
print(json.dumps(out,indent=1)[:4000])
print(len(df),df.star.sum(),df.season.unique(),df.week.unique())
json.dump({'source':'assets/prop-closes.json (PropLine graded player props sample, CC BY 4.0), NFL 2026 weeks 2-3; star = 2025 regular-season PPR top 12 QB/TE, top 24 RB/WR (nflverse player stats, point-in-time). Over/under judged against the closing line; price assumed -110 since two-sided raw prices are not in the sample.','results':out,
 'earlierPrivateRun':{'note':'Nov 22 2026 run on the private EndzoneAPI history plus this sample (raw odds kept outside git). Star = same definition. Event = over hits.','star over rate vs mean no-vig over':{'2024':{'n':110,'overRate':0.636,'implied':0.501,'ci95':[0.045+0.501,0.225+0.501]},'2025':{'n':424,'overRate':0.479,'implied':0.499,'diff95':[-0.067,0.028]},'2026':{'n':309,'overRate':0.489,'implied':0.501,'diff95':[-0.068,0.044]}}}},open('star_props.json','w'),indent=1)
