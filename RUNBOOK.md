# Helpdesk runbook — setup and test commands

Run commands from the repository root. Select the section linked by your [phase](CONTEXT.md). The phase contract defines acceptance.

## Docker Desktop integration

Use a Git checkout of the reliability branch, native Python 3.12, Git with SHA-256 support and Docker Desktop running Linux containers. Select the local Desktop context. The parent of the checkout must be writable by the current user. Use PowerShell on Windows 11 or Terminal on macOS.

| System | Command from checkout root |
| --- | --- |
| Windows | `py -3.12 -I _tools/check_desktop.py` |
| macOS | `python3 -I _tools/check_desktop.py` |
| Linux control only | `python3 -I _tools/check_desktop.py --linux-control` |

The check extracts the committed revision into a temporary folder. It uses local mode, a random loopback port, an isolated database and a marker file in a directory with spaces to verify the app cannot see the host folder through its read-only speech volume. It exercises the launcher, included unit tests, private MCP permissions, policy and acceptance cases, staff provisioning, concurrent leave approvals, local ticket progress, readiness during an outage, service recovery and data persistence after a full stop. Cleanup removes only the disposable project, its data, local service images and temporary files. Leave Docker running until the final PASS line. No API keys, board submissions, voice weights or microphone are needed. The test covers the Compose stack and host HTTP access. Browser audio and external providers require separate checks.

## Staff workflow tests

See [staff setup](README.md#use-staff-accounts) for account management. In a **disposable local project only**, run `python3 -I _tools/check_staff.py --disposable` after initial startup. It creates E801 and E802, records test leave and resolves one mock ticket. Run it once per database. On Windows use `py -3.12`. The desktop verification above runs this test in its own temporary project.

Run `python3 -I _tools/check_management.py --disposable` once on the same disposable stack for E821–E824. It checks dashboard scope, concurrent HR writes, notification ownership, manager changes, allocation constraints and the mock queue. The desktop check compares staff records across restart. Use `node tests/browser_management.cjs http://127.0.0.1:8012 --disposable` with the actual port for E831–E833. This exercises mobile controls, scoped CSV downloads, a lost HR save reply, ticket progress and persistent inbox state. These tests write synthetic records. Never point them at retained staff data.

For a separate Chromium check, provide Node, playwright-core and Chromium as in the [CI workflow](.github/workflows/reliability.yml). In that same disposable project run `node tests/browser_staff.cjs http://127.0.0.1:8012 --disposable` using the launcher's actual port. The test creates E811 and E812, drops a response after submission, checks recovery, approves the request and verifies the changed balance in chat. If the UTC year has no weekdays left, the live leave scenarios are skipped.

## Startup recovery

Start with the [portable launcher](README.md#quick-start-on-the-reliability-branch). Run `docker compose ps -a` in a clean shell. Expect healthy db, mcp and app, with migrate and indexer exited 0. Inspect `docker compose logs --tail 20 indexer app mcp` locally. Keep logs and expanded Compose configuration private.

| Symptom | Recovery |
| --- | --- |
| Docker unavailable | Start the Linux container engine. Check `docker info` and `docker compose version`. |
| Port already in use | Set an unused `APP_PORT` in this checkout’s `.env` and rerun the launcher. |
| Ollama mount denied | Set an absolute, writable `HELPDESK_MODELS` outside the checkout and share it with Docker Desktop. Create its whisper and ollama subdirectories. |
| Missing provider credentials or stopped native Ollama | For offline operation set `MODEL_PROVIDER=local` and clear `MODEL_NAME`, `EMBEDDING_PROVIDER` and `EMBEDDING_MODEL`. To keep Ollama, use `OLLAMA_BASE_URL=http://ollama:11434` with the [required models](#persistent-model-files). |
| Failed migration or indexing | Correct the configuration and rerun the launcher. Keep the original project name and database credentials. Never remove the data volume to resolve a configuration error. |
| HTTP 503 from /health | Read its component detail and check that service. Rerun the launcher after restoring dependencies. A UTC year change needs a new migration run, which the launcher performs. |
| Slow or unavailable inference | Use local mode on CPU-limited machines. The API waits up to 45 seconds for the question workflow after transcription. A timeout ends the HTTP wait. An in-flight provider call may still finish. |

The liveness endpoint `/live` checks the web process. Readiness at `/health` checks the configured publication, Ollama tags and embedding revision when selected, the authenticated leave service with its current-year demo row, and read access to the configured ticket tables when ticketing is enabled. It does not run paid inference, validate hosted quota, exercise voice or submit tickets. Local startup additionally checks sign-in, VPN citation and leave through the host port. Run `python -I _tools/check_portability.py` for an isolated host setup check.

## Portable first run

For the no-key path use [Quick start](README.md#quick-start-on-the-reliability-branch). The steps below describe manual initialization for model-backed runs.

Use Git, Python 3.12 and Docker with Linux containers and Compose v2 on Windows, macOS or Linux. Use `python3` or `py -3.12` wherever the host command is named differently. Run from the checkout root. Use a dedicated project directory with no existing Compose data. If another checkout has the same folder name, choose a unique `COMPOSE_PROJECT_NAME` in the new .env before starting services. Avoid inherited provider overrides. PowerShell 7.4+ (`pwsh`) works across platforms for the isolated database scripts and model helpers.

```sh
git status --short --branch
docker compose version
python -I _tools/check_context.py
python -I _tools/init_demo.py
docker compose config --quiet
docker compose build
docker compose run --rm --no-deps app python -m unittest discover
```

The initializer refuses to overwrite .env. It creates seven independent secrets, points at a private model folder under your home directory and selects the Compose Ollama hostname. Use `--models "/absolute/path/to/models"` on first run to reuse an external store. Share the ollama subdirectory with Docker only if using Compose Ollama. Manual setup is below. The unit suite needs no provider key or speech weights. Builds may fetch dependencies. To test the database without live inference run both isolated scripts below before adding keys.

```sh
pwsh -NoProfile -File tests/policy_isolated.ps1
pwsh -NoProfile -File tests/leave_isolated.ps1
```

These scripts build random Compose projects and remove their own volumes. Never set DISPOSABLE on the main project. Never use `down -v` on it. Use `docker compose stop` to preserve demo data. Keep .env private and avoid printing expanded Compose configuration.

## Gemini fixture without API quota

From a configured checkout, run `bash tests/gemini_fixture.sh`. The runner uses a disposable Compose database and an in-process Gemini HTTP fixture with its own dummy key. It checks request and response handling, publication and reuse, and all six policy cases against real PostgreSQL. The fixture takes no Gemini quota.

Run `bash tests/gemini_fixture.sh --mixed` for Phase 03 case 1 with live `qwen3:4b` routing and evidence selection and synthetic Gemini embeddings. The local Ollama server must be reachable from the disposable container at the configured `OLLAMA_BASE_URL`. Use the portable provider matrix for checks that require real Gemini embeddings.

## Portable provider matrix

Live requests use synthetic data and may consume quota. Set GEMINI_API_KEY privately in .env. Leave all model and embedding overrides blank. Start with MODEL_PROVIDER=gemini. Each time you change settings repeat these commands, including the separate publication check.

```sh
docker compose config --quiet
docker compose up --build -d --wait
docker compose ps -a
docker compose logs --tail 12 indexer
docker compose run --rm --no-deps indexer
```

Require healthy db, mcp and app and exit 0 for migrate and indexer. If Compose reports an exited one-shot service, inspect its exit code. Check the publication digest, IDs and cutoff for both runs. Expect three document and four calibration calls on an empty profile and zero of both on reuse. Record the outputs locally without credentials. Sign in after every restart. Run the [foundation checks](stages/02_foundation/CONTEXT.md) and [automated checks](#automated-checks) for the baseline.

For the portable local runtime set OLLAMA_BASE_URL=http://ollama:11434. Use the [model setup](#persistent-model-files) once. Check the listed models before pulling anything. Run this from the app network before changing providers.

```sh
docker compose run --rm --no-deps app python -m tests.ollama_probe
```

Require valid JSON within 150 seconds. Compare the printed digests with the original Qwen `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7` and Nomic `0a109f422b47e3a30ba2b10eca18548e944e8a23073ee3f3e947efcf3c45e59f`. Tags can move. Record any difference and re-establish the affected baselines in isolation. Never assume a changed model is equivalent. If using a native server instead, use a container-reachable private URL and skip the Compose Ollama service. Container localhost addresses the container itself.

| Order | Local .env settings before repeating startup | Live check after reuse |
| --- | --- | --- |
| 1 | Gemini default | `docker compose exec -T app python -m tests.policy_live` |
| 2 | MODEL_PROVIDER=ollama, EMBEDDING_PROVIDER=gemini, retain Gemini key | `docker compose exec -T app python -m tests.policy_live mixed` |
| 3 | MODEL_PROVIDER=ollama, blank embedding override and all hosted keys | `docker compose exec -T app python -m tests.policy_live` |
| 4 | Restore Gemini and its key, clear overrides | Repeat step 1 and verify the original publication is reused |

Stop on failure, retain sanitized diagnostics per [handoff](HANDOFF.md), then restore Gemini even if a step failed. For Compose-managed models after the matrix run `docker compose stop ollama` then `pwsh -NoProfile -File tests/policy_isolated.ps1 -Live -StoredModels`. Never have two writers to the model folder. For native recovery set OLLAMA_BASE_URL in the calling shell and use `-Live` alone. Follow the [full contract](stages/03_policy-rag/CONTEXT.md) for the isolated cases and acceptance criteria.

## Local setup

The FastAPI demo uses in-memory E102 sessions and a LangGraph text workflow. The policy branch retrieves Annual Leave, VPN Access and MFA Recovery from a calibrated pgvector index. It checks the selected passage and returns the complete section with a versioned link. The private MCP service reads the current UTC year’s balance for the signed-in employee. Voice uploads use local faster-whisper before the same graph. The browser uses a local voice for employee records or falls back to text.

For a fresh local setup, copy `.env.example` to `.env` and replace all seven database passwords and MCP_SERVICE_SECRET with distinct random values. Set HELPDESK_MODELS with a persistent absolute host path outside the checkout and create its whisper and ollama subdirectories. For local transcription run `pwsh -NoProfile -File tests/prepare_whisper.ps1` with the hf CLI installed. Run the launcher after downloading to load the pinned files into the read-only speech volume. Set a real Gemini key or choose a [provider](ARCHITECTURE.md#model-providers). Shell settings take precedence. For local Ollama, pull `qwen3:4b` and `nomic-embed-text`, set `MODEL_PROVIDER=ollama` and check that containers can reach `OLLAMA_BASE_URL`. Clear unused keys and model overrides. Run `docker compose up --build -d --wait`, wait for app, MCP and db health and check `docker compose logs indexer` for publication. Open [the local demo](http://127.0.0.1:8012/) using the configured `APP_PORT`. Sign in again after an app restart. At the UTC year rollover rerun `docker compose run --rm --no-deps migrate` with the database running.

## Policy publication

Ollama embedding profiles include the model digest and server version. After changing either, rerun the indexer to calibrate the new profile. Older profiles remain available.

After a provider switch run `docker compose up -d`. If indexing fails, correct the setup and run `docker compose run --rm --no-deps indexer`. The next policy request checks readiness again. Login and other routes stay up during indexing. Keep old Markdown files and publish a new version for any change to document text, path, anchor, chunking or document embedding format. Update the manifest and rebuild. Bump the calibration version in `app/catalog.py` for query formatting changes. Use a distinct embedding model ID for incompatible revisions.

## Automated checks

Local verification records are in each phase’s ignored `output/check.md`. Reproduce the checks from the root with the stack running. The last command uses live models and synthetic questions.

```sh
docker compose exec -T app python -m unittest discover -v
docker compose run --rm --no-deps migrate python -m tests.live db
docker compose exec -T app python -m tests.live
docker compose exec -T app python -m tests.policy_live
```

For a four-minute local check, run `docker compose exec -T app python -m tests.repeated_local` with the local provider. The script signs in with its own session, runs 30 rounds of eight questions at about one per second, checks readiness and citations, and reports response times. Use `--rounds 2` for a short check. It never submits tickets.

To check actual session expiry, run `docker compose exec -T app python -m tests.session_lifecycle` against the local provider. Keep the app running for 30 minutes and five seconds. This checks 121 questions on a single login, a 401 after expiry, and a fresh sign-in and balance lookup. Restarting the app during the run invalidates the test session.

For the routing-only switch, set `MODEL_PROVIDER=ollama` and `EMBEDDING_PROVIDER=gemini`, run `docker compose up -d` and append `mixed` to the last command. For local-only checks clear the hosted keys and embedding override, restart Compose and run the full suite. Restore Gemini defaults afterward.

Run `pwsh -NoProfile -File tests/policy_isolated.ps1` for disposable database checks. For a host Ollama server reachable via the shell’s `OLLAMA_BASE_URL` (default `http://host.docker.internal:11434`), repeat with `-Live` to test interrupted publication, recovery and versioned links. Each invocation creates and removes its own project. For Compose-managed weights follow [Persistent model files](#persistent-model-files) instead.

## Persistent model files

The optional Compose service uses the ollama subfolder of HELPDESK_MODELS. The original Windows machine uses `D:/Models/Goaified/ollama`. Set `HELPDESK_MODELS` in the local .env to another absolute host path if needed. Keep this directory outside the checkout and Docker storage. Docker cache, image and volume cleanup leave the bind-mounted files in place. Keep a separate backup for disk loss. Reuse the same root for local speech models under `whisper`.

Run once on a new machine, skipping pulls for models already present. The service has no published ports.

```powershell
docker compose up -d --wait ollama
docker compose exec -T ollama ollama list
docker compose exec -T ollama ollama pull nomic-embed-text
docker compose exec -T ollama ollama pull qwen3:4b
pwsh -NoProfile -File tests/model_storage.ps1
```

On the December 2026 host, Docker had about 3.5 GiB available and mixed inference timed out. Check available memory and model loading before retrying. Use a better provisioned runtime if necessary. A storage check verifies files only. Never run two Ollama writers on the same folder.

For the Compose service use `OLLAMA_BASE_URL=http://ollama:11434`. Keep the service running while using it. With Gemini as the demo default, run `pwsh -NoProfile -File tests/policy_matrix.ps1` to check mixed and local models in separate app containers. If mixed inference fails the matrix skips the local sweep. Record it as untested. For recovery checks run `docker compose stop ollama` and run `pwsh -NoProfile -File tests/policy_isolated.ps1 -Live -StoredModels` to reuse the same files in the isolated stack.

Gemini generation and embedding calls retry once on transport interruptions, 408 and transient 5xx responses. A repeated 503 allows one final attempt after three seconds. Retry starts are limited to a 60-second window per call and the remaining 45-second question budget for interactive requests. A 429 requires an explicit short Retry-After. Longer or unrecognized delays stop the retry. Only operation, status or exception class, and attempt are logged. A retry can incur an additional provider charge.

## MCP and authenticated leave
The app derives the employee from the login session and only submits a canonical self target and current UTC year to the private MCP service. Requests use Streamable HTTP on the Compose network, with a Bearer secret and an eight-second call deadline. The server revalidates access and uses only the leave reader role. Set a unique random MCP_SERVICE_SECRET in .env. Keep both the secret and all database credentials out of Git. The app remains available for policy questions when MCP is stopped.

Run the following commands from the root to check the application, independent database timestamp and self-service authorization. The last command uses its own random Compose project and drops only that project’s fixtures.

```powershell
docker compose exec -T mcp python -m tests.private_live
docker compose run --rm --no-deps migrate python -m tests.leave_live live
pwsh -NoProfile -File tests/leave_isolated.ps1
```

With Bash, run the isolated checks before any live provider calls. A clean run must pass the unit suite, the endpoint dispatch and fixture checks, the policy check with MCP stopped, and the direct MCP credential and role checks. The fixture run uses stub model responses with real PostgreSQL and private MCP HTTP. Its timeout is injected at the lookup boundary. The suite restores the E102 fixture and MCP before checking the private endpoint again.

```sh
docker compose config --quiet
python3 -I _tools/check_context.py --evidence
bash tests/leave_isolated.sh
```

For the full acceptance run, verify the selected provider and use `bash tests/leave_isolated.sh --live`. It repeats the isolated checks, starts the normal app with no host port, runs cases 4–5 and the independent timestamp comparison, publishes a real index, then stops MCP and repeats cases 4 and 1. It restarts MCP and verifies a successful private read before cleanup. The live branch uses the provider configured in Compose. For local inference set `MODEL_PROVIDER=ollama` and a container-reachable local `OLLAMA_BASE_URL`, clear hosted credentials and embedding overrides, and check that Qwen and Nomic are already installed. Record the provider, commands and observed outcomes in the [Phase 04 evidence](stages/04_employee-mcp/CONTEXT.md#outputs). Repeat the prerequisite checks affected by any implementation change before advancing the phase map.

## Voice checks

The app reads small.en from /speech/small.en. Use localhost with a microphone and browser speech synthesis. Typed questions work without a microphone or model. The server rejects uploads above 5 MiB or 30 decoded seconds and does not save recordings. Only the released answer is spoken. A local English voice is required for leave records.

For a paced Linux speech regression, install the eSpeak NG shared library on the host and use the current app image with the mounted Whisper model. Run the following from the project root with the app running.

```bash
python3 tests/voice_paced.py generate | docker compose exec -T app python -m tests.voice_paced check
```

Expect self, blocked and clarify to pass at 140, 175 and 200 words per minute. The generator streams fictional en-US audio through the decoder and shared normalization. Results can vary with voice and library versions. This test does not check provider dispatch or audible playback.

For Linux end-to-end browser speech, run `node tests/browser_voice.cjs` from the worktree with the running local provider, the pinned model, eSpeak NG, Python 3 and Node with Playwright and Chromium. If Chromium is installed outside Playwright, set `CHROMIUM_PATH` to its executable. The test uses a temporary browser profile and synthetic in-memory audio. It checks the nine paced utterances after browser encoding. A nonzero exit reports missed expectations. Expect all nine cases to pass on the tested Chromium configuration. The app prefers PCM in WebM when available and otherwise uses the browser default. For recordings over 5 MiB the browser converts the entire clip to a 16 kHz PCM WAV before upload. The server checks duration before skipping whole 20 ms frames of digital silence at the start. See the [paired audio investigation](QA-RELIABILITY-FOLLOWUP.md#fast-speech-retest).

For the controlled UI test on other machines open the localhost demo in a disposable browser tab, inspect [the test script](tests/browser_ui.js), then run the full expression as a browser developer tools snippet. Expect `PASS 60 browser assertions`. Close that tab afterward. The Windows wrapper depends on the original machine's agent-browser launcher. Windows System.Speech fixtures require a Windows host.

For physical checks, prepare Whisper with the hf CLI and PowerShell helper, publish the index, and verify that typed MFA and leave requests return their sources. In the browser, select a physical microphone and verify the output device and an installed local English voice. Sign in and start with [case 3](TASKS.md) to confirm capture, citation and audible output. Use **Stop and ask** to submit or **Cancel recording** to discard. Verify cancellation releases the microphone without an upload, and deny the site microphone permission once to verify typed fallback. Restore permission, then run the remaining [Phase 06 checks](stages/06_voice/CONTEXT.md#check), using the synthetic phone number from the case list. Record observations without saving audio, raw transcripts or request bodies.

On Linux, the physical playback preflight worked in a disposable Brave profile with `--enable-speech-dispatcher` and the host's eSpeak NG voices. If your Chromium-based browser exposes no local English voice, check that Speech Dispatcher lists one with `spd-say -L`, then use that flag in a separate test profile for the localhost demo. Confirm you can hear a short test phrase before starting model requests. [Chromium Speech Dispatcher switch](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/content/public/common/content_switches.cc)

On Windows, `pwsh -NoProfile -File tests/voice_live.ps1` sends synthetic speech to the local app using its selected routing and embedding providers. `pwsh -NoProfile -File tests/browser_ui.ps1` uses the dedicated project Edge launcher and simulated network, mic denial and speech. These checks supplement manual recording and listening. Follow the [physical audio checks](stages/06_voice/CONTEXT.md#check).

## Ticket checks

For a legacy checkout, run `python3 -I _tools/init_demo.py --add-ticket-password` once. This only adds a missing key. If an existing key is blank, supply a distinct random password privately. Without a ticket password the app continues serving questions with ticket offers disabled. Recreate services with `docker compose -f docker-compose.yml up --build -d`. The default app uses the local mock.

Rebuild and rerun migrations before serving upgraded tickets. If the migration reports overlapping active destinations, inspect existing claims for the same topic, account and board across previous hostnames. The migration preserves all rows and defers the new unique index in this case. Application locking still prevents new equivalent previews. Resolve existing claims using verified outcomes and rerun migration to install the index. Never clear an uncertain submission on the basis of a timeout.

Run `bash tests/ticket_isolated.sh` on a Docker host. It generates isolated credentials, uses a fresh database and deletes only its disposable project. It runs a legacy migration, upgrades twice, checks privileges, sends 100 HTTP confirmations per provider with a counting board stub, simulates a lost response and restarts PostgreSQL. It then runs the database regressions in `tests/ticket_regression.py`, including forced reference collisions, late expiry, account renaming and recovery after a failed read. Use `python -m unittest discover` in the app container for the unit suite. For browser tests in a separate disposable project start the database, run migrations and run `docker compose -f docker-compose.yml run --service-ports --no-deps --rm -e DISPOSABLE=yes app python -m tests.ticket_live serve`. Use the published loopback page. Run `tests/browser_ui.js` and `tests/browser_tickets.js` in separate fresh tabs. The latter confirms a synthetic mock ticket. Stop the fixture before removing the disposable project.

### Authorized board run

Use a separate persistent test project with synthetic data, an approved test account and a board without downstream automations. Verify the intended user's board access first. Set MONDAY_API_TOKEN, MONDAY_ACCOUNT_ID, MONDAY_BOARD_ID and MONDAY_HOST privately. Use the exact account host such as `example.monday.com` without scheme or path. Keep credentials out of Compose output and recordings. The app pins [API version 2026-10](https://developer.monday.com/api-reference/docs/api-versioning).

```sh
board() { docker compose -p hrboardcheck -f docker-compose.yml -f monday.yml "$@"; }
board config --quiet
board up --build -d
board ps -a
```

After Phase 07 passes on the same commit, review the displayed board and synthetic title, then confirm once. Open the receipt link as the authorized board user. Compare the exact item, title and reference. Replay the same confirmation with its original handles in a controlled client and independently verify one matching item. Keep all handles private.

Check status after a timeout. For stale sends wait at least two minutes, then run `board exec -T app python -m app.tickets` to reconcile using read-only board queries. The command can finalize verified results locally. A missing mutation ID, conflicting matches or incomplete scan requires operator review. A matching public title alone is insufficient. Preserve the volume and investigate the original operation before considering any new attempt. Do not resend, delete unresolved rows or switch projects to bypass the block. Stop with `board stop` on every exit. Keep the same project name and credentials for recovery.

## Phase 4 upgrade and recovery

Keep a private backup of the current code revision, settings and database before changing an existing deployment. Freeze writes including CLI operations, stop the app and worker, leave PostgreSQL running and use a private path outside the checkout. On Linux, use a restrictive umask and run `docker compose exec -T db pg_dump -U postgres -Fc helpdesk > "$BACKUP"` with a new backup filename. Save roles privately too. Validate with pg_restore in a separate empty PostgreSQL 16 project with vector and the same roles. Compare ordered snapshots of all tables including IDs, timestamps, balances, keys, tickets, notices and audit rows. Do not print private values. Retain the original data volume. Never run old writers beside the upgraded stack.

Run the launcher on the restored copy first. Migration 007 checks the legacy calendar, route, backing balances and slot consistency in one transaction. If it fails, reconcile the reported discrepancy on a copy and repeat. Before reopening writes a rollback can use the verified old code and restored backup together. Once writes resume, freeze and preserve the new data and reconcile forward by operation ID. Never overwrite newer events with a pre-upgrade dump.

Run `docker compose --profile workflow exec -T leave-worker python -m app.leave_worker --health` for last finish, failures and lag. Check logs after any failure or two missed ticks. Use `--once` in place of `--health` to catch up. Grants use the UTC year. Clear missing setup before accepting new requests. A failed employee transaction rolls back independently. Effective expiry still applies without a tick.

In a disposable clone run `bash tests/leave_upgrade.sh` to restore a synthetic Phase 3 database and check legacy and repeated migration. The test checks the legacy SQL against the pinned Phase 3 checksums before loading fixtures. On a fresh local mock stack run each of `ledger_live`, `leave_races` and `leave_recovery` once with `docker compose run --rm -T --no-deps -e DISPOSABLE=yes migrate python -m tests.NAME`, replacing NAME with the module. These create fictional staff and simulated future-year entries. Then run `node tests/browser_leave.cjs http://127.0.0.1:8012 --disposable` with the actual test port. For local synthetic staff speech use `python3 -I tests/staff_speech.py --disposable E741` with an unused ID and the pinned speech volume.

## Employee lifecycle upgrade and recovery

Stop all older app, MCP, job and operator writers before migrating. Keep a protected database dump, role configuration, private settings and matching previous source. Verify the dump in an isolated database first. PostgreSQL role changes can persist separately from schema changes. Run `python3 -I _tools/init_demo.py --enable-workflow` for existing staff installs to add a distinct WORKER_DB_PASSWORD, then `python3 -I start.py`. Keep worker credentials separate from the workflow writer. Check `docker compose --profile workflow exec -T leave-worker python -m app.leave_worker --health`. On failure keep writers stopped and restore the matching database, roles and configuration together before restarting the matching release. Never run older writers against an upgraded database.

Follow [staff setup](README.md#use-staff-accounts) for keys. A lost response requires checking the operation and rotating the key if issued. Use the same CLI with `promote` for an existing active employee or `allocate` for a missing annual grant. Both require a revision. For emergency revocation use `disable` with the employee ID, fresh operation UUID and `--reason departure`. Bootstrap replacement HR if necessary. A scheduled cutoff is the first inactive midnight UTC. Immediate exits retain charges for today. Review blockers, reassign reports and pending routes, settle leave and custody, and complete clearance before closing. A stopped worker delays notifications and materialization. Access still ends at cutoff.

Use synthetic data only. Upload single PNGs up to 5 MiB and 8 million pixels. Private versions and temporary uploads are in PostgreSQL. Protect backups and downloaded files as carefully as keys. Local native tests require Pillow 11.3.0 in addition to the application requirements. Run the workflow tests in .github/workflows/reliability.yml only against a fresh disposable project with local providers. Add `--speech` to browser_lifecycle.cjs when the local Whisper model and speech fixtures are available.

## Attendance upgrade and recovery

Follow the lifecycle backup and isolated restore procedure above. Drain all previous app, worker, operator and migration processes. Rotate database credentials for retired writers before cutover. Preserve the original configuration with the matching backup. With workflows enabled, run `python3 -I start.py` and check app health and worker readiness. Confirm `SELECT attendance_ready(),version,installed FROM attendance_install` as the migrator. Expect true and version 6. Check the original timestamp after every replay. Disabling workflows keeps the records and revokes attendance grants.

Attendance starts at the first installation timestamp. Verify existing staff and leave totals before and after migration. Keep old binaries stopped. On a failure restore the matching database, roles, credentials and source together. A lost response can be retried with the exact confirmation while authorized. Check attendance history before starting a new operation.

Run `bash tests/attendance_upgrade.sh` and `bash tests/attendance_fixture.sh` on an isolated Docker host. The latter creates a temporary project with its own clock and credentials. Add `--browser` with Playwright Core and Chromium installed. Use `ATTENDANCE_TEST_PORT` to select an available loopback port. Never use the clock fixture for deployment.
