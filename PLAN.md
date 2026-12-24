# Front Desk: plan, decisions and results

**Niche:** small clinics and salons that miss calls while they work.
**Goal:** a voice receptionist in the browser that books, moves and cancels visits in normal conversation, can be interrupted, and starts to reply in under about a second. English, everything on one laptop, no phone number, nothing paid.

## Steps

1. Appointment book, dates and dialogue in code, with tests
2. Simulated callers: 60 for practice, 120 kept apart for the final score
3. Baseline: record, transcribe, answer, speak, with the same models
4. The live pipeline, tuned on the practice callers only
5. Final score once on the 120, then each part switched off in turn
6. App, installer, handoff

## Decisions

| Decision | Why |
|---|---|
| The model never writes to the book and never says a date. It picks one action from a grammar built for that turn, with day, time and name copied from the caller's words | A 1.7B model is good at "what do they want" and poor at calendars. Code turns "next Thursday" into a date, finds free times, and refuses double bookings with a primary key in SQLite |
| Replies are sentences from code, not from the model | They can be checked, they never invent a price or a free slot, and frequent ones can be kept ready as sound |
| Qwen3-1.7B at 4 bits through llama.cpp (Vulkan) | About 230 ms a turn with the prompt kept in memory, 1.4 GB, runs on any graphics card |
| Speech recognition, turn detection and voice on the processor | They are fast enough there, and the graphics card is left to the language model |
| Two recognisers: a small streaming one while they talk, a careful one over the finished sentence | The first drives live words and interruptions, the second gets names and numbers right |
| First streaming model tried (Nemotron 0.6B, 160 ms steps) was dropped | 160 to 216 ms of work for every 160 ms of sound on this processor. The 80 ms Fast Conformer needs less than a tenth of the time |
| Piper LJSpeech (high) tried for the receptionist and dropped | Public domain, but as slow as Kokoro on this processor and less clear |
| Kroko streaming model not used | Licence unclear ("other") |
| WebSocket, not WebRTC | Browser and server are on the same computer, so there is no network loss to recover from. The browser's own echo cancellation is still used |
| Work starts on a guess after 160 ms of silence, nothing is saved until the turn is certain | This is where most of the delay goes away. If they go on talking the guess is thrown away |
| A sentence that ends in "to", "my", "the" is not finished | The turn detector misses some of these: the synthetic voices let their tone fall at a cut |
| Emergencies are caught by words in code as well as by the model | It must not depend on a small model |
| Name and phone must both match before anything is said about a booking | Otherwise anyone could ask who has an appointment |

## Models and data

| What | Source | Size | Licence |
|---|---|---|---|
| Qwen3-1.7B Q4_K_M | Ollama public registry, `qwen3:1.7b`, checksum in `start.py` | 1.4 GB | Apache 2.0 |
| llama.cpp b13602, Vulkan | GitHub `ggml-org/llama.cpp` | 29 MB | MIT |
| Fast Conformer streaming, 80 ms | `csukuangfj/sherpa-onnx-nemo-streaming-fast-conformer-transducer-en-80ms-int8` (from NVIDIA) | 131 MB | CC BY 4.0 |
| Parakeet TDT 0.6B v2 int8 | `csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8` (from NVIDIA) | 661 MB | CC BY 4.0 |
| Silero VAD v5 | GitHub `k2-fsa/sherpa-onnx` | 2 MB | MIT |
| Smart Turn v3.2 | `pipecat-ai/smart-turn-v3` | 8 MB | BSD 2-Clause |
| Kokoro-82M, compared and not shipped | `csukuangfj/kokoro-multi-lang-v1_0` | 330 MB | Apache 2.0 |
| Piper LibriTTS-R: the receptionist (voice 27) and, with other voices, the callers | `csukuangfj/vits-piper-en_US-libritts_r-medium` | 79 MB | CC BY 4.0 (LibriTTS-R) |
| Cafe noise, evaluation only | DEMAND, Zenodo 1227121 | 1 channel | CC BY 4.0 |
| sherpa-onnx 1.13.8 | PyPI | 19 MB | Apache 2.0, contains espeak-ng (GPL 3) |

The callers' voices are published synthetic voices. No voice was cloned.

Tried and deleted: Nemotron streaming 0.6B (NVIDIA Open Model License, 660 MB), Kokoro int8 (114 MB, slower than full precision here), Piper LJSpeech high (114 MB, public domain).

## What practice calls taught (before the test set was touched)

- Both recognisers drop one of three quickly repeated digits ("five five five"), and every reserved fictional US number contains 555. Asked to say it one digit at a time, 9 of 10 numbers were right, against 6 of 10 at first try. So that is what the receptionist asks when digits are missing, and the simulated callers answer the way people do.
- The recogniser writes times as "2.30" and "1130" and splits "to morrow". The date reader accepts all three.
- "Fischer" and "Fisher" cannot be told apart by ear. Names are judged by sound, not spelling, for us and for the baseline.
- Whoever holds the graphics card, other programs can still use the processor, where the speech models run. Every simulated call records that load first.
- Our own echo is recognised by its sound, not only its words: the recogniser turns it into odd words ("so i", "idea") that looked like interruptions. Unit tested; not yet confirmed in whole calls.
- A single word is not accepted as a name at first ("Emma Dixon" was once heard as "Emerged"): it asks for first and last name.

## Where it stands (22 Dec 2026, 14:05) and what is next

Practice only, no timings valid: 60/60 as clean text. With sound, on the processor-only model and before the last two fixes: 5 of the first 7 calls right (misses: dev-001 wrong name, dev-030 echo). The baseline has no valid number yet: its first run (1/60) repeated its greeting because of our prompt, which was then corrected. The 120 test callers have never been scored.

1. `batch.py` (local, not in Git) waits for the card through `gpu.py` and runs `todo.txt`: baseline as text, then 22 practice calls with sound for each of two voices (Kokoro, Piper 27). Results: `batch/*.log`, `evals/results/dev-*.jsonl`, read with `python -m evals.report dev full full-p27`. It resumes when started again.
2. Rerun dev-001 and dev-030, choose the voice by reply delay on a quiet laptop, tune on the 60 practice callers only.
3. Write the final settings here, then score the 120 test calls once: `full` and `baseline`. Switch parts off one at a time on the practice callers.
4. `python -m evals.record <id>` for the example call, then try it, and a spoken call, on the page.
5. Fill in SKILLS.md, write README.md, run `make_zip.py` and test it from an empty folder (ship `data/voice.npz` in it), make `handoff/`.
6. Remove the `front-desk-cpu` entry from the Desktop `.claude/launch.json` when done.

23 Dec 2026: the batch above never got its turn before the session closed, so it was queued again.
- Background talk kept the voice detector on for ever (dev-056, real cafeteria sound). A loudness gate now learns the room and the caller and puts a line between them. On 16 practice sentences with noise 5 dB below the voice: started on noise 20 -> 2 times, sentences cut short 13 -> 1. Clean speech unchanged. Setting 0.3 chosen from 0.3, 0.45 and 0.6 on practice voices.
- Practice calls with sound, language model on the processor, so delays do not count. All 60 callers: 51 right, then 56 after fixes. Fixes since then are being checked.
  - The end of our own question came back through the microphone and was glued to the answer ("Shall I book it? Yes."). Now recognised by sound and by words.
  - "Five five five" loses a five. A number without ten digits is listened to again, slowed by 15%, then 30%. On 18 practice numbers read quickly: 12 right with one listen, 15 with the second; none became ten wrong digits. Tried and dropped: the live recogniser as second opinion (0 of 18) and listening to the two halves (more right, but 2 of 18 were ten wrong digits).
  - A service counts only when something in the sentence points to it, otherwise we ask. An error inside is answered with "Sorry, I didn't catch that".

### How the final score will be made (written before any test call was run)

1. Voice: the 22 practice callers of `pick16.txt` once with Kokoro and once with Piper voice 27, on the graphics card. Kokoro is taken if its median reply delay is at most one second, otherwise the faster one.
2. Then nothing in `desk/` or in the settings changes any more. The 120 test callers are scored once with `full` and once with `baseline`. A run that is stopped goes on with the next caller; a caller that was scored is never repeated, except when the program itself could not run (model server gone).
3. Main number: calls after which the appointment book is exactly right. Also: reply delay (median and 95th percentile, by stage), time to stop when interrupted, wrong stops, and names, dates, times and phone numbers heard right. Ranges by drawing the calls again 2000 times.
   Added on 23 Dec, still before any test call: a call that overlaps a sleep of the laptop is not valid. It is set aside by the clock (`python -m evals.asleep <results file>`, from the Windows log), whether it was right or not, kept in `evals/results/set-aside.jsonl`, and that caller is asked again. This holds for practice and test calls, for both systems.
4. What each part adds: one part switched off at a time, on the 22 practice callers, so the test callers stay unused. With 22 calls only big differences in right bookings mean anything; delays have many more measurements.
5. All callers are simulated: synthetic voices (Piper, LibriTTS-R), sentences written by us, cafeteria sound from the DEMAND recordings. Test callers use other voices, names and phrasings than the practice ones.

### Results of the first run on the graphics card (23 Dec, 22 practice callers per voice)

| Voice | Bookings right | Reply delay, median | 95th percentile |
|---|---|---|---|
| Kokoro | 22 of 22 | 2.43 s | 8.85 s |
| Piper voice 27 | 22 of 22 | **0.74 s** | **1.45 s** |

- By the rule above the receptionist speaks with Piper voice 27. It is one of the 904 voices that come with the published model (trained on LibriTTS-R, CC BY 4.0). We cloned nobody. No caller has voice 27.
- Processor-only run after all fixes: 59 of 60 practice callers right.
- The baseline got 2 of 60 as text, partly because of us: the simulated caller answered only one thing when asked for three, and said the name when it heard "Your name is Walter. Your phone number?". Both corrected, before the test. It stayed at 1 of 60, with the likeliest word and with the sampling its makers advise.
- So it got more help, still before the test: phone numbers that were said as words reach it as digits, and there is a second, shorter prompt that spells out when to call which tool. `evals/pick_baseline.py` tries both prompts with both samplings on the 60 practice callers and keeps the best pair for the test.
- `pick_baseline.py` on the 60 practice callers as text: long prompt 3 right (advised sampling) and 1 (likeliest word), short prompt **12** and 11. The baseline goes into the test with the short prompt and the advised sampling.
- The laptop slept from 19:12:25 to 19:31:29 on 23 Dec, during the baseline's practice call dev-030 (1160.9 s in the log). That result (a miss) is set aside and the caller asked again, because of the sleep and not because of the result.
- Baseline with sound on the 22 practice callers: **2 of 22** right (ours: 22 of 22), reply delay median 2.57 s, 95th percentile 4.64 s. dev-030, asked again, was a miss again. In dev-056 the cafe noise kept it waiting for up to 61 s: it has no way to tell noise from the caller. That counts, it is its own behaviour.
- What goes wrong in it: it says "I will book your appointment" without calling the tool, asks again for what it was told, and works out wrong dates.
- A caller who hears the same words for the sixth time in a row hangs up. Same rule for both systems.
- Text practice of ours after all changes: 60 of 60.

### Final test, ours (23 Dec, 21:47 to 22:59, one go, no sleep, laptop otherwise quiet)

- **102 of 120** calls left the appointment book exactly right: 85%, range 78 to 91%. Practice was 22 of 22, so practice flattered it. The program stays as it was tested; nothing below was repaired afterwards.
- Reply delay: median **0.89 s** (0.86 to 0.92), 95th percentile 1.57 s, 62% under one second, 781 replies.
- Real interruptions: 12 of 12 stopped, median 0.68 s, 95th percentile 0.85 s (quieter after 0.03 s, 95th percentile 0.19 s). "Mhm" stopped it wrongly 4 of 23 times.
- It stopped for nothing 31 times in 955 replies. 29 of them were in the 18 calls with the loudest echo of its own voice, 21 in three calls (test-011, 099, 103).
- Heard right: names 208 of 268, dates 145 of 148, times 163 of 179, phone numbers 140 of 144.

The 18 misses, by cause:

| Cause | Calls |
|---|---|
| "Could I push my appointment?" was not understood as moving it. No practice caller said "push". All five callers who said it failed | 019, 021, 027, 029, 032 |
| A short answer was misheard ("Correct" as "Direct", "Yes" as "Jess", "The first one" as "Just one"); it asked again, then promised a call back | 004, 045, 067, 075, 085 |
| "Friday the twenty second" was answered with Friday the 15th | 076, 094 |
| After "I can't give medical advice" it forgot the service and booked a check-up | 068, 072 |
| It took its own voice from the caller's loudspeaker for the caller | 099, 103 |
| A name it could not hear, asked for again and again without offering a person | 043 |
| Phone number misheard in loud noise; it said so and booked nothing | 113 |

### What each part adds (24 Dec, 22 practice callers, one part switched off at a time)

No call overlapped a sleep. The same full setup measured 0.74 s on 23 Dec and 0.79 s here, so differences of about 0.05 s mean nothing. Seven of eleven runs so far.

| Switched off | Right | Reply delay, median | 95th percentile | Under 1 s | Reading |
|---|---|---|---|---|---|
| nothing (full) | 22/22 | 0.79 s | 1.66 s | 64% | |
| early start on a guess | 20/22 | 1.20 s | 2.86 s | 27% | the largest gain in speed |
| speaking in pieces (wait for the whole reply) | 21/22 | 0.92 s | 1.57 s | 57% | about 0.1 s at the median, none at the 95th percentile |
| end-of-turn model (fixed wait instead) | 22/22 | 0.84 s | 1.36 s | 82% | did NOT help here: slow turns were quicker without it. 4 wrong stops against 1, too few to conclude |
| keeping frequent sentences | 22/22 | 0.82 s | 1.43 s | 73% | no clear change in delay. Two interruptions stopped after 1.5 and 2.3 s instead of 0.6 and 0.7 s; only two cases |
| preparing likely replies | 22/22 | 0.79 s | 1.48 s | 73% | did NOT help |
| careful second pass (live words only) | 1/22 | 1.10 s | 1.48 s | 50% | needed, but see below |

- Live words only: no phone number was understood in 61 tries. In 60 of them the live model wrote two fives where the caller said three. All our numbers contain 555, because those are reserved for fiction, so this test exaggerates the gain. Counting "oh", "to" and "all" generously as digits would have saved one try. Names: 24 of 46 heard right, against 37 of 44.
- Early start off: the two misses are misheard phone numbers, not a result of the setting. Four of its calls began while the laptop was busy (over 0.5); without them the median is the same 1.20 s.
- Whole reply: the one miss (dev-043) misheard "nine a m" twice and took a message instead.
- With 22 calls, 20, 21 and 22 right are the same result. `desk/` stays frozen: the two parts that did not help were on in the final test and stay on.
