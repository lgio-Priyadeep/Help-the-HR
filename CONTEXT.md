# Implementation phases — helpdesk build and submission

Follow the phases in order. Load the current contract and its listed inputs. After running its check, record the result in that phase’s `output/check.md`. Use `pass` or `fail: <reason>` on the first line and include the commands or manual steps and observed results below it. A missing check means the phase is pending. Advance after a pass. Keep credentials, raw employee prompts and recordings out of check artifacts.

| Phase | Go here | Handoff |
| --- | --- | --- |
| 01 Precode | [Product](PRODUCT.md), [MVP](MVP.md), [architecture](ARCHITECTURE.md), [schema](SCHEMA.md), [acceptance cases](TASKS.md) | Complete. The five precode documents define the build inputs. |
| 02 Foundation | [Boot the local app](stages/02_foundation/CONTEXT.md) | Passed locally on 16 December 2026. Compose, demo login, synthetic database and isolated checks verified. |
| 03 Policy RAG | [Answer from policy sources](stages/03_policy-rag/CONTEXT.md) | Next, pending. Cited answers and evidence-based abstention. |
| 04 Employee MCP | [Read leave through MCP](stages/04_employee-mcp/CONTEXT.md) | Authorized balance lookup backed by Postgres. |
| 05 Guardrails | [Verify trust boundaries](stages/05_guardrails/CONTEXT.md) | Tested input, routing and output controls. |
| 06 Voice | [Add spoken interaction](stages/06_voice/CONTEXT.md) | Verified recording, transcription and playback through the shared graph. |
| 07 Verification | [Run acceptance and package](stages/07_verification/CONTEXT.md) | Reproducible checkout and README with observed answers. |
| 08 Submission | [Publish and record](stages/08_submission/CONTEXT.md) | GitHub URL, Loom URL and hardest-part write-up. |

## Current implementation

Phase 02 ends at the FastAPI browser shell, in-memory E102 sessions, the LangGraph input and release checks, provider configuration and seeded Postgres with pgvector. Routing and embeddings are stubs. Valid questions return `unavailable` until the corresponding data branches are connected. There is no MCP server or voice endpoint yet.

For a fresh local setup, copy `.env.example` to `.env` and replace all four database password placeholders with distinct random values. Use a dummy Gemini key for Phase 02 and clear conflicting shell settings. Run `docker compose up --build -d`, wait for both services to become healthy, then open [the local demo](http://127.0.0.1:8012/) using the configured `APP_PORT`. Sign in again after an app restart. At the UTC year rollover rerun `docker compose run --rm --no-deps migrate` with the database running.

The local verification record is `stages/02_foundation/output/check.md`. It is ignored by Git. Reproduce the checks from the root with the stack running.

```sh
docker compose exec -T app python -m unittest discover -v
docker compose run --rm --no-deps migrate python -m tests.live db
docker compose exec -T app python -m tests.live
```

The numbered folders organize build work. LangGraph owns the runtime request flow. [ICM Architect](https://github.com/RinDig/icm-architect/blob/main/SKILL.md)
