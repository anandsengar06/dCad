# Get assembly work instructions and fixtures

You will: get the assembly sequence by station, with steps, tools, torque, adhesive cure times, PPE and quality checkpoints, check the line balance against the takt, choose the joining method for each joint, and download the fixtures.

## Where

- A design: **Work instructions** tab.
- A confirmed upload or assembly: project page, **Work instructions** (the **Assembly bodies** button is the body confirmation page of a multi-body upload).

![The Assembly tab: takt, work content, line and fixtures, then the station timeline.](/guide/work-instructions.png)

## Steps

1. Set **Aircraft per month** or click **1,000/mo**, **3,000/mo**, **5,000/mo**.
2. Read the key numbers: **Takt** (minutes per aircraft), **Work content** (minutes per aircraft, number of steps and stations), **Line** (operators on the line, workstations, efficiency) and **Fixtures** (how many, and how many fixture types are generated as CAD).
3. **Stations**: the timeline shows each station (for example KIT kitting, WGR / WGL right and left wing, fuselage, tail, final, TST test) with its number of steps and minutes. Click a station.
4. **Line balance**: a bar per station; the black line is the takt and the grey line the station target time. ×n is the number of parallel stations needed; fx is the number of fixtures in the loop while adhesive cures.
5. In the station card, each step shows its id and title, joining method chips, torque (or **torque missing**), adhesive clamp and cure times, and QC checkpoint ids. Click a step to open the numbered instructions, **Tools**, **PPE**, **Check:** lines and the rules used. **Show exploded view** shows a picture for the station.
6. **Jigs and fixtures**: one card per fixture with **generated** (CAD files you can download: DXF and STEP) or **definition only**, its quantity and why, material, datums and clamp points, and the station.
   - **Printed shop aids** are made from the generated parts, not drawn by hand: they are tooling for a station (one per station, not one per aircraft), so they are not in the aircraft BOM or weight. Each has its own print files (STEP + STL) in the fixtures download and its own step in the Kitting station.
   - **Sleeve drill jig** (`FX-SDRILL-...`, rule `WI-FIX-SDJ`): when the wing root has a quick-release pin through a bought spar sleeve, a printed block slides over the sleeve up to an end stop and guides the drill square to the sleeve at the generated hole position. Kitting step: slide the jig on, drill through both walls, deburr, check with a pin gauge. Jig sizes are placeholders.
   - **Cut gauges** (`FX-CUT-...`, rule `WI-FIX-CUT`): one printed stop gauge for each bought stock length the design uses (spar tubes, wire pushrods, pushrod guide tubes; same stock, diameter and length share one gauge). Lay the piece in the groove, push it against the end stop and cut through the saw slot. A length too long to print (over `max_gauge_length_mm`) gets no gauge: the step tells you to set the saw's length stop instead. Kitting step: cut, deburr, check the first piece.
   - **Foam router template** (`FX-ROUTE-...`, rule `WI-FIX-ROUTE`): foam-core wings get their component pockets cut after the hot-wire cut. For each core with pockets the app draws a flat template (DXF to laser or CNC cut): glue fence strips along the REF lines, lay it on the core against its root face and leading-edge side, and rout inside each opening with the guide bush and cutter named on the template. The openings are the generated pockets made larger by the guide-bush offset; the depth for each pocket is in the step. A pocket narrower than the cutter is not routed: the fixture says to cut it by hand. Bush, cutter and sizes are placeholders.
7. **Joints**: each joint between two parts with the proposed method, hardware, basis and step. Change the **Method** where your plant does it differently (screw, insert, snap, press fit, pins, bond, weld, moulded-in, QR pin, hinge pin, place, tape hinge). An **EPP control surface** is never glued: its step is a **tape hinge** to the shell it was cut from (rule `WI-TAPE-001`: tape width and overlap on each side of the hinge gap are placeholders, and the tape type says **TO BE CHOSEN BY THE OWNER** until you enter yours); the other shell stays free across the hinge gap. The **spar tube** step of an EPP wing follows the spar retention set in `epp.yaml` (`EPP-SPR-001` `retention`: `bond` glues it with the foam-safe adhesive, `snap` is a snap / clip step, `friction_fit` a press-fit step; mapping rule `WI-SPR-001`). The **hinge pin snap cap** (`...-CSnn-CAP`) is a snap-fit into the wing part its feature names, fitted right after the hinge pin (`WI-PREC-012`); its step tells you to check the pin is home in its blind bore and to pull-test the cap. The **From** column says where a joint comes from: **generator** means the design generator made that joint on purpose (it lists the joint type and the rule that sized it, for example the dowels between two printed segments or the screws of a hatch); **inferred** means DroneCAD found it because the two parts touch. Two EPP shells with **locating keys** say how many keys there are; their step tells you to seat every key in its socket before you close the joint.
8. Type your name (and a note), then **Save choices**, or **Accept work instructions** when the plan is ready for the line.
9. **Quality checkpoints**: the checkpoint ids (`QC-<station>-<nn>`) handed to the [Quality plan](/guide/quality-plan).
10. **Findings**: warnings such as a missing torque rule or a station over its target time, with hints.

Download **assembly_work_instructions.md**, **.csv** or **.json**. There is **no PDF** in this version: print the Markdown file instead.

> **Warning:** A step with **torque missing** says **STOP** in its instructions: there is no torque rule for that thread and material. Do not guess a value on the line; ask your engineers to add the rule.

## Shop-floor mode

For production staff: the same steps as big picture cards in assembly order, with a tick-off checklist for each aircraft or batch. It works on a tablet and a phone, in the light and dark themes, and prints.

**Where:** on a made design in Simple mode, press **Shop floor: assembly steps** (below the download button). In Advanced mode, the **Shop floor** button at the top of the design page. This works for a single-part design and for a whole airframe made with one assembly Make.

1. Each card shows a **picture** (the whole assembly in grey, the parts of this step in gold), the step text, the **parts and quantities**, **tools and consumables** (adhesive with clamp and cure time, threadlocker), **torque**, the **check** to make, protection, and **Why?** with the rule ids the step came from.
1a. Open **Exploded view of the whole assembly** (above the steps) to see the parts pulled apart: drag the slider, turn the model with the mouse. It only changes the picture, never the design, and it is not printed.
2. Type **Your name** and the **Serial number or batch** (for example `SN-0001` or `BATCH-12A`), then press **Open checklist**.
3. Press **Tick done** on each step when it is finished. The card turns green and shows who ticked it and when. The bar shows **n of N steps done** and the next step to do.
4. Ticked by mistake? Press **Done** again to untick. The untick is recorded as well: the **Tick history** keeps every tick and untick, nothing is erased.
5. **Print steps** prints every step (one card per block, with the rule ids) through the browser. Print with a serial open to get a traveller with the ticks so far.

Ticks are stored on the server with the typed name and time, so another tablet or a reload shows the same checklist. Ticking never changes the design. A design that is not released shows **Not released**: use those steps for pilot builds only. A tick made before the steps changed (for example after a rule change) is marked **ticked against an earlier version of the steps**.

> **Note:** Rule-checked is not structural analysis, not airworthiness. Torque, cure and labour values stay PLACEHOLDER until engineers release real ones.

| Code | Fix |
|---|---|
| `SHOP_UNIT_REQUIRED`, `SHOP_BAD_UNIT` | Type a serial or batch label: 1 to 60 letters, digits, spaces or `. _ / # -`. |
| `SHOP_NAME_REQUIRED` | Type your name before ticking. |
| `SHOP_ALREADY_TICKED`, `SHOP_NOT_TICKED` | Someone else changed the step: reload the page. |
| `SHOP_UNKNOWN_STEP` | The steps changed (rule set or joint choices): reload the page. |
| `SHOP_NOT_READY` | The design is not made yet (or failed). |

## How DroneCAD builds the sequence

It starts from the list of joints the design generator made (designs made before this list existed, and uploads, have none), adds the joints it finds from parts that touch (confirmed by the surface distance), applies the joining rules per pair of process families, and orders the steps per station with precedence rules (for example hardware before closing a shell). The left wing is the mirror image of the right wing. A part that has a left and a right hand (a wing skin, a printed segment, a shell) gets its **own part number for the left side**: the right-side number with `-P` added (rule `WI-HAND-001` in `workinst.yaml`, a placeholder you can change). Parts that are the same on both sides (a bought tube, a screw, a dowel, a flat laser-cut rib) keep one number with quantity 2. The kit list, the left-wing steps, the BOM and the batch board use the left-side numbers.

## Limits

Joints the generator did not list are inferred (you decide the method); the left-side part of a handed pair has no geometry of its own (it is the mirror image of the right part, its checks are the right part's); precedence is by category; labour, torque and cure values are placeholders; tail, master, hinge and test fixtures are definitions only (not generated as CAD); printed shop aids are tooling, so they are not on the batch board or in the aircraft BOM; no PDF output.

## What to check

- No **torque missing** chips.
- Every station is under the takt line, or you accept parallel stations.
- Joint methods match what the line will do.
- Fixture quantities fit the space on the line (cure time drives fixtures in the loop).

## If something goes wrong

| Code | Fix |
|---|---|
| `WI_TORQUE_RULE_MISSING` | Add a torque rule for that thread size and material (rule administrator). |
| `WI_STATION_OVER_TARGET` | Split the station, add a parallel station, or accept it. |
| `WI_NO_TAKT` | No DFM plant rule: takt cannot be computed. |
| `WI_NO_PAIR_RULE`, `WI_ADHESIVE_MISSING` | No joining rule for that pair of materials; choose a method by hand and tell your rule administrator. |
| `WORKINST_RULES_MISSING` | The rule set has no `workinst.yaml`. |
