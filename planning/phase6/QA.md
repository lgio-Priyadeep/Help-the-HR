# Phase 6 end-to-end QA

This follow-up started from the Phase 6 implementation on reliability at `02e7f3b`. The [QA candidate manifest](qa-candidate.sha256) covers 215 files matched to the disposable regression checkout. Verify it from the repository root with `sha256sum -c --quiet planning/phase6/qa-candidate.sha256`.

## Reproduced and fixed

| Area | Failure reproduced | Fix verified |
| --- | --- | --- |
| PostgreSQL replay and readiness | Removing the unique key on actor and operation left attendance readiness true. | Readiness returns false and migration replay rejects the incomplete schema. Restoring the key restores readiness. The populated upgrade, restore, rollback and grant checks pass. |
| Browser after departure | A manager refreshing a departed employee's range received a 404 and the attendance panel removed all date and employee controls. | The panel removes the unavailable employee, returns the selection to the signed-in manager, and keeps the controls usable. The browser test verifies a successful follow-up read for the manager. |

The local QA uses PostgreSQL 16, Compose and Chromium with fictional input. The attendance fixture runs the six-event journey from 7 to 9 January 2030 UTC. It verifies final history after two restarts. The app and leave regressions use ordinary database time on Linux x86-64. The checkout remains local for review.

## Results

All ten Phase 6 gates A–J passed locally on the fixed candidate. The final run passed 156 Python tests twice, acceptance cases 0–10, 22 attendance decision trials, 198 lifecycle trials, 36 leave races and six ordered leave conflicts. The browser tested attendance, practice, staff, management, leave and lifecycle. Nine paced WAV and nine Chromium voice cases passed, along with the five staff balance phrases and lifecycle speech checks.

The real-clock attendance boundary, phase upgrade and restore, mode and credential changes, worker readiness, service outage and two launcher restarts all passed. Two batches of 100 confirmations each created exactly one mock ticket. The separate attendance recovery tests passed cross-tab review denial, emergency HR recovery, post-close approval and departure trimming. Cleanup verified the absence of project containers, volumes, networks and tagged images for nine named QA projects.

See the [sanitized output](qa-results.txt), [execution commands](EXECUTION.md#reproduction) and [QA candidate manifest](qa-candidate.sha256). Hosted CI, other operating systems and architectures, and physical audio are outside this run.
