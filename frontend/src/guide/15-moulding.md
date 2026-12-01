# Check parts for moulding

You will: check whether each part can be moulded (injection, EPP / EPO bead foam, or composite layup mould): pull direction, parting line, draft, undercuts and side actions, gates, clamp force and press, shrink, ejection, and get the tooling list and tooling export for your toolmaker.

## Where

- A design: **Moulding** tab.
- A confirmed upload or assembly: project page, **Moulding**.

![The Moulding tab: totals, the tooling list and one part with the draft and undercut overlay.](/guide/moulding.png)

## Steps

1. Check **Aircraft per month**: it drives cavities, number of tools and machine loading.
2. Read the totals: **Moulds**, **Slides / lifters**, **Tooling estimate** (EUR range), **Tool steel / alu** (estimated mould mass).
3. **Tooling list**: one row per mould with its parts, kind, cavities, tools, slides / lifters, mould size and mass, SPI class, press, clamp force, cycle time and status (PASS or FAIL). Mirror pairs share a family mould.
4. Click a part button (it shows the family, pull axis and FAIL / WARN counts) to open its detail card:
   - **Pull direction** (rule, auto, Z, Y, X), **Ejection side** (rule, auto, + axis, − axis), **Finish** (polished or textured cosmetic side; textured needs more draft), and **derived draft-corrected variant**.
   - The 3D overlay colours faces by draft (below the rule's minimum stands out) and undercuts, with markers for gates, weld lines, ejector pins and fill guns.
   - Key numbers: **Parting line** length (flat plane or STEPPED), **Side actions** (slides / lifters and undercut area), **Gates · flow / wall** (injection), **Clamp force** and the press that fits, **Foam wall** and fill guns (bead foam), **Draft** (minimum and the number of regions below the rule).
   - Tool, cycle and loading, **Shrink** (part size to cavity size for key dimensions), **Warpage** (length / wall ratio against the limit), **Ejection**, **Draft correction**.
   - Tables: **Gates and weld lines**, **Bead-foam moulding** hints, **Undercuts and shut-offs** (where, area, slide or lifter direction, risk), **Draft deficiencies** (where, side, area, actual and required draft).
   - **Findings** (WARN / FAIL first, then the PASS list) with rule ids, locations and fixes.
5. When the choices are right, type your name and click **Accept these choices**. The accepted choices are stored with your name and time (append-only) and used in exports.
6. Download **moulding_report.md**, **tooling_list.csv**, or **Tooling export (core / cavity, briefs)**: a ZIP with core and cavity insert STL (and STEP for small parts), a tooling brief for the toolmaker, the report and the tooling list.

## The draft-corrected variant

Ticking **derived draft-corrected variant** asks DroneCAD to make a **copy** of the part with flat walls tilted to the required draft. Your source geometry is never changed. It refuses curved or complex faces and says why (for example `MOULD_DRAFT_CURVED_FACE`). Use it as a guide for the change you make in CAD.

## Limits

No mould-flow, cooling or warp simulation; no CAM, cooling channel, runner or slide design; straight X / Y / Z pulls only; faces from the mesh; one shrink value per material; flat parting lines need closed solids. Every pressure, limit, shrink and press is a PLACEHOLDER example until your engineers release `moulding.yaml`.

## What to check

- Tooling list status: PASS for every mould.
- Draft deficiencies and undercuts: each one is either fixed in CAD or accepted with a slide / lifter.
- Gates: flow / wall ratio within the limit (green).
- A press is found for each injection mould ("NONE FITS" means none in the rules is big enough).

## If something goes wrong

| Problem | Fix |
|---|---|
| `MOULDING_RULES_MISSING` | The rule set has no `moulding.yaml`. |
| `MOULD_PARTING_NOT_PLANAR`, `MOULD_NO_PARTING_LINE` | Try another pull direction; the part may need a stepped parting line or a split. |
| `MOULD_DRAFT_CURVED_FACE`, `MOULD_DRAFT_COMPLEX_VERTEX`, `MOULD_DRAFT_OPEN_MESH` | The automatic draft copy cannot handle this face; add draft in CAD. |
| `TOO_MANY_PARTS` | Run it per sub-assembly upload. |
| "No moulded parts" | No part is a moulding candidate (purchased parts and machined parts are listed under **Not moulded** with the reason). |
