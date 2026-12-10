# Upload and confirm geometry

You will: upload a CAD file, check what DroneCAD detected (units, axes, part type, sizes, airfoil), correct it where needed, and confirm it with your name so it can be designed.

## Upload from the Projects page

1. Click **Projects** in the top bar.
2. In **Start here / Upload CAD, sketch or image**, drop your file on the box or click **browse**.
3. **Project**: keep **+ New project** (and type a name, or leave it empty to use the file name), or pick an existing project.
4. **Part type**: leave **auto-detect**, or choose **wing**, **horizontal tail**, **vertical tail**, **control surface**, **fuselage** or **component** if you already know. Your choice overrides the detection.
5. Click **Upload & start**.

DroneCAD shows the stages (Upload, Geometry...) while it reads the file. A single part takes seconds; a large multi-body STEP can take a minute or more. When it is ready, it opens the confirmation page by itself. If reading fails, you land on the project page with the error code, message and hint in red.

![The upload panel on the Projects page. The ? Guide link opens this page.](/guide/upload-panel.png)

You can also upload from inside a project: open the project, use **Upload rough CAD** (choose the file, a part type, then **Upload**). The file then appears in the **Files** table with its status; click **Review geometry** when it says AWAITING CONFIRMATION.

Sketches and images (PNG, JPG, PDF, SVG, DXF) are stored as a **reference** in the project ("sketch / reference · stored in the vault"). They are not turned into 3D. A DXF or SVG outline can be used later in the [Control surfaces](/guide/control-surfaces) tab.

## Confirm detected geometry (one part)

The page **Confirm detected geometry - your-file.step** shows what DroneCAD found. Nothing is applied until you confirm, and your original file is stored unchanged.

![The confirmation page: part and units, detected parameters, planform, repairs, material and your name.](/guide/confirm.png)

### 1. Part and units

- **Part class**: wing, horizontal tail, vertical tail, control surface, fuselage, component or unknown. "Detected: wing (medium confidence)" tells you what DroneCAD guessed. Wing versus tail is a size guess: correct it if needed.
- **Unit scale to mm**: 1 for millimetres, 1000 if the file was in metres, 25.4 for inches. If DroneCAD is unsure, a yellow box explains why and you must tick **I confirm the unit scale above is correct**.
- **Move to aircraft axes (X aft, Y starboard, Z up)**: leave ticked so the part is turned into aircraft axes. The page says whether a rotation is needed and shows the origin shift.

Yellow boxes at the top are flags worth reading, for example:

- `ROOT_AMBIGUOUS`: a rectangular wing; the root is assumed at the lower end. Check it.
- `NONLINEAR_PLANFORM`: chord, sweep or dihedral are not straight along the span; the values shown are a straight-line fit.
- `SECTION_INVERTED_OR_LEFT_HAND`: the airfoil looks upside-down; check the orientation in your CAD.
- `NOSE_AND_UP_UNDETERMINED` (fuselage): DroneCAD cannot tell nose from tail on a plain tube; check it in the viewer.

### 2. Detected parameters

For a wing or tail: span (semi), root and tip chord, taper ratio, leading-edge sweep, dihedral, tip twist, mean aerodynamic chord, aspect ratio and the root and tip airfoil (for example "NACA 2412, good fit"). For a fuselage: length, maximum width and height, fineness ratio.

Type a number in **Your value** only if the detected value is wrong. Your values are recorded as your intent for the design generators; they do **not** change the uploaded shape.

### Planform, repairs and changes

- **Planform** draws the wing outline from the detected values. A quick visual check catches most unit and axis mistakes.
- **Repairs and changes** lists everything DroneCAD did to its working copy (for example sewing faces into a solid). "No repairs were needed" is the normal case. A change marked **beyond tolerance** deserves a look in your CAD file.
- The source line says **B-rep** (exact geometry from STEP/IGES) or **mesh (best-effort, no B-rep)** for STL/OBJ.

### 3. Material (for mass)

Pick a material if you want a mass now (the rough part is treated as solid material: volume x density, plus the material's allowance). Leave **(none - mass stays unknown)** if you are going to generate a design: the design calculates the real mass of its own parts.

### 4. Confirm

Type **Your name** and click **Confirm and build model**. The upload becomes READY and the project page shows its buttons: **New design**, **Open viewer**, **Production plan**, **Work instructions**, **Moulding**, **Quality plan**, **CNC** and **Re-confirm**.

> **Note:** **New design** opens the **New design** page, where you choose the manufacturing technique (3D printed, EPP moulded, composite, foam core) and generate.

To change a confirmation later, click **Re-confirm** on the project page.

> **Note:** A new revision of a part uploaded into the same project is compared with the latest confirmed one. When the part type, units, orientation and shape agree (rule `CHG-REM-001`), the earlier answers are filled in and marked **same as rev N**; press **Confirm all carried over, make it** once. If the shape changed, the card says what changed and asks again. See [Assembly import](/guide/assembly-import#a-new-revision-of-the-same-airframe) for assemblies.

## What to check

- The planform drawing has the right shape and size (span and chords in millimetres).
- The part class is right (wing, tail or fuselage): it decides which generators can be used.
- Root and tip airfoil look plausible.
- No unexpected "beyond tolerance" repair.

## If something goes wrong

| Problem | Fix |
|---|---|
| Upload failed with `OPEN_SHELL` | The part is not closed. See [Prepare your CAD file](/guide/prepare-cad#open-surfaces-what-they-are-and-how-to-fix-them). |
| Sizes are 1000 times too small or too large | Set **Unit scale to mm** (1000 for metres, 25.4 for inches) and tick the unit confirmation. |
| Wing detected as tail (or the other way) | Change **Part class**. |
| **Confirm and build model** stays grey | Type your name; tick the unit confirmation if it is shown. |
| "This file is FAILED" on the confirm page | Go back to the project page and read the red error box: code, message and hint. |
| The file went to the **Assembly** page | It has two or more bodies. See [Assembly import](/guide/assembly-import). |
