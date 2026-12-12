"""Composite generator for lifting surfaces (one panel).

Parts (all rule-driven, traceable):  upper/lower skins (glass, split at the mould parting line = chord line),
rear spar shear web + two caps (carbon, `cap_and_web` rule), ribs (carbon, fore/aft pieces either side of the web, with
lightening holes and the spar-tube hole), the carbon spar tube (purchased). Output also carries the PLY SCHEDULE
(plies = thickness / ply thickness, angles cycled from the process rule, 0 deg = along the span) and the MOULD SPLIT
LINES. Frame: X aft, Y span (root at min Y), Z up, mm.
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
from .model import Feature, GenJoint, GenPart, GenerationError
from .print_wing import _lightening_holes, _spar_axis, STATION_STEP_MM

MIN_PIECE_AREA_MM2 = 5.0


def pick_composite_rules(rs: RuleSet):
    s = rs.structure

    def first(items, pred, what):
        for x in items:
            if pred(x):
                return x
        raise GenerationError("RULE_MISSING", f"The rule set {rs.ruleset_id} has no {what} for the composite method.", "Ask an Admin to add it (config/rules/structure.yaml).")
    rib = first(s.rib_rules, lambda r: "composite" in r.applies_to_methods and r.process == "composite", "composite rib rule")
    skin = first(s.skin_rules, lambda r: "composite" in r.applies_to_methods and r.process == "composite", "composite skin rule")
    tube = first(s.spar_rules, lambda r: "composite" in r.applies_to_methods and r.spar_type == "tube", "spar tube rule")
    web = first(s.spar_rules, lambda r: "composite" in r.applies_to_methods and r.spar_type == "cap_and_web", "cap-and-web spar rule")
    lh = first(s.lightening_hole_rules, lambda r: r.process == "composite", "composite lightening-hole rule")
    sleeve = next((j for j in rs.joints.joint_types if j.joint_type == "spar_tube_sleeve"), None)
    clear = sleeve.typed_parameters().sleeve_clearance_mm if sleeve else 0.1
    return SimpleNamespace(proc=rs.process("composite"), rib=rib, skin=skin, tube=tube, web=web, lh=lh, hole_clearance=clear,
                           clearance_rule=sleeve, skin_mat=rs.material(skin.material), rib_mat=rs.material(rib.material),
                           web_mat=rs.material(web.material), tube_mat=rs.material(tube.material))


def _largest(g, what: str) -> Polygon:
    if isinstance(g, MultiPolygon):
        g = max(g.geoms, key=lambda p: p.area)
    if g.is_empty or g.area < MIN_PIECE_AREA_MM2:
        raise GenerationError("SECTION_TOO_THIN", f"The {what} has no material at this station.", "Check skin thickness and spar location against the section.")
    return g


def _halfplane(le, te, up: bool, overlap: float = 0.0) -> Polygon:
    e = np.array(te) - np.array(le)
    e /= np.linalg.norm(e)
    n = np.array([-e[1], e[0]]) * (1 if up else -1)
    n = n if (n[1] > 0) == up else -n
    a, b = np.array(le) - 1e3 * e - overlap * n, np.array(te) + 1e3 * e - overlap * n      # overlap > 0 reaches past the line
    return Polygon([a, b, b + (1e3 + overlap) * n, a + (1e3 + overlap) * n])


def skin_halves(ys, outer, inner, split):
    """Upper and lower skin solids: (outer half loft) - (inner half loft). Lofting two simple filled regions and subtracting is
    robust for very thin skins; resampling a thin band into one ring can fold over itself at the nose."""
    from . import geom as _g
    sols = []
    for up in (True, False):
        o_st, i_st = [], []
        for y, sp in zip(ys, split):
            hp = _halfplane(sp["le_xz_mm"], sp["te_xz_mm"], up)
            hp_in = _halfplane(sp["le_xz_mm"], sp["te_xz_mm"], up, overlap=1.0)       # cutter reaches 1 mm past the parting plane: no coplanar faces
            o_st.append((y, _largest(outer[y].intersection(hp), "outer skin half")))
            i_st.append((y, _largest(inner[y].intersection(hp_in), "inner skin half")))
        shell = _g.largest_solid(_g.loft_polygons(o_st, 120).cut(_g.loft_polygons(i_st, 120)))
        if not shell.isValid() or shell.Volume() <= 0:
            raise GenerationError("SKIN_FAILED", "A skin shell could not be built.", "Check skin thickness and the section.")
        sols.append(shell)
    return sols[0], sols[1]


def _quads(stations: list[tuple[float, list[tuple[float, float]]]]) -> cq.Solid:
    wires = [cq.Wire.makePolygon([cq.Vector(x, y, z) for x, z in pts], close=True) for y, pts in stations]
    s = cq.Solid.makeLoft(wires, True)
    if not s.isValid() or s.Volume() <= 0:
        raise GenerationError("LOFT_FAILED", "A spar element could not be built.", "Check the rear-spar location and cap size.")
    return s


def laminate(thickness_mm: float, ply_t: float, angles: list[float], uni: bool = False) -> dict:
    n = max(1, round(thickness_mm / ply_t))
    seq = [0.0] * n if uni else [angles[i % len(angles)] for i in range(n)]
    return {"plies": n, "angles_deg": seq, "ply_thickness_mm": ply_t, "laminate_thickness_mm": round(n * ply_t, 4),
            "exact": abs(n * ply_t - thickness_mm) < 1e-6}


def generate_composite_lifting_surface(solid, mesh: trimesh.Trimesh, rs: RuleSet, base_no: str):
    R = pick_composite_rules(rs)
    proc, skin_t = R.proc, R.skin.skin_thickness_mm
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    span = y1 - y0
    rib_t, cap_w, cap_t, web_t = R.rib.rib_thickness_mm, R.web.cap_width_mm, R.web.cap_thickness_mm, R.web.web_thickness_mm
    n_st = max(2, int(math.ceil(span / STATION_STEP_MM)) + 1)
    ys = [float(y) for y in np.linspace(y0, y1, n_st)]

    outer = {y: geom.slice_polygon(mesh, y) for y in ys}
    inner = {y: geom.inset(outer[y], skin_t, "skin", y) for y in ys}

    # --- spar tube axis and fit
    axis = _spar_axis(mesh, y0, y1, R.tube.location_pct_chord)
    hole_r = R.tube.outer_diameter_mm / 2 + R.hole_clearance
    for y in np.linspace(y0, y1, max(2, int(math.ceil(span / 25.0)) + 1)):
        inn = geom.inset(geom.slice_polygon(mesh, float(y)), skin_t, "skin", float(y))
        x, _, z = axis.at(float(y))
        if not inn.contains(geom.circle(x, z, hole_r)):
            zr = geom.z_range_at_x(inn, x)
            raise GenerationError("SPAR_DOES_NOT_FIT", f"The {R.tube.outer_diameter_mm:g} mm spar tube ({R.tube.rule_id}) does not fit inside the skin at y={y:.0f} mm "
                                  f"(interior height {(zr[1] - zr[0]) if zr else 0:.1f} mm, needs {2 * hole_r:.1f} mm).", "Use a smaller tube, a thinner skin, or a thicker section.")

    # --- mould split line (chord line) per station and the skin bands
    split = []
    for y in ys:
        pts = np.array(outer[y].exterior.coords)
        le = pts[pts[:, 0].argmin()]
        te = pts[pts[:, 0] >= pts[:, 0].max() - 0.5].mean(axis=0)
        split.append({"y_mm": round(y, 2), "le_xz_mm": [round(float(v), 3) for v in le], "te_xz_mm": [round(float(v), 3) for v in te]})
    skin_u, skin_l = skin_halves(ys, outer, inner, split)

    # --- rear spar: web + caps (explicit quads so the parts are exact)
    pct = R.web.location_pct_chord / 100.0

    def spar_at(y: float):
        out_p = geom.slice_polygon(mesh, y)
        inn_p = geom.inset(out_p, skin_t, "skin", y)
        x0, _, x1, _ = out_p.bounds
        xc = x0 + pct * (x1 - x0)
        xl, xr = xc - cap_w / 2, xc + cap_w / 2
        samples = [geom.z_range_at_x(inn_p, xx) for xx in (xl, xc, xr)]
        if any(s_ is None for s_ in samples):
            raise GenerationError("SPAR_OUTSIDE_SECTION", f"The rear spar caps ({cap_w:g} mm wide at {R.web.location_pct_chord:g}% chord) leave the section at y={y:.0f} mm.", "Move the spar or reduce the cap width.")
        zt, zb = min(s_[1] for s_ in samples), max(s_[0] for s_ in samples)
        if zt - zb < 2 * cap_t + 1.0:
            raise GenerationError("SPAR_TOO_THIN", f"Interior height {zt - zb:.1f} mm at the rear spar (y={y:.0f}) is too small for two {cap_t:g} mm caps and a web.", "Move the spar or thin the caps.")
        return xc, xl, xr, zb, zt

    web_st, cu_st, cl_st = [], [], []
    st_vals = []
    for y in ys:
        xc, xl, xr, zb, zt = spar_at(y)
        st_vals.append((xc, zb, zt))
        cu_st.append((y, [(xl, zt - cap_t), (xr, zt - cap_t), (xr, zt), (xl, zt)]))
        cl_st.append((y, [(xl, zb), (xr, zb), (xr, zb + cap_t), (xl, zb + cap_t)]))
        web_st.append((y, [(xc - web_t / 2, zb + cap_t), (xc + web_t / 2, zb + cap_t), (xc + web_t / 2, zt - cap_t), (xc - web_t / 2, zt - cap_t)]))
    cap_u, cap_l, web = _quads(cu_st), _quads(cl_st), _quads(web_st)

    # --- ribs: closeouts at both ends + grid stations, split fore/aft by the web
    grid = R.rib.rib_spacing_mm
    rib_ys = [y0 + rib_t / 2]
    j = 1
    while y0 + j * grid < y1 - 2 * rib_t:
        if y0 + j * grid > y0 + 2 * rib_t:
            rib_ys.append(y0 + j * grid)
        j += 1
    rib_ys.append(y1 - rib_t / 2)
    lh_ns = SimpleNamespace(lh=R.lh)
    parts: list[GenPart] = []
    notes = [f"Composite panel (one side). Skins {R.skin_mat.id}, ribs/spar {R.rib_mat.id}; mould split at the chord line (upper/lower halves).",
             f"Ply angles cycle {proc.ply_angles_deg} deg per rule {proc.rule_id}; 0 deg is along the span."]

    def add(no, name, kind, shape, mat, rule, feats, **kw):
        parts.append(GenPart(no, name, kind, shape, mat.id, "composite", features=feats, material_rule_id=mat.rule_id, **kw))

    add(f"{base_no}-SKU", "Upper skin", "skin", skin_u, R.skin_mat, R.skin, [Feature("skin", R.skin.rule_id, R.skin.version, {"thickness_mm": skin_t, "side": "upper"}),
        Feature("mould_split", proc.rule_id, proc.version, {"pull": "+Z", "draft_deg": proc.mould_draft_deg})])
    add(f"{base_no}-SKL", "Lower skin", "skin", skin_l, R.skin_mat, R.skin, [Feature("skin", R.skin.rule_id, R.skin.version, {"thickness_mm": skin_t, "side": "lower"}),
        Feature("mould_split", proc.rule_id, proc.version, {"pull": "-Z", "draft_deg": proc.mould_draft_deg})])
    for no, name, shp in ((f"{base_no}-CPU", "Rear spar cap (upper)", cap_u), (f"{base_no}-CPL", "Rear spar cap (lower)", cap_l)):
        add(no, name, "spar_cap", shp, R.web_mat, R.web, [Feature("spar_cap", R.web.rule_id, R.web.version, {"width_mm": cap_w, "thickness_mm": cap_t, "location_pct_chord": R.web.location_pct_chord})])
    add(f"{base_no}-WEB", "Rear spar shear web", "spar_web", web, R.web_mat, R.web, [Feature("shear_web", R.web.rule_id, R.web.version, {"thickness_mm": web_t})])

    rn = 0
    for y in rib_ys:
        rn += 1
        yy = min(max(y, ys[0]), ys[-1])
        base = geom.slice_polygon(mesh, y)
        inn = geom.inset(base, skin_t, "skin", y)
        # the caps/web are lofted linearly between stations: cut the notch from the spar AS BUILT at this y
        xc, zb, zt = (float(np.interp(y, ys, [v[i] for v in st_vals])) for i in range(3))
        cut = (geom.rect(xc, 0.0, web_t, 1e4)
               .union(geom.rect(xc, zt - cap_t + 5.0, cap_w, 10.0))              # cap and everything above it up to the skin (no slivers)
               .union(geom.rect(xc, zb + cap_t - 5.0, cap_w, 10.0)))
        pieces = [p for p in (inn.difference(cut).geoms if isinstance(inn.difference(cut), MultiPolygon) else [inn.difference(cut)]) if p.area >= MIN_PIECE_AREA_MM2]
        pieces.sort(key=lambda p: p.bounds[0])
        for side, piece in zip(("F", "A"), pieces):
            sol = geom.prism(piece, y - rib_t / 2, y + rib_t / 2)
            feats = [Feature("rib", R.rib.rib_spacing_mm and R.rib.rule_id, R.rib.version, {"thickness_mm": rib_t, "side": side}, [0, round(y, 2), 0])]
            cutters = []
            ax = axis.at(y)
            if side == "F" and piece.contains(geom.circle(float(ax[0]), float(ax[2]), hole_r)):
                cutters.append(geom.cylinder_y(float(ax[0]), float(ax[2]), y - rib_t / 2 - 0.2, y + rib_t / 2 + 0.2, hole_r))
                feats.append(Feature("spar_hole", R.tube.rule_id, R.tube.version, {"hole_diameter_mm": round(2 * hole_r, 2)}, [round(float(ax[0]), 2), round(y, 2), round(float(ax[2]), 2)]))
            keep = geom.circle(float(ax[0]), float(ax[2]), hole_r) if side == "F" else Polygon()
            for (cx, cz, d) in _lightening_holes(piece, keep, lh_ns):
                cutters.append(geom.cylinder_y(cx, cz, y - rib_t / 2 - 0.2, y + rib_t / 2 + 0.2, d / 2))
                feats.append(Feature("lightening_hole", R.lh.rule_id, R.lh.version, {"diameter_mm": round(d, 2)}, [round(cx, 2), round(y, 2), round(cz, 2)]))
            if cutters:
                sol = geom.largest_solid(sol.cut(*cutters))
            add(f"{base_no}-R{rn:02d}{side}", f"Rib {rn} ({'fore' if side == 'F' else 'aft'})", "rib", sol, R.rib_mat, R.rib, feats)

    # --- purchased spar tube
    L = axis.length
    d = axis.d / L
    tube = cq.Solid.makeCylinder(R.tube.outer_diameter_mm / 2, L, cq.Vector(*map(float, axis.p0)), cq.Vector(*map(float, d))).cut(
        cq.Solid.makeCylinder(R.tube.outer_diameter_mm / 2 - R.tube.wall_thickness_mm, L, cq.Vector(*map(float, axis.p0)), cq.Vector(*map(float, d))))
    parts.append(GenPart(f"{base_no}-SPAR", f"Spar tube {R.tube.outer_diameter_mm:g} x {R.tube.wall_thickness_mm:g} x {L:.0f} mm", "spar_tube", tube, R.tube_mat.id, "purchased", standard=True,
                         features=[Feature("spar_tube", R.tube.rule_id, R.tube.version, {"length_mm": round(L, 2)})], material_rule_id=R.tube_mat.rule_id))

    # --- explicit joint list (generate/model.py GenJoint): what this generator bonds to what
    by = {p.part_no: p for p in parts}
    sku, skl, spar_no = f"{base_no}-SKU", f"{base_no}-SKL", f"{base_no}-SPAR"
    by[skl].joints.append(GenJoint("skin_closeout_bond", sku, skl, R.skin.rule_id, R.skin.version, method="bond"))
    for cap, skin in ((f"{base_no}-CPU", sku), (f"{base_no}-CPL", skl)):
        by[cap].joints.append(GenJoint("spar_cap_to_skin", skin, cap, R.web.rule_id, R.web.version, method="bond"))
        by[f"{base_no}-WEB"].joints.append(GenJoint("shear_web_to_cap", cap, f"{base_no}-WEB", R.web.rule_id, R.web.version, method="bond"))
    for p in parts:
        if p.kind == "rib":
            p.joints += [GenJoint("rib_to_skin", skin, p.part_no, R.rib.rule_id, R.rib.version, method="bond") for skin in (sku, skl)]
            if any(f.kind == "spar_hole" for f in p.features):
                p.joints.append(GenJoint("spar_in_part", p.part_no, spar_no, R.tube.rule_id, R.tube.version, params={"through": "rib spar hole"}))

    # --- ply schedule per laminated part
    layup = []
    for p in parts:
        if p.process != "composite":
            continue
        if p.kind == "skin":
            t, mat, uni = skin_t, R.skin_mat, False
        elif p.kind == "spar_cap":
            t, mat, uni = cap_t, R.web_mat, True
        elif p.kind == "spar_web":
            t, mat, uni = web_t, R.web_mat, False
        else:
            t, mat, uni = rib_t, R.rib_mat, False
        lam = laminate(t, proc.ply_thickness_mm, list(proc.ply_angles_deg), uni)
        layup.append({"part_no": p.part_no, "name": p.name, "material": mat.id, "material_rule_id": mat.rule_id, "process_rule_id": proc.rule_id,
                      "target_thickness_mm": t, "area_mm2_per_ply": round(p.shape.Volume() / t, 1), **lam})
        p.features.append(Feature("layup", proc.rule_id, proc.version, {"plies": lam["plies"], "angles_deg": lam["angles_deg"]}))
    info = {"rules": R, "layup": layup, "mould_split": split, "axis": [axis.p0.tolist(), axis.p1.tolist()], "ys": ys, "rib_ys": rib_ys,
            "web_pct": R.web.location_pct_chord}
    return parts, notes, info
