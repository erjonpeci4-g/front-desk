# Front Desk

A voice receptionist for small clinics and salons that miss calls while they work. You talk to it in the browser: it books, moves and cancels visits, you can interrupt it, and it runs entirely on one laptop.

The example clinic, Fernhill Dental, is invented, and so are all its patients.

## Results

Tested with 120 calls with sound. **Every caller was simulated:** synthetic voices, sentences we wrote, some with cafe noise or echo. The simple version uses the same models the usual way: record, transcribe, let the model answer, speak.

| | Simple version | Front Desk |
|---|---|---|
| Calls that left the appointment book exactly right | 11 of 120 (9%, range 5 to 14%) | **102 of 120 (85%, range 78 to 91%)** |
| Typical wait before it starts to answer (median) | 2.9 s | **0.92 s** |
| Replies that start within one second | 0% | 58% |
| Stops when the caller interrupts | cannot | 12 of 12, after 0.68 s (median) |

- **What still goes wrong:** 18 calls. Five said "push my appointment", which it did not understand as moving it. In five, a short answer such as "yes" was misheard. `PLAN.md` lists all 18.
- **Slow replies:** 29 of 833 came only after about 7 seconds of silence. They count as slow in the table.
- **False stops:** 4 of 23 "mhm" stopped it, and it stopped for nothing in 31 of 955 replies, mostly in calls with loud echo.
- **Names are the weak spot:** 78% of spoken names were heard right, against 97% or more for dates, times and phone numbers.
- **The simple version is weak partly because its model is so small.** A larger model would do better, but slower. In 7 noisy calls it never answered at all.
- **Two faults in reading dates and times were repaired after the test** ("Tuesday, January 5th" and "9am"). The scores belong to the version before that and were not run again.
- **Not tested:** real callers, and a real microphone with a loudspeaker. The example call is a practice call chosen because it goes right.

## How it works

- **Listening:** a small recogniser follows along while the caller talks. A larger one reads the finished sentence, and listens again, slowed down, when a phone number is missing digits.
- **Answering fast:** work starts on a guess after 0.16 seconds of silence. If the caller goes on, the guess is thrown away. Nothing is saved until the turn is certain.
- **Understanding:** Qwen3-1.7B picks one action from a short list built for that moment, using the caller's own words. It never writes to the appointment book.
- **Booking:** code works out the dates, finds the free times, reads the details back and saves after a yes. The database refuses two visits in one slot.
- **Interruptions:** it gets quieter as soon as somebody talks over it, then decides whether that was a real interruption, an "mhm" or its own echo. When it stops, it remembers only the words the caller heard.
- **Limits it keeps:** it says it is an automated assistant, gives no medical advice, sends emergencies to 911, and takes a message when somebody wants a person.

## Run it

You need Windows and Python 3.11 or newer. The speeds above were measured on an NVIDIA RTX 4050 laptop.

```
python start.py
```

The first start downloads about 2.3 GB. Keep 4 GB free. After that it opens at http://127.0.0.1:8018 and needs no internet. Without a microphone you can type instead, or play the example call.

## Repeat the measurements (from the repository, not the zip)

```
python -m evals.live test full        # calls with sound, needs the language model running
python -m evals.report test full baseline
python -m pytest
```

`PLAN.md` has the decisions and the scoring rules, `SKILLS.md` says what each part changed.

## Credits

- Language model: [Qwen3-1.7B](https://huggingface.co/Qwen/Qwen3-1.7B) by the Qwen team, Apache 2.0, run by [llama.cpp](https://github.com/ggml-org/llama.cpp), MIT.
- Speech recognition: Parakeet TDT 0.6B v2 and Fast Conformer streaming by NVIDIA, CC BY 4.0, converted for [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), Apache 2.0.
- Voice: [Piper](https://github.com/rhasspy/piper), LibriTTS-R medium, trained on [LibriTTS-R](https://www.openslr.org/141/), CC BY 4.0. Pronunciation by espeak-ng, GPL 3.
- Turn taking: [Silero VAD](https://github.com/snakers4/silero-vad), MIT, and [Smart Turn v3.2](https://huggingface.co/pipecat-ai/smart-turn-v3), BSD 2-Clause.
- Cafeteria noise in the tests: [DEMAND](https://zenodo.org/records/1227121), CC BY 4.0.
