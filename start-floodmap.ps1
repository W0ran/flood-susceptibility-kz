param([switch]$WithDemo)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Push-Location $PSScriptRoot

function Invoke-FloodCompose {
    docker compose @options --profile web --profile tools @args
    if ($LASTEXITCODE -ne 0) { throw 'FloodMap Compose failed.' }
}

function New-FloodPassword {
    $bytes = New-Object byte[] 32
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($bytes) } finally { $generator.Dispose() }
    return [BitConverter]::ToString($bytes).Replace('-', '')
}

function Start-FloodStack([bool]$Demo) {
    $suffix = if ($Demo) { '-demo' } else { '' }
    $database = if ($Demo) { 'flood30_demo' } else { 'flood30' }
    $port = if ($Demo) { 8131 } else { 8130 }
    $dbPort = if ($Demo) { 55431 } else { 55430 }
    $envFile = "local/tg30$suffix.env"
    $artifacts = "./local/tg30$suffix-artifacts"
    $options = @('--project-name',"flood-tg30$suffix",'--env-file',$envFile,'-f','compose.yaml')
    if ($Demo) { $options += @('-f','compose.tg30-demo.yaml') }
    $settings = @('POSTGRES_DB','POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_PORT','API_PORT','WEB_PORT','API_ARTIFACTS_DIR','FLOOD_API_DATABASE_URL','FLOOD_API_ALLOW_SYNTHETIC','FLOOD_API_RASTER_ROOTS')
    foreach ($name in $settings) {
        if (Test-Path "Env:$name") { throw "Unset $name before running the isolated TG-30 stack." }
    }
    New-Item -ItemType Directory -Force -Path $artifacts | Out-Null
    if (-not (Test-Path -LiteralPath $envFile)) {
        $owner = New-FloodPassword
        $reader = New-FloodPassword
        @(
            "POSTGRES_DB=$database"
            'POSTGRES_USER=tg30_owner'
            "POSTGRES_PASSWORD=$owner"
            "POSTGRES_PORT=$dbPort"
            "API_PORT=$($port - 100)"
            "WEB_PORT=$port"
            "API_ARTIFACTS_DIR=$artifacts"
            "FLOOD_API_DATABASE_URL=host=db dbname=$database user=tg30_reader password=$reader"
            "FLOOD_API_ALLOW_SYNTHETIC=$($Demo.ToString().ToLowerInvariant())"
            'FLOOD_API_RASTER_ROOTS=["/artifacts"]'
        ) | Set-Content -Encoding ascii -LiteralPath $envFile
    }
    $config = Get-Content -LiteralPath $envFile
    if ($config -cnotcontains "POSTGRES_DB=$database" -or
        $config -cnotcontains "FLOOD_API_ALLOW_SYNTHETIC=$($Demo.ToString().ToLowerInvariant())" -or
        $config -cnotcontains "API_ARTIFACTS_DIR=$artifacts") { throw 'Unexpected stack configuration.' }
    $dsn = $config | Where-Object { $_.StartsWith('FLOOD_API_DATABASE_URL=') }
    if ($dsn -cnotmatch "^FLOOD_API_DATABASE_URL=host=db dbname=$database user=tg30_reader password=([0-9A-F]{64})$") {
        throw 'Unexpected reader configuration.'
    }
    $reader = $Matches[1]
    Invoke-FloodCompose build migrate api web
    if ($Demo) { Invoke-FloodCompose build synthetic }
    Invoke-FloodCompose up -d --wait db
    $deadline = [DateTime]::UtcNow.AddSeconds(90)
    do {
        docker compose @options exec -T db pg_isready -h 127.0.0.1 -U tg30_owner -d $database -q
        if ($LASTEXITCODE -eq 0) { break }
        if ([DateTime]::UtcNow -ge $deadline) { throw 'PostGIS TCP startup timeout.' }
        Start-Sleep -Seconds 1
    } while ($true)
    Invoke-FloodCompose run --rm --no-deps migrate
    @"
BEGIN;
SELECT 'CREATE ROLE tg30_reader LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='tg30_reader') \gexec
ALTER ROLE tg30_reader PASSWORD '$reader';
GRANT USAGE ON SCHEMA flood TO tg30_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA flood TO tg30_reader;
COMMIT;
"@ | docker compose @options exec -T db psql -X -q -v ON_ERROR_STOP=1 -U tg30_owner -d $database
    if ($LASTEXITCODE -ne 0) { throw 'Cannot provision TG-30 read-only login.' }
    if ($Demo) { Invoke-FloodCompose run --rm --no-deps synthetic }
    Invoke-FloodCompose up -d --wait --wait-timeout 120 web
    if ($Demo) {
        $point = Get-Content -Raw -LiteralPath "$artifacts/point.json" | ConvertFrom-Json
        Write-Output "SYNTHETIC TEST http://127.0.0.1:$port/?lang=ru&city=petropavl&run_id=synthetic-maps-v1&data_kind=synthetic_test#demo=$($point.lat),$($point.lon)"
    } else {
        Write-Output "FloodMap KZ http://127.0.0.1:$port/?lang=ru"
    }
}

try {
    Start-FloodStack $false
    if ($WithDemo) { Start-FloodStack $true }
} finally {
    Pop-Location
}
