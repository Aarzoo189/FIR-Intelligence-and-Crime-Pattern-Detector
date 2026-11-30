<#
  FIR Intelligence - start the dashboard.

  Usage:   powershell -ExecutionPolicy Bypass -File .\run.ps1 [-Port 8000] [-NoBrowser]

  Builds the database first if it is missing, then serves the dashboard at
  http://localhost:<Port> and opens it in your browser. Stop with Ctrl+C.
#>
param([int]$Port = 8000, [switch]$NoBrowser)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$vpy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $vpy)) {
    Write-Host "The environment is not set up yet. Run:  powershell -ExecutionPolicy Bypass -File .\setup.ps1" -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path "fir_intel.db")) {
    Write-Host "Building the database (first run)..." -ForegroundColor Cyan
    & $vpy -m src.pipeline
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$url = "http://localhost:$Port"
if (-not $NoBrowser) {
    # open the browser once the server has had a moment to start
    Start-Job -ScriptBlock { param($u) Start-Sleep -Seconds 3; Start-Process $u } -ArgumentList $url | Out-Null
}
Write-Host "FIR Intelligence is running at $url  (press Ctrl+C to stop)" -ForegroundColor Green
& $vpy -m uvicorn src.api.main:app --host 127.0.0.1 --port $Port
