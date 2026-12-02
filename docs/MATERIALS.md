# Materials library: import, release, per-body assignment (roadmap item 7)

The capability, not the data. No material property is invented anywhere: the company's real material data comes from its engineers, and until then every value (including `config/rules/materials.yaml`) is a PLACEHOLDER.

## Flow

1. **Import** (`POST /api/materials/import`, multipart: `file`, `source_note`, `imported_by`, optional `dry_run`). CSV (comma or semicolon, UTF-8) or YAML (`materials:` list or a bare list). Required columns `id`, `name`, `family`, `density_kg_m3`; optional `thickness_min_mm`, `thickness_max_mm`, `allowable_tensile_mpa`, `allowable_compressive_mpa`, `allowable_shear_mpa`, `mass_allowance_pct`, `shrink_pct` (alias `shrinkage_pct`), `requires_hardened_nozzle`, `processes`, `supplier`, `datasheet_ref`, `notes`, `grade`. Aliases: `min_wall_mm` -> `thickness_min_mm`, `max_wall_mm` -> `thickness_max_mm` (reported back in `aliases_applied`). Every numeric field has the SAME range as `rules/models.py Material` (a test compares the two) and an SI unit-suffixed name (`rules/units.py`); an unknown column is `MAT_UNKNOWN_COLUMN`. A `family` may be a schema family (composite, foam, polymer, metal, wood) or a grade word (EPP, ABS, PLA, PETG, nylon, CFRP, aluminium, steel ...) mapped by the fixed table `FAMILY_ALIASES`; the original word is kept as `family_label`. Absent optional columns stay absent.
2. **All or nothing**: any bad row refuses the whole file with 422 `{code: MATERIAL_IMPORT_INVALID, message, hint, errors: [{row, line, id, field, code, message, hint}]}`; codes `MAT_FILE_EMPTY`, `MAT_FILE_TOO_LARGE`, `MAT_TOO_MANY_ROWS`, `MAT_PARSE_ERROR`, `MAT_FORMAT_UNKNOWN`, `MAT_UNKNOWN_COLUMN`, `MAT_MISSING_COLUMN`, `MAT_DUPLICATE_COLUMN`, `MAT_BAD_ID`, `MAT_BAD_NUMBER`, `MAT_OUT_OF_RANGE`, `MAT_FAMILY_UNKNOWN`, `MAT_BAD_VALUE`, `MAT_DUPLICATE_ID`, `MAT_ID_CLASH_RULES` (id already in materials.yaml), `MAT_ALREADY_RELEASED`, plus `MAT_SOURCE_NOTE_MISSING` / `MAT_IMPORTER_MISSING` (422, `CODE: message Hint: ...`).
3. **Proposals store**: accepted rows go to `material_proposals` (never to materials.yaml; the rule set id is unchanged): source note, file name, sha256, importer, time, `verified: false`, `released: false`. Re-importing an id that is not released replaces it (revision + 1); a released id is never overwritten.
4. **Release** (`POST /api/materials/{id}/release`, permission `release_materials`: roles `engineer` and `admin`): note required (MAT-IMP-004), sets `verified` and `released`, records who / when / note / the content fingerprint. `releaser_may_be_importer: false` in material_import.yaml forces a second person. **Revoke** (same permission, note required) withdraws it; **discard** deletes a never-released, unassigned proposal.
5. **Assign** (`GET /api/uploads/{uid}/materials`, `PUT /api/uploads/{uid}/materials/assignments`): per assembly upload and body, items `{index, material_id|null}` and/or one bulk selection (`indexes`, `roles`, `process_families`, `only_unassigned`, `all_bodies`). Selectable: rule-file materials and RELEASED library materials; others answer `MAT_NOT_RELEASED` / `MAT_UNKNOWN`. Stored in `body_material_assignments`; survives re-confirmation (`assembly_service.publish` applies it over the confirmation's material); for a READY upload the parts' `material_id` change in place (no geometry touched, no republish). `material_id: null` clears an assignment.

## What feeds on it

Everything reads `Part.material_id` exactly as before, so assigning a rule-file material (e.g. `birch_ply`) changes mass, the DFM material pick, process costs and moulding / CNC family selection with no further wiring. Library materials are not in the rule files, so:

* **Mass** uses their density and `mass_allowance_pct` (0 when not given) through `LibRuleSet` (`rs.material()` proxy); mass node `material_rule_id` is `MAT-IMP-002` (released) / `MAT-IMP-001` (not released).
* **DFM / production / moulding / CNC** have no price, process or stock rule for them and fall back to the rule defaults with the existing per-option note; the production plan, bodies view and project mass add `MAT-IMP-002` (released) or `MAT-IMP-001` (revoked / unverified, severity from the rule) findings, and the production plan appends them to `notes`.
* **MAT-IMP-005**: bodies without an assignment that still carry the placeholder (`epo_30`) or no material are counted in `GET /api/uploads/{uid}/materials`. For an upload that has at least one assignment, the same finding appears in the bodies view and the production plan. An upload that never used the feature keeps its outputs byte-identical (decision: see below).

## Audit and permissions

`material.imported`, `material.import_rejected`, `material.assigned` (per-body before / after), `material.released`, `material.revoked`, `material.discarded`, all on the hash chain; refused release / revoke attempts are recorded by the access middleware (`denied POST /api/materials/{mid}/release`). Named users' identity always comes from the session, never from the request body. Permissions: import / assign / list need `upload` / `view`; release and revoke need `release_materials` (new, in roles.yaml + roles.schema + built-in defaults). `DRONECAD_AUTH=off` (everyone) and `local` (desktop owner = admin) work unchanged.

## Decisions to review

* Library lives per workspace (one proposals table), assignments per assembly upload.
* The `family` grade table (`FAMILY_ALIASES`) is a classification convenience; the engineers should confirm or edit it.
* Unassigned plans stay unchanged (byte-identical); the "loud on every plan" warning of the roadmap applies once an upload has at least one assignment.
* `PUT /api/parts/{part_no}/material` (single parts) still accepts rule-file materials only.
