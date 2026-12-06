param(
  [switch]$Lan,
  [int]$Port = 8080,
  [switch]$NoWorker
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
  Write-Host "Python venv not found. Create it with:" -ForegroundColor Red
  Write-Host "  python -m venv .venv"
  Write-Host "  .venv\Scripts\python -m pip install -e ."
  exit 2
}

$index = Join-Path $root "web\dist\index.html"
if (-not (Test-Path $index)) {
  Write-Host "Frontend build not found. Running npm build..." -ForegroundColor Yellow
  Push-Location (Join-Path $root "web")
  npm.cmd install --no-audit --no-fund
  npm.cmd run build
  Pop-Location
}

$cliArgs = @("-m", "auto_research.cli", "serve", "--port", "$Port")
if ($Lan) { $cliArgs += "--lan" }
if ($NoWorker) { $cliArgs += "--no-worker" }

Write-Host "Starting Auto Research Lab (Ctrl+C stops the API and spawned worker)..." -ForegroundColor Cyan
& $python @cliArgs
