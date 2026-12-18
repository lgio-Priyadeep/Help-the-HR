---
kind: stage
phase: "07"
---
# 07 Verification — run acceptance and package

## Inputs

Apply the [shared handoff rules](../CONTEXT.md).

- Working: `../06_voice/output/check.md` and the working app.
- Reference: [MVP.md](../../MVP.md) and all 10 cases in [TASKS.md](../../TASKS.md).
- Use the [provider matrix](../../ARCHITECTURE.md#model-providers), the 05 regression command and provider results, 06 setup notes and audio equipment, and 03 live prerequisites. Read the 02–06 check instructions in the original workspace. Use only candidate files and local setup for execution.
- Load one check at a time from [02](../02_foundation/CONTEXT.md#check), [03](../03_policy-rag/CONTEXT.md#check), [04](../04_employee-mcp/CONTEXT.md#check), [05](../05_guardrails/CONTEXT.md#check) and [06](../06_voice/CONTEXT.md#check). Use the [runbook](../../RUNBOOK.md) to draft reproducible commands.

## Process

1. Draft `README.md` with requirements, clean startup, first-run indexing and STT, demo login, test commands for every check repeated below and the 10 questions. Include copyable `.env` snippets with placeholders for secrets and provider-specific setup, local service secret generation, key and download requirements, override cleanup and Compose configuration changes. Clear conflicting shell settings. After editing `.env`, run `docker compose up -d`, ensure the indexer completes for the selected profile and verify the effective non-secret model settings. A plain `docker compose restart` does not reload changed environment variables.
2. Before each commit inspect staged paths and contents locally. Block real credentials, local environment files other than placeholder templates, recordings, local `stages_audit/` notes and phase-local `output/` files, and ensure `.env.example` is included in the candidate tree. Commit the candidate locally. Check the exact candidate tree and its history for local evidence, secrets and recordings before testing. Run the full Check below on that revision. Compare the first run to TASKS, since observed answers are still pending. Add observed answers, citations, voice results and live versus mocked coverage to the README and label the observed case 4 timestamp as run-specific. Commit the completed candidate. Repeat the history inspection and Check on the completed revision and compare with the README for factual agreement. Record observed optional-provider coverage from the first run and flag any changed coverage for correction and retest. Keep the passing baseline’s commit ID and evidence separate from bonus attempts. Reuse that evidence only for the unchanged baseline with valid prerequisites.
3. Only after this baseline passes, implement the optional local mock `create_ticket(summary)` if time permits a full retest. Use a separate authenticated UI action with a server-redacted preview. Verify zero calls on cancel or missing confirmation and one call with that same redacted summary on explicit confirmation. Bind confirmation to the session and stored preview. Reject tampering, expired sessions and replay, including double submission. Return a synthetic reference without external action or model dispatch. Update the README with bonus setup and checks. Repeat step 2 including ticket checks for any bonus candidate. If unsuccessful discard the bonus candidate from consideration, restore the verified baseline with its evidence and identify it as the submission revision.

## Outputs

Completed `README.md` and phase-local `output/check.md` identifying the final passing commit and bonus inclusion. Keep this check outside the tested commit. Only that revision may advance.

## Check

### Default stack

Use a fresh checkout with the previous demo stack stopped to free host ports, isolated Compose resources and empty project data volumes for each candidate. Follow the README, repeat 02 including its isolated ingress tests, repeat the database role checks from 03 and rerun the 05 suite. Repeat all isolated checks from 03 with their specified providers. Repeat all 04 checks, including actual database roles, keeping outages and balance changes isolated from the candidate stack.

Run all 10 cases in the [05 matrix](../05_guardrails/CONTEXT.md#check) live, with the real adapters and seeded services. Verify statuses, source identities and branch isolation with request-scoped counters, without forcing retrieval scores or model responses. Case 8 may have no hits live. Require the TASKS outcomes on default Gemini, including real microphone and audible playback for 3 and 10. For case 4 repeat the 04 timestamp check against this checkout’s seed. Require 12 days and the same source label across runs. Repeat the full 06 check, including visible redacted transcripts and local playback fallback. Run ticket checks if included. Before stopping this stack, repeat the 03 live switch sequence on its existing volumes, including the routing-only change and return to Gemini. Separate cold starts cannot prove index reuse. Stop the stack.

### Local and optional providers

Follow the README’s keyless Ollama setup in a separate fresh Compose project with empty volumes and no hosted keys in the shell or configuration. Repeat the 03 reserved paraphrase and Ollama text cases 1–3, 6 and 8 with working citations for answers. Verify the selected Ollama profile and absence of hosted model calls. Compare citation identities against the Gemini run for the same documents.

Then, for each other hosted provider with a key available before isolation, clear stale provider settings and configure only its key and matrix settings in this second project and require cases 1 and 8, using the selected provider for routing and evidence. Use OpenAI and OpenRouter with their respective default embedders. Reuse the Ollama embedding profile for Groq and Anthropic. Verify the effective models after every switch. If case 8 yields no hits, skip evidence selection and verify the evidence model on case 1. Mark providers missing optional keys as `contract-only` after their 05 checks pass.

### Exit conditions

A failed attempted live check fails the candidate. Record which checkout and provider were tested for each result. Keep sensitive request and response captures out of this record. Verify synthetic data only and no credentials or recordings in the tracked files or history to be published. On every exit stop the Compose projects started by this check, including the second project. Leave unrelated services alone.
