# Build the DroneCAD Windows installer on a Windows PC.  Needs: Python 3.12, Node 20+, and Inno Setup 6 (iscc on PATH).
# Run from the repository root in PowerShell:   .\scripts\build_windows.ps1
$ErrorActionPreference = "Stop"
python -m venv .venv-win
.\.venv-win\Scripts\python -m pip install --upgrade pip
.\.venv-win\Scripts\pip install ".[geometry,server]" pyinstaller
Push-Location frontend; npm ci; npm run build; Pop-Location
.\.venv-win\Scripts\pyinstaller desktop\dronecad.spec --noconfirm
.\dist\DroneCAD\DroneCAD-console.exe --selftest --full
if ($LASTEXITCODE -ne 0) { throw "self-test of the bundled app failed" }
iscc desktop\installer.iss
Write-Host "Installer: dist-installer\DroneCAD-Setup.exe"
