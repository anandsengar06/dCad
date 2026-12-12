# Tutorial, part 2: bay, harness, mounts, checks, export and release

You will: continue the tutorial with the printable bay and canopy and its fit-check, the harness and antenna keep-out, mounts and the recovery hatch, the Checks page, the export package, releasing a design yourself, the Trash, where rules live and a table of the errors you are most likely to meet. Start with [part 1](/guide/tutorial) if you have not made a design yet.

> **Warning:** Everything here is a rule check on PLACEHOLDER values, not structural analysis, not RF analysis, not electrical design and not airworthiness certification. The demo project's numbers are illustrative, not datasheet data. Open **Demo project** in the top bar (or [/demo](/demo)) and press **Show me** to see each screen with the demo data.

## 9. Bay, canopy and the fit-check print

**Bay** (top bar) checks whether a battery or payload fits a design, then builds the printed bay around it.

1. Pick a design (the fuselage), then **Item**: a preset, or **Custom size (my own numbers)** and type its length, width, height and mass. The sizes are yours: DroneCAD holds no battery or payload data of its own. Click **Check the bay**. You get what fits and what does not, with numbers, the CG before and after, and checklist flags that are always WARN.
2. In **Generate the printable bay set** choose **Mounting**, **Printer**, **Outer ribs**, **Cable channel**, **Fit-check prints** and optionally **Canopy / hatch** (latch, opening, hinge side, sealing), then **Generate bay set**. Nothing is generated when the check does not fit.
3. The set shows as **DRAFT / UNRELEASED** with counts of FAIL, WARN, INFO and PASS, a parts list with part numbers (`BAY-nnn-...`), and the buttons **Download set (ZIP)**, **BOM (CSV)**, **Open the fit-check record** and **Add printed masses to the design**.

![The generated bay set: DRAFT / UNRELEASED, finding counts, the parts and the download buttons.](/guide/tut-bay.png)

**Fit-check** (top bar) is where a person records what happened on the real printed gauges: **Record the print** (who printed it, on which printer and material), then for each checklist item pick **PASS** or **FAIL** with the measured value (a note is required for FAIL), and **Record waiver** (approver role only, reason of at least 20 characters). Entries are append-only. The gate reads **BLOCKED_OPEN** until every mandatory item is done.

![The fit-check record: the checklist, the print record and the append-only history.](/guide/tut-fitcheck.png)

> **Warning:** A fit-check print proves that **printed** parts fit. It says nothing about EPP or moulded fit, structure, vibration, heat, EMI or airworthiness. In the demo, the record entries say DEMO: nothing was printed or tried. See [Bay check](/guide/bay-check), [Bay generator](/guide/bay-generator), [Canopy and fit-check](/guide/bay-canopy-fitcheck), [Payload swap](/guide/payload-swap).

## 10. Harness and antenna keep-out

Open a design and its **Harness** tab. **Nodes** are the wired parts (battery, ESC, flight controller, payload) with positions in mm; **Links** join two connectors with a current, and the rules choose a wire class when the class is left on **auto**. Click **Save harness** and read **Links (estimates)**, **Findings**, **Checklist (never PASS)** and the **Harness bill of materials**. These are length and voltage-drop estimates from placeholder rules, not a wiring drawing and not an electrical analysis.

![The Harness tab: nodes, links and the estimate.](/guide/tut-harness.png)

The **Keep-out** tab marks where the GPS and radio antennas are (**Antenna and GPS items**) and what could sit too close (**Extra sources**: carbon, metal, battery, motor, ESC). **Save keep-out items**, then read **Overlaps** and **Findings**, and press **Show zones in 3D**. In the demo a GPS antenna sits too close to a carbon tube, so 2 overlaps are flagged with rules `KOZ-DST-001` and `KOZ-CHK-001`.

![The Keep-out tab: the antenna and a carbon tube, with the overlap flagged.](/guide/tut-keepout.png)

> **Note:** The keep-out check is geometry only. **There is no RF analysis**: it says nothing about range, antenna pattern or interference. See [Harness](/guide/harness) and [Keep-out](/guide/keepout).

## 11. Mounts and the recovery hatch

- **Mounts** tab: **+ Motor mount**, **+ Gear mount**, or **Load illustrative example** to see the screen with made-up numbers. Type your own motor, propeller and gear dimensions, click **Check mounts**: you get sized printed mounts (rule `MNT-*`), the propeller clearance check, keep-out volumes, mass and balance. Nothing is stored until **Apply to the balance**. A screw that would bottom out in the motor is flagged (`MNT-ARM-001`). Five checklist items always WARN, so the overall result is never PASS.
- **Recovery** tab: type your parachute's canopy and packed sizes and mass (**Load illustrative example** fills made-up ones), click **Check recovery system**. In the demo, the deployment cone ends 7.0 mm from a propeller disc where the rule needs 20 mm: a FAIL with rule `RCV-DEP-001` and a suggested fix. Deployment tests are still required: DroneCAD does not analyse descent rate or opening loads.

![The Mounts tab after Check mounts: findings, propeller clearance, sizing rule by rule, keep-out volumes.](/guide/tut-mounts.png)

![The Recovery tab: bay and hatch rule by rule, the deployment cone and a FAIL with its fix.](/guide/tut-recovery.png)

See [Mounts](/guide/mounts) and [Recovery](/guide/recovery).

## 12. The Checks page

**Checks** (top bar) holds small calculators that need no design: **Servo linkage** (**Check linkage**: rod length, servo angle, pushrod angles), **Living hinge** (**Check hinge**, with a bend-test coupon), **Mesh sliver guard** (**Check mesh**, **Repair preview**, by upload number) and **Snapshot parity**. With the default numbers the linkage check returns FAIL with codes `PUSHROD_ANGLE_EXCEEDED` and `SERVO_ROTATION_EXCEEDED` under rule `RMN-LNK-001`, and tells you to move the servo pivot. They are rule checks, not fatigue or structural analysis.

![The Checks page: servo linkage result with its rule id and the arm-length table.](/guide/tut-checks.png)

See [Linkage, hinge, mesh and snapshot checks](/guide/checks).

## 13. Exports and downloads: what is in the package

On the design page click **Download package** (header), or open the **Export** tab and click **Download package (.zip)**. The first download can take a few minutes ("Preparing package..."). A draft is named `manufacturing-package-design-<id>-DRAFT.zip` and its `README.txt` says **STATE: DRAFT - UNRELEASED (not approved)**.

![The Export tab: what the manufacturing package holds, marked DRAFT - UNRELEASED.](/guide/tut-export.png)

For a printed wing the zip holds, among others: `README.txt` and `manifest.json` (sha256 of every file); `parts/` (a STEP and an STL per part); `print/` and `plates/*.3mf` (open in Bambu Studio or OrcaSlicer); `assembly.step`; `bom.csv` and `bom.xlsx`; `findings.csv` (every check with its rule id); `design_document.md`; `balance.json`; the production, moulding, CNC, work-instruction and quality files; and `fai_form.html`. A harness, keep-out, mount or recovery input adds its own tables. The full list is in [The export package](/guide/export-package). DroneCAD does not slice or print: the 3MF goes to your slicer.

## 14. Release a design yourself

A design moves **DRAFT, READY, RELEASED**. The **Release sign-off** panel on the design page shows the state, the policy (`REL-SOD-001`: one person may release their own design; the checks still block), **Checks before release**, **Release** and **History**.

1. Read **Checks before release**. With the shipped rules, **Placeholder rule values** always blocks until your engineers release real rule files; FAIL findings (including balance) and rules changed since generation block too.
2. For each blocking check you accept, type the reason in the box next to it (at least 20 characters). Until every blocking check has a reason, **Release** stays disabled and says which ones are missing.
3. Optional: **Your name** (desktop app or sign-in off; otherwise your user name is used) and a **Note**.
4. Click **Release**. The server checks everything again, records the waivers, freezes the version and writes the release record (sha256 of the record and the package). If anything fails, nothing is recorded.

![One-person release: the placeholder-rules check with its waiver reason typed next to it, and the Release button.](/guide/tut-release-one-person.png)

**Why the app can still block you:** the checks are enforced by the server on every request, not only by hiding buttons. A viewer cannot release (`PERMISSION_DENIED`). If your company edits `roles.yaml` to ask for a second person, the panel shows the separate steps instead and refuses a step that breaks that policy with `SEPARATION_OF_DUTIES`. The demo project can never be released: its buttons say "Demo project: cannot be released" and the server answers `DEMO_PROJECT_NOT_RELEASABLE`.

> **Note:** A release is a record of who released this version, with which waivers, under this rule set. It is not an airworthiness certification. See [Release sign-off](/guide/release) and [Users, roles and audit](/guide/users-and-audit).

## 15. Delete, the Trash and restore

**Delete project** (project page), **Delete** (a file in the **Files** table), or **Delete this version** (design page) opens a window that lists what would go and ends with **Move to trash**. Nothing is destroyed.

![The delete window: the project, how many files and parts it holds, and Move to trash.](/guide/tut-delete.png)

Open **Trash** (top bar): each entry has **Restore** and, for administrators, **Delete forever** (you must type its exact name); **Empty trash** removes only what is allowed. Anything that was submitted, approved or released is evidence: delete is refused with `DELETE_BLOCKED_RELEASED`.

![The Trash page with a deleted project, Restore and Delete forever.](/guide/tut-trash.png)

See [Delete and the Trash](/guide/trash).

## 16. Where the rules live and how rule changes are approved

- The **Rules** chip in the top bar shows the rule set id and **placeholder** while example values are active. The **Rule set** box at the bottom of the **Projects** page shows the number of rules and how many files are still PLACEHOLDER. Every finding names the rule id (for example `BAL-CG-001`) and version, so you can always ask "which rule says so?".
- Rules are YAML files (see [Rules and the rule set](/guide/rules)). A rule change goes **propose, approve by a different person, activate**, and every step is logged. Only the roles **rule_admin** and **admin** may change rules, and this version of DroneCAD has **no screen** for it: your rule administrator uses the rule tools that come with it. If a value looks wrong, give the rule id to your rule administrator.
- After a rule change, designs made earlier show **rules changed since**, and a release then needs a new version or a waiver.

## 17. When something fails

Every error shows a **code**, a message and a hint. These are real codes from the app:

| Code | Where | What to do |
|---|---|---|
| `OPEN_SHELL` | Upload | The part is not a closed solid. Close the surfaces in your CAD ([Prepare your CAD file](/guide/prepare-cad)). |
| `UPLOAD_NOT_CONFIRMED` | New design | Confirm the geometry first (step 3). |
| `ASSEMBLY_NOT_SUPPORTED` | New design | A multi-body file is made with **Make production pack** (whole airframe), or export a single wing, tail or fuselage section. |
| `SEGMENTS_DO_NOT_FIT` | Generate | The fixed segment count does not fit the printer: use automatic or a larger printer. |
| `MATERIAL_NOT_ON_PRINTER` | Generate | Pick a material the printer allows. |
| `COMPONENT_DOES_NOT_FIT` | Components | Move the component toward the root (thicker section) or choose a smaller one. |
| `RULE_MISSING` | Anywhere | A needed rule is not in the rule set: ask your rule administrator. |
| `MAT_NOT_RELEASED` | Assign material | An engineer must **Release for use** first (Materials page). |
| `AUTO_PREVIEW_STALE` | Auto-assign | Something changed after your preview: click **Preview again**. |
| `POINT_MASS_INVALID` | Balance | A point-mass row has a missing name or a non-number. |
| `BAY_SHELL_DOES_NOT_FIT` | Bay generator | The printed shell is larger than the fuselage section: see the shortfall in the message. |
| `RELEASE_BLOCKED` | Release | A blocking check is not fixed or waived: the message lists them. |
| `SEPARATION_OF_DUTIES` | Release | Only with a company policy asking for a second person: another person must do this step. |
| `PERMISSION_DENIED` | Anywhere | Your role does not allow this step. |
| `COMMENT_REQUIRED` | Review, waiver | Type a longer comment or reason. |
| `DESIGN_FROZEN` | Edit | In review, approved or released versions cannot change: create a new version. |
| `DEMO_PROJECT_NOT_RELEASABLE` | Demo | By design: the demo can never be released. |
| `ITEM_IN_TRASH` | Any link | The item is in the Trash: restore it. |
| `DELETE_BLOCKED_RELEASED` | Delete | Reviewed or released versions are never removed: withdraw first. |
| `AUTH_REQUIRED`, `LOGIN_FAILED`, `ACCOUNT_LOCKED` | Sign-in | Sign in; check the user name and password; wait until the lock ends. |

Search the whole guide for any other code with the box at the top, or open [Troubleshooting](/guide/troubleshooting).

## You are done: what to do next

- Open the **Demo project** tour and tick off each step.
- Read the role page that fits you: [Quick starts by role](/guide/role-quick-starts).
- Keep in mind: **rule-checked, not structural analysis, not airworthiness certification**, and rule values are **placeholders** until your engineers release real ones.
