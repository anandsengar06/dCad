# Fix-it buttons: a corrected copy as a new version

Owner's improvement #3. Many findings carry a "What to do" text. Where the change is a parameter that DroneCAD's own generator, or the
design record, already takes, a **Fix it** button applies it, and the result is a **corrected copy**: version N+1, made by the normal
generation job, re-checked by exactly the same rules. The user's upload and the current version are never changed. Deterministic: the same
version always offers the same fixes, with the same ids and values. Rule-checked only: not a structural analysis or an airworthiness
certification.

Code: `backend/dronecad/app/fixit.py` (pure mapping, values, fix-all, option merge), `backend/dronecad/app/fixit_service.py` (endpoints),
`frontend/src/fixApi.ts`, `frontend/src/simple/FixIt.tsx` (button, preview sheet, banner), `IssuesPanel.tsx` / `Workspace.tsx` (Simple),
`pages/DesignResult.tsx` (Validation tab). Tests: `backend/tests/test_fixit.py`, `frontend/scripts/test-fixit.mjs`, `frontend/e2e/fixit.cjs`.

## The real option set (what the generators take)

Read from `app/pipeline.py` (`build_section`, `generate_job`) and the generators:

| Method | Options the generator takes |
|---|---|
| print | `printer_id` (printers.yaml), `material_id` (printer's `supported_materials`), `segments` (1..40 or automatic), `infill_pct`, `quick_release`, `components` (+ `retention`), `control_surfaces`, `fuselage_upload_id` / `wing_x_mm`; **new: `supports_accepted`** (part numbers; a design-record choice) |
| epp_moulded | `volume_per_month`, `draft_fix` (the moulding module's DERIVED draft-corrected copy is *recorded only*; it does not change the shells), `components`, `control_surfaces` |
| composite, foam_plastic | `components`, `control_surfaces` |
| assembly (Make) | the make plan (process + build per body) |
| design record (all) | `point_masses` (balance), project CG target |

Skin / shell thickness, spar tube size, rib thickness and bead size are **rule values** (structure.yaml, epp.yaml, moulding.yaml), one per
method; there is no per-design option and no tube catalogue, so no fix changes them (changing a rule goes through the rule approval flow).

## Finding -> fix map

| Finding (check) | Rule id | Fix id | Option change (old -> new) | Value source | Clears |
|---|---|---|---|---|---|
| `print.supports` WARN on part P | `PRC-PRINT-001` | `supports:P` | `supports_accepted`: [..] -> [.., P] | the rule's own suggestion "Accept supports (tree supports recommended)". No geometry change; the check reports PASS "Supports are accepted on this design version" and the print notes say "yes (accepted, tree supports)" | `print.supports` on P |
| `balance.cg_envelope` FAIL or WARN (inside the warn margin) | `BAL-CG-001` | `ballast:BAL-CG-001` | `point_masses`: + `{name: "Ballast (suggested)", mass_g, x_mm, y_mm: 0, z_mm}` | mass (rounded up to whole grams so the CG lands clear of the warn margin, see Limits) and x exactly as the balance suggestion computed them (target 'nearest', the one the finding's text quotes, arm = front- or aft-most modelled point); y on the centre plane and z at the current CG height so the ballast moves the CG only along x. Still a suggestion: the preview says to check it physically fits. Offered only when the suggestion has a ballast mass and the version has no "Ballast (suggested)" yet (never a chain). When the ballast would exceed the BAL-MASS-001 limit the preview says so | `balance.cg_envelope` |
| `mould.foam_wall` FAIL on an EPP moulded **wing or horizontal tail** (`MLD-FOAM-001`) | the failing rule | `thicken:wing` | `thickness_scale`: 1.0 -> k | k = the rule minimum wall / the thinnest wall quoted in the failing finding, +5 %, rounded up to 0.01 (e.g. 2.0 / 1.2 * 1.05 = 1.75). The generator scales the wing's thickness (z) about its mid-plane before building; span and chord are unchanged. **It changes the aerofoil**, so the preview says so and the copy is opt-in. Not offered when k is over 2.0, for a vertical tail or fuselage (thickness axis not known), for other methods, or on a copy that already has a `thickness_scale`; those stay under "How to fix" | `mould.foam_wall` |
| EPP moulded wing or tail whose control surface turns on plastic hinges and still has a flat, square front (`nose_radius_mm` is 0) | `EPP-HNG-001` | `nose:round` | `round_nose`: false -> true | The generator adds a half-cylinder nose about the hinge axis to the front of the surface, clipped to the wing's own outline. Radius = the distance of the flat face's farthest corner from the pin, so the corners stay where they are (no thicker aerofoil). The hinge pockets and the path the fixed leaf swings through are cut out of the nose, and the wing cove is sized to the points that can really swing into the wing (smaller than the flat-face cove). Checked by the same +/- AWC-CSC-001 swing test. Round nose is now the generator default (set `round_nose: false` in a design's options to switch it off); this fix is offered only on versions made flat (older versions or an explicit opt-out). Shown on the `epp.control_surface` row; offered once per version | `epp.control_surface` |
| design FAILED with `SEGMENTS_DO_NOT_FIT` (explicit segment count too small) | printer rule, e.g. `PRN-H2S-001` | `segments:auto` | `segments`: N -> automatic (`null`) | the printer's build volume: the generator picks the fewest segments that fit, as when no count is given | the error (the copy is READY) |

Probed on samples/cad/wing_rough.step: a printed wing gives `print.supports` WARN on one segment and `BAL-CG-001` FAIL; an EPP wing gives
`mould.foam_wall` / `dfm.wall` FAIL (thin trailing edge), moulding draft / undercut / parting WARNs and `BAL-CG-001` FAIL. With an explicit
`segments: 1` the printed wing FAILS with `SEGMENTS_DO_NOT_FIT` (the generator refuses before any `print.build_volume` finding exists, so
`print.build_volume` FAIL is mapped to no fix).

## Not fixable here (the What to do text stays; the API says why)

| Finding | Code | Why |
|---|---|---|
| any finding on a part made **as drawn** by an assembly Make | `AS_DRAWN` | DroneCAD never edits drawn geometry |
| any other part finding of an assembly Make | `ASSEMBLY_PART` | change the make plan or the CAD |
| `mould.foam_wall`, `dfm.wall`, `mould.foam_uniformity`, undercut, parting, shut-off, sharp corner (EPP / moulded parts) | `AS_DRAWN_SHAPE` | the shell is the outer shape the user drew; thickening it would change the aerofoil. "Use smaller beads" needs supplier data DroneCAD does not have; "choose a process with thinner walls" would switch the whole method, which is not clearly correct |
| `mould.draft`, `dfm.draft` | `NO_PARAMETER` | `draft_fix` is recorded only; it does not change the shells, so it would not clear the finding |
| `print.layer_direction` | `NO_PARAMETER` | the generator already picks the best orientation |
| `print.build_volume` | `NO_PARAMETER` | generated segments already fit; a part that fits no orientation needs a larger printer or a CAD split |
| `mass.section_budget`, `mass.total_budget` | `NO_RULE_VALUE` | the rules give no target infill or skin; DroneCAD would have to invent a value |
| `balance.point_masses` | `NEEDS_YOU` | only the person knows the battery / motor / payload masses |
| `analysis.structural` | `ALWAYS_SHOWN` | the standing "not analysed" reminder |
| `balance.cg_envelope` without a ballast amount | `NO_SUGGESTION` | the suggestion has no ballast (no MAC, or the arm cannot move the CG) |
| anything else | `NO_PARAMETER` | no DroneCAD setting changes it |

## API

| Route | What |
|---|---|
| `GET /api/designs/{id}/fixes` | `{design_id, number, method, state, status, basis, counts, fixes[], unavailable[], fix_all: {fix_ids, left_out[]}, disclaimer}`. Each fix: `fix_id, kind, title, rule_id, rule_version, check, part_no, status, finding, changes[{option, label, old, new, unit, text}], why, value_source, note?, changes_geometry, clears{check, part_no}`. Writes nothing. Works on READY versions and on FAILED versions with a fixable error code. |
| `POST /api/designs/{id}/fixes/apply` | `{fix_ids, basis, created_by}` -> 201 `{design: {id, number, status, previous_design_id}, note, fixes}`. Creates version N+1 with the old options plus exactly the chosen changes, `previous_design_id`, and `corrected_copy` `{of_design_id, of_number, fix_ids, fixes, basis, note, by, at, before}`; enqueues the normal `generate` job; writes the audit entry `design.corrected_copy` (from / to version, every option old -> new). Permission `generate_design`. |
| `GET /api/designs/{id}/fix-result` | for a corrected copy: `{ready, of_number, note, fixes[{fix_id, title, rule_id, cleared, was, now, still[]}], fixed, not_cleared, before, after}`. `cleared` is computed from the new version's stored checks and its balance report exactly as the release gate evaluates it; a fix that did not clear its finding is reported, never hidden. |

The generation job puts the note "Corrected copy of vN: <fix titles> (<rule ids>)" first in the new version's notes.

Errors are `{code, message, hint}`: `FIX_NOT_READY` (409), `FIX_EMPTY` (422), `FIX_STALE` (409: the version's options, checks, balance or
rule set changed since the preview's `basis`; the current basis is returned), `FIX_NOT_AVAILABLE` (422, with the available ids),
`FIX_CONFLICT` (422: ballast with a fix that changes the parts), `FIX_ALREADY_MADE` (409: the same copy of the same basis exists, with its
id), `FIX_NOT_A_CORRECTED_COPY` (404).

**Fix all**: every available fix in one copy, except the ballast when another chosen fix changes the parts (it is computed from this
version's masses; apply it on the copy, where it is computed again). Nothing is ever applied automatically or in a loop: one request makes
one copy, and a copy that already carries "Ballast (suggested)" is offered no second ballast.

## UI

- **Simple workspace**: a **Fix it** button under the issue's "What to do" where a fix exists; **Fix all that can be fixed (N)** above the
  list when N >= 2; the preview sheet (option, old value crossed out -> new value, unit, the rule id that asked for it, where the value comes
  from, the suggestion-only note for ballast, the rule-checked note) with **Make corrected copy** / **Cancel**. After the copy is made the
  workspace switches to the new version (the address changes to `/designs/<new id>`), shows the making progress, then the banner
  "Corrected copy of vN: 2 problems fixed, 3 left" with each fix fixed / not cleared and a link to the unchanged original.
  A FAILED version with `SEGMENTS_DO_NOT_FIT` gets **Fix it: split into as many segments as the printer needs** in its error box.
- **Advanced design page, Validation tab**: the same Fix it button on each finding row, Fix all next to the filters, the banner above the notes.
- Plain words, dark and light themes from tokens, a bottom sheet at phone width, no horizontal scroll at 390 px.

## Limits

- Only three fixes exist today, because only those changes are parameters DroneCAD already owns. Thin EPP walls, draft, undercuts and the
  mass budget have no fix: the values would have to be invented or the drawn shape changed.
- The balance suggestion aims at "limit - warn margin" (e.g. 33.0% MAC for a 35% aft limit with a 2% margin), and the CG check counts
  a CG exactly on that edge as inside the warn margin. So the suggested ballast is **rounded up to whole grams** (`mass/balance.py`
  `round_up_ballast`: ceil, then 1 g more at a time, at most 50 extra grams) until the CG lands strictly inside the clean band;
  the suggestion carries `exact_mass_g`, `mass_g` (the rounded value, used by the fix and shown everywhere) and `rounding`
  (`exact` | `ceil` | `not_clear`). On the e2e wing the exact 211.09 g becomes 212 g and BAL-CG-001 is PASS on the copy. With an arm
  inside the warn margin no whole-gram mass can clear it: `not_clear` keeps the plain rounded-up value, the preview says so, and the
  result reports "did not clear the problem. It is now a warning instead of a failure, but still open" (fix-result `was` / `now`).
  Rounding up can push the all-up mass a gram over BAL-MASS-001; the suggestion then says it exceeds the limit.
- The ballast position is the suggestion's x on the centre line at the current CG height; whether it physically fits (and how it is held)
  is not checked.
- Accepting supports is a record (print notes + check status); support structures are not modelled in the CAD.
- An assembly Make offers the ballast fix (a design-record change) but never a part-level fix; a copy re-runs the whole Make.
