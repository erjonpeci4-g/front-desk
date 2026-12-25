"""The four speech models, all small enough to run on the processor so the graphics card is left to the language model.

Vad      is someone speaking right now? (Silero v5)
Ears     words while they are being said, plus a second, more careful pass over the finished sentence
TurnEnd  did they finish, or only pause? Listens to the sound of the voice, not the words (Smart Turn v3)
Voice    text to speech in short pieces, remembering which words each piece holds
"""
import re, threading
from collections import OrderedDict
from pathlib import Path

import numpy as np
import onnxruntime as ort

from . import dates

MODELS = Path(__file__).resolve().parent.parent / 'models'
RATE = 16000


def session(path, threads=1):
    so = ort.SessionOptions()
    so.intra_op_num_threads, so.inter_op_num_threads = threads, 1
    return ort.InferenceSession(str(path), so, providers=['CPUExecutionProvider'])


class Vad:
    """One per call: it remembers the sound so far. Feed it 512 samples (32 ms) at a time."""
    shared = None
    SIZE = 512

    def __init__(self):
        Vad.shared = Vad.shared or session(MODELS / 'silero_vad_v5.onnx')
        self.reset()

    def reset(self):
        self.state, self.context = np.zeros((2, 1, 128), np.float32), np.zeros((1, 64), np.float32)

    def __call__(self, x):
        x = np.concatenate([self.context, x[None].astype(np.float32)], 1)
        p, self.state = self.shared.run(None, {'input': x, 'state': self.state, 'sr': np.array(RATE, np.int64)})
        self.context = x[:, -64:]
        return float(p[0, 0])


class Loudness:
    """Tells the caller from people talking behind them, which a voice detector alone calls speech. It learns how loud the room is and
    how loud this caller is, and puts the line between the two. Feed it every 32 ms block; it says how far the sound is above the line, in dB."""
    SHARE = .3  # of 0.3, 0.45 and 0.6, the one that cut practice sentences short least

    def __init__(self):
        self.recent, self.room, self.caller = [], [], None

    def __call__(self, x, talking, learn=True):
        self.recent = (self.recent + [float(np.mean(x ** 2))])[-4:]
        db = 10 * np.log10(np.mean(self.recent) + 1e-9)
        if learn or not self.room:
            self.room = (self.room + [db])[-300:]                 # about ten seconds
        room = float(np.percentile(self.room, 25)) + 2
        if talking:
            self.caller = max(db, self.caller - .02) if self.caller else db
        line = room + self.SHARE * max(0., (self.caller or room + 10) - room)
        return db - line


def mel_filters(n=80, fft=400):
    """The 80 mel bands Whisper uses (Slaney's scale), written out so no big library is needed."""
    to_hz = lambda m: np.where(m < 15, 200 / 3 * m, 1000 * np.exp(np.log(6.4) / 27 * (m - 15)))
    to_mel = lambda f: f * 3 / 200 if f < 1000 else 15 + np.log(f / 1000) * 27 / np.log(6.4)
    edges = to_hz(np.linspace(0, to_mel(RATE / 2), n + 2))
    freqs = np.linspace(0, RATE / 2, fft // 2 + 1)
    up, down = (freqs - edges[:-2, None]) / np.diff(edges)[:-1, None], (edges[2:, None] - freqs) / np.diff(edges)[1:, None]
    return (np.maximum(0, np.minimum(up, down)) * (2 / (edges[2:] - edges[:-2]))[:, None]).astype(np.float32)


class TurnEnd:
    """How likely it is that the speaker is finished, 0 to 1."""
    SECONDS = 8

    def __init__(self):
        self.model = session(MODELS / 'smart-turn-v3.2-cpu.onnx', 2)
        self.mel, self.window = mel_filters(), np.hanning(401)[:-1].astype(np.float32)

    def features(self, x):
        n = self.SECONDS * RATE
        x = x[-n:].astype(np.float32)
        x = np.pad(x, (n - len(x), 0))
        x = (x - x.mean()) / np.sqrt(x.var() + 1e-7)
        x = np.pad(x, 200, mode='reflect')
        frames = np.lib.stride_tricks.sliding_window_view(x, 400)[::160][:-1]
        power = np.abs(np.fft.rfft(frames * self.window, axis=1)) ** 2
        logs = np.log10(np.maximum(self.mel @ power.T, 1e-10))
        return ((np.maximum(logs, logs.max() - 8) + 4) / 4).astype(np.float32)[None]

    def __call__(self, x):
        return float(self.model.run(None, {'input_features': self.features(x)})[0].reshape(-1)[0])


class Ears:
    def __init__(self, threads=3, careful=True):
        import sherpa_onnx as so
        d, e = MODELS / 'live-80ms', MODELS / 'parakeet-v2'
        self.live = so.OnlineRecognizer.from_transducer(tokens=str(d / 'tokens.txt'), encoder=str(d / 'encoder.int8.onnx'), decoder=str(d / 'decoder.int8.onnx'),
                                                        joiner=str(d / 'joiner.int8.onnx'), num_threads=threads, decoding_method='greedy_search', provider='cpu')
        self.careful = so.OfflineRecognizer.from_transducer(tokens=str(e / 'tokens.txt'), encoder=str(e / 'encoder.int8.onnx'), decoder=str(e / 'decoder.int8.onnx'),
                                                            joiner=str(e / 'joiner.int8.onnx'), num_threads=threads + 1, model_type='nemo_transducer') if careful else None
        self.lock = threading.Lock()

    def stream(self):
        return self.live.create_stream()

    def feed(self, stream, x):
        """Add sound, return the words so far."""
        stream.accept_waveform(RATE, x)
        while self.live.is_ready(stream):
            self.live.decode_stream(stream)
        return tidy(self.live.get_result(stream))

    def read(self, x, slower=1.):
        """The careful pass over a whole sentence. Slowed down it hears repeated digits better."""
        if slower != 1:
            x = np.interp(np.arange(0, len(x), 1 / slower), np.arange(len(x)), x).astype(np.float32)
        s = self.careful.create_stream()
        s.accept_waveform(RATE, np.concatenate([np.zeros(1600, np.float32), x, np.zeros(4800, np.float32)]))
        with self.lock:
            self.careful.decode_stream(s)
        return tidy(s.result.text)


def tidy(text):
    return re.sub(r'\s+', ' ', text if isinstance(text, str) else text.text).strip()


ONES = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
TENS = 'zero ten twenty thirty forty fifty sixty seventy eighty ninety'.split()
NTHS = {**{v: k for k, v in dates.ORDINALS.items()}, 30: 'thirtieth'}


def number(n):
    return ONES[n] if n < 20 else TENS[n // 10] + (' ' + ONES[n % 10] if n % 10 else '') if n < 100 else ONES[n // 100] + ' hundred' + (' ' + number(n % 100) if n % 100 else '')


def spoken(text):
    """Written text as it should be said: 2:30 PM, 21st, 202-555-0142."""
    group = lambda g: ' '.join('oh' if c == '0' else ONES[int(c)] for c in g)
    text = re.sub(r'(\+?)\b(\d+(?:-\d+)+)\b', lambda m: ('plus ' if m[1] else '') + ', '.join(group(g) for g in m[2].split('-')), text)
    text = re.sub(r'\b(?:\d ){2}\d\b', lambda m: group(m[0].replace(' ', '')), text)
    text = re.sub(r'\b(\d{1,2}):(\d\d)\b', lambda m: number(int(m[1])) + ' ' + ('oh ' if m[2][0] == '0' else '') + number(int(m[2])), text)
    text = re.sub(r'\b(\d{1,2})(st|nd|rd|th)\b', lambda m: NTHS.get(int(m[1])) or TENS[int(m[1]) // 10] + ' ' + NTHS[int(m[1]) % 10], text)
    text = re.sub(r'\b\d{1,3}\b', lambda m: number(int(m[0])), text)
    return re.sub(r'\bAM\b', 'A M', re.sub(r'\bPM\b', 'P M', text))


def pieces(text):
    """Cut a reply where a speaker would breathe, so the first piece can be spoken while the rest is still being made."""
    out = []
    for sentence in re.findall(r'[^.!?]+[.!?]*\s*', text):
        rest = sentence
        while len(rest) > 60 and (m := re.compile(r',\s').search(rest, 11 if not out else 20)):
            out.append(rest[:m.end()])
            rest = rest[m.end():]
        out.append(rest)
    joined = []
    for p in out:  # nothing shorter than a couple of words on its own, except at the start
        if joined and len(p) < 12 and len(joined) > 1:
            joined[-1] += p
        elif p.strip():
            joined.append(p)
    return joined


class Voice:
    """`say(text)` -> 24 kHz sound as int16. Sentences that come back often are kept."""

    def __init__(self, engine='supertonic', voice=None, speed=None, threads=4, keep=400):
        import sherpa_onnx as so
        own = engine == 'supertonic'
        self.voice, self.speed = (0 if own else 27) if voice is None else voice, speed or (1.05 if own else 1.)
        self.kept, self.keep, self.lock = OrderedDict(), keep, threading.Lock()
        self.steps, self.gain = (5, 1.7) if own else (None, 1.)  # fewer steps are faster but start to swallow words
        if own:
            d = MODELS / 'supertonic-3'
            conf = dict(supertonic=so.OfflineTtsSupertonicModelConfig(tts_json=str(d / 'tts.json'), unicode_indexer=str(d / 'unicode_indexer.bin'), voice_style=str(d / 'voice.bin'),
                                                                      **{k: str(d / f'{k}.int8.onnx') for k in ('duration_predictor', 'text_encoder', 'vector_estimator', 'vocoder')}))
        elif engine == 'kokoro':
            d = MODELS / 'kokoro'
            model = d / 'model.onnx' if (d / 'model.onnx').exists() else d / 'model.int8.onnx'
            conf = dict(kokoro=so.OfflineTtsKokoroModelConfig(model=str(model), voices=str(d / 'voices.bin'), tokens=str(d / 'tokens.txt'),
                                                              data_dir=str(d / 'espeak-ng-data'), lexicon=str(d / 'lexicon-us-en.txt')))
        else:
            d = MODELS / 'piper-libritts'
            conf = dict(vits=so.OfflineTtsVitsModelConfig(model=str(next(d.glob('*.onnx'))), tokens=str(d / 'tokens.txt'), data_dir=str(d / 'espeak-ng-data')))
        self.tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(**conf, num_threads=threads)))
        self.rate = 24000  # what the page plays, whatever the voice makes

    def known(self, text):
        return text.strip() in self.kept

    def make(self, text, voice, speed, steps):
        if not self.steps:
            return self.tts.generate(text, sid=voice, speed=speed)
        from sherpa_onnx import GenerationConfig
        g = GenerationConfig()
        g.sid, g.speed, g.num_steps, g.extra = voice, speed, steps or self.steps, {'lang': 'en'}
        return self.tts.generate(text, g)

    def say(self, text, voice=None, speed=None, steps=None):
        text = text.strip()
        plain = voice is None and speed is None
        if plain and text in self.kept:
            self.kept.move_to_end(text)
            return self.kept[text]
        with self.lock:
            g = self.make(spoken(text), self.voice if voice is None else voice, speed or self.speed, steps)
        x = np.asarray(g.samples, np.float32) * self.gain
        if g.sample_rate != self.rate and len(x):
            n = int(len(x) * self.rate / g.sample_rate)
            x = np.fft.irfft(np.fft.rfft(x), n).astype(np.float32) * (n / len(x))
        loud = np.flatnonzero(np.abs(x) > .01)
        if len(loud):  # the model pads with silence, which would only add delay
            x = x[max(0, loud[0] - 240): loud[-1] + int(self.rate * .12)]
        x = (np.clip(x, -1, 1) * 32767).astype(np.int16)
        if plain:
            self.kept[text] = x
            while len(self.kept) > self.keep:
                self.kept.popitem(last=False)
        return x
