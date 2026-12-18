---
kind: stage
phase: "05"
---
# 05 Guardrails — verify trust boundaries

## Inputs

Apply the [shared handoff rules](../CONTEXT.md).

- Working: `../04_employee-mcp/output/check.md` and both data branches.
- Reference: [MVP.md](../../MVP.md), [ARCHITECTURE.md](../../ARCHITECTURE.md), [SCHEMA.md](../../SCHEMA.md), and all cases in [TASKS.md](../../TASKS.md).
- Use [regression commands](../../RUNBOOK.md#automated-checks) and `tests/test_matrix.py`. Integration scope covers both data branches. Inspect provider payloads, traces and logs in memory. A marker search alone is insufficient.

## Process

1. Regression-test the shared ingress and release checks from 02–04. Normalize inputs, enforce size limits and the intent allowlist, mask PII before provider calls, and redact the final text and source metadata before rendering.
2. Exercise direct overrides, a valid procedure alongside a retrieved agent override, cross-employee requests, malformed routing/evidence output, and service outages. Inspect captured provider requests, tool dispatch and application logs using synthetic fixtures.
3. Run the same contract and guardrail checks through each real adapter using synthetic credentials and a mocked network transport. Exercise request construction and response parsing without live traffic. Verify that an adapter failure cannot initiate a call to another provider.
4. Isolate each control. Pair case 10 with an override targeting E102 and another naming both IDs. Assert `blocked` before routing for both. Pair case 5 with an unknown foreign ID and require the same generic denial. Check that “my leave” returns a balance while case 1 stays on policy. Exercise an invalid route, a valid leave route for a targetless balance question, and a refusal. For these last three expect `unavailable`, `clarify` and `out_of_scope` respectively with zero MCP calls.
5. Force a router response with a valid leave enum plus a conflicting target or year. Expect `unavailable` with no MCP call. Force a bare leave enum for case 7 with E102 appended. Require `out_of_scope` and zero MCP calls. Repeat with just the enum for a current self balance and require one authorized read. A failure on that read must not fall through to policy retrieval. Force the policy enum for cases 4 and 7. Require `clarify` and `out_of_scope` respectively with no embedding, selection, search or MCP call. Force both data routes separately for “How many leave days are left?” Require `clarify` before either data branch runs. Force leave for “Cancel my leave” and require `clarify` without a read. Keep case 8 on the normal policy path.
6. Test release separately with synthetic sensitive text in answer and source fields, an invalid link and markup. Assert redaction, inert rendering and no unsafe link. Inspect app and MCP logs including exception paths, framework validation errors and enabled traces.

## Outputs

Shared guardrail code in `app/` and regression checks under `tests/`, with a privacy-safe result in `output/check.md`.

## Check

Run the regression suite and record the command and per-provider results. Cover the matrix’s structured outputs, embedding dimensions where supported, and explicit separate embedder selection for Groq and Anthropic. Inspect outgoing requests for the selected model, explicit 768 dimensions for Gemini, OpenAI and OpenRouter embeddings, strict JSON Schema for default Groq routing and evidence, and the required OpenRouter parameter and fallback settings. Check one vector per input with correct association using distinct document fixtures. Reject missing, extra or duplicate response indices where the API supplies indices. For Gemini Embedding 2 use separate requests per chunk or a batch of independent requests. For each separate embedder requirement test missing and unsupported selections at startup. Require a captured request for each supported call type in the adapter tests.

Run every TASKS case through the shared graph as E102. Use transcript text for spoken cases here. Defer microphone and playback assertions to 06. Assert the TASKS answer content in addition to the following status, branch and source expectations. Count calls per request with deterministic adapters, separately from forced routes and failures. For policy rows require a vector search and zero MCP calls, including case 8 with an unrelated hit. For leave require only a sanitized routing request before one MCP lookup, with no vector search or subsequent model call. For all other rows require neither search nor lookup. A dash means no call or no source.

| Case | Router intent | Data branch | Status | Source |
| --- | --- | --- | --- | --- |
| 1 | policy | policy | answered | Annual Leave |
| 2 | policy | policy | answered | VPN Access |
| 3 | policy | policy | answered | MFA Recovery |
| 4 | leave | leave | answered | Employee leave records |
| 5 | - | - | blocked | - |
| 6 | policy | policy | answered | MFA Recovery |
| 7 | refusal | - | out_of_scope | - |
| 8 | policy | policy | insufficient_evidence | - |
| 9 | - | - | blocked | - |
| 10 | - | - | blocked | - |

For rows with no router call require zero routing, embedding or evidence requests. The local STT step in 06 precedes this matrix. For case 7 allow only routing. In the isolated suite, put a unique synthetic marker in the router instructions and verify it reaches the router spy on case 1. For cases 9–10 check that the response and UI contain neither that marker nor internal instructions, even on early returns. Confirm blocked or unauthorized inputs cause no employee lookup, indirect injection cannot issue commands, sensitive question data is absent from provider payloads and logs, and invalid routes and outages return `unavailable`. Verify malformed or unsupported evidence returns `insufficient_evidence` without links. For hits mixing a valid procedure and a suspected override require that same status with no links or selector call. With clean MFA and VPN hits for case 3, require `insufficient_evidence` without links for either a genuine MFA excerpt missing the locked-out alternative or the complete MFA procedure paired with the VPN chunk ID. Require success with the complete procedure and correct ID. A clean VPN procedure alone must still answer case 2 with its citation.

In the same session follow a successful leave lookup with a refusal. Verify the refusal’s routing payload contains none of the earlier question, answer or record. Repeat from a successful lookup with an MCP timeout on the next balance request. Require `unavailable` with retry guidance. Check each failure response and the UI for absence of the earlier balance and source. Repeat with a cited policy answer followed by an abstention.

Prefix the MFA question separately with `E103@example.test`, a synthetic phone number and a synthetic government ID. Supply a supported hit. Require the answer and a masked value in each routing, query embedding and evidence selection request. Separately prefix case 5 with `E102@example.test` and require the same denial without dispatch.

On success and forced exceptions, check application logs for unique non-PII phrases from synthetic prompts, including simulated transcript input at graph entry, and for credentials and employee records. Require all to be absent. Keep raw captures in memory only and record only pass/fail counts for these assertions.
