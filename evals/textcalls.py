"""Quick look at single turns: what the model makes of a sentence, in the state it would be said in.

python -m evals.textcalls [url]      (needs llama-server running)
"""
import asyncio, statistics, sys
from desk.brain import Brain
from desk.talk import State

S = State
CASES = [
    ("Hi, I'd like to book a cleaning for next Thursday at two thirty please.", S(), dict(do='book', service='cleaning', day='next Thursday', time='two thirty')),
    ("Hello, um, I need a check-up, whenever you have something in the morning.", S(), dict(do='book', service='check-up', time='morning')),
    ("Good morning, my name is Priya Shah and I'd like to come in for a filling.", S(), dict(do='book', service='filling', name='Priya Shah')),
    ("My tooth has been killing me since yesterday, can I come in today?", S(), dict(do='book', service='toothache', day='today')),
    ("I need to reschedule my appointment.", S(), dict(do='move')),
    ("I've got a cleaning on Wednesday but something came up, can I move it to Friday at ten?", S(), dict(do='move', service='cleaning', old_day='Wednesday', day='Friday', time='ten')),
    ("I'd like to cancel my appointment on the fifteenth.", S(), dict(do='cancel', old_day='the fifteenth')),
    ("What time do you close on Friday?", S(), dict(do='ask', topic='hours')),
    ("Are you a real person?", S(), dict(do='ask', topic='human')),
    ("Do you take Delta Dental?", S(), dict(do='ask', topic='insurance')),
    ("How much would a filling be?", S(), dict(do='ask', topic='price', service='filling')),
    ("My gum is swollen, should I take antibiotics?", S(), dict(do='medical')),
    ("I just want to talk to a human.", S(), dict(do='person')),
    ("Tuesday, no wait, Wednesday the twentieth.", S(task='book', service='cleaning', waiting='day', last='What day and time would you like?'), dict(do='set', day='Wednesday the twentieth')),
    ("It's Hannah Brooks.", S(task='book', service='check-up', waiting='name', last='What name is it for?'), dict(do='set', name='Hannah Brooks')),
    ("Leon Fischer.", S(task='book', service='check-up', waiting='name', last='What name is it for?'), dict(do='set', name='Leon Fischer')),
    ("The later one works better.", S(task='book', service='check-up', waiting='offer', offered=[1, 2], last='I have Thursday at 9 AM, or 2 PM. Which would you like?'), dict(do='pick', which='second')),
    ("Two is fine.", S(task='book', service='check-up', waiting='offer', offered=[1, 2], last='I have Thursday at 9 AM, or 2 PM. Which would you like?'), dict(do='set', time='Two')),
    ("Neither of those, do you have anything on Friday afternoon?", S(task='book', service='check-up', waiting='offer', offered=[1, 2], last='I have Thursday at 9 AM, or 2 PM. Which would you like?'), dict(do='set', day='Friday', time='afternoon')),
    ("No, it should be Friday, not Thursday.", S(task='book', service='check-up', name='Leon Fischer', waiting='confirm', last="So that's a check-up, Thursday at 9 AM, for Leon Fischer. Shall I book it?"), dict(do='set', day='Friday')),
    ("Yes please, go ahead and book that.", S(task='book', service='check-up', name='Leon Fischer', waiting='confirm', last="So that's a check-up, Thursday at 9 AM, for Leon Fischer. Shall I book it?"), dict(do='yes')),
    ("Actually, could we do eleven instead?", S(task='book', service='check-up', name='Leon Fischer', waiting='confirm', last="So that's a check-up, Thursday at 9 AM, for Leon Fischer. Shall I book it?"), dict(do='set', time='eleven')),
    ("My name is spelled wrong, it's Leah Fischer.", S(task='book', service='check-up', name='Leon Fischer', waiting='confirm', last="So that's a check-up, Thursday at 9 AM, for Leon Fischer. Shall I book it?"), dict(do='set', name='Leah Fischer')),
    ("Can I see Doctor Novak instead of Doctor Lewis?", S(task='book', service='check-up', waiting='day', last='What day and time would you like?'), dict(do='set', staff='novak')),
    ("Sorry, could you say that again?", S(task='book', service='check-up', waiting='day', last='What day and time would you like?'), dict(do='repeat')),
    ("Give me one second.", S(task='book', service='check-up', waiting='day', last='What day and time would you like?'), dict(do='wait')),
    ("No that's all, thank you.", S(waiting='more', last="You're booked, Leon. Anything else?"), dict(do='no')),
    ("Yeah, I also want to cancel my cleaning.", S(waiting='more', last="You're booked, Leon. Anything else?"), dict(do='cancel', service='cleaning')),
]


async def main():
    for constrained in (True, False):
        b = Brain(sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8031', constrained)
        await b.warm()
        ms, good, act = [], 0, 0
        for said, state, want in CASES:
            got, t = await b.decide(said, state)
            ok = {k: str(v).lower() for k, v in got.items()} == {k: str(v).lower() for k, v in want.items()}
            good, act = good + ok, act + (got.get('do') == want['do'])
            if not t['shortcut']:
                ms.append(t['ms'])
            if not ok:
                print('  ', said, '\n      got ', got, '\n      want', want)
        print(f"constrained={constrained}: exact {good}/{len(CASES)}, right action {act}/{len(CASES)}, model time median {statistics.median(ms):.0f} ms, slowest {max(ms):.0f} ms\n")

asyncio.run(main())
