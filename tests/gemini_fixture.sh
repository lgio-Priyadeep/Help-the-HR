#!/usr/bin/env bash
# Run from the repository root with the regular local Compose configuration.
set -euo pipefail

if [[ $# -gt 1 || (${1:-} != '' && ${1:-} != '--mixed') ]]; then
    echo 'Usage: bash tests/gemini_fixture.sh [--mixed]' >&2
    exit 2
fi
if [[ ${1:-} == '--mixed' && -z ${OLLAMA_BASE_URL:-} ]]; then
    OLLAMA_BASE_URL=$(docker compose config --format json | python3 -c \
        'import json, sys; print(json.load(sys.stdin)["services"]["indexer"]["environment"]["OLLAMA_BASE_URL"])')
fi
export OLLAMA_BASE_URL

project="geminifixture$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
compose() {
    docker compose -p "$project" "$@"
}
trap 'compose down -v --rmi local' EXIT

compose build -q migrate
compose run --rm migrate
compose run --rm --no-deps -e DISPOSABLE=yes -e MCP_SERVICE_SECRET=synthetic-test-only \
    -e OLLAMA_BASE_URL migrate python -u -m tests.gemini_fixture "$@"
