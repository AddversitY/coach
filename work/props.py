import json,sys,urllib.request,concurrent.futures as cf
def get(u):
    u=u.replace('http://','https://')
    return json.load(urllib.request.urlopen(u,timeout=30))
E=sys.argv[1]
base=f"https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{E}/competitions/{E}/odds/100/propBets?limit=1000"
d=get(base)
print('count',d.get('count'),'pages',d.get('pageCount'))
items=d['items']
for p in range(2,(d.get('pageCount') or 1)+1):
    items+=get(base+f"&page={p}")['items']
json.dump(items,open(f'props_{E}.json','w'))
print(json.dumps(items[0],indent=1)[:1500])
