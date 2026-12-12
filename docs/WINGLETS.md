# Wingtips and winglets

Status: built. All rule values are **PLACEHOLDER**. Rule-checked is not structural analysis, not aerodynamic analysis and not airworthiness.

The owner's decision (2026-12-12): the **blended winglet** is the recommended default, the **raked tip** a second option, the **plain rounded cap** the third; the app must also let the owner add any other winglet type without code changes, and use a winglet drawn in CAD.

## What a tip is

A tip is a **generated feature**. Choosing one makes a **new design version** (`designs.options.wingtip`); the generator builds the tip from the wing's own tip section and merges it into the generated parts of that version. The uploaded CAD and the version the tip was picked on never change. Switching tips makes another version; `type_id: "none"` makes a version with the drawn tip again.

The wing must end in a flat, cut-off tip: the chord `tip_section_offset_mm` inside the tip face must be at least `flat_tip_min_chord_ratio` of the chord `flat_tip_inboard_pct_semispan` further in (WGL-GEO-001). A wing with a shaped tip is refused with `WINGLET_TIP_NOT_FLAT`; DroneCAD never cuts the drawn wing.

## Geometry (backend/dronecad/generate/wingtip.py)

Frame: X aft, Y span (root at min Y, tip at max Y), Z up, mm. One starboard panel; the port side is its mirror image.

Every station is the wing's tip section, scaled by the station chord (geometrically similar, so thickness / chord is kept), placed on the tip path and turned by the toe-out about the quarter chord.

| Shape | Path |
|---|---|
| `rounded_cap` | Straight on along the span for `cap_length_pct_chord` of the tip chord; thickness closes on a quarter ellipse about the mid-thickness line, chord to 60 %. Ends at 97 % (a zero-thickness end cannot be lofted). |
| `raked` | Straight on along the span for `span_extension_pct_semispan`; leading edge swept by `sweep_deg`; chord tapers linearly to `tip_chord_pct`. |
| `blended` | Leading edge runs round a blend radius R = `blend_radius_height_pct` x H from the span direction into the fin direction (90° - `cant_deg` from the wing plane), then straight up the fin to the rise H = `height_pct_semispan` x half-span. Leading edge moves aft by tan(`sweep_deg`) x rise; chord tapers with path length to `tip_chord_pct`; toe-out grows from 0 at the wing to `toe_out_deg` in the fin. Optional lower fin (`lower_fin_height_pct_semispan`, `lower_fin_cant_deg`) bends down the same way (split winglet). |

Checks before use (each fails loudly with CODE + message + hint):

* parameters inside WGL-RNG-001, blend radius not using the whole height (checked when winglets.yaml loads, so an invalid type is never offered);
* blend radius at least `min_blend_radius_thickness_ratio` x the tip thickness, else the inner skin of the bend folds (`WINGLET_PARAM_OUT_OF_RANGE`);
* every station outline is a simple polygon, the loft is a valid solid, and its volume is within 30 % of the volume its stations give (a folded loft is not): `WINGLET_LOFT_FAILED`.

## Per build method (WGL-MFG-001)

| Method | The tip is | Parts |
|---|---|---|
| print | `merge_if_fits`: fused into the outboard segment (overlapping it by `root_overlap_mm`, the spar bore kept clear) when the segment with the tip still fits the printer; otherwise (or `own_part`, or an uploaded STEP) its own printed part on a locating key fused to the segment's tip face, with a clearance pocket in the tip | outboard segment `-Snn`, or `<part_no>-TIP` + joint `wingtip_key_bond` (bond) |
| epp_moulded | split on the shell parting line (epp.yaml `lifting_surface_parting`) and moulded with the upper / lower shell, before the moulded locating keys and the moulding checks | `-SHU`, `-SHL` |
| composite | a skin shell of the wing skin thickness (open at the root and along the parting line like the wing skins, closed laminate where it gets thinner than two skins), split on the chord line (the mould split) and laid up with the upper / lower skin; ply area of both skins updated | `-SKU`, `-SKL` |

foam_plastic and joined wing + fuselage designs: `WINGLET_METHOD_NOT_SUPPORTED`.

Findings (Validation tab), each with a rule id:

| Check | Rule |
|---|---|
| `wingtip.parameters` | the type's rule (WGL-PLN/BLD/RKD/OWN-nnn) |
| `wingtip.thickness` thinnest tip end vs `print/epp/composite_min_tip_thickness_mm` | WGL-MFG-001 |
| `wingtip.fit` printed part with the tip on the printer bed (after orientation) / EPP shells vs the foam tool size; composite: WARN, no mould size rule | printer rule / MLD-FOAM-001 |
| `wingtip.mirror` port tip = exact mirror image (valid, same volume, mirrored box), toe-out outward on both sides | WI-HAND-001 |
| `wingtip.step_root` uploaded winglet root matches the tip section | WGL-STP-001 |

Handed parts: a printed `-TIP` is a non-standard part, so the BOM, joint list, work instructions and batch board list the port copy as `<part_no>-P` (WI-HAND-001). The work-instruction step for the `wingtip_key_bond` joint says how to dry-fit and glue the tip.

Package: `package/wingtip/tip.step` (the tip alone, starboard) and `package/wingtip/wing_with_tip.step` (the drawn wing with the tip merged), both in the manifest. The 3D model (`model.glb`) shows the tip as part of the parts it was merged into.

## Uploaded winglet STEP (WGL-STP-001)

`POST /api/designs/{id}/wingtip/step` (multipart `file`, `created_by`, `frame`):

* `frame=wing_file`: drawn in the coordinates of the uploaded wing file; the same move the wing got (unit scale, proposed orientation, saved 90° turns) is applied. `frame=dronecad`: drawn on the wing STEP DroneCAD exports.
* Checked at once, never scaled or reshaped: exactly one valid solid (`WINGLET_STEP_INVALID`); largest extent between `min/max_extent_tip_chord_ratio` x the tip chord (`WINGLET_STEP_SIZE`); not reaching more than `root_plane_tolerance_mm` inside the tip face (`WINGLET_STEP_OVERLAPS_WING`); a flat root face facing along the span within `root_angle_tolerance_deg`, on the tip face within `root_plane_tolerance_mm` (`WINGLET_STEP_ROOT_NOT_FOUND`); its outline within `root_outline_tolerance_mm` (Hausdorff) and its area within `root_area_tolerance_pct` of the tip section (`WINGLET_STEP_ROOT_MISMATCH`).
* Stored (in the wing frame) as `state_dir/winglet_steps/<step_id>.step`; the design option records the original file's sha256.
* Print: always its own `-TIP` part on the key. EPP: split on the plane through the tip chord line. Composite: shelled by the skin thickness with the kernel's thick-solid operation (`WINGLET_SHELL_FAILED` when it cannot), then split.

## Owner winglet types

`GET /api/rules/values/winglet-types` (types + form: parameters per shape, units, ranges), `POST .../preview`, `POST` (add), `PUT .../{type_id}` (edit an owner type). One person, the same flow as Rule values:

* the new `winglets.yaml` text (only the `owner_types:` block is rewritten) is validated exactly like the loader: schema, model (required / allowed parameters per shape, ranges, blend feasibility, unique ids), cross-file checks;
* a source is required; every value is recorded in `meta.value_confirmations` (who, when, change id); `meta.file_version` is bumped; a `rule_value_changes` row (`RVC-n`) and a hash-chained audit entry (`rule_values.winglet_type_added` / `_edited`) are written; the rule set id changes;
* rule ids `WGL-OWN-001 ... 999` are allocated automatically; an edit raises the type's `version`;
* anything invalid is never written, so it is never offered. Built-in types are changed on the Rule values page.

## Placeholder values (owner data needed)

Every number in `config/rules/winglets.yaml` is PLACEHOLDER: the built-in shape values (owner's starting values: blended 12 % half-span, 15° cant, 35° sweep, 40 % tip chord, 2° toe-out; raked 7 % span, 55° sweep, 30 % chord; plain cap 12 % chord), the blend radius (35 % of the height), the parameter ranges, the flat-tip test, the sampling counts, the locating-key size and clearance, the minimum tip thickness per process and the STEP match tolerances.

## Limitations

* No aerodynamic, load or flutter check of any tip. Rule-checked only.
* The tip end is closed flat (rounded cap ends at 97 % of its length; fins end in a flat face).
* EPP and composite tips are split into upper and lower mould halves lofted straight between stations (ruled), so a blended bend is slightly faceted (8 stations through the bend, WGL-GEO-001 bend_stations_count); the printed tip is a smooth loft. There is no composite mould size rule, so the composite fit check is a WARN.
* An uploaded winglet in EPP is split on one flat plane through the tip chord line; a fin leaning across it is moulded with the upper half and checked by the moulding analysis like every EPP part.
* Wing + fuselage designs and the foam + plastic method get no generated tip yet.
