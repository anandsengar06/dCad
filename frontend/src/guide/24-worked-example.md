# Worked example: a wing from STEP to released package

You will: follow one complete run with the sample file `samples/cad/wing_rough.step` (a 600 mm half-span wing with a NACA 2412 section), using the real results DroneCAD gave on it, including the two errors met on the way and how they were fixed.

The inputs here (for example a battery at x = 60 mm) differ from the [tutorial](/guide/tutorial), which uses the demo project, so the numbers differ too; both are real runs.

The sample files are in the `samples/cad` folder of the DroneCAD source (ask your administrator for a copy if you use the desktop app). The numbers below come from the shipped PLACEHOLDER rules; your results change when your rules change.

## 1. Upload

1. **Projects**, **Upload CAD, sketch or image**: choose `wing_rough.step`.
2. **Project**: **+ New project**, name "Trainer wing". **Part type**: **wing**.
3. **Upload & start**. After a few seconds the confirmation page opens.

## 2. Confirm the geometry

DroneCAD found a **wing** (high confidence, because you chose wing as the part type):

| Parameter | Detected |
|---|---|
| Span (semi) | 600 mm |
| Root / tip chord | 219.6 / 139.7 mm |
| LE sweep | 8.0° |
| Dihedral | 3.0° |
| Tip twist | −1.9° |
| Mean aero chord | 182.6 mm |
| Root airfoil | NACA 2412 (good fit, t = 12 %) |

The planform drawing matches the wing; no repairs were needed; the unit scale is 1 (the file is in mm). Leave **Material** empty (the design calculates its own mass), type your name and click **Confirm and build model**.

## 3. Choose the technique and generate

1. On the project page click **New design**.
2. The first time, the picker opens at **1000** aircraft per month and pre-selects **EPP moulded** (the best suitable technique at that volume). This wing is a prototype, so type **100** in **Aircraft per month**, or simply click the **3D printed** card. That card may be badged **Not suitable** because the whole wing does not fit one printer build volume; the badge is advice, not a lock, and printed wings are cut into segments to fit (see [Tutorial, part 1](/guide/tutorial), step 6).
3. **2. Printer**: the default **H2S**; **3. Material**: **PETG**; **4. Options**: segments automatic, quick-release on.
4. Type your name, **Generate design**.

About a minute later, **Design v1**: 2 segments (cut at y = 320 mm on the rib grid), 1 plate, panel mass **460 g**, checks **13 PASS / 3 WARN / 0 FAIL**. The WARNs: the two segments print with layers stacked along the span, and the standing note that structure is not analysed. Both are accepted for a prototype.

## 4. Install a strobe (and what went wrong)

**Components** tab: **LED strobe light**, label "Wingtip strobe", **Span %** 85, **Chord %** 45, **Screws**, **Install & regenerate**.

The new version **failed**:

> `COMPONENT_DOES_NOT_FIT`: 'Wingtip strobe' needs a 33.0 x 23.0 x 13.0 mm pocket (body + keep-out + 1.5 mm margin); at span 510 mm only about 14.4 mm of internal height is available between the skins. Hint: Move it toward the root (thicker section)...

Back to v1 (project page, **Designs**, v1, **Open**). A second try at 30 % span, 50 % chord failed with `COMPONENT_CUT_FAILED` ("move the component slightly and try again"). The third try at **22 % span, 55 % chord** worked: a new version with the strobe pocket, hatch cover, hatch screws and cable channel, panel mass **477.5 g**, **17 PASS / 3 WARN / 0 FAIL**. Each failed try left the previous version untouched.

## 5. Add an aileron

**Control surfaces** tab, **From numbers**: name "Aileron", **Span from %** 55, **to %** 90, **Hinge at chord %** 72, **Generate & check**.

It **failed** with `COS_ACROSS_JOINT`: the aileron (y 330..540 mm) reached the segment joint at 320 mm plus its 8.4 mm bulkhead. Starting further out fixed it: **65 % to 90 %** gave a READY version with the aileron `WNG-001-CS01` (span 390–540 mm, 3 × 2 mm pin hinges), panel mass **508.6 g**, **18 PASS / 6 WARN / 0 FAIL**. The control horn is its own small printed part, `WNG-001-CS01-HRN`, bonded under the aileron. One new WARN says the horn is placed but no pushrod is generated because no servo is installed in the wing; install a servo in the Components tab if you want the pushrod sized. Another says the horn needs a little support material when printed (its clevis holes run sideways).

## 6. Balance

**Balance** tab, **Add point mass**: "Battery", 180 g, x = 60 mm, y = 0, z = 0. Type your name, **Save point masses**.

Result: CG at **42.2 % MAC**, allowed 25–35 % (`BAL-CG-001`): `balance.cg_envelope` **FAIL**. The suggestion:

> Move 'Battery' (180 g) 112.2 mm forward (x 60.0 -> -52.2 mm) to bring the CG from 42.2% to 33.0% MAC...

The battery bay allows it, so x is changed to −60 mm and saved: CG **32.4 % MAC**, all-up mass 1197 g, every balance check **PASS**.

## 7. Production, moulding, assembly, quality

- **Production**: at 1,000 aircraft per month the plan compares processes for each part, with tooling, takt and headcount. **Save these assumptions**.
- **Moulding**: shows what it would take to injection-mould the printed segments later (parting line, draft, side actions, press). Useful to see what must change before volume production.
- **Work instructions**: stations for the right and left wing (the left wing is the mirror image), steps with torque and checkpoints; **Accept work instructions** when right.
- **Quality**: characteristics, stack-ups (hinge gap, pins, hatch), sampling for the volume, and the **FAI form (print)** for the first article.

## 8. Release

1. Designer: **Submit for review** in the Release sign-off panel.
2. Reviewer (another person): **Approvals**, open the design, **Review: approve** with a comment saying what was checked.
3. Approver (another person): the shipped rules are PLACEHOLDER, so **Placeholder rule values** blocks the release. If your company accepts a prototype release on example values, the approver clicks **Waive...** and writes why (for example "Prototype for ground tests only; rule values to be released before series production"). Then **Approve release** and **Release**.
4. Download the **released package** and the **Release record (.md)**.

On the desktop app the second and third person sign in with **Sign in as another person** (see [Users, roles and audit](/guide/users-and-audit#add-a-person)).

## What to check

- Each version's Validation tab before moving on.
- That you are on the version you mean (the header says **Design vN**).
- Balance PASS before submitting.

## If something goes wrong

Every failure in this example left the previous version untouched; open it from the project's **Designs** table and try again with the change the hint suggests. Codes are explained in [Troubleshooting](/guide/troubleshooting).
