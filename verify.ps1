param(
    [switch]$SkipTests
)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$verifier = Join-Path $PSScriptRoot "scripts\agy-verify.ps1"
& powershell -NoProfile -ExecutionPolicy Bypass -File $verifier -ProjectPath $PSScriptRoot -Profile "python-iot-ai" @PSBoundParameters
exit $LASTEXITCODE
