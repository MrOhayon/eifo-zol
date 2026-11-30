<#
.SYNOPSIS
    Registers / removes the hourly Windows Scheduled Task that runs the Eifo Zol scraper.

.DESCRIPTION
    The task runs, from the repo root, with the repo venv and no console window:

        .venv\Scripts\pythonw.exe -m scraper.runner.run --env-file <EnvFile> once

    Each run downloads new price-transparency files from the chains (this PC has the
    Israeli IP), archives them under RAW_ARCHIVE_DIR and uploads them to UPLOAD_URL
    (SCRAPER_SINK=upload). All settings come from the env file (default: <repo>\.env).

    Actions:
        register    create or replace the task (first run 2 minutes from now, then every
                    -IntervalMinutes)
        unregister  delete the task
        status      show the task state, last result, next run and the end of the log
        start       start the task now, in the background
        once        run one pass now in this console (python.exe, output visible)
        deliver     retry pending uploads now in this console, without scraping

    The task runs as the current user, only while that user is logged on
    (LogonType Interactive): no password is stored. Overlapping runs are skipped.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\windows\scraper-task.ps1 register
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\windows\scraper-task.ps1 status
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File infra\windows\scraper-task.ps1 once -Chain SHUFERSAL -Limit 3
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('register', 'unregister', 'status', 'start', 'once', 'deliver')]
    [string]$Action = 'status',

    [string]$TaskName = 'EifoZol Scraper',

    [string]$EnvFile,

    [ValidateRange(5, 1440)]
    [int]$IntervalMinutes = 60,

    [ValidateRange(10, 1440)]
    [int]$TimeLimitMinutes = 180,

    # Only for 'once': restrict to one or more scrapers (e.g. SHUFERSAL).
    [string[]]$Chain,

    # Only for 'once': max files per chain (SCRAPER_LIMIT).
    [int]$Limit = 0,

    [int]$LogLines = 30
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$VenvDir = Join-Path $RepoRoot '.venv\Scripts'
$PythonW = Join-Path $VenvDir 'pythonw.exe'
$Python = Join-Path $VenvDir 'python.exe'
if (-not $EnvFile) { $EnvFile = Join-Path $RepoRoot '.env' }

function Read-EnvFile([string]$Path) {
    $values = @{}
    foreach ($raw in Get-Content -LiteralPath $Path -Encoding UTF8) {
        $line = $raw.Trim()
        if ($line -eq '' -or $line.StartsWith('#')) { continue }
        if ($line -match '^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            $value = $Matches[2].Trim()
            if ($value.Length -ge 2 -and (($value[0] -eq '"' -and $value[-1] -eq '"') -or ($value[0] -eq "'" -and $value[-1] -eq "'"))) {
                $value = $value.Substring(1, $value.Length - 2)
            } else {
                $value = ($value -split '\s+#', 2)[0].Trim()
            }
            $values[$Matches[1]] = $value
        }
    }
    return $values
}

# Same precedence as the runner: a non-empty process variable wins over the env file.
function Get-EnvValue($Values, [string]$Key, [string]$Default = '') {
    $fromProcess = [Environment]::GetEnvironmentVariable($Key)
    if ($fromProcess) { return $fromProcess }
    if ($Values.ContainsKey($Key) -and $Values[$Key] -ne '') { return $Values[$Key] }
    return $Default
}

function Resolve-RepoPath([string]$Path) {
    if ([System.IO.Path]::IsPathRooted($Path)) { return $Path }
    return (Join-Path $RepoRoot $Path)
}

function Test-Prerequisites {
    if (-not (Test-Path -LiteralPath $PythonW) -or -not (Test-Path -LiteralPath $Python)) {
        throw "Python venv not found in $VenvDir. Create it first (see infra\windows\README.he.md)."
    }
    if (-not (Test-Path -LiteralPath $EnvFile)) {
        throw "Env file not found: $EnvFile (copy .env.example to .env and fill it in)."
    }
    $values = Read-EnvFile $EnvFile
    $sink = (Get-EnvValue $values 'SCRAPER_SINK' 'local').ToLower()
    if ($sink -ne 'upload') {
        Write-Warning "SCRAPER_SINK is '$sink' in $EnvFile. On this PC it should be 'upload'."
    } else {
        if (-not (Get-EnvValue $values 'UPLOAD_URL')) { throw "UPLOAD_URL is empty in $EnvFile" }
        if (-not (Get-EnvValue $values 'INGEST_TOKEN')) { throw "INGEST_TOKEN is empty in $EnvFile" }
    }
    $raw = Get-EnvValue $values 'RAW_ARCHIVE_DIR' 'data\raw'
    if ($raw.StartsWith('/')) {
        throw "RAW_ARCHIVE_DIR='$raw' is a Linux path. Set a Windows path, e.g. RAW_ARCHIVE_DIR=data\raw or D:\eifozol\raw"
    }
    return $values
}

function Get-LogPath($Values) {
    $logFile = Get-EnvValue $Values 'SCRAPER_LOG_FILE'
    if ($logFile -and $logFile -notin @('-', 'none', 'off')) { return (Resolve-RepoPath $logFile) }
    $state = Get-EnvValue $Values 'SCRAPER_STATE_DIR'
    if (-not $state) {
        $state = Join-Path (Resolve-RepoPath (Get-EnvValue $Values 'RAW_ARCHIVE_DIR' 'data\raw')) '_state'
    } else {
        $state = Resolve-RepoPath $state
    }
    return (Join-Path $state 'logs\runner.log')
}

function Invoke-Runner([string[]]$RunnerArgs) {
    $argsList = @('-m', 'scraper.runner.run', '--env-file', $EnvFile) + $RunnerArgs
    Push-Location $RepoRoot
    try {
        & $Python @argsList
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    Write-Host "runner exit code: $code (0 = ok, 1 = some downloads/uploads failed, 2 = config error, 3 = already running)"
    exit $code
}

switch ($Action) {
    'register' {
        $null = Test-Prerequisites
        $arguments = "-m scraper.runner.run --env-file `"$EnvFile`" once"
        $taskAction = New-ScheduledTaskAction -Execute $PythonW -Argument $arguments -WorkingDirectory $RepoRoot
        $trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(2)) `
            -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes)
        $settings = New-ScheduledTaskSettingsSet `
            -StartWhenAvailable `
            -AllowStartIfOnBatteries `
            -DontStopIfGoingOnBatteries `
            -MultipleInstances IgnoreNew `
            -ExecutionTimeLimit (New-TimeSpan -Minutes $TimeLimitMinutes)
        $user = if ($env:USERDOMAIN) { "$env:USERDOMAIN\$env:USERNAME" } else { $env:USERNAME }
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
        $description = "Eifo Zol: download supermarket price files, archive them, upload to the server. Repo: $RepoRoot"
        $null = Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $trigger `
            -Settings $settings -Principal $principal -Description $description -Force
        $info = Get-ScheduledTaskInfo -TaskName $TaskName
        Write-Host "Registered '$TaskName': every $IntervalMinutes min as $user, next run $($info.NextRunTime)."
        Write-Host "Command: `"$PythonW`" $arguments"
        Write-Host "Log: $(Get-LogPath (Read-EnvFile $EnvFile))"
    }
    'unregister' {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($null -eq $task) {
            Write-Host "Task '$TaskName' does not exist."
        } else {
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
            Write-Host "Removed task '$TaskName'. The archive and state folders were not touched."
        }
    }
    'status' {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        if ($null -eq $task) {
            Write-Host "Task '$TaskName' is not registered."
        } else {
            $info = Get-ScheduledTaskInfo -TaskName $TaskName
            Write-Host "Task:        $TaskName ($($task.State))"
            Write-Host "Last run:    $($info.LastRunTime)"
            Write-Host "Last result: $($info.LastTaskResult) (0 = ok, 1 = partial failure, 2 = config error, 3 = was already running, 267009 = running now)"
            Write-Host "Next run:    $($info.NextRunTime)"
        }
        if (Test-Path -LiteralPath $EnvFile) {
            $log = Get-LogPath (Read-EnvFile $EnvFile)
            if (Test-Path -LiteralPath $log) {
                Write-Host ""
                Write-Host "--- last $LogLines lines of $log ---"
                Get-Content -LiteralPath $log -Tail $LogLines -Encoding UTF8
            } else {
                Write-Host "No log yet at $log"
            }
        }
        $errorLog = Join-Path $RepoRoot 'scraper-runner-error.log'
        if (Test-Path -LiteralPath $errorLog) {
            Write-Host ""
            Write-Host "--- configuration errors ($errorLog) ---"
            Get-Content -LiteralPath $errorLog -Tail 5 -Encoding UTF8
        }
    }
    'start' {
        Start-ScheduledTask -TaskName $TaskName
        Write-Host "Started '$TaskName'. Check progress with: scraper-task.ps1 status"
    }
    'once' {
        $null = Test-Prerequisites
        $runnerArgs = @('once')
        foreach ($c in @($Chain | ForEach-Object { $_ -split ',' } | Where-Object { $_.Trim() })) {
            $runnerArgs += @('--chain', $c.Trim())
        }
        if ($Limit -gt 0) { $runnerArgs += @('--limit', "$Limit") }
        Invoke-Runner $runnerArgs
    }
    'deliver' {
        $null = Test-Prerequisites
        Invoke-Runner @('deliver')
    }
}
