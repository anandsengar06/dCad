# Users, roles and the audit trail

You will: add people and set their roles (administrators), let a second person sign in on the desktop app, and check the audit trail.

## Add a person

Administrators only (the **Users** link in the top bar, or **Users** in the user menu).

1. In **Add a user**, type the **User name** (for example `sam`), the **Display name** shown on approvals (for example Sam Checker), choose the **Role**, and an **Initial password** (at least 10 characters with the shipped rules; a few words work well).
2. Click **Create user**.
3. Give the person their password privately. They can change it in the user menu under **Change password**.

In the table you can change a person's **Role**, **Disable** or **Enable** them, and **Reset password** (this also unlocks a locked account). You cannot disable yourself, and the last administrator cannot be removed.

The **Permission matrix** at the bottom shows exactly what each role can do. Roles are global: they apply to every project.

![The Users page: add a user, the user table, and the permission matrix.](/guide/users.png)

### Second person on the desktop app

On the desktop app the owner works without a password. For release sign-off:

1. The owner adds the person here with role **approver** (or **reviewer**).
2. The person opens the user menu (top right) and clicks **Sign in as another person**, then signs in with their user name and password.
3. The header now shows their name; everything they do is recorded as them.
4. When done: user menu, **Sign out (back to owner)**.

## Your user menu

Click your initial at the top right to see your name, role and permissions, and:

- **Users** (administrators), **Audit trail**,
- **Sign in as another person** (desktop app),
- **Sign out**,
- **Change password** (not for the desktop owner).

## The audit trail

**Audit** in the top bar (or user menu, **Audit trail**). Every state change is recorded: release steps, sign-ins (successful, failed, locked), user changes, and every other change or refused request, with who, their role, what, the state change and a hash.

- **Show**: everything, designs, users and sign-ins, uploads, or projects.
- The trail is **append-only and hash-chained**: each entry stores the SHA-256 of the one before, so any edit or deletion is detected. The chip says **chain intact - n entries**; click **Verify now** to check again. **chain BROKEN** lists the problem entries (`AUDIT_HASH_MISMATCH`, `AUDIT_CHAIN_BROKEN`, `AUDIT_SEQ_GAP`): report it to your administrator.

## Limits

No single sign-on, no two-factor authentication, no e-mail (an administrator resets passwords), roles are not per project.

## What to check

- Each person has the lowest role that lets them do their job.
- The audit chain is intact.

## If something goes wrong

| Code | Fix |
|---|---|
| `USERNAME_TAKEN`, `USERNAME_INVALID` | Choose another user name: 2-64 characters, lower-case letters, digits, `.`, `_` or `-`, starting with a letter or digit. |
| `PASSWORD_TOO_SHORT`, `PASSWORD_WEAK` | Use a longer password (a passphrase of a few words); it must not be the user name. |
| `ACCOUNT_LOCKED` | Too many wrong passwords. Wait, or an administrator resets the password. |
| `ACCOUNT_DISABLED` | An administrator disabled the account. |
| `LAST_ADMIN`, `CANNOT_DISABLE_SELF` | Make someone else administrator first. |
| `SESSION_ENDED`, `TOKEN_EXPIRED` | Sign in again (sessions end after a password or role change, or after 12 hours with the shipped rules). |
