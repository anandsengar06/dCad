# Late client change requests: build plan

Status: plan, 2026-12-02, branch `changereq`. Documents only; no product code yet. Evidence and gap table: `docs/CHANGE_REQUESTS_RESEARCH.md` (read it first; "section N" below refers to it).

**Scope of the three approved features**

1. **Battery and payload bay generator**: given a battery/payload (size, mass, wanted position) build or resize the bay, check clearances and CG, flag what no longer fits.
2. **Swappable payload mode**: define a payload interface once (mounting pattern, connector, mass range); check CG at lightest and heaviest payload and whether the airframe stays in the envelope across the swap.
3. **Change-request comparison**: version N vs N+1: what changed in geometry, mass, CG, cost, and which released documents are now out of date.

**Non-negotiables carried through every work package** (from ARCHITECTURE.md): deterministic pure functions; every finding has a `rule_id`; the uploaded geometry is never modified (generated parts of a *new design version* may change, and the old version stays); invalid rule files never used; human approval before release (no new path releases anything); rule-checked is not structural analysis is not airworthiness (every new report carries the standard disclaimer; structural, thermal, EMI, vibration, IP and aerodynamic effects are **flags**, never analysed); SI internally with `_mm/_g/_pct/_count` suffixes in rules; fail loudly with CODE + message + hint. All new rule values are **PLACEHOLDER**.

---

## 1. Architecture of the addition

```
rules (3 new YAML files + component extension)
   payload_bays.yaml        PBY-*   bay design rules (clearances, swell, retention, vent flag, harness, tray travel)
   payload_interfaces.yaml  PIF-*   swappable payload interface definitions + swap-check rules
  connectors.yaml          CON-*   connector catalogue (fit geometry + ratings metadata; see docs/CONNECTORS_RESEARCH.md section 6)
  fitcheck.yaml            FIT-*   fit-check print and gauge rules (section 11)
   changereq.yaml           CHG-*   comparison tolerances, document dependency map, release blocker policy
   components/*.yaml        CMP-*   extended Component: pack/payload metadata (backward compatible: new fields optional)

pure modules (no I/O, deterministic)
   backend/dronecad/bay/        sizing.py clearance.py harness.py tray.py     (WP-B)
   backend/dronecad/payload/    swap.py interface.py                          (WP-C)
   backend/dronecad/changereq/  diff.py docs.py carry.py                      (WP-D)

services + routes (installed with one line, same pattern as moulding_service.install / install_release)
   app/bay_service.py  app/payload_service.py  app/changereq_service.py

generators (geometry, hot files, WP-B only)
   generate/bay_fuselage.py  (print fuselage bay + tray + hatch), generate/bay_epp.py (EPP shells), hooks in design.py / epp_design.py
```

Reuse, do not rewrite: `mass/balance.py` (`MassItem`, `mass_properties`, `evaluate`, `suggest`), `variants/balance_plan.py` (interval arithmetic), `variants/compare.py` (delta helpers), `variants/propagation.py` (`diff`, `canonical`, `sha`), `generate/components.py` (pocket, hatch, snap), `app/release.py` (`new_version`, supersede), `dfm/plan.py`, `moulding/tooling.py`.

### Key design decisions in the plan

* **A battery or payload is installed as a component**, so its mass enters the CG through the parts exactly like a servo does. The user-typed point mass for the battery becomes unnecessary for designs that have an installed battery; the balance report gets a finding `balance.battery_double_count` (WARN) when both exist (check by name and by position overlap). This avoids double counting; it does not change old designs.
* **Imported assemblies (e.g. the 92-body STEP) are check-only.** The bay check takes a proposed envelope and reports interference/clearance against the imported bodies using the existing interference machinery. No geometry is generated into an assembly.
* **Changes are made as a new design version, never in place** (matches `new_version`). A "change request" wraps that: it records the reason and the requested option patch, creates version N+1 from N with the patch, runs the comparison, and shows the document staleness list.
* **Everything the software cannot analyse is emitted as an engineers' checklist item** (rule id `PBY-FLG-*`, status WARN or INFO), never as PASS.

---

## 2. Rule files and rule ids (all PLACEHOLDER, unit-suffixed)

All files start `# PLACEHOLDER EXAMPLE VALUES - NOT ENGINEERING DATA.`, have `meta` with `status: PLACEHOLDER`, JSON Schemas in `config/schemas/<name>.schema.yaml` (YAML-written, `$id` registered), Pydantic models, optional-file wiring (absent file = feature answers `*_RULES_MISSING`, never a silent default).

### 2.1 `config/rules/payload_bays.yaml` (WP-A)

| rule_id | content (fields, all PLACEHOLDER) |
|---|---|
| PBY-CLR-001 | `min_clearance_mm` per face group (side, top, bottom, fore, aft), `epp_pocket_clearance_mm` (set after a trial part, section 8), `print_pocket_clearance_mm` |
| PBY-SWL-001 | `swell_allowance_pct` by cell format (pouch, cylindrical) applied to pack thickness/length; flag only, not a safety claim |
| PBY-RET-001 | retention choices (`strap`, `strap_pad`, `latch`, `screws`), strap slot width/thickness, pad thickness, orientation key feature size |
| PBY-VNT-001 | `vent_open_area_min_pct` of bay face; **flag-only** (checks the geometry opening, never the thermal result) |
| PBY-CON-001 | connector access zone depth/width in front of `connector_exit`; mate/unmate path clearance |
| PBY-CBL-001 | `slack_pct`, `min_bend_radius_factor`, wire mass per metre `wire_mass_g_per_m` by gauge class, `max_run_mm` |
| PBY-TRY-001 | `max_tray_travel_mm`, slot width, detent pitch `detent_pitch_mm` |
| PBY-HAT-001 | fuselage hatch: opening margin, cover thickness, retention (reuses `JNT-SNP-001` rule when `snap`) |
| PBY-ANT-001 | antenna clearance zone sizes by antenna component (box), keep-out against metal/carbon parts (flag) |
| PBY-FLG-001..006 | checklist items always emitted: structure at mounts, vibration, thermal, EMI/ingress (IP), aerodynamic effect of FOV openings, battery fire containment (text + required sign-off role) |

### 2.2 `config/rules/payload_interfaces.yaml` (WP-A)

| rule_id | content |
|---|---|
| PIF-DEF-001 | interface definitions list: `id`, `display_name`, `mounting_pattern` (plate envelope, holes u/v, diameter, fastener id), `connector_id`, `connector_position`, `envelope` (max L/W/H), `mass_range_g` (min/max), `cg_offset_range_mm`, `protocol_tag` (free string, metadata only: e.g. `mavlink_gimbal_v2`, never implemented), `bus_tag` |
| PIF-SWP-001 | swap check policy: which loads are checked (min, max, and each named candidate), required PASS set, tolerance on envelope; which extra checks fire for a swap (bay fit of the largest envelope, mass limit) |
| PIF-BAL-001 | ballast policy: `allow_ballast`, `max_ballast_g`, ballast position rules; `tray_may_move` |
| PIF-CMP-001 | compatibility: a payload component declares `interface_id`; mismatch of pattern/connector is FAIL |

### 2.3 `config/rules/changereq.yaml` (WP-A)

| rule_id | content |
|---|---|
| CHG-TOL-001 | comparison tolerances: `part_volume_tol_pct`, `part_position_tol_mm`, `mass_delta_warn_pct`, `cg_delta_warn_pct_mac` |
| CHG-DOC-001 | **document dependency map**: for each document id (design_document, bom, findings, balance, assembly_instructions, production_plan, moulding_report, tooling_list, cnc_report, work_instructions, quality_plan, release_record, variant_matrix) the inputs it depends on (`geometry`, `mass`, `cg`, `materials`, `point_masses`, `components`, `rules`, `process_choices`). A document is OUT OF DATE when any input it depends on changed between versions. Engineers own the map |
| CHG-REL-001 | optional release blocker: `block_release_with_open_change_request` (bool); waivable list (touches `roles.yaml`, see risks) |
| CHG-CAR-001 | carry-over of accepted choices: which stores (`moulding`, `production`, `cnc`) may be carried to N+1 for unchanged part numbers; require person confirmation |
| CHG-TLG-001 | tooling rework policy: `tool_rework_cost_eur_by_family` (**PLACEHOLDER; user decision**, section 6), flags tools whose parts changed |

### 2.4 Component extension (WP-A)

Add **optional** fields to `rules/models.py: Component` and `config/schemas/component.schema.yaml` (backward compatible; existing 6 files unchanged and still valid):

```
battery:  {cell_format: pouch|cylindrical, chemistry: lipo|liion, cells_series_count, cells_parallel_count, nominal_voltage_v,
           capacity_mah, max_continuous_a, swell_group: pouch|cylindrical, datasheet_ref}
payload:  {payload_class: eo_ir_gimbal|mapping_camera|lidar|parachute|drop_mechanism|comms_relay|other, interface_id,
           mass_min_g, mass_max_g, cg_offset_range_mm, protocol_tag}
connector: {id, family, mate_clearance_mm}      # `id` must exist in connectors.yaml (CON-*); no recommendation of a family
                                                  # battery/payload may list several (e.g. power + data): `connectors: [{id, role: power|data, ...}]`
```

and extend the `component_type` Literal with `payload`. **Contract:** `mass_g` stays the nominal mass; `payload.mass_min_g/mass_max_g` bracket it. The `battery_4s_1500` example gets the new fields filled with placeholder values; add placeholder components for 3S, 6S pouch and a 6S4P 21700 pack (dimensions marked PLACEHOLDER; the vendor example of 128 x 84 x 72 mm may be used only as an illustrative placeholder, section 2) and one placeholder per payload class. These files are examples, **not** datasheets.

### 2.5 Wiring checklist for each new file (WP-A does all three)

1. `config/rules/<file>.yaml` + `config/schemas/<file>.schema.yaml`.
2. `rules/<name>_model.py` (Pydantic, `Strict`, `Rule` base, unit-suffixed fields) + `run_<name>_crossrefs`.
3. `rules/schemas.py: KIND_BY_FILE`; `rules/loader.py: _MODEL_BY_KIND`, `OPTIONAL_FILES`, cross-ref call, `RuleSet(...)` field; `rules/ruleset.py` dataclass field (`bay`, `payload_if`, `changereq`).
4. Cross-file checks: `PIF` connector ids exist in the component `connector` ids; component `interface_id` exists; `PBY-TRY-001.max_tray_travel_mm` is not larger than the envelope; `CHG-DOC-001` document ids are the known list; fastener ids exist in `joints.yaml`; `PBY-HAT-001` snap rule exists.
5. Tests: `tests/test_rules_validation.py` rule-count line (`len(rs.rule_index) == ... + N`) and a per-file count assertion; `tests/test_schema_drift.py` pairs; sample bad files that must be rejected with a specific message.
6. `docs/DATA_MODEL.md` and `docs/ARCHITECTURE.md` module map updated (WP-F).

Count contract (to be asserted): payload_bays 15, payload_interfaces 4 + one per defined interface rule id if interfaces carry ids (decide in WP-A; assertion written by WP-A, **not** guessed here), changereq 5. Existing total `142 + 13 + 85 + ...` is extended by the new total.

---

## 3. Work packages

Dependency order: **WP-0 (merge CG target) -> WP-A (rules) -> WP-B, WP-C, WP-D in parallel -> WP-E (UI) and WP-F (integration, docs)**. WP-B..D code against WP-A's merged models; before WP-A merges they may use test fixtures that build the models directly.

> **Print-first update (decision 3):** WP-B2 (print) is built and fit-checked before WP-B3 (EPP). A new package **WP-P** (fit-check print and gauges, section 11) is added; WP-A also owns `connectors.yaml` and `fitcheck.yaml`. See section 11.5 for the revised dependency order.

### WP-0. Merge the CG target branch (not a build item)
`/home/user/dronecad-cgtarget` commit acbaf14 (BAL-TGT-001) must land on `main` before WP-B2 and WP-C start (they extend `balance.py` consumers). Owner: user/integrator. Files: none of ours.

### WP-A. Rules, schemas, component objects (small, serial, first)
Branch `cr/rules`. **Owns exclusively** (shared files, so only this branch edits them):
`config/rules/payload_bays.yaml`, `payload_interfaces.yaml`, `changereq.yaml`, `config/rules/components/*` (new files + edit `battery_4s_1500.yaml`), `config/schemas/payload_bays.schema.yaml`, `payload_interfaces.schema.yaml`, `changereq.schema.yaml`, `component.schema.yaml`, `backend/dronecad/rules/payload_bays_model.py`, `payload_interfaces_model.py`, `changereq_model.py` (new), and edits in `rules/models.py` (Component), `rules/schemas.py`, `rules/loader.py`, `rules/ruleset.py`, `rules/crossrefs.py` (if used), `tests/test_rules_validation.py`, `tests/test_schema_drift.py`, `tests/test_rules_bay.py` (new). Exit: all existing tests pass; new files validate; bad samples rejected; `GET /api/components` exposing the new metadata is a one-line change in `app/main.py: list_components`, made by WP-F. Risk: closed `component_type` Literal also appears at `models.py:337` (`positive_clamp_component_types`); extend consistently.

### WP-B. Battery and payload bay generator (feature 1)
Branch `cr/bay`. Three sub-steps, each independently mergeable:

* **B1 sizing and check (no geometry).** New `backend/dronecad/bay/sizing.py` (pack/payload + rules -> required bay envelope: body + swell + clearances + connector zone + harness + tray travel), `clearance.py` (envelope vs a section polygon / vs imported bodies: per-face margins, `what_no_longer_fits` list with before/after), `harness.py` (length estimate from connector exits and bend radii, wire mass), `tray.py` (travel needed from balance interval arithmetic, reusing `variants/balance_plan.py`). Service `app/bay_service.py` + `install(app, ...)`: `POST /api/designs/{id}/bay/check` (body: component_id, position mm, rotation), `POST /api/uploads/{id}/bay/check` (assembly import: check-only). Returns findings (PBY-* rule ids), CG before/after via `mass.balance`, the checklist `PBY-FLG-*`. Tests `tests/test_bay_check.py`, `test_bay_harness.py`, `test_bay_tray.py` with hand-calculated cases. **Highest value and lowest risk: build first.**
* **B2 fuselage bay in the print method.** New `generate/bay_fuselage.py`: cuts a pocket in the generated fuselage barrel between frames, adds tray, strap slots, orientation key, hatch opening and cover (reusing `components._plan_snap` / screw frame code by import, not by copying), cable channel, parts and features carry `PBY-*` rule ids. Minimal hook: where `design.py` handles `kind == "fuselage"`, call `integrate_bay(...)` (a 3-line insertion; WP-B owns `design.py`'s fuselage branch and the `create_design` option plumbing in a new helper). `COMPONENT_NOT_FOR_WING` stays for wings; fuselage uses the new path.
* **B3 EPP and composite/foam (starts only after the print bay of B2 has a recorded fit-check PASS, section 11).** `generate/bay_epp.py` for `_fuselage_shells` (pocket in both shells, pocket clearance from PBY-CLR-001, hatch as separate part or post-mould insert option, section 8), and wing battery bays through the existing `integrate_components` (rule change only: allow battery in `wing`). Remove `COMPONENTS_WING_ONLY` for fuselage only when B3 is done.

WP-B owns: `backend/dronecad/bay/*`, `generate/bay_fuselage.py`, `generate/bay_epp.py`, `app/bay_service.py`, `tests/test_bay_*.py`; edits (small, listed, exclusive to this branch): `generate/design.py` (fuselage branch), `generate/epp_design.py` (`_fuselage`), `generate/components.py` only to expose helpers (no behaviour change). **Not** `app/main.py`: its only change is the one-line `install_bay(app, ...)` made by WP-F.

### WP-C. Swappable payload mode (feature 2)
Branch `cr/swap`. New `backend/dronecad/payload/interface.py` (interface vs payload compatibility, PIF-CMP-001), `swap.py`: for a design with an installed (or proposed) payload bay and a payload set (interface id + candidates, or min/max range): CG %MAC and total mass at m_min, m_max (and each named candidate), per-case findings (BAL-CG-001, BAL-TGT-001 when present, BAL-MASS-001), allowed payload mass interval at the bay position (inverse of the CG formula, hand-checkable like `balance_plan.plan`), ballast needed (`balance.suggest`), tray travel needed, bay fit of the largest envelope, interface mismatch FAILs. The end-case argument: CG is a monotone function of payload mass at fixed positions, so min and max suffice (section 6). Stored as `Design.options["payload_set"]` (JSON, no DB migration), changes create a new version like components do. Service `app/payload_service.py`: `GET/PUT /api/designs/{id}/payload-set`, `GET /api/designs/{id}/payload-swap` (report JSON/MD/CSV). Tests `tests/test_payload_swap.py`, `test_payload_interface.py`.
Owns: `backend/dronecad/payload/*`, `app/payload_service.py`, `tests/test_payload_*.py`. Reads (does not edit) `mass/balance.py`; the CG-target adaptations are read through the public report dict.

### WP-D. Change-request comparison (feature 3)
Branch `cr/compare`. 
* `changereq/diff.py`: pure comparison of two design snapshots (design row dict + parts list + balance report + production cost + tooling list): parts added/removed/changed by `part_no` (volume, bbox, centroid, mass, material, process, features by `rule_id`, tolerances from CHG-TOL-001), options diff (reuse `variants.propagation.diff`/`canonical`), findings delta (new FAIL/WARN, resolved), mass, CG and %MAC delta, cost and tooling delta (reuse `dfm/plan.py` via `production_service.design_parts` and `moulding/tooling.py`, tool sets compared by their part membership), interface identity changes (reuse `variants/interfaces.py`).
* `changereq/docs.py`: apply the CHG-DOC-001 dependency map to the diff -> for every document: UP TO DATE / OUT OF DATE (reason: which input changed, with rule id), and "released documents to reissue" for the RELEASED version N (from its `ReleaseRecord` file list).
* `changereq/carry.py`: list accepted moulding/production/CNC choices of N that apply unchanged to N+1 (same `part_no`, geometry within tolerance) for a person to confirm and copy (`POST .../carry-choices`, who/when recorded); never automatic.
* DB (`app/db.py` is shared: WP-D owns the single edit): new tables `change_requests` (id, project_id, base_design_id, new_design_id nullable, title, reason, requested_by, requested_at, status OPEN/ANALYSED/IMPLEMENTED/CLOSED, patch JSON, comparison_sha) and `change_request_events` (append-only: who/what/when). `create_all` creates new tables, so `_migrate` needs no change. Audit via `app/audit.py`.
* Service `app/changereq_service.py`: `POST /api/designs/{id}/change-requests` (reason + option patch -> creates N+1 using the same code as `release.new_version`, queues generate), `GET /api/change-requests/{id}`, `GET /api/designs/{a}/compare/{b}` (JSON, MD, CSV, and a `redline.md` with before/after), `GET /api/change-requests/{id}/documents`. **Optional (phase 2): release blocker `open_change_request`** (`release.py` `Blocker` Literal and `roles.yaml` waivable list; hot file, so deferred and isolated in its own PR).
* Tests: `tests/test_changereq_diff.py`, `test_changereq_docs.py`, `test_changereq_api.py` (battery change end to end: version N released, change request creates N+1, report lists the 4 expected stale documents; hand-checkable numbers).
Owns: `backend/dronecad/changereq/*`, `app/changereq_service.py`, `app/db.py` additions only, `tests/test_changereq_*.py`. Does **not** touch `variants/*` (reads only).

### WP-E. Frontend
Branch `cr/ui`, starts when API shapes are agreed (types drafted from the plan in parallel with B-D, final after). Owns new files only: `frontend/src/bayApi.ts`, `payloadApi.ts`, `changeReqApi.ts`, `components/BayTab.tsx`, `PayloadSwapTab.tsx`, `ChangeCompare.tsx`, `pages/ChangeRequest.tsx`, styles in a new `components/changereq.css`. Screens: **Bay** (choose pack/payload, position, see required envelope, per-face margins, "what no longer fits", CG before/after, tray travel, checklist), **Payload swap** (interface, candidates, min/max table with CG bar across the envelope, ballast/tray suggestion), **Change request** (reason, requested change form, side-by-side N vs N+1: geometry (parts table with status chips), mass/CG/cost/tooling deltas, document staleness table with "reissue" column; the standard disclaimer; `Approvals` link). Reuses `Planform.tsx`, `BalanceTab.tsx` visual components.

### WP-F. Integration, docs, guide (last, owns all shared files)
Branch `cr/integrate`. Owns: the one-line `install_bay/install_payload/install_changereq(app, ...)` calls in `app/main.py`; route/tab registration in `frontend/src/App.tsx`, `pages/Project.tsx`, `pages/DesignWorkspace.tsx`; `frontend/src/guide/sections.ts` and new guide sections `27-battery-and-payload-bays.md`, `28-swappable-payloads.md`, `29-change-requests.md` (written from each WP's fragment in `docs/fragments/` not committed to main); `docs/ARCHITECTURE.md`, `DATA_MODEL.md`, `BUILD_PLAN.md`, `USER_GUIDE.md`, new `docs/CHANGE_REQUESTS.md` (user-facing, supersedes this plan once built); updates to `workinst.yaml` steps (see WP-G) and cross-feature end-to-end test `tests/test_changereq_e2e.py`.

### WP-G. Downstream documents for batteries and payloads (parallel with B-D after WP-A)
Branch `cr/downstream`. Owns `config/rules/workinst.yaml` (new WI-* ids for battery install, connector mating, strap, orientation key, payload plate), `config/rules/quality.yaml` (QLT-* checkpoints: orientation/keying check, retention check, harness continuity, balance weigh-in against the swap envelope; **values PLACEHOLDER**), the related schemas/models additions in `rules/workinst.py`, `rules/quality_model.py`, `workinst/*`, `quality/*` where steps are built from installed components, and `tests/test_workinst.py`, `tests/test_quality.py` (count assertions updated). Steps are generated only when a battery/payload component is installed. This is the only WP that edits those two existing rule files; WP-A does not.

### File ownership matrix (no two branches edit the same file)

| File area | Owner |
|---|---|
| `config/rules/{payload_bays,payload_interfaces,changereq}.yaml`, schemas, `rules/*_model.py`, `loader.py`, `schemas.py`, `ruleset.py`, `models.py`, component files | WP-A |
| `bay/*`, `generate/bay_*.py`, `design.py` fuselage branch, `epp_design.py` `_fuselage`, `app/bay_service.py` | WP-B |
| `payload/*`, `app/payload_service.py` | WP-C |
| `changereq/*`, `app/changereq_service.py`, `app/db.py` | WP-D |
| `workinst.yaml`, `quality.yaml`, `workinst/*`, `quality/*` | WP-G |
| `fitcheck/*`, `generate/fitcheck.py`, `app/fitcheck_service.py`, `tests/test_fitcheck_*.py`, table `fit_checks` in `app/db.py` (single additive edit, coordinated with WP-D) | WP-P |
| `config/rules/connectors.yaml`, `fitcheck.yaml` (+ schemas and models) | WP-A |
| new frontend files | WP-E |
| `app/main.py`, `App.tsx`, `Project.tsx`, `sections.ts`, guide, docs | WP-F |
| `mass/balance.py`, `balance_service.py` | nobody (read-only here; owned by the CG target branch) |

---

## 4. API summary (all new, all under `/api`)

| Method + path | Purpose |
|---|---|
| `GET /components` | existing; adds battery/payload/connector metadata |
| `POST /designs/{id}/bay/check` | check a pack/payload at a position: required envelope, margins, findings, CG before/after, harness, tray travel |
| `POST /uploads/{id}/bay/check` | same against an imported assembly (check only) |
| `POST /designs/{id}/bay` | create a new design version with the bay generated or resized (same as `components` route: new version) |
| `GET/PUT /designs/{id}/payload-set` | interface + candidate payloads |
| `GET /designs/{id}/payload-swap` (`?format=json|md|csv`) | swap report at min/max/candidates |
| `POST /designs/{id}/change-requests` | record reason + patch, create N+1, queue generation |
| `GET /change-requests/{id}`, `GET /projects/{pid}/change-requests` | status |
| `GET /designs/{a}/compare/{b}` (`?format=json|md|csv|redline`) | version comparison |
| `GET /change-requests/{id}/documents` | document staleness / reissue list |
| `POST /change-requests/{id}/carry-choices` | confirm carry-over of accepted choices |

Permissions: reuse existing roles (`designer` creates/edits, `reviewer`/`approver` unchanged); add no new role in v1. Release behaviour is unchanged.

## 5. DB changes

* No migration for bay or payload (`Design.options` JSON: `bay`, `payload_set`).
* New tables `change_requests`, `change_request_events` (WP-D), created by `create_all`.
* Existing rows: untouched. Old designs keep working because all new component fields are optional.

## 6. Decisions the user must make (recommended default first)

1. **Battery as installed component vs point mass.** Default: installed component; point mass kept for legacy designs; a warning when both exist. OK?
2. **Where first?** Default: B1 (check, no geometry) + WP-C + WP-D first; B2/B3 (generating bays) after, because the check gives value on the real 92-body assembly immediately and generation touches the hot generator files.
3. **Fuselage generation scope. RESOLVED (user confirmed): print first, then EPP.** B2 (print fuselage bay) and its fit-check (WP-P) come before B3 (EPP shells); B3 starts only when a fit check on the printed bay is recorded as PASS (see section 11).
4. **Tooling rework cost** for a changed moulded part: default: report which tools are affected, with no EUR value until engineers give `CHG-TLG-001` numbers. Do you want a EUR estimate with placeholder numbers?
5. **Change request as a release blocker** (`open_change_request`). Default: off in v1, report-only. Turn on later?
6. **Carry-over of accepted moulding/production/CNC choices** to the new version. Default: offered per part, a person confirms, unchanged part numbers only.
7. **Payload interface:** define your own (default) vs aligning to Pixhawk Payload Bus DS-014 for the electrical/protocol side (metadata tag only; the standard's pin-level detail is unverified, section 4). Which payload classes and sizes do you actually sell (we have no datasheets and invent none)?
8. **Standard connector family** for batteries and payloads. **Partly answered by the user:** in use today are XT60, XT90, spring-loaded (pogo) contacts, Molex, "etc". A default menu per use case is proposed in `docs/CONNECTORS_RESEARCH.md` section 7 for the engineers to confirm; the app keeps a connector catalogue (`connectors.yaml`, `CON-*`) and recommends no connector as a rule.
9. **EPP pocket clearance:** engineers need a trial part; default placeholder value flagged until then.
10. **Who signs the engineers' checklist** (`PBY-FLG-*`: structure, vibration, thermal, EMI/IP, aero, fire containment)? Default: reviewer role records an acknowledgement; no analysis is done by the software.
11. **Naming and numbering of payload variants** in documents (one document set per payload, or one set with a swap range)? Default: one set with the swap range, per-payload addendum.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Generators are hot files (`design.py`, `epp_design.py`, `components.py`); the closed `component_type` Literal exists in two places in `rules/models.py` | WP-B owns the generator edits, WP-A the model; merge A before B2/B3; keep hooks to a few lines |
| `balance.py` is being changed on the CG-target branch | WP-0 merge first; WP-B/C use only public functions and report dicts |
| Double counting (battery component plus point mass) | finding `balance.battery_double_count`, documented; no auto-removal (never silently change user input) |
| Documents are frozen in the package while on-demand reports follow the new version | the CHG-DOC-001 map is rule-driven; staleness is computed per document and shown, never assumed |
| Accepted choices keyed by design id | explicit carry-over step with confirmation |
| Placeholder numbers mistaken for real | PLACEHOLDER banner on every report; release blocker `placeholder_rules` already exists |
| Users read "fits and balances" as "safe to fly" | disclaimer on every new report/PDF/UI; checklist items always WARN, never PASS; no new analysis claimed |
| Imported assemblies cannot get generated bays | check-only path stated in UI and API (`ASSEMBLY_NOT_SUPPORTED` semantic retained) |
| Release blocker needs `roles.yaml` model change | deferred to phase 2 in its own PR |
| Rule-count assertions in tests break on every rule addition | WP-A writes the new counts; other WPs add no rule ids except WP-G (own file, own count line) |
| Performance of comparing two large designs | compare uses stored part rows and cached GLB measurements (`production_service.measure` cache), not regeneration |

## 8. Test plan (per WP, deterministic and hand-checkable)

* WP-A: schema/model drift, bad-file rejection with specific messages, rule counts, old component files still valid.
* WP-B: envelope arithmetic (pack + swell % + clearances) against hand numbers; boundary fits at exactly the limit; tray travel vs `balance_plan` formula; harness length for a 2-point example; fuselage bay golden part counts and feature rule ids; failure codes with hints; determinism (two runs byte-identical); assembly check-only on the existing assembly test file.
* WP-C: CG at m_min and m_max against `mass.balance` on a known design; interval inverse; monotonicity test (random masses stay between the end cases); interface mismatch FAIL; missing rule file error.
* WP-D: part diff with one moved part; options diff ordering independence; document map applied to a battery change produces the expected stale list; carry-over only for unchanged parts; audit entries; API end to end including released N staying RELEASED until N+1 is released.
* WP-F: e2e: upload sample wing, build fuselage with battery bay, change battery, compare, swap check.

## 9. Order of delivery (suggested)

1. WP-0 merge (user). 2. WP-A (rules). 3. In parallel: B1, WP-C, WP-D, WP-G. 4. WP-E UI against B1/C/D. 5. B2, then B3. 6. WP-F integration, guide, docs, e2e. 7. Phase 2: release blocker, tooling cost, extra payload classes.

## 10. What this plan does not do

No structural, thermal, EMI, ingress, vibration, fatigue, aerodynamic or flight-performance analysis; no airworthiness statement; no implementation of MAVLink, STANAG 4586 or the Pixhawk Payload Bus; no change to uploaded geometry; no auto-release; no real battery or payload data (all placeholders until engineers supply datasheets).

---

## 11. Print-first prototyping (fit check before production)

Decision 3 is confirmed by the user: **print first, then EPP**. New parts (a swappable payload hub, battery bays, trays) are printed in-house to prove fit and assembly before EPP, moulding or other production parts. User facts used here: UAV class 5-35 kg, payload 0.2-5 kg, batteries swappable in the field, connectors in use XT60 / XT90 / spring-loaded / Molex / "etc" (`docs/CONNECTORS_RESEARCH.md`). All new rule values below are PLACEHOLDER.

### 11.1 What exists today (read from the code, branch `changereq`)

* **Print path** [code]: `generate/design.py` is the orchestrator "generate -> mass -> orientation -> plates -> validation" for the print method; the print generator splits lifting surfaces to fit the printer (`generate/print_wing.py`, `PrintOptions` with printer id, material id, `segments` (None = fewest that fit the printer), `infill_pct`) and the fuselage is a barrel with frames and joints laid along the segmenting axis (`design.py`, `kind="fuselage"`). Build volume comes from `config/rules/printers.yaml` (`build_volume_mm`, e.g. 340x320x340 and 256x256x256) and `PRC-PRINT-001` (`build_volume_mm` 220x220x250, `max_overhang_deg`, `layer_height_mm`, `wall_line_count`, `default_infill_pct` 15, `plate_margin_mm`, `part_gap_mm`, `tolerance_mm`, `hole_clearance_mm`).
* **Orientation and plates** [code]: `generate/orientation.py: choose_orientation` (6 build directions x 2 yaws, fits build volume, support/overhang estimate, reasons recorded) and `layout_plates` (shelf packing).
* **Mass estimate** [code]: `design.py: print_part_mass` (solid volume, infillable core at the chosen infill, material allowance); it says the slicer's number is authoritative.
* **Outputs** [code]: `export/package.py` writes per-part STEP and STL, `print/*__print.stl`, `plates/plate_NN.3mf` (`export/threemf.py`), `assembly.step`, `bom.csv`, `print_sheet.csv/.md`.
* **Variant** [code]: `config/rules/variants.yaml` `VAR-DEF-PRINT` (`print_prototype`: print-method sections, `infill_pct: 15`) described as "for fit checks before tooling"; variants share interfaces so a print variant stays interchangeable with the production variant (`VAR-IFC-*`, including `component_pockets`).
* **What does NOT exist** [code, grep]: no print-time estimate (only mass), no "interface region only" part set, no gauge parts, no fit-check record, no connector footprint, no flow from a failed fit to a new version. The last part must be built on `release.new_version`.

### 11.2 The fit-check print feature

**Input.** A bay / payload hub / battery tray design (a design version with an installed battery or payload component, or the bay check from WP-B1), the chosen printer, the chosen connector id(s) from `connectors.yaml`, and a mode.

**Parts generated (print method, deterministic, rule-driven):**
1. **Interface-region shell**: only the region around the bay: bay walls and floor, tray rails, latch/retention features, mounting plate with holes, connector cut-outs and mating pockets (connector footprint plus clearance), cable exit, hatch opening and its cover seat, and the adjoining frame slice needed to locate it in the airframe (a cut of the fuselage barrel between two frames). Reduced infill (rule `FIT-PRT-001.infill_pct`) and reduced wall count (placeholder), the rest of the airframe is not printed. Sized to the printer build volume, split by the existing segment logic when the region does not fit.
2. **Fit gauge set** (separate small parts):
   * **Battery envelope go/no-go plug**: a hollow or solid block at the pack's nominal envelope (GO) and at nominal + `FIT-GAU-001.nogo_margin_mm` (NO-GO) for each battery in the user's battery list; the real pack is also usable for the check.
   * **Payload envelope go/no-go plug**: same for the payload envelope at the minimum and maximum payload size (user range 0.2-5 kg is a **mass** range; the envelope comes from the payload component).
   * **Connector footprint gauge**: a thin plate with the connector's panel cut-out/footprint and mating-face pocket from `connectors.yaml`, used against the printed pocket (go/no-go).
   * **Keep-out gauge**: the connector mate/unmate path and the cable bend zone (from `PBY-CON-001`, `PBY-CBL-001`).
   * Each gauge carries engraved id, nominal size and "GO"/"NO-GO" text (engraving is a feature with a rule id, minimum text depth from `PRC-PRINT-001`).
3. **Optional full mate test piece**: a printed mating half (dummy payload plate with the real connector mounted) so the actual connector pair, including spring-loaded blind-mate pins, is physically mated in the printed pocket. This is the only way to test the blind-mate alignment budget (see `CONNECTORS_RESEARCH.md` section 4.1).

**Outputs (what the app does):**
* STL and STEP of every fit-check part, plus a `plates/*.3mf` per printer plate, reusing `export/package.py` and `threemf.py`.
* **Print orientation** per part from `choose_orientation` (reasons recorded), with the rule that mating faces of connector pockets and gauges prefer a flat build face (placeholder preference; recorded).
* **Estimated material (g) from `print_part_mass`** at the fit-check infill. **Estimated print time: not available today.** Add a rule `FIT-TIM-001` (placeholder `deposition_cm3_per_hour` or `mass_g_per_hour` per printer/material and a layer-time factor) and compute `time_h = volume / rate` as a labelled estimate ("slicer is authoritative"). If the rule is absent, the report says "no estimate rule" rather than guessing.
* **Fit-check record** (new table `fit_checks`, WP-P, append-only events): design id, design version, part list with hash of the STL, printer, material, who printed, **who checked and when**, per-item result PASS/FAIL (battery GO, battery NO-GO, payload GO/NO-GO, connector footprint, mating, latch, tray travel, harness/cable, mass of the printed bay if weighed) with **measured notes** (free text and numeric values the user enters, e.g. measured gap in mm), photos by reference (file name only), overall status OPEN / PASSED / FAILED, and the measured-vs-rule comparison where a rule value exists.
* **A failed fit check reopens the design as a new version**: the app does not edit the version; it creates a change request (WP-D) and a new design version N+1 with a patch pre-filled from the failed items (e.g. `pocket_clearance_mm` bumped by the measured shortfall as a suggestion only, which the user confirms); N stays as it was, the fit-check record is linked to both. A PASSED record is required (or explicitly waived by a person with a recorded reason) before the EPP bay generator (B3) is offered for that bay, and is recorded as input to the production plan (the measured clearances become the evidence for `PBY-CLR-001.epp_pocket_clearance_mm`).

**Rule values needed (all PLACEHOLDER, `config/rules/fitcheck.yaml`, ids `FIT-*`):**

| rule_id | content |
|---|---|
| FIT-PRT-001 | fit-check print profile: `infill_pct`, `wall_line_count`, `region_margin_mm` around the interface, `include_frame_slice` bool, max parts per plate |
| FIT-GAU-001 | gauges: `nogo_margin_mm`, plug wall thickness, engraving depth/size, which gauges to emit by default |
| FIT-TIM-001 | print-time estimate rate per printer/material (PLACEHOLDER; absent = no estimate) |
| FIT-REC-001 | record fields required before PASS, which items are mandatory (battery GO/NO-GO, connector footprint, mating), whether PASS may be waived and by which role |
| FIT-LNK-001 | link to production: B3 requires a PASS record for the same bay interface id (placeholder `required: true`) |

**Connector data** comes from `connectors.yaml` (`housing_mm`, `panel_cutout_mm`, `blind_mate`, `blind_mate_float_mm`, `locking`): the footprint gauge is only generated for connectors that have a footprint; if `housing_mm` is a PLACEHOLDER the app refuses with a clear code (`CONNECTOR_FOOTPRINT_MISSING`, hint: measure the connector and enter it) instead of printing a made-up size.

### 11.3 Default ranges and swappable-by-default (folded in)

* **Swap CG check inputs (user-editable, not hard-coded rules):** UAV class **5 to 35 kg** and payload mass **0.2 to 5 kg** are the **initial values of the swap check form** (WP-C, `payload_set`), saved with the design options. They are *defaults*, editable per design; no rule or code constant enforces them. The CG check runs at m_min and m_max (and named candidates) as in WP-C.
* **Batteries swappable by default (WP-B):** a battery bay is created with a **tray travel** (`PBY-TRY-001.max_tray_travel_mm`, `detent_pitch_mm`) and a **latch** (`PBY-RET-001` choices `latch`, `strap_pad`) as the default retention, with connector access zone per `PBY-CON-001` and the connector chosen from the battery-power menu in `connectors.yaml`. The user can switch to a fixed battery (strap or screws). The fit gauges and the printed tray test the travel and latch; the CG check uses the tray travel as the adjustment range.
* **Hot swap flag:** the swap is a field operation; connector arcing, inrush and polarity are `PBY-FLG-*` flags (hot-plug current, pre-charge or anti-spark choice), never PASS.

### 11.4 Tests

* Pure-module unit tests (`tests/test_fitcheck_gauges.py`): gauge dimensions equal the component envelope plus the rule margins by hand arithmetic; GO < NO-GO; engraving ids unique.
* Region extraction (`test_fitcheck_region.py`): the printed region contains the bay walls, mounting holes and connector cutouts of a golden example, and nothing outside `region_margin_mm`; deterministic (two runs byte-identical STL).
* Build-volume test: a region larger than the printer splits into segments with the existing segmenting logic and every part fits (`choose_orientation`), plates fit.
* Estimates: mass equals `print_part_mass`; time is absent without `FIT-TIM-001` and equals `volume / rate` with it.
* Record workflow (`test_fitcheck_record.py`): PASS/FAIL transitions, required items, FAIL creates a change request and a new version N+1 with N unchanged and linked, PASS gating of B3, waiver audited.
* Connector gate: refusal (`CONNECTOR_FOOTPRINT_MISSING`) when `housing_mm` is placeholder, accepted when measured.
* Rules tests: `fitcheck.yaml`/`connectors.yaml` schema drift, rule-count lines, bad samples rejected.

### 11.5 Work packages and revised order

* **WP-A** (rules, first): adds `connectors.yaml`, `fitcheck.yaml`, schemas, models, loader wiring, and the component `connectors` reference with cross-file checks (connector ids exist, `use` matches the role, `housing_mm` placeholder = WARN). Owner of the two new rule files and their counts.
* **WP-B1** (check, no geometry) unchanged. **WP-B2** (print fuselage bay + tray + latch + hatch) is the **first generator to build** and is **the object of the first fit check**. **WP-B3** (EPP) starts only when a fit-check PASS record exists for the bay (`FIT-LNK-001`).
* **WP-P (new): fit-check print and gauges.** Branch `cr/fitcheck`. Owns `backend/dronecad/fitcheck/*` (region, gauges, estimate, record), `generate/fitcheck.py`, `app/fitcheck_service.py` (`POST /api/designs/{id}/fit-check` generate parts; `GET .../fit-check/{fid}` parts and downloads; `PUT .../fit-check/{fid}/results` record; `POST .../fit-check/{fid}/reopen` creates the change request and new version), the `fit_checks` table (additive edit in `app/db.py`, coordinated with WP-D), `tests/test_fitcheck_*.py`. Reads (does not edit) `generate/design.py`, `orientation.py`, `export/*`. Depends on WP-A and B2 (it can start with test fixtures of the bay geometry).
* **WP-D** gains: the "FAIL reopens" path uses its change-request create call; fit-check records appear in the comparison report as evidence.
* **WP-E** gains a **Fit check** screen (generate parts, downloads, print estimate, results form with measured notes, PASS/FAIL, reopen). **WP-F** registers the route, the guide section `30-fit-check-print.md`, and the end-to-end test (generate printed bay, record a FAIL, check N+1, then PASS, then B3 offered).
* **WP-G** adds a work-instruction step for the fit check (print, measure with gauges) and a quality checkpoint for the connector mating test (values PLACEHOLDER).
* **Delivery order (replaces section 9):** 1. WP-0. 2. WP-A. 3. in parallel B1, C, D, G, then **B2 -> WP-P**. 4. WP-E. 5. **B3 only after a recorded fit-check PASS** (or a recorded waiver). 6. WP-F. 7. Phase 2.

### 11.6 What the fit check does not claim

A fit check proves geometry fits and mates at the printed tolerance; it does **not** prove that an EPP or moulded part will fit (different process, shrinkage and tolerance; `PBY-CLR-001.epp_pocket_clearance_mm` still needs a trial part), and it makes no claim about structure, vibration, thermal behaviour, EMI, ingress or airworthiness (flags only, section 10 applies).

---

## 12. Fuselage canopy (access hatch) generator (user requirement, 2026-12-02)

Every drone fuselage normally has a canopy (removable top cover) to reach the avionics and swap batteries; **whenever the app generates or works on a fuselage, it must generate the canopy and its opening.** Evidence and current state: `docs/CHANGE_REQUESTS_RESEARCH.md` section 10. Current state in one line: **no fuselage canopy exists today**; the only fuselage hatch is the small wing-root-pin hatch `JNT-ACC-001` (`generate/joint_wf.py`), and no print or EPP fuselage path generates any opening for batteries or avionics.

### 12.1 Scope and defaults

* **Always generated for a fuselage design** (print method now, EPP and composite/foam later). Default on; the user may turn it off per design (the report then says "no canopy: battery and avionics are not reachable" as a WARN, and `AWC-HAT-001` is not satisfied). Imported assemblies stay check-only (no generation).
* **Opening is sized from the keep-out envelopes** of what must be reached: the largest swappable battery (`PBY` envelope incl. tray travel), the avionics components (flight controller, ESC etc. from components with `requires_access_hatch`), and the payload swap range if the payload is top-loaded, plus the clearance rules below. Never smaller than the hand/tool clearance rule.
* **Print first (B2), then EPP (B3)**, same as decision 3: the printed canopy and rim go through the fit check (section 11) before the EPP canopy is made.
* Existing `JNT-ACC-001` root-pin hatch is kept; when a canopy opening already covers the pin, the root-pin hatch is merged into the canopy opening (rule `CNP-INT-001`), otherwise both exist as today.

### 12.2 Inputs

`Design.options["canopy"]` (JSON, no migration; changes create a new version like components): `enabled` (default true), `latch_type` (`magnet_pin`, `quarter_turn`, `cam_latch`, `hook_latch`, `screws`, `snap`), `hinge` (`none` = fully removable, `front`, `rear`, `port`, `starboard`), `split_line` (`auto` = top of the fuselage between two frames chosen from the keep-outs, or an explicit x range / z height in mm), `seal` (`none`, `drip_lip`, `gasket_groove`), `canopy_material_path` (`print`, `epp`, `composite`), `target_batteries` and `target_payloads` (component ids; default: all installed and the swap set of WP-C). All defaults are user-editable form fields, not hard-coded constants.

### 12.3 Outputs (parts and features, each with a `CNP-*` rule id)

1. **Canopy part** (`<base>-CNP`, `hatch_cover` feature so quality/work-instruction code picks it up; a `fuselage_canopy` feature with latch type, hinge side, opening size). Shape follows the fuselage outer mould line along the split; thickness from rule; reinforced mounting bosses; mass included in the balance through the part list (no point mass needed).
2. **Fuselage opening with rim and ledge**: cut in the top skin between frames with a ledge/rebate the canopy sits on (flush with the mould line), corner radius from rule, local rim thickening (printed) or a doubler/frame (composite) as the structural reinforcement; frames are **not cut** inside the opening (check below) or are replaced by edge frames, per rule.
3. **Latch and hinge pockets/bosses**: for the chosen type: magnet pockets with a positive peg/detent stop (hobby evidence: magnets plus a mechanical stop), quarter-turn or cam latch receivers, hook receiver, screw bosses with tapped inserts, snap barbs (reusing `JNT-SNP-001` code), hinge knuckles or a pin hinge (reusing `pin_hinge` joint rule).
4. **Seal groove or drip lip** (optional): a groove for a gasket of a given section from `CNP-SEL-001` and/or a drip lip along the front and sides. **Flag only**: no ingress analysis; the report lists `PBY-FLG`-style item "IP/ingress: engineer sign-off" and the weakest-entry caveat (cables/connectors).
5. **Print-first fit-check variant** (WP-P, section 11): the opening rim, a canopy slice, the latch pockets and a go/no-go gauge of the **battery with tool clearance** and a finger/tool clearance gauge, with the same pass/fail record; a failed check reopens the design as a new version.
6. Markers in the documents: assembly step "fit canopy, engage latch, pull test to the checkpoint", a quality checkpoint "canopy latch positive retention verified before flight" (WP-G, PLACEHOLDER), BOM lines for latches/gasket/magnets/screws.

### 12.4 Checks (findings carry a `rule_id`)

* **CNP-CHK-OPEN**: opening length and width >= the **largest swappable battery envelope (incl. tray travel and battery change direction) and the largest payload in the swap range if top-loaded**, + finger/tool clearance on every side (`CNP-OPN-001`); FAIL if smaller, with the shortfall in mm and a hint.
* **CNP-CHK-FIT**: the canopy opening does not intersect the bay, tray rails, latch bosses, connector access zone (`PBY-CON-001`), wing root joint or antenna keep-out zone; reported as an interference list.
* **CNP-CHK-FRAME**: opening does not cross a joint bulkhead zone or a frame; if it does, edge frames are generated or the finding is FAIL (hint: move the split line).
* **CNP-CHK-REACH**: every component with `requires_access_hatch` lies inside the opening plus reach (tool clearance).
* **CNP-CHK-MASS**: canopy mass (part mass, latch hardware) is in the balance; finding `canopy.cg_unaffected` is INFO with the computed CG shift and a WARN when the shift exceeds a placeholder `cg_shift_warn_pct_mac`; canopy removal does not change in-flight CG (it is on the aircraft in flight) and the check says so, with a note when the design is balanced "canopy off".
* **CNP-FLG-001..005 (always emitted, WARN/INFO, never PASS):** structural: opening position vs frames, stiffness loss and load path (NASA test shells show cutouts lose stiffness; not analysed); retention in flight: positive mechanical retention, suction, vibration, crash (flight-safety flag, engineer and approver sign-off); ingress (IP, gasket, drip lip, cable entries); vibration (latch chatter, spring latch noted in hobby sources); aerodynamic (opening mould line step and canopy gap).
* Rule file absent = `CANOPY_RULES_MISSING` (never a silent default); `ASSEMBLY_NOT_SUPPORTED` for imported assemblies.

### 12.5 Rule ids (`config/rules/canopy.yaml`, owned by WP-A; all PLACEHOLDER, unit suffixed)

| rule_id | content |
|---|---|
| CNP-OPN-001 | opening sizing: `battery_clearance_mm` (per side), `finger_tool_clearance_mm`, `avionics_reach_mm`, `min_opening_length_mm`, `min_opening_width_mm`, `corner_radius_mm`, `swap_direction` (top, rear, side) |
| CNP-RIM-001 | rim and ledge: `ledge_width_mm`, `ledge_depth_mm`, `rim_thickening_mm` (print), `doubler_width_mm` and `doubler_thickness_mm` (composite), `edge_frame_thickness_mm`, `flush_step_mm` |
| CNP-CAN-001 | canopy part: `thickness_mm` by material path (print, epp, composite), `fit_clearance_mm`, `mass_density_note` (uses the material rule), `edge_overlap_mm` |
| CNP-LAT-001..006 | one per latch type: `magnet_diameter_mm`, `magnet_count`, `peg_diameter_mm`, `pocket_clearance_mm`; `quarter_turn_receiver_mm`; `cam_throw_mm`; `hook_engagement_mm`; `fastener` id and `fastener_count` (screws); snap rule reference; **magnet pull force and latch loads: engineers' value, not provided here** |
| CNP-HNG-001 | hinge: `side`, `pin_diameter_mm`, `knuckle_length_mm`, `knuckle_count`, `max_open_angle_deg` (reuses `pin_hinge` joint rule fields) |
| CNP-SEL-001 | seal: `groove_width_mm`, `groove_depth_mm`, `gasket_section_mm`, `drip_lip_height_mm`, `drip_lip_width_mm` (**flag only**; no source-sourced values; from a gasket supplier datasheet) |
| CNP-INT-001 | integration: merge with `JNT-ACC-001` when overlapping; `cg_shift_warn_pct_mac`; whether the canopy is generated by default (`default_enabled`) |
| CNP-FLG-001..005 | checklist items above |

Count contract: `canopy.yaml` = 1+1+1+6+1+1+1+5 = 17 rules (assertion written by WP-A, as with the other files). Wiring is the standard 6-step checklist of section 2.5 (loader, schemas, ruleset field `canopy`, tests, drift test, docs). Cross-file checks: `fastener` ids exist in `joints.yaml`, snap and hinge references exist, latch fields exist for the chosen type, and `connectors`/`PBY-*` ids for the clearance zones exist.

### 12.6 API and UI

* API (WP-B service, `app/bay_service.py` or a sibling `app/canopy_service.py`): `GET/PUT /api/designs/{id}/canopy` (options; PUT creates a new design version), `POST /api/designs/{id}/canopy/check` (the checks above without generating geometry; also works against imported assemblies as check-only on a proposed opening), and the existing design create route accepts the `canopy` option and generates it with the fuselage. The fit-check route (section 11) accepts `canopy: true`.
* UI (WP-E): a **Canopy** card on the design workspace for fuselages: on/off, latch type, hinge side, split line, seal; a top-view sketch showing the opening over the battery/avionics envelopes with tool clearance; per-check status chips; checklist; link to the fit-check page; the standard disclaimer. Default shown values come from the rules; none are hard-coded.

### 12.7 Tests

* Sizing: opening = battery envelope + clearances by hand arithmetic; boundary at exactly the limit passes, 0.1 mm below fails with the shortfall.
* Geometry (golden example fuselage): canopy part and opening exist; canopy plus remaining skin volume equals the original skin volume within tolerance (like the EPP parting check); no frame cut; deterministic (two runs identical).
* Interference: canopy opening vs bay/tray/connector zone fails when moved into them.
* Balance: canopy mass appears in the part list and the CG report; the `canopy.cg_unaffected` finding is INFO within the placeholder threshold.
* Latch variants: each `latch_type` yields its features and rule ids; unsupported combination (e.g. snap with EPP) is refused with a CODE and hint.
* Rules: schema drift, 17-rule count, bad samples; `CANOPY_RULES_MISSING`; assembly refusal.
* End to end: build fuselage with battery bay and canopy, battery change, compare, fit-check record (WP-P).

### 12.8 Ownership and order

* **Rules** (`canopy.yaml`, schema, model, loader wiring, counts): **WP-A** (adds to its list; before B2).
* **Generator**: **WP-B2** owns `generate/canopy_fuselage.py` (print method; hook in the `design.py` fuselage branch, the same few-line insertion as the bay: `integrate_canopy(...)` called after `integrate_bay(...)` so the opening is sized from the bay) and `bay/canopy.py` (pure sizing and check functions); **WP-B3** owns the EPP canopy (`generate/canopy_epp.py`, hook in `epp_design.py: _fuselage`; composite later). Print first, EPP after a recorded canopy fit-check PASS (decision 3, section 11).
* **Fit-check**: WP-P adds canopy gauges (battery-with-tool-clearance gauge, finger gauge) and the canopy rim slice.
* **Docs/downstream**: WP-G (work instruction and quality checkpoint), WP-F (guide section `31-fuselage-canopy.md`, e2e test), WP-E (UI card).
* **Order:** WP-A rules -> B1 (canopy check, no geometry) -> B2 (print fuselage bay + canopy together) -> WP-P fit check -> B3 (EPP bay + EPP canopy).
* Open question for the user (add to section 6): which latch type is the default for your batteries (hobby practice suggests magnets plus a pin, but no load data was found), is the canopy hinged or removable, and does any customer require sealing (IP)?

Same disclaimers apply: the software generates geometry and rule checks only; structural stiffness around the opening, latch strength, retention in flight, ingress and aerodynamics are flags for engineers.

## 13. User decisions recorded (2026-12-02)

- **Canopy options (decision):** no single default is imposed. The software offers ALL options and the user chooses per design:
  latch type = magnet plus pin, quarter-turn, cam, hook, screws, snap (all six implemented);
  opening style = hinged (hinge side selectable) or fully removable;
  sealing = off, drip lip only, or gasket groove (selectable per design). The option set lives in `canopy.yaml` as a list so engineers can disable options the company does not allow; every option stays PLACEHOLDER-valued until engineers release real values.
  The UI shows a chooser with a short note on what each option changes (pockets, hardware, mass); the choice is stored in `Design.options["canopy"]` and recorded in the design record.
- Fuselage bay generation: print first, then EPP (confirmed).
- Payload 0.2-5 kg, UAV class 5-35 kg, batteries swappable by default (confirmed).
