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
- Key numbers: **Segments** and **Plates** (printed), **Parts** and **Plies** (composite / foam), **Moulded parts** (EPP), **Panel mass** (made plus bought parts), and **Checks** (pass / review / fail).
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
| **Components**, **Control surfaces** | Install components, add ailerons | 3D printed wings and tails, EPP wings and tails |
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
3. Decide for each FAIL: change the design (options, components, a new upload) or, if your approver agrees, it can be waived at release with a written reason.

> **Note:** Every design has one WARN that never goes away: "Structural strength and deflection are NOT analysed". It is there on purpose, because DroneCAD checks rules only.

Examples of checks on a printed wing: material allowed on the printer, nozzle suitable for the material, minimum wall and rib thickness, at least two extrusion lines in the skin, layer height, tongue width, every part fits the build volume, layer direction, supports, plates, interference between mated parts, the section mass budget and the quick-release joint edge distance.

## Quick-release segment joints

For 3D printed wings, the option **Plug-and-play: tool-free quick-release pin at every segment joint (JNT-QR-001)** (on by default) puts a ball-lock pin through a boss on the spar tube at each segment joint. The edge distance comes from the rule, the spar tube is drilled in the CAD, and the drill positions are listed in the `joint.quick_release` check. The parts appear as `...-QR01`, `...-QR02` in the Parts tab.

Limits: only on the wing segment joints, not on the wing-to-fuselage joint. A control surface must stay clear of the quick-release boss (`COS_HITS_QR_BOSS`).

## Mount a wing on a fuselage

If the project has a confirmed fuselage upload, the New design page for a printed wing shows **5. Mount on a fuselage (optional)**. Choose the fuselage and, if you want, the x position of the wing leading edge. DroneCAD builds the seat pad, spar sleeve and boss, bolts with heat-set inserts and alignment pins from the wing-to-fuselage joint rules, and checks the whole assembly for interference. Components and control surfaces are not offered on such a combined design.

## What to check

- **Checks** shows 0 FAIL, or you know why each FAIL is there.
- WARN findings have been read (layer direction, supports, structural note).
- **Panel mass** is plausible against your mass budget.
- **rules changed since** is not shown, or you regenerate the design with the current rules.

## If something goes wrong

| Code | Meaning and fix |
|---|---|
| `UPLOAD_NOT_CONFIRMED` | Confirm the geometry first. |
| `ASSEMBLY_NOT_SUPPORTED` | The upload is a multi-body file. Export one wing, tail or fuselage section as its own STEP. |
| `UNSUPPORTED_PART_CLASS` | Only wings, tails and fuselage sections are generated; components are installed into a section. |
| `SEGMENTS_DO_NOT_FIT` | The fixed segment count does not fit the printer. Use more segments (or automatic), or a larger printer. |
| `SPAR_DOES_NOT_FIT` | The spar tube from the rules does not fit inside the section. Thicker airfoil, smaller tube (rule change), thinner skin. |
| `MATERIAL_NOT_ON_PRINTER` | Choose a material the printer allows. |
| `RULE_MISSING` | A needed rule is not in the rule set. Ask your rule administrator. |
