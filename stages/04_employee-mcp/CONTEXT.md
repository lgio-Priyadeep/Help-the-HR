---
kind: stage
phase: "04"
---
# 04 Employee MCP — read leave through MCP

## Inputs

Apply the [shared handoff rules](../CONTEXT.md).

- Working: `../03_policy-rag/output/check.md`, the running app and the seeded Postgres database.
- Reference: [ARCHITECTURE.md](../../ARCHITECTURE.md), [SCHEMA.md](../../SCHEMA.md), and cases 1 and 4–5 in [TASKS.md](../../TASKS.md).
- Use [MCP checks](../../RUNBOOK.md#mcp-and-authenticated-leave) with `app/leave.py` and `mcp_server/main.py`. Integration scope covers the seeded reader and session identity.

## Process

1. Implement the private `get_leave_balance` MCP tool. Before database access authenticate the service, require identical canonical actor and target IDs as defined in 02 and validate the current UTC year as an integer without coercion. Use a parameterized query with the leave-only read role.
2. Bind the graph’s leave route to the tool, derive the actor from the verified session, and render the authorized result through a fixed template. Select the current UTC year on the server. Resolve “my leave” to the actor. Require both a self target and a request for the current personal annual leave balance before MCP dispatch. Treat an unspecified year as current. Resolve “last year” and “next year” relative to UTC. Clarify conflicting or unclear periods without a read. For a leave route that passed the 02 ingress checks, if the balance request specifies another year, explain the current-year limit and return `clarify`. A policy entitlement, leave change or unrelated question must never trigger a balance read, even on a mistaken leave route. Return `out_of_scope` for clearly unrelated requests. For an HR/IT question misrouted to leave, return `clarify`. For a balance question with an absent or ambiguous target return `clarify` without dispatch. Pass actor, target and year over private Streamable HTTP. Configure the same local service secret in app and MCP via untracked `.env` and document its placeholder in `.env.example`.
3. Check the MCP envelope before mapping business status. Return domain outcomes including `denied` and `missing` as structured tool results without a tool error flag. Use only `structuredContent` for data. Protocol failures, `isError: true`, or absent structured data yield `unavailable` with retry guidance, even if text or nested fields suggest success. Never parse a balance from free text.
4. Map MCP `ok` to `answered` only after validating a finite nonnegative decimal balance (including zero), an integer year equal to the request year and an ISO 8601 update timestamp with UTC offset. Preserve fractional days without integer conversion. Include the SCHEMA leave source with the exact label “Employee leave records” and the returned timestamp. Map `denied` to generic `blocked`, `missing` to `unavailable` with HR guidance, and `error`, invalid results or transport failures to `unavailable` with retry guidance. In `structuredContent` accept only status on failures and exactly status, remaining days, year and update timestamp on success. Validate before rendering. Reject unknown statuses, record fields on failures, booleans in numeric fields, non-finite values and missing status-specific fields. Apply a bounded MCP timeout. Treat a missing or blank service secret as a configuration error in both services. Never forward tool error text.

## Outputs

`mcp_server/`, the graph’s MCP adapter, Compose service wiring, and `output/check.md`.

## Check

Run cases 4–5 against Compose as E102. Require case 4 and “my leave” to agree on 12 days and source timestamp, and case 5 to cause zero MCP calls. As E102, add a client-supplied E103 actor field to case 5. Require rejection before MCP dispatch. Verify the original case 4 still calls MCP with E102 as both actor and target. Independently read E102’s current-year `updated_at` in the test fixture using the leave-read role, outside the app. Both displayed source times must match that instant at the displayed precision, with an explicit time zone.

In an isolated database set E102 used days to 20 and then 19.5 against 20 allocated. Verify MCP and the displayed answer give 0 and 0.5 respectively in the same login without restarting. Check the actual success payload against the four-field contract. Remove only that test balance and check `missing` with HR guidance and no record or source, then simulate a timeout and verify the distinct retry response. Clear the timeout and restore the isolated fixture before the private-server checks. Keep the demo database unchanged. In an isolated stack verify case 4 still answers with an unready policy index. Restore the index and stop MCP. Require case 4 to return `unavailable` with retry guidance while case 1 still answers. Restore MCP before continuing.

Repeat the 02 role checks with the actual MCP and app connections. Check that the private server denies unauthenticated calls and mismatched actor/target IDs, with no balance or existence disclosure. Spy on leave queries at the MCP database boundary. Require zero for each rejection and a successful read for an authenticated self request. Check startup rejects a blank service secret in each service separately. Repeat the query rejection checks with a wrong service secret, malformed equal IDs, a non-current year and the current year encoded as a string, requiring zero queries.

Test a targetless balance request with zero MCP dispatch. Force the leave enum for a self-targeted entitlement question and a prior-year balance. Repeat with “last year” and “this year and last year”. Require `clarify` and zero MCP calls. Verify an explicit current-year self balance succeeds. Repeat with both “my” and “E 102” for that same employee. Add a phone-number preface to case 5 and require the same denial. An override or foreign target still blocks even if the year is unsupported.

Pass the same valid structured success through a normal envelope and one marked `isError: true`. Only the former may answer. Require retry guidance without a source on the latter, a protocol error and a text-only success. Check a clean structured denial gives `blocked`. Mock an unknown status and a denial carrying record fields. Separately mock `ok` with a negative, non-finite or boolean balance, missing field, extra employee field, wrong or string-valued year or invalid or offset-free timestamp in turn. Require `unavailable` with no record data or source for each.
