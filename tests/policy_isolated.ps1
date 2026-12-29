# Run from the repository root. Supply -Live for the separate Ollama recovery check.
param([switch]$Live, [switch]$StoredModels)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$project = 'policycheck' + [guid]::NewGuid().ToString('N').Substring(0, 12)
$env:APP_PORT = if ($Live) { '18035' } else { '18034' }
$env:MODEL_PROVIDER = 'ollama'
$env:GEMINI_API_KEY = ''
if (!$env:OLLAMA_BASE_URL) { $env:OLLAMA_BASE_URL = 'http://host.docker.internal:11434' }
$mode = if ($Live) { 'live' } else { 'fixtures' }
try {
    docker compose -f docker-compose.yml -p $project build -q
    docker compose -f docker-compose.yml -p $project run --rm migrate
    if ($Live -and $StoredModels) {
        $env:OLLAMA_BASE_URL = 'http://ollama:11434'
        docker compose -f docker-compose.yml -p $project up -d --wait ollama
    }
    docker compose -f docker-compose.yml -p $project run --rm --no-deps -e MODEL_PROVIDER -e OLLAMA_BASE_URL -e MCP_SERVICE_SECRET=synthetic-test-only -e DISPOSABLE=yes migrate python -m tests.policy_db $mode
    if (!$Live) {
        docker compose -f docker-compose.yml -p $project run --rm --no-deps -e WORKFLOW_DB_PASSWORD= app python -m unittest discover -v
    }
} finally {
    docker compose -f docker-compose.yml -p $project --profile local-models down -v --rmi local
}
