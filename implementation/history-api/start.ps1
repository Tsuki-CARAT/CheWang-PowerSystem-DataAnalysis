$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    $wd=(Get-Location).Path
    $web=(Resolve-Path -LiteralPath '../../preparation/dashboard/web').Path
    if (Get-NetTCPConnection -LocalPort 8320,8197 -State Listen -ErrorAction SilentlyContinue) {
        throw 'History API or web port already bound'
    }
    New-Item -ItemType Directory -Force -Path .runtime | Out-Null
    docker cp cpw-mysql:/var/lib/mysql/ca.pem .runtime/mysql-ca.pem
    if ($LASTEXITCODE) {throw 'Cannot read local MySQL CA'}
    $p=Start-Process -WindowStyle Hidden -FilePath (Join-Path $wd '.venv/Scripts/python.exe') -ArgumentList @('-m','uvicorn','app:app','--host','127.0.0.1','--port','8320') -WorkingDirectory $wd -RedirectStandardError (Join-Path $wd '.runtime/api-error.log') -RedirectStandardOutput (Join-Path $wd '.runtime/api.log') -PassThru
    $ready=$false
    for ($i=0;$i -lt 15;$i++) {
        Start-Sleep -Milliseconds 700
        if ($p.HasExited){break}
        try {
            $health=Invoke-RestMethod -Uri 'http://127.0.0.1:8320/api/v1/health' -TimeoutSec 4
            if ($health.read_only) {$ready=$true;break}
        } catch {}
    }
    if (!$ready){throw 'API unavailable. Inspect .runtime/api-error.log'}
    $env:CPW_API='http://127.0.0.1:8320'
    $env:CPW_AGENT='http://127.0.0.1:8318'
    $env:CPW_MODEL=$env:CPW_API
    $env:CPW_STREAM=$env:CPW_API
    $n=Start-Process -WindowStyle Hidden -FilePath (Get-Command node.exe).Source -ArgumentList @('node_modules/vite/bin/vite.js','--host','127.0.0.1','--port','8197','--strictPort') -WorkingDirectory $web -RedirectStandardError (Join-Path $wd '.runtime/web-error.log') -RedirectStandardOutput (Join-Path $wd '.runtime/web.log') -PassThru
    Start-Sleep -Seconds 2
    if ($n.HasExited){throw 'Vite unavailable'}
    $k=Invoke-RestMethod -Uri 'http://127.0.0.1:8197/api/v1/kpi?dt=2026-09-07' -TimeoutSec 10
    if ($k.meta.source -ne 'mysql'){throw 'Unexpected data source'}
    $fc=Invoke-RestMethod -Uri 'http://127.0.0.1:8197/api/v1/forecast/series?dt=2026-09-07' -TimeoutSec 10
    if ($fc.meta.placeholder -ne $false -or $fc.meta.model_version -ne 'cpw-swin-v5') {throw 'Forecast proxy not ready'}
    $rt=Invoke-RestMethod -Uri 'http://127.0.0.1:8197/api/v1/realtime/current' -TimeoutSec 10
    if ($rt.meta.source_mode -ne 'ods_replay' -or $rt.meta.source -ne 'mysql') {throw 'Realtime proxy not ready'}
    "API $($p.Id) WEB $($n.Id) | http://127.0.0.1:8197/ | $($k.meta.source) $($k.data.energy_kwh)"
} finally {Pop-Location}