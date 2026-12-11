"""Control horn for a hinged control surface (rule JNT-HRN-001), shared by the printed and the composite / foam generators.

The horn is its own printed part, bonded to the lower skin of the control surface. Its shape follows common RC / UAV practice:
  * a base plate (bond pad) with rounded plan-view corners, seated on the lower skin: its top face IS the skin surface (the wing
    envelope is subtracted) and its underside is the same surface moved down by base_thickness_mm, so the pad has a uniform thickness;
  * an arm in the plane perpendicular to the hinge line (in plan view), tapering from a long root on the pad to a full-round tip of
    diameter horn_width_mm whose centre is the primary clevis hole;
  * concave fillets of root_fillet_radius_mm between the arm sides and the pad;
  * hole_count clevis holes (throw adjustment) along the arm centre line, hole_pitch_mm apart, the primary (outermost) one
    hole_from_surface_mm below the skin at the horn and hole_aft_of_hinge_line_mm aft of the hinge line (0 = in line with it,
    so the throw is equal both ways).
Every dimension comes from the rule; nothing is guessed. Every boolean is verified and any failure raises a GenerationError
with a code, a message and a hint. Deterministic: same inputs, same solid.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cadquery as cq
import numpy as np

from . import geom
from .model import GenerationError

HINT = "Move the control surface (or its hinge line) slightly and regenerate; check the JNT-HRN-001 horn dimensions fit the surface; report it if it persists."
EPS_MM3 = 1e-3
VOL_NOISE = 1e-3            # relative volume-integration noise of OCC on the B-spline seat faces (garbage results are off by far more)


@dataclass
class HornGeometry:
    shape: cq.Solid
    hole_xyz: list[float]                       # primary (outermost) clevis hole centre, aircraft frame
    holes_xyz: list[list[float]]                # every clevis hole centre, primary first
    hole_axis: list[float]                      # unit vector of the hole axes (along the hinge line, plan view)
    seat_z_mm: float                            # lower-skin z at the arm root (the hole depth is measured from here)
    params: dict = field(default_factory=dict)  # feature parameters (rule values used + derived values)


def _vol(s) -> float:
    return s.Volume() if s is not None and s.Solids() else 0.0


def _vcut(shape, tool, what: str):
    """shape - tool, verified: removed volume == overlap volume, result valid and inside the host bbox. Returns (shape, removed)."""
    vi = _vol(shape.intersect(tool))
    if vi <= EPS_MM3:
        return shape, 0.0
    v0 = shape.Volume()
    try:
        new = shape.cut(tool)
    except Exception as e:  # noqa: BLE001
        raise GenerationError("HRN_BOOLEAN_FAILED", f"The CAD kernel failed on {what} ({e}).", HINT)
    v1 = _vol(new)
    if v1 <= 0 or not new.isValid() or not geom.bbox_inside(geom.exact_bbox(new), geom.exact_bbox(shape)) or abs((v0 - v1) - vi) > max(0.05, 0.03 * vi, VOL_NOISE * v0):
        raise GenerationError("HRN_BOOLEAN_FAILED", f"{what}: the CAD kernel returned an inconsistent result (volume {v0:.2f} -> {v1:.2f} mm3, expected -{vi:.2f} mm3).", HINT)
    return new, v0 - v1


def _tangent(p, c, rad, other):
    """Tangent point on circle (c, rad) seen from p, on the side where `other` and the centre lie (convex-hull edge p -> T)."""
    d = np.linalg.norm(p - c)
    if d <= rad + 1e-6:
        raise GenerationError("HRN_GEOMETRY", "The control-horn arm root lies inside its round tip.", "Increase hole_from_surface_mm or reduce horn_width_mm in JNT-HRN-001.")
    phi = np.arctan2(p[1] - c[1], p[0] - c[0])
    a = np.arccos(rad / d)
    for ang in (phi + a, phi - a):
        tp = c + rad * np.array([np.cos(ang), np.sin(ang)])
        e = tp - p
        cr = lambda q: e[0] * (q[1] - p[1]) - e[1] * (q[0] - p[0])  # noqa: E731
        if cr(c) * cr(other) > 0:
            return tp
    raise GenerationError("HRN_GEOMETRY", "The control-horn arm outline is degenerate.", "Check base_length_mm and the hole position in JNT-HRN-001.")


def build_control_horn(hh, *, hinge_a, hinge_b, y_station: float, seat_from_hinge_mm: float, envelope, mesh, name: str,
                       extra_cutters=(), keep_clear_t=()) -> HornGeometry:
    """Build the horn of rule parameters `hh` (rules.models.ControlHorn).

    hinge_a, hinge_b: hinge axis end points (aircraft frame, mm). y_station: span station of the arm plane on the hinge line.
    seat_from_hinge_mm: chordwise distance aft of the hinge line where the base plate starts (it must lie on the skin it is bonded to).
    envelope: the wing solid (outer mould line) the horn is seated against; extra_cutters: further solids the horn must not enter
    (e.g. the as-built lower skin of a composite surface). keep_clear_t: [(t0, t1)] intervals along the hinge line (mm from the
    arm plane) the base plate must stay clear of (hinge slots)."""
    A, B = np.asarray(hinge_a, float), np.asarray(hinge_b, float)
    dpl = np.array([B[0] - A[0], B[1] - A[1]])
    if np.linalg.norm(dpl) < 1e-6:
        raise GenerationError("HRN_GEOMETRY", f"'{name}': the hinge line has no plan-view direction.", "Check the control surface outline.")
    dpl /= np.linalg.norm(dpl)
    if dpl[1] < 0:
        dpl = -dpl
    d = np.array([dpl[0], dpl[1], 0.0])                     # along the hinge line (plan view), +span
    n = np.array([dpl[1], -dpl[0], 0.0])                    # perpendicular to it, aft (n x d = +z)
    tt = (y_station - A[1]) / (B[1] - A[1]) if abs(B[1] - A[1]) > 1e-9 else 0.0
    O = A + tt * (B - A)                                    # hinge axis point at the arm plane
    h, rf, tb = hh.horn_thickness_mm / 2, hh.root_fillet_radius_mm, hh.base_thickness_mm
    L, W, rc = hh.base_length_mm, hh.base_width_mm, hh.base_corner_radius_mm
    R = hh.horn_width_mm / 2
    s0 = float(seat_from_hinge_mm)
    sF, sB = s0 + max(rc, rf), s0 + L - max(rc, rf)          # arm root on the straight part of the pad
    for t0, t1 in keep_clear_t:
        if t1 > -W / 2 - 0.5 and t0 < W / 2 + 0.5:
            raise GenerationError("COS_HORN_HITS_HINGE", f"'{name}': the {W:g} mm wide control-horn base plate would cover a hinge slot.",
                                  "Use more hinge lugs spacing (fewer hinges or a longer surface) or a narrower base_width_mm in JNT-HRN-001.")

    def P(s, t_, z=0.0):
        return (float(O[0] + s * n[0] + t_ * d[0]), float(O[1] + s * n[1] + t_ * d[1]), float(z))

    def skin_z(s, t_):
        x, y, _ = P(s, t_)
        zr = geom.z_range_at_x(geom.slice_polygon(mesh, y), x)
        if zr is None:
            raise GenerationError("COS_HORN_OUTSIDE", f"'{name}': no wing section at the control-horn position (x {x:.0f}, y {y:.0f}).", "Make the control surface deeper in chord.")
        return zr
    st = [(s, t_) for s in (s0, (sF + sB) / 2, s0 + L) for t_ in (-W / 2, 0.0, W / 2)]
    samples = [skin_z(s, t_) for s, t_ in st]
    zl = [z[0] for z in samples]
    thick = min(z[1] - z[0] for z in samples)
    if thick < tb + 0.5:
        raise GenerationError("COS_HORN_OUTSIDE", f"'{name}': the section is only {thick:.1f} mm thick under the control-horn base plate.",
                              "Move the hinge line forward where the section is thicker, or reduce base_length_mm in JNT-HRN-001.")
    # the skin under the pad as a plane z = a + b s + c t (the arm root and the fillets follow it; the pad follows the real skin)
    coef, *_ = np.linalg.lstsq(np.array([[1.0, s, t_] for s, t_ in st]), np.array(zl), rcond=None)
    zfit = lambda s, t_=0.0: float(coef[0] + coef[1] * s + coef[2] * t_)  # noqa: E731
    resid = max(abs(zfit(s, t_) - z) for (s, t_), z in zip(st, zl))
    if resid > 0.5 * tb:
        raise GenerationError("COS_HORN_OUTSIDE", f"'{name}': the lower skin is too curved under the control-horn base plate ({resid:.2f} mm off a plane over {L:g} x {W:g} mm).",
                              "Move the hinge line where the lower surface is flatter, or reduce base_length_mm / base_width_mm in JNT-HRN-001.")
    z_seat = skin_z((sF + sB) / 2, 0.0)[0]
    zmin_l, zmax_l = min(zl), max(zl)
    dz_in = min(1.0, 0.4 * thick)                            # tools reach this far into the wing; the envelope is subtracted after
    ztop = zmax_l + dz_in
    sh = float(hh.hole_aft_of_hinge_line_mm)
    zh = z_seat - hh.hole_from_surface_mm

    # ---- local working envelope (booleans against the whole wing are slower and noisier)
    s_lo, s_hi = min(sh - R, s0) - 3.0, s0 + L + 3.0
    tw = max(W / 2, h + rf) + 3.0
    cx = [P(s, t_)[0] for s in (s_lo, s_hi) for t_ in (-tw, tw)]
    cy = [P(s, t_)[1] for s in (s_lo, s_hi) for t_ in (-tw, tw)]
    eb = geom.exact_bbox(envelope)
    crop = geom.box_at(min(cx), max(cx), min(cy), max(cy), eb[2] - 1.0, eb[5] + 1.0)
    try:
        env = envelope.intersect(crop)
    except Exception as e:  # noqa: BLE001
        raise GenerationError("HRN_BOOLEAN_FAILED", f"Taking the wing around the control horn of '{name}' failed ({e}).", HINT)
    if _vol(env) <= EPS_MM3:
        raise GenerationError("COS_HORN_OUTSIDE", f"'{name}': the control horn position is not on the wing solid.", "Make the control surface deeper in chord.")

    # ---- base plate: uniform-thickness pad under the skin, rounded plan-view corners
    pl_plan = cq.Plane(origin=cq.Vector(*P(s0 + L / 2, 0.0, zmin_l - tb - 1.0)), xDir=cq.Vector(*n), normal=cq.Vector(0, 0, 1))
    pad = cq.Workplane(pl_plan).rect(L, W).extrude(ztop - (zmin_l - tb - 1.0))
    if rc > 0:
        pad = pad.edges("|Z").fillet(rc)
    pad = pad.val()
    try:
        plate = pad.intersect(env.translate(cq.Vector(0, 0, -tb)))
    except Exception as e:  # noqa: BLE001
        raise GenerationError("HRN_BOOLEAN_FAILED", f"Shaping the control-horn base plate of '{name}' failed ({e}).", HINT)
    if _vol(plate) <= EPS_MM3:
        raise GenerationError("COS_HORN_OUTSIDE", f"'{name}': the control-horn base plate does not meet the lower skin.", "Make the control surface deeper in chord.")

    # ---- arm: convex hull of the root on the pad and the round tip around the primary hole, in the plane normal to the hinge line
    F, Bk, C = np.array([sF, zfit(sF) + dz_in]), np.array([sB, zfit(sB) + dz_in]), np.array([sh, zh])
    TF, TB = _tangent(F, C, R, Bk), _tangent(Bk, C, R, F)
    M = (F + Bk) / 2
    far = C + R * (C - M) / np.linalg.norm(C - M)
    pl_arm = cq.Plane(origin=cq.Vector(float(O[0]), float(O[1]), 0.0), xDir=cq.Vector(*n), normal=cq.Vector(*(-d)))

    def arm_prism(half):
        return (cq.Workplane(pl_arm).moveTo(*F).lineTo(*TF).threePointArc(tuple(far), tuple(TB)).lineTo(*Bk).close()
                .extrude(half, both=True).val())
    arm = arm_prism(h)
    parts = [plate, arm]
    # ---- root fillets: concave quarter circles between the arm sides and the pad underside (fitted plane), following the arm outline
    if rf > 0:
        # chordwise the fillet follows the skin slope; across the arm its sides stay parallel to the (vertical) arm faces, and its top
        # is referenced to the higher side of the pad so it never stands proud of the pad underside
        es = n + coef[1] * np.array([0, 0, 1.0]); es /= np.linalg.norm(es)
        s_a = sF - 0.5
        pl_f = cq.Plane(origin=cq.Vector(*P(s_a, 0.0, zfit(s_a) + abs(coef[2]) * (h + rf) - tb)), xDir=cq.Vector(*d), normal=cq.Vector(*es))
        c45, vt = rf * (1 - np.sqrt(0.5)), tb + dz_in
        bar = (cq.Workplane(pl_f).moveTo(-(h + rf), vt).lineTo(-(h + rf), 0.0)
               .threePointArc((-(h + c45), -c45), (-h, -rf)).lineTo(h, -rf)
               .threePointArc((h + c45, -c45), (h + rf, 0.0)).lineTo(h + rf, vt).close()
               .extrude((sB - sF + 1.0) * float(np.linalg.norm(n + coef[1] * np.array([0, 0, 1.0])))).val())
        try:
            fil = bar.intersect(arm_prism(h + rf + 0.5))
        except Exception as e:  # noqa: BLE001
            raise GenerationError("HRN_BOOLEAN_FAILED", f"Shaping the control-horn root fillets of '{name}' failed ({e}).", HINT)
        if _vol(fil) > EPS_MM3:
            parts.append(fil)
    horn = parts[0]
    for k, p_ in enumerate(parts[1:], 1):
        horn = geom.checked_boolean("fuse", horn, p_, "HRN_BOOLEAN_FAILED", f"joining the {('arm', 'root fillets')[k - 1]} of the control horn of '{name}'", HINT)
    horn = geom.largest_solid(horn.clean())
    # ---- seat it: nothing inside the wing envelope or the extra cutters (as-built skin)
    horn, _ = _vcut(horn, env, f"seating the control horn of '{name}' on the lower skin")
    seat_mm3 = 0.0
    for k, ct in enumerate(extra_cutters):
        horn, rem = _vcut(horn, ct, f"seating the control horn of '{name}' on the as-built skin")
        seat_mm3 += rem
    # ---- clevis holes along the arm centre line, primary (outermost) first
    root = np.array([(sF + sB) / 2, zfit((sF + sB) / 2) - tb])
    u = (root - C) / np.linalg.norm(root - C)
    holes2 = [C + k * hh.hole_pitch_mm * u for k in range(hh.hole_count)]
    Lh = 2 * (h + rf) + 2.0
    for k, hc in enumerate(holes2):
        cyl = cq.Solid.makeCylinder(hh.hole_diameter_mm / 2, Lh, cq.Vector(*P(hc[0], -Lh / 2, hc[1])), cq.Vector(*d))
        horn, rem = _vcut(horn, cyl, f"drilling clevis hole {k + 1} of the control horn of '{name}'")
        if rem <= EPS_MM3:
            raise GenerationError("HRN_GEOMETRY", f"'{name}': clevis hole {k + 1} of the control horn misses the arm.", "Check hole_pitch_mm and hole_count in JNT-HRN-001.")
    sols = [s_ for s_ in horn.Solids() if s_.Volume() > 0.5]
    if len(sols) != 1 or not sols[0].isValid():
        raise GenerationError("HRN_GEOMETRY", f"'{name}': the control horn came out as {len(sols)} pieces instead of one solid.", HINT)
    shape = sols[0]
    bb = geom.exact_bbox(shape)
    if bb[5] < zmin_l - 0.3 or bb[2] < z_seat - hh.horn_height_mm - 0.3:
        raise GenerationError("HRN_GEOMETRY", f"'{name}': the control horn does not sit on the skin or hangs deeper than horn_height_mm ({bb[2]:.1f}..{bb[5]:.1f} mm, skin at {z_seat:.1f} mm).", HINT)
    holes = [list(map(float, P(hc[0], 0.0, hc[1]))) for hc in holes2]
    params = {"height_mm": hh.horn_height_mm, "hole_diameter_mm": hh.hole_diameter_mm, "hole_from_surface_mm": hh.hole_from_surface_mm,
              "hole_count": hh.hole_count, "hole_pitch_mm": hh.hole_pitch_mm, "hole_aft_of_hinge_line_mm": sh,
              "arm_thickness_mm": hh.horn_thickness_mm, "tip_radius_mm": R, "root_fillet_radius_mm": rf,
              "base_mm": [L, W, tb], "base_corner_radius_mm": rc, "bond_area_mm2": round(L * W - (4 - np.pi) * rc * rc, 1),
              "depth_below_skin_mm": round(z_seat - bb[2], 2)}
    if extra_cutters:
        params["seated_on_skin_removed_mm3"] = round(seat_mm3, 3)
    return HornGeometry(shape, holes[0], holes, [float(v) for v in d], float(z_seat), params)
