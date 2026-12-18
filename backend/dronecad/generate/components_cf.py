"""Install components (servos, strobes, ...) into COMPOSITE and FOAM+PLASTIC lifting-surface designs.

Same contract and option format as `components.integrate_components` (printed wings), adapted to a host made of many parts:
  * the pocket column (body + keep-out zones + margin, extended down through the lower skin) is cut from EVERY part it
    intersects: skins, ribs (fore/aft pieces or plywood ribs), foam core pieces. Spar parts (tube, shear web, caps) are never cut:
    a pocket or cable line that comes within the spar's clearance is refused with COMPONENT_HITS_SPAR / COMPONENT_CABLE_HITS_SPAR;
  * the access hatch cover is the lower-skin material inside the opening (same laminate, added to the ply schedule),
    with the component's mounting holes;
  * a straight cable channel runs from the connector exit to the root cut and is cut through every part it crosses;
  * the component itself and its mounting screws are added as purchased parts (mass from their rules);
  * hatch retention (joint rule `hatch_retention`, applies_to `component_hatch`, e.g. JNT-HCH-001): a bonded laminate DOUBLER RING on the
    inside of the lower skin around the opening (own part, mass and ply-schedule entry), the skin opening grown by a lip so the cover becomes
    a flush plug with a FLANGE sitting in that skin-thick recess on the doubler, and 4 RETENTION SCREWS (fastener library) tapped into the
    doubler, one per corner. Lip = 2 x edge distance (edge-distance rule of the doubler/skin laminate), so each screw centre is one edge
    distance from the opening and from the cover edge; the doubler reaches a bond width further under the skin. Ribs are notched and foam
    relieved over the doubler (and drilled for the screw tips); the spar is never touched. If the retention cannot be generated (no rule,
    spar/edge/rib conflict, kernel failure) the cover stays a flush plug and a WARN states why.
Every boolean is done with ONE tool at a time and checked by volume (OCC can silently return garbage otherwise); the retention CAD is
built on copies and only committed when every step succeeded.
Foam method: rib flat patterns (laser DXF) follow the notch and cable holes; foam pockets are a secondary operation after the hot-wire cut.
"""
from __future__ import annotations

import cadquery as cq
import numpy as np
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry import box as sbox

from . import geom
from .components import FACE_AXES, Placement, _cable_axes
from .composite_wing import laminate
from .model import Feature, Finding, GenJoint, GenerationError, GenPart, pilot_hole_mm

CUTTABLE_KINDS = ("skin", "rib", "foam_core")
SPAR_KINDS = ("spar_tube", "spar_web", "spar_cap")
EPS_MM3 = 1e-3
SLIVER_MM3 = 1.0
POCKET_OFFSET_MM = 0.05     # the pocket in parts behind the skin (foam, ribs) is this much larger than the skin opening: identical cut planes in two
                            # touching parts leave coincident faces, and OCC's intersect (the interference check) then drops whole slivers of the
                            # skin/core contact and reports a wrong depth. Well below any process tolerance.


class _NoRetention(Exception):
    """Hatch retention cannot be generated for this placement; the message is the reason shown in the WARN finding."""


def _hatch_rule(rs):
    return next((j for j in rs.joints.joint_types if j.joint_type == "hatch_retention" and j.applies_to == "component_hatch"), None)


def _vol(shape) -> float:
    return shape.Volume() if shape.Solids() else 0.0


def _bb_overlap(bb, lo, hi) -> bool:
    return bb.xmin < hi[0] and bb.xmax > lo[0] and bb.ymin < hi[1] and bb.ymax > lo[1] and bb.zmin < hi[2] and bb.zmax > lo[2]


def _cut_checked(shape, make_tool, what: str):
    """Cut one tool from `shape`, verified by volume (removed == intersection). Returns (new_shape, removed_mm3), or (shape, 0) when
    the tool does not touch it. Retries once with a tool grown by 0.02 mm (moves any coincident faces) before failing loudly."""
    for grow in (0.0, 0.02):
        tool = make_tool(grow)
        v_int = _vol(shape.intersect(tool))
        if v_int <= EPS_MM3:
            return shape, 0.0
        v0 = shape.Volume()
        new = shape.cut(tool)
        v1 = _vol(new)
        if new.isValid() and v1 > 0 and abs((v0 - v1) - v_int) <= max(0.5, 0.02 * v_int) and geom.bbox_inside(geom.exact_bbox(new), geom.exact_bbox(shape)):
            return new, v0 - v1
    raise GenerationError("COMPONENT_CUT_FAILED", f"Cutting {what} failed (the CAD kernel returned an inconsistent result: volume {v0:.1f} -> {v1:.1f} mm3, expected -{v_int:.1f} mm3).",
                          "Move the component slightly (span_frac / chord_frac) and regenerate; report it if it persists.")


def _solidify(shape, part_no: str, findings: list, rule_id: str, version: int):
    """Keep every real piece (drop numerical slivers). A part split in two by a pocket stays one part (a compound) and is reported."""
    sols = [s for s in shape.Solids() if s.Volume() > SLIVER_MM3]
    if not sols:
        raise GenerationError("COMPONENT_CONSUMES_PART", f"The pocket removes all of {part_no}.", "Move the component (span_frac / chord_frac) or use a smaller one.")
    if len(sols) == 1:
        return sols[0]
    findings.append(Finding("component.part_split", "WARN", f"{part_no} is split into {len(sols)} pieces by a component pocket or cable channel; it is kept as one part number.",
                            rule_id, version, part_no, None, "Move the component so the pocket leaves a continuous bridge, or bond the pieces as one."))
    return cq.Compound.makeCompound(sols)


def integrate_components_cf(parts: list[GenPart], mesh, rs, R, info: dict, placements: list[Placement], base_no: str, method: str):
    """Mutates `parts` (cuts the host parts, appends new parts) and `info` (layup, flat patterns). Returns (findings, summary list).
    method: 'composite' or 'foam_plastic'."""
    findings: list[Finding] = []
    summary: list[dict] = []
    foam = method == "foam_plastic"
    skin_t = R.skin.skin_thickness_mm
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    zlo_all = float(mesh.bounds[0][2]) - 5.0
    clr = R.hole_clearance
    edge = R.lh.min_edge_distance_mm                                   # material kept around the spar, from the lightening-hole edge-distance rule
    p0, p1 = np.array(info["axis"][0], float), np.array(info["axis"][1], float)
    tube_keep = R.tube.outer_diameter_mm / 2 + clr + edge

    def tube_xz(y: float):
        t = (y - p0[1]) / (p1[1] - p0[1]) if p1[1] != p0[1] else 0.0
        q = p0 + t * (p1 - p0)
        return float(q[0]), float(q[2])

    web_half = (R.web.cap_width_mm / 2 + edge) if not foam else None

    def web_x(y: float) -> float:
        b = geom.slice_polygon(mesh, min(max(y, y0 + 0.05), y1 - 0.05)).bounds
        return b[0] + R.web.location_pct_chord / 100.0 * (b[2] - b[0])

    lower = next((p for p in parts if p.kind == "skin" and any(f.params.get("side") == "lower" for f in p.features)), None)
    if lower is None:
        raise GenerationError("COMPONENT_NO_LOWER_SKIN", "The design has no lower skin to put the access hatch in.", "Regenerate the design without components and report this.")
    skin_mat = R.skin_mat
    ply = R.proc if not foam else R.comp
    flat_by = {f["part_no"]: f for f in info.get("flat_patterns", [])} if foam else {}
    min_feat = R.sheet.min_feature_size_mm if foam else 0.0
    taken: list[tuple] = []
    taken_d: list[tuple] = []                                          # (x0, x1, y0, y1) of the hatch doublers already placed
    counters: dict[str, int] = {}
    touched: set[str] = set()

    for pl in placements:
        try:
            comp = rs.component(pl.component_id)
        except KeyError:
            raise GenerationError("COMPONENT_UNKNOWN", f"No component '{pl.component_id}' in the rule set.",
                                  f"Known components: {', '.join(sorted(rs.components)) or 'none'}. Add one under config/rules/components.")
        if "wing" not in comp.installable_in_sections:
            raise GenerationError("COMPONENT_NOT_FOR_WING", f"'{comp.id}' is not installable in a wing (allowed: {', '.join(comp.installable_in_sections)}).",
                                  "Choose another component or update installable_in_sections in its rule file.")
        if comp.mounting_pattern.face != "-z":
            raise GenerationError("COMPONENT_MOUNT_FACE", f"'{comp.id}' mounts on face {comp.mounting_pattern.face}; only '-z' (hatch side) is supported for wings right now.",
                                  "Change mounting_pattern.face in the rule file, or install this component differently.")
        if getattr(pl, "retention", "screws") == "snap":
            raise GenerationError("SNAP_FIT_PRINT_ONLY", f"'{pl.label or comp.id}': snap-fit hatch covers (JNT-SNP-001) are generated for printed wings only; {method} hatches use the laminate retention (JNT-HCH-001).",
                                  "Use retention 'screws' or 'auto' for composite and foam+plastic designs.")
        n = counters[comp.id] = counters.get(comp.id, 0) + 1
        tag = f"{comp.component_type[:3].upper()}{n:02d}"
        label = pl.label or f"{comp.display_name} {n}"
        d = comp.dimensions
        Lx, Wy, Hz = (d.width_mm, d.length_mm, d.height_mm) if pl.rotate_90 else (d.length_mm, d.width_mm, d.height_mm)
        margin = comp.keep_out.margin_mm

        # --- position from fractions on the real section
        yc = y0 + pl.span_frac * (y1 - y0)
        poly = geom.slice_polygon(mesh, min(max(yc, y0 + 0.05), y1 - 0.05))
        bx0, _, bx1, _ = poly.bounds
        xc = bx0 + pl.chord_frac * (bx1 - bx0)
        zr = geom.z_range_at_x(poly, xc)
        if zr is None:
            raise GenerationError("COMPONENT_OUTSIDE", f"'{label}': chord fraction {pl.chord_frac:g} at span {yc:.0f} mm is outside the section.", "Pick a chord fraction nearer the middle of the chord.")
        zc = (zr[0] + zr[1]) / 2

        # --- envelope = body + keep-out zones + margin
        def zone_box(zn):
            lo, hi = np.array(zn.min_mm, float), np.array(zn.max_mm, float)
            if pl.rotate_90:
                lo, hi = np.array([lo[1], lo[0], lo[2]]), np.array([hi[1], hi[0], hi[2]])
            return lo, hi
        lo_all, hi_all = np.array([-Lx / 2, -Wy / 2, -Hz / 2]), np.array([Lx / 2, Wy / 2, Hz / 2])
        for zn in comp.keep_out.zones or []:
            lo, hi = zone_box(zn)
            lo_all, hi_all = np.minimum(lo_all, lo), np.maximum(hi_all, hi)
        lo_all, hi_all = lo_all - margin, hi_all + margin
        env = (np.array([xc, yc, zc]) + lo_all, np.array([xc, yc, zc]) + hi_all)
        size = env[1] - env[0]
        if env[0][1] < y0 + 0.5 or env[1][1] > y1 - 0.5:
            raise GenerationError("COMPONENT_OUTSIDE", f"'{label}': the {size[1]:.1f} mm long pocket at span {yc:.0f} mm runs past the root or tip of the panel ({y0:.0f}..{y1:.0f} mm).",
                                  "Move it inboard/outboard with span_frac.")

        # --- fit inside the cavity (inset by the skin) at the start, middle and end of the pocket
        for yy in (env[0][1], yc, env[1][1]):
            inner = geom.inset(geom.slice_polygon(mesh, float(yy)), skin_t, "skin", float(yy))
            if not inner.contains(sbox(env[0][0], env[0][2], env[1][0], env[1][2])):
                zri = geom.z_range_at_x(inner, xc)
                have = (zri[1] - zri[0]) if zri else 0.0
                raise GenerationError(
                    "COMPONENT_DOES_NOT_FIT",
                    f"'{label}' ({comp.id}, {comp.rule_id}) needs a {size[0]:.1f} x {size[1]:.1f} x {size[2]:.1f} mm pocket (body + keep-out + {margin:g} mm margin); "
                    f"at span {yy:.0f} mm, chord x {xc:.0f} mm only about {have:.1f} mm of internal height is available inside the {skin_t:g} mm skins ({R.skin.rule_id}).",
                    "Move it toward the root (thicker section), change chord_frac, rotate it 90 degrees, or use a smaller component.")

        # --- never the spar: tube (+ clearance + edge distance) and, for composite, the rear spar caps/web
        ys_env = np.linspace(env[0][1], env[1][1], 5)
        for yy in ys_env:
            sx, sz = tube_xz(float(yy))
            dx = max(env[0][0] - sx, 0.0, sx - env[1][0])
            dz = max(env[0][2] - sz, 0.0, sz - env[1][2])
            dist = (dx * dx + dz * dz) ** 0.5
            if dist < tube_keep:
                raise GenerationError("COMPONENT_HITS_SPAR", f"'{label}' pocket comes within {dist:.1f} mm of the spar tube axis at y={yy:.0f} mm (needs {tube_keep:.1f} mm: "
                                      f"tube radius {R.tube.outer_diameter_mm / 2:g} ({R.tube.rule_id}) + {clr:g} clearance + {edge:g} mm edge distance ({R.lh.rule_id})).",
                                      f"Move it aft of the spar (chord_frac above about {(sx + tube_keep + size[0] / 2 - bx0) / (bx1 - bx0):.2f}) or forward of it.")
            if web_half is not None:
                wx = web_x(float(yy))
                if env[0][0] < wx + web_half and env[1][0] > wx - web_half:
                    raise GenerationError("COMPONENT_HITS_SPAR", f"'{label}' pocket (x {env[0][0]:.0f}..{env[1][0]:.0f} mm) overlaps the rear spar web/caps at x {wx - web_half:.0f}..{wx + web_half:.0f} mm "
                                          f"(y={yy:.0f} mm; {R.web.cap_width_mm:g} mm caps at {R.web.location_pct_chord:g}% chord, {R.web.rule_id}, + {edge:g} mm edge distance).",
                                          "Move it forward of the rear spar (smaller chord_frac) or aft of it.")
        for e in taken:
            if all(env[0][i] < e[1][i] and env[1][i] > e[0][i] for i in range(3)):
                raise GenerationError("COMPONENTS_COLLIDE", f"'{label}' overlaps another installed component's pocket.", "Change span_frac or chord_frac of one of them.")
        for db in taken_d:
            if env[0][0] < db[1] and env[1][0] > db[0] and env[0][1] < db[3] and env[1][1] > db[2]:
                raise GenerationError("COMPONENTS_COLLIDE", f"'{label}' pocket would cut the hatch doubler of another installed component (x {db[0]:.0f}..{db[1]:.0f}, y {db[2]:.0f}..{db[3]:.0f} mm).",
                                      "Change span_frac or chord_frac of one of them.")
        taken.append(env)

        # --- cable exit and line toward the root, checked before any CAD work
        ce = comp.connector_exit
        nax, sgn = _cable_axes(ce.face)
        ua, va = FACE_AXES[nax]
        local = {"x": 0.0, "y": 0.0, "z": 0.0}
        local[ua], local[va] = ce.u_mm, ce.v_mm
        if pl.rotate_90:
            local["x"], local["y"] = local["y"], local["x"]
        half = {"x": Lx / 2, "y": Wy / 2, "z": Hz / 2}
        local[nax] = half[nax] * (-1 if sgn == "-" else 1)
        ex, ey, ez = xc + local["x"], yc + local["y"], zc + local["z"]
        r_cab = ce.cable_diameter_mm / 2 + clr
        r_ch = max(r_cab, min_feat / 2)                                      # foam: laser holes are at least the sheet rule's minimum feature
        for yy in np.arange(y0, ey, 10.0).tolist() + [ey]:
            yy = float(yy)
            sx, sz = tube_xz(yy)
            dd = ((sx - ex) ** 2 + (sz - ez) ** 2) ** 0.5
            if dd < tube_keep + r_ch:
                raise GenerationError("COMPONENT_CABLE_HITS_SPAR", f"'{label}': the straight cable channel toward the root would come within {dd:.1f} mm of the spar tube axis at y={yy:.0f} mm (needs {tube_keep + r_ch:.1f} mm).",
                                      "Move the component forward or aft of the spar with chord_frac so its cable line clears the spar.")
            if web_half is not None and abs(web_x(yy) - ex) < web_half + r_ch:
                raise GenerationError("COMPONENT_CABLE_HITS_SPAR", f"'{label}': the straight cable channel at x {ex:.0f} mm would cross the rear spar web ({R.web.rule_id}) near y={yy:.0f} mm.",
                                      "Move the component with chord_frac so its cable line stays on one side of the rear spar.")
            inn = geom.inset(geom.slice_polygon(mesh, min(max(yy, y0 + 0.05), y1 - 0.05)), skin_t, "skin", yy)
            if not inn.contains(geom.circle(ex, ez, r_ch + 0.3)):
                raise GenerationError("COMPONENT_CABLE_OUTSIDE", f"'{label}': the straight cable channel ({2 * r_ch:.1f} mm at x {ex:.0f}, z {ez:.1f} mm) would leave the wing interior near y={yy:.0f} mm and cut the skin.",
                                      "Move the component (chord_frac nearer the thickest part of the section) so the cable line stays inside.")

        # --- hatch retention plan (numbers only, before any CAD): rule, fastener, edge distance, spacing, spar, section, other hatches
        # the corner layout first; a layout with a narrower (or shorter) doubler only if the corner one does not fit
        plan, no_ret, tried = None, None, []
        for lay in LAYOUTS:
            try:
                plan = _plan_retention(rs, R, mesh, env, size, xc, zc, skin_t, skin_mat, y0, y1, zlo_all, tube_xz, tube_keep, web_x, web_half, edge, taken, taken_d, label, parts, lay)
                break
            except _NoRetention as e_:
                tried.append((lay, str(e_)))
        if plan is None:
            no_ret = tried[0][1] if len(tried) == 1 else "; ".join(f"{LAYOUT_TEXT[lay].split(' (')[0]}: {msg}" for lay, msg in tried)

        # --- tools (each built on demand; `g` grows it slightly for the retry)
        floor_z = float(env[0][2])

        def col_tool(g):
            return geom.box_at(env[0][0] - g, env[1][0] + g, env[0][1] - g, env[1][1] + g, zlo_all, env[1][2] + g)

        def cover_tool(g):
            return geom.box_at(env[0][0] - g, env[1][0] + g, env[0][1] - g, env[1][1] + g, zlo_all - 1.0, floor_z)

        def chan_tool(r):
            return lambda g: geom.cylinder_y(ex, ez, y0 - 1.0, ey + g, r + g)

        # safety net: the tools must not touch any spar part
        for sp in (p for p in parts if p.kind in SPAR_KINDS):
            for nm, t in (("pocket", col_tool(0.0)), ("cable channel", chan_tool(r_ch)(0.0))):
                tb = t.BoundingBox()
                v = _vol(sp.shape.intersect(t)) if _bb_overlap(sp.shape.BoundingBox(), (tb.xmin, tb.ymin, tb.zmin), (tb.xmax, tb.ymax, tb.zmax)) else 0.0
                if v > EPS_MM3:
                    raise GenerationError("COMPONENT_HITS_SPAR", f"'{label}': the {nm} would cut {sp.part_no} ({sp.name}, {v:.1f} mm3). Spar parts are never cut.",
                                          "Move the component away from the spar with chord_frac / span_frac.")

        # --- hatch cover = lower-skin material inside the opening (taken before the skin is cut)
        lower_before = lower.shape
        cover_shape = lower.shape.intersect(cover_tool(0.0))
        if _vol(cover_shape) <= EPS_MM3:
            raise GenerationError("COMPONENT_NO_HATCH", f"'{label}': no lower skin under the pocket to form the hatch cover.", "Move the component so it sits over the lower skin.")
        cover_shape = geom.largest_solid(cover_shape)
        mp = comp.mounting_pattern
        holes = []
        for h in mp.holes:
            u, v = (h.v_mm, h.u_mm) if pl.rotate_90 else (h.u_mm, h.v_mm)
            holes.append((xc + u, yc + v, h.diameter_mm, h.fastener))
        for (hx, hy, hd, _f) in holes:
            cover_shape, _ = _cut_checked(cover_shape, lambda g, hx=hx, hy=hy, hd=hd: cq.Solid.makeCylinder(hd / 2 + clr + g, 80, cq.Vector(hx, hy, zlo_all), cq.Vector(0, 0, 1)), f"a mounting hole in the hatch cover for '{label}'")
        cover_shape = geom.largest_solid(cover_shape)

        # --- pocket column through every part it intersects (one tool at a time, volume-checked)
        lo_t, hi_t = (env[0][0], env[0][1], zlo_all), (env[1][0], env[1][1], env[1][2])
        pocket_hosts = []
        for p in parts:
            if p.kind not in CUTTABLE_KINDS or p.process == "purchased" or not _bb_overlap(p.shape.BoundingBox(), lo_t, hi_t):
                continue
            off = 0.0 if p is lower else POCKET_OFFSET_MM
            new, removed = _cut_checked(p.shape, lambda g, off=off: col_tool(g + off), f"the pocket for '{label}' from {p.part_no}")
            if removed <= 0:
                continue
            p.shape = _solidify(new, p.part_no, findings, comp.rule_id, comp.version)
            touched.add(p.part_no)
            pocket_hosts.append(p.part_no)
            params = {"component": comp.id, "label": label, "pocket_mm": [round(float(v), 2) for v in size], "margin_mm": margin, "removed_mm3": round(removed, 1)}
            if p is lower:
                params["hatch_opening"] = True
            if foam and p.kind == "foam_core":
                params["secondary_operation"] = "cut the pocket by hand or router after the hot-wire cut"
            p.features.append(Feature("component_pocket", comp.rule_id, comp.version, params, [round(float(xc), 2), round(float(yc), 2), round(float(zc), 2)]))
            fp = flat_by.get(p.part_no)
            if fp is not None:
                o_ = POCKET_OFFSET_MM
                _flat_notch(fp, Polygon([(env[0][0] - o_, -1e4), (env[1][0] + o_, -1e4), (env[1][0] + o_, env[1][2] + o_), (env[0][0] - o_, env[1][2] + o_)]))
        if lower.part_no not in pocket_hosts:
            raise GenerationError("COMPONENT_NO_HATCH", f"'{label}': the pocket did not open the lower skin.", "Move the component so it sits over the lower skin.")

        # --- straight cable channel from the connector exit to the root, through every part it crosses
        through = []
        lo_c, hi_c = (ex - r_ch, y0 - 1.0, ez - r_ch), (ex + r_ch, ey, ez + r_ch)
        for p in sorted(parts, key=lambda q: q.part_no):
            if p.kind not in CUTTABLE_KINDS or p.process == "purchased" or not _bb_overlap(p.shape.BoundingBox(), lo_c, hi_c):
                continue
            new, removed = _cut_checked(p.shape, chan_tool(r_ch), f"the cable channel for '{label}' through {p.part_no}")
            if removed <= 0:
                continue
            p.shape = _solidify(new, p.part_no, findings, comp.rule_id, comp.version)
            touched.add(p.part_no)
            through.append(p.part_no)
            bb = p.shape.BoundingBox()
            p.features.append(Feature("cable_channel", comp.rule_id, comp.version, {"diameter_mm": round(2 * r_ch, 2), "cable_diameter_mm": ce.cable_diameter_mm, "min_bend_radius_mm": ce.min_bend_radius_mm, "for": label},
                                      [round(float(ex), 2), round(float(min(max((bb.ymin + bb.ymax) / 2, y0), ey)), 2), round(float(ez), 2)]))
            fp = flat_by.get(p.part_no)
            if fp is not None:
                _flat_hole(fp, ex, ez, r_ch)
        findings.append(Finding("component.cable_channel", "PASS",
                                f"'{label}': straight {2 * r_ch:.1f} mm cable channel (straight, so the {ce.min_bend_radius_mm:g} mm minimum bend radius is not reached) from the connector exit to the root, through {', '.join(through) or 'no part (open cavity)'}; clear of the spar.",
                                comp.rule_id, comp.version, through[0] if through else lower.part_no, [round(float(ex), 1), round(float(ey), 1), round(float(ez), 1)]))

        # --- hatch retention CAD, built on copies; committed only if every step succeeded, else the cover stays a flush plug (WARN)
        built = None
        if plan is not None:
            try:
                built = _build_retention(plan, parts, lower, lower_before, holes, env, zc, zlo_all, clr, chan_tool(r_ch), mesh, skin_t, label)
            except _NoRetention as e_:
                no_ret = str(e_)
            except GenerationError as e_:
                no_ret = f"the CAD kernel could not build it ({e_.code}: {e_.message})"
        if built is not None:
            jr, rf, ed, lip, t_d = plan["rule"], plan["fastener"], plan["ed"], plan["lip"], plan["t_d"]
            cover_shape = built["cover"]
            lower.shape = _solidify(built["lower"], lower.part_no, findings, jr.rule_id, jr.version)
            cb, db = plan["cbox"], plan["dbox"]
            lower.features.append(Feature("hatch_recess", jr.rule_id, jr.version, {"for": label, "opening_mm": [round(cb[1] - cb[0], 2), round(cb[3] - cb[2], 2)], "lip_mm": round(lip, 2), "lip_x_mm": round(plan["lip_x"], 2), "lip_y_mm": round(plan["lip_y"], 2),
                                                                                  "recess_depth_mm": skin_t, "doubler": f"{base_no}-HDB{tag}"},
                                          [round(float(xc), 2), round(float(yc), 2), round(float(floor_z), 2)]))
            touched.add(lower.part_no)
            relieved = []
            for p, shp, what in built["others"]:
                p.shape = _solidify(shp, p.part_no, findings, jr.rule_id, jr.version)
                touched.add(p.part_no)
                relieved.append(p.part_no)
                prm = {"for": label, "doubler": f"{base_no}-HDB{tag}", "doubler_thickness_mm": t_d, "relief": what}
                if foam and p.kind == "foam_core":
                    prm["secondary_operation"] = "relieve the foam over the doubler and drill the screw-tip holes after the hot-wire cut"
                p.features.append(Feature("hatch_doubler_relief", jr.rule_id, jr.version, prm, [round(float(xc), 2), round(float(yc), 2), round(float(floor_z), 2)]))
                fp = flat_by.get(p.part_no)
                if fp is not None and p.kind == "rib":
                    bb = p.shape.BoundingBox()
                    ym = min(max((bb.ymin + bb.ymax) / 2, y0 + 0.05), y1 - 0.05)
                    innb = geom.inset(geom.slice_polygon(mesh, ym), skin_t + t_d, "hatch doubler", ym)
                    notch = sbox(db[0], -1e4, db[1], zc).difference(innb)
                    if isinstance(notch, MultiPolygon):
                        notch = max(notch.geoms, key=lambda g_: g_.area)
                    _flat_notch(fp, notch)
            dno = f"{base_no}-HDB{tag}"
            dlam = laminate(t_d, ply.ply_thickness_mm, list(ply.ply_angles_deg))
            dmat = plan["dmat"]
            doubler = GenPart(dno, f"Hatch doubler ring for {label}", "hatch_doubler", built["ring"], dmat.id, "composite",
                              features=[Feature("hatch_doubler", jr.rule_id, jr.version, {"for": label, "thickness_mm": t_d, "outer_mm": [round(db[1] - db[0], 2), round(db[3] - db[2], 2)],
                                                                                          "opening_mm": [round(float(size[0]), 2), round(float(size[1]), 2)], "lip_mm": round(lip, 2), "lip_x_mm": round(plan["lip_x"], 2), "lip_y_mm": round(plan["lip_y"], 2), "screw_layout": plan["layout"], "bond_width_mm": plan["bond"],
                                                                                          "bonded_to": lower.part_no, "screws": 4, "tapped": rf.id, "tapped_hole_diameter_mm": pilot_hole_mm(rf, f"'{label}' hatch screws"), "pilot_rule_id": rf.rule_id},
                                                [round(float(xc), 2), round(float(yc), 2), round(float(floor_z), 2)]),
                                        Feature("layup", ply.rule_id, ply.version, {"plies": dlam["plies"], "angles_deg": dlam["angles_deg"]})],
                              material_rule_id=dmat.rule_id)
            parts.append(doubler)
            doubler.joints.append(GenJoint("bonded", lower.part_no, dno, jr.rule_id, jr.version, params={"for": label, "bond_width_mm": plan["bond"]}, method="bond"))
            info["layup"].append({"part_no": dno, "name": doubler.name, "material": dmat.id, "material_rule_id": dmat.rule_id, "process_rule_id": ply.rule_id,
                                  "target_thickness_mm": t_d, "area_mm2_per_ply": round(doubler.shape.Volume() / t_d, 1), **dlam})
            fm_ = rs.material(rf.material)
            # drawn at the tap-drill (thread core) diameter: the thread cut into the doubler is not modelled as an overlap
            screws = cq.Compound.makeCompound([cq.Solid.makeCylinder(pilot_hole_mm(rf, f"'{label}' hatch screws") / 2, rf.length_mm, cq.Vector(px, py, pz), cq.Vector(0, 0, 1)) for px, py, pz in plan["screws"]])
            parts.append(GenPart(f"{base_no}-{tag}-RSC", f"Hatch retention screw {rf.id} for {label}", "fastener", screws, fm_.id, "purchased", qty=4, standard=True,
                                 features=[Feature("fastener", rf.rule_id, rf.version, {"fastener_id": rf.id, "length_mm": rf.length_mm, "count": 4, "role": ("hatch retention, into the captive nuts on " if plan.get("nut") else "hatch retention, tapped into ") + dno})],
                                 mass_kg=rf.mass_g / 1000.0, mass_note=f"Mass from fastener rule {rf.rule_id}", material_rule_id=fm_.rule_id))
            nutp = plan.get("nut")
            if nutp:
                nut_mat = rs.material(rf.material)
                nvol = (3 * 3 ** 0.5 / 8 * (2 * nutp["circ"]) ** 2 - np.pi * (rf.thread_diameter_mm / 2) ** 2) * nutp["t"]          # mm3, hex minus the bore
                nmass_kg = nvol * nut_mat.density_kg_m3 * 1e-9
                nuts_shape = cq.Compound.makeCompound(built["nuts"])
                parts.append(GenPart(f"{base_no}-{tag}-RNT", f"Hatch captive nut {nutp['std']} M{rf.thread_diameter_mm:g} for {label}", "fastener", nuts_shape, nut_mat.id, "purchased", qty=4, standard=True,
                                     features=[Feature("captive_nut", jr.rule_id, jr.version, {"standard": nutp["std"], "thread_diameter_mm": rf.thread_diameter_mm, "across_flats_mm": nutp["af"], "thickness_mm": nutp["t"],
                                                                                           "count": 4, "role": "captive nut bonded to the inner face of " + dno, "standard_note": "generic standard size, PLACEHOLDER"})],
                                     mass_kg=nmass_kg, mass_note=f"Hex nut volume x {nut_mat.id} density ({nut_mat.rule_id}); generic {nutp['std']} size from {jr.rule_id}", material_rule_id=nut_mat.rule_id))
                doubler.joints.append(GenJoint("bonded", dno, f"{base_no}-{tag}-RNT", jr.rule_id, jr.version, params={"for": label, "role": "captive nut bonded on the inner face"}, method="bond"))
                doubler.features[0].params.update({"captive_nut": nutp["std"], "tapped": None, "clearance_hole_diameter_mm": round(rf.thread_diameter_mm + 2 * clr, 2)})
            taken_d.append(db)

        # --- hatch cover part (same laminate as the lower skin)
        cover = GenPart(f"{base_no}-HCH{tag}", f"Access hatch cover for {label}", "hatch_cover", cover_shape, skin_mat.id, "composite",
                        features=[Feature("hatch_cover", comp.rule_id, comp.version, {"for": label, "holes": len(holes), "from": lower.part_no, "thickness_mm": skin_t},
                                          [round(float(xc), 2), round(float(yc), 2), round(float(floor_z), 2)])] +
                                 [Feature("mount_hole", comp.rule_id, comp.version, {"diameter_mm": hd, "fastener": f}, [round(hx, 2), round(hy, 2), round(floor_z, 2)]) for hx, hy, hd, f in holes],
                        material_rule_id=skin_mat.rule_id)
        if built is not None:
            cover.features.append(Feature("hatch_retention", jr.rule_id, jr.version, {"screws": 4, "fastener": rf.id, "flange_mm": [round(plan["lip_x"], 2), round(plan["lip_y"], 2)], "recess_depth_mm": skin_t,
                                                                                      "screw_layout": plan["layout"], "edge_distance_mm": round(plan["e_mm"], 2), "edge_distance_rule": ed.rule_id, "doubler": f"{base_no}-HDB{tag}"},
                                          [round(float(xc), 2), round(float(yc), 2), round(float(floor_z), 2)]))
            cover.features += [Feature("screw_hole", jr.rule_id, jr.version, {"diameter_mm": round(rf.thread_diameter_mm + 2 * clr, 2), "fastener": rf.id}, [round(px, 2), round(py, 2), round(pz, 2)])
                               for px, py, pz in plan["screws"]]
        lam = laminate(skin_t, ply.ply_thickness_mm, list(ply.ply_angles_deg))
        info["layup"].append({"part_no": cover.part_no, "name": cover.name, "material": skin_mat.id, "material_rule_id": skin_mat.rule_id, "process_rule_id": ply.rule_id,
                              "target_thickness_mm": skin_t, "area_mm2_per_ply": round(cover.shape.Volume() / skin_t, 1), **lam})
        cover.features.append(Feature("layup", ply.rule_id, ply.version, {"plies": lam["plies"], "angles_deg": lam["angles_deg"]}))
        parts.append(cover)
        if built is not None:
            cover.joints.append(GenJoint("hatch_screwed", f"{base_no}-HDB{tag}", cover.part_no, jr.rule_id, jr.version, hardware=[f"{base_no}-{tag}-RSC"],
                                         params={"screws": 4, "fastener": rf.id, "for": label, "tapped_into": f"{base_no}-HDB{tag}"}))
        else:
            cover.joints.append(GenJoint("hatch_plug", lower.part_no, cover.part_no, comp.rule_id, comp.version, params={"for": label}))

        # --- the component itself and its screws (purchased)
        body = cq.Workplane("XY").box(Lx, Wy, Hz).translate((xc, yc, zc)).val()
        parts.append(GenPart(f"{base_no}-{tag}", f"{label} ({comp.display_name})", "component", body, "component", "purchased", standard=True,
                             features=[Feature("component", comp.rule_id, comp.version, {"component": comp.id, "mass_g": comp.mass_g, "orientation": "length along X" if not pl.rotate_90 else "length along Y"},
                                               [round(float(xc), 2), round(float(yc), 2), round(float(zc), 2)])],
                             mass_kg=comp.mass_g / 1000.0, mass_note=f"Mass from component rule {comp.rule_id}", material_rule_id=comp.rule_id))
        fids: dict[str, int] = {}
        for *_x, fid in holes:
            fids[fid] = fids.get(fid, 0) + 1
        comp_part = parts[-1]
        comp_part.joints.append(GenJoint("component_in_pocket", lower.part_no, comp_part.part_no, comp.rule_id, comp.version, params={"component": comp.id}))
        if fids:
            comp_part.joints.append(GenJoint("component_screwed", cover.part_no, comp_part.part_no, comp.rule_id, comp.version, hardware=[f"{base_no}-{tag}-SCR"],
                                             params={"fasteners": dict(sorted(fids.items()))}))
        for fid, cnt in fids.items():
            f = rs.fastener(fid)
            fm = rs.material(f.material)
            hx, hy = next((h[0], h[1]) for h in holes if h[3] == fid)
            screw = cq.Solid.makeCylinder(f.thread_diameter_mm / 2, f.length_mm, cq.Vector(hx, hy, zc - Hz / 2 - f.length_mm), cq.Vector(0, 0, 1))
            parts.append(GenPart(f"{base_no}-{tag}-SCR", f"Screw {f.id} for {label}", "fastener", screw, fm.id, "purchased", qty=cnt, standard=True,
                                 features=[Feature("fastener", f.rule_id, f.version, {"fastener_id": f.id, "length_mm": f.length_mm, "count": cnt})],
                                 mass_kg=f.mass_g / 1000.0, mass_note=f"Mass from fastener rule {f.rule_id}", material_rule_id=fm.rule_id))

        seg = 1
        if foam:
            fc = sorted((p for p in parts if p.kind == "foam_core"), key=lambda q: q.part_no)
            seg = next((i for i, q in enumerate(fc, 1) if q.shape.BoundingBox().ymin - 0.01 <= yc <= q.shape.BoundingBox().ymax + 0.01), 0) or 1
        findings.append(Finding("component.pocket", "PASS", f"'{label}' ({comp.id}, {comp.rule_id}) installed at span {yc:.0f} mm, chord {xc:.0f} mm; pocket {size[0]:.1f} x {size[1]:.1f} x {size[2]:.1f} mm "
                                f"incl. keep-out and {margin:g} mm margin, cut from {', '.join(pocket_hosts)}; clear of the spar by at least {tube_keep:.1f} mm from the tube axis.",
                                comp.rule_id, comp.version, lower.part_no, [round(float(xc), 1), round(float(yc), 1), round(float(zc), 1)]))
        if built is not None:
            d_ = rf.thread_diameter_mm
            fl_ = f"{plan['lip_x']:.1f} mm" if plan["lip_x"] == plan["lip_y"] else f"{plan['lip_x']:.1f} mm chordwise sides, {plan['lip_y']:.1f} mm spanwise ends"
            findings.append(Finding("component.hatch_retention", "PASS",
                                    f"'{label}': the hatch cover {cover.part_no} has a flange ({fl_}) sitting flush in a {skin_t:g} mm recess on a bonded {t_d:g} mm {plan['dmat'].id} doubler ring "
                                    f"{base_no}-HDB{tag} ({dlam['plies']} plies, {plan['bond']:g} mm bond under the skin), held by 4 x {rf.id} {('through the doubler into bonded flat captive nuts (generic ' + plan['nut']['std'] + ' size, ' + format(plan['nut']['af'], 'g') + ' mm across flats x ' + format(plan['nut']['t'], 'g') + ' mm, placeholder)') if plan.get('nut') else 'tapped into the doubler'}, {LAYOUT_TEXT[plan['layout']]}; "
                                    f"screw centres {plan['e_mm']:.1f} mm from the opening and from the cover edge = {ed.min_edge_distance_diameters:g} x {d_:g} mm edge distance (rule {ed.rule_id}), "
                                    f"{plan['e_mm'] + plan['bond']:.1f} mm from the doubler edge, screw pitch >= {plan['pitch']:.1f} mm (min spacing {plan['spacing']:.1f} mm)"
                                    f"{'; moved along the side lip: ' + '; '.join(plan['moved']) if plan['moved'] else ''}; doubler clear of the spar"
                                    f"{', ' + ', '.join(relieved) + ' relieved over it' if relieved else ''} (rule {jr.rule_id}). Torque and bond strength are not specified by the rules.",
                                    jr.rule_id, jr.version, cover.part_no, [round(float(xc), 1), round(float(yc), 1), round(float(floor_z), 1)]))
        else:
            hr = _hatch_rule(rs)
            findings.append(Finding("component.hatch_retention", "WARN", f"'{label}': hatch retention could not be generated: {no_ret}. The hatch cover {cover.part_no} is a flush {skin_t:g} mm "
                                    "laminate plug held only by the component screws.", hr.rule_id if hr else comp.rule_id, hr.version if hr else comp.version, cover.part_no, None,
                                    "Move the component (span_frac / chord_frac) so the doubler ring fits, or fix the hatch_retention rule; otherwise bond or tape the cover per your process."))
        if comp.requires_access_hatch:
            findings.append(Finding("component.access", "PASS", f"'{label}' is serviceable through the lower-skin hatch ({cover.part_no}).", comp.rule_id, comp.version, cover.part_no))
        arm = None
        if comp.keep_out.zones:
            zlo_, zhi_ = zone_box(comp.keep_out.zones[0])
            cen = (zlo_ + zhi_) / 2
            arm = [round(float(xc + cen[0]), 2), round(float(yc + cen[1]), 2), round(float(zc + cen[2]), 2)]
        summary.append({"component_id": comp.id, "type": comp.component_type, "arm_point_mm": arm, "label": label, "part_no": f"{base_no}-{tag}", "segment": seg, "span_mm": round(yc, 1),
                        "chord_x_mm": round(float(xc), 1), "mass_g": comp.mass_g, "rule_id": comp.rule_id,
                        "envelope_mm": [[round(float(v), 2) for v in env[0]], [round(float(v), 2) for v in env[1]]], "channel_xy_mm": [round(float(ex), 2), round(float(ey), 2)],
                        "span_frac": pl.span_frac, "chord_frac": pl.chord_frac, "rotate_90": pl.rotate_90})

    # laminated parts that lost material: the ply area follows the cut shape
    by_no = {p.part_no: p for p in parts}
    for e in info["layup"]:
        if e["part_no"] in touched:
            e["area_mm2_per_ply"] = round(by_no[e["part_no"]].shape.Volume() / e["target_thickness_mm"], 1)
    return findings, summary


def _xy_overlap(a, b) -> bool:
    """a, b = (x0, x1, y0, y1)."""
    return a[0] < b[1] and a[1] > b[0] and a[2] < b[3] and a[3] > b[2]


LAYOUTS = ("corners", "spanwise_lips", "chordwise_lips")
LAYOUT_TEXT = {"corners": "one per corner of the opening", "spanwise_lips": "two in each spanwise-end lip (chordwise lips cut to one edge distance to keep the doubler narrow)",
               "chordwise_lips": "two in each chordwise-side lip (spanwise lips cut to one edge distance to keep the doubler short)"}


def _plan_retention(rs, R, mesh, env, size, xc, zc, skin_t, skin_mat, y0, y1, zlo_all, tube_xz, tube_keep, web_x, web_half, edge, taken, taken_d, label, parts=(),
                    layout: str = "corners") -> dict:
    """Numbers for the hatch retention (no CAD). Raises _NoRetention(reason) when it cannot be generated.
    layout: 'corners' (lip = 2 edge distances all round, a screw centred in each corner), 'spanwise_lips' (screws only in the lips at the
    spanwise ends of the opening, at its chordwise edges; the chordwise lips are one edge distance, so the doubler is 2 edge distances
    narrower in chord) or 'chordwise_lips' (the same turned 90 degrees, for a doubler that is too long in span). In every layout each
    screw centre is at least one edge distance from the opening, from the cover edge and (with the bond width) from the doubler edge."""
    jr = _hatch_rule(rs)
    if jr is None:
        raise _NoRetention("the rule set has no hatch_retention joint rule for component_hatch (config/rules/joints.yaml)")
    jp = jr.typed_parameters()
    try:
        rf = rs.fastener(jp.fastener)
    except (KeyError, StopIteration):
        raise _NoRetention(f"fastener '{jp.fastener}' of {jr.rule_id} is not in the fastener library")
    try:
        dmat = rs.material(jp.doubler_material)
    except (KeyError, StopIteration):
        raise _NoRetention(f"doubler material '{jp.doubler_material}' of {jr.rule_id} is not in materials.yaml")
    eds = {e.material: e for e in rs.joints.edge_distance_rules}
    miss = sorted({m for m in (dmat.id, skin_mat.id) if m not in eds})
    if miss:
        raise _NoRetention(f"no edge-distance rule for {', '.join(miss)} in joints.yaml, so the screw positions cannot be set")
    ed = max((eds[dmat.id], eds[skin_mat.id]), key=lambda e: e.min_edge_distance_diameters)
    d = rf.thread_diameter_mm
    e_mm = ed.min_edge_distance_diameters * d
    lip = 2.0 * e_mm                                                   # a lip holding screws: centres at lip/2, one edge distance from the opening and from the cover edge
    lip_x = e_mm if layout == "spanwise_lips" else lip                # chordwise lips (at the fore/aft edges of the opening)
    lip_y = e_mm if layout == "chordwise_lips" else lip               # spanwise lips (at the inboard/outboard edges)
    spacing = max(eds[dmat.id].min_spacing_diameters, eds[skin_mat.id].min_spacing_diameters) * d
    t_d, bond = jp.doubler_thickness_mm, jp.doubler_bond_width_mm
    cbox = (float(env[0][0] - lip_x), float(env[1][0] + lip_x), float(env[0][1] - lip_y), float(env[1][1] + lip_y))
    dbox = (cbox[0] - bond, cbox[1] + bond, cbox[2] - bond, cbox[3] + bond)
    dsz = f"{dbox[1] - dbox[0]:.1f} x {dbox[3] - dbox[2]:.1f} mm"
    if dbox[2] < y0 + 0.5 or dbox[3] > y1 - 0.5:
        raise _NoRetention(f"the {dsz} doubler ring (y {dbox[2]:.0f}..{dbox[3]:.0f} mm) would run past the root or tip of the panel ({y0:.0f}..{y1:.0f} mm)")
    # the doubler lies on the inside of the lower skin; interior must remain above it over the whole footprint
    ztop = -1e9
    for yy in (dbox[2], (dbox[2] + dbox[3]) / 2, dbox[3]):
        sec = geom.slice_polygon(mesh, float(yy))
        try:
            innb = geom.inset(sec, skin_t + t_d, "hatch doubler", float(yy))
        except GenerationError:
            raise _NoRetention(f"the section at y={yy:.0f} mm is too thin for the {skin_t:g} mm skin plus the {t_d:g} mm doubler")
        for xx in (dbox[0], xc, dbox[1]):
            zr = geom.z_range_at_x(innb, float(xx))
            if zr is None or zr[1] - zr[0] < 1.0 or not (zr[0] < zc < zr[1]):
                raise _NoRetention(f"the {dsz} doubler ring (x {dbox[0]:.0f}..{dbox[1]:.0f} mm) would run into the thin leading/trailing-edge region at x {xx:.0f}, y {yy:.0f} mm")
            ztop = max(ztop, zr[0])
    # never the spar: tube (+ clearance + edge distance) and the rear spar web/caps
    for yy in np.linspace(dbox[2], dbox[3], 7):
        sx, sz = tube_xz(float(yy))
        dx = max(dbox[0] - sx, 0.0, sx - dbox[1])
        dz = max(zlo_all - sz, 0.0, sz - ztop)
        dist = (dx * dx + dz * dz) ** 0.5
        if dist < tube_keep:
            raise _NoRetention(f"the {dsz} doubler ring would come within {dist:.2f} mm of the spar tube axis at y={yy:.0f} mm (needs {tube_keep:.2f} mm: tube radius "
                               f"{R.tube.outer_diameter_mm / 2:g} ({R.tube.rule_id}) + clearance + {edge:g} mm edge distance ({R.lh.rule_id}))")
        if web_half is not None:
            wx = web_x(float(yy))
            if dbox[0] < wx + web_half and dbox[1] > wx - web_half:
                raise _NoRetention(f"the {dsz} doubler ring (x {dbox[0]:.0f}..{dbox[1]:.0f} mm) would overlap the rear spar web/caps at x {wx - web_half:.0f}..{wx + web_half:.0f} mm "
                                   f"(y={yy:.0f} mm, {R.web.rule_id})")
    for e in taken[:-1]:
        if _xy_overlap(dbox, (e[0][0], e[1][0], e[0][1], e[1][1])):
            raise _NoRetention("the doubler ring would overlap another installed component's pocket")
    for db in taken_d:
        if _xy_overlap(dbox, db):
            raise _NoRetention("the doubler ring would overlap another component's hatch doubler")
    # screws (see layout); they enter from the outer surface and must stay clear of the upper skin. A screw in a chordwise-side lip that
    # would land on a rib slides along that lip (same x, so still one edge distance from the opening and the cover edge in x, and at least one
    # edge distance from the cover edge in y) to the nearest position clear of every rib.
    ex0, ex1, ey0, ey1 = float(env[0][0]), float(env[1][0]), float(env[0][1]), float(env[1][1])
    if layout == "corners":
        pos, slide = [(ex0 - e_mm, ey0 - e_mm), (ex1 + e_mm, ey0 - e_mm), (ex0 - e_mm, ey1 + e_mm), (ex1 + e_mm, ey1 + e_mm)], True
    elif layout == "spanwise_lips":
        pos, slide = [(ex0, ey0 - e_mm), (ex1, ey0 - e_mm), (ex0, ey1 + e_mm), (ex1, ey1 + e_mm)], False
    else:
        pos, slide = [(ex0 - e_mm, ey0), (ex1 + e_mm, ey0), (ex0 - e_mm, ey1), (ex1 + e_mm, ey1)], True
    nut = None
    if getattr(jp, "nut_across_flats_mm", None) is not None:
        nut = {"af": float(jp.nut_across_flats_mm), "t": float(jp.nut_thickness_mm), "std": jp.nut_standard, "circ": float(jp.nut_across_flats_mm) / 3 ** 0.5}
    rr = max(rf.thread_diameter_mm / 2, nut["circ"] if nut else 0.0) + R.hole_clearance + 0.3
    ribs = [(p.part_no, p.shape.BoundingBox()) for p in parts if p.kind == "rib"]

    def rib_at(px, py):
        return next((no for no, b in ribs if b.xmin < px + rr and b.xmax > px - rr and b.ymin < py + rr and b.ymax > py - rr), None)
    sp, moved = [], []
    for px, py in pos:
        px, py = float(px), float(py)
        hit = rib_at(px, py)
        if hit:
            cands = sorted(np.arange(cbox[2] + e_mm, cbox[3] - e_mm + 1e-9, 0.25).tolist(), key=lambda v: abs(v - py)) if slide else []
            ok = next((v for v in cands if rib_at(px, v) is None and all(((px - qx) ** 2 + (v - qy) ** 2) ** 0.5 >= spacing for qx, qy, _ in sp)), None)
            if ok is None:
                raise _NoRetention(f"the retention screw at x {px:.1f}, y {py:.1f} mm would hit rib {hit}" + (f" and no position along its side lip clears the ribs with {spacing:.1f} mm screw spacing" if slide else ""))
            moved.append(f"x {px:.1f}, y {py:.1f} -> y {ok:.1f} mm to clear {hit}")
            py = float(ok)
        sec = geom.slice_polygon(mesh, py)
        zr = geom.z_range_at_x(sec, px)
        zin = geom.z_range_at_x(geom.inset(sec, skin_t, "skin", py), px)
        if zr is None or zin is None:
            raise _NoRetention(f"a retention screw at x {px:.1f}, y {py:.1f} mm would be outside the section")
        if zr[0] + rf.length_mm > zin[1] - 0.5:
            raise _NoRetention(f"a {rf.length_mm:g} mm {rf.id} retention screw at x {px:.1f}, y {py:.1f} mm would reach the upper skin")
        if nut:
            zd = geom.z_range_at_x(geom.inset(sec, skin_t + t_d, "hatch doubler", py), px)
            zd = (_nut_base_z(sec, skin_t + t_d, px, py, nut["circ"]),) if zd is not None else None
            if zd is None or zd[0] is None or zd[0] + nut["t"] > zin[1] - 0.5:
                raise _NoRetention(f"the {nut['t']:g} mm captive nut at x {px:.1f}, y {py:.1f} mm would reach the upper skin")
            if zr[0] + rf.length_mm < zd[0] + nut["t"] + 0.5:
                raise _NoRetention(f"the {rf.length_mm:g} mm {rf.id} screw at x {px:.1f}, y {py:.1f} mm would not reach through the doubler and the {nut['t']:g} mm nut")
        sp.append((px, py, float(zr[0])))
    pitch = min(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for i, a in enumerate(sp) for b in sp[i + 1:])
    if pitch < spacing:
        raise _NoRetention(f"the retention screws would be only {pitch:.1f} mm apart (minimum spacing {spacing:.1f} mm, {ed.rule_id})")
    return {"rule": jr, "fastener": rf, "dmat": dmat, "ed": ed, "lip": lip, "lip_x": lip_x, "lip_y": lip_y, "e_mm": e_mm, "layout": layout, "t_d": t_d, "bond": bond, "cbox": cbox, "dbox": dbox, "screws": sp, "nut": nut,
            "spacing": spacing, "pitch": pitch, "moved": moved}


def _nut_base_z(sec, offset_mm, px, py, circ):
    """Height of the flat underside of a captive nut: the highest point of the doubler's inner face under the nut footprint (so the nut never
    overlaps the doubler on the curved skin; the small gap is the bond line)."""
    inner = geom.inset(sec, offset_mm, "hatch doubler", py)
    zs = [geom.z_range_at_x(inner, px + d) for d in (-circ, 0.0, circ)]
    return None if any(z is None for z in zs) else float(max(z[0] for z in zs))


def _build_retention(plan, parts, lower, lower_before, holes, env, zc, zlo_all, clr, chan, mesh, skin_t, label) -> dict:
    """CAD for the retention, on copies only. Returns new shapes {ring, cover, lower, others[(part, shape, what)]}; raises _NoRetention or
    GenerationError (kernel failure). Every cut is one tool at a time and volume-checked (_cut_checked)."""
    cb, db, t_d, rf = plan["cbox"], plan["dbox"], plan["t_d"], plan["fastener"]
    r = pilot_hole_mm(rf, f"'{label}' hatch screws") / 2                   # tap-drill hole from the fastener rule
    Z = cq.Vector(0, 0, 1)
    ym0, ym1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    ys = sorted({min(max(v, ym0 + 0.05), ym1 - 0.05) for v in (db[2] - 1.0, (db[2] + db[3]) / 2, db[3] + 1.0)})
    loft_a = geom.loft_polygons([(y, geom.inset(geom.slice_polygon(mesh, y), skin_t, "skin", y)) for y in ys], 160)                 # inner skin surface
    loft_b = geom.loft_polygons([(y, geom.inset(geom.slice_polygon(mesh, y), skin_t + t_d, "hatch doubler", y)) for y in ys], 160)  # doubler inner surface
    # doubler ring = (inside the skin) - (inside the doubler surface) within the footprint, minus the opening and the screw holes (tap drill from the fastener rule)
    d_full = loft_a.intersect(geom.box_at(db[0], db[1], db[2], db[3], zlo_all, zc))
    if _vol(d_full) <= EPS_MM3:
        raise _NoRetention("the doubler footprint does not meet the lower skin")
    ring, _ = _cut_checked(geom.largest_solid(d_full), lambda g: loft_b, f"the doubler for '{label}'")
    ring = geom.largest_solid(ring)
    nominal = (db[1] - db[0]) * (db[3] - db[2]) * t_d
    if not (0.7 * nominal < ring.Volume() < 1.5 * nominal):
        raise _NoRetention(f"the doubler came out at {ring.Volume():.0f} mm3 instead of about {nominal:.0f} mm3")
    ring, _ = _cut_checked(ring, lambda g: geom.box_at(env[0][0] - g, env[1][0] + g, env[0][1] - g, env[1][1] + g, zlo_all - 1.0, zc + 1.0), f"the hatch opening from the doubler for '{label}'")
    ring, _ = _cut_checked(ring, chan, f"the cable channel through the doubler for '{label}'")
    nut = plan.get("nut")
    r_d = (rf.thread_diameter_mm / 2 + clr) if nut else r                    # a captive nut: the screw passes through the doubler (clearance), else it is tapped into it
    for px, py, pz in plan["screws"]:
        ring, rem = _cut_checked(ring, lambda g, px=px, py=py, pz=pz: cq.Solid.makeCylinder(r_d + g, rf.length_mm + 2.0, cq.Vector(px, py, pz - 1.0), Z), f"a tapped hole in the doubler for '{label}'")
        if rem <= 0:
            raise _NoRetention(f"the retention screw at x {px:.1f}, y {py:.1f} mm misses the doubler")
    sols = [s for s in ring.Solids() if s.Volume() > SLIVER_MM3]
    if len(sols) != 1:
        raise _NoRetention(f"the doubler ring would be split into {len(sols)} pieces (by the cable channel)")
    ring = sols[0]
    # cover = lower-skin laminate over the opening + lip (the flange), with the component mounting holes and the screw clearance holes
    cov = lower_before.intersect(geom.box_at(cb[0], cb[1], cb[2], cb[3], zlo_all - 1.0, zc))
    if _vol(cov) <= EPS_MM3:
        raise _NoRetention("no lower skin under the cover footprint")
    cov = geom.largest_solid(cov)
    for (hx, hy, hd, _f) in holes:
        cov, _ = _cut_checked(cov, lambda g, hx=hx, hy=hy, hd=hd: cq.Solid.makeCylinder(hd / 2 + clr + g, 80, cq.Vector(hx, hy, zlo_all), Z), f"a mounting hole in the hatch cover for '{label}'")
    for px, py, pz in plan["screws"]:
        cov, rem = _cut_checked(cov, lambda g, px=px, py=py: cq.Solid.makeCylinder(r + clr + g, zc - zlo_all, cq.Vector(px, py, zlo_all), Z), f"a screw hole in the hatch cover for '{label}'")
        if rem <= 0:
            raise _NoRetention(f"the retention screw at x {px:.1f}, y {py:.1f} mm misses the cover flange")
    cov = geom.largest_solid(cov)
    # lower skin: the opening grows to the cover outline (the skin-thick recess the flange sits in, on the doubler)
    low, rem = _cut_checked(lower.shape, lambda g: geom.box_at(cb[0] - g, cb[1] + g, cb[2] - g, cb[3] + g, zlo_all - 1.0, zc), f"the hatch recess from {lower.part_no}")
    if rem <= 0:
        raise _NoRetention("the recess does not reach the lower skin")
    # relief for the doubler (everything below the doubler's inner surface in its footprint) and the screw tips, never the spar
    relief = geom.box_at(db[0], db[1], db[2], db[3], zlo_all - 1.0, zc)
    relief, _ = _cut_checked(relief, lambda g: loft_b, f"the doubler relief for '{label}'")
    relief = geom.largest_solid(relief)
    r_tip = max(r, nut["circ"] if nut else 0.0) + clr                      # the nut pocket (circumscribed circle) is relieved with the screw tip
    tips = [(px, py, cq.Solid.makeCylinder(r_tip, rf.length_mm + 1.5, cq.Vector(px, py, pz - 1.0), Z)) for px, py, pz in plan["screws"]]
    nuts = []
    if nut:
        for px, py, pz in plan["screws"]:
            sec = geom.slice_polygon(mesh, py)
            zb = _nut_base_z(sec, skin_t + t_d, px, py, nut["circ"])
            if zb is None:
                raise _NoRetention(f"no doubler inner face under the captive nut at x {px:.1f}, y {py:.1f} mm")
            zd = (zb,)
            hexs = cq.Workplane("XY").workplane(offset=float(zd[0])).center(px, py).polygon(6, 2 * nut["circ"]).extrude(nut["t"]).val()
            hexs = hexs.cut(cq.Solid.makeCylinder(rf.thread_diameter_mm / 2, nut["t"] + 2.0, cq.Vector(px, py, float(zd[0]) - 1.0), Z))
            nuts.append(hexs)
    for sp_ in (p for p in parts if p.kind in SPAR_KINDS):
        for nm, t in [("doubler", relief)] + [(f"retention screw at x {px:.1f}, y {py:.1f} mm", t) for px, py, t in tips]:
            if _vol(sp_.shape.intersect(t)) > EPS_MM3:
                raise _NoRetention(f"the {nm} would cut {sp_.part_no} ({sp_.name}); spar parts are never cut")
    others = []
    for p in parts:
        if p.kind not in CUTTABLE_KINDS or p is lower or p.process == "purchased":
            continue
        shp, what = p.shape, []
        rb = relief.BoundingBox()
        if _bb_overlap(shp.BoundingBox(), (rb.xmin, rb.ymin, rb.zmin), (rb.xmax, rb.ymax, rb.zmax)):
            shp, rem = _cut_checked(shp, lambda g: relief, f"the doubler relief from {p.part_no}")
            if rem > 0:
                what.append("notched over the doubler" if p.kind == "rib" else "relieved over the doubler")
        for px, py, t in tips:
            tb = t.BoundingBox()
            if not _bb_overlap(shp.BoundingBox(), (tb.xmin, tb.ymin, tb.zmin), (tb.xmax, tb.ymax, tb.zmax)) or _vol(shp.intersect(t)) <= EPS_MM3:
                continue
            if p.kind == "rib":
                raise _NoRetention(f"the retention screw at x {px:.1f}, y {py:.1f} mm would hit rib {p.part_no}")
            shp, rem = _cut_checked(shp, lambda g, t=t: t, f"a screw-tip hole in {p.part_no}")
            if rem > 0 and "screw-tip holes" not in what:
                what.append("screw-tip holes")
        if what:
            others.append((p, shp, ", ".join(what)))
    return {"ring": ring, "cover": cov, "lower": low, "others": others, "nuts": nuts}


def _flat_notch(fp: dict, notch: Polygon) -> None:
    """Laser flat pattern of a plywood rib: remove the pocket notch from the outline (holes it reaches merge into the outline)."""
    outline = Polygon(fp["outline"]).difference(notch)
    keep = []
    for (cx, cz, r) in fp["holes"]:
        c = geom.circle(cx, cz, r)
        if c.intersects(notch):
            outline = outline.difference(c)
        else:
            keep.append([cx, cz, r])
    if isinstance(outline, MultiPolygon):
        outline = max(outline.geoms, key=lambda g: g.area)
    fp["outline"] = [[round(x, 4), round(z, 4)] for x, z in outline.exterior.coords]
    fp["holes"] = keep


def _flat_hole(fp: dict, x: float, z: float, r: float) -> None:
    outline = Polygon(fp["outline"])
    if outline.buffer(-0.3).contains(geom.circle(x, z, r)):
        fp["holes"].append([round(x, 4), round(z, 4), round(r, 4)])
    else:
        o = outline.difference(geom.circle(x, z, r))
        if isinstance(o, MultiPolygon):
            o = max(o.geoms, key=lambda g: g.area)
        fp["outline"] = [[round(a, 4), round(b, 4)] for a, b in o.exterior.coords]
