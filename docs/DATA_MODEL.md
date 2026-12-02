# Data model

PostgreSQL holds metadata; large files (CAD, GLB, ZIP) live in object storage and are referenced by content hash.
Rule files stay on disk/in Git-style snapshots (`config/rules`, `state/snapshots/<ruleset_id>`), referenced by `ruleset_id`.

```mermaid
erDiagram
  USER ||--o{ PROJECT : owns
  PROJECT ||--o{ UPLOAD : has
  PROJECT ||--o{ DESIGN_VERSION : has
  UPLOAD ||--o{ GEOMETRY_CHANGE : "healing/normalisation"
  UPLOAD ||--|| DETECTED_PARAMS : "confirmed by user"
  DESIGN_VERSION }o--|| RULESET : "recorded rule set"
  DESIGN_VERSION ||--o{ PART : contains
  PART ||--o{ FEATURE : "traced to rule_id"
  DESIGN_VERSION ||--o{ PLACED_COMPONENT : installs
  DESIGN_VERSION ||--o{ FINDING : "validation"
  DESIGN_VERSION ||--o{ MASS_ROLLUP : has
  DESIGN_VERSION ||--o{ ARTIFACT : produces
  DESIGN_VERSION ||--o{ REVIEW : "approval"
  DESIGN_VERSION ||--o{ ANNOTATION : "pins/comments"
  RULESET ||--o{ RULE_CHANGE : "audit"
```

| Entity | Key fields |
|---|---|
| **Project** | id, name, owner, created_at |
| **Upload** | id, project_id, kind (step/iges/stl/obj/dxf/sketch/component), sha256, storage_key, original_filename, status, error (actionable message) |
| **GeometryChange** | upload_id, kind (heal/reorient/rescale/…), tolerance_mm, volume_delta_pct, detail; anything beyond tolerance requires user confirmation |
| **DetectedParams** | upload_id, part_class, span_mm, root/tip chord, taper, sweep, twist, dihedral, airfoils, stations; `confirmed_by`, `confirmed_at` |
| **RuleSet** | ruleset_id (content hash), file_versions, placeholder_files, created_by/at, snapshot_key |
| **RuleChange** (audit) | ts, event, proposal_id, file, author, approver, diff, rule_changes — mirrors `audit.jsonl` **(built)** |
| **DesignVersion** | id, project_id, number, parent_id, **ruleset_id**, input_upload_ids, build_methods per section, job_options, kernel_versions, state (DRAFT/CHECKED/IN_REVIEW/APPROVED/RELEASED), created_by |
| **Part** | id, version_id, part_no, name, parent_part_id, section, material_id, process, step_key, mass_g, bbox, is_standard (fastener/purchased) |
| **Feature** | part_id, kind (rib, spar_cap, pocket, boss, hole, …), **rule_id, rule_version**, params JSON, location |
| **PlacedComponent** | version_id, component_id, section, transform, solver_status |
| **Finding** | version_id, rule_id, status (PASS/WARN/FAIL), part_id, location (point/bbox), message, suggested_fix |
| **MassRollup** | version_id, node (part/subassembly/assembly), mass_g, cg_mm, inertia, budget_g, over_budget |
| **Artifact** | version_id, kind (glb, anim_json, step, stl, dxf, pdf, bom, zip), sha256, storage_key, released (bool) |
| **Review** | version_id, reviewer, decision (approve/reject), comment, ts; `RELEASED` requires an approve record |
| **Annotation** | version_id, author, anchor (part_id + point), text, ts |

## Rule-file shape (built)
Every file: `meta {schema_version, file, file_version, status PLACEHOLDER|RELEASED, description, owner}`, then lists of
rules, each `{rule_id, version, description, ...fields with units in names}`. `rule_id` is globally unique
(`^[A-Z]{2,6}(-[A-Z0-9]+)+$`, e.g. `STR-RIB-001`).

| File | Contains |
|---|---|
| materials.yaml | id, family, density_kg_m3, thickness range, allowables, mass_allowance_pct, supported processes |
| processes.yaml | per process: min wall/rib, min radius, tolerance; composite plies/core/draft; foam & sheet kerf; print volume/overhang/layer |
| structure.yaml | rib, spar, skin, lightening-hole, foam-core rules; safety factors; deflection limits |
| joints.yaml | fastener library, edge-distance rules, joint types (spar sleeve, bolt pattern, pins, tongue-groove) |
| mass_budget.yaml | total + per-section budgets, CG envelope in % MAC |
| balance.yaml (optional) | BAL-CG-001 CG range in % MAC (forward/aft limit, warn margin, optional lateral offset mm); BAL-MASS-001 max all-up mass; optional `design_cg_target` BAL-TGT-001 (default tolerance in mm and in % MAC, FAIL beyond a multiple of the tolerance; PLACEHOLDER). Point masses live on the design (`Design.options.point_masses`, display units, with `point_masses_updated` who/when) |
| airworthiness_checks.yaml | enabled checks, severity, sections, parameters, `regulatory_refs` (pluggable) |
| components/*.yaml | one per component: dimensions, mass, mounting pattern, connector exit, keep-out |
