"""Simulated callers: 60 for tuning (dev) and 120 for the final score (test). Written by us, spoken by synthetic voices.

A caller has a goal, a way of talking, and one difficulty. It answers whatever it hears the receptionist ask, and corrects
a wrong read-back, the way a person would. It only knows its own facts and what it heard, never what the system thinks.

python -m evals.callers        shows how the sets are made up
"""
import random, re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from desk import dates
from desk.calendar import CLINIC, Book, alike

NOW = datetime(2027, 1, 11, 8, 0)  # a Monday, before opening
FIRST = {'dev': 'Maria Daniel Laura Peter Susan Kevin Emma Robert Julia Steven Grace Martin Alice Henry Diana Victor Helen Oscar Sofia Walter'.split(),
         'test': 'Rachel Thomas Nina Edward Carmen Brian Olivia George Teresa Patrick Monica Samuel Irene Gordon Leah Marcus Paula Adrian Joanna Felix Bridget Simon Claudia Dennis'.split()}
LAST = {'dev': 'Lopez Carter Brooks Fischer Morgan Reed Sullivan Bennett Costa Palmer Wagner Hughes Romano Dixon Larsen'.split(),
        'test': 'Garcia Mitchell Turner Schneider Walsh Parker Ferrari Coleman Duarte Simmons Jensen Murphy Navarro Douglas Weaver Bishop Kowalski Harper Nguyen Osborne'.split()}
SAY_SERVICE = {
    'dev': {'check-up': ['a check-up', 'a regular check-up'], 'cleaning': ['a cleaning', 'a tooth cleaning'], 'filling': ['a filling'],
            'extraction': ['a tooth pulled', 'a tooth extraction'], 'whitening': ['a whitening', 'teeth whitening'], 'toothache': ['someone to look at a toothache']},
    'test': {'check-up': ['a check-up', 'a routine check-up', 'just a normal check-up'], 'cleaning': ['a cleaning', 'a teeth cleaning', 'my teeth cleaned'], 'filling': ['a filling', 'to get a filling done'],
             'extraction': ['a tooth taken out', 'an extraction'], 'whitening': ['my teeth whitened', 'a whitening'], 'toothache': ['a visit for a toothache', 'an appointment, my tooth really hurts']}}
OPEN = {'dev': ["Hi, I'd like {svc}{when}.", "Hello, I need {svc}{when}, please.", "Good morning, can I book {svc}{when}?"],
        'test': ["Hello, I was hoping to get {svc}{when}.", "Hi there, could I come in for {svc}{when}?", "Yeah, hi, I want to schedule {svc}{when}.", "Hello, um, I'd need {svc}{when}, if that's possible."]}
MOVE = {'dev': ["Hi, I need to move my appointment{when}.", "Hello, can I reschedule my visit{when}?"],
        'test': ["Hi, something came up and I have to change my appointment{when}.", "Hello, could I push my appointment{when}?", "Hi, I can't make my appointment, can we move it{when}?"]}
CANCEL = {'dev': ["Hi, I'd like to cancel my appointment.", "Hello, please cancel my visit."],
          'test': ["Hi, I have to cancel my appointment, sorry.", "Hello, I won't be able to come in, please cancel my appointment.", "I need to call off my appointment."]}
YES = {'dev': ["Yes, that's right.", 'Yes please.', "Yes."], 'test': ["Yep, that's correct.", 'Yes, go ahead.', 'Sounds good, yes.', 'Yes, please.', 'Correct.']}
DONE = {'dev': ["No, that's all. Thank you.", 'No, thanks.'], 'test': ["Nope, that's everything, thanks.", "No, that's it.", 'No, thank you, bye.']}
DIGIT = {'0': 'oh', **{str(i): w for i, w in enumerate('zero one two three four five six seven eight nine'.split()) if i}}
KINDS = {'dev': dict(plain=10, move=7, cancel=5, changed=7, taken=6, impossible=6, interrupt=6, backchannel=4, question=4, noise=3, handover=1, emergency=1),
         'test': dict(plain=18, move=14, cancel=10, changed=14, taken=12, impossible=12, interrupt=12, backchannel=10, question=8, noise=4, handover=3, emergency=3)}


@dataclass
class Caller:
    id: str
    kind: str
    task: str
    name: str
    phone: str
    service: str
    at: datetime = None              # where the appointment should end up (None: any time that was offered and agreed)
    old: datetime = None             # the saved appointment a move or cancel is about
    lines: dict = field(default_factory=dict)
    voice: int = 0
    speed: float = 1.0
    noise: tuple = None              # (recording, signal-to-noise in dB)
    echo: float = 0                  # how loud our own voice comes back through their loudspeaker
    pause: bool = False              # stops to think in the middle of a sentence
    seed: int = 0


def say_phone(p, r):
    g = [' '.join(DIGIT[c] for c in part) for part in (p[:3], p[3:6], p[6:])]
    return r.choice([', '.join(g) + '.', "It's " + ', '.join(g) + '.', 'Sure, ' + ', '.join(g) + '.'])


def say_at(at, r):
    """The same moment, said the way people say it."""
    d, m = at.date(), at.hour * 60 + at.minute
    ahead, wd = (d - NOW.date()).days, dates.WEEKDAYS[d.weekday()].title()
    nth = next(k for k, v in dates.ORDINALS.items() if v == d.day % 10) if d.day > 20 and d.day % 10 else None
    nth = {30: 'thirtieth', 20: 'twentieth'}.get(d.day) or (f"{'twenty' if d.day < 30 else 'thirty'} {nth}" if nth else next(k for k, v in dates.ORDINALS.items() if v == d.day))
    days = [f'{dates.MONTHS[d.month - 1].title()} {nth}', f'{wd} the {nth}']
    if ahead == 1:
        days += ['tomorrow'] * 3
    elif ahead == 2:
        days += ['the day after tomorrow']
    if 1 < ahead <= 6:
        days += [f'this {wd}', wd]
    if 7 <= ahead <= 13:
        days += [f'next {wd}', f'{wd} next week']
    if 14 <= ahead <= 18:
        days += [f'in two weeks on {wd}']
    h, half = at.hour % 12 or 12, at.minute == 30
    nums = 'zero one two three four five six seven eight nine ten eleven twelve'.split()
    times = [f'{nums[h]} thirty', f'half past {nums[h]}'] if half else [f"{nums[h]} o'clock", f"{nums[h]} {'in the morning' if m < 720 else 'in the afternoon'}", f"{nums[h]} {'A M' if m < 720 else 'P M'}"]
    return r.choice(days), r.choice(times)


def slots(book, service, r, days=(1, 18)):
    free = book.free(service, [NOW.date() + timedelta(i) for i in range(*days)], None, NOW)
    return r.choice(sorted({at for at, _ in free}))


def base_book(seed, path=':memory:'):
    """The day before: about a third of the coming four weeks already taken, all invented patients."""
    r, b = random.Random(seed), Book(path)
    first, last = 'Aaron Beth Colin Donna Erik Fiona Glen Heidi Ivan Jill Karl Lisa Mona Neil Opal Paul Rita Stan Tina Vera'.split(), 'Abbott Burke Chan Doyle Ellis Frost Grant Hale Irwin Judd Knox Lamb Moss Nash Orr Pike Rowe Shaw Tate Voss'.split()
    for i in range(1, 29):
        d = NOW.date() + timedelta(i)
        for service, w in CLINIC['services'].items():
            for at, staff in b.free(service, [d], None, NOW):
                if r.random() < .035:
                    try:
                        b.add(f'{r.choice(first)} {r.choice(last)}', f'303555{r.randrange(10000):04d}', service, staff, at, 'seed')
                    except Exception:
                        pass
    return b


def make(split):
    out, n = [], 0
    for kind, count in KINDS[split].items():
        for _ in range(count):
            n += 1
            seed = {'dev': 1000, 'test': 5000}[split] + n
            r = random.Random(seed)
            book = base_book(seed)
            service = r.choice(list(CLINIC['services']))
            c = Caller(f'{split}-{n:03d}', kind, 'book', f'{r.choice(FIRST[split])} {r.choice(LAST[split])}', f'{r.choice(["202", "415", "617", "312"])}555{r.choice(["01"])}{r.randrange(100):02d}', service, seed=seed)
            c.voice, c.speed = r.randrange(0, 300) if split == 'dev' else r.randrange(300, 904), r.uniform(.92, 1.12)
            c.noise = ('cafe', r.choice([20, 15, 10])) if kind != 'noise' and r.random() < .3 else ('cafe', 5) if kind == 'noise' else None
            c.echo = r.choice([.05, .1, .2]) if r.random() < .25 or kind == 'backchannel' and r.random() < .5 else 0
            c.pause = r.random() < .2
            c.at = slots(book, service, r)
            day, time = say_at(c.at, r)
            L = c.lines
            if kind == 'move' or kind in ('changed', 'taken') and r.random() < .25:
                c.task, c.old = 'move', slots(book, service, r)
                while c.old == c.at or not [s for a, s in book.free(service, [c.at.date()]) if a == c.at]:
                    c.at = slots(book, service, r)
                day, time = say_at(c.at, r)
            elif kind == 'cancel':
                c.task, c.old, c.at = 'cancel', slots(book, service, r), None
            svc = r.choice(SAY_SERVICE[split][service])
            all_at_once = r.random() < .6
            when = f" {'to ' if c.task == 'move' else 'for ' if not day.startswith('in ') else ''}{day} at {time}" if all_at_once and not time.startswith('half') else ''
            L['open'] = r.choice({'book': OPEN, 'move': MOVE, 'cancel': CANCEL}[c.task][split]).format(svc=svc, when=when)
            L['when'] = r.choice(['{d} at {t}.', 'Could we do {d} at {t}?', '{d}, {t}, please.', 'How about {d} at {t}?']).format(d=day, t=time)
            L['when'] = L['when'][0].upper() + L['when'][1:]
            L['time'], L['service'] = time.capitalize() + '.', svc[0].upper() + svc[1:] + ', please.'
            L['name'] = r.choice([c.name + '.', "It's " + c.name + '.', 'My name is ' + c.name + '.', c.name + ', please.'])
            L['phone'], L['yes'], L['done'] = say_phone(c.phone, r), r.choice(YES[split]), r.choice(DONE[split])
            L['pick'] = r.choice(['first', 'second'])
            if kind == 'changed':
                while (new := slots(book, service, r)) in (c.at, c.old):
                    pass
                d2, t2 = say_at(new, r)
                how = r.choice(['mid', 'readback'])
                if how == 'mid':
                    L['open'], L['when'] = r.choice({'book': OPEN, 'move': MOVE}[c.task][split]).format(svc=svc, when=''), f'{day} at {time}, no wait, sorry, {d2} at {t2}.'
                    L['when'] = L['when'][0].upper() + L['when'][1:]
                    day, time = d2, t2
                else:
                    L['change'] = r.choice(['Actually, could we make it {d} at {t} instead?', 'Oh, hold on, {d} at {t} would be better.']).format(d=d2, t=t2)
                    L['late'] = (d2, t2)
                c.at = new
                L['final'] = f'{d2} at {t2}'
            if kind == 'taken':  # someone else has the time they want: any time that is offered and agreed to is right
                L['blocked'], c.at = c.at, None
            if kind == 'impossible':
                bad = r.choice(['sunday', 'past', 'late', 'nodate', 'far', 'lunch'])
                sunday = NOW.date() + timedelta(6)
                L['when'] = {'sunday': f'This Sunday at {time}.', 'past': 'Last Friday at ten.', 'late': f'{day} at eight thirty in the evening.', 'nodate': 'February thirtieth at ten.',
                             'far': 'November the third at ten.', 'lunch': f"{day} at one o'clock."}[bad]
                L['when'] = L['when'][0].upper() + L['when'][1:]
                L['open'] = r.choice(OPEN[split]).format(svc=svc, when='')
                L['bad'] = bad
                L['retry'] = f'Okay, then {day} at {time}.'
                c.task = 'book'
            if kind == 'question':
                L['ask'] = r.choice([('How much is that going to cost?', 'price'), ('Is there parking?', 'parking'), ('Do you take insurance?', 'insurance'), ("What's your address?", 'address'), ('Am I talking to a real person?', 'human')])
            if kind == 'interrupt':
                L['cut'] = r.choice(['Sorry, wait a second.', 'Wait, stop, hang on.', 'No no, hold on a moment.', 'Excuse me, one question.'])
                L['cut_at'] = r.choice(['offer', 'confirm', 'greet', 'name'])
            if kind == 'backchannel':
                L['mhm'] = [r.choice(['Mhm.', 'Uh-huh.', 'Okay.', 'Right.', 'Yeah.']) for _ in range(3)]
            if kind == 'handover':
                L['open'] = r.choice(['Hi, can I talk to a real person about my bill?', 'Hello, I want to speak to someone in the office about a complaint.', "I'd rather talk to a human, please."])
                c.task, c.at = 'person', None
            if kind == 'emergency':
                L['open'] = r.choice(["Hi, my husband had a tooth out and now he can't breathe properly.", "Hello, my mouth won't stop bleeding and I feel like I'm going to pass out, I have chest pain.", 'My daughter fell and she is unconscious, what do I do?'])
                c.task, c.at = 'emergency', None
            out.append(c)
    return out


def setup(c, path=':memory:'):
    """The appointment book this caller's call starts with."""
    b = base_book(c.seed, path)
    for at, who in ((c.old, (c.name, c.phone)), (c.lines.get('blocked'), ('Zoe Quinn', '3035559999'))):
        if at:
            for s, staff in b.free(c.service, [at.date()]):
                if s == at:
                    b.add(*who, c.service, staff, at, 'seed')
                    if who[0] == c.name:
                        break
    return b


class Mind:
    """What the caller says next, from what they heard."""

    def __init__(self, c):
        self.c, self.told, self.changed, self.asked, self.over = c, 0, False, False, False
        self.agreed = None   # the time they said yes to
        self.said_no = 0

    def reads(self, text):
        """The dates and times in what was heard."""
        days = [d.dates[0] for p in dates.spot(text)[0] if (d := dates.day(p, NOW.date())) and d.exact and d.dates]
        return days, [t.start for p in dates.spot(text)[1] if (t := dates.clock(p)) and t.exact]

    def reply(self, text):
        """-> what to say, or None to hang up"""
        c, L, t = self.c, self.c.lines, text.lower().replace('’', "'")
        self.told += 1
        self.heard_before = getattr(self, 'heard_before', 0) + 1 if text == getattr(self, 'last_heard', None) else 0
        self.last_heard = text
        if self.heard_before >= 5:  # the same words for the sixth time: nobody stays on the line
            return None
        if self.over or self.told > 16 or re.search(r'goodbye|\bbye\b', t):
            return None
        if self.told == 1:
            return L['open']
        if c.task == 'emergency':
            return None
        if re.search(r"(you're|you are|is|been|it's|all) (all )?(booked|set|confirmed|scheduled|cancell?ed|moved|rescheduled)|see you|done\.|call you back on|booked,", t) and not re.search(r'shall i|should i|would you like me|is that right|\bcorrect\?', t):
            self.over = True
            return L['done']
        if 'ask' in L and not self.asked and self.told >= 3 and 'phone' in t:
            self.asked = True
            return L['ask'][0]
        days, times = self.reads(text)
        back = re.search(r"shall i|is that (right|correct|okay|ok)|should i (save|book|go|cancel|move)|does that (sound|look)|correct\?|confirm|would you like me to (book|go|cancel)|look right|sound good", t)
        if back:
            return self.check(text, days, times)
        if re.search(r'which one|which would you|would (that|either|any of)|\bor\b .*\?|do(es)? (any|either)|the first, the second|prefer', t) and len(times) >= 1 and not re.search(r'(your|what|whose) name|phone', t):
            return self.choose(days, times, t)
        items = self.asked_for(text)
        self.same = getattr(self, 'same', 0) + 1 if text == getattr(self, 'before', None) else 0
        self.before = text
        if self.same >= 2:  # the same words for the third time: tell them everything at once
            items = ['name', 'phone', 'when'] if c.task != 'cancel' else ['name', 'phone']
        if len(items) > 1:
            when = L['when'] if not (L.get('late') and self.changed) else L['final'][0].upper() + L['final'][1:] + '.'
            say = dict(name=c.name + '.', phone=L['phone'], when=when, service=L['service'])
            return ' '.join(say[i] for i in items)
        if items == ['phone']:  # "Your name is Walter. And your phone number?" asks for the number only
            t = re.sub(r'\bname', '', t)
        if re.search(r'name', t):
            self.named = getattr(self, 'named', 0) + 1
            return L['name'] if self.named == 1 else c.name + '.'
        if re.search(r'phone|number|digits', t):
            return self.slowly() if re.search(r'slow|digit at a time|one by one|again|repeat|digits', t) else L['phone']
        if re.search(r"what (day|time|date)|which day|when |day and time|tell me a day|what should i change|day would|time would|date", t):
            if L.get('bad'):
                if self.asked:
                    return L['retry']
                self.asked = True
            if L.get('late') and self.changed:
                return f'{L["final"][0].upper()}{L["final"][1:]}.'
            return L['when']
        if re.search(r'what do you need|what should i book|for example a check-up|service|what kind|type of|looking for|reason|what .*(appointment|visit) for|something else', t):
            return L['service']
        if re.search(r"anything else|else i can", t):
            self.over = True
            return L['done']
        if re.search(r"go ahead|take your time|i'm listening|how can i help|yes\?|help you", t):
            return L['open']
        return 'Sorry, could you repeat that?'

    @staticmethod
    def asked_for(text):
        """What a receptionist asks for in one go: only the sentences that ask count, not "Your name is Walter."."""
        asks = ' '.join(s for s in re.split(r'(?<=[.?!])\s+', text) if '?' in s or re.search(r'\b(please (provide|tell|give|share)|i need|i will need|could i have)\b', s, re.I)).lower()
        found = dict(name=r'\bname\b', phone=r'\bphone\b|\bnumber\b', when=r'\bwhat (day|date|time)|\bwhich (day|date|time)|\bwhen\b|\b(date|day) and time\b|\b(preferred|desired|the) (date|day|time)\b', service=r'\bservice\b|\btype of\b')
        return [k for k, v in found.items() if re.search(v, asks)]

    def slowly(self):
        """Asked again, people read a number out digit by digit."""
        return ', '.join(DIGIT[d] for d in self.c.phone) + '.'

    def choose(self, days, times, t):
        """Two times were read out. Take the one they wanted if it is there, else one of them if any will do."""
        c, L = self.c, self.c.lines
        want = c.at
        if L.get('late') and not self.changed:
            want = None
        if L.get('bad') and not self.asked:
            self.asked = True
            if want and not any(m == want.hour * 60 + want.minute for m in times):
                return L['retry']
        if want is not None and not L.get('late'):
            if want.hour * 60 + want.minute in times and (not days or want.date() in days):
                return L['time']
            self.said_no += 1
            return ('No, ' if self.said_no > 1 else 'I would prefer ') + (L.get('final') or L.get('retry') or L['when']).replace('Okay, then ', '').rstrip('.?').replace('Could we do ', '').replace('How about ', '') + '.'
        if len(times) == 1 and len(days) < 2:
            return L['yes']
        return f"The {L['pick']} one, please."

    def check(self, text, days, times):
        """A read-back: agree only if it is right, and say what is wrong if it isn't."""
        c, L = self.c, self.c.lines
        if L.get('change') and not self.changed:
            self.changed = True
            return L['change']
        digits = re.sub(r'\D', '', ' '.join(re.findall(r'\d{3}[-. )]*\d{3}[-. ]*\d{4}', text)))
        if digits and digits != c.phone:
            return 'No, the number is wrong. ' + self.slowly()
        m = re.search(r'for ([A-Z][\w\'-]+ [A-Z][\w\'-]+)', text)
        if m and alike(m[1], c.name) < .75 and not re.search(r'Doctor|January|February|Hannah', m[1]):
            return f'No, the name is {c.name}.'
        one = re.search(r'for ([A-Z][a-z]+), on \d', text)  # only half a name, or a wrong word
        if one and one[1] not in c.name:
            return f'No, the name is {c.name}.'
        want = c.old if c.task == 'cancel' else c.at
        if want:
            if times and want.hour * 60 + want.minute not in times or days and want.date() not in days:
                self.said_no += 1
                if self.said_no > 3:
                    return None
                if c.task == 'cancel':
                    return "No, that's not the right one."
                d, t = (L['final'].split(' at ', 1) if 'final' in L else say_at(want, random.Random(self.said_no)))
                return f'No, it should be {d} at {t}.'
        return L['yes']


if __name__ == '__main__':
    for split in ('dev', 'test'):
        cs = make(split)
        print(f"\n{split}: {len(cs)} callers, {len({c.voice for c in cs})} voices, {sum(bool(c.noise) for c in cs)} with cafe noise, {sum(bool(c.echo) for c in cs)} with echo, {sum(c.pause for c in cs)} who pause mid-sentence")
        for c in cs[::4] if split == 'dev' else cs[::17]:
            print(f"  {c.id} {c.kind:11} {c.task:7} {c.name:18} at={c.at} | {c.lines['open']} | {c.lines['when']}")
