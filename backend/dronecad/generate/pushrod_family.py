"""Printed pushrod family (rule RMN-PRD-001, remaining.yaml printed_pushrod).

A plant printing thousands of aircraft keeps a few pushrod lengths, not one per aircraft. First principles:
  1. The linkage geometry gives the centre-to-centre length the pushrod needs (linkage.generator_rod_length).
  2. The rod ends (clevis / arm holes) take up max_adjust_mm each way, so the nearest standard length within that is used.
  3. When no standard length is that close, generation stops with PUSHROD_NO_STANDARD_LENGTH (never a silently wrong rod).
The printed rod is a straight cylinder with an eye at each end; it is drawn full length beside the horn (offset sideways by half the horn
thickness + half the eye thickness, as a clevis would sit), in the wing's print material. Inside the wing it runs in the RMN-PGT-001 guide
tube on the same (offset) line; it is fed through the tube eye first, so the tube bore must pass the eye. Rule-checked only: no buckling or
stiffness analysis.
"""
from __future__ import annotations

import numpy as np

from .model import Feature, GenerationError, GenPart

SIDE_GAP_MM = 0.2       # geometry only: air between the horn arm and the rod eye so the drawn parts do not touch
SIDE_STEP_MM = 0.5      # geometry only: step when moving the rod sideways off the horn base plate / fillets


def printed_pushrod_rule(rs):
    rm = getattr(rs, "remaining", None)
    return getattr(rm, "printed_pushrod", None) if rm is not None else None


def pick_standard_length(rule, need_mm: float, where: str) -> tuple[float, float]:
    """(standard length, standard - need). Nearest within max_adjust_mm; ties go to the shorter rod. Fails loudly when none is close enough."""
    best = min(rule.standard_lengths_mm, key=lambda s: (abs(s - need_mm), s))
    d = float(best) - float(need_mm)
    if abs(d) > rule.max_adjust_mm + 1e-9:
        raise GenerationError("PUSHROD_NO_STANDARD_LENGTH",
                              f"{where}: the linkage needs a {need_mm:.1f} mm pushrod (centre to centre) but the nearest standard printed length is {best:g} mm "
                              f"({abs(d):.1f} mm {'longer' if d > 0 else 'shorter'}); the rod ends take up only +/-{rule.max_adjust_mm:g} mm ({rule.rule_id}). "
                              f"Standard lengths: {', '.join(f'{s:g}' for s in rule.standard_lengths_mm)} mm.",
                              f"Move the servo or the control surface so the pushrod is within {rule.max_adjust_mm:g} mm of a standard length, or add a standard "
                              f"length to {rule.rule_id} (remaining.yaml printed_pushrod) through the rule approval flow.")
    return float(best), d


def place_beside_horn(rule, horn_shape, horn_hole, arm_point, length_mm: float, need_mm: float, how: str, side_min_mm: float, side_max_mm: float,
                      material_id: str, material_rule_id: str | None, part_no: str, label: str, servo_label: str) -> tuple[GenPart, float]:
    """The rod beside the horn, clear of it: the smallest side offset from side_min_mm in SIDE_STEP_MM steps (up to side_max_mm, e.g. half
    the horn base plate + half the eye) at which the rod does not touch the horn. Deterministic. Returns (part, offset)."""
    side = side_min_mm
    while True:
        p = build_printed_pushrod(rule, horn_hole, arm_point, length_mm, need_mm, how, side, material_id, material_rule_id, part_no, label, servo_label)
        ix = p.shape.intersect(horn_shape)
        if not ix.Solids() or ix.Volume() < 1e-3 or side >= side_max_mm - 1e-9:
            if ix.Solids() and ix.Volume() >= 1e-3:
                p.notes.append(f"The rod eye still touches the horn at the largest side offset ({side:.1f} mm); a longer clevis pin is needed.")
            p.features[0].params["side_offset_mm"] = round(side, 2)
            return p, side
        side = min(side + SIDE_STEP_MM, side_max_mm)


def side_vector(horn_hole, arm_point) -> np.ndarray:
    """Unit vector of the eye hole axis: spanwise, square to the rod (the horn hole axis); the rod sits beside the horn along it."""
    u = np.asarray(arm_point, float) - np.asarray(horn_hole, float)
    n = float(np.linalg.norm(u))
    if n < 1e-6:
        raise GenerationError("PUSHROD_ZERO_LENGTH", "The horn hole and the servo arm are at the same point.", "Move the servo away from the horn.")
    u = u / n
    w = np.array([0.0, 1.0, 0.0]) - u * u[1]
    if np.linalg.norm(w) < 1e-6:
        w = np.cross(u, [0.0, 0.0, 1.0])
    return w / np.linalg.norm(w)


def build_printed_pushrod(rule, horn_hole, arm_point, length_mm: float, need_mm: float, how: str, side_offset_mm: float,
                          material_id: str, material_rule_id: str | None, part_no: str, label: str, servo_label: str) -> GenPart:
    """The printed rod: eye centred at the horn hole (offset sideways, hole along the horn hole), rod pointing at the servo arm, the second
    eye at length_mm centre to centre with a vertical hole (the servo arm turns about a vertical shaft)."""
    import cadquery as cq
    h, a = np.asarray(horn_hole, float), np.asarray(arm_point, float)
    u = a - h
    n = float(np.linalg.norm(u))
    if n < 1e-6:
        raise GenerationError("PUSHROD_ZERO_LENGTH", f"{label}: the horn hole and the servo arm are at the same point.", "Move the servo away from the horn.")
    u = u / n
    w = side_vector(h, a)
    c0 = h + w * side_offset_mm
    c1 = c0 + u * length_mm
    t, ro, rh = rule.eye_thickness_mm, rule.eye_outer_diameter_mm / 2, rule.eye_hole_diameter_mm / 2

    zv = np.array([0.0, 0.0, 1.0]) - u * u[2]                              # servo end: the arm turns about the vertical shaft, so its hole is vertical
    zv = zv / np.linalg.norm(zv) if np.linalg.norm(zv) > 1e-6 else w

    def eye(c, ax):
        base = cq.Vector(*map(float, c - ax * t / 2))
        return cq.Solid.makeCylinder(ro, t, base, cq.Vector(*map(float, ax))).cut(
            cq.Solid.makeCylinder(rh, t + 2, cq.Vector(*map(float, c - ax * (t / 2 + 1))), cq.Vector(*map(float, ax))))

    rod_len = length_mm - 2 * ro + 0.4                                     # rod overlaps the eye rims slightly so the fuse is one solid
    r0 = c0 + u * (ro - 0.2)
    rod = cq.Solid.makeCylinder(rule.rod_diameter_mm / 2, rod_len, cq.Vector(*map(float, r0)), cq.Vector(*map(float, u)))
    shape = rod.fuse(eye(c0, w)).fuse(eye(c1, zv)).clean()
    if not shape.isValid() or len(shape.Solids()) != 1:
        raise GenerationError("PUSHROD_BUILD_FAILED", f"{label}: the printed pushrod is not one valid solid.", "Check the RMN-PRD-001 eye and rod sizes.")
    sol = shape.Solids()[0]
    return GenPart(part_no, f"Printed pushrod {length_mm:g} mm (standard length) for {label}", "pushrod", sol, material_id, "print",
                   features=[Feature("printed_pushrod", rule.rule_id, rule.version,
                                     {"standard_length_mm": length_mm, "needed_length_mm": round(need_mm, 1), "adjust_mm": round(length_mm - need_mm, 1),
                                      "max_adjust_mm": rule.max_adjust_mm, "rod_diameter_mm": rule.rod_diameter_mm, "eye_hole_diameter_mm": rule.eye_hole_diameter_mm,
                                      "length_from": how, "from": "horn hole", "to": servo_label},
                                     [round(float(v), 2) for v in c0])],
                   material_rule_id=material_rule_id)
