# Assembly work instructions, jigs and fixtures, torque and cure steps

Status: built (backend `backend/dronecad/workinst/`, rules `config/rules/workinst.yaml`, API, Assembly tab). Written 2026-12.

> **Rule-checked work instructions only.** They are NOT a structural analysis, NOT a process qualification and NOT an
> airworthiness certification. Every torque value, cure time, labour time, station target time and PPE text in
> `workinst.yaml` is a **PLACEHOLDER** that company engineers must replace with values from their qualified processes
> (adhesive datasheets and bond qualification, fastener / insert supplier data, timed pilot builds) through the rule approval
> flow. Every document and API response carries this warning.

Goal: a line operator assembles an aircraft from the generated documents without tribal knowledge, at 1,000-5,000 aircraft per
month (see docs/MASS_PRODUCTION.md 15.4 for the takt / fixture logic this reuses).

## 1. What is generated

| Output | Where |
|---|---|
| Joint graph: every joint with its method, hardware, adhesive and the rule ids that decided it | JSON `joints`, Markdown "Joint list" |
| Station-based assembly sequence (kitting, wing R, wing L, fuselage, tail, final, test) | JSON `stations[].steps`, `sequence` |
| Step-by-step instructions: parts (part_no + plain label), tools, method, torque, adhesive prep / mix / open time / fixture-clamp time / full cure, PPE, checks, QC checkpoint ids, rule ids | JSON, `assembly_work_instructions.md` (one page per station, step table + numbered steps + sign-off line), `.csv` (one row per step) |
| Line balance at a requested volume (takt from DFM-PLANT-001), parallel stations, utilisation, fixtures in the loop, curing WIP | JSON `line`, `stations[].balance`; Assembly tab bar chart |
| Jig and fixture definitions (purpose, datums with aircraft-frame coordinates, clamp points, material, quantity + formula) | JSON `fixtures`, `/fixtures` |
| Generated fixture CAD: wing cradles and fuselage clamp (saddle DXF flat patterns, base plate DXF, cradle STEP), spar drilling templates (DXF) | `/fixtures/files/...`, package `assembly/fixtures/` |
| Exploded view per station (SVG) | `/work-instructions/stations/{code}.svg`, package `assembly/stations/` |
| Quality checkpoint list (hand-off to the inspection plan) | JSON `checkpoints` |
| PDF | **not produced**: no PDF library (reportlab / weasyprint) is installed; print the Markdown |

## 2. How it works

1. **Parts** (`workinst/parts.py`). Designs: the stored design parts with the naming-layer label (`generate/naming.py`), quantity,
   features (fastener ids from joints.yaml) and whether a port mirror copy exists (`balance_service.mirrored_fn`). Uploads: the
   confirmed bodies of a multi-body assembly (role and confirmed process family). Each part is classified by **WI-CLS-001**
   (first matching entry: part-number regex, design part kind, upload role) into a *category* (spar, rib, core, segment, skin,
   component, hinge fitting, control surface, hinge pin, horn / pushrod, hatch, fastener, insert, pin, quick-release, ...), a
   *process family* (printed, foam_moulded, injection_moulded, composite, plate_cut, purchased, hardware, component) and, for
   hardware, its joining method.
2. **Zones** (WI-ZONE-001). Design parts by their assembly prefix (WNG = the generated starboard panel; the port wing is its
   mirror station). Upload parts by bounding box: far outboard = wing L/R (Y starboard), aft = tail, long centreline-crossing
   spanwise parts (a through spar) = final assembly, the rest = fuselage. Hardware joining two zones moves to final assembly.
3. **Joint graph** (`workinst/joints.py`, WI-JNT-001). Candidate contacts = bounding boxes within `contact_gap_mm`; when the
   stored model's meshes are available every candidate is **confirmed by surface distance** (a long spar's box overlaps parts
   it never touches). A structural pair joined by retaining hardware (screw, insert, quick-release pin, hinge pin, press fit)
   takes that method; otherwise the most specific **process-family pair rule** (WI-PAIR-*) decides: e.g. foam + foam = bond
   with a foam-safe adhesive, foam + bought tube = insert-moulded, injection + injection = snap fit, composite = structural epoxy,
   printed = fast epoxy, component = place. Hardware with one host is "fitted into" it. A person can override any joint
   (accepted choice, see 5).
4. **Sequence** (`workinst/sequence.py`). Precedence rules between categories (WI-PREC-001..009: spars before ribs / cores /
   segments / skins; ribs and cores before skins; components and cables before hatches and skins - fuselage halves last; the
   receiving structure before a component; inserts before screws; wing closed before the hinge fitting; hinge fitting before the
   control surface; both before the hinge pin; hinge pin before horn and pushrod) plus **WI-PREC-HW**: hardware after every
   part it joins, alignment pins after the first part and before the second. Kahn's topological sort with a heap keyed by
   (category rank from WI-SEQ-001, root->tip or nose->tail position, part number); hardware is keyed right after the host it
   waits for. Identical inputs always give the identical order; **a cycle is never broken silently** - it raises
   `PRECEDENCE_CYCLE` naming the parts and rules (a cycle in the rule file itself is rejected at validation). Consecutive parts
   of the same category and joint methods are grouped into one step (max `max_parts_per_step_count`).
5. **Steps.** Each step lists the joints it closes. Screws: torque from **WI-TRQ-*** keyed by thread diameter (from the
   joints.yaml fastener of the generated feature, else "M3" in the name) and receiving material (heat-set insert when the screw
   sits in an insert, else the weakest host family: foam < printed < moulded < composite < metal). **No torque rule -> WARN
   `WI_TORQUE_RULE_MISSING` and the step says "STOP - torque not defined"** (never a guessed number). Bonds: surface prep, mix,
   open time, fixture-clamp time, full cure and conditions from **WI-ADH-***; labour = handling + method labour per joint
   (per screw for screws) + mix + apply time.
6. **Line balance.** takt = shifts x hours x days / aircraft per month (DFM-PLANT-001, the same takt as the production plan);
   parallel stations = ceil(work / (takt x line balance %)); **fixtures in the loop = ceil(fixture-clamp time / takt)**
   (24 h at a 4 min takt -> 360, docs/MASS_PRODUCTION.md 15.4); curing WIP = ceil(full cure / takt). Station target times
   (WI-STN-*) are placeholders; exceeding one is a WARN. More fixtures in the loop than `max_fixtures_warn_count` is a WARN
   pointing to fast-cure / mechanical joints / moulded-in inserts.
7. **Tests** (station TST): weigh (BAL-MASS-001), CG / balance (BAL-CG-001; designs print the design CG % MAC and the limits
   from the balance module - the measured value is the plant's), servo function (when a servo is installed), control-surface
   travel (AWC-CSC-001, when control surfaces exist).
8. **Fixtures** (`workinst/fixtures.py`). See 3.

## 3. Jigs and fixtures

| Id | Rule | Generated? | What |
|---|---|---|---|
| FX-WR-CRADLE / FX-WL-CRADLE | WI-FIX-CRADLE | **yes** (DXF + STEP) | Saddles at `stations_pct` of the span, each cut to the **lower envelope of the wing section at that station minus the liner clearance** (vertical offset), standing in slots of a base plate with two locating-pin holes. Datum A = base plate top face (a horizontal plane of the aircraft frame, z given), B / C = pin holes (x, y, z given), S1..Sn = saddle profiles. Because the saddles copy the aircraft-frame geometry, the wing sits at its design incidence and dihedral. Clamp points: padded toggle clamp / strap at 30 % chord over each saddle (upper-surface z). The port cradle of a mirrored design is the mirror image (identical saddles, mirrored base plate). |
| FX-FUS-CLAMP | WI-FIX-FUS | **yes** | Same generator across the fuselage (saddles at length stations, profile across Y). |
| FX-DRILL-<spar> | WI-FIX-DRILL | **yes** (DXF) | Strip with an end stop at the tube root end and holes at the quick-release / pin positions (s from the root end), hole = pin diameter (fastener rule, else bounding box - flagged "verify") + drill clearance. |
| FX-TAIL-ALIGN | WI-FIX-TAIL | definition only | Fuselage datum + tail root face; clamp points at the tail root. Needs the tail joint design. |
| FX-FAS-MASTER | WI-FIX-TAIL | definition only | Holds the fuselage on its datum while wings and tail are joined; incidence / dihedral come from the cradles and jig-drilled interface holes. |
| FX-HINGE-<pin> | WI-FIX-HINGE | definition only | Hinge line (pin axis end points) for a ground alignment rod + gap shims. |
| FX-TEST | WI-FIX-TEST | definition only | CG stand with supports at the CG limits (x from the balance MAC and BAL-CG-001), servo test box, travel gauges. |

Quantity = max(parallel stations, fixtures in the loop), with the formula printed next to it. DXF: CUT / REF / ENGRAVE layers,
kerf-compensated like `export/dxf.py`; header metadata pinned and STEP timestamps / OCCT counters normalised so identical geometry
gives identical bytes (stable manifest hashes). No leak / pressure test fixture is generated: the model has no sealed volume
that needs one.

Limits: the saddle follows the **stored mesh** (chord error up to the model's tessellation tolerance, about 0.1-0.3 mm on the
sample wing; the liner clearance absorbs it; tests/test_workinst.py checks a finely tessellated NACA 2412 wing within 0.15 mm);
vertical (not normal) offset; saddles are flat plates perpendicular to Y (wing) or X (fuselage), so strongly swept or
anhedral parts need a check; control-surface horns and components are excluded from the profile.

## 4. Quality checkpoint id scheme (hand-off to the inspection plan)

`QC-<station code>-<nn>` - **the same id format as the quality plan** (regex `^QC-[A-Z]{3}-[0-9]{2,}$`, docs/QUALITY_PLAN.md section 6; referenced, not imported): one checkpoint per bond, screw (torque audit, with the torque value or "torque NOT DEFINED"), snap fit,
heat-set insert, hinge pin, quick-release pin, insert-moulded, weld or test step, numbered in step order within the station
(methods listed in WI-QC-001 `checkpoint_methods`). `QC-<station code>-00` = the station gate (all steps signed, all
checkpoints recorded, no open nonconformance). Each checkpoint also names `quality_station` (ASM for assembly stations, FIN for the end-of-line test): the quality-plan station whose checkpoints carry the acceptance criteria. Station codes come from WI-STN-* (three letters: KIT, WGR, WGL, FUS, TAL, FAS, TST - chosen not to collide with the quality module's QLT-QC-001 part / inspection station codes INC, TLG, PRT, INJ, FOM, CMP, CUT, TUB, ASM, FIN). Each
checkpoint carries station, step id, kind, characteristic (from the method's verification text plus torque / cure data), parts,
joints and rule ids; **`acceptance` is "TO BE DEFINED BY THE INSPECTION PLAN"** - the quality module fills it.

## 5. API

```
GET  /api/{uploads|designs}/{id}/work-instructions?volume_per_month=&format=json|md|csv
GET  /api/{uploads|designs}/{id}/fixtures?volume_per_month=
GET  /api/{uploads|designs}/{id}/fixtures/files/{fixture_id}/{name}          DXF / STEP
GET  /api/{uploads|designs}/{id}/work-instructions/stations/{code}.svg       exploded view of a station
POST /api/{uploads|designs}/{id}/work-instructions/choices                   {volume_per_month, joint_choices: {"A|B": {method, adhesive}}, accepted, note, updated_by}
```
Choices are append-only with who / when (stored in `production_assumptions`, target_kind `wi_upload` / `wi_design`); the newest
applies; joint overrides are validated against the method / adhesive rules and the part list (`UNKNOWN_METHOD`,
`UNKNOWN_ADHESIVE`, `UNKNOWN_PART`); an override is printed as "accepted choice by <who> (inferred: <method>)". `accepted: true`
records the sha256 of the accepted joints / stations / rule ids. Approved / released designs refuse new choices
(`WORKINST_LOCKED`). Errors: `WORKINST_NOT_READY` (409), `WORKINST_RULES_MISSING` (409), others 422 with code + message + hint.
The design export writes `assembly/assembly_work_instructions.md|.csv|.json`, `assembly/fixtures/<id>/*`, `assembly/stations/*.svg`
and README.txt into the package and adds their sha256 to `manifest.json` (an error is written as such, never hidden).

UI: **Assembly** tab on the design page and `/uploads/{id}/work-instructions` (button "Assembly" on the project page): station
timeline, line-balance bars against the takt, step cards with method / torque / cure / QC badges (expand for the numbered
instructions, tools, PPE, checks, rule ids), exploded view per station, fixture cards with saddle outline preview, quantity and
DXF / STEP downloads, joint table with per-joint method choice, save / accept, QC checkpoint list, findings, exports.

## 6. Limitations (honest)

* Joints are **inferred** from contact (mesh surface distance when the model is available, else bounding boxes) and process
  families. The real joint list is a design decision; record it as accepted choices. Bounding-box-only inference (no meshes)
  over-connects.
* The design generators model one (starboard) wing panel; the port wing station is a mirror-image copy using the same part
  numbers until left / right part numbers are released.
* Category-level precedence cannot express every physical constraint (e.g. a component mounted on its hatch cover is screwed
  in the same step as the cover screws). Review the sequence on a pilot build.
* Labour, target times, torque, cure times and PPE are placeholders; the line balance is only as good as those numbers.
  **Time a pilot build before committing headcount or fixture counts.**
* Generated CAD covers cradles, the fuselage clamp and drilling templates; tail, master, hinge and test fixtures are definitions.
* No PDF output in this build (no PDF library installed).

## 7. Decisions the customer must make

1. The joint method of every pair that matters (snap / bond / weld / screws for fuselage halves; spars moulded in vs bonded in;
   segment joints bonded vs quick-release) - record as accepted choices or change the WI-PAIR rules.
2. Adhesives actually qualified (product, surface prep incl. EPP activation, fixture-clamp and full-cure times, heat-assisted
   cure?) - replace WI-ADH-*.
3. Torque values per fastener size and receiving material (and threadlocker) from supplier data / trials - replace WI-TRQ-*,
   and add the missing sizes the WARNs list.
4. Station layout and target times after a timed pilot build (WI-STN-*, WI-LAB-001), shift pattern (DFM-PLANT-001).
5. Fixture materials, liner, saddle stations and clearance (WI-FIX-*); who builds and maintains the jigs.
6. End-of-line test content and acceptance criteria (with the inspection plan: QC-* acceptance).
7. Company PPE / safety text (WI-PPE-001).
