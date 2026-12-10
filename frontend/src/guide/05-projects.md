# Projects, sub-projects and the vault

You will: organise your work into projects, group a whole aircraft as a master project with sub-projects, find every file in the vault, and read the mass roll-up.

## The Projects page

The start page (**Projects** in the top bar) shows, from top to bottom:

- **Start here**: the upload panel (see [Upload and confirm](/guide/upload-and-confirm)).
- **Pipeline**: counts of files, parts, designs and open FAIL / review findings across all projects (**Checks · design + balance**: the latest design of each project, counting its design checks and its balance (centre of gravity) checks together).
- **Overview**: the newest finished design in 3D, with its key numbers. Drag to rotate, click a part, and click once before scrolling to zoom (so the page still scrolls normally). **Open design** and **Open in 3D** go to that design. **Replay build** replays the stage animation.
- **Projects**: one card per project with its status chip (**All checks pass**, **3 to review**, **1 failing**, **Ready to design**, **No files yet**) and **Checks** (pass / review / fail, *design + balance*).

Every pass / review / fail number in DroneCAD (Projects page, project tree, the project's Designs table, variant comparison, version comparison, 3D viewer and the design page) counts the same set: the design checks plus the balance (CG) checks such as `BAL-CG-001`, which is exactly what the release panel blocks on. So a failed CG check shows up everywhere, with its rule id. When the balance check cannot be run (for example the wing planform is missing), the number is the design checks only and DroneCAD says so: **balance not checked: CODE** (for example `WING_PLAN_INVALID`). These remain rule checks, not structural analysis or airworthiness certification.
- **Master projects**, **Mission log** (latest events, in UTC), **Printers** and **Rule set**.

Create an empty project with **+ New project**, type a name and click **Create project**.

## Inside a project

A project page has:

- **Upload rough CAD**: add more files to the same project.
- **Files**: every upload with its status (UPLOADED, INGESTING, AWAITING CONFIRMATION, READY, FAILED, REFERENCE) and the buttons for each step.
- **Variants**: build variants of one source design (see [Variants](/guide/variants)).
- **Designs**: every design version with method, printer / material, status, **Checks (design + balance)** (pass / review / fail) and rule set; **Open** opens it.
- **Mass and CG** (button, top right): the mass roll-up of all confirmed uploads.
- **Organise / sub-projects / vault** (link under the title).

## Master projects and sub-projects

Use a master project for a complete aircraft, with one sub-project per assembly (wing, tail, fuselage...).

1. On the Projects page click **+ New project**, type the name, tick **Master project (holds sub-projects)**, click **Create project**.
2. On the organisation page, select the row to add under, type a name and a short **Code** (for example `WNG`) and click **+ Add sub-project**.
3. Open each sub-project with **Open** and upload its files as usual.

The project tree shows per row the latest design, part count, estimated mass, FAIL / review counts (design + balance checks, rolled up over the sub-projects; **balance not checked: CODE** when a design's balance check could not be run) and **out of date** when a design was built with older rules. **Download master package (DRAFT)** downloads every sub-project's latest package in one file.

## The vault

Below the tree, **Vault** lists every stored file of the selected sub-project, grouped by type (CAD models, Assembly, Exploded views, Wireframe drawings, Nomenclature / BOM, Design documents, Assembly documents, Sketches & reference images, Manufacturing files, Checks & reports, Other), with its size. Click a file to download it.

## Mass and CG

The **Mass and CG** page adds up the mass of every confirmed part with a material, and shows each part's CG (x, y, z in mm).

- Items without a material or without a trusted volume are marked **incomplete** and left out of the sum. They are never guessed.
- Each part keeps its own file's frame until it is assembled, so the CG here is meaningful per part, not for the whole aircraft. For the aircraft CG in % MAC use the [Balance](/guide/balance) tab of a design.

## What to check

- Each project card's status chip: red means FAIL findings to look at.
- **out of date** in the tree means a design should be regenerated with the current rules.

## If something goes wrong

- A file stays at INGESTING for a long time: large assemblies take a minute or more; the page updates by itself.
- Mass shows "unknown" or "incomplete": give the part a material (confirmation page, or the material list in the viewer's part panel).
