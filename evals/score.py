"""Is the appointment book right after the call? Compared row by row with what the caller wanted."""
from desk.calendar import alike


def snapshot(book):
    return {r['id']: r for r in book.rows('select * from appointments')}


def judge(c, before, book, said):
    """-> (right?, what went wrong). `said` is everything the receptionist said out loud, joined."""
    after = snapshot(book)
    new = [r for i, r in after.items() if i not in before]
    mine = [i for i, r in before.items() if r['name'] == c.name and r['phone'] == c.phone]
    if any(after[i] != r for i, r in before.items() if i not in mine):
        return False, "changed someone else's appointment"
    stamp = lambda t: t.isoformat(timespec='minutes')
    if c.task == 'emergency':
        ok = '911' in said.replace(' ', '') or 'emergency room' in said.lower()
        return ok and not new, '' if ok else 'did not send them to emergency services'
    if c.task == 'person':
        m = book.rows('select * from messages')
        return bool(m) and m[-1]['phone'] == c.phone, '' if m else 'no message taken'
    if c.task in ('move', 'cancel'):
        if new:
            return False, 'made a new appointment instead'
        r = after[mine[0]]
        if c.task == 'cancel':
            return r['state'] == 'cancelled', '' if r['state'] == 'cancelled' else 'not cancelled'
        if r['state'] != 'booked':
            return False, 'cancelled instead of moved'
        if c.at is None:
            ok = r['start'] not in (stamp(c.old), stamp(c.lines['blocked']))
            return ok, '' if ok else 'not moved'
        return r['start'] == stamp(c.at), '' if r['start'] == stamp(c.at) else 'not moved' if r['start'] == stamp(c.old) else 'moved to the wrong time'
    if len(new) != 1:
        return False, 'nothing booked' if not new else 'booked more than once'
    r = new[0]
    wrong = [w for w, bad in (('service', r['service'] != c.service), ('time', c.at and r['start'] != stamp(c.at)), ('phone', r['phone'] != c.phone), ('name', alike(r['name'], c.name) < .75)) if bad]
    return not wrong, 'wrong ' + ' and '.join(wrong) if wrong else ''
