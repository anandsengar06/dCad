DroneCAD for Windows

DroneCAD runs on this PC. Starting it opens DroneCAD in its own window (Microsoft Edge or Chrome in app mode; the default browser if neither is found) at a local address. Close the DroneCAD window to stop it. If your browser opened DroneCAD in an already running browser window or tab, DroneCAD keeps running in the background; starting it again just opens it again, and "Stop DroneCAD" in the Start menu stops it. If another program uses port 8765, DroneCAD picks another port and tells you the address. Problems are shown with a code (DC-LAUNCH-nn), what happened and what to do; details are in %LOCALAPPDATA%\DroneCAD\launcher.log. Nothing is sent over the network.

Your projects, designs and rule-edit history are stored in %LOCALAPPDATA%\DroneCAD and are kept if you uninstall.
Rule files are in %LOCALAPPDATA%\DroneCAD\config. When you install a newer version, your previous rule files are
copied to a config-backup-<version> folder next to it and the new version's rules are installed.

All rule values shipped with this version are PLACEHOLDERS until your company releases its own rule files.
DroneCAD checks designs against the rules only. It is not a structural analysis and not an airworthiness certification.

Automatic updates (optional, for PCs that have the DroneCAD source and build tools)
Run scripts\register_update_task.ps1 once. At each Windows login DroneCAD then looks for a new released version, builds it in the background and asks
"Install now / Later / Skip this version". Your data is backed up first and kept. Start menu > DroneCAD > Update DroneCAD checks on demand.
Remove it with scripts\register_update_task.ps1 -Unregister. Details, logs and roll back: docs\AUTO_UPDATE.md.
