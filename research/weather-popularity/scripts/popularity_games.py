import json, numpy as np, pandas as pd
from common import *
g=pd.read_csv('../games.csv')
g['home']=g.home_team.replace(TEAM); g['away']=g.away_team.replace(TEAM)
g=g[g.game_type=='REG'].copy()
g['prime']=g.gametime.fillna('00:00')>='19:00'
# point-in-time popularity: prime-time appearances in the previous 3 seasons
pt=[]
for r in g[g.prime & g.home_score.notna()].itertuples(): pt+= [(r.season,r.home),(r.season,r.away)]
pt=pd.DataFrame(pt,columns=['season','team']).groupby(['season','team']).size()
teams=sorted(set(g.home)|set(g.away))
def popular(season,k=8):
    c={t:sum(pt.get((s,t),0) for s in (season-3,season-2,season-1)) for t in teams}
    ranked=sorted(c.items(),key=lambda kv:(-kv[1],kv[0]))
    return [t for t,_ in ranked[:k]],c
FIXED={'DAL','GB','PIT','KC','SF','PHI'}
g=g[(g.season>=2015)&g.home_score.notna()&g.spread_line.notna()&g.total_line.notna()].copy()
g['hc']=np.sign(g.result-g.spread_line)  # +1 home covers, -1 away covers, 0 push
g['ov']=np.sign(g.total-g.total_line)     # +1 over
g['fav']=np.where(g.spread_line>0,'home',np.where(g.spread_line<0,'away','none'))
pop={s:popular(s)[0] for s in range(2015,2027)}
g['homePop']=[r.home in pop[r.season] for r in g.itertuples()]
g['awayPop']=[r.away in pop[r.season] for r in g.itertuples()]
g['homeFix']=g.home.isin(FIXED); g['awayFix']=g.away.isin(FIXED)
def period(s): return '2015-2024' if s<=2024 else str(s)
g['period']=g.season.map(period)
def team_cover(df,flag_h,flag_a):
    """cover outcomes for the flagged team where exactly one team is flagged"""
    a=df[df[flag_h]&~df[flag_a]]; b=df[df[flag_a]&~df[flag_h]]
    w=(a.hc==1).sum()+(b.hc==-1).sum(); l=(a.hc==-1).sum()+(b.hc==1).sum(); p=(a.hc==0).sum()+(b.hc==0).sum()
    return w,l,p
rows={}
def add(name,fn):
    out={}
    for per in ['2015-2024','2025','2026','all']:
        d=g if per=='all' else g[g.period==per]
        w,l,p=fn(d)
        out[per]=rate_row(w,l,p)
    rows[name]=out
def cov_side(sel,side):  # selected games, count cover of 'side' column: 'fav','home'
    pass
def fav_cover(d):
    f=d[d.fav!='none']; fh=f[f.fav=='home']; fa=f[f.fav=='away']
    return ((fh.hc==1).sum()+(fa.hc==-1).sum(),(fh.hc==-1).sum()+(fa.hc==1).sum(),(f.hc==0).sum())
add('all games: home team covers',lambda d:((d.hc==1).sum(),(d.hc==-1).sum(),(d.hc==0).sum()))
add('all games (non pick-em): favorite covers',fav_cover)
add('prime-time games: favorite covers',lambda d:fav_cover(d[d.prime]))
add('afternoon games: favorite covers',lambda d:fav_cover(d[~d.prime]))
add('home favorites cover',lambda d:fav_cover(d[d.fav=='home']))
add('road favorites cover',lambda d:fav_cover(d[d.fav=='away']))
add('prime-time home favorites cover',lambda d:fav_cover(d[(d.fav=='home')&d.prime]))
add('POPULAR team (top-8 prime-time prior 3 yrs) covers, when opponent is not popular',lambda d:team_cover(d,'homePop','awayPop'))
add('POPULAR team covers, prime-time only',lambda d:team_cover(d[d.prime],'homePop','awayPop'))
def pop_fav(d):
    a=d[d.homePop&~d.awayPop&(d.fav=='home')]; b=d[d.awayPop&~d.homePop&(d.fav=='away')]
    return ((a.hc==1).sum()+(b.hc==-1).sum(),(a.hc==-1).sum()+(b.hc==1).sum(),(a.hc==0).sum()+(b.hc==0).sum())
add('POPULAR team covers, as favorite',pop_fav)
add('POPULAR team covers, at home as favorite',lambda d:(lambda f:((f.hc==1).sum(),(f.hc==-1).sum(),(f.hc==0).sum()))(d[d.homePop&~d.awayPop&(d.fav=='home')]))
add('FIXED list DAL GB PIT KC SF PHI covers, when opponent not on list',lambda d:team_cover(d,'homeFix','awayFix'))
add('FIXED list covers, prime-time only',lambda d:team_cover(d[d.prime],'homeFix','awayFix'))
# totals
def over_rate(d): return ((d.ov==1).sum(),(d.ov==-1).sum(),(d.ov==0).sum())
add('TOTAL all games: over',over_rate)
add('TOTAL prime-time games: over',lambda d:over_rate(d[d.prime]))
add('TOTAL games with a popular team: over',lambda d:over_rate(d[d.homePop|d.awayPop]))
add('TOTAL popular team in prime-time: over',lambda d:over_rate(d[(d.homePop|d.awayPop)&d.prime]))
meta={'popularByYear':{str(s):pop[s] for s in pop},'primeTimeCounts2026Basis':{k:int(v) for k,v in popular(2026)[1].items()}}
json.dump({'definition':'REG season 2015-2026, nflverse closing spread/total, pushes excluded, flat -110. Prime time = kickoff 7pm ET or later. POPULAR = 8 teams with the most prime-time games in the prior 3 seasons (point-in-time). FIXED = DAL GB PIT KC SF PHI (named before testing). "rate" is the share of games the named side wins; fade = 1 - rate.','results':rows,'meta':meta},open('popularity_games.json','w'),indent=1)
for k,v in rows.items():
    print(k)
    for per,r in v.items(): print('   ',per,r['n'],r['rate'],(r['low'],r['high']),'roi',r['roi'])
print(meta['popularByYear'])

# season-by-season (robustness): popular team covers, home favorites cover, prime-time unders
bys={}
for s,d in g.groupby('season'):
    w,l,p=team_cover(d,'homePop','awayPop'); a=rate_row(w,l,p)
    h=d[d.fav=='home']; hf=rate_row((h.hc==1).sum(),(h.hc==-1).sum(),(h.hc==0).sum())
    pr=d[d.prime]; pu=rate_row((pr.ov==-1).sum(),(pr.ov==1).sum(),(pr.ov==0).sum())
    bys[int(s)]={'popularTeamCovers':{k:a[k] for k in ('n','rate','low','high')},'homeFavoritesCover':{k:hf[k] for k in ('n','rate','low','high')},'primeTimeUnders':{k:pu[k] for k in ('n','rate','low','high')}}
d=json.load(open('popularity_games.json')); d['bySeason']=bys
json.dump(d,open('popularity_games.json','w'),indent=1)
for s,v in bys.items(): print(s,v['popularTeamCovers']['n'],v['popularTeamCovers']['rate'],'| homefav',v['homeFavoritesCover']['rate'],'| prime unders',v['primeTimeUnders']['n'],v['primeTimeUnders']['rate'])
print('seasons popular>0.5:',sum(1 for v in bys.values() if v['popularTeamCovers']['rate']>0.5),'of',len(bys))
print('prime under >0.5:',sum(1 for v in bys.values() if v['primeTimeUnders']['rate']>0.5),'of',len(bys))
