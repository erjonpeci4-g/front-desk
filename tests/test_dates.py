import re, sys
from datetime import date, timedelta
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parent.parent))
from desk import dates

MON = date(2027, 1, 11)  # a Monday


@pytest.mark.parametrize('words,want', [
    ('tomorrow', '2027-01-12'), ('the day after tomorrow', '2027-01-13'), ('today', '2027-01-11'), ('Thursday', '2027-01-14'),
    ('this Friday', '2027-01-15'), ('next Friday', '2027-01-22'), ('Friday next week', '2027-01-22'), ('next Monday', '2027-01-18'),
    ('a week on Wednesday', '2027-01-20'), ('Wednesday week', '2027-01-20'), ('the 21st', '2027-01-21'), ('the twenty first', '2027-01-21'),
    ('the fifth', '2027-02-05'), ('January 19th', '2027-01-19'), ('February the second', '2027-02-02'), ('the 3rd of February', '2027-02-03'),
    ('Tuesday the nineteenth', '2027-01-19'), ('in three days', '2027-01-14'), ('in two weeks on Tuesday', '2027-01-26'),
    ('February second at two thirty', '2027-02-02'), ('March 1', '2027-03-01')])
def test_one_day(words, want):
    d = dates.day(words, MON)
    assert d.exact and [x.isoformat() for x in d.dates] == [want]


@pytest.mark.parametrize('words,note', [('yesterday', 'past'), ('February 30th', 'impossible'), ('last Tuesday', 'past'), ('the 45th', 'impossible'),
                                        ('December 3rd', 'far'), ('January 4th', 'past')])
def test_impossible_days(words, note):
    d = dates.day(words, MON)
    assert not d.dates and d.note == note


def test_ranges_and_nothing():
    assert dates.day('next week', MON).dates[0] == date(2027, 1, 18) and len(dates.day('next week', MON).dates) == 7
    assert [d.weekday() for d in dates.day('this weekend', MON).dates] == [5, 6]
    assert dates.day('sometime in February', MON).dates[0] == date(2027, 2, 1)
    assert dates.day('as soon as possible', MON).note == 'soonest'
    assert dates.day('I may be late', MON) is None and dates.day('at two thirty', MON) is None


@pytest.mark.parametrize('words,want', [
    ('two thirty', 870), ('2:30', 870), ('2:30 pm', 870), ('half past nine', 570), ('quarter to four', 945), ('ten', 600), ('10 am', 600),
    ('noon', 720), ("three o'clock", 900), ('nine in the morning', 540), ('eleven thirty', 690), ('9 a.m.', 540), ('4 p.m.', 960),
    ('Friday the 22nd at 10', 600), ('around three', 900), ('January 19th at 9:30', 570)])
def test_exact_times(words, want):
    t = dates.clock(words)
    assert t.exact and t.start == want


@pytest.mark.parametrize('words,a,b', [('in the morning', 540, 719), ('after three', 901, 1200), ('before eleven', 0, 659), ('afternoon', 720, 1050)])
def test_time_ranges(words, a, b):
    t = dates.clock(words)
    assert (t.start, t.end) == (a, b)


def test_no_time():
    assert dates.clock('Tuesday the nineteenth') is None and dates.clock('the 21st') is None and dates.clock('in two weeks') is None


def test_digits():
    assert dates.digits('two oh two, five five five, zero one four two') == '2025550142'
    assert dates.digits('it is 202-555-0142') == '2025550142'
    assert dates.digits('double five 5 oh one') == '55501'


@pytest.mark.parametrize('said,days,times', [
    ("I'd like to book a cleaning for next Thursday at two thirty please.", ['next Thursday'], ['two thirty']),
    ('Tuesday, no wait, Wednesday the twentieth.', ['Tuesday', 'Wednesday the twentieth'], []),
    ('My tooth has been killing me since yesterday, can I come in today?', ['yesterday', 'today'], []),
    ("I've got a cleaning on Wednesday, can I move it to Friday at ten?", ['Wednesday', 'Friday'], ['ten']),
    ('January 19th at 9:30 AM would be good', ['January 19th'], ['9:30 AM']),
    ('The twenty first, around quarter past three', ['The twenty first'], ['around quarter past three']),
    ('The second one is fine.', [], []), ('Two is fine.', [], ['Two']), ('In two weeks, in the morning', ['In two weeks'], ['morning']),
    ('The day after tomorrow, first thing in the morning', ['The day after tomorrow'], ['first thing in the morning']),
    ('As soon as possible please', ['As soon as possible'], []), ('Leon Fischer.', [], []), ('Anything else on the', [], []), ('Can I come in', [], []), ('February 3 at 11', ['February 3'], ['11'])])
def test_spot(said, days, times):
    assert dates.spot(said) == (days, times)


def test_a_greeting_is_not_a_time():
    assert dates.spot('Good morning, can I book a check-up?') == ([], [])
    days, times = dates.spot('Good morning, is Friday morning free?')
    assert 'Friday' in days[0] and 'morning' in times[0]


def test_a_time_written_with_a_dot():
    days, times = dates.spot('Could we do January 15th at 2.30?')
    assert days == ['January 15th'] and dates.clock(times[0]).start == 870


def test_times_and_days_as_speech_recognition_writes_them():
    days, times = dates.spot('How about January 18th at 1130?')
    assert days == ['January 18th'] and dates.clock(times[0]).start == 690
    assert dates.spot('Could we do to morrow at twelve?')[0] == ['tomorrow']
    assert dates.digits('My number is 617-555-0128') == '6175550128'


def test_a_weekday_and_its_date_are_one_day():
    """Found on the page after the final test: "Tuesday, January 5th" was offered as "Tuesday" or "January 5th", and the wrong Tuesday was booked."""
    from datetime import date
    from desk import dates
    for said, want in (("a cleaning on Tuesday, January 5th, at 10", ['2027-01-05']), ("Friday, the twenty second, at three", ['2027-01-22']), ('Friday the twenty second', ['2027-01-22']),
                       ('January twenty second at two', ['2027-01-22']), ('Tuesday, or January 5th', ['2026-12-29', '2027-01-05'])):
        assert [str(dates.day(p, date(2026, 12, 24)).dates[0]) for p in dates.spot(dates.one_date(said))[0]] == want, said
    for same in ('Monday, Tuesday or Friday', 'On Tuesday, the second one please', "Wednesday the 13th 9 o'clock please."):
        assert dates.one_date(same) == same


def test_nine_am_written_as_one_word():
    """Found in test-022 after the final test: the caller said "nine a m" six times, the recogniser wrote "9am", and it was not taken for a time."""
    for said, want in (('this Wednesday at 9am.', 540), ('How about 2pm?', 840), ('at 10:30am', 630), ('Friday at 9a.m.', 540)):
        assert [dates.clock(t).start for t in dates.spot(dates.one_date(said))[1]] == [want], said
