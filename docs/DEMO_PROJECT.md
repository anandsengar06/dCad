# Built-in demo project

A complete sample project that new users create with one click to see what every feature produces. It is made through the real API with the real active rule set; nothing is hand-faked.

## How it is built
`backend/dronecad/demo/`: `asgi_client.py` calls the app's own routes in-process with the caller's credentials (so permissions, audit and rule checks are the normal ones); `steps.py` is the ordered list of 18 steps; `api.py` the routes; `tour.py` the tour text; `guard.py` the server-side rules.
Routes: `GET /api/demo-project`, `POST /api/demo-project` (202 build, 200 when it already exists), `POST /api/demo-project/reset`, `GET /api/demo-project/tour`. Permission for the POSTs is `generate_design`; the handler also requires `upload` and `edit_point_masses` (reset also `trash`, enforced by the real DELETE route). No new permission and no change to `roles.yaml`.
Progress uses the existing registry (`progress.py`, kind `project`, analysis `demo`, "Step n/m: ..."). The build is a background thread, idempotent (fixed project name `DEMO - Mini UAV (sample data)`, code `DEMO`, key `mini-uav-v1`), resumable (created ids are saved in `Project.demo_state` after each call) and deterministic.

## Steps (about 100 s on a developer machine)
1 project; 2-4 upload + confirm wing, fuselage section, tail; 5 assembly (24 bodies, roles proposed, default rule-set material, auto-assign PREVIEW only); 6 mesh guard on `bad_mesh_holes.stl`; 7 printed wing (strobe hatch, aileron 0.60-0.95, quick-release, technique `3d_printed`); 8 printed fuselage (battery pocket, quick-release, A1 + PLA); 9 flight-controller point mass; 10 mounts; 11 recovery hatch; 12 harness; 13 keep-out (GPS vs carbon: gap 17 mm vs 40 mm required); 14 bay check + swappable bay + canopy + fit-check set; 15 fit-check print + one DEMO event; 16 payload swap check; 17 plans + linkage check.
Not built: variants and a change-request comparison (each would add generated versions), a servo pocket (refused by the generator on the sample fuselage and too tall for the sample wing), a printed tail (the 10 mm spar tube does not fit the 8.2 mm sample tail).

## Safety
- Data: `projects.demo_key` / `demo_state` (JSON). No API field sets or clears them.
- `DEMO_PROJECT_NOT_RELEASABLE` (409, with hint) on submit, review, waive, approve, release; release status shows `demo: true` and every action disabled with "Demo project: cannot be released".
- Exports: design package zip is named `...-DEMO.zip`, contains `DEMO_NOTICE.txt`, a DEMO line in every .md/.txt/.csv/.svg, a DEMO sheet in .xlsx, `manifest.json` has a `demo` block and refreshed hashes; BOM json/csv are marked.
- Statistics: the dashboard totals, parts, mass, warnings and the featured design exclude demo projects. The sourcing directory is company-wide and the demo writes nothing to it.
- Materials library (global): not touched. Only RELEASED library materials are ever suggested, and the demo releases none. `samples/demo/EXAMPLE_materials.csv` is an optional file a user may import knowingly.
- Trash: the demo is an ordinary project in the trash; reset = trash + rebuild; purge needs the exact name; names are not unique so there is no clash.
- Samples: `samples/demo/` (copied from `samples/cad`, plus `mini_uav_assembly.step` made by `make_mini_assembly.py`) is bundled by `desktop/dronecad.spec`; `DRONECAD_SAMPLES_DIR` overrides the lookup (the launcher sets it).
