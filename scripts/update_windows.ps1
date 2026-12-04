<#
DroneCAD automatic updater for Windows.

Runs from Task Scheduler (set up by scripts\install_updater_windows.ps1) or by hand. Each run:
  1. fetches the repository into its own clone (%LOCALAPPDATA%\DroneCAD-Updater\src; your working clone is never touched);
  2. picks the target: the newest release tag vX.Y.Z (channel "release", the default) or the tip of main (channel "main");
  3. stops if that is already installed (a release must be newer than the installed version: it never downgrades);
  4. builds it with that version's own scripts\build_windows.ps1, which runs the bundled app's self-test;
  5. installs it silently only if the build and self-test passed, closing DroneCAD and its window first and reopening it after;
  6. keeps the last few installers in %LOCALAPPDATA%\DroneCAD-Updater\installers for rollback.
Your projects and data in %LOCALAPPDATA%\DroneCAD are not touched by an update.

  .\scripts\update_windows.ps1                       check and update (channel from the setup, default release)
  .\scripts\update_windows.ps1 -DryRun               only say what would be built
  .\scripts\update_windows.ps1 -Channel main         build the tip of main instead of the newest release
  .\scripts\update_windows.ps1 -Force                rebuild and reinstall even if it is already installed
  .\scripts\update_windows.ps1 -InstallFrom <exe>    install a given installer (for example a kept one, to roll back)
Logs: %LOCALAPPDATA%\DroneCAD-Updater\logs; the result of the last run: %LOCALAPPDATA%\DroneCAD-Updater\last-result.json
#>
[CmdletBinding()]
param(
    [ValidateSet("release", "main")] [string]$Channel,
    [switch]$Force,
    [switch]$DryRun,
    [string]$InstallFrom,
    [ValidateRange(1, 20)] [int]$Keep = 3
)
$ErrorActionPreference = "Stop"

$UpdaterHome  = Join-Path $env:LOCALAPPDATA "DroneCAD-Updater"
$ConfigFile   = Join-Path $UpdaterHome "config.json"
$StateFile    = Join-Path $UpdaterHome "state.json"
$ResultFile   = Join-Path $UpdaterHome "last-result.json"
$SrcDir       = Join-Path $UpdaterHome "src"
$InstallerDir = Join-Path $UpdaterHome "installers"
$LogDir       = Join-Path $UpdaterHome "logs"
$AppExe       = Join-Path $env:LOCALAPPDATA "Programs\DroneCAD\DroneCAD.exe"
$UninstallKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F0B3C52-5C0E-4C57-9B6E-D2A4C1E7A1F3}_is1"   # AppId in desktop\installer.iss
$Stamp        = Get-Date -Format "yyyyMMdd-HHmmss"

foreach ($d in $UpdaterHome, $InstallerDir, $LogDir) { New-Item -ItemType Directory -Force $d | Out-Null }
$LogFile = Join-Path $LogDir "update-$Stamp.log"

function Write-Log([string]$Message) {
    $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
    Write-Host $line
}

# Native programs write progress to stderr; Windows PowerShell turns that into errors under "Stop", so run them under "Continue"
# and judge them by their exit code only.
function Invoke-Native([string]$What, [scriptblock]$Command, [switch]$Capture) {
    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try {
        $out = & $Command 2>&1 | ForEach-Object { "$_" }
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $old }
    if (-not $Capture) { $out | ForEach-Object { Write-Log "    $_" } }
    if ($code -ne 0) {
        if ($Capture) { $out | ForEach-Object { Write-Log "    $_" } }
        throw "$What failed (exit code $code)"
    }
    if ($Capture) { return $out }
}

function Save-Json($Object, [string]$Path) { $Object | ConvertTo-Json -Depth 5 | Set-Content -Path $Path -Encoding UTF8 }
function Read-Json([string]$Path) { if (Test-Path $Path) { Get-Content $Path -Raw | ConvertFrom-Json } else { $null } }

function Get-InstalledVersion {
    if (Test-Path $UninstallKey) { return (Get-ItemProperty $UninstallKey).DisplayVersion }
    return $null
}

function Find-Iscc {
    $found = (Get-Command iscc -ErrorAction SilentlyContinue).Source
    if ($found) { return $found }
    return @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
             "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
}

function Stop-DroneCAD {
    # "Stop DroneCAD" ends the local server; the app window is a separate Edge process using DroneCAD's own browser profile,
    # and it survives that. Left open, the next start hands off to it and shows the old version, so close it too.
    $wasRunning = [bool](Get-Process DroneCAD -ErrorAction SilentlyContinue)
    if ($wasRunning -and (Test-Path $AppExe)) {
        Write-Log "Stopping DroneCAD"
        Start-Process $AppExe -ArgumentList "--quit" -Wait
        Start-Sleep -Seconds 3
    }
    Get-Process DroneCAD -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -Filter "Name='msedge.exe' or Name='chrome.exe' or Name='brave.exe'" |
        Where-Object { $_.CommandLine -match 'DroneCAD\\window-profile' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    return $wasRunning
}

function Install-DroneCAD([string]$Installer) {
    if (-not (Test-Path $Installer)) { throw "installer not found: $Installer" }
    $wasRunning = Stop-DroneCAD
    $installLog = Join-Path $LogDir "install-$Stamp.log"
    Write-Log "Installing $Installer (silent; log $installLog)"
    $p = Start-Process $Installer -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CLOSEAPPLICATIONS", "/LOG=`"$installLog`"" -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "the installer failed (exit code $($p.ExitCode)); see $installLog" }
    Write-Log "Installed DroneCAD $(Get-InstalledVersion)"
    if ($wasRunning) {
        Write-Log "Reopening DroneCAD"
        Start-Process $AppExe
    }
}

function Remove-OldFiles([string]$Dir, [string]$Filter, [int]$KeepCount) {
    Get-ChildItem $Dir -Filter $Filter | Sort-Object LastWriteTime -Descending | Select-Object -Skip $KeepCount |
        ForEach-Object { Write-Log "Removing old $($_.Name)"; Remove-Item $_.FullName -Force }
}

# One run at a time: a scheduled run and a manual run must not build into the same clone.
$lockPath = Join-Path $UpdaterHome "update.lock"
try { $lock = [IO.File]::Open($lockPath, "OpenOrCreate", "ReadWrite", "None") }
catch { Write-Host "Another DroneCAD update is already running."; exit 0 }

$result = [ordered]@{ time = (Get-Date).ToString("s"); status = "failed"; message = ""; log = $LogFile }
try {
    Get-ChildItem $LogDir -File | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item -Force

    if ($InstallFrom) {
        $full = (Resolve-Path $InstallFrom).Path
        Install-DroneCAD $full
        Save-Json ([ordered]@{ source = "manual"; installer = $full; version = (Get-InstalledVersion); installed_at = (Get-Date).ToString("s") }) $StateFile
        $result.status = "installed"; $result.message = "installed $full"
        return
    }

    $config = Read-Json $ConfigFile
    if (-not $Channel) { $Channel = if ($config -and $config.channel) { $config.channel } else { "release" } }
    $repoUrl = if ($config -and $config.repo_url) { $config.repo_url } else { "https://github.com/anandsengar06/dronecad.git" }
    $state = Read-Json $StateFile
    $installed = Get-InstalledVersion
    # Also trust the version this updater recorded at its last install: an install run from a sandboxed (packaged) app can
    # leave the real registry entry at an older version. Never let a stale entry make an older release look like an update.
    if ($state -and $state.version -and ((-not $installed) -or ([version]$state.version -gt [version]$installed))) { $installed = $state.version }
    Write-Log "DroneCAD updater: channel $Channel, installed version $(if ($installed) { $installed } else { 'none' })"

    if (-not (Test-Path (Join-Path $SrcDir ".git"))) {
        Write-Log "Cloning $repoUrl into $SrcDir"
        Invoke-Native "git clone" { git clone --quiet $repoUrl $SrcDir }
    }
    Invoke-Native "git fetch" { git -C $SrcDir fetch --quiet --tags --prune --force origin }

    if ($Channel -eq "release") {
        $tags = Invoke-Native "git tag" { git -C $SrcDir tag --list "v*" } -Capture
        $newest = $tags | Where-Object { $_ -match '^v(\d+\.\d+\.\d+)$' } |
            Sort-Object { [version]($_.Substring(1)) } -Descending | Select-Object -First 1
        if (-not $newest) { $result.status = "up-to-date"; $result.message = "no release tag vX.Y.Z yet"; Write-Log $result.message; return }
        $targetVersion = $newest.Substring(1)
        $target = $newest
        $commit = (Invoke-Native "git rev-parse" { git -C $SrcDir rev-parse "$newest^{commit}" } -Capture | Select-Object -First 1)
        if (-not $Force -and $installed -and ([version]$targetVersion -le [version]$installed)) {
            $result.status = "up-to-date"
            $result.message = "newest release $newest is not newer than the installed $installed"
            Write-Log $result.message; return
        }
    } else {
        $commit = (Invoke-Native "git rev-parse" { git -C $SrcDir rev-parse "origin/main" } -Capture | Select-Object -First 1)
        $target = "main"
        if (-not $Force -and $state -and $state.commit -eq $commit) {
            $result.status = "up-to-date"; $result.message = "main $($commit.Substring(0,7)) is already installed"
            Write-Log $result.message; return
        }
    }
    $short = $commit.Substring(0, 7)
    Write-Log "Target: $target ($short)"
    if ($DryRun) { $result.status = "dry-run"; $result.message = "would build and install $target ($short)"; Write-Log $result.message; return }

    # Check out the target; keep the Python venv and node_modules between runs (they only speed things up), clear everything else.
    Invoke-Native "git checkout" { git -C $SrcDir checkout --quiet --force --detach $commit }
    Invoke-Native "git clean" { git -C $SrcDir clean -fdxq -e .venv-win -e frontend/node_modules }

    # Older build scripts call "iscc" by name; Inno Setup installed per-user (winget) is not on PATH.
    $iscc = Find-Iscc
    if (-not $iscc) { throw "Inno Setup 6 not found: install it with  winget install JRSoftware.InnoSetup" }
    $env:PATH = "$(Split-Path $iscc);$env:PATH"

    $buildLog = Join-Path $LogDir "build-$Stamp.log"
    Write-Log "Building $target ($short): about 30-40 minutes; log $buildLog"
    $b = Start-Process powershell.exe -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "scripts\build_windows.ps1" `
        -WorkingDirectory $SrcDir -RedirectStandardOutput $buildLog -RedirectStandardError "$buildLog.err" -Wait -PassThru -NoNewWindow
    if ($b.ExitCode -ne 0) { throw "build or self-test of $target failed (exit code $($b.ExitCode)); nothing was installed. See $buildLog" }
    $built = Join-Path $SrcDir "dist-installer\DroneCAD-Setup.exe"
    if (-not (Test-Path $built)) { throw "the build finished but $built is missing; nothing was installed" }

    $label = if ($Channel -eq "release") { $target } else { "main" }
    $kept = Join-Path $InstallerDir "DroneCAD-Setup-$label-$short.exe"
    Copy-Item $built $kept -Force
    Remove-OldFiles $InstallerDir "DroneCAD-Setup-*.exe" $Keep

    Install-DroneCAD $kept
    Save-Json ([ordered]@{ source = $Channel; target = $target; commit = $commit; version = (Get-InstalledVersion);
                           installer = $kept; installed_at = (Get-Date).ToString("s") }) $StateFile
    $result.status = "installed"; $result.message = "installed $target ($short), version $(Get-InstalledVersion)"
    Write-Log $result.message
}
catch {
    $result.status = "failed"; $result.message = "$($_.Exception.Message)"
    Write-Log "FAILED: $($result.message)"
    $exitCode = 1
}
finally {
    Save-Json $result $ResultFile
    $lock.Close()
}
if ($exitCode) { exit $exitCode }
