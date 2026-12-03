# Build the DroneCAD Windows installer on a Windows PC.  Needs: Python 3.11+, Node 20+, and Inno Setup 6 (iscc on PATH or in a standard install folder).
# Run from the repository root in PowerShell:   .\scripts\build_windows.ps1
$ErrorActionPreference = "Stop"

# Native programs do not throw on failure in Windows PowerShell, so check every exit code.
function Invoke-Step {
    param([string]$Name, [scriptblock]$Command)
    Write-Host "==> $Name"
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$Name failed (exit code $LASTEXITCODE)" }
}

# Locate ISCC.exe: PATH first, then the machine-wide and per-user (winget) install folders.
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    $iscc = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw "Inno Setup 6 not found: install it (winget install JRSoftware.InnoSetup) or put iscc on PATH" }

Invoke-Step "create venv"          { python -m venv .venv-win }
Invoke-Step "upgrade pip"          { .\.venv-win\Scripts\python -m pip install --upgrade pip }
Invoke-Step "install dependencies" { .\.venv-win\Scripts\python -m pip install ".[geometry,server]" pyinstaller }
Push-Location frontend
try {
    Invoke-Step "npm ci"           { npm ci }
    Invoke-Step "frontend build"   { npm run build }
} finally { Pop-Location }
Invoke-Step "pyinstaller"          { .\.venv-win\Scripts\pyinstaller desktop\dronecad.spec --noconfirm }
Invoke-Step "self-test of the bundled app" { .\dist\DroneCAD\DroneCAD-console.exe --selftest --full }
Invoke-Step "inno setup"           { & $iscc desktop\installer.iss }
Write-Host "Installer: $(Resolve-Path dist-installer\DroneCAD-Setup.exe)"
