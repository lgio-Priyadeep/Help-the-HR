# Phase 4 planning review · 28 December 2026

**Decision — proceed to slice 1 of the [plan](PLAN.md).** Scope covers all eight requested capabilities. Policy defaults are synthetic design decisions. Implementation and release gates A–J remain open.

## Baseline and reproducibility

Reviewed reliability revision `41111e812c41d3bf36715065504b8da4955b6e9d336db9e47311daf628c273ae`. Existing local edits were confined to CONTEXT.md, HANDOFF.md and SESSION_SUMMARY.md. The retained Compose project reported no containers. No private workflow configuration, retained data or hosted services were used in the tests.

- **140 baseline tests passed** in 8.391 seconds on Linux. Exported HEAD via git archive into a new temporary directory. Mounted that directory read-only at /service in cached helpdesk-1f089a628217-app:latest with networking disabled. Ran python -m unittest discover as the archive owner's UID/GID. The first attempt as image user 10001 could not traverse the private directory. Changing the container UID fixed discovery without changing permissions. Provider responses in this run were simulated.
- **10 planning tests passed** with `python3 -I planning/phase4/test_plan.py -v` from the reliability root. Standard library only. Includes 15,625 combinations of base, carry, old and proposed early/late units against an independent feasibility inequality, and 720 orderings of six decision attempts. Other examples cover calendars, separate accounts, cutoff dates, identity, reservations, rollover, reminders, stale reviews and lost replies. These are small specification models. They do not run production endpoints, a scheduler or a real clock.
- **PostgreSQL probes passed twice with the final script** using `bash planning/phase4/probe.sh` from the same root. Requires cached pgvector/pgvector:pg16 and Docker. The script runs in a new network-isolated, auto-removed database with temporary storage. It applies SQL 001–006 and seed as migrator with synthetic roles, populates fixtures and replays the DDL. Existing-object notices are expected. SQL assertions cover exact balance replay, E102, privileges, legacy restrictions, residual usage, numeric cast behavior, complementary slots and atomic collision rejection. A rolled-back debit/receipt left neither change. Two sessions attempted the same 12 versioned rows in sorted order. Each row ended with one receipt, one revision increment and two units used. This is a primitive concurrency experiment with two transactions, not 12 independent application races. It does not run the future migration or the Python role bootstrap.

## Findings resolved in the design

| Evidence | Problem and decision |
|---|---|
| db/001_foundation.sql, db/004_workflow.sql and real SQL casts | Decimal annual values coexist with integer request days. A numeric 0.5 casts to integer 1. Introduce slot units and preserve exact base values. Existing cancellation and cross-year constraints reject those writes. Use versioned cases and retain the current-year limit. |
| SQL fixture and test_migration | Usage 3.25 with 1 approved leaves 2.25 unexplained by requests. Preserve that opening residual. Corrected the initial test expectation from 15 to 16 available after subtracting 3.25 and 1 pending from 20.25. |
| db/migrate.py, db/accounts.py, db/005_management.sql | Startup replays grants, provisioning writes independently and tickets are optional. Reapply restrictions last, unify locks and require a workflow-only path without 006. |
| app/workflow.py, app/management.py and model | Range overlap blocks complementary halves. Equal-length moves across carry expiry can require new base credit. Lock slot unions and reserve positive differences separately per funding source. |
| app/main.py and _tools/check_staff.py | Old decisions lack a step version. A delegate could consume the next principal's signature. Bind review to the current step and exclude later principals from delegation. Upgrade clients and tests together. The old live check can skip at year end, so require clock-controlled coverage. |
| app/conversation.py, app/leave.py, app/graph.py and mcp_server/main.py | Current planning assumes annual weekdays. Nonannual balance questions currently clarify. Keep annual MCP semantics and add guarded self-only typed calculations with no chat writes. |
| app/guides.py, app/main.py, policies/handbook-holidays and handbook-sickness, app/static/staff.js and management.js | Current copy and client calendar embed old rules and guide routing is pinned to v1. Version the content and render server-calculated slots. |
| _tools/check_desktop.py and .github/workflows/reliability.yml | Existing snapshots omit new tables. Expand snapshot coverage, exercise worker failure and retain the native and Docker matrix with Chromium on AMD64. |

The planning checks establish feasibility and identify required regressions. They cannot establish zero data loss on the retained database, deployed authorization, browser behavior, actual job delivery or platform results for code that has yet to be written. Those claims require the plan's implementation evidence.
