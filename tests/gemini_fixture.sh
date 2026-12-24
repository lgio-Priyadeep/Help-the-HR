#!/usr/bin/env bash
# Run from the repository root with the regular local Compose configuration.
set -euo pipefail

if [[ $# -gt 1 || (${1:-} != '' && ${1:-} != '--mixed') ]]; then
    echo 'Usage: bash tests/gemini_fixture.sh [--mixed]' >&2
    exit 2
fi
if [[ ${1:-} == '--mixed' && -z ${OLLAMA_BASE_URL:-} ]]; then
    OLLAMA_BASE_URL=$(docker compose -f docker-compose.yml config --format json | python3 -c \
        'import json, sys; print(json.load(sys.stdin)["services"]["indexer"]["environment"]["OLLAMA_BASE_URL"])')
fi
export OLLAMA_BASE_URL

project="geminifixture$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
compose() {
    docker compose -f docker-compose.yml -p "$project" "$@"
}
cleanup() {
    compose down -v --rmi local
    local image="$project-migrate:latest"
    if docker image inspect "$image" >/dev/null 2>&1; then
        docker image rm "$image"
    fi
}
trap cleanup EXIT

compose build -q migrate
compose run --rm migrate
compose run --rm --no-deps -e DISPOSABLE=yes -e MCP_SERVICE_SECRET=synthetic-test-only \
    -e OLLAMA_BASE_URL migrate python -u -m tests.gemini_fixture "$@"
