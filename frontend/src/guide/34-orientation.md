# Orientation of the model

You will: turn a model in the 3D viewers so it sits correctly (nose forward, up is up), and, when you are sure, save that turn as the model's orientation so that mass, balance, plans and designs all use it.

## Why it matters

CAD files come with any axes: the nose may point along X, Y or Z, and "up" may be Y or Z. DroneCAD works in the **aircraft frame**: X points aft (the nose is at the small X end), Y points to starboard (right), Z is up. A model turned the wrong way gives a centre of gravity, a mass distribution and a production plan for an aircraft that is lying on its side.

## Two levels, you choose

**1. View only** (every 3D viewer: assembly, single part, design). Open **Orientation** in the viewer toolbar. Nothing is stored on the server and no result changes; it is only how the model is drawn. The turn is remembered in this browser for that upload or design.

- **Presets**: pick which direction the nose points in the file (+X, -X, +Y, -Y, +Z, -Z) and which direction is up, then **Apply**. The two must be different axes.
- **Turn by 90 degrees** about X, Y or Z, both ways. The axes are the fixed aircraft axes, not the screen.
- **Fine rotate**: three sliders for any angle, only for looking at the model from any attitude.
- **Reset view** turns it back; **Reset fine** clears only the free angles.
- The panel shows the **current turn** in axes and angles, and an **axes legend**: where aircraft X (aft), Y (starboard) and Z (up) point in the world now.

The ground grid, the axis cube and the camera stay fixed in the world. The model, its CG and balance marks, the **Move part** arrows and the explode directions turn with the model: moving a part along "X" moves it along the aircraft X of the turned model.

**2. Save as the model's orientation.** When the turn is an exact multiple of 90 degrees (the fine sliders are at 0), **Use as model orientation** records it for the upload. A free angle cannot be saved; the button says why.

The confirmation tells you what changes: the model is built with the turn, so its parts, mass, centre of gravity, bay checks, 3D model and every plan and export, and designs you generate afterwards, start from it. It also shows who saved it and lists anything that depends on the upload. You enter your name (when sign-in is on, your login is recorded instead).

The Orientation line then reads for example **Orientation: custom (X+90, Z+180) - saved by Alice**. **Reset to as-imported** removes it. Your uploaded file is never changed; the turn is a recorded step applied when the model is built, the same way the proposed axis permutation is.

## The "DroneCAD suggests" preset

On the confirm page (single part) and in the assembly preview, DroneCAD proposes how to move the file to aircraft axes, for example "X = file +Y, Y = file +X, Z = file -Z". The Orientation panel offers it as a button, **DroneCAD suggests**, so you can look at it first. It is a preview: it is applied for real when you confirm with **Move to aircraft axes** ticked. Your saved orientation is applied after it (saved turn after the proposal).

## When results already exist

If designs or variant sets were already made from the upload, saving a different orientation is **refused** with `ORIENTATION_HAS_DEPENDENTS`, naming them. Their geometry, mass and balance would otherwise change without anyone noticing, and released or approved designs are never changed. Upload the file again (or make a new version), set the orientation on the new upload and generate the designs again. The view-only turn is always available.

## Good to know

- A wing's mean aerodynamic chord (MAC) is not shown for a turned model, because the planform was measured in the original axes. The CG point itself is shown.
- Only proper rotations are offered. A mirror would change the handedness of a part, so it is not allowed; if a part is mirrored, fix it in CAD.
- Saving needs the same permission as confirming geometry; viewing needs none. Every save, reset and refusal is in the audit log (**Audit**).
- A generated design cannot be re-oriented; its Orientation panel is view only.
