#Requires -Version 5.1
<#
.SYNOPSIS
    Builds Aelivrya.

.DESCRIPTION
    Default: a folder build (dist\Aelivrya\) zipped to dist\Aelivrya-win64.zip — this is what
    releases ship. A folder build has no onefile parent/child handshake, so it starts faster
    and cannot hit PyInstaller's "invalid originating onefile parent process" error.

.PARAMETER OneFile
    Build a single self-contained exe instead (dist\Aelivrya.exe). Works, but updates cannot
    replace a running onefile binary safely.

.EXAMPLE
    .\build.ps1

.EXAMPLE
    .\build.ps1 -OneFile
#>
[CmdletBinding()]
param(
    [switch]$OneDir
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$python = Join-Path $root "venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    python -m venv venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $python)) {
        throw "Could not create the virtual environment. Install Python 3.10+ from https://python.org"
    }
}

Write-Host "Installing build dependencies..." -ForegroundColor Cyan
& $python -m pip install --upgrade pip --quiet
& $python -m pip install --quiet -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }

Write-Host "Stamping version resource..." -ForegroundColor Cyan
& $python tools\make_version_info.py

$mode = if ($OneDir) { "--onedir" } else { "--onefile" }

Write-Host "Building ($mode)..." -ForegroundColor Cyan
& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --uac-admin `
    --name Aelivrya `
    --version-file build/version_info.txt `
    --icon assets/app.ico `
    --add-data "assets;assets" `
    --exclude-module PIL `
    --collect-all customtkinter `
    $mode `
    main.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

if (-not $OneDir) {
    $exe = Join-Path $root "dist\Aelivrya.exe"
    if (-not (Test-Path $exe)) { throw "Build finished but $exe is missing." }
    $size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host ""
    Write-Host "Built: $exe ($size MB)" -ForegroundColor Green
} else {
    $folder = Join-Path $root "dist\Aelivrya"
    $exe = Join-Path $folder "Aelivrya.exe"
    if (-not (Test-Path $exe)) { throw "Build finished but $exe is missing." }

    $zip = Join-Path $root "dist\Aelivrya-win64.zip"
    if (Test-Path $zip) { Remove-Item $zip -Force }
    Compress-Archive -Path $folder -DestinationPath $zip -CompressionLevel Optimal

    $size = [math]::Round((Get-Item $zip).Length / 1MB, 1)
    Write-Host ""
    Write-Host "Built: $zip ($size MB)" -ForegroundColor Green
    Write-Host "Release asset: upload this zip. Users extract it and run Aelivrya\Aelivrya.exe."
}

Write-Host "Run it, then accept the UAC prompt. No Python is required on the target machine."
