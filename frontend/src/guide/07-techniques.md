# Choose a manufacturing technique

You will: pick how a part will be made (3D printed, EPP moulded, composite layup, foam core...) for the number of aircraft you plan to build per month, and understand the suitability badges.

## Where you choose

- **New design** page (project page, **New design** on a READY upload), card **1. Manufacturing technique**: choose for this part and generate.
- **Techniques** page (top bar): compare every technique side by side for a volume and a part type, without a file.
- **Assembly** page: a **Technique** column per body (see [Assembly import](/guide/assembly-import)).

![The technique picker on the New design page: one card per technique, sorted by suitability for the volume typed at the top right.](/guide/technique-picker.png)

## How to use the picker

1. Type **Aircraft per month** (the highlighted box at the top of the card: "The recommendation depends on this number"), for example 100 for a prototype batch or 3000 for series production. The cards re-sort as you type.
2. Read the badge on each card:
   - **Recommended**: the volume is inside the technique's volume window and the part type and size fit.
   - **Possible**: near the window, or it works with drawbacks.
   - **Not suitable**: outside the window, the wrong part type, or the part does not fit the process envelope.
3. Click **Why? Details** to see the reasons (each names its rule, for example `TEC-SEL-001`), what DroneCAD generates, pros, cons and what is **not done yet**.
4. Click the card title to select it. The selected card is highlighted.

The text above the cards names the part type and its size in mm, and says the size was "checked against each process envelope".

> **Note:** Until you click a card, DroneCAD pre-selects your **last choice** on this computer (the technique you last clicked or generated with, if DroneCAD can generate it for this part) or, the first time, the **best suitable technique it can generate** for the volume shown (Recommended before Possible). A line under the volume box says which and why. The volume you last typed is remembered too; the default is **1000** aircraft per month, where the pre-selection is usually **EPP moulded**. Check the selected card before you press **Generate design**.

> **Tip:** If the project has a monthly quantity ([How many per month](/guide/monthly-quantity)), the volume box shows that number instead and the pre-selection is the process the quantity rules recommend, with the reason in one sentence. A different card is still allowed; the choice is recorded as an override.

A badge is advice, not a lock: you can still select a **Not suitable** technique that has a generator (for example 3D printed for a prototype run at 1000 per month).

## Techniques in this version

| Technique | Generates a design? | Typical use |
|---|---|---|
| 3D printed | Yes (method `print`): printed segments, spar tube, joints, plates for the printer | Prototypes and small batches |
| EPP moulded | Yes (method `epp_moulded`): two moulded EPP shells, spar channel and tube, root fitting moulded in with anti-rotation keys (`EPP-RJT-001`), moulded locating keys on the two shells so they line up when you join them (`EPP-KEY-001`: drafted pegs on one shell, sockets with a little play in the other; a place where a key does not fit the foam is listed as a warning, too few keys is a FAIL), push-fit pockets, tape-hinged control surfaces with a bonded insert horn in a moulded recess (`EPP-LNK-001`), moulding checks and mould pack | Series production of foam wings and tails |
| Composite layup | Yes (method `composite`): glass skins split at the chord line, carbon spar, ribs, ply schedule, mould split | Low volume, high stiffness |
| Foam core, hot-wire cut | Yes (method `foam_plastic`): foam pieces between laser-cut plywood ribs, glass skins, cut files | Low volume foam wings |
| Injection-moulded plastic shell | No: **definition only** | Shown for comparison; the card names the best technique DroneCAD can generate for this part at the typed volume to use meanwhile |
| Plate cut (laser / CNC), Purchased tube spar, CNC milled metal fitting, CNC turned hardware, CNC routed plate | No: **definition only** for whole-part generation; used as process tags on assembly bodies and in the [CNC](/guide/cnc) tab | Parts inside an assembly |

"Definition only - no generator yet. Use ... meanwhile." means DroneCAD knows the technique for comparison and planning but cannot build that design yet. The technique it names is the best one DroneCAD can generate that is **Recommended** or **Possible** for this part at the typed volume; only when none is suitable does it name the rule file's suggestion (and says so). "The generator does not build ... parts yet" means it cannot build that part type (for example a fuselage) with that technique.

## The rest of the New design page

What appears below depends on the technique:

- **3D printed**: **2. Printer** (tiles with build volume and nozzle; the default printer is preselected), **3. Material** (only filaments allowed on that printer in the rule set), **4. Options**: segments automatic (the fewest that fit the printer) or a fixed number, **Plug-and-play: tool-free quick-release pin at every segment joint (JNT-QR-001)**, and custom infill (only changes the estimated mass of thick bulkheads; set the real value in your slicer). For a wing, if the project has a confirmed fuselage: **5. Mount on a fuselage (optional)**.
- **EPP moulded**: a description, and **Ask the moulding module for its derived draft-corrected copy** (recorded only; your design geometry is never changed).
- **Composite** and **Foam core**: a description of what is built.

Then type **Your name** and click **Generate design** (see [Generate and validate](/guide/generate-and-validate)).

## The Techniques page

Use it before you have a file, or to explain a choice to someone else:

1. Type **Aircraft per month**, or click **100 / month**, **1,000 / month** or **5,000 / month**.
2. Choose a **Part class** (wing, tail surface, fuselage, control surface, fittings, spar, ribs / plates, or any).
3. Read the table: verdict and reasons, volume window, tooling, lead time, tooling cost range from the DFM rules, process family, what DroneCAD generates, pros and cons.

## What to check

- The selected card is the one you mean (see the note above).
- The reasons under **Why? Details**: a "not suitable" because of the part size means the part does not fit the machine or mould envelope.
- With PLACEHOLDER rules the volume windows and costs are examples.

## If something goes wrong

| Problem | Fix |
|---|---|
| A card cannot be selected | It is definition only, or not built for this part type. Use the technique named on the card. |
| **Generate design** stays grey | Type your name; for 3D printed pick a printer and material; confirm the geometry first. |
| `TECHNIQUES_RULES_MISSING` | The rule set has no `techniques.yaml`. Ask your rule administrator. |
| `EPP_RULES_MISSING` | The rule set has no `epp.yaml`; EPP moulded cannot be generated. |
