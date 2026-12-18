# EPP plastic hinges (EPP-HNG-001)

**Why:** the tape hinge of an EPP control surface is cheap but weak. The owner asked for strong plastic hinges and a proper joint between a
control surface and its wing or tail. A surface now takes **hinge type `plastic`** (`"hinge": "plastic"` in the control-surface list, "Hinge type"
in the Control surfaces tab of an EPP moulded design).

**What is generated** (`generate/epp_design.py`, `_plastic_hinges`):
- n hinges along the straight hinge line: at least `min_count`, no further apart than `max_pitch_mm`, `edge_margin_mm` in from each end, a foam web of
  `2 x min_foam_each_side_mm` between pockets and `horn_keepout_mm` clear of the horn plate. The smallest n that fits is used.
- one **pocket** per hinge, cut across the hinge gap into the control surface and both wing shells: hinge size + `pocket_clearance_mm` per side
  (the bond line), pocket height = knuckle + clearance. The pivot is the middle of the hinge gap.
- one **purchased part** per hinge (`<surface>-HNGnn`, kind `hinge_leaf`): catalogue size, SKU and catalogue mass. Catalogue entries: DU-BRO 257, 116, 118
  (sizes and masses as published, see `docs/reference/dubro_hinges_horns.md`) and a generic placeholder with no SKU (WARN `epp.part_data`).
- refusals, never guesses: `EPP_HINGE_SECTION_TOO_THIN`, `EPP_HINGE_NO_LAYOUT`, `EPP_HINGE_PART_UNKNOWN`, `EPP_HINGE_OUTSIDE`, `EPP_HINGE_POCKET_EMPTY`,
  `EPP_HINGE_RULE_MISSING`, `COS_HINGE_HITS_SPAR`, `COS_HITS_COMPONENT`; other methods: `COS_PLASTIC_HINGE_EPP_ONLY`, `COS_HINGE_NOT_FOR_METHOD`.
- the living hinge stays refused on EPP (`EPP_LIVING_HINGE_NOT_SUPPORTED`).

**Work instructions:** method `plastic_hinge` (`WI-JOIN-PLHINGE`): dry-fit with the gap shim, bond each hinge into its pockets, keep adhesive out of the
knuckle. The foam parts are never joined directly across the gap. The adhesive is the owner's choice (not guessed).

**What is NOT known (PLACEHOLDER / owner data):**
- hinge **strength**: DU-BRO publishes no load rating. `tested_hinge_load_n` is empty, so the design carries WARN `epp.hinge_strength` ("NOT assessed").
  Pull-test a bonded hinge in EPP and enter the figure.
- the knuckle size and (for 116/118) the thickness are PLACEHOLDER estimates; measure the real part.
- spacing, clearances, foam margins and the keep-out are PLACEHOLDER rule values.
- the hinge is DRAWN as a pinned two-leaf hinge (two leaves, interleaved knuckles, a pin); the knuckle count, gap and pin size are drawing choices (`shape_*` values), not supplier data.

**Swing check (built).** After the hinges are placed the wing gets a concave cove about the hinge axis (a flat surface edge would swing into the wing foam), then the surface and its leaves are swung about the hinge pins through the full throw (`max_deflection_deg` of AWC-CSC-001, `sweep_steps_count` steps each way). Any overlap above `max_swept_overlap_cm3` with the foam, the pockets or the other leaves is a FAIL with the angle and place that jams. Hinge pins that are not on one straight line (`max_axis_offset_mm`) are a FAIL too. This is kinematic geometry only, not a strength or flight-load check.

**Not built here:** control-surface-to-fuselage joints (fuselage control surfaces stay refused by design) and the plastic hinges on composite / foam + plastic
wings (they keep the printed pin hinge).

Rule-checked is not structural analysis, not airworthiness.
