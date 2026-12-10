# The demo project

You will: build a complete sample project with one click, take a short tour of every feature, and delete or reset it when you are done.

Everything in the demo is **sample data**. All sizes are illustrative ("illustrative, not datasheet data"), all rule values are **placeholders**, and the checks are rule checks: **not structural analysis, not airworthiness.**

## Create it

On the **Projects** page press **Create the demo project** (in the first-run banner, in the empty state, or from **Demo project** in the top bar). A progress bar shows "Step n/22: ..." while the app builds it with the real generators and the real rule set. It takes about five minutes and keeps going if you leave the page. Pressing the button again opens the existing demo; it never makes a second one. If a step fails, the message names the code and what to do; press the button again to resume.

You need a role that can upload, generate designs and edit point masses (for example designer). A viewer can look but not create it.

## What it contains

- A rough wing, a fuselage section and a tail, uploaded and confirmed, plus a 24-body mini assembly with roles and a default material per body.
- A printed wing with a strobe hatch, an aileron with a pin hinge and a separate printed control horn bonded under it, and quick-release joints.
- A printed fuselage with a battery pocket and quick-release pin, a flight-controller point mass, motor and landing-gear mounts, a recovery hatch, a harness plan and an antenna keep-out where a GPS antenna sits too close to a carbon tube (the overlap is flagged).
- A bay check, a swappable bay with canopy and a fit-check set. Its record has entries that say DEMO: nothing was printed or tried, and they never approve a real design.
- A thicker sample wing where the generator **refuses** the servo pocket (the sample servo's screw holes lie outside its own opening: the demo shows the refusal and what to fix), and a printed tail with a spar.
- Foam (EPP) and composite variants of the wing, side by side, and a version comparison of the wing without and with the aileron. (No change-request record is made: the app keeps those forever, which would stop you from deleting the demo for good.)
- A payload swap what-if, the Checks tools (mesh guard on a sample mesh, servo linkage), and the production, moulding, CNC and quality plans.

The materials library is **not** touched. To try auto-assign you can import `samples/demo/EXAMPLE_materials.csv` yourself and release it; that is your own decision.

## The tour

**Demo project** in the top bar opens the tour: each feature as a step with what it is, why it matters, where to look, a **Show me** link to the exact page with the demo data, and the rule ids involved. Tick the steps you have seen; the ticks are kept in your browser only. A box lists what the app does **not** do.

## It can never be released

The demo is DRAFT/READY forever. Every release action is disabled with the reason "Demo project: cannot be released", and the server refuses it with `DEMO_PROJECT_NOT_RELEASABLE` (409). Every file downloaded from it (packages, spreadsheets, BOMs, reports, comparisons) carries a DEMO line and DEMO in the name, and the demo is left out of the project, design, part and mass totals on the Projects page.

## Delete or reset

**Delete the demo project** works like any project and goes to the Trash. **Reset the demo** moves the old one to the Trash and builds a fresh one. Other projects are never touched. You can Delete forever from the Trash like any other item.
