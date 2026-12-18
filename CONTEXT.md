---
kind: pipeline
active: "03"
---
# Helpdesk build and submission — phase map

**Resume [Phase 03 · Policy RAG](stages/03_policy-rag/CONTEXT.md).** Read the [latest mixed-provider findings](HANDOFF.md#first-debugging-task) and [portable runbook](RUNBOOK.md#portable-first-run) before retrying. Follow the [handoff rules](stages/CONTEXT.md) for sign-off.

| Phase | Contract or reference | Purpose |
| --- | --- | --- |
| 01 | [Product](PRODUCT.md), [MVP](MVP.md), [architecture](ARCHITECTURE.md), [schema](SCHEMA.md), [cases](TASKS.md) | Complete. These existing design inputs form the baseline. |
| 02 | [Foundation](stages/02_foundation/CONTEXT.md) | Boot the stack and verify identities, fixtures and permissions. |
| 03 | [Policy RAG](stages/03_policy-rag/CONTEXT.md) | Verify retrieval, provider switches, citations and recovery. |
| 04 | [Employee MCP](stages/04_employee-mcp/CONTEXT.md) | Verify authenticated leave access. |
| 05 | [Guardrails](stages/05_guardrails/CONTEXT.md) | Verify dispatch, redaction and privacy. |
| 06 | [Voice](stages/06_voice/CONTEXT.md) | Verify microphone capture, transcript handling and playback. |
| 07 | [Verification](stages/07_verification/CONTEXT.md) | Verify a clean candidate and its README. |
| 08 | [Submission](stages/08_submission/CONTEXT.md) | Publish the approved revision and record submission details. |

Phase 01 stays at the root because its five references serve every stage. The numbered folders govern build work. LangGraph governs runtime requests. See [ICM Architect](https://github.com/RinDig/icm-architect/blob/main/SKILL.md).

Run `python -I _tools/check_context.py` for structure and local verdicts. A fresh checkout lacks private evidence. See the [runbook](RUNBOOK.md) to reproduce checks.
