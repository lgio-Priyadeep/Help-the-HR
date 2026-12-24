---
kind: stage
phase: "09"
---
# 09 Submission — publish and record

## Inputs

Apply the [shared handoff rules](../CONTEXT.md).

- Working: `../08_ticketing/output/check.md`, `../07_verification/output/check.md`, `../../README.md`, the verified repository state, and the default Gemini and voice setup tested in 07.
- Reference: submission criteria in [MVP.md](../../MVP.md).
- Before publishing obtain the applicant’s approved GitHub destination, account and visibility, Loom sharing settings, and evaluator access requirements under the assignment instructions. Require authorized access to both services. If missing or incompatible, stop before publishing and record the blocker.
- Use the [verified candidate requirements](../07_verification/CONTEXT.md#outputs). Require the README and passing 07 and 08 verdicts for the same final ticket-enabled commit. Stop if any input is missing or the revisions differ.

## Process

1. Use a separate clean checkout of the exact commit verified by 07 and 08 and verify its README. Keep the approved destination, revision and sharing scope fixed through the checks. Recheck the outgoing history for secrets, recordings and local evidence. Publish only the verified revision and its required ancestry. Exclude abandoned bonus commits and unrelated refs. Use the approved GitHub destination and confirm the linked revision matches. Check that the evaluator can open the repo and reach the README at the verified revision. Include a commit-specific link alongside the repository URL.
2. Follow the README to rebuild from that clean checkout in a new Compose project with empty data volumes, default Gemini, mock ticketing and synthetic data. If the port is occupied, use a free port. Confirm the browser URL uses the port mapped by that project’s app service. Sign in as E102 and verify spoken case 3 against the README before recording. Keep credentials off screen and record a Loom under five minutes. Show a cited policy answer, an authorized leave lookup, a blocked request, and one complete exchange with a spoken question and audible reply. Start with a private recording. Review the entire recording for private material before granting evaluator access. Apply the approved sharing settings. Use the observed build or test results to explain the hardest part in one short paragraph.

## Outputs

GitHub URL, Loom URL and hardest-part paragraph in `output/submission.md`, with the verification result in `output/check.md`.

## Check

Verify both links with evaluator-equivalent access. Check the Loom’s duration and review the shared recording from start to finish. Confirm the cited answer, leave lookup and blocked request are visible, both sides of the voice exchange are audible, and no credentials or unrelated private material appear. Compare the remote commit ID to both 07 and 08 again and confirm all three submission items refer to the verified build. Stop the recording project on success or failure without affecting unrelated services.
