import json, collections, sys
from pathlib import Path
repo = Path(sys.argv[1])
stats = json.load(open(repo/'assets/nfl-player-stats.json'))
keys = stats['statKeys']
MAP = {'player_pass_yds':'passing_yards','player_rush_yds':'rushing_yards','player_receptions':'receptions',
       'player_reception_yds':'receiving_yards','player_pass_tds':'passing_tds','player_rush_attempts':'carries',
       'player_pass_attempts':'attempts','player_pass_completions':'completions','player_receiving_yds':'receiving_yards'}
def norm(n): return ''.join(c for c in (n or '').lower() if c.isalpha())
box = {}
for r in stats['rows']:
    if r['season']==2026 and r['week']==13:
        st = r['stats']
        vals = dict(zip(keys, st)) if isinstance(st, list) else st
        box[(norm(r['name']), r['team'])] = vals
        box.setdefault((norm(r['name']), None), vals)
log = json.load(open(repo/'assets/suggestion-log.json'))
clv = {}
for r in log.get('recentGraded', []):
    clv[(r['eventId'], r['market'], r.get('player'), r['side'], r['line'])] = r.get('clvMarket')
seen = {}
for r in log['rows']:
    k = r.get('kickoff','')
    if not ('2026-12-03' <= k < '2026-12-08T12') or not r['market'].startswith('player_'): continue
    key = (r['eventId'], r['market'], r.get('player'), r['side'], r['line'])
    seen[key] = r  # keep latest logged
out = []
for key, r in sorted(seen.items(), key=lambda kv: (kv[1]['kickoff'], kv[0][2], kv[0][1], kv[0][4])):
    stat = MAP.get(r['market'])
    vals = box.get((norm(r.get('player')), None))
    actual = None if (vals is None or stat is None) else vals.get(stat)
    if actual is None: res = 'unavailable'
    elif abs(actual - r['line']) < 1e-9: res = 'push'
    else:
        over = actual > r['line']
        res = 'hit' if (over == (r['side']=='over')) else 'miss'
    out.append({'kickoff': r['kickoff'], 'game': f"{r['away']} at {r['home']}", 'player': r.get('player'), 'market': r['market'],
                'side': r['side'], 'line': r['line'], 'book': r.get('book'), 'decimal': r.get('decimal'), 'chance': r.get('chance'),
                'actual': actual, 'result': res, 'clvMarket': clv.get(key)})
pp = json.load(open(repo/'assets/prop-pricing.json'))
priced = []
for r in pp.get('scorecardRows', []):
    stat = MAP.get(r['market']); vals = box.get((norm(r.get('player')), None))
    actual = None if (vals is None or stat is None) else vals.get(stat)
    priced.append({**{k: r[k] for k in ('away','home','player','market','line','coach','prior')}, 'actual': actual,
                   'over': None if actual is None or actual == r['line'] else actual > r['line']})
json.dump({'suggestions': out, 'pricedProps': priced}, open(sys.argv[2],'w'), indent=1)
for o in out: print(o)
print(priced)
print(collections.Counter(o['result'] for o in out))
