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

.EXAMPLE
    .\build.ps1 -Clean -Installer
#>
[CmdletBinding()]
param(
    [switch]$Installer,
    [switch]$SkipTests,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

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
    Write-Host "==> Installer ready: installer\Output\JobApplyBot-Setup-$version.exe" -ForegroundColor Green
}
