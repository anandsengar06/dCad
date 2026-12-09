# Product variants from one source design

Status: built (backend `backend/dronecad/variants/`, rules `config/rules/variants.yaml`, UI "Variants" panel on the project page and
`/variant-sets/{id}`), tests `backend/tests/test_variants.py`. All rule values are **PLACEHOLDER**.

**What this is:** one confirmed source (a wing / tail / fuselage upload, or a confirmed multi-body assembly) turned into a named
*variant set* - e.g. `foam_plastic` (EPP/EPO foam + injection-moulded fittings), `composite`, `print_prototype` - so the volume
product (thousands of foam / injection-moulded units per month) and the low-volume composite units come from ONE design and stay
interchangeable.

**What this is not:** a structural analysis, a stiffness or strength equivalence between variants, or an airworthiness
certification. Interface checks compare positions and sizes; mass, CG and cost are rule-based estimates.

## 1. How a variant set is made

| Source | What happens per variant | Geometry |
|---|---|---|
| Single wing / tail upload (STEP, confirmed) | A normal design version is generated with the EXISTING generator of the variant's `design_method` (`print`, `composite`, `foam_plastic`). | Each generator builds its own parts from the same confirmed upload. |
| Fuselage upload | Only `print`-method variants are available (the composite / foam generators build lifting surfaces); others answer `VARIANT_METHOD_UNSUPPORTED`. | as above |
| Confirmed multi-body assembly | No CAD is generated. Each body's confirmed role is mapped to the variant's process family, material and DFM process (`role_map`); mass is re-estimated with that material (or a `thickness_override_mm` wall estimate). | Unchanged - every variant uses the same bodies. |

The source upload is never modified (its sha256 is recorded on the set). Every variant design is an ordinary design version with
`options.variant = {set_id, variant_id, part_suffix, rule_id}`; versions made later through the normal endpoints (components,
control surfaces, release new-version) inherit the tag, so the **current version of a variant is the newest design carrying it**.

### Shared inputs
`components`, `control_surfaces`, `quick_release`, `default_retention`, `point_masses` (rule `VAR-SYNC-001 shared_inputs`) are
copied to every variant from a named base design (`base_design_id`) or given explicitly (`shared_inputs`). The planform is shared by
construction (same confirmed upload). Notes: `quick_release` is built by the print generator only; composite / foam variants store it
but do not build quick-release pins (the mounting-hole check then reports "not modelled"). Snap-fit hatch retention is refused for
composite / foam variants up front (`SNAP_FIT_PRINT_ONLY`), as the generators do.

### Propagate or diverge
* `POST /api/variant-sets/{id}/propagate` with `source_variant` (copy that variant's current shared inputs; default: every field that
  differs from the set) or `changes` ({field: value}). Every other variant gets a **new design version** with the new values (point
  masses alone are stored on the current version, as `PUT /api/designs/{id}/point-masses` does - no geometry change). Frozen
  versions (approved / released, or in review for point masses) and diverged variants are **skipped with the reason** - nothing is
  silently changed.
* `POST /api/variant-sets/{id}/variants/{vid}/diverge` `{diverged, fields, reason, updated_by}` keeps a variant's own values (for some
  or all shared inputs); a reason is required and recorded. `diverged: false` rejoins (then propagate to bring it back in line).
* The **propagation record** (append-only on the set, also in the package) lists every create / propagate / diverge / rejoin with who,
  when, which fields, the sha256 of the values, and per variant the action (`new_version -> design N`, `point_masses`, `unchanged`,
  `skip_diverged`, `skip_frozen`). The HTTP audit trail records the same requests.
* Drift: if a variant was edited through the normal design endpoints and now differs from the set, the comparison reports
  `variant.sync` with `VAR-SYNC-001` severity (WARN) until it is propagated or explicitly diverged.

## 2. Comparison (`GET /api/variant-sets/{id}?volume_per_month=&dfm=true|false&format=json|md|csv`)
Per variant: design version and status, mass (complete aircraft as modelled: port panel mirrored + point masses), CG and CG % MAC
(balance module, BAL-CG-001), part count (distinct and per aircraft), process families (mapped through the variant's `process_map`),
DFM unit-cost and tooling range at the volume (DFM module; each part costed with the variant's preferred DFM process where feasible),
checks PASS/WARN/FAIL (design + balance: the design findings plus the balance (CG) findings as the release gate evaluates them,
`balance_service.check_counts`; `balance` = checked | not_checked with `balance_code`; matrix CSV column `balance_check`) and the balance suggestion.

* **Deltas** against the reference variant (`VAR-CMP-001 reference_variant`, overridable per set): mass g and %, CG x mm, CG % MAC,
  unit cost %, part count; each flagged `warn` beyond `mass_delta_warn_pct` / `cg_delta_warn_pct_mac` / `cost_delta_warn_pct`.
* **Interface identity** (VAR-IFC-001..005), each variant vs the reference, from what the designs recorded:

  | Rule | Interface | Compared | Missing in a variant |
  |---|---|---|---|
  | VAR-IFC-001 | wing root joint | root station y and the X/Z envelope of the made parts at the root | WARN (not modelled) |
  | VAR-IFC-002 | spar | spar axis x/z at the two common span stations, tube outer diameter | WARN (not modelled) |
  | VAR-IFC-003 | servo / component pockets | same component id, span station, chord position, rotation per label | FAIL (mismatch) |
  | VAR-IFC-004 | hinge lines | span range and hinge-line chord positions per control surface | FAIL (mismatch) |
  | VAR-IFC-005 | mounting holes | features of `feature_kinds` (screw, insert, bolt, pin, quick-release holes): position and diameter | WARN (not modelled) |

  Tolerances and severities are in the rule. Assembly sets report every interface PASS "identical by construction".
* **Shared hardware** (VAR-HW-001 spar tube spec within `dimension_tolerance_mm`, VAR-HW-002 the same servo component ids).
* **One battery position** (VAR-BAL-001): with the battery (point mass named like `battery_point_mass_name`, else the heaviest) moved
  alone, each variant's CG stays inside the envelope shrunk by the warn margin for battery x in
  `[x_b0 + (x_lo - x_cg) M/m, x_b0 + (x_hi - x_cg) M/m]`. The intersection over all variants is where one battery position balances
  every variant (recommended: the point of it nearest today's position). When it is empty the gap is compared with
  `max_battery_position_spread_mm` (within: an adjustable tray covers it; beyond: `severity_on_spread`, balance per variant with the
  balance module's ballast suggestion, shown per variant). Suggestion only - nothing is moved.
* **Combined BOM** with quantity per variant and a "used in variants" column; common and variant-specific part lists.

## 3. Variant part numbers (stable)
* A part **identical in two or more variants** keeps its design part number (e.g. `WNG-001-SPAR`).
* Every other part gets the variant's suffix from `variants.yaml`: `<part_no>-<part_suffix>`, e.g. `WNG-001-F01-VF` (foam),
  `WNG-001-SKU-VC` (composite), `WNG-001-S01-VP` (printed prototype). Suffix pattern `V[A-Z0-9]{1,3}`, unique per variant (checked).
* Identical = same design part number, kind, material, process and standard flag; purchased / standard parts also the same name (it
  carries the size, e.g. "Spar tube 10 x 1 x 790 mm"); made parts also the same volume within `common_part_volume_tolerance_pct` and
  centroid within `common_part_position_tolerance_mm`.
* Numbers never come from database ids, so the same set composition always gives the same numbers. Adding or removing a variant
  can turn a variant-specific part into a common one (or back); freeze the set composition before release.
* The design's own part numbers are unchanged (designs, packages, viewer); the variant number is used in the combined BOM, the
  variant matrix and the package.

## 4. Documents and package
`GET /api/variant-sets/{id}/package` (DRAFT zip): `variant_matrix.md` (variants, deltas, battery position, interface / hardware
findings with rule ids, combined BOM, common / specific parts, propagation record), `variant_matrix.csv` (one row per variant),
`combined_bom.csv` (variant part no, quantity / mass / process family per variant, used in variants), `variant_findings.csv`,
`propagation_record.json`, `comparison.json`, `README.txt`. `GET /api/variant-sets/{id}/bom.csv` gives the combined BOM alone.

## 5. API summary and permissions
| Method / path | Permission |
|---|---|
| `GET /api/uploads/{id}/variant-options` - variants available for this upload | view |
| `POST /api/uploads/{id}/variants` `{variants, created_by, name?, reference_variant?, base_design_id? | shared_inputs?}` | generate_design |
| `GET /api/uploads/{id}/variant-sets`, `GET /api/projects/{id}/variant-sets` | view |
| `GET /api/variant-sets/{id}` (json / md / csv) | view |
| `GET /api/variant-sets/{id}/package`, `/bom.csv` | export |
| `POST /api/variant-sets/{id}/propagate`, `POST /api/variant-sets/{id}/variants/{vid}/diverge` | generate_design |

Errors are `CODE: message hint` (422 for bad input, 409 for an unconfirmed upload or missing rules, 404 for unknown sets / variants),
e.g. `VARIANT_UNKNOWN`, `VARIANT_METHOD_UNSUPPORTED`, `VARIANT_BASE_FOREIGN`, `SNAP_FIT_PRINT_ONLY`, `VARIANT_BAD_INPUT`,
`NOTHING_TO_PROPAGATE`, `DIVERGE_REASON_REQUIRED`, `VARIANT_RULES_MISSING`. Nothing is half-created on an error.

## 6. Rules (`config/rules/variants.yaml`, optional file, PLACEHOLDER)
`variants` (VAR-DEF-FOAM / -COMP / -PRINT: id, display name, part suffix, design method, print `design_options`, `role_map`,
`process_map`), `interfaces` (VAR-IFC-001..005), `shared_hardware` (VAR-HW-001/002), `comparison` (VAR-CMP-001), `balance`
(VAR-BAL-001), `propagation` (VAR-SYNC-001). Cross-file checks: materials exist, DFM processes exist (and list the material: WARNING
otherwise), unique variant ids / suffixes / interfaces, the reference variant exists, print options name a configured printer /
material, `design_options` only on print variants. Without the file the variant endpoints answer `VARIANT_RULES_MISSING`.

## 7. Limitations (honest)
* Skin / rib / spar thickness per variant come from `structure.yaml` (rules per build method); variants.yaml does not override the
  generators' structure values. `thickness_override_mm` applies only to the MASS ESTIMATE of assembly bodies; it changes no geometry.
* The foam_plastic generator builds foam cores, glass skins, plywood ribs and printed hinge fittings; "injection-moulded fittings"
  is how the variant's `process_map` costs the printed fittings (DFM process `injection_moulding`), not a separate mould design.
* Composite / foam generators build one wing panel without a wing-fuselage joint, so root-joint screws / inserts exist only in print
  designs with a fuselage (mounting holes then report "not modelled" for the others).
* Root-joint identity is an envelope / station comparison of the made parts at the root, not a surface-to-surface fit check.
* Assembly sets: no MAC reference, so CG is in mm only and the battery-position check is not run; DFM costs reuse the upload's
  measured body geometry with the variant material.
* DFM costs are placeholder estimates (see docs/MASS_PRODUCTION.md); the first costed comparison measures every part mesh (cached).
* Part-number commonality depends on the set composition (section 3).

## 8. Decisions the customer must make
1. Real values for every VAR-* rule: tolerances per interface, which mismatches are FAIL vs WARN, delta thresholds, the battery tray
   travel, and the reference variant.
2. The variant line-up and suffixes (e.g. EPP vs EPO wings, which fuselage parts are injection-moulded, whether print is a released
   variant or prototype only) and the role -> process / material map for assemblies.
3. Whether composite variants may use different spar tubes / servos (then mark them diverged with a reason, and stock two items).
4. One spar rule for every method (identical sleeve in the fuselage) or method-specific spars.
5. Part-number policy: keep "identical in >= 2 variants = common" or require identity in ALL variants; freeze set composition at release.
6. Whether a structural / stiffness equivalence check between variants is required (not built: rule checks only).
