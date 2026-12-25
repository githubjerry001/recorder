param(
    [string]$Manifest = (Join-Path $PSScriptRoot "AppxManifest.xml"),
    [string]$PackageName = "Recorder",
    [string]$CertificatePath = "",
    [string]$CertificatePassword = "",
    [string]$SdkToolsPath = "",
    [switch]$SkipPyInstaller
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$dist = Join-Path $root "dist\Recorder"
$stage = Join-Path $root "build\msix\package"
$output = Join-Path $root "build\msix\Recorder.msix"

function Find-SdkTool([string]$name) {
    if ($SdkToolsPath -and (Test-Path -LiteralPath $SdkToolsPath)) {
        $direct = Join-Path $SdkToolsPath "$name.exe"
        if (Test-Path -LiteralPath $direct) { return $direct }
        $local = Get-ChildItem -LiteralPath $SdkToolsPath -Recurse -Filter "$name.exe" -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -match '\\x64\\' } |
            Select-Object -First 1
        if ($local) { return $local.FullName }
    }
    $command = Get-Command $name -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $kitRoot = Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"
    if (Test-Path -LiteralPath $kitRoot) {
        $candidate = Get-ChildItem -LiteralPath $kitRoot -Directory |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName "x64\$name.exe" } |
            Where-Object { Test-Path -LiteralPath $_ } |
            Select-Object -First 1
        if ($candidate) { return $candidate }
    }
    throw "$name.exe was not found. Install the Windows SDK and try again."
}

if (-not $SkipPyInstaller) {
    & (Join-Path $root "scripts\build_onedir.ps1")
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
if (-not (Test-Path -LiteralPath (Join-Path $dist "Recorder.exe"))) {
    throw "Frozen application not found at $dist. Run scripts\build_onedir.ps1 first."
}

if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null
Copy-Item -LiteralPath $dist -Destination (Join-Path $stage "Recorder") -Recurse
Copy-Item -LiteralPath $Manifest -Destination (Join-Path $stage "AppxManifest.xml")
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "Assets") -Destination (Join-Path $stage "Assets") -Recurse

$makeAppx = Find-SdkTool "MakeAppx"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $output) | Out-Null
& $makeAppx pack /d $stage /p $output /o
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Output "Created MSIX: $output"

if ($CertificatePath) {
    $signtool = Find-SdkTool "SignTool"
    & $signtool sign /fd SHA256 /f $CertificatePath /p $CertificatePassword $output
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Output "Signed MSIX: $output"
} else {
    Write-Warning "MSIX is unsigned. For local installation, sign with a trusted development certificate before sideloading."
}
