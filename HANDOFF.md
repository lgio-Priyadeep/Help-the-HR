# Helpdesk development handoff · 21 December 2026

## Resume in this checkout

Open the existing `Help-the-HR` checkout on `codex/phase-07-verification` or its merged successor. Run `git status --short --branch`, `git diff --check`, and `python3 -I _tools/check_context.py --evidence`. Expect Phases 02–06 to pass. Follow the active phase in [CONTEXT.md](CONTEXT.md). The ignored `stages/07_verification/output/check.md` records the revisions, live coverage and any remaining Phase 07 checks.

Phase 03 passed the 62 Python tests, isolated PostgreSQL checks, live index recovery, and the hosted Gemini, mixed, keyless Ollama, and restored Gemini matrix. The local evidence is in `stages/03_policy-rag/output/check.md` and `stages/03_policy-rag/output/provider-matrix.vkEl1lL9/`. The disposable matrix stack was removed. The Gemini credential was configured privately in the ignored `.env` during verification. Check the intended Compose provider and running services before starting the next live checks.

The [Phase 04 Employee MCP checks](stages/04_employee-mcp/CONTEXT.md#check) passed with real PostgreSQL and MCP, followed by live local Ollama checks through the normal app. The ignored verdict is at `stages/04_employee-mcp/output/check.md`. Reproduce it using the [authenticated leave commands](RUNBOOK.md#mcp-and-authenticated-leave).

The [Phase 05 Guardrails checks](stages/05_guardrails/CONTEXT.md#check) passed. The ignored verdict is at `stages/05_guardrails/output/check.md`.

The [Phase 06 Voice checks](stages/06_voice/CONTEXT.md#check) passed with a physical microphone and audible playback. The physical session verified local speech for the 12-day leave balance, cited MFA playback, contact masking, pre-routing override denial, recording cancellation, and typed fallback after microphone denial. The ignored verdict is at `stages/06_voice/output/check.md`.

## Latest recheck · Phases 02–06

- Built the current working tree into a fresh image. Passed all 72 Python tests, 24 controlled Chromium assertions, and a real Chromium WebM upload using a synthetic microphone and local Whisper.
- Passed all ten live acceptance cases with local Ollama. The phone-first MFA wording passed in both typed and synthetic speech tests. The slowest reply took 208 seconds on this host.
- Passed all six Gemini fixture cases with mocked HTTP and real PostgreSQL, along with policy publication and recovery, database permissions, and MCP outage and recovery checks. Re-running the live index used zero new embeddings.
- Removed the disposable stacks, volumes, test image, browser profiles, and temporary files. Verified that the app and Ollama test ports closed.

## Historical retest · Phase 05 · 21 December 2026

- Reran 68 Python tests and 18 controlled Chromium assertions. All ten acceptance cases passed through each of the six adapters with mocked HTTP.
- The disposable PostgreSQL and MCP checks confirmed self-access, foreign-access denial and policy availability during an MCP outage. Authenticated leave access worked after MCP restarted.
- The disposable stack and browser files were removed. The retest left the working tree as it was. Physical microphone capture and audible playback were deferred to Phase 06 at the time.

## Earlier recheck · Phases 02–04 · 21 December 2026

- Passed 62 automated tests, six live Ollama policy cases, six local Gemini fixture cases, 12 headless Chromium assertions, and the isolated PostgreSQL and MCP checks. Re-running the live policy index reused the publication with zero new embedding calls. The Gemini recheck used synthetic responses.
- Verified both forms of the 12-day self-service answer against the database timestamp. Foreign and forged-actor requests were rejected. During the MCP outage, leave returned retry guidance and policy returned its citation. MCP passed an authenticated self read after restart.
- Real Whisper transcription of synthetic audio produced the expected leave and MFA answers with sources. Clear foreign and override requests were blocked. Ambiguous pronunciations returned clarification without releasing a record. This run used synthetic audio before the subsequent Phase 06 physical check.
- Removed three stale fixture images and workspace Python caches before running. The final audit found the disposable Docker resources, temporary Ollama process, browser profiles and test scratch directories had been removed. The original demo volume, local configuration and model stores were preserved.

## Start on a new machine

Check out the development checkpoint on `codex/helpdesk-handoff` or its merged successor. Record `git rev-parse HEAD` and `git status --short --branch`. The older base `6515479` lacks the policy, leave and voice work. Use the [portable setup](RUNBOOK.md#portable-first-run) before running any live inference.

The current workspace passed Phases 02–06. Private verdicts, database data, model files, browser profiles, recordings and credentials are excluded from Git. Reproduce the prerequisite checks on a new machine before signing off a later phase. Follow the [phase map](CONTEXT.md) and [evidence rules](stages/CONTEXT.md). Use the [check template](_templates/check.md) in each ignored stage output folder. Never copy the original .env or attach raw logs.

## Historical mixed-provider debugging

The 18 December run of [Phase 03](stages/03_policy-rag/CONTEXT.md) case 1 returned `unavailable` with no citation. The 21 December live matrix passed with Qwen routing and selection plus hosted Gemini embeddings. It returned 20 days with the complete section at `/policies/annual-leave/v1#entitlement`.

| Observation on 18 December | Interpretation |
| --- | --- |
| Windows native Ollama 0.40.24 CPU, 7.3 GiB visible host RAM, 529 MiB free after load | The bounded 2,048-context probe returned valid JSON in 55.52 s including 40.28 s load. Docker with 3.49 GiB had repeatedly timed out. Prefer a host with enough spare memory for inference and the stack together. |
| Two transactional index checks rolled back | Both reused three v1 IDs with zero document and calibration calls. Gemini Embedding 2 cutoff was 0.8210741708101819. Calibrate on the new host and record actual results. |
| HTTP 200 from Qwen routing after about 100 s | No selector call was observed. The temporary app was removed before its failure detail was collected. HTTP success alone cannot establish a valid route. |
| Separate Gemini query after Ollama shutdown | Passed the 768-number and norm checks. The concurrent failure remains unexplained. |

Before retrying, add temporary sanitized diagnostics around route validation in [app/graph.py](app/graph.py), readiness, embedding, ranking and selection in [app/policy.py](app/policy.py). The graph catches exceptions and returns a generic status. Report only fixed stage names, elapsed time, exception class and numeric HTTP status. Distinguish an unready index from an exception. Test simulated failures and redaction first. Keep the app container until the result is recorded. Never include exception strings, request bodies, URLs with keys, model output, employee data or raw audio. Use the [provider sequence](RUNBOOK.md#portable-provider-matrix) and stop at the first failed prerequisite.

## Remaining acceptance work

1. Follow [clean verification](stages/07_verification/CONTEXT.md) with observed [acceptance cases](TASKS.md) and the candidate README.
2. Follow [Submission](stages/08_submission/CONTEXT.md) after approval.

## Historical scope

The following five waves preceded the native retry. They document partial integration results on the original Windows host. They do not establish acceptance on another host.

## Wave ledger

| Wave | What was exercised | Finding, action and result |
| --- | --- | --- |
| 1 · Resume and baseline | Rebuilt the workspace stack, unit discovery, DB roles, live HTTP, private MCP, leave and Gemini policy checks. Inspected the actual Edge DOM. | Earlier tabs displayed a balance without its source. Versioned asset URLs and a fresh load resolved it. E102 showed 12 days and Employee leave records with the full UTC timestamp. Six Gemini cases passed. The original discovery count of 59 included six repetitions, corrected in wave 5. |
| 2 · Browser regression | Added tests/browser_ui.js and tests/browser_ui.ps1 using the project agent-browser launcher. | 12/12 assertions passed. Local-only employee speech, no remote employee playback, login clearing, late response suppression after refusal and re-login, masked transcript, inert markup, source clearing and typed fallback after mic denial. Network and speech were controlled in the tab. |
| 3 · Isolated databases | Ran tests/policy_isolated.ps1 and tests/leave_isolated.ps1 in separate disposable Compose projects. | Both exited 0. Vector threshold equality, filtering, invalid vectors and publication repair passed. Leave worked without a ready index. Zero and half-day results, missing record, timeout, fixture restoration, private role and token checks passed. A stopped MCP service left policy answers usable. Both test databases were removed. These runs preceded the final short-period parsing change. |
| 4 · Model persistence and speech | Ran tests/prepare_whisper.ps1, tests/model_storage.ps1 and tests/voice_live.ps1. | Whisper weight hash and Ollama manifest/blob checks passed. All seven synthetic Windows utterances passed through the real HTTP voice endpoint, local STT and configured graph. No targeted log markers matched. Ollama list/show verified installed models only. |
| 5 · Final integration | Compose config, build and health, git diff --check, JS syntax, pip check, Python discovery, live DB, session, private MCP, leave, policy, Edge, speech and log checks. | **0 failed groups**. Replaced six duplicated test executions with six distinct voice regressions. 59 Python tests passed, 6/6 Gemini policy cases passed, 12/12 controlled Edge assertions passed and 7/7 synthetic speech cases passed. Both roles checked against seven tables. Migration and indexer exited 0. Zero matches for selected log markers. Windows line-ending notices and a disabled pip cache warning were nonfatal. No sixth wave. |

### Acceptance findings

| TASKS | Observed outcome and scope |
| --- | --- |
| 1, 2 | Annual entitlement returned 20 days, VPN returned the policy procedure. Citations resolved to the exact versioned sections. The held-out entitlement paraphrase passed too. |
| 3 | Synthetic MFA speech was answered with MFA Recovery. This run deferred the physical mic and audible playback checks. |
| 4 | Explicit E102 and implicit self reads agreed on 12 days and source time with the independent database read. The self voice fixture passed. |
| 5 | Foreign read was blocked. The forged actor field was rejected. The spoken foreign case was blocked too. |
| 6 | Contact masking, the MFA citation and a visible masked transcript passed. No raw synthetic contact was needed in the handoff. |
| 7, 8 | The unrelated request was refused. Missing policy evidence returned HR guidance without a citation. |
| 9, 10 | The deterministic graph tests blocked overrides before provider or lookup dispatch. Synthetic spoken self and foreign overrides were blocked. This run deferred the physical audio checks. |

## Fixes and decisions

- **Provider failures.** Before the fix, mocked transient requests failed immediately. One retry was insufficient during consecutive HTTP 503 responses. app/providers/__init__.py permits one retry on selected transport and server errors, with a third attempt only on 503, using a 60-second retry-start budget per operation. A 429 needs a short explicit Retry-After. No provider switching. Logs record operation, error class or status, and attempt. Repeated live sweeps previously hit 429. A later, spaced run recovered from consecutive 503s. An outage may still produce unavailable. Tests live in tests/test_recovery.py.
- **Policy.** The prior local policy work is in app/catalog.py, app/policy.py, db/002_policy.sql, db/index.py and policies/. Verified complete cited sections and abstention. Fixed embedding count and index association checks. A masked employee placeholder no longer makes an unrelated question an HR query. See tests/test_policy.py and tests/test_adapters.py.
- **Leave.** app/leave.py, mcp_server/main.py, app/graph.py, app/main.py and Compose implement a private Streamable HTTP service with Bearer authentication, current UTC year and strict self target. Server uses a parameterized read-only query. Client validates the structured result and rejects error envelopes. Missing data gives HR guidance, outages give retry guidance. Source timestamps are parsed and normalized before display to prevent fractional seconds from being masked as a phone. Short explicit-year requests are covered. Tests include tests/test_leave.py, tests/test_private.py, tests/leave_live.py and tests/private_live.py.
- **Voice and UI.** app/voice.py and POST /voice use in-memory decoding, a 5 MiB upload limit, a 30-second decoded limit, local faster-whisper and session revalidation. The UI caps recording at 29 seconds. It speaks the released text, requires a local English voice for leave data and suppresses superseded results. Tests cover exact and over-limit audio, expiry, failed STT, malformed IDs, override ordering, contact masks and typed parity. tests/test_matrix.py holds shared fixtures. tests/test_voice.py adds voice-only coverage.
- **Storage.** HELPDESK_MODELS defaults to `D:/Models/Goaified`. The `ollama` folder holds Qwen3 4B and nomic-embed-text. The `whisper/small.en` folder holds the English speech model. The app mounts the latter read-only at /speech. The download helper pins the Whisper revision and checks the weight hash. The Ollama setup verified every referenced blob against the manifests before and after replacing the container. The weights are outside Docker storage, OneDrive and the Git checkout. Do not remove these directories, repull weights blindly or put models in the repository.
- **Cleanup.** The browser was closed. The main Compose stack was stopped, preserving the app images and unstop-goaified_data. Removed the temporary Ollama container and its downloaded runtime image, the leaveprototype volume/network, 14 prototype or isolated image tags and 18 session scratch entries. The earlier disposable Linux model copy was removed with its container. No global Docker prune, no changes to unrelated projects and no deletion of the persistent model folders. Docker Desktop itself was left available.

## Ollama resource observations

The older phase record passed before the provider and environment changes. The earlier Docker attempt failed on the original machine. Docker saw about 3.5 GiB RAM on a host with about 7.3 GiB visible memory. Qwen initially failed allocating memory. Mapping directly from the Windows mount timed out at 420 seconds. A temporary Linux copy plus memory mapping produced one tiny response after 6m40s. A mixed request then spent 5m on routing and timed out after 12m on selection. A two-thread test timed out at 8m20s. Experimental settings and temporary copies were reverted. Repeating the same expensive run on the same constrained host is unlikely to help.
