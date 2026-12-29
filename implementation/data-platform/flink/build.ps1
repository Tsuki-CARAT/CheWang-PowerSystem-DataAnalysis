$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
  if (!(Test-Path -LiteralPath ./lib/flink-dist-1.20.2.jar)){
    New-Item -ItemType Directory -Path ./lib -Force | Out-Null
    docker cp cpw-flink-jm:/opt/flink/lib/. ./lib/
    if($LASTEXITCODE){throw 'Cannot read Flink libraries'}
  }
  New-Item -ItemType Directory -Path ./build -Force | Out-Null
  javac -encoding UTF-8 --release 17 -proc:none -cp "lib/*;flink-sql-connector-kafka-3.3.0-1.20.jar" -d ./build ./CpwJob.java
  if($LASTEXITCODE){throw 'Compile failure'}
  jar --create --file cpw-job.jar --main-class CpwJob -C build .
  if($LASTEXITCODE){throw 'Packaging failure'}
} finally {Pop-Location}