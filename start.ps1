# One-click local start for Windows (no Docker needed).
#   Right-click > "Run with PowerShell", or in a terminal:  powershell -ExecutionPolicy Bypass -File .\start.ps1
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }

# 1) Python
Step "Checking Python (3.10 - 3.13)"
$python = $null; $pyArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
  foreach ($v in @("3.12", "3.13", "3.11", "3.10")) {
    & py "-$v" --version *> $null
    if ($LASTEXITCODE -eq 0) { $python = "py"; $pyArgs = @("-$v"); break }
  }
}
if (-not $python -and (Get-Command python -ErrorAction SilentlyContinue)) {
  $ver = (& python -c "import sys; print('%d.%d' % sys.version_info[:2])")
  if ($ver -in @("3.10", "3.11", "3.12", "3.13")) { $python = "python" }
}
if (-not $python) {
  Write-Host "Python 3.10-3.13 not found. Install Python 3.12 from https://www.python.org/downloads/ (tick 'Add to PATH')." -ForegroundColor Red; exit 1
}
& $python @pyArgs --version

# 2) Virtual environment + dependencies
if (-not (Test-Path ".venv")) {
  Step "Creating virtual environment (.venv)"
  & $python @pyArgs -m venv .venv
}
$venvPy = ".\.venv\Scripts\python.exe"
Step "Installing / updating Python packages (first time takes a few minutes)"
& $venvPy -m pip install --upgrade pip -q
& $venvPy -m pip install -r backend\requirements.txt -q

# 3) Web UI
if (-not (Test-Path "frontend\dist\index.html")) {
  if (Get-Command npm -ErrorAction SilentlyContinue) {
    $nodeVer = [version]((node --version).TrimStart("v"))
    if ($nodeVer -lt [version]"22.12.0") {
      Write-Host "Node.js $nodeVer is too old for the UI build (needs 22.12+). Update it: winget upgrade OpenJS.NodeJS.LTS" -ForegroundColor Yellow
    }
    Step "Building the web UI"
    Push-Location frontend; npm ci --no-audit --no-fund; npm run build; Pop-Location
  } else {
    Write-Host "Node.js not found, so the web UI can't be built. Install Node.js LTS from https://nodejs.org (or use Docker). The API still works at http://localhost:8000/docs" -ForegroundColor Yellow
  }
}

# 4) .env
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env"; Write-Host "Created .env from .env.example" }
$envText = Get-Content ".env" -Raw
$provider = if ($envText -match "(?m)^\s*LLM_PROVIDER\s*=\s*(\S+)") { $Matches[1] } else { "ollama" }
$model = if ($envText -match "(?m)^\s*LLM_MODEL\s*=\s*(\S+)") { $Matches[1] } else { "gemma4:e2b" }

# 5) Ollama (only for the local provider)
if ($provider -eq "ollama") {
  Step "Checking Ollama"
  if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Host "Ollama is not installed. Download it from https://ollama.com/download, install, then run this script again." -ForegroundColor Yellow
    Write-Host "(Or set LLM_PROVIDER=openai in .env to use a free API key instead.)"
    exit 1
  }
  $list = ollama list 2>$null | Out-String
  if ($list -notmatch [regex]::Escape($model)) {
    Step "Downloading the AI model $model (one time, a few GB)"
    ollama pull $model
  }
}

# 6) Run
Step "Starting on http://localhost:8000  (Ctrl+C to stop)"
Start-Job -ScriptBlock { Start-Sleep 8; Start-Process "http://localhost:8000" } | Out-Null
& $venvPy -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
