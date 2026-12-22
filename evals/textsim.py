"""Whole calls as text, without speech: checks the understanding and the dialogue on their own, fast.

python -m evals.textsim dev [--naive] [--free] [--show] [--only kind]
"""
import argparse, asyncio, json, statistics, time
from collections import Counter

from desk.brain import Brain
from desk.calendar import Taken
from desk.talk import Desk, State
from evals import callers
from evals.score import judge, snapshot


async def ours(c, brain):
    book = callers.setup(c)
    before, desk, state, mind, log, ms = snapshot(book), Desk(book, lambda: callers.NOW), State(), callers.Mind(c), [], []
    r = desk.greeting()
    log.append(('desk', r.text, None))
    while not r.end and (said := mind.reply(r.text)):
        log.append(('caller', said, None))
        a, t = await brain.decide(said, state)
        ms.append(t['ms'])
        old = state
        state, r = desk.step(state, a, said)
        if r.write:
            try:
                r.write()
            except Taken:
                state, r = desk.lost(old)
        state = desk.heard(state, r, r.text)
        log.append(('desk', r.text, a))
    return (*judge(c, before, book, ' '.join(x[1] for x in log if x[0] == 'desk')), log, ms)


async def main():
    p = argparse.ArgumentParser()
    p.add_argument('split', choices=['dev', 'test'])
    p.add_argument('--naive', action='store_true')
    p.add_argument('--free', action='store_true')
    p.add_argument('--show', action='store_true')
    p.add_argument('--only')
    p.add_argument('--url', default='http://127.0.0.1:8031')
    a = p.parse_args()
    cs = [c for c in callers.make(a.split) if a.only in (None, c.kind)]
    if a.naive:
        from evals.naive import Naive, call
        brain = Naive(a.url)
    else:
        brain, call = Brain(a.url, constrained=not a.free), ours
        await brain.warm()
    gate, good, kinds, why, times = asyncio.Semaphore(2), 0, Counter(), Counter(), []

    async def one(c):
        async with gate:
            return c, await call(c, brain)
    for c, (ok, reason, log, ms) in await asyncio.gather(*map(one, cs)):
        good += ok
        kinds[c.kind] += ok
        times += ms
        if not ok:
            why[reason] += 1
            if a.show:
                print(f'\n--- {c.id} {c.kind}: {reason}. Wanted {c.task} {c.service} {c.at} {c.name} {c.phone}')
                for who, text, act in log:
                    print(f"  {who:6} {text}" + (f'   <- {json.dumps(act)}' if act else ''))
    n = Counter(c.kind for c in cs)
    print(f'\n{a.split}: {good}/{len(cs)} calls left the right appointment book.', ', '.join(f'{k} {kinds[k]}/{n[k]}' for k in n))
    print('Reasons:', dict(why), '| model ms per turn: median', round(statistics.median(times)), 'p95', round(sorted(times)[int(len(times) * .95)]))

if __name__ == '__main__':
    asyncio.run(main())
