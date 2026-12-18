$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$launcher = "$env:USERPROFILE\Documents\Codex\tools\agent-browser\run.cjs"
$session = node $launcher session id --scope worktree --prefix helpdesk
$port = (docker compose config --format json | ConvertFrom-Json).services.app.ports[0].published
try {
    node $launcher --session $session open "http://127.0.0.1:$port/"
    node $launcher --session $session snapshot -i
    $result = node $launcher --session $session eval (Get-Content -Raw tests/browser_ui.js)
    if ($result -notmatch 'PASS 12 browser assertions') { throw "Unexpected result $result" }
    Write-Output $result
} finally {
    node $launcher --session $session close
}
