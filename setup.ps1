<#
  FIR Intelligence - one-time setup (Windows PowerShell).

  Usage:   powershell -ExecutionPolicy Bypass -File .\setup.ps1 [-PullModel]

  1. finds Python 3.11+
  2. creates .venv and installs requirements.txt
  3. creates .env from .env.example (if missing)
  4. checks Ollama and the configured model (-PullModel downloads it, ~4.7 GB)
  5. builds the database from src/data/firs.json (if missing)
#>
param([switch]$PullModel)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Ok($msg)   { Write-Host "    OK  $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "    !!  $msg" -ForegroundColor Yellow }

if ($PSScriptRoot.Length -gt 120) {
    Warn "This folder path is long ($($PSScriptRoot.Length) chars). If venv creation fails, move the project to a short path such as C:\dev\fir-intel."
}

# ---------------------------------------------------------------- 1. Python
Step "Looking for Python 3.11 or newer"
$candidates = @(
    @{ exe = "py";     args = @("-3.13") },
    @{ exe = "py";     args = @("-3.12") },
    @{ exe = "py";     args = @("-3.11") },
    @{ exe = "python"; args = @() }
)
$py = $null
foreach ($c in $candidates) {
    if (-not (Get-Command $c.exe -ErrorAction SilentlyContinue)) { continue }
    $ok = & $c.exe @($c.args) -c "import sys; print(sys.version_info >= (3, 11))" 2>$null
    if ($LASTEXITCODE -eq 0 -and "$ok".Trim() -eq "True") { $py = $c; break }
}
if (-not $py) { throw "Python 3.11+ not found. Install it from https://www.python.org/downloads/ and run setup again." }
Ok ("Using: " + $py.exe + " " + ($py.args -join " "))

# ---------------------------------------------------------------- 2. venv + packages
$vpy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
Step "Creating the virtual environment (.venv)"
if (Test-Path $vpy) {
    Ok ".venv already exists"
} else {
    & $py.exe @($py.args) -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $vpy)) { throw "venv creation failed. Try a shorter project path, e.g. C:\dev\fir-intel." }
    Ok ".venv created"
}

Step "Installing packages from requirements.txt (first time takes a few minutes)"
& $vpy -m pip install --disable-pip-version-check -q --upgrade pip
& $vpy -m pip install --disable-pip-version-check -q -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed (see messages above)." }
Ok "packages installed"

# ---------------------------------------------------------------- 3. .env
Step "Configuration"
if (Test-Path ".env") { Ok ".env already exists" } else { Copy-Item ".env.example" ".env"; Ok ".env created from .env.example" }
$model = "qwen2.5:7b"
$line = Select-String -Path ".env" -Pattern "^\s*OLLAMA_MODEL\s*=\s*(.+)$" | Select-Object -First 1
if ($line) { $model = $line.Matches[0].Groups[1].Value.Trim() }

# ---------------------------------------------------------------- 4. Ollama
Step "Checking Ollama (local language model)"
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Warn "Ollama is not installed. The tool still works with the rule-based extractor."
    Warn "For LLM extraction install it from https://ollama.com and run: ollama pull $model"
} else {
    $list = (& ollama list 2>$null) -join "`n"
    if ($list -match [regex]::Escape($model)) {
        Ok "Ollama is installed and $model is available"
    } elseif ($PullModel) {
        Write-Host "    downloading $model ..."
        & ollama pull $model
        Ok "$model downloaded"
    } else {
        Warn "Model $model is not downloaded yet. Run:  ollama pull $model   (or re-run setup with -PullModel)"
    }
}

# ---------------------------------------------------------------- 5. database
Step "Building the database"
if (Test-Path "fir_intel.db") {
    Ok "fir_intel.db already exists (delete it to rebuild from scratch)"
} else {
    & $vpy -m src.pipeline
    if ($LASTEXITCODE -ne 0) { throw "Building the database failed (see messages above)." }
    Ok "fir_intel.db built"
}

Write-Host "`nSetup complete. Start the tool with:  powershell -ExecutionPolicy Bypass -File .\run.ps1`n" -ForegroundColor Green
