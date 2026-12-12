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
| **Upload.confirm.bodies[i]** (assembly) | JSON, no migration: `include`, plus `deleted` (default false), `deleted_by`, `deleted_at`, `deleted_reason`, `prev_include` for a soft-deleted body (restore = back to `prev_include`; records without these keys read as not deleted). Before confirmation the same state is `Upload.ingest.body_flags`. Skip = `include` false; delete never touches the file or the stored meshes. `docs/ASSEMBLY_SKIP.md` |
| **GeometryChange** | upload_id, kind (heal/reorient/rescale/…), tolerance_mm, volume_delta_pct, detail; anything beyond tolerance requires user confirmation |
| **UploadOrientation** | id, upload_id, kind (set/reset), matrix (3x3 integers, det +1), steps (`X+90`, ...), saved_by, saved_at, note; append-only, newest row is current; applied after the proposed axis permutation: published = S @ (A @ p + t). `upload.confirm.orientation_applied` records what a publish used. See [ORIENTATION.md](ORIENTATION.md) |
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
| components/*.yaml | one per component: dimensions, mass, mounting pattern, connector exit, keep-out. Optional change-request fields (older files stay valid): `battery` (cell format, chemistry, series / parallel count, nominal voltage, capacity mAh, max continuous A, swell group, datasheet ref), `payload` (class, `interface_id` of payload_interfaces.yaml, mass min / max g bracketing `mass_g`, CG offset range, protocol tag as metadata), `connectors` list (`id` of connectors.yaml, role power / data, mate clearance); `component_type` also accepts `payload`. A number there is a sourced figure or the string PLACEHOLDER |
| connectors.yaml (optional) | CON-* connector catalogue (13 seed entries: XT60, XT90-S, AS150, QS8-S, EC5, Powerpole PP45 / SB50, generic pogo block, Micro-Fit 3.0, Mini-Fit Jr., Deutsch DT, JST GH, M12 X-coded): family, use (battery_power / payload_power / payload_data / payload_power_data), current / peak current A, voltage V, contact resistance mOhm, housing and panel cut-out mm (PLACEHOLDER or null = footprint missing -> `CONNECTOR_FOOTPRINT_MISSING`), mass, mating cycles, locking, blind mate (+ float), anti-spark, IP, source URL / kind, `verified` (false everywhere until an engineer checked the datasheet; one WARNING per unverified connector), notes. Without it: `CONNECTORS_RULES_MISSING` (409) |
| bay_generator.yaml (optional) | BGN-* (12 rules): shell walls / floor / ribs, tray rails and clearances, position latch (reuses JNT-SNP-001), connector window margins, cable channel, mounting flange, retention hardware, canopy frame, fit-check parts, part-number codes, flags BGN-FLG-001/002 (always WARN). All PLACEHOLDER. Without it: `BAY_GENERATOR_RULES_MISSING` |
| payload_bays.yaml (optional) | PBY-* (15 rules): clearances per face group, EPP pocket clearance (`needs_trial_part`) and print pocket clearance, swell by cell format, retention choices (default latch), vent opening, connector access zone, harness slack / bend radius / wire mass per metre, tray travel and detent, hatch, antenna zones, six always-emitted checklist flags PBY-FLG-001..006 (never PASS). `ui_defaults` (UAV class 5-35 kg, payload 0.2-5 kg, batteries swappable) are editable form defaults and are NOT rules. Without it: `PAYLOAD_BAYS_RULES_MISSING` |
| harness.yaml (optional) | HAR-* (13 rules): wire class table (generic classes, placeholder), current margin and default conductor counts, voltage-drop limits, routed-length allowances, connector rating margin, pinout policy, BOM policy, six always-emitted checklist flags HAR-FLG-001..006 (never PASS). Without it: `HARNESS_RULES_MISSING` |
| keepout.yaml (optional) | KOZ-* (9 rules): antenna kinds, keep-out distance per antenna kind and source kind, source classification (carbon by material id, metal by family, battery by component type, name keywords only propose), overlap tolerance and status, antenna separation, four always-emitted flags KOZ-FLG-001..004 (never PASS). Geometry only, no RF analysis. Without it: `KEEPOUT_RULES_MISSING` |
| payload_interfaces.yaml (optional) | PIF-DEF-001 mounting pattern kinds (each with `enabled`), PIF-IFC-nnn interface definitions (mounting pattern, connector slots referencing CON-* ids, envelope, mass min / max, CG offset range, protocol / bus tags as metadata only), PIF-SWP-001 swap policy, PIF-BAL-001 ballast, PIF-CMP-001 compatibility. Without it: `PAYLOAD_INTERFACES_RULES_MISSING` |
| changereq.yaml (optional) | CHG-REC-001 change-request record fields and statuses, CHG-TOL-001 comparison tolerances, CHG-DOC-001 document dependency map (stale when an input changed), CHG-REL-001 open-change-request release blocker (off by default), CHG-CAR-001 carry-over (offered per part, a person confirms), CHG-TLG-001 tooling delta (no EUR values by default). Optional `revision_match` (CHG-REM-001, PLACEHOLDER): body matching between revisions by name and fingerprint (volume / area tolerance %, extent mm and %, centroid mm, unit size-ratio factor), the answers that carry over and the source policy; without it the revision-match API answers `REMEMBER_RULES_MISSING` (409). Table `revision_links` stores each confirmed carry-over (new upload, source upload, revisions, match hash, rule id and version, counts, who and when); see docs/REMEMBER_DECISIONS.md. Without it: `CHANGEREQ_RULES_MISSING` |
| canopy.yaml (optional) | CNP-* (17 rules): opening sizing, rim and ledge, canopy part, six latch types (magnet_pin, quarter_turn, cam, hook, screws, snap), hinge (selectable sides), seal, integration, five always-WARN flags. Every latch type, opening style (hinged / removable) and sealing option (none / drip_lip / gasket_groove) has an `enabled` flag; an all-disabled list is rejected. Without it: `CANOPY_RULES_MISSING` |
| sourcing.yaml (optional) | SRC-DIR-001 directory policy (default status, max records per item, currency required with a price), SRC-NSP-001 no supplier, SRC-SGL-001 single source, SRC-LTM-001 lead time over `lead_time_warn_days`, SRC-APR-001 supplier not approved, SRC-MOQ-001 MOQ above the monthly need, SRC-PRC-001 purchased cost from recorded prices only. Holds thresholds, never supplier data. Without it: `SOURCING_RULES_MISSING` |
| monthly_quantity.yaml (optional) | QTY-INP-001 accepted range of the stated monthly quantity, QTY-BND-001..005 quantity bands naming one techniques.yaml technique per part class, QTY-CMP-001 composite variant (variants.yaml) for lifting surfaces up to a limit. All PLACEHOLDER. Project column `projects.monthly_quantity` (JSON, NULL = not set); follows / override recorded in `technique_choices.data.quantity`; see docs/MONTHLY_QUANTITY.md. Without it: `QUANTITY_RULES_MISSING` |
| winglets.yaml (optional) | Wingtip / winglet types and how they are made: WGL-SEL-001, WGL-GEO-001, WGL-RNG-001, built-in WGL-PLN-001 / WGL-BLD-001 / WGL-RKD-001, owner types WGL-OWN-nnn (written by the Winglet types page, each with source / added_by / added_at / change_id), WGL-MFG-001, WGL-STP-001. All PLACEHOLDER. A design's tip is `designs.options.wingtip` ({type_id, label, rule_id, rule_version} or, for an uploaded STEP, {type_id: step, step_id, step_sha256, step_name, frame, check}); the generated result is `designs.summary.wingtip`. Uploaded winglet STEP files (moved into the wing frame) live in `state_dir/winglet_steps/<step_id>.step`; tip previews are cached in `state_dir/winglet_previews/`. See docs/WINGLETS.md. Without it: `WINGLET_RULES_MISSING` |
| fitcheck.yaml (optional) | FIT-PRT-001 interface-region print profile, FIT-GAU-001 gauges, FIT-TIM-001 print-time rate (optional; absent = no estimate), FIT-REC-001 record items / statuses / waiver, FIT-LNK-001 link to the EPP step. Without it: `FITCHECK_RULES_MISSING` |
| material_import.yaml (optional) | MAT-IMP-003 import limits (max rows, max characters, minimum source-note length), MAT-IMP-004 release policy (release note required + minimum length, `releaser_may_be_importer`), MAT-IMP-001 unreleased-use finding severity, MAT-IMP-002 no-process-rule finding severity, MAT-IMP-005 placeholder material id (`epo_30`) and severity. Optional `auto_assign` (MAT-AUTO-001 ordered role / process-family -> library family + process-tag mapping with preference list) and `auto_unmatched` (MAT-AUTO-002 ambiguity policy, apply limit); without them the auto-assign API answers `MATERIAL_AUTO_RULES_MISSING` (409). `body_material_assignments` also carries `basis` (manual | auto) and `basis_rule_id`; `material_auto_runs` keeps each confirmed auto-assign for undo. Imported materials live in the `material_proposals` table (never in materials.yaml); per-body choices in `body_material_assignments` (one row per assembly upload and body). Without the file: `MATERIAL_IMPORT_RULES_MISSING` (409). See docs/MATERIALS.md |

All six change-request files are PLACEHOLDER, optional (an older rule-set snapshot without them still loads, with a warning) and part of the rule-set hash. Cross-file checks: connector ids exist and their `use` matches the role, `blind_mate_required` needs a blind-mate connector, `interface_id` exists, fastener / joint / role / printer / material ids exist. Access helpers `rules/cr_common.py` (`require_*`, `connector_footprint`) raise the coded errors. New unit suffixes: `_a`, `_v`, `_mohm`, `_mah`, `_g_per_m`, `_cm3_per_h`, `_g_per_h`.

## Supplier directory (docs/SOURCING.md)

Two tables, created with the other tables by `create_all` (new tables: no ALTER statements needed). One database = one workspace.

| Table | Columns |
|---|---|
| `sourcing_suppliers` | id, name, name_key (lower case, unique), contact_note, created_by / created_at, updated_by / updated_at |
| `sourcing_records` | id, item_key, supplier_id -> sourcing_suppliers, supplier_pn, unit_price (nullable), currency (3-letter text code, nullable, never converted), lead_time_days (nullable), moq (nullable), preferred, status (approved / pending / blocked), position (1 = first choice; the alternates), note, created_by / created_at, updated_by / updated_at |
| `payload_interfaces_user` | id, project_id -> projects (unique: one definition per project), definition (JSON: the user's own payload interface: mounting pattern kind, mount position mm, payload CG offset mm, connector slots referencing CON-* ids, aircraft connector slots, payload mass range kg (default 0.2-5, editable), UAV class kg (default 5-35, editable), keep-out and bay envelopes, protocol / bus tags (metadata only), replace / battery point-mass names, tray limit, ballast arm), revision, updated_by / updated_at. See docs/PAYLOAD_SWAP.md |
| `payload_options` | id, project_id -> projects, name (unique per project), position, data (JSON: mass_kg, cg_offset_mm or null = interface, envelope_mm or null, current_a or null), updated_by / updated_at. Named payload options of the interface (e.g. EO camera 0.3 kg, LiDAR 1.8 kg, parachute 4.5 kg). Swap-check results are not stored: they are computed on request and carry an input hash |
| `change_requests` | id, project_id, base_design_id -> designs, new_design_id -> designs (nullable), title, reason, requested_by, requested_at, status (open / in_review / accepted / rejected / closed; the list is `CHG-REC-001`), patch (JSON, free description of the requested change), comparison_sha (nullable) |
| `change_request_events` | id, change_request_id, at, actor, kind (created, edited, status, new_version, compared, carry_over), from_status, to_status, detail (JSON). Append-only: database triggers refuse UPDATE and DELETE (docs/CHANGE_REQUESTS.md) |
| `bay_sets` | id, design_id -> designs, project_id, label, created_by / created_at, input_hash (sha256 of the normalised request, bay-check context and rule set), ruleset_id, request (JSON), data (JSON: summary, findings, flags, BOM, plates, fit-check checklist, CG, part hashes). The files are under `<state_dir>/baygen/<id>/` (docs/BAY_GENERATOR.md) |
| `bay_fit_events` | id, set_id -> bay_sets, at, actor, actor_role, kind (print, result, waiver), item, status (PASS / FAIL / waived), measured_value, unit, note, attachment_id, detail (JSON: printer, material, part hashes for a print). Append-only: database triggers refuse UPDATE and DELETE; the latest event per item decides its state |
| `bay_fit_attachments` | id, set_id, at, actor, filename, content_type, size_bytes, sha256. Append-only (triggers); file `<state_dir>/baygen/<set>/attachments/<id>_<filename>` |
| `projects`, `uploads`, `designs` (added columns) | `deleted_at` (nullable timestamp), `deleted_by`, `deleted_reason`, `trash_batch` (indexed). NULL = live. Soft delete: a trashed row stays in the database and is hidden from every ORM query (`db.HIDE_TRASHED` loader criteria); parts, design parts, change requests of a trashed version and variant sets of a trashed upload are hidden with it. One `trash_batch` id (`<kind>-<id>-<utc stamp>`) ties a project, its sub-projects, uploads and designs to the single action, so they restore together. Added to existing databases by an idempotent `ALTER TABLE ADD COLUMN` at start-up (`db._migrate_soft_delete`, SQLite and PostgreSQL); existing rows get NULL. Deleting forever removes the rows (children first) and the files, and leaves a `trash.purged` tombstone in `audit_log` (docs/TRASH.md) |

`item_key` is `component:<CMP rule id>`, `connector:<CON rule id>`, `fastener:<fastener id>`, `material:<material id>` or `free:<text>`. No supplier, part number, price or lead time ships with the app.

## Harness and keep-out inputs (docs/HARNESS.md, docs/KEEPOUT.md)

No table. Per design version, inside `designs.options` (JSON, like the point masses): `harness` (nodes, channels, links, pinouts), `keepout` (antennas, sources, point_mass_kinds, antenna_kinds), with `harness_updated` / `keepout_updated` (who, when) and `harness_log` / `keepout_log`. Copied to a new version. Reports are computed on the fly; the package and the release record carry the results.

Fix-it (docs/FIX_IT.md): `designs.options.supports_accepted` (list of part numbers whose printing supports were accepted; read by the print checks) and, on a corrected copy, `designs.options.corrected_copy` `{of_design_id, of_number, fix_ids, fixes[{fix_id, rule_id, changes}], basis, note, by, at, before}` plus `previous_design_id`. The ballast fix adds a point mass named "Ballast (suggested)" to `point_masses`. Audit action `design.corrected_copy`.

## Bay check cache (docs/BAY_CHECK.md)

No database table. Results are cached in memory and as `<state_dir>/bay_cache/<sha256>.json`, keyed by the hash of the normalised request, the ruleset id and a fingerprint of the design or assembly context. Nothing in a design or upload is changed by a check.

## Mounts and recovery (docs/MOUNTS.md, docs/RECOVERY.md)

No database table. `Design.options['mounts']` and `Design.options['recovery']` (JSON, per design version) hold `{request, applied: {input_hash, mass_points, bom, keepouts, overall, counts, ...}, updated: {by, at}, log: [...]}`; `applied.mass_points` ([{name, mass_g, pos_mm, source, rule_id}], aircraft frame, mm / g) reach the balance and the bay check through `balance_service.derived_point_masses` and are never mixed into the user's own `options['point_masses']`. Both blocks are copied to new versions with the other options and are locked with the design (FROZEN_EDITS, permission `edit_point_masses`). Check results are cached in memory and as `<state_dir>/mounts_cache/<sha256>.json` / `recovery_cache/` keyed by request, rule set, obstacles and mass / CG basis. Rule files: `config/rules/mounts.yaml` (MNT-*, 18 rules), `config/rules/recovery.yaml` (RCV-*, 10 rules), both optional (`MOUNTS_RULES_MISSING`, `RECOVERY_RULES_MISSING`, HTTP 409) and PLACEHOLDER.
## Remaining-scope rules (docs/REMAINING_SCOPE.md)

No database table. `config/rules/remaining.yaml` (optional, PLACEHOLDER) holds linkage limits (RMN-LNK-001), living-hinge strain allowables per material and process (RMN-LHG-001), the fuselage quick-release pin rule (RMN-FQR-001), mesh-guard thresholds (RMN-MSH-001) and snapshot parity policy (RMN-SNP-001). The mesh guard result is stored in `Upload.ingest["mesh_guard"]` (JSON, no new column). Fuselage pins appear as `fastener` parts / `summary.quick_release` in the design.

## Demo project (docs/DEMO_PROJECT.md)

Two nullable columns on `projects` (added by the idempotent `_migrate`): `demo_key` (VARCHAR 40, indexed; `mini-uav-v1` for the demo, NULL for every real project) and `demo_state` (JSON `{ids, complete, ruleset_id, built_at}`: the ids of everything the build created, so a failed build resumes). No API field writes them. No other table.
