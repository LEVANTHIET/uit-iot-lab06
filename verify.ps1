param(
    [switch]$SkipTests
)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$verifier = Join-Path $PSScriptRoot "scripts\agy-verify.ps1"
if ($SkipTests) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $verifier -ProjectPath $PSScriptRoot -Profile "python-iot-ai" -SkipTests
} else {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $verifier -ProjectPath $PSScriptRoot -Profile "python-iot-ai"
}
exit $LASTEXITCODE
