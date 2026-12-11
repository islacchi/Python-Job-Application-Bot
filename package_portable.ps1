<#
.SYNOPSIS
    Build a portable ZIP of the Job Apply Bot desktop app.

.DESCRIPTION
    Builds the app with build.ps1, stages a portable copy with a
    portable.flag file and data folder template, and zips it into
    dist\JobApplyBot-portable.zip. Runtime data then lives next to the
    executable instead of %APPDATA%. dist\JobApplyBot itself is left untouched
    so the Inno Setup installer can be built from it afterwards.

.PARAMETER SkipTests
    Do not run pytest before building.

.PARAMETER Clean
    Remove build\ and dist\ before building.
#>
[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

& "$PSScriptRoot\build.ps1" -SkipTests:$SkipTests -Clean:$Clean

$stagingRoot = Join-Path $PSScriptRoot "build\portable"
$portableDir = Join-Path $stagingRoot "JobApplyBot"
if (Test-Path $stagingRoot) { Remove-Item -Recurse -Force $stagingRoot }
New-Item -ItemType Directory -Force -Path $stagingRoot | Out-Null
Copy-Item -Recurse -Path (Join-Path $PSScriptRoot "dist\JobApplyBot") -Destination $portableDir

$dataDir = Join-Path $portableDir "data"
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null

$flag = Join-Path $portableDir "portable.flag"
@(
    "Portable mode is enabled."
    "Runtime data (history.db, applications.db, .env) is stored in the data folder."
) | Set-Content -Path $flag -Encoding UTF8

$jobsCsv = Join-Path $dataDir "jobs.csv"
if (-not (Test-Path $jobsCsv)) {
    "company,role,hr_email,job_description" | Set-Content -Path $jobsCsv -Encoding UTF8
}

$zip = Join-Path $PSScriptRoot "dist\JobApplyBot-portable.zip"
if (Test-Path $zip) { Remove-Item -Force $zip }
Compress-Archive -Path $portableDir -DestinationPath $zip
Write-Host "==> Portable package ready: $zip" -ForegroundColor Green
