$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    docker cp ./export.py cpw-spark:/tmp/cpw_hb_export.py
    if ($LASTEXITCODE -ne 0) {throw 'Cannot copy export job'}
    docker exec -e HADOOP_USER_NAME=spark cpw-spark /opt/spark/bin/spark-submit --master 'local[4]' --driver-memory 2304m --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=12 --conf spark.hadoop.dfs.client.use.datanode.hostname=true --conf spark.sql.sources.partitionColumnTypeInference.enabled=false --conf spark.sql.session.timeZone=Asia/Shanghai /tmp/cpw_hb_export.py
    if ($LASTEXITCODE -ne 0) {throw 'Source verification or Spark export failed'}
    foreach ($item in @('hb_manifest.json','street_dim.csv')) {
        docker cp "cpw-spark:/tmp/$item" .
        if ($LASTEXITCODE -ne 0) {throw 'Missing export evidence'}
    }
} finally {Pop-Location}