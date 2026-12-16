# Register a Windows Scheduled Task for the passive-allocation scheduler.
# Runs Monday-Friday at 18:00 (after market close). The scheduler itself
# decides whether today is a trading day and whether anything is due.
#
# Usage (run in the project root):
#   .\scripts\install_schedule.ps1
# Remove:
#   Unregister-ScheduledTask -TaskName "PassiveAllocationScheduler" -Confirm:$false

param(
    [string]$TaskName = "PassiveAllocationScheduler",
    [string]$At = "18:00",
    [string]$Python = "python"
)

$root = Split-Path -Parent $PSScriptRoot
$script = Join-Path $root "src\schedule.py"
if (-not (Test-Path -LiteralPath $script)) {
    throw "missing: $script"
}

$action = New-ScheduledTaskAction -Execute $Python `
    -Argument ('"' + $script + '"') -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly `
    -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Settings $settings -Force `
    -Description "Passive allocation: monthly check, DCA due reminder, half-year fallback"

Write-Host "registered task: $TaskName at $At (Mon-Fri)"
