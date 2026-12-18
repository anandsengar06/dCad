# Add control surfaces

You will: add an aileron, flap or elevator to a wing or tail from numbers or from a DXF / SVG sketch, and understand the checks DroneCAD runs before it cuts the wing.

## Where

Design page, **Control surfaces** tab (3D printed and EPP moulded wings and tails).

![The Control surfaces tab: surfaces in this version, the sketch card and the numbers card.](/guide/control-surfaces.png)

## What it does

DroneCAD cuts the surface out of the wing, hinges it (a pin hinge from rule `JNT-HNG-001` on printed wings; a tape hinge on EPP wings), and **checks it against the spar, installed components, their cable channels and the segment joints** before building. It also sweeps the surface through the deflection range in the rules (`AWC-CSC-001`). Like components, adding or removing a surface creates a **new design version**; if anything is disturbed, the new version fails with the reason and your current version is untouched.

## From numbers (quickest)

1. In **From numbers**, type the name (for example "Aileron").
2. **Span from %** and **to %**: where it starts and ends along the half-span, root = 0, tip = 100.
3. **Hinge at chord %**: where the hinge line is, from the leading edge (20 to 95 %). 72 means the surface is the last 28 % of the chord.
4. Click **Generate & check**.

## From a sketch (DXF or SVG)

1. Click **Download a template of this wing** in the sketch card. It is a plan view in millimetres: horizontal = span from the root, vertical = distance aft.
2. In your CAD or drawing program, draw the control surface as **one closed outline**. The **front edge is the hinge line** and must be one straight line. In a DXF, put it on a layer named `CS` if you can.
3. Save as DXF (ASCII, R2010 or newer) or SVG, in millimetres, and upload it to the same project from the Projects page (it is stored as a sketch / reference).
4. Back in the Control surfaces tab, choose it under **Choose sketch...** and click **Read sketch**.
5. Pick the outline from the list (each shows its size and span range), type a name and click **Generate & check**.

Raster sketches (PNG, JPG, PDF) are reference only and cannot be read.

## Rules to keep in mind

- One surface per wing segment: it must not reach a segment joint (`COS_ACROSS_JOINT`). For a long aileron on a two-segment wing, use two surfaces.
- Keep it aft of the spar and clear of component pockets, their cable channels and quick-release bosses.
- The section must be thick enough at the hinge line for the hinge pin (`COS_TOO_THIN`).

A real example: an aileron from 55 % to 90 % span on a wing with a joint at 320 mm failed with

> `COS_ACROSS_JOINT`: 'Aileron' (y 330..540 mm) reaches a wing segment joint (segment 320..600 mm, bulkhead 8.4 mm). Hint: Keep each control surface inside one wing segment, clear of the joint bulkheads; use two control surfaces if needed.

Starting it a little further out fixed it.

## Limits

- Straight hinge lines only; one segment per surface.
- **Hinge pin retention** (pin hinges on printed, composite and foam core wings): the pin bore is **blind** at the tip end and open through the root end wall, and a small **printed snap cap** (`...-CSnn-CAP`, its own part number, in the parts list and the BOM) closes it. The cap head sits flush in a counterbore in the root end wall and its barb clicks past the inner face of the wall, staying inside the hinge gap. Its sizes are placeholders in `JNT-HNG-001` (`cap_head_thickness_mm`, `cap_head_overhang_mm`, `cap_barb_undercut_mm`, `cap_barb_length_mm`); the barb flex and the cap strength are not analysed. The work instructions push the pin home, then snap the cap in (rule `WI-PREC-012`). Access to the root end of the bore for fitting the pin and cap is not modelled: plan it in your build (for example before the wing is closed).
- What the tab's **Linkage** note says depends on the method. On printed wings the **control horn** is its own printed part (`...-CSnn-HRN`, listed in the parts and the BOM) that you bond to the lower skin of the control surface: a base plate with rounded corners seated on the skin, an arm that tapers to a round tip, root fillets, and the clevis hole(s) in line with the hinge line so the throw is equal up and down. Every dimension, including the number of clevis holes for throw adjustment, comes from rule `JNT-HRN-001`. A **pushrod** (part `...-PRD`, listed with its cut length; only its first 25 mm is drawn) is added only when a servo is installed in the wing near the surface (its pocket starts between the surface's inboard end and 200 mm past its outboard end); otherwise a WARN `control_surface.linkage` says no pushrod was generated. Servo arm length, rotation and pushrod angles are not checked.
- **Printed pushrods in standard lengths (printed wings).** With rule `RMN-PRD-001` in place (it is shipped), the pushrod `...-CSnn-PRD` is a printed rod with an eye at each end, drawn full length beside the horn. Its length is not one-off: the app works out the length the linkage needs (servo arm tip to horn hole) and picks the nearest **standard length** from the rule's list, if it is within what the rod ends can take up (`max_adjust_mm`). `linkage.printed_pushrod` tells you the needed and the chosen length. If no standard length is close enough, generation stops with `PUSHROD_NO_STANDARD_LENGTH` and the numbers: move the servo or the surface, or have the rule list extended. The standard lengths are placeholders (every 5 mm) until your real stock lengths are entered. Without the rule the bought wire pushrod is used as before.
- **Pushrod guide tube (printed wings).** When the servo arm sits inside the wing, the pushrod runs in a bought guide tube (part `...-CSnn-PGT`, listed in the BOM with its cut length) glued into a straight channel the app cuts through the printed wing (the printed pushrod is fed through it eye first, so the tube bore is sized for the eye), from the servo pocket to where the pushrod comes out of the skin. Tube size, clearances, the wall kept around the channel and the minimum bend radius come from rule `RMN-PGT-001` (placeholder values until your tube data is entered). Check `linkage.guide_tube`: PASS tells you the tube length; FAIL means the straight line does not fit (too little wall to the skin, too close to the spar tube, or it would need a bend) and **no channel was cut**: move the servo or the surface. Bent channels are never made. If the servo arm already comes out through the hatch-cover slot, the pushrod runs outside and no tube is needed (PASS says so). In the work instructions the tube is glued in like a sleeve.
- On **EPP moulded** wings the surface gets a tape hinge (taped, never glued: the work instructions give a tape-hinge step from rule `WI-TAPE-001`) and a **horn insert** (`...-CSnn-HRN`): the printed horn arm of `JNT-HRN-001` on a larger bond plate that sits in a recess moulded into the foam surface (rule `EPP-LNK-001`: plate size, recess clearance, the foam that must stay above the recess). No screws go into the foam. If the surface is too thin for the recess, a WARN `epp.control_horn` says so (code `EPP_HORN_RECESS_TOO_DEEP`) and no horn is added. While `insert_part_number` in `EPP-LNK-001` is empty, a WARN `epp.part_data` says the horn is a generic shape and needs part data (no supplier part is assumed). A pushrod with a guide-tube note is added only when a servo is installed nearby (`epp.linkage`). The deflection clearance is still not checked (WARN `epp.control_surface_motion`).
- On **EPP moulded** wings you can choose the **Hinge type**: the **tape hinge** (default) or **plastic hinges**. Plastic hinges are purchased leaf hinges (the catalogue in rule `EPP-HNG-001`: DU-BRO 257, 116 and 118 with their published sizes and masses, and a generic placeholder). DroneCAD spaces them along the hinge line (no further apart than the rule's maximum, away from the ends and the horn), cuts a **pocket** for each across the hinge gap into the surface and the wing shells, and lists each hinge as its own purchased part (`...-CSnn-HNGnn`) in the BOM. The work instructions bond the hinges into the pockets and never join the foam directly across the gap. If the section is too thin to keep the rule's foam around a pocket, or no layout fits, the design is refused with a code (`EPP_HINGE_SECTION_TOO_THIN`, `EPP_HINGE_NO_LAYOUT`) and a hint. **The hinge strength is not assessed**: the manufacturer publishes no load rating, so the design carries the WARN `epp.hinge_strength` until you enter a pull-tested figure. Plastic hinges are for EPP only; asking for them on another method is refused (`COS_PLASTIC_HINGE_EPP_ONLY`, `COS_HINGE_NOT_FOR_METHOD`).
- On **composite** and **foam core** wings (control surfaces added through the API; the tab is not shown for these methods) a printed horn is bonded to the lower skin and a pushrod is added when a servo is installed nearby; the servo-arm exit through the skin and the arm / horn throw are not modelled.
- Rule-checked, not structurally analysed.

## What to check

- The new version is READY; the table lists the surface with its span, nose radius and hinges (for example "3 × pin").
- In the 3D viewer, isolate the surface and check the gap and hinge positions.

## If something goes wrong

| Code | Fix |
|---|---|
| `HINGE_CAP_RULE_MISSING`, `HINGE_CAP_BARB_TOO_LONG`, `HINGE_CAP_WALL_TOO_THIN` | The snap cap that retains the hinge pin cannot be made from `JNT-HNG-001` (missing sizes, barb longer than the hinge gap, end walls too thin for the flush head): ask your rule administrator to fix the cap sizes |
| `COS_ACROSS_JOINT` | Keep the surface inside one segment; split it in two |
| `COS_HITS_SPAR` | Move the hinge line aft (larger chord %) |
| `COS_HITS_COMPONENT`, `COS_CUTS_CABLE` | Move the surface or the component |
| `COS_HITS_QR_BOSS` | Keep clear of the segment joint, or turn quick-release off |
| `COS_OUTSIDE_WING` | Redraw it inside the wing, trailing edge on or within about 6 mm of the wing trailing edge |
| `COS_HINGE_NOT_STRAIGHT` | Redraw the front edge as one straight line |
| `COS_TOO_SHORT`, `COS_TOO_THIN` | Make it longer; move the hinge forward where the wing is thicker |
| `COS_OVERLAP` | Keep surfaces apart by at least the hinge gap |
| `COS_BAD_INPUT` | Check: 0 ≤ from < to ≤ 100 and hinge between 20 and 95 % |
| `SKETCH_EMPTY`, `SKETCH_UNREADABLE`, `SKETCH_FORMAT` | Draw one closed polyline; save as ASCII DXF or SVG in mm |
| `DESIGN_FROZEN` | The version is approved or released; create a new version first |

Plastic hinges are drawn as pinned two-leaf hinges. DroneCAD swings the surface through its full throw and fails the design if a hinge or foam edge would obstruct it (the wing gets a cove for the swing). This is a movement check only, not a strength check.

## Rudder or elevator on a printed fuselage

When the fin or stabiliser is part of the printed fuselage body, open the **Control surfaces** tab of the fuselage design. Choose **Fin (rudder)** or **Stabiliser (elevator)**, then enter the box that encloses it: x min, x max, y min, y max, z min, z max in millimetres, in the fuselage frame. DroneCAD cuts that region out of the body, builds it as its own segment with a spar, a pin hinge and a control horn (the same rules as a wing, `JNT-HNG-001` and `JNT-HRN-001`), checks the ±30° sweep (`AWC-CSC-001`), and bonds the segment back to the tube.

- The bond between the fin or stabiliser and the tube is **not analysed**. It shows as the warning `fuselage.tail_root_joint`.
- A stabiliser box must lie on the +Y side; the part is built as one half.
- The fin must be thick enough for the spar to fit (`SPAR_DOES_NOT_FIT` otherwise).
- Positions inside the control-surface records are in the fin or stabiliser's own frame; part shapes are in the fuselage frame.
- Only the print method is supported. Rule-checked, not structurally analysed, not airworthiness.

| Code | What to do |
|---|---|
| `COS_FUSELAGE_NEEDS_TAIL_SURFACE` | Choose fin or stabiliser |
| `TAIL_REGION_INVALID`, `TAIL_REGION_MISMATCH` | Give six numbers, each min below max, the same box for every surface on one fin or stabiliser |
| `TAIL_REGION_NEGATIVE_Y`, `TAIL_REGION_EMPTY`, `TAIL_REGION_NOT_ONE_PIECE`, `TAIL_REGION_SWALLOWS_BODY` | Redraw the box so it holds only the fin or stabiliser, as one piece, on the +Y side |
