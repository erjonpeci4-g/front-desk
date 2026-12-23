from evals.asleep import overlaps


def test_a_call_is_set_aside_by_the_clock_only():
    spans = [(100., 200.)]
    assert overlaps(90, 110, spans) and overlaps(150, 160, spans) and overlaps(190, 210, spans) and overlaps(90, 210, spans)
    assert not overlaps(50, 100, spans) and not overlaps(200, 250, spans)
