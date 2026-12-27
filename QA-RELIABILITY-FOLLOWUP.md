# Reliability follow-up · 27 December 2026

This report covers local edits on the reliability worktree based on `3e11ca1`. The earlier published audit and zip describe an older revision. All external services were simulated or disabled. No real ticket was created.

## Findings and fixes

| User impact | Reproduction | Result after fix |
| --- | --- | --- |
| Wrong ticket status appeared beside a different receipt | Start a lookup for A, edit the field to B, then deliver A's success response. | Editing clears the outcome and invalidates the pending response. Choosing a saved receipt also updates the field. |
| Ticket recovery went in circles | Return HTTP 401 during status, preview or confirmation. Previously the UI stayed signed in and suggested retrying. | The active request returns to sign-in and prompts the user to check their receipt. An old response cannot sign out a new session. A 503 still permits preview retry. |
| A request for personal leave could display the annual balance | Ask “My personal leave balance.” | Unsupported leave types now get guidance to ask HR. There is no balance lookup. A one-day balance also uses the singular. |
| An expired session still consumed speech processing | End the session during audio decoding. The old handler ran transcription once, then returned 401. | Rechecks precede inference. A busy recognizer queues outside the shared worker pool with a 15-second queue limit. Typed access still works during a simulated queue timeout. This limit does not stop active inference. |
| Valid questions lost their answers after minor edits | Use “I’ve changed phones”, “sign into the VPN”, “SSO & MFA”, “full‑time”, “my PTO right now” or append “Thanks!” | Recognized variants matched the intended section or current balance. Unsupported conditions and mixed requests retained abstention or clarification in the tested cases. |
| Unhelpful validation | Submit a blank question or one with 2,001 characters. Both used to ask for an employee reference. | The API now explains how to ask a question or the 2,000-character limit. Neither case invokes a provider. |

## Additional findings from repeated use

| User impact | Reproduction | Result after fix |
| --- | --- | --- |
| Contradictory ticket status | Check a receipt during confirmation, then interrupt the confirmation response. The UI simultaneously said the outcome was unavailable and that no ticket was sent. | While confirmation or cancellation is in flight the same receipt reports an update in progress. After interruption, the user can check again without an automatic replay. |
| Dismissing a recovered receipt left its code visible | Recover a lost confirmation, then dismiss the successful status. | Dismissal clears matching receipt details in both panels and the input. Other saved receipts remain available. |
| The ticket option silently disappeared | Ask 33 eligible questions in one session within ten minutes. | The existing 32-offer cap now explains when to ask again. Saved receipts still work. Expired offers free capacity. |
| A lookup crossing January 1 could return last year's balance | Advance a simulated UTC clock during a successful read. | The answer requests a fresh lookup without displaying the old value. An explicit old year still gets clarification. The new year's demo record must still be seeded as described in the runbook. |
| Double-clicking Stop and ask discarded the recording | Delay the recorder's stop event while pressing Stop twice. Two recordings started, one remained active, and no audio was submitted. | Stop locks until finalization. A failed stop or zero-byte result releases capture and restores typed input. |

## Provider delays and wording

- A delayed routing call resumed after the client received HTTP 504 and started a leave lookup. A controlled test returned 504, released the delayed response and observed the lookup. The fixed handler passes a shared deadline to the worker. A repeat test waits for the worker to finish and verifies zero leave lookups. Provider timeouts and retry windows also respect the remaining question budget. Already-running synchronous calls may still finish after the HTTP response.
- “How much time off do I have left?” was classified as unrelated even though the router instructions list it as a leave example. Matching now treats time off and paid time off as PTO. The original words are retained in the masked transcript. A group entitlement still needs full-time context.

## Browser capture and session recovery

**Earlier result.** See the [fast speech retest](#fast-speech-retest) below. The browser recording path missed three of nine paced employee-reference expectations, despite successful direct WAV checks. Synthetic speech passed through Chromium Web Audio, MediaRecorder, the HTTP endpoint and local Whisper. In the stereo run, the self questions at 175 and 200 words per minute and the other-employee question at 200 returned clarification. A separate mono run also missed three, including an out-of-scope response at 175. No ambiguous or other-employee case returned a balance. The fast other-employee case displayed a partially recognized phrase with its clarification. A subsequent change withholds unresolved numerical fragments on clarification and passed a controlled transcript test. The full browser retest of that last change remains outstanding.

The three 140-word-per-minute cases passed. Eight of nine additional ordinary questions at 160 words per minute had the expected status. A short spoken MFA reset was misheard, while the version mentioning a new phone succeeded. These results are specific to the synthetic voice, browser encoder and model. Adding or removing silence gave inconsistent results. The app does not infer missing employee digits. Use “my leave” for a self balance or type the question.

| Failure reproduced | Fix and verification |
| --- | --- |
| A stalled MediaRecorder left the microphone open and typing disabled. | An eight-second stop timeout releases the stream and restores input. A late stop event cannot upload the discarded recording. |
| A speech cancellation exception prevented sign-in. | Playback errors no longer prevent form reset. The browser test signs in with cancellation forced to throw. |
| An empty HTTP 401 was shown as a network error. | Both typed and voice handlers check expiry before parsing JSON. Non-JSON service errors offer retry. |
| A simulated back/forward cache restoration after 31 minutes displayed the expired form and draft. | The page rechecks expiry on restore and visibility changes. A recent restoration keeps the draft. |
| Unclear speech with a transcript lacked a direct typing fallback. | Clarification and out-of-scope voice replies offer typing without replacing an existing draft. |

The offline Chromium run verified selected-question recovery after failed sign-in, reconnect and retry, a policy citation in a separate tab, and cleared results after refresh and re-login. A separate PCM decoder sweep covered 178 combinations across nine sample rates, one or two channels and one to four bytes per sample within the upload limit. All 125 in-limit cases had the expected length and 53 cases exceeding 30 seconds by one sample were rejected.

## Verification record

Checkpoint written 2026-12-27T02:56:47+05:30. The wave finished and QA is paused. The running service stayed on the preceding image throughout the timed session check. The last browser and speech edits were tested separately. Rebuild before continuing.

- The real-time session test finished in 1,805.1 seconds. All 121 pre-expiry questions passed, including the last one at 1,795 seconds. A request at 1,805 seconds required sign-in, and re-login restored a sourced self balance. This was one session lifecycle.
- The final candidate passed all nine direct WAV cases. The browser-encoded results above remain separate and unresolved.

- The updated backend passed 121 Python tests and the ten acceptance questions plus the held-out paraphrase. The leave timestamp came from an independent database read.
- A four-minute baseline against the preceding local image completed 240 questions, 30 readiness checks and 90 citation reads over 241.1 seconds. All statuses matched. Question latency measured from inside the container was 13 ms median, 36 ms at the 95th percentile and 84 ms maximum. The mix included 120 answers, 60 clarifications and 30 each for unrelated questions and missing evidence. This single-client result does not establish production capacity.
- After updating the running service, seven HTTP checks for time off produced four correctly sourced answers and three clarifications. A short follow-up run passed 16 questions in 16.1 seconds.
- All six model adapters recovered on the next question after simulated throttling, service errors, disconnection and incomplete JSON. The 24 interruption cases used a short budget to exclude retries. A separate disposable Gemini fixture passed six cases without Google API requests.
- A fresh temporary copy of the edited code passed the Linux startup check in a path containing spaces. The run covered isolated speech storage, 118 tests at that point, API checks, an MCP outage, restart and leave timestamp preservation. The extra adapter test was added afterward. The temporary Compose resources were removed.
- Six concurrent workers sent 48 questions to the running HTTP service. All 28 answers had the expected source, including matching policy page text or the expected fixture balance. There were 13 clarifications and seven insufficient-evidence responses, all without sources.
- A separate component sweep combined ten leave phrasings, six time suffixes and three prefixes. Initially 57 of 180 combinations failed to answer. After fixes 174 answered. The six remaining combinations doubled the request verb, such as “can you tell me show me my annual leave”. These still ask for clarification. The policy selector matched all 100 variants across five questions, five prefixes and four endings, up from 75. These combinations include awkward wording and are not an estimate of production accuracy.
- Chromium passed 56 controlled assertions. Additional simulated confirmation expiry, saved receipt recovery and dismissal passed at 320, 360, 768 and 1280 CSS pixels with no horizontal page overflow in the four measured states.
- A disposable browser and PostgreSQL fixture passed preview, cancellation, confirmation, re-login and recovery. Following re-login it processed 36 more eligible questions. All 32 offers appeared, the next four displayed the limit notice and a prior receipt remained recoverable.
- Real Chromium MediaRecorder with a synthetic Web Audio input opened three streams. A double stop submitted one 8,990-byte payload, cancellation submitted none, and automatic stop after 29 seconds submitted one 466,874-byte payload. The upload receiver was simulated. Neither microphone hardware nor speaker playback was involved.
- The disposable ticket suite ran two sets of 100 concurrent confirmations, each with exactly one verified creation. Restart recovery and seven database regression tests passed. The disposable leave suite covered a stopped MCP service, missing records, zero and fractional balances, timeouts and restoration. Policy answers remained available during the outage. The separate policy suite passed index repair, filtering and relevance checks. Each project cleaned up its temporary resources.
- Earlier in this follow-up, nine synthetic voice cases passed at 140, 175 and 200 words per minute. Three concurrent synthetic uploads and a typed question produced the expected self, blocked, ambiguous and typed outcomes. The paced voice, leave outage and database concurrency runs preceded the subsequent UI and year-boundary changes.

## Repeating checks

Use the local provider and mock ticket settings in the [runbook](RUNBOOK.md). Rebuild the app before executing its Python tests. Run the database scripts from this worktree on a Docker host. Each script owns a disposable Compose project. The leave script's live option exercises its local HTTP service.

```sh
docker compose exec -T app python -m unittest discover
stamp=$(docker compose exec -T mcp python -c 'from tests.leave_live import timestamp; print(timestamp().isoformat())')
docker compose exec -T app python -m tests.acceptance_live --leave-timestamp "$stamp" 1 2 3 4 5 6 7 8 9 10 0
bash tests/ticket_isolated.sh
MODEL_PROVIDER=local EMBEDDING_PROVIDER= MODEL_NAME= EMBEDDING_MODEL= bash tests/leave_isolated.sh --live
bash tests/policy_isolated.sh
bash tests/gemini_fixture.sh
docker compose exec -T app python -m tests.repeated_local
docker compose exec -T app python -m tests.session_lifecycle
python3 -I tests/voice_paced.py generate | docker compose exec -T app python -m tests.voice_paced check
node tests/browser_voice.cjs
```

The session lifecycle test takes just over 30 minutes. The final command tests speech through Chromium. It needs Linux eSpeak NG, Node with Playwright, a Chromium executable and the installed local Whisper model. See the [runbook](RUNBOOK.md#voice-checks).

Use [the browser regression script](tests/browser_ui.js) in a disposable local tab. The 48 HTTP questions, 280 combinations and four-width checks were exploratory runs. Focused regression cases are in the test suite.

## Remaining limits

The local matcher accepts a limited vocabulary. Clarification can still be generic for unfamiliar phrasing. Real microphones, playback, hosted model behavior, live boards, multi-hour operation and Windows or macOS Docker Desktop were outside this pass. This report covers local tests only.

## Thirteen defensive QA waves · 27 December 2026

Local edits on `reliability` at `3e11ca1`. Each wave below is a distinct test area. The baseline ran on the rebuilt incoming worktree. Fixes were tested on a second build. The isolated database checks used disposable projects and synthetic data. No external model or ticket service was called.

| Wave | Exercise | Observation and action |
| --- | --- | --- |
| 1 | Startup and direct WAV | The local stack started with the cached Whisper model. All nine synthetic reference cases passed at 140, 175 and 200 words per minute on the incoming build. |
| 2 | Browser speech | The original browser path missed self at 175 and 200 and other-employee at 200. All three clarified with no transcript. Experimental PCM missed four of nine, including one out-of-scope response with a transcript. Kept the original encoder and strict reference checks. |
| 3 | Spoken MFA | At 160 words per minute, the standalone reset, variant with “my MFA” and new-phone preface all returned the MFA Recovery source in Chromium. The previous intermittent miss remains unproven as fixed. |
| 4 | Repeated use | Ten rounds of eight questions passed on the incoming build. The script checked response type, citations and availability. Median latency was 16 ms and p95 was 69 ms in this local sample. |
| 5 | Current balance wording | “My leave balance today”, “Can I see my leave balance?” and two quantity questions without “left” clarified. All four returned the leave source after the matching changes. Previous and future periods still require clarification. |
| 6 | Unfinished requests | Trailing “for” and “&” returned a balance. Added incomplete-ending checks and nine regression examples that require clarification with zero lookups. |
| 7 | Policy matching | VPN “log on to” and “SSO + MFA” lacked evidence. Dotted MFA and “two-factor authentication” were out of scope. All four returned the intended citation after normalization. Mixed requests, unsupported conditions and part-time entitlement still abstained in the HTTP sample. |
| 8 | Uncertain voice fragments | The display helper retained partial numbers with “time off” or an apparent self target. The updated voice tests cover these cases and a misheard out-of-scope topic. Unsuccessful clarification for a leave question and numerical out-of-scope replies now withhold the affected transcript. |
| 9 | Delayed browser events | Simulating the clock advancing past expiry before an answer arrived reproduced a stale private display. The client now checks expiry before showing answers or receipts and after microphone permission. All 59 controlled assertions passed, including these three delayed events. |
| 10 | Ticket concurrency and restart | Two sets of 100 concurrent mock confirmations each created exactly one item. Restart recovery and all seven database regression tests passed. |
| 11 | Policy database | The disposable index passed equality, relevance, repair and filtering checks. |
| 12 | Provider failures | Six Gemini fixture cases passed with zero Google API requests. The Python regression suite also covered simulated timeouts, retries and unavailable providers. |
| 13 | Leave service outage and recovery | Zero, fractional and missing balances, timeout, seed restoration and recovery passed. With MCP stopped, the app still returned the annual leave policy citation. After restart, the local service passed its read checks. |

The 31-question HTTP comparison included waves 5–7. The rebuilt candidate passed 122 Python tests and all 11 acceptance cases. The test scripts and examples above cover the measured inputs only. No physical microphone, audible playback, real board, remote CI or full 30-minute wait was part of this run.

**Final retest.** All 40 repeated questions passed in 40.4 seconds on the rebuilt candidate, with a median of 18 ms and p95 of 72 ms. Direct WAV passed 9/9 again. Chromium passed 6/9 again with the same three misses as wave 2. None of the three displayed a transcript, source or balance. This was the baseline for the [fast speech retest](#fast-speech-retest). Use “my leave” for a self balance or type the question. Do not infer missing digits or relax the browser expectations.


## Fast speech retest

The direct WAV and Chromium tests use the same eSpeak NG utterances. A paired in-memory comparison located the difference before employee resolution. At 175 words per minute the first self question had about 12 ms of leading quiet in WAV and 219 ms in the default browser recording, measured at 1% amplitude. Active speech lasted 2,651 ms in both. Adding the measured delay to the clean WAV alone reproduced the two self misses at 175 and 200. Aligning the default browser recordings recovered the 200 self case but still missed the 175 self case. PCM capture alone had missed four cases in the previous investigation. The measurements show sensitivity to timing and the recording format. They do not isolate one specific codec operation.

Chromium now records PCM in WebM where supported. After checking the full duration, the decoder removes only complete 320-sample frames of leading zeros at 16 kHz. No amplitude threshold is used in the app. An initial as quiet as a single PCM quantization step, pauses inside speech and trailing samples are preserved. The recognition prompts, digit agreement rules, employee checks, WAV generator and nine browser expectations are unchanged.

For stereo PCM, automatic stop produced 11,141,200 bytes in the long-clip check. In-browser conversion produced a 1,853,484-byte 16 kHz WAV lasting 28.96 seconds with signal at the end. This used a synthetic tone and a simulated upload receiver. The 5 MiB and 30-second server limits remain in place. The controlled browser suite also verifies that cancellation during conversion prevents a late upload.

**Results.** The first PCM and alignment check passed 9/9. On the rebuilt candidate the direct WAV suite passed 9/9. Chromium scored 8/9 while other tests including WAV inference ran concurrently. The 175 self case clarified with no transcript or record. Six subsequent synthetic captures of that utterance yielded identical decoded samples. The cause of the one intermittent miss was not established. Two consecutive standalone runs of the unchanged Chromium suite then passed 9/9 each. Each run verified self answers with a masked reference and employee source, blocked other employees and clarification for joint questions at 140, 175 and 200 words per minute. The final build passed 123 Python tests, 60 controlled browser assertions and 11 acceptance cases. Physical microphone quality and browsers without PCM support remain unverified.
