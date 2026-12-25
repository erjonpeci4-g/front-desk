"""The live call with stand-ins for every model: a loud block is speech, and the words are whatever the test says they are."""
import asyncio
from datetime import datetime

import numpy as np
import pytest

from desk import call as C
from desk.calendar import Book
from desk.talk import Desk, State

NOW = datetime(2027, 1, 11, 8)


class Ears:
    words, slow = '', 0

    def stream(self):
        return object()

    def feed(self, stream, x):
        return self.words

    def read(self, x):
        return self.words


class Voice:
    rate = 24000

    def __init__(self):
        self.kept = {}

    def say(self, text):
        return np.ones(int(len(text) * .06 * self.rate), np.int16)


class Brain:
    async def decide(self, said, state):
        return ({'do': 'yes'} if said == 'Yes.' else {'do': 'book', 'service': 'cleaning'}), {'ms': 0}


class Line:
    """Runs a call in real time, sped up by nothing: tests are kept to a second or two."""

    def __init__(self, finished=.95, **settings):
        self.book, self.out, self.ears = Book(':memory:'), [], Ears()
        self.c = C.Call(Desk(self.book, lambda: NOW), Brain(), self.ears, lambda x: finished, Voice(), lambda k, *a: self.out.append((k, *a)), C.Settings(**settings))
        self.c.vad = lambda b: float(np.abs(b).max() > .1)

    async def sound(self, seconds, loud=0., play=1.):
        for _ in range(int(seconds / .02)):
            if self.c.playing:
                self.c.played(int(min(self.c.playing['total'], self.c.position + 480 * play)))
            await self.c.hear(np.full(320, loud, np.float32))
            await asyncio.sleep(.02)

    def kinds(self):
        return [a[0]['kind'] for k, *a in self.out if k == 'text']

    async def greeted(self):
        await self.c.start()
        await self.sound(.6, play=1000)
        assert not self.c.playing


def run(f):
    asyncio.run(f())


def test_answers_soon_after_they_stop():
    async def f():
        a = Line(); await a.greeted()
        a.ears.words = 'A cleaning, please.'
        await a.sound(.5, .5); await a.sound(.6)
        assert a.c.playing and a.c.log[0]['said'] == 'A cleaning, please.'
        m = a.c.log[0]
        assert .2 < m['marks']['first_sound'] - m['ended'] < .5
    run(f)


def test_a_pause_in_the_middle_does_not_end_the_turn():
    async def f():
        a = Line(finished=.1); await a.greeted()
        a.ears.words = 'A cleaning'
        await a.sound(.4, .5); await a.sound(.6)
        assert not a.c.playing and not a.c.log
        a.ears.words = 'A cleaning on Friday.'
        await a.sound(.4, .5); await a.sound(1.7)
        assert [t['said'] for t in a.c.log] == ['A cleaning on Friday.']
    run(f)


@pytest.mark.parametrize('words, stops', [('Mhm.', False), ('Okay.', False), ("I'm the automated", False), ('Wait, actually', True), ('Can I ask something', True)])
def test_what_stops_us(words, stops):
    async def f():
        a = Line(); await a.c.start(); await a.sound(.8)
        a.ears.words = words
        await a.sound(.4, .5); await a.sound(.6)
        assert ('stop' in a.kinds()) == stops
        assert 'duck' in a.kinds()
        if stops:
            heard = next(x[0] for k, *x in a.out if k == 'text' and x[0]['kind'] == 'heard')
            full = a.c.desk.greeting().text
            assert heard['cut'] and full.startswith(heard['text']) and len(heard['text']) < len(full)
        else:
            assert a.c.playing or 'heard' in a.kinds()
            assert not a.c.ducked
    run(f)


def test_an_open_sentence_is_waited_for():
    async def f():
        a = Line(finished=.99); await a.greeted()  # the sound says finished, the words say not
        a.ears.words = 'Can I move it to'
        await a.sound(.4, .5); await a.sound(.8)
        assert not a.c.playing and not a.c.log
    run(f)


def test_nothing_is_saved_on_a_guess():
    """They say yes, then go on before the turn is certain: the booking must not have been written."""
    async def f():
        a = Line(finished=.1); await a.greeted()
        wrote = []
        step = a.c.desk.step

        def spy(*x):
            s, r = step(*x)
            r.write = lambda: wrote.append(1)
            return s, r
        a.c.desk.step = spy
        a.ears.words = 'Yes.'
        await a.sound(.3, .5); await a.sound(.5)
        assert a.c.turn and a.c.turn.reply and not wrote
        a.ears.words = 'Yes, but not on Friday.'
        await a.sound(.3, .5)
        assert not a.c.turn and not wrote
    run(f)


def test_looking_ahead_makes_the_next_words_and_saves_nothing():
    async def f():
        a = Line(); await a.greeted()
        s = a.c.state
        s.task, s.service, s.name, s.waiting = 'book', 'cleaning', 'Emma Dixon', 'phone'
        s.slot = a.book.free('cleaning', [datetime(2027, 1, 14).date()])[0]
        made = []
        a.c.voice.say = lambda t: made.append(t) or np.ones(10, np.int16)
        from desk.talk import Reply
        r = Reply('And your phone number?', 'phone')
        s.reply, s.last = r, r.text
        await a.c.look_ahead(C.Turn(np.zeros(0), 0, reply=r, state=s))
        assert any('cleaning' in m for m in made), made
        assert not a.book.rows("select * from appointments where name = 'Emma Dixon'")
    run(f)


def test_typing_works_without_sound():
    async def f():
        a = Line(); await a.c.start()
        await a.c.typed('A cleaning, please.')
        await asyncio.sleep(.1)
        assert a.c.log[0]['said'] == 'A cleaning, please.' and a.c.playing
        greeting = next(x[0] for k, *x in a.out if k == 'text' and x[0]['kind'] == 'heard')
        assert greeting['text'].endswith('help?') and not greeting['cut']  # typed over, but read in full
    run(f)


def test_silence_is_asked_about():
    async def f():
        a = Line(); await a.greeted()
        a.c.idle_since -= 10
        await a.sound(.1)
        assert 'still there' in a.c.playing['turn'].reply.text
    run(f)


def test_warm_sentences_are_kept_on_disk(tmp_path):
    from desk.speech import pieces
    desk = Desk(Book(':memory:'), lambda: NOW)

    class Keeping(Voice):
        made = 0

        def say(self, text, steps=None):
            if text.strip() not in self.kept:
                self.made += 1
                self.kept[text.strip()] = super().say(text)
            return self.kept[text.strip()]
    a, b = Keeping(), Keeping()
    C.warm_up(a, desk, tmp_path / 'v.npz')
    C.warm_up(b, desk, tmp_path / 'v.npz')
    assert a.made > 20 and b.made == 0 and list(a.kept) == list(b.kept)


def voice_like(seed, seconds):
    """Noise with the loudness of syllables: no two are alike."""
    r = np.random.default_rng(seed)
    x = np.convolve(r.normal(0, 1, int(seconds * 16000)), np.ones(6) / 6, 'same')
    return (x * np.repeat(r.uniform(.1, 1, int(seconds * 5) + 1), 3200)[:len(x)] * .1).astype(np.float32)


@pytest.mark.parametrize('caller, low, high', [(0, .6, 1.), (.2, 0., .4)])
def test_our_own_echo_is_recognised_by_its_sound(caller, low, high):
    a = Line()
    a.c.ours, a.c.playing, a.c.position = voice_like(1, 4), {'turn': None}, int(2 * 24000)
    at, late = 2 * 16000, int(.15 * 16000)
    x = sum(g * a.c.ours[at - late - int(d * 16000) - 8000:at - late - int(d * 16000)] for d, g in ((0, .15), (.02, .06), (.05, .04)))
    a.c.recent = x + voice_like(2, .5)[:8000] * caller * 5
    assert low <= a.c.echo_share() <= high, a.c.echo_share()


def test_people_talking_behind_the_caller_are_below_the_line():
    from desk.speech import Loudness
    r, gate = np.random.default_rng(0), Loudness()
    sound = lambda level: r.normal(0, level, 512).astype(np.float32)
    behind = [gate(sound(.03), False) for _ in range(60)]
    caller = [gate(sound(.1), True) for _ in range(40)]
    after = [gate(sound(.03), True) for _ in range(20)]
    assert max(behind[5:]) < 0 and min(caller[4:]) > 0 and max(after[4:]) < 0


def test_our_own_question_is_taken_off_the_answer():
    from desk.call import without_ours
    ours = "So that's a cleaning. Shall I book it?"
    assert without_ours('Shall I book it? Yes.', ours) == 'Yes.' and without_ours("Call I book it? Yes, that's right.", ours) == "Yes, that's right."
    for same in ('Yes.', 'Shall I book it?', 'What does it cost? And is parking free?'):
        assert without_ours(same, ours) == same


def test_an_error_inside_never_leaves_the_caller_in_silence():
    async def f():
        a = Line(); await a.greeted()
        a.ears.words = 'A cleaning, please.'
        async def broken(*x):
            raise OSError('the model is gone')
        a.c.brain.decide = broken
        await a.sound(.5, .5); await a.sound(1.)
        assert len(a.c.errors) == 1 and any(k == 'text' and x[0]['kind'] == 'reply' and "didn't catch" in x[0]['text'] for k, *x in a.out)
    run(f)


def test_a_number_without_ten_digits_is_listened_to_again_slowed_down():
    async def f():
        a = Line(); await a.greeted()
        a.c.state = State(task='book', waiting='phone')
        a.ears.read = lambda x, slower=1.: '415-555-0157' if slower > 1 else 'Or 155550. 157.'
        await a.sound(.5, .5); await a.sound(1.8)
        assert not a.c.errors and a.c.log[-1]['said'] == '415-555-0157'
    run(f)


def test_or_is_oh_only_between_digits():
    from desk.call import OR
    assert OR.sub('oh', 'three one two five five five or one two eight') == 'three one two five five five oh one two eight'
    assert OR.sub('oh', 'or one five five') == 'or one five five' and OR.sub('oh', 'Or 155550. 157.') == 'Or 155550. 157.'
