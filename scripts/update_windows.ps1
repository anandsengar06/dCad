# DroneCAD automatic update (Windows, per user, no administrator rights).  See docs/AUTO_UPDATE.md.
#
# What it does: fetch the repository's tags, find the highest RELEASE tag (vMAJOR.MINOR.PATCH only), compare with the installed
# version, build that tag in a separate clean worktree (build + bundled-app self-test must pass), ASK the user, then install it
# silently over the old one (stop DroneCAD, run the installer, relaunch, verify).  Offers 'Roll back' when anything goes wrong.
# Only network call: git fetch to the repository's own origin.  Nothing is sent anywhere.
#
# Parameters (all optional):
#   -CheckOnly   look for a new release and say so; build nothing, install nothing
#   -Force       ignore 'Skip this version' and previous build failures; with -Silent it also installs without asking
#   -Tag vX.Y.Z  use this tag instead of the highest one (testing)
#   -Silent      no dialogs at all (answers 'Later' unless -Force); for tests and scripts
#   -DryRun      print what would be done, change nothing (the read-only git fetch still runs)
#   -Manual      the user asked (Start menu 'Update DroneCAD'): also say 'up to date' / 'cannot check' in a dialog
#   -Rollback    go back to the previous version kept by the last install (re-runs its installer); add -RestoreData to also restore the data backup
[CmdletBinding()]
param(
    [switch]$CheckOnly, [switch]$Force, [string]$Tag, [switch]$Silent, [switch]$DryRun, [switch]$Manual,
    [switch]$Rollback, [switch]$RestoreData,
    [string]$RepoDir, [string]$BuildRoot, [string]$StateDir
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

# ----------------------------------------------------------------------------------------------------------------------------
# constants
# ----------------------------------------------------------------------------------------------------------------------------
$script:ReleaseTagPattern = '^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$'   # the ONLY tags that can ever be installed
$script:AppId = '{6F0B3C52-5C0E-4C57-9B6E-D2A4C1E7A1F3}'                    # AppId in desktop\installer.iss ('{{' there is an escaped brace)
$script:KeepInstallers = 3
$script:RetryFailedBuildAfterHours = 24
$script:LogFiles = @()
$script:Failed = $false

# ----------------------------------------------------------------------------------------------------------------------------
# logging and failure reporting
# ----------------------------------------------------------------------------------------------------------------------------
function Write-Log {
    param([string]$Message)
    $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    foreach ($f in $script:LogFiles) { try { Add-Content -LiteralPath $f -Value $line -Encoding UTF8 } catch { } }
    Write-Host $line
}

# Codes: 01 cannot reach origin (quiet) | 02 no repo / no release tag | 03 installed version unknown | 04 tag does not match its version files
# 05 build or self-test failed | 06 installer missing or checksum wrong | 07 installer failed | 08 installed version is not the tag
# 09 app did not answer after install | 10 app answers but reports startup issues | 11 rule files were not upgraded | 12 could not stop DroneCAD
# 13 data backup failed | 14 roll back impossible or failed | 15 another update is running (quiet) | 16 unexpected error
function Write-Fail {
    param([string]$Code, [string]$What, [string]$Todo, [switch]$Quiet)
    $script:Failed = $true
    Write-Log ("{0}: {1} | What to do: {2}" -f $Code, $What, $Todo)
    if (-not $Quiet -and -not $Silent) {
        Show-Choice -Title "DroneCAD update problem ($Code)" -Text ("{0}`r`n`r`n{1}`r`n`r`nDetails: {2}" -f $What, $Todo, $script:LogFiles[0]) -Buttons @('OK') | Out-Null
    }
}

# ----------------------------------------------------------------------------------------------------------------------------
# version logic (pure; mirrored in backend/tests/test_update_logic.py)
# ----------------------------------------------------------------------------------------------------------------------------
# -1 / 0 / 1.  Numeric per part: v0.10.0 > v0.9.0.  Accepts 'v0.3.0' or '0.3.0'.  Throws on anything else.
function Compare-SemVer {
    param([string]$A, [string]$B)
    $pa = ConvertTo-VersionParts $A
    $pb = ConvertTo-VersionParts $B
    for ($i = 0; $i -lt 3; $i++) {
        if ($pa[$i] -gt $pb[$i]) { return 1 }
        if ($pa[$i] -lt $pb[$i]) { return -1 }
    }
    return 0
}
function ConvertTo-VersionParts {
    param([string]$Text)
    $m = [regex]::Match($Text.Trim(), '^v?(\d+)\.(\d+)\.(\d+)$')
    if (-not $m.Success) { throw "not a version: '$Text'" }
    return @([int64]$m.Groups[1].Value, [int64]$m.Groups[2].Value, [int64]$m.Groups[3].Value)
}
# Highest release tag of a list of tag names; $null when none is a release tag (v0.11.0-rc1, main, v1.0 are ignored).
function Select-LatestTag {
    param([string[]]$Tags)
    $best = $null
    foreach ($t in $Tags) {
        if ($t -match $script:ReleaseTagPattern) {
            if ($null -eq $best -or (Compare-SemVer $t $best) -gt 0) { $best = $t }
        }
    }
    return $best
}
# 'offer' when the latest tag is newer than what is installed and was not skipped by the user; otherwise 'none'.
function Select-UpdateAction {
    param([string]$Installed, [string]$Latest, [string[]]$Skipped = @(), [bool]$ForceIt = $false)
    if (-not $Latest -or -not $Installed) { return 'none' }
    if ((Compare-SemVer $Latest $Installed) -le 0) { return 'none' }
    if (($Skipped -contains $Latest) -and -not $ForceIt) { return 'none' }
    return 'offer'
}

# ----------------------------------------------------------------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------------------------------------------------------------
# Run a program, capture its output into $OutFile, give up after $TimeoutSec.  Returns the exit code (-999 on timeout).
function Invoke-Native {
    param([string]$File, [string[]]$Arguments, [string]$WorkDir, [string]$OutFile, [int]$TimeoutSec = 120)
    $err = "$OutFile.err"
    # Start-Process (Windows PowerShell 5.1) does not quote arguments: quote the ones with spaces (user names and paths can have them)
    $Arguments = @($Arguments | ForEach-Object { if ($_ -match '\s' -and $_ -notmatch '^"') { '"' + $_ + '"' } else { $_ } })
    $p = Start-Process -FilePath $File -ArgumentList $Arguments -WorkingDirectory $WorkDir -NoNewWindow -PassThru `
        -RedirectStandardOutput $OutFile -RedirectStandardError $err
    # Windows PowerShell 5.1: unless .Handle is read before the process exits, .ExitCode comes back $null, and $null -ne 0
    # made every git fetch look like a failure (DC-UPD-01 "cannot reach the repository" while online).
    $null = $p.Handle
    if (-not $p.WaitForExit($TimeoutSec * 1000)) {
        try { & taskkill /PID $p.Id /T /F | Out-Null } catch { }
        return -999
    }
    $p.WaitForExit()
    return $p.ExitCode
}
function Read-Json {
    param([string]$Path, $Default)
    try { if (Test-Path -LiteralPath $Path) { return (Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json) } } catch { }
    return $Default
}
function Save-State {
    param($State)
    $State | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $script:StateDir 'state.json') -Encoding UTF8
}
function Get-State {
    $s = Read-Json (Join-Path $script:StateDir 'state.json') $null
    if ($null -eq $s) { $s = [pscustomobject]@{} }
    # Look properties up by name: with StrictMode, .Properties.Name on an object with NO properties (first run, no state.json) throws.
    if ($null -eq $s.PSObject.Properties['skipped'])  { $s | Add-Member -NotePropertyName 'skipped'  -NotePropertyValue @() }
    if ($null -eq $s.PSObject.Properties['failed'])   { $s | Add-Member -NotePropertyName 'failed'   -NotePropertyValue ([pscustomobject]@{}) }
    if ($null -eq $s.PSObject.Properties['previous']) { $s | Add-Member -NotePropertyName 'previous' -NotePropertyValue $null }
    return $s
}
function Get-DataDir { return (Join-Path $env:LOCALAPPDATA 'DroneCAD') }       # same as launcher.data_dir() on Windows
function Get-FileSha256 { param([string]$Path) return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLower() }

# One dialog, N buttons, always on top; returns the text of the clicked button (the first button when closed with the X).
function Show-Choice {
    param([string]$Title, [string]$Text, [string[]]$Buttons)
    if ($Silent) { return $Buttons[0] }
    try {
        Add-Type -AssemblyName System.Windows.Forms, System.Drawing
        $f = New-Object System.Windows.Forms.Form
        $f.Text = $Title; $f.StartPosition = 'CenterScreen'; $f.TopMost = $true; $f.FormBorderStyle = 'FixedDialog'
        $f.MaximizeBox = $false; $f.MinimizeBox = $false; $f.ClientSize = New-Object System.Drawing.Size(460, 190)
        $l = New-Object System.Windows.Forms.Label
        $l.Text = $Text; $l.Location = New-Object System.Drawing.Point(15, 15); $l.Size = New-Object System.Drawing.Size(430, 120)
        $f.Controls.Add($l)
        $script:ChoiceResult = $Buttons[0]
        $x = 445
        for ($i = $Buttons.Count - 1; $i -ge 0; $i--) {
            $b = New-Object System.Windows.Forms.Button
            $b.Text = $Buttons[$i]; $b.AutoSize = $true; $b.Height = 28; $b.MinimumSize = New-Object System.Drawing.Size(80, 28)
            $b.Tag = $Buttons[$i]
            $b.Add_Click({ param($s, $e) $script:ChoiceResult = [string]$s.Tag; $s.FindForm().Close() })
            $f.Controls.Add($b)
            $b.Location = New-Object System.Drawing.Point(($x - $b.PreferredSize.Width - 8), 150)
            $x = $b.Location.X
        }
        $null = $f.ShowDialog()
        return $script:ChoiceResult
    } catch {
        Write-Log "dialog could not be shown: $($_.Exception.Message)"
        return $Buttons[0]
    }
}

# ----------------------------------------------------------------------------------------------------------------------------
# 1. check
# ----------------------------------------------------------------------------------------------------------------------------
# Highest release tag of the repository's origin.  git fetch --tags only downloads tag objects: it never touches the working tree,
# the checked-out branch or uncommitted changes.  Returns $null (after logging) when offline or no release tag exists.
function Get-LatestTag {
    $git = (Get-Command git -ErrorAction SilentlyContinue).Source
    if (-not $git -or -not (Test-Path -LiteralPath (Join-Path $script:RepoDir '.git'))) {
        Write-Fail 'DC-UPD-02' "No git repository found at $($script:RepoDir)." 'Run scripts\register_update_task.ps1 -RepoDir <your clone> again, and make sure git is installed.' -Quiet:(-not $Manual)
        return $null
    }
    $out = Join-Path $script:StateDir 'fetch.txt'
    $rc = Invoke-Native $git @('-C', $script:RepoDir, '-c', 'http.lowSpeedLimit=1000', '-c', 'http.lowSpeedTime=20', 'fetch', '--tags', '--quiet', 'origin') $script:RepoDir $out 90
    if ($rc -ne 0) {
        # offline, VPN down, GitHub unreachable: not an error for the user.  Fall back to the tags we already have? No: stay quiet and try next login.
        Write-Log "DC-UPD-01: cannot reach the repository (git fetch exit $rc); no update check this time. $((Get-Content -LiteralPath "$out.err" -ErrorAction SilentlyContinue | Select-Object -First 2) -join ' ')"
        if ($Manual) { Show-Choice -Title 'DroneCAD update' -Text "Cannot check for updates now (no connection to the repository).`r`nTry again when you are online." -Buttons @('OK') | Out-Null }
        return $null
    }
    $tags = @(& $git -C $script:RepoDir tag --list 'v*')
    $latest = Select-LatestTag $tags
    if (-not $latest) {
        Write-Fail 'DC-UPD-02' 'The repository has no release tag (vMAJOR.MINOR.PATCH).' 'Nothing to do until the maintainers publish a release.' -Quiet:(-not $Manual)
    }
    return $latest
}

# Installed version: the Inno Setup uninstall entry (cheap, no process), else 'DroneCAD-console.exe --version' from the install folder.
function Get-InstalledVersion {
    foreach ($root in @('HKCU', 'HKLM')) {
        $k = "${root}:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$($script:AppId)_is1"
        if (Test-Path -LiteralPath $k) {
            $v = (Get-ItemProperty -LiteralPath $k).DisplayVersion
            if ($v -match '^\d+\.\d+\.\d+$') { return $v }
        }
    }
    $exe = Join-Path (Get-InstallDir) 'DroneCAD-console.exe'
    if (Test-Path -LiteralPath $exe) {
        try {
            $v = (& $exe --version 2>$null | Select-Object -First 1)
            if ($v -match '^\d+\.\d+\.\d+$') { return $v }
        } catch { }
    }
    return $null
}
function Get-InstallDir {
    $k = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$($script:AppId)_is1"
    if (Test-Path -LiteralPath $k) {
        $p = (Get-ItemProperty -LiteralPath $k).InstallLocation
        if ($p) { return $p.TrimEnd('\') }
    }
    return (Join-Path $env:LOCALAPPDATA 'Programs\DroneCAD')
}

# ----------------------------------------------------------------------------------------------------------------------------
# 2. build (in a separate clean worktree of the tag; the user's clone and its uncommitted changes are never touched)
# ----------------------------------------------------------------------------------------------------------------------------
# Returns the path of the kept installer, or $null after Write-Fail.
function Invoke-UpdateBuild {
    param([string]$ReleaseTag)
    $git = (Get-Command git).Source
    $instDir = Join-Path $script:StateDir 'installers'
    $kept = Join-Path $instDir "DroneCAD-Setup-$ReleaseTag.exe"
    $sha = "$kept.sha256"
    if ((Test-Path -LiteralPath $kept) -and (Test-Path -LiteralPath $sha) -and ((Get-FileSha256 $kept) -eq (Get-Content -LiteralPath $sha -Raw).Trim().Split(' ')[0])) {
        Write-Log "Installer for $ReleaseTag already built and checksum verified: $kept"
        return $kept
    }
    $wt = Join-Path $script:BuildRoot $ReleaseTag
    $wantVer = $ReleaseTag.Substring(1)
    # the tag must carry its own version: APP_VERSION is what makes the app upgrade its rule files (launcher.prepare_config)
    $launcherSrc = (& $git -C $script:RepoDir show "refs/tags/${ReleaseTag}:desktop/launcher.py") -join "`n"
    $m = [regex]::Match($launcherSrc, '(?m)^APP_VERSION = "([^"]+)"')
    if (-not $m.Success -or $m.Groups[1].Value -ne $wantVer) {
        Write-Fail 'DC-UPD-04' "Release $ReleaseTag says APP_VERSION '$($m.Groups[1].Value)' in desktop\launcher.py, not '$wantVer'. It was tagged without bumping the version, so it is not installed." 'Tell the maintainers: bump APP_VERSION and tag again (see docs\AUTO_UPDATE.md).'
        return $null
    }
    if ($DryRun) {
        Write-Log "DRYRUN: would run: git worktree add --detach $wt refs/tags/$ReleaseTag ; powershell scripts\build_windows.ps1 (in $wt) ; copy dist-installer\DroneCAD-Setup.exe to $kept with SHA-256 ; keep last $($script:KeepInstallers) installers"
        return $null
    }
    New-Item -ItemType Directory -Force -Path $instDir, $script:BuildRoot | Out-Null
    $buildLog = Join-Path $script:StateDir "logs\$ReleaseTag.log"
    $script:LogFiles = @($script:LogFiles[0], $buildLog) | Select-Object -Unique
    Write-Log "Building $ReleaseTag in $wt (log: $buildLog)"
    try {
        if (Test-Path -LiteralPath $wt) { Remove-BuildWorktree $wt }
        $rc = Invoke-Native $git @('-C', $script:RepoDir, 'worktree', 'add', '--detach', $wt, "refs/tags/$ReleaseTag") $script:RepoDir (Join-Path $script:StateDir 'worktree.txt') 300
        if ($rc -ne 0) { throw "git worktree add failed (exit $rc)" }
        $out = Join-Path $script:StateDir 'build.out.txt'
        $rc = Invoke-Native 'powershell.exe' @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', 'scripts\build_windows.ps1') $wt $out 5400
        Add-Content -LiteralPath $buildLog -Value (Get-Content -LiteralPath $out -ErrorAction SilentlyContinue) -Encoding UTF8
        Add-Content -LiteralPath $buildLog -Value (Get-Content -LiteralPath "$out.err" -ErrorAction SilentlyContinue) -Encoding UTF8
        if ($rc -ne 0) { throw "build_windows.ps1 failed (exit $rc); it stops at the first failing step and runs the bundled-app self-test" }
        $built = Join-Path $wt 'dist-installer\DroneCAD-Setup.exe'
        if (-not (Test-Path -LiteralPath $built)) { throw "the build finished but $built does not exist" }
    } catch {
        $st = Get-State
        $st.failed | Add-Member -NotePropertyName $ReleaseTag -NotePropertyValue (Get-Date).ToString('o') -Force
        Save-State $st
        Write-Fail 'DC-UPD-05' "Building DroneCAD $ReleaseTag failed: $($_.Exception.Message). Your installed DroneCAD is untouched." "No action needed; it will try again later. The maintainers can read the log: $buildLog"
        return $null
    }
    Copy-Item -LiteralPath $built -Destination $kept -Force
    Set-Content -LiteralPath $sha -Value ("{0}  {1}" -f (Get-FileSha256 $kept), (Split-Path $kept -Leaf)) -Encoding ASCII
    Write-Log "Built and kept $kept (SHA-256 $((Get-Content -LiteralPath $sha -Raw).Trim().Split(' ')[0]))"
    Remove-OldArtifacts -CurrentTag $ReleaseTag
    return $kept
}
function Remove-BuildWorktree {
    param([string]$Path)
    $git = (Get-Command git).Source
    $ErrorActionPreference = 'Continue'                                             # git writes warnings to stderr; that must not abort cleanup
    & $git -C $script:RepoDir worktree remove --force $Path 2>$null | Out-Null
    if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction SilentlyContinue }
    & $git -C $script:RepoDir worktree prune 2>$null | Out-Null
}
# Keep the newest N installers and only the newest build worktree (everything else under BuildRoot is an old build).
function Remove-OldArtifacts {
    param([string]$CurrentTag)
    $instDir = Join-Path $script:StateDir 'installers'
    $files = @(Get-ChildItem -LiteralPath $instDir -Filter 'DroneCAD-Setup-v*.exe' -ErrorAction SilentlyContinue |
        Where-Object { $_.BaseName -replace '^DroneCAD-Setup-', '' -match $script:ReleaseTagPattern })
    $sorted = @($files | Sort-Object { [version]($_.BaseName -replace '^DroneCAD-Setup-v', '') } -Descending)
    $prev = (Get-State).previous
    for ($i = $script:KeepInstallers; $i -lt $sorted.Count; $i++) {
        if ($prev -and $prev.installer -eq $sorted[$i].FullName) { continue }     # never delete the roll-back target
        Remove-Item -LiteralPath $sorted[$i].FullName, "$($sorted[$i].FullName).sha256" -Force -ErrorAction SilentlyContinue
        Write-Log "Removed old installer $($sorted[$i].Name)"
    }
    foreach ($d in @(Get-ChildItem -LiteralPath $script:BuildRoot -Directory -ErrorAction SilentlyContinue)) {
        if ($d.Name -ne $CurrentTag) { Remove-BuildWorktree $d.FullName; Write-Log "Removed old build folder $($d.Name)" }
    }
}

# ----------------------------------------------------------------------------------------------------------------------------
# 3. ask
# ----------------------------------------------------------------------------------------------------------------------------
# 'Install' | 'Later' | 'Skip'.  Never installs without asking.  Silent: 'Later', or 'Install' only with -Force.
function Confirm-Update {
    param([string]$ReleaseTag, [string]$Installed)
    if ($Silent) { if ($Force) { return 'Install' } else { return 'Later' } }
    $running = (Get-AppHealth) -ne $null
    $text = "DroneCAD $ReleaseTag is available (you have v$Installed)."
    if ($running) { $text += "`r`n`r`nDroneCAD is open right now. Installing closes it, so save your work first; it starts again afterwards." }
    $text += "`r`n`r`nYour projects and settings are kept. A backup of your data folder is made first."
    $r = Show-Choice -Title 'DroneCAD update' -Text $text -Buttons @('Install now', 'Later', 'Skip this version')
    switch ($r) { 'Install now' { return 'Install' } 'Skip this version' { return 'Skip' } default { return 'Later' } }
}

# ----------------------------------------------------------------------------------------------------------------------------
# 4. install
# ----------------------------------------------------------------------------------------------------------------------------
# $null when the app does not answer.  Otherwise the /api/health object ({ok, ruleset_id, startup_issues}).
function Get-AppHealth {
    $ports = @(8765)
    $inst = Read-Json (Join-Path (Get-DataDir) 'instance.json') $null
    if ($inst -and $inst.url -match ':(\d+)') { $ports = @([int]$Matches[1]) + $ports }
    foreach ($p in ($ports | Select-Object -Unique)) {
        try {
            $h = Invoke-RestMethod -Uri "http://127.0.0.1:$p/api/health" -TimeoutSec 4
            if ($h -and $h.ok -eq $true -and ($h.PSObject.Properties.Name -contains 'startup_issues')) { return $h }
        } catch { }
    }
    return $null
}
function Stop-DroneCAD {
    $dir = Get-InstallDir
    $console = Join-Path $dir 'DroneCAD-console.exe'
    if (Test-Path -LiteralPath $console) { try { & $console --quit 2>&1 | Out-Null } catch { } }
    $deadline = (Get-Date).AddSeconds(20)
    do {
        $left = @(Get-Process -Name 'DroneCAD', 'DroneCAD-console' -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($dir, 'OrdinalIgnoreCase') })
        if ($left.Count -eq 0) { return $true }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    foreach ($p in $left) { try { Stop-Process -Id $p.Id -Force } catch { } }       # the user agreed to the install; these are DroneCAD's own processes
    Start-Sleep -Seconds 1
    return (@(Get-Process -Name 'DroneCAD', 'DroneCAD-console' -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($dir, 'OrdinalIgnoreCase') }).Count -eq 0)
}
# Data lives in %LOCALAPPDATA%\DroneCAD, OUTSIDE the install folder (%LOCALAPPDATA%\Programs\DroneCAD); installer.iss has no [InstallDelete] and
# no [UninstallDelete], so an install never removes it.  The new app may still migrate or re-seed files on its first start (rule files are backed
# up by launcher.prepare_config), so we ALSO copy the whole data folder to <data>-backup-<old version> before every install (keep the newest 2).
function Backup-Data {
    param([string]$OldVersion)
    $data = Get-DataDir
    if (-not (Test-Path -LiteralPath $data)) { return '' }
    $dest = "$data-backup-$OldVersion"
    if (Test-Path -LiteralPath $dest) { $dest = "$dest-$(Get-Date -Format 'yyyyMMddHHmmss')" }
    $rc = Invoke-Native 'robocopy.exe' @($data, $dest, '/E', '/R:1', '/W:1', '/NFL', '/NDL', '/NJH', '/NJS', '/NP', '/XD', 'selftest', '*-backup-*') $env:LOCALAPPDATA (Join-Path $script:StateDir 'robocopy.txt') 1800
    if ($rc -ge 8 -or $rc -lt 0) { throw "robocopy exit code $rc" }                 # 0-7 are success codes for robocopy
    $old = @(Get-ChildItem -LiteralPath (Split-Path $data) -Directory -Filter 'DroneCAD-backup-*' | Sort-Object LastWriteTime -Descending)
    for ($i = 2; $i -lt $old.Count; $i++) { Remove-Item -LiteralPath $old[$i].FullName -Recurse -Force -ErrorAction SilentlyContinue }
    return $dest
}
function Invoke-Installer {
    param([string]$Installer, [string]$LogPath)
    $p = Start-Process -FilePath $Installer -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-', "/LOG=`"$LogPath`"") -Wait -PassThru
    return $p.ExitCode
}
function Start-DroneCAD {
    $exe = Join-Path (Get-InstallDir) 'DroneCAD.exe'
    if (Test-Path -LiteralPath $exe) { Start-Process -FilePath $exe -WorkingDirectory (Split-Path $exe) }
}
# Wait for the app to answer after (re)launch.
function Wait-AppHealth {
    param([int]$TimeoutSec = 120)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) { $h = Get-AppHealth; if ($h) { return $h }; Start-Sleep -Seconds 3 }
    return $null
}

# Install the kept installer for $ReleaseTag and verify.  Returns $true only when everything checked out.
function Install-Update {
    param([string]$ReleaseTag, [string]$Installer, [string]$OldVersion, [bool]$WasRunning)
    $want = $ReleaseTag.Substring(1)
    $sha = "$Installer.sha256"
    if ($DryRun) {
        Write-Log "DRYRUN: would verify SHA-256 of $Installer ; back up $(Get-DataDir) to $(Get-DataDir)-backup-$OldVersion ; run DroneCAD-console.exe --quit ; run the installer /VERYSILENT /SUPPRESSMSGBOXES /NORESTART ; relaunch ; check installed version = $want, /api/health ok with startup_issues 0, and config.version = $want"
        return $true
    }
    if (-not (Test-Path -LiteralPath $Installer) -or -not (Test-Path -LiteralPath $sha) -or ((Get-FileSha256 $Installer) -ne (Get-Content -LiteralPath $sha -Raw).Trim().Split(' ')[0])) {
        Write-Fail 'DC-UPD-06' "The saved installer for $ReleaseTag is missing or does not match its checksum." 'Nothing was changed. Run Update DroneCAD again; it will rebuild.'
        Remove-Item -LiteralPath $Installer, $sha -Force -ErrorAction SilentlyContinue
        return $false
    }
    try { $backup = Backup-Data $OldVersion } catch {
        Write-Fail 'DC-UPD-13' "The backup of your data folder failed ($($_.Exception.Message)); nothing was installed." 'Free disk space (the backup is a copy of the DroneCAD data folder) and run Update DroneCAD again.'
        return $false
    }
    Write-Log "Data backup: $backup"
    if (-not (Stop-DroneCAD)) {
        Write-Fail 'DC-UPD-12' 'DroneCAD could not be closed, so it was not updated.' 'Close DroneCAD (Start menu > DroneCAD > Stop DroneCAD) and run Update DroneCAD again.'
        return $false
    }
    $prevInstaller = Join-Path $script:StateDir "installers\DroneCAD-Setup-v$OldVersion.exe"      # the roll-back target, when we built that version before
    $st = Get-State
    $st.previous = [pscustomobject]@{ version = $OldVersion; installer = $(if (Test-Path -LiteralPath $prevInstaller) { $prevInstaller } else { $null }); dataBackup = $backup; installedTag = $ReleaseTag; at = (Get-Date).ToString('o') }
    Save-State $st
    $problem = $null
    $rc = Invoke-Installer $Installer (Join-Path $script:StateDir "logs\$ReleaseTag-install.log")
    Write-Log "Installer exit code $rc"
    if ($rc -ne 0) { $problem = @('DC-UPD-07', "The installer for $ReleaseTag failed (exit code $rc).") }
    if (-not $problem) {
        $got = Get-InstalledVersion
        if ($got -ne $want) { $problem = @('DC-UPD-08', "After the install the installed version is '$got', expected '$want'.") }
    }
    if (-not $problem) {
        Start-DroneCAD
        $h = Wait-AppHealth 120
        if (-not $h) { $problem = @('DC-UPD-09', 'DroneCAD was installed but did not answer within 2 minutes after starting.') }
        elseif ([int]$h.startup_issues -gt 0) { $problem = @('DC-UPD-10', "DroneCAD $ReleaseTag started but reports $($h.startup_issues) STARTUP ISSUE(S) in its rule files. Do not rely on its rule checks.") }
    }
    if (-not $problem) {
        $cv = Join-Path (Get-DataDir) 'config.version'
        $have = if (Test-Path -LiteralPath $cv) { (Get-Content -LiteralPath $cv -Raw).Trim() } else { '' }
        if ($have -ne $want) { $problem = @('DC-UPD-11', "DroneCAD runs, but its rule files are still for version '$have' instead of '$want' (the rule upgrade did not happen).") }
    }
    if ($problem) {
        Write-Log "$($problem[0]): $($problem[1])"
        $script:Failed = $true
        $ans = 'OK'
        $canRollBack = [bool]((Get-State).previous.installer)
        if (-not $Silent) {
            if ($canRollBack) {
                $ans = Show-Choice -Title "DroneCAD update problem ($($problem[0]))" -Buttons @('Roll back', 'Keep this version') -Text ("$($problem[1])`r`n`r`nRoll back reinstalls the previous version ($OldVersion). Your data backup is in:`r`n$backup`r`n`r`nDetails: $($script:LogFiles[0])")
            } else {
                Show-Choice -Title "DroneCAD update problem ($($problem[0]))" -Buttons @('OK') -Text ("$($problem[1])`r`n`r`nNo installer of the previous version ($OldVersion) is kept, so there is no automatic roll back. Put its DroneCAD-Setup.exe at $prevInstaller and run Update DroneCAD with -Rollback. Your data backup is in:`r`n$backup`r`n`r`nDetails: $($script:LogFiles[0])") | Out-Null
            }
        }
        if ($ans -eq 'Roll back') { Invoke-Rollback -Confirmed | Out-Null }
        return $false
    }
    Write-Log "Update to $ReleaseTag finished: installed version $want, app answers, no startup issues, rule files upgraded. Data backup kept at $backup"
    if (-not $Silent) { Show-Choice -Title 'DroneCAD updated' -Text "DroneCAD is now $ReleaseTag and running." -Buttons @('OK') | Out-Null }
    return $true
}

# ----------------------------------------------------------------------------------------------------------------------------
# roll back
# ----------------------------------------------------------------------------------------------------------------------------
# Re-runs the previous version's kept installer.  On start the older app sees a different APP_VERSION and itself moves the newer rule files to
# config-backup-<new version> and installs its own (launcher.prepare_config): nothing is deleted.  Your projects/database are NOT restored
# automatically (we cannot tell whether the newer version changed their format); add -RestoreData to restore the pre-install backup:
# the current data folder is first renamed to <data>-after-<new version>, never deleted.
function Invoke-Rollback {
    param([switch]$Confirmed)
    $st = Get-State
    $prev = $st.previous
    if (-not $prev -or -not $prev.installer -or -not (Test-Path -LiteralPath $prev.installer)) {
        Write-Fail 'DC-UPD-14' 'No previous installer is kept, so there is nothing to roll back to.' 'Install the older version from its own DroneCAD-Setup.exe if you have one; your data backup folder is next to the DroneCAD data folder.'
        return $false
    }
    $cur = Get-InstalledVersion
    if (-not $Confirmed -and -not $Silent) {
        $r = Show-Choice -Title 'Roll back DroneCAD' -Buttons @('Roll back', 'Cancel') -Text "Reinstall DroneCAD v$($prev.version) (you have v$cur)?`r`n`r`nThe newer rule files are kept in a config-backup folder. Your projects are NOT changed unless the roll-back was started with -RestoreData."
        if ($r -ne 'Roll back') { return $false }
    }
    if ($DryRun) { Write-Log "DRYRUN: would stop DroneCAD, run $($prev.installer), relaunch$(if ($RestoreData) { ', restore ' + $prev.dataBackup })"; return $true }
    if (-not (Stop-DroneCAD)) { Write-Fail 'DC-UPD-12' 'DroneCAD could not be closed.' 'Close DroneCAD and run the roll back again.'; return $false }
    if ($RestoreData -and $prev.dataBackup -and (Test-Path -LiteralPath $prev.dataBackup)) {
        $data = Get-DataDir
        $aside = "$data-after-v$cur"
        if (Test-Path -LiteralPath $aside) { $aside = "$aside-$(Get-Date -Format 'yyyyMMddHHmmss')" }
        Move-Item -LiteralPath $data -Destination $aside
        Copy-Item -LiteralPath $prev.dataBackup -Destination $data -Recurse
        Write-Log "Data restored from $($prev.dataBackup); the data of the newer version is kept in $aside"
    }
    $rc = Invoke-Installer $prev.installer (Join-Path $script:StateDir "logs\rollback-v$($prev.version).log")
    $got = Get-InstalledVersion
    if ($rc -ne 0 -or $got -ne $prev.version) {
        Write-Fail 'DC-UPD-14' "The roll back did not work (installer exit code $rc, installed version '$got')." "Run $($prev.installer) by hand. Your data backup is $($prev.dataBackup)."
        return $false
    }
    Start-DroneCAD
    $h = Wait-AppHealth 120
    Write-Log "Rolled back to v$($prev.version); app answers: $([bool]$h); startup issues: $(if ($h) { $h.startup_issues } else { 'n/a' })"
    if (-not $Silent) { Show-Choice -Title 'DroneCAD rolled back' -Text "DroneCAD is back on v$($prev.version).`r`nThe newer version's rule files are in the config-backup folder in $(Get-DataDir)." -Buttons @('OK') | Out-Null }
    return $true
}

# ----------------------------------------------------------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------------------------------------------------------
function Invoke-UpdateMain {
    # setup: folders, config, log, priority, single-run lock
    if (-not $StateDir) { $StateDir = Join-Path $env:LOCALAPPDATA 'DroneCAD-update' }
    $script:StateDir = $StateDir
    New-Item -ItemType Directory -Force -Path (Join-Path $StateDir 'logs'), (Join-Path $StateDir 'installers') | Out-Null
    $cfg = Read-Json (Join-Path $StateDir 'config.json') $null
    $script:RepoDir = if ($RepoDir) { $RepoDir } elseif ($cfg -and $cfg.repoDir) { $cfg.repoDir } else { 'C:\dev\dronecad' }
    $script:BuildRoot = if ($BuildRoot) { $BuildRoot } elseif ($cfg -and $cfg.buildRoot) { $cfg.buildRoot } else { 'C:\dev\dronecad-update-build' }
    $script:LogFiles = @((Join-Path $StateDir 'logs\check.log'))
    try { (Get-Process -Id $PID).PriorityClass = 'BelowNormal' } catch { }          # a login check must never slow the PC down; children inherit this
    $lock = $null
    try { $lock = [System.IO.File]::Open((Join-Path $StateDir 'update.lock'), 'OpenOrCreate', 'ReadWrite', 'None') }
    catch { Write-Log 'DC-UPD-15: another update check is already running; this one exits.'; return 0 }
    try {
        Write-Log ("--- update check start (CheckOnly=$CheckOnly Force=$Force Tag='$Tag' Silent=$Silent DryRun=$DryRun Manual=$Manual Rollback=$Rollback) ---")
        if ($Rollback) { if (Invoke-Rollback) { return 0 } else { return 1 } }

        $installed = Get-InstalledVersion
        if (-not $installed) {
            Write-Fail 'DC-UPD-03' 'DroneCAD does not seem to be installed for this user, so there is nothing to update.' 'Install DroneCAD with DroneCAD-Setup.exe first.' -Quiet:(-not $Manual)
            return 1
        }
        $latest = if ($Tag) { $Tag } else { Get-LatestTag }
        if ($Tag -and $Tag -notmatch $script:ReleaseTagPattern) { Write-Fail 'DC-UPD-02' "-Tag '$Tag' is not a release tag (vMAJOR.MINOR.PATCH)." 'Use a tag like v0.4.0.'; return 1 }
        if (-not $latest) { return $(if ($script:Failed) { 1 } else { 0 }) }

        $st = Get-State
        $forceIt = [bool]($Force -or $Manual)                                       # an explicit request ignores 'Skip this version'
        $action = Select-UpdateAction -Installed $installed -Latest $latest -Skipped @($st.skipped) -ForceIt $forceIt
        Write-Log "installed v$installed, latest release $latest, action: $action"
        if ($action -eq 'none') {
            if ($Manual -and (Compare-SemVer $latest $installed) -le 0) { Show-Choice -Title 'DroneCAD update' -Text "DroneCAD is up to date (v$installed)." -Buttons @('OK') | Out-Null }
            return 0
        }
        if ($CheckOnly) {
            Write-Log "Update available: $latest (installed v$installed). -CheckOnly: nothing built."
            if ($Manual) { Show-Choice -Title 'DroneCAD update' -Text "DroneCAD $latest is available (you have v$installed)." -Buttons @('OK') | Out-Null }
            return 0
        }
        # do not retry a failed build on every login
        $failedAt = $st.failed.PSObject.Properties[$latest]
        if ($failedAt -and -not ($Force -or $Manual) -and ((Get-Date) - [datetime]$failedAt.Value).TotalHours -lt $script:RetryFailedBuildAfterHours) {
            Write-Log "Build of $latest failed recently ($($failedAt.Value)); next try after $($script:RetryFailedBuildAfterHours) h or with Update DroneCAD."
            return 0
        }

        $installer = Invoke-UpdateBuild $latest
        if ($DryRun) {
            Write-Log "DRYRUN: would now ask: 'DroneCAD $latest is available (you have v$installed). Install now / Later / Skip this version'"
            Install-Update $latest "<installer for $latest>" $installed $false | Out-Null
            return 0
        }
        if (-not $installer) { return 1 }

        switch (Confirm-Update $latest $installed) {
            'Skip'    { $st = Get-State; $st.skipped = @($st.skipped) + $latest; Save-State $st; Write-Log "User skipped $latest."; return 0 }
            'Later'   { Write-Log "User chose Later for $latest; the built installer stays kept."; return 0 }
            'Install' { if (Install-Update $latest $installer $installed ((Get-AppHealth) -ne $null)) { return 0 } else { return 1 } }
        }
        return 0
    } catch {
        Write-Fail 'DC-UPD-16' "Unexpected error: $($_.Exception.Message)" "Nothing was left half-done by the check itself. Details: $($script:LogFiles[0])"
        Write-Log ($_.ScriptStackTrace)
        return 1
    } finally {
        if ($lock) { $lock.Dispose() }
        Write-Log '--- update check end ---'
    }
}

# Run unless dot-sourced (dot-sourcing loads the functions for testing).
if ($MyInvocation.InvocationName -ne '.') { exit (Invoke-UpdateMain) }
