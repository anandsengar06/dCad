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

## 7. Make the whole airframe in one go

After confirming, the Simple workspace shows **How each part is made**: one row per included body with the proposed process and **Why?** (the reason and the rule id, for example `TEC-EPP-001` or `DFM-ASM-001`). DroneCAD proposes:

- **Made in-house** for ribs and plates (role Rib / plate), even small ones and even when no technique is in its volume window (rule `TEC-MAKE-001`): a plate technique from the catalogue, made as drawn. A small flat body (a small rib or plate) is proposed as Rib / plate, not as hardware (rule `ING-CLS-SPLATE`); change the role on the confirm page if it really is a bought part, or pick **Bought** in its row.
- **Bought (parts list only)** for hardware (rods, pins, tubes, nuts, washers), other small parts (within the hardware size rule `DFM-ASM-001`) and spar tubes.
- A technique from the catalogue for every other body (best verdict for its part class and your volume, preferring one that uses the body's material).
- **Built by DroneCAD** when that technique has a generator for the body (for example an EPP wing or fuselage): the section is generated exactly as a single design would be. Otherwise **As drawn**: the body is made as modelled, never changed, and checked against the technique's processes.
- **Control surfaces drawn as their own bodies** (an aileron or elevator next to its wing or tail) are made **with** that wing or tail in the same Make, so you do not need a second pass. The row says "Control surface of B001: made with it in the same Make". This happens when both are **Built by DroneCAD** with the same technique, the smaller body touches the larger one, is shorter and narrower than it (rule `ING-CLS-CSB`, placeholder ratios) and the two share the hinge face. The hinge line is the front edge of the control surface as you drew it; the hinge gap, hinge pins and horn come from the joint rules. In the result the control surface keeps its own line ("made with B001") listing its parts (`...-CS01`, `...-CS01-HRN` ...). If the two bodies do not share a face (for example you modelled a gap), it is made on its own and a WARN `asm.control_surface` says why.

Change any row with its drop-down (the list is paged, 20 bodies per page), then press **Make production pack** once. The page shows the progress, for example "Computing: Making the parts - step 3 of 23 - elapsed 12 s". When it is done, every body is listed as **Ready**, **Needs attention**, **Failed**, **Bought** or **Skipped**; click a count to show only those. A failed body shows its code, the message and **What to do**; the other bodies are still made, and the pack says which parts failed. **Download production pack** gives one zip with every part, the parts list and the work instructions (see [The export package](/guide/export-package)). Each Make is a new version of the design; release works as for any design.

> **Note:** Rule-checked only: not a structural analysis and not an airworthiness certification. You can still export one wing as its own STEP file and make it as a single design when you need its other options (components, quick-release).

## A new revision of the same airframe

Upload the new file into the **same project**. DroneCAD compares it with the latest confirmed upload of the same kind (an assembly with an assembly, a part with a part) and shows **You have made this before** in place of the body list, for example "21 parts same as rev 3 — answers carried over · 2 changed · 1 new · 1 removed".

- A body is **Same** when its name and its shape (volume, surface area, size and position) match a body of the earlier revision within the tolerances of rule `CHG-REM-001`. Its earlier answers (part type, material, skip or delete, and the process and build in the make plan) are carried over and marked **same as rev N**.
- A body is **Changed** when its name matches but its shape does not. The row lists what changed (for example "volume 1.2 → 2 cm³ (+67 %)") and asks again. Press **Keep as rev N** to reuse the earlier answer anyway, or set it yourself.
- A body is **New** when no earlier body has its name. When a new body has the same shape as a removed one, the row says "was it renamed?". Answer it like any other body.
- **Removed** lists the bodies of the earlier revision that are not in the new file.
- Units and orientation carry over only when the new file agrees: the same units and an overall size that fits, the same detected orientation. Otherwise the units are asked again and every body is checked again.

Use the filters (**To answer**, **Same**, **Changed**, **New**, **Removed**) to look at one group. Answer the highlighted rows, then press **Confirm all carried over** once. Nothing is used before that press; your name, the earlier revision and every carried answer are written to the audit log. **Compare with** picks another earlier upload of the project; **Check every body myself instead** shows the normal body list. In **How each part is made**, carried rows show **same as rev N** and the reason names the revision.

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
| `MAKE_PLAN_STALE` on Make | Bodies, materials or skips changed since the plan was shown. The plan reloads; check it and press Make again. |
| `MAKE_CANNOT_GENERATE` | That process has no generator for this body. Choose **As drawn** or another process. |
| A body is **Failed** (for example `SPAR_DOES_NOT_FIT`) | Read **What to do** on its row. Choose **As drawn** or another process for it (**Make it another way**), or fix the body in CAD, then Make again. |
| `REVISION_MATCH_STALE` | The new upload or the earlier one changed since the comparison was shown. The page reloads the comparison; check it and press **Confirm all carried over** again. |
| `REVISION_ANSWERS_MISSING` | Some changed or new bodies have no answer yet. Answer the highlighted rows (filter **To answer**). |
| `REVISION_UNITS_UNCONFIRMED` | The units of the new file do not agree with the earlier revision. Check the size and confirm the units. |
| `REMEMBER_RULES_MISSING` | The rule set has no `revision_match` rule (`CHG-REM-001`). Tell your rule administrator; confirm the bodies yourself meanwhile. |
