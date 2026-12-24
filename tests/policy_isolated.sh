#!/usr/bin/env bash
# Run from the repository root. Each invocation owns a disposable database.
set -euo pipefail

if [[ $# -gt 1 || (${1:-} != '' && ${1:-} != '--live' && ${1:-} != '--stored-models') ]]; then
    echo 'Usage: bash tests/policy_isolated.sh [--live | --stored-models]' >&2
    exit 2
fi

project="policycheck$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
export MODEL_PROVIDER=ollama EMBEDDING_PROVIDER= MODEL_NAME= EMBEDDING_MODEL=
export GEMINI_API_KEY= OPENAI_API_KEY= ANTHROPIC_API_KEY= OPENROUTER_API_KEY= GROQ_API_KEY=
export OLLAMA_BASE_URL="${OLLAMA_BASE_URL:-http://host.docker.internal:11434}"
mode=fixtures
if [[ -n ${1:-} ]]; then mode=live; fi

compose() {
    docker compose -f docker-compose.yml -p "$project" "$@"
}
cleanup() {
    compose --profile local-models down -v --rmi local
    # Compose can omit a service image after its one-off container is removed.
    local image="$project-migrate:latest"
    if docker image inspect "$image" >/dev/null 2>&1; then
        docker image rm "$image"
    fi
}

compose config --quiet
trap cleanup EXIT
compose build -q migrate
compose run --rm migrate
if [[ ${1:-} == '--stored-models' ]]; then
    export OLLAMA_BASE_URL=http://ollama:11434
    compose up -d --wait ollama
fi

compose run --rm --no-deps -e MODEL_PROVIDER -e OLLAMA_BASE_URL \
    -e MCP_SERVICE_SECRET=synthetic-test-only -e DISPOSABLE=yes migrate python -u -m tests.policy_db "$mode"
