<#
One-time setup of the DroneCAD automatic updater on this PC (no administrator rights needed).

  .\scripts\install_updater_windows.ps1                      nightly at 03:00 and 10 minutes after you sign in, newest release
  .\scripts\install_updater_windows.ps1 -At 22:30            another nightly time
  .\scripts\install_updater_windows.ps1 -Channel main        track the tip of main instead of releases (unfinished work too)
  .\scripts\install_updater_windows.ps1 -Remove              remove the scheduled task (the kept installers and logs stay)

It copies scripts\update_windows.ps1 to %LOCALAPPDATA%\DroneCAD-Updater, so the task does not depend on what your working
clone has checked out, and registers the "DroneCAD Updater" task in Task Scheduler. Run this again after pulling a new
version of the updater. The task runs as you and only while you are signed in, because it uses your GitHub sign-in
(Windows Credential Manager); it does not start on battery power, and a missed nightly run happens at the next chance.
#>
[CmdletBinding()]
param(
    [ValidateSet("release", "main")] [string]$Channel = "release",
    [ValidatePattern('^\d{1,2}:\d{2}$')] [string]$At = "03:00",
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
$TaskName    = "DroneCAD Updater"
$UpdaterHome = Join-Path $env:LOCALAPPDATA "DroneCAD-Updater"

if ($Remove) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed the '$TaskName' task. Kept installers and logs are still in $UpdaterHome."
    } else { Write-Host "There is no '$TaskName' task." }
    return
}

New-Item -ItemType Directory -Force $UpdaterHome | Out-Null
$repoRoot = Split-Path $PSScriptRoot -Parent
$updater = Join-Path $UpdaterHome "update_windows.ps1"
Copy-Item (Join-Path $PSScriptRoot "update_windows.ps1") $updater -Force

$old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
$repoUrl = git -C $repoRoot remote get-url origin 2>$null
$ErrorActionPreference = $old
if (-not $repoUrl) { $repoUrl = "https://github.com/anandsengar06/dronecad.git" }
[ordered]@{ repo_url = "$repoUrl"; channel = $Channel } | ConvertTo-Json | Set-Content (Join-Path $UpdaterHome "config.json") -Encoding UTF8

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$updater`"" -WorkingDirectory $UpdaterHome
$nightly = New-ScheduledTaskTrigger -Daily -At $At
$logon = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$logon.Delay = "PT10M"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 3)                     # on battery: not started (the default); unplugged mid-build: carries on
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $nightly, $logon -Settings $settings -Principal $principal `
    -Description "Builds and installs new DroneCAD versions (channel: $Channel). Logs: $UpdaterHome\logs" -Force | Out-Null

Write-Host "Registered '$TaskName': channel $Channel, daily at $At and 10 minutes after sign-in."
Write-Host "Updater: $updater"
Write-Host "Run it now:   Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "Last result:  Get-Content '$UpdaterHome\last-result.json'"
