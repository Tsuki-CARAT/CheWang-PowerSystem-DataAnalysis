param([string]$File='schema.sql')
$ErrorActionPreference='Stop'
Get-Content -Raw -Encoding utf8 (Join-Path $PSScriptRoot $File) | docker exec -i cpw-mysql sh -c 'MYSQL_PWD=$(cat /run/secrets/cpw_app_password) mysql -ucpw_app_user --default-character-set=utf8mb4 -Dcpw_app'
if ($LASTEXITCODE) {throw 'SQL failed'}