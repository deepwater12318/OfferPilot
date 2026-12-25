<#
.SYNOPSIS
    OfferPilot 本地开发环境一键启动脚本（FastAPI 后端 + Vite 前端工作台）
.PARAMETER Restart
    若指定，先清理占用 8000 / 5173 端口的已有进程，再重新拉起前后端服务
.PARAMETER NoBrowser
    若指定，服务就绪后不自动拉起默认浏览器打开工作台地址
#>
param(
    [switch]$Restart,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
# 定位项目根目录（scripts 目录的上一级）
$Root = Split-Path -Parent $PSScriptRoot

$UvicornPath = "$Root\backend\.venv\Scripts\uvicorn.exe"
$NodeModulesPath = "$Root\frontend\node_modules"

# 第一步：环境依赖前置检查（后端 venv、前端 node_modules、全局 pnpm）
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

<#
.DESCRIPTION
    检测本地回环指定端口是否已处于监听状态（200ms 快速 TCP 探测）
#>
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

<#
.DESCRIPTION
    终止占用指定监听端口的进程及其相关父进程（uvicorn/vite/pnpm），并等待端口释放
#>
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
            # 若父进程同样是 uvicorn/vite/pnpm 包装器，一并纳入清理列表防止自动重启或残留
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
    # 最多轮询 3 秒（15 * 200ms），确认端口已释放
    for ($i = 0; $i -lt 15; $i++) {
        if (-not (Test-LocalPortOpen $Port)) {
            break
        }
        Start-Sleep -Milliseconds 200
    }
}

# 第二步：若传入 -Restart 参数，先清理旧的后端 (8000) 与前端 (5173) 进程
if ($Restart) {
    Write-Host "[OfferPilot] Restarting existing backend/frontend processes..." -ForegroundColor Yellow
    Stop-PortProcess 8000
    Stop-PortProcess 5173
}

# 第三步：检查并按需启动 FastAPI 后端（监听 127.0.0.1:8000，开启热重载）
if (Test-LocalPortOpen 8000) {
    Write-Host "[OfferPilot] FastAPI backend is already running on http://127.0.0.1:8000" -ForegroundColor Green
} else {
    Write-Host "[OfferPilot] Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
    Start-Process -FilePath $UvicornPath `
      -ArgumentList "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
      -WorkingDirectory "$Root\backend"
}

# 第四步：检查并按需启动 Vite 前端开发服务器（默认监听 127.0.0.1:5173）
if (Test-LocalPortOpen 5173) {
    Write-Host "[OfferPilot] Vite frontend is already running on http://127.0.0.1:5173" -ForegroundColor Green
} else {
    Write-Host "[OfferPilot] Starting Vite frontend on http://127.0.0.1:5173 ..." -ForegroundColor Cyan
    Start-Process -FilePath $PnpmCmd `
      -ArgumentList "dev" `
      -WorkingDirectory "$Root\frontend"
}

# 第五步：轮询等待前后端端口就绪（最长等待 20 秒 = 40 * 500ms）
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

# 第六步：输出就绪状态，并在未指定 -NoBrowser 时自动打开前端工作台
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
