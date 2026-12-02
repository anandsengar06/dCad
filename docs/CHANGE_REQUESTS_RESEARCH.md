# Late client change requests: research and gap analysis

Status: research document, written 2026-12-02 on branch `changereq`. No product code has been changed. The build plan that follows from it is `docs/CHANGE_REQUESTS_PLAN.md`.

**Standing warning.** DroneCAD produces rule-checked geometry and documents. It is not a structural, thermal, EMI, aerodynamic, flutter or airworthiness analysis, and nothing in this document or in the planned features changes that. Every number in this document that is marked **PLACEHOLDER** or "vendor example" is an example for planning, not engineering data, and must not be copied into a released rule file. Real values come from the company's engineers and the cell / payload datasheets.

How to read the evidence labels used below:

* **[code]** verified by reading this repository on branch `changereq` (file and function cited).
* **[web]** found in a source cited with its URL. Sources are mostly vendor or hobbyist pages; where that is the case it is said.
* **[unverified]** I looked and could not confirm it, or did not look. These are listed again in section 9.

---

## 1. What exists today (task A, read from the code)

### 1.1 Component integration

* **Component rule files** [code]: `config/rules/components/*.yaml` (6 files: `battery_4s_1500`, `servo_micro_9g`, `strobe_light_led`, `antenna_whip`, `esc_30a`, `flight_controller_30x30`). Model `rules/models.py: Component` (line ~642): `dimensions` (L/W/H), `mass_g`, `cg_offset_mm`, `mounting_pattern` (face + holes with fastener ids), `connector_exit` (face, u/v, cable diameter, min bend radius), `keep_out` (margin + named boxes), `installable_in_sections` (wing, fuselage, horizontal_tail, vertical_tail, control_surface), `requires_access_hatch`. `component_type` is a closed Literal: servo, strobe_light, antenna, battery, flight_controller, other. There is no payload type, no connector standard, no mass range, no cell format.
* **The battery example is fuselage-only** (`installable_in_sections: [fuselage]`), but **nothing builds a bay in a fuselage**: `generate/components.py: integrate_components` raises `COMPONENT_NOT_FOR_WING` for anything without `wing`, and `app/main.py: create_design` rejects components on an EPP fuselage with `COMPONENTS_WING_ONLY`. So today a battery is a rule-file object that can never be installed; in practice the battery is a user-typed point mass.
* **Wing integration (print method)** [code]: `generate/components.py: integrate_components(parts, mesh, rs, R, info, placements, wing_no, solid)`. For each `Placement` (component id, span_frac, chord_frac, rotate_90, retention) it builds an envelope = body + keep-out zones + margin, checks it fits inside the skin-inset section at start/middle/end of the pocket (`COMPONENT_DOES_NOT_FIT`), clears the spar (`COMPONENT_HITS_SPAR`), sits in one segment away from joint bulkheads (`COMPONENT_ACROSS_JOINT`, `COMPONENT_NEAR_JOINT`), does not collide with other components (`COMPONENTS_COLLIDE`), cuts the pocket through the ribs and lower skin (the opening becomes the hatch), makes a separate hatch cover with the component's mounting holes, cuts a cable channel toward the root, adds the component and its screws as purchased parts, and supports snap-fit retention (`_plan_snap`, rule JNT-SNP-001). Failures are `GenerationError(code, message, hint)`; nothing is moved silently. This is the "auto re-solve": the section generator is re-run with the whole placement list.
* **Composite / foam_plastic** [code]: `generate/components_cf.py: integrate_components_cf` (same option format, host made of many parts), called from `composite_design.py` and `foam_design.py`.
* **EPP moulded** [code]: `generate/epp_design.py` parses `Placement`s for lifting surfaces only; fuselage sections are two EPP shells (`_fuselage_shells`) with no components.
* **Wing + fuselage joint** [code]: `generate/joint_wf.py` (seat pad, spar sleeve, bolt pattern); it calls `integrate_components` for the wing half only (line ~121).
* **Fuselage in print method** [code]: `generate/design.py` builds a fuselage barrel with frames/joints (`kind="fuselage"`), no spar, `mirror_factor` 1; no bay.
* **Assembly imports** [code]: `geometry/assembly.py` imports a multi-body STEP body by body (role proposals, mirror pairs, duplicates, capped interference `ING-INT-001`). Design generation refuses assemblies (`ASSEMBLY_NOT_SUPPORTED`). For the user's real 92-surface-body UAV the only possible bay/payload work is therefore **checking** (envelope against imported bodies) and flagging, never generating.

### 1.2 How a design version is regenerated from inputs

* A `Design` row (`app/db.py`) holds `options` (JSON: components, control_surfaces, quick_release, default_retention, technique_id, point_masses, printer/material ...), `ruleset_id` (content hash), `state` (DRAFT, CHECKED, IN_REVIEW, APPROVED, RELEASED, SUPERSEDED, WITHDRAWN), `summary`, `findings`, `parts` (`DesignPart`: mass, centroid, bbox, features with rule ids).
* A new version is made three ways, all copying `options` into a new `Design` with `previous_design_id` and queueing the `generate` job [code]: `POST /api/designs/{id}/components` (`app/main.py: design_set_components`), `POST /api/designs/{id}/control-surfaces`, and `POST /api/designs/{id}/new-version` (`app/release.py: new_version`, audited, the documented way to change an APPROVED/RELEASED version). Variants propagate shared inputs the same way (`variants/service.py: propagate`).
* The generators are pure functions of (confirmed upload, rule set, options); the uploaded geometry is never modified. Package files (design_document.md, bom, findings, assembly instructions, balance section) are written at generation (`export/package.py`, `export/documents.py`).

### 1.3 Point masses and balance

* `mass/balance.py` [code]: pure functions. `PointMass` (name, mass, position, optional box) is user-entered, **not mirrored**, stored in `Design.options["point_masses"]` via `PUT /api/designs/{id}/point-masses` (refused for APPROVED/RELEASED: `POINT_MASSES_LOCKED`). `mass_properties`, `evaluate` (rules `BAL-CG-001` CG envelope in % MAC, `BAL-MASS-001` max mass), `suggest` (move the battery or add ballast to reach the envelope; read-only), `balance_report`. Glue in `app/balance_service.py`. Findings carry rule ids.
* Wing MAC reference exists only for confirmed wings; for fuselage-only designs `wing_plan` returns "no wing MAC" and the %MAC check cannot run.
* A battery component placed in a wing is a purchased part with mass, so it already enters the CG through the parts; a battery typed as a point mass would double count. There is no link between "installed battery component" and "battery point mass" [code, inferred from `balance_service.design_balance`: parts and point masses are summed independently].
* **CG target feature** (`BAL-TGT-001`): committed in the separate worktree `/home/user/dronecad-cgtarget` (branch name not checked) (commit acbaf14, "Optional per-project design CG target"), not on `main`. It changes `mass/balance.py` (+~300 lines), `app/balance_service.py`, `app/db.py`, `app/main.py`, `config/rules/balance.yaml`, `rules/models.py`, `frontend/src/components/BalanceTab.tsx`, `CgTargetCard.tsx`, `guide/12-balance.md`. Everything in the plan that touches balance code must be built on top of it after it merges.
* Variants [code]: `variants/balance_plan.py` already does interval arithmetic for "one battery position that balances every variant" and reports the tray travel needed when no common position exists (`VAR-BAL-001`). The same arithmetic applies to a payload swap range.

### 1.4 Release and approval when a new version is made

[code] `app/release.py`. New version = new DRAFT `Design`; the old one keeps its state. When the new one is RELEASED, `release()` marks earlier RELEASED designs of the same upload as SUPERSEDED and writes a hash-chained audit event. Blockers are `fail_findings`, `stale_rules`, `placeholder_rules` (roles.yaml `waivable_blockers`). Release writes an immutable `ReleaseRecord` + ZIP with file hashes. **Gaps:** no record of *why* a version was made (no change-request object), no automatic warning that the previous released documents are now out of date between "new version created" and "new version released", no blocker for "open change request".

### 1.5 Variants

[code] `variants/*` (rules `VAR-*`): variant sets from one upload with shared inputs (components, control_surfaces, quick_release, default_retention, point_masses), drift detection (`VAR-SYNC-001`), interface identity checks (`VAR-IFC-*`, including `component_pockets`), per-variant comparison rows with mass / CG / cost deltas (`variants/compare.py: delta_table`). This is the closest thing to a comparison engine, but it compares *variants of one design against a reference variant*, not *design version N against N+1*. Reusable pieces: `propagation.diff` (option diffs), `compare.delta_table`, `interfaces.py` extraction.

### 1.6 Documents generated and their dependency on geometry

| Document / output | Where | Computed | Depends on |
|---|---|---|---|
| design_document.md, assembly instructions, nomenclature, BOM (csv/xlsx), findings.csv, print sheet, manifest.json | `export/documents.py`, `export/package.py` | at generation, stored in package; balance section refreshed on point-mass change and at export/release | parts, mass, findings, balance, rule set |
| balance.json / balance section | `app/balance_service.py: refresh_package` | on demand + refresh | parts, point masses, MAC |
| Production plan (DFM, cost, tooling EUR) | `dfm/plan.py`, `app/production_service.py` | on demand from the stored GLB | part geometry, volume, process choices |
| Moulding report, tooling list | `moulding/*`, `app/moulding_service.py` | on demand, cached by GLB + rules | part geometry (draft, undercuts), volume |
| CNC analysis / nesting | `cnc/*`, `app/cnc_service.py` | on demand | geometry of metal / plate parts |
| Quality plan, QC checkpoints | `quality/plan.py` | on demand | parts, characteristics, balance |
| Work instructions, fixtures | `workinst/plan.py`, `app/workinst_service.py` | on demand | parts, joints, rules |
| Variant matrix documents | `variants/compare.py` | on demand | variant designs |
| Release record + ZIP | `app/release.py` | at release, immutable | package file hashes |

Consequence: the on-demand documents (production, moulding, CNC, quality, work instructions) **follow a new design version automatically** because they are recomputed from its GLB. The package files and the **release record do not**: they are frozen, and nothing tells a user that a released document set no longer matches the latest version.

**Accepted choices do not carry over.** Moulding choices (`moulding_service.latest_choices(s, kind, tid)`), production assumptions (`ProductionAssumption`) and CNC choices are keyed by target id, i.e. by the specific design id. A new version starts with none of the pull-axis / ejection / process decisions a person accepted on version N. [code for the keying; the consequence is inferred] This matters for change requests: after a battery change, the 90 percent of the design that did not change would need its decisions re-entered. The comparison feature should list and offer to carry them over (by `part_no` where the part is unchanged).

Work instructions today mention the battery only as a generic final-assembly step (`config/rules/workinst.yaml` lines ~387, ~396: "Fit the flight battery and payload at their marked positions; balance on the CG stand"); there are no battery-bay or connector steps and no QC checkpoint for retention [code].

### 1.7 Rules files

[code] 18 top-level YAML files + components in `config/rules/`, each with a JSON Schema in `config/schemas/` (`rules/schemas.py: KIND_BY_FILE`), Pydantic model, loader wiring in `rules/loader.py` (`_MODEL_BY_KIND`, `OPTIONAL_FILES`, cross-file checks), field on `RuleSet` (`rules/ruleset.py`), `tests/test_rules_validation.py` rule-count assertion (`len(rs.rule_index) == 142 + 13 + 85 + ...` and per-file counts) and `tests/test_schema_drift.py` (schema property names equal model fields). New optional files are added this way (variants, workinst, techniques, epp, cnc were all added so). All values are PLACEHOLDER with unit suffixes (`_mm`, `_g`, `_pct`, `_count`).

---

## 2. Battery formats, sizes and mass (task B)

**Findings**

* Cylindrical cells: 18650 is nominally 18 mm x 65 mm, 21700 is 21 mm x 70 mm; the IEC-style names are rounded-up maxima (a "18 x 65" cell can be listed as 19/66 mm max) and dimensions vary by manufacturer, so the **cell datasheet** must set pack and holder dimensions. [web] https://www.batterydesign.net/battery-cell/formats/cylindrical-cells/21700-cylindrical-cells/ and https://www.batterydesign.net/battery-cell/formats/cylindrical-cells/18650-cylindrical-cells/
* A 6S4P Li-ion pack from 21700 cells (Molicel P42A, 16 800 mAh, 21.6 V nominal) is sold with a listed size of 128 x 84 x 72 mm (**vendor example**, not an authoritative size; pack size depends on BMS, wrap, connector and holder). [web] https://flasharmy.com.ua/en/akb-dlya-kopteriv-litakivbtry-6s4p-molicelinr21700-p42a
* Pack naming `nS mP`: n cells in series sets voltage (3.7 V LiPo nominal per cell as used in the existing placeholder `battery_4s_1500`: 14.8 V), m in parallel sets capacity. LiPo pouch packs for fixed wing commonly come as 3S to 6S; I did not find an authoritative source giving a "typical dimension range" for 3S-6S UAV LiPo, so the plan makes pack dimensions a **per-pack datasheet input**, never a derived or assumed value. [unverified as a general range]
* Mass: pack mass comes from the datasheet; a battery mass change moves the all-up mass and the CG, which `mass/balance.py` already handles. Placeholder numbers in the repo (4S 1500 mAh, 75 x 35 x 30 mm, 190 g) are examples only.
* Swelling: guidance sources say a puffed pack must be retired and not used [web] https://facilities.robotics.umd.edu/droneLab/safety/batteries.html . I found **no source giving a swelling clearance value** for a bay. The plan therefore adds a rule-driven `swell_allowance_pct` as an engineers' PLACEHOLDER, flagged as unverified. [unverified]
* Packs in cases/foam: one source advises that foam and plastic cases can spread a LiPo fire in storage [web] https://www.thedronegirl.com/2016/07/26/care-lipo-batteries/ . Relevance to this product: the EPP bay is foam around a battery; this is a **safety flag for engineers**, not something the software can resolve. [web, secondary]

**What this means for the software:** the battery must be a first-class, rule-file-defined object (dimensions, mass, cell format, S/P, connector, swell allowance, datasheet reference), with clearances and the bay derived from it by rule.

## 3. Battery bay design

**Findings**

* Retention: a strap (hook-and-loop or elastic) plus a non-slip pad is the common hobby/FPV pattern: the strap holds down, the pad stops lateral slide; straps stretch and wear, one retailer suggests inspecting every 20-30 flights (vendor guidance, not a standard). [web] https://www.unmannedtechshop.co.uk/blogs/knowledge-base/fpv-drone-battery-mounting-strap-pad-guide
* A fixed-wing incident report describes a battery that left its bay in flight and caused a hard landing because **bay dimensions varied between airframes** and the pack was fitted in the wrong orientation; it recommends clear visual cues for configuration. [web] https://chirp.co.uk/?p=28229 (CHIRP, summary via search; I did not open the full report). This supports two product features: the check "does the chosen pack fit this bay" (so a client's new pack is not silently put in an old bay), and keying/orientation marks plus a quality checkpoint.
* CG: battery fore/aft position is the usual trim adjustment; a pack that slides ~15 mm forward can make a small aircraft noticeably nose-heavy (anecdotal); trays that allow sliding are sold as a feature. [web] https://www.gator-rc.com/products/gator-f3a-battery-tray-kit-large
* Vibration isolation, ventilation, thermal clearance: **no authoritative source found.** [unverified]. EPP itself is a cushioning material (see section 8). The software can only keep clear zones and flag them.
* Connector access and hot-swap: no source found beyond general practice. [unverified]. The existing `connector_exit` (face, position, cable diameter, min bend radius) and `keep_out` zones already model the geometry side.

**Design rules the plan derives (all PLACEHOLDER, to be set by engineers):** minimum clearance around the pack on every face, swell allowance, retention type and strap slot size, connector access zone, vent opening area (flag only), maximum tray travel, minimum cable bend radius, harness slack.

## 4. Payload types and what a payload change does

Payload classes named by the user: EO/IR gimbals, mapping cameras, LiDAR, parachutes, drop mechanisms, comms relays. [unverified as a catalogue: I did not collect datasheet sizes; none are assumed.]

What a payload change moves in the airframe (engineering reasoning, not a sourced statement): mass (CG, all-up mass), volume (bay envelope), mounting pattern (plate and inserts), connector and power/data (harness, ESC/FC budget), field of view or antenna clearance (a keep-out zone through the skin or underside), centre of gravity along the payload's own offset (`cg_offset_mm`), and sometimes drag/aerodynamics and EMI (not analysed by the software).

Relevant protocols (they matter for the *interface definition*, not for CAD):

* **MAVLink Gimbal Protocol v2** and **Camera Protocol v2** define how a ground station or flight stack talks to gimbals/cameras (gimbal manager/device split, camera component ids 7-255, HEARTBEAT type MAV_TYPE_CAMERA). [web] https://mavlink.io/en/services/gimbal_v2.html , https://mavlink.io/en/services/camera.html . PX4 supports a subset in missions and does not drive cameras on flight-controller outputs through it. [web] https://docs.px4.io/main/en/camera/mavlink_v2_camera
* **Pixhawk Payload Bus (DS-014)**: an open standard defining a mechanical interface, electronics and a MAVLink-based camera protocol for payload interoperability. DS-017 is the *Radio Interface* standard, not the payload bus. Pin-level and connector part-number details **not verified**; read the PDFs in the Pixhawk-Standards repository. [web] https://github.com/pixhawk/Pixhawk-Standards , https://dronecode.org/announcing-the-pixhawk-payload-bus-open-standard/ , Auterion Skynode adapter documentation https://docs.auterion.com/hardware-integration/skynode/peripherals/pixhawk-payload-bus
* **Auterion / Skynode**: MAVLink routing and payload drivers on AuterionOS; I did not find a dedicated "Payload API" page. [web] https://docs.auterion.com/hardware-integration/auterionos-system-guide/mavlink-endpoints . A "Skynode Payload API" **could not be verified as a named standard**.
* **STANAG 4586** (NATO UAV control system interoperability) covers payload command and data (EO/IR, SAR, comms relay, stores) in its data link interface and defines interoperability levels. [web] https://en.wikipedia.org/wiki/STANAG_4586 . **STANAG 4817** could not be verified as a payload standard: a Fraunhofer INTERACT paper describes it as a Multi-Domain Control Station standard under development and not publicly available; the same group proposes SOSA (Sensor Open Systems Architecture) as a candidate for payload-carrier interoperability. [web] https://iosb.vorschau.ws.fraunhofer.de/content/dam/iosb/iosbtest/documents/projekte/interact/Interoperability%20Open%20Architecture%20of%20Unmanned%20Systems_final.pdf . **Do not claim STANAG 4817 as a payload interface.**
* These are *data/control* standards. None of the sources found defines a mechanical bay envelope for small fixed-wing UAVs. A company-defined payload interface is therefore required, optionally *declaring* which protocol a payload speaks (e.g. `mavlink_gimbal_v2`) as metadata. DroneCAD does not implement or test any of these protocols.

## 5. Swappable payload interfaces

**Findings**

* Mechanical examples found are patents and products, not standards: Picatinny-rail clamped plate plus release unit (US12084186B1), bayonet quick release for ducted-fan UAVs (Honeywell US8162263B2), attach-and-rotate clamp receiver (Freefly). Camera-style 1/4 inch and 3/8 inch mounting sizes are mentioned in patents. [web] https://patents.google.com/patent/US12084186 , https://patents.google.com/patent/US8162263 , https://www.bhphotovideo.com/c/product/1583041-REG/freefly_910_00626_toad_in_the_hole.html/overview . **No authoritative standard bolt pattern for small-UAV payload plates was found.** [unverified]
* Connectors: I could **not** find a source comparing Amphenol, Molex or Deutsch connectors for drones. [unverified] The plan treats the connector as a named, rule-file-defined item (id, mating family, keep-out for the mate/unmate path, bend radius), without recommending one.
* Power/data (CAN, UART, Ethernet): the Pixhawk Payload Bus is the only open reference found, see section 4. Choice of bus is a client/engineering decision; DroneCAD records it as interface metadata only.

**Concept for DroneCAD (not from a standard):** a *payload interface definition* written once in a rule file: mounting pattern (plate holes, fasteners), connector id and position, envelope, allowed payload mass range, allowed CG offset range, protocol tag. Any payload that claims this interface is checked against it; the airframe is checked once at min and max payload.

## 6. CG management across a payload swap

* Standard practice: define the CG envelope, then show the aircraft is inside it at the lightest and heaviest payload, using ballast or an adjustable battery position. `mass/balance.py: suggest` already proposes battery movement or ballast, and `variants/balance_plan.py` already computes the allowed interval for one battery position across several cases and the required tray travel (formula in its docstring, hand-checkable).
* For a swap range [m_min, m_max] at position x_p with CG offset c, the CG is linear in payload mass, so **checking the two end cases is sufficient for the CG-in-envelope question at a fixed payload position** (the CG is a mass-weighted mean, monotone in m for fixed positions). Intermediate payloads need no separate run. This is arithmetic, not a stability analysis. [reasoning, verified by hand against the balance.py formulas]
* "Stays in the envelope" in DroneCAD means exactly: CG within BAL-CG-001 (and the optional BAL-TGT-001 target), all-up mass under BAL-MASS-001, payload envelope within the bay with its clearances. It does **not** mean that stability, trim, stall speed, wing loading or flight performance are acceptable; those are flagged for engineers.
* Adjustable tray or ballast: kinematics (slot length, detents) and the required travel come from the interval arithmetic; the mechanism's strength is not analysed.

## 7. Engineering change management practice

* Practice found: a change request (ECR) proposes and records the reason, an engineering change order (ECO) authorises and tracks implementation; impact analysis covers assemblies, CAD models, drawings, BOMs, cost, manufacturing effects, schedule, compliance; change history must be kept. [web] https://www.autodesk.com/blogs/design-and-manufacturing/engineering-change-management-process/ , https://www.ptc.com/en/cad-software-blog/5-best-practices-to-follow-to-improve-engineering-change-management , https://www.solidworks.com/solution/engineering-change-management-best-practices-tools , https://www.advancedtech.com/blog/what-is-an-eco-in-manufacturing/ , https://blog.grabcad.com/?p=19541
* **Not found:** authoritative guidance on revision comparison, supersession rules and effectivity. [unverified]. The plan uses the repository's own model, which already has the key pieces: new versions with `previous_design_id`, supersession on release (`release.py`), hash-chained audit, separation of duties.
* Mapping to DroneCAD: ECR = a `ChangeRequest` record (reason, requested by, requested changes, base version); impact analysis = the comparison report; ECO = the approval of the new version through the existing release workflow; "redline" = a per-document list of what changed with before/after values; supersession = the existing SUPERSEDED state plus a list of released documents that must be reissued.

## 8. Manufacturing implications

* **EPP pocket tolerance and shrinkage.** Shape-moulded EPP has historically had difficulty holding tight dimensional tolerances compared to solid injection-moulded plastic (supplier claim of improving grades is unverified marketing). A plain moulded EPP part shrinks about 2 percent by volume after moulding (one supplier), and embedded plastic/metal inserts change shrinkage locally and can warp the part. Interference fits in EPP need care for mould tolerance and shrinkage; an alternative is to mould a groove and insert the part after moulding. [web] https://www.engineeredfoamproducts.com/news/expanded-polypropylene-epp-moulding-with-interference-fits-fasteners-and-fittings/ , patents (e.g. https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10703028). **No published tolerance values for battery pockets were found; they must come from the moulder's trial data.** DroneCAD already has `epp.yaml` (`EPP-*`) and moulding checks (`MLD-*`); a bay pocket needs a rule for pocket clearance that engineers set after a trial part.
* **Moulded bay insert / CNC mounting plate:** the bay tray or payload mounting plate is the natural CNC or injection-moulded part (CNC flat plates: `cnc/suggest.py` rule `CNC-CLS-001`). A swappable-interface plate is one part used by every payload variant and should be modelled once.
* **Tooling impact of a change:** a change that alters a moulded part's cavity means mould modification or a new tool. `moulding/tooling.py` already sizes the tool list per design; comparing the tool lists of N and N+1 gives the tooling delta. Cost of rework of an existing tool is **not** in any rule file today [code]; it is a decision for the user (section 9 of the plan).
* **Assembly work instructions and QC checkpoints:** need new steps and checkpoints for battery install, connector mating, strap retention and polarity/orientation keying, derived from the CHIRP incident above. No source gives acceptance values; they are PLACEHOLDER rule values.
* **Harness length, antenna clearance, EMI, thermal, ingress protection:** *Harness length* can be estimated geometrically from connector positions and bend radii (flag with slack, plus wire mass for the CG). *Antenna clearance* can be a keep-out zone check; *EMI*, *thermal*, *IP rating* (IEC 60529 defines the IP codes; I did not fetch it) cannot be analysed by the software and are **flag-only** with an engineers' checklist. Hot-swap battery: a use/ops concept, flag-only. [unverified: no source consulted for these]
* LiPo transport/storage safety (not design): [web] https://facilities.robotics.umd.edu/droneLab/safety/batteries.html

## 9. What I could not verify

1. Typical dimension ranges for 3S-6S LiPo packs and for the six payload classes (no authoritative table found). Do not hard-code any.
2. Swelling clearance for a battery bay, vibration isolation, ventilation, thermal clearance for UAV bays.
3. A standard mechanical payload plate bolt pattern for small UAVs; connector family comparison (Amphenol/Molex/Deutsch).
4. Pixhawk Payload Bus DS-014 pin-level detail and connector part numbers; whether a "Skynode Payload API" exists as a named API.
5. STANAG 4817 as a payload interface (evidence points to a control-station standard, unavailable publicly). NATO STANAG 4586 detail beyond summary pages.
6. Revision comparison / supersession / effectivity practice in the ECM literature.
7. EPP pocket tolerance values for battery pockets (only general shrinkage statements from suppliers).
8. IEC 60529 and any EMI standard (named from general knowledge, not fetched).
9. The full CHIRP report (only a search summary was available).
10. In this repository: whether moulding/production/CNC choices are carried over between versions anywhere (reading found only target-id keyed storage); `moulding/tooling.py` and `workinst` internals were read at header level only.

---

## 10. Gap analysis

Scope key: **AUTO** = integrate automatically (generate/compute, rule-checked, never silently altering the user's geometry), **FLAG** = flag and suggest only, **OUT** = out of scope.

| # | Area | What changes on a client change | Exists today (file) | Missing | Scope |
|---|---|---|---|---|---|
| 1 | Battery as an object | size, mass, S/P, connector, swell, CG offset | `components/battery_4s_1500.yaml`, `rules/models.py: Component` (dims, mass, cg_offset, connector_exit, keep_out) | cell format / S / P, connector id, swell allowance, datasheet ref, more pack files; link to point mass so the battery is not double counted | AUTO |
| 2 | Bay in wing | pocket size follows pack | `generate/components.py`, `components_cf.py`, `epp_design.py` (lifting surfaces) | battery type allowed in wing by rule; swell/ventilation/strap features; tray | AUTO |
| 3 | Bay in fuselage | most real battery/payload bays | `generate/design.py` (print fuselage barrel), `epp_design._fuselage` (two shells) | any component installation (`COMPONENT_NOT_FOR_WING`, `COMPONENTS_WING_ONLY`); bay, tray, hatch, retention | AUTO (print, EPP); FLAG on imported assemblies |
| 4 | Clearances | new pack or payload no longer fits | fit-in-section, spar, joint, collisions in `integrate_components` | rule-driven clearance set (swell, vent, connector access, harness, antenna); per-face report with "what no longer fits" | AUTO check, FLAG vent/thermal |
| 5 | Check bay against imported assembly | user's 92-body STEP | `geometry/assembly.py: interference` (capped, body-level) | envelope-vs-bodies check for a proposed bay | FLAG only (no generation, `ASSEMBLY_NOT_SUPPORTED`) |
| 6 | CG and mass | new mass/position | `mass/balance.py`, `balance_service.py`, `PUT point-masses`; CG target on branch `cgtarget` | automatic point-mass from installed battery/payload; before/after CG; target check (needs BAL-TGT-001 merged) | AUTO |
| 7 | Tray sliding range | CG trim after change | `variants/balance_plan.py` (interval arithmetic), `balance.suggest` | per-design travel needed vs tray travel allowed; tray geometry slots | AUTO compute; geometry AUTO in print/CNC plate, FLAG elsewhere |
| 8 | Payload interface | client's different payloads | nothing | interface definition file, payload type/class, mounting pattern, connector, mass and CG ranges, protocol tag | AUTO |
| 9 | Swap range check | lightest/heaviest payload | balance functions reusable | CG and mass at min and max payload, envelope/bay fit for biggest payload, ballast and tray travel needed | AUTO |
| 10 | Harness / cable length | longer runs, bend radius | `connector_exit` only; cable channel in wing | length estimate with slack, wire mass, bend-radius check | AUTO estimate; routing FLAG |
| 11 | Hatch access | battery changed in the field | wing hatch + cover + snap fit (`components.py`) | fuselage hatch, hot-swap access zone | AUTO (print, EPP); FLAG ops |
| 12 | Keep-out zones | antenna/FOV/connector | `KeepOut.zones` boxes (names only) | zone purpose (antenna, thermal, connector, FOV), interaction checks | AUTO box checks; effect on RF/thermal FLAG |
| 13 | Version comparison | what changed N to N+1 | `variants/compare.py` (variants only), `propagation.diff`, `app/impact.py` (rule-edit impact) | geometry/part/feature/mass/CG/cost/tooling diff between two versions | AUTO |
| 14 | Out-of-date documents | released docs no longer match | `release.py` supersede on release, `rules_stale` flags | per-document staleness vs newer version; reissue list; link from version to reason | AUTO |
| 15 | Change request record | reason, who, base version | `new_version` audit event; `previous_design_id` | ChangeRequest record, status, approvals via existing workflow, optional release blocker | AUTO |
| 16 | Carry-over of accepted choices | 90 percent of design unchanged | choices keyed by design id (`moulding_service.latest_choices`, `ProductionAssumption`) | carry choices to N+1 for unchanged `part_no`, list the rest | AUTO (offer, person confirms) |
| 17 | Moulding / tooling impact | cavity change = mould rework | `moulding/tooling.py` per design | tool list delta N vs N+1, flag tools whose parts changed; rework cost rule | AUTO delta; cost = user decision |
| 18 | DFM / CNC | new plate, insert | `dfm/plan.py`, `cnc/*` | nothing structural; new parts flow through; payload plate classification check | AUTO (existing) |
| 19 | Work instructions / quality | new install steps, keying | `workinst/plan.py`, `quality/plan.py`, 2 generic battery lines in `workinst.yaml` | battery/payload steps, connector mating, orientation/keying checkpoint, pull/retention check (values PLACEHOLDER) | AUTO steps from rules |
| 20 | EPP pocket tolerance | pocket vs pack | `epp.yaml`, `moulding.yaml` | pocket clearance/shrinkage rule from trial data | AUTO check against rule; value from engineers |
| 21 | Structure at mounts | heavier payload loads the mount | none (rule checks only) | none | FLAG ("not analysed") |
| 22 | Thermal, vibration, EMI, IP, aerodynamics | everything above | none | none | FLAG checklist, **OUT of scope for analysis** |
| 23 | Payload protocol / electrical bus | CAN/UART/Ethernet, MAVLink | none | metadata tag only | FLAG; **OUT** (no protocol implementation) |
| 24 | Flight performance, regulation | heavier or different aircraft | none | none | **OUT** (not an airworthiness tool) |

---

## 11. Source list

* https://www.batterydesign.net/battery-cell/formats/cylindrical-cells/21700-cylindrical-cells/
* https://www.batterydesign.net/battery-cell/formats/cylindrical-cells/18650-cylindrical-cells/
* https://flasharmy.com.ua/en/akb-dlya-kopteriv-litakivbtry-6s4p-molicelinr21700-p42a (vendor)
* https://facilities.robotics.umd.edu/droneLab/safety/batteries.html
* https://www.thedronegirl.com/2016/07/26/care-lipo-batteries/
* https://www.unmannedtechshop.co.uk/blogs/knowledge-base/fpv-drone-battery-mounting-strap-pad-guide (retailer)
* https://www.gator-rc.com/products/gator-f3a-battery-tray-kit-large (vendor)
* https://chirp.co.uk/?p=28229 (incident report summary)
* https://mavlink.io/en/services/gimbal_v2.html , https://mavlink.io/en/services/camera.html , https://docs.px4.io/main/en/camera/mavlink_v2_camera , https://ardupilot.org/dev/docs/mavlink-gimbal-mount.html
* https://github.com/pixhawk/Pixhawk-Standards , https://dronecode.org/announcing-the-pixhawk-payload-bus-open-standard/ , https://docs.auterion.com/hardware-integration/skynode/peripherals/pixhawk-payload-bus , https://docs.auterion.com/hardware-integration/auterionos-system-guide/mavlink-endpoints
* https://en.wikipedia.org/wiki/STANAG_4586 ; Fraunhofer INTERACT paper (URL in section 4)
* https://patents.google.com/patent/US12084186 , https://patents.google.com/patent/US8162263 , Freefly Toad in the Hole product page (URL in section 5)
* https://www.engineeredfoamproducts.com/news/expanded-polypropylene-epp-moulding-with-interference-fits-fasteners-and-fittings/ , https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/10703028
* https://www.autodesk.com/blogs/design-and-manufacturing/engineering-change-management-process/ , https://www.ptc.com/en/cad-software-blog/5-best-practices-to-follow-to-improve-engineering-change-management , https://www.solidworks.com/solution/engineering-change-management-best-practices-tools , https://www.advancedtech.com/blog/what-is-an-eco-in-manufacturing/ , https://blog.grabcad.com/?p=19541

---

## 10. Fuselage canopy / access hatch (added 2026-12-02, user requirement)

**User requirement:** every drone fuselage normally has a canopy (access hatch / removable top cover) to reach the avionics and swap batteries; the app must generate it whenever it works on fuselage design.

### 10.1 What exists today (read from the code)

* **No fuselage canopy exists.** `grep` for "canopy" across `backend/dronecad` finds nothing in generators; `generate/design.py` fuselage branch (`kind == "fuselage"`) builds a segmented barrel with frames and joints, no opening. `generate/epp_design.py: _fuselage` makes only two solid-less left/right EPP shells split on the vertical centre plane (`fuselage_parting: vertical_centre`, `fuselage_wall_mm`), no opening, no cover. `generate/quick_release.py` is wing-only (`kind == "wing"` check in `design.py`).
* **One narrow hatch exists:** `JNT-ACC-001` (`config/rules/joints.yaml`, `access_hatch`, `applies_to: wing_fuselage`; model `AccessHatch` in `rules/models.py`) built by `generate/joint_wf.py: _build_access_hatch`: a small opening in the **fuselage top skin over the tool-free wing root pin**, opening = pin head + 2 x `hand_clearance_mm`, flush printed cover in a recess, M2 screws into a printed frame. It exists **only** when a wing-fuselage joint with the tool-free root pin (`JNT-QR-002`) is generated; `joint_wf.py` line ~560 states that "an access hatch or canopy opening in the fuselage is NOT generated" without that rule. It is not sized from batteries or avionics.
* **Component hatches are wing-only:** `generate/components.py` (print wings: pocket through the lower skin becomes the hatch, separate cover with mounting holes, screws or snap `JNT-SNP-001`) and `components_cf.py` (laminate hatch retention `JNT-HCH-001`). `AWC-HAT-001` (airworthiness check `access_hatch`) already lists `applies_to_sections: [wing, fuselage]` but the fuselage has nothing to satisfy it except the root-pin hatch. Quality code (`quality/characteristics.py`, `stacks.py`) already measures `hatch_cover` outline and opening fit, so a canopy part with a `hatch_cover` feature would be picked up. Work instructions have a `hatch` step kind.
* **Conclusion:** the only fuselage hatch today is the small root-pin one; there is no canopy, no battery/avionics access opening, no latch or seal feature, in either the print or the EPP path.

### 10.2 Canopy and hatch designs found (research; evidence is mostly hobby and patent level)

Sources are mostly hobbyist forums and a few patents; no engineering standard for canopies on 5-35 kg UAVs was found. **No quantitative latch loads or sizes were found.**

* **Magnets**: the most common canopy hold in RC use; reports of pull-out of glued magnets in EPP and advice to use foam-safe adhesive, spread the load, and combine magnets with a mechanical stop (peg on the windward side, detent on the other) [https://www.rcuniverse.com/forum/tips-techniques-180/6424318-magnets-hatches.html, https://diydrones.com/profiles/blogs/easystar-mods-magnetic-canopy, https://www.rcuniverse.com/forum/3d-flying-82/319952-hows-your-hatch-latched.html]. Anecdotal (e.g. "over 200 flights"), not engineering data.
* **Spring / hook-and-latch**: commercial spring canopy latches exist; one forum notes a spring latch can let the hatch chatter at some rpm, and a dowel at the front plus a latch at the rear avoids loose bolts [https://www.rcuniverse.com/forum/2645876-canopy-cockpit-%22quick-release-latches%22.html, https://www.rcuniverse.com/forum/rc-scale-aircraft-169/4811737-making-latch-canopy.html].
* **Screws / inserts**: soft balsa is a poor place for blind nuts; use ply or a printed boss (forum guidance) [same RCU threads]. The repo's own hatch retention (`JNT-HCH-001`, `JNT-ACC-001`) uses screws into a frame or doubler.
* **Quarter-turn / cam latches**: aerospace-style quarter-turn fasteners (Dzus/Camloc-type) are the obvious field-quick option; **no source with load or size data was retrieved** (search returned UAV battery-latch patents only, e.g. a rotating-flange battery latch US 11787564 via https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/11787564). [UNVERIFIED]
* **Hinged vs fully removable**: hinged keeps the canopy attached (no loss in the field) but needs a hinge and a side; fully removable is simpler, lighter, and is what the magnet/peg systems use. No comparison source found; both are listed as options.
* **Hot-swap payload systems** that call out tool-free module swaps exist (see CONNECTORS_RESEARCH section 4), but the canopy-specific design is not described.
* **Sealing, drip lip (flag only)**: generic enclosure guidance: a static gasket in a groove compressed by a protruding lip (an H-gasket example on a drone airframe), the IP class is capped by the weakest entry (cables, connectors), use a drip loop before cable entries, gaskets age and must be inspected, flatness must not intersect the groove [https://www.fictiv.com/?p=2118, https://www.solidshell.co/us/categories/ip-waterproof-enclosures-124]. No UAV-specific groove dimension or IP target was found; values come from a gasket supplier, flagged for engineers.
* **Structural**: a cutout in a shell loses stiffness; NASA tests of composite shells with large cutouts retained about 91% axial stiffness and 85% buckling load of the uncut shell, and reinforcement (edge frames, sills, doublers) is the traditional fix, but more reinforcement is not always better [https://ntrs.nasa.gov/api/citations/20150005709/downloads/20150005709.pdf, https://ntrs.nasa.gov/api/citations/20140007301/downloads/20140007301.pdf, https://ntrs.nasa.gov/api/citations/20040112013/downloads/20040112013.pdf]. These are large composite fuselage test shells, **not** small EPP/printed UAV fuselages; the numbers are not transferable and the software does no structural analysis. It is an engineer's flag (opening position vs frames, the load path, torsion).
* **Split-line placement, opening vs envelope, finger clearance, EPP vs printed vs composite canopy, retention in flight**: no sources found beyond the above hobby practice. These are rule values and checks the engineers must set (placeholders); in flight the retention must hold under suction, vibration and a crash; a canopy that comes off is a flight-safety item (compare the CHIRP report in section 3 of battery retention) and so must carry a positive mechanical retention plus a pre-flight inspection checkpoint.
* **Material path**: print first (printed canopy and rim to prove fit and latch), then EPP (the canopy cut from or moulded as a separate part, or a printed/composite cover over an EPP fuselage), consistent with decision 3.

### 10.3 Consequence for the plan

The plan (section 12) adds a **canopy generator** work package, because without it a battery bay (WP-B) is unreachable in the field and the swap-by-default requirement cannot be satisfied.
