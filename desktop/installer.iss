; Inno Setup script: wraps the PyInstaller output (dist\DroneCAD) into DroneCAD-Setup.exe.  Build with:  iscc desktop\installer.iss
; Per-user install (no administrator rights needed). User data lives in %LOCALAPPDATA%\DroneCAD and is kept on uninstall.
; Keep AppVer equal to APP_VERSION in desktop/launcher.py (scripts/release_tag.sh checks this); /DAppVer=x.y.z on the command line overrides it.
#ifndef AppVer
  #define AppVer "0.3.0"
#endif
[Setup]
AppId={{6F0B3C52-5C0E-4C57-9B6E-D2A4C1E7A1F3}
AppName=DroneCAD
AppVersion={#AppVer}
AppPublisher=DroneCAD
DefaultDirName={autopf}\DroneCAD
DefaultGroupName=DroneCAD
OutputDir=..\dist-installer
OutputBaseFilename=DroneCAD-Setup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
UninstallDisplayName=DroneCAD
CloseApplications=yes
DisableProgramGroupPage=yes
InfoBeforeFile=..\desktop\README-install.txt

[Files]
Source: "..\dist\DroneCAD\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\DroneCAD"; Filename: "{app}\DroneCAD.exe"; WorkingDir: "{app}"
Name: "{group}\Stop DroneCAD"; Filename: "{app}\DroneCAD.exe"; Parameters: "--quit"
Name: "{group}\DroneCAD data folder"; Filename: "{localappdata}\DroneCAD"
Name: "{group}\Uninstall DroneCAD"; Filename: "{uninstallexe}"
Name: "{autodesktop}\DroneCAD"; Filename: "{app}\DroneCAD.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Run]
Filename: "{app}\DroneCAD.exe"; Description: "Start DroneCAD"; Flags: nowait postinstall skipifsilent
