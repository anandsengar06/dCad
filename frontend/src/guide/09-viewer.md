# Use the 3D viewer

You will: look at a design or an upload in 3D, select parts, hide and isolate them, make them transparent, explode the assembly step by step, move parts, show the CG and MAC, and record an exploded-view video.

## Open the viewer

- From a design: **Open in 3D** (design page header), or **Show in 3D** next to a finding or a part.
- From an upload: **Open viewer** on the project page.
- Before confirming an assembly: **Preview the bodies in 3D** on the Assembly page.

![The design viewer: part tree on the left, toolbar and view controls above the model, part details on the right.](/guide/viewer.png)

## Mouse

| Action | Mouse |
|---|---|
| Rotate | Drag with the left button |
| Pan | Drag with the right button |
| Zoom | Scroll wheel (or the **+** and **−** buttons) |
| Select a part | Click it; click empty space to clear the selection |

The small axis gizmo at the bottom right shows X (red), Y (green) and Z (blue). Aircraft axes are X aft, Y starboard, Z up.

## The part tree (left)

Parts are listed by **item number**. Numbers follow the assembly structure: `1` is an assembly (for example Wing), `1.1` a group inside it (for example Structure), `1.1.2` a part (for example Wing segment 2). Group headings show the assembly and group names. Each row shows the part label and mass.

- **Search parts**: type part of a name, label, part number or item number.
- The selected row shows the whole part name (wrapped) with its buttons on a second line; other rows show a shortened name (hover for the full name).
- Per row: **hide / show**, **T** (cycle the part's transparency), **iso** (isolate: show only this part; click again to undo).
- Hidden parts, and parts outside the isolated one, cannot be clicked: a click in the 3D view only selects a part you can see.
- Above the list:
  - **Hide all**, **Show all**, **Invert** (swap hidden and shown), **Only selected** (hide everything except the selected part),
  - **X-ray all** with a slider for how transparent everything is,
  - **Selected opacity**: a slider for the selected part only.

## The toolbar (top)

- **iso**, **front**, **back**, **left**, **right**, **top**, **bottom**: standard views.
- **Shaded**, **Edges** (shaded with edges; called **Shaded + edges** in the upload viewer), **Wireframe**.
- **Perspective / Orthographic**: switch the camera. Orthographic is best for top and side views without distortion.
- **CG / MAC** (design viewer): shows the centre of gravity marker, the mean aerodynamic chord and the allowed CG band on the wing, with a read-out such as "CG 27.3% MAC · allowed 25–33%". In the upload viewer the **CG** button shows the part's CG.

## View controls (floating panel)

- **+**, **−**, **Reset**: zoom in, zoom out, reset the camera.
- **Move part**: select a part first, then click **Move part** and drag the arrows to move it (for a picture or a check; nothing in the design changes). **Undo moves** puts every part back.
- **Explode**: slide to pull the parts apart. **Animate** plays explode and collapse. **Record video** records that animation from the 3D view and downloads `exploded-view.webm` (works in Edge and Chrome).
- Explode direction: **CAD-style steps (auto-spaced)** (default), **Along assembly axis**, **Per-part mating axis**, **Radial**, **Along X**, **Along Y (span)**, **Along Z**.

With **CAD-style steps** and the slider above zero, a step list appears (for example "Pull the spar tube out along the span"):

- **Explode lines**: draw the lines each part travels along.
- **Step by step**: parts move one step after another as you slide.
- Per step: a distance slider and a percentage box, and **↑** / **↓** to change the order.
- **Save this explode** and **Restore saved**: keep your arrangement for this design. It is saved in this browser on this computer only, not in the design.

## Part details (right)

Above the part details, **Checks** shows the design's pass / review / fail counts (design + balance, the same numbers as the design page) and any balance (CG) WARN or FAIL with its rule id, or **balance not checked: CODE** when the balance check could not be run.

Click a part to see its type (3D printed or purchased), material and rule, process, mass, volume, print orientation and supports, the **Checks** for that part and its **Generated features** with the rule ids. In the upload viewer you can change the part's **Material** here (this updates the mass).

## What to check

- Parts are where you expect, with no visible clash (use X-ray or isolate).
- The CG marker sits inside the allowed band (CG / MAC).
- In a preview before confirmation: the nose points the right way.

## If something goes wrong

| Problem | Fix |
|---|---|
| The model area stays empty or grey | The graphics card is blocked or busy. Reload the page; update the graphics driver; try Edge or Chrome. |
| **Move part** is grey | Select a part first. |
| **Record video** says the browser cannot record | Use Microsoft Edge or Google Chrome. |
| **CG / MAC** shows an error | The balance could not be computed, for example `BALANCE_RULES_MISSING`. See [Balance](/guide/balance). |
| "This design is FAILED" | There is no model for a failed design. Go back and read the error. |

## Ground placement

If part of the model shows below the grid, use **Ground** in the view controls: **Move above ground** lifts it only if it dips below, **Snap to ground** rests its lowest point on the plane, and the box beside it sets a gap in mm. This changes the view only; your geometry is never moved.
