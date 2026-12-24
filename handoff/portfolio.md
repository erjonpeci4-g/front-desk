# Front Desk

**One line:** a voice receptionist that books, moves and cancels appointments for small clinics and salons that miss calls while they work, running entirely on one laptop.

**Repository (private):** https://github.com/erjonpeci4-g/front-desk

## Three numbers

| Number | Before (simple version, same models) | Front Desk | How it was measured |
|---|---|---|---|
| Calls that left the appointment book exactly right | 11 of 120 (9%) | **102 of 120 (85%)** | 120 calls with sound, kept apart and scored once. Range for ours 78 to 91% |
| Typical wait before it starts to answer | 2.9 s | **0.92 s** | Median over all replies in those calls, slow ones included. 58% start within one second |
| Stops when the caller interrupts | cannot | **12 of 12, after 0.68 s** | The 12 test calls with a real interruption, median |

## Say this next to the numbers

- Every caller was simulated: synthetic voices, sentences we wrote. No real person has called it.
- The clinic and its patients are invented. The receptionist's voice comes with an openly licensed model; nobody's voice was cloned.
- 18 of 120 calls went wrong, five of them because it did not understand "push my appointment".
- The simple version uses the same very small model in the usual way. A larger model would do better.
- Two faults in reading dates and times were repaired after the test; the scores are from before.
- It has not been tried with a real microphone and loudspeaker.

## Built with

Qwen3-1.7B (llama.cpp), NVIDIA Parakeet and Fast Conformer speech recognition (sherpa-onnx), Piper voice, Silero VAD, Smart Turn, Python, SQLite, WebSocket audio in the browser.

## Size

- Zip: 2.6 MB (`dist/front-desk.zip`, made by `make_zip.py`)
- First start downloads about 2.3 GB; keep 4 GB free. Windows, Python 3.11 or newer.

## Files here

- `demo.json`: real results. Summaries, all 120 test calls of both systems with their misses, and the example call with timings.
- `example-call.mp3`: a real recording of the system with a synthetic caller. A practice call, chosen because it goes right and contains an interruption.
- `shots/`: `start`, `interrupted`, `booked`, `typed` (1600x1000) and `phone`.
