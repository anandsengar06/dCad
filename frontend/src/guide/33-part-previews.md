# Part previews

You will: see a small 3D picture of every part next to its row, so you can tell which part you have selected, and open a larger or interactive view of any part with a hover or a click.

## Where the pictures are

A small square picture appears at the start of each part or body row in:

- **Assembly page**: the *Material per body* table and the *Bodies* table.
- **Viewer**: the part tree on the left (28 px pictures).
- **Design page**: the *Parts* tab, the *BOM* tab and the part lists of the *Work instructions* tab.

The picture is drawn in your browser from the same 3D file the viewer shows, in the same colours as the viewer (one colour per part class), in a 3/4 view, centred and scaled to fit the square. Nothing is uploaded and nothing is stored on the server. Pictures appear a moment after the table does, first for the rows you can see, and the table stays usable while they are drawn.

A part that is **selected** (a ticked row in a table, the selected row in the viewer tree) has a **gold outline** on its picture.

A dashed grey box instead of a picture means there is no picture for that row, and its tooltip and screen-reader text say why: the 3D file has no mesh with that part number (an excluded body, a purchased item that is not modelled, a part not in the model yet), the model is not available yet, or this browser has no WebGL. A placeholder is never a made-up picture.

## Hover: a larger picture

Rest the mouse pointer on a picture for a quarter of a second. A card opens next to it with a larger render (320 px), the part number, name, class or role, size in mm and mass when known. It moves out of the way so it stays on screen and closes when the pointer leaves; for the bodies of an assembly it also has the **Skip this part** and **Delete this part** buttons, so you can move the pointer onto it. On a touch screen there is no hover card; tap the picture instead.

## Click, Enter or Space: an interactive view

Click the picture (or focus it with Tab and press Enter or Space) to open a window with the part alone:

- **Drag** to rotate, **scroll or pinch** to zoom, **right-drag or two fingers** to pan.
- **Isometric, Front, Side, Top** set a standard view. **Reset view** goes back to the isometric view.
- **Show in context** draws the whole assembly faintly with this part in gold.
- The size in mm is along the model axes (X aft, Y starboard, Z up) and the dark or light theme follows the rest of the app.

**Esc**, the **Close** button, or a click outside the window closes it, and the keyboard focus returns to the picture you opened. While the window is open the rest of the page cannot be reached with Tab. Only one interactive 3D view exists at a time.

## Skip or delete unwanted parts

An imported assembly often holds bodies you do not want: stray surfaces, fasteners, construction bodies, duplicates. You can deal with them right where you see their pictures: in the *Material per body* table, in the *Bodies* table, in the viewer tree, in the hover card and in the interactive window.

- **Skip** keeps the body in the file and in the list but leaves it out of the model: it is not a part, and it is not in the mass, the production plans, the BOM or the material counts. Tick **Skip** on its row (or press **Skip this part** in the hover card or the window). The row is dimmed with a *skipped* chip and its picture is grey. Untick it (or press **Include this part**) to bring it back. Skip is the same switch as the *include* tick of the confirmation, so the finding *assembly.excluded* lists the skipped bodies.
- **Delete** removes the body from the assembly: it disappears from the tables, the counts, the pictures and the viewer. It is a *soft* delete: your uploaded file and the stored 3D data are never changed, and you can restore the body any time. Press **Delete this part** (hover card or window) or tick rows and press **Delete selected (n)**. A window shows what will happen and the **total mass and body count before and after**; nothing is deleted until you press **Delete**. You can give a reason, which is kept in the audit trail.
- **Several at once**: tick rows, then **Skip selected (n)**, **Include selected (n)** or **Delete selected (n)**. **Show skipped**, **Hide skipped** and **Only skipped** filter the table.
- **Undo**: after each action a message appears at the bottom (for example *Deleted 3 bodies - Undo*). Press **Undo** within a few seconds to reverse it.
- **Deleted bodies (n)** under the *Bodies* table lists what you deleted, by whom, when and why. **Restore** puts a body back exactly as it was (skipped stays skipped); **Restore all** restores every one.
- **In the viewer** skipped bodies are not drawn and not listed until you tick **Show skipped**; then they appear grey and dimmed, with an **include** button.

DroneCAD refuses (with a code and what to do) in these cases, and nothing changes:

- **BODY_DELETE_BLOCKED_DEPENDENTS**: a design version was already built from this file. If any of them is in review, approved, released or retired it is never changed: create a new version of the design instead. If they are only drafts you can continue after ticking that you understand they must be regenerated.
- **ASSEMBLY_WOULD_BE_EMPTY**: you cannot skip or delete the last included body.

You need the same permission as for confirming the bodies. Every skip, delete and restore is written to the audit trail with your name, the bodies, the counts and the mass before and after. On touch screens there is no hover card: open the picture and use the buttons in the window.

## Limits and notes

- Before the roles of an assembly are confirmed, the pictures come from the body preview (bodies named B001, B002, ...); after confirmation they come from the confirmed model and use the part numbers.
- Up to 300 rows are drawn in the background; in longer tables the rest are drawn when you scroll to them.
- The pictures use a single drawing surface for the whole app, so even a table of hundreds of parts does not exhaust the browser's limit on 3D contexts.
- Without WebGL (some remote desktops, locked-down browsers) the pictures are replaced by placeholders and everything else keeps working.
- The picture shows the geometry in the 3D file. It does not change any design, material, mass or approval.
