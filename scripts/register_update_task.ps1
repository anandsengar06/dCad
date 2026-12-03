# One-time setup of the DroneCAD automatic update, for the current Windows user (no administrator rights).
#   .\scripts\register_update_task.ps1                     register (safe to run again: it updates what is there)
#   .\scripts\register_update_task.ps1 -Unregister         remove the scheduled task and the Start-menu shortcut
#   .\scripts\register_update_task.ps1 -RepoDir D:\x\dronecad -DelayMinutes 5
# What it sets up:
#   * scheduled task 'DroneCAD update check': at logon of THIS user, hidden, low priority, no elevation, starts 2 minutes after logon
#   * Start-menu shortcut 'Update DroneCAD' (Start menu > DroneCAD): the same check on demand, with messages
#   * a private copy of the update script in %LOCALAPPDATA%\DroneCAD-update\bin so the task does not depend on which branch your clone is on
# Run it again after the update script itself changes (a release that changes scripts\update_windows.ps1).
[CmdletBinding()]
param(
    [switch]$Unregister,
    [string]$RepoDir = 'C:\dev\dronecad',
    [string]$BuildRoot = 'C:\dev\dronecad-update-build',
    [int]$DelayMinutes = 2
)
$ErrorActionPreference = 'Stop'
$TaskName = 'DroneCAD update check'
$State = Join-Path $env:LOCALAPPDATA 'DroneCAD-update'
$Bin = Join-Path $State 'bin'
$Vbs = Join-Path $Bin 'run-update.vbs'
$LinkDir = Join-Path ([Environment]::GetFolderPath('Programs')) 'DroneCAD'
$Link = Join-Path $LinkDir 'Update DroneCAD.lnk'

if ($Unregister) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false; Write-Host "Removed scheduled task '$TaskName'." }
    else { Write-Host "Scheduled task '$TaskName' was not registered." }
    if (Test-Path -LiteralPath $Link) { Remove-Item -LiteralPath $Link -Force; Write-Host "Removed shortcut $Link." }
    Write-Host "Logs, kept installers and settings stay in $State (delete that folder to remove them)."
    return
}

if (-not (Test-Path -LiteralPath (Join-Path $RepoDir '.git'))) { throw "No git repository at $RepoDir. Pass -RepoDir <your DroneCAD clone>." }
New-Item -ItemType Directory -Force -Path $Bin, (Join-Path $State 'logs'), (Join-Path $State 'installers') | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'update_windows.ps1') -Destination (Join-Path $Bin 'update_windows.ps1') -Force
@{ repoDir = $RepoDir; buildRoot = $BuildRoot } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $State 'config.json') -Encoding UTF8

# A windowless launcher: powershell.exe -WindowStyle Hidden still flashes a console for a moment; wscript //B does not.
@'
' Runs update_windows.ps1 next to this file with no window; passes its own arguments on (e.g. -Manual).
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & fso.GetParentFolderName(WScript.ScriptFullName) & "\update_windows.ps1"""
For Each a In WScript.Arguments
  cmd = cmd & " " & a
Next
WScript.Quit sh.Run(cmd, 0, True)
'@ | Set-Content -LiteralPath $Vbs -Encoding ASCII

$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument "//B //Nologo `"$Vbs`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$trigger.Delay = 'PT{0}M' -f $DelayMinutes                                          # let the desktop settle: the check must never slow the login
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew -Hidden
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited   # Limited = no elevation
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force `
    -Description 'Looks for a new DroneCAD release at logon, builds it quietly, asks before installing. See docs\AUTO_UPDATE.md.' | Out-Null

New-Item -ItemType Directory -Force -Path $LinkDir | Out-Null
$sc = (New-Object -ComObject WScript.Shell).CreateShortcut($Link)
$sc.TargetPath = "$env:WINDIR\System32\wscript.exe"
$sc.Arguments = "//B //Nologo `"$Vbs`" -Manual"
$sc.Description = 'Check for a new DroneCAD version now'
$sc.Save()

Write-Host "Registered scheduled task '$TaskName' (at logon of $user, +$DelayMinutes min, hidden, no admin)."
Write-Host "Start-menu shortcut: $Link"
Write-Host "Repository: $RepoDir   Build folder: $BuildRoot   Logs: $(Join-Path $State 'logs')"
Write-Host "Try it now (shows what it would do, changes nothing):  powershell -File `"$(Join-Path $Bin 'update_windows.ps1')`" -DryRun -Manual"
