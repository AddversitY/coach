import json,urllib.request,concurrent.futures as cf
def get(u):
    u=u.replace('http://','https://')
    for _ in range(3):
        try: return json.load(urllib.request.urlopen(u,timeout=30))
        except Exception as e: err=e
    raise err
sb=json.load(open('sb.json'))
want={'Total Passing Yards (incl. overtime)':'passing_yards','Total Receiving Yards (incl. overtime)':'receiving_yards','Total Receptions (incl. overtime)':'receptions','Total Rushing Yards (incl. overtime)':'rushing_yards'}
games=[];allp=[];aref=set()
for e in sb['events']:
    E=e['id'];c=e['competitions'][0]
    od=get(f"https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{E}/competitions/{E}/odds")['items'][0]
    home=[t for t in c['competitors'] if t['homeAway']=='home'][0]['team']['abbreviation']
    away=[t for t in c['competitors'] if t['homeAway']=='away'][0]['team']['abbreviation']
    g=dict(id=E,date=e['date'],home=home,away=away,venue=c['venue']['fullName'],indoor=c['venue'].get('indoor'),
      details=od.get('details'),total=od.get('overUnder'),overOdds=od.get('overOdds'),underOdds=od.get('underOdds'),
      homeML=od['homeTeamOdds'].get('moneyLine'),awayML=od['awayTeamOdds'].get('moneyLine'),
      homeSpreadOdds=od['homeTeamOdds'].get('spreadOdds'),awaySpreadOdds=od['awayTeamOdds'].get('spreadOdds'),
      homeFav=od['homeTeamOdds'].get('favorite'),spread=od.get('spread'))
    games.append(g)
    base=f"https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{E}/competitions/{E}/odds/100/propBets?limit=1000"
    d=get(base);items=d['items']
    for p in range(2,(d.get('pageCount') or 1)+1): items+=get(base+f"&page={p}")['items']
    seen=set()
    for i in items:
        n=i['type']['name']
        if n in want and 'athlete' in i and i['current'].get('target'):
            k=(i['athlete']['$ref'].split('?')[0],n,i['current']['target']['value'])
            if k in seen: continue
            seen.add(k); aref.add(k[0])
            allp.append(dict(game=E,athRef=k[0],metric=want[n],line=k[2],open=i['open'].get('target',{}).get('value'),updated=i['lastUpdated']))
        if n=='Team Total Points' and 'team' in i:
            pass
names={}
with cf.ThreadPoolExecutor(16) as ex:
    for r,a in zip(aref,ex.map(lambda r:get(r),aref)):
        names[r]=dict(name=a.get('fullName'),pos=a.get('position',{}).get('abbreviation'),team=a.get('team',{}).get('$ref','').split('/teams/')[-1].split('?')[0])
for p in allp: p.update(names[p['athRef']])
json.dump(dict(games=games,props=allp),open('board.json','w'),indent=1)
print(len(games),len(allp))
for g in games: print(g)
