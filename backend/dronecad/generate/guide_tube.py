"""Pushrod guide-tube channel in printed wings (rule RMN-PGT-001, remaining.yaml pushrod_guide_tube).

The pushrod runs from the servo arm (inside the servo pocket) to the control horn (below the control surface). Inside the wing it runs
in a bought guide tube bonded into a printed channel. First principles:
  1. The tube must pass the pushrod: tube inner diameter >= pushrod diameter + 2 x rod clearance, else GUIDE_TUBE_TOO_SMALL (loud).
  2. The channel is the tube outer diameter + 2 x channel clearance, cut along the straight line from the arm point to where that line
     leaves the wing (the exit through the skin); only the part of the line that lies inside the wing is a channel.
  3. A printed channel needs wall around it: everywhere except the exit stretch (where the line naturally approaches the skin) the
     distance from the channel axis to the wing surface must be at least channel radius + min_wall_mm, and it must clear the spar tube.
  4. An arm outside the skin (it pokes through the hatch-cover slot) means an external pushrod: no channel, PASS finding saying so.
  5. Channels are straight. A path that leaves and re-enters the wing would need a bent tube (min_bend_radius_mm); it is NOT routed: the
     design gets a FAIL finding and no channel (never a silent change).
Rule-checked only: no friction, buckling or stiffness analysis.
"""
from __future__ import annotations

import numpy as np

from .model import Feature, Finding, GenerationError, GenJoint, GenPart

STEP_MM = 1.0           # sampling step along the path (resolution of the fit check, not an engineering value)
MIN_EXIT_SIN = 0.1      # geometry only: a grazing exit is treated as if it left at ~6 deg, so the thin exit stretch is at most 10 x (channel radius + wall)


def guide_tube_rule(rs, where: str):
    rm = getattr(rs, "remaining", None)
    g = getattr(rm, "pushrod_guide_tube", None) if rm is not None else None
    if g is None:
        raise GenerationError("GUIDE_TUBE_RULE_MISSING", f"{where}: a pushrod is generated but rule set {rs.ruleset_id} has no pushrod_guide_tube rule "
                              "(RMN-PGT-001), so its guide-tube channel cannot be sized.",
                              "Add pushrod_guide_tube to config/rules/remaining.yaml through the rule approval flow (a placeholder copy is shipped).")
    return g


def _box_exit(a, b, box) -> float:
    """Parameter t in [0, 1] where the segment a->b leaves the axis-aligned box [[x0,y0,z0],[x1,y1,z1]] (0 when a is outside it)."""
    lo, hi = np.asarray(box[0], float), np.asarray(box[1], float)
    if not np.all((a >= lo - 1e-9) & (a <= hi + 1e-9)):
        return 0.0
    d = b - a
    t = 1.0
    for k in range(3):
        if abs(d[k]) > 1e-12:
            t = min(t, ((hi[k] if d[k] > 0 else lo[k]) - a[k]) / d[k])
    return max(0.0, float(t))


def plan_guide_tube(rs, mesh, arm_point, horn_point, rod_d: float, where: str, spar=None, pocket=None) -> dict:
    """Decide the straight channel. rod_d = the largest diameter that must pass the tube (the wire, or the leading eye of a printed pushrod). Returns {status: ok | fail, start, end, length_mm, channel_r_mm, message, rule ...}.
    spar = (p0, p1, radius incl. clearance) of the spar tube or None; pocket = the servo pocket box: the tube starts where the line
    leaves it (the pocket is open already, and the servo itself is not cut)."""
    g = guide_tube_rule(rs, where)
    if g.tube_inner_diameter_mm < rod_d + 2 * g.rod_clearance_mm - 1e-9:
        raise GenerationError("GUIDE_TUBE_TOO_SMALL", f"{where}: the guide tube bore {g.tube_inner_diameter_mm:g} mm ({g.rule_id}) does not pass the {rod_d:g} mm pushrod "
                              f"with {g.rod_clearance_mm:g} mm clearance each side.", f"Raise tube_inner_diameter_mm in {g.rule_id} (remaining.yaml) through the rule approval flow.")
    a0, b = np.asarray(arm_point, float), np.asarray(horn_point, float)
    a = a0 + (b - a0) * (_box_exit(a0, b, pocket) if pocket is not None else 0.0)
    L = float(np.linalg.norm(b - a))
    rc = g.tube_outer_diameter_mm / 2 + g.channel_clearance_mm
    wall = float(g.min_wall_mm)
    base = {"rule_id": g.rule_id, "rule_version": g.version, "channel_r_mm": round(rc, 3), "tube": g}
    if L < 1.0:
        return {**base, "status": "fail", "message": f"{where}: the servo arm and the horn are at the same point; no guide tube path."}
    n = max(2, int(np.ceil(L / STEP_MM)) + 1)
    ts = np.linspace(0.0, 1.0, n)
    pts = a + np.outer(ts, b - a)
    inside = mesh.contains(pts)
    runs, cur = [], None
    for k, v in enumerate(inside):
        if v and cur is None:
            cur = k
        elif not v and cur is not None:
            runs.append((cur, k - 1)); cur = None
    if cur is not None:
        runs.append((cur, n - 1))
    if not runs or runs[0][0] != 0:
        return {**base, "status": "external", "message": f"{where}: the servo arm sits outside the wing skin (through the hatch-cover arm slot), so the pushrod runs "
                f"outside the skin and needs no guide tube channel ({g.rule_id})."}
    if len(runs) > 1:
        return {**base, "status": "fail", "message": f"{where}: the straight pushrod line leaves the wing and enters it again ({len(runs)} stretches inside); "
                f"a guide tube would need a bend (min bend radius {g.min_bend_radius_mm:g} mm, {g.rule_id}) and bent channels are not generated."}
    k1 = runs[0][1]
    if k1 >= n - 1:
        return {**base, "status": "fail", "message": f"{where}: the pushrod line never leaves the wing before the horn; the horn must be reachable outside the skin."}
    import trimesh
    sd = trimesh.proximity.signed_distance(mesh, pts[: k1 + 1])          # > 0 inside the wing
    need = rc + wall
    thin = sd < need - 1e-6
    # the exit stretch: where the line approaches the skin it leaves through, the wall shrinks naturally. Its length follows from the
    # angle between the line and that skin: need / sin(angle) (grazing exits capped at MIN_EXIT_SIN, i.e. an open groove at most that long)
    u = (b - a) / L
    _, _, tri = trimesh.proximity.closest_point(mesh, pts[k1:k1 + 1])
    sin_a = max(abs(float(np.dot(u, mesh.face_normals[int(tri[0])]))), MIN_EXIT_SIN)
    allow = need / sin_a
    k_exit = k1
    while k_exit > 0 and thin[k_exit - 1] and (k1 - (k_exit - 1)) * L / (n - 1) <= allow + STEP_MM:
        k_exit -= 1
    bad = [k for k in range(0, k_exit) if thin[k]]
    if bad:
        k = bad[0]
        p = pts[k]
        return {**base, "status": "fail", "message": f"{where}: at span {p[1]:.0f} mm the guide tube channel (radius {rc:.2f} mm) leaves only {max(sd[k] - rc, 0):.2f} mm of wall "
                f"to the skin; {wall:g} mm is needed ({g.rule_id}).", "location_mm": [round(float(v), 1) for v in p]}
    end = a + (b - a) * float(ts[k1])
    if spar is not None:
        s0, s1, sr = np.asarray(spar[0], float), np.asarray(spar[1], float), float(spar[2])
        dmin = _seg_seg(a, end, s0, s1)
        if dmin < sr + rc + wall - 1e-6:
            return {**base, "status": "fail", "message": f"{where}: the guide tube channel passes {dmin:.1f} mm from the spar tube axis; {sr + rc + wall:.1f} mm is needed "
                    f"(spar bore + channel + {wall:g} mm wall, {g.rule_id})."}
    # past the exit the channel runs on until the far edge of the rod / tube clears the sloping skin (radius / sin(exit angle)), never past the horn
    over = min(float(np.linalg.norm(b - end)), rc / sin_a + 1.0)
    return {**base, "status": "ok", "start": a.tolist(), "end": end.tolist(), "length_mm": round(float(np.linalg.norm(end - a)), 1), "over_mm": round(over, 2),
            "message": f"{where}: straight guide tube {g.tube_outer_diameter_mm:g}/{g.tube_inner_diameter_mm:g} mm, {float(np.linalg.norm(end - a)):.0f} mm long "
                       f"from the servo pocket to where the pushrod leaves the skin, in a {2 * rc:.2f} mm channel with at least {wall:g} mm of wall ({g.rule_id}); "
                       f"no bend needed (min bend radius {g.min_bend_radius_mm:g} mm)."}


def _seg_seg(p1, q1, p2, q2) -> float:
    """Shortest distance between two segments (sampled finely; deterministic)."""
    ts = np.linspace(0, 1, 201)
    A = p1 + np.outer(ts, q1 - p1)
    B = p2 + np.outer(ts, q2 - p2)
    d = np.linalg.norm(A[:, None, :] - B[None, :, :], axis=2)
    return float(d.min())


def build_guide_tube(parts: list[GenPart], rs, plan: dict, host_filter, part_no: str, label: str, cut_tool_fn) -> GenPart | None:
    """Cut the channel from every printed host part it crosses and add the bought tube (cut to length). Returns the tube part."""
    import cadquery as cq
    g = plan["tube"]
    a, e = np.asarray(plan["start"], float), np.asarray(plan["end"], float)
    d = e - a
    L = float(np.linalg.norm(d))
    u = d / L
    over = float(plan.get("over_mm", 1.0))                               # past the exit, so the channel breaks through the sloping skin cleanly
    chan = cq.Solid.makeCylinder(plan["channel_r_mm"], L + over, cq.Vector(*map(float, a)), cq.Vector(*map(float, u)))
    hosts = []
    for p in parts:
        if not host_filter(p):
            continue
        bb = p.shape.BoundingBox()
        cb = chan.BoundingBox()
        if bb.xmax < cb.xmin or cb.xmax < bb.xmin or bb.ymax < cb.ymin or cb.ymax < bb.ymin or bb.zmax < cb.zmin or cb.zmax < bb.zmin:
            continue
        v0 = p.shape.Volume()
        new = cut_tool_fn(p.shape, chan, f"the pushrod guide tube channel in {p.part_no}")
        if v0 - new.Volume() > 1e-3:
            p.shape = new
            p.features.append(Feature("guide_tube_channel", g.rule_id, g.version, {"diameter_mm": round(2 * plan["channel_r_mm"], 2), "tube_od_mm": g.tube_outer_diameter_mm,
                                                                                    "length_mm": plan["length_mm"]}, [round(float(v), 2) for v in (a + e) / 2]))
            hosts.append(p.part_no)
    if not hosts:
        return None
    ro, ri = g.tube_outer_diameter_mm / 2, g.tube_inner_diameter_mm / 2
    tube = cq.Solid.makeCylinder(ro, L, cq.Vector(*map(float, a)), cq.Vector(*map(float, u))).cut(
        cq.Solid.makeCylinder(ri, L + 2, cq.Vector(*map(float, a - u)), cq.Vector(*map(float, u))))
    m = rs.material(g.tube_material)
    vol_m3 = np.pi * ((ro / 1000) ** 2 - (ri / 1000) ** 2) * (L / 1000)
    tp = GenPart(part_no, f"Pushrod guide tube {g.tube_outer_diameter_mm:g}/{g.tube_inner_diameter_mm:g} mm for {label}, cut to {L:.0f} mm", "guide_tube", tube, m.id, "purchased",
                 standard=True, features=[Feature("guide_tube", g.rule_id, g.version, {"length_mm": round(L, 1), "outer_diameter_mm": g.tube_outer_diameter_mm,
                                                                                      "inner_diameter_mm": g.tube_inner_diameter_mm, "cut_to_length": True})],
                 mass_kg=vol_m3 * m.density_kg_m3, mass_note=f"Tube volume x {m.id} density ({g.rule_id})", material_rule_id=m.rule_id)
    for h in hosts:
        tp.joints.append(GenJoint("guide_tube_bonded", h, part_no, g.rule_id, g.version, params={"length_mm": round(L, 1)}, method="bond"))
    parts.append(tp)
    return tp


def guide_tube_finding(plan: dict, part_no: str | None, loc=None) -> Finding:
    ok = plan["status"] in ("ok", "external")
    return Finding("linkage.guide_tube", "PASS" if ok else "FAIL", plan["message"] + ("" if ok else " No guide tube channel was generated."),
                   plan["rule_id"], plan["rule_version"], part_no, plan.get("location_mm") or loc,
                   "" if ok else "Move the servo or the control surface so the pushrod runs straight inside the wing to its exit, or change the rule through the approval flow.")
