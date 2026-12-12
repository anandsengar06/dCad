# Release sign-off

You will: release a design version yourself: check what blocks it, waive what your company accepts (with a reason), click **Release**, then download the frozen package and its release record.

## The states

DRAFT → **READY** (generated) → **RELEASED** → SUPERSEDED (when a newer version of the same part is released) or WITHDRAWN.

With the shipped policy one click takes a READY version to RELEASED. The steps in between (IN REVIEW, APPROVED) are still recorded in **History**, and they show on the state line only when your company's policy asks for reviews or approvals by other people (see below).

![The Release sign-off panel: state line, checks before release, sign-off and the buttons for your next step.](/guide/release.png)

## The rules (policy REL-SOD-001)

With the shipped placeholder policy `REL-SOD-001`:

- **One person** may release their own design: no second person, no separate review or approval. This works signed in, on the desktop app and with sign-in switched off.
- Every blocking check below still blocks. A waiver needs a reason of at least 20 characters and is kept on the release record.
- Your role needs the **approve_release** permission (admin and approver; everybody on the desktop app and with sign-in off). Viewers cannot release.
- Who is recorded: the signed-in person's name; on the desktop app **Desktop owner**, or the name you type in the optional **Your name** box; with sign-in off, the typed name or *not named*.

The panel shows the policy at the top right. A company can still ask for a second person by editing `release_policy` in `roles.yaml` (reviews, approvals, whether the author or submitter may approve); the panel then shows the steps **Submit for review**, **Review**, **Approve release** and **Release**, and the server refuses a step that breaks the policy with `SEPARATION_OF_DUTIES`.

There is no separate Approvals page: release (and, with such a policy, review and approval) is done on the design's own page, in the **Release sign-off** panel. An old link to `/approvals` opens the projects page.

## Checks before release

These **block** approval and release until fixed or waived:

| Blocker | Meaning | How to clear it |
|---|---|---|
| **FAIL findings** | The design or its balance check has FAIL findings (listed) | Fix the design in a new version, or waive it with a reason |
| **Rules changed since generation** | The rule set changed after this version was made | Generate a new version with the current rules, or waive |
| **Placeholder rule values** | The rule set still has PLACEHOLDER files | Your engineers fill in real values and release the files on [Rule values](/guide/rules#fill-in-real-rule-values), or an approver waives |

With the rule files shipped with DroneCAD, **Placeholder rule values** is always there: a release needs a waiver until real rule values are released on the Rule values page.

A waiver is tied to exactly what it waived (those FAIL findings, that rule set, those placeholder files). If they change, the waiver no longer applies.

## Step by step

1. Open the design version and check the tabs (BOM, findings, plates, balance...).
2. In **Release sign-off**, read **Checks before release**. For each blocking check you accept, type the reason in the box next to it (at least 20 characters). A check that cannot be waived must be fixed in a new version.
3. Optional: type **Your name** (desktop app or sign-in off) and a **Note**.
4. Click **Release**. DroneCAD checks everything again, records your waivers, freezes the version (point masses, components and control surfaces can no longer change), verifies every package file against its manifest and writes the **release record**. If anything fails, nothing is recorded and the message says why with its code.

## After release

- The panel shows **Release record** with the sha256 of the record and the package, **Download released package (.zip)** and **Release record (.md)**.
- The released package is frozen: downloads give exactly the same files every time. The documents inside were generated before sign-off and still say DRAFT; the release record is what makes exactly these files released.
- **History** lists every step with who, when, the comment and the state change.
- To change a frozen version, click **Create new version**: it copies the options (point masses, components, control surfaces) into a new version and regenerates it.
- **Withdraw release** (with a reason) marks it WITHDRAWN everywhere; the record and files stay.

## On the desktop app

You work as the owner and release your own designs; the record says **Desktop owner** unless you type your name. Other people are only needed if your company changes the policy (see [Users, roles and audit](/guide/users-and-audit#add-a-person)).

## What to check

- The state line shows RELEASED and the release record is there.
- Waivers listed on the record are the ones you meant.

## If something goes wrong

| Code | Meaning and fix |
|---|---|
| `RELEASE_BLOCKED` | A blocking check is not fixed or waived. The message lists them. |
| `SEPARATION_OF_DUTIES` | Only with a company policy that asks for a second person: you are the author or submitter, so another person must do this step. |
| `RELEASE_POLICY_NOT_ONE_PERSON` | Your company's policy asks for reviews or approvals by other people, so the one-click **Release** is off. Use the separate steps. |
| `PERMISSION_DENIED` | Your role does not allow this step (for example a viewer releasing). |
| `COMMENT_REQUIRED` | Type a longer comment or reason. |
| `NOT_WAIVABLE`, `NOTHING_TO_WAIVE` | That check cannot be waived, or it is not blocking now. |
| `ALREADY_REVIEWED`, `ALREADY_APPROVED` | You already did this step in this round. |
| `DESIGN_FROZEN` | Approved and released versions cannot change. Create a new version. |
| `NEWER_RELEASE_EXISTS` | A newer version of the same part is released. Withdraw it first, or release a new version. |
| `PACKAGE_INTEGRITY_FAILED` | A package file does not match its manifest. Regenerate the design and try again; tell your administrator. |
