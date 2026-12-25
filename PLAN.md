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
| Supertonic 3 int8: the receptionist since 25 December (voice 0) | `csukuangfj2/sherpa-onnx-supertonic-3-tts-int8-2026-05-11` | 139 MB | code MIT, model OpenRAIL |
| Piper LibriTTS-R: the callers, and the receptionist until 24 December (voice 27) | `csukuangfj/vits-piper-en_US-libritts_r-medium` | 79 MB | CC BY 4.0 (LibriTTS-R) |
| Cafe noise, evaluation only | DEMAND, Zenodo 1227121 | 1 channel | CC BY 4.0 |
| sherpa-onnx 1.13.8 | PyPI | 19 MB | Apache 2.0, contains espeak-ng (GPL 3) |

The callers' voices are published synthetic voices. No voice was cloned.

Tried and deleted: Kokoro-82M (after the comparison, 24 Dec), Nemotron streaming 0.6B (NVIDIA Open Model License, 660 MB), Kokoro int8 (114 MB, slower than full precision here), Piper LJSpeech high (114 MB, public domain).

## What practice calls taught (before the test set was touched)

- Both recognisers drop one of three quickly repeated digits ("five five five"), and every reserved fictional US number contains 555. Asked to say it one digit at a time, 9 of 10 numbers were right, against 6 of 10 at first try. So that is what the receptionist asks when digits are missing, and the simulated callers answer the way people do.
- The recogniser writes times as "2.30" and "1130" and splits "to morrow". The date reader accepts all three.
- "Fischer" and "Fisher" cannot be told apart by ear. Names are judged by sound, not spelling, for us and for the baseline.
- Whoever holds the graphics card, other programs can still use the processor, where the speech models run. Every simulated call records that load first.
- Our own echo is recognised by its sound, not only its words: the recogniser turns it into odd words ("so i", "idea") that looked like interruptions. Unit tested; not yet confirmed in whole calls.
- A single word is not accepted as a name at first ("Emma Dixon" was once heard as "Emerged"): it asks for first and last name.

## Where it stands (24 Dec 2026, 21:30)

Done. After the last repair: 60 of 60 practice conversations as text, 116 other tests and 20 call tests pass. The installation from an empty folder took 24 minutes on a slow network (earlier the same day). The final zip was then unpacked over that folder, started on the graphics card in 34 seconds and booked a visit by typing.

Open: nobody has tried it with a real microphone and loudspeaker, or with real callers.

### Earlier notes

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
- Heard right: names 208 of 268, dates 146 of 149, times 159 of 159, phone numbers 147 of 151 (counted again on 24 Dec, see the corrections).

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

No call overlapped a sleep. The same full setup measured 0.74 s on 23 Dec and 0.79 s here, so differences of about 0.05 s mean nothing. The first seven rows ran in one go in the morning, the last four in another in the afternoon, on a slightly busier laptop and without repeating the full setup. Their delays are therefore not compared with it.

| Switched off | Right | Reply delay, median | 95th percentile | Under 1 s | Reading |
|---|---|---|---|---|---|
| nothing (full) | 22/22 | 0.79 s | 1.66 s | 64% | |
| early start on a guess | 20/22 | 1.20 s | 2.86 s | 27% | the largest gain in speed |
| speaking in pieces (wait for the whole reply) | 21/22 | 0.92 s | 1.57 s | 57% | about 0.1 s at the median, none at the 95th percentile |
| end-of-turn model (fixed wait instead) | 22/22 | 0.84 s | 1.36 s | 82% | did NOT help here: slow turns were quicker without it. 4 wrong stops against 1, too few to conclude |
| keeping frequent sentences | 22/22 | 0.82 s | 1.43 s | 73% | no clear change in delay. Two interruptions stopped after 1.5 and 2.3 s instead of 0.6 and 0.7 s; only two cases |
| preparing likely replies | 22/22 | 0.79 s | 1.48 s | 73% | did NOT help |
| careful second pass (live words only) | 1/22 | 1.10 s | 1.48 s | 50% | needed, but see below |
| telling "mhm" and echo from an interruption (any sound stops it) | 19/22 | 0.97 s | 2.18 s | 53% | 53 needless stops in 185 replies, against 1 in 159. Both callers who say "mhm" lost their booking |
| remembering only what was heard | 20/22 | 0.98 s | 1.84 s | 54% | both calls with an interruption lost their booking |
| loudness gate | 21/22 | 0.90 s | 1.84 s | 64% | one of the two cafe calls was lost |
| second, slowed listen for phone numbers | 22/22 | 0.85 s | 1.60 s | 68% | no effect in these calls |

- Live words only: no phone number was understood in 61 tries. In 60 of them the live model wrote two fives where the caller said three. All our numbers contain 555, because those are reserved for fiction, so this test exaggerates the gain. Counting "oh", "to" and "all" generously as digits would have saved one try. Names: 24 of 46 heard right, against 37 of 44.
- Early start off: the two misses are misheard phone numbers, not a result of the setting. Four of its calls began while the laptop was busy (over 0.5); without them the median is the same 1.20 s.
- Whole reply: the one miss (dev-043) misheard "nine a m" twice and took a message instead.
- With 22 calls, 20, 21 and 22 right are the same result. `desk/` stays frozen: the two parts that did not help were on in the final test and stay on.

### Corrections and one repair after the final test (24 Dec)

- **Reply delay, corrected.** The measured delays leave out 52 of the 833 replies in the final test. 29 of them came after about 7 seconds of silence, when the desk asked "Are you still there?" (mostly after "push my appointment" and "Okay, sorry, go on"). The others began while another reply was under way. Counting all 52 as the slowest, the median is 0.92 s instead of 0.89 s and 58% of replies come within a second instead of 62%. These are the numbers we publish. The 95th percentile, 1.57 s, holds only for the 781 measured replies. `evals.report` now prints this.
- **Wrong day booked.** A spoken call on the page said "Tuesday, January 5th". It was heard correctly, but code split it at the comma into two choices, and Tuesday December 29th was booked. No test caller uses that phrasing, so the test could not show it. The same code cut "Friday the twenty second" to "Friday the twenty", which caused two of the 18 misses (076, 094).
  Repaired with `dates.one_date`, with a test. The final score belongs to the version before the repair (commit `886b992`) and was not run again. After the repair: 60 of 60 practice conversations as text, all call tests pass, and the same spoken call books January 5th.
- **The page** opened on a closed day and suggested a time on a holiday. It now opens on the next open day and suggests a time that is free, checked for every day of a year. The time under each reply came from the wrong moment; it now comes from the call engine and was within 0.07 s of the gap heard from outside, in a normal browser window.
- **Example call:** practice caller dev-047. Recorded in this order: 043 went wrong ("nine a m" misheard, a message taken), 044 right but with 6.4 s of silence after "go on", 045 and 046 right without an interruption, 047 right with an interruption and kept. It is a chosen example, not a typical one.
- **Page test:** a synthetic caller was fed into the page's microphone input: booking with an interruption, and a typed call. Nobody has tried it with a real microphone and loudspeaker yet.
- **Word check, corrected (24 Dec, evening).** `evals.report` took digits of a phone number ("three one two") for times of day when both were in one sentence, and did not count such phone numbers. That made the simple version look deaf for times (448 of 943). Phone numbers are now taken out first, for both systems. Ours changed from dates 145/148, times 163/179, phones 140/144 to 146/149, 159/159, 147/151. Bookings and delays do not use this check.
- **"9am" as one word.** The recogniser sometimes writes it that way and the desk did not take it for a time; the caller in test-022 had to say it six times (the call still ended right). Repaired in `dates.one_date`, with a test, also after the final score.

### Final test, the simple version (23 and 24 Dec, in four turns on the card)

No call overlapped a sleep except test-020, which was set aside by the clock and asked again.

- **11 of 120** right: 9%, range 5 to 14%. Practice was 2 of 22 with sound and 12 of 60 as text.
- Reply delay: median **2.94 s** (2.73 to 3.20), 95th percentile 7.41 s, none of 1435 replies under one second. It waits 0.8 s for silence, then each step waits for the one before.
- It cannot be interrupted, by design: 0 of 12.
- Heard right: names 661 of 712, dates 366 of 371, times 408 of 409, phone numbers 300 of 349. Hearing is not what makes it fail.
- We read calls and looked for faults of our own test before accepting so low a score. What happens: it says something is booked without calling the tool, repeats the caller's words back (in roughly one of five replies), works out wrong dates, forgets what it was told. In 7 calls with cafe noise it never answered, because it takes the noise for a caller who goes on speaking. Without those 7 it is 11 of 113, 10%.
- It is the ordinary design with the same 1.7B model, given the best of two prompts and two samplings. A larger model would do better; the comparison shows what the design adds at this size, not that a language model cannot do it.
- The list of valid choices, switched off as text on the 60 practice callers: 57 right instead of 60.

### Second version and second test (25 Dec)

**Why:** the owner tried it and found the voice artificial and the conversation stuck: asking to type the phone number only made it ask for the number again.

**What changed before the test (commit `4787b5e`):** the voice is Supertonic 3 instead of Piper; the phone number can be typed during a call; Kosovo numbers work; a question is worded differently when it is asked again; a time or date said in the same breath no longer ends up in the phone number; the app keeps full speed when its window is in the background (Windows' power saving made hearing about 5 times slower: 1.2 s instead of 0.25 s).

**Voices compared** on 24 sentences: Supertonic 3 was misheard by our recogniser in 6, Piper in 9 (mostly "28" against "28th"). Pocket TTS dropped words, Supertonic 1 and 2 were misheard in 11 to 18, Kokoro needs 3 to 4 s a sentence on the processor.

**The test:** the same 120 callers, one go, 25 Dec. They were taught to understand the new wordings ("Should I save that?"). The mistakes of the first test were known when the program was changed, so this is not a fresh test set.

- **108 of 120** right: 90%, range 84 to 95%.
- Reply delay: median 0.79 s over 786 measured replies. Counting the 59 left out as slowest: **0.84 s**, 58% within a second. 95th percentile of the measured ones 1.79 s, slower than before (1.57 s).
- Real interruptions: 10 of 10 stopped, median 0.71 s. "Mhm" stopped it wrongly 3 of 23 times.
- **Worse:** it stopped for nothing 59 times in 967 replies, against 31 in 955. 44 were in the calls with the loudest echo, 13 of them in test-034. Cause not examined.
- Heard right: names 233 of 292, dates 138 of 141, times 150 of 151, phone numbers 144 of 148. Gaps inside its speech: 1.3 s in all, in four calls.

| Cause | Calls |
|---|---|
| "Could I push my appointment?" was not understood as moving it | 019, 021, 027, 029, 032 |
| It stopped again and again because of its own echo | 034 |
| Name or phone number misheard, and saying it again did not help | 037, 042 |
| "Correct." was not understood three times | 011 |
| "schedule a filling" was heard as "the schedule of filling" and taken for a question about services | 091 |
| Service misheard in loud noise, then the wrong length of visit looked for | 114 |
| "Leah Nguyen" was misheard as "Him", then "Lee Newton", and never corrected | 043 |

**After the test:** "push", "postpone", "delay", "shift" and "bump my appointment" now count as moving it (`MOVES` in `desk/brain.py`), with a test. Afterwards 60 of 60 practice conversations as text are right. The 120 calls were not run again.

**Example call:** dev-047 again, recorded once with the final version.
