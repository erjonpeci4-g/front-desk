"""What the page shows first must be usable on any date, holidays and evenings included."""
import sys
from datetime import datetime, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from app import fill, first_open, tip
from desk import dates
from desk.calendar import Book


def test_opens_on_a_day_the_clinic_is_open():
    b = Book()
    assert str(first_open(b, datetime(2026, 12, 24, 10))) == '2026-12-28'  # closed 24 to 26, then a Sunday
    assert str(first_open(b, datetime(2027, 1, 12, 10))) == '2027-01-12'
    assert str(first_open(b, datetime(2027, 1, 12, 19))) == '2027-01-13'  # after closing time
    assert str(first_open(b, datetime(2027, 1, 16, 14))) == '2027-01-18'  # Saturday afternoon


def test_the_suggested_sentence_names_a_free_time_every_day_of_the_year():
    b = Book()
    fill(b)
    for i in range(366):
        now = datetime(2026, 12, 24, 9) + timedelta(i)
        said = tip(b, now)
        found, clock = dates.day(said, now.date()), dates.clock(said)
        assert len(found.dates) == 1, (said, now)
        assert any(at.hour * 60 + at.minute == clock.start for at, _ in b.free('cleaning', found.dates)), (said, now, found, clock)
