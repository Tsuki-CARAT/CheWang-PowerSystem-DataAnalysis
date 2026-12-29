param([switch]$CheckOnly)
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    $batch=Get-Content -Raw -Encoding utf8 ./hb_manifest.json | ConvertFrom-Json
    $mode=if($CheckOnly){'check'}else{'sync'}
    $logName="audit_$mode.txt"
    $out=docker exec cpw-hmaster bash /cpw/import.sh $batch.run $batch.sample_street $mode 2>&1
    $rc=$LASTEXITCODE
    $lines=$out | ForEach-Object { "$_" } | Where-Object { $_ -match '^CPW9 ' }
    $lines
    if ($rc -ne 0) {
        $out | Select-Object -Last 45
        throw "HBase import/verification failed"
    }
    $passes=if ($CheckOnly) {1} else {2}
    if (@($lines | Where-Object { $_ -match '^CPW9 PASS [12] 181790$' }).Count -ne $passes){throw "Incomplete verification"}
    $lines | Set-Content -Encoding utf8 $logName
} finally { Pop-Location }
