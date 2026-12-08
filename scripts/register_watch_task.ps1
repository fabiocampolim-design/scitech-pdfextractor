# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
# Register (or remove) a Windows Task Scheduler job that runs the weekly
# upstream watch without a live session (playbook rule 23).
#
#   .\scripts\register_watch_task.ps1                 # Mondays 08:00, current python
#   .\scripts\register_watch_task.ps1 -Day Tuesday -At 09:30
#   .\scripts\register_watch_task.ps1 -Python C:\path\to\python.exe
#   .\scripts\register_watch_task.ps1 -DryRun         # print the command, register nothing
#   .\scripts\register_watch_task.ps1 -Remove
#   .\scripts\register_watch_task.ps1 -Version
param(
    [string]$Python = "",
    [string]$Day = "Monday",
    [string]$At = "08:00",
    [switch]$Remove,
    [switch]$DryRun,
    [switch]$Version
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$taskName = "PDFEXTRACT upstream watch"
if ($Version) { Get-Content (Join-Path $root "VERSION"); exit 0 }
if ($Remove) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host "removed task '$taskName'"
    exit 0
}
if (-not $Python) { $Python = (Get-Command python).Source }
$script = Join-Path $root "scripts\watch_upstream.py"
$args = "`"$script`" --weekly --quiet"
Write-Host "task:    $taskName"
Write-Host "command: $Python $args"
Write-Host "when:    $Day $At"
if ($DryRun) { exit 0 }
$action = New-ScheduledTaskAction -Execute $Python -Argument $args -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At $At
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Force | Out-Null
Write-Host "registered"
