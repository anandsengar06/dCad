# Check parts for moulding

You will: check whether each part can be moulded (injection, EPP / EPO bead foam, or composite layup mould): pull direction, parting line, draft, undercuts and side actions, gates, clamp force and press, shrink, ejection, wall thickness and vents, and get the tooling list, the tooling export and the **mould pack** for your toolmaker.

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
   - The 3D overlay has three views (buttons above it) and a **parting line** tick box:
     - **Pull / undercut**: cavity and core faces with enough draft, faces below the rule's minimum draft, and undercuts, with markers for gates, weld lines, ejector pins and fill guns.
     - **Draft map**: every face coloured against the rule's minimum draft (the legend names the rule, for example `MLD-DFT-INJ`): red undercut (negative draft), amber below the rule, light green at the rule (up to 1° above), green comfortably above.
     - **Wall map**: wall thickness against the rule's wall range (`MLD-WALL-INJ` for injection, `MLD-WALL-FOAM` for EPP / EPO): red thin, amber close to the minimum, green in range, purple thick, grey not measured; red and purple dots mark the worst thin and thick spots.
     - **parting line**: shows or hides the white parting line for the chosen pull direction.
   - Key numbers: **Parting line** length (flat plane or STEPPED), **Side actions** (slides / lifters and undercut area), **Gates · flow / wall** (injection), **Clamp force** and the press that fits, **Foam wall** and fill guns (bead foam), **Wall map** (measured minimum and maximum, the rule range, the share of thin and thick wall and the p90 / p10 uniformity ratio), **Draft** (minimum and the number of regions below the rule).
   - Tool, cycle and loading, **Shrink** (part size to cavity size for key dimensions), **Warpage** (length / wall ratio against the limit), **Air vents** (injection, `MLD-VNT-INJ`) or **Steam vents** (EPP / EPO, `MLD-VNT-FOAM`): how many and where, **Ejection**, **Draft correction**.
   - Tables: **Gates and weld lines**, **Bead-foam moulding** hints, **Undercuts and shut-offs** (where, area, slide or lifter direction, risk), **Draft deficiencies** (where, side, area, actual and required draft).
   - **Findings** (WARN / FAIL first, then the PASS list) with rule ids, locations and fixes.
5. When the choices are right, type your name and click **Accept these choices**. The accepted choices are stored with your name and time (append-only) and used in exports.
6. Download **moulding_report.md**, **tooling_list.csv**, or **Tooling export (core / cavity, briefs)**: a ZIP with core and cavity insert STL (and STEP for small parts), a tooling brief for the toolmaker, the report and the tooling list.

## The mould pack

The **mould pack** card at the top of the tab says **Mould pack ready** or **Mould pack needs attention (N)**, lists every issue in plain words (open **Why?** for the finding, the fix and its rule id) and lists the files of the `mould_pack/` folder. The folder is written into the production pack (design package) and the tooling export ZIP:

| File | What |
|---|---|
| `<part>/<part>.step` | The part as made (a copy of the package STEP, or a STEP from the mesh; an STL with a note for very large meshes). |
| `<part>/parting_pull.json` | Pull direction, ejection and cavity halves, parting line or plane, undercuts and shut-offs, draft summary, ejection, vents and shrink. |
| `<part>/wall_map.json` | The wall-thickness samples (x, y, z, wall in mm) and the summary against the rule. |
| `<part>/<part>_draft_corrected.stl` and `draft_correction_change.json` | Only when a person accepted the draft-corrected variant (**Accept these choices** with the box ticked): the change record names who and when. |
| `mould_pack.json` | Status, every issue with its rule id, per-part status, the file list. |
| `mould_pack_summary.html` | One summary sheet for the toolmaker with every finding and its rule id and the PLACEHOLDER warning. Open it in a browser; print it to PDF if you need a PDF. |

In **Simple mode** the result page shows the same card, with the top issues only (`MLD-PACK-001` sets how many). It does not appear when no part is moulded.

## The draft-corrected variant

Ticking **derived draft-corrected variant** asks DroneCAD to make a **copy** of the part with flat walls tilted to the required draft. Your source geometry is never changed. It refuses curved or complex faces and says why (for example `MOULD_DRAFT_CURVED_FACE`). Use it as a guide for the change you make in CAD.

## Limits

No mould-flow, cooling or warp simulation; no CAM, cooling channel, runner or slide design; straight X / Y / Z pulls only; faces from the mesh; one shrink value per material; flat parting lines need closed solids. The wall map samples the surface (inward rays, capped by the largest sphere that fits) and is an estimate; vent counts are notes, not a vent design. Rule-checked is not a structural analysis, not a mould-flow simulation, not a tool design approval and not an airworthiness certification. Every pressure, limit, shrink and press is a PLACEHOLDER example until your engineers release `moulding.yaml`.

## What to check

- Tooling list status: PASS for every mould.
- Draft deficiencies and undercuts: each one is either fixed in CAD or accepted with a slide / lifter.
- Gates: flow / wall ratio within the limit (green).
- Wall map: no red (thin: short shot, or poor EPP bead fill) or purple (thick: sink marks, voids, long cooling) areas, or each one is accepted.
- The mould pack card says **Mould pack ready**, or every issue it lists is understood.
- A press is found for each injection mould ("NONE FITS" means none in the rules is big enough).

## If something goes wrong

| Problem | Fix |
|---|---|
| `MOULDING_RULES_MISSING` | The rule set has no `moulding.yaml`. |
| `MOULD_PARTING_NOT_PLANAR`, `MOULD_NO_PARTING_LINE` | Try another pull direction; the part may need a stepped parting line or a split. |
| `MOULD_DRAFT_CURVED_FACE`, `MOULD_DRAFT_COMPLEX_VERTEX`, `MOULD_DRAFT_OPEN_MESH` | The automatic draft copy cannot handle this face; add draft in CAD. |
| Wall map "not measured" | The mesh is open or has inverted faces; repair it (closed solid, outward normals) and run again. |
| `mould_pack/NOT_COMPUTED.txt` in the package | The moulding check failed while the pack was made; the file says why. Open the Moulding tab to see the error. |
| `TOO_MANY_PARTS` | Run it per sub-assembly upload. |
| "No moulded parts" | No part is a moulding candidate (purchased parts and machined parts are listed under **Not moulded** with the reason). |
