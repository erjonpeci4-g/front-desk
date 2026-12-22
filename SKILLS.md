# Skills shown, where they are, and what each one changed

Measured effects are filled in from `evals/results` by the final runs. "Not measured yet" means exactly that.

| Skill | Where | Measured effect |
|---|---|---|
| Streaming audio over WebSocket, 20 ms frames, with own capture and playback worklets | `app.py`, `app/page.html` | Not measured yet |
| Voice activity and end-of-turn detection from sound and words | `desk/speech.py` (`Vad`, `TurnEnd`), `desk/call.py` (`wait`) | Not measured yet |
| Overlapping stages: start on a guess, save nothing until the turn is certain | `desk/call.py` (`guess`, `drop_guess`, `answer`) | Not measured yet |
| Streaming recognition with a careful second pass | `desk/speech.py` (`Ears`) | Not measured yet |
| Speaking in pieces, keeping frequent sentences, preparing likely replies | `desk/speech.py` (`pieces`, `Voice`), `desk/call.py` (`look_ahead`) | Not measured yet |
| Interruption that tells "mhm" and our own echo from a real one | `desk/call.py` (`judge`, `is_echo`, `backchannel`) | Not measured yet |
| Remembering only what was heard | `desk/call.py` (`heard_text`), `desk/talk.py` (`heard`) | Not measured yet |
| Grammar-constrained tool calls on a small model | `desk/brain.py` (`grammar`) | Not measured yet |
| Dates and times resolved by code | `desk/dates.py` | Not measured yet |
| A book that cannot be double booked | `desk/calendar.py` (`held` primary key) | Tests: two calls for one slot, only one is saved |
| Evaluation with simulated callers | `evals/callers.py`, `evals/live.py`, `evals/score.py`, `evals/report.py` | 60 practice and 120 test callers |
