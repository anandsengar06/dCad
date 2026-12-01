# Phased build plan

Each phase ends with: working demo, tests in CI, README section, and a known-limitations list.
Rule values stay PLACEHOLDER until your engineers replace them; the code never depends on specific numbers.

## Phase 0 - Foundations  **DONE**
Delivered: this architecture + data model; 6 rule files + 5 component files; 8 YAML-written JSON Schemas;
Pydantic models; cross-file checks; `validate-rules` CLI (text/JSON, `--require-released`); versioned rule store
with propose -> approve -> activate, audit log, snapshots, startup fallback; deterministic golden CAD set
(15 files incl. mis-oriented, wrong-unit and deliberately broken inputs) with ground-truth manifest; 51 tests; CI workflow.
Demo: `validate-rules`; break a value and see the exact field/line/rule_id.
Known limitations:
* Impact preview shows rule-level changes only; "which parts would change" arrives with stored designs (P2).
* Admin UI and role enforcement are not built (API/UI start in P1/P5); the manager enforces the approval gate in code.
* Schemas are the engineering contract; the Pydantic models are duplicated by hand and kept honest by a drift test.
* Rule coverage is deliberately minimal (ribs, spars, skins, foam cores, joints, budgets); generators in P2 may extend schemas (version bump).

## Phase 1 - Ingest, classify, view, mass rollup  **DONE**
Delivered:
* **Ingest** (`geometry/ingest.py`): STEP/STP, IGES/IGS, STL, OBJ. Healing is done on an in-memory copy; every change is a
  `GeometryChange` (flagged when beyond tolerance). Open shells are sewn and rejected with the free-edge count if they do not close;
  non-watertight meshes are reported and their volume is not trusted; garbage/empty/unsupported files fail with a stable code and a hint.
* **Analysis** (`geometry/analysis.py`): proposes unit scale (m vs mm), orientation to aircraft axes, part class, and extracts span,
  root/tip chord, taper, LE sweep, dihedral, twist, MAC, station table, and a NACA 4-digit airfoil fit. Everything is a *proposal*.
* **Confirmation gate**: nothing is applied until the user confirms (`POST /uploads/{id}/confirm`); a flagged unit scale needs an explicit
  `accept_unit_scale`. Detected values, the user's overrides, who and when are stored.
* **Mass** (`mass/rollup.py`): volume x density (+ allowance) from the active rule set, hierarchical rollup with CG, incomplete items excluded and flagged.
  Uploads record the rule-set id used; the API flags `rules_stale` when rules changed since.
* **GLB export** (`geometry/gltf.py`): node per part, real B-rep edges as line primitives, metres, aircraft frame.
* **API** (FastAPI, SQLAlchemy; SQLite default, Postgres URL supported) with job runner backends `inline`, `thread`, `dramatiq`.
* **Frontend** (React/TS/Vite, react-three-fiber; SpaceX-style dark and light themes on one token set): Dashboard, Project/Upload, Geometry Confirmation (with planform plot),
  Viewer (orbit/pan/zoom, 7 standard views, perspective/orthographic, shaded / shaded+edges / wireframe, part tree with search/hide/isolate,
  click-to-select info panel with material, mass, volume, rule id, CG marker), Mass page.
* **Tests**: 85 pytest tests (ingest, analysis vs ground truth, API flows, job backends incl. Dramatiq stub broker, mass) + a Playwright
  end-to-end script (`frontend/e2e/smoke.cjs`) that drives upload -> confirm -> viewer -> mass in real Chromium with WebGL.
Demo: see README "Run it".
Known limitations:
* Analysis assumes the file is axis-aligned (arbitrary rotations are not detected); left-hand/inverted panels are flagged, not fixed.
* Wing vs horizontal tail is a size heuristic (vertical tail / control surface only via the part-type hint); confirm it.
* Fuselage nose direction and up cannot be told from a barrel section; flagged for confirmation.
* Airfoil match is the nearest NACA 4-digit; small or twisted tip sections can be off by one digit (e.g. 2512 for a 2412). Values are shown for you to confirm.
* Mesh inputs: no B-rep, no STEP export; open meshes give no mass.
* Mass is for the rough upload treated as one solid of the chosen material; real per-part masses arrive with the generators (Phase 2).
* A project's parts each keep their own normalised origin; there is no assembly frame yet, so project-level CG is only meaningful per part.
* Single LOD, no instancing yet; fine for the sample parts. Mobile read-only mode and LOD arrive with larger assemblies (Phase 4).
* No authentication or roles yet (a "confirmed by" name is recorded). Object storage is local disk; MinIO/S3 is planned for Phase 2 when artifacts grow.
* `docker-compose.yml` is written and syntax-checked but was NOT run here (no Docker daemon), and Postgres was not exercised (tests use SQLite).

## Phase 2 - Generators, joints, validation, export  **DONE** (3D printing, composite and foam+plywood methods)
All three build methods generate NAMED, NUMBERED parts with material, process and mass; every feature records the rule_id/version that produced it;
every design records the rule-set id and kernel version; each has a rule-check report (PASS/WARN/FAIL with 3D location and a suggested fix) and a DRAFT manufacturing package.
Structural analysis is never claimed: every report carries a standing "NOT analysed" warning.

**3D printing** (`print_wing.py`, `joint_wf.py`, `orientation.py`, `export/threemf.py`): wing/tail segments sized to your H2S/A1, hollow with bulkheads, ribs, lightening holes, carbon spar
channel, tongue-and-groove + dowels; **fuselage barrel** segments (same engine, no spar); **wing-to-fuselage joint**: flat seat pad, aluminium spar sleeve in a printed boss, M3 screws from inside
into heat-set inserts (screw length chosen from the library against the rule's thread-engagement minimum), alignment pins, edge-distance and spacing checks, tube insertion check.
Orientation scoring, plate layout, 3MF plates for Bambu Studio, print sheet.
**Composite** (`composite_wing.py`): upper/lower glass skins split at the chord-line mould parting line, carbon rear spar (web + caps), carbon ribs in fore/aft pieces with lightening holes and spar hole,
carbon tube; ply schedule (plies, fibre angles from the process rule), mould split lines, mould-draft/undercut check.
**Foam + plywood** (`foam_wing.py`): glass skins over a foam core clipped at the minimum core thickness, laser-cut plywood ribs, core segmented between rib faces, one hot-wire cut per piece with
kerf-compensated synchronised paths (CSV, generic G-code, JSON), rib DXF flat patterns (outline out / holes in by half the laser kerf) and a laser sheet layout.
**Shared**: BOM as CSV and XLSX (live total formulas, fastener list with assembly tools); depth-based interference check against the rule's `max_interference_mm`; artifact store (local or S3/MinIO);
rule-edit impact preview (`POST /api/rules/preview`: validation + diff + which stored parts/designs use a changed rule, with a mass estimate when a material changes).
Tests: 150+ pytest tests (geometry, rules traceability, file read-back for 3MF/DXF/XLSX/G-code, API flows, S3 via moto) and the Playwright flow.
Known limitations (Phase 2):
* Print: straight-spar lifting surfaces and fuselage barrels only; the joint is modelled for the right wing (the left is its mirror; the left pad/boss mass is not added). Orientation uses axis directions and hull facets; support figures are estimates.
* Printed wings are heavy with the placeholder 1.2 mm skin; infill only affects bulkhead cores.
* Composite/foam: one panel; wing-to-fuselage joints exist for the print method only. Ply cut outlines (flat patterns) and tooling design are not generated; the mould split is a single chord-line parting plane (draft near the seam is excluded from the check).
* Foam: printed fittings, hinges and metal brackets are generated with component/control-surface integration (Phase 3). Hot-wire G-code is a template (axis mapping and feed are machine specific). Laser sheet is shelf-packed, not nested.
* Placeholder skin thickness 0.4 mm is not a whole number of 0.125 mm plies: reported as a WARN (rounds to 3 plies).
* Impact preview is trace-based, not a regeneration; a NEW rule that would change generator choices cannot be traced until designs are regenerated.
* The S3 store is tested with an in-process S3 emulator, not a real MinIO; the Compose stack is syntax-checked, not run (no Docker daemon here).
* Generation takes 5-90 s per design (CAD booleans); it runs as a background job.

## Desktop install (Windows) - planned, not built
The app can run on a local PC: one installer bundling the Python backend (PyInstaller one-folder), the built dashboard and a launcher that starts a local server
and opens the browser; data under `%APPDATA%\DroneCAD`, SQLite and local disk (`JOB_BACKEND=thread`), no Docker, Redis or Postgres. The installer must be built on
Windows (Inno Setup + PyInstaller), either by a GitHub Actions Windows runner or a build script run on a Windows PC. Open decision: which build route.

## Phase 3 - Component integration, CG
Scope: component library UI + datasheet/CAD import; placement (manual + suggested); pockets, trays, cable channels,
exit holes, hatches, local reinforcement; re-solve on every change with structure re-check; CG and moments of inertia;
allowed CG envelope; mass-reduction suggestions within rules.
Tests: place/remove/re-place equals from-scratch; skin cut-out limit violations flagged; CG hand-calculation match.

## Phase 4 - Animation, comparison, overlays, media
Scope: exploded view; assembly sequence (same steps as instruction PDF); wing-fuselage join; component installation;
control-surface motion with clearance check; manufacturing animations (hot-wire path, laser/CNC, print layers, ply order);
before/after slider; overlays (mass heatmap, CG, interference, findings pins, wall-thickness map); section plane,
measure, annotations; screenshot/video/GIF export; cut files (hot-wire, laser DXF), print orientation notes, ply sheet,
assembly-instruction PDF, full ZIP package.
Tests: animation tracks reach the assembled pose at t=end and exploded pose at t=0 (numerically); clearance sweep catches a seeded collision; Playwright smoke tests of viewer interactions; frame-time budget on a large assembly.

## Phase 5 - Sketches, metal/sheet, FEA hook, approvals, polish
Scope: sketch ingestion with scale calibration and user confirmation; metal brackets and sheet parts with DXF flat
patterns; `AnalysisProvider` hook with a reference implementation that returns NOT_RUN; full version history and diff
UI; approval workflow and `RELEASED` gating; Admin UI with YAML editor + live validation + approval; roles; polish and docs.

## What I need from you, and when
Nothing blocked Phases 0-1. Decisions I defaulted (see ARCHITECTURE section 10) can be overridden at any time.
Needed later: **before Phase 2** real engineering values for at least one wing build method (or I continue on placeholders and mark outputs clearly);
**before Phase 5** which native CAD formats you need converters for, and whether the optional LLM/vision module is allowed at all.

## Phase 2.5 - added on request (status as of this build)

| Feature | Status | Notes / limits |
|---|---|---|
| Zoom, golden see-through part selection, exploded view, view presets, axis gizmo, drag-to-move part | DONE (app) | Explode is along the assembly's own axis; off-axis parts lift perpendicular. Drag moves are view-only and are not written back to the CAD. |
| Master projects / sub-projects, roll-ups, file vault, master package ZIP | DONE | Tested (tests/test_master.py). |
| Generated documents: nomenclature, 3-view wireframe, exploded view, design document, assembly instructions | DONE | Derived from the same parts as the CAD; tests/test_documents.py. |
| Component installation in printed wings (pocket, hatch cover, cable channel, screws) | DONE for print wings | New design version on every change; hatch retention and cable channels through inboard segments not modelled; not yet for composite/foam/fuselage-joined designs. |
| Dashboard upload panel (CAD, DXF/SVG/PNG/JPG/PDF sketches), printer drawings, stage-driven hero animation | DONE | Raster sketches are stored as references only; DXF/SVG are read for control surfaces. |
| Control surface + pin hinge from a DXF/SVG sketch or numbers, with change-impact checks | DONE (print wings) | Rules JNT-HNG-001 / AWC-CSC-001. Checks the spar, installed components and their cable channels, segment joints and wing outline before building, and sweeps the surface through the rule's +/-30 deg. Limits: straight hinge line, one segment per surface, servo linkage/horn not generated, raster sketches are reference-only. tests/test_control_surface.py (8). |
| Plug-and-play quick-release segment joints (JNT-QR-001) | DONE (wing segment joints) | Ball-lock pin through a boss on the spar tube at each joint, edge distance from the rule, tube drilled in the CAD, drill positions listed. Not yet on the wing-to-fuselage joint. tests/test_quick_release.py (4). |
| CAD-style exploded view (auto-spaced steps, explode lines, per-step distance, step-by-step, animate) | DONE (viewer) | Modelled on SolidWorks explode steps. Not yet: typed exact distances, reorder steps, saved explode configurations, video export. |
| Snap-fit hatch covers (JNT-SNP-001), retention screws / snap / auto per component + design default `default_retention`; placeholder ESC component (CMP-ESC-001) | DONE (print wings) | In-plane cantilever beams in a flat cover plate, barbs into grooves in the solid frame; strain eps = 1.5 t y / L^2 checked against the rule's per-material allowable strain; push-in / pull-out forces are estimates. Auto = snap when every snap check passes and the component type is not flagged for positive clamping, else screws (reason in the finding). Composite/foam hatches: 'snap' is refused, 'auto' keeps the laminate retention. tests/test_snapfit.py. |
| Design document 'first principles' rationale section | DONE | One reason per generated feature kind, linked to its rule ids. |
| Centre of gravity and balance check (Phase 3 item: CG, moments of inertia, allowed CG envelope) | DONE (all design methods) | Rules `balance.yaml` BAL-CG-001 (CG range in % MAC from the MAC LE, warn margin, optional lateral limit) and BAL-MASS-001 (all-up mass), PLACEHOLDER; optional file (validation warns when absent; a cross-file check warns when it disagrees with MSB-CG-001). `mass/balance.py`: trapezoid MAC, CG/mass/inertia of all parts (port wing panel added as the mirror about Y = 0) plus user point masses, PASS/WARN/FAIL findings, move-one-mass / ballast suggestion (never moves anything). `GET /api/designs/{id}/balance`, `PUT /api/designs/{id}/point-masses` (stored on the design version with who/when, no new version). Balance tab, CG / MAC overlay in the 3D viewer, 'Centre of gravity and balance' section + findings.csv rows + balance.json in the package. Limits: part inertia = uniform box of its bounding box; qty > 1 parts at one centroid; printed-part CG = volume centroid (infill ignored); MAC from the linear-fit planform of the exposed panel; tail designs and fuselage-only designs get no % MAC. tests/test_balance.py. |
| Logins, roles and release sign-off (Phase 5 item: approval workflow, `RELEASED` gating, roles) | DONE (server-enforced) | `DRONECAD_AUTH=on` (default; first account = admin) / `local` (desktop owner without password + named second users) / `off` (dev/tests). scrypt passwords, HMAC-signed session tokens + server-side sessions, lockout with backoff. `config/rules/roles.yaml` (PLACEHOLDER): roles, permission matrix enforced on every route, REL-SOD-001 release policy, SEC-AUTH-001 login limits. Workflow DRAFT -> READY -> IN_REVIEW -> APPROVED -> RELEASED -> SUPERSEDED/WITHDRAWN with separation of duties (author and submitter cannot approve), blocking checks (FAIL findings, stale rules, placeholder rules) and documented waivers, frozen versions (409 + new-version), immutable release record (JSON + Markdown, sha256 of every package file) and frozen RELEASED zip, hash-chained append-only audit trail with `GET /api/audit/verify` and `python -m dronecad.app.audit verify`. UI: sign-in/first-run page, user menu, Users page, Approvals inbox, Release panel, Audit page. Limits: no SSO/2FA/e-mail reset, global (not per-project) roles, record in Markdown not PDF. docs/RELEASE_WORKFLOW.md; tests/test_auth.py, tests/test_release.py. |
| DFM / production planning (mass production: compare processes, cost and capacity at 1,000-5,000 aircraft/month) + research guide [docs/MASS_PRODUCTION.md](MASS_PRODUCTION.md) | DONE (uploads and designs; estimates only) | Rules `dfm_processes.yaml` (optional file, PLACEHOLDER): DFM-PLANT-001 (shifts, OEE, labour rate, amortisation, default scenarios 1,000/3,000/5,000 per month), DFM-ASM-001 (joint/handling labour, cure-in-fixture, line balance, hardware size, contact gap), DFM-MAT-* prices, 10 processes DFM-PRC-* (fdm_farm, sls_mjf_farm, injection_moulding, structural_foam_moulding, epp_foam_moulding, vacuum_infusion_composite, prepreg_compression_composite, cnc_laser_plate_cut, purchased_tube, sheet_metal) with wall/draft/radius/rib/variation/warpage limits, envelope, tolerance, tooling range, tool life, cavities, cycle and cost model. `dfm/geometry.py`: wall thickness (inward rays with an inscribed-sphere cap, area-stratified deterministic sampling, bounded ray budget), tightest box, flat-plate and tube/rod detection, draft per face vs pull axis (auto = least undercut) with low-draft regions, undercut visibility test (grid-accelerated axis rays), sharp inside edges. `dfm/plan.py`: feasibility per process with rule-id findings (FAIL/WARN), unit-cost ranges (material from materials.yaml density x DFM price, cycle model, labour, scrap, tool sets for rate and tool life, amortised tooling), ranking, closed-form break-even per process pair, BOM make/buy, purchased hardware, joints from touching parts, takt/headcount, fixture list, mirror pairs, scenarios. API `GET /api/{uploads|designs}/{id}/production?volume_per_month=&volume=&process=&material=&pull=&format=json|md|csv`, `POST .../production/assumptions` (append-only, who/when); production_plan.md/.csv/.json in the design package; Production tab on the design page and `/uploads/{id}/production`. tests/test_dfm.py (15). Limits: costs are placeholder estimates, not quotes; joints are inferred from touching bounding boxes (method is a customer decision); ribs/bosses/gates/parting lines are not recognised; one pull axis per part; materials.yaml has no PP / PA-GF grades yet; thermoforming and die casting are researched but have no rule yet; the first plan on a large assembly measures every distinct body (cached afterwards). |

### Reference notes
- SolidWorks exploded view model (Solid Solutions tutorial): ordered steps, each moving parts along one direction by a distance; regular and radial steps; auto-space; sub-assembly selection; animate explode/collapse; exploded views as configurations used in drawings.
- SolidCraft (open source, Rust, local MCP server, STEP in/out, parametric timeline): a possible rough-CAD front end whose STEP export our pipeline already ingests; it has no manufacturing rules, printing or cut-file output. Untested here; evaluate on a real part before adopting.


### Windows installer (built; Windows run still pending)
Done: `desktop/launcher.py` (single instance, rule files copied to `%LOCALAPPDATA%\DroneCAD\config` and backed up on upgrade, `--selftest [--full]`), `desktop/dronecad.spec` (PyInstaller one-folder), `desktop/installer.iss` (per-user install, Start menu and optional desktop shortcut, data kept on uninstall), `desktop/README-install.txt`, `scripts/build_windows.ps1`, `.github/workflows/windows-installer.yml` (build, tests, frozen self-test, silent install and self-test of the installed copy, release upload on a `v*` tag).
Verified on Linux: the frozen PyInstaller build starts, serves the dashboard, loads the CAD kernel and builds a full printed design (READY, 0 FAIL); second launch reuses the running instance; launcher unit tests pass.
Not verified: anything on Windows itself (Inno Setup compile, silent install, Windows Defender / SmartScreen behaviour, Python 3.12 wheels for cadquery). The first Windows CI run is the real test. The installer is unsigned, so SmartScreen will warn until a code-signing certificate is added.
