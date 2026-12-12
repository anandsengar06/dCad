# Wingtips and winglets: pick the tip shape

You will: pick the shape of a wing tip (plain rounded cap, blended winglet or raked tip), see a small 3D preview of each, use your own winglet drawn in CAD, and add new winglet types for everyone to use.

## Pick a tip

1. Open a made **wing** design (printed, EPP moulded or composite).
2. Open the **Wingtip** tab.
3. Each tip has a card. **Blended winglet** is marked **Recommended**. Press **Show 3D preview** to see the end of your wing with that tip.
4. Press **Use this tip**.

DroneCAD makes a **new design version** with the tip. The version you were on stays exactly as it was, and so does your uploaded CAD. Pick another tip later and you get another new version. **Go back to the tip as drawn** makes a version without a generated tip.

The tip is built from your wing's own tip shape: the same airfoil, continued outward. Your wing must end in a flat, cut-off tip. If it already has a shaped tip, DroneCAD says so (`WINGLET_TIP_NOT_FLAT`) and does not cut your wing.

| Tip | What it looks like | Starting values (PLACEHOLDER) |
|---|---|---|
| **Plain** | The wing ends in a rounded cap | Cap about 12 % of the tip chord long |
| **Blended winglet** (recommended) | The tip bends up through a smooth curve into a fin that leans out a little | Height about 12 % of the half-span, leans out 15°, leading edge swept 35°, fin tip about 40 % of the wing tip chord, turned 2° outward, curve size set by the rules |
| **Raked** | The wing carries on outward with a strongly swept-back leading edge | About 7 % more span, leading edge swept 55°, end chord about 30 % |

> **Note:** Rule-checked is not structural analysis, not airworthiness. The tip values are PLACEHOLDER until engineers release real ones. DroneCAD does not check how the tip flies.

## How the tip is made

| Build method | The tip is ... |
|---|---|
| **3D print** | printed in one piece with the outer segment when that still fits the printer; otherwise printed as its own part (`<part number>-TIP`) that is glued on a locating key. The work instructions say how. |
| **EPP moulded** | moulded in one piece with the outer upper and lower shells. |
| **Composite** | laid up with the outer panel skins, in the same mould. |

Left and right tips are mirror images. The left one has its own part number ending in `-P` in the BOM, the joint list, the work instructions and the [batch board](/guide/batch-board).

The tip checks are on the **Validation** tab: the thinnest point of the tip against the minimum for the process, the printer bed or foam tool size, the left tip being an exact mirror image, and every value inside its allowed range. Each check names its rule id.

## Use your own winglet (STEP)

On the **Wingtip** tab, under **Use your own winglet**:

1. Draw the winglet in your CAD, starting from the wing's tip: its flat root face must lie on the wing tip face and have the same shape.
2. Export only the winglet, as one solid, as STEP.
3. Choose the file and say what it was drawn on: **the wing file I uploaded**, or **the wing STEP DroneCAD exported**.
4. Press **Check and use**.

DroneCAD checks it at once. It is used **exactly as drawn**: never scaled, moved or reshaped. If it does not fit, you get the reason and nothing changes:

| Code | Meaning | What to do |
|---|---|---|
| `WINGLET_STEP_INVALID` | Not one valid closed solid | Export the winglet alone, as one solid |
| `WINGLET_STEP_ROOT_NOT_FOUND` | No flat root face on the wing tip | Draw it in the same coordinates as the wing, from the tip face |
| `WINGLET_STEP_ROOT_MISMATCH` | The root face shape is not the wing tip shape | Start the winglet from the wing's own tip section |
| `WINGLET_STEP_SIZE` | Much too small or too large for this wing | Check the export units (mm) |
| `WINGLET_STEP_OVERLAPS_WING` | It reaches into the wing | Start it at the wing tip face |

## Add a winglet type (owner)

Open **Winglet types** in the top bar (Advanced mode). It lists every tip type with its rule id. To add one:

1. Press **Add a type**, give it a short id, a name and a description.
2. Pick the shape (rounded cap, blended or raked) and fill in its values. Each box shows the allowed range.
3. Type where the values come from (test, drawing, calculation). This is required.
4. Press **Check**. DroneCAD checks the type exactly like a rule file. Then press **Save**.

Saving works like the [Rule values](/guide/rules) page: one person, no approval step, the values are recorded with your name, the date, the source and a change id, and the rule set id changes. A type that fails a check is never saved and never offered. An owner's type can be edited later; its version goes up and designs keep the version they were made with. The three built-in types are changed on the Rule values page (`winglets.yaml`).

## Problems

| Message | What to do |
|---|---|
| `WINGLET_TIP_NOT_FLAT` | Upload the wing with a flat, cut-off tip |
| `WINGLET_PARAM_OUT_OF_RANGE` | The bend is too tight for this wing's thickness: pick another tip, or raise the blend radius of the type |
| `WINGLET_LOFT_FAILED` | The tip shape could not be built cleanly: pick another tip or change the type's values |
| `WINGLET_METHOD_NOT_SUPPORTED` | Tips are made for printed, EPP moulded and composite wings, not foam + plastic or a joined wing + fuselage design |
| `WINGLET_KEY_DOES_NOT_FIT` | The printed tip is too thin for its locating key: change the key size in the rules, or let it print with the segment |
