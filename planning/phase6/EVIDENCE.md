# Phase 6 planning evidence

Baseline 02e7f3b. Run python3 -I planning/phase6/test_plan.py from the reliability root. The checks extract slots and effective from app/ledger.py and use a separate attendance model. They exercise plan consistency and leave boundaries. Product acceptance requires the implementation and disposable runs in the plan.

The original journey attempted to approve Tuesday PM leave after the Wednesday deadline. The ledger expires it at midnight. Tuesday AM provides a noon-to-midnight overlap. Transfer must precede the pending request under app/leave_admin.py. The corrected journey uses Tuesday AM and a fresh manager session. The ledger also rejects changes to started leave. Future amendments and cancellations therefore use separate fixtures.

The import in db/008_lifecycle.sql allows missing start and activation dates. The installation timestamp supplies a lower bound. app/departure.py can set settlement to tomorrow for immediate exits. Use the actual cutoff. app/ledger.py can select tomorrow's calendar for booking, so historical attendance selects the rule by service date.

The final planning suite covers ten checks. It enumerates 56 state, command and coverage combinations, 12 time-boundary cases, six calendar overrides and 32 authority combinations. It models both decision orders, exact replay, changed operation reuse, two pages of pending records, the six-event journey and conflict clearing. It checks gate order, command names and linked files. The transfer code increments both managers’ epochs when HR performs the transfer. The worker readiness function keeps direct attendance grants with the workflow writer.

The model tests use synthetic inputs and sequential decision orders. Database locking, HTTP responses, browser behavior, permissions and migration execution are acceptance tests for the implementation.
