"""One live call. Sound comes in 20 ms at a time, sound goes out in short pieces, and the stages overlap:

  caller speaks    live words appear while they talk
  a short pause    straight away: careful transcript -> model -> first words of the reply are made, on a guess that they are finished
  meanwhile        the turn detector decides how long to wait. If they go on talking, the guess is thrown away and nothing was saved
  turn is over     the reply is usually ready: it is sent, and only now is anything written to the appointment book
  we are speaking  the microphone stays open. Speech lowers our volume at once, then the words decide:
                   "mhm" or our own echo -> carry on. Anything else -> stop, and remember only what was heard

`Settings` switches each of these off on its own, which is how their effect is measured.
"""
import asyncio, re, time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher

import numpy as np

from . import dates
from .brain import BACKCHANNEL
from .calendar import Taken
from .speech import RATE, Loudness, Vad, pieces
from .talk import AGAIN, Reply, State

# A sentence that ends in one of these is not finished, whatever it sounds like.
OPEN = re.compile(r"\b(to|on|at|the|an?|my|is|for|with|and|or|but|if|um+|uh+|er|can|could|would|i|it's|i'm|i'd|of|from|around|about|maybe|because|so|like)[,. ]*$", re.I)
STOP = re.compile(r"\b(wait|stop|hold on|hang on|no|sorry|excuse me|actually|one (second|moment|question)|but)\b", re.I)


SPOKEN_DIGIT = r'(?:oh|zero|one|two|three|four|five|six|seven|eight|nine)'
OR = re.compile(rf'(?<=[a-z] )or(?= {SPOKEN_DIGIT}\b)', re.I)  # "five or one" is "five oh one"; at the start it is a lost "four"
ECHO = .4  # above this share of our own voice, it is an echo
NODS = 'mhm mmhm mm-hmm hmm uh-huh huh okay right yeah yep yes sure i see got it alright all right great good cool oh ah aha'.split() + ['i see', 'got it', 'all right', 'uh huh', 'mm hmm']
LIKELY = {'confirm': [({'do': 'yes'}, 'Yes.')], 'offer': [({'do': 'yes'}, 'Yes.'), ({'do': 'pick', 'which': 'first'}, 'The first one.'), ({'do': 'pick', 'which': 'second'}, 'The second one.')],
          'book_visit': [({'do': 'yes'}, 'Yes.')], 'phone': [({'do': 'set'}, '202 555 0100')], 'more': [({'do': 'no'}, 'No.')]}


def without_ours(said, last):
    """"Shall I book it? Yes." -> "Yes.": the end of our own question sometimes comes back through the microphone."""
    first, mark, rest = said.partition('?')
    ours = re.findall(r"[\w']+", last.lower())
    words = re.findall(r"[\w']+", first.lower())
    if not mark or not re.search(r'\w', rest) or not words or len(words) > 6 or not last.rstrip().endswith('?'):
        return said
    return rest.strip() if SequenceMatcher(None, ' '.join(words), ' '.join(ours[-len(words):])).ratio() > .6 else said


@dataclass
class Settings:
    guess_early: bool = True      # start on the reply at the first short pause
    turn_model: bool = True       # listen for a finished turn, instead of always waiting the same time
    careful: bool = True          # second pass of speech recognition over the finished sentence
    pieces: bool = True           # speak the first piece while the rest is being made
    keep: bool = True             # reuse the sound of sentences said before
    ahead: bool = True            # make the first words of likely next replies while the caller is still talking
    barge: str = 'words'          # 'words': tell "mhm" and echo from a real interruption, 'any': stop at any sound, 'off': never stop
    heard_only: bool = True       # after an interruption, remember only what was heard
    room: bool = True             # learn how loud the room is, and leave out people talking behind the caller
    again: bool = True            # a phone number without ten digits is listened to again, slowed down
    fixed_wait: float = .8        # seconds of silence that end a turn when there is no turn model
    pause: float = .16            # silence that starts the guess
    quick: float = .24            # wait when the turn model is sure, usual, and when it thinks they will go on
    usual: float = .5
    slow: float = 1.4


@dataclass
class Turn:
    """A reply being prepared, on the guess that the caller has finished."""
    audio: np.ndarray
    ended: float                              # when their last sound came in
    said: str = ''
    finished: float = None                    # the turn model's verdict, 0 to 1
    state: State = None
    before: State = None
    action: dict = None
    reply: object = None
    sound: list = field(default_factory=list)  # (words, samples)
    typed: bool = False
    stream: object = None                     # the live recogniser's place in this sentence
    ready: asyncio.Event = None               # the first piece can be played
    marks: dict = field(default_factory=dict)
    task: asyncio.Task = None


class Call:
    """`send` takes ('audio', words, samples), ('text', dict). Everything it is told comes through `hear` and `played`."""

    def __init__(self, desk, brain, ears, turn_end, voice, send, settings=None, now=time.perf_counter):
        self.desk, self.brain, self.ears, self.turn_end, self.voice, self.send = desk, brain, ears, turn_end, voice, send
        self.set, self.now = settings or Settings(), now
        self.vad, self.loudness, self.pool, self.live = Vad(), Loudness(), ThreadPoolExecutor(3), ThreadPoolExecutor(1)
        self.state = State()
        self.left = np.zeros(0, np.float32)      # sound not yet given to the speech detector
        self.recent = np.zeros(0, np.float32)    # the last half second, so the first sound of a word is kept
        self.talking, self.quiet, self.speech_ms, self.utterance = False, 0., 0, []
        self.stream, self.words, self.feeding, self.waiting_sound = None, '', None, []
        self.turn = None
        self.last_turn = None
        self.playing = None                      # what we are saying: dict(turn, pieces, total, done)
        self.position = 0                        # samples of it that have come out of their loudspeaker
        self.ducked, self.over = False, False
        self.log = []                            # one entry per turn, with every timing
        self.errors = []                         # anything that went wrong inside; the caller hears "Sorry, I didn't catch that"
        self.events = []                         # interruptions, and sounds that were ignored
        self.speaker = self.future = None
        self.answering = None                    # (turn, task): decided, but nothing said or saved yet
        self.ours, self.ours_ended, self.echo_at = np.zeros(0, np.float32), None, -9.  # our own voice at 16 kHz, to recognise it in the microphone
        self.idle_since, self.nudges = None, 0

    # ---- starting and saying
    async def start(self):
        r = self.desk.greeting()
        self.state.last, self.state.reply = r.text, r
        t = Turn(np.zeros(0), self.now(), reply=r, state=self.state, before=self.state, ready=asyncio.Event())
        await self.speak(t)

    async def nudge(self):
        """Nobody has said anything for a while: ask again, and after three times say goodbye."""
        self.idle_since, self.nudges = None, self.nudges + 1
        old = self.state.reply
        if self.nudges > 2:
            r = self.desk.bye()
        else:
            r = replace(old, text='Are you still there? ' + (old.text if old.act not in ('greet', 'nudge') else ''), write=None, act='nudge')
        await self.speak(Turn(np.zeros(0), self.now(), reply=r, state=self.state, before=self.state, ready=asyncio.Event()))

    async def make_sound(self, turn, text):
        loop = asyncio.get_running_loop()
        for i, p in enumerate(pieces(text) if self.set.pieces else [text]):
            if not self.set.keep:
                self.voice.kept.pop(p.strip(), None)
            turn.sound.append((p, await loop.run_in_executor(self.pool, self.voice.say, p)))
            if i == 0:
                turn.marks['voice'] = self.now()
                turn.ready.set()
        turn.marks['voice_all'] = self.now()

    async def speak(self, turn):
        """Send the reply piece by piece, as it is made."""
        if turn.task is None and not turn.sound:
            turn.task = asyncio.create_task(self.make_sound(turn, turn.reply.text))
        self.playing = dict(turn=turn, sent=[], total=0, done=False)
        self.position, self.ducked = 0, False
        self.ours, self.ours_ended = np.zeros(0, np.float32), None
        self.send('text', dict(kind='reply', text=turn.reply.text, act=turn.reply.act, waiting=turn.reply.waiting))
        self.speaker = asyncio.create_task(self._send_pieces(turn, self.playing))

    async def _send_pieces(self, turn, playing):
        i = 0
        while True:
            await turn.ready.wait()
            while i < len(turn.sound):
                words, x = turn.sound[i]
                if i == 0:
                    turn.marks['first_sound'] = self.now()
                playing['sent'].append((words, len(x)))
                playing['total'] += len(x)
                self.ours = np.concatenate([self.ours, np.interp(np.arange(0, len(x), self.voice.rate / RATE), np.arange(len(x)), x).astype(np.float32) / 32768])
                self.send('audio', words, x)
                i += 1
            if turn.task.done():
                if turn.task.exception():
                    raise turn.task.exception()
                if i == len(turn.sound):
                    break
            await asyncio.sleep(.005)
        playing['done'] = True
        self.send('text', dict(kind='all_sent'))
        if self.set.ahead and self.set.keep:
            self.future = asyncio.create_task(self.look_ahead(turn))

    async def look_ahead(self, turn):
        """The next reply can often be known now: try the likely answers, which saves nothing, and make the first words of each."""
        state = self.desk.heard(turn.state, turn.reply, turn.reply.text)
        for action, said in LIKELY.get(turn.reply.waiting, ()):
            try:
                _, r = self.desk.step(state, action, said)
            except Exception:  # a guess that makes no sense here
                continue
            for p in pieces(r.text)[:2]:
                if self.turn or self.answering:
                    return  # the real one is being made, stay out of its way
                if p.strip() not in self.voice.kept:
                    await asyncio.get_running_loop().run_in_executor(self.pool, self.voice.say, p)

    def heard_text(self):
        """The words that have really come out of their loudspeaker."""
        out, left = '', self.position
        for words, n in self.playing['sent']:
            if left >= n:
                out += words
            else:
                cut = words[:int(len(words) * left / n)]
                out += cut[:cut.rfind(' ') + 1] if len(cut) < len(words) else cut
                break
            left -= n
        return out.strip()

    def played(self, samples):
        """The caller's side reports how far playback has come."""
        if self.playing:
            self.position = samples
            if self.playing['done'] and samples >= self.playing['total']:
                self.finish_speaking()

    def finish_speaking(self, cut=False):
        p, self.playing = self.playing, None
        end = int(self.position * RATE / self.voice.rate)
        self.ours, self.ours_ended = self.ours[:end], (self.now(), end)
        r = p['turn'].reply
        if cut:
            self.playing = p
            text = self.heard_text() if self.set.heard_only else r.text
            self.playing = None
            self.speaker.cancel()
            if p['turn'].task and not p['turn'].task.done():
                p['turn'].task.cancel()
        else:
            text = r.text
        self.state = self.desk.heard(self.state, r, text)
        if cut:
            self.state.last = text + ' (interrupted)' if text != r.text else text
        self.send('text', dict(kind='heard', text=text, cut=cut))
        if r.end and not cut:
            self.over = True
            self.send('text', dict(kind='end'))
        self.idle_since = self.now()

    async def typed(self, text):
        """The same call without a microphone: a typed line is a finished turn."""
        if self.playing:
            self.send('text', dict(kind='stop'))
            self.speaker.cancel()  # they have read the whole reply, however much of it was spoken
            self.finish_speaking()
        if self.over:
            return
        self.drop_guess()
        if self.answering:
            self.answering[1].cancel()
            self.answering[0].task.cancel()
        self.talking, self.utterance, self.waiting_sound, self.stream, self.speech_ms = False, [], [], None, 0
        self.idle_since = None
        t = Turn(np.zeros(0, np.float32), self.now(), said=text, finished=1., typed=True, ready=asyncio.Event(), before=self.state)
        t.marks['words'] = t.marks['decided'] = self.now()
        t.task = asyncio.create_task(self.think(t))
        self.answering = (t, asyncio.create_task(self.answer(t)))

    def typing(self):
        """They are typing: do not ask whether they are still there."""
        if self.idle_since:
            self.idle_since = self.now()

    def close(self):
        for task in (self.speaker, self.future, self.turn and self.turn.task, self.answering and self.answering[1]):
            if task:
                task.cancel()
        self.pool.shutdown(wait=False)
        self.live.shutdown(wait=False)

    # ---- hearing
    async def hear(self, x):
        """20 ms of microphone sound, 16 kHz, -1 to 1."""
        if self.over:
            return
        self.recent = np.concatenate([self.recent, x])[-RATE // 2:]
        self.left = np.concatenate([self.left, x])
        if self.talking:
            self.utterance.append(x)
            self.waiting_sound.append(x)
        if self.idle_since and not (self.playing or self.talking or self.answering) and self.now() - self.idle_since > (25 if self.state.reply and self.state.reply.act == 'type' else 7 if self.nudges else 5):
            await self.nudge()
        while len(self.left) >= Vad.SIZE:
            block, self.left = self.left[:Vad.SIZE], self.left[Vad.SIZE:]
            await self._block(self.vad(block), block)
        if self.talking and self.feeding is None and sum(map(len, self.waiting_sound)) >= RATE * .08:
            self.feed()

    def feed(self):
        """Live words, in the background: at most one job at a time, always with everything that came in."""
        chunk, self.waiting_sound = np.concatenate(self.waiting_sound), []
        stream = self.stream

        def done(f):
            self.feeding = None
            if stream is self.stream and self.talking and not f.cancelled() and not f.exception():
                if f.result() != self.words:
                    self.words = f.result()
                    self.send('text', dict(kind='words', text=self.words))
                if self.playing:
                    self.judge()
        self.feeding = asyncio.get_running_loop().run_in_executor(self.live, self.ears.feed, stream, chunk)
        self.feeding.add_done_callback(done)

    async def _block(self, p, block):
        ms = 1000 * Vad.SIZE / RATE
        level = .6 if self.playing else .45
        over = self.loudness(block, self.talking, learn=not self.playing) if self.set.room else 1.
        loud = over > 0                                            # not the people behind them
        ours = self.echo_share() if p > level and loud and self.set.barge == 'words' else 0.
        if self.set.room and loud and ours > .1:                   # what is left without our own voice must still be a caller
            loud = over + 10 * np.log10(1.001 - min(1., ours)) > 0
        if ours > ECHO:
            self.echo_at = self.now()
            if self.talking and not self.playing and self.theirs < 6:  # so far this was only the end of our own sentence
                self.ignore('echo')
                return
        elif p > level and loud and self.talking:
            self.theirs += 1
        if p > level and loud:
            self.speech_ms += ms
            if not self.talking and self.speech_ms >= (96 if self.playing else 64):
                if ours <= ECHO:
                    self.begin()
            if self.talking and self.speech_ms >= 64:  # a single click is not enough
                self.drop_guess()                      # they were not finished after all
                self.quiet, self.last_sound = 0., self.now()
        else:
            if p < .3 or not loud:
                self.speech_ms = 0
            if self.talking:
                self.quiet += ms / 1000
                await self._pause()

    def begin(self):
        self.talking, self.quiet, self.words, self.theirs = True, 0., '', 0
        recent = self.recent[-int(.2 * RATE):] if self.now() - self.echo_at < .7 else self.recent  # not our own last words
        self.utterance, self.waiting_sound = [recent.copy()], [recent.copy()]
        self.stream, self.started = self.ears.stream(), self.now()
        self.last_sound = self.now()
        if self.playing:
            if self.set.barge == 'any':
                self.interrupt('sound')
            elif self.set.barge == 'words' and not self.ducked:
                self.ducked = True
                self.send('text', dict(kind='duck', on=True))
        elif self.answering:  # they went on just after we decided they were done: join the two halves
            t, task = self.answering
            self.answering = None
            task.cancel()
            t.task.cancel()
            self.utterance.insert(0, t.audio)
            self.waiting_sound.insert(0, t.audio)

    # ---- interrupted, or not?
    def judge(self, final=False):
        """Called with every new word while we are speaking."""
        if self.set.barge != 'words' or not self.playing:
            return
        w, spoke = self.words.strip(), self.now() - self.started
        if self.echo_share() > ECHO:
            self.echo_at = self.now()
            return self.ignore('echo')
        if not w:
            if final:
                self.ignore('noise')
            return
        if self.is_echo(w):
            if final or spoke > .5:
                self.ignore('echo')
            return
        if BACKCHANNEL.match(w) and not STOP.search(w):
            if final:
                self.backchannel(w)
            return
        if len(w) > 1 and not any(x.startswith(w.lower()) for x in NODS) and spoke > .3 or STOP.search(w) or len(re.findall(r"\w+", w)) >= 2 or spoke > .7 or final:
            self.interrupt(w)

    def echo_share(self):
        """How much of the last 0.3 s in the microphone is our own voice coming back, 0 to 1. We know exactly what we sent,
        so it is a search for that sound at every delay up to 0.6 s."""
        if self.playing:
            at = int(self.position * RATE / self.voice.rate)
        elif self.ours_ended and self.now() - self.ours_ended[0] < .7:
            at = self.ours_ended[1] + int((self.now() - self.ours_ended[0]) * RATE)
        else:
            return 0.
        x = self.recent[-int(.3 * RATE):]
        a, b = at - len(x) - int(.6 * RATE), at + int(.08 * RATE)
        y = self.ours[max(0, a):max(0, b)]
        y = np.concatenate([np.zeros(max(0, -a), np.float32), y])
        y = np.concatenate([y, np.zeros(max(0, b - a - len(y)), np.float32)])
        n = 1 << int(np.ceil(np.log2(len(y) + len(x))))
        match = np.fft.irfft(np.fft.rfft(y, n) * np.conj(np.fft.rfft(x, n)), n)[:len(y) - len(x) + 1]
        power = np.cumsum(np.concatenate([[0.], y.astype(np.float64) ** 2]))
        power = power[len(x):] - power[:-len(x)]
        loud = power > .1 * power.max()  # a quiet stretch would match anything
        if not power.max() > 1e-3:
            return 0.
        return float((match[loud] ** 2 / (power[loud] * float(np.sum(x.astype(np.float64) ** 2)) + 1e-9)).max())

    def is_echo(self, w):
        """Their microphone picked up our own voice: most of the words are ones we have just said."""
        said = re.findall(r"[a-z']+|\d+", (' '.join(x for x, _ in self.playing['sent'])).lower())
        got = re.findall(r"[a-z']+|\d+", w.lower())
        if not got or not said:
            return False
        from .speech import spoken
        ours = set(said) | set(re.findall(r"[a-z']+", spoken(self.heard_text() + ' ' + ' '.join(said)).lower()))
        got_last = got[-1]  # may still be half a word
        same = sum(g in ours or g is got_last and len(g) > 1 and any(o.startswith(g) for o in ours) or len(g) > 3 and any(o.startswith(g[:4]) for o in ours) for g in got)
        return same / len(got) >= (.6 if len(got) > 2 else 1) and not STOP.search(w)

    def backchannel(self, w):
        """A "yes" just as we finish a yes-or-no question is an answer. Anywhere else it only means "I'm listening"."""
        r = self.playing['turn'].reply
        left = (self.playing['total'] - self.position) / self.voice.rate
        if r.waiting in ('confirm', 'more') and self.playing['done'] and left < .9 and re.search(r'\b(yes|yeah|yep|okay|ok|sure|right)\b', w, re.I):
            self.interrupt(w)
        else:
            self.ignore('backchannel')

    def ignore(self, why):
        self.events.append(dict(kind='ignored', why=why, words=self.words, at=self.now(), started=self.started))
        self.talking, self.utterance, self.waiting_sound, self.stream, self.speech_ms = False, [], [], None, 0
        self.drop_guess()
        if self.ducked:
            self.ducked = False
            self.send('text', dict(kind='duck', on=False))

    def interrupt(self, why):
        self.send('text', dict(kind='stop'))
        self.events.append(dict(kind='interrupted', why=why, at=self.now(), started=self.started, heard=self.heard_text(), of=self.playing['turn'].reply.text))
        self.ducked = False
        self.finish_speaking(cut=True)

    # ---- is the turn over?
    async def _pause(self):
        if self.playing:  # a short sound over our voice, now finished
            if self.quiet >= .25 and self.set.barge == 'words':
                if self.waiting_sound and self.feeding is None:
                    self.feed()
                if self.quiet >= .4:
                    self.judge(final=True)
            elif self.set.barge == 'off' and self.quiet >= .3:
                self.ignore('not listening')
            return
        if self.set.guess_early and self.turn is None and self.quiet >= self.set.pause or self.turn is None and self.quiet >= self.wait():
            self.guess()
        if self.turn and self.quiet >= self.wait():
            if self.turn.finished is None and self.set.turn_model and self.quiet < self.set.usual:
                return
            turn, self.turn = self.turn, None
            self.talking, self.utterance, self.stream, self.speech_ms, self.quiet = False, [], None, 0, 0.
            turn.marks['decided'] = self.now()
            self.answering = (turn, asyncio.create_task(self.answer(turn)))

    def wait(self):
        """How much silence ends this turn."""
        s = self.set
        if not s.turn_model:
            return s.fixed_wait
        if self.state.waiting == 'phone':  # numbers are said in groups: wait for all ten digits
            n = dates.phone(self.turn.said if self.turn and self.turn.said else self.words)
            if n:  # a number that starts with 0 can have nine digits or ten, so give it a moment longer
                return s.slow if not dates.whole_phone(n) else s.usual if n[0] in '0+' else s.quick
        if OPEN.search(self.turn.said if self.turn and self.turn.said else self.words):
            return s.slow
        p = self.turn.finished if self.turn else None
        return s.usual if p is None else s.quick if p > .8 else s.usual if p > .4 else s.slow

    def guess(self):
        """Prepare a reply now. It is only used if they really have finished, and saves nothing until then."""
        audio = np.concatenate(self.utterance)
        self.turn = t = Turn(audio, self.last_sound, ready=asyncio.Event(), before=self.state, stream=self.stream)
        t.marks['pause'] = self.now()
        t.task = asyncio.create_task(self.prepare(t, self.words))

    def drop_guess(self):
        if self.turn:
            self.turn.task.cancel()
            self.turn = None

    async def prepare(self, t, live):
        loop = asyncio.get_running_loop()
        verdict = loop.run_in_executor(self.pool, self.turn_end, t.audio) if self.set.turn_model else None
        if verdict:
            verdict.add_done_callback(lambda f: f.cancelled() or setattr(t, 'finished', f.result()))
        if self.set.careful:
            t.said = await loop.run_in_executor(self.pool, self.ears.read, t.audio)
            if self.set.again and getattr(t.before, 'waiting', None) == 'phone':  # "five five five" is written as 55 now and then
                t.said = OR.sub('oh', t.said)
                for slower in (1.15, 1.3):
                    if not 7 <= len(dates.phone(t.said)) <= 13 or dates.whole_phone(dates.phone(t.said)):
                        break
                    again = await loop.run_in_executor(self.pool, self.ears.read, t.audio, slower)
                    t.said = again if dates.whole_phone(dates.phone(again)) else t.said
        else:
            t.said = await self.live_words(t, live)
        if self.set.barge == 'words':
            t.said = without_ours(t.said, getattr(t.before, 'last', ''))
        t.marks['words'] = self.now()
        if not re.search(r'\w', t.said):
            t.marks['empty'] = True
            t.ready.set()
            return
        await self.think(t)

    async def live_words(self, t, live):
        if t.stream is None:
            return live
        if self.feeding:
            await asyncio.wait([self.feeding])
        # the live model holds its last words back until it hears more: silence lets them out
        return await asyncio.get_running_loop().run_in_executor(self.live, self.ears.feed, t.stream, np.zeros(int(RATE * .5), np.float32)) or live

    async def think(self, t):
        t.action, t.model = await self.brain.decide(t.said, t.before)
        t.marks['model'] = self.now()
        if t.action.get('do') == 'wait':
            t.ready.set()
            return
        t.state, t.reply = self.desk.step(t.before, t.action, t.said)
        if t.typed:
            t.ready.set()  # shown at once, the voice follows
        await self.make_sound(t, t.reply.text)

    async def answer(self, t):
        """The turn is certain: save what has to be saved, and speak."""
        while not t.ready.is_set() and not t.task.done():
            await asyncio.sleep(.003)
        if t.task.done() and not t.task.cancelled() and t.task.exception():
            self.errors.append(t.task.exception())  # never leave a caller in silence
            t.action, t.state = dict(do='say'), t.before
            sorry = "Sorry, I didn't catch that."
            t.reply = self.desk.back_to(t.before, sorry, 'How can I help?', None, act='say') if hasattr(self.desk, 'back_to') else Reply(sorry, act='say')
            t.sound, t.ready, t.task = [], asyncio.Event(), None
        self.answering, self.idle_since = None, self.now()  # from here on it counts
        if t.marks.get('empty'):
            return
        self.nudges = 0
        self.send('text', dict(kind='said', text=t.said))
        if t.action.get('do') == 'wait':
            self.log.append(dict(said=t.said, action=t.action))
            return
        if t.reply.write:
            try:
                t.reply.write()
                self.send('text', dict(kind='book'))
            except Taken:  # another call got there first
                t.task.cancel()
                t.state, t.reply = self.desk.lost(t.before)
                t.sound, t.task, t.ready = [], None, asyncio.Event()
        self.state, self.last_turn = t.state, t
        await self.speak(t)
        await t.ready.wait()
        await asyncio.sleep(0)
        self.log.append(dict(said=t.said, action=t.action, reply=t.reply.text, act=t.reply.act, finished=t.finished, model=t.model,
                             ended=t.ended, marks=t.marks, waiting=t.before.waiting))


def warm_up(voice, desk, file=None):
    """Say the sentences that never change once before the first call, so they are ready when needed. With a file, that is done only once ever."""
    if file and file.exists():
        with np.load(file) as z:
            voice.kept.update((str(t), z[f's{i}']) for i, t in enumerate(z['texts']))
    known = len(voice.kept)
    c = desk.c
    for text in [desk.greeting().text, 'What day and time would you like?', 'What name is it for?', 'And your phone number?', 'Could I have your first and last name, please?', 'Shall I book it?', 'Shall I cancel it?', 'Is that right?',
                 'What name is the appointment under?', 'And the phone number on the booking?', 'Which day would you like to move it to?', 'Anything else?', "That's cancelled.",
                 'Which would you like?', 'Would that work?', "So that's a ", "Sorry, I didn't catch that.", 'Which day would you like?', 'Okay, nothing is saved.', 'What should I change?',
                 'Are you still there?', f"Thanks for calling {c['name']}.", 'Goodbye!', 'Let me just read that back.', *c['answers'].values(),
                 *[f"So that's a {s['say']}," for s in c['services'].values()], 'That sounds like an emergency.', 'What do you need?', 'Of course.',
                 *AGAIN, *[t for others in AGAIN.values() for t in others]]:
        for p in pieces(text):
            voice.say(p, steps=8)  # nobody is waiting yet, so take more care
    if file and len(voice.kept) > known:
        np.savez(file, texts=np.array(list(voice.kept)), **{f's{i}': x for i, x in enumerate(voice.kept.values())})
