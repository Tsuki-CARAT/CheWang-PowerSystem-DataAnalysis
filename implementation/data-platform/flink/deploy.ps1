$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    $jar='flink-sql-connector-kafka-3.3.0-1.20.jar'
    if (!(Test-Path -LiteralPath $jar)){./connector.ps1}
    if ((Get-FileHash -LiteralPath $jar -Algorithm SHA256).Hash -ne '1086F3EEE73D727E234860FCD03ADAFC0D76F2FC70A25D39C36427693FFF749D') {throw 'Connector mismatch'}
    docker compose --profile flink config --quiet
    if($LASTEXITCODE){throw 'compose config failed'}
    docker compose --profile flink up -d --no-deps flink-jm flink-tm
    if ($LASTEXITCODE) {throw 'Flink failed'}
    docker exec -u 0 cpw-flink-jm chown flink:flink /checkpoints
    if($LASTEXITCODE){throw 'Checkpoint volume permissions'}
    for ($i=0;$i -lt 50;$i++){
        try {
            $o=Invoke-RestMethod http://127.0.0.1:18081/overview -TimeoutSec 3
            if($o.taskmanagers -ge 1){$o;break}
        } catch {}
        Start-Sleep -Seconds 2
    }
    if(!$o.taskmanagers){throw 'No registered task manager'}
} finally {Pop-Location}