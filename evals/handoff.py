"""Writes handoff/demo.json from the raw test results: every test call of both systems, misses included, plus the recorded example.

python -m evals.handoff
"""
import json, shutil
from pathlib import Path

import numpy as np

from evals import callers
from evals.report import left_out

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'handoff'


def load(name):
    path = ROOT / f'evals/results/test-{name}.jsonl'
    return {r['id']: r for r in map(json.loads, path.read_text(encoding='utf-8').splitlines())}


def summary(rows):
    d = np.array([x for r in rows for x in r['delays']])
    lo = left_out(rows)
    return dict(calls=len(rows), right=sum(r['ok'] for r in rows), delay_median=round(float(np.percentile(d, 50)), 2), delay_p95=round(float(np.percentile(d, 95)), 2),
                under_1s=round(float(np.mean(d < 1)), 2), replies=lo['replies'],
                delay_median_all=round(lo['median_if_slowest'], 2), under_1s_all=round(lo['under_1s_if_slowest'], 2), not_measured=lo['left_out'])


def one(r):
    return dict(right=r['ok'], why=r['why'], delays=r['delays'],
                lines=[dict(who=x['who'], text=x['text'], at=round(x['at'], 1), **({'cut_off': True} if x.get('cut') else {})) for x in r['lines']])


ours, simple = load('full'), load('baseline')
ids = [c.id for c in callers.make('test')]
assert len(ids) == 120 and set(ours) == set(simple) == set(ids), (len(ours), len(simple))
example = json.loads((ROOT / 'app/example/call.json').read_text(encoding='utf-8'))
out = dict(
    note='Real results. All callers are simulated: synthetic voices, sentences written by us, an invented clinic with invented patients. The *_all figures count replies without a measured delay as the slowest; use those.',
    ours=summary(list(ours.values())), simple_version=summary(list(simple.values())),
    example=dict(note='A practice call, chosen because it goes right and contains an interruption. Real recording of the system; the caller is a synthetic voice.', **{**example, 'audio': 'example-call.mp3'}),
    calls=[dict(id=i, kind=ours[i]['kind'], ours=one(ours[i]), simple_version=one(simple[i])) for i in ids])
OUT.mkdir(exist_ok=True)
(OUT / 'demo.json').write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding='utf-8')
shutil.copy(ROOT / 'app/example/call.mp3', OUT / 'example-call.mp3')
print(out['ours'], out['simple_version'], f"{(OUT / 'demo.json').stat().st_size / 1024:.0f} KB")
