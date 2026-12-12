# Rules and the rule set

You will: understand what the rule files are, what happens when they change, and who changes them.

## What the rule files are

Every value DroneCAD uses comes from YAML rule files (desktop: `%LOCALAPPDATA%\DroneCAD\config\rules`; server: the `config/rules` folder your IT team set up). Each rule has an **id**, a **version** and a description, and each file has a status: **PLACEHOLDER** (example values) or **RELEASED** (approved company values).

| File | What it holds |
|---|---|
| `materials.yaml` | Materials, densities and mass allowances |
| `printers.yaml`, `processes.yaml` | Printers, build volumes, nozzles, allowed filaments, print process values |
| `structure.yaml`, `joints.yaml` | Skins, ribs, spars, joints, fasteners, inserts, hinges, quick-release and snap-fit rules |
| `components/*.yaml` | Servo, ESC, strobe, battery, flight controller, antenna: size, mass, keep-out, where they may go |
| `airworthiness_checks.yaml`, `mass_budget.yaml`, `balance.yaml` | Interference, control-surface clearance, mass budgets, CG range |
| `techniques.yaml`, `epp.yaml` | Manufacturing techniques and the EPP moulded design |
| `dfm_processes.yaml`, `moulding.yaml`, `cnc.yaml` | Production processes, costs, moulding and machining limits |
| `workinst.yaml`, `quality.yaml` | Assembly stations, torque, adhesives, inspection, sampling |
| `variants.yaml` | Build variants and interface tolerances |
| `ingest_classification.yaml` | How uploaded bodies are classified |
| `roles.yaml` | Roles, permissions, release policy and sign-in limits |

The **Rule set** box at the bottom of the Projects page shows the active rule set id, the number of rules, and how many files are still PLACEHOLDER.

## What happens when rules change

- The rule set gets a new id (the **Rules** chip in the top bar changes).
- Designs made with the old rules show **rules changed since**; master projects show **out of date**; uploads say "Rules changed since this was published; masses use the current rule set".
- Plans (production, moulding, CNC, work instructions, quality) always use the **active** rules and say so when the design was made with older ones.
- A design with changed rules cannot be released without a new version or a waiver (blocker **Rules changed since generation**).
- Every design keeps the id of the rule set it was built with, so you can always tell which values it used.

## Who changes rules, and how

Changes to the rules themselves (adding or removing rules, texts and choices) follow **propose → approve by a different person → activate**, and every step is logged. Filling in real numbers on the **Rule values** page below is a one-person step: you enter the value and its source, DroneCAD checks it and writes it. Only people with the **edit_rules** permission (roles **rule_admin** and **admin**; everybody with sign-in off or on the desktop app) may change rules.

## Fill in real rule values

The **Rule values** page (Advanced mode: **Rule values** in the top bar; also the **Rules** chip and the **Fill in real rule values** link on the release panel's *Placeholder rule values* blocker) is where engineers replace the PLACEHOLDER examples with real company values.

First, open **Processes we use** at the top and untick the processes your factory does not use (3D printing, CNC machining, EPP foam, Injection moulding, Vacuum casting), then click **Save processes**. See [Hide files for processes you do not use](/guide/rules#hide-files-for-processes-you-do-not-use).

1. Pick a rule file on the left (on a phone: the **Rule file** list). The file shows its progress, for example **balance: 0 of 9 values confirmed**.
2. Each value shows its **rule id**, the rule's description, the **current value** with its **unit** (from the field name: `_mm` is millimetres, `_pct_mac` is % of the mean aerodynamic chord, `_g` is grams ...) and how many stored designs cite the rule. *Not set (PLACEHOLDER)* means the file has no number yet.
3. Tick the values you want to enter (typing in a row ticks it too). Type the **real value** and its **source / justification** (datasheet, test report, drawing or calculation, with its revision or date). DroneCAD never fills in a source or suggests a number: the value and the source come from you. Values you do not tick stay as they are. See [One source for many values](/guide/rules#one-source-for-many-values).
4. Click **Preview impact**. The values are checked exactly like the rule loader checks a rule file (schema, rule model, cross-file checks); problems show as a CODE, a message and how to fix it, and an invalid value cannot be applied. A valid preview lists the stored designs the change touches.
5. Click **Apply**. DroneCAD checks the values again, writes the file (comments and order kept), bumps its `file_version`, records each value's source, who entered it, the date and the change id (`RVC-...`) in the file (`meta.value_confirmations`), writes an audit entry and activates the new rule set: the **Rules** chip shows a new id and new designs record it. An invalid value is never written.
6. When every value of a file is confirmed, click **Release this file**: its status becomes **RELEASED** (and its version goes to 1.0.0). Once every file is released, the *Placeholder rule values* release blocker goes away.

### Hide files for processes you do not use

Some rule files belong to one process only: `cnc.yaml` (CNC machining), `vacuum_casting.yaml` (vacuum casting), `moulding.yaml` (injection moulding), `epp.yaml` (EPP foam), `printers.yaml` and `fitcheck.yaml` (3D printing). Every other file is general and is always shown.

- Until someone saves **Processes we use**, nothing is hidden.
- A file of an unticked process moves under **Not used here (N files)** at the bottom of the file list (on a phone: the *Not used here* group of the **Rule file** list). It is still loaded and checked exactly as before, and you can still open and fill it in. Hiding never changes a rule file, a check or the rule set id.
- The headline then counts only your processes, for example **2017 values to fill for your processes (of 2644)**.
- Next to each process the page shows how many stored designs use it. This is for your information: DroneCAD never ticks anything for you.
- If a stored design cites a rule from a file of an unticked process, that file stays in the list with a note such as *Used by 3 designs although CNC machining is not ticked*.
- Saving the list is recorded in the audit log (`rule_values.processes_set`).

### One source for many values

When one document covers many values (a datasheet, a test report, a procedure):

1. Click **Select all not confirmed** (or tick the values one by one). A selected value starts at its current number: keep it to confirm it as it is, or type the real one. Values with no number yet (PLACEHOLDER) are not selected: type them one by one.
2. Type the document once in **Source for selected values**. A row with its own source keeps its own.
3. **Preview impact**, then **Apply**. All selected values go in one change (one `RVC-...` id), and each value is recorded with the source, who and when in `meta.value_confirmations`. A value confirmed as it is shows *kept as it is*; its number in the file is not rewritten.

This page needs **one person** and no approval. Who is recorded: the signed-in person's name; on the desktop app **Desktop owner**, or the name you type in the optional **Your name** box; with sign-in switched off, the typed name or *not named*. Releasing a design is also a one-person step (see [Release sign-off](/guide/release)).

Only numbers (and PLACEHOLDER number slots) are counted as values; texts, choices and yes/no flags are not. A value someone later changes by hand in the file is no longer counted as confirmed. Every applied change is listed under **History** on the page.

When the desktop app is updated, your rule files are backed up to `config-backup-<old version>` and the new version's files are installed (see [Install and open](/guide/install-and-open#update-to-a-newer-version)).

## What to check

- The Rules chip: **placeholder** means example values. Click it to open the Rule values page.
- Designs you rely on do not show **rules changed since**.

## If something goes wrong

- `*_RULES_MISSING` (for example `DFM_RULES_MISSING`, `CNC_RULES_MISSING`, `MOULDING_RULES_MISSING`, `QUALITY_RULES_MISSING`, `WORKINST_RULES_MISSING`, `BALANCE_RULES_MISSING`, `EPP_RULES_MISSING`, `TECHNIQUES_RULES_MISSING`, `VARIANT_RULES_MISSING`): that optional rule file is not in the active rule set. The file ships with DroneCAD; your rule administrator adds it through the approval flow.
- `RULE_MISSING`: a specific rule a generator needs is missing (the message names it).
- `RULE_SCHEMA_INVALID`, `RULE_MODEL_INVALID`, `RULE_CROSSREF_INVALID` (summed up as `RULE_VALUES_INVALID`): the value you typed would break the rule file (out of range, inconsistent with another value of the rule, or with another file). Nothing was written. Correct it and preview again.
- `RULE_VALUE_NOT_NUMBER`, `RULE_VALUE_SOURCE_MISSING`: type the number only, and say where it comes from. A ticked value with no source of its own and an empty **Source for selected values** is refused with `RULE_VALUE_SOURCE_MISSING`.
- `RULE_PROCESS_UNKNOWN`: the list of processes sent to the server names a process DroneCAD does not know; nothing was saved. Use the checklist on the page.
- `RULE_VALUES_STALE`: the file changed since you opened the page (someone else applied a value, or it was edited by hand). Nothing was written; reload the page and enter your value again.
- `RULE_VALUES_NOT_ALL_CONFIRMED`: a file can only be released when every value is confirmed.
- `RULE_WRITE_MISMATCH`: DroneCAD could not write the value safely into the file's text; nothing was written. Report it with the rule id and field.
