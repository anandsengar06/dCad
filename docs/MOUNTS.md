# Motor, propeller and landing-gear mounts (ROADMAP item 4)

Printed mounts generated from DIMENSIONS THE USER ENTERS. The app holds no motor, propeller, gear or supplier data. All rule values are PLACEHOLDER until engineers release real ones. Rule-checked, NOT a structural, vibration, thermal or airworthiness analysis.

## What existed before

The components framework (servos, ESCs, pockets: `generate/components.py`, `components/*.yaml`) places catalogue parts in a design. Motors, propellers and gear are not catalogue parts, so the mounts are a separate layered feature that reuses the same mechanisms: rules loader + schema + Pydantic model + crossrefs, `generate/model.Feature` (rule id per feature), `generate/design.solid_mass`, `generate/orientation` (print orientation), `dfm/geometry` + `dfm/plan` (DFM and process ranking), `balance_service` point masses, `access.py` permissions, the package hooks of `design_export`.

## Layout

| Piece | Where |
|---|---|
| Rules | `config/rules/mounts.yaml` (MNT-DEF/FST/MOT/ARM/FLN/GER/CLR/KOT/FLG, 18 rules), schema `config/schemas/mounts.schema.yaml`, model `rules/mounts_model.py` |
| Pure package | `backend/dronecad/mounts/`: `convex.py` (exact distances between boxes and bodies of revolution, alternating projection), `request.py`, `build.py` (CadQuery), `clearance.py`, `dfm.py`, `check.py` |
| API | `app/mounts_service.py` |
| UI | Mounts tab on the design page (`MountsTab.tsx`), guide section 40 |

## Sizing (each number carries its rule id)

- Motor plate: thickness = max(minimum, ratio x can diameter, screw head pocket + floor, printed minimum wall); hole centre to edge = max(joints edge-distance rule of the material (JNT-ED-*), pocket radius + wall); centre bore = shaft + 2 x clearance (or the entered bore).
- Screw: smallest stocked length that reaches the engagement; with a motor thread depth the maximum length (thread depth minus margin) is enforced: a screw that would bottom out is a FAIL, a missing depth a WARN.
- Tube clamp (arm / boom): split saddle that starts beyond the screw pockets plus the tool-access clearance; bore = tube OD + 2 x clearance; pinch bolts and nut pockets.
- Flange (wing / fuselage): your host bolt pattern; host bolts must keep a gap from the motor pockets and must not sit under the can.
- Gear pad: pad thickness, socket wall and depth in leg diameters, one cross retention screw.

## Propeller clearance (MNT-CLR-001)

The propeller is a rigid disc (tip radius x (1 + flex allowance), band thickness 6 mm) at the propeller plane. Exact distance to each obstacle box (structure, antenna thresholds differ), between discs, and to the ground: the ground is a plane through the lowest gear contact point raised by the compression and tilted by the pitch and roll angles of the rule; the worst case is reported. FAIL below the minimum, WARN within the warn margin. Obstacles are the boxes you enter plus (optionally) the bounding boxes of the design parts, which are conservative; a design part containing the mount is treated as its host. No ground reference (no gear, no ground Z) is a loud WARN.

## Outputs

Mass points (mount with its screws, motor, propeller, leg, wheel) for the balance, keep-out volumes (propeller disc, motor, mount, wheel sweep), BOM rows (printed mount = make; screws and nuts = buy from the rule table; motor, propeller, leg, wheel = buy with the user's mass; supplier always empty), print orientation and the DFM plan per mount, five always-WARN flags (MNT-FLG-001..005), CG before / after, double-count WARN against the user's own point masses.

## API

`GET /api/mounts/presets`; `POST /api/designs/{id}/mounts/check` (view; nothing stored); `PUT /api/designs/{id}/mounts` `{request, updated_by, accept_failures}` stores the request and applies the mass points (permission `edit_point_masses`, refused once IN_REVIEW or later); `GET|DELETE /api/designs/{id}/mounts`; `GET .../mounts/export` (zip: STEP, STL, bom.csv, keepouts.json, report.json / .md); `POST /api/uploads/{id}/mounts/check` (check-only). The design export adds `mounts/` to the package with manifest hashes. Errors are `{code, message, hint}`; codes include MOUNT_INPUT_INVALID, MOUNT_SCREW_UNKNOWN, MOUNT_MATERIAL_NOT_ON_PRINTER, MOUNTS_RULES_MISSING, MOUNTS_HAS_FAILURES, MOUNTS_LOCKED.

## Limits

Rigid propeller discs; box obstacles; the clamp assumes the arm tube ends at the motor; the gear contact point is entered; compression is vertical and equal on every gear; the mount BOM rows are in the Mounts tab and package, not in the sourcing BOM tab; no mount geometry is created on uploads.
