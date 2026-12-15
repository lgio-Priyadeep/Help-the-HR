# HR/IT helpdesk — workspace entry

- Find the current implementation phase in [CONTEXT.md](CONTEXT.md).
- Find product scope in [MVP.md](MVP.md), runtime design in [ARCHITECTURE.md](ARCHITECTURE.md), and data contracts in [SCHEMA.md](SCHEMA.md).
- Find the 10 acceptance questions in [TASKS.md](TASKS.md).

## Browser automation

Use agent-browser by default for browser navigation, interaction, and testing in local Windows projects. From the active project, run `node "$env:USERPROFILE\Documents\Codex\tools\agent-browser\run.cjs" skills get core` for the browser workflow. Use the same launcher for `open <url>`, `snapshot -i`, and `close`. The launcher uses headless Edge and selects a dedicated session and browser profile for the current worktree.
