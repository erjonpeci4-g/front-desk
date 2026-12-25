"""The Front Desk app: one page, one call at a time over a WebSocket, everything on this computer.

python app.py          http://127.0.0.1:8018   (start.py does this for you)
python app.py --cpu    without a graphics card: it works, but answers slowly
"""
import asyncio, json, random, sys
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

from desk import dates
from desk.brain import Brain
from desk.calendar import CLINIC, Book, Taken, day_view
from desk.call import Call, Settings, warm_up
from desk.power import full_speed
from desk.talk import Desk
from desk.llm import start as start_model

HERE = Path(__file__).resolve().parent
PORT, LLM_PORT = 8018, 8033
kit, state = {}, {'ready': False, 'step': 'Starting'}


def fill(book):
    """Invented patients, so the book looks like a normal week. Runs once, and tops up as days pass."""
    first, last = 'Aaron Beth Colin Donna Erik Fiona Glen Heidi Ivan Jill Karl Lisa Mona Neil Opal Paul Rita Stan Tina Vera'.split(), 'Abbott Burke Chan Doyle Ellis Frost Grant Hale Irwin Judd Knox Lamb Moss Nash Orr Pike Rowe Shaw Tate Voss'.split()
    now = datetime.now()
    until = max([r['start'][:10] for r in book.rows("select start from appointments where source = 'seed'")], default=str(now.date() - timedelta(1)))
    for i in range(0, 35):
        d = now.date() + timedelta(i)
        if str(d) <= until:
            continue
        r = random.Random(str(d))
        for service in CLINIC['services']:
            for at, staff in book.free(service, [d]):
                if r.random() < .05:
                    try:
                        book.add(f'{r.choice(first)} {r.choice(last)}', f'303555{r.randrange(10000):04d}', service, staff, at, 'seed')
                    except Taken:
                        pass


def load():
    full_speed()
    from desk.speech import Ears, TurnEnd, Voice
    model = next((HERE / 'models').glob('Qwen*.gguf'), None)
    if not model:
        raise RuntimeError('models missing')
    state['step'] = 'Loading the language model'
    kit['llm'] = start_model(model, port=LLM_PORT, slots=2, extra=('--device', 'none') if '--cpu' in sys.argv else ())
    kit['brain'] = Brain(f'http://127.0.0.1:{LLM_PORT}')
    state['step'] = 'Loading the speech models'
    kit['ears'], kit['turn'], kit['voice'] = Ears(), TurnEnd(), Voice()
    state['step'] = 'Warming up the voice'
    kit['turn'](np.zeros(16000, np.float32))
    kit['ears'].read(np.zeros(16000, np.float32))
    warm_up(kit['voice'], Desk(kit['book'], datetime.now), HERE / 'data/voice.npz')


@asynccontextmanager
async def life(app):
    (HERE / 'data').mkdir(exist_ok=True)
    kit['book'] = Book(HERE / 'data/frontdesk.db')
    fill(kit['book'])

    async def get_ready():
        try:
            await asyncio.get_running_loop().run_in_executor(None, load)
            await kit['brain'].warm()
            state.update(ready=True, step='')
        except (Exception, SystemExit) as e:
            state['step'] = 'Could not start. Close this and run start.py again.'
            print('Could not start:', repr(e), file=sys.stderr)
    task = asyncio.create_task(get_ready())
    yield
    task.cancel()
    if 'llm' in kit:
        kit['llm'].kill()

app = FastAPI(lifespan=life)


@app.get('/')
def page():
    return FileResponse(HERE / 'app/page.html', headers={'Cache-Control': 'no-store'})


@app.get('/example/{name}')
def example(name: str):
    path = HERE / 'app/example' / Path(name).name
    return FileResponse(path) if path.exists() else JSONResponse({}, 404)


def first_open(book, now):
    """The day the page opens on: today, or the next day the clinic is open when today is closed or over."""
    for i in range(14):
        d = now.date() + timedelta(i)
        hours = day_view(book, d)['open']
        if hours and (i or now.hour * 60 + now.minute < hours[1]):
            return d
    return now.date()


def tip(book, now):
    """A sentence to try that really works: a day within the week with that time free."""
    for clock, words in ((14, 30), 'two thirty'), ((10, 0), 'ten in the morning'), ((9, 0), 'nine in the morning'):
        for i in range(1, 7):
            d = now.date() + timedelta(i)
            if any((at.hour, at.minute) == clock for at, _ in book.free('cleaning', [d])):
                return f"I’d like a cleaning on {d:%A} at {words}."
    return 'I’d like a cleaning next week.'


@app.get('/api/state')
def get_state():
    now = datetime.now()
    return {**state, 'clinic': CLINIC['name'], 'example': (HERE / 'app/example/call.json').exists(), 'today': str(first_open(kit['book'], now)), 'tip': tip(kit['book'], now),
            'staff': {k: v['say'].replace('Doctor', 'Dr') for k, v in CLINIC['staff'].items()}}


@app.get('/api/day/{day}')
def get_day(day: str):
    return day_view(kit['book'], date.fromisoformat(day))


@app.post('/api/clear')
def clear():
    """Take out everything that was booked by calling, and any messages left. The invented patients stay."""
    b = kit['book']
    for r in b.rows("select id from appointments where source = 'call' and state = 'booked'"):
        b.cancel(r['id'])
    with b.lock:
        b.db.execute('delete from messages')
    return {}


@app.get('/api/messages')
def messages():
    return kit['book'].rows('select * from messages order by id desc limit 5')


async def wake():
    """After a long quiet time Windows moves the models out of memory. Use each once while the greeting plays, so the caller does not wait for it."""
    run, quiet = asyncio.get_running_loop().run_in_executor, np.zeros(16000, np.float32)
    try:
        await asyncio.gather(kit['brain'].warm(), run(None, kit['ears'].read, quiet), run(None, kit['turn'], quiet), run(None, lambda: kit['ears'].feed(kit['ears'].stream(), quiet)))
    except Exception as e:
        print('waking up:', repr(e), file=sys.stderr)


def keep_times(c):
    """Where the time went in every answer of the last calls, without what was said. It stays on this computer, in data/times.log."""
    rows = [' '.join(f'{k}={m[k] - t["ended"]:.2f}' for k in ('pause', 'words', 'model', 'decided', 'voice', 'first_sound') if k in m) for t in c.log if (m := t.get('marks')) and t.get('ended')]
    path = HERE / 'data/times.log'
    old = path.read_text(encoding='utf-8').splitlines()[-400:] if path.exists() else []
    path.write_text('\n'.join(old + [f'{datetime.now():%Y-%m-%d %H:%M} {r}' for r in rows] + [f'{datetime.now():%Y-%m-%d %H:%M} error {e!r}' for e in c.errors]) + '\n', encoding='utf-8')


@app.websocket('/call')
async def call(ws: WebSocket):
    if ws.headers.get('origin', '').split('//')[-1] not in (f'127.0.0.1:{PORT}', f'localhost:{PORT}'):
        return await ws.close(1008)  # another website must not be able to use this
    await ws.accept()
    if not state['ready'] or state.get('busy'):
        await ws.send_json({'kind': 'busy'})
        return await ws.close()
    state['busy'], out = True, asyncio.Queue()

    def send(kind, *a):
        out.put_nowait(('bytes', a[1].tobytes()) if kind == 'audio' else ('json', a[0]))
    desk = Desk(kit['book'], datetime.now)
    c = Call(desk, kit['brain'], kit['ears'], kit['turn'], kit['voice'], send, Settings())

    async def sender():
        fresh = False
        while True:
            kind, x = await out.get()
            if kind == 'bytes':
                await ws.send_bytes(x)
                t = c.playing and c.playing['turn']
                if fresh and t and len(t.audio) and t.marks.get('first_sound'):  # from the end of their last word to our first sound
                    await ws.send_json({'kind': 'took', 'seconds': t.marks['first_sound'] - t.ended})
                fresh = False
            else:
                if x['kind'] == 'reply' and c.playing:
                    t = c.playing['turn']
                    x['ended'] = bool(t.marks.get('decided'))
                await ws.send_json(x)
                fresh = fresh or x['kind'] == 'reply'
                if x['kind'] in ('reply', 'book'):  # turn the book to the day we are talking about
                    offer = c.playing['turn'].reply.offer if c.playing else []
                    if slot := c.state.slot or offer and offer[0]:
                        await ws.send_json({'kind': 'day', 'day': str(slot[0].date())})
    task, awake = asyncio.create_task(sender()), asyncio.create_task(wake())
    try:
        await c.start()
        while True:
            m = await ws.receive()
            if m['type'] == 'websocket.disconnect':
                break
            if m.get('bytes'):
                await c.hear(np.frombuffer(m['bytes'], np.int16).astype(np.float32) / 32768)
            elif m.get('text'):
                m = json.loads(m['text'])
                if 'played' in m:
                    c.played(int(m['played']))
                elif m.get('typing'):
                    c.typing()
                elif m.get('typed', '').strip():
                    await c.typed(m['typed'].strip()[:300])
                elif m.get('hangup'):
                    break
    except WebSocketDisconnect:
        pass
    finally:
        keep_times(c)
        c.close()
        task.cancel()
        awake.cancel()
        state['busy'] = False
        try:
            await ws.close()
        except RuntimeError:
            pass

if __name__ == '__main__':
    uvicorn.run(app, host='127.0.0.1', port=PORT, log_level='warning')
