$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    $dest='runs/dws-h1'
    if(Test-Path -LiteralPath "$dest/snapshot"){throw 'Snapshot exists. Reuse it or choose a new run directory.'}
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    $temp='/tmp/cpw-h1-'+[guid]::NewGuid().ToString('N')
    docker cp ./dws_export.py "cpw-spark:${temp}.py"
    if($LASTEXITCODE){throw 'Script transfer failed'}
    docker exec cpw-spark /opt/spark/bin/spark-submit --master 'local[4]' --driver-memory 2304m --conf spark.ui.enabled=false --conf spark.hadoop.dfs.client.use.datanode.hostname=true --conf spark.sql.sources.partitionColumnTypeInference.enabled=false --conf spark.sql.session.timeZone=Asia/Shanghai "$temp.py" "$temp"
    if($LASTEXITCODE){throw 'DWS read failed'}
    docker cp "cpw-spark:$temp" "$dest/snapshot"
    if($LASTEXITCODE){throw 'Snapshot transfer failed'}
} finally {Pop-Location}