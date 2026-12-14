$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program завершился с кодом $LASTEXITCODE." }
}

try {
    if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
        Invoke-Checked 'python' @('-m', 'venv', '.venv')
        Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'pip', 'install', '-r', 'requirements-test.txt')
    }
    & .\.venv\Scripts\python.exe -c 'import dotenv, reportlab, aiosmtpd, pypdf, openpyxl' 2>$null
    if ($LASTEXITCODE -ne 0) {
        Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'pip', 'install', '-r', 'requirements-test.txt')
    }
    if (-not (Test-Path -LiteralPath 'node_modules/.bin/vite.cmd')) {
        Invoke-Checked 'npm.cmd' @('ci')
    }

    New-Item -ItemType Directory -Force -Path '.local' | Out-Null
    if (-not (Test-Path -LiteralPath '.local/postgres-password')) {
        [Guid]::NewGuid().ToString('N') | Set-Content -NoNewline -Encoding ascii '.local/postgres-password'
    }
    if (-not (Test-Path -LiteralPath '.local/postgres/PG_VERSION')) {
        Invoke-Checked 'initdb' @('-D', '.local/postgres', '-U', 'aviapro', '--auth=scram-sha-256', '--pwfile=.local/postgres-password', '-E', 'UTF8', '--locale=C')
    }
    & pg_ctl -D '.local/postgres' status | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Invoke-Checked 'pg_ctl' @('-D', '.local/postgres', '-l', '.local/postgres.log', '-o', '-h 127.0.0.1 -p 55439', '-w', 'start')
    }

    $localPassword = Get-Content -Raw -LiteralPath '.local/postgres-password'
    $env:PGPASSWORD = $localPassword
    $env:PYTHONIOENCODING = 'utf-8'
    $existingDatabase = & psql -h 127.0.0.1 -p 55439 -U aviapro -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname = 'aviapro'"
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось подключиться к локальной PostgreSQL.' }
    if ($existingDatabase -ne '1') {
        Invoke-Checked 'createdb' @('-h', '127.0.0.1', '-p', '55439', '-U', 'aviapro', 'aviapro')
    }
    $env:AVIAPRO_DATABASE_URL = "postgresql+psycopg://aviapro:${localPassword}@127.0.0.1:55439/aviapro"
    $env:AVIAPRO_LOCAL_DATA = '1'
    Remove-Item Env:AVIAPRO_LOCAL_HTTP -ErrorAction SilentlyContinue
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'aviapro.local_setup')
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'alembic', 'upgrade', 'head')

    $passwordFile = '.local/dispatcher-password'
    if (-not (Test-Path -LiteralPath $passwordFile)) {
        [Guid]::NewGuid().ToString('N') | Set-Content -NoNewline -Encoding ascii $passwordFile
    }
    $env:AVIAPRO_DISPATCHER_PASSWORD = Get-Content -Raw -LiteralPath $passwordFile
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'aviapro.seed')
    Remove-Item Env:AVIAPRO_DISPATCHER_PASSWORD

    $passengerPasswordFile = '.local/passenger-password'
    if (-not (Test-Path -LiteralPath $passengerPasswordFile)) {
        [Guid]::NewGuid().ToString('N') | Set-Content -NoNewline -Encoding ascii $passengerPasswordFile
    }
    $env:AVIAPRO_PASSENGER_PASSWORD = Get-Content -Raw -LiteralPath $passengerPasswordFile
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'aviapro.seed', '--role', 'passenger', '--login', 'passenger')
    Remove-Item Env:AVIAPRO_PASSENGER_PASSWORD

    $checkInPasswordFile = '.local/checkin-password'
    if (-not (Test-Path -LiteralPath $checkInPasswordFile)) {
        [Guid]::NewGuid().ToString('N') | Set-Content -NoNewline -Encoding ascii $checkInPasswordFile
    }
    $env:AVIAPRO_CHECK_IN_AGENT_PASSWORD = Get-Content -Raw -LiteralPath $checkInPasswordFile
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'aviapro.seed', '--role', 'check_in_agent')
    Remove-Item Env:AVIAPRO_CHECK_IN_AGENT_PASSWORD

    $hrPasswordFile = '.local/hr-password'
    if (-not (Test-Path -LiteralPath $hrPasswordFile)) {
        [Guid]::NewGuid().ToString('N') | Set-Content -NoNewline -Encoding ascii $hrPasswordFile
    }
    $env:AVIAPRO_HR_MANAGER_PASSWORD = Get-Content -Raw -LiteralPath $hrPasswordFile
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'aviapro.seed', '--role', 'hr_manager')
    Remove-Item Env:AVIAPRO_HR_MANAGER_PASSWORD

    Invoke-Checked 'npm.cmd' @('run', 'build')
    Write-Host 'АвиаПро: https://127.0.0.1:8443'
    Write-Host 'Диспетчер: dispatcher, пароль в .local/dispatcher-password.'
    Write-Host 'Пассажир: passenger, пароль в .local/passenger-password.'
    Write-Host 'Менеджер по персоналу: hr, пароль в .local/hr-password.'
    Write-Host 'Сотрудник регистрации: checkin, пароль в .local/checkin-password.'
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'aviapro.local_server')
}
finally {
    Pop-Location
}
