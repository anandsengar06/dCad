# Manufacturing techniques and the EPP moulded method

Status: built (rule checks and screening only). Rules `config/rules/techniques.yaml` (TEC-*) and `config/rules/epp.yaml` (EPP-*),
both optional and **PLACEHOLDER**. Code `backend/dronecad/techniques/` (catalogue, API, choice table) and
`backend/dronecad/generate/epp_design.py` (+ `validate/epp_checks.py`, `export/epp_package.py`). UI: technique picker on the
New design page, **Techniques** page (top navigation), technique selector per body on the assembly confirm table, **EPP moulded** tab
on the design page.

> A suitability verdict is a rule-based screening: not a quote, not a process qualification. An EPP design is rule checked: not a
> structural analysis, not a mould or steam-chest tool design, and not an airworthiness certification.

## 1. Catalogue (techniques.yaml)

| Technique | Generator (method) | Process family | Volume window / month (placeholder) | Tooling | Lead time |
|---|---|---|---|---|---|
| 3D printed (TEC-PRT-001) | `print` | printed | 1 - 100 | no | days |
| Composite layup (TEC-CMP-001) | `composite` | composite | 1 - 500 | yes | weeks |
| Foam core, hot-wire cut (TEC-FHW-001) | `foam_plastic` | foam_cut | 1 - 400 | no | days |
| EPP moulded (TEC-EPP-001) | `epp_moulded` (new) | foam_moulded | 300 - 10,000 | yes | months |
| Injection-moulded plastic shell (TEC-INJ-001) | definition only (use 3D printed meanwhile) | injection_moulded | 1,000 - 100,000 | yes | months |
| Plate cut, laser / CNC (TEC-PLT-001) | definition only (use foam core) | plate_cut | 1 - 100,000 | no | days |
| Purchased tube spar (TEC-TUB-001) | definition only (part of every lifting-surface method) | purchased | 1 - 1,000,000 | no | days |

Each entry also lists the part classes it makes (`applies_to`), the classes its generator builds, the primary DFM processes
(`dfm_processes.yaml` ids), materials, what DroneCAD generates, what it does not do yet, pros and cons. Other modules may append
techniques (e.g. the CNC module's TEC-CNC-*).

## 2. How suitability is decided (TEC-SEL-001)

Verdict = the worst of:
1. **Part class**: in `applies_to` -> ok, else `not_suitable`.
2. **Volume**: inside `[min, max]` -> `recommended`; inside `[min / possible_band_factor, max x possible_band_factor]` -> `possible`;
   further out -> `not_suitable` (placeholder factor 3).
3. **DFM** (only with `upload_id`): the part is measured from the stored model and run through the existing
   `dfm.plan.feasibility` for each primary DFM process. A FAIL of a blocking check (`dfm.envelope`, `dfm.shape`, `dfm.tube`) in
   every process -> `not_suitable`; any other FAIL in every process -> `possible` with the change listed. No DFM rule -> info only.

Definition-only techniques keep their verdict but cannot be picked; the card names the technique to use meanwhile. Sorting:
verdict, then distance of the volume from the window, then catalogue order. Hand-checked at the placeholder values (no part class):
100 / month -> printed, composite, hot-wire recommended, EPP possible, injection not suitable; 1,000 -> EPP and injection
recommended, composite and hot-wire possible, printed not suitable; 5,000 -> EPP and injection recommended, the rest of the
low-volume techniques not suitable.

API: `GET /api/techniques?volume_per_month=&part_class=&upload_id=&part_no=`, `GET /api/techniques/{id}`. Choices:
`POST /api/uploads/{id}/techniques/choices {part_no, technique_id, accepted_by, note}` (append-only, sets the body's
`process_family`, previous tag kept), `GET .../choices`; a new design stores `options.technique_id` and a choice row (who / when),
`GET /api/designs/{id}/techniques/choices`. Errors: `TECHNIQUES_RULES_MISSING` (409), `BAD_VOLUME`, `UNKNOWN_PART_CLASS`,
`UNKNOWN_TECHNIQUE`, `TECHNIQUE_NOT_FOR_PART`, `TECHNIQUE_METHOD_MISMATCH`, `TECHNIQUE_NO_GENERATOR` (422), `PART_NOT_FOUND` (404).

## 3. EPP moulded method (`epp_moulded`, epp.yaml)

| Output | How | Rule |
|---|---|---|
| Upper / lower EPP shells (lifting surfaces) | the UNCHANGED source solid split by a ruled parting tool through the mid-thickness line (default; passes through the spar axis) or the chord line of every station | EPP-SHL-001 |
| Left / right shells (fuselage section) | hollowed to `fuselage_wall_mm`, split on the vertical centre plane, open ends | EPP-SHL-001 |
| Spar channel + purchased tube | channel radius = tube radius + clearance, closed `tip_closure_mm` inside the tip; the tube stops where less than `channel_min_wall_mm` of foam would remain (WARN, never silent) | EPP-SPR-001 -> STR-SPR-001 |
| Root fitting | plastic tube socket moulded into both shells, min foam wall checked | EPP-FIT-001 |
| Push-fit pockets | body + `fit_allowance_mm` per side, keep-out zones + clearance, access column to the lower surface, straight cable channel to the root; min foam wall above and beside; component sits on its cover | EPP-PKT-001 |
| Covers | plastic plate whose outer face is the outer mould line, `cover_thickness_mm` at its thinnest, retention tape / push-fit | EPP-PKT-001 |
| Control surfaces | cut from the shells at a straight hinge line with `hinge_gap_mm`, tape hinge; living hinge refused (`EPP_LIVING_HINGE_NOT_SUPPORTED`) | EPP-CS-001 |
| Mass | (V - A x skin) x core density (materials.yaml) + A x skin x skin density; adaptive volume integration | EPP-SHL-001, MAT-* |
| Checks | moulding `part_report` per EPP part (MLD-*), DFM feasibility per made part (DFM-PRC-*), pocket fit, spar clearance, max section, interference, mass budget | as cited |
| Draft correction | only when `draft_fix` is set: the moulding module's derived copy is requested and RECORDED; design geometry never changed | MLD-DCR-001 |
| Package | STEP/STL per part, assembly.step, bom.csv/.xlsx with make / buy + process family + DFM process, epp_moulding.csv, parting.csv, findings, nomenclature, views, design document EPP section, assembly notes, manifest | - |

Booleans: one tool at a time, each verified by adaptive volume (Shape.Volume() is off by several % on imported B-spline solids);
tools touching neighbour parts are offset 0.05 mm (no coplanar faces); a boolean that splits a part fails with `EPP_PART_SPLIT`.

## 4. Adding a technique

1. Add an entry to `techniques.yaml` (unique `id` and `rule_id`, `applies_to`, `generator_method` or `definition_only` + `use_instead`,
   primary `dfm_processes`, `process_family`, volume window, tooling, lead time, materials, generates / limitations / pros / cons).
   Validation rejects unknown materials / DFM processes, min > max, a definition-only entry without `use_instead`.
2. For a generator: add the method to `DesignIn.method` and the pipeline (`app/pipeline.py`), a package writer, naming patterns
   (`generate/naming.py`) and rationale entries (`export/documents.py`); one technique per generator method.
3. Propose the rule change through the rule approval flow; update the rule counts in `tests/test_rules_validation.py`.

## 5. Limitations (be explicit)

* No bead fusion, steam-chest, fill, cooling, ejection or tool design; the moulding check is rule-based on the generated shells.
* Thin airfoils split into two shells give walls below the bead-foam minimum: the sample wing (26 mm thick root) FAILs `mould.foam_wall`
  and `dfm.wall` near the trailing edge. That is a real finding, not a bug: thicker sections, smaller beads or a one-piece moulding.
* Living hinges, control horns / servo linkage, deflection sweep, snap features on shells or covers are not generated.
* Pockets open on the lower surface only (`-z` mounting face); components in fuselage sections are not supported yet.
* Undercuts from dihedral / pockets are reported (side actions), not designed out; one straight pull per shell.
* Verdict windows, tool costs and lead times are PLACEHOLDER; definition-only techniques have no generator.

## 6. Decisions the customer must make

1. Real volume windows per technique and the `possible_band_factor`.
2. Two shells vs one-piece moulded wing per surface (two shells need thick enough sections; one piece needs a moulded-in spar).
3. Bead size / minimum wall with the moulder (rule 6 mm vs real 3-4 mm walls around tubes), moulded skin density.
4. Push-fit interference vs clearance (`fit_allowance_mm`, negative = crush) per component, cover retention (tape / push-fit / snap).
5. Spar retention (bond vs snap) and how far the tube must reach toward the tip.
6. Hinge type (tape now; living hinge needs a generator) and the control-horn / linkage design.
