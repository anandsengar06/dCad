"""Servo arm - pushrod - control horn kinematics (rule RMN-LNK-001). Deterministic, 3D, flags only.

Model: the control surface rotates about the hinge axis (point Pa, unit axis a); its horn hole H sits at radius r_h from that axis. The servo arm
(length La) rotates about the shaft (pivot S, unit axis n); its tip A(theta) lies on a circle in the plane normal to n. A rigid pushrod of fixed length
Lr joins A and H. For every requested deflection delta the closed-form 3D constraint |A(theta) - H(delta)| = Lr is solved for the servo angle theta
(two roots; the one continuous from neutral is taken). Where no root exists the linkage BINDS.

  * pushrod angle = angle between the pushrod and the direction of motion of the point it pushes (arm tip, horn hole); 0 = ideal push, the rule limits it;
  * servo rotation = |theta| needed, against the servo's rotation each side minus the reserve;
  * neutral: the arm is set perpendicular to the pushrod at neutral when the geometry allows (the usual best practice), else it points at the horn.

No structural claim: the rod, arm and horn are not loaded or sized for strength here; clearance of the rod to the structure is not checked.
"""
from __future__ import annotations

import math

import numpy as np

from . import RemainingError

EPS = 1e-9


def _unit(v, what: str) -> np.ndarray:
    v = np.asarray(v, float)
    n = float(np.linalg.norm(v))
    if n < EPS:
        raise RemainingError("LINKAGE_BAD_INPUT", f"{what} is a zero vector.", "Give a direction such as [0, 1, 0].")
    return v / n


def _vec(v, what: str) -> np.ndarray:
    try:
        a = np.asarray(v, float)
        if a.shape != (3,) or not np.all(np.isfinite(a)):
            raise ValueError
        return a
    except (TypeError, ValueError):
        raise RemainingError("LINKAGE_BAD_INPUT", f"{what} must be three numbers [x, y, z] in mm.", "Example: [0, 0, -12].")


def rotate_about(p: np.ndarray, point: np.ndarray, axis: np.ndarray, deg: float) -> np.ndarray:
    """Rodrigues rotation of p about the line (point, axis) by deg (right-hand rule)."""
    t = math.radians(deg)
    v = p - point
    return point + v * math.cos(t) + np.cross(axis, v) * math.sin(t) + axis * float(np.dot(axis, v)) * (1 - math.cos(t))


def _solve_theta(S, n, La, e1, e2, H, Lr, prev):
    """Servo angle (rad) putting the arm tip at distance Lr from H; None if unreachable. Picks the root nearest `prev`."""
    d = H - S
    p, q = float(np.dot(e1, d)), float(np.dot(e2, d))
    k = (La * La + float(np.dot(d, d)) - Lr * Lr) / (2.0 * La)
    R = math.hypot(p, q)
    if R < EPS or abs(k) > R * (1 + 1e-12):
        return None
    phi, dl = math.atan2(q, p), math.acos(max(-1.0, min(1.0, k / R)))
    best, bd = None, None
    for t in (phi + dl, phi - dl):
        t = (t + math.pi) % (2 * math.pi) - math.pi
        dist = abs((t - prev + math.pi) % (2 * math.pi) - math.pi)
        if bd is None or dist < bd - 1e-12:
            best, bd = t, dist
    return best


def _angle_off(r: np.ndarray, t: np.ndarray) -> float:
    """Angle (deg, 0..90) between the rod direction r and the motion direction t (0 = rod pushes straight along the motion)."""
    c = abs(float(np.dot(r, t)))
    return math.degrees(math.acos(max(0.0, min(1.0, c))))


def neutral_arm_tip(S, n, La, H0):
    """Arm tip at neutral: perpendicular to the pushrod when the arm is shorter than the in-plane distance to the horn hole, else pointing at the horn.
    Returns (A0, perpendicular_ok)."""
    d0 = H0 - S
    d0p = d0 - float(np.dot(d0, n)) * n
    L = float(np.linalg.norm(d0p))
    if L < EPS:
        raise RemainingError("LINKAGE_DEGENERATE", "The horn hole lies on the servo shaft axis, so the arm direction is undefined.", "Move the servo or the horn so the horn hole is off the shaft axis.")
    e1 = d0p / L
    e2 = np.cross(n, e1)
    if L >= La * (1 + 1e-9):
        phi = math.acos(La / L)
        return S + La * (math.cos(phi) * e1 + math.sin(phi) * e2), True
    return S + La * e1, False


def analyse(*, servo_pivot, shaft_axis, arm_length_mm: float, horn_hole, hinge_point, hinge_axis, deflection_deg: float, rules,
            arm_tip=None, rod_length_mm: float | None = None) -> dict:
    """Sweep the control surface through +/- deflection_deg and return the table and the derived numbers. `rules` = RmnLinkage."""
    S, n = _vec(servo_pivot, "servo_pivot"), _unit(shaft_axis, "shaft_axis")
    H0, Pa, a = _vec(horn_hole, "horn_hole"), _vec(hinge_point, "hinge_point"), _unit(hinge_axis, "hinge_axis")
    La = float(arm_length_mm)
    if not (La > 0) or not (0 < float(deflection_deg) <= 90):
        raise RemainingError("LINKAGE_BAD_INPUT", "arm_length_mm must be positive and deflection_deg between 0 and 90.", "Typical: arm 12 mm, deflection 25 deg.")
    perp_ok = True
    if arm_tip is not None:
        A0 = _vec(arm_tip, "arm_tip")
        dA = A0 - S
        if abs(float(np.dot(dA, n))) > 1e-6 or abs(float(np.linalg.norm(dA)) - La) > 1e-6:
            raise RemainingError("LINKAGE_BAD_INPUT", "arm_tip is not on the arm circle (distance arm_length_mm from the pivot, in the plane normal to the shaft).", "Leave arm_tip out to let the neutral position be chosen.")
    else:
        A0, perp_ok = neutral_arm_tip(S, n, La, H0)
    Lr = float(np.linalg.norm(A0 - H0))
    if rod_length_mm is not None and abs(float(rod_length_mm) - Lr) > 1e-6:
        raise RemainingError("LINKAGE_ROD_LENGTH", f"The given rod length {rod_length_mm:g} mm does not join arm tip and horn hole at neutral (distance {Lr:.2f} mm).",
                             "Leave rod_length_mm out (it is derived) or move the pivot.")
    e1 = (A0 - S) / La
    e2 = np.cross(n, e1)
    r_h = float(np.linalg.norm((H0 - Pa) - float(np.dot(H0 - Pa, a)) * a))
    if r_h < EPS:
        raise RemainingError("LINKAGE_DEGENERATE", "The horn hole lies on the hinge axis: it would not move.", "Put the horn hole off the hinge axis.")
    step = float(rules.sweep_step_deg)
    nsteps = int(math.floor(deflection_deg / step + 1e-9))
    deltas = sorted({0.0, float(deflection_deg), -float(deflection_deg), *[k * step for k in range(-nsteps, nsteps + 1)]})
    rows, prev, bind = [], 0.0, []
    # sweep outward from neutral on each side so the root stays continuous
    order = [d for d in deltas if d >= 0] + [d for d in reversed(deltas) if d < 0]
    by: dict[float, dict] = {}
    first_neg = next((x for x in order if x < 0), None)
    for d in order:
        if d == first_neg:
            prev = 0.0      # restart the negative branch from neutral
        H = rotate_about(H0, Pa, a, d)
        th = _solve_theta(S, n, La, e1, e2, H, Lr, prev)
        if th is None:
            by[d] = {"deflection_deg": round(d, 3), "servo_deg": None, "arm_angle_deg": None, "horn_angle_deg": None, "bind": True}
            bind.append(d)
            continue
        prev = th
        A = S + La * (math.cos(th) * e1 + math.sin(th) * e2)
        rod = H - A
        rn = float(np.linalg.norm(rod))
        r = rod / rn
        t_arm = -math.sin(th) * e1 + math.cos(th) * e2
        v_h = np.cross(a, H - Pa)
        v_h = v_h / max(float(np.linalg.norm(v_h)), EPS)
        by[d] = {"deflection_deg": round(d, 3), "servo_deg": round(math.degrees(th), 3), "arm_angle_deg": round(_angle_off(r, t_arm), 3),
                 "horn_angle_deg": round(_angle_off(r, v_h), 3), "bind": False}
    rows = [by[d] for d in deltas]
    ok_rows = [r for r in rows if not r["bind"]]
    max_servo = max((abs(r["servo_deg"]) for r in ok_rows), default=None)
    max_arm = max((r["arm_angle_deg"] for r in ok_rows), default=None)
    max_horn = max((r["horn_angle_deg"] for r in ok_rows), default=None)
    lim = float(rules.servo_max_rotation_deg)

    def reach(sign: float) -> float:
        """Largest deflection (deg, step 0.5, up to 90) in this direction that stays reachable within the servo rotation limit."""
        prev_, last = 0.0, 0.0
        for k in range(1, 181):
            d = sign * 0.5 * k
            th = _solve_theta(S, n, La, e1, e2, rotate_about(H0, Pa, a, d), Lr, prev_)
            if th is None or abs(math.degrees(th)) > lim:
                break
            prev_, last = th, abs(d)
        return last
    return {"arm_length_mm": La, "horn_radius_mm": round(r_h, 3), "rod_length_mm": round(Lr, 3), "neutral_perpendicular": perp_ok,
            "arm_tip_neutral_mm": [round(float(v), 3) for v in A0], "lever_ratio": round(La / r_h, 4),
            "requested_deflection_deg": float(deflection_deg), "rows": rows, "bind_at_deg": [round(b, 3) for b in bind],
            "max_servo_deg": None if max_servo is None else round(max_servo, 3), "max_arm_angle_deg": max_arm, "max_horn_angle_deg": max_horn,
            "achievable_deflection_deg": {"plus": reach(+1.0), "minus": reach(-1.0)},
            "servo_limit_deg": lim}


def evaluate(res: dict, rules, *, horn_edge: dict | None = None, arm_zone_half_mm: float | None = None) -> list[dict]:
    """Findings (status PASS / WARN / FAIL, code, message, hint, rule_id) for an `analyse` result. Flags only."""
    rid = rules.rule_id
    out: list[dict] = []

    def add(check, status, code, message, hint=""):
        out.append({"check": f"linkage.{check}", "status": status, "code": code, "message": message, "hint": hint, "rule_id": rid})
    La, rh, Lr = res["arm_length_mm"], res["horn_radius_mm"], res["rod_length_mm"]
    d = res["requested_deflection_deg"]
    if res["bind_at_deg"]:
        add("bind", "FAIL", "LINKAGE_BIND", f"The pushrod cannot reach the horn hole at {', '.join(f'{b:+.1f}' for b in res['bind_at_deg'])} deg deflection: the linkage binds (arm {La:g} mm, horn radius {rh:.1f} mm, rod {Lr:.1f} mm).",
            "Use a longer rod / move the servo pivot closer, or reduce the throw.")
    else:
        add("bind", "PASS", "LINKAGE_FREE", f"The linkage reaches every deflection up to +/-{d:g} deg without binding.")
    ms, lim, rsv = res["max_servo_deg"], res["servo_limit_deg"], float(rules.min_servo_reserve_pct)
    if ms is not None:
        usable = lim * (1 - rsv / 100.0)
        if ms > lim:
            add("servo_rotation", "FAIL", "SERVO_ROTATION_EXCEEDED", f"Full throw needs {ms:.1f} deg of servo rotation each side; the servo gives {lim:g} deg. Achievable deflection: +{res['achievable_deflection_deg']['plus']:g} / -{res['achievable_deflection_deg']['minus']:g} deg.",
                "Use a longer arm, a smaller horn radius or accept less throw.")
        elif ms > usable:
            add("servo_rotation", "WARN", "SERVO_RESERVE_LOW", f"Full throw needs {ms:.1f} deg of servo rotation; only {100 * (1 - ms / lim):.0f} % of the {lim:g} deg is spare (rule keeps {rsv:g} %).",
                "Use a longer arm or a smaller horn radius to keep reserve for trim.")
        else:
            add("servo_rotation", "PASS", "SERVO_ROTATION_OK", f"Full throw needs {ms:.1f} deg of servo rotation of {lim:g} deg available ({100 * (1 - ms / lim):.0f} % spare, rule {rsv:g} %).")
    lm = float(rules.max_pushrod_angle_deg)
    worst = max((x for x in (res["max_arm_angle_deg"], res["max_horn_angle_deg"]) if x is not None), default=None)
    if worst is not None:
        msg = f"Pushrod angle off the push direction: {res['max_arm_angle_deg']:.1f} deg at the servo arm, {res['max_horn_angle_deg']:.1f} deg at the horn (limit {lm:g} deg)."
        if worst > lm:
            add("pushrod_angle", "FAIL", "PUSHROD_ANGLE_EXCEEDED", msg, "Move the servo pivot so the rod is closer to perpendicular to the arm and the horn, or lengthen the rod.")
        else:
            add("pushrod_angle", "PASS", "PUSHROD_ANGLE_OK", msg)
    if not res["neutral_perpendicular"]:
        add("neutral", "WARN", "NEUTRAL_NOT_PERPENDICULAR", f"The arm ({La:g} mm) is longer than the in-plane distance to the horn hole, so it cannot be perpendicular to the rod at neutral; it points at the horn instead.",
            "Move the servo pivot farther from the horn hole or use a shorter arm.")
    if rh < float(rules.min_horn_radius_mm):
        add("horn_radius", "WARN", "HORN_RADIUS_SMALL", f"The horn hole is {rh:.1f} mm from the hinge axis (rule minimum {rules.min_horn_radius_mm:g} mm): little leverage and a high holding force at the servo.", "Use a taller horn or a lower hole.")
    else:
        add("horn_radius", "PASS", "HORN_RADIUS_OK", f"The horn hole is {rh:.1f} mm from the hinge axis (rule minimum {rules.min_horn_radius_mm:g} mm).")
    ratio = La / rh
    if ratio > float(rules.max_arm_to_horn_ratio):
        add("arm_ratio", "WARN", "ARM_HORN_RATIO_HIGH", f"Arm / horn radius = {ratio:.2f} (rule maximum {rules.max_arm_to_horn_ratio:g}): coarse resolution, the servo travel is far larger than the surface travel needs.", "Use a shorter arm.")
    if Lr < float(rules.min_rod_length_mm):
        add("rod_length", "WARN", "ROD_SHORT", f"The pushrod is {Lr:.1f} mm between the arm tip and the horn hole (rule minimum {rules.min_rod_length_mm:g} mm): the angles change fast over the sweep.", "Move the servo farther from the horn.")
    if arm_zone_half_mm is not None:
        if La > arm_zone_half_mm + 1e-9:
            add("arm_zone", "FAIL", "ARM_OUTSIDE_KEEPOUT", f"The {La:g} mm arm sweeps a circle of radius {La:g} mm but the servo arm keep-out zone allows {arm_zone_half_mm:g} mm from the shaft.", "Use a shorter arm or enlarge the keep-out zone in the component rule.")
        else:
            add("arm_zone", "PASS", "ARM_IN_KEEPOUT", f"The {La:g} mm arm sweep circle fits the {arm_zone_half_mm:g} mm keep-out zone half size.")
    if horn_edge is not None:
        e, need, d_ = horn_edge["edge_mm"], horn_edge["need_mm"], horn_edge["rule_id"]
        if e + 1e-9 < need:
            add("horn_edge", "WARN", "HORN_EDGE_DISTANCE", f"The horn hole centre is {e:.1f} mm from the free end of the horn; the printed-material edge-distance rule {d_} asks {need:.1f} mm. The hole could tear out.",
                "Make the horn taller or move the hole nearer the surface (JNT-HRN-001).")
        else:
            add("horn_edge", "PASS", "HORN_EDGE_OK", f"The horn hole centre is {e:.1f} mm from the free end (edge-distance rule {d_} asks {need:.1f} mm).")
    return out


def arm_options(inputs: dict, rules) -> list[dict]:
    """Evaluate every stocked arm length (arm_length_options_mm) for the same layout; returns a table sorted by arm length."""
    table = []
    for La in sorted(rules.arm_length_options_mm):
        try:
            res = analyse(arm_length_mm=La, rules=rules, **inputs)
            fs = evaluate(res, rules)
            worst = "FAIL" if any(f["status"] == "FAIL" for f in fs) else "WARN" if any(f["status"] == "WARN" for f in fs) else "PASS"
            table.append({"arm_length_mm": La, "status": worst, "max_servo_deg": res["max_servo_deg"], "max_pushrod_angle_deg": max(
                (x for x in (res["max_arm_angle_deg"], res["max_horn_angle_deg"]) if x is not None), default=None), "rod_length_mm": res["rod_length_mm"],
                "codes": [f["code"] for f in fs if f["status"] != "PASS"]})
        except RemainingError as e:
            table.append({"arm_length_mm": La, "status": "FAIL", "max_servo_deg": None, "max_pushrod_angle_deg": None, "rod_length_mm": None, "codes": [e.code]})
    return table


def planar_layout(horn_radius_mm: float, servo_distance_mm: float, servo_height_mm: float | None = None) -> dict:
    """What-if layout in the plane normal to the hinge axis (Y): hinge axis through the origin, horn hole straight below it at neutral, servo shaft
    parallel to the hinge axis `servo_distance_mm` forward (-X) of it at height servo_height_mm (default: level with the horn hole)."""
    h = -float(horn_radius_mm) if servo_height_mm is None else float(servo_height_mm)
    return {"servo_pivot": [-float(servo_distance_mm), 0.0, h], "shaft_axis": [0.0, 1.0, 0.0], "horn_hole": [0.0, 0.0, -float(horn_radius_mm)],
            "hinge_point": [0.0, 0.0, 0.0], "hinge_axis": [0.0, 1.0, 0.0]}


def generator_findings(rs, hinge_a, hinge_b, horn_hole, servo: dict, deflection_deg: float, horn_params=None, material_id: str | None = None) -> list[dict]:
    """Advisory kinematic findings for the control-surface generators (print and composite / foam), for the servo installed in the wing.

    The servo shaft is taken vertical (the component rule's arm sweep zone lies above the body, so the arm turns in the horizontal plane), the pivot is the
    centre of that zone and the arm is the rule's default arm (RMN-LNK-001): the user's real arm is not known to the generator. Because of those defaults a
    FAIL is reported as WARN here (the release gate must not block on an assumed arm); the Linkage tool shows the real status for the real arm.
    Returns [] when the rule set has no remaining.yaml. Never changes geometry."""
    rm = getattr(rs, "remaining", None)
    if rm is None or not servo or not servo.get("arm_point_mm"):
        return []
    R = rm.linkage
    layout = {"servo_pivot": servo["arm_point_mm"], "shaft_axis": [0.0, 0.0, 1.0], "horn_hole": [float(v) for v in horn_hole],
              "hinge_point": [float(v) for v in hinge_a], "hinge_axis": [float(b - a) for a, b in zip(hinge_a, hinge_b)]}
    try:
        res = analyse(arm_length_mm=R.servo_arm_length_mm, deflection_deg=deflection_deg, rules=R, **layout)
    except RemainingError as e:
        return [{"check": "linkage.kinematics", "status": "WARN", "code": e.code, "message": f"Linkage kinematics could not be evaluated: {e.message}", "hint": e.hint, "rule_id": R.rule_id}]
    edge = None
    if horn_params is not None and material_id:
        ed = next((e for e in rs.joints.edge_distance_rules if e.material == material_id), None)
        if ed is not None:
            edge = {"edge_mm": float(horn_params.horn_width_mm) / 2,   # hole centred in the full-round tip (generate/horn.py)
                     "need_mm": ed.min_edge_distance_diameters * float(horn_params.hole_diameter_mm), "rule_id": ed.rule_id}
    fs = evaluate(res, R, horn_edge=edge)
    out = [{"check": "linkage.kinematics", "status": "PASS", "code": "LINKAGE_SUMMARY", "rule_id": R.rule_id, "hint": "",
            "message": f"Kinematic check with the rule default {R.servo_arm_length_mm:g} mm arm and a vertical servo shaft at the centre of the arm sweep zone: horn hole {res['horn_radius_mm']:.1f} mm from the hinge axis, "
                       f"kinematic pushrod length {res['rod_length_mm']:.1f} mm (arm tip to horn hole at neutral; the CAD pushrod part ends at the arm sweep centre), "
                       f"servo rotation {res['max_servo_deg'] if res['max_servo_deg'] is not None else float('nan'):.1f} deg of {R.servo_max_rotation_deg:g} deg at +/-{deflection_deg:g} deg surface deflection."}]
    for f in fs:
        if f["status"] == "FAIL":
            f = {**f, "status": "WARN", "message": "Advisory (assumed arm and servo orientation): " + f["message"]}
        out.append(f)
    return out


def generator_rod_length(rs, hinge_a, hinge_b, horn_hole, servo: dict, deflection_deg: float) -> tuple[float, str]:
    """Centre-to-centre pushrod length the generators need, from the linkage geometry: the kinematic arm-tip-to-horn-hole length at neutral
    (rule default arm RMN-LNK-001, vertical shaft at the arm sweep centre, as generator_findings), or the straight arm-sweep-centre to horn
    hole distance when there is no remaining.yaml or the kinematics cannot be solved. Returns (length_mm, how it was obtained)."""
    straight = float(np.linalg.norm(np.asarray(servo["arm_point_mm"], float) - np.asarray(horn_hole, float)))
    rm = getattr(rs, "remaining", None)
    if rm is None:
        return straight, "straight line from the servo arm sweep centre to the horn hole"
    R = rm.linkage
    try:
        res = analyse(arm_length_mm=R.servo_arm_length_mm, deflection_deg=deflection_deg, rules=R, servo_pivot=servo["arm_point_mm"], shaft_axis=[0.0, 0.0, 1.0],
                      horn_hole=[float(v) for v in horn_hole], hinge_point=[float(v) for v in hinge_a], hinge_axis=[float(b - a) for a, b in zip(hinge_a, hinge_b)])
    except RemainingError:
        return straight, "straight line from the servo arm sweep centre to the horn hole (the linkage kinematics could not be solved)"
    return float(res["rod_length_mm"]), f"arm tip to horn hole at neutral with the {R.servo_arm_length_mm:g} mm rule arm ({R.rule_id})"
