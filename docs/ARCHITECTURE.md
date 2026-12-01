# Architecture

Status: Phase 0. Everything marked **(built)** exists and is tested in this repo; the rest is the plan.

## 1. What the system does
Rough CAD or sketch in -> manufacturing- and assembly-ready drone CAD out, checked against company
rules, with mass per part, an interactive 3D/animated viewer, human approval, and a ZIP manufacturing
package per version. Drone-only: the domain model knows wings, fuselages, tails, control surfaces,
servos, strobes, antennas, batteries and flight controllers, so we model them directly instead of
building a generic CAD tool.

## 2. Principles -> the mechanism that enforces each

| Principle | Mechanism |
|---|---|
| Deterministic, reproducible | Generators are pure functions `(geometry, rule set, job options) -> design`. No randomness, no LLM in any geometry decision, sorted iteration, OCCT + CadQuery versions pinned in the Docker image and recorded on every design. |
| Every feature traces to a rule_id | Each generated `Feature` stores `rule_id` + `rule_version`; `RuleSet.rule_index` **(built)** resolves it to file and path. |
| Bad rule files never used | `validate_texts` pipeline **(built)**: YAML -> JSON Schema -> Pydantic -> unit lint -> cross-file checks. `RuleSetManager` **(built)** keeps the last valid set active, refuses invalid edits, returns exact file/line/field/rule_id. |
| Design valid only against its rule set | `Design.ruleset_id` is a content hash of the parsed rules **(built)**; snapshots of every activated set are stored so a design can be re-run against exactly that set. |
| Human approval before "Released" | State machine `DRAFT -> CHECKED -> IN_REVIEW -> APPROVED -> RELEASED`; export packages are labelled `UNRELEASED` until an approval record exists. Rule edits use the same propose/approve/activate gate **(built)**. |
| Never silently change user geometry | Ingest stores the original untouched; healing/normalisation produce a `GeometryChange` list (tolerance, volume delta, faces changed); anything beyond tolerance blocks until the user confirms. Before/after viewer reads the same data. |
| Rule-checked != structurally analysed | Report schema has two separate sections. `AnalysisProvider` interface (FEA/CFD hook) returns `NOT_RUN` by default. The UI and PDFs print: "Rule checks against rule set X. Not a structural analysis or certification." |
| Units explicit, SI internal | Rule field names carry units (`min_wall_thickness_mm`); a schema lint **(built)** rejects unit-less numeric fields; `units.to_si` **(built)** converts at load. API payloads use SI plus an explicit `unit` for display. |
| Fail loudly | Typed exceptions with an actionable message and location; see sample "bad" files **(built)** that Phase 1 tests must reject with specific messages. |

## 3. Stack and why

| Area | Choice | Why |
|---|---|---|
| Geometry kernel | CadQuery on OpenCascade (pinned) | Python-native, STEP/IGES/STL I/O, booleans, lofts, healing via OCP. Installs with pip (verified here: CadQuery 2.8 on Python 3.13). pythonOCC is a fallback for APIs CadQuery does not wrap; OCP is reachable directly from CadQuery. |
| Meshes | trimesh + numpy | Mesh repair, watertightness, volume, fast tessellation checks, glTF export. |
| Backend | FastAPI, Pydantic v2 | Typed API + OpenAPI; same Pydantic models as the rule loader. |
| Jobs | **Dramatiq + Redis** (proposed) | Geometry jobs are minutes-long and CPU-bound, must be retryable and observable. Dramatiq is lighter than Celery with sane retries; the job interface hides it, so swapping is cheap. |
| DB / files | PostgreSQL + S3-compatible store (MinIO locally; Phase 1 uses local disk behind the same paths, S3 lands in Phase 2) | Relational versions/approvals/audit; large CAD, GLB and ZIP artifacts out of the DB. |
| Frontend | React + TypeScript + Vite, react-three-fiber/three.js, TanStack Query, Zustand for viewer state, Monaco for the YAML editor | Requested stack. Monaco gives YAML editing with inline markers from our validator. |
| Rules | YAML + JSON Schema (YAML-written) + Pydantic, ruamel for line numbers/round-trip | Requested. JSON Schema is the contract engineers read; Pydantic gives typed access and cross-field rules; a drift test **(built)** keeps them aligned. |
| Packaging | Docker Compose (api, worker, redis, postgres, minio, web) | One command local stack; CI uses the same image. |
| 2D outputs | ezdxf (DXF), ReportLab (PDF), openpyxl (XLSX) | Pure Python, deterministic output. |
| Optional LLM | Vision/NL only for sketch interpretation and rule Q&A, behind a feature flag. Output is always a *proposal* the user confirms; never reaches the generators unconfirmed. |

## 4. Module map

```
backend/dronecad/
  rules/        (built)  errors, units, yamlio, schemas, models, crossrefs, loader, ruleset,
                         diff, manager (propose/approve/activate/audit), lint, cli
  geometry/     (built: airfoil.py)  ingest/ (P1), healing, orientation, classify, params
  generate/     (P2)     composite.py, foam_plastic.py, sheet.py, common feature/part model
  joints/       (P2)     spar_sleeve, bolt_pattern, pins, tongue_groove; mating-feature pairing
  components/   (P3)     library, placement, pocket/mount/cable/hatch, re-solve loop
  mass/         (P1,P3)  per-part mass, rollup, CG, inertia, budget compare, reduction hints
  validate/     (P2)     Check protocol + built-in checks, AnalysisProvider hook
  export/       (P2,P4)  step/stl/dxf/pdf/bom/cut-files/zip, gltf (+ metadata, edges)
  animation/    (P4)     keyframe track builders (exploded, assembly, control surface, paths)
  app/          (built P1) FastAPI (main), SQLAlchemy models (db), job runner + Dramatiq actors (jobs, worker), pipeline (ingest/publish jobs)
  geometry/     (built P1) ingest, analysis, gltf, airfoil;  mass/ (built P1) rollup
  dfm/          (built)  DFM geometry measurements, process feasibility, cost/capacity estimates, production plan (docs/MASS_PRODUCTION.md)
  geometry/assembly.py + app/assembly_service.py (built) multi-body STEP/IGES import: per-body repair log, open-surface
                         diagnosis, role PROPOSALS (config/rules/ingest_classification.yaml, ING-* rule ids), mirror pairs,
                         duplicates, capped interference; GET/PUT /api/uploads/{id}/bodies; parts ASM-nnn-Bxxx
frontend/ (P1..)        pages listed in the brief; viewer is its own package
config/{rules,schemas}  (built)  company rules and their schemas
samples/                (built)  deterministic golden CAD generator + manifest of ground truth
```

## 5. Frames, units, conventions
* Aircraft frame: **X aft, Y starboard, Z up**, origin at the fuselage-nose datum. Left/right wings are
  mirror copies; a single panel is generated from y=0 outward and mirrored.
* Stored internally in SI (m, kg, Pa, rad); CAD kernel work is done in mm because OCCT tolerances are
  tuned for it, converted at the boundary. Display units: mm and g.
* Station lines: span stations in % semi-span; chord positions in % chord; CG in % MAC.

## 6. Pipeline

```
upload -> [ingest job] parse, heal, unit/axis detect -> GeometryChange list
       -> [classify job] part type + parameters (span, chord, taper, sweep, twist, dihedral, airfoils)
       -> user confirms detected parameters (UI)           <- gate, nothing proceeds on guesses
       -> choose build method per section (or auto)
       -> [generate job] parts -> joints -> components (re-solve loop)  [pure, rule-driven]
       -> [validate job] checks -> PASS/WARN/FAIL with 3D location + fix hint
       -> [mass job] rollup, CG, budget
       -> [publish job] GLB + metadata + animation tracks
       -> review -> approve -> release -> export package
```
Every job writes immutable artifacts keyed by content hash, so re-runs with identical inputs are
cache hits and diffs are exact.

### Multi-body (assembly) import (built)
A STEP/IGES file with loose shells/surfaces and several bodies, or several solids (ING-DET-001), is imported body by body
instead of being sewn into one model. Closed shells with reversed normals are flipped (logged `ORIENTATION_FLIPPED`, no shape
change) and made into solids; open shells and lone faces stay as `OPEN_SURFACE` bodies with every free edge counted and
located, excluded from mass; bodies failing BRepCheck stay unchanged as `INVALID` (volume untrusted unless a person accepts it).
Nothing is merged, dropped or reordered: body index = file order, so labels (B001) and part numbers (ASM-001-B001) are stable.
Each body gets a geometric role PROPOSAL (skin, rib/plate, core, spar/tube, hardware, block, complex) with confidence and a
reason citing its ING-* rule; roles, materials and a free `process_family` tag are applied only after a person confirms them
(`PUT /api/uploads/{id}/bodies`, `confirmed_by`). Meshes are cached at ingest so publishing needs no second read of the file.
Design generation refuses assemblies (`ASSEMBLY_NOT_SUPPORTED`).

### Generator contract (P2+)
`generate(geometry: ConfirmedGeometry, ruleset: RuleSet, options: JobOptions) -> Design`
`Design` = tree of `Part`s, each with `part_no`, name, material id, process, B-rep (STEP), mass, and a
list of `Feature`s `{kind, rule_id, rule_version, params, location}`. Part numbering is derived from the
tree path (e.g. `WNG-R-RIB-007`), so identical inputs give identical numbers.

### Component re-solve (P3)
Components are *constraints* on a design: `place(component, section, position)`. The solver
re-runs the section generator with all placed components as inputs (pockets, mounts, channels, hatches,
reinforcement), then re-validates. It is a pure function of the full component list, so adding or
removing one gives the same result as designing with that final list from scratch.

### Validation (P2)
`Check` protocol: `run(design, ruleset) -> list[Finding]` where `Finding = {rule_id, status: PASS|WARN|FAIL,
location (part, point/bbox), message, suggested_fix}`. `check_type` in `airworthiness_checks.yaml` selects
the implementation (**(built)** enum and required parameters). `AnalysisProvider` is the FEA/CFD hook; its
results live in a separate report section and default to `NOT_RUN`.

## 7. Viewer data path (first-class)
* Server tessellates each part from the B-rep (OCCT) at 2 LODs, writes **one GLB per version**:
  node name = `part_no`; `extras` carry material, process, mass, status, rule ids; sharp edges are
  emitted as `LINES` primitives so wireframe/hidden-line need no client-side edge detection.
* Animations are **keyframe track JSON** next to the GLB, not baked glTF animations: `{part_no: [{t, pos, quat}]}`
  plus step metadata (fasteners, tools, text). The client plays/scrubs/speeds them uniformly, and the same
  steps feed the assembly-instruction PDF so the two cannot disagree.
* Overlays (mass heatmap, thickness map, CG, findings pins) are data layers keyed by `part_no`, drawn client-side.
* One selection store drives viewer, part tree, BOM and report, so clicking any of them highlights the others.
* Performance: instancing for repeated parts (ribs, fasteners), LOD swap, progressive load (assembly
  skeleton first), bounding-volume picking; a read-only mobile mode uses LOD 1 and disables heavy overlays.

## 8. Rule governance **(built)**
`config/rules/*.yaml` + `config/schemas/*.schema.yaml`. Lifecycle: live validate -> propose (diff + rule-level
change list + impact hook) -> approve (different person) -> activate (atomic write, snapshot, audit line).
Startup with a corrupt file falls back to the last valid snapshot and surfaces the issues. Example values are
labelled `PLACEHOLDER` in the file header and in every CLI run; `validate-rules --require-released` fails CI
for release builds until engineers replace them.

## 9. Security and roles
**(built)** Local accounts (scrypt passwords, HMAC-signed sessions, lockout), roles viewer / designer / reviewer / approver / rule_admin / admin from `config/rules/roles.yaml`, a permission enforced on every route, release sign-off with separation of duties and a hash-chained audit trail: see docs/RELEASE_WORKFLOW.md. Modes: `DRONECAD_AUTH=on` (server), `local` (desktop), `off` (dev/tests). SSO/OIDC is not built.
Uploads are untrusted: parsed in a sandboxed worker (no network, CPU/memory/time limits). Audit trail is
append-only. Artifacts are addressed by hash.

## 10. Assumptions I made (change any of them)
1. Single-tenant, one company, on-prem or private cloud via Docker Compose.
2. Left/right symmetry is assumed unless the upload says otherwise.
3. STEP/IGES are primary; STL/OBJ reconstruction is best-effort, flagged as such on the design.
4. Native CAD formats go through a converter you provide (e.g. exported STEP); none are bundled.
5. Dramatiq/Redis for jobs; swap is a one-file change.

## 11. Risks
* Mesh -> parametric reconstruction is inherently lossy; mitigated by confirmation gates and a clear "mesh-derived" label.
* Boolean robustness in OCCT on thin lofted skins; mitigated by tolerance-aware healing, fuzzy booleans, and golden tests with the sample set.
* Rule values are placeholders; generators are only as good as the engineers' numbers.
