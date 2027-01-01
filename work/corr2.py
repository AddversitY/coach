import json,csv,collections,statistics as st
d=json.load(open('/workspace/sgp-week10/assets/nfl-player-stats.json'));k=d['statKeys']
G={}
for r in csv.DictReader(open('games.csv')):
    if r['game_type']!='REG' or not r['home_score'] or not r['spread_line'] or not r['total_line']: continue
    s,w=int(r['season']),int(r['week'])
    G[(s,w,r['home_team'])]=(r,'home'); G[(s,w,r['away_team'])]=(r,'away')
rows=sorted([r for r in d['rows'] if r['seasonType']=='REG'],key=lambda r:(r['season'],r['week']))
by=collections.defaultdict(list)
for r in rows: by[(r['season'],r['week'],r['team'])].append(r)
hist=collections.defaultdict(list)
rec=[]
for key in sorted(by):
    s,w,t=key
    team=by[key]
    def pri(r,m): return hist.get((r['playerId'],s,m),[])
    c=[(st.mean(pri(r,'carries')),r) for r in team if len(pri(r,'carries'))>=3 and r['position']=='RB']
    if key in G and c:
        g,side=G[key]
        rb=max(c,key=lambda x:x[0])[1]
        S=dict(zip(k,rb['stats']))
        hs,as_=int(g['home_score']),int(g['away_score'])
        sp=float(g['spread_line'])  # nflverse: positive = home favored by
        fav_by = sp if side=='home' else -sp
        win = (hs>as_) if side=='home' else (as_>hs)
        under = hs+as_ < float(g['total_line'])
        push = hs+as_ == float(g['total_line'])
        rbo = S['rushing_yards'] > st.median(pri(rb,'rushing_yards'))
        if not push: rec.append((fav_by,win,rbo,under))
    for r in team:
        S=dict(zip(k,r['stats']))
        for m in ('carries','rushing_yards'): hist[(r['playerId'],s,m)].append(S[m])
def rep(sel,lab):
    n=len(sel); 
    if not n: return
    pw=sum(x[1] for x in sel)/n; pr=sum(x[2] for x in sel)/n; pu=sum(x[3] for x in sel)/n
    j=lambda f: sum(1 for x in sel if f(x))/n
    print(lab,'n',n,'win',round(pw,3),'rbO',round(pr,3),'under',round(pu,3),
      '| win&rbO',round(j(lambda x:x[1] and x[2]),3),'vs',round(pw*pr,3),
      '| rbO&under',round(j(lambda x:x[2] and x[3]),3),'vs',round(pr*pu,3),
      '| win&under',round(j(lambda x:x[1] and x[3]),3),'vs',round(pw*pu,3),
      '| all3',round(j(lambda x:x[1] and x[2] and x[3]),3),'vs',round(pw*pr*pu,3))
rep([x for x in rec if 6<=x[0]<=11],'fav 6-11:')
rep([x for x in rec if 3<=x[0]<=11],'fav 3-11:')
rep([x for x in rec if x[0]>=1],'all favs:')
