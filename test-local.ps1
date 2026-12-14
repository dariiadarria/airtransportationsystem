$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot

function Invoke-Checked {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program завершился с кодом $LASTEXITCODE." }
}

$environmentNames = @(
    'PGPASSWORD',
    'PYTHONIOENCODING',
    'AVIAPRO_TEST_ADMIN_URL',
    'AVIAPRO_DATABASE_URL',
    'AVIAPRO_BROWSER_LOGIN',
    'AVIAPRO_BROWSER_PASSWORD',
    'AVIAPRO_DISPATCHER_PASSWORD',
    'AVIAPRO_PASSENGER_PASSWORD',
    'AVIAPRO_CHECK_IN_AGENT_PASSWORD',
    'AVIAPRO_HR_MANAGER_PASSWORD',
    'AVIAPRO_PII_KEY',
    'AVIAPRO_WEB_DIST',
    'AVIAPRO_YANDEX_EXECUTABLE'
)
$previousEnvironment = @{}
foreach ($name in $environmentNames) {
    $previousEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
$databaseCreated = $false
try {
    & pg_ctl -D '.local/postgres' status | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Сначала запустите локальное окружение через start-local.ps1.' }

    $localPassword = Get-Content -Raw -LiteralPath '.local/postgres-password'
    $env:PGPASSWORD = $localPassword
    $env:PYTHONIOENCODING = 'utf-8'
    $databaseBase = "postgresql+psycopg://aviapro:${localPassword}@127.0.0.1:55439"
    $env:AVIAPRO_TEST_ADMIN_URL = "$databaseBase/postgres"
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'pytest', '-q')

    $browserDatabase = 'aviapro_browser_' + [Guid]::NewGuid().ToString('N')
    Invoke-Checked 'createdb' @('-h', '127.0.0.1', '-p', '55439', '-U', 'aviapro', $browserDatabase)
    $databaseCreated = $true
    $env:AVIAPRO_DATABASE_URL = "$databaseBase/$browserDatabase"
    $env:AVIAPRO_BROWSER_LOGIN = 'dispatcher'
    $env:AVIAPRO_BROWSER_PASSWORD = [Guid]::NewGuid().ToString('N')
    $env:AVIAPRO_DISPATCHER_PASSWORD = $env:AVIAPRO_BROWSER_PASSWORD
    $env:AVIAPRO_PASSENGER_PASSWORD = $env:AVIAPRO_BROWSER_PASSWORD
    $env:AVIAPRO_HR_MANAGER_PASSWORD = $env:AVIAPRO_BROWSER_PASSWORD
    $env:AVIAPRO_CHECK_IN_AGENT_PASSWORD = $env:AVIAPRO_BROWSER_PASSWORD
    $env:AVIAPRO_PII_KEY = & .\.venv\Scripts\python.exe -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode("ascii"))'
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать ключ тестового окружения.' }
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'alembic', 'upgrade', 'head')
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'aviapro.seed')
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'aviapro.seed', '--role', 'passenger')
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'aviapro.seed', '--role', 'check_in_agent')
    Invoke-Checked '.venv/Scripts/python.exe' @('-m', 'aviapro.seed', '--role', 'hr_manager')
    $env:AVIAPRO_WEB_DIST = '.local/test-web'
    Invoke-Checked 'npm.cmd' @('run', 'build', '--', '--outDir', $env:AVIAPRO_WEB_DIST)
    if (-not $env:AVIAPRO_YANDEX_EXECUTABLE) {
        $yandexCandidates = @(
            (Join-Path $env:LOCALAPPDATA 'Yandex/YandexBrowser/Application/browser.exe'),
            (Join-Path $env:ProgramFiles 'Yandex/YandexBrowser/Application/browser.exe'),
            (Join-Path ${env:ProgramFiles(x86)} 'Yandex/YandexBrowser/Application/browser.exe')
        )
        $env:AVIAPRO_YANDEX_EXECUTABLE = $yandexCandidates |
            Where-Object { Test-Path -LiteralPath $_ } |
            Select-Object -First 1
    }
    Invoke-Checked 'npm.cmd' @('run', 'test:e2e')
}
finally {
    if ($databaseCreated) {
        & dropdb -h 127.0.0.1 -p 55439 -U aviapro -- $browserDatabase
    }
    foreach ($name in $environmentNames) {
        [Environment]::SetEnvironmentVariable($name, $previousEnvironment[$name], 'Process')
    }
    Pop-Location
}
