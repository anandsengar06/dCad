# Quick starts by role

You will: find the handful of steps your job needs, with links to the detailed pages.

## Designer

1. Export each wing, tail or fuselage section from CAD as its own STEP file ([Prepare your CAD file](/guide/prepare-cad)).
2. **Projects**, upload it with **Upload & start** ([Upload and confirm](/guide/upload-and-confirm)).
3. Check units, axes, part class and the planform; type your name; **Confirm and build model**.
4. **New design**: set **Aircraft per month**, select the technique card you want, set the options, **Generate design** ([Techniques](/guide/techniques)).
5. **Validation**: clear every FAIL or note why it stays ([Generate and validate](/guide/generate-and-validate)).
6. **Components** and **Control surfaces**: install servos, ESC, strobe; add ailerons ([Components](/guide/components), [Control surfaces](/guide/control-surfaces)).
7. **Balance**: enter the battery and payload, save, get the CG green ([Balance](/guide/balance)).
8. Optionally create **Variants** for other build methods ([Variants](/guide/variants)).
9. **Release** it in the Release panel, waiving with a reason what your company accepts ([Release sign-off](/guide/release)).

## Production engineer

1. Open the design (or, for a whole aircraft, the confirmed assembly upload: project page buttons).
2. **Production**: set the volume, check each part's process, tooling, takt and headcount; **Save these assumptions** ([Production plan](/guide/production-plan)).
3. **Moulding**: check pull, draft, undercuts, gates, press; **Accept these choices**; download the tooling export ([Moulding](/guide/moulding)).
4. **Work instructions**: check the stations against takt, set joint methods, **Accept work instructions**; download fixtures ([Work instructions](/guide/work-instructions)).
5. Compare variants side by side for cost and tooling ([Variants](/guide/variants)).
6. Report rule values that do not match your plant to the rule administrator with the rule id ([Rules](/guide/rules)).

## Machinist / CNC

1. Make sure plate and fitting bodies are tagged **Machined** or a CNC technique on the Assembly page ([Assembly import](/guide/assembly-import)).
2. Project page, **CNC** ([CNC](/guide/cnc)).
3. Check each part card: class, setups, inside radii, holes and threads; open **Details**, choose stock, machine and finish, **Accept**.
4. **Nesting**: choose production sheet or kit layout; download the DXF sheets.
5. Download **Export cnc/ (ZIP)** and the **Machining brief** per part; program in your CAM system (DroneCAD makes no G-code).
6. Check **Machine hours by scenario** against your machines.

## Quality

1. Open the design, **Quality** tab ([Quality plan](/guide/quality-plan)).
2. Set the volume; read the findings (no tolerance, no gauge, secondary operation).
3. Review **Key characteristics**; reclassify where needed.
4. Check **Tolerance stack-ups** (worst case and RSS against limits).
5. Check sampling, class plans, incoming and tooling checks.
6. Download the inspection plan, control plan and **FAI form (print)**.
7. Tick **plan accepted for production**, **Save choices**.
8. Check the audit chain from time to time (**Audit** in the top bar, **Verify now**).

## Reviewer / Approver

1. Open the design from its project (the designer tells you which version); there is no separate approvals page ([Release sign-off](/guide/release)).
2. On the design page read **Checks before release**.
3. Check the Parts, Validation, Balance and plan tabs; download the package if you want to look at files.
4. Reviewer: **Review: approve** with what you checked, or **Reject** with what must change.
5. Approver: **Waive...** each blocker you accept, with a real reason (it is printed on the release record).
6. Approver: **Approve release**, then **Release**.
7. Download the released package and the release record.

## Administrator

1. Server: create the first account (it becomes the administrator) ([Install and open](/guide/install-and-open)).
2. **Users**: add people with the lowest role that fits their job ([Users and audit](/guide/users-and-audit)).
3. Desktop: the owner releases designs alone; add other people only if your company wants them to sign in under their own names.
4. Reset passwords and unlock accounts when asked.
5. Back up the data folder or server database.
6. Plan the replacement of PLACEHOLDER rule files with your engineers ([Rules](/guide/rules)).
7. Check the audit trail is intact.
