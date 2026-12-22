import sys, threading
from datetime import date, datetime
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parent.parent))
from desk.calendar import Book, Taken, alike

NOW = datetime(2027, 1, 11, 8)
TUE2 = datetime(2027, 1, 12, 14)


def test_no_double_booking():
    b = Book()
    b.add('Maria Lopez', '2025550142', 'filling', 'lewis', TUE2)
    with pytest.raises(Taken):
        b.add('Tom Reed', '2025550143', 'check-up', 'lewis', TUE2.replace(minute=30))
    assert len(b.rows('select * from appointments')) == 1  # nothing half-saved


def test_no_double_booking_from_two_calls_at_once(tmp_path):
    one, two = Book(tmp_path / 'a.db'), Book(tmp_path / 'a.db')
    done = []

    def call(b, name):
        try:
            done.append(b.add(name, '2025550100', 'cleaning', 'hannah', TUE2))
        except Taken:
            done.append(None)
    t = [threading.Thread(target=call, args=x) for x in ((one, 'A B'), (two, 'C D'))]
    [x.start() for x in t], [x.join() for x in t]
    assert done.count(None) == 1 and len(one.rows('select * from held')) == 1


def test_only_possible_appointments():
    b = Book()
    for service, staff, at in [('cleaning', 'lewis', TUE2), ('check-up', 'novak', TUE2), ('check-up', 'lewis', datetime(2027, 1, 17, 10)),
                               ('check-up', 'lewis', TUE2.replace(hour=13)), ('filling', 'lewis', TUE2.replace(hour=17))]:
        with pytest.raises(ValueError):
            b.add('X Y', '1', service, staff, at)


def test_free_move_cancel():
    b = Book()
    id = b.add('Maria Lopez', '2025550142', 'cleaning', 'hannah', TUE2)
    day = [date(2027, 1, 12)]
    assert (TUE2, 'hannah') not in b.free('cleaning', day) and (TUE2, 'hannah') in b.free('cleaning', day, skip=id)
    b.move(id, 'hannah', TUE2.replace(hour=15))
    assert (TUE2, 'hannah') in b.free('cleaning', day) and b.get(id)['start'] == '2027-01-12T15:00'
    b.cancel(id)
    assert len(b.free('cleaning', day)) == len(b.starts(day[0], 'cleaning'))


def test_a_failed_move_keeps_the_old_time():
    b = Book()
    a = b.add('Maria Lopez', '1', 'cleaning', 'hannah', TUE2)
    b.add('Tom Reed', '2', 'cleaning', 'hannah', TUE2.replace(hour=15))
    with pytest.raises(Taken):
        b.move(a, 'hannah', TUE2.replace(hour=15))
    assert b.get(a)['start'] == '2027-01-12T14:00' and len(b.rows('select * from held')) == 2


def test_find_by_sound():
    b = Book()
    b.add('Catherine Meyer', '1', 'cleaning', 'hannah', TUE2)
    b.add('Tom Reed', '2', 'cleaning', 'hannah', TUE2.replace(hour=15))
    assert [r['name'] for r in b.find('Katherine Meier', NOW)] == ['Catherine Meyer']
    assert not b.find('Peter Schmidt', NOW)
    assert alike('Jon Smith', 'John Smyth') > .85 > alike('John Smith', 'Jane Carter')
