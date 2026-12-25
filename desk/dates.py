"""Turns what a caller said about a day or a time into real dates. The model only copies the words, this does the counting.

day('next tuesday', today)  -> Days: the dates that fit, plus how sure we are what was meant
clock('half past two')      -> Time: an exact minute of the day, or a range such as "after three"
"""
import re
from dataclasses import dataclass
from datetime import date, timedelta

WEEKDAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december']
ONES = {w: i for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen '
                                   'seventeen eighteen nineteen'.split())}
TENS = {'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50}
ORDINALS = {w: i + 1 for i, w in enumerate('first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth '
                                           'fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth'.split())}
ORDINALS |= {'thirtieth': 30}
HORIZON = 120  # days ahead that can be booked


@dataclass
class Days:
    dates: list          # every date that fits, soonest first
    exact: bool = False  # one particular day was meant
    note: str = ''       # 'past', 'far', 'impossible', 'mismatch' or 'soonest'


@dataclass
class Time:
    start: int           # minutes after midnight
    end: int             # same as start when an exact time was meant
    soft: bool = False   # "around three"

    @property
    def exact(self):
        return self.start == self.end


def as_written(text):
    """Speech recognition also writes 2.30, "at 1130" and "to morrow"."""
    text = re.sub(r'\b(\d{1,2})\.([0-5]\d)\b', r'\1:\2', text)
    text = re.sub(r'\b(at|for|around|about) (1[0-2]|[1-9])([0-5]\d)(?=$|[^\w-])', r'\1 \2:\3', text, flags=re.I)
    return re.sub(r'\bto morrow\b', 'tomorrow', text, flags=re.I)


def one_date(said):
    """Write a date as one phrase before it is taken apart: "Tuesday, January 5th" is one day, not a choice of two, and "Friday the twenty second" is the 22nd. "9am" is "9 am"."""
    said = re.sub(r'(\d)([ap])\.?m\b', r'\1 \2m', said, flags=re.I)
    said = re.sub(r'\b(the|%s),? twenty[ -]second\b' % '|'.join(MONTHS), lambda m: f'{m[1]} 22nd', said, flags=re.I)
    return re.sub(rf"\b({'|'.join(WEEKDAYS)}),\s+(?=(?:the )?(?:{'|'.join(MONTHS)}|\d{{1,2}}(?:st|nd|rd|th))\b)", r'\1 ', said, flags=re.I)


def numbers(text):
    """'the twenty first at two thirty' -> 'the 21st at 2 30'"""
    text = as_written(text)
    words = re.sub(r"[^\w:' ]", ' ', text.lower().replace('-', ' ')).split()
    out, i = [], 0
    while i < len(words):
        w, nxt = words[i], words[i + 1] if i + 1 < len(words) else ''
        if w in TENS and nxt in ORDINALS and ORDINALS[nxt] < 10:
            out.append(f'{TENS[w] + ORDINALS[nxt]}th')
            i += 2
        elif w in TENS and nxt in ONES and 0 < ONES[nxt] < 10:
            out.append(str(TENS[w] + ONES[nxt]))
            i += 2
        elif w in TENS or w in ONES:
            out.append(str(TENS.get(w, ONES.get(w))))
            i += 1
        elif w in ORDINALS and w != 'second' or w == 'second' and (out[-1:] == ['the'] or out and out[-1] in MONTHS):
            out.append(f'{ORDINALS[w]}th')
            i += 1
        else:
            out.append(w)
            i += 1
    return ' '.join(out)


def month_day(year, month, day):
    try:
        return date(year, month, day)
    except ValueError:
        return None


def day(phrase, today):
    """None when no day is mentioned."""
    t = numbers(phrase)
    one = lambda d: Days([], True, 'past') if d < today else Days([], True, 'far') if d > today + timedelta(HORIZON) else Days([d], True)
    week = today - timedelta(today.weekday())
    span = lambda start, n=7: Days([d for i in range(n) if (d := start + timedelta(i)) >= today])
    weekday = next((i for i, w in enumerate(WEEKDAYS) if re.search(rf'\b{w}s?\b', t)), None)
    month = next((i + 1 for i, m in enumerate(MONTHS) if re.search(rf'\b({m}|{m[:3]})\b', t) and (m != 'may' or re.search(r'\bmay (the )?\d|\d\w* (of )?may|in may', t))), None)
    number = re.search(r'\b(\d{1,2})(st|nd|rd|th)\b', t) or (re.search(rf'\b(?:{MONTHS[month - 1]}|{MONTHS[month - 1][:3]}) (?:the )?(\d{{1,2}})\b', t)
                                                             or re.search(rf'\b(\d{{1,2}}) (?:of )?{MONTHS[month - 1][:3]}', t) if month else None)

    if number:
        n = int(number[1])
        if month:
            d = month_day(today.year, month, n)
            if d is None:
                return Days([], True, 'impossible')
            return one(d if d >= today or (today - d).days < 60 else month_day(today.year + 1, month, n) or d)
        for ahead in range(4):  # "the 21st": the next month that has one
            y, m = divmod(today.month - 1 + ahead, 12)
            d = month_day(today.year + y, m + 1, n)
            if d and d >= today:
                out = one(d)
                out.note = 'mismatch' if weekday not in (None, d.weekday()) else out.note  # "Tuesday the 20th" when the 20th is a Wednesday
                return out
        return Days([], True, 'impossible')
    if re.search(r'\bday after tomorrow\b', t):
        return one(today + timedelta(2))
    if re.search(r'\btomorrow\b', t):
        return one(today + timedelta(1))
    if re.search(r'\byesterday\b', t) or weekday is not None and re.search(r'\blast\b', t):
        return Days([], True, 'past')
    if re.search(r'\b(today|tonight|right now|right away|this (morning|afternoon|evening))\b', t):
        return one(today)
    if m := re.search(r'\bin (\d+|a|an|a couple of|a few) (day|week|month)s?\b', t):
        n = {'a': 1, 'an': 1, 'a couple of': 2, 'a few': 3}.get(m[1]) or int(m[1])
        if m[2] == 'day':
            return one(today + timedelta(n))
        start = week + timedelta(7 * n * (4 if m[2] == 'month' else 1))
        return one(start + timedelta(weekday)) if weekday is not None else span(start)
    if weekday is not None:
        soon = today + timedelta((weekday - today.weekday()) % 7 or 7)
        if re.search(r'\bweek after next\b', t):
            return one(week + timedelta(14 + weekday))
        if re.search(rf'\bweek (on|from) {WEEKDAYS[weekday]}|{WEEKDAYS[weekday]} week\b', t):
            return one(soon + timedelta(7))
        if re.search(r'\bnext\b', t):  # "next Tuesday" and "Tuesday next week": the one in the coming calendar week
            return one(week + timedelta(7 + weekday))
        return one(soon)
    if re.search(r'\bweek after next\b', t):
        return span(week + timedelta(14))
    if re.search(r'\bnext week(?!end)', t):
        return span(week + timedelta(7))
    if re.search(r'\bweekend\b', t):
        sat = week + timedelta(5 + (7 if 'next' in t else 0))
        return span(sat, 2)
    if re.search(r'\bthis week\b', t):
        return span(today, 7 - today.weekday())
    if re.search(r'\bnext month\b', t):
        month = today.month % 12 + 1
    if month:
        first = date(today.year + (month < today.month), month, 1)
        return Days([d for i in range(31) if (d := first + timedelta(i)).month == month and today <= d <= today + timedelta(HORIZON)], False,
                    '' if first <= today + timedelta(HORIZON) else 'far')
    if re.search(r'\b(soon(est)?|earliest|first available|next available|asap|as possible|any ?(day|time)|whenever)\b', t):
        return Days([today + timedelta(i) for i in range(60)], False, 'soonest')
    return None


PARTS = {'first thing': (540, 570), 'morning': (540, 719), 'noon': (720, 720), 'midday': (720, 720), 'lunchtime': (690, 840),
         'lunch time': (690, 840), 'afternoon': (720, 1050), 'evening': (990, 1080), 'end of the day': (960, 1050)}


def clock(phrase):
    """None when no time is mentioned. Bare hours are read as opening hours: 8 to 12 in the morning, 1 to 7 in the afternoon."""
    t = re.sub(r"\bo'? ?clock\b", ' ', numbers(phrase))
    t = re.sub(r'\b([ap]) m\b', r'\1m', re.sub(r'\ba\.m\b', 'am', t))
    t = re.sub(r'\b\d{1,2}(st|nd|rd|th)\b', ' ', t)
    t = re.sub(rf"\b({'|'.join(MONTHS)}) (the )?\d{{1,2}}\b", ' ', t)
    t = re.sub(r'\bin \d+ (day|week|month)s?\b', ' ', t)

    def minute(h, m, half):
        h, m = int(h), int(m or 0)
        if h > 23 or m > 59:
            return None
        if half == 'pm' and h < 12 or half is None and 1 <= h <= 7:
            h += 12
        elif half == 'am' and h == 12:
            h = 0
        return h * 60 + m

    half = lambda s: 'pm' if re.search(r'\bpm\b|afternoon|evening', s) else 'am' if re.search(r'\bam\b|morning', s) else None
    at = None
    if m := re.search(r'\b(half|quarter|\d{1,2}) (past|after|to|before|till) (\d{1,2})\b', t):
        n = {'half': 30, 'quarter': 15}.get(m[1]) or int(m[1])
        base = minute(m[3], 0, half(t))
        at = None if base is None else base + n if m[2] in ('past', 'after') else base - n
        t = t[:m.start()] + t[m.end():]
    elif m := re.search(r'\b(\d{1,2})[: ]([0-5]\d)\b|\b(\d{1,2})\b', t):
        at = minute(m[1] or m[3], m[2], half(t))
    if at is None:
        for words, (a, b) in sorted(PARTS.items(), key=lambda p: -len(p[0])):
            if words in t:
                return Time(a, b)
        return None
    if re.search(r'\b(after|from|later than|past)\b', t) and not re.search(r'\bafternoon at\b', t):
        return Time(at + (0 if 'from' in t else 1), 1200)
    if re.search(r'\b(before|earlier than|until|by)\b', t):
        return Time(0, at - 1)
    return Time(at, at, bool(re.search(r'\b(around|about|ish|roughly)\b', t)))


def digits(text):
    """'two oh two, double five 5' -> '2025555'"""
    out, times = '', 1
    for w in re.findall(r'\d|[a-z]+', text.lower()):
        if w in ('double', 'triple'):
            times = 2 if w == 'double' else 3
            continue
        d = w if w.isdigit() else '0' if w in ('oh', 'o') else str(ONES[w]) if w in ONES and ONES[w] < 10 else ''
        out, times = out + d * times, 1
    return out


def phone(text):
    """The digits of a phone number, also when it is said in tens: "zero forty four, one twenty three" -> '044123'. A leading "plus" or 00 is kept as +."""
    t = re.sub(r'\+?\b\d{1,2}(?::\d\d)?\s*[ap]\.?\s?m\b(?!\s+i\b)|\b\d{1,2}(?:st|nd|rd|th)\b', ' ', text.lower())  # "0187, and 9 am on the 5th": a time or a date is not part of it
    t = re.sub(r"[-/.]", ' ', t)
    small = '|'.join(w for w, n in ONES.items() if 0 < n < 10)
    t = re.sub(rf'\b({small}) hundred(?: and)? (?=({"|".join(TENS)}|{"|".join(w for w, n in ONES.items() if n > 9)})\b)', r'\1 ', t)
    t = re.sub(rf'\b({small}) hundred(?: and)? (?=({small})\b)', r'\1 zero ', t)
    t = re.sub(rf'\b({small}) hundred\b', r'\1 zero zero', t)
    t = re.sub(rf'\b({"|".join(TENS)})\s+({small})\b', lambda m: str(TENS[m[1]] + ONES[m[2]]), t)
    t = re.sub(rf'\b({"|".join(list(TENS) + [w for w, n in ONES.items() if n > 9])})\b', lambda m: str(TENS.get(m[1], ONES.get(m[1]))), t)
    n = digits(t)
    if len(n) < 7:
        return n
    if re.search(r'\+|\bplus\b', t) or n.startswith('00'):
        return '+' + n.lstrip('0')
    if len(n) == 11 and n.startswith('383'):  # Kosovo, with the plus left out
        return '+' + n
    return n[1:] if len(n) == 11 and n[0] == '1' else n


def whole_phone(n):
    """Is this a complete number? Ten digits, a local number that starts with 0 (nine to eleven digits), or one with a country code."""
    if n.startswith('+'):
        return len(n) == 12 if n.startswith('+383') else 9 <= len(n) <= 16
    return 9 <= len(n) <= 11 if n.startswith('0') else len(n) == 10


def same_phone(a, b):
    """+383 44 123 456 and 044 123 456 are the same number."""
    local = lambda n: '0' + n[4:] if n.startswith('+383') else n
    return local(a) == local(b)


def say_time(minutes):
    h, m = divmod(minutes, 60)
    return f"{h % 12 or 12}{f':{m:02d}' if m else ''} {'AM' if h < 12 else 'PM'}"


def nth(n):
    return f"{n}{'th' if 10 < n < 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def say_day(d, today):
    if d == today:
        return 'today'
    if d == today + timedelta(1):
        return f'tomorrow, {WEEKDAYS[d.weekday()].title()} the {nth(d.day)}'
    return f'{WEEKDAYS[d.weekday()].title()}, {MONTHS[d.month - 1].title()} {nth(d.day)}'


DAY_CORE = set(WEEKDAYS) | {w + 's' for w in WEEKDAYS} | set(MONTHS) - {'may'} | {'today', 'tonight', 'tomorrow', 'yesterday', 'weekend', 'week', 'month', 'weeks', 'months', 'days', 'soonest', 'earliest', 'asap',
                                                                                  'soon', 'whenever', 'anytime'}
DAY_GLUE = {'next', 'this', 'the', 'of', 'after', 'in', 'a', 'an', 'day', 'days', 'weeks', 'months', 'on', 'from', 'last', 'first', 'available', 'as', 'possible', 'any', 'coming', 'following',
            'couple', 'few', 'right', 'now', 'may', 'time'}
TIME_CORE = {'morning', 'afternoon', 'evening', 'noon', 'midday', 'lunchtime', "o'clock", 'oclock', 'am', 'pm', 'a.m', 'p.m', 'half', 'quarter', 'thing'}
TIME_GLUE = {'in', 'the', 'at', 'around', 'about', 'after', 'before', 'past', 'to', 'till', 'until', 'by', 'from', 'first', 'later', 'earlier', 'than', 'end', 'of', 'day', 'early', 'late', 'mid'}


def spot(said):
    """The phrases in a sentence that name a day, and those that name a time. The model may only choose among these."""
    said = re.sub(r'\bgood (morning|afternoon|evening)\b', 'hello', said.replace('’', "'"), flags=re.I)  # a greeting, not a time
    said = as_written(said)
    words = re.findall(r"[\w':.-]*\w", said)
    low = [w.lower() for w in words]
    ends = [bool(re.match(r'\s*[,.;!?]', said[p:p + 2])) for p in _ends(said, words)]
    nth_word = lambda w: bool(re.fullmatch(r'\d{1,2}(st|nd|rd|th)', w)) or any(p in ORDINALS and p != 'second' for p in w.split('-')) or w == 'second'
    number = lambda w: bool(re.fullmatch(r'\d{1,2}(:\d\d)?', w)) or all(p in ONES or p in TENS for p in w.split('-'))

    def runs(core, member, keep, trim):
        out, i, n = [], 0, len(words)
        while i < n:
            if not member(i):
                i += 1
                continue
            j = i
            while j + 1 < n and member(j + 1) and not (ends[j] and core(j + 1) and any(core(k) for k in range(i, j + 1)) and not nth_word(low[j + 1]) and low[j + 1] != 'the'):
                j += 1
            a, b = i, j
            while a <= b and not core(a) and low[a] in trim:
                a += 1
            while b >= a and not core(b) and not number(low[b]) and low[b] not in ('available', 'possible', 'time', 'days', 'weeks', 'months'):
                b -= 1
            if a < b and low[a] == 'in' and not (number(low[a + 1]) or low[a + 1] in ('a', 'an', 'the') or low[a + 1] in MONTHS):
                a += 1
            if a < b and low[a] == 'first' and low[a + 1] not in ('thing', 'available', 'day', 'of'):
                a += 1
            text = ' '.join(words[a:b + 1])
            if a <= b and any(core(k) for k in range(a, b + 1)) and keep(text):
                out.append(text)
            i = j + 1
        return list(dict.fromkeys(out))

    month_near = lambda i: any(low[k] in MONTHS for k in range(max(0, i - 2), min(len(low), i + 3)))
    day_core = lambda i: low[i] in DAY_CORE or nth_word(low[i]) and (low[i] != 'second' or month_near(i) or i > 0 and low[i - 1] == 'the' and not (i + 1 < len(low) and low[i + 1] in ('one', 'time', 'option', 'slot'))) and low[i] != 'first' or low[i] == 'first' and (month_near(i) or i > 0 and low[i - 1] in TENS)
    count = lambda i: number(low[i]) and (i + 1 < len(low) and low[i + 1] in ('days', 'weeks', 'months', 'day', 'week') or i > 0 and low[i - 1] in MONTHS or i > 1 and low[i - 1] == 'the' and low[i - 2] in MONTHS)
    split_nth = lambda i: low[i] in TENS and i + 1 < len(low) and low[i + 1] in ORDINALS
    is_day = lambda i: day_core(i) or low[i] in DAY_GLUE or count(i) or split_nth(i)
    a_choice = lambda i: low[i] == 'one' and i > 0 and low[i - 1] in ('the', 'first', 'second', 'last', 'this', 'that', 'which', 'earlier', 'later', 'other', 'any', 'either', 'no', 'late', 'early') or \
        low[i] == 'one' and i > 0 and low[i - 1] in ('morning', 'afternoon', 'evening') and not (i + 1 < len(low) and (number(low[i + 1]) or low[i + 1] in TIME_CORE))  # "the morning one"
    is_time_core = lambda i: low[i] in TIME_CORE or number(low[i]) and not count(i) and not split_nth(i) and not a_choice(i)
    is_time = lambda i: (is_time_core(i) or low[i] in TIME_GLUE) and not (low[i] == 'day' and 'end' not in low)
    ref = date(2027, 1, 11)
    days = runs(day_core, is_day, lambda t: day(t, ref) is not None, {'on', 'the', 'a', 'an', 'in', 'of', 'from', 'after', 'time', 'as', 'last', 'day', 'any', 'first', 'right', 'now', 'may'} - {'in', 'the', 'last', 'first', 'any', 'as'})
    times = runs(is_time_core, is_time, lambda t: clock(t) is not None, {'in', 'the', 'at', 'to', 'of', 'day', 'by', 'first', 'from', 'end'} - {'from', 'first', 'end'})
    return days, times


def _ends(said, words):
    p, out = 0, []
    for w in words:
        p = said.replace('’', "'").index(w, p) + len(w)
        out.append(p)
    return out
