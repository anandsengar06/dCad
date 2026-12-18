# Fix it: let DroneCAD make a corrected copy

You will: use the **Fix it** button on a problem DroneCAD can fix itself, read the preview, make a corrected copy as a new version, and read the result.

## What Fix it does

Many problems come with a **What to do** line. For some of them the change is a setting of DroneCAD's own generator or of the design record, so DroneCAD can make it for you. Those problems get a **Fix it** button next to What to do.

Fix it never changes your file or the version you are looking at. It makes a **corrected copy**: the next version number, made by the normal generation job, and **every check runs again** with the same rules. The new version says at the top what it is, for example "Corrected copy of v1: Accept supports on Segment 2 (WNG-001-S02) (PRC-PRINT-001)", and the audit trail records who made it and what changed.

These are rule checks, not a structural analysis or an airworthiness certification. That stays true for a corrected copy.

## Which problems have a Fix it button

| Problem | Rule | What Fix it changes |
|---|---|---|
| A printed part needs supports | `PRC-PRINT-001` | Records that this part is printed with supports (tree supports). No geometry changes; the print notes and the check say "supports accepted". |
| The centre of gravity is outside the allowed range (or inside the warn margin) | `BAL-CG-001` | Adds a point mass named **Ballast (suggested)** with exactly the mass and x position the balance suggestion computed, on the centre line at the current CG height. |
| A printed design could not be made because the segments do not fit the printer (`SEGMENTS_DO_NOT_FIT`) | printer rule, for example `PRN-H2S-001` | Sets the number of segments to automatic: the generator picks the fewest segments that fit the printer. |

Everything else keeps its What to do line and has no button, because DroneCAD would have to change the shape you drew or invent a value. For example a foam wall that is too thin comes from the outer shape you drew, so you thicken it in your CAD; parts of a whole-airframe Make that are made **as drawn** are never edited.

## Use it

1. Open the design. In the problem list, click **Fix it** next to What to do.
2. The preview shows what will change: the setting, the old value crossed out and the new value with its unit, the rule that asked for it, and where the value comes from. For ballast it also says: suggestion only, check that it physically fits.
3. Click **Make corrected copy**, or **Cancel** to change nothing.
4. The workspace switches to the new version while it is made. When it is ready, the top line says for example "Corrected copy of v1: 1 problem fixed, 3 left". If a fix did not clear its problem, it says so plainly with the check that is still open.

The suggested ballast is rounded up to whole grams (one gram more at a time if needed) so the centre of gravity lands clear of the warn margin, not on its edge; the preview shows the exact and the rounded mass. So the ballast copy normally clears the balance problem. If no whole-gram amount at that position can clear it, the preview says so and the result reports the problem as still open (for example "It is now a warning instead of a failure, but still open").

**Fix all that can be fixed (N)** at the top of the problem list shows every fix that can go into one corrected copy, in one preview, and makes one new version. A ballast is left out of Fix all when another fix changes the parts, because the ballast is computed from this version's masses; apply it on the corrected copy, where it is computed again.

The full design page (Advanced mode) has the same **Fix it** button on each finding of the **Validation** tab, and **Fix all that can be fixed (N)** next to the filter buttons.

## When something goes wrong

- `FIX_STALE`: the version changed after you opened the preview (for example someone edited the point masses). Open the preview again.
- `FIX_NOT_AVAILABLE`: that fix is not offered on this version (any more). Follow the What to do line.
- `FIX_ALREADY_MADE`: the same corrected copy already exists; the message names the version to open.
- `FIX_CONFLICT`: a ballast and a fix that changes the parts were chosen together. Apply the other fix first.
- `FIX_NOT_READY`: the version is still being made. Wait until it is ready.

Every message has the CODE, the detail and how to fix it.

## How to fix

Some problems DroneCAD must not fix by itself because they change your shape, for example a foam wall that is too thin. Those show a **How to fix** button next to the finding (and in the mould pack list). It opens plain steps for what to change in your own CAD, with the numbers and rule id from the finding. Nothing is changed by clicking it. Upload the changed file as a new version and every check runs again.

## Thicker wing copy

When an EPP wing or tail fails the foam-wall check, Fix it can offer **Make the wing N x thicker**. N is the rule's minimum wall divided by the thinnest measured wall, plus 5 %. It scales the thickness only (span and chord stay the same), so it changes your aerofoil: lift, drag and stall behaviour change. The preview says this, the copy is a new version (your file and the current version stay unchanged) and every check runs again. If N would be more than 2, DroneCAD does not offer it; use **How to fix** instead (a thicker section in your CAD, or another build method).

## Rounded nose copy

EPP control surfaces on plastic hinges are now generated with a rounded nose by default: a half-round front about the hinge pin (the corners stay where they are, so the wing does not get thicker), with the hinge pockets and the swing slot of the fixed leaf cut out of it and a matching, smaller cove in the wing. The swing test turns the surface through its full throw both ways and the design fails if anything jams. Versions made before this change still have a flat front; on those, Fix it offers **Round the front of the surface** on the control-surface row of the Validation list, as a new version (your file and the old version stay unchanged).
