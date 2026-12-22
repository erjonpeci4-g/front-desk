"""python -m evals.show dev full dev-003    one finished call, line by line"""
import json, sys
from evals.report import load
for c in load(sys.argv[1], sys.argv[2]):
    if c['id'] in sys.argv[3:]:
        print(f"== {c['id']} {c['kind']} {'ok' if c['ok'] else 'MISS ' + c['why']} noise {c['noise']} echo {c['echo']} pause {c['pause']}")
        for l in c['lines']:
            print(f"{l['at']:6.1f} {l['who']:6} {'CUT ' if l.get('cut') else ''}{'(over us) ' if l.get('kind') not in (None, 'line') else ''}{l['text']}")
        for t in c['turns']:
            print('   heard', repr(t['said']), t['action'], t['finished'] and round(t['finished'], 2), t.get('marks'))
        print('   events', c['events'])
