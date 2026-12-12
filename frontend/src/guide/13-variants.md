# Build variants

You will: make several build variants of one source design (for example foam + injection-moulded plastic, composite, and a 3D-printed prototype), compare them side by side, and keep their shared inputs in step.

## Why variants

A series aircraft is often built in more than one way: a printed prototype first, then foam and plastic for volume, maybe composite for a premium version. Variants keep the **same interfaces** (wing root joint, spar, servo pockets, hinge lines, mounting holes), the same shared hardware and one battery position, so the parts stay interchangeable.

## Create a variant set

1. Open the project. The **Variants** card lists every READY upload.
2. Tick the variants you want. The shipped list (placeholder `variants.yaml`):
   - **Foam + injection-moulded plastic** (part suffix VF),
   - **Composite** (suffix VC),
   - **3D-printed prototype** (suffix VP).
   A greyed variant shows why it is not available.
3. **Shared inputs from**: pick an existing design of this upload to copy its shared inputs (components, control surfaces, quick-release, default retention, point masses), or **none (empty inputs)**.
4. Give the set a name, type **Your name**, click **Create n variants**.

Each variant is generated as an ordinary design version, tagged with the variant. A green box links to the new set; the designs appear in the project's Designs table as they finish. For a confirmed multi-body assembly no CAD is generated: each body's role is mapped to the variant's process family and material, and the mass is re-estimated.

## Compare

Click **Compare** next to the set (or the link in the green box).

- **Side by side**: design version and status, mass, CG x and CG % MAC, part counts, process families, unit cost and tooling (tick **DFM cost estimate** and set **Volume / month**), **Checks P/W/F (design + balance)** (the design checks plus the balance (CG) checks of each variant's design, the same numbers as its design page; **balance not checked: CODE** when it could not run), and the balance suggestion. Differences from the reference variant are coloured; amber means beyond the comparison threshold (`VAR-CMP-001`).
- **One battery position for every variant** (`VAR-BAL-001`): the battery window that works for all variants and how far to move it in each.
- **Interfaces**: checks that the root joint, spar, servo pockets, hinge lines and mounting holes are identical within tolerance (`VAR-IFC-*`), and the shared hardware (`VAR-HW-*`).
- **Combined BOM**: every part with variant part numbers, quantity per variant and **used in variants**; filter **all**, **common** or **specific**.
- Downloads at the top: **Variant matrix (md)**, **Matrix CSV**, **Combined BOM CSV**, **Package (zip)** (a DRAFT package with the matrix and the propagation record).

## Keep variants in step: propagate or diverge

Tab **Propagate / diverge**:

- **Propagate shared inputs from** a variant: every other variant gets a **new design version** with the same shared inputs (point masses alone are stored on the current version without a new one). Frozen versions (approved or released) and diverged variants are **skipped, with the reason** in the record. Type a note and your name, then click **Propagate to all variants**.
- **Keep diverged**: lets one variant keep its own values (for example a different spar tube in the composite version). A reason is required and recorded. **Rejoin the set** undoes it; then propagate to bring it back in line.
- A yellow box warns when a variant was changed directly and now differs from the set (`variant.sync`, WARN) until you propagate or mark it diverged.

The **Propagation record** lists every create, propagate, diverge and rejoin with who, when, which fields and the result per variant. **Version history** links each variant's versions.

## What to check

- Interfaces: 0 FAIL.
- Battery position: PASS (one position works for every variant).
- Mass and cost differences are what you expect.

## If something goes wrong

| Code | Fix |
|---|---|
| `SNAP_FIT_PRINT_ONLY` | Snap-fit covers are only made on printed wings. Set retention to Auto or Screws in the base design. |
| `NOTHING_TO_PROPAGATE` | The variants already match. |
| `DIVERGE_REASON_REQUIRED` | Type a reason before **Keep diverged**. |
| `VARIANT_RULES_MISSING` | The rule set has no `variants.yaml`. |
| A variant shows FAILED | Open its design and read the error; it is an ordinary generation error. |

Limits: no per-variant thickness change of generated geometry; composite and foam variants have no wing-to-fuselage joint, so mounting holes are "not modelled" there; the root joint comparison is an envelope comparison, not a fit check; it is not a structural or stiffness equivalence check.
