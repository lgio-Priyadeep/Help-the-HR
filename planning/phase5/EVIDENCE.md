# Phase 5 design review · 29 December 2026 local time

**Baseline** — reliability at af1eb69. See the [implementation contract](PLAN.md). This is design evidence only. No lifecycle migration or product code exists in these probes.

## Reproduce from the reliability root

```sh
git status -sb
git rev-parse HEAD
python3 -IB -m unittest discover -s planning/phase5 -v
bash -n planning/phase5/matrix.sh
bash -n planning/phase5/probe.sh
bash planning/phase5/probe.sh
```

The shell probe requires the locally cached pgvector/pgvector:pg16 image and Docker. It creates one auto-removed container with a private tmpfs database, no network, host ports, credentials from disk or mounted project volumes. It loads the existing SQL files in migration order with and without the optional workflow path. It uses synthetic records and scratch tables, not the application launcher. The first attempt referenced a permanent parent from a temporary table. PostgreSQL rejected that fixture. Repointing the custody FK to the temporary people table fixed it. The full revised probe passed.

## Findings that changed the plan

| Evidence | Observed outcome | Required response |
|---|---|---|
| db/007_leave.sql and attempted version insert | A version 5 insert violates the version 4 check. | Use a separate capability marker. |
| Synthetic E902 manager and E903 case owner | Both hard deletes failed on references. E901 appears on a pending route with zero direct reports. | Preserve identities and enumerate actual approval routes, including secondary review and delegated roles. |
| SQL replay over three accounts after 007 | Bidirectional exact comparisons of staff_account, leave_balance and leave_version matched. No wallets appeared for the manually inserted E903. | Provision grants and wallets in activation, never rely on replay. This probe did not compare every table. |
| Privilege assertions on Phase 4 roles | Workflow can read key digests, cannot update them or insert staff. Ticket writer lacks staff reads. Legacy state writes remain revoked. Replaying foundation, policy and seed after revoking leave_reader base access restored it. | Use narrow functions for login and ticket checks, and enforce grants even during workflow-disabled startup. |
| Separate PostgreSQL connections and forced overlap | Writer held exclusive (4101,0) and changed a synthetic epoch from 1 to 2. It waited for a queued shared lock before committing. A repeatable-read reader returned 1 after waiting. Read committed returned 2 in the following statement. | Do not authorize against the preview snapshot. Lock first and re-read, including at sensitive response boundaries. |
| Scratch tables | Import replay preserved a blocked record and excluded demo identities. A duplicate open custody failed. Return then reassignment kept history. Duplicate milestone insertion coalesced, the next revision remained distinct, and rollback removed the scratch people table. | Keep immutable history, unique active custody and versioned reminder keys. |
| Static review of db/accounts.py, app/main.py, app/workflow.py and app/tickets.py | Current creation issues a key and annual balances together. Session lookup checks expiry and tab without a database epoch. Ticket state changes use a separate transaction. | Split prehire from activation and cover all existing protected endpoints. |
| Static review of app/leave_admin.py, app/ledger.py and app/leave_worker.py | Transfers reject pending requests, proposals store routes, amendments can retain an approval and maintenance enumerates all accounts. | Add explicit recovery for blocked reviewers, preserve approved funding and check eligibility during maintenance. |

## Finite models

The original [10 model tests](test_plan.py) passed as part of the 25-test suite. Each race enumerated all six interleavings of two previews and two ordered commits. The unsafe model trusts each preview. The revised model serializes effects and rechecks the relevant condition at commit.

| Unacceptable result | Unsafe schedules | Revised schedules |
|---|---:|---:|
| Staff effect after revocation | 2/6 | 0/6 |
| Duplicate issue of one asset | 4/6 | 0/6 |
| Removal of both remaining HR accounts | 4/6 | 0/6 |
| Two final decisions on one revision | 4/6 | 0/6 |

The remaining tests cover onboarding and clearance dependency cycles, cutoff and epoch boundaries, duplicate and rescheduled reminders, replaced documents, cross-transfer cycles, 818 funding splits for 1–12 slots, future HR coverage and inclusive probation dates. The exit model exercises blocker-removal permutations assuming independent HR resolution. The funding model assumes chronological carry-first pricing. The reminder model tests key uniqueness and stale revision suppression, not real delivery or escalation timing.

## Execution review and retest

**Verdict — ready to begin Gate A in isolation when requested.** All 25 planning tests passed on the final review. The [database harness](probe.sh) exited successfully and confirmed container removal. This review found and resolved design conflicts after the initial ten tests had passed.

| Gate | Evidence and change to the execution order or contract |
|---|---|
| A | The [mode rehearsal](matrix.sh) covered all 16 combinations of initial and subsequent workflow and ticket flags. Every source was dumped and restored into a separate database. Sorted public table contents matched after restore and rollback. Existing rows survived the mode change and the second replay matched the first. See limitations below. db/migrate.py commits credentials separately. Plan for recovery between those commits. tests/live.py and tests/private_live.py expect direct base access and tests/leave_live.py reads the timestamp from that table. Adapt them with the privilege change. Keep the legacy harness intact. |
| B | The blocking test reproduced stale authorization. app/main.py has separate staff, ticket, typed, voice and release checks. app/tickets.py reserves dispatch in another transaction after claim. Require a second check at reservation. The [path tests](test_paths.py) distinguish four revocation points around claim, reservation and outcome. No ticket was sent. |
| C | db/accounts.py currently combines account, grant and key creation. Use an operator bootstrap before ordinary readiness. Update real CLI fixtures alongside the change. Cross-transfer and activation date checks passed. A fixed reference hire uses the existing annual default and a non-overlapping test namespace. |
| D | The first gate order required full document and asset work before those services existed. Prove manual onboarding first, add evidence tasks at E and F, then repeat the full journey at I. The bounded state graph explored 264 states and 754 distinct directed edges. Every reachable state had a path to a terminal state given independent HR and a returned asset. The graph models one hire, one asset and four time steps. It does not prove fairness or arbitrary organizational graphs. |
| E | require_local in app/main.py accepts JSON only. Keep it for commands, specify a bounded binary stage endpoint with equivalent checks. The [execution tests](test_execution.py) cover all 24 orderings of expiry, revocation, confirmation and retry, plus a ten-version storage boundary. Keep version numbers after purging bytes. The original model checks replacement during acknowledgement. |
| F | Two PostgreSQL clients each attempted the same 50 custody keys and 50 effect keys. Exactly 50 unique open assignments and 50 effect rows survived. The clients were launched concurrently without requiring a particular winner. The role model checks independent approvers. The plan now handles a departed HR asset holder and insufficient remaining reviewers. |
| G | Date, revision and notice models cover inclusive duration, duplicate sweeps, highest due milestone, owner changes by revision and overlapping roles. Specify revised deadlines for overdue extensions, an independent reviewer, and catch-up without earlier duplicate reminders. docker-compose.yml currently supplies the workflow identity to the worker. Provision its replacement at A and test scheduling at G. |
| H | The [history probe](history.sql) produced five real leave versions. After a rejected amendment and administrative cancellation, leave_display showed Jan 15 instead of the Jan 14 approval. Preserve the last approved snapshot for that cancellation. The execution tests load the unchanged pure functions from app/ledger.py and compare 8,580 cases against per-slot funding across five categories. A separate reference case verified 0.5 day of carry, zero amendment hold and return to 5 days carry with 20 base days. Existing reviewers include the original principal even during delegation. Pause the route and require explicit recovery. |
| I | Real app.employee_refs.resolve returned no subject and no rejection for “her probation”, “my manager’s equipment” and “B904 probation”. Require explicit self resolution and local clarification before any private lookup. The calendar check verified the reference booking and amendment weekdays. The Docker context uses an explicit frontend allowlist. Verify asset inclusion from the built image. |
| J | Reviewed .github/workflows, the live role checks, browser fixture creation, the leave-upgrade checksum harness, recovery and CLI test callers. The plan separates the frozen historical suite, new upgrade checks, isolated clock scenarios, exact-candidate regression and optional remote publication. CI was not started. |

### Rehearsal scope

The SQL matrix creates all roles once in a scratch cluster and mirrors the existing SQL ordering. It simulates removal of direct balance reads and restriction of staff-account columns on the installed leave baseline. It runs an E102 view read as leave_reader, checks catalog privileges and uses synthetic accounts, notices, leave versions, slots and tickets where supported. The rollback is a deliberate balance edit followed by rollback. These checks exclude role-password changes, actual Compose toggles, sequences, full privilege verification, marker recovery and any future 008 migration. The first teardown assertion checked Docker too early after stop. The revised probe waits for the exact container ID to disappear and fails on timeout.

The Python models check bounded assumptions. The execution suite separately extracts five pure Phase 4 ledger functions from source, reads the rollover defaults and invokes the current employee-reference resolver. Some tests deliberately assert counterexamples against af1eb69. Revisit those assertions when the baseline changes. The planning directory must be available separately when using a clean archive of that revision.

### Stop point

No known planning blocker remains within the stated synthetic scope. The design tests cannot establish that a future implementation is defect-free. All [product gates A–J](PLAN.md#7--implementation-order-and-acceptance-contract) are open. Start with an isolated Phase 4 restore and failing upgrade tests. Verify the actual schema, endpoints, file processing, workers, browsers, speech and recovery at their assigned gates before claiming acceptance.
