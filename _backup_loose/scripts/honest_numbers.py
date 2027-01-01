"""Build the scorecard for 2025 and 2026 from local files, with and without walk-forward weights."""
import json, sys, importlib, copy
from datetime import datetime, timezone
from pathlib import Path
tools = Path(sys.argv[1]); fits = json.load(open(sys.argv[2])); label = sys.argv[3]; out = Path(sys.argv[4])
sys.path.insert(0, str(tools))
sc = importlib.import_module('accuracy_scorecard')
repo = tools.parent
model = json.load(open(repo / 'assets/nfl-model.json'))
model = copy.deepcopy(model)
model['v2']['walkForward'] = {'folds': fits['foldParams']}
schedule = sc.schedule_from_csv(open('/workspace/oos-scorecard/repo/model/.cache/games.csv').read())
official = json.load(open(repo / 'assets/closing-lines.json'))
history = json.load(open(repo / 'assets/price-history.json'))
now = datetime(2026, 12, 9, 23, tzinfo=timezone.utc)
res = {}
for season in (2025, 2026):
    card = sc.build_scorecard(closes=history.get('closes') or [], schedule=schedule, model=model, props=[], chances=[],
                              previous=None, now=now, season=season, official=official)
    lines = [l for l in card['lines'] if l['season'] == season]
    fam = {}
    for f in ('spreads', 'totals', 'h2h'):
        g = [l for l in lines if l['family'] == f and l['result'] in (0, 1)]
        hits = sum(1 for l in g if (l['coach'] > 0.5 and l['result'] == 1) or (l['coach'] < 0.5 and l['result'] == 0))
        miss = sum(1 for l in g if (l['coach'] > 0.5 and l['result'] == 0) or (l['coach'] < 0.5 and l['result'] == 1))
        n = len(g)
        def mean(k):
            import math
            if not n: return None
            if k == 'cb': return sum((l['coach'] - l['result'])**2 for l in g) / n
            if k == 'bb': return sum((l['book'] - l['result'])**2 for l in g) / n
            if k == 'cl': return sum(sc.log_loss(l['coach'], l['result']) for l in g) / n
            if k == 'bl': return sum(sc.log_loss(l['book'], l['result']) for l in g) / n
        fam[f] = {'n': n, 'pushes': sum(1 for l in lines if l['family'] == f and l['result'] == 'push'),
                  'leanHits': hits, 'leanMisses': miss, 'leanHitRate': hits / (hits + miss) if hits + miss else None,
                  'coachBrier': mean('cb'), 'bookBrier': mean('bb'), 'coachLogLoss': mean('cl'), 'bookLogLoss': mean('bl'),
                  'coachCloser': sum(1 for l in g if abs(l['coach'] - l['result']) < abs(l['book'] - l['result']) - 1e-12),
                  'bookCloser': sum(1 for l in g if abs(l['book'] - l['result']) < abs(l['coach'] - l['result']) - 1e-12),
                  'outOfSample': all(l.get('outOfSample') for l in g) if g else None,
                  'weeks': sorted({l['week'] for l in g}),
                  'closeSources': sorted({l['closeSource'] for l in g})}
    res[str(season)] = {'families': fam, 'card': {k: card['seasonToDate'].get(k) for k in ('picks','coachBrier','bookBrier','coachLogLoss','bookLogLoss','leanHits','leanMisses','leanHitRate','status')},
                        'lines': lines}
out.write_text(json.dumps(res, indent=1))
for s, b in res.items():
    print(label, s)
    for f, v in b['families'].items():
        print('  ', f, {k: (round(x, 6) if isinstance(x, float) else x) for k, x in v.items() if k != 'weeks'}, 'weeks', v['weeks'][:1], v['weeks'][-1:])
