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
| `demo_session` | opaque session ID, `employee_id`, `expires_at` | App-owned, short-lived session. The server binds the employee ID at demo login and transports the opaque ID in an HttpOnly cookie. |

- **MCP request** carries the server-derived actor ID, validated target ID and server-selected current leave year. **MCP result** carries status and, on success, remaining days, year and update timestamp. Unauthorized requests return no record data or existence signal.
- **Answer** carries a typed status (`answered`, `clarify`, `blocked`, `out_of_scope`, `insufficient_evidence`, or `unavailable`), sanitized text and source metadata. Policy sources carry the document version, chunk ID and resolvable section link. Leave sources carry the label “Employee leave records” and the update timestamp. Speech uses the sanitized answer text.

Request 768 output dimensions explicitly for Gemini, OpenAI, and OpenRouter. Verify that the Ollama embedder and any model override return 768 values. A new embedding provider or model needs its own index, even when the vectors have the same dimension. The citation identifiers stay stable across profiles, and indexes are rebuildable from versioned Markdown. [Gemini dimensions](https://aistudio.google.com/docs/embeddings#controlling-embedding-size) · [OpenAI dimensions](https://developers.openai.com/api/docs/guides/embeddings) · [OpenRouter dimensions](https://openrouter.ai/docs/api/api-reference/embeddings/create-embeddings) · [Nomic Embed dimensions](https://huggingface.co/nomic-ai/nomic-embed-text-v1.5)
