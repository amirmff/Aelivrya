#Requires -Version 5.1
<#
.SYNOPSIS
    Builds a self-contained Aelivrya executable.

.DESCRIPTION
    Creates a virtual environment if needed, installs the build dependencies, and runs
    PyInstaller. The default output is a single file (dist\Aelivrya.exe) that runs on any
    Windows 10/11 x64 machine without Python installed.

.PARAMETER OneDir
    Build a folder (dist\Aelivrya\) instead of a single file. Starts faster because nothing
    is extracted to %TEMP% at launch, but it must be distributed as a folder.

.EXAMPLE
    .\build.ps1

.EXAMPLE
    .\build.ps1 -OneDir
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

$mode = if ($OneDir) { "--onedir" } else { "--onefile" }

Write-Host "Stamping version resource..." -ForegroundColor Cyan
& $python tools\make_version_info.py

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

if ($OneDir) {
    $exe = Join-Path $root "dist\Aelivrya\Aelivrya.exe"
} else {
    $exe = Join-Path $root "dist\Aelivrya.exe"
}

if (-not (Test-Path $exe)) { throw "Build finished but $exe is missing." }

$size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host ""
Write-Host "Built: $exe ($size MB)" -ForegroundColor Green
Write-Host "Run it, then accept the UAC prompt. No Python is required on the target machine."
