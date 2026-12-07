param(
    [ValidateSet('Run','Install','Status','Uninstall')][string]$Action = 'Status'
)
$ErrorActionPreference = 'Stop'
$workspace = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$scriptPath = Join-Path $workspace 'scripts/shadow_forecasts.ps1'
$campaignPath = Join-Path $workspace 'configs/shadow_evaluation.json'
$taskName = 'Bakul-Shadow-Evaluation'
Set-Location -LiteralPath $workspace
$campaign = Get-Content -LiteralPath $campaignPath -Raw | ConvertFrom-Json
if ($Action -eq 'Run') {
    $logRoot = Join-Path $workspace 'data/forecasting/shadow/task-logs'
    New-Item -ItemType Directory -Force -Path $logRoot | Out-Null
    $logPath = Join-Path $logRoot (([DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfff')) + '.log')
    $uvPath = (Get-Command uv -ErrorAction Stop).Source
    $env:UV_CACHE_DIR = Join-Path $workspace '.cache/uv'
    # Native tools can write informational messages to stderr; judge their exit code.
    $ErrorActionPreference = 'Continue'
    & $uvPath sync --locked --group forecasting 2>&1 | Tee-Object -FilePath $logPath
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $pythonPath = Join-Path $workspace '.venv/Scripts/python.exe'
    & $pythonPath -m pipelines.shadow_forecasts daily --campaign $campaignPath 2>&1 | Tee-Object -FilePath $logPath -Append
    $runExit = $LASTEXITCODE
    if ($runExit -eq 0) {
        # Publish dated aggregate metrics only; forecasts remain private and disabled.
        & $pythonPath -m pipelines.publish_model_performance --latest --campaign $campaignPath 2>&1 | Tee-Object -FilePath $logPath -Append
        $runExit = $LASTEXITCODE
    }
    exit $runExit
}
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($Action -eq 'Status') {
    if (-not $existing) { Write-Output 'Bakul Bijak shadow task is not installed'; exit 0 }
    $status = Get-ScheduledTaskInfo -TaskName $taskName
    [pscustomobject]@{
        TaskName = $existing.TaskName
        State = [string]$existing.State
        DailyTimeMalaysia = $campaign.issue_time_local
        LastRunTime = $status.LastRunTime
        LastTaskResult = $status.LastTaskResult
        NextRunTime = $status.NextRunTime
        EndBoundary = $existing.Triggers.EndBoundary
        LogonType = [string]$existing.Principal.LogonType
    } | Format-List
    exit 0
}
if ($existing -and -not ($existing.Actions.Arguments -like ('*' + $scriptPath + '*'))) {
    throw 'The task name belongs to another action; refusing to modify it.'
}
if ($Action -eq 'Uninstall') {
    if ($existing) { Unregister-ScheduledTask -TaskName $taskName -Confirm:$false }
    Write-Output 'Bakul Bijak shadow task removed; forecast archives are retained'
    exit 0
}
if ((Get-TimeZone).Id -ne 'Singapore Standard Time') {
    throw 'This installer expects the Kuala Lumpur/Singapore Windows time zone; run the CLI manually or configure an explicit equivalent trigger.'
}
$trigger = New-ScheduledTaskTrigger -Daily -At ([DateTime]::ParseExact($campaign.issue_time_local,'HH:mm',$null))
$end = [DateTime]::ParseExact($campaign.target_end,'yyyy-MM-dd',$null).AddDays([int]$campaign.scoring_grace_days + 1)
$trigger.EndBoundary = $end.ToString('yyyy-MM-ddT00:00:00')
$powershellPath = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
$arguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $scriptPath + '" -Action Run'
$taskAction = New-ScheduledTaskAction -Execute $powershellPath -Argument $arguments -WorkingDirectory $workspace
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 45) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $taskName -Action $taskAction -Trigger $trigger -Principal $principal -Settings $settings -Description 'Frozen Bakul Bijak shadow forecasts and versioned scoring; no model training or application publication.' -Force | Select-Object TaskName,State
Write-Output ('Daily at ' + $campaign.issue_time_local + ' Malaysia time, while logged in; schedule expires ' + $trigger.EndBoundary)
