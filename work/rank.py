import json,math,collections,re
d=json.load(open('/workspace/sgp-week10/assets/nfl-player-stats.json'));k=d['statKeys']
norm=lambda s: re.sub(r'\s+',' ',re.sub(r'[^a-z0-9 ]','',s.lower())).strip()
strip=lambda s: re.sub(r' (Sr\.|Jr\.|II|III|IV)$','',s)
logs=collections.defaultdict(list)
for r in d['rows']:
    if r['seasonType']!='REG' or r['season']<2025: continue
    logs[norm(r['name'])].append((r['season'],r['week'],r['team'],dict(zip(k,r['stats']))))
proj=json.load(open('proj.json'))
g={x['id']:x for x in json.load(open('board.json'))['games']}
out=[]
def ncdf(z): return 0.5*(1+math.erf(z/2**.5))
for x in proj:
    L=logs.get(norm(x['name'])) or logs.get(norm(strip(x['name'])))
    if not L: continue
    L=[l for l in L if l[3].get(x['metric']) is not None]
    s26=[l[3][x['metric']] for l in L if l[0]==2026]
    s25=[l[3][x['metric']] for l in L if l[0]==2025]
    allv=s25+s26
    if len(s26)<4: continue
    over=lambda v:v>x['line']
    hit=lambda vs:sum((over(v) if x['side']=='over' else not over(v)) for v in vs)
    rec=(hit(allv)+16)/(len(allv)+32)
    f=x['factors']; deltas=[float(re.search(r'\((-?[\d.]+)\)$',s).group(1)) for s in f]
    ap=deltas[0]+deltas[1]+deltas[2]  # usage+snaps+passrate
    z=(ap-x['line'])/x['sd']; pap=ncdf(z) if x['side']=='over' else 1-ncdf(z)
    s26s=sorted(s26)
    out.append(dict(x, n26=len(s26),h26=hit(s26),med26=s26s[len(s26)//2],last4=s26[-4:],rec=rec,afterPass=ap,pAP=pap,
        G=f"{g[x['game']]['away']}@{g[x['game']]['home']}"))
json.dump(out,open('rank.json','w'),indent=1)
out=[o for o in out if o['h26']/o['n26']>=0.6]
out.sort(key=lambda o:-(o['rec']+o['pAP']+o['h26']/o['n26']))
for o in out[:70]:
    print(f"{o['G']:8} {o['name'][:18]:18} {o['metric'][:9]:9} {o['side']:5} {o['line']:6} 26:{o['h26']}/{o['n26']} med {o['med26']:5} last4 {o['last4']} rec {o['rec']:.2f} pAP {o['pAP']:.2f} ap {o['afterPass']:.0f} full {o['mean']:.0f}")
