"""The printed canopy / hatch: a cover plate and a rim frame ring, every latch / opening / sealing option of canopy.yaml selectable, and a cut-out template.

The fuselage is never cut: the frame ring is a separate printed part that the user bonds / screws under the skin, and the template marks where to cut. The cover
follows the outer surface profile of the host at the opening (sampled at BGN-CAN-001 surface_samples_count stations across Y); a box host is flat.
Latch feature sizes derive from the single dimension each CNP-LAT rule gives (receiver, throw, engagement, magnet, fastener, snap rule): the real hardware is the
engineers' choice, so hardware is listed in the BOM as purchased rows and unknown masses stay null.
"""
from __future__ import annotations

import numpy as np

from dronecad.generate.model import Finding, GenPart

from . import BayError, geo, snap
from .bay import Out, F, feat, _buy
from .geo import box, cut, cyl, fuse, rounded_rect_prism

SIDES = ("front", "rear", "port", "starboard")


def options_catalogue(rs) -> dict:
    cn = rs.canopy
    return {"opening_styles": [{"id": o.id, "label": o.label, "enabled": o.enabled, "effect_note": o.effect_note} for o in cn.options.opening_styles],
            "sealing": [{"id": o.id, "label": o.label, "enabled": o.enabled, "effect_note": o.effect_note} for o in cn.options.sealing],
            "latch_types": [{"id": l.latch_type, "rule_id": l.rule_id, "label": l.label, "enabled": l.enabled, "hardware_mass_g": l.hardware_mass_g} for l in cn.latch_types],
            "hinge_sides": [{"id": s.id, "enabled": s.enabled} for s in cn.hinge.sides], "swap_directions_allowed": list(cn.opening.swap_directions_allowed),
            "generated_swap_directions": ["top"], "rule_ids": [cn.opening.rule_id, cn.rim.rule_id, cn.canopy.rule_id, cn.hinge.rule_id, cn.seal.rule_id, cn.integration.rule_id]}


def parse_options(rs, raw: dict | None) -> dict:
    cn = rs.canopy
    raw = dict(raw or {})
    extra = sorted(set(raw) - {"latch_type", "opening_style", "hinge_side", "sealing", "swap_direction", "opening_length_mm", "opening_width_mm"})
    if extra:
        raise BayError("CANOPY_INPUT_INVALID", f"Unknown canopy option(s): {', '.join(extra)}.", "Allowed: latch_type, opening_style, hinge_side, sealing, swap_direction, opening_length_mm, opening_width_mm.", 422)

    def pick(key, items, idf, what):
        enabled = [i for i in items if i.enabled]
        v = raw.get(key)
        if v is None:
            if not enabled:
                raise BayError("CANOPY_OPTION_DISABLED", f"Every {what} option is disabled in canopy.yaml.", "Enable one through the rule approval flow.", 409)
            return idf(enabled[0])
        it = next((i for i in items if idf(i) == v), None)
        if it is None:
            raise BayError("CANOPY_OPTION_INVALID", f"{what} '{v}' is not defined in canopy.yaml.", f"Choose one of: {', '.join(idf(i) for i in items)}.", 422)
        if not it.enabled:
            raise BayError("CANOPY_OPTION_DISABLED", f"{what} '{v}' is disabled in canopy.yaml (enabled: false).", f"Enabled: {', '.join(idf(i) for i in enabled)}.", 409)
        return v
    out = {"latch_type": pick("latch_type", cn.latch_types, lambda i: i.latch_type, "latch type"),
           "opening_style": pick("opening_style", cn.options.opening_styles, lambda i: i.id, "opening style"),
           "sealing": pick("sealing", cn.options.sealing, lambda i: i.id, "sealing option")}
    hs = raw.get("hinge_side")
    if out["opening_style"] == "hinged":
        hs = pick("hinge_side", [type("S", (), {"id": s.id, "enabled": s.enabled}) for s in cn.hinge.sides], lambda i: i.id, "hinge side") if hs is not None else \
            next((s.id for s in cn.hinge.sides if s.enabled), None)
        if hs is None:
            raise BayError("CANOPY_OPTION_DISABLED", "Every hinge side is disabled in canopy.yaml.", "Enable one through the rule approval flow.", 409)
    elif hs is not None:
        raise BayError("CANOPY_INPUT_INVALID", "hinge_side is only valid for opening_style 'hinged'.", "Remove hinge_side or choose the hinged opening style.", 422)
    out["hinge_side"] = hs
    sd = raw.get("swap_direction") or "top"
    if sd != "top":
        raise BayError("CANOPY_DIRECTION_NOT_GENERATED", f"Swap direction '{sd}' is checked by the bay check but not generated: the printed canopy opens on top.",
                       "Choose swap_direction 'top'; side and rear openings are not generated in this version.", 422)
    out["swap_direction"] = "top"
    for k in ("opening_length_mm", "opening_width_mm"):
        v = raw.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 or v > 5000):
            raise BayError("CANOPY_INPUT_INVALID", f"{k} must be a number > 0 and <= 5000 (mm).", "Type the opening size in millimetres, e.g. 150.", 422)
        out[k] = None if v is None else float(v)
    if (out["opening_length_mm"] is None) != (out["opening_width_mm"] is None):
        raise BayError("CANOPY_INPUT_INVALID", "Give both opening_length_mm and opening_width_mm, or neither (then the required opening is used).", "Fill in both fields or clear both.", 422)
    return out


def top_profile(host, cx: float, y0: float, y1: float, n: int) -> tuple[list[tuple[float, float]], str]:
    """Outer top surface z at n stations across Y [y0, y1] at X = cx. A box host is flat at its top + skin wall; a mesh host is sampled from its section."""
    ys = [y0 + (y1 - y0) * i / (n - 1) for i in range(n)]
    if hasattr(host, "hi"):                                              # BoxHost
        z = host.hi[2] + (host.wall_mm or 0.0)
        note = (f"flat at z = {z:g} mm (box host top {host.hi[2]:g} + skin wall {host.wall_mm or 0:g} mm)" if host.wall_mm else
                f"flat at z = {z:g} mm (the typed interior box top; the skin thickness is unknown, so the cover may sit this much too low)")
        return [(y, z) for y in ys], note
    import shapely.geometry as sg
    from dronecad.bay.clearance import _rings_to_geom
    sl = host.mesh.section(plane_origin=[cx, 0.0, 0.0], plane_normal=[1.0, 0.0, 0.0])
    if sl is None:
        raise BayError("CANOPY_OPENING_OUTSIDE_HOST", f"The host has no section at X = {cx:g} mm.", "Move the bay inside the host's X range.", 422)
    g = _rings_to_geom([np.asarray(d)[:, 1:3] for d in sl.discrete])
    out = []
    for y in ys:
        inter = g.intersection(sg.LineString([(y, -1e5), (y, 1e5)]))
        if inter.is_empty:
            raise BayError("CANOPY_OPENING_OUTSIDE_HOST", f"The host surface does not cover the canopy opening at y = {y:.1f} mm (X = {cx:g} mm).", "Make the opening narrower or move the bay.", 422)
        out.append((y, float(inter.bounds[3])))
    return out, f"sampled from the host outer surface at X = {cx:g} mm, {n} stations across Y"


def build_canopy(res: dict, host, rs, mat, set_no: str, copt: dict) -> Out:
    out = Out()
    cn, bf = rs.canopy, rs.bay_generator
    bc, wn = bf.canopy, bf.window
    proc = rs.process("print")
    mw = proc.min_wall_thickness_mm
    cres = res.get("canopy")
    if cres is None:
        raise BayError("CANOPY_NOT_CHECKED", "The bay check result carries no canopy opening.", "Internal error: the generator asks the bay check for the canopy opening.", 500)
    env = res["envelope"]
    body = env["swept"]["body"] if env["swept"] else env["body"]
    req_l, req_w = cres["required_mm"]
    L, W = max(req_l, copt["opening_length_mm"] or 0.0), max(req_w, copt["opening_width_mm"] or 0.0)
    if copt["opening_length_mm"] is not None and (copt["opening_length_mm"] < req_l - 1e-9 or copt["opening_width_mm"] < req_w - 1e-9):
        raise BayError("CANOPY_OPENING_TOO_SMALL", f"The given opening {copt['opening_length_mm']:g} x {copt['opening_width_mm']:g} mm is smaller than the required {req_l:g} x {req_w:g} mm ({cn.opening.rule_id}).",
                       "Give a larger opening or leave it out to use the required size.", 422)
    cx, cy = (body["min"][0] + body["max"][0]) / 2, env["position_mm"][1]
    no = f"{bf.numbering.canopy_code}-{set_no}"
    rim, cc, sl = cn.rim, cn.canopy, cn.seal
    gasket = copt["sealing"] == "gasket_groove"
    ledge = max(rim.ledge_width_mm, sl.groove_width_mm + 2 * mw) if gasket else rim.ledge_width_mm
    t_ring = max(rim.edge_frame_thickness_mm, sl.groove_depth_mm + mw) if gasket else rim.edge_frame_thickness_mm
    t_c = cc.thickness_print_mm
    fit = cc.fit_clearance_mm
    r = cn.opening.corner_radius_mm
    fw = bc.frame_flange_width_mm
    if gasket and (ledge > rim.ledge_width_mm + 1e-9 or t_ring > rim.edge_frame_thickness_mm + 1e-9):
        F(out, "canopy.gasket_geometry", "INFO", f"Gasket groove: the ledge is widened from {rim.ledge_width_mm:g} to {ledge:g} mm and the frame thickened from {rim.edge_frame_thickness_mm:g} to {t_ring:g} mm so the "
          f"{sl.groove_width_mm:g} x {sl.groove_depth_mm:g} mm groove keeps the minimum print wall {mw:g} mm on both sides.", sl.rule_id, sl.version, f"{no}-FRM")
    if 2 * ledge >= min(L, W) or 2 * r >= min(L, W):
        raise BayError("CANOPY_OPENING_TOO_SMALL", f"The opening {L:g} x {W:g} mm is too small for the ledge ({ledge:g} mm) and corner radius ({r:g} mm).", "Enlarge the opening or lower the rim rule values.", 422)
    n = bc.surface_samples_count
    pad = fw + 2.0
    prof, pnote = top_profile(host, cx, cy - W / 2 - pad, cy + W / 2 + pad, n)
    ys = np.array([p[0] for p in prof])
    zs = np.array([p[1] for p in prof])
    zt = lambda y: float(np.interp(y, ys, zs))
    ring_top = lambda y: zt(y) - rim.ledge_depth_mm
    step = rim.ledge_depth_mm - t_c
    zlo, zhi = float(zs.min()) - 100.0, float(zs.max()) + 100.0

    def slab(thickness, top_off, x0, x1):
        """Surface-following slab: top = skin - top_off, thickness below it, extruded along X."""
        pts = [(y, z - top_off) for y, z in prof] + [(y, z - top_off - thickness) for y, z in reversed(prof)]
        return geo.prism_yz(pts, x0, x1)

    xa, xb = cx - L / 2 - pad, cx + L / 2 + pad
    # --- cover
    cov = slab(t_c, rim.ledge_depth_mm - t_c, xa, xb).intersect(rounded_rect_prism(cx, cy, L - 2 * fit, W - 2 * fit, max(r - fit, 0.0), zlo, zhi))
    cover = GenPart(f"{no}-CVR", "Canopy cover (printed)", "canopy_cover", cov, mat.id, "print")
    feat(cover, "canopy_cover", cc, opening_mm=[L, W], thickness_mm=t_c, fit_clearance_mm=fit)
    # --- frame ring
    outer = rounded_rect_prism(cx, cy, L + 2 * fw, W + 2 * fw, r + fw, zlo, zhi)
    inner = rounded_rect_prism(cx, cy, L - 2 * ledge, W - 2 * ledge, max(r - ledge, 0.0), zlo, zhi)
    ring = slab(t_ring, rim.ledge_depth_mm, xa, xb).intersect(outer).cut(inner)
    frame = GenPart(f"{no}-FRM", "Canopy rim frame ring (printed)", "canopy_frame", ring, mat.id, "print")
    feat(frame, "rim_ledge", rim, ledge_width_mm=ledge, ledge_depth_mm=rim.ledge_depth_mm, thickness_mm=t_ring, flange_mm=fw)
    F(out, "canopy.opening", "PASS", f"Opening {L:g} x {W:g} mm (required {req_l:g} x {req_w:g} mm, {cn.opening.rule_id}), corner radius {r:g} mm, centred at X {cx:.1f}, Y {cy:.1f} mm over the bay; cover surface {pnote}.",
      cn.opening.rule_id, cn.opening.version, cover.part_no)
    if step > rim.flush_step_mm + 1e-9:
        F(out, "canopy.flush_step", "WARN", f"The cover sits {step:g} mm below the skin (ledge depth {rim.ledge_depth_mm:g} - cover {t_c:g} mm); {rim.rule_id} flush_step_mm allows {rim.flush_step_mm:g} mm.", rim.rule_id, rim.version,
          cover.part_no, "Reduce ledge_depth_mm or thicken the cover through the rule approval flow.")
    else:
        F(out, "canopy.flush_step", "PASS", f"Cover step {step:g} mm is within the flush step {rim.flush_step_mm:g} mm ({rim.rule_id}).", rim.rule_id, rim.version, cover.part_no)

    # --- edge geometry helpers: (point on the edge line, outward unit vector, along unit vector)
    def edge(side):
        return {"front": ((cx - L / 2, cy), (-1, 0), (0, 1)), "rear": ((cx + L / 2, cy), (1, 0), (0, 1)),
                "port": ((cx, cy - W / 2), (0, -1), (1, 0)), "starboard": ((cx, cy + W / 2), (0, 1), (1, 0))}[side]

    def at(side, along=0.0, inset=0.0):
        p, o, a = edge(side)
        return (p[0] + a[0] * along - o[0] * inset, p[1] + a[1] * along - o[1] * inset)
    span = {"front": W, "rear": W, "port": L, "starboard": L}
    hinge_side = copt["hinge_side"]
    free_side = {"front": "rear", "rear": "front", "port": "starboard", "starboard": "port"}[hinge_side] if hinge_side else "front"
    lat = next(l for l in cn.latch_types if l.latch_type == copt["latch_type"])
    fa = rs.fastener
    band = ledge / 2
    ear_z = lambda y: ring_top(y)
    cover_bot = lambda y: ring_top(y)

    def add_ear(ringshape, px, py, dia, down):
        """A round pad under the ring where a hardware feature is bigger than the ledge band (extends into the opening, below the cover)."""
        z1 = ear_z(py)
        return fuse(ringshape, cyl([px, py, z1 - max(t_ring, down)], 2, dia + 2 * mw, max(t_ring, down)))

    cshape, rshape = cover.shape, frame.shape
    # latch points sit in the middle of the ledge band, inside the edge line
    def band_pt(side, along):
        return at(side, along, band)
    if copt["opening_style"] == "removable":
        lpts = [band_pt("front", 0.0), band_pt("rear", 0.0)]
        cpts = [band_pt("front", -W / 2 + 2.5 * ledge), band_pt("front", W / 2 - 2.5 * ledge), band_pt("rear", -W / 2 + 2.5 * ledge), band_pt("rear", W / 2 - 2.5 * ledge)]
    else:
        lpts = [band_pt(free_side, -span[free_side] / 4), band_pt(free_side, span[free_side] / 4)]
        cpts = [band_pt(free_side, -span[free_side] / 2 + 2.5 * ledge), band_pt(free_side, span[free_side] / 2 - 2.5 * ledge),
                band_pt(hinge_side, -span[hinge_side] / 2 + 2.5 * ledge), band_pt(hinge_side, span[hinge_side] / 2 - 2.5 * ledge)]
    hw_part_no = f"{no}-LAT"
    hw_note = f"latch hardware {lat.label} ({lat.rule_id}); mass from the rule"
    tcov_bot = lambda y: cover_bot(y)

    if lat.latch_type == "magnet_pin":
        md = lat.magnet_diameter_mm + 2 * lat.pocket_clearance_mm
        depth_r, depth_c = t_ring - mw, t_c - mw
        for i, (px, py) in enumerate(lpts[: lat.magnet_count]):
            rshape = add_ear(rshape, px, py, md, t_ring)
            rshape = cut(rshape, cyl([px, py, ear_z(py) - depth_r], 2, md, depth_r + 0.1))
            cshape = cut(cshape, cyl([px, py, tcov_bot(py) - 0.1], 2, md, depth_c + 0.1))
            # peg beside each magnet, along the edge
            dx, dy = ((0.0, 1.0) if copt["opening_style"] == "removable" or free_side in ("front", "rear") else (1.0, 0.0))
            qx, qy = px + dx * (md / 2 + lat.peg_diameter_mm + 2), py + dy * (md / 2 + lat.peg_diameter_mm + 2)
            pd = lat.peg_diameter_mm
            rshape = add_ear(rshape, qx, qy, pd + 2 * lat.pocket_clearance_mm, t_ring)
            rshape = cut(rshape, cyl([qx, qy, ear_z(qy) - (t_ring - mw)], 2, pd + 2 * lat.pocket_clearance_mm, t_ring - mw + 0.1))
            cshape = fuse(cshape, cyl([qx, qy, tcov_bot(qy) - (t_ring - mw)], 2, pd, t_ring - mw + 0.1))
        feat(cover, "magnet_pin_latch", lat, count=min(lat.magnet_count, len(lpts)), magnet_diameter_mm=lat.magnet_diameter_mm, peg_diameter_mm=lat.peg_diameter_mm)
        out.bom.append(_buy(f"{no}-MAG", f"Magnet dia {lat.magnet_diameter_mm:g} mm", lat.magnet_count, None, "magnet thickness, grade and mass are not in the rules", lat.rule_id))
        F(out, "canopy.magnet_depth", "WARN", f"The magnet thickness is not in canopy.yaml: the pockets are {depth_c:g} mm deep in the cover and {depth_r:g} mm in the frame, limited by the minimum print wall {mw:g} mm.",
          lat.rule_id, lat.version, cover.part_no, "Measure the magnets you will use and add the thickness to the rule through the rule approval flow; the pocket depth then follows.")
    elif lat.latch_type == "quarter_turn":
        d = lat.quarter_turn_receiver_mm
        for px, py in lpts:
            rshape = add_ear(rshape, px, py, d, t_ring)
            rshape = cut(rshape, cyl([px, py, ear_z(py) - (t_ring - mw)], 2, d, t_ring - mw + 0.1))
            cshape = cut(cshape, cyl([px, py, tcov_bot(py) - 0.1], 2, d, t_c + step + 1.0))
        feat(cover, "quarter_turn_latch", lat, count=len(lpts), receiver_diameter_mm=d)
        out.bom.append(_buy(hw_part_no, f"Quarter-turn latch ({lat.label})", len(lpts), lat.hardware_mass_g, hw_note, lat.rule_id))
    elif lat.latch_type == "cam":
        th = lat.cam_throw_mm
        for px, py in lpts:
            cshape = cut(cshape, box([px - 2 * th, py - th / 2, tcov_bot(py) - 0.1], [px + 2 * th, py + th / 2, tcov_bot(py) + t_c + 1.0]))
            rshape = add_ear(rshape, px, py, 2 * th, t_ring)
        feat(cover, "cam_latch", lat, count=len(lpts), throw_mm=th)
        out.bom.append(_buy(hw_part_no, f"Cam latch ({lat.label})", len(lpts), lat.hardware_mass_g, hw_note, lat.rule_id))
    elif lat.latch_type == "hook":
        e = lat.hook_engagement_mm
        for px, py in lpts:
            tabw = 2 * e
            sx = 1 if free_side in ("front", "rear") else 0
            tx0, tx1 = (px - t_c / 2, px + t_c / 2) if sx else (px - tabw / 2, px + tabw / 2)
            ty0, ty1 = (py - tabw / 2, py + tabw / 2) if sx else (py - t_c / 2, py + t_c / 2)
            cshape = fuse(cshape, box([tx0, ty0, tcov_bot(py) - e], [tx1, ty1, tcov_bot(py) + 0.2]))
            sw = (t_c + 2 * fit, tabw + 2 * fit) if sx else (tabw + 2 * fit, t_c + 2 * fit)
            rshape = cut(rshape, box([px - sw[0] / 2, py - sw[1] / 2, ear_z(py) - t_ring - 1], [px + sw[0] / 2, py + sw[1] / 2, ear_z(py) + 1]))
        feat(cover, "hook_latch", lat, count=len(lpts), engagement_mm=e)
        out.bom.append(_buy(hw_part_no, f"Hook latch ({lat.label})", len(lpts), lat.hardware_mass_g, hw_note, lat.rule_id))
    elif lat.latch_type == "screws":
        fs, ins = fa(lat.fastener), fa("m3_insert") if lat.fastener == "m3_socket_12" else None
        ins = ins or next((f for f in rs.joints.fastener_library if f.id.endswith("insert")), None)
        cnt = lat.fastener_count
        for px, py in cpts[:cnt]:
            rshape = add_ear(rshape, px, py, ins.head_diameter_mm, ins.length_mm)
            rshape = cut(rshape, cyl([px, py, ear_z(py) - ins.length_mm], 2, ins.head_diameter_mm, ins.length_mm + 0.1))
            cshape = cut(cshape, cyl([px, py, tcov_bot(py) - 0.1], 2, fs.thread_diameter_mm + bf.mount.clearance_hole_extra_mm, t_c + step + 1.0))
        feat(cover, "screw_retention", lat, count=cnt, fastener=lat.fastener)
        out.bom.append(_buy(f"{no}-SCR", f"Canopy screw {lat.fastener}", cnt, fs.mass_g, fs.rule_id, fs.rule_id))
        out.bom.append(_buy(f"{no}-INS", f"Threaded insert {ins.id}", cnt, ins.mass_g, ins.rule_id, ins.rule_id))
    elif lat.latch_type == "snap":
        sj = snap.snap_rule(rs, lat.snap_rule_id)
        prm = sj.parameters if isinstance(sj.parameters, dict) else sj.parameters.model_dump()
        bl, bt_, undercut, barb = prm["beam_length_mm"], prm["beam_thickness_mm"], prm["undercut_depth_mm"], prm["barb_length_mm"]
        bw = bf.latch.beam_width_mm
        for px, py in lpts:
            # beam hangs from the cover beside the ring inner edge; the barb hooks under the ring
            side = free_side if hinge_side else "front"
            o = edge(side)[1]
            ix, iy = at(side, 0, ledge + fit)                     # ring inner edge line
            # position the beam just inside the ring inner edge, centred along the edge
            ax_, ay_ = edge(side)[2]
            cxp = ix + ax_ * ((px - at(side, 0, band)[0]) * ax_ + (py - at(side, 0, band)[1]) * ay_)
            cyp = iy + ay_ * ((px - at(side, 0, band)[0]) * ax_ + (py - at(side, 0, band)[1]) * ay_)
            zc = tcov_bot(cyp)
            horiz = abs(o[0]) > 0.5                              # edge normal along X
            if horiz:
                lo = [min(cxp, cxp - o[0] * bt_), cyp - bw / 2, zc - bl]
                hi = [max(cxp, cxp - o[0] * bt_), cyp + bw / 2, zc + 0.2]
                blo = [min(cxp, cxp + o[0] * undercut) if o[0] > 0 else cxp + o[0] * undercut, cyp - bw / 2, zc - bl]
                bhi = [max(cxp, cxp + o[0] * undercut) if o[0] > 0 else cxp, cyp + bw / 2, zc - bl + barb]
            else:
                lo = [cxp - bw / 2, min(cyp, cyp - o[1] * bt_), zc - bl]
                hi = [cxp + bw / 2, max(cyp, cyp - o[1] * bt_), zc + 0.2]
                blo = [cxp - bw / 2, min(cyp, cyp + o[1] * undercut), zc - bl]
                bhi = [cxp + bw / 2, max(cyp, cyp + o[1] * undercut), zc - bl + barb]
            cshape = fuse(cshape, box(lo, hi), box(blo, bhi))
        sf = snap.check(rs, lat.snap_rule_id, mat.id, bt_, undercut, bl, bf.latch.max_strain_utilisation_ratio, "Canopy snap beam", lat.rule_id, lat.version, cover.part_no)
        out.findings.append(Finding(sf["check"], sf["status"], sf["message"], sf["rule_id"], sf["rule_version"], sf["part_no"], None, sf["suggested_fix"]))
        feat(cover, "snap_retention", lat, count=len(lpts), beam_length_mm=bl, beam_thickness_mm=bt_, undercut_depth_mm=undercut)
    if lat.latch_type in ("magnet_pin",):
        out.bom.append(_buy(hw_part_no, f"{lat.label} hardware (pegs, glue)", 1, lat.hardware_mass_g, hw_note, lat.rule_id))

    # --- opening style: hinge knuckles
    if copt["opening_style"] == "hinged":
        hg = cn.hinge
        pin_d = hg.pin_diameter_mm
        ko = pin_d + 2 * mw
        hole = pin_d + fit
        p, o, a = edge(hinge_side)
        total = hg.knuckle_count * hg.knuckle_length_mm + (hg.knuckle_count - 1) * fit
        if total > span[hinge_side] - 2 * r - 1e-9:
            raise BayError("CANOPY_HINGE_TOO_LONG", f"{hg.knuckle_count} knuckles of {hg.knuckle_length_mm:g} mm ({total:g} mm) do not fit the straight part of the {hinge_side} edge ({span[hinge_side] - 2 * r:g} mm).",
                           "Choose a longer edge or lower the hinge rule values through the rule approval flow.", 422)
        axis = 0 if abs(a[0]) > 0.5 else 1
        zax = ring_top(p[1]) + 0.0
        start = (p[axis] - total / 2)
        for k in range(hg.knuckle_count):
            s0 = start + k * (hg.knuckle_length_mm + fit)
            s1 = s0 + hg.knuckle_length_mm
            st = [0.0, 0.0, zax]
            st[axis] = s0
            st[1 - axis] = p[1 - axis]
            knuckle = cyl(st, axis, ko, hg.knuckle_length_mm)
            if k % 2 == 0:
                # cover knuckle: web from the cover edge (inset by the fit clearance) to the axis
                lo, hi = [0.0] * 3, [0.0] * 3
                lo[axis], hi[axis] = s0, s1
                n_ = 1 - axis
                e0, e1 = p[n_] - o[n_] * (fit), p[n_]
                lo[n_], hi[n_] = min(e0, e1) - ko / 2 * abs(o[n_]), max(e0, e1) + ko / 2 * abs(o[n_])
                lo[2], hi[2] = zax - ko / 2, zax + ko / 2 + t_c
                cshape = fuse(cshape, knuckle, box(lo, hi))
            else:
                rshape = fuse(rshape, knuckle)
        # the pin bore through every knuckle
        st = [0.0, 0.0, zax]
        st[axis] = start - 1
        st[1 - axis] = p[1 - axis]
        bore = cyl(st, axis, hole, total + 2)
        cshape, rshape = cut(cshape, bore), cut(rshape, bore)
        feat(cover, "hinge", hg, side=hinge_side, knuckles=hg.knuckle_count, pin_diameter_mm=pin_d)
        out.bom.append(_buy(f"{no}-PIN", f"Hinge pin dia {pin_d:g} mm x {total + 2:g} mm", 1, None, "pin material and mass not in the rules", hg.rule_id))
        F(out, "canopy.hinge", "INFO", f"Hinge on the {hinge_side} edge: {hg.knuckle_count} knuckles of {hg.knuckle_length_mm:g} mm, pin {pin_d:g} mm; the rule limits opening to {hg.max_open_angle_deg:g} deg (JNT rule {hg.joint_rule_id}); the stop is not modelled.",
          hg.rule_id, hg.version, cover.part_no)
    else:
        F(out, "canopy.removable", "INFO", "Removable canopy: no hinge hardware; the latches carry the whole retention and the canopy must be stowed when open.", cn.options.opening_styles[0].id and cn.rim.rule_id, cn.rim.version, cover.part_no)

    # --- finger notch on the free edge of the cover
    p, o, a = edge(free_side)
    fr, fd = bc.finger_notch_radius_mm, bc.finger_notch_depth_mm
    if fd < fr and span[free_side] > 2 * fr:
        c0 = (p[0] + o[0] * (fr - fd - fit), p[1] + o[1] * (fr - fd - fit))
        cshape = cut(cshape, cyl([c0[0], c0[1], zlo], 2, 2 * fr, zhi - zlo))
        feat(cover, "finger_notch", bc, side=free_side, radius_mm=fr, depth_mm=fd)

    # --- sealing
    if copt["sealing"] == "drip_lip":
        h, w = sl.drip_lip_height_mm, sl.drip_lip_width_mm
        for sd in ("front", "port", "starboard"):
            p, o, a = edge(sd)
            along = span[sd] - 2 * r
            c_in = (p[0] - o[0] * (fit + w / 2), p[1] - o[1] * (fit + w / 2))
            lo = [0.0, 0.0, 0.0]
            hi = [0.0, 0.0, 0.0]
            for k in (0, 1):
                ctr = c_in[k]
                half_a = along / 2 if abs(a[k]) > 0.5 else w / 2
                lo[k], hi[k] = ctr - half_a, ctr + half_a
            ztop = zt(c_in[1]) - rim.ledge_depth_mm + t_c
            lo[2], hi[2] = ztop - 0.2, ztop + h
            cshape = fuse(cshape, box(lo, hi))
        feat(cover, "drip_lip", sl, sides=["front", "port", "starboard"], height_mm=h, width_mm=w)
        F(out, "canopy.seal", "WARN", "Drip lip: shape only, ingress and aerodynamic effects are not analysed (flag only).", sl.rule_id, sl.version, cover.part_no)
    elif gasket:
        g0, gw, gd = sl.groove_width_mm, sl.groove_width_mm, sl.groove_depth_mm
        outer_g = rounded_rect_prism(cx, cy, L - 2 * (ledge / 2 - gw / 2), W - 2 * (ledge / 2 - gw / 2), max(r - ledge / 2 + gw / 2, 0.0), zlo, zhi)
        inner_g = rounded_rect_prism(cx, cy, L - 2 * (ledge / 2 + gw / 2), W - 2 * (ledge / 2 + gw / 2), max(r - ledge / 2 - gw / 2, 0.0), zlo, zhi)
        groove_ring = outer_g.cut(inner_g)
        zring = slab(gd, 0.0, xa, xb)                                      # top at the skin, thickness gd ...
        gcut = geo.prism_yz([(y, z - rim.ledge_depth_mm + 0.1) for y, z in prof] + [(y, z - rim.ledge_depth_mm - gd) for y, z in reversed(prof)], xa, xb).intersect(groove_ring)
        rshape = cut(rshape, gcut)
        feat(frame, "gasket_groove", sl, width_mm=gw, depth_mm=gd)
        per = 2 * ((L - ledge) + (W - ledge))
        out.bom.append(_buy(f"{no}-GSK", f"Gasket, round section {sl.gasket_section_mm:g} mm, about {per:.0f} mm long", 1, None, "gasket material and mass not in the rules (take them from a supplier datasheet)", sl.rule_id))
        F(out, "canopy.seal", "WARN", "Gasket groove: shape only; sealing performance and ingress are not analysed (flag only). The gasket mass is unknown and stays out of the CG.", sl.rule_id, sl.version, frame.part_no)

    cover.shape = geo.single_solid(cshape, cover.part_no)
    frame.shape = geo.single_solid(rshape, frame.part_no)
    out.parts += [cover, frame]

    # --- cut-out template (a tool, not an aircraft part)
    z_flat = float(zs.max())
    tpl = rounded_rect_prism(cx, cy, L + 2 * fw, W + 2 * fw, r + fw, z_flat, z_flat + cc.thickness_print_mm).cut(rounded_rect_prism(cx, cy, L, W, r, z_flat - 1, z_flat + 5))
    tp = GenPart(f"{no}-TPL", "Cut-out template (printed marking tool, not fitted)", "canopy_template", geo.single_solid(tpl, f"{no}-TPL"), mat.id, "print")
    feat(tp, "cutout_template", cn.opening, opening_mm=[L, W], corner_radius_mm=r)
    out.parts.append(tp)
    F(out, "canopy.template", "INFO", "The cut-out template marks the opening on the real fuselage; the fuselage geometry is never cut by DroneCAD.", cn.opening.rule_id, cn.opening.version, tp.part_no)
    out.info = {"opening_mm": [L, W], "centre_mm": [round(cx, 2), round(cy, 2)], "corner_radius_mm": r, "required_mm": [req_l, req_w], "options": copt, "surface": pnote,
                "ledge_mm": ledge, "ring_thickness_mm": t_ring, "step_mm": step, "profile": [[round(y, 2), round(z, 2)] for y, z in prof], "free_side": free_side,
                "svg": _svg(cx, cy, L, W, r)}
    return out


def _svg(cx, cy, L, W, r) -> str:
    """Cut-out outline for marking / checking, millimetres, X to the right, Y down the page."""
    pad = 10
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{L + 2 * pad}mm" height="{W + 2 * pad}mm" viewBox="0 0 {L + 2 * pad} {W + 2 * pad}">'
            f'<rect x="{pad}" y="{pad}" width="{L}" height="{W}" rx="{r}" ry="{r}" fill="none" stroke="black" stroke-width="0.3"/>'
            f'<text x="{pad}" y="{pad - 3}" font-size="4">Canopy opening {L:g} x {W:g} mm, centre X {cx:.1f} Y {cy:.1f} (aircraft frame, PLACEHOLDER rules)</text></svg>')
