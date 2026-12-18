$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = (docker compose --profile local-models config --format json | ConvertFrom-Json).services.ollama.volumes[0].source
$path = Join-Path (Split-Path $root) 'whisper/small.en'
$revision = 'd1d751a5f8271d482d14ca55d9e2deeebbae577f'
if (!(Test-Path -LiteralPath "$path/model.bin")) {
    hf download Systran/faster-whisper-small.en config.json model.bin tokenizer.json vocabulary.txt --revision $revision --local-dir $path
}
foreach ($file in 'config.json', 'model.bin', 'tokenizer.json', 'vocabulary.txt') {
    if (!(Get-Item -LiteralPath (Join-Path $path $file)).Length) { throw "Missing $file" }
}
if ((Get-FileHash -LiteralPath "$path/model.bin").Hash -ne '62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a') {
    throw 'Unexpected small.en weights. Check the model revision before using them.'
}
Write-Output "Verified small.en in $path"
