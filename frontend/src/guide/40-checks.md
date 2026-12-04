# Linkage, hinge, mesh and snapshot checks

You will: check a servo linkage, a living hinge, an uploaded mesh and the rule snapshot of a design, from the **Checks** page in the top bar.

All numbers come from `remaining.yaml`, which is **placeholder** until engineers release real values. These are rule checks: **not structural analysis, not fatigue, not airworthiness.** Nothing on this page changes your geometry.

## Servo linkage

Enter the distance from the hinge line to the horn hole, how far in front of the hinge the servo shaft is, the servo arm length and the deflection. **Check linkage** shows the rod length, the servo angle needed, the pushrod angle at the arm and at the horn and the deflection you can really reach. A table compares the standard arm lengths. Codes such as `PUSHROD_ANGLE_EXCEEDED` or `SERVO_ROTATION_EXCEEDED` tell you what to change (longer horn, shorter or longer arm, servo further back). In a generated control surface the same check appears as advisory findings.

## Living hinge

Pick a material, web thickness, flex length and deflection. **Check hinge** gives the surface strain against the allowed strain for that material and the deflection the web tolerates. Print the control surface flat, with the layer lines along the hinge. **Coupon STEP / STL** downloads a bend-test coupon so you can replace the placeholder allowable strain with a measured one. A material without a rule is refused with `LIVING_HINGE_MATERIAL_NOT_RULED`.

## Mesh sliver guard

When you upload an STL or OBJ wing, DroneCAD checks it for degenerate (zero-area) triangles, sliver triangles and near-zero thickness, and lists the findings with a location (distance along the long axis and triangle numbers). Open the upload number on the Checks page to see the report or a **repair preview**. The preview only shows what a repair would remove; it never changes your file. Repair the mesh in your mesh tool and upload it again.

## Snapshot parity

Each design records the rule set it was made with. Snapshot parity checks that this snapshot still exists, still matches its recorded hash, and shows what differs from the active rule set. A difference is a warning, not an error: regenerate the design with **New version** when the changes matter.

## Fuselage quick-release and components

Printed fuselage designs can carry components (for example a battery pocket with a hatch) and a tool-free quick-release pin at each section joint (rule RMN-FQR-001). The pin goes through the solid joint bulkheads; if the bulkhead is too thin for the rule's edge distance the design is refused with `QR_BULKHEAD_TOO_THIN` instead of being thickened silently.
