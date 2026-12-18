# HR/IT helpdesk — workspace entry

- On a new machine, start with [the development handoff](HANDOFF.md) and [portable first run](RUNBOOK.md#portable-first-run).

- Find the current implementation phase in [CONTEXT.md](CONTEXT.md).
- Find product scope in [MVP.md](MVP.md), runtime design in [ARCHITECTURE.md](ARCHITECTURE.md), and data contracts in [SCHEMA.md](SCHEMA.md).
- Find the 10 acceptance questions in [TASKS.md](TASKS.md).
- Use [handoff rules](stages/CONTEXT.md) for sign-off and the [runbook](RUNBOOK.md) for setup and test commands.

## Browser automation

Use agent-browser by default for browser navigation, interaction, and testing in local Windows projects. From the active project, run `node "$env:USERPROFILE\Documents\Codex\tools\agent-browser\run.cjs" skills get core` for the browser workflow. Use the same launcher for `open <url>`, `snapshot -i`, and `close`. The launcher uses headless Edge and selects a dedicated session and browser profile for the current worktree.
