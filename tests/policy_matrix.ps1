# From a Gemini demo with the local-models service running. Use disposable app
# containers so the signed-in demo and its selected provider stay unchanged.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$env:MODEL_PROVIDER = 'ollama'
$env:OLLAMA_BASE_URL = 'http://ollama:11434'
$env:MODEL_NAME = ''
$env:EMBEDDING_MODEL = ''
$env:EMBEDDING_PROVIDER = 'gemini'
foreach ($mode in 'mixed','local') {
    if ($mode -eq 'local') {
        $env:EMBEDDING_PROVIDER = 'ollama'
        foreach ($key in 'GEMINI','OPENAI','GROQ','OPENROUTER','ANTHROPIC') {
            Set-Item "Env:${key}_API_KEY" ''
        }
    }
    docker compose -f docker-compose.yml run --rm --no-deps indexer
    docker compose -f docker-compose.yml run --rm --no-deps indexer
    $name = 'policyprobe' + [guid]::NewGuid().ToString('N').Substring(0,12)
    try {
        docker compose -f docker-compose.yml run --name $name -d --no-deps app
        for ($attempt = 0; $attempt -lt 30; $attempt++) {
            if ((docker inspect --format '{{.State.Health.Status}}' $name) -eq 'healthy') { break }
            Start-Sleep -Seconds 2
        }
        if ($attempt -eq 30) { throw 'Probe did not become healthy' }
        docker exec $name python -m tests.policy_live $mode
    } finally {
        docker stop $name
        docker rm $name
    }
}
