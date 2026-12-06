# Simple mode

Simple mode is the default view. It is a frontend layer over the existing APIs: no backend behaviour, rule, permission, role or version changed. The **Advanced** switch in the header returns the full interface exactly as it was (every page and tab). The choice is remembered per browser (`localStorage` key `dronecad.advanced`, read and written inside try/catch); `?advanced=1` and `?simple=1` force a mode. Existing deep links (`/designs/:id`, `/uploads/:id/...`) work in both modes; `?full=1` on the four simple pages shows the existing full page for the same address (with a "Back to the simple view" bar).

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

Top bar in Advanced mode: 14 links (Projects, Techniques, Sourcing, Materials, Bay, Fit-check, Checks, Changes, Approvals, Users*, Audit, Demo project, Trash, Guide; *Users needs `manage_users`; 13 without it). Design page: 17 tabs (Parts, BOM, Validation, Balance, Harness, Keep-out, Mounts, Recovery, Print plan, Components, Control surfaces, Production, Work instructions, Moulding, Quality, CNC, Export; a foam or EPP design adds Cut files / EPP moulded or Layup variants). The tutorial has 17 numbered steps in parts 1 and 2 (numbered headings in parts 1 and 2).

## New path (Simple mode, `frontend/e2e/simple.cjs`)

Drop -> Looks right -> Make -> Download: **4 clicks, 0 typed fields, 4 screens** (Home, Check, Make, Result) plus a short progress state. Measured about 45-63 s from drop to a saved pack on the test machine (dominated by generation and the first package build).

## Steps removed or merged

| Step before | What changed | Clicks saved |
|---|---|---|
| "+ New project", name it, "Create project" | Dropping a file creates the project, named after the file. Project picker and part type moved under Options. | 2 clicks + 1 field (project path) |
| Upload button after choosing a file | The drop is the upload. | 1 |
| Part class, unit scale, axes, parameter table, material, repairs, planform on the confirm page | One screen shows what was detected in plain words; Change... reveals type, unit scale, axes, material; the full page is one link away. | 0 clicks, much less reading |
| Tick "I confirm the unit scale" | Pressing Looks right under the plain statement of the unit scale is the confirmation (same `accept_unit_scale` the server requires). | 1 |
| "Your name" (confirm) | Taken from the signed-in person and shown ("Recorded as confirmed by ..."). The server still records who. | 1 field |
| Landing on the Project page after confirming, then "New design" | Looks right goes straight to Make. | 1 |
| "Your name" (design) | Same, signed-in person. | 1 field |
| Technique, printer, material, segments, quick-release, infill, fuselage mount on the design workspace | The recommended technique is pre-selected (same rule as before: your last choice, else the best suitable generated technique at the planned volume); Why this? and Change technique are small links; the other options keep the full page's defaults; All options is one link. | 0 clicks, 6 decisions |
| Wait for generation, then find the Download button, then wait again while the first export builds every plan | Result opens by itself when generation finishes and the pack is prepared while you read (real stage and step counts from the progress endpoints); the click saves it (or downloads the moment it is ready). | 0 clicks, no second wait |
| 17 tabs to read status | One summary: status, top issues (rule id, fix, button to the matching tab), parts with material and mass, Check / Build / Export. More opens all tabs. | n/a |

## Decisions for the user

1. **Name instead of a typed name.** Simple mode records the signed-in person (or "Anonymous (auth off)" when auth is off). If you want a typed name there too it costs one field.
2. **Looks right accepts the unit scale.** It is the only confirmation of an unusual scale (for example metres); the page says so in a sentence and flags it "please check". Say if you want a tick box kept.
3. **Assemblies keep orientation as in the file** in Simple mode (same default as the full Assembly page); turning to aircraft axes is in Change... / Advanced.
4. **Default volume is 1,000 aircraft per month** (or the last value typed on that computer), as before. Production people may want to set the real number once; it sits under Change technique.
5. **Print plan** has no stand-alone download in the app today (the plates and print sheet are inside the pack), so the simple Print plan button opens the Print plan tab.
6. **skip.cjs sample:** `skip.cjs` expects an 8-body assembly that is not in `samples/`.

## Not tested

Windows packaging, auth mode `on` with several users in Simple mode (only auth off was driven), the material suggestion apply path (no released library materials in the test server, so only the "nothing to suggest" state was seen), real printers.
