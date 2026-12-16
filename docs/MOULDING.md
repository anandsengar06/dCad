# Mould-ready geometry and moulding checks

Status: built (rule checks and estimates). Module `backend/dronecad/moulding/`, rules `config/rules/moulding.yaml` (MLD-* rules,
**PLACEHOLDER** values), API `/api/{uploads|designs}/{id}/moulding`, UI: **Moulding** tab on the design page and the
`/uploads/{id}/moulding` page (link "Moulding" on the project page).

> Rule checks and estimates only. This is **not** a mould-flow simulation, **not** a tool design or toolmaker approval, **not** a
> structural analysis and **not** an airworthiness certification. Every number comes from a PLACEHOLDER rule until engineers
> release `moulding.yaml`.

## What it does per moulded part

| Step | Method (deterministic, mesh based, mm) | Rule ids |
|---|---|---|
| Which parts | assembly `process_family` tag (injection_moulded / foam_moulded / composite); else material family (polymer -> injection, foam -> foam, composite -> composite); purchased / standard / plate-cut parts are listed as "not moulded". A stored or query `process` overrides. | - |
| Pull direction | DFM pull-axis logic (`dfm.geometry.analyse`): least undercut area, then least low-draft area; z, y, x on ties. A person may pick x / y / z. | - |
| Core / cavity halves | faces facing +D / -D belong to that half; side walls (within `side_face_tolerance_deg`) go with their neighbours when those are all in one half (rib walls with the rib), else to the non-ejection half. Ejection (core) side: the half holding more recessed surface (inside the convex hull by > 1 % of the part size); tie -> -D; or chosen by a person. | MLD-PL-001 |
| Parting line | edges between the halves, grouped into loops; length, level, flat or stepped; inner loops in projection = shut-offs (through holes when at the outer loop's level, else internal parting loops). Shut-off walls below `shutoff_min_draft_deg` -> WARN. | MLD-PL-001 |
| Undercuts | visibility along +/-D (DFM method, samples pulled 10 % into each triangle); each connected undercut region gets a proposed side action: the in-plane direction with the most free space; `slide` if >= 50 % free, else `lifter`. | MLD-PL-001 |
| Draft | signed draft per triangle = asin(h n.D); required = polished value, or the textured value on the cosmetic side when finish = textured; deficient regions listed with area, location, side. | MLD-DFT-INJ / FOAM / COMP |
| Derived draft correction (optional) | planar side walls tilted about their parting-side edge to the rule draft; vertices moved to the nearest point on all their (new or unchanged) planes; refused with a code on: open mesh, curved (tessellated) faces, partly deficient faces, > `max_correction_deg`, vertices whose planes do not meet, flipped faces, draft not reached, new undercut. Before / after volume, max vertex move and the faces changed are recorded; the source is never changed. | MLD-DCR-001 |
| Gates and flow (injection) | N = smallest gate count with every gate's flow length / nominal wall <= the material's `max_flow_length_ratio`. N = 1: thickest wall near the centroid on the gate side; N > 1: centres of N equal segments of the long axis (valve gates). Flow length = straight-line distance to the farthest point a gate fills (a lower bound). Weld lines half-way between neighbouring gates and behind each through hole. | MLD-INJ-001, MLD-MAT-* |
| Clamp, shot, press | clamp [N] = projected area [mm2] x cavity pressure [MPa] x cavities x safety factor (tonnes = N / 9806.65); shot = cavities x part mass x (1 + runner allowance); smallest press with enough clamp, shot (x max usage), tie-bar clearance and mould height. | MLD-INJ-001, MLD-PRS-* |
| Bead foam (EPP / EPO / EPS) | min wall = bead layers x bead diameter (FAIL below, WARN for local thin spots); sections above `max_thickness_mm` -> fusion / cooling WARN; wall variation ratio; fill guns on a grid over the projected area, entering from the cavity half; steam-chest orientation hints. | MLD-FOAM-001 |
| Shrinkage | mould cavity = part x (1 + shrink_pct / 100), isotropic, about the part's box centre; key dimensions before / after; shrink-scaled copy used only for tooling export (derived). | MLD-MAT-* |
| Warpage | length / nominal wall against the DFM process `max_length_to_wall_ratio` (reused from the production plan). | DFM-PRC-* |
| Ejection | pins on flat faces of the core half facing the core steel (within `max_face_tilt_deg`), never on the cosmetic side; centred grid + one point per pad; minimum spacing; largest diameter giving >= `min_pins_count`. | MLD-EJ-INJ / FOAM |
| Tool | cycle from the DFM cycle model; cavities = smallest option meeting the monthly demand with one tool that still fits a press / the steam chest; tools for rate; mould L x W x H from the cavity grid + spacing + margins + stack; mass = volume x density x solid fraction; SPI class from cycles per tool over the DFM amortisation period; tooling EUR = DFM tooling range + side-action adders. | MLD-INJ/FOAM/COMP, MLD-SPI-*, DFM-PRC-*, DFM-PLANT-001 |
| Tooling list | one mould per distinct part; identical parts share it; mirror pairs share a family mould (one left + one right per set) where `family_mould_allowed`. A generated design stores one panel only; its left/right (handed, WI-HAND-001) moulded parts get a family mould too, with the port part listed as `<part>-P`, so one shot makes both and the press time per aircraft halves. | as above |

## Export

`GET .../moulding/export` (ZIP; for designs also `package/moulding/` inside the design package, with manifest hashes):
per part `part_source.stl` (unchanged copy), `cavity_shape_shrink_scaled.stl` (derived), `core_insert` / `cavity_insert`
(STL, plus STEP when each insert has <= `max_step_triangles_count` triangles) built from the shrink-scaled part for a **flat**
parting line (block = part box + `insert_margin_mm`, cut at the parting plane, minus the part; volumes are exactly block - part),
`derived_draft_corrected.stl` + `draft_correction_change.json` only when a person accepted the correction, `tooling_brief.md`
(pull, parting line, undercuts, shut-offs, draft, gates, ejectors, shrink, tool, **cooling: placeholder**), `moulding_part_report.json`;
plus `moulding_report.md`, `tooling_list.csv`, `moulding_report.json` and `moulding_manifest.json` (sha256 of every file).
A stepped parting line gives `core_half_SURFACE.stl` / `cavity_half_SURFACE.stl` only (MOULD_PARTING_NOT_PLANAR, written in the brief).

## API

* `GET /api/{uploads|designs}/{id}/moulding?part=&pull=auto|x|y|z&eject=auto|+|-&finish=polished|textured&process=&material=&draft_fix=&volume_per_month=&format=json|md|csv`
  (query values override the stored choices for `part`, or for all parts when no part is given; volume defaults to the stored
  production assumption, then the DFM default)
* `GET .../moulding/viewer?part=` triangles + class per triangle (cavity OK, core OK, low draft, undercut) + gate, weld-line,
  fill-gun, ejector and parting-line markers (parts above 40,000 triangles: tables only)
* `GET .../moulding/export` ZIP as above
* `POST .../moulding/choices` `{part_no, pull, eject, finish, process, material, draft_fix, note, accepted_by}` append-only with who / when (`moulding_choices` table)

Errors: `MOULDING_NOT_READY`, `MOULDING_RULES_MISSING`, `MOULDING_NO_MODEL` (409), `PART_NOT_FOUND` (404), `UNKNOWN_MATERIAL`,
`BAD_VOLUME`, `PART_REQUIRED` (422), `NOT_MOULDED` (409, viewer); draft correction refusals `MOULD_DRAFT_*` are reported in the part
report, never raised as a guess.

## Limitations (be explicit)

* No mould-flow, cooling, packing or warp simulation; flow length is a straight-line lower bound; weld lines are geometric guesses.
* No CAM, no cooling-channel, runner, vent or slide mechanism design; inserts are block-minus-part geometry starting points only.
* Mesh based: "faces" are triangles / connected regions, not CAD faces; draft correction only for planar walls (prismatic / ribbed parts).
* One straight pull axis (x, y or z of the part frame); no angled pulls, rotating cores or multi-direction parting.
* Isotropic shrink (filled grades are anisotropic); one cavity pressure for all materials; press list, prices and all limits are PLACEHOLDER.
* Composite parts get parting / draft / undercut checks and a mould size only (no gate or ejector); foam tools have no press model.
* Sample-based undercut detection: tiny undercuts below the sample density can be missed; side actions are one per connected region.

## Decisions the customer must make

1. Real plant press list (clamp, shot, tie bars, height) and steam-chest machine sizes.
2. Material grades actually used (PP, PA-GF are missing from materials.yaml) with supplier shrink and flow-length data.
3. Cosmetic side and surface finish per part (textured needs more draft), and which side ejects when the rule's choice is wrong.
4. Whether mirror pairs go into family moulds; cavity counts and tool-steel class vs. bridge tools.
5. Acceptance of each derived draft correction (it removes material away from the parting line), or fixing draft in CAD.
6. Gate type and position preferences (valve-gated hot runner vs cold runner, gate vestige on which face), confirmed by a flow study.
