# Register a Windows Scheduled Task for the passive-allocation daily plan check.
# Runs Monday-Friday at 22:00 (蛋卷 index_eva 估值通常在晚间更新；18:00 容易读到上一交易日估值而跳过).
# The entry itself decides whether today is a trading day and only creates suggestions when triggered.
#
# Usage (run in the project root):
#   .\scripts\install_schedule.ps1
# Remove:
#   Unregister-ScheduledTask -TaskName "PassiveAllocationScheduler" -Confirm:$false

param(
    [string]$TaskName = "PassiveAllocationScheduler",
    [string]$At = "22:00",
    [string]$Python = ""
)

$root = Split-Path -Parent $PSScriptRoot
$script = Join-Path $root "src\plan_run.py"
if (-not (Test-Path -LiteralPath $script)) {
    throw "missing: $script"
}
if (-not $Python) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) {
        throw "python not found on PATH; pass -Python <full path>"
    }
    $Python = $cmd.Source
}

$action = New-ScheduledTaskAction -Execute $Python `
    -Argument ('"' + $script + '"') -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly `
    -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Settings $settings -Force `
    -Description "Passive allocation: daily plan check (start / pyramid / DCA / take-profit) and push"

Write-Host "registered task: $TaskName at $At (Mon-Fri) -> $Python $script"
