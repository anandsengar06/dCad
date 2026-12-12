# Logins, roles and the release sign-off

Status: built and tested (`backend/tests/test_auth.py`, `backend/tests/test_release.py`). The server enforces every rule
below; the web page only mirrors them (buttons hidden or disabled with the server's reason).

**A released design is rule-checked, not structurally analysed, and the release record is not an airworthiness
certification.** Every release record carries that warning.

## 1. Authentication modes (`DRONECAD_AUTH`)

| Mode | Used by | Behaviour |
|---|---|---|
| `on` (default) | server / Docker deployments | Every `/api` call needs a signed-in user. The first account created (web page or `POST /api/auth/bootstrap`) becomes **admin**; the admin adds the others on the **Users** page. |
| `local` | Windows desktop app (the launcher sets it) | One **owner** account works without a password, trusted only for requests from this computer's own DroneCAD window (loopback client, loopback `Host`, same `Origin`). Its display name is `DRONECAD_LOCAL_USER` or the Windows user name; it is recorded as the author (`created_by`) and in the audit trail. Other people get accounts with passwords and sign in on the same computer. |
| `off` | development and tests only | No identity; every permission. Actions are audited as `anonymous`; a design release is recorded under the optional typed name, else `not named (authentication off)`. The test suite runs in this mode unless a test asks for `on`/`local` (`tests/conftest.py`). |

Sessions: `POST /api/auth/login` returns a token and sets an HttpOnly, SameSite=Strict cookie (`dronecad_session`).
API clients send `Authorization: Bearer <token>`. A token is `base64(payload).base64(HMAC-SHA256)` signed with a
per-install secret (`<state>/secrets/session_key`, created on first start, owner-only permissions), expires after
`session_ttl_h`, and names a server-side session, so logout, a password change, a role change or disabling the account
end it immediately. Cookie-authenticated writes must come from the same origin (`CSRF_ORIGIN_MISMATCH`); a separate
front end is allowed with `DRONECAD_TRUSTED_ORIGINS`.

Passwords: `hashlib.scrypt` (n=2^14, r=8, p=1, 16-byte salt; parameters stored with the hash), minimum length from
`roles.yaml`. Failed sign-ins in a row: after `max_failed_logins_count` the account locks for `lockout_s`, doubling with
each further failure up to `max_lockout_s` (HTTP 429 `ACCOUNT_LOCKED`). Unknown user names get the same answer and take
the same time as wrong passwords. An admin password reset unlocks the account. Passwords and tokens never reach the audit
trail or the logs.

Endpoints: `GET /api/auth/me` (public: mode, user, permissions, whether the first account is needed),
`POST /api/auth/login|logout|bootstrap`, `POST /api/auth/password` (own password), `GET/POST /api/users`,
`PATCH /api/users/{id}` (role, disable/enable, display name, password reset; the last enabled admin cannot be removed and
nobody can disable themselves), `GET /api/roles`.

## 2. Roles and permissions (`config/rules/roles.yaml`, PLACEHOLDER)

The file is a normal rule file: schema `config/schemas/roles.schema.yaml`, Pydantic models and cross-file checks in
`backend/dronecad/rules/roles.py`, changed only through propose -> approve (different person) -> activate. It is optional
(older rule-set snapshots still load); without it the built-in defaults, identical to the shipped file, apply.
Editing it changes the rule-set id, so existing designs show "rules changed since" (`stale_rules`).

| Permission | viewer | designer | reviewer | approver | rule_admin | admin |
|---|---|---|---|---|---|---|
| view | + | + | + | + | + | + |
| upload (projects, uploads, confirm geometry, part material) | | + | | | | + |
| generate_design (designs, components, control surfaces, new version, submit, recall) | | + | | | | + |
| edit_point_masses | | + | | | | + |
| review | | | + | + | | + |
| approve_release (waivers, approval, release, withdraw) | | | | + | | + |
| edit_rules | | | | | + | + |
| manage_users | | | | | | + |
| export (packages, release records, originals, vault files) | | + | + | + | + | + |

Enforcement (`backend/dronecad/app/access.py`): a dependency on every route maps `(method, route)` to a permission
(`ROUTE_PERMISSIONS`; GET defaults to `view`; unlisted writes fall back by path prefix and finally to `manage_users`, so a
new endpoint is never left open; `tests/test_auth.py::test_every_route_has_a_permission`). Answers: 401 `AUTH_REQUIRED`
/ `TOKEN_EXPIRED` / `SESSION_ENDED`, 403 `PERMISSION_DENIED: '<user>' (role '<role>') lacks the '<permission>' permission
needed for <METHOD> <route>. Hint: ...`.

Identity cannot be spoofed: for a signed-in user the server overwrites `created_by`, `confirmed_by` and `updated_by` in
JSON bodies with the user name.

## 3. Release workflow

**Shipped policy: one person.** `REL-SOD-001` in `roles.yaml` ships with `required_reviews_count: 0`,
`required_approvals_count: 1` and `author_may_review`, `author_may_approve`, `submitter_may_approve` all `true`. The
Release panel then shows one **Release** button: `POST /api/designs/{id}/release/now` (`approve_release`; body: optional
`comment`, optional `name`, `waivers: [{blocker, reason}]`) records submit, each waiver (reason of at least
`min_waiver_reason_length_count`), approve and release in one transaction: all or nothing, with every blocking check,
waiver rule, package refresh and manifest check below. It works in every auth mode. Recorded as: the signed-in user name;
`Desktop owner` (or the typed name) in `local` mode; the typed name or `not named (authentication off)` with `off`. If a
company edits the policy to ask for other people, `release/now` answers 409 `RELEASE_POLICY_NOT_ONE_PERSON` and the panel
shows the separate steps below, with separation of duties enforced as configured.

The separate steps (used with such a company policy, and kept for API clients):

```
DRAFT --(generated)--> READY --submit--> IN_REVIEW --approve(s)--> APPROVED --release--> RELEASED --(newer version released)--> SUPERSEDED
                         ^                  |  reject / recall          | recall                      \--withdraw--> WITHDRAWN
                         +------------------+---------------------------+
```

| Step | Who (permission) | Rules |
|---|---|---|
| submit | designer (`generate_design`) | version READY; opens a review round; optional note |
| review approve / reject | reviewer (`review`) | comment required (`min_comment_length_count`); not the author if `author_may_review` is false; one review per person per round; reject returns to READY |
| waiver | approver (`approve_release`) | only for a blocker that is currently blocking and listed in `waivable_blockers`; reason required (`min_waiver_reason_length_count`); same separation of duties as approval (if configured) |
| approve | approver | `required_reviews_count` review approvals; no unwaived blocker; not the author if `author_may_approve` is false and not the submitter if `submitter_may_approve` is false; each approver counts once; APPROVED when `required_approvals_count` is reached |
| release | approver | everything re-checked (rules may have changed since approval); package verified against its manifest; same separation of duties (if configured) |
| recall | submitter, author or an approver | IN_REVIEW/APPROVED -> READY; the round's reviews and approvals no longer count |
| withdraw | approver | RELEASED -> WITHDRAWN, reason required; record and files are kept |

When configured, separation of duties compares user names and display names case-insensitively (so a design whose author was typed as
"Alex" before logins existed still counts as Alex's). Admins have every permission but are bound by the same rules.

**Blocking checks** (shown in the Release panel and in `GET /api/release/inbox`): `fail_findings` (FAIL in the rule checks or the balance
check), `stale_rules` (rule set changed since generation), `placeholder_rules` (the design's rule set still has
PLACEHOLDER files; true for the shipped examples), plus `missing_reviews` / `missing_approvals` and `not_generated`
(never waivable). A waiver is bound to what it waived: the exact FAIL findings, the exact active rule-set id, the exact
placeholder files. If the findings or rules change, the waiver no longer applies.

**Frozen versions.** From APPROVED on (point masses: from IN_REVIEW on) `PUT /point-masses`, `POST /components` and
`POST /control-surfaces` answer 409 `DESIGN_FROZEN` with the hint to create a new version:
`POST /api/designs/{id}/new-version` copies the options (incl. point masses, components, control surfaces) into a new
version and regenerates it.

**Release record.** Releasing (1) runs the same package refresh as a download (balance and production sections),
(2) checks every file against `manifest.json` (`PACKAGE_INTEGRITY_FAILED` otherwise), (3) copies the package to
`<state>/releases/<design id>/` and writes `release_record.json` and `release_record.md` (ReportLab is not installed, so
Markdown instead of PDF), (4) zips it (`design-<id>-v<n>-RELEASED.zip`). The record holds: design id/version, project,
source file and its sha256, author, method and kernel versions, `ruleset_id` (and the active id at release), placeholder
files, the release policy, findings summary and FAIL list, blocking checks, waivers (who, when, why, what exactly),
submitter, reviews, approvals, releaser, timestamps, superseded versions, the sha256 of every package file and the
standing warning. The record's own sha256 and the zip's sha256 are stored in the `release_records` table and in the audit
entry. `GET /api/designs/{id}/export` serves the frozen zip for RELEASED / SUPERSEDED / WITHDRAWN versions and never
regenerates it. `GET /api/designs/{id}/release`, `/release/record`, `/release/record.md`, `GET /api/release/inbox` (API only: the Approvals page that showed it was removed; a visit to `/approvals` opens the projects page).

**Supersede.** A version is marked SUPERSEDED only when a newer version of the same part (same project and upload) is
released. Releasing an older version while a newer one is released is refused (`NEWER_RELEASE_EXISTS`).

Note: the documents inside a released package were generated before sign-off and still say DRAFT; the release record
explains that it is the record, not the documents, that makes exactly these files released.

## 4. Audit trail

Table `audit_log` (append-only): `seq, ts, actor, actor_role, action, entity_type, entity_id, from_state, to_state,
detail, prev_hash, hash`, where `hash = sha256(canonical JSON of the entry including prev_hash)` and the first entry links
to 64 zeros. Every state-changing request is recorded: release steps, logins (ok / failed / locked), user changes,
password changes, and every other successful, refused (409) or denied (401/403) write as `api|refused|denied <METHOD>
<route>`. On SQLite and PostgreSQL database triggers also refuse UPDATE and DELETE on `audit_log` and `release_records`.

Verify: `GET /api/audit/verify` (the Audit page has a "Verify now" button), or

```
python -m dronecad.app.audit verify [--db DATABASE_URL]      # exit 0 = intact, 1 = tampered (lists seq + reason)
```

It reports `AUDIT_HASH_MISMATCH` (entry altered), `AUDIT_CHAIN_BROKEN` (link broken) and `AUDIT_SEQ_GAP` (entries
deleted). The rule manager's own propose/approve/activate log (`rules_state/audit.jsonl`) is unchanged.

## 5. Desktop app: releasing alone, or adding other people

With the shipped policy the owner releases their own designs; the record says `Desktop owner` unless a name is typed in
the Release panel. To let other people work under their own names:

1. In DroneCAD open the user menu (top right) -> **Users**.
2. **Add a user**: user name (e.g. `sam`), display name, a role, an initial password.
3. User menu -> **Sign in as another person** -> Sam signs in on this computer. Everything Sam does is recorded as Sam.
4. User menu -> **Sign out (back to <owner>)** returns to the owner.

## 6. Limitations (not built)

No SSO/OIDC/LDAP, no two-factor authentication, no e-mail (password reset is done by an admin), no per-project
permissions (roles are global), no IP rate limiting beyond per-account lockout, no PDF release record (Markdown + JSON),
no digital signatures on the record (it is hash-anchored in the audit chain). The `local` owner trusts anything that can
reach the loopback port with a loopback Host header; do not expose a `local` server on a network.
