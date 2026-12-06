# Start here

You will: learn what DroneCAD does and does not do, what "rules" and "placeholder" mean, and the path every part takes from your CAD file to a released manufacturing package.

> **Tip:** New to DroneCAD? Follow the step-by-step [Tutorial, part 1](/guide/tutorial) and [part 2](/guide/tutorial-part-2), and watch the short [trailer on the guide home page](/guide#trailer). Both use real screens of the app and the demo project.

## Simple mode and Advanced mode

DroneCAD opens in **Simple mode**: drop a file, press Looks right, press Make, download the production pack (see the [quick start](/guide/quick-start)). The **Advanced** switch in the header shows every page and tab described in the rest of this guide. Nothing is removed in Simple mode; the checks, the rules and the release sign-off are the same in both.

## What DroneCAD does

DroneCAD takes rough CAD of a drone part (a wing, a tail, a fuselage section, or a whole multi-body assembly) and turns it into manufacturing data that has been checked against your company's rules:

- named and numbered parts with material, process and mass,
- a rule check report (PASS, WARN, FAIL) with the rule that was used and a suggested fix,
- balance (centre of gravity) against the allowed range,
- production, moulding, CNC, assembly and quality plans for your monthly volume,
- a download package (STEP, STL, 3MF, DXF, BOM, documents) and a release record with named sign-offs.

## What DroneCAD does not do

> **Warning:** DroneCAD checks designs against the configured rule set only. It is **not a structural analysis** (no FEA, no CFD, no stiffness or flutter check) and it is **not an airworthiness certification** or a permit to fly. A PASS means "meets the rule", not "is strong enough". The grey line under the menu bar says this on every page.

It also does not:

- slice parts or send them to a printer (open the 3MF files in Bambu Studio or OrcaSlicer),
- write CNC programs or G-code for machined parts (use your CAM system),
- design moulds, cooling or runners (it checks the part for moulding and lists the tooling),
- give real quotes: every cost is an estimate from rule values.

## Rules, rule sets and the placeholder badge

Every number DroneCAD uses (wall thickness, materials, printers, torque, cure times, draft angles, CG limits, labour rates...) comes from **rule files**. Each rule has an id such as `PRC-PRINT-001` and a version. Every check you see names the rule it used, so you can always ask "which rule says so?".

- The set of all rule files in use is the **rule set**. Its id (for example `rs-be43350640d4`) is shown in the **Rules** chip in the top bar.
- Every design records the rule set it was built with. If the rules change later, the design shows **rules changed since**.
- The rule files shipped with DroneCAD hold **example values**. They are marked **PLACEHOLDER**, and the Rules chip says **placeholder** in amber. Until your engineers replace them with released company values, treat every result as a demonstration, not as engineering data. A design built on placeholder rules cannot be released without a recorded waiver (see [Release sign-off](/guide/release)).

![The top bar: menu, theme switch, Rules chip and user menu. The line under it repeats that checks are rule checks only.](/guide/topbar.png)

## From CAD file to released package

| Stage | What you do | Where | Guide |
|---|---|---|---|
| 1. Upload | Drop a STEP, IGES, STL or OBJ file | Projects page, **Upload CAD, sketch or image** | [Upload and confirm](/guide/upload-and-confirm) |
| 2. Geometry confirm | Check units, axes, part type, detected sizes; type your name | **Confirm detected geometry** page (one part) or **Assembly** page (many bodies) | [Upload and confirm](/guide/upload-and-confirm), [Assembly import](/guide/assembly-import) |
| 3. Choose technique | Pick how it will be made at your monthly volume | **New design** page, **1. Manufacturing technique** | [Techniques](/guide/techniques) |
| 4. Generate | Press **Generate design** | **New design** page | [Generate and validate](/guide/generate-and-validate) |
| 5. Review checks | Read FAIL and WARN findings, fix or accept | Design page, **Validation** tab | [Generate and validate](/guide/generate-and-validate) |
| 6. Components and control surfaces | Install servos, ESC, strobe; add ailerons | **Components** and **Control surfaces** tabs | [Components](/guide/components), [Control surfaces](/guide/control-surfaces) |
| 7. Balance | Enter battery and payload, check CG in % MAC | **Balance** tab | [Balance](/guide/balance) |
| 8. Production plan | Compare processes, tooling, takt at your volume | **Production** tab | [Production plan](/guide/production-plan) |
| 9. Moulding and CNC | Check parting line, draft, gates; plan machined parts and plate nesting | **Moulding** and **CNC** tabs | [Moulding](/guide/moulding), [CNC](/guide/cnc) |
| 10. Work instructions | Stations, steps, torque, cure, fixtures | **Work instructions** tab | [Work instructions](/guide/work-instructions) |
| 11. Quality plan | Characteristics, stack-ups, sampling, FAI form | **Quality** tab | [Quality plan](/guide/quality-plan) |
| 12. Release | Submit, review, approve, release | **Release sign-off** panel on the design page | [Release sign-off](/guide/release) |

Each change that alters geometry (a component, a control surface) makes a **new design version** (v1, v2, v3...). Older versions stay for comparison. Nothing you upload is ever changed: DroneCAD keeps your original file and lists every repair it made to its own copy.

## Finding your way around

- **Projects** (the start page): upload panel, project cards, the featured design in 3D, the mission log of recent events, printers and the rule set.
- **Techniques**: compare every manufacturing technique for a volume and part type.
- **Approvals**: design versions waiting for review or release. A number shows how many need you.
- **Users** (administrators only): people and roles.
- **Audit**: the audit trail (every signed-in user can read it).
- **Guide**: this guide. Most design tabs also have a small **? Guide** link at the top right that opens the matching page here.
- On a phone (600 px wide or less) the links, theme switch, Rules chip and user menu fold into a **Menu** button at the top right.
- The **dark / light** switch changes the colour theme. The **user menu** (your initial, top right) also has the **Audit trail**, sign-out, password change and, on the desktop app, **Sign in as another person**.

## What to check

- The Rules chip: if it says **placeholder**, results are examples until your engineers release real rule files.
- Every result names a rule id. If a number looks wrong, the rule is where to look.

## If something goes wrong

- Look up the error code in [Troubleshooting](/guide/troubleshooting). Every error shows a code (such as `OPEN_SHELL`), a message and a hint.
- Search this guide with the box at the top: it searches every section.
