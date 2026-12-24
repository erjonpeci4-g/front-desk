# Skills shown, where they are, and what each one changed

Measured effects are filled in from `evals/results` by the final runs. "Not measured yet" means exactly that.

| Skill | Where | Measured effect |
|---|---|---|
| Streaming audio over WebSocket, 20 ms frames, with own capture and playback worklets | `app.py`, `app/page.html` | Not measured on its own. A call through the page with synthetic sound worked, including an interruption |
| Voice activity and end-of-turn detection from sound and words | `desk/speech.py` (`Vad`, `TurnEnd`), `desk/call.py` (`wait`) | Did not help: with a fixed wait instead, 22/22 practice calls were still right and the slowest replies were quicker (95th percentile 1.36 s against 1.66 s) |
| Overlapping stages: start on a guess, save nothing until the turn is certain | `desk/call.py` (`guess`, `drop_guess`, `answer`) | Median reply delay 0.79 s with it, 1.20 s without; 64% against 27% of replies under one second |
| Streaming recognition with a careful second pass | `desk/speech.py` (`Ears`) | 22/22 practice calls right with the second pass, 1/22 without. Exaggerated by our test: the live model drops a digit in "five five five", and all our made-up numbers contain 555 |
| Speaking in pieces, keeping frequent sentences, preparing likely replies | `desk/speech.py` (`pieces`, `Voice`), `desk/call.py` (`look_ahead`) | Speaking in pieces: 0.79 s against 0.92 s. Keeping frequent sentences: no clear change. Preparing likely replies: did not help (0.79 s both ways) |
| Interruption that tells "mhm" and our own echo from a real one | `desk/call.py` (`judge`, `is_echo`, `backchannel`) | 22/22 practice calls right with it, 19/22 when any sound stops the reply; needless stops 1 in 159 replies against 53 in 185. In the final test all 12 real interruptions stopped it, after 0.68 s at the median, but 4 of 23 "mhm" did too |
| Remembering only what was heard | `desk/call.py` (`heard_text`), `desk/talk.py` (`heard`) | Both practice calls with an interruption went right with it, neither without |
| Grammar-constrained tool calls on a small model | `desk/brain.py` (`grammar`) | Not measured yet |
| Dates and times resolved by code | `desk/dates.py` | Not switched off on its own. In the final test 145 of 148 dates were heard right; two of the misses were a fault in this code, repaired afterwards |
| A book that cannot be double booked | `desk/calendar.py` (`held` primary key) | Tests: two calls for one slot, only one is saved |
| Evaluation with simulated callers | `evals/callers.py`, `evals/live.py`, `evals/score.py`, `evals/report.py` | 60 practice and 120 test callers |
