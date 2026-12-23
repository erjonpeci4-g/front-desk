import sys
from datetime import datetime
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parent.parent))
from desk.calendar import Book, Taken
from desk.talk import Desk, State

NOW = datetime(2027, 1, 11, 8)


class Call:
    """Plays a call as (action, words) pairs, saving whenever the desk says so."""

    def __init__(self, book=None):
        self.book = book or Book()
        self.desk, self.s = Desk(self.book, lambda: NOW), State()

    def __call__(self, action, said='', heard=None):
        self.s, self.r = self.desk.step(self.s, action, said)
        if self.r.write:
            self.r.write()
        self.s = self.desk.heard(self.s, self.r, self.r.text if heard is None else heard)
        return self.r


def booked(c, day='thursday', time='two thirty'):
    c(dict(do='book', service='cleaning', day=day, time=time), 'x')
    c(dict(do='set', name='maria lopez'), 'x')
    return c(dict(do='set'), 'two oh two five five five oh one four two')


def test_booking():
    c = Call()
    r = booked(c)
    assert "cleaning, Thursday, January 14th at 2:30 PM with Hannah, for Maria Lopez, on 202-555-0142" in r.text
    assert not c.book.rows('select * from appointments')  # nothing saved before the yes
    c(dict(do='yes'), 'yes')
    a = c.book.rows('select * from appointments')
    assert len(a) == 1 and (a[0]['name'], a[0]['phone'], a[0]['start'], a[0]['staff']) == ('Maria Lopez', '2025550142', '2027-01-14T14:30', 'hannah')
    assert c(dict(do='no'), 'no').end


def test_yes_to_a_read_back_that_was_cut_off_saves_nothing():
    c = Call()
    booked(c)
    c.s = c.desk.heard(c.s, c.r, "So that's a cleaning, Thursday,")
    r = c(dict(do='yes'), 'yes')
    assert not c.book.rows('select * from appointments') and 'read that back' in r.text
    c(dict(do='yes'), 'yes')
    assert len(c.book.rows('select * from appointments')) == 1


def test_a_time_that_was_not_heard_was_not_offered():
    c = Call()
    r = c(dict(do='book', service='cleaning', day='Thursday'), 'x')
    assert len(r.offer) == 2
    s = c.desk.heard(c.s, r, 'I have Thursday, January 14th at 9 AM,')
    assert len(s.offered) == 1


def test_changed_mind_at_the_read_back():
    c = Call()
    booked(c)
    r = c(dict(do='set', day='Friday'), 'make it friday')
    assert 'Friday, January 15th at 2:30 PM' in r.text and r.waiting == 'confirm'


def test_taken_time_offers_the_nearest():
    c = Call()
    c.book.add('A B', '1', 'cleaning', 'hannah', datetime(2027, 1, 14, 14, 30))
    r = c(dict(do='book', service='cleaning', day='Thursday', time='two thirty'), 'x')
    assert 'taken' in r.text and [o[0].hour * 60 + o[0].minute for o in r.offer] == [840, 900]
    c(dict(do='pick', which='second'), 'the second')
    assert c.s.slot[0] == datetime(2027, 1, 14, 15)


@pytest.mark.parametrize('day,time,words', [('Sunday', 'ten', 'closed on Sundays'), ('yesterday', None, 'already passed'), ('February 30th', None, "doesn't exist"),
                                            ('Thursday', '1:15', 'lunch'), ('Thursday', '7 pm', 'only open'), ('December 1st', None, 'four months'), ('Tuesday the 20th', 'ten', 'is a Wednesday')])
def test_impossible_requests(day, time, words):
    a = dict(do='book', service='cleaning', day=day)
    r = Call()(dict(a, time=time) if time else a, 'x')
    assert words in r.text


def test_move_and_cancel_need_the_right_phone():
    b = Book()
    id = b.add('Maria Lopez', '2025550142', 'cleaning', 'hannah', datetime(2027, 1, 14, 14, 30))
    c = Call(b)
    c(dict(do='move', day='Friday', time='ten'), 'x')
    c(dict(do='set', name='Maria Lopez'), 'x')
    assert "can't find" in c(dict(do='set'), 'two oh two five five five oh one four three').text
    r = c(dict(do='set'), 'two oh two five five five oh one four two')
    assert 'from Thursday, January 14th at 2:30 PM, to Friday, January 15th at 10 AM' in r.text
    c(dict(do='yes'), 'yes')
    assert b.get(id)['start'] == '2027-01-15T10:00'
    c(dict(do='cancel'), 'and cancel it')
    c(dict(do='yes'), 'yes')
    assert b.get(id)['state'] == 'cancelled'


def test_lost_race():
    c = Call()
    booked(c)
    before = c.s
    s, r = c.desk.step(c.s, dict(do='yes'), 'yes')
    c.book.add('Quick Person', '1', 'cleaning', 'hannah', datetime(2027, 1, 14, 14, 30))
    with pytest.raises(Taken):
        r.write()
    s, r = c.desk.lost(before)
    assert 'just taken' in r.text and r.offer


def test_side_question_returns_to_the_booking():
    c = Call()
    c(dict(do='book', service='cleaning'), 'x')
    r = c(dict(do='ask', topic='parking'), 'where do I park')
    assert 'parking' in r.text and r.waiting == 'day'


def test_emergency_does_not_need_the_model():
    r = Call()(dict(do='book', service='toothache'), "I have chest pain and I can't breathe")
    assert '9 1 1' in r.text and r.act == 'emergency'


def test_no_medical_advice_and_handover():
    c = Call()
    assert "can't give medical advice" in c(dict(do='medical'), 'x').text
    c(dict(do='person'), 'I want to talk about my bill')
    r = c(dict(do='set'), '202 555 0142')
    m = c.book.rows('select * from messages')
    assert r.act == 'handover' and m[0]['reason'] == 'I want to talk about my bill' and m[0]['phone'] == '2025550142'


def test_stuck_three_times_hands_over():
    c = Call()
    [c(dict(do='say'), 'blah') for _ in range(2)]
    assert 'call you back' in c(dict(do='say'), 'blah').text


def test_shortcuts():
    from desk.brain import shortcut
    o = State(waiting='offer', offered=[1, 2])
    assert shortcut('The later one works for me.', o) == {'do': 'pick', 'which': 'second'}
    assert shortcut('The first one, please.', o)['which'] == 'first'
    assert shortcut('The first of February.', o) is None and shortcut('Yes, but on Friday.', o) is None
    assert shortcut("Yep, that's correct.", State(waiting='confirm')) == {'do': 'yes'}
    assert shortcut('Mhm.', State(waiting='name')) == {'do': 'wait'}


def test_going_in_circles_hands_over():
    c = Call()
    c(dict(do='book', service='cleaning', day='Thursday', time='two thirty'), 'x')
    c(dict(do='set', time='two thirty'), 'x')
    assert 'call you back' in c(dict(do='set', time='two thirty'), 'x').text


def test_never_promises_a_call_on_half_a_number():
    from desk.calendar import Book
    d = Desk(Book(':memory:'), lambda: datetime(2027, 1, 11, 8))
    s = State(task='book', service='cleaning', waiting='phone', name='Emma Dixon')
    for _ in range(3):
        s, r = d.step(s, {'do': 'set'}, 'two oh two, five five five')
    assert 'call you back' not in r.text and 'nothing is booked' in r.text and r.write


def test_a_handover_says_what_they_wanted():
    book = Book(':memory:')
    d = Desk(book, lambda: datetime(2027, 1, 11, 8))
    s = State(task='book', service='cleaning', phone='2025550120', name='Emma Dixon')
    d.person(s, '202 555 0120').write()
    assert book.rows('select * from messages')[0]['reason'] == 'Wanted to book a cleaning'


def test_half_a_name_is_asked_for_again_once():
    d = Desk(Book(':memory:'), lambda: datetime(2027, 1, 11, 8))
    s = State(task='cancel', waiting='name')
    s, r = d.step(s, {'do': 'set', 'name': 'emerged'}, 'It emerged.')
    assert 'first and last name' in r.text and r.waiting == 'name'
    s, r = d.step(s, {'do': 'set', 'name': 'Cher'}, 'Cher.')
    assert s.name == 'Cher' and r.waiting == 'phone'


def test_a_misheard_service_is_mended_by_its_sound():
    from desk.brain import mend
    assert mend("Hi, I'd like a feeling.") == "Hi, I'd like a filling."
    assert mend('Good morning, can I book a toothbold?') == 'Good morning, can I book a tooth pulled?'
    for same in ("I'm not feeling well", 'Could I get a cleaning, I have a feeling it is due', 'It is a Friday', 'Can I book a visit for the following Friday?'):
        assert mend(same) == same


def test_repeats_only_when_asked():
    from desk.brain import grammar
    assert 'repeat' not in grammar("Hi, I'd like a thing.", State()) and 'repeat' in grammar('Sorry, could you repeat that?', State())


def test_corrections():
    from desk.brain import corrected, mend, shortcut
    assert corrected("Wednesday next week at 12 o'clock, no wait, sorry, in two weeks on Tuesday at two o'clock.").startswith('in two weeks')
    assert corrected('Actually I need a cleaning') == 'Actually I need a cleaning'
    assert mend("Hi, I'd like a tooth pole.") == "Hi, I'd like a tooth pulled."
    assert shortcut("Exital kit? Yes, that's right.", State(waiting='confirm')) == {'do': 'yes'}
    assert shortcut("No, not that one. Yes.", State(waiting='confirm')) is None


def test_no_it_should_be_tuesday_does_not_cancel():
    d = Desk(Book(':memory:'), lambda: datetime(2027, 1, 11, 8))
    s = State(task='book', service='check-up', name='Victor Dixon', phone='3125550166', waiting='confirm', slot=(datetime(2027, 1, 20, 12), 'novak'))
    s, r = d.step(s, {'do': 'cancel', 'old_day': 'in two weeks on Tuesday'}, "No, it should be in two weeks on Tuesday at two o'clock.")
    assert s.task == 'book' and s.slot[0] == datetime(2027, 1, 26, 14) and r.waiting == 'confirm'


def test_a_service_nobody_named_is_asked_for():
    from desk.brain import shortcut, supported
    a = {'do': 'book', 'service': 'check-up', 'day': 'January 18th'}
    assert 'service' not in supported(a, "Hello, Anita Tuzi's direction for January 18th at 10") and supported(a, 'just my yearly check') == a
    assert supported({'do': 'book', 'service': 'toothache'}, 'My tooth hurts')['service'] == 'toothache'
    two = State(task='book', waiting='offer', offered=[(datetime(2027, 1, 15, 11, 30), 'lewis'), (datetime(2027, 1, 15, 12), 'lewis')])
    assert shortcut('The second one, please?', two) == {'do': 'pick', 'which': 'second'}


def test_a_corrected_name_stays_in_the_booking():
    d = Desk(Book(':memory:'), lambda: datetime(2027, 1, 11, 8))
    s = State(task='book', service='toothache', name='Having Fisher', phone='2025550129', waiting='confirm', slot=(datetime(2027, 1, 20, 14), 'lewis'))
    s, r = d.step(s, {'do': 'cancel', 'name': 'Kevin Fisher'}, 'No, the name is Kevin Fisher.')
    assert s.task == 'book' and s.name == 'Kevin Fisher' and r.waiting == 'confirm'
