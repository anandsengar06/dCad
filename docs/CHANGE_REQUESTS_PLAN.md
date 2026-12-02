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
connector: {id, family, mate_clearance_mm}      # string ids only; no recommendation of a family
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

### WP-0. Merge the CG target branch (not a build item)
`/home/user/dronecad-cgtarget` commit acbaf14 (BAL-TGT-001) must land on `main` before WP-B2 and WP-C start (they extend `balance.py` consumers). Owner: user/integrator. Files: none of ours.

### WP-A. Rules, schemas, component objects (small, serial, first)
Branch `cr/rules`. **Owns exclusively** (shared files, so only this branch edits them):
`config/rules/payload_bays.yaml`, `payload_interfaces.yaml`, `changereq.yaml`, `config/rules/components/*` (new files + edit `battery_4s_1500.yaml`), `config/schemas/payload_bays.schema.yaml`, `payload_interfaces.schema.yaml`, `changereq.schema.yaml`, `component.schema.yaml`, `backend/dronecad/rules/payload_bays_model.py`, `payload_interfaces_model.py`, `changereq_model.py` (new), and edits in `rules/models.py` (Component), `rules/schemas.py`, `rules/loader.py`, `rules/ruleset.py`, `rules/crossrefs.py` (if used), `tests/test_rules_validation.py`, `tests/test_schema_drift.py`, `tests/test_rules_bay.py` (new). Exit: all existing tests pass; new files validate; bad samples rejected; `GET /api/components` exposing the new metadata is a one-line change in `app/main.py: list_components`, made by WP-F. Risk: closed `component_type` Literal also appears at `models.py:337` (`positive_clamp_component_types`); extend consistently.

### WP-B. Battery and payload bay generator (feature 1)
Branch `cr/bay`. Three sub-steps, each independently mergeable:

* **B1 sizing and check (no geometry).** New `backend/dronecad/bay/sizing.py` (pack/payload + rules -> required bay envelope: body + swell + clearances + connector zone + harness + tray travel), `clearance.py` (envelope vs a section polygon / vs imported bodies: per-face margins, `what_no_longer_fits` list with before/after), `harness.py` (length estimate from connector exits and bend radii, wire mass), `tray.py` (travel needed from balance interval arithmetic, reusing `variants/balance_plan.py`). Service `app/bay_service.py` + `install(app, ...)`: `POST /api/designs/{id}/bay/check` (body: component_id, position mm, rotation), `POST /api/uploads/{id}/bay/check` (assembly import: check-only). Returns findings (PBY-* rule ids), CG before/after via `mass.balance`, the checklist `PBY-FLG-*`. Tests `tests/test_bay_check.py`, `test_bay_harness.py`, `test_bay_tray.py` with hand-calculated cases. **Highest value and lowest risk: build first.**
* **B2 fuselage bay in the print method.** New `generate/bay_fuselage.py`: cuts a pocket in the generated fuselage barrel between frames, adds tray, strap slots, orientation key, hatch opening and cover (reusing `components._plan_snap` / screw frame code by import, not by copying), cable channel, parts and features carry `PBY-*` rule ids. Minimal hook: where `design.py` handles `kind == "fuselage"`, call `integrate_bay(...)` (a 3-line insertion; WP-B owns `design.py`'s fuselage branch and the `create_design` option plumbing in a new helper). `COMPONENT_NOT_FOR_WING` stays for wings; fuselage uses the new path.
* **B3 EPP and composite/foam.** `generate/bay_epp.py` for `_fuselage_shells` (pocket in both shells, pocket clearance from PBY-CLR-001, hatch as separate part or post-mould insert option, section 8), and wing battery bays through the existing `integrate_components` (rule change only: allow battery in `wing`). Remove `COMPONENTS_WING_ONLY` for fuselage only when B3 is done.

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
3. **Fuselage generation scope.** Default: print fuselage (B2) then EPP shells (B3). Is the EPP fuselage the real production target? (decides B3 priority.)
4. **Tooling rework cost** for a changed moulded part: default: report which tools are affected, with no EUR value until engineers give `CHG-TLG-001` numbers. Do you want a EUR estimate with placeholder numbers?
5. **Change request as a release blocker** (`open_change_request`). Default: off in v1, report-only. Turn on later?
6. **Carry-over of accepted moulding/production/CNC choices** to the new version. Default: offered per part, a person confirms, unchanged part numbers only.
7. **Payload interface:** define your own (default) vs aligning to Pixhawk Payload Bus DS-014 for the electrical/protocol side (metadata tag only; the standard's pin-level detail is unverified, section 4). Which payload classes and sizes do you actually sell (we have no datasheets and invent none)?
8. **Standard connector family** for batteries and payloads (we recommend none, section 5). Which do you use?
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
