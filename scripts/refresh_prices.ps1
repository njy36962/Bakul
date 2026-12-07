param(
    [ValidateSet('Run', 'Install', 'Status', 'Uninstall')][string]$Action = 'Status',
    [ValidatePattern('^([01][0-9]|2[0-3]):[0-5][0-9]$')][string]$At = '21:00',
    [switch]$Nationwide,
    [switch]$Json
)
$ErrorActionPreference = 'Stop'
$workspace = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$scriptPath = Join-Path $workspace 'scripts/refresh_prices.ps1'
$pythonPath = Join-Path $workspace '.venv/Scripts/python.exe'
$logRoot = Join-Path $workspace 'data/refresh/task-logs'
$taskName = 'Bakul-Daily-Price-Refresh'
$powershellPath = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
$arguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $scriptPath + '" -Action Run'
$refreshArgs = @()
if ($Nationwide) {
    $logRoot = Join-Path $workspace 'data/nationwide-staging/task-logs'
    $taskName = 'Bakul-Nationwide-Price-Refresh'
    $arguments += ' -Nationwide'
    $refreshArgs += '--nationwide'
}
Set-Location -LiteralPath $workspace

function Write-Receipt($Path, $Value) {
    $temporary = $Path + '.' + [Guid]::NewGuid().ToString('N') + '.tmp'
    [IO.File]::WriteAllText($temporary, ($Value | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $temporary -Destination $Path -Force
}

function Write-RunLog {
    param([Parameter(ValueFromPipeline = $true)]$Line)
    process {
        $message = [string]$Line
        [IO.File]::AppendAllText($logPath, ($message + "`r`n"), [Text.UTF8Encoding]::new($false))
        Write-Output $message
    }
}

if ($Action -eq 'Run') {
    New-Item -ItemType Directory -Force -Path $logRoot | Out-Null
    $runId = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfff') + '-' + [Guid]::NewGuid().ToString('N')
    $logPath = Join-Path $logRoot ($runId + '.log')
    $receiptPath = Join-Path $logRoot ($runId + '.json')
    $latestPath = Join-Path $logRoot 'latest.json'
    $receipt = [ordered]@{
        run_id = $runId; status = 'running'; started_at_utc = [DateTime]::UtcNow.ToString('o')
        finished_at_utc = $null; exit_code = $null; log_file = $logPath
    }
    Write-Receipt $receiptPath $receipt
    Write-Receipt $latestPath $receipt
    [IO.File]::WriteAllText($logPath, "Bakul Bijak serving refresh started: $($receipt.started_at_utc)`r`n")
    $runExit = 1
    try {
        if (-not (Test-Path -LiteralPath $pythonPath)) {
            throw 'Project Python is missing. Provision the locked environment before running this task.'
        }
        # Probe configuration without printing credentials or starting an external database.
        $probe = @'
from pathlib import Path
from sys import argv
from sqlalchemy.engine import make_url
from bakul_bijak.config import Settings
from bakul_bijak.publication import NATIONWIDE_STAGING_DATABASE
from pipelines.refresh import nationwide_settings
settings = Settings()
nationwide = '--nationwide' in argv
u = make_url((nationwide_settings(settings) if nationwide else settings).database_url)
database = NATIONWIDE_STAGING_DATABASE if nationwide else 'bakul'
print('local' if u.host in ('127.0.0.1', 'localhost') and u.port == 55432 and u.database == database and Path('data/postgres/PG_VERSION').is_file() else 'external')
'@
        $ErrorActionPreference = 'Continue'
        $probeOutput = @(& $pythonPath -c $probe @refreshArgs 2>&1)
        $probeExit = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($probeExit -ne 0) {
            $probeOutput | Write-RunLog
            throw 'Database configuration probe failed. Check the task log and locked environment.'
        }
        $databaseKind = $probeOutput[-1]
        if ($databaseKind -eq 'local') {
            $ErrorActionPreference = 'Continue'
            & $powershellPath -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File (Join-Path $workspace 'scripts/local_postgres.ps1') -Action start 2>&1 | Write-RunLog
            $databaseExit = $LASTEXITCODE
            $ErrorActionPreference = 'Stop'
            if ($databaseExit -ne 0) { throw 'The existing project PostgreSQL cluster could not be started.' }
        }
        $ErrorActionPreference = 'Continue'
        & $pythonPath -u -m pipelines.refresh @refreshArgs 2>&1 | Write-RunLog
        $runExit = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($runExit -ne 0) { throw "Serving refresh failed with exit code $runExit. See the task log and job_runs." }
        $receipt.status = 'succeeded'
    } catch {
        if ($runExit -eq 0) { $runExit = 1 }
        $receipt.status = 'failed'
        $message = $_.Exception.Message
        [IO.File]::AppendAllText($logPath, "`r`n$message`r`n")
        Write-Warning $message
    } finally {
        $receipt.exit_code = $runExit
        $receipt.finished_at_utc = [DateTime]::UtcNow.ToString('o')
        Write-Receipt $receiptPath $receipt
        Write-Receipt $latestPath $receipt
    }
    Write-Output ('Refresh receipt: ' + $receiptPath)
    exit $runExit
}

$existing = Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction SilentlyContinue
if ($Action -eq 'Status') {
    $info = if ($existing) { Get-ScheduledTaskInfo -TaskName $taskName -TaskPath '\' } else { $null }
    $latest = if (Test-Path -LiteralPath (Join-Path $logRoot 'latest.json')) {
        Get-Content -LiteralPath (Join-Path $logRoot 'latest.json') -Raw | ConvertFrom-Json
    } else { $null }
    $status = [pscustomobject]@{
        TaskName = $taskName; Installed = [bool]$existing
        State = if ($existing) { [string]$existing.State } else { 'Not installed' }
        StartBoundary = if ($existing) { $existing.Triggers.StartBoundary } else { $null }
        WindowsTimeZone = (Get-TimeZone).Id
        LastRunTime = if ($info) { $info.LastRunTime.ToString('o') } else { $null }
        LastTaskResult = if ($info) { $info.LastTaskResult } else { $null }
        NextRunTime = if ($info) { $info.NextRunTime.ToString('o') } else { $null }
        LatestAttempt = $latest
    }
    if ($Json) { $status | ConvertTo-Json -Depth 6 } else { $status | Format-List }
    exit 0
}

if ($existing -and (@($existing.Actions).Count -ne 1 -or
    $existing.Actions.Execute -ne $powershellPath -or $existing.Actions.Arguments -ne $arguments -or
    $existing.Actions.WorkingDirectory -ne $workspace)) {
    throw 'The task name belongs to another action; refusing to modify it.'
}
if ($Action -eq 'Uninstall') {
    if ($existing) { Unregister-ScheduledTask -TaskName $taskName -TaskPath '\' -Confirm:$false }
    Write-Output 'Daily price task removed; source snapshots, releases and logs are retained.'
    exit 0
}
if ((Get-TimeZone).Id -ne 'Singapore Standard Time') {
    throw 'Install expects the Kuala Lumpur/Singapore Windows time zone. No system time zone was changed.'
}
if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Provision the locked project Python environment before installing.' }
$trigger = New-ScheduledTaskTrigger -Daily -At ([DateTime]::ParseExact($At, 'HH:mm', [Globalization.CultureInfo]::InvariantCulture))
$taskAction = New-ScheduledTaskAction -Execute $powershellPath -Argument $arguments -WorkingDirectory $workspace
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 45) -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 20) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$settings.Hidden = $true
Register-ScheduledTask -TaskName $taskName -TaskPath '\' -Action $taskAction -Trigger $trigger -Principal $principal -Settings $settings -Description 'Daily Bakul Bijak serving price download, validation and atomic publication. Retains snapshots and prior releases; no model training.' -Force | Select-Object TaskName, State
Write-Output ("Daily at $At Malaysia time while logged in; two failure retries, 20 minutes apart.")
