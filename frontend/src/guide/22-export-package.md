# The export package

You will: download a design's manufacturing package and know what each file is for and who uses it.

## Download

- Design page: **Download package** (header) or the **Export** tab, **Download package (.zip)**.
- An unreleased package is named `manufacturing-package-design-<id>-DRAFT.zip` and its `README.txt` says **STATE: DRAFT - UNRELEASED (not approved)**.
- A released version downloads the frozen released ZIP with its release record (`release_record.json` / `.md`). It is never regenerated.

Each download first refreshes the plan sections (balance, production...) for a draft, so the first download of a design can take a few minutes. While it runs the button reads **Preparing package...** and is disabled, and a line under it shows "Preparing package (this can take a few minutes the first time)..." with the elapsed time; the file is saved when it is complete. If it fails, a red message gives the reason; click the button again to retry.

## What is inside (a 3D printed wing)

This is the real content of a demo printed wing with a strobe and an aileron:

| File or folder | What it is | Who uses it |
|---|---|---|
| `README.txt` | Design, version, state, rule set and placeholder files, the disclaimer, a map of the folders | everyone |
| `manifest.json` | sha256 of every file; used to verify the package at release | quality, release |
| `parts/` | One STEP and one STL per part, in aircraft axes, mm | design, CAM, toolmaker |
| `print/` | One STL per printed part in its print orientation | print shop |
| `plates/plate_01.3mf` ... | Build plates laid out for the printer; open in Bambu Studio or OrcaSlicer | print shop |
| `print_sheet.csv` / `.md` | Print settings and orientation per part | print shop |
| `assembly.step` | All parts in assembled position | design, assembly |
| `bom.csv`, `bom.xlsx` | Bill of materials (the XLSX has live totals and the fastener list with tools) | purchasing, production |
| `bom_aircraft.csv` (and the **Per aircraft** sheet of `bom.xlsx`) | Every part of one aircraft: left / right parts on their own lines (left side `-P`), parts that are the same on both sides with quantity 2 (`WI-HAND-001`) | purchasing, production |
| `nomenclature.csv` | Item numbers, part numbers and names | everyone |
| `findings.csv` | Every rule check with status, rule id, message and fix | design, quality |
| `design_document.md` | The design description with a reason for each generated feature and its rules | design, review |
| `assembly_instructions.md`, `exploded_view.svg`, `wireframe_3view.svg` | Assembly description and drawings | assembly |
| `balance.json` | CG, MAC, point masses, inertia and balance checks | flight test, design |
| `production_plan.md` / `.csv` / `.json` | The production plan | production engineering |
| `assembly/` | Work instructions (`.md`, `.csv`, `.json`) and station pictures (`stations/*.svg`); fixtures when generated | assembly line |
| `moulding/` | Moulding report, tooling list, and per part: core and cavity half STL, shrink-scaled cavity, tooling brief | toolmaker |
| `mould_pack/` | Per moulded part: STEP, parting line and pull direction (`parting_pull.json`), wall map; a draft-corrected copy only if a person accepted it; `mould_pack_summary.html` with every finding and rule id (see Check parts for moulding) | toolmaker |
| `cnc/` | CNC plan (`.md`, `.csv`, `.json`); DXF sheets and briefs when there are machined parts | machine shop |
| `inspection_plan.md`, `control_plan.csv`, `characteristics.csv`, `quality_plan.json` | The quality plan | quality |
| `fai_form.html` / `.md` | First-article inspection form to print | quality inspection |

Other methods add their own files: composite designs `ply_schedule.csv` and `mould_split.csv`; foam-core designs `hotwire/` (kerf-compensated cut paths as `.csv`, `.gcode` template, `.json`) and `laser/` (rib DXF flat patterns and a sheet layout); EPP designs `epp_moulding.csv` and `parting.csv`.

> **Note:** Slicing and sending to the printer are not done in DroneCAD. The hot-wire `.gcode` is a generic 4-axis template: set the feed and axis mapping for your machine.

## A whole airframe (assembly Make)

The pack of an assembly Make (see [Import a multi-body assembly](/guide/assembly-import)) has the same plan files, plus:

| File | What it is |
|---|---|
| `README.md` | Ready / needs attention / failed / bought / skipped counts, the FAILED parts with their code and fix, and the table of every body |
| `parts_status.csv` | One line per body: status, process, build (generated, as drawn, bought), files, error code and hint |
| `parts/<part no>.step`, `.stl`, `.3mf` | Bodies made as drawn (your geometry, unchanged; `.3mf` for printed parts) |
| `parts/<part no>/` | A section built by DroneCAD: its full package, as a single design would give |
| `bom.csv`, `bom.xlsx` | Every part, bought ones as Bought and failed ones as FAILED |
| `assembly_make.json` | The confirmed plan (who, volume, process and reason per body) and the result |

## Other downloads

- Each manufacturing tab has its own buttons (for example `production_plan.md`, `tooling_list.csv`, `cnc_plan.csv`, **FAI form (print)**).
- Master projects: **Download master package (DRAFT)** on the organisation page.
- Variant sets: **Package (zip)** on the comparison page.
- Released versions: **Release record (.md)** in the Release panel.

## What to check

- `README.txt` says DRAFT or that a release record is included, as you expect.
- The rule set id in `README.txt` is the one you reviewed.

## If something goes wrong

- `PACKAGE_REFRESH_FAILED`: a plan section could not be refreshed; open the tab named in the message to see its error.
- `PACKAGE_MISSING`: the design files are missing on the server; regenerate the design and tell your administrator.
