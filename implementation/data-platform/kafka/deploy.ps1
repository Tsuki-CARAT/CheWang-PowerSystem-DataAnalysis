$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    docker compose --profile kafka config --quiet
    if ($LASTEXITCODE -ne 0) {throw 'Invalid compose file'}
    docker compose --profile kafka up -d --no-deps --wait --wait-timeout 120 kafka
    if ($LASTEXITCODE -ne 0) {docker logs --tail 25 cpw-kafka; throw 'Kafka startup failed'}
    if (!(Test-Path -LiteralPath ./.venv/Scripts/python.exe)) {
        python -m venv .venv
        if ($LASTEXITCODE -ne 0) {throw 'venv failed'}
    }
    ./.venv/Scripts/python.exe -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
    if ($LASTEXITCODE -ne 0) {throw 'client install failed'}
    ./.venv/Scripts/python.exe -X utf8 topics.py
    if ($LASTEXITCODE -ne 0) {throw 'topic setup failed'}
} finally {Pop-Location}