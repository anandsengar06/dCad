"""Wing-to-fuselage joint engine (print method).

Geometry (aircraft frame, right wing, mm):
  * flat SEAT PAD on the fuselage side = box up to the seat plane minus the barrel; the seat plane is the widest
    half-width at the wing station + the doubler thickness from joints.yaml, so the pad is never thinner than that
  * SPAR SLEEVE (purchased aluminium tube) in a printed BOSS inside the fuselage; the wing's carbon tube is extended
    inboard into the sleeve (the wing generator extends it)
  * BOLT PATTERN: screws from inside the fuselage through pad + skin into heat-set INSERTS in the thickened wing
    root bulkhead; screw length is chosen from the fastener library; count/pitch from the rule
  * ALIGNMENT PINS: dowels blind in pad and root bulkhead
Everything is placed clear of the fuselage frames/bulkheads, the spar boss and each other; every feature carries
the rule_id that produced it. Mating features exist on both sides by construction and are verified for interference.

Optional extras (same functions as the stand-alone printed wing, run on the wing in its own frame BEFORE it is moved
onto the fuselage, so the wing geometry is identical to a stand-alone wing):
  * components (generate.components): pockets, hatches and cable channels; a cable that leaves the wing root gets a
    matching pass-through hole in the seat pad and fuselage skin, and the root bolts/dowels are placed clear of it
  * control surfaces (generate.control_surface)
  * quick-release (generate.quick_release, JNT-QR-001) at the wing SEGMENT joints, and, if the rule set has a
    wing_fuselage quick_release rule (JNT-QR-002), a tool-free ROOT joint: the root screws and inserts are replaced by
    one ball-lock cross pin through a printed collar on the sleeve boss, the sleeve and the spar tube, inside the
    fuselage. The root segment is then held axially between the seat pad and segment 2, which JNT-QR-001 pins to the
    tube, so the root quick-release needs at least two wing segments.
    If the rule set also has a wing_fuselage access_hatch rule (JNT-ACC-001), the pin is placed where an ACCESS HATCH fits
    over it: a square opening (pin head + 2 x hand clearance) in the fuselage top skin, clear of the frames, segment joints,
    the seat pad and the sleeve boss; a printed retention frame and recess around it, a flush printed cover (<fus>-ACC01) and
    screws at the printed-material edge distance (<fus>-ACC01-SCR). Without that rule no hatch is generated (WARN finding).
"""
from __future__ import annotations

import math

import cadquery as cq
import numpy as np
import trimesh
from shapely.geometry import LineString, Point, Polygon, box as sbox

from dronecad.rules.ruleset import RuleSet

from . import geom
from .design import finish_design, generate_parts, solid_mass
from .model import Feature, Finding, GenJoint, GenPart, GenerationError, pilot_hole_mm, stock_dowel
from .print_wing import PrintOptions, SCAN_STEP, _scan, pick_rules

WING_PIN_DEPTH_MM = 6.0      # minimum alignment dowel engagement in the wing root bulkhead (the stocked length can make it deeper)
SEAT_MARGIN_MM = 6.0         # pad extends this far beyond the wing root outline
CLEAR_FRAME_MM = 1.5         # keep holes this far from fuselage frames
HEAD_CLEARANCE_MM = 1.0
SPOT_FACE_MM = 0.6           # screw heads sit in a shallow spot-face so they seat flat on the curved inner skin
QR_HAND_CLEARANCE_MM = 10.0  # free height above the root ball-lock pin head for fingers and the release ring
QR_BALL_CLEARANCE_MM = 1.5   # the pin's locking balls must stand this far past the far face of the collar


def _slice_x(mesh: trimesh.Trimesh, x: float) -> Polygon:
    lo, hi = mesh.bounds[0][0], mesh.bounds[1][0]
    x = min(max(x, lo + 0.05), hi - 0.05)
    path = mesh.section(plane_origin=[x, 0, 0], plane_normal=[1, 0, 0])
    polys = [Polygon(np.asarray(l)[:, [1, 2]]) for l in path.discrete if len(l) >= 4]
    return max((p for p in polys if p.is_valid), key=lambda p: p.area)


def _y_outer(mesh, x: float, z: float) -> float:
    g = LineString([(-1e4, z), (1e4, z)]).intersection(_slice_x(mesh, x))
    return g.bounds[2]


def _cyl(p0, p1, r) -> cq.Solid:
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    d = p1 - p0
    L = float(np.linalg.norm(d))
    return cq.Solid.makeCylinder(r, L, cq.Vector(*map(float, p0)), cq.Vector(*map(float, d / L)))


def _cut_seq(shape, *tools):
    """Cut tools one at a time: a multi-tool cut() can silently return garbage in OCC. Each step is validated
    (valid solid, bbox inside the host, volume change explained by the tool)."""
    for t_ in tools:
        shape = geom.checked_boolean("cut", shape, t_, "JOINT_BOOLEAN_CORRUPTED", "cutting the wing root for the fuselage joint",
                                     "Move the wing on the fuselage slightly (wing_x_mm) and generate again; report it if it persists.")
    return shape


def _jt(rs: RuleSet, kind: str):
    for j in rs.joints.joint_types:
        if j.joint_type == kind and j.applies_to == "wing_fuselage":
            return j
    raise GenerationError("RULE_MISSING", f"No wing_fuselage '{kind}' joint in rule set {rs.ruleset_id}.", "Add it to config/rules/joints.yaml.")


def _qr_root_rule(rs: RuleSet):
    return next((j for j in rs.joints.joint_types if j.joint_type == "quick_release" and j.applies_to == "wing_fuselage"), None)


def _access_rule(rs: RuleSet):
    return next((j for j in rs.joints.joint_types if j.joint_type == "access_hatch" and j.applies_to == "wing_fuselage"), None)


def _edge_factor(rs: RuleSet, material_id: str, fallback: float | None = None):
    e = next((e for e in rs.joints.edge_distance_rules if e.material == material_id), None)
    if e is not None:
        return e.min_edge_distance_diameters, e
    if fallback is None:                                     # no rule for this material: use the most conservative rule in the set
        e = max(rs.joints.edge_distance_rules, key=lambda r: r.min_edge_distance_diameters)
        return e.min_edge_distance_diameters, None
    return fallback, None


# ------------------------------------------------------------------ wing extras (wing frame, before positioning)
def _wing_extras(wing_parts, wing_solid, wing_mesh, rs, R, info, wing_no, opts, placements, cs_specs, quick_release, qj2=None):
    """Components, control surfaces and segment quick-release on the wing in its own frame. Returns (findings, summary, notes).
    With a root quick-release (qj2) segment joint 1 is a field joint whatever JNT-FLD-001 says: the root pin relies on it."""
    findings: list[Finding] = []
    summ: dict = {}
    notes: list[str] = []
    if quick_release:
        from .quick_release import integrate_quick_release
        req = {1: f"holds the wing root segment on the spar tube for the tool-free wing-to-fuselage field joint ({qj2.rule_id})"} if qj2 is not None else None
        qf, qsum = integrate_quick_release(wing_parts, wing_solid, wing_mesh, rs, R, info, wing_no, required=req)
        findings += qf
        if info.get("joint_classes"):
            summ["joint_classes"] = info["joint_classes"]
        if qsum:
            summ["quick_release"] = qsum
            notes.append(f"Plug-and-play: {len(qsum)} tool-free quick-release wing segment field joint(s) (JNT-FLD-001); drill the spar tube at the listed positions.")
        elif info.get("joint_classes"):
            notes.append("Quick-release: no wing segment joint is a field joint (JNT-FLD-001); the segments are joined at the factory.")
    if placements:
        from .components import integrate_components
        cf, placed = integrate_components(wing_parts, wing_mesh, rs, R, info, placements, wing_no, wing_solid)
        findings += cf
        summ["components"] = placed
        notes.append(f"{len(placed)} component(s) installed in the wing: " + ", ".join(c["label"] for c in placed) + ".")
    if cs_specs:
        from .control_surface import integrate_control_surfaces
        csf, cs_sum = integrate_control_surfaces(wing_parts, wing_solid, wing_mesh, rs, R, info, cs_specs, wing_no, opts, summ.get("components", []))
        findings += csf
        summ["control_surfaces"] = cs_sum
        notes.append(f"{len(cs_sum)} control surface(s) generated on the wing: " + ", ".join(c["name"] for c in cs_sum) + ".")
    _check_extras_clear_qr_bosses(wing_parts, summ, cs_specs, rs)
    if placements or cs_specs or quick_release:
        # an invalid or inside-out solid would make every later boolean (root holes, interference checks against the fuselage) garbage
        for p in wing_parts:
            if p.process == "print" and (not p.shape.isValid() or p.shape.Volume() <= 0):
                step = "installing components" if any(f.kind in ("component_pocket", "hatch_frame") for f in p.features) else \
                       "adding control surfaces" if any(f.kind == "control_surface_cut" for f in p.features) else "adding quick-release bosses"
                raise GenerationError("INVALID_PART", f"Wing part {p.part_no} is not a valid solid after {step} (volume {p.shape.Volume():.0f} mm3), so it cannot be mounted on the fuselage.",
                                      "Move the component/control surface slightly (span_frac/chord_frac); report it if it persists.")
    return findings, summ, notes


def _check_extras_clear_qr_bosses(wing_parts, summ, cs_specs, rs):
    """The segment quick-release bosses are added first; a later pocket, cable channel or control-surface cut must not eat them."""
    bosses = []
    for p in wing_parts:
        for f in p.features:
            if f.kind == "quick_release_boss" and f.location_mm:
                bx, by, bz = f.location_mm
                br, e = f.params["boss_radius_mm"], f.params["edge_distance_mm"]
                bosses.append((p.part_no, bx, bz, br, by - e - 1.0, by + e))
    if not bosses:
        return
    for c in summ.get("components", []):
        (ex0, ey0, ez0), (ex1, ey1, ez1) = c["envelope_mm"]
        for host, bx, bz, br, y0, y1 in bosses:
            if ex0 < bx + br and ex1 > bx - br and ey0 < y1 and ey1 > y0 and ez0 < bz + br and ez1 > bz - br:
                raise GenerationError("COMPONENT_HITS_QR_BOSS", f"'{c['label']}' pocket (y {ey0:.0f}..{ey1:.0f} mm) overlaps the quick-release boss of {host} (y {y0:.0f}..{y1:.0f} mm, radius {br:.1f} mm around the spar).",
                                      "Move the component with span_frac away from the segment joint, or turn quick-release off.")
    for p in wing_parts:
        for f in p.features:
            if f.kind == "cable_channel" and f.location_mm and "continues_from" in f.params:
                cx, _, cz = f.location_mm
                r = f.params["diameter_mm"] / 2
                pb = p.shape.BoundingBox()
                for host, bx, bz, br, y0, y1 in bosses:
                    if pb.ymin < y1 and pb.ymax > y0 and math.hypot(cx - bx, cz - bz) < br + r:
                        raise GenerationError("COMPONENT_CABLE_HITS_QR_BOSS", f"The cable channel through {p.part_no} would cut the quick-release boss of {host} ({math.hypot(cx - bx, cz - bz):.1f} mm from the spar axis, boss radius {br:.1f} mm).",
                                              "Move the component forward or aft with chord_frac so its cable line clears the spar boss, or turn quick-release off.")
    if cs_specs:
        chk = next((c for c in rs.checks.checks if c.check_type == "control_surface_clearance"), None)
        gap = float(chk.parameters["min_clearance_mm"]) if chk else 1.0
        for sp in cs_specs:
            poly = Polygon(sp.polygon).buffer(gap + 3.0)                          # (span y, aft x) like the sketch
            for host, bx, bz, br, y0, y1 in bosses:
                if poly.intersects(sbox(y0, bx - br, y1, bx + br)):
                    raise GenerationError("COS_HITS_QR_BOSS", f"Control surface '{sp.name}' reaches the quick-release boss of {host} (y {y0:.0f}..{y1:.0f} mm).",
                                          "Keep the control surface clear of the segment joints, or turn quick-release off.")


def build_wing_fuselage_design(wing_solid, wing_mesh, fus_solid, fus_mesh, rs: RuleSet, opts: PrintOptions,
                               wing_no: str, fus_no: str, wing_x: float | None = None, wing_z: float = 0.0,
                               components=None, control_surfaces=None, quick_release: bool = False):
    R = pick_rules(rs, opts, need_spar=True)
    mat, proc, skin_t, rib_t = R.material, R.proc, R.skin.skin_thickness_mm, R.rib.rib_thickness_mm
    jl, jb, jp = _jt(rs, "spar_tube_sleeve"), _jt(rs, "bolt_pattern"), _jt(rs, "alignment_pins")
    sl, bo, pi = jl.typed_parameters(), jb.typed_parameters(), jp.typed_parameters()
    fast = rs.fastener(bo.fastener)
    inserts = [f for f in rs.joints.fastener_library if "insert" in f.id and f.thread_diameter_mm == fast.thread_diameter_mm]
    if not inserts:
        raise GenerationError("RULE_MISSING", f"No heat-set insert for {fast.thread_diameter_mm:g} mm threads in the fastener library.", "Add one to joints.yaml.")
    ins = inserts[0]
    edge = next((e for e in rs.joints.edge_distance_rules if e.material == mat.id), None)
    if edge is None:
        raise GenerationError("RULE_MISSING", f"No edge-distance rule for material '{mat.id}' in joints.yaml.", "Add an edge_distance_rules entry for it.")
    qj2 = _qr_root_rule(rs) if quick_release else None
    root_field = None
    if quick_release:                                                       # the root pin only on a FIELD wing-to-fuselage joint (JNT-FLD-001)
        from .field_joints import is_field
        root_field = is_field(rs, "wing_fuselage", f"Wing root {wing_no}")
        if not root_field[0]:
            qj2 = None
    collar_r0 = 0.0
    if qj2 is not None:
        qp2 = qj2.typed_parameters()
        if qp2.pin_count != 1:
            raise GenerationError("RULE_UNSUPPORTED", f"{qj2.rule_id}: pin_count {qp2.pin_count} is not supported for the wing root; one cross pin through the sleeve boss is generated.", "Set pin_count: 1.")
        try:
            qpin = rs.fastener(qp2.pin_fastener)
        except (KeyError, StopIteration):
            raise GenerationError("RULE_MISSING", f"{qj2.rule_id}: pin_fastener '{qp2.pin_fastener}' is not in the fastener library.", "Add it to fastener_library in joints.yaml.")
        collar_r0 = _root_collar(qj2, qp2, qpin, sl, proc, skin_t)[0]         # pin length vs collar: fail before any CAD
    # access hatch over the root pin (JNT-ACC-001): rule checks before any CAD; without the rule the hatch is not generated (WARN)
    qa = _access_rule(rs) if qj2 is not None else None
    acc_ctx = None
    hand = QR_HAND_CLEARANCE_MM
    if qa is not None:
        qap = qa.typed_parameters()
        try:
            acc_f = rs.fastener(qap.fastener)
        except (KeyError, StopIteration):
            raise GenerationError("RULE_MISSING", f"{qa.rule_id}: fastener '{qap.fastener}' is not in the fastener library.", "Add it to fastener_library in joints.yaml or choose another fastener in the rule.")
        if acc_f.head_height_mm <= 0:
            raise GenerationError("RULE_UNSUPPORTED", f"{qa.rule_id}: fastener '{acc_f.id}' has no head, so it cannot hold the hatch cover.", "Choose a screw with a head (e.g. a socket head cap screw).")
        if 2 * qap.fit_clearance_mm >= skin_t:
            raise GenerationError("RULE_UNSUPPORTED", f"{qa.rule_id}: fit_clearance_mm {qap.fit_clearance_mm:g} leaves no cover flange in a {skin_t:g} mm skin recess.", f"Use a fit clearance below {skin_t / 2:g} mm.")
        pilot_hole_mm(acc_f, f"{qa.rule_id} root-pin access hatch screws")      # fail before any CAD work when the rule has no pilot size
        hand = qap.hand_clearance_mm
        efac_a, ed_a = _edge_factor(rs, mat.id, 2.5)
        _fchk = next((c for c in rs.checks.checks if c.check_type == "fastener_count"), None)
        acc_ctx = {"rule": qa, "params": qap, "fastener": acc_f, "efac": efac_a, "ed": ed_a, "spacing": (ed_a.min_spacing_diameters if ed_a else 3.5),
                   "eng_min": (_fchk.parameters["min_thread_engagement_factor"] if _fchk else 1.0) * acc_f.thread_diameter_mm, "eng_rule": _fchk,
                   "skin_t": skin_t, "fit": qap.fit_clearance_mm}

    # --- cheap checks first: fail before minutes of geometry work
    placements = cs_specs = None
    if components:
        from .components import Placement
        placements = Placement.parse(components)
    if control_surfaces:
        from .control_surface import CSSpec
        cs_specs = CSSpec.parse(control_surfaces, wing_mesh)
    _r0 = geom.slice_polygon(wing_mesh, 0.0)
    _fx0, _fx1 = float(fus_mesh.bounds[0][0]), float(fus_mesh.bounds[1][0])
    _wx = wing_x if wing_x is not None else (_fx0 + _fx1) / 2 - (_r0.bounds[0] + _r0.bounds[2]) / 2
    if _r0.bounds[0] + _wx - SEAT_MARGIN_MM < _fx0 + 1 or _r0.bounds[2] + _wx + SEAT_MARGIN_MM > _fx1 - 1:
        raise GenerationError("WING_OUTSIDE_FUSELAGE", f"The wing root ({_r0.bounds[0] + _wx - SEAT_MARGIN_MM:.0f}..{_r0.bounds[2] + _wx + SEAT_MARGIN_MM:.0f} mm incl. seat) does not fit the fuselage length {_fx0:.0f}..{_fx1:.0f} mm.",
                              "Move the wing (wing_x_mm) or use a longer fuselage section.")

    # --- generate both bodies in their own frames
    engage = sl.sleeve_length_mm - 5.0
    fus_parts, fus_notes, fus_info = generate_parts(fus_solid, fus_mesh, rs, opts, fus_no, "fuselage")
    wing_parts, wing_notes, wing_info = generate_parts(wing_solid, wing_mesh, rs, opts, wing_no, "wing", mount_root=True, tube_extension_mm=engage)
    if qj2 is not None and wing_info["segments"] < 2:
        raise GenerationError("QR_ROOT_NOT_CAPTURED", f"The wing prints as a single segment, so nothing would hold it on the spar tube once the root screws are replaced by the {qj2.rule_id} cross pin "
                              "(the root segment is held between the seat pad and the pinned segment 2).", "Use 2 or more wing segments, or turn quick-release off.")
    # components, control surfaces and segment quick-release on the wing in its own frame (identical to a stand-alone wing)
    extra, summ_x, extra_notes = _wing_extras(wing_parts, wing_solid, wing_mesh, rs, wing_info["rules"], wing_info, wing_no, opts, placements, cs_specs, quick_release, qj2)
    if qj2 is not None and not any(q["joint"] == 1 for q in summ_x.get("quick_release", [])):
        raise GenerationError("QR_ROOT_NOT_CAPTURED", f"The root cross pin ({qj2.rule_id}) relies on segment 2 being pinned to the spar tube by the section quick-release rule, but no section quick-release joint was generated.",
                              "Add the section_section quick_release rule (JNT-QR-001) to joints.yaml, or turn quick-release off.")
    # cables that leave the wing root (wing frame x, z, radius, rule): they continue into the fuselage
    root_local = next(p for p in wing_parts if p.process == "print")
    cables = [(f.location_mm[0], f.location_mm[2], f.params["diameter_mm"] / 2, f.rule_id, f.rule_version) for f in root_local.features if f.kind == "cable_channel" and f.location_mm]
    axis_l = (np.array(wing_info["axis"][0]), np.array(wing_info["axis"][1]))
    dl = axis_l[1] - axis_l[0]
    A_local = lambda y: axis_l[0] + dl * ((y - axis_l[0][1]) / dl[1])

    # --- position the wing on the fuselage
    root = geom.slice_polygon(wing_mesh, 0.0)
    rx0, rz0, rx1, rz1 = root.bounds
    fx0, fx1 = float(fus_mesh.bounds[0][0]), float(fus_mesh.bounds[1][0])
    wx = wing_x if wing_x is not None else (fx0 + fx1) / 2 - (rx0 + rx1) / 2
    px0, px1 = rx0 + wx - SEAT_MARGIN_MM, rx1 + wx + SEAT_MARGIN_MM
    if px0 < fx0 + 1 or px1 > fx1 - 1:
        raise GenerationError("WING_OUTSIDE_FUSELAGE", f"The wing root ({px0:.0f}..{px1:.0f} mm incl. seat) does not fit the fuselage length {fx0:.0f}..{fx1:.0f} mm.",
                              "Move the wing (wing_x_mm) or use a longer fuselage section.")
    xs = np.linspace(px0, px1, 11)
    hw = max(_slice_x(fus_mesh, float(x)).bounds[2] for x in xs)
    y_seat = float(hw + bo.doubler_thickness_mm)
    off = np.array([wx, y_seat, wing_z])
    for p in wing_parts:
        p.shape = p.shape.translate(cq.Vector(*map(float, off)))
        p.infill_zones = [z.translate(cq.Vector(*map(float, off))) for z in p.infill_zones]
        for f in p.features:
            if f.location_mm:
                f.location_mm = [round(f.location_mm[0] + wx, 2), round(f.location_mm[1] + y_seat, 2), round(f.location_mm[2] + wing_z, 2)]
    A = lambda y: A_local(y) + off
    cables = [(x + wx, z + wing_z, r, rid, rv) for x, z, r, rid, rv in cables]

    # --- placement of bolts and pins in the root plane (assembly x, z)
    sleeve_r = sl.tube_outer_diameter_mm / 2 + sl.sleeve_clearance_mm + sl.sleeve_wall_thickness_mm
    boss_r = sleeve_r + 2 * skin_t
    bore_r = sleeve_r + proc.hole_clearance_mm
    ax0, _, az0 = A(0.0)
    frame_iv = [(fx0, fx0 + 2 * rib_t + CLEAR_FRAME_MM), (fx1 - 2 * rib_t - CLEAR_FRAME_MM, fx1)]
    B = R.tongue.typed_parameters().tongue_depth_mm + 2 * rib_t
    for c in fus_info["cuts"][1:-1]:
        frame_iv.append((c - B - CLEAR_FRAME_MM, c + B + CLEAR_FRAME_MM))
    joint_iv = list(frame_iv)                                             # fuselage ends and segment joints only (no frames)
    for p in fus_parts:
        for f in p.features:
            if f.kind == "rib":
                frame_iv.append((f.location_mm[0] - rib_t / 2 - CLEAR_FRAME_MM, f.location_mm[0] + rib_t / 2 + CLEAR_FRAME_MM))

    def x_free(x, r):
        return all(x + r <= lo or x - r >= hi for lo, hi in frame_iv)

    outer_root = Polygon([(x + wx, z + wing_z) for x, z in root.exterior.coords])
    d_b = fast.thread_diameter_mm
    r_edge = edge.min_edge_distance_diameters * d_b
    r_hole_b = d_b / 2 + proc.hole_clearance_mm
    head_r = fast.head_diameter_mm / 2
    ins_r = ins.head_diameter_mm / 2
    keep = geom.circle(ax0, az0, boss_r + head_r + HEAD_CLEARANCE_MM)
    xmin, _, xmax, _ = outer_root.bounds
    chord = xmax - xmin

    def zmid(x):
        zr = geom.z_range_at_x(outer_root, x)
        return (zr[0] + zr[1]) / 2 if zr else None

    tpad = lambda x, z: y_seat - _y_outer(fus_mesh, x, z)

    # --- cables leaving the wing root: they pass through the seat pad and fuselage skin, clear of frames and the sleeve boss
    for cx, cz, r, _rid, _rv in cables:
        if not x_free(cx, r):
            raise GenerationError("COMPONENT_CABLE_HITS_FRAME", f"A component cable leaves the wing root at x = {cx:.0f} mm, on a fuselage frame or segment joint; it could not pass into the fuselage.",
                                  "Move the component forward or aft with chord_frac, or move the wing with wing_x_mm.")
        if math.hypot(cx - ax0, cz - az0) < max(boss_r, collar_r0) + r + 0.5:
            raise GenerationError("COMPONENT_CABLE_HITS_SLEEVE", f"A component cable leaves the wing root {math.hypot(cx - ax0, cz - az0):.1f} mm from the spar axis, inside the sleeve boss{' / quick-release collar' if collar_r0 > boss_r else ''} (radius {max(boss_r, collar_r0):.1f} mm).",
                                  "Move the component forward or aft with chord_frac.")
        try:
            tpad(cx, cz)
        except Exception:  # noqa: BLE001
            raise GenerationError("COMPONENT_CABLE_OUTSIDE_FUSELAGE", f"A component cable leaves the wing root at z = {cz:.0f} mm, outside the fuselage section.", "Move the component with chord_frac or the wing with wing_z.")
    cab_ok = lambda x, z, rr: all(Point(x, z).distance(Point(cx, cz)) >= r + rr + HEAD_CLEARANCE_MM for cx, cz, r, *_ in cables)

    bolts = []
    if qj2 is None:
        for f0 in _scan(0.45, 0.2, 0.85):
            xs_b = [xmin + f0 * chord + i * bo.pitch_mm for i in range(bo.fastener_count)]
            pts = [(x, zmid(x)) for x in xs_b]
            if any(z is None for _, z in pts):
                continue
            ok = all(outer_root.contains(geom.circle(x, z, r_edge)) and x_free(x, max(head_r, r_edge * 0.0 + r_hole_b))
                     and geom.circle(x, z, head_r).distance(keep) >= 0.0 and Point(x, z).distance(Point(ax0, az0)) >= boss_r + head_r + HEAD_CLEARANCE_MM
                     and cab_ok(x, z, max(head_r, ins_r))
                     for x, z in pts)
            if ok:
                bolts = pts
                break
        if not bolts:
            raise GenerationError("BOLTS_DO_NOT_FIT", f"No room for {bo.fastener_count} x {fast.id} (pitch {bo.pitch_mm:g} mm, edge distance {r_edge:.1f} mm, "
                                  "clear of the spar boss, component cables and fuselage frames) on the wing root.", "Reduce bolt count/pitch, move the wing station, or use a smaller fastener.")

    # --- tool-free root cross pin (JNT-QR-002): position inside the fuselage, before the dowels so they keep clear of it
    qr = None
    pz0, pz1 = rz0 + wing_z - SEAT_MARGIN_MM, rz1 + wing_z + SEAT_MARGIN_MM
    if qj2 is not None:
        access = None
        if acc_ctx is not None:
            _slices: dict = {}

            def _sl(x):
                k = round(float(x), 3)
                if k not in _slices:
                    _slices[k] = _slice_x(fus_mesh, k)
                return _slices[k]
            acc_ctx.update({"x_free": x_free, "joint_free": lambda x, r: all(x + r <= lo or x - r >= hi for lo, hi in joint_iv), "slice": _sl,
                            "pad": (px0, px1, pz1, y_seat), "boss_r": boss_r, "head_h": qpin.head_height_mm})
            access = lambda cand: _plan_access(cand, acc_ctx)
        qr = _plan_root_pin(qj2, qp2, qpin, rs, R, A, fus_mesh, sleeve_r, bore_r, boss_r, engage, sl, x_free, hand, access, qa)
    pr = pi.pin_diameter_mm / 2 + max(pi.fit_clearance_mm, proc.hole_clearance_mm)
    pins = []
    occ = [Point(x, z).buffer(head_r + HEAD_CLEARANCE_MM) for x, z in bolts] + [Point(ax0, az0).buffer(max(boss_r, qr["collar_r"] if qr else 0.0) + HEAD_CLEARANCE_MM)]
    occ += [Point(cx, cz).buffer(r + HEAD_CLEARANCE_MM) for cx, cz, r, *_ in cables]
    dpt_max = pi.pin_diameter_mm * 2.0
    for pref in np.linspace(0.10, 0.85, pi.pin_count) if pi.pin_count > 1 else [0.85]:
        for f in _scan(float(pref), 0.05, 0.92):
            x = xmin + f * chord
            z = zmid(x)
            if z is None:
                continue
            fp = geom.circle(x, z, pr + proc.min_wall_thickness_mm)
            clear_qr = qr is None or qr["y"] + qr["head_r"] + 0.5 <= y_seat - dpt_max or abs(x - qr["x"]) >= qr["head_r"] + pr + 0.5
            if outer_root.contains(fp) and x_free(x, pr) and all(fp.distance(o) >= 1.0 for o in occ) and clear_qr:
                pins.append((x, z)); occ.append(fp)
                break
        else:
            raise GenerationError("PINS_DO_NOT_FIT", "No room for the wing-fuselage alignment pins.", "Reduce pin count/diameter in joints.yaml.")

    # --- screw selection (before the fuselage is cut: the spot-faces depend on it)
    cands = sorted([f for f in rs.joints.fastener_library if f.thread_diameter_mm == fast.thread_diameter_mm and f.standard == fast.standard and f.head_height_mm > 0], key=lambda f: f.length_mm)
    fchk = next((c for c in rs.checks.checks if c.check_type == "fastener_count"), None)
    eng_min = (fchk.parameters["min_thread_engagement_factor"] if fchk else 1.0) * d_b
    t_eff = {}                                                            # screw head seat to seat plane, per bolt
    chosen = []
    for i, (x, z) in enumerate(bolts, 1):
        t = tpad(x, z) + skin_t - SPOT_FACE_MM
        cand = next((f for f in cands if f.length_mm - t >= eng_min and f.length_mm - t + 0.5 <= B - 1.0), None)
        use = cand or min(cands + [fast], key=lambda f: abs(f.length_mm - t - eng_min))
        chosen.append((use, use.length_mm - t, cand is not None))
        t_eff[i] = t

    # --- fuselage modifications: seat pad, spar boss, bore, bolt/pin holes, cable pass-throughs, root cross pin
    pad =geom.box_at(px0, px1, 0.0, y_seat, pz0, pz1).cut(fus_solid)
    p_in, p_out = A(-sl.sleeve_length_mm), A(0.0)
    inboard = geom.box_at(-1e4, 1e4, -1e4, y_seat, -1e4, 1e4)            # everything on the fuselage side of the seat plane
    boss = _cyl(A(-sl.sleeve_length_mm - 2.0), A(3.0), boss_r).intersect(inboard)
    bore = _cyl(p_in, A(3.0), bore_r)                                      # runs past the plane so no pad material remains in the hole
    depth_cut = 30.0
    fcuts = [_cyl((x, y_seat - depth_cut, z), (x, y_seat + 0.01, z), r_hole_b) for x, z in bolts]
    spots = [_cyl((x, y_seat - tpad(x, z) - skin_t - 8.0, z), (x, y_seat - tpad(x, z) - skin_t + SPOT_FACE_MM, z), head_r + 0.3) for x, z in bolts]
    pin_f = []
    for x, z in pins:
        dpt = min(pi.pin_diameter_mm * 2.0, tpad(x, z) + skin_t)
        pin_f.append((x, z, dpt))
        fcuts.append(_cyl((x, y_seat - dpt, z), (x, y_seat + 0.01, z), pr))
    # dowel length: the fuselage pad depth + at least WING_PIN_DEPTH_MM in the wing root bulkhead, rounded UP to a stocked length (dowel_pin_stock);
    # the extra length goes into the wing root bulkhead, which must keep one rib thickness behind the hole
    pin_stock = []
    for x, z, dpt in pin_f:
        L_, st_ = stock_dowel(rs, jp, dpt + WING_PIN_DEPTH_MM, "Wing-to-fuselage alignment dowels")
        wd_ = L_ - dpt
        if wd_ > B - rib_t + 1e-6:
            raise GenerationError("DOWEL_TOO_LONG_FOR_BULKHEAD", f"The next stocked dowel length ({L_:g} mm, {st_.rule_id}) would need a {wd_:.1f} mm deep hole in the "
                                  f"{B:.1f} mm wing root bulkhead, which allows at most {B - rib_t:.1f} mm (one rib thickness, {R.rib.rule_id}, stays behind the hole).",
                                  f"Add a stocked length between {dpt + WING_PIN_DEPTH_MM:.1f} and {dpt + B - rib_t:.1f} mm to {st_.rule_id}.")
        pin_stock.append((L_, wd_, st_))
    ccuts = [_cyl((cx, y_seat - tpad(cx, cz) - skin_t - 3.0, cz), (cx, y_seat + 0.01, cz), r) for cx, cz, r, *_ in cables]
    cuts = fus_info["cuts"]
    for k, seg in enumerate([p for p in fus_parts if p.process == "print"]):
        a, b = cuts[k], cuts[k + 1]
        slab = geom.box_at(a, b, -1e3, 1e3, -1e3, 1e3)
        shape = seg.shape
        pad_k, boss_k = pad.intersect(slab), boss.intersect(slab)
        if pad_k.Solids():
            shape = geom.largest_solid(shape.fuse(pad_k, tol=1e-3))
            seg.infill_zones.append(pad_k)
            seg.features.append(Feature("mount_pad", jb.rule_id, jb.version, {"min_thickness_mm": bo.doubler_thickness_mm, "seat_plane_y_mm": round(y_seat, 2)}, [round((px0 + px1) / 2, 2), round(y_seat, 2), round((pz0 + pz1) / 2, 2)]))
        if boss_k.Solids():
            shape = geom.largest_solid(shape.fuse(boss_k, tol=1e-3))
            seg.infill_zones.append(boss_k)
            seg.features.append(Feature("spar_boss", jl.rule_id, jl.version, {"outer_diameter_mm": round(2 * boss_r, 2)}, [round(float(p_out[0]), 2), round(y_seat, 2), round(float(p_out[2]), 2)]))
        if qr is not None and a <= qr["x"] <= b:
            shape = _add_root_pin_to_fuselage(shape, seg, qr, bore, fus_solid, qj2)
        if shape.BoundingBox().xlen and (pad_k.Solids() or boss_k.Solids()):
            bb = bore.BoundingBox()
            if bb.xmax >= a and bb.xmin <= b:
                shape = geom.largest_solid(shape.cut(bore))
                seg.features.append(Feature("sleeve_bore", jl.rule_id, jl.version, {"diameter_mm": round(2 * bore_r, 2), "length_mm": sl.sleeve_length_mm}))
            for (x, z), c, sp_ in zip(bolts, fcuts[:len(bolts)], spots):
                if a - 1 <= x <= b + 1:
                    shape = geom.largest_solid(shape.cut(c).cut(sp_))
                    seg.features.append(Feature("bolt_hole", jb.rule_id, jb.version, {"diameter_mm": round(2 * r_hole_b, 2), "fastener": fast.id}, [round(x, 2), round(y_seat, 2), round(z, 2)]))
            for (x, z, dpt), c in zip(pin_f, fcuts[len(bolts):]):
                if a - 1 <= x <= b + 1:
                    shape = geom.largest_solid(shape.cut(c))
                    seg.features.append(Feature("pin_hole", jp.rule_id, jp.version, {"diameter_mm": round(2 * pr, 2), "depth_mm": round(dpt, 2)}, [round(x, 2), round(y_seat, 2), round(z, 2)]))
            for (cx, cz, r, rid, rv), c in zip(cables, ccuts):
                if a - 1 <= cx <= b + 1:
                    v0 = shape.Volume()
                    shape = geom.largest_solid(shape.cut(c))
                    if shape.Volume() > v0 + 1e-6:
                        raise GenerationError("CABLE_PASS_THROUGH_FAILED", f"Cutting the cable pass-through at x = {cx:.0f} mm in fuselage segment {k + 1} failed.", "Move the component slightly with chord_frac; report it if it persists.")
                    seg.features.append(Feature("cable_channel", rid, rv, {"diameter_mm": round(2 * r, 2), "role": "pass-through from the wing root into the fuselage"}, [round(cx, 2), round(y_seat, 2), round(cz, 2)]))
        if not shape.isValid():
            raise GenerationError("INVALID_PART", f"Fuselage segment {k + 1} is invalid after adding the wing mount.", "Move the wing station.")
        seg.shape = shape

    # --- access hatch over the root pin (JNT-ACC-001): opening in the top skin, printed frame + recess, flush cover, screws
    acc_parts: list[GenPart] = []
    ac = qr.get("access") if qr is not None else None
    if ac is not None:
        hseg = next(p for k, p in enumerate([p for p in fus_parts if p.process == "print"]) if cuts[k] - 0.01 <= ac["ring"][0] and ac["ring"][1] <= cuts[k + 1] + 0.01)
        host, cover_shape, frame = _build_access_hatch(hseg.shape, fus_solid, ac, qa, proc.hole_clearance_mm)
        hseg.shape = host
        hseg.infill_zones.append(frame)
        acc_parts = _access_parts(ac, qa, rs, R, fus_no, wing_no, hseg, cover_shape)

    # --- wing root segment: insert holes and pin holes (root bulkhead is thickened by the generator)
    root_seg = next(p for p in wing_parts if p.process == "print")
    depths = [max(ins.length_mm + 0.8, e + 0.5) for _, e, _ in chosen]
    wcuts = [_cyl((x, y_seat - 0.01, z), (x, y_seat + dpt, z), ins.head_diameter_mm / 2) for (x, z), dpt in zip(bolts, depths)]
    wcuts += [_cyl((x, y_seat - 0.01, z), (x, y_seat + wd, z), pr) for (x, z), (_, wd, _) in zip(pins, pin_stock)]
    root_seg.shape = geom.largest_solid(_cut_seq(root_seg.shape, *wcuts))
    for (x, z), dpt in zip(bolts, depths):
        root_seg.features.append(Feature("insert_hole", jb.rule_id, jb.version, {"insert": ins.id, "diameter_mm": ins.head_diameter_mm, "depth_mm": round(dpt, 2)}, [round(x, 2), round(y_seat, 2), round(z, 2)]))
    for (x, z), (_, wd, _) in zip(pins, pin_stock):
        root_seg.features.append(Feature("pin_hole", jp.rule_id, jp.version, {"diameter_mm": round(2 * pr, 2), "depth_mm": round(wd, 2)}, [round(x, 2), round(y_seat, 2), round(z, 2)]))

    # --- purchased hardware (named under the wing so it is mirrored with it)
    hw_parts: list[GenPart] = []
    findings: list[Finding] = []
    sm = rs.material(sl.sleeve_material)
    sleeve = _cyl(p_in, A(3.0), sleeve_r).intersect(inboard).cut(_cyl(A(-sl.sleeve_length_mm - 1), A(1.0), sl.tube_outer_diameter_mm / 2 + sl.sleeve_clearance_mm))
    sleeve_feats = [Feature("spar_sleeve", jl.rule_id, jl.version, {"length_mm": sl.sleeve_length_mm})]
    if qr is not None:
        tube = next(p for p in wing_parts if p.kind == "spar_tube")
        tube_y0 = tessellate_bounds(tube.shape)[0][1]
        sleeve, tube.shape = _drill_root_pin(sleeve, qr), _drill_root_pin(tube.shape, qr)
        qr["tube_drill_mm"] = round(qr["y"] - tube_y0, 1)
        qr["sleeve_drill_mm"] = round(y_seat - qr["y"], 1)
        loc = [round(qr["x"], 2), round(qr["y"], 2), round(qr["z_axis"], 2)]
        tube.features.append(Feature("tube_cross_hole", qj2.rule_id, qj2.version, {"diameter_mm": round(2 * qr["hole_r"], 2), "from_root_end_mm": qr["tube_drill_mm"]}, loc))
        sleeve_feats.append(Feature("tube_cross_hole", qj2.rule_id, qj2.version, {"diameter_mm": round(2 * qr["hole_r"], 2), "from_outboard_end_mm": qr["sleeve_drill_mm"]}, loc))
    hw_parts.append(GenPart(f"{wing_no}-SLV", f"Spar sleeve {2 * sleeve_r:.1f} x {sl.sleeve_length_mm:g} mm", "spar_sleeve", sleeve, sm.id, "purchased",
                            standard=True, features=sleeve_feats, material_rule_id=sm.rule_id))
    fm, im = rs.material(fast.material), rs.material(ins.material)
    for i, ((x, z), (use, eng, ok_)) in enumerate(zip(bolts, chosen), 1):
        t = t_eff[i]
        findings.append(Finding("joint.fastener_engagement", "PASS" if ok_ else "FAIL",
                                (f"Bolt {i}: {use.id} ({use.rule_id}) engages the insert by {eng:.1f} mm (rule minimum {eng_min:.1f} mm = {fchk.parameters['min_thread_engagement_factor'] if fchk else 1:g} x {d_b:g} mm; head seat to seat plane {t:.1f} mm)." if ok_ else
                                 f"Bolt {i}: no {fast.thread_diameter_mm:g} mm screw in the library gives {eng_min:.1f} mm engagement within the bulkhead at seat {t:.1f} mm (best {use.id}: {eng:.1f} mm)."),
                                use.rule_id, use.version, f"{wing_no}-BLT{i:02d}", [round(x, 1), round(y_seat, 1), round(z, 1)],
                                "" if ok_ else "Add a screw length to joints.yaml or move the bolt where the seat is thinner/thicker."))
        y_f = y_seat - t
        screw = _cyl((x, y_f, z), (x, y_f + use.length_mm, z), d_b / 2).fuse(_cyl((x, y_f - use.head_height_mm, z), (x, y_f, z), use.head_diameter_mm / 2))
        hw_parts.append(GenPart(f"{wing_no}-BLT{i:02d}", f"Screw {use.id}", "fastener", screw, fm.id, "purchased", standard=True,
                                features=[Feature("fastener", use.rule_id, use.version, {"fastener_id": use.id, "length_mm": use.length_mm, "engagement_mm": round(eng, 2)})], material_rule_id=fm.rule_id))
        insert = _cyl((x, y_seat, z), (x, y_seat + ins.length_mm, z), ins.head_diameter_mm / 2).cut(_cyl((x, y_seat - 0.1, z), (x, y_seat + ins.length_mm + 0.1, z), d_b / 2))
        hw_parts.append(GenPart(f"{wing_no}-INS{i:02d}", f"Heat-set insert {ins.id}", "fastener", insert, im.id, "purchased",
                                standard=True, features=[Feature("insert", ins.rule_id, ins.version, {"fastener_id": ins.id, "length_mm": ins.length_mm})], material_rule_id=im.rule_id))
    pm = rs.material(pi.pin_material)
    for i, ((x, z, dpt), (L_, wd, st_)) in enumerate(zip(pin_f, pin_stock), 1):
        hw_parts.append(GenPart(f"{wing_no}-DWL{i:02d}", f"Dowel pin {pi.pin_diameter_mm:g} x {L_:g} mm", "dowel_pin", _cyl((x, y_seat - dpt, z), (x, y_seat + wd, z), pi.pin_diameter_mm / 2),
                                pm.id, "purchased", standard=True,
                                features=[Feature("dowel_pin", jp.rule_id, jp.version, {"length_mm": L_, "required_length_mm": round(dpt + WING_PIN_DEPTH_MM, 2), "stock_rule_id": st_.rule_id}),
                                          Feature("dowel_standard_length", st_.rule_id, st_.version, {"length_mm": L_, "required_length_mm": round(dpt + WING_PIN_DEPTH_MM, 2)})],
                                material_rule_id=pm.rule_id))
    if qr is not None:
        qm = rs.material(qpin.material)
        x, y, zs = qr["x"], qr["y"], qr["z_seat"]
        shaft = cq.Solid.makeCylinder(qpin.thread_diameter_mm / 2, qpin.length_mm, cq.Vector(x, y, zs - qpin.length_mm), cq.Vector(0, 0, 1))
        head = cq.Solid.makeCylinder(qpin.head_diameter_mm / 2, qpin.head_height_mm, cq.Vector(x, y, zs), cq.Vector(0, 0, 1))
        hw_parts.append(GenPart(f"{wing_no}-QR00", f"Quick-release pin {qpin.id} (wing root)", "fastener", geom.largest_solid(shaft.fuse(head)), qm.id, "purchased", standard=True,
                                features=[Feature("fastener", qpin.rule_id, qpin.version, {"fastener_id": qpin.id, "length_mm": qpin.length_mm, "tool_free": qp2.tool_free, "role": "wing root retention"})],
                                mass_kg=qpin.mass_g / 1000.0, mass_note=f"Mass from fastener rule {qpin.rule_id}", material_rule_id=qm.rule_id))
    for p in hw_parts:
        if p.mass_kg is None:
            p.mass_kg, p.mass_note = solid_mass(p.shape, rs.material(p.material_id))

    # --- joint findings (rule-traced)
    if bolts:
        d_edge = min(outer_root.exterior.distance(Point(x, z)) for x, z in bolts)
        findings.append(Finding("joint.edge_distance", "PASS" if d_edge >= r_edge - 1e-6 else "FAIL",
                                f"Bolt edge distance {d_edge:.1f} mm {'>=' if d_edge >= r_edge - 1e-6 else '<'} {edge.min_edge_distance_diameters:g} x {d_b:g} mm = {r_edge:.1f} mm in {mat.id}.",
                                edge.rule_id, edge.version, wing_no, [round(bolts[0][0], 1), round(y_seat, 1), round(bolts[0][1], 1)], "Increase the root chord/thickness or reduce the bolt size."))
    sp = min((math.dist(a, b) for i, a in enumerate(bolts) for b in bolts[i + 1:]), default=None)
    if sp is not None:
        findings.append(Finding("joint.bolt_spacing", "PASS" if sp >= edge.min_spacing_diameters * d_b - 1e-6 else "FAIL",
                                f"Bolt spacing {sp:.1f} mm vs minimum {edge.min_spacing_diameters:g} x {d_b:g} = {edge.min_spacing_diameters * d_b:.1f} mm.", edge.rule_id, edge.version, wing_no))
    lpc = next((c for c in rs.checks.checks if c.check_type == "load_path_continuity"), None)
    if lpc and lpc.enabled:
        need = lpc.parameters["min_sleeve_engagement_factor"] * sl.tube_outer_diameter_mm
        findings.append(Finding("joint.load_path_continuity", "PASS" if engage >= need else lpc.severity_on_fail,
                                f"Spar tube engages the fuselage sleeve by {engage:.0f} mm (needs >= {lpc.parameters['min_sleeve_engagement_factor']:g} tube diameters = {need:.0f} mm); "
                                "spar tube is continuous from wing tip into the sleeve.", lpc.rule_id, lpc.version, f"{wing_no}-SPAR", None, "Lengthen the sleeve or the tube extension."))
    min_pad = min(tpad(x, z) for x, z in bolts + pins)
    findings.append(Finding("joint.seat_thickness", "PASS" if min_pad >= bo.doubler_thickness_mm - 1e-6 else "FAIL",
                            f"Seat pad thickness at the fixings is at least {min_pad:.1f} mm (rule doubler {bo.doubler_thickness_mm:g} mm).", jb.rule_id, jb.version, fus_no))
    if cables:
        findings.append(Finding("component.cable_channel", "PASS", f"{len(cables)} component cable(s) continue from the wing root through the seat pad and fuselage skin (pass-through holes cut), clear of the fuselage frames, the sleeve boss, the bolts and the dowels.",
                                cables[0][3], cables[0][4], fus_no, [round(cables[0][0], 1), round(y_seat, 1), round(cables[0][1], 1)]))
    root_qr_sum = None
    if qr is not None:
        loc = [round(qr["x"], 1), round(qr["y"], 1), round(qr["z_axis"], 1)]
        ok_e = qr["d_e"] >= qr["e_req"] - 1e-9 and qr["d_tube"] >= qr["e_tube"] - 1e-9
        findings.append(Finding("joint.quick_release", "PASS" if ok_e else "FAIL",
                                f"Wing root: tool-free {qpin.id} ({qpin.rule_id}, {qpin.length_mm:g} mm) through a {2 * qr['collar_r']:.1f} mm printed collar on the sleeve boss, the sleeve and the spar tube; "
                                f"hole centre {qr['d_e']:.1f} mm from the seat face (needs {qr['e_req']:.1f} mm: printed {qr['ef_print']:g} x / sleeve {qr['ef_sleeve']:g} x {qpin.thread_diameter_mm:g} mm, rule {qr['ed_rule'] or 'default'}) "
                                f"and {qr['d_tube']:.1f} mm from the tube end. The pin's balls stand {qr['ball_clear']:.1f} mm past the collar. "
                                f"Drill the spar tube {2 * qr['hole_r']:.1f} mm at {qr['tube_drill_mm']:.1f} mm from its root end and the sleeve at {qr['sleeve_drill_mm']:.1f} mm from its outboard end. "
                                "The root screws and inserts are not used.", qj2.rule_id, qj2.version, f"{wing_no}-QR00", loc))
        findings.append(Finding("joint.quick_release_capture", "PASS", f"The wing root segment is held on the tube between the seat pad and segment 2, which the section quick-release pin (joint 1) locks to the tube; "
                                "the alignment dowels carry the torque about the tube.", qj2.rule_id, qj2.version, f"{wing_no}-S01"))
        if ac is None:
            findings.append(Finding("joint.quick_release_access", "WARN", f"The root pin is inserted from inside the fuselage, from above ({hand:g} mm free height is kept over its head); "
                                    "an access hatch or canopy opening in the fuselage is NOT generated (no wing_fuselage access_hatch rule in the rule set).", qj2.rule_id, qj2.version, f"{wing_no}-QR00", loc,
                                    "Reach it through the open fuselage end, or add a wing_fuselage access_hatch rule (like JNT-ACC-001) to joints.yaml to generate a hatch over the pin."))
        else:
            findings += _access_findings(ac, qa, qj2, qpin, fus_no, wing_no, hseg)
        root_qr_sum = {"joint": 0, "location": "wing root (fuselage sleeve boss)", "joint_class": "field", "reason": root_field[1], "classification_rule_id": root_field[2].rule_id, "y_mm": round(qr["y"], 1), "tube_drill_from_root_end_mm": qr["tube_drill_mm"],
                       "sleeve_drill_from_outboard_end_mm": qr["sleeve_drill_mm"], "hole_diameter_mm": round(2 * qr["hole_r"], 2), "pin": qpin.id,
                       "edge_distance_mm": round(qr["d_e"], 2), "part_no": f"{wing_no}-QR00", "rule_id": qj2.rule_id}

    # --- explicit joint list (generate/model.py GenJoint): the wing root to the fuselage segment(s) under each fixing
    fprint = [p for p in fus_parts if p.process == "print"]

    def fseg_at(x):
        return next((p.part_no for k, p in enumerate(fprint) if cuts[k] - 1 <= x <= cuts[k + 1] + 1), None)
    tube_no = next((p.part_no for p in wing_parts if p.kind == "spar_tube"), None)
    sleeve_segs = sorted({p.part_no for p in fprint if any(f.kind == "sleeve_bore" for f in p.features)})
    for fs in sleeve_segs:
        if tube_no:
            hw_parts[0].joints.append(GenJoint("spar_sleeve_socket", fs, tube_no, jl.rule_id, jl.version, hardware=[f"{wing_no}-SLV"],
                                               params={"sleeve_length_mm": sl.sleeve_length_mm, "tube_engagement_mm": round(float(engage), 1)}))
    by_seg: dict = {}
    for i, ((x, z), _c) in enumerate(zip(bolts, chosen), 1):
        by_seg.setdefault(fseg_at(x), []).append(i)
    for fs, ii in sorted((k, v) for k, v in by_seg.items() if k):
        root_seg.joints.append(GenJoint("wing_root_bolted", fs, root_seg.part_no, jb.rule_id, jb.version,
                                        hardware=[f"{wing_no}-BLT{i:02d}" for i in ii] + [f"{wing_no}-INS{i:02d}" for i in ii],
                                        params={"bolts": len(ii), "fastener": fast.id, "insert": ins.id, "seat_plane_y_mm": round(y_seat, 2)}))
    by_seg = {}
    for i, (x, z, _d) in enumerate(pin_f, 1):
        by_seg.setdefault(fseg_at(x), []).append(i)
    for fs, ii in sorted((k, v) for k, v in by_seg.items() if k):
        root_seg.joints.append(GenJoint("alignment_dowel", fs, root_seg.part_no, jp.rule_id, jp.version, hardware=[f"{wing_no}-DWL{i:02d}" for i in ii],
                                        params={"dowels": len(ii), "pin_diameter_mm": pi.pin_diameter_mm}))
    if qr is not None and tube_no and fseg_at(qr["x"]):
        root_seg.joints.append(GenJoint("quick_release_pin", fseg_at(qr["x"]), tube_no, qj2.rule_id, qj2.version, hardware=[f"{wing_no}-QR00"],
                                        params={"pin": qpin.id, "through": [f"{wing_no}-SLV", tube_no]}))
    if ac is not None and acc_parts:
        acc_parts[0].joints.append(GenJoint("hatch_screwed", hseg.part_no, acc_parts[0].part_no, qa.rule_id, qa.version, hardware=[acc_parts[1].part_no],
                                            params={"screws": len(ac["screws"]), "fastener": ac["fastener"].id}))

    parts = fus_parts + acc_parts + wing_parts + hw_parts
    notes = fus_notes + wing_notes + extra_notes + [
        f"Wing root seated on a flat pad at y = {y_seat:.1f} mm, wing LE x = {wx:.1f} mm. Right side modelled; the left joint is its mirror image "
        "(mass of the left pad/boss is not yet added).",
        f"Joint rules: {jl.rule_id} (sleeve), {jb.rule_id} (bolts), {jp.rule_id} (pins)." if qr is None else
        f"Joint rules: {jl.rule_id} (sleeve), {jp.rule_id} (pins), {qj2.rule_id} (tool-free root cross pin replaces the {jb.rule_id} screws; the {jb.rule_id} doubler still sizes the seat pad)."]
    if quick_release and root_field is not None and not root_field[0]:
        notes.append(f"The wing-to-fuselage joint is a factory joint ({root_field[2].rule_id}: {root_field[1]}): the wing root keeps its screws, no root quick-release.")
    elif quick_release and qj2 is None:
        notes.append("No wing_fuselage quick_release rule in the rule set: the wing root keeps its screws; only the wing segment joints are tool-free.")
    if summ_x:
        notes.append(f"Component, control-surface and quick-release positions in the summary are in the wing's own frame (y = span from the wing root); the wing is moved by {[round(float(v), 2) for v in off]} mm in the assembly.")
    sx = {"wing_segments": wing_info["segments"], "fuselage_segments": fus_info["segments"], "wing_x_mm": round(float(wx), 2), "seat_plane_y_mm": round(y_seat, 2),
          "bolts": len(bolts), "pins": len(pins), "assembly": True, "wing_offset_mm": [round(float(v), 2) for v in off],
          "wing_part_no": wing_no}                 # parts numbered under it have an unmodelled port mirror twin (generate/handed.py)
    sx.update(summ_x)
    if root_qr_sum:
        sx["quick_release"] = [root_qr_sum] + list(sx.get("quick_release", []))
        sx["root_quick_release"] = True
    if ac is not None:
        (ox0, ox1, oy0, oy1) = ac["opening"]
        sx["root_pin_access"] = {"part_no": f"{fus_no}-ACC01", "host_part_no": hseg.part_no, "rule_id": qa.rule_id, "opening_mm": [round(ox1 - ox0, 1), round(oy1 - oy0, 1)],
                                 "opening_center_mm": [round((ox0 + ox1) / 2, 1), round((oy0 + oy1) / 2, 1), round(ac["o_top"], 1)],
                                 "fastener": ac["fastener"].id, "fastener_count": len(ac["screws"]), "lip_mm": round(ac["lip"], 2)}
        notes.append(f"Root pin access: {ox1 - ox0:.0f} x {oy1 - oy0:.0f} mm opening in the fuselage top skin over the pin ({qa.rule_id}), closed by the printed cover {fus_no}-ACC01 "
                     f"({len(ac['screws'])} x {ac['fastener'].id}; the screw heads stand {ac['fastener'].head_height_mm:g} mm proud of the skin).")
    info = {"rules": R, "segments": wing_info["segments"] + fus_info["segments"], "cuts": wing_info["cuts"], "axis": [(axis_l[0] + off).tolist(), (axis_l[1] + off).tolist()],
            "summary_extra": sx}
    sections = [{"section": "wing", "prefix": wing_no, "mirror": 2}, {"section": "fuselage", "prefix": fus_no, "mirror": 1}]
    return finish_design(parts, notes, info, rs, opts, "assembly", findings + extra, sections)


# ------------------------------------------------------------------ tool-free root cross pin (JNT-QR-002)
def _root_collar(qj2, qp2, qpin, sl, proc, skin_t):
    """Collar radius around the sleeve, how far above the axis the pin head seats, and the pin length needed. Rules only, so it runs before any CAD."""
    sleeve_r = sl.tube_outer_diameter_mm / 2 + sl.sleeve_clearance_mm + sl.sleeve_wall_thickness_mm
    collar_r = max(sleeve_r + 2 * skin_t, sleeve_r + proc.hole_clearance_mm + qp2.boss_wall_mm)     # never thinner than the JNT-WF-001 boss
    head_r = qpin.head_diameter_mm / 2
    if head_r + 0.3 >= collar_r or qpin.thread_diameter_mm / 2 + qp2.hole_clearance_mm >= sl.tube_outer_diameter_mm / 2:
        raise GenerationError("RULE_UNSUPPORTED", f"{qj2.rule_id}: the {qpin.id} pin ({qpin.thread_diameter_mm:g} mm, head {qpin.head_diameter_mm:g} mm) does not suit a {2 * collar_r:.1f} mm collar on a {sl.tube_outer_diameter_mm:g} mm tube.",
                              "Choose a smaller pin_fastener or a larger boss_wall_mm.")
    rise = math.sqrt(collar_r ** 2 - (head_r + 0.3) ** 2)         # the head seats on a flat spot-face this far above the spar axis
    need = rise + collar_r + QR_BALL_CLEARANCE_MM
    if qpin.length_mm < need:
        raise GenerationError("QR_ROOT_PIN_TOO_SHORT", f"{qj2.rule_id}: the {qpin.id} pin is {qpin.length_mm:g} mm long but must reach {need:.1f} mm through the {2 * collar_r:.1f} mm collar on the sleeve boss "
                              f"(plus {QR_BALL_CLEARANCE_MM:g} mm for the locking balls).", "Choose a longer pin_fastener in the rule, or reduce boss_wall_mm.")
    return collar_r, rise, need


def tessellate_bounds(shape):
    from .orientation import tessellate
    return tessellate(shape).bounds


def _plan_root_pin(qj2, qp2, qpin, rs, R, A, fus_mesh, sleeve_r, bore_r, boss_r, engage, sl, x_free, hand=QR_HAND_CLEARANCE_MM, access=None, qa=None) -> dict:
    """Vertical ball-lock pin through a printed collar on the sleeve boss, inside the fuselage. Local y (A's argument) is
    measured from the seat plane, negative into the fuselage. Every limit is from a rule; nothing that does not fit is moved silently.
    With `access` (the JNT-ACC-001 planner) a position also needs room for the access opening over the pin head in the top skin;
    the first position along the sleeve that has it is used, and the finding reports where."""
    d = qpin.thread_diameter_mm
    hole_r = d / 2 + qp2.hole_clearance_mm
    head_r, head_h = qpin.head_diameter_mm / 2, qpin.head_height_mm
    skin_t = R.skin.skin_thickness_mm
    collar_r, rise, _need = _root_collar(qj2, qp2, qpin, sl, R.proc, skin_t)
    ef_print, ed_p = _edge_factor(rs, R.material.id, 2.5)
    ef_sleeve, _ = _edge_factor(rs, sl.sleeve_material, ef_print)
    ef_tube, _ = _edge_factor(rs, R.spar.material)                # conservative when the tube material has no rule
    e_req = max(ef_print, ef_sleeve) * d                          # hole centre to the seat face (boss end and sleeve end)
    e_tube = ef_tube * d
    tried = []
    access_why: list = []
    d_e = e_req
    while d_e <= engage - e_tube + 1e-9:
        P = A(-d_e)
        x, y, za = float(P[0]), float(P[1]), float(P[2])
        z_seat = za + rise
        z_bot = z_seat - qpin.length_mm
        try:
            inner = geom.inset(_slice_x(fus_mesh, x), skin_t, "fuselage skin", x)
        except GenerationError:
            break
        head_box = sbox(y - head_r - 1.0, z_seat, y + head_r + 1.0, z_seat + head_h + hand)
        shaft_box = sbox(y - hole_r - 0.5, z_bot - 1.0, y + hole_r + 0.5, z_seat)
        collar_box = sbox(y - hole_r - 0.5, za - collar_r - 0.5, y + hole_r + 0.5, za + collar_r + 0.5)
        if inner.contains(head_box) and inner.contains(shaft_box) and inner.contains(collar_box):
            if not x_free(x, head_r + 1.0):
                raise GenerationError("QR_ROOT_HITS_FRAME", f"{qj2.rule_id}: the root cross pin at x = {x:.0f} mm (on the spar axis) would pass through a fuselage frame or segment joint.",
                                      "Move the wing with wing_x_mm so the spar axis is between two fuselage frames, or turn quick-release off.")
            d_tube = engage - d_e
            cand = {"x": x, "y": y, "z_axis": za, "z_seat": z_seat, "z_bot": z_bot, "hole_r": hole_r, "head_r": head_r, "collar_r": collar_r, "d_e": d_e, "e_req": e_req,
                    "ef_print": ef_print, "ef_sleeve": ef_sleeve, "ed_rule": ed_p.rule_id if ed_p else None, "d_tube": d_tube, "e_tube": e_tube,
                    "ball_clear": (za - collar_r) - z_bot, "sleeve_r": sleeve_r, "hand": hand,
                    "c0": A(-d_e - e_req).tolist(), "c1": A(-0.5).tolist()}          # collar: one edge distance inboard of the hole, to just short of the seat plane
            if access is None:
                return cand
            ac = access(cand)
            if isinstance(ac, dict):
                cand["access"] = ac
                return cand
            access_why.append((round(d_e, 1), round(y, 1), ac))
        tried.append(round(d_e, 1))
        d_e += 0.5
    if access_why:
        d0, y0, why = access_why[0]
        raise GenerationError("QR_ROOT_ACCESS_NO_ROOM", f"{qa.rule_id}: no root cross pin position along the sleeve leaves room for the access opening over the pin head in the fuselage top skin "
                              f"({len(access_why)} positions tried, pin y {access_why[-1][1]:g}..{y0:g} mm). At the first position (pin {d0:g} mm from the seat face): {why}.",
                              "Move the wing with wing_x_mm so the spar axis lies in a frame bay away from the segment joints, use a taller fuselage section, "
                              f"reduce hand_clearance_mm or use a smaller fastener in {qa.rule_id}, or remove the access_hatch rule (the hatch is then not generated).")
    raise GenerationError("QR_ROOT_NO_ROOM", f"{qj2.rule_id}: no position along the sleeve inside the fuselage has room for the {qpin.id} root cross pin "
                          f"({qpin.length_mm:g} mm pin, {2 * collar_r:.1f} mm collar, {hand:g} mm free above the head, at least {e_req:.1f} mm from the seat face and {e_tube:.1f} mm from the tube end).",
                          "Use a taller fuselage section, a shorter pin_fastener, or turn quick-release off.")


def _add_root_pin_to_fuselage(shape, seg, qr, bore, fus_solid, qj2):
    """Collar fused onto the sleeve boss, then cross hole and spot-face, each tool on its own with volume checks
    (the sleeve bore is cut by the caller afterwards, through boss and collar alike)."""
    x, y, za, cr = qr["x"], qr["y"], qr["z_axis"], qr["collar_r"]

    def fail(step):
        return GenerationError("QR_ROOT_BOOLEAN_FAILED", f"{qj2.rule_id}: {step} for the root cross pin gave an invalid result in the fuselage.", "Move the wing slightly (wing_x_mm); turn quick-release off meanwhile.")
    collar = _cyl(qr["c0"], qr["c1"], cr).intersect(fus_solid)               # never outside the fuselage skin
    if not collar.Solids():
        raise fail("the collar")
    collar = geom.largest_solid(collar)
    v0 = shape.Volume()
    s1 = geom.largest_solid(shape.fuse(collar, tol=1e-3))
    v1 = s1.Volume()
    if not (v0 - 1e-3 <= v1 <= v0 + collar.Volume() + 1.0):
        raise fail("fusing the collar")
    hole = cq.Solid.makeCylinder(qr["hole_r"], (qr["z_seat"] + 0.5) - (qr["z_bot"] - 0.5), cq.Vector(x, y, qr["z_bot"] - 0.5), cq.Vector(0, 0, 1))
    spot = cq.Solid.makeCylinder(qr["head_r"] + 0.3, (za + cr + 1.0) - qr["z_seat"], cq.Vector(x, y, qr["z_seat"]), cq.Vector(0, 0, 1))   # overlaps the hole by 0.5 mm: no coplanar faces
    s = s1
    for step, tool in (("the cross hole", hole), ("the head spot-face", spot)):
        vb = s.Volume()
        s = s.cut(tool)
        if not s.Solids() or s.Volume() > vb + 1e-6 or s.Volume() < vb - tool.Volume() - 1.0:
            raise fail(step)
        s = geom.largest_solid(s)
    if s.Volume() >= v1 - 1e-3:
        raise fail("the cross hole")
    seg.infill_zones.append(collar)
    loc = [round(x, 2), round(y, 2), round(za, 2)]
    seg.features.append(Feature("quick_release_boss", qj2.rule_id, qj2.version, {"boss_radius_mm": round(cr, 2), "boss_length_mm": round(float(np.linalg.norm(np.array(qr["c1"]) - np.array(qr["c0"]))), 2),
                                                                                 "edge_distance_mm": round(qr["d_e"], 2), "location": "wing root, on the sleeve boss"}, loc))
    seg.features.append(Feature("quick_release_hole", qj2.rule_id, qj2.version, {"diameter_mm": round(2 * qr["hole_r"], 2), "spot_face_diameter_mm": round(2 * qr["head_r"] + 0.6, 2), "pin_axis": "z"}, loc))
    return s


def _drill_root_pin(shape, qr):
    x, y, za, r = qr["x"], qr["y"], qr["z_axis"], qr["hole_r"]
    h = qr["sleeve_r"] + 2.0
    v0 = shape.Volume()
    out = shape.cut(cq.Solid.makeCylinder(r, 2 * h, cq.Vector(x, y, za - h), cq.Vector(0, 0, 1)))
    if not out.Solids() or out.Volume() > v0 + 1e-6 or out.Volume() < v0 - math.pi * r * r * 2 * h - 1.0:
        raise GenerationError("QR_ROOT_BOOLEAN_FAILED", "Drilling the spar tube/sleeve for the root cross pin failed.", "Report it; turn quick-release off meanwhile.")
    return geom.largest_solid(out)


# ------------------------------------------------------------------ access hatch over the root pin (JNT-ACC-001)
def _z_top(poly: Polygon, y: float):
    """Height of the outer surface (top of the fuselage section) at y, or None when y is outside the section."""
    g = LineString([(y, -1e4), (y, 1e4)]).intersection(poly)
    return None if g.is_empty else float(g.bounds[3])


def _plan_access(cand: dict, ctx: dict):
    """Access opening over the root pin head (candidate pin position `cand`) in the fuselage top skin, from the rules only (no CAD).
    Opening = pin head + 2 x hand clearance square, placed so the head (+ clearance) lies fully under it, clear of the fuselage frames;
    around it a lip of 2 edge distances carries the cover flange in a recess and the retention screws (centres one edge distance from the
    opening and recess edges). The opening and lip must stay clear of the segment joints, the wing seat pad and the sleeve boss/collar.
    Returns the placement dict, or a reason string when this pin position does not work."""
    qap, rf = ctx["params"], ctx["fastener"]
    x, y, head_r = cand["x"], cand["y"], cand["head_r"]
    hand = qap.hand_clearance_mm
    s = 2 * (head_r + hand)
    need = head_r + HEAD_CLEARANCE_MM
    d, L = rf.thread_diameter_mm, rf.length_mm
    e = ctx["efac"] * d
    lip = 2 * e
    depth = ctx["skin_t"]
    px0, px1, pz1, _y_seat = ctx["pad"]
    collar_top = cand["z_axis"] + max(cand["collar_r"], ctx["boss_r"])

    def starts(c0, lo, hi):                                   # candidate opening starts, nearest to centred on the pin first
        return [float(v) for v in sorted(np.arange(lo, hi + 1e-9, 0.5), key=lambda v: (round(abs(v - c0), 6), v))]

    def zt(xx, yy):
        return _z_top(ctx["slice"](xx), yy)

    ox0 = next((v for v in starts(x - s / 2, x + need - s, x - need) if ctx["x_free"](v + s / 2, s / 2) and ctx["joint_free"](v + s / 2, s / 2 + lip)), None)
    if ox0 is None:
        return (f"the {s:.0f} mm opening (pin head {2 * head_r:g} mm + 2 x {hand:g} mm hand clearance) does not fit between the fuselage frames at x = {x:.0f} mm "
                f"with its {lip:.0f} mm retention lip clear of the segment joints")
    ox1 = ox0 + s
    rx0, rx1 = ox0 - lip, ox1 + lip
    sxs = [(ox0 + ox1) / 2] if qap.fastener_count == 2 else [ox0 + s / 4, ox1 - s / 4]
    if len(sxs) > 1 and s / 2 < ctx["spacing"] * d - 1e-9:
        return f"the {len(sxs) * 2} retention screws would be {s / 2:.1f} mm apart, below the minimum spacing {ctx['spacing']:g} x {d:g} mm"
    hr = rf.head_diameter_mm / 2
    first = None
    for oy0 in starts(y - s / 2, y + need - s, y - need):
        oy1 = oy0 + s
        ry0, ry1 = oy0 - lip, oy1 + lip
        ring = [zt(xx, yy) for xx in np.linspace(rx0, rx1, 7) for yy in np.linspace(ry0, ry1, 9)]
        if any(v is None for v in ring):
            first = first or f"the opening with its retention lip (y {ry0:.0f}..{ry1:.0f} mm) runs off the top of the fuselage section"
            continue
        ring_min = min(ring)
        if rx1 > px0 and rx0 < px1 and ring_min < pz1 + 1.0:
            first = first or (f"the opening with its retention lip (y {ry0:.0f}..{ry1:.0f} mm) would cut the wing seat pad: the skin there drops to z = {ring_min:.0f} mm, "
                              f"below the top of the pad (z = {pz1:.0f} mm)")
            continue
        o_min = min(zt(xx, yy) for xx in np.linspace(ox0, ox1, 5) for yy in np.linspace(oy0, oy1, 7))
        screws, bad = [], None
        for sx in sxs:
            for sy in (oy0 - e, oy1 + e):
                zs = zt(sx, sy)
                zh = [zt(sx + dx, sy + dy) for dx, dy in ((0, 0), (hr, 0), (-hr, 0), (0, hr), (0, -hr))]
                if zs is None or any(v is None for v in zh):
                    bad = "a retention screw head would overhang the fuselage section"
                    break
                zh = max(zh)
                eng = L - depth - (zh - zs)
                if eng < ctx["eng_min"] - 1e-9:
                    bad = f"the {rf.id} retention screw would engage the frame by only {eng:.1f} mm on the curved skin (rule minimum {ctx['eng_min']:.1f} mm)"
                    break
                screws.append({"x": float(sx), "y": float(sy), "z_skin": zs, "z_head": zh, "eng": eng})
            if bad:
                break
        if bad:
            first = first or bad
            continue
        t_frame = max(sc["z_head"] - sc["z_skin"] for sc in screws) + L + 1.0      # frame depth under the outer surface (vertical)
        frame_bot, col_bot = ring_min - t_frame, o_min - t_frame
        if min(frame_bot, col_bot) < collar_top + 1.0:
            first = first or (f"the retention frame / opening would reach down to z = {min(frame_bot, col_bot):.0f} mm, into the sleeve boss and pin collar (top z = {collar_top:.0f} mm)")
            continue
        head_top = cand["z_seat"] + ctx["head_h"]
        return {"opening": (ox0, ox1, oy0, oy1), "ring": (rx0, rx1, ry0, ry1), "lip": lip, "edge_mm": e, "depth": depth, "frame_t": t_frame,
                "frame_bot": frame_bot, "col_bot": col_bot, "o_min": o_min, "o_top": max(ring), "screws": screws, "fastener": rf, "fit": ctx["fit"],
                "free_above_head_mm": o_min - depth - head_top, "head_r": head_r, "hand": hand, "size_mm": s, "pin_xy": (x, y), "head_top": head_top,
                "efac": ctx["efac"], "ed": ctx["ed"], "eng_min": ctx["eng_min"], "eng_rule": ctx["eng_rule"], "spacing_mm": (s / 2 if len(sxs) > 1 else None)}
    return first or "no opening position over the pin head works"


def _build_access_hatch(shape, fus_solid, ac: dict, qa, hole_clr: float):
    """Host segment with frame, opening, recess and pilot holes; the cover (skin plug + flange) with screw clearance holes.
    Every boolean is one tool at a time and verified (validity, volume moves the right way)."""
    def fail(step):
        return GenerationError("QR_ACCESS_BOOLEAN_FAILED", f"{qa.rule_id}: {step} for the root-pin access hatch gave an invalid result.",
                               "Move the wing slightly (wing_x_mm); meanwhile remove the access_hatch rule (the hatch is then not generated).")

    def inter(a, b, what):
        out = a.intersect(b)
        if not out.Solids():
            raise fail(what)
        out = geom.largest_solid(out)
        if not out.isValid() or out.Volume() <= 0 or out.Volume() > min(a.Volume(), b.Volume()) + 1.0:
            raise fail(what)
        return out

    def cut(s, tool, what, must_remove=True):
        vb = s.Volume()
        out = s.cut(tool)
        if not out.Solids():
            raise fail(what)
        out = geom.largest_solid(out)
        if not out.isValid() or out.Volume() > vb + 1e-6 or out.Volume() < vb - tool.Volume() - 1.0 or (must_remove and out.Volume() > vb - 1e-3):
            raise fail(what)
        return out

    ox0, ox1, oy0, oy1 = ac["opening"]
    rx0, rx1, ry0, ry1 = ac["ring"]
    t, depth, clr = ac["frame_t"], ac["depth"], ac["fit"]
    zb, zt = ac["frame_bot"] - 2.0, fus_solid.BoundingBox().zmax + 2.0
    outer = inter(fus_solid, geom.box_at(rx0, rx1, ry0, ry1, zb, zt), "the retention frame region")
    frame = cut(outer, fus_solid.translate(cq.Vector(0, 0, -t)), "the retention frame")                    # conformal layer t deep under the outer surface
    frame = cut(frame, geom.box_at(ox0, ox1, oy0, oy1, zb - 1.0, zt + 1.0), "the retention frame opening")
    layer = cut(outer, fus_solid.translate(cq.Vector(0, 0, -depth)), "the cover recess")                   # top `depth` of the skin over the lip
    v0 = shape.Volume()
    host = shape.fuse(frame, tol=1e-3)
    if not host.Solids():
        raise fail("fusing the retention frame")
    host = geom.largest_solid(host)
    if not host.isValid() or not (v0 - 1e-3 <= host.Volume() <= v0 + frame.Volume() + 1.0):
        raise fail("fusing the retention frame")
    host = cut(host, geom.box_at(ox0, ox1, oy0, oy1, ac["col_bot"], zt), "the access opening")
    host = cut(host, layer, "the cover recess")
    rf = ac["fastener"]
    for sc in ac["screws"]:
        z0 = sc["z_head"] - rf.length_mm - 0.5
        host = cut(host, cq.Solid.makeCylinder(pilot_hole_mm(rf, f"{qa.rule_id} root-pin access hatch screws") / 2, sc["z_skin"] + 1.0 - z0, cq.Vector(sc["x"], sc["y"], z0), cq.Vector(0, 0, 1)), "a retention screw pilot hole")
    # cover: the skin plug (fit clearance all round) + a flange in the recess (fit clearance at its edge and under it)
    plug = inter(shape, geom.box_at(ox0 + clr, ox1 - clr, oy0 + clr, oy1 - clr, ac["col_bot"] - 1.0, zt), "the cover plug")
    fl_outer = inter(fus_solid, geom.box_at(rx0 + clr, rx1 - clr, ry0 + clr, ry1 - clr, zb, zt), "the cover flange region")
    flange = cut(fl_outer, fus_solid.translate(cq.Vector(0, 0, -(depth - clr))), "the cover flange")
    cover = plug.fuse(flange, tol=1e-3)
    if not cover.Solids():
        raise fail("joining the cover plug and flange")
    cover = geom.largest_solid(cover)
    if not cover.isValid() or not (max(plug.Volume(), flange.Volume()) - 1e-3 <= cover.Volume() <= plug.Volume() + flange.Volume() + 1e-3):
        raise fail("joining the cover plug and flange")
    for sc in ac["screws"]:
        z0 = sc["z_skin"] - depth - 1.0
        cover = cut(cover, cq.Solid.makeCylinder(rf.thread_diameter_mm / 2 + hole_clr, sc["z_head"] + 1.0 - z0, cq.Vector(sc["x"], sc["y"], z0), cq.Vector(0, 0, 1)), "a cover screw hole")
    return host, cover, frame


def _access_parts(ac: dict, qa, rs, R, fus_no: str, wing_no: str, host: GenPart, cover_shape) -> list[GenPart]:
    ox0, ox1, oy0, oy1 = ac["opening"]
    rf = ac["fastener"]
    n = len(ac["screws"])
    loc = [round((ox0 + ox1) / 2, 2), round((oy0 + oy1) / 2, 2), round(ac["o_min"], 2)]
    host.features.append(Feature("access_opening", qa.rule_id, qa.version, {"opening_mm": [round(ox1 - ox0, 2), round(oy1 - oy0, 2)], "for": f"{wing_no}-QR00",
                                                                            "pin_head_diameter_mm": round(2 * ac["head_r"], 2), "hand_clearance_mm": ac["hand"]}, loc))
    host.features.append(Feature("hatch_frame", qa.rule_id, qa.version, {"lip_mm": round(ac["lip"], 2), "frame_depth_mm": round(ac["frame_t"], 2), "recess_depth_mm": ac["depth"],
                                                                         "pilot_diameter_mm": pilot_hole_mm(rf, f"{qa.rule_id} root-pin access hatch screws"), "pilot_rule_id": rf.rule_id, "pilot_holes": n}, loc))
    cover = GenPart(f"{fus_no}-ACC01", f"Access hatch cover over the wing root pin {wing_no}-QR00", "print_segment", cover_shape, R.material.id, "print",
                    features=[Feature("hatch_cover", qa.rule_id, qa.version, {"for": f"{wing_no}-QR00", "opening_mm": [round(ox1 - ox0, 2), round(oy1 - oy0, 2)],
                                                                             "fit_clearance_mm": ac["fit"]}, loc),
                              Feature("hatch_retention", qa.rule_id, qa.version, {"screws": n, "fastener": rf.id, "lip_mm": round(ac["lip"], 2), "recess_depth_mm": ac["depth"],
                                                                                 "edge_distance_mm": round(ac["edge_mm"], 2)}, loc)],
                    material_rule_id=R.material.rule_id)
    sc = ac["screws"][0]
    # drawn at the pilot (thread core) diameter: the thread the screw cuts into its pilot hole is not modelled as an overlap
    shaft = cq.Solid.makeCylinder(pilot_hole_mm(rf, f"{fus_no}-ACC01 hatch screws") / 2, rf.length_mm, cq.Vector(sc["x"], sc["y"], sc["z_head"] - rf.length_mm), cq.Vector(0, 0, 1))
    head = cq.Solid.makeCylinder(rf.head_diameter_mm / 2, rf.head_height_mm, cq.Vector(sc["x"], sc["y"], sc["z_head"]), cq.Vector(0, 0, 1))
    fm = rs.material(rf.material)
    screws = GenPart(f"{fus_no}-ACC01-SCR", f"Hatch screw {rf.id} for {fus_no}-ACC01", "fastener", geom.largest_solid(shaft.fuse(head)), fm.id, "purchased", qty=n, standard=True,
                     features=[Feature("fastener", rf.rule_id, rf.version, {"fastener_id": rf.id, "length_mm": rf.length_mm, "count": n, "role": "root-pin access hatch retention",
                                                                            "engagement_mm": round(min(s["eng"] for s in ac["screws"]), 2)})],
                     mass_kg=rf.mass_g / 1000.0, mass_note=f"Mass from fastener rule {rf.rule_id}", material_rule_id=fm.rule_id)
    return [cover, screws]


def _access_findings(ac: dict, qa, qj2, qpin, fus_no: str, wing_no: str, host: GenPart) -> list[Finding]:
    ox0, ox1, oy0, oy1 = ac["opening"]
    rf = ac["fastener"]
    n = len(ac["screws"])
    loc = [round((ox0 + ox1) / 2, 1), round((oy0 + oy1) / 2, 1), round(ac["o_min"], 1)]
    eng = min(s["eng"] for s in ac["screws"])
    ok = eng >= ac["eng_min"] - 1e-9
    ed = ac["ed"]
    return [
        Finding("joint.quick_release_access", "PASS",
                f"The root pin {wing_no}-QR00 ({qpin.id}, {qj2.rule_id}) is reached from above through a {ox1 - ox0:.0f} x {oy1 - oy0:.0f} mm access opening in the fuselage top skin of {host.part_no} "
                f"({qa.rule_id}: pin head {2 * ac['head_r']:g} mm + 2 x {ac['hand']:g} mm hand clearance); the head lies fully under it with {ac['free_above_head_mm']:.0f} mm free height above it. "
                f"The opening is clear of the fuselage frames, the segment joints, the wing seat pad and the sleeve boss. It is closed flush by the printed cover {fus_no}-ACC01.",
                qa.rule_id, qa.version, f"{fus_no}-ACC01", loc),
        Finding("joint.access_hatch_retention", "PASS" if ok else "FAIL",
                f"{fus_no}-ACC01 sits in a {ac['depth']:g} mm recess on a printed frame ({ac['frame_t']:.1f} mm deep under the skin) and is held by {n} x {rf.id} ({rf.rule_id}); "
                f"screw centres {ac['edge_mm']:.1f} mm from the opening and recess edges = {ac['efac']:g} x {rf.thread_diameter_mm:g} mm edge distance (rule {ed.rule_id if ed else 'default'})"
                + (f", {ac['spacing_mm']:.1f} mm apart" if ac["spacing_mm"] else "") +
                f"; thread engagement in the frame at least {eng:.1f} mm (minimum {ac['eng_min']:.1f} mm{', ' + ac['eng_rule'].rule_id if ac['eng_rule'] else ''}). "
                f"Fit clearance {ac['fit']:g} mm all round. Opening the hatch needs a {rf.tool or 'screwdriver'}; screw torque is not specified by the rules.",
                qa.rule_id, qa.version, f"{fus_no}-ACC01", loc, "" if ok else "Choose a longer fastener in the access_hatch rule."),
    ]
