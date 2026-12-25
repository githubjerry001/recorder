param([Parameter(ValueFromRemainingArguments = $true)][string[]]$AppArgs = @())

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "Virtual environment not found. Create it and install with: py -3.12 -m venv .venv; .\.venv\Scripts\python.exe -m pip install -e '.[dev]'"
}
$env:PYTHONPATH = Join-Path $root "src"
Push-Location $root
try {
    & $python -m recorder @AppArgs
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
