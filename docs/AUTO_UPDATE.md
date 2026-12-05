# DroneCAD automatic update (Windows)

A scheduled task on your own PC looks for a new **release tag** when you log in, builds it quietly, **asks you**, and installs it.
No GitHub Actions, no server, no telemetry: the only network call is `git fetch --tags` to the repository's own origin.

## One-time setup (PowerShell, in your clone)

    cd C:\dev\dronecad
    .\scripts\register_update_task.ps1

This registers the task **DroneCAD update check** (at your logon + 2 minutes, hidden, low priority, no administrator) and the Start-menu
shortcut **Update DroneCAD** (Start menu > DroneCAD). Safe to run again. Re-run it after a release that changes `scripts\update_windows.ps1`
(the task uses a private copy in `%LOCALAPPDATA%\DroneCAD-update\bin`, so your clone's branch and uncommitted changes never matter).
Other clone folder: `-RepoDir D:\path\dronecad`. Try it without changing anything:
`powershell -File "$env:LOCALAPPDATA\DroneCAD-update\bin\update_windows.ps1" -DryRun -Manual`.

## What happens

1. **Check**: `git fetch --tags origin` (a failed fetch, e.g. offline, is a quiet exit with a log line, code DC-UPD-01). The highest tag named
   exactly `vMAJOR.MINOR.PATCH` wins, compared numerically (v0.10.0 is newer than v0.9.0). The tip of `main`, branches and other tags are never considered.
2. **Compare** with the installed version (the Inno Setup uninstall entry's `DisplayVersion`; fallback `DroneCAD-console.exe --version`).
   Nothing happens if the tag is equal/older, or you chose *Skip this version* for it (`%LOCALAPPDATA%\DroneCAD-update\state.json`).
3. **Build** in a separate clean worktree `C:\dev\dronecad-update-build\<tag>` (`git worktree add --detach`), by running that tag's
   `scripts\build_windows.ps1`, which also runs the bundled-app self-test. The update is only offered if the build and self-test succeed.
   Refused up front (DC-UPD-04) if the tag's `APP_VERSION` does not equal the tag. The installer and its SHA-256 are kept in
   `%LOCALAPPDATA%\DroneCAD-update\installers`; the last 3 are kept, older installers and old build worktrees are deleted. A failed build is not retried for 24 h.
4. **Ask**: "DroneCAD vX.Y.Z is available (you have vA.B.C)" with *Install now / Later / Skip this version*. It says so if DroneCAD is open. Never installs without asking.
5. **Install**: copies your data folder to `%LOCALAPPDATA%\DroneCAD-backup-<old version>` (newest 2 kept), stops DroneCAD (`--quit`), runs the installer
   `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`, starts DroneCAD, then **verifies**: installed version = tag; `/api/health` answers;
   `startup_issues` is 0 (a non-zero count is reported loudly as DC-UPD-10, not as success); `config.version` equals the new version (DC-UPD-11,
   i.e. the rule files really were upgraded). On any failure you get a dialog with the code, what happened, what to do, and **Roll back**.

## Your data

Projects, database, designs and rule files live in `%LOCALAPPDATA%\DroneCAD`, outside the install folder (`%LOCALAPPDATA%\Programs\DroneCAD`).
`desktop\installer.iss` only installs files into `{app}` and has no `[InstallDelete]`/`[UninstallDelete]`, so an upgrade does not delete them (read from the
scripts; not yet run on a real PC). On the first start of a new version, `launcher.prepare_config` moves your rule files to `config-backup-<old version>` and installs the shipped ones;
this only happens when `APP_VERSION` changed, which is why bumping it is mandatory for every release. Because we cannot rule out other first-start migrations, the update
script also backs up the whole data folder before every install.

## Publishing a release (maintainer checklist)

1. The full test suite passes on `main` (`scripts/run_tests_resumable.sh`, results in `/tmp/test_results.txt`).
2. **Bump the version to the new X.Y.Z in all four places** and commit + push to `main`:
   `APP_VERSION` in `desktop/launcher.py` (**mandatory**: without it existing installs keep their old rule files, e.g. new permissions in `config/rules/roles.yaml` would be missing),
   `#define AppVer` in `desktop/installer.iss`, `version=` in `backend/dronecad/app/main.py` and `pyproject.toml`. A test (`test_repo_version_files_agree`) fails if they differ.
   (They are still four literals, not one file: the frozen app and Inno Setup cannot cheaply read a shared file without changing the build.)
3. `scripts/release_tag.sh vX.Y.Z --results /tmp/test_results.txt` then `git push origin vX.Y.Z` (or add `--push`).
   The script refuses unless: clean tree, on `main`, equal to `origin/main`, the four version files equal the tag, and the results file has `ALL_DONE`, a passed line for every
   `backend/tests/test_*.py` and no failed/error line. Never tag by hand; a published tag is what PCs install.

## What it does not do

No installs without asking; no updates from `main` or branches; no code signing (Windows SmartScreen may warn on a hand-built installer);
it cannot detect a data-format migration, so the roll back does not restore data unless asked; it needs git, Python 3.12, Node and Inno Setup on the PC (as for any build);
the PC must be logged in (the task runs at logon); it does not update the update script itself (re-run the setup command).

## Turn it off

`.\scripts\register_update_task.ps1 -Unregister` removes the task and the shortcut. Logs and installers stay in `%LOCALAPPDATA%\DroneCAD-update` (delete it if you like).
Or disable the task in Task Scheduler. To ignore one release: choose *Skip this version*.

## Roll back

After a failed install choose **Roll back** in the dialog. Later: `powershell -File "%LOCALAPPDATA%\DroneCAD-update\bin\update_windows.ps1" -Rollback`.
It reinstalls the previous version's kept installer; the older app moves the newer rule files to `config-backup-<new version>` and restores its own. Your projects are
**not** touched unless you add `-RestoreData`, which renames the current data folder to `DroneCAD-after-v<new>` and copies the pre-install backup back (nothing is deleted).
The first update from a hand-installed version has no kept installer to go back to: copy that version's `DroneCAD-Setup.exe` to
`%LOCALAPPDATA%\DroneCAD-update\installers\DroneCAD-Setup-v<old>.exe` before updating if you want that safety net.

## Where things are

Logs `%LOCALAPPDATA%\DroneCAD-update\logs` (`check.log`, `<tag>.log` build output, `<tag>-install.log`); state `state.json`; installers `installers\`; data backups `%LOCALAPPDATA%\DroneCAD-backup-*`.

## Codes

DC-UPD-01 cannot reach origin (quiet) / 02 no repo or release tag / 03 DroneCAD not installed / 04 tag version mismatch / 05 build or self-test failed / 06 installer missing or checksum wrong /
07 installer failed / 08 installed version is not the tag / 09 app did not answer / 10 app reports startup issues / 11 rule files not upgraded / 12 could not stop DroneCAD /
13 data backup failed / 14 roll back impossible or failed / 15 another check running (quiet) / 16 unexpected error.
