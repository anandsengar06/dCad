# Prepare your CAD file

You will: export a file DroneCAD can read, with the right units and one closed solid per part, so the upload goes through first time.

## Which files DroneCAD reads

| File | Use it for | Notes |
|---|---|---|
| STEP (`.step`, `.stp`) | **Best choice** for everything | Exact geometry (B-rep). AP203, AP214 or AP242. |
| IGES (`.iges`, `.igs`) | When STEP is not available | Exact geometry, but surfaces often arrive open; prefer STEP. |
| STL, OBJ | Scans and mesh models | **Best-effort only**: no exact geometry, volume may not be trusted, flagged "mesh-derived". |
| DXF, SVG | 2D sketches, for example a control-surface outline | Stored as a reference; read by the Control surfaces tab. |
| PNG, JPG, WEBP, PDF | Sketches and images | Stored as reference only; not read automatically. |

## Native CAD files must be exported to STEP

DroneCAD cannot open native files such as `.sldprt`, `.sldasm`, `.ipt`, `.iam`, `.CATPart`, `.f3d`, `.prt`, `.3dm`, `.x_t` or `.sat`. If you choose one, the upload panel shows how to export it and the **Upload & start** button stays disabled.

### Export from SolidWorks

1. Open the part (`.sldprt`).
2. **File > Save As**.
3. In **Save as type**, choose **STEP AP214** (listed as `STEP AP214 (*.step;*.stp)`).
4. Click **Options...** and make sure solid geometry is exported (not only curves). Keep the default units; STEP stores them in the file.
5. Click **Save** and upload the `.step` file.

For an assembly (`.sldasm`), do the same from the assembly. For **design generation**, export **each lifting surface or fuselage section as its own STEP file** (open the part on its own and save it). A whole-aircraft STEP is fine for the [assembly import](/guide/assembly-import) (roles, mass, production, moulding, CNC, quality), but not for generating a printed or moulded wing.

### Export from other CAD programs

| Program | Menu |
|---|---|
| Autodesk Inventor | **File > Save As > Save Copy As**, type **STEP** |
| CATIA | **File > Save As**, type **stp** |
| Fusion 360 | **File > Export**, type **STEP** |
| Siemens NX, PTC Creo | **File > Export > STEP** |
| Rhino | **File > Save As**, type **STEP** |
| Parasolid / ACIS files | Open them in the CAD program that made them and save as STEP |

## Units

- STEP and IGES carry their units; DroneCAD converts them to millimetres.
- STL and OBJ have no units. DroneCAD looks at the size: if the largest dimension is under 5 it assumes **metres** and proposes a scale of 1000; between 5 and 25 it asks you to confirm (could be inches or cm). You must tick **I confirm the unit scale above is correct** before you can continue.
- Every value in DroneCAD is in **millimetres, grams and degrees**.

## Orientation

You do not have to model in aircraft axes. DroneCAD proposes a move to its **aircraft axes: X aft, Y starboard (right wing), Z up**, with the root leading edge of a wing at the origin, and asks you to confirm. Modelling the right (starboard) wing panel is normal: DroneCAD mirrors it for the left side where needed.

## One part per file, or a whole assembly

| What you upload | What happens |
|---|---|
| One closed solid (a wing panel, a tail, a fuselage section) | Single-part flow: **Confirm detected geometry**, then **New design** to generate a manufacturing design. |
| A STEP or IGES with **two or more** solids or surface bodies | Assembly flow: every body is read on its own on the **Assembly** page; you confirm roles, materials and process. Production, moulding, CNC, work instructions and quality plans work on it, and **Make production pack** makes the whole airframe in one pack (sections with a generator are built, other bodies, ribs and plates included, made as drawn, hardware bought). A single-section design (**New design**) is refused with `ASSEMBLY_NOT_SUPPORTED`. |

## Open surfaces: what they are and how to fix them

A part must **enclose a volume** to have a mass and to be cut into printable segments. An **open surface model** has a gap: a missing face, or edges that do not meet. DroneCAD tries to sew faces together; if gaps remain, a single-part upload fails with `OPEN_SHELL` ("... free edge(s) remain, so it does not enclose a volume"). In an assembly the body is listed as **OPEN_SURFACE** and left out of the mass.

To fix it in your CAD program:

1. Look for a missing face: wing tips and root faces are the usual suspects. Add a planar cap (in SolidWorks: **Insert > Surface > Planar** or **Filled Surface**).
2. **Knit** the surfaces into one closed body (SolidWorks: **Insert > Surface > Knit**, tick **Try to form solid**).
3. Check the result is a **solid** body (it appears under **Solid Bodies** in the feature tree), then export STEP again.

> **Tip:** Upload `samples/cad/bad_open_shell.step` (a wing with one face removed) once to see what the error looks like.

## What to check before uploading

- The file is STEP (or IGES), exported from the original program.
- It contains a solid, not only surfaces or sketches.
- One lifting surface or fuselage section per file if you want to generate a design.
- The model is the real size (not scaled), and in millimetres if you can choose.

## If something goes wrong

| You see | Do this |
|---|---|
| A yellow box with export steps, upload disabled | You picked a native file. Export STEP as above. |
| `NOT_STEP` | The file is not real STEP (wrong extension or a cut-off download). Export again. |
| `PARSE_FAILED` | The file is damaged or uses unusual entities. Export again as STEP AP214 or AP242. |
| `NO_SOLID` | Only curves or points. Export the bodies as solids; for an airfoil use DXF. |
| `OPEN_SHELL` | Close the gaps as above. |
| `EMPTY_FILE` | The export contained nothing. Check what was selected for export. |

More in [Troubleshooting](/guide/troubleshooting).
