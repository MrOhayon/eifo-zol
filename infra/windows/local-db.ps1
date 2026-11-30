<#
.SYNOPSIS
  Portable local PostgreSQL 16 (TimescaleDB + PostGIS + pg_trgm) for eifo-zol development on Windows.

.DESCRIPTION
  No admin rights, no service, no system install. Binaries live in ..\.tools\pg-eifo next to the repo
  (EDB PostgreSQL 16 binaries + TimescaleDB + PostGIS Windows builds), data in ..\.tools\pgdata-eifo.

  Usage:
    powershell -File infra\windows\local-db.ps1 start            # initdb on first run, start, ensure DB "eifozol"
    powershell -File infra\windows\local-db.ps1 stop
    powershell -File infra\windows\local-db.ps1 status
    powershell -File infra\windows\local-db.ps1 psql [psql args]  # defaults: 127.0.0.1:5433, user eifozol, db eifozol
    powershell -File infra\windows\local-db.ps1 url               # prints the SQLAlchemy DSN

  Connection: postgresql+psycopg://eifozol:eifozol-dev@127.0.0.1:5433/eifozol
  Environment overrides: EIFO_PG_HOME, EIFO_PG_DATA, EIFO_PG_PORT.
#>

$ErrorActionPreference = 'Stop'

$ToolsDir = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..\.tools'))
$PgHome   = if ($env:EIFO_PG_HOME) { $env:EIFO_PG_HOME } else { Join-Path $ToolsDir 'pg-eifo' }
$DataDir  = if ($env:EIFO_PG_DATA) { $env:EIFO_PG_DATA } else { Join-Path $ToolsDir 'pgdata-eifo' }
$Port     = if ($env:EIFO_PG_PORT) { [int]$env:EIFO_PG_PORT } else { 5433 }
$DbHost   = '127.0.0.1'
$DbUser   = 'eifozol'
$DbPass   = 'eifozol-dev'
$DbName   = 'eifozol'
$Locale   = 'en-US'

$Bin      = Join-Path $PgHome 'bin'
$PgCtl    = Join-Path $Bin 'pg_ctl.exe'
$InitDb   = Join-Path $Bin 'initdb.exe'
$Psql     = Join-Path $Bin 'psql.exe'
$IsReady  = Join-Path $Bin 'pg_isready.exe'
$LogDir   = Join-Path $DataDir 'log'
$LogFile  = Join-Path $LogDir 'server.log'

function Initialize-Env {
    if (-not (Test-Path $PgCtl)) {
        throw "PostgreSQL binaries not found at $PgHome"
    }
    # bin first so postgres.exe and the PostGIS / TimescaleDB DLLs resolve their dependencies here.
    $env:PATH = "$Bin;$env:PATH"
    $postgisShare = Join-Path $PgHome 'share\contrib\postgis-3.7'
    $env:PROJ_LIB  = Join-Path $postgisShare 'proj'
    $env:PROJ_DATA = $env:PROJ_LIB
    $env:GDAL_DATA = Join-Path $postgisShare 'gdal-data'
    $env:PGHOST = $DbHost
    $env:PGPORT = "$Port"
    $env:PGUSER = $DbUser
    $env:PGPASSWORD = $DbPass
    $env:PGCLIENTENCODING = 'UTF8'
    # English tool messages regardless of the Windows UI language.
    $env:LC_MESSAGES = 'C'
}

function Write-Ascii([string]$Path, [string]$Text) {
    [System.IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.ASCIIEncoding))
}

function Test-Initialized {
    return (Test-Path (Join-Path $DataDir 'PG_VERSION'))
}

function Test-Running {
    if (-not (Test-Initialized)) { return $false }
    & $PgCtl status -D $DataDir *> $null
    return ($LASTEXITCODE -eq 0)
}

function Invoke-InitDb {
    if (Test-Initialized) { return }
    if ((Test-Path $DataDir) -and (Get-ChildItem -Force $DataDir | Select-Object -First 1)) {
        throw "Data dir $DataDir exists, is not empty and has no PG_VERSION; refusing to initdb over it"
    }
    Write-Host "initdb -> $DataDir"
    $pwFile = Join-Path ([System.IO.Path]::GetTempPath()) ("eifozol-pw-" + [guid]::NewGuid().ToString('N') + '.txt')
    Write-Ascii $pwFile $DbPass
    try {
        # en-US ctype (not C) so pg_trgm / lower() treat Hebrew letters as alphanumerics.
        & $InitDb -D $DataDir -U $DbUser "--pwfile=$pwFile" -A scram-sha-256 -E UTF8 "--locale=$Locale" "--lc-messages=C"
        if ($LASTEXITCODE -ne 0) { throw "initdb failed with exit code $LASTEXITCODE" }
    }
    finally {
        Remove-Item -Force $pwFile -ErrorAction SilentlyContinue
    }

    $conf = Join-Path $DataDir 'postgresql.conf'
    $extra = @"

# ---- eifo-zol local dev settings (written by infra/windows/local-db.ps1) ----
listen_addresses = '127.0.0.1'
port = $Port
unix_socket_directories = ''
shared_preload_libraries = 'timescaledb'
timescaledb.telemetry_level = off
max_worker_processes = 16
timescaledb.max_background_workers = 8
max_connections = 100
shared_buffers = 256MB
work_mem = 16MB
maintenance_work_mem = 256MB
timezone = 'UTC'
log_timezone = 'UTC'
logging_collector = off
"@
    [System.IO.File]::AppendAllText($conf, $extra, (New-Object System.Text.ASCIIEncoding))

    $hba = @"
# eifo-zol local dev: loopback IPv4 only, password (SCRAM) auth.
# TYPE  DATABASE        USER            ADDRESS                 METHOD
host    all             all             127.0.0.1/32            scram-sha-256
host    replication     all             127.0.0.1/32            scram-sha-256
"@
    Write-Ascii (Join-Path $DataDir 'pg_hba.conf') $hba
}

function Wait-Ready {
    for ($i = 0; $i -lt 60; $i++) {
        & $IsReady -h $DbHost -p $Port -q
        if ($LASTEXITCODE -eq 0) { return }
        Start-Sleep -Milliseconds 500
    }
    throw "Server did not become ready on ${DbHost}:$Port; see $LogFile"
}

function Start-Server {
    Invoke-InitDb
    if (Test-Running) {
        Write-Host "already running on ${DbHost}:$Port"
    }
    else {
        New-Item -ItemType Directory -Force $LogDir | Out-Null
        Write-Host "starting PostgreSQL on ${DbHost}:$Port (log: $LogFile)"
        # Start-Process does not hand our stdout/stderr pipes to the postmaster, so callers never hang on it.
        $p = Start-Process -FilePath $PgCtl `
            -ArgumentList @('start', '-w', '-t', '60', '-D', "`"$DataDir`"", '-l', "`"$LogFile`"") `
            -WindowStyle Hidden -PassThru
        $null = $p.Handle
        $p.WaitForExit()
        if ($p.ExitCode -ne 0) {
            if (Test-Path $LogFile) { Get-Content $LogFile -Tail 30 | Write-Host }
            throw "pg_ctl start failed with exit code $($p.ExitCode)"
        }
    }
    Wait-Ready
    Confirm-Database
}

function Confirm-Database {
    $exists = & $Psql -X -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$DbName'"
    if ($LASTEXITCODE -ne 0) { throw "psql failed while checking database $DbName" }
    if ("$exists".Trim() -ne '1') {
        Write-Host "creating database $DbName"
        & $Psql -X -d postgres -v ON_ERROR_STOP=1 -qc "CREATE DATABASE $DbName OWNER $DbUser"
        if ($LASTEXITCODE -ne 0) { throw "CREATE DATABASE $DbName failed" }
    }
    Write-Host "ready: postgresql+psycopg://${DbUser}:${DbPass}@${DbHost}:$Port/$DbName"
}

function Stop-Server {
    if (-not (Test-Running)) {
        Write-Host 'not running'
        return
    }
    & $PgCtl stop -D $DataDir -m fast -w -t 60
    if ($LASTEXITCODE -ne 0) { throw "pg_ctl stop failed with exit code $LASTEXITCODE" }
}

function Show-Status {
    if (-not (Test-Initialized)) {
        Write-Host "not initialized ($DataDir)"
        return 3
    }
    & $PgCtl status -D $DataDir | Out-Host
    $code = $LASTEXITCODE
    if ($code -eq 0) {
        & $IsReady -h $DbHost -p $Port | Out-Host
        Write-Host "url: postgresql+psycopg://${DbUser}:${DbPass}@${DbHost}:$Port/$DbName"
    }
    return $code
}

Initialize-Env

$command = if ($args.Count -gt 0) { "$($args[0])".ToLowerInvariant() } else { '' }
$rest = @()
if ($args.Count -gt 1) { $rest = $args[1..($args.Count - 1)] }

switch ($command) {
    'start'  { Start-Server; exit 0 }
    'stop'   { Stop-Server; exit 0 }
    'status' { $code = Show-Status; exit $code }
    'psql'   {
        if ($rest -notcontains '-d' -and -not ($rest | Where-Object { "$_" -like '--dbname*' })) {
            $env:PGDATABASE = $DbName
        }
        & $Psql @rest
        exit $LASTEXITCODE
    }
    'url'    { Write-Output "postgresql+psycopg://${DbUser}:${DbPass}@${DbHost}:$Port/$DbName"; exit 0 }
    default  {
        Write-Host 'usage: local-db.ps1 start|stop|status|psql [psql args]|url'
        exit 2
    }
}
