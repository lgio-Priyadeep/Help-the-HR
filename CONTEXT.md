---
kind: pipeline
active: "02"
---
# Helpdesk build and submission — phase map

**Submission is complete.** Continue maintenance on `reliability` only. Start with the [current handoff](HANDOFF.md). The audited code at `e2093e6` passed all four push jobs. Leave the submitted revision `bcd64b6` unchanged.

## Local QA checkpoint

QA paused at 2026-12-27T13:14:00+05:30. The reliability stack is stopped. Both data and speech volumes are present.

The reliability follow-up builds on `3e11ca1`. Start with [the handoff](HANDOFF.md#resume-here), [the latest local QA report](QA-RELIABILITY-FOLLOWUP.md) and [the session summary](SESSION_SUMMARY.md). The [fast speech retest](QA-RELIABILITY-FOLLOWUP.md#fast-speech-retest) passed twice in standalone Chromium runs. One concurrent run missed a self request. The phase pointer below is historical.

## Historical build and evidence map

**Resume [Phase 02 · Foundation](stages/02_foundation/CONTEXT.md) only for a fresh evidence review.** The phase pointer reflects the private evidence available in this worktree. No submission work is pending. See the [handoff rules](stages/CONTEXT.md) for sign-off.

| Phase | Contract or reference | Purpose |
| --- | --- | --- |
| 01 | [Product](PRODUCT.md), [MVP](MVP.md), [architecture](ARCHITECTURE.md), [schema](SCHEMA.md), [cases](TASKS.md) | Complete. These existing design inputs form the baseline. |
| 02 | [Foundation](stages/02_foundation/CONTEXT.md) | Boot the stack and verify identities, fixtures and permissions. |
| 03 | [Policy RAG](stages/03_policy-rag/CONTEXT.md) | Verify retrieval, provider switches, citations and recovery. |
| 04 | [Employee MCP](stages/04_employee-mcp/CONTEXT.md) | Verify authenticated leave access. |
| 05 | [Guardrails](stages/05_guardrails/CONTEXT.md) | Verify dispatch, redaction and privacy. |
| 06 | [Voice](stages/06_voice/CONTEXT.md) | Verify microphone capture, transcript handling and playback. |
| 07 | [Verification](stages/07_verification/CONTEXT.md) | Verify a clean candidate and its README. |
| 08 | [Ticketing](stages/08_ticketing/CONTEXT.md) | Implement and verify mock tickets and monday.com escalation. |
| 09 | [Submission](stages/09_submission/CONTEXT.md) | Publish the approved revision and record submission details. |

Phase 01 stays at the root because its five references serve every stage. The numbered folders govern build work. LangGraph governs runtime requests. See [ICM Architect](https://github.com/RinDig/icm-architect/blob/main/SKILL.md).

Run `python -I _tools/check_context.py` for structure and local verdicts. A fresh checkout lacks private evidence. See the [runbook](RUNBOOK.md) to reproduce checks.
