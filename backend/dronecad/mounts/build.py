"""Geometry of one mount, built in its LOCAL frame and moved to the aircraft frame (mm).

Local frame: origin = centre of the mount's host face, +Z = away from the host (motor: toward the propeller; gear: toward the wheel),
+X = along the arm toward the body (motor) or the arm_dir hint, Y = Z x X. The printed part is a solid CadQuery shape; nothing here reads or
changes an uploaded model. Every feature carries its rule id; every size lists the rule that set it ("contributions").

Motor mount: round plate with the entered bolt pattern (clearance holes, screw-head pockets on the host side, centre bore), edge
distances from the joints edge-distance rule of the material, then either
  * tube_clamp: a bridge from the plate to a split clamp saddle that grips the arm tube. The saddle starts beyond the screw pockets
    (plus the tool-access clearance) so every motor screw is reachable from below; the tube ENDS inside the saddle (blind bore), and
  * flange: the plate grows to take the host bolt pattern; host bolts must keep a gap from the motor pockets and must not hide under the can.
Gear mount: a flat pad with the host bolt pattern and a blind socket for the leg tube with one cross retention screw.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import cadquery as cq
import numpy as np

from dronecad.generate import geom
from dronecad.generate.design import solid_mass
from dronecad.generate.model import Feature
from dronecad.rules.cr_common import require_mounts

from . import MountError
from .convex import Box, Revolve, cylinder, disc
from .inputs import r1, rl
from .request import frame_of

CAP_STOCK = "stocked screw length"


@dataclass
class Built:
    item: dict
    shape_local: object
    shape: object                                    # world frame
    t_mm: float
    contributions: list = field(default_factory=list)
    features: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    hardware: list = field(default_factory=list)      # bought-in rows (screws, nuts)
    info: dict = field(default_factory=dict)
    mass_kg: float = 0.0
    mass_note: str = ""
    frame: tuple = ()                                 # (x, y, z, origin) in the aircraft frame


def _f(check, status, message, rule, fix="", details=None):
    return {"check": check, "status": status, "rule_id": rule.rule_id if rule else None, "rule_version": rule.version if rule else None,
            "message": message, "suggested_fix": fix, "details": details or {}}


def pattern_points(pat: dict, rot_deg: float = 0.0) -> list[tuple[float, float]]:
    rot = math.radians(rot_deg)
    if pat["type"] == "circle":
        r, n = pat["pcd_mm"] / 2.0, pat["count"]
        return [(r * math.cos(rot + 2 * math.pi * k / n), r * math.sin(rot + 2 * math.pi * k / n)) for k in range(n)]
    a, b = pat["a_mm"] / 2.0, pat["b_mm"] / 2.0
    pts = [(a, b), (-a, b), (-a, -b), (a, -b)]
    c, s = math.cos(rot), math.sin(rot)
    return [(x * c - y * s, x * s + y * c) for x, y in pts]


def edge_distance(rs, mf, material_id: str, d: float):
    """(distance from a hole centre to a free edge, rule, min spacing factor): the joints.yaml edge-distance rule of the material, else MNT-MOT-001's fallback."""
    ed = next((e for e in rs.joints.edge_distance_rules if e.material == material_id), None)
    if ed is not None:
        return ed.min_edge_distance_diameters * d, ed, ed.min_spacing_diameters
    return mf.motor_mount.edge_distance_fallback_diameters * d, mf.motor_mount, 3.0


def pick_length(fast, need_min: float, need_max: float | None, given: float | None):
    """(length, how, fits). `given` (the user's own screw) is used as entered; otherwise the smallest stocked length >= need_min."""
    if given is not None:
        return given, "entered", given + 1e-9 >= need_min and (need_max is None or given <= need_max + 1e-9)
    L = next((x for x in fast.lengths_mm if x + 1e-9 >= need_min), None)
    if L is None:
        return max(fast.lengths_mm), "longest stocked (too short)", False
    return L, CAP_STOCK, need_max is None or L <= need_max + 1e-9


def screw_row(fast, L: float, qty: int, what: str, rule, nuts: int = 0) -> list[dict]:
    rows = [{"name": f"Screw {fast.standard} {fast.id.upper().replace('_', '.')} x {L:g}", "qty": qty, "mass_g_each": r1(fast.mass_g * L / fast.reference_length_mm, 3),
             "rule_id": fast.rule_id, "note": what, "role": "screw"}]
    if nuts:
        rows.append({"name": f"Hex nut ISO 4032 {fast.id.upper().replace('_', '.')}", "qty": nuts, "mass_g_each": fast.nut_mass_g, "rule_id": fast.rule_id, "note": what, "role": "nut"})
    return rows


def _cyl(r, h, x, y, z0, axis=(0, 0, 1)):
    return cq.Solid.makeCylinder(r, h, cq.Vector(x, y, z0), cq.Vector(*axis))


def _hex(af: float, depth: float, origin, normal, xdir=(1, 0, 0)):
    d_circ = af / math.cos(math.radians(30))
    return cq.Workplane(cq.Plane(origin=origin, xDir=xdir, normal=normal)).polygon(6, d_circ).extrude(depth).val()


def _cut(shape, *tools):
    for t in tools:
        shape = shape.cut(t)
    return shape


def _fuse(shape, other):
    return shape.fuse(other).clean()


def to_world(shape, origin, x, z):
    plane = cq.Plane(origin=tuple(map(float, origin)), xDir=tuple(map(float, x)), normal=tuple(map(float, z)))
    return shape.transformShape(plane.rG)


def _world_box(shape) -> list:
    bb = geom.exact_bbox(shape)
    return [r1(v) for v in bb]


# ---------------------------------------------------------------------------------------------------------------- motor
def build_motor(it: dict, rs, proc) -> Built:
    mf = require_mounts(rs)
    M, P, A, mm = it["motor"], it["prop"], it["attach"], mf.motor_mount
    fast = mf.fastener(M["screw"])
    mat = rs.material(it["material_id"])
    d = fast.thread_diameter_mm
    hole_r = d / 2 + proc.hole_clearance_mm
    pocket_r = fast.head_diameter_mm / 2 + mm.head_pocket_clearance_mm
    pocket_h = fast.head_height_mm + mm.head_pocket_clearance_mm
    pts = pattern_points(M["bolt_pattern"], M["bolt_rotation_deg"])
    reach = max(math.hypot(x, y) for x, y in pts)
    contrib, findings, feats = [], [], []
    cands = [(mm.plate_thickness_min_mm, mm.rule_id, "minimum plate thickness"),
             (mm.plate_thickness_per_can_diameter_ratio * M["can_diameter_mm"], mm.rule_id, f"{mm.plate_thickness_per_can_diameter_ratio:g} x can diameter {M['can_diameter_mm']:g} mm"),
             (pocket_h + mm.head_pocket_floor_mm, mm.rule_id, f"screw head pocket {pocket_h:g} mm + floor {mm.head_pocket_floor_mm:g} mm"),
             (proc.min_wall_thickness_mm, "PRC-PRINT-001", "minimum printed wall (processes.yaml)")]
    if A["type"] == "flange":
        cands.append((mf.flange.flange_thickness_min_mm, mf.flange.rule_id, "minimum flange thickness"))
    t, trule, twhat = max(cands, key=lambda c: c[0])
    contrib.append({"what": f"plate thickness {t:g} mm, governed by: {twhat}", "rule_id": trule, "mm": r1(t)})
    E0, edrule, sp_f = edge_distance(rs, mf, it["material_id"], d)
    E = max(E0, pocket_r + proc.min_wall_thickness_mm)
    contrib.append({"what": f"hole centre to plate edge {E:g} mm = max(edge distance {E0:g} mm, pocket radius {pocket_r:g} + wall {proc.min_wall_thickness_mm:g} mm)",
                    "rule_id": edrule.rule_id, "mm": r1(E)})
    host_pts, hole_h_r, head_h_r = [], 0.0, 0.0
    if A["type"] == "flange":
        hf = mf.fastener(A["host_screw"])
        hole_h_r = hf.thread_diameter_mm / 2 + proc.hole_clearance_mm
        head_h_r = hf.head_diameter_mm / 2 + proc.hole_clearance_mm
        host_pts = pattern_points(A["host_pattern"], 0.0)
    all_r = [math.hypot(x, y) for x, y in pts] + [math.hypot(x, y) + (E if False else 0) for x, y in host_pts]
    ed_host = edge_distance(rs, mf, it["material_id"], mf.fastener(A["host_screw"]).thread_diameter_mm)[0] if A["type"] == "flange" else 0.0
    Rp = max([math.hypot(x, y) + E for x, y in pts] + [math.hypot(x, y) + max(ed_host, head_h_r + proc.min_wall_thickness_mm) for x, y in host_pts])
    contrib.append({"what": f"plate radius {Rp:g} mm to the farthest hole plus its edge distance", "rule_id": mm.rule_id, "mm": r1(Rp)})
    # ---- centre bore
    bore_d = M["center_bore_mm"] if M["center_bore_mm"] else M["shaft_diameter_mm"] + 2 * mm.center_bore_clearance_mm
    contrib.append({"what": f"centre bore {bore_d:g} mm " + ("as entered" if M["center_bore_mm"] else f"= shaft {M['shaft_diameter_mm']:g} + 2 x {mm.center_bore_clearance_mm:g} mm"), "rule_id": mm.rule_id, "mm": r1(bore_d)})
    if bore_d / 2 + proc.min_wall_thickness_mm > min(math.hypot(x, y) for x, y in pts) - hole_r:
        findings.append(_f("mount.centre_bore", "FAIL", f"The centre bore (diameter {bore_d:g} mm) leaves less than the minimum wall {proc.min_wall_thickness_mm:g} mm to the nearest bolt hole.", mm,
                           "Enter the real centre bore of the motor (center_bore_mm) or a smaller shaft clearance; check the bolt pattern.", {"bore_mm": bore_d}))
    # ---- plate
    plate = _cyl(Rp, t, 0, 0, 0)
    bridge_ex = None
    contrib_clamp = []
    pinch = None
    if A["type"] == "tube_clamp":
        tc = mf.tube_clamp
        od = A["tube_od_mm"]
        bore_r = od / 2 + tc.bore_clearance_mm
        pf = mf.fastener(tc.pinch_fastener_id)
        ph_r = pf.thread_diameter_mm / 2 + proc.hole_clearance_mm
        e_p, _, sp_p = edge_distance(rs, mf, it["material_id"], pf.thread_diameter_mm)[0], None, edge_distance(rs, mf, it["material_id"], pf.thread_diameter_mm)[2]
        lip_t = 2 * ph_r + 2 * proc.min_wall_thickness_mm
        wall = max(tc.clamp_wall_mm, proc.min_wall_thickness_mm)
        Ws = 2 * bore_r + 2 * wall
        Hs = wall + 2 * bore_r + lip_t
        x_reach = max(x + pocket_r for x, y in pts) + tc.tool_access_clearance_mm
        x_reach = max(x_reach, Rp)
        Ls_min = wall + 2 * e_p + (tc.pinch_bolt_count - 1) * sp_p * pf.thread_diameter_mm
        Ls = max(tc.saddle_length_diameters * od, Ls_min)
        xs0 = x_reach
        contrib.append({"what": f"saddle starts {xs0:g} mm from the motor axis: farthest screw pocket edge + tool access {tc.tool_access_clearance_mm:g} mm", "rule_id": tc.rule_id, "mm": r1(xs0)})
        contrib.append({"what": f"saddle {Ls:g} x {Ws:g} x {Hs:g} mm (length = max({tc.saddle_length_diameters:g} x tube OD, room for {tc.pinch_bolt_count} pinch bolt(s))); "
                                f"wall {wall:g} mm; bore {2 * bore_r:g} mm = tube {od:g} + 2 x {tc.bore_clearance_mm:g} mm", "rule_id": tc.rule_id, "mm": r1(Ls)})
        zc = -(wall + bore_r)
        bridge = geom.box_at(0, xs0 + Ls, -Ws / 2, Ws / 2, 0, t)
        saddle = geom.box_at(xs0, xs0 + Ls, -Ws / 2, Ws / 2, -Hs, 0)
        plate = _fuse(_fuse(plate, bridge), saddle)
        bore = _cyl(bore_r, Ls - wall + 1.0, xs0 + wall, 0, zc, axis=(1, 0, 0)) if False else cq.Solid.makeCylinder(bore_r, Ls - wall + 1.0, cq.Vector(xs0 + wall, 0, zc), cq.Vector(1, 0, 0))
        slit = geom.box_at(xs0 + wall, xs0 + Ls + 1.0, -tc.slit_width_mm / 2, tc.slit_width_mm / 2, -Hs - 1.0, zc)
        zb = -Hs + lip_t / 2
        n = tc.pinch_bolt_count
        x_lo, x_hi = xs0 + wall + e_p, xs0 + Ls - e_p
        xs_b = [(x_lo + x_hi) / 2] if n == 1 else [x_lo + (x_hi - x_lo) * k / (n - 1) for k in range(n)]
        holes = [cq.Solid.makeCylinder(ph_r, Ws + 2.0, cq.Vector(xb, -Ws / 2 - 1.0, zb), cq.Vector(0, 1, 0)) for xb in xs_b]
        npk = [_hex(pf.nut_across_flats_mm + 2 * proc.hole_clearance_mm, pf.nut_height_mm + proc.hole_clearance_mm + 1.0, (xb, Ws / 2 - pf.nut_height_mm - proc.hole_clearance_mm, zb), (0, 1, 0), (1, 0, 0))
               for xb in xs_b]
        plate = _cut(plate, bore, slit, *holes, *npk)
        L_p, how_p, ok_p = pick_length(pf, Ws + pf.nut_height_mm * 0 + 0.0, None, None)
        L_need = Ws - (pf.nut_height_mm + proc.hole_clearance_mm) + pf.nut_height_mm + mf.defaults.thread_protrusion_mm
        L_p, how_p, ok_p = pick_length(pf, Ws + mf.defaults.thread_protrusion_mm, None, None)
        pinch = {"x_mm": [r1(x) for x in xs_b], "screw": pf.id, "length_mm": L_p, "count": n}
        feats += [Feature("clamp_saddle", tc.rule_id, tc.version, {"length_mm": r1(Ls), "width_mm": r1(Ws), "height_mm": r1(Hs), "wall_mm": r1(wall)}, [r1(xs0 + Ls / 2), 0.0, r1(-Hs / 2)]),
                  Feature("tube_bore", tc.rule_id, tc.version, {"diameter_mm": r1(2 * bore_r), "blind_depth_mm": r1(Ls - wall)}, [r1(xs0 + wall + (Ls - wall) / 2), 0.0, r1(zc)]),
                  Feature("clamp_slit", tc.rule_id, tc.version, {"width_mm": tc.slit_width_mm}, [r1(xs0 + Ls / 2), 0.0, r1(-Hs)])]
        feats += [Feature("pinch_hole", tc.rule_id, tc.version, {"diameter_mm": r1(2 * ph_r), "screw": pf.id}, [r1(xb), 0.0, r1(zb)]) for xb in xs_b]
        if not ok_p:
            findings.append(_f("mount.pinch_screw", "WARN", f"No stocked {pf.id} screw is long enough for the {Ws:g} mm saddle width plus {mf.defaults.thread_protrusion_mm:g} mm thread.", tc,
                               "Add a longer screw length to the fasteners table of mounts.yaml (through the rule approval flow).", {"needed_mm": r1(Ws + mf.defaults.thread_protrusion_mm)}))
        it_hw = screw_row(pf, L_p, n, "arm clamp pinch bolt", tc, nuts=n)
        bridge_ex = {"saddle_start_mm": r1(xs0), "saddle_length_mm": r1(Ls), "saddle_width_mm": r1(Ws), "saddle_height_mm": r1(Hs), "tube_end_from_motor_axis_mm": r1(xs0 + wall),
                     "tube_od_mm": od, "bore_diameter_mm": r1(2 * bore_r), "pinch": pinch}
        hardware_clamp = it_hw
    else:
        hardware_clamp = []
    # ---- holes
    cuts = []
    bolts = []
    for k, (x, y) in enumerate(pts):
        cuts.append(_cyl(hole_r, t + 2.0, x, y, -1.0))
        cuts.append(_cyl(pocket_r, pocket_h + 1.0, x, y, -1.0))
        bolts.append([r1(x), r1(y)])
        feats.append(Feature("bolt_hole", mm.rule_id, mm.version, {"diameter_mm": r1(2 * hole_r), "screw": fast.id}, [r1(x), r1(y), r1(t / 2)]))
        feats.append(Feature("head_pocket", mm.rule_id, mm.version, {"diameter_mm": r1(2 * pocket_r), "depth_mm": r1(pocket_h)}, [r1(x), r1(y), r1(pocket_h / 2)]))
    cuts.append(_cyl(bore_d / 2, t + 2.0, 0, 0, -1.0))
    feats.append(Feature("centre_bore", mm.rule_id, mm.version, {"diameter_mm": r1(bore_d)}, [0.0, 0.0, r1(t / 2)]))
    hardware_host = []
    host_info = None
    if A["type"] == "flange":
        hf = mf.fastener(A["host_screw"])
        fl = mf.flange
        for x, y in host_pts:
            cuts.append(_cyl(hole_h_r, t + 2.0, x, y, -1.0))
            feats.append(Feature("host_hole", fl.rule_id, fl.version, {"diameter_mm": r1(2 * hole_h_r), "screw": hf.id}, [r1(x), r1(y), r1(t / 2)]))
        # checks: host holes against the motor screw pockets and the can
        worst_gap = min(math.hypot(hx - x, hy - y) - hole_r_pocket for hx, hy in host_pts for x, y in pts
                        for hole_r_pocket in [pocket_r + hole_h_r]) if host_pts else None
        if worst_gap is not None and worst_gap < fl.host_bolt_min_gap_mm:
            findings.append(_f("mount.host_bolts", "FAIL", f"A host bolt hole comes within {worst_gap:.2f} mm of a motor screw pocket (the rule needs {fl.host_bolt_min_gap_mm:g} mm).", fl,
                               "Use a larger host bolt pattern or rotate the motor bolt pattern (bolt_rotation_deg).", {"gap_mm": r1(worst_gap)}))
        hidden = [r1(math.hypot(hx, hy) - head_h_r - M["can_diameter_mm"] / 2) for hx, hy in host_pts if math.hypot(hx, hy) - head_h_r < M["can_diameter_mm"] / 2 + fl.host_bolt_min_gap_mm]
        if hidden:
            findings.append(_f("mount.host_bolt_access", "FAIL", f"{len(hidden)} host screw head(s) would sit under the motor can (can radius {M['can_diameter_mm'] / 2:g} mm): they cannot be reached with the motor fitted.", fl,
                               "Enlarge the host bolt pattern beyond the can, or install from the host side and note it in the work instruction.", {"clearance_mm": hidden}))
        sc = max(0.0, 0.0)
        if A["host_thickness_mm"]:
            Lh, how_h, ok_h = pick_length(hf, t + A["host_thickness_mm"] + hf.nut_height_mm + mf.defaults.thread_protrusion_mm, None, None)
            if not ok_h:
                findings.append(_f("mount.host_screw", "WARN", f"No stocked {hf.id} screw reaches {t + A['host_thickness_mm'] + hf.nut_height_mm + mf.defaults.thread_protrusion_mm:.1f} mm.", fl,
                                   "Add a longer length to the fasteners table of mounts.yaml.", {}))
            hardware_host = screw_row(hf, Lh, len(host_pts), f"host bolt through {t:g} mm flange + {A['host_thickness_mm']:g} mm host", fl, nuts=len(host_pts))
        else:
            hf_len = None
            findings.append(_f("mount.host_screw", "WARN", "Host thickness not entered: the host screw length is not chosen.", fl, "Enter attach.host_thickness_mm to select the length.", {}))
            hardware_host = [{"name": f"Screw {hf.standard} {hf.id.upper().replace('_', '.')} x (length: enter host thickness)", "qty": len(host_pts), "mass_g_each": None, "rule_id": hf.rule_id, "note": "host bolt", "role": "screw"},
                             {"name": f"Hex nut ISO 4032 {hf.id.upper().replace('_', '.')}", "qty": len(host_pts), "mass_g_each": hf.nut_mass_g, "rule_id": hf.rule_id, "note": "host bolt", "role": "nut"}]
        host_info = {"holes_mm": [[r1(x), r1(y)] for x, y in host_pts], "screw": hf.id, "hole_diameter_mm": r1(2 * hole_h_r)}
    plate = _cut(plate, *cuts)
    shape_local = geom.largest_solid(plate)
    # ---- motor screw length
    eng = mm.min_thread_engagement_diameters * d
    floor_t = t - pocket_h
    need_min = floor_t + eng
    need_max = (floor_t + M["thread_depth_mm"] - mm.thread_bottom_margin_mm) if M["thread_depth_mm"] else None
    L, how, ok = pick_length(fast, need_min, need_max, M["screw_length_mm"])
    pen = L - floor_t
    if M["thread_depth_mm"] is None:
        findings.append(_f("mount.screw_length", "WARN", f"Motor thread depth not entered: the {L:g} mm {fast.id} screw ({how}) goes {pen:.1f} mm into the motor and could bottom out on the windings.", mm,
                           "Enter the thread depth from the motor data (motor.thread_depth_mm) so the maximum screw length is checked.", {"screw_length_mm": L, "penetration_mm": r1(pen)}))
    elif not ok:
        findings.append(_f("mount.screw_length", "FAIL", f"No {fast.id} screw between {need_min:g} mm and {need_max:g} mm "
                           f"({'the entered ' + str(L) + ' mm screw is outside it' if how == 'entered' else 'stocked lengths ' + ', '.join(f'{x:g}' for x in fast.lengths_mm)}): "
                           f"plate floor {floor_t:g} + engagement {eng:g} mm up to thread depth {M['thread_depth_mm']:g} - margin {mm.thread_bottom_margin_mm:g} mm.", mm,
                           "A longer screw would bottom out in the motor. Use a thicker/thinner plate, a stocked length in the window, or enter another screw.",
                           {"min_mm": r1(need_min), "max_mm": r1(need_max), "screw_length_mm": L}))
    else:
        findings.append(_f("mount.screw_length", "PASS", f"{fast.id} x {L:g} mm ({how}): {pen:.1f} mm into the motor (needs {need_min - floor_t:g} to {need_max - floor_t:g} mm).", mm, "", {"screw_length_mm": L}))
    hardware = screw_row(fast, L, len(pts), "motor screw into the motor base", mm) + hardware_clamp + hardware_host
    prop_plane = P["plane_height_mm"] if P["plane_height_mm"] else t + M["can_height_mm"] + mm.default_prop_plane_gap_mm
    contrib.append({"what": f"propeller plane {prop_plane:g} mm above the host face " + ("as entered" if P["plane_height_mm"] else f"= plate {t:g} + can {M['can_height_mm']:g} + gap {mm.default_prop_plane_gap_mm:g} mm"),
                    "rule_id": mm.rule_id, "mm": r1(prop_plane)})
    x, y, z = frame_of(it)
    origin = np.asarray(it["position_mm"], float)
    world = to_world(shape_local, origin, x, z)
    mass, note = solid_mass(world, mat)
    b = Built(it, shape_local, world, t, contrib, feats, findings, hardware, {"plate_radius_mm": r1(Rp), "bolts_mm": bolts, "pocket_diameter_mm": r1(2 * pocket_r), "hole_diameter_mm": r1(2 * hole_r),
                                                                      "screw": fast.id, "screw_length_mm": L, "screw_length_how": how, "floor_mm": r1(floor_t), "prop_plane_height_mm": r1(prop_plane),
                                                                      "clamp": bridge_ex, "host": host_info, "centre_bore_mm": r1(bore_d)}, mass, note, (x, y, z, origin))
    return b


# ---------------------------------------------------------------------------------------------------------------- gear
def build_gear(it: dict, rs, proc) -> Built:
    mf = require_mounts(rs)
    gm = mf.gear_mount
    L_, W_ = it["leg"], it.get("wheel")
    hf = mf.fastener(it["host_screw"])
    rf = mf.fastener(gm.retention_fastener_id)
    mat = rs.material(it["material_id"])
    d = hf.thread_diameter_mm
    hole_r = d / 2 + proc.hole_clearance_mm
    head_r = hf.head_diameter_mm / 2 + proc.hole_clearance_mm
    pts = pattern_points(it["host_pattern"], 0.0)
    contrib, findings, feats = [], [], []
    t = max(gm.pad_thickness_min_mm, proc.min_wall_thickness_mm)
    contrib.append({"what": f"pad thickness {t:g} mm = max(minimum pad {gm.pad_thickness_min_mm:g} mm, printed wall {proc.min_wall_thickness_mm:g} mm)", "rule_id": gm.rule_id, "mm": r1(t)})
    E0, edrule, _ = edge_distance(rs, mf, it["material_id"], d)
    E = max(E0, head_r + proc.min_wall_thickness_mm)
    contrib.append({"what": f"hole centre to pad edge {E:g} mm = max(edge distance {E0:g} mm, head circle {head_r:g} + wall {proc.min_wall_thickness_mm:g} mm)", "rule_id": edrule.rule_id, "mm": r1(E)})
    bore_r = L_["od_mm"] / 2 + gm.socket_bore_clearance_mm
    Rs = bore_r + gm.socket_wall_mm
    Ds = gm.socket_depth_diameters * L_["od_mm"]
    contrib.append({"what": f"leg socket outer diameter {2 * Rs:g} mm = leg {L_['od_mm']:g} + 2 x clearance {gm.socket_bore_clearance_mm:g} + 2 x wall {gm.socket_wall_mm:g} mm; depth {Ds:g} mm = {gm.socket_depth_diameters:g} x leg diameter",
                    "rule_id": gm.rule_id, "mm": r1(2 * Rs)})
    hx = max(abs(x) for x, y in pts) + E
    hy = max(abs(y) for x, y in pts) + E
    if it["host_pattern"]["type"] == "circle":
        R = max(math.hypot(x, y) for x, y in pts) + E
        pad = _cyl(R, t, 0, 0, 0)
        pad_dims = {"radius_mm": r1(R)}
    else:
        pad = geom.box_at(-hx, hx, -hy, hy, 0, t)
        pad_dims = {"x_mm": r1(2 * hx), "y_mm": r1(2 * hy)}
    # keep the socket on the pad: the pad must cover the socket
    if max(hx, hy) < Rs and it["host_pattern"]["type"] == "rect":
        raise MountError("MOUNT_GEAR_PAD_TOO_SMALL", f"{it['id']}: the host bolt pattern {it['host_pattern']['a_mm']:g} x {it['host_pattern']['b_mm']:g} mm is smaller than the leg socket (diameter {2 * Rs:g} mm).",
                         "Enter a larger host pattern or a thinner leg.")
    socket = _cyl(Rs, Ds, 0, 0, t)
    shape = _fuse(pad, socket)
    bore = _cyl(bore_r, Ds + 1.0, 0, 0, t)
    cuts = [bore]
    for x, y in pts:
        cuts.append(_cyl(hole_r, t + 2.0, x, y, -1.0))
        feats.append(Feature("host_hole", gm.rule_id, gm.version, {"diameter_mm": r1(2 * hole_r), "screw": hf.id}, [r1(x), r1(y), r1(t / 2)]))
    rh_r = rf.thread_diameter_mm / 2 + proc.hole_clearance_mm
    zr = t + Ds / 2
    cuts.append(cq.Solid.makeCylinder(rh_r, 2 * Rs + 2.0, cq.Vector(-Rs - 1.0, 0, zr), cq.Vector(1, 0, 0)))
    cuts.append(_hex(rf.nut_across_flats_mm + 2 * proc.hole_clearance_mm, rf.nut_height_mm + proc.hole_clearance_mm + 1.0, (Rs - rf.nut_height_mm - proc.hole_clearance_mm, 0, zr), (1, 0, 0), (0, 1, 0)))
    feats.append(Feature("leg_socket", gm.rule_id, gm.version, {"outer_diameter_mm": r1(2 * Rs), "bore_diameter_mm": r1(2 * bore_r), "depth_mm": r1(Ds)}, [0.0, 0.0, r1(t + Ds / 2)]))
    feats.append(Feature("retention_hole", gm.rule_id, gm.version, {"diameter_mm": r1(2 * rh_r), "screw": rf.id}, [0.0, 0.0, r1(zr)]))
    shape = geom.largest_solid(_cut(shape, *cuts))
    gap = min(math.hypot(x, y) - head_r - Rs for x, y in pts)
    if gap < mf.flange.host_bolt_min_gap_mm:
        findings.append(_f("mount.host_bolts", "FAIL", f"A host screw head circle comes within {gap:.2f} mm of the leg socket (the rule needs {mf.flange.host_bolt_min_gap_mm:g} mm): the screw heads cannot be reached around the socket.", mf.flange,
                           "Use a larger host bolt pattern or a thinner leg.", {"gap_mm": r1(gap)}))
    else:
        findings.append(_f("mount.host_bolts", "PASS", f"Host screw heads keep {gap:.1f} mm from the leg socket (needs {mf.flange.host_bolt_min_gap_mm:g} mm).", mf.flange, "", {"gap_mm": r1(gap)}))
    hardware = []
    if it["host_thickness_mm"]:
        need = t + it["host_thickness_mm"] + hf.nut_height_mm + mf.defaults.thread_protrusion_mm
        Lh, how, ok = pick_length(hf, need, None, None)
        if not ok:
            findings.append(_f("mount.host_screw", "WARN", f"No stocked {hf.id} screw reaches {need:.1f} mm.", gm, "Add a longer length to the fasteners table of mounts.yaml.", {"needed_mm": r1(need)}))
        hardware += screw_row(hf, Lh, len(pts), f"host bolt through the {t:g} mm pad + {it['host_thickness_mm']:g} mm host", gm, nuts=len(pts))
    else:
        findings.append(_f("mount.host_screw", "WARN", "Host thickness not entered: the host screw length is not chosen.", gm, "Enter host_thickness_mm to select the length.", {}))
        hardware += [{"name": f"Screw {hf.standard} {hf.id.upper().replace('_', '.')} x (length: enter host thickness)", "qty": len(pts), "mass_g_each": None, "rule_id": hf.rule_id, "note": "host bolt", "role": "screw"},
                     {"name": f"Hex nut ISO 4032 {hf.id.upper().replace('_', '.')}", "qty": len(pts), "mass_g_each": hf.nut_mass_g, "rule_id": hf.rule_id, "note": "host bolt", "role": "nut"}]
    Lr, how_r, ok_r = pick_length(rf, gm.socket_wall_mm * 2 + 2 * gm.socket_bore_clearance_mm + L_["od_mm"] * 0, None, None)
    Lr, how_r, ok_r = pick_length(rf, gm.socket_wall_mm + rf.nut_height_mm + mf.defaults.thread_protrusion_mm, None, None)
    hardware += screw_row(rf, Lr, gm.retention_screw_count, "leg retention screw through the socket wall", gm, nuts=gm.retention_screw_count)
    x, y, z = frame_of(it)
    origin = np.asarray(it["position_mm"], float)
    world = to_world(shape, origin, x, z)
    mass, note = solid_mass(world, mat)
    leg_len = L_["length_mm"] or it["contact_below_pad_mm"]
    info = {"pad": pad_dims, "socket_outer_diameter_mm": r1(2 * Rs), "socket_depth_mm": r1(Ds), "host_holes_mm": [[r1(x_), r1(y_)] for x_, y_ in pts], "host_screw": hf.id,
            "retention_screw": rf.id, "contact_below_pad_mm": it["contact_below_pad_mm"], "compression_mm": it["compression_mm"], "leg_length_mm": leg_len}
    return Built(it, shape, world, t, contrib, feats, findings, hardware, info, mass, note, (x, y, z, origin))


def build(it: dict, rs, proc) -> Built:
    return build_motor(it, rs, proc) if it["kind"] == "motor" else build_gear(it, rs, proc)
