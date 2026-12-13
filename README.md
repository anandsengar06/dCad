# DroneCAD

Rough CAD / sketch -> manufacturing-ready drone CAD, rule-checked, weighed, and viewable in 3D.
Docs: [architecture](docs/ARCHITECTURE.md) | [data model](docs/DATA_MODEL.md) | [build plan](docs/BUILD_PLAN.md)

**Status: Phases 0-2 complete, with the SpaceX-style dark and light themes** (rules, ingest/viewer/mass, and manufacturing design generation for 3D printing, composite and foam+plywood) (upload, ingest, classify, confirm, 3D viewer, mass rollup) on top of Phase 0 (rules, schemas, validation CLI, versioned rule store, golden sample CAD).

## Quick start
```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/validate-rules                       # validate config/ (all example values are PLACEHOLDER)
.venv/bin/validate-rules --require-released    # what a release build runs; fails until engineers replace placeholders
.venv/bin/pytest                               # 150+ tests (about 15 min: real CAD booleans)
.venv/bin/python samples/generate.py           # regenerate samples/cad (deterministic geometry)
```

## Run it (Phase 1)
```bash
# backend + built frontend on one port
(cd frontend && npm ci && npm run build)
JOB_BACKEND=process .venv/bin/uvicorn dronecad.app.main:app_factory --factory --port 8000   # http://localhost:8000
# frontend dev server with hot reload (proxies /api to :8000)
(cd frontend && npm run dev)                                                                  # http://localhost:5173
# browser end-to-end test (needs the server above and Playwright's Chromium)
(cd frontend && npm run e2e -- http://localhost:8000 ../samples/cad /tmp/e2e-out)
# full stack with Redis + Dramatiq worker + Postgres + nginx (not run in the build environment)
docker compose up --build                                                                     # http://localhost:8080
```
Methods: confirm a wing, choose **Design for printing**, then pick **3D printed** (H2S/A1, PLA/PETG; optionally mounted on a confirmed fuselage), **Composite** (ply schedule, mould split) or **Foam + plywood** (hot-wire paths, laser DXF). Print workflow: confirm a wing, choose **Design for printing**, pick H2S or A1 and PLA/PETG, generate (30-90 s), review Validation, open in 3D,
download the DRAFT package and open `plates/plate_01.3mf` in Bambu Studio.

Try it: create a project, upload `samples/cad/wing_rough_in_metres.step`, confirm the unit scale, pick `epp_30`, open the viewer.
`wing_rough_misoriented.step` shows the axis proposal; `bad_open_shell.step` shows a loud failure.
Config: `DRONECAD_CONFIG_DIR`, `DRONECAD_STATE_DIR`, `DATABASE_URL`, `JOB_BACKEND` (`inline|thread|process|dramatiq`; default `process`: designs build in their own processes), `REDIS_URL`.

## Dashboard theme
One SpaceX-style theme in two variants, switched in the header: **dark** (default; black, hairlines, condensed caps, mono data, live pipeline profile,
rotating 3D overview, mission log) and **light** (the same design on white). The choice is remembered per browser. Fonts are self-hosted (`@fontsource`), so the app works offline.

## Rules
`config/rules/*.yaml` hold every design parameter; `config/schemas/*.schema.yaml` define them (types, units,
ranges, enums). A file that fails validation is never loaded; the error names the file, line, field path and rule_id:
```
ERROR (schema) materials.yaml:16 at 'materials[0].density_kg_m3' [MAT-CFRP-UD]: -5 is less than the minimum of 5
ERROR (crossref) joints.yaml:40 at 'joint_types[1].parameters.fastener' [JNT-WF-002]: fastener 'nope' is not in the fastener library
```
Edits go through `RuleSetManager`: `validate_edit` (live) -> `propose` (diff + rule-level changes) -> `approve`
(different person) -> `activate` (atomic, snapshotted, audited). See `backend/tests/test_manager.py` for usage.

Cross-file checks: unique `rule_id`s, material/fastener/process references exist, material supports the process,
thickness within material and process limits, component files match ids, budgets are consistent.

## Sample CAD
`samples/cad/` (+ `manifest.yaml` ground truth): wing, tail and fuselage rough STEP; STL/OBJ mesh; airfoil DXF; planform
sketch (PNG/PDF with scale bar); servo and strobe components; mis-oriented and metre-scale wings; and three deliberately
broken files that ingest must reject loudly.

## Known limitations
See `docs/BUILD_PLAN.md` (Phase 0 and Phase 1 lists). Headlines: rule values are placeholders; no auth/roles yet; analysis assumes axis-aligned uploads; mass is for the rough upload only until the Phase 2 generators; Compose stack untested here.
