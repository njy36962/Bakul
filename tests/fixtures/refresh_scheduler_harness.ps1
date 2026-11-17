$ErrorActionPreference = 'Stop'
if ($scenario -eq 'native_failure') {
    $stubPath = Join-Path $root '.venv/Scripts/python.exe'
    Remove-Item -LiteralPath $stubPath
    Add-Type -OutputAssembly $stubPath -OutputType ConsoleApplication -TypeDefinition @'
using System;
public class RefreshStub {
    public static int Main(string[] args) {
        if (args.Length > 0 && args[0] == "-c") {
            Console.WriteLine("external");
            return 0;
        }
        Console.WriteLine("fixture refresh output");
        Console.Error.WriteLine("fixture native failure");
        return 23;
    }
}
'@
}
$scriptPath = Join-Path $root 'scripts/refresh_prices.ps1'
$shellPath = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
$ownedArguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $scriptPath + '" -Action Run'
function Get-TimeZone { [pscustomobject]@{Id = $(if ($scenario -eq 'wrong_zone') {'UTC'} else {'Singapore Standard Time'})} }
function Get-ScheduledTask {
    [CmdletBinding()]param($TaskName, $TaskPath)
    if ($scenario -in @('owned', 'unrelated', 'status')) {
        [pscustomobject]@{State = 'Ready'; Triggers = [pscustomobject]@{StartBoundary = '2026-11-18T21:00:00'};
            Actions = @([pscustomobject]@{Execute = $shellPath; WorkingDirectory = $root;
                Arguments = $(if ($scenario -eq 'unrelated') {'-File unrelated.ps1'} else {$ownedArguments})})}
    }
}
function Get-ScheduledTaskInfo {
    param($TaskName, $TaskPath)
    [pscustomobject]@{LastRunTime = [datetime]'2026-11-18T01:00:00'; LastTaskResult = 0; NextRunTime = [datetime]'2026-11-18T21:00:00'}
}
function New-ScheduledTaskTrigger { param([switch]$Daily, $At) [pscustomobject]@{Daily=[bool]$Daily; At=$At.ToString('HH:mm')} }
function New-ScheduledTaskAction { param($Execute, $Argument, $WorkingDirectory) [pscustomobject]@{Execute=$Execute; Arguments=$Argument; WorkingDirectory=$WorkingDirectory} }
function New-ScheduledTaskPrincipal { param($UserId, $LogonType, $RunLevel) [pscustomobject]@{UserId=$UserId; LogonType=$LogonType; RunLevel=$RunLevel} }
function New-ScheduledTaskSettingsSet {
    param([switch]$StartWhenAvailable,$MultipleInstances,$ExecutionTimeLimit,$RestartCount,$RestartInterval,[switch]$AllowStartIfOnBatteries,[switch]$DontStopIfGoingOnBatteries)
    [pscustomobject]@{StartWhenAvailable=[bool]$StartWhenAvailable; MultipleInstances=$MultipleInstances;
        LimitMinutes=$ExecutionTimeLimit.TotalMinutes; RestartCount=$RestartCount; RetryMinutes=$RestartInterval.TotalMinutes; Hidden=$false}
}
function Register-ScheduledTask {
    param($TaskName,$TaskPath,$Action,$Trigger,$Principal,$Settings,$Description,[switch]$Force)
    @{Name=$TaskName; Path=$TaskPath; Action=$Action; Trigger=$Trigger; Principal=$Principal; Settings=$Settings} | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $capture -Encoding UTF8
}
function Unregister-ScheduledTask { param($TaskName,$TaskPath,[switch]$Confirm) @{Removed=$TaskName} | ConvertTo-Json | Set-Content -LiteralPath $capture -Encoding UTF8 }
