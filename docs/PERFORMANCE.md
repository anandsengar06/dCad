# Performance: why the app felt choppy, what was changed, before/after

The owner reported that "the software has become too choppy and slow to use", mostly on the Windows desktop app and mostly in the
3D view. This page records what was measured, the causes in order of impact, the changes, and the numbers before and after.
Nothing here changes a check, a rule id, a warning, an approval or any generated part: the changes are in how the model is drawn,
how files are delivered, and (section "Build and analysis speed") how the same calculations are spread over the CPU cores.

## How it was measured

* Data: a fresh state with the two sample flows the e2e tests run: `samples/demo/mini_uav_assembly.step` with
  `samples/demo/EXAMPLE_materials.csv` (24 bodies, Simple mode) and the wing-on-fuselage flow of `frontend/e2e/wing_fuselage.cjs`
  (design v5: wing in 2 segments, fuselage segment, spar, pins, quick-release pins, aileron; 15 parts). The 92-body customer assembly
  is not in `samples/`, so it was not measured.
* Browser: Playwright Chromium with software WebGL (`--use-gl=swiftshader`), 1440x900, a fresh browser context per run (cold cache),
  medians of 3 runs, once without and once with a 4x CPU throttle (CDP `Emulation.setCPUThrottlingRate 4`, an office PC).
* Per page: first contentful paint; the time until the page's main element exists; the time until the first frame that draws the
  3D model (a frame with 20 or more WebGL draw calls); total blocking time and the longest main-thread task (Long Tasks API) up to
  3 s after that; then 6 s with no input: main-thread CPU (CDP `TaskDuration`), WebGL draw calls per second, API requests; then 3 s of
  dragging across the 3D view (orbit): animation frames per second and the 95th-percentile frame gap.
* API timings for every `/api` call the pages make (request to response end).
* Memory: open three designs one after the other in the viewer, three rounds, and read the JS heap, the ArrayBuffer memory and the
  live WebGL buffers after each round.
* CPU profiles (CDP Profiler) of the viewer while loading and while orbiting, to find the functions that cost the time.
* The machine is shared with two other agents, so absolute numbers are noisy. Before and after were run back to back on the same
  machine against two servers started from copies of the same state (old code on one port, new code on the other).
  Software WebGL makes every frame far more expensive than on a real GPU; the fps numbers show the direction, not what a GPU does.

Scripts (not part of the app): `measure.cjs`, `profile.cjs`, `memleak.cjs`, `loadtl.cjs` in the session scratch directory; the method
above is enough to repeat them.

## Causes, ranked by impact

1. **A press on the 3D view froze the page for 3 to 15 seconds** (DesignViewer, Simple workspace, Viewer, Confirm: every page with
   the shared `Scene`). The model file carries an edge overlay as line segments (design v5: 255 000 segments). On every pointer
   press and click, react-three-fiber ray-casts the whole model, edges included, and three.js tests lines with a 1 world-unit
   threshold. The model is in metres, so a 1 m threshold made almost every one of the 255 000 segments a "hit", and the event
   system then built an event object for each hit. Profile while orbiting: 6.0 s of 8.5 s in the event handler, 0.4 s in
   `intersectObject`. Measured orbit rate: 0.6 to 0.8 frames per second, 95th-percentile frame gap 3.1 to 3.6 s (14 s with the
   4x throttle). This is the "choppy" 3D view.
2. **The 3D view redrew 60 times a second while nothing moved.** Every `Canvas` used react-three-fiber's default continuous loop.
   Idle main-thread CPU on any page with a 3D view: about 100 % with software WebGL (400 to 3 500 draw calls per second);
   on a real GPU this is a permanent GPU and CPU load that also slows everything else on the PC (and drains laptop batteries).
3. **Huge edge overlays.** Each curved B-rep edge was sampled at 40 points however short it was; printed parts are full of
   sub-millimetre curved edges (median edge segment 0.1 mm), so the edge lines were 6 MB of the 8 MB model file and 511 000 line
   vertices to draw every frame, about 4x the triangles.
4. **Every design opened stayed in memory until the tab closed.** The viewer cloned the model with new normals and new materials per
   part on every mount and on every selection change, and never disposed them; drei kept every parsed file in its cache.
   ArrayBuffer memory grew by about 20 MB per three designs opened (60 -> 80 -> 100 MB after rounds 1 to 3).
5. **Smooth-shading normals took 0.6 s on the main thread per opened viewer** (three's `toCreasedNormals`, string hashing per
   corner) and the same again for the part thumbnails of the same file.
6. **One 1.9 MB JavaScript file for every page** (three.js, the viewer and every page), parsed before the first screen. With the
   4x throttle the Simple home page had a 3.0 s long task at start.
7. Minor: no compression for JS, CSS and JSON (matters for the web app over a network, not for the desktop on localhost); no cache
   headers on the content-hashed `/assets` files; the 3D model downloaded twice on the Simple workspace (viewer and thumbnails); the
   production-pack progress poll (5 requests per second while the pack is prepared) also ran in hidden tabs.

Not a cause: the API. Every endpoint these pages call answered in 10 to 150 ms (median `GET /api/designs/{id}` 60 to 110 ms,
`/api/dashboard` 15 to 100 ms); no N+1 pattern showed up in the timings. The polling intervals of the pages (React Query) already
stop in hidden tabs and when a job is done.

## What was changed

Frontend, 3D viewer (`frontend/src/components/Scene.tsx`, `viewerGeometry.ts`):

* Edge lines are never ray-cast (`raycast` is a no-op on them). Parts are still picked by their faces, which lie under their edges.
* Render on demand (`frameloop="demand"`): a frame is drawn when the camera moves, the model loads, the selection, visibility, render
  mode, explode, drag, CG / keep-out overlays or theme change. Every effect that changes the scene calls `invalidate()`. The dashboard
  hero keeps the continuous loop only while it auto-rotates (it stops when the user grabs it), so the spinning hero still spins.
* Device pixel ratio capped at 1.5 (`dpr={[1, 1.5]}`) and the high-performance GPU requested (laptops with two GPUs).
  `preserveDrawingBuffer` stays on: with render-on-demand the last frame must stay readable (screenshots of the view, the e2e checks).
* Edge overlays are simplified when the model is loaded: along each chain of edge segments, points closer than about 1 mm
  (0.1 mm for small parts) to the last kept point, or on a straight continuation within 1.5 degrees, are dropped; chain ends are kept.
  Design v5: 511 000 -> 45 000 edge vertices, in 40 ms. Screenshots before/after look the same. The thumbnails use the same overlay.
* `creasedNormals`: the same algorithm as three's `toCreasedNormals`, with typed arrays and numeric hash keys. A unit test checks the
  normals are bit-identical to three's on several shapes; on design v5 0 of 1 million values differ. 0.57 s -> 0.23 s.
* Disposal: materials are shared per look (colour, selection, opacity, mode) and disposed with the view; the per-view geometry, the
  overlays and the explode trace lines are disposed; the parsed file is dropped from drei's cache 30 s after the last viewer that
  shows it closes (reopening within 30 s reuses it).

Frontend, loading:

* Route-level code splitting: every page is its own chunk (`React.lazy` in `App.tsx`); three.js and the viewer load only for pages that
  draw 3D. `CLASS_COLOR`/`GOLD` moved to `components/colors.ts` and `nativeFormatHelp` to `nativeFormats.ts` so light pages do not pull in
  the viewer. Once the first screen is up, the code of the 3D pages is fetched in idle time. Main chunk 1 894 KB -> 241 KB.
* The production-pack progress poll skips its requests while the tab is hidden.

Backend (`backend/dronecad/app/main.py`, `backend/dronecad/geometry/gltf.py`):

* GZip for text answers (JSON, JS, CSS); zip packages, GLB models, STEP files, images and fonts are passed through untouched.
* `/assets/*` (content-hashed by Vite) are served with `Cache-Control: public, max-age=31536000, immutable`; `index.html` with
  `no-cache`, so a new version is picked up at once.
* GLB models (`/api/uploads/{id}/glb`, `/api/designs/{id}/glb`) carry an ETag and `Cache-Control: no-cache`: the browser revalidates and
  gets a 304 instead of downloading the model again. A rewritten file (orientation, skipped bodies) gets a new ETag.
* New designs sample each curved B-rep edge at about one point per millimetre (3 to 40 points) instead of always 40. Display only;
  `brep_edge_segments` feeds nothing but the GLB overlay. Existing designs keep their files; the viewer simplifies them on load.

Tests added: `frontend/scripts/test-edges.mjs` (edge simplification, bit-identical normals; part of `npm run test:unit`),
`backend/tests/test_gltf_edges.py`, `backend/tests/test_perf_http.py` (asset cache headers, index revalidation, gzip only when asked,
GLB not compressed, ETag 304).

## Before / after

Median of 3 runs each, Chromium with software WebGL, same machine, back to back. "Model drawn" = first frame with the 3D model.
"Orbit" = 3 s of dragging the 3D view. Idle = 6 s without input after loading.

### No CPU throttle

| Page | Main element (ms) | Model drawn (ms) | FCP (ms) | Blocking time (ms) | Longest task (ms) | Idle CPU % | Idle draw calls/s | Orbit fps | Orbit p95 frame (ms) | JS (KB) |
|---|---|---|---|---|---|---|---|---|---|---|
| Home (Simple) | 1164 -> 778 | 1138 -> 746 | 132 -> 76 | 817 -> 409 | 867 -> 459 | 0 -> 0 | 0 -> 0 | - | - | 1894 -> 288 |
| Simple workspace (design v5) | 538 -> 1101 | 2296 -> 1681 | 180 -> 80 | 2353 -> 880 | 936 -> 304 | 103 -> 6 | 395 -> 40 | **0.6 -> 41.7** | **3550 -> 33** | 1894 -> 407 |
| Advanced Dashboard (hero spins) | 1908 -> 1442 | 1380 -> 1189 | 184 -> 116 | 1761 -> 359 | 583 -> 328 | 102 -> 100 | 415 -> 900 | 14.6 -> 32.7 | 83 -> 33 | 1894 -> 356 |
| Project | 327 -> 310 | - | 168 -> 124 | 0 -> 0 | 0 -> 0 | 2 -> 2 | 0 -> 0 | - | - | 1894 -> 95 |
| DesignResult | 530 -> 1054 | - | 164 -> 120 | 561 -> 312 | 327 -> 275 | 1 -> 2 | 0 -> 0 | - | - | 1894 -> 407 |
| DesignViewer (design v5) | 1220 -> 1671 | 1120 -> 1545 | 128 -> 120 | 2018 -> 549 | 540 -> 337 | **103 -> 0** | 473 -> 0 | **0.8 -> 37.8** | **3083 -> 50** | 1894 -> 351 |
| Simple workspace, 24-body assembly | 718 -> 1216 | 408 -> 830 | 116 -> 136 | 267 -> 350 | 220 -> 236 | **85 -> 0** | 3499 -> 0 | 59.9 -> 60.4 | 17 -> 17 | 1894 -> 407 |

### 4x CPU throttle (office PC)

| Page | Main element (ms) | Model drawn (ms) | FCP (ms) | Blocking time (ms) | Longest task (ms) | Idle CPU % | Idle draw calls/s | Orbit fps | Orbit p95 frame (ms) | JS (KB) |
|---|---|---|---|---|---|---|---|---|---|---|
| Home (Simple) | 3914 -> 2542 | 3938 -> 2475 | 440 -> 240 | 3190 -> 1685 | 3024 -> 1583 | 0 -> 1 | 0 -> 0 | - | - | 1894 -> 288 |
| Simple workspace (design v5) | 2874 -> 3496 | 7558 -> 5913 | 364 -> 244 | 4468 -> 3869 | 3079 -> 1634 | 103 -> 19 | 255 -> 43 | **0.2 -> 21.4** | **13900 -> 133** | 1894 -> 407 |
| Advanced Dashboard (hero spins) | 3662 -> 3286 | 3945 -> 3741 | 392 -> 364 | 4021 -> 2663 | 2142 -> 1444 | 103 -> 101 | 315 -> 425 | 10.7 -> 14.6 | 150 -> 100 | 1894 -> 356 |
| Project | 752 -> 1304 | - | 360 -> 328 | 49 -> 64 | 77 -> 86 | 7 -> 7 | 0 -> 0 | - | - | 1894 -> 95 |
| DesignResult | 2464 -> 2642 | - | 416 -> 268 | 3530 -> 1769 | 1344 -> 858 | 4 -> 6 | 0 -> 0 | - | - | 1894 -> 407 |
| DesignViewer (design v5) | 3430 -> 1146 | 3919 -> 2860 | 268 -> 176 | 4093 -> 1717 | 2174 -> 1197 | **102 -> 0** | 393 -> 0 | **0.2 -> 33.7** | **14266 -> 50** | 1894 -> 351 |
| Simple workspace, 24-body assembly | 1321 -> 1176 | 1068 -> 1006 | 244 -> 176 | 546 -> 469 | 289 -> 277 | **100 -> 0** | 2118 -> 0 | 45.4 -> 59.8 | 33 -> 17 | 1894 -> 407 |

Memory, opening designs 5, 4 and 1 in the viewer one after the other, three rounds (after GC, past the 30 s keep time):

| Round | ArrayBuffer MB before -> after | JS heap MB before -> after |
|---|---|---|
| 1 | 60.3 -> 1.3 | 9.5 -> 9.0 |
| 2 | 80.5 -> 1.3 | 10.7 -> 9.8 |
| 3 | 100.6 -> 1.3 | 11.5 -> 10.6 |

Reading the tables:

* The freeze on press is gone: orbiting the design went from under 1 frame per second (a 3 to 14 s stall at the first press) to
  34 to 42 fps with software WebGL. On a real GPU the drawing itself is much cheaper, so it should be fluid.
* An idle 3D view no longer uses the CPU/GPU (100 % -> 0 %), except the dashboard hero while it spins on purpose.
  The Simple workspace still shows some idle CPU while the production pack is prepared in the background (its progress poll).
* Pages without 3D load less code and block less (Home blocking time halved, the 3 s start-up task with the 4x throttle is 1.6 s).
* "Model drawn" on DesignViewer is faster; the small 24-body assembly is drawn 0.1 to 0.4 s later on a cold first load because the page
  code now arrives as separate files (one more round trip before the model request). Once the app is open, the 3D pages' code is
  fetched in idle time, so moving from Home to a design does not pay this.
* "Main element" for some 3D pages appears later only because the canvas element is now created after its code chunk loads;
  the model itself is not drawn later (see "Model drawn").
* The GLB sizes in these runs are unchanged because the seeded designs were generated by the old code; a design generated with the new
  edge sampling is smaller (see below).

Model file size for new designs: the same `wing_fuselage.cjs` flow run with the old and with the new code gives the same designs and
the same findings (status, check and rule id of every finding identical for all five designs), and smaller model files:

| Design (wing_fuselage flow) | model.glb old | model.glb new |
|---|---|---|
| v1 wing, 3D printed | 7.07 MB | 3.83 MB |
| v4 wing only, quick-release | 3.92 MB | 2.37 MB |
| v5 wing on fuselage with aileron | 8.14 MB | 4.30 MB |

With `preserveDrawingBuffer` kept on (needed so the last frame stays readable, see above), a re-run gave the same picture:
DesignViewer orbit 38.6 fps, idle CPU 0 %; Simple workspace orbit 43.0 fps. The JS total of a page now also counts the idle-time
prefetch of the 3D pages' code (about 490 KB), which loads after the first screen.

## What to check on the owner's Windows PC

These could not be measured here (Linux container, software WebGL, local SSD):

* **Is WebGL hardware accelerated in the app window?** The desktop launcher opens Edge (or Chrome/Brave) with `--app=<url>` and its own
  profile (`%LOCALAPPDATA%\DroneCAD\...`); it passes no flag that disables the GPU. But Edge falls back to software rendering when the
  GPU or driver is block-listed, when "Use graphics acceleration when available" is off in that profile, or over Remote Desktop. The
  app window has no address bar, so open `edge://gpu` in a normal Edge window of the same Windows user and check that "WebGL" says
  "Hardware accelerated". "Software only" or SwiftShader/WARP there means every frame is drawn by the CPU, which matches
  "choppy". Fix: update the graphics driver; on laptops with two GPUs set Edge to "High performance" in Windows Settings > System >
  Display > Graphics.
* **High-DPI screens:** the canvas is now capped at 1.5x; at 200 % scaling this is about half the pixels it drew before.
* **Antivirus:** real-time scanning of `%LOCALAPPDATA%\DroneCAD\state` (SQLite database, uploaded and generated STEP/GLB files, packages)
  slows file-heavy steps. Add an exclusion for that folder if the company policy allows.
* **State on a network drive:** if `DRONECAD_STATE_DIR` or `%LOCALAPPDATA%` is redirected to a network share (roaming profiles),
  SQLite locking and every model download go over the network. Keep the state on a local disk.
* **Designs build in their own processes** (`JOB_BACKEND=process` in the desktop launcher, see below). On a PC with little memory
  (8 GB or less) and two designs building at once, Windows may page; start DroneCAD with `JOB_BACKEND=thread` to build in the app
  process as before.
* **Old browser:** Edge must be a current Chromium Edge (Windows 10/11 ship it). Old EdgeHTML or Internet Explorer will not work well.
* **The 92-body assembly** was not available here; open it in the Simple workspace and the viewer and check orbit and selection.

## Build and analysis speed (v0.6.0)

The second request was "make the app faster" for building designs and for the production, moulding, CNC and quality plans. Measured
with the full demo (every sample design and plan the demo script builds, one after the other, 4-core Linux container):

| Step | Before | Faster ray cast + all cores | + designs in their own processes |
|---|---|---|---|
| Production, mould, CNC and quality plans | 138 s | 58 s | 49 s |
| Printed wing | 67 s | 57 s | 46 s |
| Aileron version | 142 s | 111 s | 88 s |
| Fuselage | 21 s | 17 s | 14 s |
| Servo wing | 38 s | 32 s | 27 s |
| Tail | 19 s | 19 s | 15 s |
| EPP and composite variants | 202 s | 192 s | 111 s |
| **Total** | **648 s** | **505 s** | **368 s** |

What was changed:

* **Ray casting** (`dfm/geometry.py`, `axis_first_hits`; used by the wall-thickness, undercut and draw-direction checks): one
  vectorised pass over every (ray, candidate triangle) pair instead of a Python loop per grid cell. Same arithmetic in the same order,
  so every distance is identical to the last bit (`tests/test_dfm_raycast_speed.py` compares it with the plain per-ray version).
  About 2.3x faster on the demo parts.
* **All cores for per-part work** (`dronecad/parallel.py`, `pmap`): the production plan measures each distinct part, and the moulding
  plan analyses each moulded part, in a pool of worker processes (`DRONECAD_WORKERS`, default the number of cores minus one, at most
  6). Results are put back in part-number order, so reports are the same as before. Falls back to one process when there is one part,
  `DRONECAD_WORKERS=1`, or the pool cannot start.
* **Designs in their own processes** (`app/jobs.py`, `JOB_BACKEND=process`, now the default): each design build runs in one of two
  worker processes, so two designs build at once and the app keeps answering while they do. Progress still shows live. If a worker
  stops (for example out of memory), the design is marked failed with `WORKER_STOPPED` and a hint, never left "building". Ingest and
  release still run in the app process.
* **Memory goes back:** each design builds in a fresh process that ends when the design is done (a big build can use 3 GB or
  more); the per-part workers are closed after a minute without work; and every worker ends on its own when DroneCAD ends, even
  when it was closed from Task Manager or crashed. The two design workers share the cores between them for their per-part work.

Checked: every file and database row of the full demo built with the old code and with the new code compared after removing dates,
generated ids and timings; the only differences are those that also differ between two runs of the old code (time stamps, hashes of
files that hold time stamps, random ids and the order of two layout entries in DXF files, the name of a cache file that is a hash of its own inputs).

Not changed, on purpose:

* **The interference check stays in one process.** Running its booleans in worker processes was 40 % faster but moved the last digits
  of some volumes, because a shape sent to another process comes back slightly different. Results must be the same every time, so it
  was left as it is.
* **Threads do not help the CAD booleans:** OpenCASCADE already uses all cores inside each boolean (about 62 % of build time).

## Build progress (percent in "Making your pack")

While a single design builds, the server reports how much of the build is done (`GET /api/progress/design/{id}/make`: `pct`,
`pct_cap`, `pct_age_s`, plus the name of the step it is on). The build is split into steps, each sized by its measured share of the
build time on the demo wing (two designs building at once, Windows, December 2026):

| Build | Steps and measured seconds |
|---|---|
| Printed wing with a blended tip (87 s) | read the CAD 3 · wing segments 25 · tip shape 6 · tip fit 10 · mass and print orientation 13 · print checks 6 · part files 5 · plates and BOM 3 · drawings 13 · checksums 3 · 3D model ~5 |
| EPP moulded wing with a printed tip (115 s) | read the CAD 2 · shells and spar channel 10 · tip 17 · locating keys 11 · moulding checks 24 · manufacturability checks 33 · EPP rule checks 14 · files 4 · 3D model ~5 |

Inside a step the percent moves by real counts (wing segment 2 of 3, part 4 of 6, file 12 of 30); a step without a loop moves it when
the step ends. The percent never goes down. The page eases the bar towards the end of the step running now (`pct_cap`), never past
it, so it keeps moving during a long step. Composite and foam builds use rough shares until they are measured. The shares are in
`app/pipeline.py` (`BUILD_SHARES`), `generate/design.py`, `generate/epp_design.py`, `generate/wingtip.py` and `export/package.py`.
