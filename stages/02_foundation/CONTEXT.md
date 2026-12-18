---
kind: stage
phase: "02"
---
# 02 Foundation — boot the local app

## Inputs

Apply the [shared handoff rules](../CONTEXT.md).

- Working: Phase 01 is complete in [the phase map](../../CONTEXT.md).
- Reference: [ARCHITECTURE.md](../../ARCHITECTURE.md), [SCHEMA.md](../../SCHEMA.md), [MVP.md](../../MVP.md), and cases 4–5 in [TASKS.md](../../TASKS.md).
- Local setup: Docker Compose and a local, untracked `.env` with the selected settings from `.env.example`. Use placeholders in tracked files.
- Use [local setup](../../RUNBOOK.md#local-setup) and [foundation checks](../../RUNBOOK.md#automated-checks). Recheck current mounts, build contexts and roles against the running stack when they change.

## Process

1. Set up FastAPI, the browser shell, and a minimal LangGraph path through normalization, typed routing and response release. Require a verified demo session on question endpoints. Use a single app worker with an in-memory `demo_session` store, a fixed E102 demo login, expiring opaque HttpOnly cookies and no session SQL. Reject missing, expired or unknown sessions. Never take the actor from login or question fields supplied by the client. Return `unavailable` for unwired branches.
2. In `.gitignore` exclude local `.env`, recordings, `stages_audit/` and phase-local `stages/*/output/` while keeping `.env.example` eligible for tracking. Use `.dockerignore` or narrow build contexts to exclude secrets, recordings, Git history and local evidence. Keep these files out of source mounts and pass only required settings to each service. Bind the browser service to loopback and keep database and MCP ports private. Add Compose with a configurable host port, `.env.example`, health checks, migrations for the schema’s policy and employee tables and repeatable seeds. Seed E102 and E103 and the case 4 balance for the current UTC year (20 allocated, 8 used). Preserve `updated_at` on unchanged reruns. Rerun seeds at year rollover. Establish the app’s policy-read role, the MCP leave-read role, and a separate migration/ingestion role.
3. Set up the shared provider factory with the Gemini default and the environment settings in [ARCHITECTURE.md](../../ARCHITECTURE.md). Treat blank optional model settings as unset in app and indexer. Still require selected credentials and any mandatory separate embedder. Stub routing and embedding until 03.
4. Before enabling any live question processing, apply the architecture’s Normalize and Release contracts. Count Unicode code points before masking or truncation. Return `clarify` for empty or whitespace-only questions or more than 2,000 characters. For bounded input block overrides with `blocked` before target checks. Keep spoken forms and typed IDs subject to the same token boundaries. Never extract E102 from E1023 or XE102. Use `E` plus three ASCII digits for canonical demo IDs. For both channels, normalize spoken phone digits in phone context and mask whole contact details before extracting targets. Read the full ID including trailing spaced digits or digit words. Normalize “E 102” and “E one zero two” to E102 and reject longer IDs as ambiguous. Retain validated targets server-side and replace IDs in provider text with a neutral reference that preserves balance intent. Mask PII and suppress raw request logging.
5. Count distinct targets after resolving explicit self references and canonical IDs. Only count references to the subject of the lookup. A malformed, incomplete or uncertain target stays ambiguous even alongside a valid self reference. “My phone number” does not identify a leave target. Repeating E102 or referring to the same actor as “my” and “E 102” is one target. Do not infer a balance request from an ID alone. Return `clarify` for ambiguous references (including multiple distinct targets) and `blocked` for a single foreign target before dispatch.
6. Accept only the declared intent field and enum from the router. Reject extra target, year, tool or argument fields as invalid routing. Map refusal to `out_of_scope` and clarification to `clarify`, and return `unavailable` on invalid routing or provider failure.
7. Redact text and source metadata before release. Only `answered` carries sources. Build each result from fresh request state. Clear stale answers and links on rejection or failure. Only the latest request in the current login may update the UI, across both input modes. Use plain text rendering and allow only validated local citation links. Do not return raw inputs in validation errors or persist them in graph traces.

## Outputs

`.gitignore`, `app/`, `tests/`, `db/`, `docker-compose.yml`, `.env.example`, and `output/check.md`.

## Check

From the repository root, run `docker compose config --quiet` and `docker compose up --build -d` using local demo configuration. Verify app and database readiness, rejection of unauthenticated question requests, successful E102 login, and stable fixture rows after running seeds twice (including 12 remaining days). Try selecting E103 at login. Require rejection or the fixed E102 identity. With spies verify overrides never dispatch, IDs and PII stay out of model payloads, and expired sessions fail. Test empty and whitespace-only input and 2,001 code points for `clarify`. Use a harmless 2,000-code-point control containing a supplementary character and verify routing. Check unknown cookies, an incomplete second target (“How much leave do E102 and E10 have?”), malformed targets E1023, XE102, “E 102 3” and “E one zero two three” (all `clarify` in case 4), foreign targets and the digit-word forms of cases 4–5. Require no provider or tool call for pre-routing rejections. Test two distinct valid targets together for `clarify` and no dispatch. Check Gemini defaults with `MODEL_PROVIDER` unset and again with all optional model settings blank. An unknown provider must fail configuration.

Verify the ignore rules with sample paths, and confirm `.env.example` can be tracked. Verify only the app port is published on loopback. Check build contexts and container mounts for excluded files. Check the app’s actual database connection and the configured MCP role. Neither may own application tables or inherit administrative or write privileges. Require app reads of policy tables only and MCP reads of `leave_balance` only. Test allowed reads, denied cross-role reads and effective write permissions on application tables without modifying demo data.
