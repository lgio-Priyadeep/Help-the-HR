#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
project="lifetest$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
for key in POSTGRES_PASSWORD MIGRATION_PASSWORD APP_DB_PASSWORD MCP_DB_PASSWORD WORKFLOW_DB_PASSWORD WORKER_DB_PASSWORD TICKET_DB_PASSWORD MCP_SERVICE_SECRET; do
 export "$key=$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
done
export MODEL_PROVIDER=local HELPDESK_MODELS=/tmp
compose() { docker compose --env-file /dev/null -f docker-compose.yml -p "$project" "$@"; }
trap 'compose down -v --rmi local' EXIT
compose up -d --wait db
compose build -q migrate
compose run --rm -T --no-deps -e DISPOSABLE=yes migrate python -m tests.lifecycle_modes
