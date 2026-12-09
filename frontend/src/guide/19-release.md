# Release sign-off

You will: take a design version from READY to RELEASED with named people: submit it for review, review it, record waivers, approve it and release it, then download the frozen package and its release record.

## The states

DRAFT → **READY** (generated) → **IN REVIEW** (submitted) → **APPROVED** → **RELEASED** → SUPERSEDED (when a newer version of the same part is released) or WITHDRAWN.

A reviewer can **reject** (back to READY). The submitter, the author or an approver can **recall** a version in review or approved (back to READY; that round's reviews and approvals no longer count).

![The Release sign-off panel: state line, checks before release, sign-off and the buttons for your next step.](/guide/release.png)

## The rules (separation of duties)

With the shipped placeholder policy `REL-SOD-001`:

- 1 review and 1 approval are needed.
- The **author** may not review, approve or release their own design.
- The **submitter** may not approve it either.
- These rules apply to administrators too.
- Comments: at least 3 characters for reviews; waiver reasons at least 20 characters.

The panel shows the policy at the top right, and **Why a button is disabled** under the buttons. Buttons that are not your step are hidden.

## Checks before release

These **block** approval and release until fixed or waived:

| Blocker | Meaning | How to clear it |
|---|---|---|
| **FAIL findings** | The design or its balance check has FAIL findings (listed) | Fix the design in a new version, or an approver waives with a reason |
| **Rules changed since generation** | The rule set changed after this version was made | Generate a new version with the current rules, or waive |
| **Placeholder rule values** | The rule set still has PLACEHOLDER files | Your engineers fill in real values and release the files on [Rule values](/guide/rules#fill-in-real-rule-values), or an approver waives |

With the rule files shipped with DroneCAD, **Placeholder rule values** is always there: a release needs a waiver until real rule values are released. **Review** and **Release approval** show as "pending" until they are done.

A waiver is tied to exactly what it waived (those FAIL findings, that rule set, those placeholder files). If they change, the waiver no longer applies.

## Step by step

**Designer (author):**

1. Open the design version and check the tabs.
2. In **Release sign-off**, click **Submit for review**, add an optional note for the reviewers, click **Submit**. Point masses are now frozen. Reviewers and approvers see it in **Approvals**.

**Reviewer (another person):**

3. Open **Approvals** in the top bar (the number shows how many need you) and click the design.
4. Check the BOM, the findings, the plates, the balance...
5. Click **Review: approve** and say what you checked, or **Reject** and say what must change.

**Approver (another person, not the author or submitter):**

6. For each blocking check you accept, click **Waive...**, type the reason (at least 20 characters) and click **Record waiver**. The waiver appears with your name on the release record.
7. Click **Approve release** (optional comment). The version is now frozen: point masses, components and control surfaces can no longer change.
8. Click **Release**. DroneCAD checks everything again, verifies every package file against its manifest, and writes the **release record**.

## After release

- The panel shows **Release record** with the sha256 of the record and the package, **Download released package (.zip)** and **Release record (.md)**.
- The released package is frozen: downloads give exactly the same files every time. The documents inside were generated before sign-off and still say DRAFT; the release record is what makes exactly these files released.
- **History** lists every step with who, when, the comment and the state change.
- To change a frozen version, click **Create new version**: it copies the options (point masses, components, control surfaces) into a new version and regenerates it.
- **Withdraw release** (approver, with a reason) marks it WITHDRAWN everywhere; the record and files stay.

## On the desktop app

You work as the owner. A second named person must review and approve. Add them on the **Users** page (role **approver** or **reviewer**), then they use **Sign in as another person** in the user menu on the same PC (see [Users, roles and audit](/guide/users-and-audit#add-a-person)). When they finish, **Sign out (back to ...)** returns to you.

> **Note:** In a development setup with logins switched off ("auth off" in the top bar), release is refused with `RELEASE_NEEDS_IDENTITY`, because sign-off needs named people.

## What to check

- The state line shows RELEASED and the release record is there.
- Waivers listed on the record are the ones you meant.

## If something goes wrong

| Code | Meaning and fix |
|---|---|
| `RELEASE_BLOCKED` | A blocking check is not fixed or waived. The message lists them. |
| `SEPARATION_OF_DUTIES` | You are the author or submitter. Another person must do this step. |
| `PERMISSION_DENIED` | Your role does not allow this step (for example a designer approving). |
| `COMMENT_REQUIRED` | Type a longer comment or reason. |
| `NOT_WAIVABLE`, `NOTHING_TO_WAIVE` | That check cannot be waived, or it is not blocking now. |
| `ALREADY_REVIEWED`, `ALREADY_APPROVED` | You already did this step in this round. |
| `DESIGN_FROZEN` | Approved and released versions cannot change. Create a new version. |
| `NEWER_RELEASE_EXISTS` | A newer version of the same part is released. Withdraw it first, or release a new version. |
| `PACKAGE_INTEGRITY_FAILED` | A package file does not match its manifest. Regenerate the design and try again; tell your administrator. |
| `RELEASE_NEEDS_IDENTITY` | Logins are switched off. Use a server with logins, or the desktop app. |
