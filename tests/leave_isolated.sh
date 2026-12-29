#!/usr/bin/env bash
# Run from the repository root. All fixture writes are scoped to this project.
set -euo pipefail

if [[ $# -gt 1 || (${1:-} != '' && ${1:-} != '--live') ]]; then
    echo 'Usage: bash tests/leave_isolated.sh [--live]' >&2
    exit 2
fi

project="leavecheck$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
MCP_SERVICE_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
export MCP_SERVICE_SECRET
compose() {
    docker compose -f docker-compose.yml -p "$project" "$@"
}
check() {
    compose run --rm --no-deps -e DISPOSABLE=yes -e MCP_SERVICE_SECRET migrate python -m tests.leave_live "$1"
}
cleanup() {
    if docker container inspect "$project-app" >/dev/null 2>&1; then
        docker rm -f "$project-app"
    fi
    compose down -v --rmi local
    # Compose leaves images used only by already-removed one-off containers.
    local service image
    for service in app indexer; do
        image="$project-$service:latest"
        if docker image inspect "$image" >/dev/null 2>&1; then
            docker image rm "$image"
        fi
    done
}

compose config --quiet
trap cleanup EXIT
compose build -q app mcp migrate
compose run --rm --no-deps -e WORKFLOW_DB_PASSWORD= app python -m unittest discover
compose up -d --wait mcp
check fixtures
compose stop mcp
check outage
compose up -d --wait mcp
compose exec -T mcp python -m tests.private_live

if [[ ${1:-} == '--live' ]]; then
    compose build -q indexer
    compose run --rm -d --name "$project-app" --use-aliases --no-deps app
    # The one-off app uses the Compose network and publishes no host ports.
    compose exec -T mcp python -c 'import time, httpx
for _ in range(30):
    try:
        if httpx.get("http://app:8000/live", timeout=1).status_code == 200:
            break
    except httpx.HTTPError:
        pass
    time.sleep(1)
else:
    raise SystemExit("Isolated app did not become healthy")'
    check live
    compose run --rm --no-deps indexer
    compose stop mcp
    check live-outage
    compose up -d --wait mcp
    compose exec -T mcp python -m tests.private_live
fi
