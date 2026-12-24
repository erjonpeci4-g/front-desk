"""Numbers from the finished live calls.

python -m evals.report dev full baseline ...      one block per setting, with ranges from resampling whole calls
"""
import json, re, sys
from datetime import datetime
from pathlib import Path

import numpy as np

from desk import dates
from evals import callers

HERE = Path(__file__).resolve().parent
TODAY = callers.NOW.date()


def left_out(calls):
    """Replies without a measured delay: the desk had stayed silent and asked "Are you still there?", or the turn began during another reply."""
    pairs = [(a, b) for c in calls for a, b in zip(c['lines'], c['lines'][1:]) if a['who'] == 'caller' and b['who'] == 'desk']
    delays = [d for c in calls for d in c['delays']]
    n = max(0, len(pairs) - len(delays))
    worst = np.array(delays + [99.] * n)
    return dict(replies=max(len(pairs), len(delays)), left_out=n, after_silence=sum('still there' in b['text'] for _, b in pairs),
                median_if_slowest=round(float(np.median(worst)), 3), under_1s_if_slowest=round(float(np.mean(worst < 1)), 3))


def load(split, setting):
    return [json.loads(x) for x in (HERE / f'results/{split}-{setting}.jsonl').read_text(encoding='utf-8').splitlines()]


def span(calls, f, n=2000):
    """95% range: draw whole calls again and again, because turns in one call are not independent."""
    r = np.random.default_rng(0)
    got = [f([calls[i] for i in r.integers(0, len(calls), len(calls))]) for _ in range(n if len(calls) > 1 else 1)]
    got = [g for g in got if g is not None and not np.isnan(g)]
    return [round(float(np.percentile(got, q)), 3) for q in (2.5, 97.5)] if got else None


def p(q, key):
    def f(calls):
        x = [v for c in calls for v in key(c)]
        return float(np.percentile(x, q)) if x else None
    return f


WORD = 'zero|oh|o|one|two|three|four|five|six|seven|eight|nine'
PHONE = re.compile(rf"\b(?:{WORD})(?:[ ,]+(?:{WORD})){{5,}}\b|\(?\d(?:[ ().-]*\d){{5,}}", re.I)


def meant(text):
    """The dates, times and phone digits in a line, as code reads them. Phone numbers are taken out first: "three one two" is no time of day. "9am" was heard right."""
    phone = ''.join(dates.digits(m[0]) for m in PHONE.finditer(text))
    days, times = dates.spot(re.sub(r'(\d)([ap]m)\b', r'\1 \2', PHONE.sub(' ; ', text), flags=re.I))
    return ([str(d.dates[0]) for x in days if (d := dates.day(x, TODAY)) and d.dates], [t.start for x in times if (t := dates.clock(x))], phone)


def words_right(calls, split):
    """Of the names, dates, times and phone numbers the callers really said, how many were heard right in the call's transcript."""
    who = {c.id: c for c in callers.make(split)}
    n = dict(name=[0, 0], date=[0, 0], time=[0, 0], phone=[0, 0])
    for r in calls:
        c, heard = who[r['id']], [t['said'] for t in r['turns'] if t['said']]
        whole = ' '.join(heard)
        all_days, all_times = [d for h in heard for d in meant(h)[0]], [t for h in heard for t in meant(h)[1]]
        phones = ' '.join(meant(h)[2] for h in heard)
        for line in r['lines']:
            if line['who'] != 'caller' or line.get('kind') != 'line':
                continue
            if c.name in line['text']:
                for w in c.name.split():
                    n['name'][0] += bool(re.search(rf"\b{w}\b", whole, re.I))
                    n['name'][1] += 1
            d, t, ph = meant(line['text'])
            if len(ph) == 10:
                n['phone'][0] += ph in phones.replace(' ', '')
                n['phone'][1] += 1
            for x in d:
                n['date'][0] += x in all_days
                n['date'][1] += 1
            for x in t:
                n['time'][0] += any((x - y) % 720 == 0 for y in all_times)
                n['time'][1] += 1
    return {k: f'{a}/{b}' for k, (a, b) in n.items()}


def stages(calls):
    """Where the time goes, in ms after the caller's last sound."""
    out = {}
    for k in ('pause', 'words', 'model', 'voice', 'decided', 'first_sound'):
        x = [t['marks'][k] * 1000 for c in calls for t in c['turns'] if k in (t.get('marks') or {})]
        if x:
            out[k] = [round(float(np.percentile(x, q))) for q in (50, 95)]
    return out


def interruptions(calls):
    cut = [o for c in calls for o in c['overlaps'] if o['kind'] == 'cut']
    mhm = [o for c in calls for o in c['overlaps'] if o['kind'] == 'mhm']
    none = [o for c in calls for o in c['overlaps'] if o['kind'] == 'none']
    stop = [o['stopped'] * 1000 for o in cut if o['stopped']]
    duck = [o['ducked'] * 1000 for o in cut if o['ducked']]
    pc = lambda x: [round(float(np.percentile(x, q))) for q in (50, 95)] if x else None
    replies = sum(len([l for l in c['lines'] if l['who'] == 'desk']) for c in calls)
    return dict(real=f'{len(stop)}/{len(cut)} stopped', stop_ms=pc(stop), quieter_ms=pc(duck), mhm=f"{sum(bool(o['stopped']) for o in mhm)}/{len(mhm)} wrongly stopped",
                nothing_said=f'{len(none)} wrong stops in {replies} replies', echo_calls=sum(bool(c['echo']) for c in calls))


def summary(split, setting):
    calls = load(split, setting)
    ok, delay = (lambda cs: float(np.mean([c['ok'] for c in cs]))), lambda c: c['delays']
    kinds = {}
    for c in calls:
        a = kinds.setdefault(c['kind'], [0, 0])
        a[0] += c['ok']
        a[1] += 1
    return dict(calls=len(calls), busy=[round(float(np.percentile([c.get('busy', 0) for c in calls], q)), 2) for q in (50, 95)], right=sum(c['ok'] for c in calls), right_share=round(ok(calls), 3), right_range=span(calls, ok),
                delay_p50=round(p(50, delay)(calls), 3), delay_p50_range=span(calls, p(50, delay)), delay_p95=round(p(95, delay)(calls), 3), delay_p95_range=span(calls, p(95, delay)),
                turns=sum(len(c['delays']) for c in calls), no_delay=left_out(calls), under_1s=round(float(np.mean([d < 1 for c in calls for d in c['delays']])), 3),
                stages_ms=stages(calls), interruptions=interruptions(calls), heard=words_right(calls, split), gaps_s=round(sum(c['underrun'] for c in calls), 1),
                kinds={k: f'{a}/{b}' for k, (a, b) in kinds.items()}, misses=[f"{c['id']} {c['kind']}: {c['why']}" for c in calls if not c['ok']])


if __name__ == '__main__':
    out = {s: summary(sys.argv[1], s) for s in sys.argv[2:]}
    for s, x in out.items():
        print(f'== {s}')
        for k, v in x.items():
            print(f'  {k}: {v}')
