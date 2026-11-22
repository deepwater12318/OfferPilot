$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

$UvicornPath = "$Root\backend\.venv\Scripts\uvicorn.exe"
$NodeModulesPath = "$Root\frontend\node_modules"

if (-not (Test-Path -LiteralPath $UvicornPath)) {
    Write-Host "[OfferPilot] Missing backend virtual environment: $UvicornPath" -ForegroundColor Red
    Write-Host 'Please run: py -3.12 -m venv backend\.venv; backend\.venv\Scripts\python.exe -m pip install -e "backend[dev]"' -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path -LiteralPath $NodeModulesPath)) {
    Write-Host "[OfferPilot] Missing frontend dependencies: $NodeModulesPath" -ForegroundColor Red
    Write-Host "Please run: pnpm --dir frontend install" -ForegroundColor Yellow
    exit 1
}

$PnpmCmdObj = Get-Command pnpm.cmd -ErrorAction SilentlyContinue
if (-not $PnpmCmdObj) {
    Write-Host "[OfferPilot] Missing pnpm.cmd in PATH. Please install pnpm (npm install -g pnpm)." -ForegroundColor Red
    exit 1
}
$PnpmCmd = $PnpmCmdObj.Source

function Test-LocalPortOpen([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $connected = $iar.AsyncWaitHandle.WaitOne(200, $false)
        if ($connected) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

if (Test-LocalPortOpen 8000) {
    Write-Host "[OfferPilot] FastAPI backend is already running on http://127.0.0.1:8000" -ForegroundColor Green
} else {
    Write-Host "[OfferPilot] Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
    Start-Process -FilePath $UvicornPath `
      -ArgumentList "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
      -WorkingDirectory "$Root\backend"
}

if (Test-LocalPortOpen 5173) {
    Write-Host "[OfferPilot] Vite frontend is already running on http://127.0.0.1:5173" -ForegroundColor Green
} else {
    Write-Host "[OfferPilot] Starting Vite frontend on http://127.0.0.1:5173 ..." -ForegroundColor Cyan
    Start-Process -FilePath $PnpmCmd `
      -ArgumentList "dev" `
      -WorkingDirectory "$Root\frontend"
}

$ready = $false
for ($i = 0; $i -lt 40; $i++) {
    if (Test-LocalPortOpen 5173) {
        $ready = $true
        break
    }
    Start-Sleep -Milliseconds 500
}

if ($ready) {
    Start-Process "http://127.0.0.1:5173"
    Write-Host "[OfferPilot] Workbench opened at http://127.0.0.1:5173" -ForegroundColor Green
} else {
    Write-Host "[OfferPilot] Frontend did not become ready on http://127.0.0.1:5173 within 20s. Please inspect the Vite terminal window." -ForegroundColor Yellow
}
