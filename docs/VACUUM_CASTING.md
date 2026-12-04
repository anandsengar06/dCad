# Vacuum casting: silicone moulds for prototypes and small batches

Status: **SPEC, not built.** Proposed module `backend/dronecad/vacuumcast/`, rules `config/rules/vacuum_casting.yaml` (VCS-* rules,
**PLACEHOLDER** values), technique TEC-VCS-001, DFM process `vacuum_casting_pu`, API `/api/{uploads|designs}/{id}/vacuum-casting`,
UI: **Vacuum casting** tab on the design page, guide section 35.

> Rule checks, estimates and starting-point geometry only. This is **not** a flow or bubble simulation, **not** a qualified casting
> process, **not** a structural analysis and **not** an airworthiness certification. PU castings are prototypes: their properties
> are not those of injection-moulded or printed production parts. Every number comes from a PLACEHOLDER rule until engineers enter
> their own silicone / resin datasheets and workshop sizes and release `vacuum_casting.yaml`.

## 1. Why and for what

Steel and aluminium tools (docs/MOULDING.md) need a toolmaker, a press or steam chest and months. For **test and prototype parts
(1 - 50 pieces)** a small workshop can make **silicone moulds** around a 3D-printed master and cast polyurethane (PU) resin under
vacuum, with a vacuum chamber, a pump, a scale and the FDM printers DroneCAD already knows (`printers.yaml`: `bambu_h2s`, `bambu_a1`).

DroneCAD should produce everything that workshop needs for each chosen part: a **master pattern** to print, a **mould box** to print
or laser-cut, where to **cut the silicone**, **how much silicone and resin** to mix, and a **casting sheet**, plus checks that say
when the part will not work (too big for the chamber, too thick for the resin, undercuts too deep for the silicone).

Good candidates: plastic fittings, root fittings, covers, hatches, servo trays, small fuselage parts and brackets, i.e. parts the
moulding module routes to injection moulding. Not for bead foam (EPP / EPO / EPS) parts: PU foam casting is out of scope (section 9).

### Workshop process the outputs support

1. Print the master (shrink-scaled part + sprue + vents), sand and prime it.
2. Build the mould box, fix the master to it by its sprue, insert the vent rods.
3. Mix silicone, degas it in the chamber, pour it, cure.
4. **Method A (default): one-piece pour + knife cut** along the marked parting line; remove the master.
   **Method B: two-part pour** with a printed parting board (flat parting lines only): pour half, remove the board, apply release, pour the second half.
5. Close and tape the mould, mix and degas resin, pour under vacuum (or pour, then vacuum), cure, demould, trim sprue and vents.

## 2. What it does per part

| Step | Method (deterministic, mesh based, mm) | Reuses | Rule ids |
|---|---|---|---|
| Which parts | bodies / design parts whose `process_family` is `vacuum_cast` (set through the existing per-body technique selector or `POST .../vacuum-casting/choices`); the tab also offers "Try vacuum casting" for any made part. Purchased / standard parts are listed as not cast. | techniques choices | TEC-VCS-001 |
| Shrink-scaled master | part x (1 + (resin_shrink_pct + silicone_shrink_pct) / 100), isotropic, about the part's box centre | `moulding.export.scaled_copy` | VCS-RES-*, VCS-SIL-* |
| Pour orientation | candidates +/-x, +/-y, +/-z of the part frame. Score in order: fewest air-trap clusters, then smallest box height, then a non-cosmetic top face for the sprue. A person may pick one. | - | VCS-GAT-001 |
| Air traps and vents | surface points that are a local maximum of height along the pour-up axis within `vent_spacing_mm` (mesh-graph neighbourhood), excluding the sprue's face; clustered at `vent_spacing_mm`; one vent per cluster at its highest point, diameter `vent_diameter_mm`, straight up to the box top | `gating._surface_points` | VCS-GAT-001 |
| Sprue | fill `top` (default): funnel at the thickest region of the top-facing non-cosmetic surface. Fill `bottom`: sprue runs down beside the part and gates into the lowest thick region (fewer bubbles, more silicone). Diameter, funnel size and runner clearance from the rule. | `gating.gate_candidates`, `gating._local_thickness` | VCS-GAT-001 |
| Parting line (where to cut) | pull axis and core / cavity halves from the moulding analysis; parting loops in the pour frame. Stepped lines are fine for method A (the knife follows them); method B needs a flat parting line, else `VCS_PARTING_NOT_PLANAR` and method A is used. | `parting.analyse`, `parting.parting_line` | VCS-MLD-001 |
| Cut guide on the master (optional, default on) | a ridge `cut_ridge_height_mm` x `cut_ridge_width_mm` along the parting loops so the cut line shows in the silicone; leaves a witness line on castings (stated in the sheet) | - | VCS-MLD-001 |
| Undercuts | silicone stretches: each undercut region (moulding side-action regions) gets a depth along its free direction; depth <= `max_undercut_depth_mm` for the chosen silicone's Shore A -> OK; above -> WARN with "split the mould here or add a loose silicone insert"; above `max_undercut_depth_mm x hard_limit_factor` -> FAIL | `parting.undercut_fraction`, `parting.side_actions` | VCS-UND-001 |
| Draft | not required (0 deg is normal); large near-vertical walls deeper than `deep_wall_mm` with 0 deg draft -> INFO "demould by peeling, expect wear" | `parting.signed_draft` | VCS-UND-001 |
| Part checks | min wall (FAIL below the resin's `min_wall_mm`), thick sections above the resin's `max_wall_mm` -> WARN exotherm / sink, thin tall features (height / thickness > `max_feature_aspect`) -> WARN tear risk for the silicone, part + mould larger than the chamber -> FAIL with "split the part" (section 5) | `gating._local_thickness` | VCS-PRT-001, VCS-WSP-001 |
| Mould box | axis-aligned in the pour frame. Inner = master + sprue + vents bounding box + `silicone_wall_mm` on the sides and bottom + `top_cover_mm` above. Printed (walls + base, split into pieces that fit the chosen printer, bolt flanges, locating pins) or laser / CNC panels (five DXF panels, finger joints, `panel_thickness_mm`). | printers.yaml, CNC plate DXF writer | VCS-MLD-001 |
| Parting board (method B) | flat plate at the parting plane with the part outline cut out (+ `board_clearance_mm`), `key_count` hemispherical registration keys, fits the box inner size | `parting.projected_outline` | VCS-MLD-001 |
| Quantities | silicone volume = box inner volume - master volume (with sprue, vents, ridge); mass = volume x silicone density x (1 + `mix_loss_pct`); split into A and B by the mix ratio (by weight). Resin per casting = (part + sprue + vents) volume x resin density x (1 + `mix_loss_pct`). Degassing: mixed volume x `degas_expansion_factor` must fit the largest mixing cup -> else split the pour or WARN. | trimesh volumes (watertight only) | VCS-SIL-*, VCS-RES-*, VCS-WSP-001 |
| Chamber fit | box outer size + `chamber_headroom_mm` (silicone rises while degassing) vs `chamber_inner_mm`; FAIL if it does not fit | - | VCS-WSP-001 |
| Moulds needed | ceil(quantity / silicone `castings_per_mould_count`) | - | VCS-SIL-* |
| Time and cost | print time from the master and box volumes at the printer profile's rate (estimate), silicone and resin cost from EUR/kg, labour minutes per mould and per casting; cost per part for the requested quantity, shown next to "print the part directly" (TEC-PRT-001) for comparison | DFM cost model | DFM-PRC-VCS |

Every finding uses the existing finding shape (`check`, `status`, `message`, `rule`, `part_no`, `fix`, `loc`). Nothing is silent: a
skipped step (open mesh, failed boolean) is a WARN with a code, never a guess.

### Hand-checked example (test fixture)

A 60 x 40 x 20 mm solid block, sprue / vents / ridge off, `silicone_wall_mm` = 12, `top_cover_mm` = 12, shrink 0:
box inner = 84 x 64 x 44 mm = 236.5 cm3; master = 48.0 cm3; silicone = 188.5 cm3; at 1.10 g/cm3 = 207.4 g; with 10 % mix loss
= 228.1 g; at A:B = 10:1 by weight -> 207.4 g A + 20.7 g B. Resin at 1.05 g/cm3 and 10 % loss: 48.0 x 1.05 x 1.10 = 55.4 g.

## 3. Geometry and export

Booleans: master = shrink-scaled part + sprue + vents + ridge with the same boolean backend the moulding inserts use
(`moulding.export.inserts`); the result must be watertight and its volume within `volume_check_pct` of the sum of the pieces, else
`VCS_MASTER_BOOLEAN_FAILED` (WARN) and the pieces are exported separately with 2 mm alignment holes (sprue and vents then glue on).
The source upload and design geometry are never changed; every file is derived and listed in the manifest.

`GET .../vacuum-casting/export` (ZIP; for designs also `package/vacuum_casting/` inside the design package):

```
vacuum_casting/
  vacuum_casting_report.md | .json, casting_list.csv, vacuum_casting_manifest.json (sha256 of every file)
  <part_no>/
    master_pattern.stl  (+ master_pattern.3mf plate for the chosen printer, pour orientation, master standing on its sprue funnel)
    master_pieces/      only after VCS_MASTER_BOOLEAN_FAILED
    box/                printed: box_wall_1..4.stl, box_base.stl (split per printer) | laser: box_panels.dxf
    parting_board.stl   method B only
    cut_line.csv        parting loops, 3D points in the pour frame (mm)
    casting_sheet.md    quantities, mix ratios, degas / pot life / cure / demould times, steps, findings, witness-line note
    vcs_part_report.json
```

## 4. Rules: `config/rules/vacuum_casting.yaml` (optional file, PLACEHOLDER)

| Rule | Fields (placeholder values to be replaced from datasheets and the real workshop) |
|---|---|
| VCS-WSP-001 workshop | `chamber_inner_mm` [400, 400, 450], `chamber_headroom_mm` 80, `max_cup_volume_ml` 1000, `master_printers` [bambu_h2s, bambu_a1], `default_box_build` printed \| laser |
| VCS-SIL-PT30, VCS-SIL-PT40 silicones (list) | `id`, `label`, `shore_a` 30 / 40, `density_g_cm3` 1.10, `mix_ratio_a_b_by_weight` [10, 1], `pot_life_min` 20, `demould_h` 16, `linear_shrink_pct` 0.1, `degas_expansion_factor` 4, `castings_per_mould_count` 20, `price_eur_per_kg` 30 |
| VCS-RES-ABS, VCS-RES-PP, VCS-RES-60A resins (list) | `id`, `label` (ABS-like, PP-like, rubber-like 60A), `density_g_cm3` 1.05, `mix_ratio_a_b_by_weight`, `pot_life_min` 4, `demould_min` 60, `linear_shrink_pct` 0.3, `min_wall_mm` 1.0, `max_wall_mm` 8, `price_eur_per_kg` 25, `material` (materials.yaml id) |
| VCS-MLD-001 mould | `silicone_wall_mm` 12, `top_cover_mm` 12, `printed_wall_mm` 3, `panel_thickness_mm` 4, `board_clearance_mm` 0.2, `key_count` 4, `key_diameter_mm` 8, `cut_ridge_height_mm` 0.4, `cut_ridge_width_mm` 0.6, `cut_ridge_default` true, `default_method` cut \| two_part, `volume_check_pct` 1 |
| VCS-GAT-001 sprue / vents | `default_fill` top \| bottom, `sprue_diameter_mm` 8, `funnel_top_diameter_mm` 25, `funnel_height_mm` 20, `runner_clearance_mm` 6, `vent_diameter_mm` 3, `vent_spacing_mm` 15, `mix_loss_pct` 10 |
| VCS-UND-001 undercuts / draft | `max_undercut_depth_mm` by Shore A {30: 4, 40: 3}, `hard_limit_factor` 2, `deep_wall_mm` 40 |
| VCS-PRT-001 part | `max_feature_aspect` 6, part classes allowed [fittings, component, control_surface, tail, fuselage, wing] |
| TEC-VCS-001 (techniques.yaml) | label "Vacuum cast (silicone mould)", `process_family` vacuum_cast, volume 1 - 50 / month, `tooling_required` true (soft tooling), lead time days, `dfm_processes` [vacuum_casting_pu], materials = the PU materials, generates / limitations / pros / cons |
| DFM-PRC-VCS (dfm_processes.yaml) | `id` vacuum_casting_pu, family vacuum_cast, `min_wall_mm` 1.0, `max_wall_mm` 8, `min_draft_deg` 0, `undercut_handling` flexible_mould, `max_envelope_mm` from the chamber, tooling EUR 50 - 400, lead time 0.5 weeks, `min_economic_batch_count` 1 |
| MAT-PU-ABS, MAT-PU-PP, MAT-PU-60A (materials.yaml) | family polymer, density, allowables (placeholder), `processes: [vacuum_cast]` |

Validation: unknown printer / material ids, a resin without a `material`, mix ratios <= 0 and Shore keys missing from
`max_undercut_depth_mm` are rejected with the field / line / rule id, like every other rule file. Missing file -> `VCS_RULES_MISSING`.

## 5. Parts larger than the chamber

A wing shell (600 mm span) does not fit a 400 mm chamber. The check FAILs with the largest dimension that fits and suggests
splitting into segments; it does **not** invent joints. The existing segmenting of printed designs (TEC-PRT-001: segments sized to
the printer, segment joints) is the model: a later step may offer "segments sized to the chamber" for the print method. Until then
the user splits the part in CAD or picks a smaller part.

## 6. API (mirrors the moulding API)

* `GET /api/{uploads|designs}/{id}/vacuum-casting?part=&pour=auto|+x|-x|+y|-y|+z|-z&fill=top|bottom&method=cut|two_part&silicone=&resin=&box=printed|laser&printer=&quantity=&ridge=true|false&format=json|md|csv`
  (query values override the stored choices; `quantity` default 10)
* `GET .../vacuum-casting/viewer?part=` triangles + class per triangle (OK, undercut OK, undercut too deep, thick section) and markers
  for sprue, vents, air-trap points, parting loops and the box outline (parts above 40,000 triangles: tables only)
* `GET .../vacuum-casting/export` ZIP as in section 3
* `POST .../vacuum-casting/choices` `{part_no, pour, fill, method, silicone, resin, box, printer, ridge, note, accepted_by}` append-only with who / when (table `vacuum_casting_choices`)

Errors: `VCS_RULES_MISSING`, `VCS_NOT_READY`, `VCS_NO_MODEL`, `VCS_MESH_NOT_WATERTIGHT` (409: volumes would not be trusted),
`PART_NOT_FOUND` (404), `UNKNOWN_SILICONE`, `UNKNOWN_RESIN`, `UNKNOWN_PRINTER`, `BAD_QUANTITY`, `PART_REQUIRED` (422). Too large,
too thick or too deep undercuts are FAIL **findings**, not errors. Permissions (access.py): GET = `view`, POST choices = `generate_design`, export = `export`.
Audit: `vacuum_casting.choice` on every accepted choice.

## 7. UI

* **Vacuum casting** tab on the design page next to **Moulding**, and a "Vacuum casting" link per uploaded single part on the project page.
* Header: workshop summary (chamber size, printers, silicone / resin picked), PLACEHOLDER chip while the rule file is not released.
* Per part card: pour orientation, fill (top / bottom), method (knife cut / two-part), silicone, resin, box (printed / laser), cut ridge
  on / off, quantity; 3D viewer with the overlay and markers (reuse the moulding viewer component); quantities table (silicone A / B,
  resin A / B per casting and per batch, moulds needed); findings; "Accept these choices" (name required); downloads.
* Techniques page and the per-body technique selector list "Vacuum cast (silicone mould)"; the New design page does not get a new
  generator (vacuum casting is applied to parts of an existing design or upload).
* Guide section 35 "Vacuum casting" in plain language, with a printable checklist that matches `casting_sheet.md`.

## 8. Tests (backend/tests/test_vacuum_casting.py, frontend e2e smoke)

1. Rule file validates; rule counts in tests/test_rules_validation.py; bad ids / ratios rejected with field and rule id.
2. Hand-checked block (section 2): silicone 188.5 cm3 / 228.1 g / A 207.4 g + B 20.7 g, resin 55.4 g, within 0.5 %.
3. Shrink scaling exact on a box (each edge x 1.004 for 0.3 + 0.1 %).
4. Air traps: synthetic plate with two upward bosses -> 2 vents at the boss tops; flat plate -> 0; the chosen pour orientation is deterministic.
5. Undercuts: synthetic part with a 2 mm lip -> OK at Shore 30; 5 mm -> WARN; 9 mm -> FAIL.
6. Exotherm: 20 mm thick block -> WARN; 1.0 mm wall -> OK; 0.6 mm -> FAIL.
7. Chamber: `samples/cad/wing_rough.step` -> FAIL "does not fit the chamber" with the split suggestion; `servo_micro_9g.step` and `strobe_light_led.step` fit.
8. Master boolean: watertight result and volume within `volume_check_pct`; forced failure -> `VCS_MASTER_BOOLEAN_FAILED` WARN + `master_pieces/`.
9. Method B on a stepped parting line -> `VCS_PARTING_NOT_PLANAR`, method A used, no parting board file.
10. Export: every file listed in the manifest with its sha256; the source file hash unchanged.
11. API: errors and codes above; choices append-only with who / when; permissions; trashed design -> `410 ITEM_IN_TRASH`.
12. Desktop self-test is not extended (it must stay fast); the frozen build only needs the module importable.

## 9. Limitations (be explicit)

* No flow, bubble, cure or exotherm simulation; vents are placed geometrically at local high points; real masters may need extra vents.
* FDM masters copy their layer lines into the silicone: sand and prime, or print the master on an SLA printer (not in printers.yaml yet).
* Isotropic shrink; real PU shrink depends on wall thickness and cure temperature.
* At most two mould halves; loose inserts for very deep undercuts are suggested, not designed.
* Mould life (`castings_per_mould_count`) is a placeholder average; aggressive resins and sharp edges wear silicone faster.
* PU castings are prototypes: no allowables are released for them, and DroneCAD's structural rule checks treat them as placeholder materials.
* Not for EPP / EPO / EPS foam parts (bead foam needs steam-chest tooling); PU foam casting would be a separate, later method.
* Parts larger than the chamber are not split automatically (section 5).

## 10. Decisions the customer must make

1. Real vacuum chamber inner size, mixing cup size and which printers make masters (FDM now; SLA later for cosmetic parts).
2. Silicone and resin products actually bought: datasheet mix ratio, density, pot life, demould time, shrink, Shore hardness, price.
3. Default method (knife cut vs two-part pour) and whether the cut-guide ridge's witness line on castings is acceptable.
4. Printed or laser-cut mould boxes (laser needs the CNC / laser workflow and sheet stock).
5. Which parts are vacuum-cast prototypes, and how many castings each test campaign needs.

## 11. Build order (work packages)

| WP | Content | Done when |
|---|---|---|
| WP-V1 | `vacuum_casting.yaml`, schema, models, cross-file checks; TEC-VCS-001, DFM-PRC-VCS, MAT-PU-* entries; rule counts | tests 1 pass; rules validate; Techniques page lists the technique |
| WP-V2 | analysis core: shrink, pour orientation, air traps / vents, sprue, undercut depth, part checks, volumes, chamber fit, report JSON / MD, GET API | tests 2 - 7 pass |
| WP-V3 | geometry: master boolean, ridge, box (printed split / DXF panels), parting board; export ZIP and design-package hook; manifest | tests 8 - 10 pass |
| WP-V4 | UI tab, viewer overlay, choices table + POST, permissions, audit, guide section 35, casting sheet | test 11 + e2e smoke pass |
| WP-V5 | docs: BUILD_PLAN row, DATA_MODEL (`vacuum_casting_choices`), TECHNIQUES catalogue row, USER_GUIDE regenerated | docs reviewed |
