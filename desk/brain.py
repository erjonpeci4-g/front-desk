"""Asks the small Qwen model one question per turn: what does the caller want?

The answer is constrained by a grammar built for this very turn:
- only the actions that make sense right now are possible ("yes" needs a question to answer),
- services, staff and topics come from the clinic's own list,
- a day, a time or a name can only be words copied from what the caller just said, so the model can't invent one.
The prompt never grows: the state is written into it, and everything before the state stays cached in the model's memory.
"""
import json, re, time
import httpx

from . import dates
from .calendar import sounds

TOPICS = ['hours', 'price', 'address', 'parking', 'insurance', 'payment', 'bring', 'services', 'staff', 'human', 'unknown']
SYSTEM = """You listen for the front desk of a dental clinic. Read what the caller says and answer with one JSON action.

Actions:
{"do":"book"} wants a new appointment
{"do":"move"} wants to move or reschedule an existing appointment
{"do":"cancel"} wants to cancel an existing appointment
{"do":"set"} gives or corrects a detail: service, day, time, staff or name
{"do":"yes"} agrees, or {"do":"no"} says no, with nothing else
{"do":"pick","which":"first"} chooses one of the offered times
{"do":"ask","topic":"hours"} asks something: hours, price, address, parking, insurance, payment, bring, services, staff, human (are you a robot), unknown
{"do":"medical"} wants advice about symptoms or medicine
{"do":"emergency"} life in danger
{"do":"person"} wants a human, or a message passed on
{"do":"repeat"} did not hear, asks to say it again
{"do":"bye"} is finished, or says goodbye
{"do":"wait"} asks for a moment, or did not finish the sentence
{"do":"say"} anything else

Details to add to book, move, cancel and set, only if the caller said them, in the caller's own words:
"service": check-up, cleaning, filling, extraction, whitening or toothache
"old_day": when the existing appointment is (move and cancel)
"day": the day they want. "time": the time they want
"staff": lewis, novak, hannah or anyone. "name": the caller's name
If the caller corrects themselves, keep only the last version.

Examples:
Caller: "Hi, I'd like to get my teeth cleaned next Tuesday, maybe around two?" -> {"do":"book","service":"cleaning","day":"next Tuesday","time":"around two"}
Caller: "I need to see the dentist, I've had this toothache since Friday." -> {"do":"book","service":"toothache"}
Caller: "I have a checkup on Thursday and I can't make it, could we do Monday morning instead?" -> {"do":"move","service":"check-up","old_day":"Thursday","day":"Monday","time":"morning"}
Caller: "Could you cancel my appointment on the twelfth?" -> {"do":"cancel","old_day":"the twelfth"}
Caller: "Wednesday at ten, no sorry, Thursday at ten." -> {"do":"set","day":"Thursday","time":"at ten"}
Caller: "It's Peter Hall." -> {"do":"set","name":"Peter Hall"}
Caller: "This is Dana Cole, I want to book a filling." -> {"do":"book","service":"filling","name":"Dana Cole"}
Caller: "Three thirty would be better." -> {"do":"set","time":"Three thirty"}
Caller: "None of those. What about Monday morning?" -> {"do":"set","day":"Monday","time":"morning"}
Caller: "Actually make it the afternoon, with Doctor Novak." -> {"do":"set","time":"the afternoon","staff":"novak"}
Caller: "The second one is good." -> {"do":"pick","which":"second"}
Caller: "The earlier time, please." -> {"do":"pick","which":"first"}
Caller: "Yes, please save that one." -> {"do":"yes"}
Caller: "Nope, that's everything." -> {"do":"no"}
Caller: "How much is a cleaning?" -> {"do":"ask","topic":"price","service":"cleaning"}
Caller: "Is your office open on Saturdays?" -> {"do":"ask","topic":"hours"}
Caller: "Am I speaking to a machine?" -> {"do":"ask","topic":"human"}
Caller: "Does my plan cover this?" -> {"do":"ask","topic":"insurance"}
Caller: "Should I take ibuprofen for this?" -> {"do":"medical"}
Caller: "Can I just talk to someone?" -> {"do":"person"}
Caller: "Sorry, what was that?" -> {"do":"repeat"}
Caller: "Okay, go on." -> {"do":"repeat"}
Caller: "Hold on, let me check my calendar." -> {"do":"wait"}"""

SERVICES, STAFF = ['check-up', 'cleaning', 'filling', 'extraction', 'whitening', 'toothache'], ['lewis', 'novak', 'hannah', 'anyone']
NOT_A_NAME = set("""i i'm i'd i've i'll my me it it's its is this that that's the a an and or for to of on at in name names under appointment booking book please yes yeah no hi hello hey thanks
thank you your we need want would like can could cleaning checkup check-up filling whitening extraction tooth toothache doctor dr with actually sorry um uh okay ok so just not should be""".split())

NAME_CUE = re.compile(r"\b(name|names|this is|it's|it is|i'm|i am|under|speaking|here|for [A-Z])\b")
PLAIN = {'yes': r"(yes|yeah|yep|yup|sure|okay|ok|correct|right|perfect|exactly|that's (right|correct|fine|good|great|perfect)|sounds good|please( do)?|go ahead|book it|yes it is|it is)",
         'no': r"(no|nope|nah|no thanks|no thank you|that's (all|it|everything)|nothing else)"}
PLAIN = {k: re.compile(rf"^(?:{v}[,. !]*)+(?:thanks|thank you|please)?[,. !]*$", re.I) for k, v in PLAIN.items()}
BYE = re.compile(r"^((okay|ok|great|thanks|thank you( so much| very much)?|good)[,. !]*)*(bye|goodbye|bye bye|have a (good|nice) (day|one))[,. !]*$", re.I)


BACKCHANNEL = re.compile(r"^(?:(?:m+[ -]?h+m+|mm+|hm+|uh[ -]?huh|mhm|aha|ah|oh|okay|ok|right|yeah|yep|yes|sure|i see|got it|alright|all right|great|good|cool)[,. !]*)+$", re.I)
PICK = re.compile(r"^(?:(?:um|uh|okay|ok|yes|yeah|oh|let's|i'll|we'll|do|take|have|say|go|with|then|maybe|i think)[, ]*)*(?:the )?(first|second|earlier|later|last|former|latter)(?: one| time| option| slot)?"
                  r"(?:[, ]*(?:please|then|thanks|thank you|is|works|would be|sounds|be|good|fine|great|perfect|for me|better|best))*[.?! ]*$", re.I)


REPEAT = re.compile(r"\b(repeat|again|pardon|excuse me|once more|come again|say that|slower|slowly|what was that|what did you|(didn't|did not|couldn't|can't) (quite )?(catch|hear|get|understand))\b|^(sorry|what|huh)[?. ]*$", re.I)
SPOKEN = ['filling', 'cleaning', 'whitening', 'extraction', 'tooth pulled', 'tooth out', 'toothache', 'check-up']


MOVES = re.compile(r"\b(?:push|shift|postpone|delay|bump)(?: back| out)? ((?:my|our|the|an|this|that) (?:[a-z-]+ )?(?:appointment|visit|booking|check-?up|cleaning|filling|extraction|whitening))\b", re.I)


def mend(said):
    """Speech recognition writes "a feeling" for "a filling" and "a toothbold" for "a tooth pulled". When the caller asks for "a ..." that only
    sounds like something the clinic does, it is that. A sentence that already names a service is left alone."""
    said = re.sub(r'\b(?:warning|mourning)\b', 'morning', said, flags=re.I)  # nobody books a warning
    said = MOVES.sub(r'move \1', said)
    if any(re.search(rf"\b{x}\b", said, re.I) for x in SPOKEN):
        return said
    def fix(m):
        for n in (2, 1):
            words = m[2].split()[:n]
            for x in SPOKEN:
                if len(words) != n:
                    continue
                k = sounds(''.join(words))  # the last sound is the one that gets lost: "tooth pole"
                if len(k) > 3 and k == sounds(x) or n == 2 == len(x.split()) and len(k) > 2 and k == sounds(x)[:-1]:
                    return f"{m[1]} {x}{m[2][len(' '.join(words)):]}"
        return m[0]
    return re.sub(r"\b(an?|my|some) ([a-z'-]+(?: [a-z'-]+)?)", fix, said, count=0, flags=re.I)


TYPING = re.compile(r"\b(typ(?:e|ing)|text(?:ing)?|writ(?:e|ing)|sms|whats ?app|chat|e-?mail)\b", re.I)
ABOUT_ME = re.compile(r"\b(number|phone|name|digits)\b", re.I)
WHY = re.compile(r"\bwhy\b|\bwhat (?:do you need|for|is it for)\b|\bhow come\b|\bkeep (?:asking|repeating)\b", re.I)
REFUSE = re.compile(r"\b(?:don't|do not|won't|will not|rather not|not going to|not comfortable|prefer not)\b.*\b(?:number|phone|give|share|say|tell)\b|\bno (?:phone|number)\b", re.I)
GREETS = re.compile(r"^(?:(?:hello|hi|hey|anyone there|are you there|can you hear me|you there)[,.!? ]*)+$", re.I)


CORRECTS = re.compile(r"\b(?:no wait(?:,? sorry)?|no,? sorry|wait,? sorry|actually|i mean|make that|scratch that|or rather)\b[, ]*", re.I)


def corrected(said):
    """The part after "no wait, sorry", when it names a day or a time: that is the one they want."""
    after = CORRECTS.split(said)[-1]
    return after if after != said and any(dates.spot(after)) else said


def shortcut(said, state):
    """Turns that need no model: a bare yes or no, a goodbye, or the digits we asked for."""
    if PLAIN['yes'].match(said) and state.waiting in ('confirm', 'offer', 'more', 'book_visit'):
        return {'do': 'yes'}
    asked, n = state.waiting in ('phone', 'name'), len(dates.digits(said))
    if TYPING.search(said) and (asked or ABOUT_ME.search(said)) and n < 4 and not re.search(r'\b(remind|reminder|confirmation)', said, re.I):
        return {'do': 'type'}  # "can I leave my number as a text?"
    if state.waiting == 'phone' and n < 4 and WHY.search(said):
        return {'do': 'why'}
    if state.waiting == 'phone' and n < 4 and REFUSE.search(said):
        return {'do': 'refuse'}
    if GREETS.match(said.strip()):
        return {'do': 'hello'}
    if state.waiting == 'phone' and PLAIN['no'].match(said):
        return {'do': 'no'}
    end = re.split(r'(?<=[.?!])\s+', said.strip())
    if state.waiting == 'confirm' and len(end) == 2 and PLAIN['yes'].match(end[1]) and not any(dates.spot(end[0])) and not re.search(r"\b(no|not|wait|but|change|cancel)\b", end[0], re.I):
        return {'do': 'yes'}  # "... it? Yes."
    if PLAIN['no'].match(said) and state.waiting in ('confirm', 'offer', 'more', 'book_visit', 'which'):
        return {'do': 'no'}
    if BACKCHANNEL.match(said) and state.waiting not in ('confirm', 'offer', 'more', 'book_visit'):
        return {'do': 'wait'}  # "mhm" is not an answer to "what name is it for?"
    if len(state.offered) == 2 and (m := PICK.match(said.strip())):
        return {'do': 'pick', 'which': 'first' if m[1].lower() in ('first', 'earlier', 'former') else 'second'}
    if BYE.match(said.strip()):
        return {'do': 'bye'}
    if state.waiting == 'phone' and len(dates.phone(said)) >= 3 and not re.search(r'\b(no|wait|actually|name)\b', said, re.I):
        return {'do': 'set'}


SERVICE_CUES = {'check-up': r"check|exam|look|routine|regular|normal|yearly|annual|inspect", 'cleaning': r"clean|hygien|polish|scale|tartar|plaque", 'filling': r"fill|cavity|cavities|hole|decay",
                'extraction': r"extract|pull|remov|\bout\b|wisdom", 'whitening': r"whit|bleach|bright|stain",
                'toothache': r"ache|aching|hurt|pain|sore|sensitive|swollen|swelling|throb|kill|broke|chip|crack|bleed|crown|cap\b|emergency"}


def supported(a, said):
    """A service counts only when something in the sentence points to it. Otherwise the model guessed, and we ask."""
    if a.get('service') in SERVICE_CUES and not re.search(SERVICE_CUES[a['service']], said, re.I):
        a = {k: v for k, v in a.items() if k != 'service'}
    return a


def staff_in(said):
    """Members of staff the sentence could be naming, however the speech model spelled them."""
    words = re.findall(r"[a-z]+", said.lower())
    out = [k for k in STAFF[:3] if any(len(w) > 3 and (sounds(w) == sounds(k) or w.startswith(k[:4])) for w in words)]
    out += ['hannah'] if 'hygienist' in words and 'hannah' not in out else []
    return out + (['anyone'] if re.search(r"\b(any(one|body)|whoever|either|don't mind|doesn't matter|no preference)\b", said, re.I) else [])


def grammar(said, state):
    q = lambda s: json.dumps(s, ensure_ascii=False)
    lit = q  # a GBNF literal is quoted and escaped the same way
    one = lambda xs: '(' + ' | '.join(lit(x) for x in xs) + ')'
    opt = lambda key, value: f'({lit(chr(44) + q(key) + ":")} {lit(chr(34))} {value} {lit(chr(34))})?' if value else ''
    days, times = dates.spot(corrected(said))
    busy = {w.lower() for phrase in days + times for w in phrase.split()} | NOT_A_NAME
    words = [w for w in re.findall(r"[^\W\d][\w'-]*", said.replace('’', "'"))][:60]
    named = [i for i, w in enumerate(words) if w.lower() not in busy] if state.waiting == 'name' or NAME_CUE.search(said) else []
    acts = ['ask', 'medical', 'emergency', 'person', 'bye', 'wait', 'say', 'book', 'move', 'cancel', 'set']
    if REPEAT.search(said):  # only when they ask for it, or a sentence we did not understand would go round in circles
        acts += ['repeat']
    if state.waiting:
        acts += ['yes', 'no']
    if state.offered or state.waiting == 'which':
        acts += ['pick']
    svc, stf, day, clock = opt('service', one(SERVICES)), opt('staff', one(staff) if (staff := staff_in(said)) else ''), opt('day', one(days) if days else ''), opt('time', one(times) if times else '')
    old, name = opt('old_day', one(days) if days else ''), opt('name', 'name' if named else '')
    args = {'book': f'{svc} {day} {clock} {stf} {name}', 'set': f'{svc} {day} {clock} {stf} {name}', 'move': f'{svc} {old} {day} {clock} {stf} {name}', 'cancel': f'{svc} {old} {name}',
            'pick': lit(',"which":"') + one(['first', 'second', 'last', 'any']) + lit('"'),
            'ask': '(' + lit(',"topic":"') + one([t for t in TOPICS if t != 'price']) + lit('"') + ' | ' + lit(',"topic":"price"') + ' ' + svc + ')'}
    rules = ['root ::= ' + ' | '.join(f"{lit('{' + q('do') + ':' + q(a))} {args.get(a, '')} {lit('}')}" for a in acts)]
    if named:  # a name: up to three of the caller's own words in a row
        rules.append('name ::= ' + ' | '.join(f'a{i}' for i in named))
        for i in named:
            for level, nxt in (('a', 'b'), ('b', 'c'), ('c', '')):
                rules.append(f'{level}{i} ::= {lit(words[i])}' + (f' ({lit(" ")} {nxt}{i + 1})?' if nxt and i + 1 in named else ''))
    return '\n'.join(rules)


def situation(state):
    """The state in a few words, with only what the caller really heard."""
    known = [f'{k}: {v}' for k, v in (('service', state.service), ('day', state.day_said), ('name', state.name)) if v]
    task = {None: 'nothing yet', 'book': 'booking a new appointment', 'move': 'moving an appointment', 'cancel': 'cancelling an appointment', 'person': 'taking a message'}[state.task]
    return f'Under way: {task}{" (" + ", ".join(known) + ")" if known else ""}\nReceptionist: "{state.last}"'


def prompt(said, state, system=SYSTEM):
    return (f'<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{situation(state)}\nCaller: "{said}"<|im_end|>\n'
            '<|im_start|>assistant\n<think>\n\n</think>\n\n')


class Brain:
    def __init__(self, url='http://127.0.0.1:8031', constrained=True):
        self.http = httpx.AsyncClient(base_url=url, timeout=30, limits=httpx.Limits(max_keepalive_connections=4))
        self.constrained = constrained

    async def warm(self):
        from .talk import State
        await self.http.post('/completion', json=dict(prompt=prompt('hello', State()), n_predict=1, temperature=0, cache_prompt=True))

    async def decide(self, said, state, shortcuts=True):
        """-> (action, timings). Cancelling this task closes the connection, which stops the model."""
        t, said = time.perf_counter(), mend(dates.one_date(said))
        if shortcuts and (a := shortcut(said, state)):
            return a, {'ms': 0, 'tokens': 0, 'shortcut': True}
        body = dict(prompt=prompt(said, state), n_predict=90, temperature=0, cache_prompt=True, stop=['<|im_end|>'])
        if self.constrained:
            body['grammar'] = grammar(said, state)
        r = await self.http.post('/completion', json=body)
        r.raise_for_status()
        r = r.json()
        try:
            a = json.loads(r['content'])
            assert isinstance(a, dict)
        except (ValueError, AssertionError):
            a = {'do': 'say', 'broken': r['content']}
        if self.constrained:
            a = supported(a, said)
        return a, {'ms': (time.perf_counter() - t) * 1000, 'tokens': r.get('tokens_predicted', 0), 'read': r.get('timings', {}).get('prompt_n', 0), 'shortcut': False}
