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

Rule changes follow **propose → approve by a different person → activate**, and every step is logged. Only people with the **edit_rules** permission (roles **rule_admin** and **admin**) may change rules.

> **Note:** This version of DroneCAD has **no screen** for proposing, approving or activating rule changes. Your rule administrator does this with the rule tools that come with DroneCAD (the `validate-rules` check and the rule manager; see the technical documents in the `docs` folder). If you think a rule value is wrong, give your rule administrator the rule id shown next to the finding.

When the desktop app is updated, your rule files are backed up to `config-backup-<old version>` and the new version's files are installed (see [Install and open](/guide/install-and-open#update-to-a-newer-version)).

## What to check

- The Rules chip: **placeholder** means example values.
- Designs you rely on do not show **rules changed since**.

## If something goes wrong

- `*_RULES_MISSING` (for example `DFM_RULES_MISSING`, `CNC_RULES_MISSING`, `MOULDING_RULES_MISSING`, `QUALITY_RULES_MISSING`, `WORKINST_RULES_MISSING`, `BALANCE_RULES_MISSING`, `EPP_RULES_MISSING`, `TECHNIQUES_RULES_MISSING`, `VARIANT_RULES_MISSING`): that optional rule file is not in the active rule set. The file ships with DroneCAD; your rule administrator adds it through the approval flow.
- `RULE_MISSING`: a specific rule a generator needs is missing (the message names it).
