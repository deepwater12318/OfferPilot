$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

$UvicornPath = "$Root\backend\.venv\Scripts\uvicorn.exe"
$NodeModulesPath = "$Root\frontend\node_modules"

if (-not (Test-Path -LiteralPath $UvicornPath)) {
    Write-Host "[OfferPilot] Missing backend virtual environment: $UvicornPath" -ForegroundColor Red
    Write-Host 'Please run: py -3.12 -m venv backend\.venv && backend\.venv\Scripts\python.exe -m pip install -e "backend[dev]"' -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path -LiteralPath $NodeModulesPath)) {
    Write-Host "[OfferPilot] Missing frontend dependencies: $NodeModulesPath" -ForegroundColor Red
    Write-Host "Please run: pnpm --dir frontend install" -ForegroundColor Yellow
    exit 1
}

Write-Host "[OfferPilot] Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Start-Process -FilePath $UvicornPath `
  -ArgumentList "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
  -WorkingDirectory "$Root\backend"

Write-Host "[OfferPilot] Starting Vite frontend on http://127.0.0.1:5173 ..." -ForegroundColor Cyan
Start-Process -FilePath "pnpm" `
  -ArgumentList "--dir", "$Root\frontend", "dev" `
  -WorkingDirectory "$Root"

Start-Sleep -Seconds 3
Start-Process "http://127.0.0.1:5173"
Write-Host "[OfferPilot] Workbench opened at http://127.0.0.1:5173" -ForegroundColor Green
