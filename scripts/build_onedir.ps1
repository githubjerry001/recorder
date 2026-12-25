$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
Push-Location $root
try {
    if (-not (Test-Path -LiteralPath $python)) { throw "Run install first: py -3.12 -m venv .venv; pip install -e '.[dev,build]'" }
    & $python -m PyInstaller --noconfirm --clean packaging\recorder.spec --distpath dist --workpath build\pyinstaller
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Output "Built: $(Join-Path $root 'dist\Recorder\Recorder.exe')"
} finally {
    Pop-Location
}
