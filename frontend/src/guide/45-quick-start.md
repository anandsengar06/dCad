# Quick start (Simple mode)

You will: go from a CAD file to a downloaded production pack in three clicks, using Simple mode, the default view. Production people can stay here. Everything else in this guide (every tab, every page) is still there in Advanced mode.

> **Warning:** Rule-checked only. DroneCAD checks parts against your company rule set. It is **not a structural analysis** and **not an airworthiness certification**. Rule values are **PLACEHOLDER** until your engineers release real ones. This note stays in the status bar of the workspace and on every Simple screen.

## The three clicks

1. **Drop.** Drop your STEP, IGES, STL or OBJ file on the big box (or press Enter on it to choose a file). The project is created for you, named after the file. Under **Options** you can set the part type or add the file to an existing project before you drop it.
2. **Looks right, make it.** The workspace opens. Your part is in the 3D view in the middle (drag to turn it, scroll to zoom), and listed with a picture on the left. On the right DroneCAD says in plain words what it found: the part type, the size, the units (for example "in metres (x 1000 to mm)") and the orientation. Under the button, one line says how it will be made, for example "EPP moulded for 1,000/month", with **Why?** and **Change**. If it is all correct, press **Looks right, make it**. It records you as the person who confirmed, builds the model and starts the production files, in one go. If something is wrong, press **Change...** first and fix the part type, the unit scale or the material. If you change the unit scale, DroneCAD asks once more in one line ("You changed the scale to millimetres (x 1). Is that right?") before it starts. Nothing is used before you press the button; your original file is never changed.
3. **Download.** The 3D view stays where it is while the files are made. When they are ready the right side shows the result and **Download production pack**: one zip with the parts, parts list, work instructions, quality plan, check report and release record. The pack is prepared while you read, so the download is usually instant. If you click early it downloads the moment it is ready.

![The workspace after you drop a file: the part in 3D, its picture on the left, one button on the right.](/guide/qs-confirm.png)

![While the files are made, the 3D view stays and the right side shows the progress.](/guide/qs-making.png)

## The workspace

![The result: status, the download button, the issues in plain words, and the parts with a red, amber or green marker.](/guide/qs-result.png)

- **Left: parts.** Every part has a picture, a name, what it is made of, and its mass. Click a row to highlight the part in gold in the 3D view. The eye hides a part on screen only; nothing is changed. A red **Fix**, amber **Review** or green **OK** marker shows how the checks went for that part, and the 3D view is tinted the same way (the colour key is on the 3D view).
- **Middle: the 3D view.** Same viewer as in Advanced mode. The buttons on top turn the view (3D, Front, Top, Side) and switch shaded or edges. **Tools** adds explode, move a part along an axis, and turning the view. The model is never changed by any of these.
- **Right: the next step.** It changes with the state: confirm, then making, then download. Under it come the issues.
- **Bottom: status bar.** How many parts, the total mass, the rule set (with PLACEHOLDER if the values are not released) and the warning that this is not a structural analysis or an airworthiness certification.

## Reading the issues

Problems are grouped per part and per kind, in one plain sentence with the fix, for example "Lower foam shell is too thin: 2.48 mm, needs at least 6 mm. How to fix it: Thicken to at least 6 mm or use smaller beads." When two checks say the same thing about the same part (for example two wall-thickness rules) they are shown as one line, and the small text under it lists **both rule ids** and says how many checks were merged. Click an issue to see the part in 3D; when the check measured a spot, a red dot marks it and the small text gives its position in millimetres. **Details** opens the matching tab of the full design page. **Status:** *Ready*, *Needs attention* (at least one check failed) or *Can't be made* (generation failed; the message says why and has a fix button).

- **Release:** one line with the real release state, for example "Needs a second person to approve". The author may not approve their own design, and placeholder rule values block the release, exactly as in Advanced mode. **Open the release panel** shows the full sign-off panel.
- **More** has Print plan, work instructions, the production plan, the full 3D viewer and the full design page with every tab.

## Whole assemblies

For a file with many bodies you first get a list with a tick box for each body (untick the ones you do not want), the material suggestion as a preview, and one **Use suggested materials** button. Then **Looks right**. The workspace then shows every part with its picture; **skip** on a row leaves a body out of the mass and plans (you can include it again), and the right side has the production plan and work instructions.

## When something goes wrong

Every message starts with a plain sentence, then the error CODE (for example `NOT_STEP`), the detail and **How to fix it**, with a button such as **Choose another file**. The code is what to search for in the [troubleshooting](/guide/troubleshooting) section.

## Advanced mode

The **Advanced** switch in the header shows every page and tab exactly as before. Your choice is remembered in this browser. Add `?advanced=1` or `?simple=1` to the address to force a mode. The [tutorial](/guide/tutorial) covers Advanced mode in depth. Library (Materials, Techniques, Sourcing, Rules) and **Advanced tools** (Bay, Fit-check, Checks, Changes, Audit, Trash, Users, Demo project) are in the Simple header menus.
