"""The printed bay: shell (+ tray with rails and a position latch for a swappable pack), retention features, connector window, cable channel and mounting flange.

Every dimension is a rule value (bay_generator.yaml BGN-*, payload_bays.yaml PBY-*) or follows from the bay check result (envelope boxes, connector exit and
footprint). The user's fuselage is only READ (the host box / section) to confirm that the generated outer box fits; nothing is cut or moved.
Frame: aircraft X aft, Y starboard, Z up, mm.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from dronecad.bay.clearance import fit_box
from dronecad.generate.model import Feature, Finding, GenPart

from . import BayError, snap
from . import geo
from .geo import box, cut, cyl, fuse, prism_xz


@dataclass
class Out:
    parts: list[GenPart] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    bom: list[dict] = field(default_factory=list)
    info: dict = field(default_factory=dict)


def F(out: Out, check, status, msg, rule_id=None, version=None, part_no=None, fix="", loc=None):
    out.findings.append(Finding(check, status, msg, rule_id, version, part_no, loc, fix))


def feat(p: GenPart, kind: str, rule, loc=None, **params):
    p.features.append(Feature(kind, rule.rule_id, rule.version, params, [round(float(v), 2) for v in loc] if loc is not None else None))


def _num(v) -> float:
    return float(v)


def detent_positions(x0: float, lo: float, hi: float, pitch: float) -> list[float]:
    """Pack-centre X of every detent: the wanted position x0 is one, then every `pitch` step inside [lo, hi] (tray travel range)."""
    n_lo = int((x0 - lo + 1e-9) // pitch)
    n_hi = int((hi - x0 + 1e-9) // pitch)
    return [round(x0 + k * pitch, 3) for k in range(-n_lo, n_hi + 1)]


def build_bay(res: dict, host, rs, mat, proc, set_no: str, opts: dict) -> Out:
    """res = the bay check result (dronecad.bay.check.run_check). opts: {mount, ribs, cable_channel, payload_interface_id}."""
    out = Out()
    bf, pb = rs.bay_generator, rs.payload_bays
    sh, tr, lt, wn, cb, mt, rt = bf.shell, bf.tray, bf.latch, bf.window, bf.cable, bf.mount, bf.retention
    env = res["envelope"]
    swappable = bool(env["swappable"])
    retention = env["retention"]
    body = env["swept"]["body"] if env["swept"] else env["body"]
    pk = env["pack_box"]
    pack = env["pack_mm"]
    xc, yc = env["position_mm"][0], env["position_mm"][1]
    pocket = pb.clearance.print_pocket_clearance_mm
    key_h = pb.retention.orientation_key_size_mm
    t, tf = sh.wall_thickness_mm, sh.floor_thickness_mm
    no = f"{bf.numbering.bay_code}-{set_no}"
    info: dict = {"swappable": swappable, "retention": retention, "tray": None}
    if swappable and retention == "screws":
        raise BayError("BAY_RETENTION_NOT_GENERATED", "A swappable bay with 'screws' retention is not generated: a screwed-in pack is not swappable.",
                       "Choose retention 'latch' (tray detent) or 'strap' for a swappable bay, or make the bay fixed (swappable false).", 422)

    # ------------------------------------------------------------------ tray and cavity limits
    tray = None
    cav_lo, cav_hi = list(body["min"]), list(body["max"])
    tray_info = None
    if swappable:
        rng = (res["tray"].get("range_x_mm") if res["tray"].get("status") == "OK" else None) or [xc, xc]
        dets = detent_positions(xc, rng[0], rng[1], pb.tray.detent_pitch_mm)
        tw, tbf = tr.wall_thickness_mm, tr.floor_thickness_mm
        tin = [pack[0] + 2 * pocket, pack[1] + 2 * pocket]                  # tray inner X, Y
        tout = [tin[0] + 2 * tw, tin[1] + 2 * tw]
        tbz = pk["min"][2] - tbf                                             # tray underside
        top_z = pk["max"][2]
        skirt_bottom = tbz - key_h
        cav_floor = min(body["min"][2], skirt_bottom - tr.slide_clearance_mm)
        rail_out = tr.rail_height_mm + tr.rail_clearance_mm
        half_y = max(body["max"][1] - yc, yc - body["min"][1], tout[1] / 2 + rail_out)
        cav_lo[1], cav_hi[1] = yc - half_y, yc + half_y
        cav_lo[2] = cav_floor
        # pull end (latch beam + handle): opposite to an x-facing connector exit so cable and handle never share an end
        ex_face = (env["zone_info"] or {}).get("exit_face")
        sgn = 1 if ex_face == "-x" else -1                                   # +1 = aft end, -1 = fore end
        half_len = tout[0] / 2
        # rack: notch centres (hook centre of the tray at each detent)
        hook_cx = [x + sgn * (half_len + lt.beam_length_mm - lt.hook_length_mm / 2) for x in dets]
        notch_w = lt.hook_length_mm + 2 * lt.notch_clearance_mm
        blk_lo_x, blk_hi_x = min(hook_cx) - notch_w / 2 - tw, max(hook_cx) + notch_w / 2 + tw
        tray_lo_x, tray_hi_x = min(dets) - half_len, max(dets) + half_len
        cav_lo[0] = min(cav_lo[0], tray_lo_x - pocket, blk_lo_x)
        cav_hi[0] = max(cav_hi[0], tray_hi_x + pocket, blk_hi_x)
        tray_info = {"inner_mm": [round(tin[0], 2), round(tin[1], 2)], "outer_mm": [round(tout[0], 2), round(tout[1], 2)], "underside_z_mm": round(tbz, 3),
                     "detent_positions_x_mm": dets, "nominal_x_mm": xc, "pull_end": "aft" if sgn > 0 else "fore", "half_len": half_len}
        info["tray"] = tray_info
    else:
        cav_floor = cav_lo[2]
    O_lo = [cav_lo[0] - t, cav_lo[1] - t, cav_lo[2] - tf]
    O_hi = [cav_hi[0] + t, cav_hi[1] + t, cav_hi[2]]

    # ------------------------------------------------------------------ shell
    shell = cut(box(O_lo, O_hi), box(cav_lo, [cav_hi[0], cav_hi[1], cav_hi[2] + 1.0]))
    sp = GenPart(f"{no}-SHL", "Bay shell (printed)", "bay_shell", shell, mat.id, "print", material_rule_id=getattr(mat, "rule_id", None))
    feat(sp, "shell", sh, wall_mm=t, floor_mm=tf, outer_mm=[round(O_hi[k] - O_lo[k], 2) for k in range(3)])
    cz = cav_lo[2]

    if swappable:
        tw, tbf = tr.wall_thickness_mm, tr.floor_thickness_mm
        # ledges under the tray rails (inner side walls), key rib, rack block with notches
        ledge_top = tray_info["underside_z_mm"] - tr.slide_clearance_mm
        ledge_w = tr.rail_height_mm
        tx = [tray_lo_x - pocket, tray_hi_x + pocket]
        for side in (-1, 1):
            y_in = (cav_lo[1] if side < 0 else cav_hi[1])
            lo_y, hi_y = (y_in, y_in + ledge_w) if side < 0 else (y_in - ledge_w, y_in)
            shell = fuse(shell, box([cav_lo[0], lo_y, cz], [cav_hi[0], hi_y, ledge_top]))
        feat(sp, "rail_ledge", tr, side="both", width_mm=ledge_w, top_z_mm=round(ledge_top, 3))
        # orientation key rib (asymmetric: starboard quarter), with lead-in chamfer at both ends
        ky = yc + 0.25 * tray_info["outer_mm"][1]
        kw = key_h
        ktop = tray_info["underside_z_mm"] - tr.slide_clearance_mm
        c = min(tr.lead_in_chamfer_mm, (cav_hi[0] - cav_lo[0]) / 4, ktop - cz - 0.1)
        x0, x1 = cav_lo[0] + t * 0, cav_hi[0]
        pts = [(x0, cz), (x1, cz), (x1, ktop - c), (x1 - c, ktop), (x0 + c, ktop), (x0, ktop - c)]
        shell = fuse(shell, prism_xz(pts, ky - kw / 2, ky + kw / 2))
        feat(sp, "orientation_key", pb.retention, y_mm=round(ky, 2), width_mm=kw, height_mm=round(ktop - cz, 2))
        # rack block carrying the position-latch notches (under the beam, centred on the tray)
        by = yc
        bw = lt.beam_width_mm + 4 * lt.notch_clearance_mm
        if abs(ky - by) < kw / 2 + bw / 2:
            raise BayError("BAY_TRAY_TOO_NARROW", f"The orientation key (y {ky:.1f} mm) and the latch rack (y {by:.1f} mm, {bw:g} mm wide) collide: the tray is only {tray_info['outer_mm'][1]:g} mm wide.",
                           "Use a wider tray (larger pack) or ask engineering to shrink BGN-LAT-001 beam_width_mm through the rule approval flow.", 422)
        rtop = tray_info["underside_z_mm"] - tr.slide_clearance_mm
        blk = box([blk_lo_x, by - bw / 2, cz], [blk_hi_x, by + bw / 2, rtop])
        notches = [box([cx - notch_w / 2, by - bw / 2 - 0.1, rtop - lt.notch_depth_mm], [cx + notch_w / 2, by + bw / 2 + 0.1, rtop + 0.1]) for cx in hook_cx]
        blk = cut(blk, *notches)
        shell = fuse(shell, blk)
        feat(sp, "detent_rack", lt, notch_count=len(notches), pitch_mm=pb.tray.detent_pitch_mm, notch_depth_mm=lt.notch_depth_mm,
             notch_x_mm=[round(v, 2) for v in hook_cx])
        info["rack_top_z_mm"] = round(rtop, 3)
        info["key_y_mm"] = round(ky, 2)
        info["latch_y_mm"] = round(by, 2)
        info["hook_cx_mm"] = hook_cx

    # ------------------------------------------------------------------ fixed pack: support strips + retention
    if not swappable:
        strip_top = pk["min"][2]
        if strip_top - cz > 1e-6:
            for off in (-0.25, 0.25):
                cy = yc + off * pack[1]
                shell = fuse(shell, box([pk["min"][0], cy - sh.rib_thickness_mm / 2, cz], [pk["max"][0], cy + sh.rib_thickness_mm / 2, strip_top]))
            feat(sp, "support_strip", sh, count=2, height_mm=round(strip_top - cz, 2))
        if retention in ("strap", "strap_pad"):
            rr = pb.retention
            gap = (pk["min"][1] - cav_lo[1]) - 0.0
            if gap < rr.strap_slot_thickness_mm - 1e-9:
                raise BayError("BAY_STRAP_SLOT_DOES_NOT_FIT", f"The side gap {gap:.2f} mm beside the pack is smaller than the strap slot thickness {rr.strap_slot_thickness_mm:g} mm ({rr.rule_id}).",
                               "Increase the side clearance through the rule approval flow or choose retention 'latch'.", 422)
            for fx in (-0.25, 0.25):
                sx = xc + fx * pack[0]
                for side in (-1, 1):
                    y_edge = pk["min"][1] if side < 0 else pk["max"][1]
                    y0, y1 = (y_edge - rr.strap_slot_thickness_mm - 0.0, y_edge) if side < 0 else (y_edge, y_edge + rr.strap_slot_thickness_mm)
                    shell = cut(shell, box([sx - rr.strap_slot_width_mm / 2, y0, cz - tf - 1], [sx + rr.strap_slot_width_mm / 2, y1, cz + 0.01]))
            feat(sp, "strap_slot", rr, count=4, width_mm=rr.strap_slot_width_mm, thickness_mm=rr.strap_slot_thickness_mm)
            out.bom.append(_buy(f"{no}-STRAP", "Battery strap (hook-and-loop or similar)", 2, None, "strap slots PBY-RET-001; material and mass not in the rules", rr.rule_id))
            if retention == "strap_pad":
                out.bom.append(_buy(f"{no}-PAD", "Battery pad", 1, None, f"pad {rr.pad_thickness_mm:g} mm thick (PBY-RET-001); material and mass not in the rules", rr.rule_id))
        elif retention == "latch":
            ht, ov, bw_ = rt.clip_hook_thickness_mm, rt.clip_hook_overhang_mm, rt.clip_beam_width_mm
            beam_len = body["max"][2] - cz
            for side in (-1, 1):
                wall_in = cav_lo[1] if side < 0 else cav_hi[1]
                y_a = wall_in + side * -0.3                                   # 0.3 mm off the wall so the beam can flex
                y0, y1 = (y_a, y_a + ht) if side < 0 else (y_a - ht, y_a)
                for fx in (-0.25, 0.25):
                    cx_ = xc + fx * pack[0]
                    shell = fuse(shell, box([cx_ - bw_ / 2, min(y0, y1), cz], [cx_ + bw_ / 2, max(y0, y1), body["max"][2]]))
                    hy0, hy1 = (y0, y1 + ov) if side < 0 else (y0 - ov, y1)
                    shell = fuse(shell, box([cx_ - bw_ / 2, hy0, body["max"][2] - ht], [cx_ + bw_ / 2, hy1, body["max"][2]]))
            feat(sp, "clip_hook", rt, count=4, beam_width_mm=bw_, overhang_mm=ov, thickness_mm=ht)
            sp_f = snap.check(rs, lt.snap_rule_id, mat.id, ht, ov, beam_len, lt.max_strain_utilisation_ratio, "Clip hook beam", rt.rule_id, rt.version, sp.part_no)
            out.findings.append(Finding(sp_f["check"], sp_f["status"], sp_f["message"], sp_f["rule_id"], sp_f["rule_version"], sp_f["part_no"], None, sp_f["suggested_fix"]))
        elif retention == "screws":
            bar_hz = body["max"][2]
            fs, ins = rs.fastener(mt.fastener), rs.fastener(mt.insert)
            boss_d, boss_h = rt.boss_diameter_mm, rt.boss_height_mm
            bpos = []
            for side in (-1, 1):
                wy = cav_lo[1] - t / 2 if side < 0 else cav_hi[1] + t / 2
                for fx in (-0.3, 0.3):
                    bpos.append((xc + fx * (cav_hi[0] - cav_lo[0]), wy))
            for bx, by_ in bpos:
                shell = fuse(shell, cyl([bx, by_, bar_hz - 0.5], 2, boss_d, boss_h + 0.5))
                shell = cut(shell, cyl([bx, by_, bar_hz + boss_h - ins.length_mm], 2, ins.head_diameter_mm, ins.length_mm + 0.1))
            feat(sp, "screw_boss", rt, count=len(bpos), diameter_mm=boss_d, insert=mt.insert, insert_hole_diameter_mm=ins.head_diameter_mm)
            if ins.length_mm > boss_h + 0.5 + 1e-9:
                F(out, "bay.insert_depth", "WARN", f"The {mt.insert} insert ({ins.length_mm:g} mm) is longer than the boss ({boss_h + 0.5:g} mm): the insert hole runs {ins.length_mm - boss_h - 0.5:g} mm into the side wall.", rt.rule_id, rt.version, sp.part_no,
                  "Increase boss_height_mm in BGN-RET-001 through the rule approval flow.")
            out.bom.append(_buy(f"{no}-INS", f"Threaded insert {mt.insert}", len(bpos), ins.mass_g, f"{ins.rule_id}", ins.rule_id))
            out.bom.append(_buy(f"{no}-SCR", f"Screw {mt.fastener}", len(bpos), fs.mass_g, f"{fs.rule_id}", fs.rule_id))
            bar_t, bar_w = rt.bar_thickness_mm, rt.bar_width_mm
            for k, bx in enumerate(sorted({b_[0] for b_ in bpos})):
                b_ = box([bx - bar_w / 2, bpos[0][1] - boss_d / 2, bar_hz + boss_h], [bx + bar_w / 2, bpos[-1][1] + boss_d / 2, bar_hz + boss_h + bar_t])
                for _bx, by_ in bpos:
                    if abs(_bx - bx) < 1e-6:
                        b_ = cut(b_, cyl([bx, by_, bar_hz + boss_h - 1], 2, fs.thread_diameter_mm + mt.clearance_hole_extra_mm, bar_t + 2))
                bar_part = GenPart(f"{no}-BA{'AB'[k]}", f"Hold-down bar {'AB'[k]} (printed)", "bay_bar", geo.single_solid(b_, f"{no}-BA{'AB'[k]}"), mat.id, "print")
                feat(bar_part, "hold_down_bar", rt, loc=[bx, yc, bar_hz + boss_h], width_mm=bar_w, thickness_mm=bar_t)
                out.parts.append(bar_part)

    # ------------------------------------------------------------------ connector window + cable channel
    zi = env["zone_info"] or {}
    cinfo = _connector_window(out, sp, shell, res, env, zi, cav_lo, cav_hi, O_lo, O_hi, t, tf, wn, cb, bf, opts, cz)
    shell = cinfo.pop("shell")
    info["window"] = cinfo

    # ------------------------------------------------------------------ outer ribs
    if opts.get("ribs", True):
        height = O_hi[2] - O_lo[2]
        rh = sh.rib_height_pct / 100.0 * height
        n = int((O_hi[0] - O_lo[0]) // sh.rib_pitch_mm)
        if n >= 1:
            span = O_hi[0] - O_lo[0]
            xs = [O_lo[0] + span * (k + 1) / (n + 1) for k in range(n)]
            for rx in xs:
                for side in (-1, 1):
                    y_w = O_lo[1] if side < 0 else O_hi[1]
                    y0, y1 = (y_w - sh.rib_depth_mm, y_w + 0.2) if side < 0 else (y_w - 0.2, y_w + sh.rib_depth_mm)
                    shell = fuse(shell, box([rx - sh.rib_thickness_mm / 2, y0, O_lo[2]], [rx + sh.rib_thickness_mm / 2, y1, O_lo[2] + rh]))
            feat(sp, "rib", sh, count=2 * n, thickness_mm=sh.rib_thickness_mm, depth_mm=sh.rib_depth_mm, height_mm=round(rh, 2))

    # ------------------------------------------------------------------ mounting flange
    if opts.get("mount", "flange") == "flange":
        fs, ins = rs.fastener(mt.fastener), rs.fastener(mt.insert)
        fw, ft = mt.flange_width_mm, mt.flange_thickness_mm
        e_min = mt.hole_edge_distance_diameters * fs.thread_diameter_mm            # hole centre to the free edge
        e = max(e_min, fw / 2)
        wall_dist = fw - e
        if wall_dist < fs.head_diameter_mm / 2 - 1e-9:
            raise BayError("BAY_FLANGE_TOO_NARROW", f"A {fw:g} mm flange cannot hold a {mt.fastener} hole {e_min:g} mm from the free edge (edge distance {mt.hole_edge_distance_diameters:g} x {fs.thread_diameter_mm:g} mm, {mt.rule_id}) "
                           f"and still clear the screw head ({fs.head_diameter_mm:g} mm) at the shell wall.",
                           "Widen BGN-MNT-001 flange_width_mm or lower hole_edge_distance_diameters through the rule approval flow, or generate without a flange (mount 'none').", 422)
        n = mt.screws_per_side_count
        span = O_hi[0] - O_lo[0]
        for side in (-1, 1):
            y_w = O_lo[1] if side < 0 else O_hi[1]
            y0, y1 = (y_w - fw, y_w + 0.2) if side < 0 else (y_w - 0.2, y_w + fw)
            shell = fuse(shell, box([O_lo[0], y0, O_lo[2]], [O_hi[0], y1, O_lo[2] + ft]))
        for side in (-1, 1):
            y_w = O_lo[1] if side < 0 else O_hi[1]
            hy = y_w - fw + e if side < 0 else y_w + fw - e
            for i in range(n):
                hx = O_lo[0] + span * (i + 1) / (n + 1)
                shell = cut(shell, cyl([hx, hy, O_lo[2] - 1], 2, fs.thread_diameter_mm + mt.clearance_hole_extra_mm, ft + 2))
        feat(sp, "mounting_flange", mt, side="both", width_mm=fw, thickness_mm=ft, holes_per_side=n, hole_diameter_mm=round(fs.thread_diameter_mm + mt.clearance_hole_extra_mm, 2),
             edge_distance_mm=round(e, 2))
        out.bom.append(_buy(f"{no}-FSCR", f"Flange screw {mt.fastener}", 2 * n, fs.mass_g, fs.rule_id, fs.rule_id))
        out.bom.append(_buy(f"{no}-FINS", f"Flange insert {mt.insert} (fuselage side)", 2 * n, ins.mass_g, ins.rule_id, ins.rule_id))
        F(out, "bay.flange", "PASS", f"Flange {fw:g} x {ft:g} mm, {n} hole(s) per side, hole centre {e:g} mm from the free edge (>= {e_min:g} mm = {mt.hole_edge_distance_diameters:g} x thread diameter).",
          mt.rule_id, mt.version, sp.part_no)
        F(out, "bay.flange_fuselage", "INFO", "The flange sits on the bottom of the shell; the contact with the fuselage floor or frame is not modelled and the fuselage is not changed.", mt.rule_id, mt.version, sp.part_no)

    sp.shape = geo.single_solid(shell, sp.part_no)
    out.parts.insert(0, sp)

    # ------------------------------------------------------------------ tray part
    if swappable:
        tp = _build_tray(out, res, rs, mat, no, tray_info, info, pk, pack, pocket, xc, yc, retention, lt, tr, pb, bf, sgn, cav_lo, cav_hi, cz)
        out.parts.insert(1, tp)
        # interference of the tray (all detents) with the shell, the pack inside the tray pocket
        _interference(out, sp, tp, tray_info)
    info["cavity_mm"] = {"min": [round(v, 2) for v in cav_lo], "max": [round(v, 2) for v in cav_hi]}
    info["outer_mm"] = {"min": [round(v, 2) for v in O_lo], "max": [round(v, 2) for v in O_hi]}
    out.info = info
    return out


def _buy(part_no, name, qty, mass_g, basis, rule_id):
    return {"part_no": part_no, "name": name, "qty": qty, "make_buy": "Buy", "kind": "purchased", "material": "", "process": "purchased",
            "mass_each_g": mass_g, "mass_basis": basis, "rule_id": rule_id}


def _connector_window(out, sp, shell, res, env, zi, cav_lo, cav_hi, O_lo, O_hi, t, tf, wn, cb, bf, opts, cz) -> dict:
    d: dict = {"kind": "none", "shell": shell}
    ex = env["oriented"]["connector_exit"]
    if not zi or ex is None:
        F(out, "bay.window", "INFO", "The item has no connector exit: no connector window or cable channel was generated.", wn.rule_id, wn.version, sp.part_no)
        return d
    face = zi["exit_face"]
    ax = {"+x": 0, "-x": 0, "+y": 1, "-y": 1, "+z": 2, "-z": 2}[face]
    sg = 1 if face[0] == "+" else -1
    u, v = {0: (1, 2), 1: (0, 2), 2: (0, 1)}[ax]
    p0 = zi["exit_point_mm"]
    conn = next((c for c in res["connectors"] if c["checked"] and c["role"] == "power" and c["footprint"]), None)
    if conn is not None:
        hs = conn["footprint"]["housing_mm"]
        pc = conn["footprint"].get("panel_cutout_mm")
        wu, wv = (pc[0], pc[1]) if pc else (hs[1], hs[2])
        src = f"connector '{conn['id']}' ({conn['rule_id'] or 'user input'}) " + ("panel cut-out" if pc else "housing width x height")
        kind = "connector_window"
    else:
        cd = ex["cable_diameter_mm"] + 2 * wn.cable_hole_margin_mm
        wu = wv = cd
        src = f"cable only: cable diameter {ex['cable_diameter_mm']:g} mm + 2 x {wn.cable_hole_margin_mm:g} mm (no connector footprint was checked)"
        kind = "cable_hole"
        F(out, "bay.window", "WARN", "No connector footprint was given or checked, so only a cable hole was cut (no connector window).", wn.rule_id, wn.version, sp.part_no,
          "Measure the connector housing and enter connector_footprint_mm (or fill connectors.yaml) and generate again; the connector window follows the footprint.")
    wu += 2 * (wn.margin_mm if kind == "connector_window" else 0.0)
    wv += 2 * (wn.margin_mm if kind == "connector_window" else 0.0)
    cu, cv = p0[u], p0[v]
    # extent of the wall face on this exit side (cavity face rectangle)
    lo_u, hi_u = cav_lo[u], cav_hi[u]
    lo_v, hi_v = (cav_lo[v] if ax != 2 else cav_lo[v]), cav_hi[v]
    if ax == 2:
        if sg > 0:
            F(out, "bay.window", "INFO", "The connector exits through the open top: no window is needed.", wn.rule_id, wn.version, sp.part_no)
            return d
    # web check against the wall face edges (the floor is the lower edge of a lateral face)
    lo_v_eff = lo_v if ax == 2 else cav_lo[2]
    for nm, a, b, lo_, hi_ in (("width", cu - wu / 2, cu + wu / 2, lo_u, hi_u), ("height", cv - wv / 2, cv + wv / 2, lo_v_eff, (hi_v if ax == 2 else cav_hi[2]))):
        if a < lo_ + wn.min_web_mm - 1e-9 or b > hi_ - wn.min_web_mm + 1e-9:
            raise BayError("BAY_WINDOW_TOO_LARGE_FOR_WALL", f"The {kind.replace('_', ' ')} ({nm} {b - a:.1f} mm at {a:.1f} to {b:.1f} mm) leaves less than the minimum web {wn.min_web_mm:g} mm ({wn.rule_id}) "
                           f"to the edge of the bay wall ({lo_:.1f} to {hi_:.1f} mm).",
                           "Move the connector exit towards the middle of the face, use a smaller measured footprint, or make the bay larger.", 422)
    wall_in = cav_lo[ax] if sg < 0 else cav_hi[ax]
    ext = (cav_lo[ax] - t - 1, cav_lo[ax] + 0.01) if sg < 0 else (cav_hi[ax] - 0.01, cav_hi[ax] + t + 1)
    if ax == 2:
        ext = (O_lo[2] - 1, O_lo[2] + tf + 0.01)
    lo = [0.0] * 3
    hi = [0.0] * 3
    lo[ax], hi[ax] = ext
    lo[u], hi[u] = cu - wu / 2, cu + wu / 2
    lo[v], hi[v] = cv - wv / 2, cv + wv / 2
    if kind == "cable_hole":
        loc = [0.0] * 3
        loc[ax], loc[u], loc[v] = ext[0], cu, cv
        cutter = cyl(loc, ax, wu, ext[1] - ext[0])
    else:
        cutter = box(lo, hi)
    d.update(kind=kind, shell=cut(shell, cutter), size_mm=[round(wu, 2), round(wv, 2)], centre_mm=[round(v_, 2) for v_ in p0], face=face, source=src)
    feat(sp, kind, wn, loc=p0, size_mm=[round(wu, 2), round(wv, 2)], face=face)
    F(out, "bay.window", "PASS", f"{'Connector window' if kind == 'connector_window' else 'Cable hole'} {wu:g} x {wv:g} mm in the {face} wall from {src}.", wn.rule_id, wn.version, sp.part_no, loc=p0)

    # cable channel: a trough outside the exit wall (horizontal exits only)
    if opts.get("cable_channel", True):
        if ax == 2:
            F(out, "bay.cable_channel", "INFO", "The connector exits through the floor: no cable channel was generated (horizontal exits only).", cb.rule_id, cb.version, sp.part_no)
            return d
        cd_ = ex["cable_diameter_mm"]
        wi = max(cb.min_channel_width_mm, cd_ + 2 * cb.channel_clearance_mm)
        t_axis = u
        c_t = cu
        wall_out = cav_hi[ax] + t if sg > 0 else cav_lo[ax] - t
        a0, a1 = (wall_out - 0.2, wall_out + cb.channel_length_mm) if sg > 0 else (wall_out - cb.channel_length_mm, wall_out + 0.2)
        h0, h1 = O_lo[2], O_lo[2] + tf + cb.channel_depth_mm
        wt = t
        lo = [0.0] * 3
        hi = [0.0] * 3
        # floor and two side walls of the trough
        lo[ax], hi[ax] = a0, a1
        lo[2], hi[2] = h0, h0 + tf
        lo[t_axis], hi[t_axis] = c_t - wi / 2 - wt, c_t + wi / 2 + wt
        trough = box(lo, hi)
        for s_ in (-1, 1):
            l2, h2 = list(lo), list(hi)
            l2[2], h2[2] = h0, h1
            if s_ < 0:
                l2[t_axis], h2[t_axis] = c_t - wi / 2 - wt, c_t - wi / 2
            else:
                l2[t_axis], h2[t_axis] = c_t + wi / 2, c_t + wi / 2 + wt
            trough = fuse(trough, box(l2, h2))
        # tie-wrap slots through the trough floor
        n = int(cb.channel_length_mm // cb.tie_slot_pitch_mm)
        if wi < 2 * cb.tie_slot_width_mm:
            F(out, "bay.cable_channel", "WARN", f"The channel is {wi:g} mm wide, narrower than two tie slots ({2 * cb.tie_slot_width_mm:g} mm): tie slots were left out.", cb.rule_id, cb.version, sp.part_no,
              "Use a larger cable diameter / clearance or a narrower BGN-CBL-001 tie_slot_width_mm.")
            n = 0
        for i in range(n):
            pos = (wall_out + (i + 1) * cb.tie_slot_pitch_mm) if sg > 0 else (wall_out - (i + 1) * cb.tie_slot_pitch_mm)
            for s_ in (-1, 1):
                l2, h2 = [0.0] * 3, [0.0] * 3
                l2[ax], h2[ax] = pos - cb.tie_slot_thickness_mm / 2, pos + cb.tie_slot_thickness_mm / 2
                l2[2], h2[2] = h0 - 0.1, h0 + tf + 0.1
                c2 = c_t + s_ * (wi / 2 - cb.tie_slot_width_mm / 2)
                l2[t_axis], h2[t_axis] = c2 - cb.tie_slot_width_mm / 2, c2 + cb.tie_slot_width_mm / 2
                trough = cut(trough, box(l2, h2))
        d["shell"] = fuse(d["shell"], trough)
        # re-cut the window through the new trough wall region so the cable enters the channel
        d["shell"] = cut(d["shell"], cutter)
        d["channel"] = {"inner_width_mm": round(wi, 2), "length_mm": cb.channel_length_mm, "depth_mm": cb.channel_depth_mm, "tie_slot_stations": n}
        feat(sp, "cable_channel", cb, inner_width_mm=round(wi, 2), length_mm=cb.channel_length_mm, tie_slot_stations=n)
        F(out, "bay.cable_channel", "PASS", f"Cable channel {wi:g} mm wide (cable {cd_:g} mm + 2 x {cb.channel_clearance_mm:g} mm clearance, at least {cb.min_channel_width_mm:g} mm), {cb.channel_length_mm:g} mm long, {n} tie-wrap station(s).",
          cb.rule_id, cb.version, sp.part_no)
        F(out, "bay.cable_channel_zone", "INFO", "The channel runs through the connector access zone of the bay check; keep the mating connector reachable above it.", cb.rule_id, cb.version, sp.part_no)
        out.bom.append(_buy(f"{sp.part_no[:-4]}-TIE", "Cable tie", max(n, 1), None, "tie-wrap slots BGN-CBL-001; tie size and mass not in the rules", cb.rule_id))
    return d


def _build_tray(out, res, rs, mat, no, ti, info, pk, pack, pocket, xc, yc, retention, lt, tr, pb, bf, sgn, cav_lo, cav_hi, cz) -> GenPart:
    tw, tbf = tr.wall_thickness_mm, tr.floor_thickness_mm
    tout, tin = ti["outer_mm"], ti["inner_mm"]
    half_x, half_y = tout[0] / 2, tout[1] / 2
    tbz = ti["underside_z_mm"]
    top_z = pk["max"][2]
    x0, x1 = xc - half_x, xc + half_x
    y0, y1 = yc - half_y, yc + half_y
    # floor + walls (open top)
    tray = cut(box([x0, y0, tbz], [x1, y1, top_z]), box([x0 + tw, y0 + tw, tbz + tbf], [x1 - tw, y1 - tw, top_z + 1.0]))
    tp = GenPart(f"{no}-TRY", "Battery / payload tray (printed)", "bay_tray", tray, mat.id, "print")
    feat(tp, "tray", tr, outer_mm=[round(v, 2) for v in tout], wall_mm=tw, floor_mm=tbf)
    # rails: ridges on both outer sides, flush with the tray underside
    rb = tbz
    for side in (-1, 1):
        ys = y0 if side < 0 else y1
        ya, yb = (ys - tr.rail_height_mm, ys + 0.2) if side < 0 else (ys - 0.2, ys + tr.rail_height_mm)
        tray = fuse(tray, box([x0, ya, rb], [x1, yb, rb + tr.rail_width_mm]))
    feat(tp, "rail", tr, side="both", width_mm=tr.rail_width_mm, height_mm=tr.rail_height_mm)
    # key channel under the floor (two skirts around the shell key rib)
    ky = info["key_y_mm"]
    key_h = pb.retention.orientation_key_size_mm
    kin = key_h + 2 * tr.key_clearance_mm
    if not (y0 + tw <= ky - kin / 2 - tw and ky + kin / 2 + tw <= y1 - tw + 1e-9):
        raise BayError("BAY_TRAY_TOO_NARROW", f"The tray ({tout[1]:g} mm wide) cannot hold the key channel ({kin + 2 * tw:g} mm) at y {ky:.1f} mm.", "Use a wider tray (larger pack).", 422)
    for s_ in (-1, 1):
        ya, yb = (ky - kin / 2 - tw, ky - kin / 2) if s_ < 0 else (ky + kin / 2, ky + kin / 2 + tw)
        tray = fuse(tray, box([x0, ya, tbz - key_h], [x1, yb, tbz + 0.2]))
    feat(tp, "key_channel", pb.retention, y_mm=ky, inner_width_mm=round(kin, 2), depth_mm=key_h)
    # pull end: handle tab + position-latch cantilever with hook
    ex = x1 if sgn > 0 else x0
    hw = min(tr.handle_width_mm, tout[1] - 2 * tw)
    tray = fuse(tray, box([ex - tw if sgn > 0 else ex, yc - hw / 2, top_z - 0.5], [ex if sgn > 0 else ex + tw, yc + hw / 2, top_z + tr.handle_height_mm]))
    feat(tp, "handle", tr, width_mm=hw, height_mm=tr.handle_height_mm)
    L, bt, bw = lt.beam_length_mm, lt.beam_thickness_mm, lt.beam_width_mm
    if bw > tout[1] - 2 * tw:
        raise BayError("BAY_TRAY_TOO_NARROW", f"The latch beam ({bw:g} mm) is wider than the tray inner width ({tout[1] - 2 * tw:g} mm).", "Use a wider tray or a narrower BGN-LAT-001 beam.", 422)
    bx0, bx1 = (ex - tw, ex + L) if sgn > 0 else (ex - L, ex + tw)
    beam = box([bx0, yc - bw / 2, tbz], [bx1, yc + bw / 2, tbz + bt])
    tip = bx1 if sgn > 0 else bx0
    hk0, hk1 = (tip - lt.hook_length_mm, tip) if sgn > 0 else (tip, tip + lt.hook_length_mm)
    hook = box([hk0, yc - bw / 2, tbz - lt.hook_height_mm], [hk1, yc + bw / 2, tbz + 0.1])
    tray = fuse(tray, beam, hook)
    feat(tp, "position_latch", lt, loc=[(hk0 + hk1) / 2, yc, tbz], beam_mm=[L, bw, bt], hook_mm=[lt.hook_length_mm, lt.hook_height_mm])
    defl = lt.hook_height_mm - tr.slide_clearance_mm
    sf = snap.check(rs, lt.snap_rule_id, mat.id, bt, defl, L, lt.max_strain_utilisation_ratio, "Tray position latch beam", lt.rule_id, lt.version, tp.part_no)
    out.findings.append(Finding(sf["check"], sf["status"], sf["message"], sf["rule_id"], sf["rule_version"], sf["part_no"], None, sf["suggested_fix"]))
    # retention of the pack in a swappable tray: strap slots in the tray floor
    if retention in ("strap", "strap_pad"):
        rr = pb.retention
        for fx in (-0.25, 0.25):
            sx = xc + fx * pack[0]
            for side in (-1, 1):
                ye = pk["min"][1] - pocket if side < 0 else pk["max"][1] + pocket
                ya, yb = (ye - rr.strap_slot_thickness_mm, ye) if side < 0 else (ye, ye + rr.strap_slot_thickness_mm)
                if ya < y0 + 0.01 or yb > y1 - 0.01:
                    raise BayError("BAY_STRAP_SLOT_DOES_NOT_FIT", f"The strap slot ({rr.strap_slot_thickness_mm:g} mm) does not fit between the pack pocket and the tray edge.", "Use retention 'latch' for this tray.", 422)
                tray = cut(tray, box([sx - rr.strap_slot_width_mm / 2, ya, tbz - 0.1], [sx + rr.strap_slot_width_mm / 2, yb, tbz + tbf + 0.1]))
        feat(tp, "strap_slot", rr, count=4)
        out.bom.append(_buy(f"{no}-STRAP", "Battery strap (hook-and-loop or similar)", 2, None, "strap slots PBY-RET-001; material and mass not in the rules", rr.rule_id))
        if retention == "strap_pad":
            out.bom.append(_buy(f"{no}-PAD", "Battery pad", 1, None, f"pad {rr.pad_thickness_mm:g} mm (PBY-RET-001); material and mass not in the rules", rr.rule_id))
    tp.shape = geo.single_solid(tray, tp.part_no)
    info["tray"]["underside_z_mm"] = round(tbz, 3)
    info["tray"]["box_mm"] = geo.bbox(tp.shape)
    return tp


def _interference(out: Out, shell: GenPart, tray: GenPart, ti: dict) -> None:
    """Move the tray to the first and last detent and measure the volume shared with the shell (must be 0): a real boolean check, not a box test."""
    import cadquery as cq
    xs = ti["detent_positions_x_mm"]
    worst = 0.0
    for x in (xs[0], xs[-1]):
        moved = tray.shape.moved(cq.Location(cq.Vector(x - ti["nominal_x_mm"], 0, 0)))
        common = shell.shape.intersect(moved)
        worst = max(worst, common.Volume() if common.Solids() else 0.0)
    ok = worst < 1e-3
    F(out, "bay.tray_interference", "PASS" if ok else "FAIL",
      (f"The tray does not touch the shell at the first and last of {len(xs)} detent position(s); shared volume {worst:.3f} mm3." if ok else
       f"The tray overlaps the shell by {worst:.1f} mm3 at an end detent."), "BGN-TRY-001", 1, tray.part_no,
      "" if ok else "Increase the rail or slide clearance through the rule approval flow.")
