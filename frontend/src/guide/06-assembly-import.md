# Import a multi-body assembly

You will: upload a whole structure (for example a full UAV internal structure exported from SolidWorks), check each body, give each body a role, material and process, preview it in 3D, and confirm it so the production, moulding, CNC, work-instruction and quality tools can use it.

## When this page appears

Any STEP or IGES file with **two or more** solids or surface bodies opens the **Assembly - your-file.step** page instead of the single-part confirmation. Every body is read on its own; the page says "Reading ... body by body" while it works (large files: about a minute).

![The assembly page of a 92-body UAV structure: summary chips, total mass, orientation and the first findings.](/guide/assembly-bodies.png)

## 1. Read the summary

The chips at the top count the bodies: **closed**, **open surfaces**, **orientation repaired**, **invalid**, **mirrored pairs**, **duplicate group(s)**, and the number of faces and viewer triangles. Below:

- **Total mass**: the sum for included bodies with a material. "lower bound" means some included bodies have no material or no trusted volume.
- **Bounding box**, **Orientation** (which file axis is the length, span and height, and the mirror plane), **Units**, **Import time**.

> **Warning:** DroneCAD cannot tell the nose from the tail from geometry alone. It assumes the file's +X points aft. **Preview the bodies in 3D** (link at the top) and check the nose direction before you confirm.

## 2. Read the findings

**Findings** lists problems per body, worst first, with the rule id and a fix, for example two bodies overlapping (`AWC-INT-001`), a body that is only a fraction of a millimetre across (`BODY_TOO_SMALL`), or duplicates. Click **Show all** to see every finding.

## 3. Check each body

The **Bodies** table has one row per body (B001, B002...):

| Column | Meaning |
|---|---|
| **Body** | Label, part number once confirmed, and the name from the file when it had one |
| **Proposed role** | DroneCAD's guess with a confidence % and the reason. Roles: Skin / shell, Rib / plate, Core / solid panel, Spar / tube, Rod / pin / hardware, Block / former / bulkhead, Complex (motor / electronics-like), Unknown |
| **Role** | Your choice. "override" appears when you changed it |
| **Material** | From the rule set; empty uses the default material below |
| **Process** | Process family tag (foam moulded, injection moulded, composite, purchased, plate cut, 3D printed, machined...). A **suggested:** button appears when DroneCAD proposes one, for example a CNC process for a plate or fitting |
| **Technique** | Pick a manufacturing technique for this body; it sets the process family and is saved with your name |
| **Incl.** | Untick to leave the body out of parts and mass (duplicates start unticked) |
| **Volume, Size** | Volume in cm3 and box size in mm |
| **Status** | OK, REPAIRED (normals flipped, no shape change), OPEN_SURFACE (not closed: no mass), INVALID |
| **Mirror** | The mirrored partner body, if any |
| **Mass [g]** | Estimated mass (~ means an estimate from the selected material) |
| **info / notes** | Click to see faces, area, centroid, repairs, issues and free edges with their positions |

Use the search box and the **All roles** / **All statuses** filters to find bodies. For an **INVALID** body you can tick **accept volume** if you know the volume is right.

## 4. Apply roles and materials in bulk

1. Tick bodies (or use the box in the header to tick all shown).
2. In **Bulk:**, choose a role, material and/or process (leave "(keep ...)" to leave it unchanged).
3. Click **Apply to selected (n)** or **Apply to all shown (n)**.

**Default material for bodies without one** fills every body with no material of its own. That default is a placeholder: after confirming, assign the real material per body in the **Material per body** table below the findings (see [Materials library](/guide/materials-library)).

## 5. Preview in 3D

Click **Preview the bodies in 3D**. The viewer shows the bodies as read (B001, B002...) with a yellow banner "Preview before confirmation". Use the part tree to hide, isolate or make bodies transparent (see [3D viewer](/guide/viewer)). Check the nose direction and that mirrored pairs look right, then click **Back to the assembly page**.

## 6. Confirm

1. Tick **Move to aircraft axes (X aft, Y starboard, Z up) using the proposed axes above** if the proposal is right.
2. Type **Your name**.
3. Click **Confirm roles and build parts** (later: **Re-confirm and rebuild parts**).

Each included body becomes a part numbered `ASM-nnn-Bxxx`. Open surfaces and unaccepted invalid bodies stay listed but are excluded from mass. A green box then links to the viewer and the mass roll-up.

From the project page you can now open **Production plan**, **Work instructions**, **Moulding**, **Quality plan** and **CNC** for the whole assembly.

> **Note:** Design generation builds one wing, tail or fuselage section at a time. To generate a printed or moulded wing from this aircraft, export that wing as its own STEP file and upload it separately.

## What to check

- Nose direction and mirror plane in the 3D preview.
- No important body left as OPEN_SURFACE (it would have no mass).
- Every included body has a material, so the total mass is not a lower bound.
- Overlap findings: real interference in your CAD, or just touching parts?

## If something goes wrong

| Problem | Fix |
|---|---|
| "Reading ... body by body" takes minutes | A 90-body file takes about 1 to 2 minutes the first time. The **Computing** banner shows the stage ("Analysing bodies", "Meshing bodies", "Interference ...") with the real body or pair count and the elapsed time; the page updates by itself. |
| Many OPEN_SURFACE bodies | Your CAD exported surfaces. Knit them into solids in CAD and export again (see [Prepare your CAD file](/guide/prepare-cad)). |
| "ingest_classification.yaml is missing" | The rule set has no ingest rule file; built-in defaults were used. Tell your rule administrator. |
| Total mass says "lower bound" | Some included bodies have no material or an untrusted volume. Set a material or the default material. |
| A technique choice says "Enter your name below" | Type your name in the Confirm box; the technique is saved with it. |
| `TOO_MANY_PARTS` in a plan | The plan handles a limited number of parts. Plan sub-assemblies as separate uploads. |
