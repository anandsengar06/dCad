# Simple mode

Simple mode is the default view. It is a frontend layer over the existing APIs: no backend behaviour, rule, permission, role or version changed. The **Advanced** switch in the header returns the full interface exactly as it was (every page and tab). The choice is remembered per browser (`localStorage` key `dronecad.advanced`, read and written inside try/catch); `?advanced=1` and `?simple=1` force a mode. Existing deep links (`/designs/:id`, `/uploads/:id/...`) work in both modes; `?full=1` on the simple workspace and home pages shows the existing full page for the same address (with a "Back to the simple view" bar).

Designed first for a production person: parts, materials, work and print instructions, export files, in as few clicks as possible.

## Non-negotiables kept

Deterministic checks, every finding traced to its rule id (shown in small text on each issue), invalid rule files never used, release approval server-enforced and unchanged (author may not approve own design; placeholder rules block as before; the existing release panel is one button away), the app never silently changes geometry, a person confirms the part type and unit scale (one screen, one button, under a plain statement of what was detected), the not-structural-analysis / not-airworthiness / PLACEHOLDER note is on every simple screen and the header bar stays, SI internally, errors keep CODE + message + hint (a plain sentence is added in front).

## Baseline (measured, advanced UI, `frontend/e2e/baseline_walk.cjs`, clean wing `wing_rough_in_metres.step`, auth off)

| | Home shortcut path | Project path (no shortcut) |
|---|---|---|
| Clicks | 6 | 9 |
| Typing / choices | 2 typed fields (your name x2), 1 file chosen | 3 typed (project name, your name x2), 1 file chosen |
| Total actions | 9 | 13 |
| Distinct screens | 5 (Home, Confirm, Project, Design workspace, Design) | 6 (Home, Project, Confirm, Project, Design workspace, Design) |
| Full page loads | 1 | 1 |

Clicks, in order (home path): Upload & start, tick "I confirm the unit scale", Confirm and build model, New design, Generate design, Download package. Seconds from drop to the design page: about 67 (EPP not yet loaded in that run: the workspace let the script generate before the technique list arrived, so it made a 3D-printed design; the new Make screen waits for the recommendation).

Top bar in Advanced mode at that baseline: 14 links (since 2026-12 Approvals is gone and Rule values was added; Simple mode has three links: Projects, Library, Help) (Projects, Techniques, Sourcing, Materials, Bay, Fit-check, Checks, Changes, Approvals, Users*, Audit, Demo project, Trash, Guide; *Users needs `manage_users`; 13 without it). Design page: 17 tabs (Parts, BOM, Validation, Balance, Harness, Keep-out, Mounts, Recovery, Print plan, Components, Control surfaces, Production, Work instructions, Moulding, Quality, CNC, Export; a foam or EPP design adds Cut files / EPP moulded or Layup variants). The tutorial has 17 numbered steps in parts 1 and 2 (numbered headings in parts 1 and 2).

## Click counts: baseline, first Simple mode, workspace

| | Advanced UI (baseline) | Simple mode v1 (Home, Check, Make, Result as pages) | Simple mode v2 (workspace) |
|---|---|---|---|
| Clicks, home shortcut path | 6 | 4 (Drop, Looks right, Make, Download) | **3** (Drop, Looks right + make, Download) |
| Typed fields | 2 | 0 | 0 |
| Actions in total (clicks + typing + file chosen) | 9 | 4 | **3** |
| Screens | 5 | 4 (Home, Check, Make, Result) | **2** (Home, the workspace; it keeps the same 3D view from confirm to download) |
| Is the 3D model visible while you decide, wait and read the result? | on the design page only | confirm screen only | **the whole time** |
| Top bar | 14 links | 4 + 2 menus | 4 + 2 menus |

If the person changes the detected unit scale in **Change...**, one extra click is asked on purpose ("You changed the scale to X: is that right?"), so that path is 4 clicks. A clean single part (the case measured, `frontend/e2e/simple.cjs`) is 3. Measured about 50-65 s from drop to a saved pack on the test machine (dominated by generation and the first package build).

## The workspace (v2)

One screen for Check, Make and Result (`frontend/src/simple/Workspace.tsx`), reached by `/uploads/:id/confirm`, `/uploads/:id/design` and `/designs/:id` (same deep links; the address follows the state):

- **Centre: the existing 3D viewer** (`Scene`: orbit, zoom, axis gizmo, explode, part selection, gold highlight). It stays on screen from the moment the file is read until the pack is downloaded. The top buttons are existing viewer controls; **Tools** shows the existing explode, move-part-along-an-axis and orientation controls. Nothing edits geometry. Two small additive options were added to `Scene` (a per-part colour tint for fix / review / OK and one measured-spot marker); the default look of every other page is unchanged.
- **Left: parts panel** with real thumbnails from the shared offscreen preview renderer (one WebGL context for all thumbnails, not one canvas per row), name, kind, material, mass, a red Fix / amber Review / green OK marker, an eye (hide on screen) and, for imported assemblies, the existing reversible `skip`. A click highlights the part in 3D.
- **Right: one next-action card** that follows the state: *Looks right, make it* (confirms as the signed-in person, builds the model, starts the recommended technique) -> *Making...* progress -> *Download production pack*, then the release line and the grouped issues. The technique is one line under the button ("EPP moulded for 1,000/month - Why? - Change").
- **Bottom status bar:** part count, total mass, rule set chip (with PLACEHOLDER), and the not-structural / not-airworthiness warning.
- **Phones:** the workspace stacks: 3D view, then the action card, then the parts. 16 px gutter, no horizontal scroll.

### Issues on the model

Findings are grouped per part and per kind (`frontend/src/simple/issues.ts`, pure and unit tested on real findings: `scripts/test-issues.mjs`). Two checks about the same thing on the same part become one line; the rule ids, versions, check names and original messages of every merged finding are kept (small line under the sentence, full text on hover). Example from a real EPP wing design: 34 findings -> 15 lines. The two wall-thickness checks (`MLD-FOAM-001`, `DFM-PRC-EPP`) become "Lower foam shell is too thin: 2.48 mm, needs at least 6 mm" with the fix of the strictest limit; two undercut, two draft and two parting-line checks merge the same way. Numbers in a sentence are read from the findings' own messages; an unknown check keeps the finding's own words. Clicking a line selects the part in 3D and, when the finding carries `location_mm`, draws a marker at that spot.

### Home gallery

Recent projects are cards with a picture of the part (the same preview renderer; a placeholder shows until it is drawn and the page never waits for it), a status chip, what to do next, and the date. The demo button stays small.

## Steps removed or merged

| Step before | What changed | Clicks saved |
|---|---|---|
| "+ New project", name it, "Create project" | Dropping a file creates the project, named after the file. Project picker and part type moved under Options. | 2 clicks + 1 field (project path) |
| Upload button after choosing a file | The drop is the upload. | 1 |
| Part class, unit scale, axes, parameter table, material, repairs, planform on the confirm page | One screen shows what was detected in plain words; Change... reveals type, unit scale, axes, material; the full page is one link away. | 0 clicks, much less reading |
| Tick "I confirm the unit scale" | Pressing Looks right under the plain statement of the unit scale is the confirmation (same `accept_unit_scale` the server requires). | 1 |
| "Your name" (confirm) | Taken from the signed-in person and shown ("Recorded as confirmed by ..."). The server still records who. | 1 field |
| Landing on the Project page after confirming, then "New design" | Looks right goes straight to Make. | 1 |
| A separate Make page and its button (v2) | "Looks right, make it" confirms and starts the recommended technique in one click; the technique is one line with Why? and Change. | 1 |
| Separate Check, Make and Result pages (v2) | One workspace; the 3D view and parts stay on screen. | 0 clicks, no lost context |
| "Your name" (design) | Same, signed-in person. | 1 field |
| Technique, printer, material, segments, quick-release, infill, fuselage mount on the design workspace | The recommended technique is pre-selected (same rule as before: your last choice, else the best suitable generated technique at the planned volume); Why this? and Change technique are small links; the other options keep the full page's defaults; All options is one link. | 0 clicks, 6 decisions |
| Wait for generation, then find the Download button, then wait again while the first export builds every plan | Result opens by itself when generation finishes and the pack is prepared while you read (real stage and step counts from the progress endpoints); the click saves it (or downloads the moment it is ready). | 0 clicks, no second wait |
| 17 tabs to read status | One summary: status, top issues (rule id, fix, button to the matching tab), parts with material and mass, Check / Build / Export. More opens all tabs. | n/a |

## Decisions for the user

1. **Name instead of a typed name.** Simple mode records the signed-in person (or "Anonymous (auth off)" when auth is off). If you want a typed name there too it costs one field.
2. **Looks right accepts the unit scale.** It is the only confirmation of an unusual scale (for example metres); the page says so in a sentence and flags it "please check". Say if you want a tick box kept.
3. **Assemblies keep orientation as in the file** in Simple mode (same default as the full Assembly page); turning to aircraft axes is in Change... / Advanced.
4. **Default volume is 1,000 aircraft per month** (or the last value typed on that computer) while the project's monthly quantity is not set. Typing the number once in **How many per month?** stores it on the project and lets the quantity rules pick the process per part (docs/MONTHLY_QUANTITY.md).
5. **Print plan** has no stand-alone download in the app today (the plates and print sheet are inside the pack), so the simple Print plan button opens the Print plan tab.
6. **Changed unit scale asks twice (default on).** If the person changes the scale under Change..., a one-line second confirmation is required. It is one extra click on that rare path; it can be removed by dropping the `askScale` step in `Workspace.tsx`.
7. **Hide in view = on screen only.** **Leave out of the build** (leave a body out of mass and plans) is offered only for imported assemblies, using the existing reversible skip; a generated design is not edited from the workspace.
8. **Whole-model picture on cards** uses the generated design once it exists, else the uploaded file's own preview (v3).

## Simplest pass (v3): what a first-time production person would not understand, and what changed

Teach-back review, screen by screen. Left column is what a person who has never seen CAD rules would stumble on; right is the fix.

| Screen | Would not understand | Fixed by |
|---|---|---|
| Home | A paragraph before the box; "Options"; a loud "Try the demo project" button; no idea what happens after the drop | One-line promise; three-step hint (Drop, Check, Download) under the box, dismissible with Got it and remembered; "More options"; the demo is a small outlined "Try the demo" at the bottom; "Loading your projects..." instead of a false "No projects yet" while loading |
| Home cards | Picture was the raw upload even after a design existed | Card picture is the generated design once it exists; a neat cube placeholder shows until the picture is drawn and retries by itself (3 times, 4 s apart) if drawing failed |
| Check ("Does this look right?") | "x 1000 to mm", "(medium confidence)", "orientation proposal: root leading edge at the origin, span +Y...", "Change...", "Why? / Change" | "In metres." (the factor is in the tooltip); a "please check this" chip when the part type is not certain or the units were guessed; the server's longer notes are collapsed under "Notes from the file (N)"; "Something wrong? Change it"; "Made as: EPP moulded for 1,000/month - Why this way? - Make it another way"; the orientation line says "We will turn it to line up with the aircraft" |
| Making | "Waiting for a free worker", a paragraph | Title "Making your pack", one line, "Nothing to click: this moves on by itself" |
| Result | Whole screen of text and 24 controls; rule ids in every line; "How to fix it" missing for some; every part tinted red so the material colours were never visible; release text of three sentences | One verdict sentence, ONE big Download button, a one-line release status with the PLACEHOLDER reason and "Approval and release" (the second-person approval is unchanged and server-enforced), then the first three problems each with "What to do" (a fix button is shown only where DroneCAD can offer one, see below) and Details (rule ids live ONLY there); everything else is in More; part colours are the material/kind colours until you select a part or a problem, or press Show problems |
| Parts panel | The eye icon and "skip" meant nothing | Words: "Hide in view" (screen only, the part stays in the build) and, for imported assemblies, "Leave out of the build" (reversible) |
| Imported assembly | Two pages of lists and no obvious end | The big button is "Download production plan"; the plain reason there is no Make button is on screen |
| Phone | The colour key sat on top of the axis gizmo | Key moved to the bottom left, clear of the gizmo (asserted in the e2e) |

### Safe suggestions (change nothing until clicked)

* **Suggested materials** (imported assembly): already a preview first; now **Undo** appears after applying (same server undo as the Materials page).
* **Wall thickness**: DroneCAD has no wall-thickness input, because the wall is the user's geometry and is never edited silently. The "What to do" line gives the number from the rule ("Thicken to at least 6 mm") for the person to apply in CAD. No button exists because none could be honest.
* **Draft**: the backend offers a derived draft-corrected copy (`draft_fix`) that leaves the design geometry unchanged. A "make a corrected version" button on the draft issue is possible with the existing route but needs the design's original technique, printer and volume to be re-sent; not done in this pass.

### Imported assemblies: one Make button (assembly Make)

Built ([ASSEMBLY_MAKE.md](ASSEMBLY_MAKE.md)). After **Looks right** the workspace shows **How each part is made**: one row per included body with the proposed process (a technique, Bought), how (Built by DroneCAD / As drawn), **Why?** with the rule id, and ONE **Make production pack** button. `POST /api/uploads/{id}/make` records the confirmation and creates one design version (`method = "assembly"`) generated in the background (progress `design/{id}/make`); the result lists each body as Ready / Needs attention / Failed / Bought / Skipped (paged, filter by status) above the usual issues, release line and **Download production pack** (the normal design export). A single-section design is still refused for an assembly with `ASSEMBLY_NOT_SUPPORTED` (422), whose message now points to `/make`. The production plan alone is under More.

### Click and word counts, before (fd68d7c) and after

Measured with `e2e/simple_words.cjs` (visible text of the Home page and of the right-hand card; "controls" = visible buttons, links and summaries inside that area) and `e2e/simple.cjs` (clicks).

| Screen | Words before | Words after | Controls before | Controls after |
|---|---|---|---|---|
| Home, empty (whole page) | 72 | 65 (includes the 3-step first-run hint) | 3 | 4 |
| Home with one project | 73 | 49 | 5 | 5 |
| Check card (right side) | 112 | 92 | 4 | 5 |
| Result card (right side) | 408 | 193 | 24 | 21 (5 of them are the closed Details lines; the first three problems show, the rest are behind Show all) |
| Clicks, drop to downloaded pack (normal case) | 3 | 3 | | |
| Rule ids visible in the main text of an issue | yes | no (under Details only; asserted in the e2e) | | |
| Colour of the part in 3D on arrival | all red | material / kind colours; problem colours only on selection or Show problems | | |

Controls went up by one on Home because of "Got it" (shown only until it is dismissed) and on the Check card by one because "Notes from the file" folds the server's longer notes in one place. The word counts are of text a person has to read; they are measured, not estimated (`frontend/e2e/simple_words.cjs`, same sample file and server settings before and after, results in the commit message of this branch).

Clicks from drop to download for the normal case: **3** before and after (drop, Looks right + make, Download). No extra click was added; the first-run hint, Show problems, Details and More are all optional. The extra "Is that right?" click only appears when the person changes the units.

## Samples

`samples/demo/make_skip_assembly.py` writes `samples/demo/skip_assembly_8.step` (8 different bodies) for `e2e/skip.cjs`, which now defaults to it (`-` as the file argument).

## Not tested

Windows packaging, auth mode `on` with several users in Simple mode (only auth off was driven), real printers, a real GPU (the e2e uses software rendering).
