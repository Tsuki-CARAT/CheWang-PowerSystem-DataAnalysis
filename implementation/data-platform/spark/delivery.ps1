param([switch]$HistoryOnly,[switch]$ForecastOnly,[ValidatePattern('^[0-9a-f]{10}$')][string]$ResumeId)
$ErrorActionPreference='Stop'
if ($HistoryOnly -and $ForecastOnly) {throw 'Choose just one mode'}
Push-Location $PSScriptRoot
try {
    function Invoke-CpwDeliveryCheck([string]$ScriptName) {
        $script:releaseId=$null
        docker exec -e "CPW_FORECAST_RESUME=$ResumeId" cpw-spark /opt/spark/bin/spark-submit --master 'local[4]' --driver-memory 2304m --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=8 --conf spark.hadoop.dfs.client.use.datanode.hostname=true --conf spark.sql.sources.partitionColumnTypeInference.enabled=false --conf spark.sql.session.timeZone=Asia/Shanghai --conf spark.ui.showConsoleProgress=false --jars /jdbc/mysql.jar "/cpw/$ScriptName" | ForEach-Object {
            if ($_ -match '^CPW SUCCESS ([a-f0-9]{10}) ') {$script:releaseId=$Matches[1]}
            Write-Output $_
        }
        if ($LASTEXITCODE -ne 0) {throw "Spark delivery failed at $ScriptName"}
    }
    if (-not $ForecastOnly) {
        Invoke-CpwDeliveryCheck 'check_history.py'
        docker cp cpw-spark:/tmp/step16_history.json ./step16_history.json
        if ($LASTEXITCODE -ne 0) {throw 'History report unavailable'}
    }
    if (-not $HistoryOnly) {
        Invoke-CpwDeliveryCheck 'sync_forecast.py'
        if (!$script:releaseId) {throw 'Missing release id'}
        docker cp "cpw-spark:/tmp/cpw_forecast_${script:releaseId}.json" "./forecast_${script:releaseId}.json"
        if ($LASTEXITCODE -ne 0) {throw 'Forecast report unavailable'}
        docker cp cpw-spark:/tmp/cpw_forecast_schema.sql ./forecast_schema.sql
        if ($LASTEXITCODE -ne 0) {throw 'Forecast schema unavailable'}
    }
} finally {Pop-Location}