# Model orientation

A model is turned in two ways, and the person chooses.

1. **View only** (frontend `OrientationPanel`, state in `store.ts`, maths in `frontend/src/orientation.ts`): the model root group is rotated about its own centre. Camera, ground grid and axis gizmo stay fixed in the world; the CG / balance overlay, the part drag handle (`TransformControls` in local space), explode trace lines and explode directions live inside the rotated group and are computed in the model's frame (`localBox` in `Scene.tsx`), so explode, highlight, drag, X-ray and the balance overlay work on a turned model. The view state is `{base: exact integer 3x3, fine: [x,y,z] degrees}`, remembered in `localStorage` (`orient:<upload|design>:<id>`, try/catch, convenience only). `base` only changes by 90-degree steps about the FIXED axes; fine angles are applied about X, then Y, then Z.
2. **Saved orientation** (backend `geometry/orientation.py`, `app/orientation_service.py`): a recorded rotation S by multiples of 90 degrees, an exact integer matrix (entries in {-1,0,1}, orthogonal, det +1; mirrors are refused).

## Composition (one mechanism)

The existing mechanism is `confirm.apply_orientation` with the ingest's proposed axis permutation A (single part: `analysis.rotation` + `translation_mm`; assembly: `axes.rotation_to_aircraft`). The saved orientation is the second stage, applied at the same two places (`pipeline.publish_job`, `assembly_service.publish`):

    published = S @ (A @ (scale * file) + t)      A, t only when apply_orientation was confirmed; S = I when nothing is saved

so `R_total = S @ A`, `t_total = S @ t`. S is an integer matrix and A is integer valued, so the product is exact. The original file and the ingest record are never modified. The result is stamped into `upload.confirm.orientation_applied` ({matrix, steps, label, identity, saved_by, saved_at, rev}); `bay_service` and `balance_service` read it, designs read the published `normalized.step`.

## API

| Method | Path | Notes |
|---|---|---|
| GET | `/api/uploads/{uid}/orientation` | matrix, steps, label, history (who / when / note), dependents, the ingest proposal, composition text |
| PUT | `/api/uploads/{uid}/orientation` | body `{matrix \| steps, confirmed_by, note}`; AWAITING_CONFIRMATION: stored, applied at confirm; READY: stored and re-published |
| DELETE | `/api/uploads/{uid}/orientation?confirmed_by=` | reset to as imported (a new history row) |

Permission: `upload` (same as confirming geometry); viewing needs `view`. The signed-in user overrides `confirmed_by`. Table `upload_orientations` is append-only (newest row is current). Audit entries `upload.orientation_saved`, `upload.orientation_reset`, `upload.orientation_refused` (hash-chained, with from / to matrix and steps).

Errors (HTTP 422 unless noted): `ORIENTATION_SHAPE`, `ORIENTATION_NOT_INTEGER`, `ORIENTATION_NOT_ROTATION`, `ORIENTATION_MIRROR` (det -1), `ORIENTATION_STEPS`, `ORIENTATION_BODY`; 409: `ORIENTATION_NOT_3D`, `ORIENTATION_UPLOAD_BUSY`, `ORIENTATION_HAS_DEPENDENTS` (lists designs with their release state and variant sets; nothing is changed).

## What follows the orientation

Part centroids / bounding boxes, mass roll-up and CG, the GLB and `normalized.step`, the bay check host mesh, and everything generated afterwards from the upload. A wing's MAC is withheld for a turned model (`wing_plan` reason: the planform was measured in the original axes). Plans computed on read from the published geometry (production, moulding, CNC, quality) follow automatically; stored results (designs, variant sets) are the dependents that make a change refuse.

## Limits

- Changing the saved orientation of an upload with dependents is refused; re-confirming such an upload (existing behaviour) is not covered by this check.
- Single-part uploads now also write `preview.glb` at ingest (file axes, proposed unit scale) so the Confirm page can show the model before it is confirmed.
- Step notation: `X+90`, `Z-180`: right-handed turns of the model about the fixed axes, applied in the order listed.
