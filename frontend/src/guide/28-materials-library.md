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
- The audit trail (**Audit**) shows every import, release, revoke and assignment with the person's name.

## If something goes wrong

| Problem | Fix |
|---|---|
| "MAT_NOT_RELEASED" when assigning | The material is unverified or revoked. Ask an engineer to release it on the Materials page. |
| "MATERIAL_IMPORT_RULES_MISSING" | The rule set has no `material_import.yaml`. Add it through the rule approval flow. |
| "MAT_RELEASE_SELF" | Company policy: someone else must release what you imported. |
| "MAT_ALREADY_RELEASED" on import | The id is already released. Use a new id for the new revision. |
| A material is missing in the table | Only rule-file materials and released library materials are listed. |
