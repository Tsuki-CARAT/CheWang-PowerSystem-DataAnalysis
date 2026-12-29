$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
$file='hbase-2.6.7-hadoop3-bin.tar.gz'
if (!(Test-Path -LiteralPath $file)) {
    curl.exe -fLsS --retry 2 -o $file "https://downloads.apache.org/hbase/2.6.7/$file"
    if ($LASTEXITCODE -ne 0) { throw "Download failed" }
}
if ((Get-FileHash -Algorithm SHA512 -LiteralPath $file).Hash -ne '2E0835A3ED8E5A9114F5D878DEAFB2F7A6B1C8386BA422D1A307FCC5551D452DC7DA468729A43ACF75DCFE0B20424CB48F72ED424DFD15F81B1B3624454ED82D') {throw 'Invalid HBase archive'}
docker build --pull=false -t cpw-hbase:2.6.7 .
if ($LASTEXITCODE -ne 0) { throw "Image build failed" }
Set-Location ..
docker compose --profile hbase config --quiet
if ($LASTEXITCODE -ne 0) {throw 'Invalid Compose configuration'}
foreach ($folder in @('/cpw/hbase','/cpw/hbase-export')) {
    docker exec cpw-namenode hdfs dfs -test -d $folder
    if ($LASTEXITCODE -ne 0) {
        docker exec cpw-namenode hdfs dfs -mkdir $folder
        if ($LASTEXITCODE -ne 0) {throw 'Cannot create HDFS root'}
        $owner=if ($folder -eq '/cpw/hbase') {'hbase:users'} else {'spark:users'}
        docker exec cpw-namenode hdfs dfs -chown $owner $folder
        if ($LASTEXITCODE -ne 0) {throw 'Cannot set owner'}
    }
}
docker compose --profile hbase up -d --no-deps --pull never zk hmaster region
if ($LASTEXITCODE -ne 0) {throw 'Cannot launch HBase'}

} finally {Pop-Location}
