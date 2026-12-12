"""Foam + plastic/wood generator for lifting surfaces (one panel).

  * thin glass SKINS (upper/lower, split at the chord line) over a FOAM CORE
  * core is clipped where it gets thinner than `min_core_thickness_mm` (trailing edge is skin only)
  * laser-cut PLYWOOD RIBS (closeouts at root/tip + the rib grid) with lightening holes and the spar hole
  * the core is SEGMENTED between rib faces; every piece is one hot-wire cut: synchronised root/tip paths with
    KERF COMPENSATION (wire centre line offset outward by kerf/2) and the wire margin around the block
  * rib FLAT PATTERNS for laser cutting (outline offset out by kerf/2, holes in by kerf/2)
  * carbon spar tube (purchased) through ribs and foam
Printed fittings, hinges and metal brackets are generated from component/control-surface definitions (Phase 3), not from the wing alone.
Frame: X aft, Y span (root at min Y), Z up, mm. Everything traces to a rule_id.
"""
from __future__ import annotations

import math
from types import SimpleNamespace

import cadquery as cq
import numpy as np
import trimesh
from shapely.geometry import MultiPolygon, Polygon

from dronecad.rules.ruleset import RuleSet

from . import geom
from .composite_wing import _largest, laminate, skin_halves
from .model import Feature, GenJoint, GenPart, GenerationError
from .print_wing import _lightening_holes, _spar_axis, STATION_STEP_MM

PATH_POINTS = 240
LEAD_IN_POINTS = 2


def pick_foam_rules(rs: RuleSet):
    s = rs.structure

    def first(items, pred, what):
        for x in items:
            if pred(x):
                return x
        raise GenerationError("RULE_MISSING", f"The rule set {rs.ruleset_id} has no {what} for the foam+plastic method.", "Ask an Admin to add it (config/rules/structure.yaml).")
    core = first(s.foam_core_rules, lambda r: True, "foam core rule")
    skin = first(s.skin_rules, lambda r: "foam_plastic" in r.applies_to_methods and r.process == "composite", "foam-wing skin rule")
    rib = first(s.rib_rules, lambda r: "foam_plastic" in r.applies_to_methods and r.process == "sheet", "sheet rib rule")
    tube = first(s.spar_rules, lambda r: "foam_plastic" in r.applies_to_methods and r.spar_type == "tube", "spar tube rule")
    lh = first(s.lightening_hole_rules, lambda r: r.process == "sheet", "sheet lightening-hole rule")
    sleeve = next((j for j in rs.joints.joint_types if j.joint_type == "spar_tube_sleeve"), None)
    return SimpleNamespace(core=core, skin=skin, rib=rib, tube=tube, lh=lh, foam=rs.process("foam"), sheet=rs.process("sheet"), comp=rs.process("composite"),
                           hole_clearance=sleeve.typed_parameters().sleeve_clearance_mm if sleeve else 0.1,
                           core_mat=rs.material(core.material), skin_mat=rs.material(skin.material), rib_mat=rs.material(rib.material), tube_mat=rs.material(tube.material))


def _core_polygon(inner: Polygon, min_core: float, y: float) -> tuple[Polygon, float]:
    """Inner (skin-offset) section clipped at the aftmost x where the interior is still >= min_core thick."""
    x0, _, x1, _ = inner.bounds
    x_cut = None
    for x in np.arange(x1, x0, -0.25):
        zr = geom.z_range_at_x(inner, float(x))
        if zr and zr[1] - zr[0] >= min_core:
            x_cut = float(x)
            break
    if x_cut is None:
        raise GenerationError("CORE_TOO_THIN", f"The section at y={y:.0f} mm is thinner than the minimum core thickness {min_core:g} mm everywhere.", "Use a thicker airfoil or reduce min_core_thickness_mm.")
    clip = Polygon([(x0 - 1, -1e4), (x_cut, -1e4), (x_cut, 1e4), (x0 - 1, 1e4)])
    return _largest(inner.intersection(clip), "foam core"), x_cut


def hotwire_path(pa: Polygon, pb: Polygon, kerf: float, margin: float) -> dict:
    """Synchronised wire paths for the two planes. The wire centre line runs OUTSIDE the part by kerf/2 (the wire burns
    away kerf/2 each side), starting/ending at the block edge `margin` mm ahead of the leading edge."""
    A = geom.ring_points(pa.buffer(kerf / 2, join_style=1), PATH_POINTS)
    B = geom.ring_points(pb.buffer(kerf / 2, join_style=1), PATH_POINTS)
    le_a, le_b = A[0], B[0]
    lead_a = [(le_a[0] - margin, le_a[1]), tuple(le_a)]
    lead_b = [(le_b[0] - margin, le_b[1]), tuple(le_b)]
    rows = [(*lead_a[0], *lead_b[0])] + [(*lead_a[1], *lead_b[1])] + [(*a, *b) for a, b in zip(A[1:], B[1:])] + [(*lead_a[1], *lead_b[1]), (*lead_a[0], *lead_b[0])]
    return {"rows": [[round(float(v), 4) for v in r] for r in rows], "kerf_mm": kerf, "margin_mm": margin,
            "block_a_mm": [round(float(pa.bounds[2] - pa.bounds[0] + 2 * margin), 2), round(float(pa.bounds[3] - pa.bounds[1] + 2 * margin), 2)],
            "block_b_mm": [round(float(pb.bounds[2] - pb.bounds[0] + 2 * margin), 2), round(float(pb.bounds[3] - pb.bounds[1] + 2 * margin), 2)]}


def generate_foam_lifting_surface(solid, mesh: trimesh.Trimesh, rs: RuleSet, base_no: str):
    R = pick_foam_rules(rs)
    skin_t, rib_t = R.skin.skin_thickness_mm, R.rib.rib_thickness_mm
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    span = y1 - y0
    n_st = max(2, int(math.ceil(span / STATION_STEP_MM)) + 1)
    ys = [float(y) for y in np.linspace(y0, y1, n_st)]
    outer = {y: geom.slice_polygon(mesh, y) for y in ys}
    inner = {y: geom.inset(outer[y], skin_t, "skin", y) for y in ys}
    core_at = {y: _core_polygon(inner[y], R.core.min_core_thickness_mm, y) for y in ys}

    axis = _spar_axis(mesh, y0, y1, R.tube.location_pct_chord)
    hole_r = R.tube.outer_diameter_mm / 2 + R.hole_clearance
    for y in np.linspace(y0, y1, max(2, int(math.ceil(span / 25.0)) + 1)):
        yy = float(y)
        poly = _core_polygon(geom.inset(geom.slice_polygon(mesh, yy), skin_t, "skin", yy), R.core.min_core_thickness_mm, yy)[0]
        x, _, z = axis.at(yy)
        if not poly.contains(geom.circle(x, z, hole_r)):
            raise GenerationError("SPAR_DOES_NOT_FIT", f"The {R.tube.outer_diameter_mm:g} mm spar tube ({R.tube.rule_id}) does not fit inside the foam core at y={yy:.0f} mm.", "Use a smaller tube, a thinner skin, or a thicker section.")

    parts: list[GenPart] = []
    notes = [f"Foam+plastic panel (one side): {R.core_mat.id} core, {R.skin_mat.id} skins ({skin_t:g} mm), {R.rib_mat.id} ribs ({rib_t:g} mm). Core clipped at {R.core.min_core_thickness_mm:g} mm interior thickness; the trailing edge is skin only.",
             f"Hot-wire: kerf {R.foam.kerf_mm:g} mm ({R.foam.rule_id}), wire margin {R.core.wire_margin_mm:g} mm ({R.core.rule_id}). Laser: kerf {R.sheet.kerf_mm:g} mm ({R.sheet.rule_id}).",
             "Printed fittings, hinges and metal brackets come with component/control-surface integration (Phase 3)."]

    # --- skins: bands outer - inner split at the chord line (same technique as the composite generator)
    split = []
    for y in ys:
        pts = np.array(outer[y].exterior.coords)
        le = pts[pts[:, 0].argmin()]
        te = pts[pts[:, 0] >= pts[:, 0].max() - 0.5].mean(axis=0)
        split.append({"y_mm": round(y, 2), "le_xz_mm": [round(float(v), 3) for v in le], "te_xz_mm": [round(float(v), 3) for v in te]})
    skin_u, skin_l = skin_halves(ys, outer, inner, split)
    for no, name, shp, side in ((f"{base_no}-SKU", "Upper skin", skin_u, "upper"), (f"{base_no}-SKL", "Lower skin", skin_l, "lower")):
        parts.append(GenPart(no, name, "skin", shp, R.skin_mat.id, "composite", material_rule_id=R.skin_mat.rule_id,
                             features=[Feature("skin", R.skin.rule_id, R.skin.version, {"thickness_mm": skin_t, "side": side})]))

    # --- ribs (laser-cut plywood): closeouts at both ends + grid
    grid = R.rib.rib_spacing_mm
    rib_ys = [y0 + rib_t / 2]
    j = 1
    while y0 + j * grid < y1 - 2 * rib_t:
        rib_ys.append(y0 + j * grid)
        j += 1
    rib_ys.append(y1 - rib_t / 2)
    flat, cut_files = [], []
    lh_ns = SimpleNamespace(lh=R.lh)
    for i, y in enumerate(rib_ys, 1):
        base = geom.slice_polygon(mesh, y)
        poly, x_cut = _core_polygon(geom.inset(base, skin_t, "skin", y), R.core.min_core_thickness_mm, y)
        sol = geom.prism(poly, y - rib_t / 2, y + rib_t / 2)
        ax = axis.at(y)
        holes = [(float(ax[0]), float(ax[2]), hole_r)]
        feats = [Feature("rib", R.rib.rule_id, R.rib.version, {"thickness_mm": rib_t}, [0, round(y, 2), 0]),
                 Feature("spar_hole", R.tube.rule_id, R.tube.version, {"hole_diameter_mm": round(2 * hole_r, 2)}, [round(holes[0][0], 2), round(y, 2), round(holes[0][1], 2)])]
        cutters = [geom.cylinder_y(holes[0][0], holes[0][1], y - rib_t / 2 - 0.2, y + rib_t / 2 + 0.2, hole_r)]
        for (cx, cz, d) in _lightening_holes(poly, geom.circle(holes[0][0], holes[0][1], hole_r), lh_ns):
            holes.append((cx, cz, d / 2))
            cutters.append(geom.cylinder_y(cx, cz, y - rib_t / 2 - 0.2, y + rib_t / 2 + 0.2, d / 2))
            feats.append(Feature("lightening_hole", R.lh.rule_id, R.lh.version, {"diameter_mm": round(d, 2)}, [round(cx, 2), round(y, 2), round(cz, 2)]))
        sol = geom.largest_solid(sol.cut(*cutters))
        no = f"{base_no}-R{i:02d}"
        feats.append(Feature("laser_flat_pattern", R.sheet.rule_id, R.sheet.version, {"kerf_mm": R.sheet.kerf_mm}))
        parts.append(GenPart(no, f"Plywood rib {i}", "rib", sol, R.rib_mat.id, "sheet", features=feats, material_rule_id=R.rib_mat.rule_id))
        flat.append({"part_no": no, "outline": [[round(x, 4), round(z, 4)] for x, z in poly.simplify(0.02).exterior.coords], "holes": [[round(a, 4), round(b, 4), round(c, 4)] for a, b, c in holes],
                     "thickness_mm": rib_t, "kerf_mm": R.sheet.kerf_mm, "min_feature_mm": R.sheet.min_feature_size_mm})

    # --- foam core pieces between rib faces; one hot-wire cut each
    seg = []
    for a, b in zip(rib_ys, rib_ys[1:]):
        ya, yb = a + rib_t / 2, b - rib_t / 2
        if yb - ya < 1.0:
            continue
        seg.append((ya, yb))
    hot = []
    for k, (ya, yb) in enumerate(seg, 1):
        mids = [y for y in ys if ya + 1.0 < y < yb - 1.0]
        stations = [ya] + mids + [yb]
        polys = []
        for y in stations:
            ypos = min(max(y, y0 + 0.05), y1 - 0.05)
            polys.append((y, _core_polygon(geom.inset(geom.slice_polygon(mesh, ypos), skin_t, "skin", ypos), R.core.min_core_thickness_mm, ypos)[0]))
        piece = geom.loft_polygons(polys, 160)
        a_ = axis.at(ya - 1.0); b_ = axis.at(yb + 1.0)
        dv = b_ - a_
        chan = cq.Solid.makeCylinder(hole_r, float(np.linalg.norm(dv)), cq.Vector(*map(float, a_)), cq.Vector(*map(float, dv / np.linalg.norm(dv))))
        piece = geom.largest_solid(piece.cut(chan))
        no = f"{base_no}-F{k:02d}"
        wire_span = yb - ya
        path = hotwire_path(polys[0][1], polys[-1][1], R.foam.kerf_mm, R.core.wire_margin_mm)
        path.update({"part_no": no, "plane_a_y_mm": round(ya, 3), "plane_b_y_mm": round(yb, 3), "wire_span_mm": round(wire_span, 3), "max_segment_length_mm": R.core.max_segment_length_mm})
        hot.append(path)
        parts.append(GenPart(no, f"Foam core piece {k}", "foam_core", piece, R.core_mat.id, "foam", material_rule_id=R.core_mat.rule_id,
                             features=[Feature("foam_core", R.core.rule_id, R.core.version, {"y_from_mm": round(ya, 2), "y_to_mm": round(yb, 2), "min_core_mm": R.core.min_core_thickness_mm}),
                                       Feature("hot_wire_cut", R.foam.rule_id, R.foam.version, {"kerf_mm": R.foam.kerf_mm, "wire_margin_mm": R.core.wire_margin_mm}),
                                       Feature("spar_channel", R.tube.rule_id, R.tube.version, {"diameter_mm": round(2 * hole_r, 2)})]))

    # --- purchased spar tube
    L = axis.length
    d = axis.d / L
    tube = cq.Solid.makeCylinder(R.tube.outer_diameter_mm / 2, L, cq.Vector(*map(float, axis.p0)), cq.Vector(*map(float, d))).cut(
        cq.Solid.makeCylinder(R.tube.outer_diameter_mm / 2 - R.tube.wall_thickness_mm, L, cq.Vector(*map(float, axis.p0)), cq.Vector(*map(float, d))))
    parts.append(GenPart(f"{base_no}-SPAR", f"Spar tube {R.tube.outer_diameter_mm:g} x {R.tube.wall_thickness_mm:g} x {L:.0f} mm", "spar_tube", tube, R.tube_mat.id, "purchased", standard=True,
                         features=[Feature("spar_tube", R.tube.rule_id, R.tube.version, {"length_mm": round(L, 2)})], material_rule_id=R.tube_mat.rule_id))

    # --- explicit joint list (generate/model.py GenJoint): skins, ribs and foam cores bonded; the tube through rib holes and core channels
    sku, skl, spar_no = f"{base_no}-SKU", f"{base_no}-SKL", f"{base_no}-SPAR"
    parts[1].joints.append(GenJoint("skin_closeout_bond", sku, skl, R.skin.rule_id, R.skin.version, method="bond"))
    ribs = sorted((p for p in parts if p.kind == "rib"), key=lambda q: q.part_no)
    for p in parts:
        if p.kind in ("rib", "foam_core"):
            p.joints += [GenJoint("rib_to_skin" if p.kind == "rib" else "core_to_skin", skin, p.part_no, R.skin.rule_id, R.skin.version, method="bond") for skin in (sku, skl)]
            p.joints.append(GenJoint("spar_in_part", p.part_no, spar_no, R.tube.rule_id, R.tube.version,
                                     params={"through": "rib spar hole" if p.kind == "rib" else "foam core spar channel"}))
    for p in (q for q in parts if q.kind == "foam_core"):    # each core sits between the two ribs whose faces bound it
        fc = next(f.params for f in p.features if f.kind == "foam_core")
        for i, ry in enumerate(rib_ys):
            if min(abs(ry + rib_t / 2 - fc["y_from_mm"]), abs(ry - rib_t / 2 - fc["y_to_mm"])) < 0.05 and i < len(ribs):
                p.joints.append(GenJoint("core_to_rib", ribs[i].part_no, p.part_no, R.core.rule_id, R.core.version, method="bond"))

    layup = []
    for p in parts:
        if p.kind == "skin":
            lam = laminate(skin_t, R.comp.ply_thickness_mm, list(R.comp.ply_angles_deg))
            layup.append({"part_no": p.part_no, "name": p.name, "material": R.skin_mat.id, "material_rule_id": R.skin_mat.rule_id, "process_rule_id": R.comp.rule_id,
                          "target_thickness_mm": skin_t, "area_mm2_per_ply": round(p.shape.Volume() / skin_t, 1), **lam})
            p.features.append(Feature("layup", R.comp.rule_id, R.comp.version, {"plies": lam["plies"], "angles_deg": lam["angles_deg"]}))
    info = {"rules": R, "layup": layup, "mould_split": split, "hotwire": hot, "flat_patterns": flat, "axis": [axis.p0.tolist(), axis.p1.tolist()],
            "rib_ys": rib_ys, "x_cut": {round(y, 1): round(core_at[y][1], 2) for y in ys}}
    return parts, notes, info
