# Install components

You will: install a servo, ESC or strobe in a wing, choose how its hatch cover is held (screws, snap-fit or automatic), and read the result when it does not fit.

## Where

Design page, **Components** tab. It is shown for 3D printed wings and tails and for EPP moulded wings and tails (including a printed wing mounted on a fuselage; not for composite or foam-core designs).

![The Components tab: installed components, and the Install a component form.](/guide/components.png)

## What installing does

Installing a component creates a **new design version**. DroneCAD regenerates everything together: the pocket in the wing, the hatch cover, the cable channel to the root, the screws, the assembly, the part names and numbers, and the documents. The version you started from is kept for comparison; the new one says "Derived from design vN · mass change +x g".

## Install a component

1. In **Install a component**, choose the **Component** (the list shows each one with its size and mass; only components allowed in a wing are offered):
   - **Micro servo 9 g**,
   - **ESC 30 A**,
   - **LED strobe light**.
2. Type a **Label**, for example "Aileron servo". It is used in part names and documents.
3. **Span %**: where along the half-span, from the root (0) to the tip (100).
4. **Chord %**: where along the chord, from the leading edge (0) to the trailing edge (100).
5. Tick **Rotate 90°** to turn the component in the wing plane (useful in thin sections).
6. **Retention** of the hatch cover (the default is **Auto: snap-fit where it passes**):
   - **Auto: snap-fit where it passes (default)**: snap-fit when every snap check passes and the component type does not need positive clamping; otherwise screws. The reason is shown in the table (hover over the Retention cell).
   - **Screws**: the cover is screwed to a frame. The pilot holes the screws cut their thread into are sized from the screw's fastener rule (`pilot_hole_diameter_mm` in the fastener library, for example `FST-M2-8`), and the hatch frame feature names that rule.
   - **Snap-fit**: flexible beams in the cover click into grooves. DroneCAD checks the beam strain against the material's allowable strain (rule `JNT-SNP-001`).
7. Click **Install & regenerate**. You are taken to the new version when it is built.

**Composite and foam+plastic wings (screws into a bonded captive nut):** the cover is held by 4 screws that pass through the bonded glass doubler ring into 4 flat **captive nuts** bonded on the inner face of the doubler (rule `JNT-HCH-001`: `nut_standard`, `nut_across_flats_mm`, `nut_thickness_mm`). The nut size is the **generic ISO 4032 M2 size** (4.0 mm across flats, 1.6 mm thick) and is a PLACEHOLDER until you replace it with the nut you buy; nothing here is supplier data. The nuts are listed in the bill of materials as a bought part (4 off; mass from volume and the nut material's density), the ribs and foam are relieved around each nut, and if the nut does not fit (a rib in the way, too close to the upper skin, screw too short to reach through) the cover stays a flush plug and a WARN says why. Leave the three `nut_` values out of the rule to go back to screws tapped into the doubler.

A **servo's hatch cover gets a slot** so the servo arm can swing through it. Its size comes from rule `RMN-SAS-001` (remaining.yaml `servo_arm_slot`, placeholder values), not from fixed numbers: width = arm thickness + clearance on each side; length = how far the arm tip swings (arm length from `RMN-LNK-001`, swing angle) + a margin at each end, with a little cover left to the edge of the opening. The check `component.arm_slot` gives the sizes. If the opening is too short for the full swing, it is a **FAIL** that says by how much the arm would hit the cover; make the opening larger (`keep_out.margin_mm` of the servo) or change the rule.

To remove a component, click **Remove & regenerate** on its row. That also makes a new version.

> **Note:** The battery, flight controller and whip antenna are fuselage components, so they are not offered for a wing. Enter the battery and other heavy items as **point masses** in the [Balance](/guide/balance) tab.

For EPP moulded designs, components sit in **push-fit pockets** with plastic covers (rule `EPP-PKT-001`); snap-fit hatches are only generated for printed wings, so choose **Screws** or **Auto** (the default) there. **Standard covers:** so that a few cover tools serve every aircraft, the app uses the smallest cover from the standard size list (rule `EPP-CVR-001`, placeholder sizes) that shows the whole pocket and still keeps the foam rules (inside the wing, foam wall to the root, tip, spar and other pockets, and a cover of full thickness). The access opening is made larger to match, and `epp.cover_standard` (PASS) names the size. If no standard size fits, the pocket keeps its own cover and a WARN lists why each size was refused.

## When it does not fit

If the component does not fit, the **new version fails** with the exact space needed and how to fix it. The version you were on is unchanged. A real example:

> `COMPONENT_DOES_NOT_FIT`: 'Wingtip strobe' (strobe_light_led, CMP-STB-001) needs a 33.0 x 23.0 x 13.0 mm pocket (body + keep-out + 1.5 mm margin); at span 510 mm only about 14.4 mm of internal height is available between the skins. Hint: Move it toward the root (thicker section), change chord_frac, rotate it 90 degrees, or use a smaller component.

Open the version you started from again (project page, **Designs**) and try a new position.

| Code | What it means | What to change |
|---|---|---|
| `COMPONENT_DOES_NOT_FIT` | Not enough height inside the section | Move toward the root, nearer the thickest part of the chord (about 25-40 % chord), or rotate 90° |
| `COMPONENT_HITS_SPAR` | Too close to the spar tube or rear spar | Move it fore or aft of the spar; the hint gives a chord % that works |
| `COMPONENT_ACROSS_JOINT`, `COMPONENT_NEAR_JOINT` | Crosses or touches a segment joint | Change Span % so it sits inside one segment, away from the joints |
| `COMPONENTS_COLLIDE` | Overlaps another component's pocket or hatch | Move one of them |
| `COMPONENT_OUTSIDE` | Position is outside the section or runs past root or tip | Use values nearer the middle |
| `COMPONENT_HITS_QR_BOSS` | Hits a quick-release boss | Move away from the joint |
| `COMPONENT_CUT_FAILED` | The CAD kernel could not cut a clean hole | Move the component slightly and try again |
| `SNAP_FIT_STRAIN_EXCEEDED` | The snap beam would bend too much for the material | Use Screws, or ask your rule administrator about the beam length or undercut in `JNT-SNP-001` |
| `SNAP_FIT_CLAMP_REQUIRED` | The rules require screws for this component type | Use Screws |
| `SNAP_FIT_PRINT_ONLY` | Snap-fit is only made on printed wings | Use Screws or Auto |
| `PILOT_HOLE_RULE_MISSING` | The hatch screw's fastener rule has no pilot hole size | Ask your rule administrator to add `pilot_hole_diameter_mm` to that fastener in `joints.yaml` |
| `COMPONENTS_WING_ONLY`, `COMPONENT_NOT_FOR_WING` | Not available for this part or this component | Use a wing design / another component |

## What to check

- The new version is READY and its Validation tab has no new FAIL.
- **mass change** is what you expect.
- In the 3D viewer, the pocket, cover and cable channel are where you want them (X-ray helps).

## If something goes wrong

- Every failure leaves the previous version untouched; just try another position.
- Changes are refused with `DESIGN_FROZEN` once a version is approved or released: click **Create new version** in the Release panel first.

## Components in an EPP fuselage

On an EPP moulded fuselage section (two hollow shells), the Components tab places a component inside the cavity and checks that it fits. **Span %** is the position along the fuselage, **Chord %** the position across it (50 = centre), and the component rests on the cavity floor with its length along the fuselage (tick rotate to turn it 90°). The check uses the shell wall (`EPP-SHL-001`), the fit allowance and keep-out clearance (`EPP-PKT-001`), and refuses with `COMPONENT_DOES_NOT_FIT`, `COMPONENT_OUTSIDE` or `COMPONENTS_COLLIDE` and a hint. The component's mass and position count in the balance and BOM.

**Not generated:** any retention (tray, cradle, bulkhead or foam block). No rule for it exists, so a warning (`epp.fuselage_retention`) says it is placed and fit-checked only. Composite and foam-plastic fuselage designs do not exist yet; control surfaces on an EPP fuselage are not built either (`COS_WING_ONLY`). Rule-checked, not structurally analysed.

