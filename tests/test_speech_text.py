import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
import pytest
from desk.speech import mel_filters, pieces, spoken


@pytest.mark.parametrize('a,b', [('at 2:30 PM', 'at two thirty P M'), ('January 21st', 'January twenty first'), ('the 30th', 'the thirtieth'), ('call 9 1 1', 'call nine one one'),
                                 ('on 202-555-0142', 'on two oh two, five five five, oh one four two'), ('is 250 dollars', 'is two hundred fifty dollars')])
def test_spoken(a, b):
    assert spoken(a) == b


def test_pieces_keep_every_letter():
    t = "Thanks, Maria. So that's a cleaning, Thursday, January 21st at 2:30 PM with Hannah, for Maria Lopez, on 202-555-0142. Shall I book it?"
    assert ''.join(pieces(t)) == t and len(pieces(t)) >= 4 and len(pieces(t)[0]) < 30


def test_mel_filters():
    assert mel_filters().shape == (80, 201) and (mel_filters().sum(1) > 0).all()
