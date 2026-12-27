# Help the HR session history

## Historical record reconstructed 2026-12-27T02:30:58+05:30

The dates below group Git commits by local date. Git does not establish the exact start or end of earlier chat sessions. The [handoff](HANDOFF.md) records the acceptance history.

| Commit dates | Obstacles, changes and decisions | Repository evidence |
| --- | --- | --- |
| 16–21 Dec 2026 | Built the FastAPI and LangGraph service on pgvector. Added contact masking, employee reference checks, policy retrieval, private leave access and voice input. Recorded policy and employee verification. | `81224ec`, `bedd553`, `6515479`, `7810cf0`, `3fafd9a`, `f56cb57` |
| 22 Dec | Corrected acceptance counts and cleanup. Addressed spoken phone prefaces, uncertain references and MFA recognition. Recorded pre-ticket acceptance. | `f168802`, `ec3265b`, `494e2d2`, `e4a3436`, `a49fa94`, `29b2a22` |
| 24–25 Dec | Added session-bound tickets with a local mock and an opt-in board adapter. Fixed identity, expiry and stale receipt handling. | `495501e`, `51b5638` |
| 26 Dec | Separated Ollama runtime calibration, addressed speech hints and silent recordings, and tested uncertain spoken references. The submission remains at `bcd64b6`. | `6eab1ec`, `be0d98a`, `4ecd889`, `979e8e2`, `63f2317`, `bcd64b6` |
| 27 Dec, prior reliability work | Isolated startup and voice model storage. Fixed provider waits, outage recovery and session conflicts. Added Linux AMD64 and ARM64 integration and skipped macOS on push. Recorded follow-up work on the reliability branch. | `06a3079`, `ac06b49`, `0f9b384`, `582d6c3`, `29f4fac`, `e2093e6`, `3e11ca1` |

## 2026-12-27T02:56:47+05:30 · Reliability QA paused after the requested wave

**State.** Local worktree `Help-the-HR-reliability`, branch `reliability`, HEAD `3e11ca1`. Edits and new files remain uncommitted. Submission, the sibling worktree and GitHub main were left unchanged. No new QA wave should start until the user resumes.

**Obstacles.** A delayed route could start a private lookup after HTTP 504. Ticket recovery showed stale or contradictory status and could trap expired sessions. Several supported leave and policy questions failed, and personal leave could return the annual balance. Mic finalization could stall, double stop discarded recordings, and the browser sometimes missed fast synthetic employee references that passed in WAV form.

**Changes and fixes.** Added a shared question deadline, bounded the voice queue, rechecked sessions, handled year rollover and improved leave and policy matching. Corrected receipt timing, recovery and dismissal. Added a recording watchdog, ignored late recordings, restored typing after ambiguous audio and rechecked expiry on browser return. Added tests for delayed replies, providers, speech, repeated questions and full session expiry. See the [QA report](QA-RELIABILITY-FOLLOWUP.md) for all reproductions, limitations and results.

**Evidence.** 121 Python tests, 11 acceptance checks, 56 controlled Chromium assertions and nine direct WAV cases passed. The prior running image completed 121 questions on one login, expired as expected and recovered after sign-in in 1,805.1 seconds. The browser-encoded test missed three of nine expected outcomes. No incorrect balance was returned in the tested ambiguous or other-employee cases.

**Decisions and continuation.** Kept provider and board checks simulated. Retained clarification when speech was uncertain and did not infer employee digits. The latest numerical transcript suppression passed a controlled test and still needs a full browser retest. The running app was left on the pre-wave image to preserve the session check. Follow [the handoff](HANDOFF.md#resume-here) to rebuild, compare WAV and browser audio, and investigate short MFA utterances. Keep untracked source and tests, including `app/deadline.py`. No commit or push was made.

## 2026-12-27T03:01:02+05:30 · Cleanup

The previous container used an older image. Removed the five reliability containers and their network, cleared 24 temporary QA files and 7 Python cache files, and verified both database and speech volumes remain. Preserved the configuration, models, source changes, tests and reports. QA remains paused. Run `python3 -I start.py` on the reliability branch when resuming.

## 2026-12-27T12:59:24+05:30 · Defensive QA and fast speech

The 13 QA waves reproduced incomplete leave requests, missed policy wording, number fragments in unsuccessful voice replies and late browser events after expiry. Fixed those cases and checked mock tickets, outages and recovery. See [the report](QA-RELIABILITY-FOLLOWUP.md#fast-speech-retest) for measured results.

Fast browser speech initially passed 6/9 versus WAV 9/9. Paired audio checks showed sensitivity to recording format and leading silence. Chose PCM when available and skipped only complete leading frames of digital zero after checking duration. Added long-clip WAV conversion and cancellation coverage. Kept employee recognition, authorization and test expectations unchanged. The final build passed 123 Python tests, 60 controlled UI assertions, 11 acceptance cases, WAV 9/9 and two standalone Chromium runs of 9/9 each. One overlapping run scored 8/9 with a safe clarification. Load sensitivity and real devices remain unverified. The reliability stack was stopped and both volumes preserved. Changes remain local on reliability at 3e11ca1.

## 2026-12-27T13:14:00+05:30 · Session checkpoint

Verified branch `reliability` at `3e11ca1`, uncommitted edits and new files, an empty Compose container list and both persistent volumes. Updated the handoff and context. No new test run or code changes during this checkpoint.

The PCM capture and silence alignment fix passed two consecutive standalone Chromium runs at 9/9. The remaining intermittent miss occurred at 175 words per minute during overlapping tests. The app requested clarification without displaying a transcript or balance. Keep identification checks unchanged. If QA resumes, compare standalone and concurrent results before attributing the miss to load.
