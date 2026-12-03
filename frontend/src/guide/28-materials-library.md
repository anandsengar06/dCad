# Materials library and per-body materials

You will: import a list of materials (CSV or YAML), let an engineer release them for use, and assign the real material to each body of an assembly, so that mass, process choices and costs stop being placeholders.

## Why this exists

An imported assembly starts with one placeholder material on every body (the default chosen at confirmation, for example `epo_30`). Until real materials are assigned, mass, process choices and costs for those bodies are placeholders. The materials in the company rule file (`materials.yaml`) are also placeholder values until the engineers release real ones.

> **Important:** DroneCAD never invents material data and never changes the company rule file from an import. Imported materials are **proposals**: unverified until an engineer releases them. Only released materials can be assigned to a body.

## 1. Import a file

Open **Materials** in the top bar.

1. Choose a **.csv** or **.yaml** file. **Download a template** shows the columns.
2. Type a **Source note**: where the numbers come from (datasheet, supplier, test report). It is required and stored with every material.
3. Click **Validate only** to check the file without storing anything, then **Import as proposals**.

Required columns: `id` (lower-case letters, digits, underscore), `name`, `family`, `density_kg_m3`. The family is one of composite, foam, polymer, metal, wood, or a grade word such as EPP, ABS, PLA, PETG, nylon, CFRP, aluminium, steel (the word you wrote is kept as the label).

Optional columns use the same SI names as the rule files: `thickness_min_mm`, `thickness_max_mm`, `allowable_tensile_mpa`, `allowable_compressive_mpa`, `allowable_shear_mpa`, `mass_allowance_pct`, `shrink_pct` (also accepted as `shrinkage_pct`), `requires_hardened_nozzle`, `processes` (separate several with `;`), `supplier`, `datasheet_ref`, `notes`. A column you leave out stays "not given": nothing is filled with a guess.

The whole file is accepted or refused. A refusal lists **every** bad row with its row number, the field, a code and how to fix it, for example `MAT_BAD_NUMBER` (a decimal comma or text in a number), `MAT_OUT_OF_RANGE` (outside the range the company schema allows), `MAT_UNKNOWN_COLUMN` (a column without an SI unit name such as `density_g_cm3`), `MAT_ID_CLASH_RULES` (the id is already a company material: an import never replaces or shadows it) and `MAT_DUPLICATE_ID`.

Re-importing an id that is still unverified replaces it (a new revision). A released material is never overwritten: use a new id, or revoke the release first.

## 2. Release for use (engineer)

A material shows **unverified** until a person with the **release_materials** permission (role **engineer**, or **admin**) clicks **Release for use** and types what they checked and against which source (at least 10 characters). The release records who, when, the note and the exact values. **Revoke** withdraws a release (a note is required); bodies that still use the material keep it but carry a warning.

With sign-in off or in desktop mode everybody has the permission. When the company rule `MAT-IMP-004` says the importer may not release their own import, a second person must do it.

## 3. Assign materials per body

On the **Assembly** page, the **Material per body** table lists every body with its part number, name, role, process and material.

- The chip **N still on placeholder (epo_30)** counts the included bodies that have no assignment and still carry the placeholder. It turns green at 0. Rows on the placeholder have an amber marker.
- Pick a material in a row to override that one body. Choose the empty entry to go back to the placeholder.
- **Bulk**: apply a material to the selected rows, to every body with a role (for example all ribs), to every body with a process family, to every body still unassigned, or to all included bodies.
- Only rule-file materials and **released** library materials are offered.
- **Auto-assign** suggests released library materials for you (see below).

### Auto-assign

**Auto-assign** (next to **Bulk**) suggests a released library material for each body from its role and process family. It never changes anything until you have looked at the result and confirmed it.

1. Click **Auto-assign**. Choose **Only unassigned bodies** (default), **All bodies** or **Selected rows**. Leave **Also replace my manual choices** off unless you really want that.
2. Click **Preview**. The table shows, per body, the suggested material, the rule (`MAT-AUTO-001`), a reason and a status: **will assign**, **kept** (your manual choice, or a material you chose at confirmation), **no released material**, **ambiguous**, **excluded** or **already auto**. Untick any row you do not want.
3. Click **Apply n assignments**, then **Yes, apply**. The table refreshes; the placeholder counters update; the Basis column shows **auto MAT-AUTO-001** for these rows and **manual** for your own choices.

Rules of the road: only **released** library materials are ever suggested (never the company rule-file materials, never unverified or revoked ones). A body with no matching released material stays as it is and is listed with the reason and what to do, for example "No released material for process family machined: import and release one on the Materials page". Bodies excluded from the model are never touched. If the bodies, the assignments or the released materials change between Preview and Apply, the apply is refused with `AUTO_PREVIEW_STALE`: preview again. The warning `MAT-IMP-005` stays until every included body has a real assignment.

**Undo last auto-assign** puts exactly the rows that auto-assign changed back to what they were (including "no assignment"). A row someone changed since is left alone and listed. The audit trail records who applied it, how many bodies, the rule version and the rule-set id.

The mapping from role / process family to the kind of material (library family and process tag, a preference order, what to do on ambiguity) is a **placeholder** in `material_import.yaml` (`MAT-AUTO-001`, `MAT-AUTO-002`); the engineers set the real one.

Assignments are stored per assembly upload, with who and when, and survive **Re-confirm**. They change the part's material at once without touching the geometry. Mass, the production plan, moulding, CNC and the quality plan read the part material as before.

## 4. Warnings you may see

| Finding | Meaning |
|---|---|
| `MAT-IMP-005` | N bodies still carry the placeholder material: their mass, process and cost are placeholders. |
| `MAT-IMP-001` | A body or plan uses an imported material that is not released (revoked or never verified). |
| `MAT-IMP-002` | A released library material is not in `materials.yaml`: mass uses its density, but process, price and stock rules do not know it, so plans use the rule defaults for those parts. Ask your rule administrator to add the material to the rule files. |

## What to check

- Every included body is assigned (the placeholder count is 0) before you trust mass or cost.
- The source note and the release note name a real document.
- The audit trail (**Audit**) shows every import, release, revoke, assignment, auto-assign and undo with the person's name.

## If something goes wrong

| Problem | Fix |
|---|---|
| "MAT_NOT_RELEASED" when assigning | The material is unverified or revoked. Ask an engineer to release it on the Materials page. |
| "MATERIAL_IMPORT_RULES_MISSING" | The rule set has no `material_import.yaml`. Add it through the rule approval flow. |
| "MAT_RELEASE_SELF" | Company policy: someone else must release what you imported. |
| "MAT_ALREADY_RELEASED" on import | The id is already released. Use a new id for the new revision. |
| A material is missing in the table | Only rule-file materials and released library materials are listed. |
| "Import and release materials first" in Auto-assign | No library material is released yet. Import and release some on the Materials page. |
| Auto-assign lists a body as "no released material" | No released material has the family and process tag the rule asks for. Import and release one, or assign that body by hand. |
| "AUTO_PREVIEW_STALE" | Something changed after your preview. Click **Preview again** and check the new result. |
| "MATERIAL_AUTO_RULES_MISSING" | `material_import.yaml` has no `auto_assign` / `auto_unmatched` section. Add them through the rule approval flow. |
