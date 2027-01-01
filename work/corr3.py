import json,csv,collections,statistics as st
d=json.load(open('/workspace/sgp-week10/assets/nfl-player-stats.json'));k=d['statKeys']
G={}
for r in csv.DictReader(open('games.csv')):
    if r['game_type']!='REG' or not r['home_score'] or not r['spread_line']: continue
    s,w=int(r['season']),int(r['week'])
    G[(s,w,r['home_team'])]=(r,'home'); G[(s,w,r['away_team'])]=(r,'away')
rows=sorted([r for r in d['rows'] if r['seasonType']=='REG'],key=lambda r:(r['season'],r['week']))
by=collections.defaultdict(list)
for r in rows: by[(r['season'],r['week'],r['team'])].append(r)
hist=collections.defaultdict(list); rec=[]
M=('attempts','passing_yards','targets','receiving_yards','carries','rushing_yards')
for key in sorted(by):
    s,w,t=key; team=by[key]
    pri=lambda r,m: hist.get((r['playerId'],s,m),[])
    def pick(m,pos=None):
        c=[(st.mean(pri(r,m)),r) for r in team if len(pri(r,m))>=3 and (pos is None or r['position'] in pos)]
        return max(c,key=lambda x:x[0])[1] if c else None
    qb=pick('attempts',('QB',)); te=pick('targets',('TE',)); wr=pick('targets')
    if key in G and qb and te:
        g,side=G[key]; hs,as_=int(g['home_score']),int(g['away_score'])
        sp=float(g['spread_line']); fav=sp if side=='home' else -sp
        win=(hs>as_) if side=='home' else (as_>hs)
        S={r['playerId']:dict(zip(k,r['stats'])) for r in team}
        o=lambda r,m: S[r['playerId']][m]>st.median(pri(r,m))
        rec.append((fav,win,o(qb,'passing_yards'),o(te,'receiving_yards'),o(wr,'receiving_yards')))
    for r in team:
        S2=dict(zip(k,r['stats']))
        for m in M: hist[(r['playerId'],s,m)].append(S2[m])
def rep(sel,lab,i3):
    n=len(sel); p=[sum(x[i] for x in sel)/n for i in range(1,5)]
    j=lambda idx: sum(all(x[i] for i in idx) for x in sel)/n
    pw,pq,pt=sum(x[1] for x in sel)/n,sum(x[2] for x in sel)/n,sum(x[i3] for x in sel)/n
    print(lab,'n',n,'win',round(pw,3),'qbO',round(pq,3),'tgtO',round(pt,3),'| qb&tgt',round(j((2,i3)),3),'vs',round(pq*pt,3),'| win&qb',round(j((1,2)),3),'vs',round(pw*pq,3),'| all3',round(j((1,2,i3)),3),'vs',round(pw*pq*pt,3),'lift',round(j((1,2,i3))/(pw*pq*pt),2))
for lo,hi in [(1.5,4.5),(1,7)]:
    sel=[x for x in rec if lo<=x[0]<=hi]
    rep(sel,f'fav {lo}-{hi} TE1:',3); rep(sel,f'fav {lo}-{hi} top tgt:',4)
