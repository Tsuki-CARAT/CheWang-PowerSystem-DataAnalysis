param([switch]$Earliest)
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    ./build.ps1
    $active=(Invoke-RestMethod http://127.0.0.1:18081/jobs/overview).jobs | Where-Object {$_.name -eq 'CPW-P3-15min' -and $_.state -notin @('CANCELED','FAILED','FINISHED')}
    if($active){throw "Already active $($active.jid)"}
    $mode=if($Earliest){'earliest'}else{'committed'}
    docker exec cpw-flink-jm flink run -d -c CpwJob /cpw/cpw-job.jar $mode
    if($LASTEXITCODE){throw 'Submission failed'}
} finally {Pop-Location}