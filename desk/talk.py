"""What the receptionist knows, asks and says. The model picks an action, this code does it.

Every fact that is spoken (free times, dates, prices, the read-back) is written here from the database, never by the model.
`step` changes nothing outside the state it is given, so it can run on a guess before the caller has surely finished.
Anything that would change the appointment book comes back as `reply.write`, and is only run once the turn is certain.
"""
import re
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import timedelta

from . import dates
from .calendar import DAYS, Taken, alike, minutes

URGENT = re.compile(r"chest pain|can(?:'|no)?t (?:really |properly )?(?:breathe|swallow)|cannot (?:breathe|swallow)|trouble breathing|hard to breathe|struggling to breathe|"
                    r"(?:won't|will not|doesn't|can't|not) stop(?: the)? bleeding|bleeding (?:that |and it )?(?:won't|will not|doesn't|isn't) stop|unconscious|passed out|"
                    r"heart attack|\bstroke\b|(?:throat|tongue|neck) is (?:swelling|swollen)|overdose|kill myself|suicid|knocked out cold|collapsed", re.I)


@dataclass
class State:
    task: str = None          # book, move or cancel
    service: str = None
    days: dates.Days = None
    day_said: str = ''
    time: dates.Time = None
    staff: str = None
    name: str = None
    phone: str = None
    appt: dict = None         # the saved appointment a move or a cancel is about
    old_day: dates.Days = None
    choices: list = field(default_factory=list)  # several saved appointments under one number
    offered: list = field(default_factory=list)  # (datetime, staff) the caller has actually heard
    slot: tuple = None
    waiting: str = None       # what the last question was about
    details_heard: bool = False
    stuck: int = 0            # turns in a row that led nowhere
    same: int = 0             # times in a row we said the same thing
    tries: int = 0            # phone numbers that did not work out
    part: str = ''            # the first half of a phone number, when it comes in two goes
    plain: str = ''           # the last reply before it was reworded
    asks: dict = field(default_factory=dict)  # how often each question has been asked, so it is not asked twice in the same words
    full_asked: bool = False  # asked once for first and last name
    last: str = ''            # the last thing we said, as far as it was heard
    reply: object = None
    note: str = ''
    done: list = field(default_factory=list)


@dataclass
class Reply:
    text: str
    waiting: str = None
    write: object = None      # changes the appointment book, run once the turn is certain
    must_hear: str = ''       # the part that has to be heard before a "yes" counts
    offer: list = field(default_factory=list)
    end: bool = False
    act: str = ''


def join(*parts):
    return ' '.join(p for p in parts if p)


def say_phone(p):
    """In groups, the way people read a number back: 202-555-0142, 044-123-456, +383-44-123-456."""
    if p.startswith('+383') and len(p) == 12:
        return f'+383-{p[4:6]}-{p[6:9]}-{p[9:]}'
    if p.startswith('+'):
        return '+' + '-'.join(p[1 + i:4 + i] for i in range(0, len(p) - 1, 3))
    return f'{p[:3]}-{p[3:6]}-{p[6:]}' if 9 <= len(p) <= 10 else '-'.join(p[i:i + 3] for i in range(0, len(p), 3))


# The same question in other words, for the second and the third time.
AGAIN = {
    'And your phone number?': ['What number can the clinic reach you on?', 'I still need a phone number. You can say it, or type it on the screen.'],
    "What's your phone number?": ['Which number should they call?', 'You can say the number, or type it on the screen.'],
    'And the phone number on the booking?': ['Which phone number did you book with?', 'I need the number on the booking. You can also type it on the screen.'],
    'What name is it for?': ['Whose name should I put it under?', 'I still need a name. You can say it, or type it on the screen.'],
    'What name is the appointment under?': ['Whose name is the booking in?', 'I need the name on the booking. You can also type it on the screen.'],
    'Which would you like?': ['Does either of those suit you?', 'You can say the first, the second, or another day.'],
    'What day and time would you like?': ['When would suit you?', 'Just tell me a day, like Tuesday morning.'],
    'What do you need? A check-up, a cleaning, or something else?': ['What should I book for you?', 'For example a check-up, a cleaning or a filling. Which is it?'],
    'Shall I book it?': ['Is that right, shall I save it?', 'Should I save that?'],
    "Of course. Type your number on the screen, and I'll carry on from there.": ['Yes, go ahead. The box is at the bottom of the screen, take your time.'],
    "Of course. Type your name on the screen, and I'll carry on from there.": ['Yes, go ahead. The box is at the bottom of the screen, take your time.'],
    "Sorry, I didn't catch that.": ['Sorry, I missed that.', 'I still did not get that, sorry.'],
}


def reword(text, asks):
    for q, others in AGAIN.items():
        if q in text:
            n = asks.get(q, 0)
            asks[q] = n + 1
            if n:
                text = text.replace(q, others[min(n, len(others)) - 1])
    return text


class Desk:
    def __init__(self, book, clock):
        self.book, self.c, self.clock = book, book.clinic, clock

    def greeting(self):
        return Reply(f"Hello, {self.c['name']}. I'm the automated assistant. How can I help?", act='greet')

    # ---- words for things
    def slot_text(self, s, day=True, staff=True):
        at, who = s
        return join(dates.say_day(at.date(), self.clock().date()) + ' at' if day else '', dates.say_time(at.hour * 60 + at.minute),
                    'with ' + self.c['staff'][who]['say'] if staff else '')

    def service_text(self, s=None):
        return self.c['services'][s]['say']

    # ---- one turn
    def step(self, state, action, said):
        """(state, what the caller wants, their words) -> (new state, Reply)"""
        s = deepcopy(state)
        do = action.get('do')
        if URGENT.search(said) or do == 'emergency':
            n = ' '.join(self.c['emergency_number'])
            r = Reply(f'That sounds like an emergency. Please hang up now and call {n}, or go to the nearest emergency room.', act='emergency')
        else:
            r = self._do(s, do, action, said)
        s.same = s.same + 1 if state.reply and r.text == state.plain and do not in ('repeat', 'type', 'why', 'refuse', 'hello') else 0
        if s.same >= 2 and s.task != 'person':  # going round in circles: a person should take over
            r = self.person(s, said)
            s.same = 0
        s.plain = r.text
        if do != 'repeat':  # asked to say it again: the same words, so they can catch them
            r = replace(r, text=reword(r.text, s.asks))
        s.waiting, s.offered, s.details_heard = r.waiting, list(r.offer), not r.must_hear
        s.last, s.reply = r.text, replace(r, write=None)
        return s, r

    def heard(self, state, reply, text):
        """Keep only what the caller really heard: a time that was cut off was never offered, a read-back that was cut off can't be agreed to."""
        s = deepcopy(state)
        s.last = text
        if reply.must_hear:
            s.details_heard = reply.must_hear in text
        s.offered = [o for o in reply.offer if dates.say_time(o[0].hour * 60 + o[0].minute) in text]
        return s

    def _do(self, s, do, a, said):
        phone = dates.phone(said) if s.waiting == 'phone' or len(dates.digits(said)) >= 7 else dates.digits(said)
        if do == 'set' and not phone and not self.only_details(a):
            do = 'say'  # nothing in it that helps
        progress = do not in ('say', 'repeat', None)
        s.stuck = 0 if progress else s.stuck + (do != 'repeat')
        if s.stuck >= 3 and s.task != 'person':
            do = 'person'
        if do in ('move', 'cancel') and s.task == 'book' and s.slot and not re.search(r'\b(cancel|move|reschedule|existing|already)\b', said, re.I):
            days, times = dates.spot(dates.one_date(said))  # "no, it should be Tuesday at two" corrects this booking, it does not cancel another
            do, a = 'set', dict({k: a[k] for k in ('name', 'service', 'staff') if a.get(k)}, day=a.get('day') or a.get('old_day') or (days or [''])[-1], time=a.get('time') or (times or [''])[-1])
        if do in ('book', 'move', 'cancel') and do != s.task:
            if s.task and self.only_details(a) and not re.search(r'\b(book|cancel|move|reschedule|change|another|new)\b', said, re.I):
                do = 'set'  # a detail for the task under way, not a new one
            else:
                keep = dict(name=s.name, phone=s.phone, done=s.done, asks=s.asks)
                s.__dict__.update(State(**keep, task=do).__dict__)
        if do in ('book', 'move', 'cancel', 'set') or do in ('yes', 'no', 'pick', 'say', 'repeat') and len(phone) >= 7:
            return self.details(s, a, said, phone)
        if do == 'pick' and (s.offered or s.waiting == 'which'):
            return self.pick(s, a.get('which'), said)
        if do == 'yes':
            return self.yes(s, a, said, phone)
        if do == 'hello':
            return self.back_to(s, "Yes, I'm here." if s.task else 'Hello!', 'How can I help?', None, act='hello')
        if do == 'type':
            if s.waiting in ('phone', 'name'):
                return Reply(f"Of course. Type your {'number' if s.waiting == 'phone' else 'name'} on the screen, and I'll carry on from there.", s.waiting, act='type')
            return self.back_to(s, 'Yes, you can type on the screen at any time.', 'How can I help?', None, act='type')
        if do == 'why':
            return Reply('Only so the clinic can reach you if something changes. You can say it, or type it on the screen.', 'phone', act='type')
        if do == 'refuse':
            return Reply("That's fine. I can't save it without a number, though. You can type it on the screen, or say no and I'll leave it.", 'phone', act='type')
        if do == 'no':
            if s.waiting == 'more':
                return self.bye()
            if s.waiting == 'phone':
                s.__dict__.update(State(name=s.name, done=s.done, asks=s.asks).__dict__)
                return Reply("Okay, I've left it, so nothing is changed. Anything else?", 'more', act='ask')
            if s.waiting == 'confirm':
                return Reply('Okay, nothing is saved. What should I change?', 'change', act='ask')
            if s.waiting in ('offer', 'which'):
                s.days = s.time = None
                return Reply('No problem. Which day and time would suit you?', 'day', act='ask')
            return self.ask_next(s) if s.task else Reply('Okay. How can I help?', act='ask')
        if do == 'ask':
            return self.answer(s, a.get('topic'), a.get('service'))
        if do == 'medical':
            return self.back_to(s, "I can't give medical advice, but the dentist can.", "Would you like me to book a visit?", 'book_visit')
        if do == 'person':
            return self.person(s, said)
        if do == 'repeat' and s.reply:
            return replace(s.reply, act='repeat')
        if do == 'bye':
            return self.bye()
        return self.back_to(s, a.get('text') or "Sorry, I didn't catch that.", 'How can I help?', None, act='say')

    @staticmethod
    def only_details(a):
        return any(a.get(k) for k in ('service', 'day', 'time', 'staff', 'name'))

    def bye(self):
        return Reply(f"Thanks for calling {self.c['name']}. Goodbye!", end=True, act='bye')

    def back_to(self, s, text, otherwise, waiting, act='answer'):
        """Answer a side question, then return to where the booking was."""
        if s.task and s.waiting in ('service', 'day', 'name', 'phone', 'offer', 'which', 'confirm', 'change'):
            nxt = self.ask_next(s)
            return Reply(join(text, nxt.text), nxt.waiting, must_hear=nxt.must_hear, offer=nxt.offer, act=act)
        return Reply(join(text, otherwise), waiting, act=act)

    def answer(self, s, topic, service):
        c = self.c
        if topic == 'human':
            text = "I'm a computer program, not a person. I can book, move or cancel a visit, or take a message."
        elif topic == 'price':
            service = service or s.service
            text = f"A {self.service_text(service)} is {c['services'][service]['price']} dollars." if service else \
                ' '.join(f"A {self.service_text(k)} is {c['services'][k]['price']} dollars." for k in ('check-up', 'cleaning', 'filling'))
        elif topic == 'services':
            text = 'We do ' + ', '.join(v['say'] + 's' if not v['say'].endswith('ing') else v['say'] for v in c['services'].values()) + '.'
        elif topic == 'staff':
            text = 'Doctor Lewis and Doctor Novak are the dentists, and Hannah does cleaning and whitening.'
        elif topic in c['answers']:
            text = c['answers'][topic]
        else:
            text = "I'm not sure about that. I can take a message for the front desk."
        return self.back_to(s, text, 'Anything else?', 'more')

    def person(self, s, reason):
        """A handover: the call is over to a person, with everything known so far written down for them."""
        if not s.phone:
            s.task, s.waiting = 'person', 'phone'
            s.day_said = s.day_said or reason
            return Reply("I'll have someone from the front desk call you back. What's your phone number?", 'phone', act='ask')
        why = s.day_said if s.task == 'person' else reason
        if len(dates.digits(why)) >= 4 or len(why) < 12:  # "202 555 0120" tells the front desk nothing
            why = f"Wanted to {s.task or 'ask something'}{' a ' + s.service if s.service and s.task == 'book' else ' an appointment' if s.task in ('move', 'cancel') else ''}"
        name, phone, now = s.name, s.phone, self.clock()
        s.done.append('message')
        s.task = None
        return Reply(f'Thank you. Someone will call you back on {say_phone(phone)}. Anything else?', 'more',
                     write=lambda: self.book.message(name, phone, why, now), act='handover')

    def unheard(self, s, phone):
        """The number cannot be made out. Say so: promising to call back on half a number would be a lie."""
        name, now, s.task = s.name, self.clock(), None
        return Reply("I'm sorry, I can't make out the number, so nothing is booked. You can type it on the screen, call again, or visit the front desk. Anything else?", 'more',
                     write=lambda: self.book.message(name, f'{phone} (not complete)', 'the phone number could not be heard', now), act='handover')

    # ---- booking, moving, cancelling
    def details(self, s, a, said, phone=''):
        """Take in whatever was said, then ask for the next thing that is missing."""
        note = ''
        moving = s.task in ('move', 'cancel')
        if a.get('service') and not s.appt:
            s.service = a['service']
        if a.get('staff'):
            s.staff = a['staff'] if a['staff'] != 'anyone' else None
        if a.get('name') and len(name := re.sub(r"[^\w' -]", '', a['name']).strip()) > 1:
            s.name = name.title()
        if len(phone) >= 7 or s.waiting == 'phone' and phone:
            if dates.whole_phone(phone):
                s.phone, s.part = phone, ''
            elif dates.whole_phone(s.part + phone.lstrip('+')):  # it came in two goes
                s.phone, s.part = s.part + phone.lstrip('+'), ''
            else:
                s.tries += 1
                if s.tries >= 3:
                    return self.unheard(s, s.part + phone if len(s.part + phone) < 10 else phone)
                both = s.part + phone.lstrip('+')
                s.part = both if len(both) < 9 else phone if len(phone) < 9 else ''
                if s.part:
                    return Reply(f'I have {say_phone(s.part)} so far. What comes next?', 'phone', act='ask')
                return Reply("That number doesn't look complete. Could you say it slowly, or type it on the screen?", 'phone', act='ask')
        if a.get('old_day') and moving:
            s.old_day = dates.day(a['old_day'], self.clock().date())
        day, time = a.get('day') or '', a.get('time') or ''
        if s.task == 'cancel' and day:
            s.old_day = dates.day(day, self.clock().date()) or s.old_day
        elif day or time:
            new = dates.day(day, self.clock().date()) or dates.day(time, self.clock().date())
            at = dates.clock(time) or dates.clock(day)
            hit = [o for o in s.offered if at and at.exact and o[0].hour * 60 + o[0].minute == at.start and (not new or o[0].date() in new.dates)]
            if not hit and len(s.offered) > 1 and not (at and at.exact) and not (a.get('service') or a.get('staff')) and not re.search(r'\b(later|earlier|other|else|different|another|neither|none|not)\b', said, re.I):
                hit = [o for o in s.offered if (not at or at.start <= o[0].hour * 60 + o[0].minute <= at.end) and (not new or o[0].date() in new.dates)]
                hit = hit if len(hit) == 1 else []  # "the morning one", "Tuesday is better"
            if hit:  # one of the times on offer
                s.slot = hit[0]
                return self.ask_next(s)
            if at and not new and s.offered and len({o[0].date() for o in s.offered}) == 1:
                s.days = dates.Days([s.offered[0][0].date()], True)
            if new:
                s.days, s.day_said = new, day or time
            s.time = at or s.time
            s.slot = None
            if s.appt and s.task == 'move' and not new and not s.days:  # "same day but at four"
                s.days = dates.Days([self.when(s.appt).date()], True)
        if (a.get('service') or a.get('staff')) and s.slot and s.task == 'book':
            s.time, s.days, s.slot = s.time or dates.Time(*[s.slot[0].hour * 60 + s.slot[0].minute] * 2), dates.Days([s.slot[0].date()], True), None
        if not s.task:
            if not self.only_details(a):
                return Reply('How can I help? I can book, move or cancel a visit.', act='ask')
            s.task = 'book'
        return self.ask_next(s, note)

    @staticmethod
    def when(appt):
        from datetime import datetime
        return datetime.fromisoformat(appt['start'])

    def ask_next(self, s, note=''):
        """The next missing thing, or the read-back when nothing is missing."""
        if s.task == 'person':
            return self.person(s, s.day_said)
        if s.name and ' ' not in s.name and not s.full_asked:  # half a name, or a word that was misheard
            s.name, s.full_asked = None, True
            return Reply(join(note, 'Could I have your first and last name, please?'), 'name', act='ask')
        if s.task in ('move', 'cancel') and not s.appt:
            if not s.name:
                return Reply(join(note, 'What name is the appointment under?'), 'name', act='ask')
            if not s.phone:
                return Reply(join(note, 'And the phone number on the booking?'), 'phone', act='ask')
            r = self.look_up(s)
            if r:
                return r
        if s.task == 'cancel':
            return Reply(f"I have your {self.service_text(s.appt['service'])} on {self.slot_text((self.when(s.appt), s.appt['staff']))}. Shall I cancel it?", 'confirm',
                         must_hear=self.slot_text((self.when(s.appt), s.appt['staff']), staff=False), act='read_back')
        if not s.service:
            return Reply(join(note, 'Of course.', 'What do you need? A check-up, a cleaning, or something else?'), 'service', act='ask')
        if not s.slot:
            r = self.choose(s, note)
            if r:
                return r
            note, s.note = s.note, ''
        if s.task == 'book' and not s.name:
            return Reply(join(note, f'{self.slot_text(s.slot)} is free. What name is it for?'), 'name', act='ask')
        if s.task == 'book' and not s.phone:
            return Reply(join(note, f"Thanks, {s.name.split()[0]}. And your phone number?"), 'phone', act='ask')
        if s.task == 'book':
            what = f'a {self.service_text(s.service)}, {self.slot_text(s.slot)}, for {s.name}, on {say_phone(s.phone)}'
            return Reply(join(note, f"So that's {what}. Shall I book it?"), 'confirm', must_hear=what, act='read_back')
        what = f"from {self.slot_text((self.when(s.appt), s.appt['staff']), staff=False)}, to {self.slot_text(s.slot)}"
        return Reply(join(note, f"So I'll move your {self.service_text(s.service)} {what}. Is that right?"), 'confirm', must_hear=what, act='read_back')

    def look_up(self, s):
        """Name and phone number must both fit before anything about a booking is said."""
        found = [r for r in self.book.find(None, self.clock(), s.phone) if alike(s.name, r['name']) >= .55]
        if s.old_day and s.old_day.dates and len(found) > 1:
            found = [r for r in found if self.when(r).date() in s.old_day.dates] or found
        if not found:
            s.tries += 1
            if s.tries >= 3:
                return self.person(s, f'Could not find a booking to {s.task}')
            phone, s.phone = s.phone, None
            return Reply(f"I can't find a booking for {s.name} on {say_phone(phone)}. Could you say the number again?", 'phone', act='ask')
        if len(found) > 1:
            s.choices = found
            return Reply('I see two: ' + ', and '.join(f"{'a' if i else 'A'} {self.service_text(r['service'])} on {self.slot_text((self.when(r), r['staff']), staff=False)}" for i, r in enumerate(found[:2]))
                         + '. Which one?', 'which', act='ask')
        self.take(s, found[0])

    def take(self, s, r):
        s.appt, s.service = r, r['service']

    def choose(self, s, note):
        """Find a free time that fits the request, or offer the two nearest. Returns None once a slot is set."""
        c, now, today = self.c, self.clock(), self.clock().date()
        skip = s.appt and s.appt['id']
        can = c['services'][s.service]['staff']
        if s.staff and s.staff not in can:
            note = join(note, f"For a {self.service_text(s.service)} you'd see {' or '.join(c['staff'][k]['say'] for k in can)}.")
            s.staff = None
        if s.days is None:
            return Reply(join(note, 'Which day would you like to move it to?' if s.task == 'move' else 'What day and time would you like?'), 'day', act='ask')
        d = s.days
        if not d.dates:
            s.days = None
            why = {'past': 'That day has already passed.', 'far': 'I can only book up to four months ahead.', 'impossible': "That date doesn't exist."}.get(d.note, 'I have nothing then.')
            return Reply(join(note, why, 'Which day would you like?'), 'day', act='refuse')
        first = d.dates[0]
        if d.note == 'mismatch':
            note = join(note, f'{dates.MONTHS[first.month - 1].title()} {dates.nth(first.day)} is a {dates.WEEKDAYS[first.weekday()].title()}.')
            d.note = ''
        free = self.book.free(s.service, d.dates, s.staff, now, skip)
        if d.note == 'soonest' and free and not s.time:
            return self.offer(s, note, [free[0]] + [f for f in free if f[0] >= free[0][0] + timedelta(hours=3)][:1], 'The first I have is' if len(free) else '')
        t = s.time
        minute = lambda f: f[0].hour * 60 + f[0].minute
        fits = [f for f in free if t is None or t.start <= minute(f) <= t.end]
        if s.appt and not s.staff:  # the same person as before if they are free, else anyone who can do it
            fits.sort(key=lambda f: (f[0], f[1] != s.appt['staff']))
        if fits and t and t.exact and (d.exact or len({f[0].date() for f in fits}) == 1):
            s.slot, s.note = fits[0], note
            return None
        if fits:
            days = sorted({f[0].date() for f in fits})
            same = [f for f in fits if f[0].date() == days[0]]
            if len(days) > 1:
                pick = [same[0], next(f for f in fits if f[0].date() == days[1])]
            elif t is None:
                pick = [same[0]] + [f for f in same if minute(f) >= 840][:1]
            else:
                pick = [same[0]] + [f for f in same if f[0] > same[0][0]][-1:]
            return self.offer(s, note, pick)
        # nothing fits: say why, then the nearest that is free
        want = t.start if t and t.exact else (max(t.start, 540) if t else 540)
        if d.exact:
            hours = c['open'].get(DAYS[first.weekday()])
            day = dates.say_day(first, today)
            if first.strftime('%m-%d') in c['closed'] or not hours:
                note = join(note, f"We're closed {'on ' + dates.WEEKDAYS[first.weekday()].title() + 's' if not hours else day}.")
            elif s.staff and DAYS[first.weekday()] not in c['staff'][s.staff]['days']:
                note = join(note, f"{c['staff'][s.staff]['say']} isn't in on {dates.WEEKDAYS[first.weekday()].title()}s.")
            elif t and t.exact and t.start not in self.book.starts(first, s.service):
                a, b = map(minutes, hours)
                la, lb = map(minutes, c['lunch'])
                note = join(note, f"We're only open {dates.say_time(a)} to {dates.say_time(b)} that day." if t.start < a or t.start >= b else
                            "We're closed for lunch then." if la <= t.start < lb else "I can't fit that in at that time.")
            elif t and t.exact:
                note = join(note, f'{dates.say_time(t.start)} is taken.')
            else:
                note = join(note, f'I have nothing left {day}.' if not t or not free else 'Nothing is free then.')
        else:
            note = join(note, 'Nothing is free then.')
        if free:
            near = sorted(free, key=lambda f: (abs(minute(f) - want), f[0]))
        else:
            ahead = [first + timedelta(i) for i in range(1, 30)]
            later = self.book.free(s.service, ahead, s.staff, now, skip)
            near = sorted(later, key=lambda f: ((f[0].date() - first).days, abs(minute(f) - want)))[:40]
            near = near[:1] + [f for f in near if f[0].date() != near[0][0].date()][:1]
        pick, seen = [], set()
        for f in near:
            if f[0] not in seen:
                seen.add(f[0])
                pick.append(f)
        return self.offer(s, note, sorted(pick[:2]), nearest=True)

    def offer(self, s, note, pick, lead=None, nearest=False):
        if not pick:
            return self.person(s, 'No free time found')
        lead = lead or ('The nearest I have is' if nearest else 'I have')
        if len(pick) == 1:
            text = f'{lead} {self.slot_text(pick[0])}. Would that work?'
        elif pick[0][0].date() == pick[1][0].date():
            text = f"{lead} {self.slot_text(pick[0], staff=False)}, or {self.slot_text(pick[1], day=False, staff=False)}. Which would you like?"
        else:
            text = f'{lead} {self.slot_text(pick[0], staff=False)}, or {self.slot_text(pick[1], staff=False)}. Which would you like?'
        return Reply(join(note, text), 'offer', offer=pick, act='offer')

    def pick(self, s, which, said):
        n = {'first': 0, 'second': 1, 'last': -1, 'any': 0}.get(which, 0)
        if s.waiting == 'which' and s.choices:
            self.take(s, s.choices[:2][n])
        elif s.offered:
            s.slot = s.offered[n if abs(n) < len(s.offered) else -1]
        return self.ask_next(s)

    def yes(self, s, a, said, phone):
        if s.waiting == 'offer' and s.offered:
            if len(s.offered) == 1:
                s.slot = s.offered[0]
                return self.ask_next(s)
            r = self.offer(s, '', s.offered)
            return Reply('Which one? ' + self.slot_text(s.offered[0], staff=False) + ', or ' + self.slot_text(s.offered[1], staff=False) + '?', 'offer', offer=r.offer, act='ask')
        if s.waiting == 'book_visit':
            s.task, s.service = 'book', s.service or 'check-up'
            return self.ask_next(s)
        if s.waiting == 'more':
            return Reply('Sure, what else can I do for you?', act='ask')
        if s.waiting == 'confirm':
            r = self.ask_next(s)
            if r.waiting != 'confirm' or not s.details_heard:  # they never heard all of it, so a "yes" can't count
                return Reply(join('Let me just read that back.', r.text), r.waiting, must_hear=r.must_hear, offer=r.offer, act=r.act)
            return self.save(s)
        return self.ask_next(s) if s.task else Reply('How can I help?', act='ask')

    def save(self, s):
        b, task, appt, slot = self.book, s.task, s.appt, s.slot
        if task == 'cancel':
            write, text = lambda: b.cancel(appt['id']), "That's cancelled."
        elif task == 'move':
            write, text = lambda: b.move(appt['id'], slot[1], slot[0]), f"Done. I'll see you {self.slot_text(slot, staff=False)}."
        else:
            name, phone, service = s.name, s.phone, s.service
            write, text = lambda: b.add(name, phone, service, slot[1], slot[0]), f"You're booked, {s.name.split()[0]}."
        s.__dict__.update(State(name=s.name, phone=s.phone, done=s.done + [task], asks=s.asks).__dict__)
        return Reply(text + ' Anything else?', 'more', write=write, act='saved')

    def lost(self, state):
        """Someone else took the time between the read-back and the yes."""
        s = deepcopy(state)
        slot, s.slot = s.slot, None
        s.days, s.time = dates.Days([slot[0].date()], True), dates.Time(*[slot[0].hour * 60 + slot[0].minute] * 2)
        r = self.choose(s, 'Sorry, that time was just taken.') or self.ask_next(s, 'Sorry, that time was just taken.')
        s.waiting, s.offered, s.details_heard, s.last, s.reply = r.waiting, list(r.offer), not r.must_hear, r.text, r
        return s, r
