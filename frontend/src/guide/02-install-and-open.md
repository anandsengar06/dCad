# Install and open

You will: install DroneCAD on a Windows PC (or open it from your company server), start and stop it, know where your data is kept, update it, and understand the roles people have.

## Two ways to use DroneCAD

| | Windows desktop app | Company server |
|---|---|---|
| Who installs it | You, per user, no administrator rights needed | Your IT team (Docker) |
| How you open it | Start menu **DroneCAD**; it opens in its own window | A web address your IT team gives you, in Edge or Chrome |
| Sign-in | You work as the **owner** without a password | Every person signs in with a user name and password |
| Where data lives | `%LOCALAPPDATA%\DroneCAD` on your PC | On the server |
| Internet | Not needed; nothing is sent anywhere | Only your company network |

## Install the Windows desktop app

1. Get `DroneCAD-Setup.exe` from your IT team or your company's release page.
2. Double-click it. The installer is **not code-signed**, so Windows SmartScreen may show "Windows protected your PC". Click **More info**, check the file came from your company, then click **Run anyway**.
3. Follow the installer. Tick **Create a desktop shortcut** if you want one. No administrator rights are needed: it installs for your Windows user only.
4. Start **DroneCAD** from the Start menu or the desktop.

DroneCAD runs a small local server on your PC and opens it in its own window (Microsoft Edge or Chrome in app mode; your default browser if neither is found). Clicking the shortcut again while it runs just opens the window again.

### Stop it

- Close the DroneCAD window.
- If it keeps running in the background, use **Stop DroneCAD** in the Start menu.

### Where your data is

- Projects, uploads, designs, packages and the audit trail: `%LOCALAPPDATA%\DroneCAD` (Start menu: **DroneCAD data folder**).
- Rule files: `%LOCALAPPDATA%\DroneCAD\config`.
- Uninstalling DroneCAD **keeps** this folder. Delete it yourself only if you really want to remove all projects.

> **Tip:** Back up `%LOCALAPPDATA%\DroneCAD` like any other engineering data. It holds every design version and the release records.

### Update to a newer version

1. Close DroneCAD (or use **Stop DroneCAD**).
2. Run the new `DroneCAD-Setup.exe`. Your projects stay.
3. The installer copies your current rule files to a `config-backup-<old version>` folder next to `config`, then installs the new version's rule files.

> **Warning:** If your engineers had put released company values into the rule files, they are now in the `config-backup-...` folder. Ask your rule administrator to bring them back into the new files before you rely on new results. Until then the Rules chip may show **placeholder** again, and existing designs show **rules changed since**.

### Working as two people on one PC

On the desktop app you are the **owner** and need no password. You can release your own designs (the release record says **Desktop owner** unless you type your name). To let other people work under their own names, see [Users, roles and audit](/guide/users-and-audit#add-a-person); they use **Sign in as another person** on the same PC.

## Open DroneCAD on a company server

1. Open the address your IT team gave you in Microsoft Edge or Google Chrome.
2. Sign in with your user name and password. Accounts are created by your DroneCAD administrator; there is no self sign-up and no e-mail reset.
3. On a brand-new server the first page says **Create the administrator**: the first account created becomes the administrator, who then adds everyone else on the **Users** page.

After 5 wrong passwords in a row the account locks for a while (placeholder rule `SEC-AUTH-001`); the lock gets longer with each further failure. An administrator can reset your password, which also unlocks it. Change your own password in the user menu, under **Change password**.

## Roles: who can do what

Your role decides which buttons you see. The shipped roles (placeholder policy, `roles.yaml`) are:

| Role | Typical person | Can |
|---|---|---|
| viewer | anyone who only reads | see projects, designs, checks, balance, the audit trail |
| designer | design engineer | upload, confirm geometry, generate designs, add components and control surfaces, set point masses, submit for review, download |
| reviewer | checker | review a submitted version (approve or reject with a comment), download |
| approver | release authority, quality lead | review, record waivers, approve the release, release or withdraw, download |
| rule_admin | rule owner | maintain rule files, download |
| admin | DroneCAD administrator | everything, including users and releasing designs |

Production engineers, machinists and quality staff usually work as **designer** (to save plan choices and accept work instructions) or **viewer** (read and download only). Ask your administrator which role you have: it is shown under your name in the user menu.

## What to check

- The top bar shows your name and role (user menu, top right).
- The Rules chip shows the rule set in use; amber **placeholder** means example values.

## If something goes wrong

- **"Cannot reach the DroneCAD server"**: the local server is not running (desktop: start DroneCAD again; server: tell IT).
- **Account locked**: wait a few minutes, or ask an administrator to reset your password.
- **A button is missing**: your role does not have that permission. See the table above.
- **The window does not open on the desktop**: try the Start menu entry again; if it still fails, use **Stop DroneCAD**, then start it. A `launcher.log` file in the data folder records what happened.
