# Schema — data and response contracts

| Entity | Fields | Relationships and constraints |
| --- | --- | --- |
| `policy_document` | `slug`, `title`, `domain`, `version`, `source_path`, `content_hash` | Key by slug and version. The indexer verifies versioned Markdown and stores an immutable section for the citation page. Domain is HR or IT. |
| `policy_publication` | `profile_id`, `digest`, `chunk_ids`, `cutoff` | Key by profile and digest of active policies and calibration inputs. Require the exact chunk set, every vector and an inclusive double precision cutoff. |
| `policy_chunk` | `chunk_id`, document key, `section_anchor`, `ordinal`, `body` | Many chunks per version. Use stable chunk IDs and unique document section/ordinal. |
| `embedding_profile` | `profile_id`, `provider`, `model`, `dimensions` | Unique provider/model/dimensions tuple. Use 768 dimensions for the supported defaults. |
| `policy_embedding` | `chunk_id`, `profile_id`, `embedding` | One vector per chunk and profile. Enforce `vector(768)` and validate query vectors against the same profile. Publish a document version for a profile after all its vectors are written. |
| `employee` | `employee_id` | Primary key. Seed E102 and E103 as fictional employees to exercise authorization. |
| `leave_balance` | `employee_id`, `leave_year`, `allocated_days`, `used_days`, `updated_at` | One annual balance per employee and year. Use numeric days with `0 ≤ used ≤ allocated`. Derive remaining days as allocated minus used. |
| `demo_session_<port>` (or `demo_session` when no port is specified) | opaque session ID, `employee_id`, `expires_at` | App-owned, short-lived session. The server binds the employee ID at demo login and transports the opaque ID in an HttpOnly cookie. |

- **MCP request** carries the server-derived actor ID, validated target ID and server-selected current leave year. **MCP result** carries status and, on success, remaining days, year and update timestamp. Unauthorized requests return no record data or existence signal.
- **Answer** carries a typed status (`answered`, `clarify`, `blocked`, `out_of_scope`, `insufficient_evidence`, or `unavailable`), sanitized text and source metadata. Policy sources carry the document version, chunk ID and resolvable section link. Leave sources carry the label “Employee leave records” and the update timestamp. Speech uses the sanitized answer text.

Request 768 output dimensions explicitly for Gemini, OpenAI, and OpenRouter. Verify that the Ollama embedder and any model override return 768 values. A new embedding provider or model needs its own index, even when the vectors have the same dimension. The citation identifiers stay stable across profiles, and indexes are rebuildable from versioned Markdown. [Gemini dimensions](https://aistudio.google.com/docs/embeddings#controlling-embedding-size) · [OpenAI dimensions](https://developers.openai.com/api/docs/guides/embeddings) · [OpenRouter dimensions](https://openrouter.ai/docs/api/api-reference/embeddings/create-embeddings) · [Nomic Embed dimensions](https://huggingface.co/nomic-ai/nomic-embed-text-v1.5)

## Tickets

- `ticket_intent` stores the offer digest, session digest, actor, topic, destination, immutable title, operation UUID, private receipt, generation, deadlines, dispatch flag and optional verified item details. The generated `destination_key` uses the board and account IDs for monday.com and a fixed label for mock mode. The original destination including its hostname stays bound to the preview. An active unique index covers pending, sending and unknown for each actor, topic and destination key. A prior success requires a separate choice for a new issue.
- `mock_ticket` stores one synthetic reference and reviewed title per operation. Public mock receipts use `MOCK-` plus the reviewed correlation reference. Recovery also renders this format for older rows without rewriting their historical references. The ticket writer has read and insert privileges on both tables and limited update privileges on intent state and result columns. No employee or policy table grants are needed.
- Eligible responses add `X-Ticket-Offer`. POST JSON to `/tickets` from the same local origin with `X-Ticket-Action: 1`. Preview takes an offer and optional repeat token. Confirm and cancel require both the original offer and the corresponding receipt. Status requires only a receipt and a valid login for its actor. The receipt is private. The title's public correlation reference grants no access.
- Pending previews last up to five minutes. Cancelled, expired, rejected and successful operations are terminal. Sending and unknown outcomes must be resolved before another equivalent attempt. Status reads project expiry without changing stored state.

## Staff leave schema 4

Migration 007 freezes leave_request. Annual base stays in leave_balance as exact decimal days. The annual_lookup projection adds live carry. Other leave_wallet sources use integral half-day units. A leave_case holds one approved snapshot and at most one live proposal. The leave_version trigger records revisions. Each ISO date and AM or PM belongs to at most one case per person in leave_slot. A change reserves the slot union and positive per-source cost difference until resolution. Opening events preserve non-request usage. The application can insert and read leave_event, leave_receipt and leave_rule records but cannot rewrite them. leave_job holds worker health.
