<#
.SYNOPSIS
  Creates the venv (first run), installs dependencies and starts the app locally.

.EXAMPLE
  ./scripts/run.ps1              # web app on http://127.0.0.1:8070
  ./scripts/run.ps1 -WithMcp     # also start the F&O mock MCP (8765) and the memo portal MCP server (8766)
  ./scripts/run.ps1 -Reseed      # regenerate synthetic data before starting
  # Exercise the production connector code path locally: start with -WithMcp and set in .env
  #   ERP_MODE=mcp, ERP_MCP_URL=http://127.0.0.1:8765/mcp, MEMO_MODE=mcp, MEMO_MCP_URL=http://127.0.0.1:8766/mcp
#>
[CmdletBinding()]
param([switch]$WithMcp, [switch]$Reseed)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    python -m venv .venv
    & $py -m pip install --upgrade pip
    & $py -m pip install -r requirements-dev.txt -c requirements.lock
    if ($LASTEXITCODE -ne 0) { throw "Dependency install failed. If TLS errors occur on a managed machine, try: uv pip install --python .venv\Scripts\python.exe --system-certs -r requirements-dev.txt -c requirements.lock" }
}

if (-not (Test-Path (Join-Path $root ".env"))) {
    Write-Warning "No .env found: the agent chat is disabled (inbox, checks and confirmations still work). Copy .env.example to .env."
}

$env:PYTHONIOENCODING = "utf-8"
if ($Reseed) { & $py -m app.seed }

if ($WithMcp) {
    Write-Host "Starting F&O mock MCP server on http://127.0.0.1:8765/mcp ..." -ForegroundColor Cyan
    Start-Process -FilePath $py -ArgumentList "-m", "app.fo_mcp_server" -WorkingDirectory $root -WindowStyle Minimized
    Write-Host "Starting memo portal MCP server (mock backend) on http://127.0.0.1:8766/mcp ..." -ForegroundColor Cyan
    Start-Process -FilePath $py -ArgumentList "-m", "app.memo_mcp_server" -WorkingDirectory $root -WindowStyle Minimized
}

Write-Host "Starting web app on http://127.0.0.1:$(if ($env:APP_PORT) { $env:APP_PORT } else { 8070 }) ..." -ForegroundColor Green
& $py -m app.main
