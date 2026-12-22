"""Records one simulated call in full real time: both voices as sound, the transcript, the timings, and the day filling in.

python -m evals.record dev-044        (queued, with the language model running, see evals.serve)
Writes app/example/call.json and call.mp3. It is a real run of the real pipeline; only the caller is synthetic.
"""
import asyncio, json, sys
from pathlib import Path

import numpy as np
import soundfile as sf

from desk.calendar import day_view
from desk.call import warm_up
from desk.talk import Desk
from evals import callers, live

ROOT = Path(__file__).resolve().parent.parent


async def main(id):
    c = next(c for c in callers.make(id.split('-')[0]) if c.id == id)
    kit, events, days = live.kit_for(['full']), [], []
    await kit['brain'].warm()
    kit['turn'](np.zeros(live.RATE, np.float32))
    warm_up(kit['voice'], Desk(callers.setup(c), lambda: callers.NOW))

    class Phone(live.Phone):
        def at(self):
            return round(self.ticks * .02, 2)

        def show(self):
            b, d = self.call.desk.book, self.call.state.slot and self.call.state.slot[0].date()
            d = d or (c.at or callers.NOW).date()
            v = day_view(b, d)
            if not days or days[-1] != v:
                days.append(v)
                events.append(dict(kind='day', at=self.at(), n=len(days) - 1))

        def send(self, kind, *a):
            new = kind == 'audio' and self.first_heard is None and not self.queue
            super().send(kind, *a)
            if new:
                events.append(dict(kind='desk', at=self.at(), text=self.reply['text'], took=round(self.now() - self.spoke_until, 2) if self.spoke_until else None))
                self.show()
            elif kind == 'text' and a[0]['kind'] == 'heard' and a[0]['cut']:
                events.append(dict(kind='cut', at=self.at(), text=a[0]['text']))
            elif kind == 'text' and a[0]['kind'] == 'book':
                self.show()

        def speak(self, text, kind='line'):
            super().speak(text, kind)
            events.append(dict(kind='caller', at=round(self.at() + min(1., len(self.speech[0]) / live.RATE / 2), 2), text=text))

    live.Phone = Phone
    r, phone = await live.run_call(c, kit, 'full', record=True)
    days.insert(0, day_view(callers.setup(c), (c.at or callers.NOW).date()))
    for e in events:
        if e['kind'] == 'day':
            e['n'] += 1
    end = phone.ticks * .02
    mix = np.zeros(int((end + 1) * live.OUT), np.float32)
    for who in ('desk', 'caller'):
        for w, t, x in phone.track:
            if w == who:
                x = x if who == 'desk' else np.repeat(x, 1)
                if who == 'caller':  # 16 kHz to 24 kHz, piece by piece on one grid
                    x = np.interp(np.arange(480) / 1.5, np.arange(len(x)), x).astype(np.float32)
                i = int(round(t / .02)) * 480
                mix[i:i + len(x)] += x[:len(mix) - i] * (1.6 if who == 'caller' else 1)
    out = ROOT / 'app/example'
    out.mkdir(exist_ok=True)
    sf.write(out / 'call.mp3', np.clip(mix, -1, 1), live.OUT)
    events.sort(key=lambda e: e['at'])
    (out / 'call.json').write_text(json.dumps(dict(audio='call.mp3', caller='synthetic', id=c.id, ok=r['ok'], delays=r['delays'], overlaps=r['overlaps'], seconds=round(end, 1), days=days, events=events), indent=1), encoding='utf-8')
    print('right' if r['ok'] else 'MISS ' + r['why'], r['delays'], r['overlaps'], round(end, 1), 's')
    for e in events:
        print(e['at'], e['kind'], e.get('text', ''), e.get('took', ''))

if __name__ == '__main__':
    asyncio.run(main(sys.argv[1]))
