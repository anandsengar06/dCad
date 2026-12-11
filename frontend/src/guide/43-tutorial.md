# Tutorial, part 1: from CAD file to a rule-checked design

> This tutorial covers **Advanced mode** in depth (switch it on with the Advanced switch in the header). For the short Simple mode path, see the [quick start](/guide/quick-start).

You will: follow the whole path once, with real screens and the real button names: start the app, make a project, upload rough CAD and confirm it, skip bodies you do not want, assign materials, generate a design, read the rule check, and balance it. [Part 2](/guide/tutorial-part-2) continues with the bay, harness, mounts, checks, export and release.

!video[DroneCAD trailer: real captures of the app and its demo project, with captions (no sound). Rule-checked, not structural analysis, not airworthiness certification.](/trailer/dronecad-trailer.mp4)

## Read this first: what the app does and does not do

> **Warning:** DroneCAD **rule-checks** your design against a configured rule set. It is **not a structural analysis** (no FEA, no CFD, no flutter or stiffness check) and **not an airworthiness certification** or a permit to fly. A PASS means "meets the rule", never "is strong enough" or "is safe to fly". Every rule value that ships with DroneCAD is a **PLACEHOLDER** (an example) until your engineers release real ones, so every number in this tutorial is a demonstration. The grey line under the menu bar says so on every page.

DroneCAD also does **not** slice or print for you, write CNC or G-code programs, design moulds, give real quotes, or invent datasheet, supplier or material data. What you type, such as a battery's mass, is what it uses. One person can release their own design, but only when every blocking check is fixed or waived with a written reason, and the server enforces that (step 14 in [part 2](/guide/tutorial-part-2#14-release-a-design-yourself)).

## How to follow along

Two ways, and you can mix them:

- **With the demo project (fastest).** On the **Projects** page press **Create the demo project** (first-run banner, or **Demo project** in the top bar). It takes about two minutes and builds a complete sample aircraft with the real generators. Open **Demo project** in the top bar: each feature is a step with a **Show me** button that jumps to the exact page. Everything in it is labelled DEMO, sample data, and it can never be released. See [The demo project](/guide/demo-project) or open the tour at [/demo](/demo).
- **With your own file.** The tutorial uses the sample `samples/cad/wing_rough.step` (a 600 mm half-span wing) and `samples/demo/mini_uav_assembly.step` (24 bodies). Any STEP wing of yours works the same way.

Screens below come from a real run on a throw-away server (guide screenshots use the dark theme; the light theme has the same layout).

## 1. Start the app and sign in

- **Windows desktop app:** start **DroneCAD** from the Start menu. It opens in its own window and you work as the **owner**, without a password.
- **Company server:** open the address from your IT team and sign in. On a brand-new server the first page says **Create the administrator**; the first account becomes the administrator.
- **What `DRONECAD_AUTH` means** (only your IT team sets it): `on` is the server default (accounts and passwords), `local` is the desktop (the owner needs no password; other people use **Sign in as another person**), `off` is for development and tests only: everybody has every permission and a chip says **AUTH OFF** in the top bar. With `off` a release is recorded under the name you type, or as *not named*.

The top bar then shows the menu (Projects, Techniques, Sourcing, Materials, Bay, Fit-check, Checks, Changes, Rule values, Users, Audit, Demo project, Trash, Guide), the **dark / light** switch, the **Rules** chip and your user menu. More in [Install and open](/guide/install-and-open).

## 2. Create a project

A project holds the files, designs and checks of one aircraft. On the **Projects** page, in **Upload CAD, sketch or image**, the **Project** box says **+ New project**: type a name (for example "Tutorial wing") or leave it empty to use the file name. To add to a project that exists, pick it in the same box. Projects also appear as cards further down the page, and you can open one to **Upload rough CAD**, see **Files** and **Designs**, or **Delete project** (it goes to the Trash, step 15).

## 3. Upload CAD and confirm what each part is

1. Drop the file on the box or click **browse** (STEP, IGES, STL or OBJ for 3D; PNG, JPG, PDF, SVG or DXF are stored as reference only).
2. Choose **Part type**: **auto-detect**, or **wing**, **horizontal tail**, **vertical tail**, **control surface**, **fuselage**, **component**. Your choice overrides the detection.
3. Click **Upload & start**. A single part takes seconds; the confirmation page opens by itself.

![The Projects page: the upload box with a file chosen, a project name and the part type.](/guide/tut-upload.png)

On **Confirm detected geometry - wing_rough.step**, nothing is applied until you confirm, and your original file is stored unchanged:

- **Part class** with "detected: wing (high confidence)". Wing versus tail is a size guess: change it if it is wrong.
- **Unit scale to mm**: 1 for millimetres, 1000 for metres, 25.4 for inches. Sizes that are 1000 times too small or too large mean this is wrong.
- **Move to aircraft axes (X aft, Y starboard, Z up)**: leave ticked; the page shows the origin shift and the proposed orientation. The **Orientation preview** has an **Orientation** button to turn the model and check which way it sits. See [Orientation of the model](/guide/orientation).
- **2. Detected parameters**: for the sample wing, span 600 mm, root chord 219.58 mm, tip chord 139.72 mm, LE sweep 8 deg, dihedral 2.99 deg, root airfoil NACA 2412 (good, t = 11.98 %). Type a number in **Your value** only if one is wrong. The **Planform** drawing is a fast visual check of units and axes, and **Repairs and changes** lists anything DroneCAD did to its own copy ("No repairs were needed" is normal).
- **4. Confirm**: type your name (the box is labelled **Your name**) and click **Confirm and build model**. The button stays grey until a name is typed.

![Confirm detected geometry: part class, unit scale, aircraft axes and the orientation preview.](/guide/tut-confirm.png)

> **Note:** If the file has two or more bodies, you land on the **Assembly** page instead (next step). If reading fails you get a red box with a code such as `OPEN_SHELL`; see [Prepare your CAD file](/guide/prepare-cad).

In the demo: the tour step **Upload and confirm geometry**, **Show me**.

## 4. Skip or delete bodies you do not want

An assembly STEP has many bodies (ribs, pins, tubes, servos). On the **Assembly** page (title **Assembly - mini_uav_assembly.step**; sections **Findings**, **Material per body**, **Bodies**, **Confirm**), every body has a proposed role and a **Skip** tick:

- **Skip** leaves a body out of the model, mass, plans and BOM. It stays listed and you can **Include** it again. Use **Skip selected (n)**, **Include selected (n)**, and the filters **Show skipped**, **Hide skipped**, **Only skipped (n)**.
- **Delete selected (n)** removes a body from the tables and counts (a soft delete you can undo with a restore); your original file is never touched.

Both are recorded in the audit trail, and the app refuses to leave the assembly empty (`ASSEMBLY_WOULD_BE_EMPTY`). Details: [Import a multi-body assembly](/guide/assembly-import).

## 5. Assign materials (and preview auto-assign)

On the same page, **Material per body** lists every body. A chip like **24 STILL ON PLACEHOLDER (epo_30)** counts bodies that still carry the placeholder, so their mass is a placeholder too.

![The Assembly page: the Material per body table with Skip ticks, the Bulk tools and the Auto-assign button.](/guide/tut-assembly.png)

1. **Materials** (top bar): choose a `.csv` or `.yaml`, type a **Source note** (where the numbers come from) and **Imported by**, click **Import as proposals**. Imported materials are **unverified** proposals. For this tutorial the file was `samples/demo/EXAMPLE_materials.csv`, whose values are labelled EXAMPLE, illustrative, not datasheet data: use your own datasheet values.
2. An engineer clicks **Release for use**, writes a release note of at least 10 characters (what was checked, against which source) and clicks **Verify and release**. Only released materials can be assigned.
3. Back on the Assembly page click **Auto-assign**, keep **Only unassigned bodies (default)**, click **Preview**. Nothing changes yet. In the run above it said **6 will be assigned** (rule `MAT-AUTO-001`) and **18 no released material** ("no mapping in MAT-AUTO-001 for role hardware: assign this body by hand"). Untick rows you do not want and click **Apply 6 assignments**. **Undo last auto-assign** reverts exactly what it changed.

![The Auto-assign preview: suggested material, the rule, and the status of each body.](/guide/tut-autoassign.png)

If no material is released yet the dialog says **Import and release materials first** with a link to the Materials page. DroneCAD never invents material data. See [Materials library](/guide/materials-library).

## 6. Generate a design

On the project page click **New design** (for a wing, tail or fuselage section). The **New design** page has:

1. **1. Manufacturing technique**: type **Aircraft per month** (it drives the recommendation). Each card is rated **Recommended**, **Possible** or **Not suitable**; **Why? Details** lists the rule checks behind the rating (`TEC-SEL-001`). Generators exist for **Composite layup**, **Foam core, hot-wire cut**, **EPP moulded** and **3D printed**; cards marked "Definition only - no generator yet" cannot generate.
2. **2. Printer** (**H2S** or **A1** here), **3. Material** (**PLA** or **PETG**) and **4. Options** (**Segments: automatic (fewest that fit)**, **Plug-and-play: tool-free quick-release pin at every segment joint (JNT-QR-001)**, **Custom infill**) for a printed design.
3. Type your name in **Your name** and click **Generate design**. It takes about a minute.

![The New design page: Aircraft per month, the technique cards and the Why? Details panel of the 3D printed card.](/guide/tut-technique.png)

> **Tip:** In this run, with 20 aircraft per month, the **3D printed** card read **Not suitable** because the whole 603 x 220 x 26 mm wing does not fit one printer build volume (`DFM-PRC-FDM`). It could still be picked: printed wings are cut into segments to fit (here 2 segments, cut at y = 320 mm). Read **Why? Details** instead of trusting the badge alone.

![Printer, material, options and Generate design.](/guide/tut-technique2.png)

Design v1 of the sample wing came out as 2 segments, 1 plate, panel mass 449.8 g, **13 pass / 3 review / 0 fail**. For composite, foam and EPP the same page shows layup, cut files or moulded parts instead of plates. The project page also has **Variants** to compare foam, composite and printed versions of one part ([Variants](/guide/variants)). A fresh design stays DRAFT until released.

## 7. Read the rule check: PASS, WARN, FAIL

Open the **Validation** tab of the design. The buttons **ALL**, **FAIL**, **WARN**, **PASS** (with counts) filter the rows. Each row has:

- the status: **PASS** (meets the rule), **WARN** (allowed, but a person should look), **FAIL** (breaks a rule),
- the check name, and its **rule id and version** (for example `PRC-PRINT-001 v1`, `PRN-H2S-001 v1`),
- the message with measured values, and **Fix:** a suggested change for WARN and FAIL,
- **Show in 3D** when the finding belongs to one part.

![The Validation tab: filters, then one row per check with status, rule id, message and fix.](/guide/tut-validation.png)

Every design carries one WARN that never goes away: "Structural strength and deflection are NOT analysed". It is there on purpose. A FAIL must be fixed in a new version or waived at release by an approver with a written reason. **Open in 3D** shows the model:

![The 3D viewer with the part tree, display modes and the CG / MAC and Keep-out buttons.](/guide/tut-viewer.png)

In the demo: **Printed wing design** and **3D viewer**.

## 8. Balance, the CG and point masses

Open the **Balance** tab. A bare wing has no battery, so the **Centre of gravity** is far aft: 45.6 % MAC against the allowed 25-35 % of rule `BAL-CG-001`.

![Before: Total mass 899.6 g, CG 45.6 % MAC, the mark is red, outside the allowed range.](/guide/tut-balance-before.png)

1. Click **Add point mass**. Give it a **Name** ("Battery"), **Mass (g)** (180) and its position **x, y, z (mm)** (x = -60, y = 0, z = 0; X aft, Y starboard, Z up, negative x is ahead of the root leading edge). Each item is entered once; point masses are not mirrored.
2. Type your name in **Saved by** and click **Save point masses**.
3. The result: total mass 1079.6 g, CG **29.0 % MAC**, the mark is green. The **Suggestion** card would have proposed moving the heaviest mass or adding ballast; it only suggests, it never moves anything.

![After: Battery 180 g at x = -60 mm brings the CG to 29.0 % MAC, inside 25-35 %.](/guide/tut-balance.png)

> **Note:** This compares the CG with a configured range. It is not a stability analysis. Point masses freeze when the version is submitted for review. A fuselage section has no wing, so it shows the CG in mm and says "No % MAC". Details: [Check the balance](/guide/balance).

Continue with [part 2: bay, harness, mounts, checks, export and release](/guide/tutorial-part-2).
