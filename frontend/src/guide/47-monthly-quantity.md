# How many per month: let the quantity pick the process

You will: tell DroneCAD once how many aircraft the project makes per month, read the process it recommends for each part and why, and choose another way when you need to.

## What it does

How a part should be made depends mostly on how many you make. A few a month are printed; tens a month pay for soft tooling (hot-wire foam cores, silicone moulds for vacuum casting); hundreds and thousands a month pay for moulded EPP and injection-moulded plastic. You type the number once for the project, in **How many per month?**, and DroneCAD picks the process for every part from the list of techniques it already knows (the [techniques](/guide/techniques) list). It does not invent new processes.

Each recommendation is one sentence with the rules it comes from, for example:

> Wings at about 1,500 a month: EPP moulded, because at thousands a month hard tools give the lowest cost per part and the most repeatable parts (QTY-BND-005, TEC-EPP-001).

The break points are rule values in `monthly_quantity.yaml`. They are **PLACEHOLDER examples** until your engineers replace them with your own plant and supplier experience; the screen says so next to the sentence.

These are rule checks. A recommendation is not a quote, not a process qualification, not a structural analysis and not an airworthiness certification.

## Set the number

1. Open your part (or whole airframe) in the Simple workspace.
2. Under the big button, type the number in **How many per month?**, for example `1500`, and press Enter (or click somewhere else). It is saved on the project, so every part of the project uses it.
3. The line under it shows the recommendation for this part in one sentence. The big button then makes the part that way.

To go back to choosing by hand, empty the field and press Enter. **Not set** means DroneCAD behaves exactly as before the quantity existed: your last choice on this computer, else the best technique at the default volume.

## Example break points (PLACEHOLDER)

| Per month | Band (rule) | Wings, tail, control surfaces | Fuselage | Fittings | Ribs and plates | Spars |
|---|---|---|---|---|---|---|
| 1-9 | Prototype (`QTY-BND-001`) | 3D printed | 3D printed | 3D printed | CNC routed plate | Purchased tube |
| 10-99 | Small series, soft tooling (`QTY-BND-002`) | Foam core, hot-wire cut | Vacuum cast (silicone mould) | Vacuum cast (silicone mould) | CNC routed plate | Purchased tube |
| 100-299 | Pre-series, bridge (`QTY-BND-003`) | Foam core, hot-wire cut | 3D printed | 3D printed | CNC routed plate | Purchased tube |
| 300-999 | Volume (`QTY-BND-004`) | EPP moulded | EPP moulded | CNC milled metal fitting | CNC routed plate | Purchased tube |
| 1,000-20,000 | Full volume (`QTY-BND-005`) | EPP moulded | EPP moulded | Injection-moulded plastic | CNC routed plate | Purchased tube |

When a recommended process has no generator in DroneCAD yet (vacuum casting, injection moulding), the sentence says so and DroneCAD makes the stand-in that the technique rule names (usually the 3D-printed version) so you can still fit-check the part.

When the rule set loads, DroneCAD checks that the bands cover the whole accepted range with no gap or overlap, that every technique exists and makes that kind of part, and that no band asks for a technique its own volume window calls not suitable. A rule file that fails these checks is never used.

## Choose another way

Click **Make it another way** and pick a technique. Your choice is kept. The line says plainly that you chose something other than the recommendation, and when you make the part the choice is **recorded with your name**, the recommended technique and the rule. The project page lists every recorded override. Nothing is changed silently, and your CAD file is never changed.

## Composite variant (Advanced)

If part of the monthly quantity is the premium composite variant (`variants.yaml`), open the project page, find **Monthly quantity** and type how many of them are composite. Wings, tail and control surfaces of those units are then recommended as composite layup (`QTY-CMP-001`), up to the composite limit in the rule; above it the screen says composite is not recommended at that rate.

## Details for engineers (Advanced)

The project page has a **Monthly quantity** card with:

- the quantity, who set it and when;
- the whole band table from the rule file, with the current band highlighted;
- the recommendation per part, the technique's own verdict at this quantity (the same screening as the techniques page), and tooling facts read from `dfm_processes.yaml`: tooling cost range, tooling lead time and how many months one tool lasts at this quantity (tool life shots times cavities divided by the monthly quantity, one part per aircraft assumed). No cost is invented: every number is an existing rule value;
- what was chosen for each part and whether it follows the recommendation;
- every recorded override.

When nothing else is given, the [production plan](/guide/production-plan) also uses the project's monthly quantity as its volume and says so in its notes.

## If something goes wrong

- **BAD_QUANTITY**: the number is outside the accepted range (`QTY-INP-001`, 1 to 20,000 in the example rules) or not a whole number. Type a whole number in the range.
- **QUANTITY_RULES_MISSING**: the active rule set has no `monthly_quantity.yaml`. Ask an engineer to add it, or clear the quantity to choose by hand as before.
