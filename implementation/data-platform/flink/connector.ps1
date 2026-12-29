$ErrorActionPreference='Stop'
$jar='flink-sql-connector-kafka-3.3.0-1.20.jar'
$path="org/apache/flink/flink-sql-connector-kafka/3.3.0-1.20/$jar"
foreach ($repo in @('https://repo.maven.apache.org/maven2','https://maven.aliyun.com/repository/central','https://repo.huaweicloud.com/repository/maven')){
    $hash=curl.exe -fsSL --max-time 18 "$repo/$path.sha1"
    if ($LASTEXITCODE -ne 0) {continue}
    curl.exe -fsSL --max-time 180 -o $jar "$repo/$path"
    if($LASTEXITCODE -eq 0 -and (Get-FileHash -LiteralPath $jar -Algorithm SHA1).Hash -eq $hash.Trim()){Get-FileHash -LiteralPath $jar | Format-List;break}
}
if (!(Test-Path -LiteralPath $jar) -or (Get-FileHash -LiteralPath $jar -Algorithm SHA1).Hash -ne $hash.Trim()) {throw 'Kafka connector validation failed'}