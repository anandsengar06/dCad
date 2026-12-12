# Check the balance (CG)

You will: enter the items the CAD does not model (battery, motor, payload, receiver), read the centre of gravity in % of the mean aerodynamic chord (MAC), and use the suggestion to bring it inside the allowed range.

## Where

Design page, **Balance** tab. The 3D viewer's **CG / MAC** button shows the same result on the model.

![The Balance tab: total mass, CG in % MAC, the allowed range bar, point masses and the suggestion.](/guide/balance.png)

## Read the top row

- **Total mass**: structure (both wing panels: the modelled starboard panel is mirrored for the port side) plus your point masses.
- **Centre of gravity**: in % MAC and as x, y, z in mm (aircraft axes: X aft, Y starboard, Z up).
- **MAC**: its length, where its leading edge is (x) and at which spanwise station (y). It comes from the confirmed planform.
- **Allowed CG**: the forward and aft limits in % MAC from rule `BAL-CG-001`, and the warning margin.

The bar **CG in the allowed range** shows the CG mark: green inside, amber in the warning margins, red outside. Forward (nose) is on the left.

## Enter point masses

1. Click **Add point mass**. A row appears (the first one is called "Battery").
2. Type the **Name**, **Mass (g)** and its position **x, y, z (mm)** in the design frame. Enter each item once: point masses are **not** mirrored.
3. Add rows for the motor, payload, receiver and so on. **Remove** deletes a row.
4. Type your name and click **Save point masses**. "unsaved changes" disappears and the header says who saved last.

Saving stores the values on this design version. The geometry does not change, and no new version is made.

> **Note:** Point masses are frozen once the version is submitted for review. To change them later, create a new version (Release panel).

## Use the suggestion

The **Suggestion** card proposes how to bring the CG inside the range:

- **Move**: which point mass to move (default: the heaviest).
- **to**: **nearest limit + margin** or **envelope middle**.
- **Ballast at x**: where ballast could go (default: the front-most modelled point).

A real example from a demo wing with a 180 g battery at x = 60 mm:

> Move 'Battery' (180 g) 118.3 mm forward (x 60.0 -> -58.3 mm) to bring the CG from 42.8% to 33.0% MAC; or add 217 g ballast at x 0.9 mm (front-most modelled point) (rounded up to whole grams so the CG lands clear of the warn margin) (target 33.0% MAC = aft limit - margin). Suggestion only: nothing is moved or saved.

The ballast mass is rounded up to whole grams (and, if needed, one gram more at a time) so the centre of gravity lands clear of the warn margin rather than exactly on its edge, which the check would still count as a warning. If no whole-gram amount at that position lands it clear, the suggestion says so.

Nothing is changed for you. Check the item really fits at the new position, then change the point mass yourself and save. Or use **Fix it** on the centre-of-gravity problem: it adds a point mass **Ballast (suggested)** with exactly the suggested mass and x position to a corrected copy (a new version); the version you are on is not changed. It is still a suggestion: check that the ballast fits and can be fixed in place. See [Fix it](/guide/fix-it).

## Optional: a design CG target

Skip this section if you have no predefined CG. **Nothing here is required**: with no target the balance works exactly as described above (CG against the company range only), and the card at the top of the Balance tab says **Skipped - no design CG target (CG is checked against the company envelope only)**.

If your stability analysis (or your engineers) gave you a CG to design for, set it once per project and every design in the project is checked against it:

1. Open the **Design CG target (optional)** card at the top of the Balance tab, or on the project page, and click **Set a design CG target**.
2. Choose how you give it: **X position (mm)** (same X axis and datum as the point masses, X aft) or **% MAC** (needs a confirmed wing in the project).
3. Type the target. The tolerance is pre-filled with the default from rule `BAL-TGT-001` (a PLACEHOLDER value until engineering releases the real one); change it if you have your own. Add a **Source note** such as "from stability analysis rev B" so others know where it came from.
4. Click **Save target**. **Skip / clear target** removes it again; the balance is then exactly as before.

What you then see:

- The **CG error** in mm and % MAC. Positive means the CG is aft of the target.
- A verdict from `BAL-TGT-001`: **PASS** within the tolerance, **WARN** up to 2 times the tolerance, **FAIL** beyond. Its fix text points to the suggestion.
- A bar with the current CG, the target, the tolerance band and the company envelope.
- The **Suggestion** now aims at the target by default (you can still choose the nearest limit or the envelope middle).
- **Mass that can be added**: for a nose, mid and tail arm, how many grams you could add there before the CG leaves the tolerance band. **Allowed X travel**: for each point mass, between which X positions it can sit (everything else unchanged) with the CG still within tolerance.

> **Note:** The company CG envelope (`BAL-CG-001`) is not overridden. If your target lies outside it, you get a WARNING that names that rule, and a CG at the target would still fail the envelope check. The target only adds a check and steers the suggestions; it never moves a mass or changes the geometry, and it does not block a release.

## Other results

- **Moments of inertia** (Ixx roll, Iyy pitch, Izz yaw and the products) in kg·m², for your flight-dynamics colleagues.
- **Balance checks**: `balance.cg_envelope` (CG inside the range), `balance.cg_lateral` (CG near the centre plane), `balance.total_mass` (all-up mass under the maximum), each with its rule id. A FAIL here also blocks the release unless waived.

## What to check

- Every heavy item the CAD does not model is entered.
- The CG mark is green, and `balance.cg_envelope` is PASS.
- The disclaimer at the top: this compares the CG with the configured range; it is not a stability analysis.

## If something goes wrong

| Problem | Fix |
|---|---|
| "No % MAC" | There is no planform to compute a MAC from (for example a fuselage section). The CG is shown in mm only. |
| `BALANCE_RULES_MISSING` | The rule set has no `balance.yaml`. Ask your rule administrator. |
| `DESIGN_TARGET_INVALID`, `DESIGN_TARGET_MODE_INVALID`, `DESIGN_TARGET_TOLERANCE_INVALID` | The target is not saved: use mode X (mm) or % MAC, a number, and a tolerance above 0. The message says which field. |
| `DESIGN_TARGET_NEEDS_MAC` | % MAC needs a wing MAC. Give the target in mm, or confirm a wing in the project first. |
| `POINT_MASS_INVALID` | A row has a missing name or a non-number. Correct it. |
| `DESIGN_FROZEN` when saving | The version is in review or later. Create a new version. |
| The CG seems far off | Check the units of x (mm) and the sign: negative x is in front of the wing root leading edge. |
