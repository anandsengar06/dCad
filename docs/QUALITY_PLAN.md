# Inspection and quality plan (built)

Status: built and tested (`backend/dronecad/quality/`, `config/rules/quality.yaml`, `backend/tests/test_quality.py`).
**All rule values are PLACEHOLDER.** The plan is rule-checked inspection planning: it is **not a structural analysis, not a
measurement-system qualification (gauge R&R items are reminders) and not an airworthiness certification**. Every document it
writes carries that warning.

## 1. What it produces

For a confirmed upload (single part or multi-body assembly) or a READY design, at a chosen volume (aircraft per month):

| Output | Content |
|---|---|
| Key characteristics | per part: bounding dimensions, wall / plate thickness (DFM measurement), flatness, straightness of long parts, airfoil profile at stations, root / joint interface flatness, every pin / quick-release / spar-socket / fastener / hinge / horn hole (diameter + position), tube OD / length / cross hole, pins, tongue / groove, snap barb, hatch cover / opening, part mass; assembly: hinge gap; final: unit mass, CG x, lateral CG. Each with nominal, lower / upper limit, tolerance source, classification, datums, production and FAI gauge, required gauge accuracy, station, checkpoint id and the rule ids it comes from. |
| Datum scheme | A / B / C per part from QLT-DAT-001 (e.g. wing segment: root plane, spar axis, leading edge; tube: axis, root end, first hole). The first available candidate wins; fall-backs are noted. |
| Tolerance stack-ups | worst case and RSS with margins to the functional limits, status PASS / WARN / FAIL as findings, dominant tolerances (share of RSS variance). |
| Sampling / inspection plan | first-article inspection (full list), in-process interval and final inspection per class, AQL sample sizes from the stored table, sample sizes for the default volume scenarios, SPC (X-bar / R) suggestions with subgroup size, interval and Cpk target, gauge R&R reminders. |
| Control plan | one row per characteristic (process step, spec, method, sample size / frequency, SPC, reaction plan) plus incoming and tooling rows. |
| Incoming inspection | purchased parts by kind (tubes, fasteners, pins, components) and raw-material lots by the processes used (beads, resin, pellets, filament, plate). |
| Tooling | per tooled part: SPI-like class from the tool life, wear-check interval in shots, first-off FAI per cavity. |
| Weigh and balance | every finished unit: mass inside +/- `unit_mass_tolerance_pct` of the prediction (capped at BAL-MASS-001), CG x inside the BAL-CG-001 envelope narrowed by `cg_guard_band_mm`, lateral CG. |
| Reports | `inspection_plan.md`, `control_plan.csv`, `characteristics.csv`, `fai_form.html` (printable), `fai_form.md`, `quality_plan.json` in the design package (manifest hashes), and the same via the API. |

## 2. Tolerances

* **Process tolerance**: `achievable_tolerance_mm` of the part's DFM process (`dfm_processes.yaml`). The process is the one the
  production plan chooses at the same volume (a standard / bought part keeps a feasible `purchased` process; an upload body with a
  confirmed `process_family` uses `tolerance_model.process_family_processes`). Characteristics with `grows_with_size` add
  `length_growth_per_100_mm_mm x size / 100` (QLT-TOL-001).
* **Functional tolerance** (`functional_tolerance_mm`) for interfaces: pin, quick-release, spar socket, hinge holes and positions,
  interface flatness, airfoil profile. `tighter_of_both` uses the smaller; when the functional tolerance is tighter than the process
  can hold, the characteristic is flagged `needs_secondary_operation` and one WARN per (kind, process) says so (jig drill / ream one
  controlled interface, docs/MASS_PRODUCTION.md section 6).
* **Flatness / straightness**: `flatness_per_100_mm_mm x length / 100`. **Part mass**: +/- `tolerance_pct`. **Unit mass / CG**: balance rules.
* No process and no functional tolerance -> no limits, a WARN finding (never a guessed number).

Hand checks (tests): envelope 300 mm, injection moulding 0.1 + 0.05 x 3 = +/-0.25 mm; tube straightness 600 mm, 0.15 x 6 = 0.9 mm.

## 3. Classification and gauges

* Class per characteristic kind from `characteristics[].classification` (critical / major / minor). A kind without a rule is
  still listed, classified `minor`, with one WARN `quality.rule_missing`. A person can reclassify single characteristics; the
  choice is stored with who / when and shown on the characteristic.
* Gauge (QLT-GAU-001): band = upper - lower. The first gauge in the preference order (FAI: `fai_preference`; production:
  the kind's `gauge_preference` or `production_preference`) that measures that quantity, covers the size, and has
  accuracy <= band / 10 (10:1) is chosen; otherwise the first with accuracy <= band / 4 (4:1, WARN); otherwise none (WARN).
  Example: band 0.2 mm -> 10:1 needs 0.02 mm (digital caliper); band 0.1 mm -> caliper only at 5:1 -> 4:1 rule.
* SPC needs variable data: when the production gauge is go / no-go, the SPC gauge is the first variable gauge that qualifies.

## 4. Tolerance stack-ups (QLT-STK-*)

Linear model: gap = sum(s_i x nominal_i); WC = sum(|s_i| x T_i); RSS = sqrt(sum((s_i x T_i)^2)). Status: nominal outside the
limits or RSS range outside -> FAIL; WC range inside -> PASS; only RSS inside -> WARN (acceptable only with a capable, SPC-controlled
process). Misalignment contributors (two holes a pin must pass through) are one-sided: they only reduce a clearance.

| Stack | Gap | Limits (placeholder) |
|---|---|---|
| dowel_pin_fit / wing_root_pin_fit | hole D - pin d | 0 .. max |
| quick_release_pin | 0.5 (D_boss - d) + 0.5 (D_tube - d) - boss / cross-hole misalignment | 0 .. 0.5 |
| spar_tube_fit / wing_root_sleeve_fit | bore - tube OD | 0 .. max |
| hinge_gap | designed gap - cut-out edge - nose - lug position - pin radial play ((D - d)/2 + (T_D + T_d)/2) | lower = AWC-CSC-001 `min_clearance_mm`, upper 2.5 |
| hinge_pin_fit | lug bore - hinge pin | 0 .. 0.8 |
| servo_arm_slot | slot width - assumed link width (3 mm, as the generator assumes) | >= 0.1 |
| hatch_cover_fit | opening - cover outline (per axis; opening = cover + 2 x JNT-SNP-001 fit clearance, the generator's construction) | 0 .. 1.0 |
| snap_engagement | barb protrusion - side clearance | 0.15 .. 0.6 |
| tongue_groove_fit | groove - tongue | 0 .. 0.8 |

Identical stacks (same contributors and numbers) are merged with a list of instances. A stack rule without an interface in the
model is reported `NOT_APPLICABLE`; an interface without a stack rule is a WARN.

Known result on the sample print wing: the generator makes the hinge gap exactly the AWC-CSC-001 minimum (1.0 mm), so **any**
tolerance makes the gap stack FAIL; the plan says by how much to raise the nominal (RSS / worst case) or which tolerance to tighten.

## 5. Sampling (QLT-SMP-001..003)

Deterministic lookup, no interpolation:
1. Lot = ceil(qty per aircraft x aircraft per month / `lots_per_month_count`) for production; `deliveries_per_month_count` for incoming.
2. Code letter = first `code_letters.rows` entry with `lot_max_count >= lot`, column = inspection level (S-1..S-4, I, II, III).
3. Plan = `single_normal.plans` row of that letter, column = the AQL (between two columns: the next lower, more stringent one).
   `up` / `down` = use the first plan above / below in the same column **with its sample size**.
4. Sample size >= lot -> 100 % of the lot.

Example (tested): lot 3,000, level II -> K, n = 125; AQL 1.0 -> Ac 3 / Re 4; AQL 0.15 -> arrow up -> J: n = 80, Ac 0 / Re 1.
The table is **ISO 2859-1 / ANSI Z1.4-LIKE example data** entered from the published layout; verify every cell against your
licensed copy of the standard (or replace the table) before using it for lot acceptance. Validation proves every arrow resolves
inside the table and Re > Ac (the tests also check Re = Ac + 1 for the shipped table).

Class plans (QLT-CLS-*): critical = 100 % final, SPC n = 5, Cpk >= 1.67; major = level II AQL 0.65, SPC n = 5, Cpk >= 1.33;
minor = level I AQL 2.5, no SPC. In-process intervals scale with the monthly-volume band factor (QLT-SMP-003).

## 6. QC checkpoint ids (shared with the work-instruction module)

**Format: `QC-<station>-<nn>`**, regex `^QC-[A-Z]{3}-[0-9]{2,}$` (`dronecad.quality.CHECKPOINT_ID_PATTERN`, `checkpoint_id()`).

* `<station>`: three capital letters from `quality.yaml` `stations.list` (QLT-QC-001). Shipped stations: `INC` incoming,
  `TLG` tooling, `PRT` printed parts, `INJ` injection / structural-foam moulding, `FOM` bead-foam moulding, `CMP` composite
  moulding, `CUT` plate cutting / sheet forming, `TUB` tube cut-to-length and drilling, `ASM` assembly, `FIN` final inspection
  (weigh and balance). A part-stage characteristic goes to the station listing its DFM process family.
* `<nn>`: sequence within the station, two digits minimum (`QC-ASM-03`, `QC-INJ-112`), in plan order: station order of the file,
  then part number, then title.
* One checkpoint per (station, part) for part / assembly characteristics, one per incoming category (with the incoming
  characteristics of those parts), one per tooled part, one `FIN` checkpoint per unit.
* **Stability**: ids depend only on the design version, the rule set and the stored choices (deterministic). A new design
  version may renumber. The work-instruction module must therefore reference a checkpoint by id **and** keep the characteristic
  keys (`part_no|kind|n`) it lists, and rebuild its references when the design version changes. The quality module does not
  import the work-instruction module; it exports the checkpoints as data:
  `GET /api/{uploads|designs}/{id}/quality` -> `checkpoints[]` = `{id, station, station_name, stage, part_no, title,
  characteristic_ids, classification, frequency, gauges, reaction_plan, rule_ids}` and `checkpoint_scheme`.

## 7. API

* `GET /api/uploads/{id}/quality` and `GET /api/designs/{id}/quality` with `volume_per_month=` and
  `format=json|md|csv|characteristics_csv|fai_html|fai_md` (`csv` = control plan).
* `POST /api/{uploads|designs}/{id}/quality/choices` `{volume_per_month?, class_overrides: {key: class}, accepted, note, updated_by}`:
  append-only, newest row is current (who / when); refused (409) once a design version is approved / released.
* Errors are `CODE: message Hint: ...`: `QUALITY_RULES_MISSING` (409), `PRODUCTION_NOT_READY` / `DFM_RULES_MISSING` (409, from the
  production plan the quality plan builds on), `BAD_VOLUME` (422), `BAD_CHARACTERISTIC_KEY` (422), `QUALITY_CHOICES_LOCKED` (409).
* The design package export (and the release record, which calls the same export) writes the six report files with manifest hashes;
  a plan that cannot run is written as `NOT COMPUTED` with its code.

UI: a **Quality** tab on the design page and `/uploads/{id}/quality` (link "Quality plan" on the project page): characteristics with
class filter, search and per-row reclassification, stack table with range bars and contributor shares, sampling by volume,
class plans, checkpoints, incoming / tooling, save choices, and downloads (inspection_plan.md, control_plan.csv,
characteristics.csv, printable FAI form).

## 8. Limitations

* Characteristics come from generated features (rule ids + positions). Uploads have no features: they get envelope, wall,
  flatness / straightness, airfoil stations, tube data, part mass and one mating-interface position per pair of touching bodies
  (bounding boxes within the DFM contact gap); no hole / pin stacks.
* Wall thickness is checked at the DFM thinnest-spot location with the design skin thickness as nominal; local thicknesses
  (bosses, ribs) are not separate characteristics.
* Positions are true-position deviations with nominal 0 from the CAD; no GD&T frames or MMC bonus tolerances.
* Stacks are 1-D linear; no 3-D / angular stacks (incidence, dihedral via the spar chain) yet.
* The airfoil profile tolerance is the tighter of the process and 0.5 mm: for a precise process the spec is the process tolerance.
* Wing-root (fuselage) stacks run only when the design has the wing-to-fuselage joint features.
* Sampling uses single sampling, normal inspection only (no tightened / reduced switching rules).

## 9. Decisions for the customer

1. Functional tolerances of every interface (pin, socket, quick release, hinge, hatch) and which are free.
2. Classification policy (what is critical) and whether critical means 100 % gauge or SPC with Cpk.
3. AQLs and inspection levels per class; use of the licensed ISO 2859-1 / Z1.4 tables (or another sampling scheme).
4. Lot definition (per shift? per mould cavity?) and delivery frequency per supplier.
5. Gauge list and accuracies (what is on the shop floor), the 10:1 vs 4:1 policy and gauge R&R acceptance.
6. Weigh-and-balance acceptance band and the CG guard band; the measurement fixture.
7. Tool classes and wear-check intervals per supplier; first-article format (AS9102 or own).
8. Whether to fix the hinge-gap stack by a larger designed gap or a tighter pin fit (the sample design fails it).
