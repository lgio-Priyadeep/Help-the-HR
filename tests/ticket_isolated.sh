#!/usr/bin/env bash
# Fresh database per run. Ticket tests intercept all model and board requests.
set -euo pipefail
unset COMPOSE_FILE COMPOSE_ENV_FILES MONDAY_API_TOKEN MONDAY_ACCOUNT_ID MONDAY_HOST MONDAY_BOARD_ID
export MODEL_PROVIDER=ollama MODEL_NAME= EMBEDDING_PROVIDER= EMBEDDING_MODEL=
export GEMINI_API_KEY= GROQ_API_KEY= ANTHROPIC_API_KEY= OPENAI_API_KEY= OPENROUTER_API_KEY=
for key in POSTGRES_PASSWORD APP_DB_PASSWORD MIGRATION_PASSWORD MCP_DB_PASSWORD TICKET_DB_PASSWORD MCP_SERVICE_SECRET; do
    export "$key=$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
done
project="ticketcheck$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
compose() { docker compose -f docker-compose.yml -p "$project" "$@"; }
fixture() { compose run --rm --no-deps -e DISPOSABLE=yes "$@"; }
cleanup() {
    compose down -v --rmi local
    for service in app migrate; do
        if docker image inspect "$project-$service:latest" >/dev/null 2>&1; then
            docker image rm "$project-$service:latest"
        fi
    done
}
trap cleanup EXIT
compose build -q app migrate
compose up -d --wait db
fixture migrate python -m tests.ticket_upgrade upgrade
fixture migrate python -m tests.live db
fixture app python -m tests.ticket_live
compose stop db
compose up -d --wait db
fixture migrate python -m tests.ticket_upgrade restart
fixture migrate python -m tests.ticket_regression
