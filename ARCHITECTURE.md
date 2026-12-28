# Architecture — request flow and boundaries

## Stack

FastAPI serves a small browser UI and runs a Python LangGraph workflow. Docker Compose starts the app, a private MCP service, and Postgres with pgvector. Google Gemini is the built-in model provider for routing, evidence selection, and embeddings. Use local faster-whisper for speech-to-text and browser speech synthesis for playback. Recording and playback are browser adapters around the same text workflow.

## Model providers

The reliability launcher explicitly selects `local` in new configurations. This offline adapter classifies with policy and leave rules. Each document gets its own topic dimension in a 768-element vector. Queries use manifest topic matches and a separate unknown dimension. The catalog digest versions the profile. The normal calibration, pgvector search, evidence checks and MCP authorization remain mandatory. It accepts no model overrides.

Resolve the provider once at startup. The code defaults to `gemini` when `MODEL_PROVIDER` is unset. For a typical switch, set `MODEL_PROVIDER` and the selected provider’s key in `.env`, then run `docker compose up -d`. The SDK calls live in `app/providers/` behind a shared structured-output and embedding contract. Every adapter returns to the same graph, schema validation, guardrails, and MCP authorization.

| `MODEL_PROVIDER` | Default routing and evidence model | Default embedding model | Setup |
| --- | --- | --- | --- |
| `gemini` | `gemini-3.5-flash-lite` | `gemini-embedding-2` | `GEMINI_API_KEY` |
| `openai` | `gpt-5-mini` | `text-embedding-3-small` | `OPENAI_API_KEY` |
| `anthropic` | `claude-haiku-5-5` | Select a separate embedder. | `ANTHROPIC_API_KEY` and setup for the selected embedder |
| `openrouter` | `openai/gpt-5-mini` | `openai/text-embedding-3-small` | `OPENROUTER_API_KEY` for both calls |
| `groq` | `openai/gpt-oss-20b` | Select a separate embedder. | `GROQ_API_KEY` and setup for the selected embedder |
| `ollama` | `qwen3:4b` | `nomic-embed-text` | Pull both local models and set `OLLAMA_BASE_URL` to an address reachable from the app container. |

Optional `MODEL_NAME`, `EMBEDDING_PROVIDER`, and `EMBEDDING_MODEL` overrides are available. For Anthropic or Groq, explicitly set `EMBEDDING_PROVIDER` to `gemini`, `openai`, `openrouter`, or `ollama`. Clear model-name overrides when changing providers to pick up the new defaults. Validate only the selected adapters. Give actionable errors for missing setup and apply timeouts to provider requests. A provider failure yields `unavailable` without silently sending the request to another backend.

For OpenRouter, require endpoints that support the requested parameters and disable fallback routing. For Groq, request strict JSON Schema output with the default model. Validate the returned data in the app for both providers. [OpenRouter structured outputs](https://openrouter.ai/docs/guides/features/structured-outputs) · [OpenRouter provider routing](https://openrouter.ai/docs/features/provider-routing) · [Groq structured outputs](https://console.groq.com/docs/structured-outputs)

The Compose indexer builds any missing embedding profile from the local policy Markdown before serving policy answers. It reuses a matching index when changing only the routing model, preserves completed indexes when switching back, and never searches vectors from a different profile. See [SCHEMA.md](SCHEMA.md).

See the provider documentation for model availability and API behavior. [Gemini pricing and models](https://ai.google.dev/gemini-api/docs/pricing/) · [OpenAI models](https://developers.openai.com/api/docs/models) · [Claude Haiku](https://platform.claude.com/docs/en/build-with-claude/haiku-5-5/migration-guide) · [Claude embeddings](https://platform.claude.com/docs/en/build-with-claude/embeddings) · [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)

## Stage contracts

| Stage | Reads | Produces | Check |
| --- | --- | --- | --- |
| 01 Normalize | Authenticated session and typed text or transcribed audio | Bounded, normalized text with PII masked and an optional validated employee ID held separately | Reject invalid input, known injection patterns, and ambiguous employee references before tool dispatch. |
| 02 Route | Sanitized text and supported intent definitions | One intent from policy, leave, refusal, or clarification | Validate the model’s enum. The server alone decides authorization and which branch can call a tool. |
| 03 Resolve | Policy branch reads bounded vector hits. Leave branch reads authenticated actor and target. | Verified policy excerpts or a minimal balance result | Require applicable evidence. MCP independently enforces self-access before its fixed, parameterized read. |
| 04 Release | Typed evidence or a safe status | Screen response, validated source links, and speech text | Validate source IDs and excerpts against retrieved chunks. Apply final PII redaction before display or speech. |

For policy questions, the model selects verbatim supporting excerpts from a small candidate set. The app verifies each excerpt and renders it with its source. A below-threshold match, missing support, or suspected instructions embedded in a chunk yields an abstention. Employee answers use a fixed template filled from the validated MCP result. A dependency failure produces a retry message.

## Trust boundaries and layout

- `app/` owns the UI, session and graph. Seeded login maps to a server-verified session. Prompt text and transcripts supply question content only. Employee IDs stay in typed server fields. Raw audio stays local and is discarded after transcription. Send sanitized policy questions and approved policy chunks to the model. Keep employee rows, credentials, raw prompts and transcripts out of application logs and model context.
- `mcp_server/` owns `get_leave_balance` over private Streamable HTTP. Authenticate the app’s service credential, validate actor and target equality, and query with a read-only account scoped to leave data. The policy reader reads the policy index only. A separate ticket writer handles ticket data. The model has no direct MCP or SQL access.
- `policies/` holds the canonical Markdown. `db/` owns migrations and seeds. `tests/` holds fixtures and checks. See [SCHEMA.md](SCHEMA.md).

Use the [implementation phase map](CONTEXT.md) for the build sequence. LangGraph executes the runtime contracts above with typed, request-local state.

## Ticket confirmation

The single-worker app keeps short-lived offers under the original login. A recognized policy topic travels through the graph as internal metadata. The response body and speech contract stay unchanged. A separate button opens a template-based preview. Only a same-origin browser action can confirm it. The model, microphone and MCP service have no ticket-creation tools.

Ticket operations use a dedicated bounded thread pool. Session replacement shares the transaction lock for that session. PostgreSQL serializes changes by actor, topic and destination before checking for previous success or unresolved work. The local mock and its receipt commit together. The board adapter commits the claim and a separate dispatch reservation before its only mutation. It checks the configured account and board, then verifies the resulting ID, title, board and link by reading the item. Recovery never sends another mutation. Unknown outcomes block equivalent previews. The app keeps the review and status UI separate from speech and citations.

## Staff leave and automation

The staff API binds a short-lived preview to the tab, action, rule versions, date and calculated facts. Confirmation rechecks them under shared configuration and exclusive employee locks. HR edits take the exclusive configuration lock first. Receipt, case, occupancy, balances, notices and event commit together. The staff planner reads the same slot calculator as the form. The existing read-only MCP tool serves annual remaining credit. Other categories are available only through authenticated staff workflows. Practice sessions remain isolated. The workflow-profile worker needs only workflow credentials and uses per-person transactions for expiration, year transitions and reminders.
