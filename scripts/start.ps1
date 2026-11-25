param(
    [switch]$Restart,
    [switch]$NoBrowser
)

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

function Stop-PortProcess([int]$Port) {
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if (-not $conns) {
        return
    }
    $pidsToStop = New-Object System.Collections.Generic.HashSet[int]
    foreach ($conn in $conns) {
        $procId = [int]$conn.OwningProcess
        if ($procId -gt 0) {
            [void]$pidsToStop.Add($procId)
            $procInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $procId" -ErrorAction SilentlyContinue
            if ($procInfo -and $procInfo.ParentProcessId -gt 0) {
                $parentInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $($procInfo.ParentProcessId)" -ErrorAction SilentlyContinue
                if ($parentInfo -and $parentInfo.CommandLine -match 'uvicorn|vite|pnpm') {
                    [void]$pidsToStop.Add([int]$parentInfo.ProcessId)
                }
            }
        }
    }
    foreach ($targetPid in $pidsToStop) {
        Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
    }
    for ($i = 0; $i -lt 15; $i++) {
        if (-not (Test-LocalPortOpen $Port)) {
            break
        }
        Start-Sleep -Milliseconds 200
    }
}

if ($Restart) {
    Write-Host "[OfferPilot] Restarting existing backend/frontend processes..." -ForegroundColor Yellow
    Stop-PortProcess 8000
    Stop-PortProcess 5173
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

$backendReady = $false
$frontendReady = $false
for ($i = 0; $i -lt 40; $i++) {
    if (-not $backendReady -and (Test-LocalPortOpen 8000)) {
        $backendReady = $true
    }
    if (-not $frontendReady -and (Test-LocalPortOpen 5173)) {
        $frontendReady = $true
    }
    if ($backendReady -and $frontendReady) {
        break
    }
    Start-Sleep -Milliseconds 500
}

if ($backendReady) {
    Write-Host "[OfferPilot] Backend is ready at http://127.0.0.1:8000" -ForegroundColor Green
} else {
    Write-Host "[OfferPilot] Backend did not become ready on http://127.0.0.1:8000 within 20s. Please inspect the Uvicorn terminal window." -ForegroundColor Yellow
}

if ($frontendReady) {
    if (-not $NoBrowser) {
        Start-Process "http://127.0.0.1:5173"
    }
    Write-Host "[OfferPilot] Workbench is ready at http://127.0.0.1:5173" -ForegroundColor Green
} else {
    Write-Host "[OfferPilot] Frontend did not become ready on http://127.0.0.1:5173 within 20s. Please inspect the Vite terminal window." -ForegroundColor Yellow
}
