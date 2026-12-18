---
kind: protocol
---
# Build stages — shared handoff rules

## Inputs

Open the [phase map](../CONTEXT.md), then the selected contract. Read only the named reference sections and fixtures for the current check. Read just the first line of each earlier implementation verdict unless investigating a failure. Keep each read focused on one check, targeting under 8,000 tokens. Load long matrices one scenario at a time.

## Process

Phase 01 is the design baseline. From 02 onward, sign off in numeric order. The first missing, failed or invalidated check blocks every later sign-off. If a verified prerequisite changes, review the affected checks, mark invalid results failed with a reason and rerun in order. A missing local record on another checkout requires reproduction before sign-off. Keep the project’s resume pointer until the original workspace confirms a change.

Phases 04–06 were partially implemented for integration testing of 02–03. The leave service exercises identity and database permissions, shared guards exercise dispatch and redaction, and voice exercises the same graph through another input. Permit scoped integration tests while an earlier gate is open. Keep their observations separate from acceptance. Repeat the required checks after prerequisites pass.

Use repository-root paths for code and commands and stage-relative paths for evidence. Keep fixtures runnable as services evolve. Separate stub and spy results from live checks. Sign in again as E102 after app restarts. For 07–08 read and write evidence in the original workspace. Test the candidate and README from a clean checkout without relying on local evidence.

## Outputs

Use the [stage template](../_templates/stage.md) for new phases and [check template](../_templates/check.md) for evidence. Keep each verdict in its stage’s ignored `output/check.md`. Record commands or manual steps, observed results, coverage gaps and relevant versions. Exclude credentials, raw employee prompts, recordings and sensitive traces.

## Check

The first line must be exactly `pass` or `fail: <reason>`. Missing means pending. Partial results cannot pass. Preserve earlier observations below the current verdict. Update the [phase map](../CONTEXT.md) active field and resume link together when the gate changes. After the last pass use `complete` and remove the resume line. Run `python -I _tools/check_context.py --evidence` in the original workspace. This checks consistency only. Each phase still requires its own acceptance checks.
