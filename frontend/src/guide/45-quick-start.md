# Quick start (Simple mode)

You will: go from a CAD file to a downloaded production pack in four clicks, using Simple mode, the default view. Production people can stay here. Everything else in this guide (every tab, every page) is still there in Advanced mode.

> **Warning:** Rule-checked only. DroneCAD checks parts against your company rule set. It is **not a structural analysis** and **not an airworthiness certification**. Rule values are **PLACEHOLDER** until your engineers release real ones. This note stays on every Simple screen.

## The four clicks

1. **Drop.** Drop your STEP, IGES, STL or OBJ file on the big box (or press Enter on it to choose a file). The project is created for you, named after the file. Under **Options** you can set the part type or add the file to an existing project before you drop it.
2. **Looks right.** DroneCAD shows the part and says in plain words what it found: the part type, the size, the units (for example "the file is in metres, so every number is multiplied by 1000") and the orientation. If it is correct, press **Looks right**. If not, press **Change...** and fix the part type, the unit scale or the material first. Nothing is used until you press the button; your original file is never changed.
3. **Make.** The way to make the part is already chosen for your monthly volume. **Why this?** shows the reasons with their rule ids, **Change technique** lets you pick another. Press **Make production files**.
4. **Download.** The result screen opens. Press **Download production pack** for one zip with the parts, parts list, work instructions, quality plan, check report and release record.

![The Simple home screen: one big drop box, your projects below.](/guide/qs-home.png)

![Does this look right: preview, what was found in plain words, and one Looks right button.](/guide/qs-confirm.png)

![Make the production files: the recommended technique is already selected.](/guide/qs-make.png)

## Reading the result

![The result screen: status, things to look at, parts and materials, the production pack and the release line.](/guide/qs-result.png)

- **Status:** *Ready*, *Needs attention* (at least one check failed) or *Can't be made* (generation failed; the message says why and has a fix button).
- **1 Check:** the most important issues in plain words. The small text under each one is the check and the rule id it came from. **Open details** takes you to the matching tab of the full design page.
- **2 Build:** the parts with their material and mass, plus direct buttons for the work instructions and the production plan.
- **3 Export:** the production pack. It is prepared while you read, so the download is usually instant. If you click early it downloads the moment it is ready.
- **Release:** one line with the real release state, for example "Needs a second person to approve". The author may not approve their own design, and placeholder rule values block the release, exactly as in Advanced mode. **Open the release panel** shows the full sign-off panel.
- **More** opens the full design page with every tab.

## Whole assemblies

For a file with many bodies you get a list with a tick box for each body (untick the ones you do not want), the material suggestion as a preview, and one **Use suggested materials** button. Then **Looks right**. You get the parts, masses, production plan and work instructions.

## When something goes wrong

Every message starts with a plain sentence, then the error CODE (for example `NOT_STEP`), the detail and **How to fix it**, with a button such as **Choose another file**. The code is what to search for in the [troubleshooting](/guide/troubleshooting) section.

## Advanced mode

The **Advanced** switch in the header shows every page and tab exactly as before. Your choice is remembered in this browser. Add `?advanced=1` or `?simple=1` to the address to force a mode. The [tutorial](/guide/tutorial) covers Advanced mode in depth. Library (Materials, Techniques, Sourcing, Rules) and **Advanced tools** (Bay, Fit-check, Checks, Changes, Audit, Trash, Users, Demo project) are in the Simple header menus.
