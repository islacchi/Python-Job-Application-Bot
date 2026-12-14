<#
.SYNOPSIS
    Build the Job Apply Bot desktop app with PyInstaller.

.DESCRIPTION
    Runs the test suite, then bundles the app into dist\JobApplyBot.
    Optionally compiles the Inno Setup installer.

.PARAMETER Installer
    Compile installer\JobApplyBot.iss with Inno Setup (ISCC.exe).

.PARAMETER SkipTests
    Do not run pytest before building.

.PARAMETER Clean
    Remove build\ and dist\ before building.

.PARAMETER Sign
    Authenticode-sign the exe and installer. Requires signtool.exe (Windows
    SDK) and JOB_APPLY_BOT_CERT_PFX (+ optional JOB_APPLY_BOT_CERT_PASSWORD).

.EXAMPLE
    .\build.ps1 -Clean -Installer

.EXAMPLE
    .\build.ps1 -Installer -Sign
#>
[CmdletBinding()]
param(
    [switch]$Installer,
    [switch]$SkipTests,
    [switch]$Clean,
    [switch]$Sign
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Invoke-CodeSign {
    param([string]$FilePath)
    if (-not $Sign) { return }
    if (-not (Test-Path $FilePath)) { throw "Cannot sign missing file: $FilePath" }

    $pfx = $env:JOB_APPLY_BOT_CERT_PFX
    if (-not $pfx -or -not (Test-Path $pfx)) {
        throw "Set JOB_APPLY_BOT_CERT_PFX to a .pfx certificate before using -Sign."
    }
    $signtool = (Get-Command signtool.exe -ErrorAction SilentlyContinue).Source
    if (-not $signtool) {
        $signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" `
            -ErrorAction SilentlyContinue | Sort-Object FullName -Descending |
            Select-Object -First 1 -ExpandProperty FullName
    }
    if (-not $signtool) { throw "signtool.exe not found. Install the Windows SDK." }

    $timestamp = if ($env:JOB_APPLY_BOT_TIMESTAMP_URL) {
        $env:JOB_APPLY_BOT_TIMESTAMP_URL
    } else {
        "http://timestamp.digicert.com"
    }
    $arguments = @("sign", "/fd", "SHA256", "/f", $pfx)
    if ($env:JOB_APPLY_BOT_CERT_PASSWORD) {
        $arguments += @("/p", $env:JOB_APPLY_BOT_CERT_PASSWORD)
    }
    $arguments += @("/tr", $timestamp, "/td", "SHA256", $FilePath)
    & $signtool @arguments
    if ($LASTEXITCODE -ne 0) { throw "Code signing failed for $FilePath" }
    Write-Host "==> Signed $FilePath" -ForegroundColor Green
}

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    $python = "python"
}

if ($Clean) {
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "$PSScriptRoot\build", "$PSScriptRoot\dist"
}

if (-not $SkipTests) {
    Write-Host "==> Running tests" -ForegroundColor Cyan
    & $python -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Tests failed; build aborted." }
}

Write-Host "==> Building with PyInstaller" -ForegroundColor Cyan
& $python tools\sync_version.py
if ($LASTEXITCODE -ne 0) { throw "Version sync failed." }
& $python -m PyInstaller --noconfirm --clean JobApplyBot.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

Write-Host "==> Bundle ready: dist\JobApplyBot\JobApplyBot.exe" -ForegroundColor Green
Invoke-CodeSign (Join-Path $PSScriptRoot "dist\JobApplyBot\JobApplyBot.exe")

if ($Installer) {
    Write-Host "==> Compiling Inno Setup installer" -ForegroundColor Cyan
    $candidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    )
    $iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) {
        $command = Get-Command iscc -ErrorAction SilentlyContinue
        if ($command) { $iscc = $command.Source }
    }
    if (-not $iscc) {
        throw "Inno Setup (ISCC.exe) not found. Install it with: winget install JRSoftware.InnoSetup"
    }
    & $iscc "installer\JobApplyBot.iss"
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }
    $version = (& $python -c "from app.version import __version__; print(__version__)").Trim()
    Invoke-CodeSign (Join-Path $PSScriptRoot "installer\Output\JobApplyBot-Setup-$version.exe")
    Write-Host "==> Installer ready: installer\Output\JobApplyBot-Setup-$version.exe" -ForegroundColor Green
}
