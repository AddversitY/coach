import json,collections,statistics as st
d=json.load(open('/workspace/sgp-week10/assets/nfl-player-stats.json'));k=d['statKeys']
h=json.load(open('/workspace/sgp-week10/assets/nfl-history.json'))['games']
res={}
for g in h:
    if g['homeScore']==g['awayScore']: continue
    res[(g['season'],g['week'],g['home'])]=g['homeScore']>g['awayScore']
    res[(g['season'],g['week'],g['away'])]=g['awayScore']>g['homeScore']
rows=[r for r in d['rows'] if r['seasonType']=='REG']
rows.sort(key=lambda r:(r['season'],r['week']))
hist=collections.defaultdict(list)  # (pid,metric)->values in season
tg=collections.defaultdict(list)
by=collections.defaultdict(list)
for r in rows: by[(r['season'],r['week'],r['team'])].append(r)
keys=sorted(by)
A=[];  # (win, qb_over, te_over, rb_over)
for key in keys:
    s,w,t=key
    if key not in res: 
        for r in by[key]:
            S=dict(zip(k,r['stats']))
            for m in('passing_yards','receiving_yards','rushing_yards','targets','carries','attempts'): hist[(r['playerId'],s,m)].append(S[m])
        continue
    team=by[key]
    def prior(r,m): return hist.get((r['playerId'],s,m),[])
    # pick QB = most prior attempts avg; top receiver = most prior targets avg (>=3 games); RB1 = most prior carries
    def pick(m,minn=3):
        c=[(st.mean(prior(r,m)),r) for r in team if len(prior(r,m))>=minn]
        return max(c,key=lambda x:x[0])[1] if c else None
    qb=pick('attempts'); wr=pick('targets'); rb=pick('carries')
    if qb and wr and rb:
        S={r['playerId']:dict(zip(k,r['stats'])) for r in team}
        def over(r,m): return S[r['playerId']][m]>st.median(prior(r,m))
        A.append((res[key],over(qb,'passing_yards'),over(wr,'receiving_yards'),over(rb,'rushing_yards')))
    for r in team:
        S2=dict(zip(k,r['stats']))
        for m in('passing_yards','receiving_yards','rushing_yards','targets','carries','attempts'): hist[(r['playerId'],s,m)].append(S2[m])
n=len(A); print('team-games',n)
import itertools
names=['win','qbO','wrO','rbO']
p=[sum(a[i] for a in A)/n for i in range(4)]
print({names[i]:round(p[i],3) for i in range(4)})
def joint(idx,vals): return sum(all(a[i]==v for i,v in zip(idx,vals)) for a in A)/n
for i,j in itertools.combinations(range(4),2):
    pj=joint((i,j),(1,1)); print(names[i],names[j],'joint',round(pj,3),'indep',round(p[i]*p[j],3),'lift',round(pj/(p[i]*p[j]),2))
for combo in [(0,1,2),(0,3,2),(0,1,3)]:
    pj=joint(combo,(1,1,1)); ind=p[combo[0]]*p[combo[1]]*p[combo[2]]
    print([names[c] for c in combo],'joint',round(pj,3),'indep',round(ind,3),'lift',round(pj/ind,2))
# win & rb over & opp? skip
