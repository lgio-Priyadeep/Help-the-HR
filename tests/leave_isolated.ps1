# No published MCP or test database ports. Uses the actual MCP transport.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$project = 'leavecheck' + [guid]::NewGuid().ToString('N').Substring(0,12)
$env:MCP_SERVICE_SECRET = [guid]::NewGuid().ToString('N')
function Invoke-LeaveCheck([string]$Mode) {
    docker compose -f docker-compose.yml -p $project run --rm --no-deps -e DISPOSABLE=yes -e MCP_SERVICE_SECRET migrate python -m tests.leave_live $Mode
}
try {
    docker compose -f docker-compose.yml -p $project build -q
    docker compose -f docker-compose.yml -p $project up -d --wait mcp
    Invoke-LeaveCheck fixtures
    docker compose -f docker-compose.yml -p $project stop mcp
    Invoke-LeaveCheck outage
    docker compose -f docker-compose.yml -p $project up -d --wait mcp
    docker compose -f docker-compose.yml -p $project exec -T mcp python -m tests.private_live
    docker compose -f docker-compose.yml -p $project run --rm --no-deps -e WORKFLOW_DB_PASSWORD= app python -m unittest discover
} finally {
    docker compose -f docker-compose.yml -p $project down -v --rmi local
}
