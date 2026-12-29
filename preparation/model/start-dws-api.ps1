$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$python = Join-Path $root '.venv-cpw-model/python.exe'
$logs = Join-Path $root 'implementation/history-api/.runtime'
if (Get-NetTCPConnection -LocalPort 8014 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 8014 is occupied. Verify its owner before stopping any process.'
}
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$env:CUBLAS_WORKSPACE_CONFIG = ':4096:8'
$process = Start-Process -WindowStyle Hidden -FilePath $python -ArgumentList @(
    '-m','uvicorn','dws_api:app','--app-dir','preparation/model',
    '--host','127.0.0.1','--port','8014','--workers','1'
) -WorkingDirectory $root -RedirectStandardOutput (Join-Path $logs 'dws-worker.log') -RedirectStandardError (Join-Path $logs 'dws-worker-error.log') -PassThru
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    if ($process.HasExited) { throw 'DWS worker exited. Inspect dws-worker-error.log.' }
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8014/health' -TimeoutSec 20
        if ($health.inference_ready -and $health.release_id -eq 'cpw-dws-v5-20260907-63dc369943ed') {
            $health | ConvertTo-Json
            exit 0
        }
    } catch {}
    Start-Sleep -Milliseconds 500
}
throw 'DWS worker readiness timed out. Inspect logs. No fallback was started.'
