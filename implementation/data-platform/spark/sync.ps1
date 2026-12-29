param([ValidatePattern('^[0-9a-f]{10}$')][string]$ResumeId)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    docker exec -e "CPW_RESUME=$ResumeId" cpw-spark bash /cpw/run.sh
    if ($LASTEXITCODE -ne 0) { throw 'Spark delivery failed. Check the run output.' }
    docker cp cpw-spark:/tmp/cpw_sync.json ./latest.json
    if ($LASTEXITCODE -ne 0) { throw 'Cannot collect report.' }
    docker cp cpw-spark:/tmp/cpw_schema.sql ./mysql_schema.sql
    if ($LASTEXITCODE -ne 0) { throw 'Cannot collect schema.' }
    $report = Get-Content -Raw -Encoding utf8 ./latest.json | ConvertFrom-Json
    Copy-Item -LiteralPath ./latest.json -Destination ("audit_" + $report.run + ".json")
} finally { Pop-Location }
