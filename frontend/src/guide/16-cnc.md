# Plan CNC machining and plate nesting

You will: see which parts are machined (ribs and plates on a router or laser, fittings and joint blocks on a 3-axis mill, pins and bushings on a lathe), their setups, stock, cycle time and cost, how plate parts nest on sheets, and how many machines you need.

## Where

- A design: **CNC** tab.
- A confirmed upload or assembly (the usual case): project page, **CNC**.

![The CNC page of an assembly with ribs, a fitting and a turned part: key numbers and machine hours by scenario.](/guide/cnc.png)

## Which parts are machined

A part is analysed as machined when:

- on the [Assembly](/guide/assembly-import) page its process is **Machined (CNC)**, **CNC milled fitting**, **CNC turned hardware**, **CNC routed plate** or **Plate cut**, or a CNC technique was chosen (the **suggested:** button there proposes one from the geometry), or
- you set its **Process** to **machined** on the CNC tab (see below), or
- it has no process tag, its material is not a moulded or printed plastic or foam (or it has no material), and its geometry is a plate, a prismatic block or a turned part. Composite materials are machined only as flat plates.

Printed, moulded and purchased parts are listed under **part(s) not machined** with the reason. Each row there has a **Process** selector: choose **machined**, type your name and click **Save** to analyse and cost that part as CNC machined (or **not machined** to exclude one, **automatic** to go back to the tag / material / geometry). The choice is stored with your name and the time, is used by the plan and the package, and never changes the geometry. A machined part's card has the same selector under **Details**.

> **Note:** On a generated design (for example a printed wing) the CNC tab is usually empty at first: the segments are printed and the spar and pins are purchased. The list of parts not machined opens by itself so you can set a part to **machined** there.

## Steps

1. Type **Aircraft per month** (the placeholder shows the default).
2. Read the key numbers: **Machined parts** (by class), **Machined parts per aircraft** (cost range), **Findings** (FAIL / WARN / info) and **Capacity basis** (hours per month per machine, maximum loading).
3. **Machine hours by scenario**: per machine class, the hours per month and **machines needed** at each scenario volume, the machined cost per aircraft and the sheets per month for plate parts.
4. **Machined parts**: one card per part with its class chip (**Plate (2.5D profile)**, **Prismatic (3-axis mill)**, **Turned (lathe)**, **Needs 5-axis / not machinable**), machine, stock and blank size, and:
   - **Setups** (number and access directions), **Cycle** (minutes per part), **Unit cost**, **Buy-to-fly** (stock mass / part mass),
   - the first findings: thin walls, small inside radii, deep pockets, holes and threads, each with the rule id, location and fix.
   - **Details** opens operations per setup, the hole table (diameter, depth, through / blind, drill, tap or clearance) and the cost breakdown, and lets you choose **Stock**, **Machine** and **Finish**; type your name and click **Accept**.
   - **Machining brief** downloads a Markdown brief for that part.
5. **Nesting (plate parts)**: per material and thickness, the sheet size, utilisation and the sheet pictures. **Layout**: **production sheet (repeated)** or **one aircraft kit**. **DXF** downloads a sheet with layers CUT, HOLES, ENGRAVE, TABS and SHEET. The table shows sheets needed for N aircraft.
6. Downloads: **cnc_plan.csv**, **Plan (Markdown)**, **Export cnc/ (ZIP)** (DXF sheets, SVG previews, briefs, stock blanks).

## Limits

These are rule checks and **estimates only**. DroneCAD does **not** make CAM toolpaths or G-code, does not check collisions or design fixtures, works on the mesh, uses 3-axis setups along the part box axes only (no 4th / 5th axis, no angled holes), nests by bounding box (not true shape), and uses placeholder cutting data, rates and prices. Threads are proposals from the hole size: confirm them on the drawing.

## What to check

- No part is **Needs 5-axis / not machinable** unless you plan for it.
- Inside-radius findings match your smallest cutter.
- Machines needed fits your shop at the target volume.
- Plate utilisation is acceptable; check the DXF in your CAM system.

## If something goes wrong

| Problem | Fix |
|---|---|
| "No part is machined" | Set a part's **Process** to **machined** in the list of parts not machined, or tag bodies as machined (or a CNC technique) on the Assembly bodies page. |
| `CNC_RULES_MISSING` | The rule set has no `cnc.yaml`. |
| `CNC_MESH_TOO_LARGE`, `TOO_MANY_PARTS` | Run it on a smaller sub-assembly upload. |
| `UNKNOWN_STOCK`, `UNKNOWN_MACHINE`, `UNKNOWN_FINISH` | The choice is no longer in the rules; pick another. |
