"""The appointment book. A small SQLite database is the only thing that knows what is booked, never the model.

Every appointment holds one row per 30 minutes per member of staff, and (staff, start) is the primary key,
so the database itself refuses a double booking, even with two calls at once.
"""
import json, re, sqlite3, threading
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from .dates import same_phone

CLINIC = json.loads((Path(__file__).parent / 'clinic.json').read_text(encoding='utf-8'))
DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
STEP = 30
SCHEMA = """
create table if not exists appointments(id integer primary key, name text not null, phone text not null, service text not null,
  staff text not null, start text not null, minutes integer not null, state text not null default 'booked', source text not null default 'call');
create table if not exists held(staff text not null, start text not null, appointment integer not null references appointments(id), primary key(staff, start));
create table if not exists messages(id integer primary key, name text, phone text, reason text, made text);
"""


class Taken(Exception):
    pass


def minutes(hhmm):
    h, m = hhmm.split(':')
    return int(h) * 60 + int(m)


def sounds(word):
    """A rough key for how a name sounds, so 'Katherine' finds 'Catherine'."""
    w = re.sub(r'[^a-z]', '', word.lower())
    for a, b in [('ph', 'f'), ('ck', 'k'), ('gh', ''), ('kn', 'n'), ('wr', 'r'), ('sch', 'sh'), ('tch', 'ch'), ('ch', 'x'), ('sh', 'x'), ('th', 't'),
                 ('qu', 'k'), ('q', 'k'), ('x', 'x'), ('z', 's'), ('v', 'f'), ('j', 'g'), ('d', 't'), ('b', 'p')]:
        w = w.replace(a, b)
    w = re.sub(r'c(?=[eiy])', 's', w).replace('c', 'k')
    first, rest = w[:1], re.sub(r'[aeiouyhw]', '', w[1:])
    first = 'a' if first in 'aeiouyh' else first
    return re.sub(r'(.)\1+', r'\1', first + rest)


def alike(a, b):
    """0 to 1: how likely two names, as heard, are the same person."""
    a, b = re.sub(r'[^a-z ]', '', a.lower()).split(), re.sub(r'[^a-z ]', '', b.lower()).split()
    if not a or not b:
        return 0
    word = lambda x, y: max(SequenceMatcher(None, x, y).ratio(), .9 if sounds(x) == sounds(y) else 0)
    short, long = sorted((a, b), key=len)
    if len(short) == 1:
        return .9 * max(word(short[0], w) for w in long)
    return sum(max(word(x, y) for y in long) for x in short) / len(short)


class Book:
    def __init__(self, path=':memory:', clinic=CLINIC):
        self.clinic, self.lock = clinic, threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def rows(self, sql, *args):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    # ---- what is free
    def starts(self, d, service):
        """Every start time that fits opening hours on this day, booked or not."""
        c = self.clinic
        if DAYS[d.weekday()] not in c['open'] or d.strftime('%m-%d') in c['closed']:
            return []
        a, b = map(minutes, c['open'][DAYS[d.weekday()]])
        la, lb = map(minutes, c['lunch'])
        n = c['services'][service]['minutes']
        return [t for t in range(a, b - n + 1, STEP) if t + n <= la or t >= lb]

    def free(self, service, dates, staff=None, now=None, skip=None):
        """[(datetime, staff)] in time order. `skip` ignores one appointment, for moving it."""
        want = self.clinic['services'][service]
        who = [s for s in want['staff'] if staff in (None, s)]
        out = []
        for d in dates:
            starts = self.starts(d, service)
            if not starts:
                continue
            held = {(r['staff'], r['start']) for r in self.rows('select staff, start from held where start like ? and appointment is not ?', f'{d}%', skip)}
            for t in starts:
                at = datetime(d.year, d.month, d.day) + timedelta(minutes=t)
                if now and at <= now:
                    continue
                for s in who:
                    if DAYS[d.weekday()] in self.clinic['staff'][s]['days'] and not any((s, k) in held for k in self.keys(at, want['minutes'])):
                        out.append((at, s))
        return out

    @staticmethod
    def keys(at, n):
        return [(at + timedelta(minutes=i)).isoformat(timespec='minutes') for i in range(0, n, STEP)]

    # ---- changes
    def _hold(self, id, staff, at, n):
        try:
            self.db.executemany('insert into held values(?, ?, ?)', [(staff, k, id) for k in self.keys(at, n)])
        except sqlite3.IntegrityError:
            raise Taken

    def _change(self, work):
        with self.lock:
            self.db.execute('begin immediate')
            try:
                out = work()
                self.db.execute('commit')
                return out
            except BaseException:
                self.db.execute('rollback')
                raise

    def _fits(self, service, staff, at):
        """The last gate: whatever the model or the dialogue did, only a possible appointment is saved."""
        s = self.clinic['services'][service]
        if staff not in s['staff'] or DAYS[at.weekday()] not in self.clinic['staff'][staff]['days'] or at.hour * 60 + at.minute not in self.starts(at.date(), service):
            raise ValueError(f'{service} with {staff} at {at} is not possible')
        return s['minutes']

    def add(self, name, phone, service, staff, at, source='call'):
        n = self._fits(service, staff, at)

        def work():
            id = self.db.execute('insert into appointments(name, phone, service, staff, start, minutes, source) values(?,?,?,?,?,?,?)',
                                 (name, phone, service, staff, at.isoformat(timespec='minutes'), n, source)).lastrowid
            self._hold(id, staff, at, n)
            return id
        return self._change(work)

    def move(self, id, staff, at):
        a = self.get(id)
        n = self._fits(a['service'], staff, at)

        def work():
            self.db.execute('delete from held where appointment = ?', (id,))
            self._hold(id, staff, at, n)
            self.db.execute("update appointments set staff = ?, start = ? where id = ? and state = 'booked'", (staff, at.isoformat(timespec='minutes'), id))
        self._change(work)

    def cancel(self, id):
        def work():
            self.db.execute('delete from held where appointment = ?', (id,))
            self.db.execute("update appointments set state = 'cancelled' where id = ?", (id,))
        self._change(work)

    def message(self, name, phone, reason, now):
        with self.lock:
            self.db.execute('insert into messages(name, phone, reason, made) values(?,?,?,?)', (name, phone, reason, now.isoformat(timespec='minutes')))

    # ---- looking up
    def get(self, id):
        return (self.rows('select * from appointments where id = ?', id) or [None])[0]

    def find(self, name, now, phone=None):
        """Coming appointments whose name sounds like this one, best match first."""
        rows = self.rows("select * from appointments where state = 'booked' and start > ? order by start", now.isoformat(timespec='minutes'))
        if phone:
            rows = [r for r in rows if same_phone(r['phone'], phone)]
        scored = [(1 if phone and not name else alike(name or '', r['name']), r) for r in rows]
        best = max([s for s, _ in scored], default=0)
        return [r for s, r in scored if s >= .8 and s >= best - .05]

    def day(self, d):
        return self.rows("select * from appointments where start like ? and state = 'booked' order by start", f'{d}%')


def day_view(book, d):
    """One day of the book, as the page draws it."""
    key = DAYS[d.weekday()]
    hours = None if d.strftime('%m-%d') in CLINIC['closed'] else CLINIC['open'].get(key)
    return {'day': str(d), 'open': [minutes(h) for h in hours] if hours else None, 'lunch': [minutes(h) for h in CLINIC['lunch']],
            'in': [k for k, v in CLINIC['staff'].items() if key in v['days']],
            'visits': [{k: r[k] for k in ('id', 'name', 'service', 'staff', 'start', 'minutes', 'source')} for r in book.day(d)]}
