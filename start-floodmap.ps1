$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Push-Location $PSScriptRoot

function Invoke-FloodCompose {
    docker compose --project-name flood-tg29 --env-file local/tg29.env -f compose.yaml --profile web --profile tools @args
    if ($LASTEXITCODE -ne 0) { throw 'FloodMap Compose failed.' }
}

function New-FloodPassword {
    $bytes = New-Object byte[] 32
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $generator.GetBytes($bytes) } finally { $generator.Dispose() }
    return [BitConverter]::ToString($bytes).Replace('-', '')
}

try {
    $settings = @('POSTGRES_DB','POSTGRES_USER','POSTGRES_PASSWORD','POSTGRES_PORT','API_PORT','WEB_PORT','API_ARTIFACTS_DIR','FLOOD_API_DATABASE_URL','FLOOD_API_ALLOW_SYNTHETIC','FLOOD_API_RASTER_ROOTS')
    foreach ($name in $settings) {
        if (Test-Path "Env:$name") { throw "Unset $name before running the isolated TG-29 stack." }
    }
    New-Item -ItemType Directory -Force -Path local/tg29-artifacts | Out-Null
    if (-not (Test-Path -LiteralPath local/tg29.env)) {
        $owner = New-FloodPassword
        $reader = New-FloodPassword
        @(
            'POSTGRES_DB=flood29'
            'POSTGRES_USER=tg29_owner'
            "POSTGRES_PASSWORD=$owner"
            'POSTGRES_PORT=55429'
            'API_PORT=8029'
            'WEB_PORT=8129'
            'API_ARTIFACTS_DIR=./local/tg29-artifacts'
            "FLOOD_API_DATABASE_URL=host=db dbname=flood29 user=tg29_reader password=$reader"
            'FLOOD_API_ALLOW_SYNTHETIC=false'
            'FLOOD_API_RASTER_ROOTS=["/artifacts"]'
        ) | Set-Content -Encoding ascii -LiteralPath local/tg29.env
    }
    $dsn = Get-Content -LiteralPath local/tg29.env | Where-Object { $_.StartsWith('FLOOD_API_DATABASE_URL=') }
    if ($dsn -cnotmatch '^FLOOD_API_DATABASE_URL=host=db dbname=flood29 user=tg29_reader password=([0-9A-F]{64})$') {
        throw 'Unexpected reader configuration.'
    }
    $reader = $Matches[1]
    Invoke-FloodCompose build migrate api web
    Invoke-FloodCompose up -d --wait db
    $deadline = [DateTime]::UtcNow.AddSeconds(90)
    do {
        docker compose --project-name flood-tg29 --env-file local/tg29.env -f compose.yaml exec -T db pg_isready -h 127.0.0.1 -U tg29_owner -d flood29 -q
        if ($LASTEXITCODE -eq 0) { break }
        if ([DateTime]::UtcNow -ge $deadline) { throw 'PostGIS TCP startup timeout.' }
        Start-Sleep -Seconds 1
    } while ($true)
    Invoke-FloodCompose run --rm --no-deps migrate
    @"
BEGIN;
SELECT 'CREATE ROLE tg29_reader LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='tg29_reader') \gexec
ALTER ROLE tg29_reader PASSWORD '$reader';
GRANT USAGE ON SCHEMA flood TO tg29_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA flood TO tg29_reader;
COMMIT;
"@ | docker compose --project-name flood-tg29 --env-file local/tg29.env -f compose.yaml exec -T db psql -X -q -v ON_ERROR_STOP=1 -U tg29_owner -d flood29
    if ($LASTEXITCODE -ne 0) { throw 'Cannot provision TG-29 read-only login.' }
    Invoke-FloodCompose up -d --wait --wait-timeout 120 web
    Write-Output 'FloodMap KZ http://127.0.0.1:8129/'
} finally {
    Pop-Location
}
