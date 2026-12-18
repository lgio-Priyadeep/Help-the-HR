$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$container = docker compose --profile local-models ps -q ollama
if (!$container) { throw 'Start the local-models service first.' }
$mount = (docker inspect $container | ConvertFrom-Json).Mounts |
    Where-Object Destination -eq '/root/.ollama/models'
if ($mount.Type -ne 'bind') { throw 'Expected a persistent model folder.' }
$path = (docker compose --profile local-models config --format json |
    ConvertFrom-Json).services.ollama.volumes[0].source
foreach ($model in 'qwen3/4b','nomic-embed-text/latest') {
    $manifest = Get-Content -Raw -LiteralPath (Join-Path $path "manifests/registry.ollama.ai/library/$model") | ConvertFrom-Json
    foreach ($blob in @($manifest.config) + $manifest.layers) {
        if ($blob.digest -notmatch '^sha256:([a-f0-9]{64})$') { throw 'Invalid digest' }
        $hash = $Matches[1]
        $file = Get-Item -LiteralPath (Join-Path $path "blobs/sha256-$hash")
        if ($file.Length -ne $blob.size -or (Get-FileHash -LiteralPath $file.FullName).Hash -ne $hash) {
            throw "Damaged model file $hash"
        }
    }
    Write-Output "$model verified at $path"
}
docker compose exec -T ollama ollama show qwen3:4b | Select-Object -First 6
docker compose exec -T ollama ollama show nomic-embed-text | Select-Object -First 6
