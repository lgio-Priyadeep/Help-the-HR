# MVP — scope and acceptance

## Included

- **Policy Q&A** — Retrieve from a vector index of three fictional HR/IT policies. Show a clickable document and section for each factual answer. Report insufficient evidence when the policy set cannot answer.
- **Employee Q&A** — A signed-in employee can ask for their current annual leave balance through a Postgres-backed MCP tool. The E102 demo account can ask by employee ID or say “my leave.” Requests for another employee’s data get a generic denial.
- **Guardrails** — Reject instruction-override attempts and non-HR/IT requests. Mask demo PII such as personal emails, phone numbers and government IDs. Apply the same response checks to typed and spoken requests.
- **Voice** — Record a question in the browser, show the redacted transcript, display the answer with sources, and play the spoken answer. Provide text input and a text response when recording or playback fails.
- **Reproducibility** — Provide `docker-compose.yml`, `.env.example`, seed data, setup instructions, and the 10 questions with their verified answers in the final README.
- **Provider switching** — Default to Gemini. Support OpenAI, Anthropic, OpenRouter, Groq, and local Ollama through environment settings and a Compose restart. Document keys, local downloads, and embedding choices.

## Excluded

Production SSO and HRIS integration, real employee data, payroll, leave changes, document ingestion through the UI, multi-turn chat memory, and ticketing integrations beyond monday.com.

## Bonus

[Phase 08](stages/08_ticketing/CONTEXT.md) covers both ticket options. Employees review a redacted summary and confirm the destination before creation. Mock mode returns a synthetic reference by default. An explicitly configured monday.com integration creates a real board item and returns its link.

## Submission

Submit the GitHub repository URL, a Loom under five minutes with one complete spoken question and audible answer, and a short paragraph on the hardest part based on the implementation. Use the [submission phase](stages/09_submission/CONTEXT.md).
