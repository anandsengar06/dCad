# Generate a design and read the checks

You will: generate a manufacturing design from a confirmed part, find your way around the design page, and read the Validation findings (PASS, WARN, FAIL) with their rule ids and fix hints.

## Generate

1. On the **New design** page choose the technique and options (see [Choose a manufacturing technique](/guide/techniques)).
2. Type **Your name** and click **Generate design**.
3. The design page opens with **Generating design...** and "Building the segments, ribs, spar channel and joints...". This typically takes **30 to 90 seconds**; you can leave the page open or come back later.

Each generation is a new **design version** (v1, v2...) in the project's **Designs** table. Older versions are kept.

If generation fails, the page says **Design could not be generated** with a red box: the error **code**, the message (often with exact sizes) and a hint. Click **Change options and try again**. See [Troubleshooting](/guide/troubleshooting) for the codes.

## The design page

![A generated printed wing: key numbers, the Release sign-off panel and the tabs.](/guide/design-page.png)

- The header shows **Design vN**, the method, the generation status badge (QUEUED, GENERATING, READY, FAILED), the release state in a dashed chip (**Release: Draft (not submitted)**, **Release: In review**, **Release: Approved**, **Release: Released**...), the rule set id and, if rules changed after generation, **rules changed since**.
- **Open in 3D** opens the [3D viewer](/guide/viewer). **Download package** prepares and downloads the ZIP; the first download can take a few minutes (see [Export package](/guide/export-package)).
- Key numbers: **Segments** and **Plates** (printed), **Parts** and **Plies** (composite / foam), **Moulded parts** (EPP), **Panel mass** (made plus bought parts), and **Checks** (pass / review / fail). Checks counts the design checks and the balance (centre of gravity) checks together, the same set the release panel blocks on, so a failed CG check is never missing from it.
- The **Release sign-off** panel (see [Release sign-off](/guide/release)).
- The tabs. Which tabs you see depends on the method:

| Tab | What it shows | Methods |
|---|---|---|
| **Parts** | Every part with item number, type (Printed, Purchased, Laminate, Foam, EPP moulded, Plastic), material, mass; click a row for its generated features, each with its rule and parameters | all |
| **Validation** | The rule checks | all |
| **Balance** | Centre of gravity, point masses | all |
| **Print plan** | Build plates, orientation, supports | 3D printed |
| **Layup** | Plies, fibre angles, laminate thickness | composite, foam core |
| **Cut files** | Hot-wire cuts and laser-cut ribs | foam core |
| **EPP moulded** | Shells, spar channel, pockets, moulding checks per EPP part, BOM by process family | EPP moulded |
| **Components**, **Control surfaces** | Install components, add ailerons | 3D printed wings and tails (also a wing mounted on a fuselage), EPP wings and tails |
| **Production**, **Work instructions**, **Moulding**, **Quality**, **CNC** | The manufacturing plans | all |
| **Export** | What is in the package | all |

## Read the Validation tab

![The Validation tab: filter buttons, then one row per check with status, rule id, message and fix.](/guide/validation.png)

1. Use the buttons **ALL**, **FAIL**, **WARN**, **PASS** (with counts) to filter. FAIL comes first.
2. Each row shows:
   - the status badge: **PASS** (meets the rule), **WARN** (review it: allowed, but a person should look), **FAIL** (breaks a rule),
   - the check name (for example `print.build_volume`) and the rule id and version (for example `PRN-H2S-001 v1`),
   - the message with the measured values,
   - **Fix:** a suggested change (for WARN and FAIL),
   - **Show in 3D** when the finding belongs to one part: it opens the viewer with that part selected.
   - **Fix it** when DroneCAD can make the change itself; it previews the change and makes a corrected copy as a new version (see [Fix it](/guide/fix-it)). **Fix all that can be fixed (N)** is next to the filter buttons.
3. Decide for each FAIL: change the design (options, components, a new upload) or, if your approver agrees, it can be waived at release with a written reason.

> **Note:** Every design has one WARN that never goes away: "Structural strength and deflection are NOT analysed". It is there on purpose, because DroneCAD checks rules only.

Examples of checks on a printed wing: material allowed on the printer, nozzle suitable for the material, minimum wall and rib thickness, at least two extrusion lines in the skin, layer height, tongue width, every part fits the build volume, layer direction, supports, plates, interference between mated parts, the section mass budget and the quick-release joint edge distance.

## Quick-release segment joints

For 3D printed wings, the option **Plug-and-play: tool-free quick-release pin at every segment joint (JNT-QR-001)** (on by default) puts a ball-lock pin through a boss on the spar tube at a segment joint. The edge distance comes from the rule, the spar tube is drilled in the CAD, and the drill positions are listed in the `joint.quick_release` check. The parts appear as `...-QR01`, `...-QR02` in the Parts tab.

**Only field joints get a quick-release pin.** A field joint is one you take apart in the field (wing off the fuselage, tail boom off, a wing split for transport). A factory joint is closed once at the factory, for example a print split that only exists because the printer is too small; it gets no pin. Rule `JNT-FLD-001` (joints.yaml `joint_classification`) says which is which:

- wing to fuselage and tail boom: field joints;
- wing segments: only the splits needed so that no wing panel is longer than the transport length (placeholder 1500 mm) are field joints, chosen from the root; the others are factory joints;
- printed fuselage sections: factory joints.

The check `joint.field_classification` lists every segment joint with its class and the reason, and each quick-release line says why that joint got a pin. A short wing that fits the transport length in one piece gets no segment pins at all. A panel that is still longer than the transport length (no joint inside it) is a FAIL. If the rule is missing, quick-release stops with `FIELD_JOINT_RULE_MISSING`.

This option is about the wing segment joints. When the wing is also mounted on a fuselage, the same tick-box adds a tool-free root pin (see "Mount a wing on a fuselage" below). A control surface must stay clear of a quick-release boss (`COS_HITS_QR_BOSS`).

## Mount a wing on a fuselage

Use this to print a wing together with the fuselage section it sits on, with a tool-free quick-release pin at the wing root. It works in **Advanced** mode, with a printed (3D printed technique) wing.

**Click by click**

1. Open the project. Upload the fuselage section STEP and the wing STEP (one part per file). Click **Review geometry** on each, check the part class (**fuselage**, **wing**), type **Confirmed by** and click **Confirm and build model**. Both uploads must be confirmed: the fuselage only appears in step 5 once it is READY and classed as a fuselage.
2. On the wing's row click **New design**. Pick the **3D printed** technique card, a printer and a material.
3. In **4. Options** keep **Plug-and-play** ticked (it is on by default). With a fuselage chosen its label reads "... at every segment joint (JNT-QR-001) and at the wing root inside the fuselage (JNT-QR-002, with an access hatch JNT-ACC-001; needs 2 or more wing segments)".
4. In **5. Mount on a fuselage** choose the fuselage file. Optionally type the x position of the wing leading edge (empty = centred).
5. Type **Your name** and click **Generate design**. The generator needs a few minutes (about 2.5 minutes on a busy machine). The page updates by itself.

![New design: options 4 and 5 with the quick-release box ticked and the fuselage chosen.](/guide/wf-new-design.png)

**What gets built**

| Part | What it is |
|---|---|
| Seat pad (in the fuselage segment, `FUS-001-S01`) | A flat pad on the fuselage skin where the wing root sits. Thickness from the doubler rule `JNT-WF-002`. |
| Spar sleeve `WNG-001-SLV` and its boss | A purchased aluminium tube inside the fuselage, held in a printed boss. |
| Extended spar tube `WNG-001-SPAR` | The wing's carbon tube is extended inboard into the sleeve (engagement 55 mm in the example). |
| Alignment dowels `WNG-001-PIN01/02` and `WNG-001-DWL01/02` | Blind dowels in the pad and the wing root. They carry the twist about the tube. Each dowel is rounded **up** to the next stocked length in `JNT-DWL-001` (joints.yaml `dowel_pin_stock`, placeholder list until you enter the lengths you buy); the extra length goes into the hole on the wing side. If no stocked length is long enough the design fails with `DOWEL_LENGTH_NOT_STOCKED`; if the rounded-up dowel would need a hole deeper than the bulkhead allows it fails with `DOWEL_TOO_LONG_FOR_BULKHEAD`. |
| Root quick-release pin `WNG-001-QR00` and its collar | One ball-lock cross pin through a printed collar on the boss, the sleeve and the spar tube (`JNT-QR-002`). It replaces the root screws and inserts. |
| Segment pin `WNG-001-QR01` | The ordinary segment-joint pin between wing segments 1 and 2 (`JNT-QR-001`). |
| Access hatch `FUS-001-ACC01` and its screws `FUS-001-ACC01-SCR` | A square opening in the fuselage top skin over the root pin (pin head plus hand clearance), with a printed frame and a flush cover held by four screws (`JNT-ACC-001`). |

Without quick-release the root is bolted instead: screws from inside the fuselage into heat-set inserts in the thickened wing root.

**How the joint works.** The wing slides on to the spar tube and sits on the seat pad. The dowels fix its position and take the twist. The root cross pin passes through the collar, sleeve and tube: you reach it from above through the hatch, press the ball-lock button and pull the pin; no tool is needed. The root segment is held along the tube between the seat pad and wing segment 2, and segment 2 is pinned to the tube by the segment pin. That is why the root pin needs at least two wing segments.

![The result page of a wing mounted on a fuselage with quick-release (dark theme).](/guide/wf-result-dark.png)

![The same page in the light theme.](/guide/wf-result-light.png)

The header says **3D printed wing + fuselage**. **Segments** counts wing and fuselage segments together (wing 2 + fuselage 1 = 3 in the example). The notes under the key numbers repeat the joint rules used and the access opening size. Parts, Validation, Balance, Production, Work instructions, Components, Control surfaces and the other tabs work as for any printed design.

**Read the findings** (Validation tab, filter by name or rule id):

![Validation: the joint findings with rule ids, measured values and part numbers.](/guide/wf-validation.png)

| Finding | Rule | What it tells you |
|---|---|---|
| `joint.quick_release` | `JNT-QR-002` | The root pin, collar size, edge distances, and the drill positions for the spar tube and the sleeve. A second `joint.quick_release` row with `JNT-QR-001` is the segment pin. |
| `joint.quick_release_capture` | `JNT-QR-002` | The root segment is held on the tube between the seat pad and segment 2. |
| `joint.quick_release_access` | `JNT-ACC-001` | The pin can be reached from above through the opening and it clears frames, segment joints, seat pad and boss. |
| `joint.access_hatch_retention` | `JNT-ACC-001` | How the cover is held: recess, screws, edge distance, thread engagement. |
| `joint.load_path_continuity` | `AWC-LPC-001` | The spar tube is continuous into the sleeve and engages it by at least 5 tube diameters. |
| `joint.seat_thickness` | `JNT-WF-002` | The seat pad is thick enough at the fixings. |
| `geometry.interference` | `AWC-INT-001` | No mated parts overlap (touching pairs are listed in the message). |

Check that all of these are PASS, then read the WARNs. The always-present WARN `analysis.structural` stays: nothing here is structurally analysed.

**3D and downloads.** **Open in 3D** shows the wing on the fuselage (the sidebar lists the wing, the joint hardware and the fuselage parts):

![The 3D viewer with the wing mounted on the fuselage section.](/guide/wf-viewer.png)

**Download package** gives the ZIP with `parts/` (STEP and STL for each part, including `WNG-001-QR00`, `FUS-001-ACC01`), `print/` and `plates/` files, `assembly.step`, the BOM, the findings, the production, assembly and quality plans. The first download builds the whole package and can take about 3 minutes; later ones are quicker.

**Components and control surfaces.** The **Components** and **Control surfaces** tabs are available on a combined design. Adding an aileron (for example 60 to 92 % span, hinge at 72 % chord) makes a new design version that keeps the fuselage, the root pin and the hatch, adds `WNG-001-CS01` and the findings `control_surface.hinge`, `control_surface.clearance` and a WARN `control_surface.linkage` (no pushrod unless a servo is installed). Installing the sample strobe (22 % span, 45 % chord) on a combined design gave a new version with the pocket, hatch, cable channel and the root pin, hatch and interference findings all PASS. Installing the sample 30 A ESC at the default position failed with `COMPONENT_CUT_FAILED` ("The CAD kernel could not cut a hatch cover screw hole cleanly ...", hint: move the component slightly with span / chord %); the same happens on a wing without fuselage, so move it and try again. A control surface or component that would hit the quick-release boss fails with `COS_HITS_QR_BOSS` or `COMPONENT_HITS_QR_BOSS`.

**If it fails**

The design page says **Design could not be generated** with the code, the message and a hint. Seen with the sample files:

| Code | When | What to do |
|---|---|---|
| `SEGMENTS_DO_NOT_FIT` | You switch off automatic segments and type 1: "1 segment(s) do not fit the bambu_h2s build volume [340.0, 320.0, 340.0] mm (margin 5 mm)." | Use automatic segments, more segments or a larger printer. |
| `SPAR_DOES_NOT_FIT` | A very small wing (the sample wing at half size): "The 10 mm spar tube (STR-SPR-001) does not fit inside the skin at y=25 mm: interior height there is 10.2 mm, hole needs 10.4 mm." | Thicker section, or a smaller tube by rule change. |
| `QR_ROOT_NOT_CAPTURED` | The wing would print as one segment while quick-release is on. The message says nothing would hold the wing on the tube once the root screws are replaced. Not reproduced with the sample files (the sample wing needs two segments on every printer in the rule set), so this text comes from the generator source. | Use 2 or more wing segments, or turn quick-release off. |
| `QR_ROOT_NO_ROOM`, `QR_ROOT_ACCESS_NO_ROOM`, `QR_ROOT_HITS_FRAME`, `QR_ROOT_PIN_TOO_SHORT` | No position along the sleeve has room for the pin, or the hatch opening, or the pin would cut a fuselage frame, or the pin is shorter than the collar (see the message for the numbers). | Move the wing (x position), use another fuselage, or turn quick-release off. |
| `WING_OUTSIDE_FUSELAGE` | The wing root plus seat does not fit the fuselage length. | Change the wing x position. |
| `RULE_MISSING` | The rule set has no `JNT-QR-002` or `JNT-ACC-001`. Without `JNT-QR-002` the root is bolted; without `JNT-ACC-001` the pin gets no hatch and a WARN says so. | Ask your rule administrator. |

If you choose **Wing only (no fuselage)** with the quick-release box ticked, nothing fails: you get a normal printed wing with only the segment pins (`joint.quick_release`, `JNT-QR-001`), no root pin and no hatch. The fuselage choice is the only thing that adds the root joint. A fuselage that is not confirmed is simply not listed in step 5.

> **Important:** These are rule checks, not structural analysis or airworthiness. DroneCAD does not check that the pin, collar, boss, seat pad, hatch screws or the printed parts carry the flight loads, or the stiffness of the joint. The rule values are PLACEHOLDER values until your engineers release them. Mass of the mirror (left) pad and boss is not added.

## What to check

- **Checks** shows 0 FAIL, or you know why each FAIL is there.
- WARN findings have been read (layer direction, supports, structural note).
- **Panel mass** is plausible against your mass budget.
- **rules changed since** is not shown, or you regenerate the design with the current rules.

## If something goes wrong

| Code | Meaning and fix |
|---|---|
| `UPLOAD_NOT_CONFIRMED` | Confirm the geometry first. |
| `ASSEMBLY_NOT_SUPPORTED` | The upload is a multi-body file. Use **Make production pack** for the whole airframe ([Import a multi-body assembly](/guide/assembly-import)), or export one section as its own STEP. |
| `UNSUPPORTED_PART_CLASS` | Only wings, tails and fuselage sections are generated; components are installed into a section. |
| `SEGMENTS_DO_NOT_FIT` | The fixed segment count does not fit the printer. Use more segments (or automatic), or a larger printer. |
| `SPAR_DOES_NOT_FIT` | The spar tube from the rules does not fit inside the section. Thicker airfoil, smaller tube (rule change), thinner skin. |
| `MATERIAL_NOT_ON_PRINTER` | Choose a material the printer allows. |
| `RULE_MISSING` | A needed rule is not in the rule set. Ask your rule administrator. |
