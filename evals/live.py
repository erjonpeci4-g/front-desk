"""Whole calls with sound, in real time: a synthetic caller talks to the real pipeline, 20 ms at a time.

python -m evals.live dev full [--only kind] [--first n] [--save folder]

The caller's side is a small telephone: it plays our voice, mixes the caller, cafe noise and (for some callers) our own voice
coming back through their loudspeaker, and knows to the millisecond when the caller stopped talking and when we were first heard.
To finish sooner, playback runs at 6x where nothing is planned during a reply, and the caller's speech at 3x until 0.8 s before
it ends. All delays start after that, in real time. It leaves the receptionist less time to prepare, never more.
Finished calls are kept in evals/results/<split>-<setting>.jsonl, and a run that is stopped goes on where it was.
"""
import argparse, asyncio, json, random, re, time, wave
from pathlib import Path

import numpy as np

from desk.brain import Brain
from desk.call import Call, Settings
from desk.power import full_speed
from desk.speech import RATE, Ears, TurnEnd, Voice, spoken
from desk.talk import Desk
from evals import callers
from evals.score import judge, snapshot

ROOT = Path(__file__).resolve().parent.parent
OUT = 24000
FULL = Settings()
SETTINGS = {
    'full': FULL,
    'no-early-start': Settings(guess_early=False),
    'fixed-wait': Settings(turn_model=False),
    'whole-reply': Settings(pieces=False),
    'nothing-kept': Settings(keep=False),
    'no-looking-ahead': Settings(ahead=False),
    'live-words-only': Settings(careful=False),
    'any-sound-stops': Settings(barge='any'),
    'assume-all-heard': Settings(heard_only=False),
    'numbers-heard-once': Settings(again=False),
    'no-loudness-gate': Settings(room=False),
    'baseline': Settings(guess_early=False, turn_model=False, pieces=False, keep=False, ahead=False, barge='off', heard_only=False, room=False, again=False),
}


def to_rate(x, a, b):
    from scipy.signal import resample_poly
    g = np.gcd(a, b)
    return resample_poly(x, b // g, a // g).astype(np.float32)


class Mouth:
    """The callers' voices: a different speech model from the receptionist's, 904 voices."""

    def __init__(self):
        self.tts, self.made = Voice('piper', threads=4), {}

    def say(self, text, c):
        key = (text, c.voice, c.speed)
        if key not in self.made:
            x = self.tts.say(text, voice=c.voice, speed=c.speed).astype(np.float32) / 32768
            x = to_rate(x, self.tts.rate, RATE)
            loud = np.flatnonzero(np.abs(x) > .015)
            x = x[loud[0]:loud[-1] + 1] if len(loud) else x
            self.made[key] = x / max(.05, np.sqrt(np.mean(x ** 2))) * .07
        return self.made[key]


def busy(seconds=1.):
    """How much of the processor other programs are using right now, 0 to 1. Asked between calls, when we do nothing."""
    import ctypes
    def read():
        t = [ctypes.c_ulonglong() for _ in range(3)]
        ctypes.windll.kernel32.GetSystemTimes(*map(ctypes.byref, t))
        return [x.value for x in t]
    a = read()
    time.sleep(seconds)
    b = read()
    idle, total = b[0] - a[0], b[1] - a[1] + b[2] - a[2]
    return round(1 - idle / total, 2) if total else 0.


def noise_bed():
    with wave.open(str(ROOT / 'data/noise/PCAFETER/ch01.wav')) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    return x / np.sqrt(np.mean(x ** 2))


class Phone:
    TICK = 320

    def __init__(self, c, mouth, bed, record=False):
        self.c, self.mouth, self.r = c, mouth, random.Random(c.seed + 1)
        self.mind, self.t0 = callers.Mind(c), time.perf_counter()
        self.bed = bed * .07 * 10 ** (-c.noise[1] / 20) if c.noise else None
        self.bed_at = self.r.randrange(len(bed) - RATE)
        self.queue, self.queued, self.position, self.volume = [], 0, 0, 1.
        self.speech, self.spoke_until, self.first_heard, self.fast = [], None, None, False
        self.playing, self.reply, self.all_sent = False, None, False
        self.plan, self.said, self.delays, self.stops, self.overlaps = None, [], [], [], []
        self.lines, self.book_events, self.done, self.mhm = [], 0, False, list(c.lines.get('mhm', []))
        self.pending, self.track, self.ticks = None, [] if record else None, 0
        self.cut_done, self.after_cut = False, None
        self.echo_line = np.zeros(RATE)
        self.call = None
        self.last_text, self.underrun = '', 0.
        self.asleep = 0

    now = staticmethod(time.perf_counter)

    # ---- what the receptionist's side sends
    def send(self, kind, *a):
        if kind == 'audio':
            words, x = a
            self.queue.append(x.astype(np.float32) / 32768)
            self.queued += len(x)
            return
        m = a[0]
        if m['kind'] == 'reply':
            self.reply, self.position, self.queue, self.queued = m, 0, [], 0
            self.playing, self.first_heard, self.all_sent, self.volume = True, None, False, 1.
            self.plan_overlap(m)
        elif m['kind'] == 'all_sent':
            self.all_sent = True
        elif m['kind'] == 'duck':
            self.volume = .25 if m['on'] else 1.
            if m['on'] and self.overlaps and 'ducked' not in self.overlaps[-1]:
                self.overlaps[-1]['ducked'] = self.now()
        elif m['kind'] == 'stop':
            self.playing, self.queue = False, []
            if self.overlaps and 'stopped' not in self.overlaps[-1] and self.now() - self.overlaps[-1]['at'] < 4:
                self.overlaps[-1]['stopped'] = self.now()
            else:
                self.overlaps.append(dict(kind='none', at=self.now(), stopped=self.now()))
        elif m['kind'] == 'heard':
            self.lines.append(dict(who='desk', text=m['text'], cut=m['cut'], at=self.now() - self.t0))
            self.last_text = m['text']
            if self.after_cut and not m['cut']:
                self.pending, self.after_cut = None, None
            if not m['cut']:
                self.answer_after(self.r.uniform(.45, .9))
            elif self.overlaps and self.overlaps[-1]['kind'] != 'cut':
                self.answer_after(1.2)  # we stopped for no good reason: after a moment they just go on
        elif m['kind'] == 'said':
            self.said.append(m['text'])
        elif m['kind'] == 'end':
            self.done = True

    def plan_overlap(self, m):
        self.plan = None
        L = self.c.lines
        long = len(m['text']) > 45
        want = {'offer': 'offer', 'read_back': 'confirm', 'greet': 'greet'}.get(m['act'], 'name')
        if L.get('cut') and not self.cut_done and long and (want == L['cut_at'] or len(self.lines) > 6):
            self.plan = ('cut', L['cut'], self.r.uniform(.8, 2.2))
        elif self.mhm and long and len(self.lines) > 1:
            self.plan = ('mhm', self.mhm.pop(0), self.r.uniform(.7, 1.6))
        self.fast = not self.plan and not self.c.echo and self.track is None

    def answer_after(self, wait):
        self.pending = self.now() + wait

    # ---- the caller
    def speak(self, text, kind='line'):
        x = self.mouth.say(spoken(text), self.c)
        if self.c.pause and kind == 'line' and len(text) > 45 and ' ' in text:  # stops to think at a natural place
            at = min((m.start() for m in re.finditer(r'(?<=\w)[, ]+(?=for|to|at|on|my|around|please|January|this|next)', text) if m.start() > 12), default=None)
            if at:
                x = np.concatenate([self.mouth.say(spoken(text[:at]), self.c), np.zeros(int(self.r.uniform(.45, .8) * RATE), np.float32), self.mouth.say(spoken(text[at:].strip(' ,')), self.c)])
        self.speech, self.speech_kind = [x], kind
        self.lines.append(dict(who='caller', text=text, at=self.now() - self.t0, kind=kind))
        if kind == 'line':
            self.spoke_until, self.wait_for = None, True
        else:
            self.overlaps.append(dict(kind=kind, at=self.now(), words=text))

    async def think(self):
        """Time to say something?"""
        now = self.now()
        if self.plan and self.playing and self.first_heard and now - self.first_heard > self.plan[2]:
            kind, text, _ = self.plan
            self.plan = None
            if kind == 'cut':
                self.cut_done = True
                self.after_cut = now
            self.speak(text, kind)
            if kind == 'cut':
                self.pending = now + len(self.speech[0]) / RATE + 3.2
        if self.pending and now >= self.pending and not self.speech:
            was_cut, self.pending = self.after_cut, None
            self.after_cut = None
            text = 'Okay, sorry, go on.' if was_cut else self.mind.reply(self.last_text)
            if text is None:
                self.done = True
                return
            await asyncio.get_running_loop().run_in_executor(None, self.mouth.say, spoken(text), self.c)
            self.speak(text)

    def hurry(self):
        return self.track is None and bool(self.speech) and self.speech_kind == 'line' and not self.playing and len(self.speech[0]) > .8 * RATE

    # ---- 20 ms of telephone
    def tick(self):
        """Move playback on, and return the next bit of microphone sound."""
        self.ticks += 1
        n = int(OUT * .02)
        out = np.zeros(n, np.float32)
        if self.playing:
            if self.queue and self.first_heard is None:
                self.first_heard = self.now()
                if self.spoke_until and self.reply['act'] != 'nudge':
                    self.delays.append(self.first_heard - self.spoke_until)
                self.spoke_until = None
            for _ in range(6 if self.fast else 1):
                got, left = [], n
                while left and self.queue:
                    x = self.queue[0][:left]
                    got.append(x)
                    self.queue[0] = self.queue[0][len(x):]
                    if not len(self.queue[0]):
                        self.queue.pop(0)
                    left -= len(x)
                if left and self.first_heard and not self.all_sent and not self.fast:
                    self.underrun += left / OUT
                self.position += n - left
                if got:
                    y = np.concatenate(got) * self.volume
                    out = np.pad(y, (0, n - len(y)))
                    if self.track is not None:
                        self.track.append(('desk', self.ticks * .02, y.copy()))
            if self.all_sent and not self.queue:
                self.playing = False
        x = np.zeros(self.TICK, np.float32)
        if self.speech:
            s = self.speech[0]
            x[:min(self.TICK, len(s))] = s[:self.TICK]
            self.speech[0] = s[self.TICK:]
            if not len(self.speech[0]):
                self.speech = []
                if self.speech_kind == 'line':
                    self.spoke_until = self.now() - (self.TICK - min(self.TICK, len(s))) / RATE
            if self.track is not None:
                self.track.append(('caller', self.ticks * .02, x.copy()))
        self.echo_line = np.concatenate([self.echo_line, to_rate(out, OUT, RATE)[:self.TICK]])[-RATE:]
        if self.c.echo:
            d = int(.12 * RATE)
            for late, level in ((0, .75), (.013, .45), (.029, .35), (.053, .25), (.091, .15)):  # the room, not only a delay
                k = d + int(late * RATE)
                x = x + self.c.echo * level * self.echo_line[-k - self.TICK:-k]
        if self.bed is not None:
            x = x + self.bed[self.bed_at:self.bed_at + self.TICK]
            self.bed_at = (self.bed_at + self.TICK) % (len(self.bed) - self.TICK)
        return x


async def run_call(c, kit, setting, record=False):
    book = callers.setup(c)
    before = snapshot(book)
    phone = Phone(c, kit['mouth'], kit['bed'], record)
    if setting.startswith('baseline'):
        from evals.naive import NaiveCall
        call = NaiveCall(book, kit['naive'], kit['ears'], kit['turn'], kit['voice'], phone.send, SETTINGS['baseline'])
    else:
        call = Call(Desk(book, lambda: callers.NOW), kit['brain'], kit['ears'], kit['turn'], kit['voice'], phone.send, SETTINGS[setting])
    phone.call = call
    await call.start()
    t, begun, i = time.perf_counter(), time.perf_counter(), 0
    while not phone.done and time.perf_counter() - begun < 240:
        await phone.think()
        for _ in range(3 if phone.hurry() else 1):
            x = phone.tick()
            call.played(phone.position)
            await call.hear(x)
        i += 1
        await asyncio.sleep(max(0, t + i * .02 - time.perf_counter()))
        if time.perf_counter() - (t + i * .02) > .5:  # the machine was busy elsewhere: don't rush to catch up
            t = time.perf_counter() - i * .02
    ok, why = judge(c, before, book, ' '.join(x['text'] for x in phone.lines if x['who'] == 'desk'))
    rows = []
    for e in call.log:
        m, end = e.get('marks', {}), e.get('ended')
        rows.append({k: e.get(k) for k in ('said', 'action', 'reply', 'act', 'finished', 'model', 'tools')} | {'marks': {k: round(v - end, 3) for k, v in m.items() if isinstance(v, float)} if end else {}})
    over = [dict(kind=o['kind'], words=o.get('words'), ducked=round(o['ducked'] - o['at'], 3) if 'ducked' in o else None, stopped=round(o['stopped'] - o['at'], 3) if 'stopped' in o else None) for o in phone.overlaps]
    return dict(id=c.id, kind=c.kind, ok=ok, why=why, delays=[round(d, 3) for d in phone.delays], overlaps=over, noise=c.noise, echo=c.echo, pause=c.pause, lines=phone.lines, turns=rows,
                underrun=round(phone.underrun, 2), errors=[repr(e) for e in call.errors], events=[{k: v for k, v in e.items() if k in ('kind', 'why', 'words')} for e in call.events], seconds=round(time.perf_counter() - begun, 1)), phone


def kit_for(settings, voice='supertonic'):
    full_speed()
    kit = dict(ears=Ears(careful=any(s != 'live-words-only' for s in settings)), turn=TurnEnd(), voice=Voice('kokoro', 3, 1.08) if voice == 'kokoro' else Voice() if voice == 'supertonic' else Voice('piper', int(voice)), mouth=Mouth(), bed=noise_bed(), brain=Brain())
    if any(s.startswith('baseline') for s in settings):
        from evals.naive import Naive
        kit['naive'] = Naive()
    return kit


async def main():
    p = argparse.ArgumentParser()
    p.add_argument('split', choices=['dev', 'test'])
    p.add_argument('settings', nargs='+')
    p.add_argument('--only')
    p.add_argument('--first', type=int)
    p.add_argument('--voice', default='supertonic', help="supertonic, kokoro, or the number of a Piper voice")
    p.add_argument('--tag', default='', help='added to the name of the results file')
    p.add_argument('--quiet', type=int, default=0, help='wait up to this many times 5 s for other programs to calm down')
    p.add_argument('--minutes', type=float, default=80)
    a = p.parse_args()
    kit, start = kit_for(a.settings, a.voice), time.time()
    await kit['brain'].warm()
    kit['turn'](np.zeros(RATE, np.float32))
    from desk.call import warm_up
    warm_up(kit['voice'], Desk(callers.setup(callers.make('dev')[0]), lambda: callers.NOW))
    cs = [c for c in callers.make(a.split) if a.only is None or c.kind in a.only.split(',') or c.id in a.only.split(',')][:a.first]
    (ROOT / 'evals/results').mkdir(exist_ok=True)
    for setting in a.settings:
        f = ROOT / f'evals/results/{a.split}-{setting}{a.tag}.jsonl'
        have = {json.loads(x)['id'] for x in f.read_text(encoding='utf-8').splitlines()} if f.exists() else set()
        for c in cs:
            if c.id in have:
                continue
            if time.time() - start > a.minutes * 60:
                print('time is up, run again to go on')
                return
            before = busy()
            for _ in range(a.quiet):  # delays are only worth measuring on a quiet laptop
                if before < .3:
                    break
                await asyncio.sleep(4)
                before = busy()
            began = time.time()
            r, _ = await run_call(c, kit, setting)
            r |= dict(busy=before, began=round(began, 1), ended=round(time.time(), 1))  # the times are for evals.asleep
            with open(f, 'a', encoding='utf-8') as out:
                out.write(json.dumps(r) + '\n')
            print(f"{setting} {c.id} {c.kind:11} {'ok  ' if r['ok'] else 'MISS'} {r['why']:30} delays {r['delays']} {r['seconds']} s", flush=True)

if __name__ == '__main__':
    asyncio.run(main())
