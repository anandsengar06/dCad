"""Control surfaces (ailerons, flaps, elevators) on COMPOSITE and FOAM+PLASTIC lifting-surface designs.

Same input as the printed version (`control_surface.CSSpec.parse`: name + plan polygon, or span fractions + hinge chord
fraction) and the same rules: pin hinge JNT-HNG-001, clearance/deflection check AWC-CSC-001, control horn JNT-HRN-001.

How the multi-part laminate/foam wing is split at the hinge line (one tool at a time, every boolean checked by volume):
  * WING side: skins are cut by the control-surface plan region and a cove of radius (nose radius + rule gap) around the
    hinge axis; ribs and foam core pieces are cut back further by the thickness of the closing fitting. The cut-out is
    sealed by a PRINTED WING HINGE FITTING (closing web along the cove + closing end walls at both span ends) that carries
    the solid hinge LUGS (count, width, pin and fit clearance from JNT-HNG-001). The wing skins lap over and are bonded to it.
  * CONTROL-SURFACE side: its own upper/lower skins (same laminate, added to the ply schedule), a PRINTED HINGE NOSE (round
    nose of the rule radius about the hinge axis, slotted for the lugs), the rib pieces / foam core pieces that lie aft of
    the nose (taken from the original ribs and core), and two closing END RIBS (rib rule material and thickness).
  * a purchased steel pin through lugs and nose; a printed control horn on the lower skin (JNT-HRN-001), and a pushrod
    when a servo is installed in the wing.
Bonded contacts follow the skins AS BUILT (lofts of resampled sections, which can differ from the B-rep by a few tenths of a mm):
the horn (generate/horn.py) is seated on the control-surface lower skin as built, and wing ribs cut short by the surface are trimmed to the wing skins.
Why printed fittings: a lugged pin hinge cannot be made from a 0.4-0.5 mm laminate or from foam; JNT-HNG-001 itself
describes "printed lugs on a straight pin", so the hinge hardware is printed (print process + printer material rules) and
bonded into the laminate/foam structure. The bond strength is not analysed (reported as WARN).
Foam method: the control-surface split of a hot-wire foam piece is a secondary cut after the hot-wire cut (feature note);
laser flat patterns follow the cut ribs, and new flat patterns are added for the control-surface ribs.
Before any CAD work the surface is checked against the wing outline, the hinge-line straightness, the spar (tube and, for
composite, the rear spar web/caps), the root/tip closeout ribs (wing root joint), installed components and their cable
channels, and other control surfaces. After building, it is swept through +/- max_deflection_deg against every wing part.
All span-end faces (gaps, closing walls, end ribs) are perpendicular to the HINGE AXIS, not to Y: with hinge-line sweep or
dihedral, faces on y-planes close the end gap as the surface deflects (the sweep catches it).
Limits: printed parts are modelled and weighed as solid (the nose is the heaviest item); the bond is not analysed; the pin sits
in a bore that is blind at the tip end of the hinge fitting and is retained by a printed snap cap (...-CSnn-CAP, JNT-HNG-001
cap_*) at the root end wall (as on printed wings; barb flex and cap strength are not analysed); the end-rib laser patterns are drawn in the rib's own plane (hinge frame coordinates).
"""
from __future__ import annotations

import cadquery as cq
import numpy as np
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.geometry import box as sbox

from . import geom
from .composite_wing import laminate
from .control_surface import CSSpec, _cyl, _dist_to_axis, _front_line, hinge_cap_check, hinge_cap_counterbore, hinge_cap_feature, hinge_cap_solid  # noqa: F401  (CSSpec re-exported for callers)
from .horn import build_control_horn
from .model import Feature, Finding, GenerationError, GenJoint, GenPart

HOST_KINDS = ("skin", "rib", "foam_core")
SPAR_KINDS = ("spar_tube", "spar_web", "spar_cap")
EPS_MM3 = 1e-3
SLIVER_MM3 = 1.0
MIN_RIB_AREA_MM2 = 5.0
VOL_NOISE = 2e-4            # relative volume noise of OCC volume integration on large lofted solids (garbage results are off by far more)


# ------------------------------------------------------------------ checked booleans (ONE tool at a time)
def _vol(shape) -> float:
    return shape.Volume() if shape is not None and shape.Solids() else 0.0


def _cut(shape, make_tool, what: str):
    """shape - tool, verified: removed volume == intersection volume. Retries once with the tool grown 0.02 mm
    (moves coincident faces). Returns (new_shape, removed_mm3); (shape, 0) when the tool does not touch it."""
    v0 = v1 = vi = 0.0
    for g in (0.0, 0.02):
        tool = make_tool(g)
        vi = _vol(shape.intersect(tool))
        if vi <= EPS_MM3:
            return shape, 0.0
        v0 = shape.Volume()
        new = shape.cut(tool)
        v1 = _vol(new)
        if (v1 == 0.0 or (new.isValid() and geom.bbox_inside(geom.exact_bbox(new), geom.exact_bbox(shape)))) and abs((v0 - v1) - vi) <= max(0.5, 0.02 * vi, VOL_NOISE * v0):
            return new, v0 - v1
    raise GenerationError("COS_BOOLEAN_FAILED", f"Cutting {what} failed (the CAD kernel returned an inconsistent result: volume {v0:.1f} -> {v1:.1f} mm3, expected -{vi:.1f} mm3).",
                          "Move or resize the control surface slightly and regenerate; report it if it persists.")


def _common(shape, make_tool, what: str):
    """shape & tool, verified: common + remainder == original. Returns the common shape or None when they do not overlap."""
    v0 = vi = vr = 0.0
    for g in (0.0, 0.02):
        tool = make_tool(g)
        ix = shape.intersect(tool)
        vi = _vol(ix)
        if vi <= EPS_MM3:
            return None
        v0 = shape.Volume()
        vr = _vol(shape.cut(tool))
        if ix.isValid() and abs(vi + vr - v0) <= max(0.5, 0.02 * vi, VOL_NOISE * v0):
            return ix
    raise GenerationError("COS_BOOLEAN_FAILED", f"Taking {what} failed (the CAD kernel returned an inconsistent result: {vi:.1f} + {vr:.1f} != {v0:.1f} mm3).",
                          "Move or resize the control surface slightly and regenerate; report it if it persists.")


def _pieces(shape, part_no: str, findings: list, rule_id: str, version: int):
    """Real solids of a cut result (numerical slivers dropped). None when nothing is left."""
    if shape is None:
        return None
    sols = [s for s in shape.Solids() if s.Volume() > SLIVER_MM3]
    if not sols:
        return None
    if len(sols) == 1:
        return sols[0]
    findings.append(Finding("control_surface.part_split", "WARN", f"{part_no} is split into {len(sols)} pieces by the control-surface cut; it is kept as one part number.",
                            rule_id, version, part_no, None, "Move the hinge line or the control surface span so the part stays continuous, or bond the pieces as one."))
    return cq.Compound.makeCompound(sols)


def _bb_hit(a, b, pad: float = 0.0) -> bool:
    return not (a.xmax < b.xmin - pad or b.xmax < a.xmin - pad or a.ymax < b.ymin - pad or b.ymax < a.ymin - pad or a.zmax < b.zmin - pad or b.zmax < a.zmin - pad)


def _printed_mass(part: GenPart, mat) -> None:
    v = part.shape.Volume()
    part.mass_kg = v * 1e-9 * mat.density_kg_m3 * (1 + mat.mass_allowance_pct / 100.0)
    part.mass_note = f"{v / 1000:.2f} cm3 x {mat.density_kg_m3:g} kg/m3 (+{mat.mass_allowance_pct:g}%, {mat.rule_id}); printed solid (100% infill assumed)"


# ------------------------------------------------------------------ laser flat patterns (foam ribs)
def _flat_outline(fp: dict, region: Polygon, keep: bool) -> dict | None:
    """Flat pattern of a cut plywood rib: outline & region (keep=True) or outline - region. Holes cut by the boundary merge into the outline."""
    outline = Polygon(fp["outline"])
    new = outline.intersection(region) if keep else outline.difference(region)
    if isinstance(new, MultiPolygon):
        new = max(new.geoms, key=lambda g: g.area)
    if new.is_empty or new.geom_type != "Polygon" or new.area < MIN_RIB_AREA_MM2:
        return None
    holes = []
    for (cx, cz, r) in fp["holes"]:
        c = geom.circle(cx, cz, r)
        if new.buffer(-0.05).contains(c):
            holes.append([cx, cz, r])
        elif c.intersects(new):
            new = new.difference(c)
            if isinstance(new, MultiPolygon):
                new = max(new.geoms, key=lambda g: g.area)
    return {**fp, "outline": [[round(x, 4), round(z, 4)] for x, z in new.exterior.coords], "holes": holes}


# ------------------------------------------------------------------ main entry
def integrate_control_surfaces_cf(parts: list[GenPart], solid, mesh, rs, R, info: dict, specs: list[CSSpec], base_no: str, method: str, comps: list[dict]):
    """Mutates `parts` (cuts wing parts, removes wing parts that end up wholly inside a control surface, appends the new parts)
    and `info` (layup, flat patterns). Returns (findings, summary list). method: 'composite' or 'foam_plastic'.
    comps: the components summary of the design (envelope_mm, channel_xy_mm, type, arm_point_mm, label, component_id)."""
    from .print_wing import PrintOptions, pick_rules
    foam = method == "foam_plastic"
    findings: list[Finding] = []
    summary: list[dict] = []
    hj = next((j for j in rs.joints.joint_types if j.joint_type == "pin_hinge"), None)
    if hj is None:
        raise GenerationError("RULE_MISSING", f"Rule set {rs.ruleset_id} has no pin_hinge joint for wing_control_surface.", "Add JNT-HNG-001 to config/rules/joints.yaml.")
    hp = hj.typed_parameters()
    chk = next((c for c in rs.checks.checks if c.check_type == "control_surface_clearance"), None)
    gap = float(chk.parameters["min_clearance_mm"]) if chk else 1.0
    defl = float(chk.parameters["max_deflection_deg"]) if chk else 30.0
    ichk = next((c for c in rs.checks.checks if c.check_type == "interference"), None)
    tol = float(ichk.parameters.get("max_interference_mm", 0.05)) if ichk else 0.05
    Rp = pick_rules(rs, PrintOptions(), need_spar=False)                 # printed hinge hardware: printer default material, print wall rules
    pmat = Rp.material
    t = max(Rp.skin.skin_thickness_mm, Rp.rib.rib_thickness_mm)           # printed closing-web wall, as for printed wings
    skin_t, rib_t = R.skin.skin_thickness_mm, R.rib.rib_thickness_mm
    ply = R.comp if foam else R.proc
    lam_proc = "sheet" if foam else "composite"
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    zlo, zhi = float(mesh.bounds[0][2]) - 5, float(mesh.bounds[1][2]) + 5
    p0, p1 = np.array(info["axis"][0], float), np.array(info["axis"][1], float)
    tube_keep = R.tube.outer_diameter_mm / 2 + R.hole_clearance
    pin_mat = rs.material(hp.pin_material)
    flat = info.get("flat_patterns") if foam else None
    made: set[str] = set()                                                # part numbers created here (never hosts for a later surface)
    touched: set[str] = set()
    used: list[Polygon] = []
    lower0 = next((p for p in parts if p.kind == "skin" and any(f.params.get("side") == "lower" for f in p.features)), None)
    upper0 = next((p for p in parts if p.kind == "skin" and any(f.params.get("side") == "upper" for f in p.features)), None)
    if lower0 is None or upper0 is None:
        raise GenerationError("COS_HOST", "The design has no upper/lower skins to split for a control surface.", "Regenerate the design and report this.")

    def tube_xz(y: float):
        tt = (y - p0[1]) / (p1[1] - p0[1]) if p1[1] != p0[1] else 0.0
        q = p0 + tt * (p1 - p0)
        return float(q[0]), float(q[2])

    for sp_ in specs:
        if sp_.hinge != "pin":                                            # composite / foam + plastic surfaces use the printed pin hinge only
            raise GenerationError("COS_HINGE_NOT_FOR_METHOD", f"'{sp_.name}': the {sp_.hinge} hinge is not available on this build method; composite and "
                                  "foam + plastic wings use the printed pin hinge.", "Choose the pin hinge here, or the living hinge on a printed wing, or plastic hinges on an EPP moulded wing.")
    for i_, a_ in enumerate(specs):                                       # overlaps between the requested surfaces: before any CAD work
        for b_ in specs[i_ + 1:]:
            if Polygon(a_.polygon).buffer(gap + t + 1.0).intersects(Polygon(b_.polygon)):
                raise GenerationError("COS_OVERLAP", f"'{a_.name}' and '{b_.name}' overlap or are closer than the {gap:g} mm gap plus the {t:g} mm closing walls.",
                                      "Keep control surfaces apart by at least the clearance gap and closing walls.")
    for ci, sp in enumerate(specs, 1):
        cs_no = f"{base_no}-CS{ci:02d}"
        poly = Polygon(sp.polygon)                                        # shapely coords (span y, aft x)
        ya, yb, xa, xb, dev = _front_line(poly)
        span = yb - ya

        # ---- 1. must lie on the wing (same tolerances as printed wings)
        for y in (ya, (ya + yb) / 2, yb):
            b = geom.slice_polygon(mesh, float(y)).bounds
            ok_x = poly.intersection(LineString([(y, -1e5), (y, 1e5)]))
            if ya < y0 - 0.5 or yb > y1 + 0.5 or ok_x.is_empty or ok_x.bounds[1] < b[0] - 1.0 or ok_x.bounds[3] > b[2] + 6.0:
                raise GenerationError("COS_OUTSIDE_WING", f"'{sp.name}' extends outside the wing outline near span {y:.0f} mm (wing is {b[0]:.0f}..{b[2]:.0f} mm aft there, span {y0:.0f}..{y1:.0f}).",
                                      "Redraw the outline inside the wing, with the trailing edge on or within ~6 mm of the wing's trailing edge.")
        if dev > 1.5:
            raise GenerationError("COS_HINGE_NOT_STRAIGHT", f"'{sp.name}': the front edge (hinge line) deviates {dev:.1f} mm from a straight line.", "A pin hinge needs a straight front edge; redraw it as one straight segment.")
        if span < hp.end_margin_mm * 2 + hp.lug_width_mm * hp.hinge_count + 4 * gap:
            raise GenerationError("COS_TOO_SHORT", f"'{sp.name}' spans only {span:.0f} mm; {hp.hinge_count} hinges of {hp.lug_width_mm:g} mm with {hp.end_margin_mm:g} mm end margins and {gap:g} mm gaps need more.", "Make it longer (or reduce hinge_count in JNT-HNG-001).")

        def line(y):
            return xa + (y - ya) / span * (xb - xa)

        # ---- 2-3. hinge axis (mid thickness on the hinge line) and nose radius, as for printed wings
        zr, hmax = {}, 0.0
        for y in (ya, (ya + yb) / 2, yb):
            z_ = geom.z_range_at_x(geom.slice_polygon(mesh, float(y)), line(y))
            if z_ is None:
                raise GenerationError("COS_OUTSIDE_WING", f"The hinge line is outside the wing section at span {y:.0f} mm.", "Move the hinge line inside the wing.")
            zr[y] = (z_[0] + z_[1]) / 2
            hmax = max(hmax, (z_[1] - z_[0]) / 2)
        A = np.array([line(ya), ya, zr[ya]]); Bp = np.array([line(yb), yb, zr[yb]])

        def axis_xz(y):
            q = A + (y - ya) / span * (Bp - A)
            return float(q[0]), float(q[2])
        r = hmax + 2 * gap
        rl = hp.pin_diameter_mm / 2 + 2.5
        if r < rl + hp.fit_clearance_mm + 2.0:
            raise GenerationError("COS_TOO_THIN", f"The wing is only {2 * hmax:.1f} mm thick at the hinge line, too thin for a {hp.pin_diameter_mm:g} mm pin hinge.", "Move the hinge line forward where the section is thicker, or reduce pin_diameter_mm.")
        R_cove, R_grow = r + gap, r + gap + t

        # ---- 4. spar: the cove + fitting must clear the tube (and the composite rear spar web/caps)
        for y in (ya, (ya + yb) / 2, yb):
            sx, sz = tube_xz(y)
            ax_x, ax_z = axis_xz(y)
            d = ((sx - ax_x) ** 2 + (sz - ax_z) ** 2) ** 0.5
            if d < R_grow + tube_keep or sx > line(y) - t - tube_keep:
                raise GenerationError("COS_HITS_SPAR", f"'{sp.name}': the hinge cove and fitting (radius {R_grow:.1f} mm) come within {d - tube_keep:.1f} mm of the spar tube ({R.tube.rule_id}) at span {y:.0f} mm.",
                                      "Move the hinge line further aft (a larger chord fraction) so the spar is untouched.")
            if not foam:
                b = geom.slice_polygon(mesh, float(y)).bounds
                wx = b[0] + R.web.location_pct_chord / 100.0 * (b[2] - b[0])
                front = line(y) - R_grow
                if front < wx + R.web.cap_width_mm / 2 + 0.5:
                    need = (wx + R.web.cap_width_mm / 2 + 0.5 + R_grow - b[0]) / (b[2] - b[0])
                    raise GenerationError("COS_HITS_SPAR", f"'{sp.name}': the hinge cove and printed fitting reach x {front:.1f} mm at span {y:.0f} mm, into the rear spar web/caps ({R.web.cap_width_mm:g} mm caps at {R.web.location_pct_chord:g}% chord = x {wx:.1f} mm, {R.web.rule_id}).",
                                          f"Move the hinge line aft of about {need:.2f} chord (hinge_chord_frac) so the rear spar is untouched.")
        # ---- 5. installed components, their cable channels, other control surfaces
        guard = poly.buffer(gap + t + 1.0)
        for c in comps:
            ex0, ey0, _, ex1, ey1, _ = [v for p in c["envelope_mm"] for v in p]
            if guard.intersects(sbox(ey0, ex0, ey1, ex1)):
                raise GenerationError("COS_HITS_COMPONENT", f"'{sp.name}' overlaps the installed component '{c['label']}' ({c['component_id']}, pocket y {ey0:.0f}..{ey1:.0f} mm).",
                                      "Move or resize the control surface, or move the component with span_frac/chord_frac in the Components tab.")
            cx, cy = c["channel_xy_mm"][0], c["channel_xy_mm"][1]
            if cy > ya and LineString([(cy, cx), (y0, cx)]).intersects(guard):
                raise GenerationError("COS_CUTS_CABLE", f"'{sp.name}' would sever the cable channel of '{c['label']}', which runs from the component toward the root across this span.",
                                      "Move the component outboard/inboard of the control surface or route differently.")
        for u_ in used:
            if guard.intersects(u_):
                raise GenerationError("COS_OVERLAP", f"'{sp.name}' overlaps another control surface.", "Keep control surfaces apart by at least the clearance gap.")
        used.append(poly)

        # ---- 6. local HINGE FRAME: x' aft of the hinge axis, y' along it (0 at A), z' normal to both. Every region tool is a box or
        # a cylinder in this frame, so all span-end faces (gaps, closing walls, end ribs) are PERPENDICULAR TO THE HINGE AXIS: the end
        # gaps then stay constant through the deflection even when the hinge line has sweep or dihedral (faces on y-planes close up).
        L_ax = float(np.linalg.norm(Bp - A))
        u = (Bp - A) / L_ax
        ex_ = np.array([1.0, 0.0, 0.0]) - u[0] * u
        ex_ /= np.linalg.norm(ex_)
        ez_ = np.cross(ex_, u)
        pl = cq.Plane(origin=cq.Vector(*map(float, A)), xDir=cq.Vector(*map(float, ex_)), normal=cq.Vector(*map(float, ez_)))
        BIG, ZH = 400.0, float(zhi - zlo) + 20.0

        def lbox(x0, x1, s0, s1, z0=-ZH, z1=ZH):
            return lambda g: geom.box_at(x0 - g, x1 + g, s0 - g, s1 + g, z0 - g, z1 + g).transformShape(pl.rG)

        def lcyl(s0, s1, rad, xc=0.0, zc=0.0):
            return lambda g: cq.Solid.makeCylinder(rad + g, s1 - s0 + 2 * g, cq.Vector(xc, s0 - g, zc), cq.Vector(0, 1, 0)).transformShape(pl.rG)

        def gpt(xl_, s_, zl_=0.0):                                       # local -> global point
            return A + xl_ * ex_ + s_ * u + zl_ * ez_
        sg0, sg1 = gap, L_ax - gap                                      # control surface span along the axis (rule gap at both ends)
        # root/tip closeout ribs (the root closeout is the wing root joint) are never cut: check the tilted end faces' real reach
        x_te = max(poly.intersection(LineString([(y, -1e5), (y, 1e5)])).bounds[3] - line(y) for y in (ya + 0.5, yb - 0.5)) + 12.0
        reach = [gpt(xx, ss, zz)[1] for xx in (-R_grow, x_te) for ss in (-t, L_ax + t) for zz in (-hmax - 2, hmax + 2)]
        lo_ok, hi_ok = y0 + rib_t + 1.0, y1 - rib_t - 1.0
        if min(reach) < lo_ok or max(reach) > hi_ok:
            raise GenerationError("COS_ACROSS_JOINT", f"'{sp.name}' with its {gap:g} mm gaps and {t:g} mm closing walls reaches y {min(reach):.0f}..{max(reach):.0f} mm, into the root or tip closeout rib of the panel ({R.rib.rule_id}, {rib_t:g} mm at y {y0:.0f} and {y1:.0f} mm); the root closeout is the wing root joint.",
                                  f"Keep the control surface clear of the panel ends (about y {lo_ok + (ya - min(reach)):.0f}..{hi_ok - (max(reach) - yb):.0f} mm).")
        if x_te - 12.0 < r + t + 5.0:
            raise GenerationError("COS_TOO_SMALL", f"'{sp.name}' leaves no room aft of the hinge nose (nose radius {r:.1f} mm + {t:g} mm nose wall).", "Make the control surface deeper in chord.")
        T_cut_p, T_cut_c = lbox(0, BIG, 0, L_ax), lcyl(0, L_ax, R_cove)
        T_grow_p, T_grow_c = lbox(-t, BIG, -t, L_ax + t, -ZH - 1, ZH + 1), lcyl(-t, L_ax + t, R_grow)     # larger than the cutters: no coplanar faces
        T_skin_p, T_in_p, T_plate_p = lbox(0, BIG, sg0, sg1), lbox(r + t, BIG, sg0, sg1), lbox(0, r + t, sg0, sg1)
        hinge_cap_check(hp, hj, gap, t, sp.name)                        # pin retention: blind bore at the tip end + snap cap at the root end
        T_bore = lcyl(-t - 0.5, L_ax + t / 2, hp.pin_diameter_mm / 2 + hp.fit_clearance_mm)     # open through the root wall, blind in the tip wall

        # local working solid around the hinge region (booleans against the full wing solid are slower and noisier)
        cx0 = min(line(ya), line(yb)) - R_grow - 3.0
        Sloc = _common(solid, lambda g: geom.box_at(cx0 - g, float(mesh.bounds[1][0]) + 10 + g, min(reach) - 3 - g, max(reach) + 3 + g, zlo - g, zhi + g), f"the wing around '{sp.name}'")
        if Sloc is None:
            raise GenerationError("COS_OUTSIDE_WING", f"'{sp.name}' does not lie on the wing solid.", "Redraw the outline inside the wing.")

        # spar safety net: the grown tools must not touch any spar part
        for spp in (p for p in parts if p.kind in SPAR_KINDS):
            for nm, mk in (("hinge fitting region", T_grow_p), ("hinge cove", T_grow_c)):
                tl = mk(0.0)
                if _bb_hit(spp.shape.BoundingBox(), tl.BoundingBox()) and _vol(spp.shape.intersect(tl)) > EPS_MM3:
                    raise GenerationError("COS_HITS_SPAR", f"'{sp.name}': the {nm} would cut {spp.part_no} ({spp.name}). Spar parts are never cut.",
                                          "Move the hinge line further aft (a larger chord fraction) so the spar is untouched.")

        # ---- 7. split the wing parts: control-surface piece first (from the original), then cut the wing piece
        orig_fp = {f["part_no"]: dict(f) for f in flat} if flat is not None else {}       # flat patterns before this cut (CS ribs are taken from them)
        reg_bbs = [T_grow_p(0.0).BoundingBox(), T_grow_c(0.0).BoundingBox()]
        cs_from: dict[str, list] = {"skin": [], "rib": [], "foam_core": []}
        orig_skin = {}
        for p in list(parts):
            if p.kind not in HOST_KINDS or p.process == "purchased" or p.part_no in made or not any(_bb_hit(p.shape.BoundingBox(), b_) for b_ in reg_bbs):
                continue
            src = p.shape
            if p.kind == "skin":
                piece = _common(src, T_skin_p, f"the control-surface skin of '{sp.name}' from {p.part_no}")
                side = "upper" if p is upper0 else "lower"
                orig_skin[side] = src
                new, rem1 = _cut(src, T_cut_p, f"the control-surface opening of '{sp.name}' from {p.part_no}")
                new, rem2 = _cut(new, T_cut_c, f"the hinge cove of '{sp.name}' from {p.part_no}")
            else:
                piece = _common(src, T_in_p, f"the control-surface piece of '{sp.name}' from {p.part_no}")
                side = None
                new, rem1 = _cut(src, T_grow_p, f"the control-surface opening of '{sp.name}' from {p.part_no}")
                new, rem2 = _cut(new, T_grow_c, f"the hinge cove of '{sp.name}' from {p.part_no}")
            if rem1 + rem2 <= 0 and piece is None:
                continue
            bbp = p.shape.BoundingBox()
            if p.kind == "rib" and (bbp.ymin <= y0 + rib_t + 0.01 or bbp.ymax >= y1 - rib_t - 0.01):
                raise GenerationError("COS_ACROSS_JOINT", f"'{sp.name}' would cut the closeout rib {p.part_no} at the panel end (the root closeout is the wing root joint).",
                                      "Keep the control surface clear of the root and tip closeout ribs.")
            if piece is not None:
                cs_from[p.kind].append((p, piece, side))
            if rem1 + rem2 <= 0:
                continue
            kept = _pieces(new, p.part_no, findings, hj.rule_id, hj.version)
            ymid = (bbp.ymin + bbp.ymax) / 2
            if kept is None:                                             # wholly inside the control surface region
                parts.remove(p)
                if flat is not None:
                    flat[:] = [f for f in flat if f["part_no"] != p.part_no]
                info["layup"][:] = [e for e in info["layup"] if e["part_no"] != p.part_no]
                findings.append(Finding("control_surface.part_replaced", "PASS", f"{p.part_no} ({p.name}) lies wholly in the control-surface region of '{sp.name}'; its material is part of {cs_no}.",
                                        hj.rule_id, hj.version, cs_no))
                continue
            p.shape = kept
            touched.add(p.part_no)
            yc = min(max(ymid, ya), yb)
            ax_x, ax_z = axis_xz(yc)
            prm = {"name": sp.name, "gap_mm": gap, "span_mm": [round(ya, 1), round(yb, 1)], "removed_mm3": round(rem1 + rem2, 1)}
            if p.kind == "foam_core":
                prm["secondary_operation"] = "cut along the hinge line after the hot-wire cut"
            p.features.append(Feature("control_surface_cut", hj.rule_id, hj.version, prm, [round(ax_x, 2), round(ymid, 2), round(ax_z, 2)]))
            if p.kind == "rib":
                # The wing ribs are prisms of the exact inset section, the skins are lofts of resampled sections, so a rib can sit a few
                # hundredths of a mm into the as-built skin. Over a whole rib that averages out under the interference limit; cut short
                # at the hinge it can leave only the deepest part of that overlap. The rib is bonded to the skin: trim it to the skin
                # as built (skins already cut above: they come first in the part list), one skin at a time.
                for sk in (upper0, lower0):
                    if sk not in parts or not _bb_hit(p.shape.BoundingBox(), sk.shape.BoundingBox()):
                        continue
                    trimmed, rem_s = _cut(p.shape, lambda g, s=sk.shape: s, f"the as-built skin {sk.part_no} from the cut rib {p.part_no}")
                    if rem_s > EPS_MM3:
                        trimmed = _pieces(trimmed, p.part_no, findings, hj.rule_id, hj.version)
                        if trimmed is None or not trimmed.isValid():
                            raise GenerationError("COS_BOOLEAN_FAILED", f"Trimming the cut rib {p.part_no} to the skin {sk.part_no} for '{sp.name}' left no valid solid.",
                                                  "Move the control surface slightly; report it if it persists.")
                        p.shape = trimmed
                        p.features.append(Feature("fit_to_skin", R.rib.rule_id, R.rib.version, {"skin": sk.part_no, "removed_mm3": round(rem_s, 3),
                                                                                              "note": f"trimmed to the as-built skin where the '{sp.name}' cut ends the rib (bonded contact)"},
                                                  [round(ax_x, 2), round(ymid, 2), round(ax_z, 2)]))
            if flat is not None and p.kind == "rib":
                fp = next((f for f in flat if f["part_no"] == p.part_no), None)
                if fp is not None:                                       # laser pattern at the rib mid-plane (the cut faces are within ~0.1 mm of it)
                    xg = ax_x - t / ex_[0]
                    region = Polygon([(xg, -1e4), (1e5, -1e4), (1e5, 1e4), (xg, 1e4)]).union(geom.circle(ax_x, ax_z, R_grow))
                    nf = _flat_outline(fp, region, keep=False)
                    if nf is not None:
                        fp.update(nf)
        if "upper" not in orig_skin or "lower" not in orig_skin or len(cs_from["skin"]) != 2:
            raise GenerationError("COS_HOST", f"'{sp.name}' does not cut both wing skins.", "Check the control-surface outline lies on the wing.")

        new_parts: list[GenPart] = []
        loc = [round(float(line((ya + yb) / 2)), 2), round((ya + yb) / 2, 2), round(float((zr[ya] + zr[yb]) / 2), 2)]
        # ---- 8. control-surface skins (same laminate as the wing skins)
        cs_skins = {}
        for p, piece, side in cs_from["skin"]:
            sk = GenPart(f"{cs_no}-SK{'U' if side == 'upper' else 'L'}", f"Control surface '{sp.name}' {side} skin", "skin", geom.largest_solid(piece), R.skin_mat.id, "composite",
                         features=[Feature("skin", R.skin.rule_id, R.skin.version, {"thickness_mm": skin_t, "side": side, "control_surface": sp.name}),
                                   Feature("control_surface_cut", hj.rule_id, hj.version, {"name": sp.name, "from": p.part_no, "gap_mm": gap}, loc)],
                         material_rule_id=R.skin_mat.rule_id)
            if not foam:
                sk.features.append(Feature("mould_split", R.proc.rule_id, R.proc.version, {"pull": "+Z" if side == "upper" else "-Z", "draft_deg": R.proc.mould_draft_deg, "note": "laid up in the wing mould, trimmed at the hinge line"}))
            cs_skins[side] = sk
            new_parts.append(sk)

        # ---- 9. closing end ribs of the control surface (rib rule material/thickness, perpendicular to the hinge axis), then the
        #         rib / core pieces aft of the nose. The end rib outline is the wing section in the rib's own plane, inset by the skin
        #         (foam: clipped where the core is thinner than the rule minimum), aft of the nose: the same construction as the wing ribs.
        def half_xz(xf):
            return Polygon([(xf, -1e4), (1e5, -1e4), (1e5, 1e4), (xf, 1e4)])
        end_ribs, end_tools = [], []
        for k, (s0_, s1_) in enumerate(((sg0, sg0 + rib_t), (sg1 - rib_t, sg1)), 1):
            sm = (s0_ + s1_) / 2
            ym = float(gpt(r + t, sm)[1])
            sec = Polygon()
            path = mesh.section(plane_origin=gpt(0.0, sm), plane_normal=u)
            if path is not None and len(path.discrete):
                loops = [Polygon(np.column_stack([(np.asarray(lp) - A) @ ex_, (np.asarray(lp) - A) @ ez_])) for lp in path.discrete if len(lp) >= 4]
                loops = [q for q in loops if q.is_valid and q.area > 1e-6]
                if loops:
                    sec = geom.inset(max(loops, key=lambda q: q.area), skin_t, "skin", ym)
                    if foam:
                        from .foam_wing import _core_polygon
                        try:
                            sec = _core_polygon(sec, R.core.min_core_thickness_mm, ym)[0]
                        except GenerationError:
                            sec = Polygon()
                    sec = sec.intersection(half_xz(r + t)) if not sec.is_empty else sec
                    if isinstance(sec, MultiPolygon):
                        sec = max(sec.geoms, key=lambda q: q.area)
            if sec.is_empty or sec.geom_type != "Polygon" or sec.area < MIN_RIB_AREA_MM2:
                findings.append(Finding("control_surface.end_rib", "WARN", f"'{sp.name}': no room for a closing end rib near y {ym:.0f} mm (the section aft of the nose is too thin); that end is closed by the skins only.",
                                        R.rib.rule_id, R.rib.version, cs_no, [loc[0], round(ym, 1), loc[2]], "Move the hinge line forward or use a thicker section."))
                continue
            mk = (lambda g, sec=sec, s0_=s0_, s1_=s1_: geom.prism(sec.buffer(g) if g else sec, s0_ - g, s1_ + g).transformShape(pl.rG))
            erp = GenPart(f"{cs_no}-RE{k}", f"Control surface '{sp.name}' closing end rib ({'inboard' if k == 1 else 'outboard'})", "rib", mk(0.0), R.rib_mat.id, lam_proc,
                          features=[Feature("rib", R.rib.rule_id, R.rib.version, {"thickness_mm": rib_t, "closing_end_rib": True, "perpendicular_to_hinge_axis": True, "control_surface": sp.name},
                                            [round(float(v), 2) for v in gpt(r + t, sm)])],
                          material_rule_id=R.rib_mat.rule_id)
            if foam:
                erp.features.append(Feature("laser_flat_pattern", R.sheet.rule_id, R.sheet.version, {"kerf_mm": R.sheet.kerf_mm, "frame": "rib plane: x' aft of the hinge axis, z' normal"}))
                flat.append({"part_no": erp.part_no, "outline": [[round(x, 4), round(z, 4)] for x, z in sec.simplify(0.02).exterior.coords], "holes": [],
                             "thickness_mm": rib_t, "kerf_mm": R.sheet.kerf_mm, "min_feature_mm": R.sheet.min_feature_size_mm})
            end_ribs.append(erp)
            end_tools.append(mk)
        new_parts += end_ribs
        inner_parts = []
        for kind in ("rib", "foam_core"):
            n_ = 0
            for p, piece, _s in sorted(cs_from[kind], key=lambda e: e[1].BoundingBox().ymin):
                for mk in end_tools:                                         # the closing end ribs win where they overlap a rib/core piece
                    piece, _ = _cut(piece, mk, f"the end rib from the control-surface piece of {p.part_no}")
                sol = _pieces(piece, p.part_no, findings, hj.rule_id, hj.version)
                if sol is None:
                    continue
                n_ += 1
                bb = sol.BoundingBox()
                yr = (bb.ymin + bb.ymax) / 2
                ax_x, ax_z = axis_xz(min(max(yr, ya), yb))
                if kind == "rib":
                    np_ = GenPart(f"{cs_no}-R{n_:02d}", f"Control surface '{sp.name}' rib {n_} (from {p.part_no})", "rib", sol, p.material_id, p.process,
                                  features=[Feature("rib", R.rib.rule_id, R.rib.version, {"thickness_mm": rib_t, "from": p.part_no, "control_surface": sp.name}, [round(ax_x + r + t, 2), round(yr, 2), round(ax_z, 2)])],
                                  material_rule_id=p.material_rule_id)
                    if foam and p.part_no in orig_fp:
                        nf = _flat_outline(orig_fp[p.part_no], half_xz(ax_x + (r + t) / ex_[0]), keep=True)
                        if nf is not None:
                            np_.features.append(Feature("laser_flat_pattern", R.sheet.rule_id, R.sheet.version, {"kerf_mm": R.sheet.kerf_mm}))
                            flat.append({**nf, "part_no": np_.part_no})
                else:
                    np_ = GenPart(f"{cs_no}-F{n_:02d}", f"Control surface '{sp.name}' foam core {n_} (from {p.part_no})", "foam_core", sol, p.material_id, p.process,
                                  features=[Feature("foam_core", R.core.rule_id, R.core.version, {"from": p.part_no, "min_core_mm": R.core.min_core_thickness_mm, "control_surface": sp.name,
                                                                                                   "secondary_operation": "cut from the hot-wire piece along the hinge line"})],
                                  material_rule_id=p.material_rule_id)
                np_.features.append(Feature("control_surface_cut", hj.rule_id, hj.version, {"name": sp.name, "from": p.part_no}, [round(ax_x, 2), round(yr, 2), round(ax_z, 2)]))
                inner_parts.append(np_)
        new_parts += inner_parts

        # ---- 10. printed WING hinge fitting: closing web along the cove + closing end walls + solid lugs (JNT-HNG-001)
        wall_p = _common(Sloc, T_grow_p, f"the closing web region of '{sp.name}'")
        wall_c = _common(Sloc, T_grow_c, f"the cove web region of '{sp.name}'")
        if wall_p is None or wall_c is None:
            raise GenerationError("COS_BOOLEAN_FAILED", f"The closing web of '{sp.name}' could not be built.", "Move the control surface slightly; report it if it persists.")
        for nm, mk in (("opening", T_cut_p), ("cove", T_cut_c)):
            wall_p, _ = _cut(wall_p, mk, f"the {nm} from the closing web of '{sp.name}'")
            wall_c, _ = _cut(wall_c, mk, f"the {nm} from the cove web of '{sp.name}'")
        fit = wall_p.fuse(wall_c).clean()
        s_l = np.linspace(hp.end_margin_mm + hp.lug_width_mm / 2, L_ax - hp.end_margin_mm - hp.lug_width_mm / 2, hp.hinge_count)
        wl = hp.lug_width_mm / 2
        for sl in s_l:
            lug = lcyl(sl - wl, sl + wl, rl)(0.0).fuse(lbox(-R_grow - 1.0, 0.0, sl - wl, sl + wl, -rl, rl)(0.0))
            lug = _common(lug, T_grow_c, f"a hinge lug of '{sp.name}'")                      # inside the fitting envelope: never into the ribs/core
            lug = _common(lug, lambda g: Sloc, f"a hinge lug of '{sp.name}'") if lug is not None else None
            if lug is None:
                raise GenerationError("COS_BOOLEAN_FAILED", f"A hinge lug of '{sp.name}' could not be built.", "Move the control surface slightly; report it if it persists.")
            fit = fit.fuse(lug).clean()
        # wing parts cropped once to the zone the surface can reach (big lofted skins make every boolean slow)
        crop_bb = lcyl(-t - 3.0, L_ax + t + 3.0, max(x_te, R_grow) + 3.0)(0.0).BoundingBox()
        local_cache: dict[str, object] = {}

        def local(p):
            if p.part_no not in local_cache:
                b = p.shape.BoundingBox()
                if b.xmin >= crop_bb.xmin and b.xmax <= crop_bb.xmax and b.ymin >= crop_bb.ymin and b.ymax <= crop_bb.ymax and b.zmin >= crop_bb.zmin and b.zmax <= crop_bb.zmax:
                    local_cache[p.part_no] = p.shape
                else:
                    local_cache[p.part_no] = _common(p.shape, lambda g: geom.box_at(crop_bb.xmin - g, crop_bb.xmax + g, crop_bb.ymin - g, crop_bb.ymax + g, crop_bb.zmin - g, crop_bb.zmax + g),
                                                     f"{p.part_no} near '{sp.name}'")
            return local_cache[p.part_no]
        for sk in (upper0, lower0):                                          # the wing skins lap over the fitting
            if sk in parts and local(sk) is not None:
                fit, _ = _cut(fit, lambda g, s=local(sk): s, f"the wing skin {sk.part_no} from the hinge fitting of '{sp.name}'")
        fit, _ = _cut(fit, T_bore, f"the pin bore in the hinge fitting of '{sp.name}'")
        fit, _ = _cut(fit, hinge_cap_counterbore(lambda s0, s1, rad: lcyl(s0, s1, rad), t, hp, hp.pin_diameter_mm / 2 + hp.fit_clearance_mm),
                      f"the snap cap seat in the hinge fitting of '{sp.name}'")
        fit = _pieces(fit, f"{base_no}-HF{ci:02d}", findings, hj.rule_id, hj.version)
        if fit is None or not fit.isValid():
            raise GenerationError("COS_BOOLEAN_FAILED", f"The wing hinge fitting of '{sp.name}' is not a valid solid.", "Move the control surface slightly; report it if it persists.")
        lug_pts = [[round(float(v), 2) for v in gpt(0.0, float(sl))] for sl in s_l]
        fitting = GenPart(f"{base_no}-HF{ci:02d}", f"Wing hinge fitting for '{sp.name}' (printed closing web + lugs)", "hinge_fitting", fit, pmat.id, "print",
                          features=[Feature("control_surface_cut", hj.rule_id, hj.version, {"name": sp.name, "gap_mm": gap, "wall_mm": t, "span_mm": [round(ya, 1), round(yb, 1)]}, loc),
                                    Feature("closing_web", Rp.rib.rule_id, Rp.rib.version, {"thickness_mm": t, "bonded_to": [upper0.part_no, lower0.part_no]}, loc),
                                    *[Feature("hinge_lug", hj.rule_id, hj.version, {"width_mm": hp.lug_width_mm, "pin_diameter_mm": hp.pin_diameter_mm, "fit_clearance_mm": hp.fit_clearance_mm}, lp) for lp in lug_pts],
                                    Feature("print_material", pmat.rule_id, pmat.version, {"material": pmat.id, "infill": "solid (assumed)"})],
                          material_rule_id=pmat.rule_id)
        new_parts.append(fitting)

        # ---- 11. printed control-surface hinge NOSE: round nose about the hinge axis + plate to the ribs, slotted for the lugs
        nose_c = _common(Sloc, lcyl(sg0, sg1, r), f"the hinge nose of '{sp.name}'")
        nose_p = _common(Sloc, T_plate_p, f"the nose plate of '{sp.name}'")
        if nose_c is None or nose_p is None:
            raise GenerationError("COS_BOOLEAN_FAILED", f"The hinge nose of '{sp.name}' could not be built.", "Move the control surface slightly; report it if it persists.")
        nose = nose_c.fuse(nose_p).clean()
        w2 = hp.lug_width_mm / 2 + hp.fit_clearance_mm
        # nose material aft of the axis swings forward over the lug arm (half height rl) by up to the deflection angle:
        # the slot bore must satisfy rs * cos(defl) >= rl + fit so the swept nose clears the arm
        rs_ = (rl + hp.fit_clearance_mm) / max(np.cos(np.radians(min(defl, 60.0))), 0.5) + 0.05
        if rs_ > r - 0.5:
            raise GenerationError("COS_TOO_THIN", f"'{sp.name}': the {rs_:.1f} mm lug clearance bore needed for +/-{defl:g} deg does not fit in the {r:.1f} mm hinge nose.",
                                  "Move the hinge line forward where the section is thicker, or reduce pin_diameter_mm / max_deflection_deg.")
        for sl in s_l:
            nose, _ = _cut(nose, lbox(-r - 2.0, 0.0, sl - w2, sl + w2), f"a lug slot in the nose of '{sp.name}'")
            nose, _ = _cut(nose, lcyl(sl - w2, sl + w2, rs_), f"a lug clearance bore in the nose of '{sp.name}'")
        for side, sk in cs_skins.items():
            nose, _ = _cut(nose, lambda g, s=sk.shape: s, f"the {side} control-surface skin from the nose of '{sp.name}'")
        nose, _ = _cut(nose, T_bore, f"the pin bore in the nose of '{sp.name}'")
        nose = _pieces(nose, f"{cs_no}-NOS", findings, hj.rule_id, hj.version)
        if nose is None or not nose.isValid():
            raise GenerationError("COS_BOOLEAN_FAILED", f"The hinge nose of '{sp.name}' is not a valid solid.", "Move the control surface slightly; report it if it persists.")
        nose_part = GenPart(f"{cs_no}-NOS", f"Control surface '{sp.name}' hinge nose (printed)", "hinge_fitting", nose, pmat.id, "print",
                            features=[Feature("hinge_nose", hj.rule_id, hj.version, {"radius_mm": round(r, 2), "gap_mm": gap, "wall_mm": t}, loc),
                                      Feature("hinge_slot", hj.rule_id, hj.version, {"count": len(s_l), "slot_width_mm": round(2 * w2, 2), "clearance_bore_radius_mm": round(rs_, 2), "for_deflection_deg": defl}),
                                      Feature("print_material", pmat.rule_id, pmat.version, {"material": pmat.id, "infill": "solid (assumed)"})],
                            material_rule_id=pmat.rule_id)
        new_parts.append(nose_part)
        ys_l = [float(gpt(0.0, float(sl))[1]) for sl in s_l]

        # ---- 12. purchased hinge pin
        s_p0, s_p1 = hp.cap_barb_length_mm + 0.2, L_ax + t / 2 - 0.2      # from just past the cap barb to the blind end of the bore
        pin = GenPart(f"{cs_no}-PIN", f"Hinge pin {hp.pin_diameter_mm:g} mm x {s_p1 - s_p0:.0f} mm", "dowel_pin", _cyl(gpt(0.0, s_p0), gpt(0.0, s_p1), hp.pin_diameter_mm / 2), pin_mat.id, "purchased", standard=True,
                      features=[Feature("hinge_pin", hj.rule_id, hj.version, {"diameter_mm": hp.pin_diameter_mm, "length_mm": round(s_p1 - s_p0, 1), "material": pin_mat.id,
                                                                             "retained_by": f"{cs_no}-CAP"})], material_rule_id=pin_mat.rule_id)
        cap = GenPart(f"{cs_no}-CAP", f"Hinge pin snap cap for '{sp.name}' (printed, snaps into {fitting.part_no})", "hinge_cap",
                      hinge_cap_solid(lambda s0, s1, rad: lcyl(s0, s1, rad)(0.0), t, hp, hp.pin_diameter_mm / 2 + hp.fit_clearance_mm), pmat.id, "print",
                      features=[hinge_cap_feature(hj, hp, fitting.part_no, pin.part_no, [round(float(v), 2) for v in gpt(0.0, -t)]),
                                Feature("print_material", pmat.rule_id, pmat.version, {"material": pmat.id, "infill": "solid (assumed)"})],
                      material_rule_id=pmat.rule_id)
        if not cap.shape.isValid():
            raise GenerationError("COS_BOOLEAN_FAILED", f"The hinge pin snap cap of '{sp.name}' is not a valid solid.", "Move the control surface slightly; report it if it persists.")
        _printed_mass(cap, pmat)

        # ---- 13. printed control horn on the lower skin + pushrod (JNT-HRN-001)
        horn_part, rod_part = None, None
        hr = next((j for j in rs.joints.joint_types if j.joint_type == "control_horn"), None)
        if hr is not None:
            hh = hr.typed_parameters()
            servo = next((c for c in comps if c.get("type") == "servo" and ya <= c["envelope_mm"][0][1] <= yb + 200), None)
            target_y = (servo["envelope_mm"][0][1] + servo["envelope_mm"][1][1]) / 2 if servo else (ya + yb) / 2
            gaps_ = [(ys_l[i] + ys_l[i + 1]) / 2 for i in range(len(ys_l) - 1)]
            yh = float(min(gaps_, key=lambda g_: abs(g_ - target_y)) if gaps_ else (ya + yb) / 2)
            hz_ = build_control_horn(hh, hinge_a=A, hinge_b=Bp, y_station=yh, seat_from_hinge_mm=0.0, envelope=solid, mesh=mesh, name=sp.name,
                                     extra_cutters=[cs_skins["lower"].shape])
            xh, yh, hole_z = hz_.hole_xyz
            arm_r = _dist_to_axis(hz_.hole_xyz, A, Bp)
            horn_part = GenPart(f"{cs_no}-HRN", f"Control horn for '{sp.name}' (printed, bonded to {cs_skins['lower'].part_no})", "control_horn", hz_.shape, pmat.id, "print",
                                features=[Feature("control_horn", hr.rule_id, hr.version, {**hz_.params, "hole_from_hinge_axis_mm": round(arm_r, 2), "bonded_to": cs_skins["lower"].part_no},
                                                  [round(float(xh), 2), round(yh, 2), round(float(hole_z), 2)]),
                                          Feature("print_material", pmat.rule_id, pmat.version, {"material": pmat.id, "infill": "solid (assumed)"})],
                                material_rule_id=pmat.rule_id)
            new_parts.append(horn_part)
            pm = rs.material(hh.pushrod_material)
            if servo and servo.get("arm_point_mm"):
                ap = np.array(servo["arm_point_mm"], float); hpnt = np.array([xh, yh, hole_z], float)
                rod_len = float(np.linalg.norm(ap - hpnt)); stub = min(rod_len, 25.0); dv = (ap - hpnt) / max(rod_len, 1e-6)
                rod, _ = _cut(_cyl(hpnt, hpnt + dv * stub, hh.pushrod_diameter_mm / 2), lambda g: solid, f"the pushrod stub of '{sp.name}'")
                rod = _pieces(rod, f"{cs_no}-PRD", findings, hr.rule_id, hr.version) or _cyl(hpnt, hpnt + dv * 1.0, hh.pushrod_diameter_mm / 2)
                vol_m3 = np.pi * (hh.pushrod_diameter_mm / 2000.0) ** 2 * (rod_len / 1000.0)
                rod_part = GenPart(f"{cs_no}-PRD", f"Pushrod {hh.pushrod_diameter_mm:g} mm, cut to {rod_len:.0f} mm", "dowel_pin", rod, pm.id, "purchased", standard=True,
                                   features=[Feature("pushrod", hr.rule_id, hr.version, {"length_mm": round(rod_len, 1), "diameter_mm": hh.pushrod_diameter_mm, "from": "horn hole", "to": servo["label"]})],
                                   mass_kg=vol_m3 * pm.density_kg_m3, mass_note=f"Wire volume x {pm.id} density (full {rod_len:.0f} mm length; only the part outside the wing skin near the horn is drawn)", material_rule_id=pm.rule_id)
                findings.append(Finding("control_surface.linkage", "WARN", f"'{sp.name}': control horn at span {yh:.0f} mm and a {rod_len:.0f} mm pushrod to servo '{servo['label']}' (rule {hr.rule_id}). The servo-arm exit through the skin and the arm/horn throw are not modelled or analysed.",
                                        hr.rule_id, hr.version, horn_part.part_no, [round(float(xh), 1), round(yh, 1), round(float(hole_z), 1)], "Check arm length, throw and the arm exit slot in your build."))
                from dronecad.remaining.linkage import generator_findings        # kinematic arm / pushrod / horn check (RMN-LNK-001), advisory
                for kf in generator_findings(rs, A, Bp, [xh, yh, hole_z], servo, defl, hh, pmat.id):
                    findings.append(Finding("control_surface." + kf["check"].replace(".", "_"), kf["status"], kf["message"], kf["rule_id"], rs.remaining.linkage.version, horn_part.part_no,
                                            [round(float(xh), 1), round(yh, 1), round(float(hole_z), 1)], kf["hint"]))
            else:
                findings.append(Finding("control_surface.linkage", "WARN", f"'{sp.name}': control horn added at span {yh:.0f} mm (rule {hr.rule_id}); no servo is installed in the wing, so no pushrod is generated.",
                                        hr.rule_id, hr.version, horn_part.part_no, [round(float(xh), 1), round(yh, 1), round(float(hole_z), 1)], "Install a servo in the Components tab to size the pushrod."))

        # ---- 14. add the parts, printed masses, ply schedule
        for np_ in new_parts:
            if np_.process == "print":
                _printed_mass(np_, pmat)
        nose_part.joints.append(GenJoint("hinge_pin", fitting.part_no, nose_part.part_no, hj.rule_id, hj.version, hardware=[pin.part_no, cap.part_no],
                                         params={"pin_diameter_mm": hp.pin_diameter_mm, "hinge_lugs": len(s_l), "gap_mm": gap}))
        if horn_part is not None:
            horn_part.joints.append(GenJoint("bonded", cs_skins["lower"].part_no, horn_part.part_no, hr.rule_id, hr.version, method="bond"))
        if rod_part is not None:
            rod_part.joints.append(GenJoint("pushrod_linkage", horn_part.part_no, rod_part.part_no, hr.rule_id, hr.version, params={"length_mm": round(rod_len, 1), "to_servo": servo["label"]}))
        parts.extend(new_parts)
        parts.append(pin)
        parts.append(cap)
        if rod_part is not None:
            parts.append(rod_part)
        made.update(p.part_no for p in new_parts + [pin, cap] + ([rod_part] if rod_part else []))
        for np_ in new_parts:
            if np_.process != "composite":
                continue
            tt, mat = (skin_t, R.skin_mat) if np_.kind == "skin" else (rib_t, R.rib_mat)
            lam = laminate(tt, ply.ply_thickness_mm, list(ply.ply_angles_deg))
            info["layup"].append({"part_no": np_.part_no, "name": np_.name, "material": mat.id, "material_rule_id": mat.rule_id, "process_rule_id": ply.rule_id,
                                  "target_thickness_mm": tt, "area_mm2_per_ply": round(np_.shape.Volume() / tt, 1), **lam})
            np_.features.append(Feature("layup", ply.rule_id, ply.version, {"plies": lam["plies"], "angles_deg": lam["angles_deg"]}))

        # ---- 15. sweep through +/- max deflection against every wing part (AWC-CSC-001)
        moving = [p for p in new_parts if p is not fitting]
        fixed = [p for p in parts if p.part_no not in {m.part_no for m in moving} and p is not pin and p is not rod_part]
        worst, worst_pair, failed = 0.0, None, 0
        rots = [(mp, sgn * defl, mp.shape.rotate(cq.Vector(*map(float, A)), cq.Vector(*map(float, Bp)), sgn * defl)) for sgn in (+1, -1) for mp in moving]
        for fp_ in fixed:
            fb = fp_.shape.BoundingBox()
            hits = [(mp, ang, rot) for mp, ang, rot in rots if _bb_hit(rot.BoundingBox(), fb)]
            if not hits:
                continue
            fs = local(fp_)
            if fs is None:
                continue
            for mp, ang, rot in hits:
                try:
                    ix = rot.intersect(fs)
                    v = _vol(ix)
                except Exception:  # noqa: BLE001
                    failed += 1
                    continue
                if v > EPS_MM3:
                    dpt = 2 * v / max(ix.Area(), 1e-6)
                    if dpt > worst:
                        worst, worst_pair = dpt, (mp.part_no, fp_.part_no, ang)
        ok = worst <= tol
        cl_rule = (chk.rule_id, chk.version) if chk else (None, None)
        if ok:
            msg = f"'{sp.name}' swings +/-{defl:g} deg about the hinge line without touching the wing ({len(moving)} moving parts against {len(fixed)} wing parts; {gap:g} mm gap at rest; rule AWC-CSC-001)."
        else:
            msg = f"'{sp.name}': {worst_pair[0]} collides with {worst_pair[1]} about {worst:.2f} mm deep at {worst_pair[2]:+g} deg (rule limit {tol:g} mm)."
        findings.append(Finding("control_surface.clearance", "PASS" if ok else "FAIL", msg, *cl_rule, cs_skins["upper"].part_no, None if ok else loc,
                                "" if ok else "Move the hinge line aft or reduce the thickness at the nose."))
        if failed:
            findings.append(Finding("control_surface.clearance_incomplete", "WARN", f"'{sp.name}': {failed} part pairs could not be evaluated by the CAD kernel during the deflection sweep.", *cl_rule, cs_no, None,
                                    "Check those parts visually in the viewer at full deflection."))
        sx, sz = tube_xz((ya + yb) / 2)
        findings.append(Finding("control_surface.spar", "PASS", f"'{sp.name}': hinge cove and printed fitting (radius {R_grow:.1f} mm about the hinge axis) clear the spar tube ({R.tube.rule_id})"
                                + ("" if foam else f" and the rear spar web/caps ({R.web.rule_id})") + "; no spar part is cut.", R.tube.rule_id, R.tube.version, fitting.part_no))
        findings.append(Finding("control_surface.hinge", "PASS", f"'{sp.name}': {hp.hinge_count} printed lugs of {hp.lug_width_mm:g} mm on a {hp.pin_diameter_mm:g} mm {pin_mat.id} pin (rule {hj.rule_id}); "
                                f"the lugs are part of the printed wing fitting {fitting.part_no}, the slotted nose {nose_part.part_no} rides on the pin. The pin bore is blind at the tip end and the printed snap cap {cap.part_no} retains the pin at the root end (barb flex and cap strength are not analysed).",
                                hj.rule_id, hj.version, fitting.part_no))
        findings.append(Finding("control_surface.hinge_bond", "WARN", f"'{sp.name}': the hinge hardware is printed ({pmat.id}) and bonded to the {'foam/laminate' if foam else 'laminate'} structure "
                                f"(fitting {fitting.part_no} under the wing skins, nose {nose_part.part_no} under the control-surface skins). Bond area and strength are not analysed; printed parts are taken as solid.",
                                hj.rule_id, hj.version, fitting.part_no, loc, "Size the bond line per your process and proof-load the hinge."))
        summary.append({"name": sp.name, "part_no": cs_no, "span_mm": [round(ya, 1), round(yb, 1)], "hinge_line_x_mm": [round(xa, 1), round(xb, 1)], "nose_radius_mm": round(r, 2),
                        "gap_mm": gap, "hinges": hp.hinge_count, "pin": f"{hp.pin_diameter_mm:g} mm {pin_mat.id}", "deflection_checked_deg": defl, "segment": 1,
                        "polygon_mm": [list(p) for p in sp.polygon], "method": method, "hinge_type": f"printed lug fittings ({pmat.id}) bonded into the {'foam/laminate' if foam else 'laminate'} structure, rule {hj.rule_id}",
                        "wing_fitting": fitting.part_no, "parts": sorted(m.part_no for m in moving) + [pin.part_no, cap.part_no] + ([rod_part.part_no] if rod_part else []),
                        "clearance": "PASS" if ok else "FAIL", "max_overlap_mm": round(worst, 3)})

    # laminated wing parts that lost material: the ply area follows the cut shape
    by_no = {p.part_no: p for p in parts}
    for e in info["layup"]:
        if e["part_no"] in touched and e["part_no"] in by_no:
            e["area_mm2_per_ply"] = round(by_no[e["part_no"]].shape.Volume() / e["target_thickness_mm"], 1)
    return findings, summary
