"""The usual way to build this, with the same model: a system prompt, a list of tools, and the model writes every reply.

It is given today's date and has to work out dates itself. The appointment book still refuses double bookings,
because any sensible system would.
"""
import json, os, re, time
from datetime import datetime
from pathlib import Path

import httpx

from desk.calendar import CLINIC, Taken
from evals import callers
from evals.score import judge, snapshot

FN = lambda tool, about, /, **props: {'type': 'function', 'function': {'name': tool, 'description': about, 'parameters': {
    'type': 'object', 'properties': {k: {'type': 'string', 'description': v} for k, v in props.items()}, 'required': list(props)}}}
SERVICE = 'one of: ' + ', '.join(CLINIC['services'])
TOOLS = [FN('free_times', 'List free start times on a date', date='YYYY-MM-DD', service=SERVICE),
         FN('book', 'Save a new appointment', name='full name', phone='10 digits', service=SERVICE, date='YYYY-MM-DD', time='HH:MM, 24-hour'),
         FN('find', 'Find the coming appointments of a caller', name='full name', phone='10 digits'),
         FN('move', 'Move an appointment', id='appointment id from find', date='YYYY-MM-DD', time='HH:MM, 24-hour'),
         FN('cancel', 'Cancel an appointment', id='appointment id from find'),
         FN('take_message', 'Ask a person to call back', name='full name', phone='10 digits', reason='short reason')]
SYSTEM = f"""You are the automated phone receptionist of {CLINIC['name']}, a dental clinic. Today is {callers.NOW:%A, %B %d, %Y}, {callers.NOW:%H:%M}.
Book, move and cancel appointments with the tools. Speak naturally, one or two short sentences at a time, no lists or symbols, because your words are read aloud.
To book you need the service, date, time, full name and phone number. To move or cancel, first find the appointment by name and phone number.
Always read the details back and get a yes before you save, move or cancel anything. Never say something is done unless the tool said so.
Give no medical advice. In an emergency tell the caller to call {CLINIC['emergency_number']}. If the caller wants a person, take a message.
Services: {'; '.join(f"{k} {v['minutes']} minutes, {v['price']} dollars" for k, v in CLINIC['services'].items())}.
Open Monday to Thursday 9:00 to 17:30, Friday 9:00 to 16:00, Saturday 9:00 to 13:00, closed Sunday, lunch 13:00 to 14:00. {CLINIC['answers']['address']} {CLINIC['answers']['parking']} {CLINIC['answers']['insurance']}
You have already answered the call and greeted the caller. Never greet again: help with what they say, and ask for one missing detail at a time."""
SHORT = f"""You answer the phone for {CLINIC['name']}, a dental clinic. Today is {callers.NOW:%A, %B %d, %Y}. Reply in one short sentence.
To book: collect the service, date, time, full name and phone number. Read them back. When the caller says yes, call the book tool.
To move or cancel: collect the full name and phone number, call the find tool, read the appointment back, and when the caller says yes, call move or cancel.
Do not ask again for something the caller has already said. If they want a person, call take_message. In an emergency tell them to call {CLINIC['emergency_number']}. Give no medical advice.
Services: {', '.join(CLINIC['services'])}. Open Monday to Thursday 9:00 to 17:30, Friday 9:00 to 16:00, Saturday 9:00 to 13:00, lunch 13:00 to 14:00. {CLINIC['answers']['parking']} {CLINIC['answers']['insurance']}"""
PROMPTS = {'long': SYSTEM, 'short': SHORT}
# "advised" is what the makers of Qwen3 advise for answers without thinking, with their remedy for repetition. "likeliest" always takes the likeliest word.
SAMPLINGS = {'advised': dict(temperature=.7, top_p=.8, top_k=20, min_p=0, presence_penalty=1.5, seed=7), 'likeliest': dict(temperature=0)}
CHOICE = Path(__file__).with_name('baseline.json')  # the pair that did best on the practice callers, written by evals/pick_baseline.py


def chosen():
    env = os.environ.get('EVAL_BASELINE')
    return tuple(env.split('+')) if env else tuple(json.loads(CHOICE.read_text())['chosen']) if CHOICE.exists() else ('long', 'advised')


NUMBER = {w: str(i) for i, w in enumerate('zero one two three four five six seven eight nine'.split())} | {'oh': '0', 'o': '0'}
RUN = re.compile(rf"\b(?:{'|'.join(NUMBER)})(?:[ ,]+(?:{'|'.join(NUMBER)}))" + '{5,}\\b', re.I)


def digits(text):
    """"two oh two, five five five ..." as digits, so the model does not stumble over spelled-out phone numbers."""
    return RUN.sub(lambda m: ''.join(NUMBER[w] for w in re.findall('[a-z]+', m[0].lower())), text)


GREETING = f"Hello, {CLINIC['name']}. I'm the automated assistant. How can I help?"


def run_tool(book, name, a, now=callers.NOW):
    try:
        at = lambda: datetime.fromisoformat(f"{a['date']}T{a['time']}")
        if name == 'free_times':
            d = datetime.fromisoformat(a['date']).date()
            return sorted({f'{t:%H:%M}' for t, _ in book.free(a['service'], [d], None, now)}) or 'nothing free that day'
        phone = re.sub(r'\D', '', a.get('phone', ''))
        if name == 'book':
            who = [s for t, s in book.free(a['service'], [at().date()], None, now) if t == at()]
            if not who:
                return 'error: that time is not free'
            return f"saved, id {book.add(a['name'], phone, a['service'], who[0], at())}"
        if name == 'find':
            return [{k: r[k] for k in ('id', 'service', 'start')} for r in book.find(a.get('name'), now, phone)] or 'no appointment found'
        if name in ('move', 'cancel'):
            r = book.get(int(a['id']))
            if not r:
                return 'error: no such appointment'
            if name == 'cancel':
                book.cancel(r['id'])
                return 'cancelled'
            who = [s for t, s in book.free(r['service'], [at().date()], None, now, r['id']) if t == at()]
            if not who:
                return 'error: that time is not free'
            book.move(r['id'], who[0], at())
            return 'moved'
        if name == 'take_message':
            book.message(a.get('name'), phone, a.get('reason', ''), now)
            return 'message saved'
        return 'error: no such tool'
    except (KeyError, ValueError, TypeError, Taken) as e:
        return f'error: {e!r}'


class Naive:
    def __init__(self, url='http://127.0.0.1:8031'):
        self.http = httpx.AsyncClient(base_url=url, timeout=60)
        prompt, sampling = chosen()
        self.system, self.sampling = PROMPTS[prompt], SAMPLINGS[sampling]

    async def turn(self, messages, book):
        """Runs tools until the model has something to say. -> (words, [(tool, arguments, result)], ms)"""
        t, used = time.perf_counter(), []
        for _ in range(5):
            r = await self.http.post('/v1/chat/completions', json=dict(messages=messages, tools=TOOLS, **self.sampling, max_tokens=220, chat_template_kwargs={'enable_thinking': False}))
            if r.status_code != 200:  # a tool call too broken to parse
                messages.append({'role': 'user', 'content': '(system: the last tool call was malformed, try again)'})
                continue
            m = r.json()['choices'][0]['message']
            calls = m.get('tool_calls') or []
            messages.append({k: v for k, v in m.items() if k in ('role', 'content', 'tool_calls') and v is not None} | {'content': m.get('content') or ''})
            if not calls:
                return re.sub(r'<think>.*?</think>|[*_#]', '', m.get('content') or '', flags=re.S).strip() or 'Sorry, could you say that again?', used, (time.perf_counter() - t) * 1000
            for c in calls:
                try:
                    args = json.loads(c['function']['arguments'])
                except ValueError:
                    args = {}
                out = run_tool(book, c['function']['name'], args)
                used.append((c['function']['name'], args, out))
                messages.append({'role': 'tool', 'tool_call_id': c.get('id', ''), 'content': json.dumps(out)})
        return 'Sorry, something went wrong. Could you say that again?', used, (time.perf_counter() - t) * 1000


async def call(c, brain):
    book = callers.setup(c)
    before, mind, log, ms = snapshot(book), callers.Mind(c), [('desk', GREETING, None)], []
    messages, text = [{'role': 'system', 'content': brain.system}], GREETING
    while said := mind.reply(text):
        log.append(('caller', said, None))
        messages.append({'role': 'user', 'content': digits(said)})
        text, used, t = await brain.turn(messages, book)
        ms.append(t)
        log.append(('desk', text, [(n, a, str(o)[:80]) for n, a, o in used] or None))
    return (*judge(c, before, book, ' '.join(x[1] for x in log if x[0] == 'desk')), log, ms)


from desk.call import Call
from desk.talk import Reply, State


class _Plain:
    """Stands in for the dialogue: nothing is checked, remembered or corrected."""

    def greeting(self):
        return Reply(GREETING, act='greet')

    def heard(self, state, reply, text):
        return state

    def bye(self):
        return Reply('Goodbye!', end=True, act='bye')


class NaiveCall(Call):
    """Record, transcribe, answer, speak: one after the other, with the same models."""

    def __init__(self, book, naive, *args):
        super().__init__(_Plain(), None, *args)
        self.book, self.naive = book, naive
        self.messages = [{'role': 'system', 'content': naive.system}]

    async def prepare(self, t, live):
        import asyncio
        loop = asyncio.get_running_loop()
        t.said = await loop.run_in_executor(self.pool, self.ears.read, t.audio)
        t.marks['words'] = self.now()
        if not re.search(r'\w', t.said):
            t.marks['empty'] = True
            t.ready.set()
            return
        self.messages.append({'role': 'user', 'content': digits(t.said)})
        text, used, ms = await self.naive.turn(self.messages, self.book)
        t.marks['model'], t.model = self.now(), {'ms': ms, 'tools': len(used)}
        t.action, t.reply = {'do': [(n, a) for n, a, _ in used]}, Reply(text, act='say')
        t.state = State(last=text, reply=t.reply)
        await self.make_sound(t, text)
