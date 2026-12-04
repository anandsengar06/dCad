"""Fit-check prints: a reduced, fast-print version of the bay (and canopy) with datum features, go / no-go gauges, a clearance step gauge and engraved labels.

The team prints these first (FIT-PRT-001: reduced infill and walls) and verifies the fit with the REAL battery / payload / connector before any EPP step. Sizes follow the
generated bay (never invented): GO plug = pack size - tolerance, NO-GO plug = the pocket the battery sits in + NO-GO margin + tolerance (FIT-GAU-001). Labels are engraved
text; when the text engine is missing the part is still produced and a WARN says so. The result of a fit-check is a recorded PASS / FAIL / WAIVER (record.py).
"""
from __future__ import annotations

import cadquery as cq

from dronecad.generate.model import Finding, GenPart

from . import BayError, geo
from .bay import Out, F, feat, _buy
from .geo import box, cut, cyl, fuse, rounded_rect_prism


def engrave(shape, text: str, origin, normal, xdir, size: float, depth: float, out: Out | None = None, part_no: str | None = None):
    """Cut `text` into the face at `origin` (normal points OUT of the part). Returns the shape; on a text-engine failure the shape is unchanged and a WARN is added."""
    try:
        pl = cq.Plane(origin=tuple(origin), xDir=tuple(xdir), normal=tuple(normal))
        t = cq.Workplane(pl).text(text, size, -depth, combine=False, halign="center", valign="center").val()
        r = shape.cut(t)
        if r.Volume() >= shape.Volume() - 1e-6:
            raise ValueError("the text removed no material (face too small for the label)")
        return r.clean()
    except Exception as e:  # noqa: BLE001 - cosmetic label, never blocks the part
        if out is not None:
            F(out, "fitcheck.label", "WARN", f"Label '{text}' was not engraved on {part_no}: {str(e)[:100]}.", "FIT-GAU-001", 1, part_no,
              "The part is complete without the label; write the label with a marker, or install a font for the text engine.")
        return shape


def _frame(lx: float, ly: float, h: float, wall: float, z0: float, cx: float, cy: float):
    """A rectangular ring (plug gauge) or a solid block when the outline is too small for a hollow."""
    outer = box([cx - lx / 2, cy - ly / 2, z0], [cx + lx / 2, cy + ly / 2, z0 + h])
    if min(lx, ly) > 2 * wall + 1.0:
        return cut(outer, box([cx - lx / 2 + wall, cy - ly / 2 + wall, z0 - 1], [cx + lx / 2 - wall, cy + ly / 2 - wall, z0 + h + 1]))
    return outer


def build_fitcheck(res: dict, host, rs, mat, set_no: str, bay: Out, canopy: Out | None, printer, opts: dict) -> Out:
    out = Out()
    bf, ff, pb = rs.bay_generator, rs.fitcheck, rs.payload_bays
    fb, pr, ga = bf.fitcheck, ff.print_profile, ff.gauges
    env = res["envelope"]
    no = f"{bf.numbering.fitcheck_code}-{set_no}"
    shell = next(p for p in bay.parts if p.kind == "bay_shell")
    info = bay.info
    O_lo, O_hi = info["outer_mm"]["min"], info["outer_mm"]["max"]
    cav_lo, cav_hi = info["cavity_mm"]["min"], info["cavity_mm"]["max"]
    t, tf = bf.shell.wall_thickness_mm, bf.shell.floor_thickness_mm
    cz = cav_lo[2]
    pack = env["pack_mm"]
    pocket = pb.clearance.print_pocket_clearance_mm
    tol, ngm, pw = ga.gauge_tolerance_mm, ga.nogo_margin_mm, ga.plug_wall_thickness_mm
    kind = res["item"]["kind"]
    gauges = list(opts.get("gauges") or ga.default_gauges)
    bad = [g for g in gauges if g not in ("battery", "payload", "connector_footprint", "keep_out")]
    if bad:
        raise BayError("FITCHECK_GAUGE_INVALID", f"Unknown gauge kind(s): {', '.join(bad)}.", "Allowed: battery, payload, connector_footprint, keep_out.", 422)
    items_missing: list[dict] = []

    # --- trimmed bay coaster with datum pins
    win_top = None
    wi = info.get("window") or {}
    if wi.get("kind") in ("connector_window", "cable_hole") and wi.get("face") in ("+x", "-x", "+y", "-y"):
        ctr = wi["centre_mm"]
        sz = wi["size_mm"]
        win_top = ctr[2] + sz[1] / 2 + bf.window.min_web_mm
    z_cut = max(cz + fb.trim_wall_height_mm, win_top if win_top is not None else -1e9)
    coaster = shell.shape.intersect(box([O_lo[0] - 100, O_lo[1] - 100, O_lo[2] - 100], [O_hi[0] + 100, O_hi[1] + 100, z_cut]))
    pins = [(O_lo[0] + t / 2, O_lo[1] + t / 2), (O_hi[0] - t / 2, O_hi[1] - t / 2)]
    for px, py in pins:
        coaster = fuse(coaster, cyl([px, py, z_cut - 0.5], 2, fb.datum_pin_diameter_mm, fb.datum_pin_height_mm + 0.5))
    cp = GenPart(f"{no}-BAY", "Fit-check bay coaster (reduced print)", "fit_bay", coaster, mat.id, "print")
    feat(cp, "fit_coaster", fb, trim_height_mm=round(z_cut - cz, 2), datum_pins=2)
    ww = O_hi[1] - O_lo[1]
    # labels on the outer -Y wall face (vertical) and +x end
    label = f"{no} BAY"
    cp.shape = engrave(cp.shape, label, [(O_lo[0] + O_hi[0]) / 2, O_lo[1], cz + min(6.0, (z_cut - cz) / 2)], [0, -1, 0], [-1, 0, 0],
                       min(ga.engraving_height_mm, 0.6 * (z_cut - cz)), ga.engraving_depth_mm, out, cp.part_no)
    cp.shape = geo.single_solid(cp.shape, cp.part_no)
    out.parts.append(cp)
    if z_cut > cz + fb.trim_wall_height_mm + 1e-9:
        F(out, "fitcheck.trim", "INFO", f"The coaster walls are {z_cut - cz:g} mm high instead of {fb.trim_wall_height_mm:g} mm so that the connector window is part of the print (FIT-PRT-001).", pr.rule_id, pr.version, cp.part_no)

    # --- datum plate (sits on the coaster rim, registers on the two pins)
    pad = 6.0
    pl = box([O_lo[0] - pad, O_lo[1] - pad, z_cut], [O_hi[0] + pad, O_hi[1] + pad, z_cut + fb.base_plate_thickness_mm])
    pl = cut(pl, box([cav_lo[0], cav_lo[1], z_cut - 1], [cav_hi[0], cav_hi[1], z_cut + fb.base_plate_thickness_mm + 1]))
    for px, py in pins:
        pl = cut(pl, cyl([px, py, z_cut - 1], 2, fb.datum_pin_diameter_mm + 2 * fb.datum_hole_clearance_mm, fb.base_plate_thickness_mm + 2))
    dp = GenPart(f"{no}-DTM", "Fit-check datum plate (reduced print)", "fit_datum", pl, mat.id, "print")
    feat(dp, "datum_holes", fb, holes=2, hole_diameter_mm=round(fb.datum_pin_diameter_mm + 2 * fb.datum_hole_clearance_mm, 2))
    zt_ = z_cut + fb.base_plate_thickness_mm
    dp.shape = engrave(dp.shape, f"{no} DATUM", [(O_lo[0] + O_hi[0]) / 2, O_lo[1] - pad / 2, zt_], [0, 0, 1], [1, 0, 0],
                       min(ga.engraving_height_mm, pad * 0.7), ga.engraving_depth_mm, out, dp.part_no)
    dp.shape = geo.single_solid(dp.shape, dp.part_no)
    out.parts.append(dp)
    F(out, "fitcheck.datum", "PASS", f"Datum plate registers on the two coaster pins ({fb.datum_pin_diameter_mm:g} mm pins, holes {fb.datum_pin_diameter_mm + 2 * fb.datum_hole_clearance_mm:g} mm).", fb.rule_id, fb.version, dp.part_no)

    # --- gauges (printed in the plane z = 0, centred on their own outline; tag with engraved text)
    ghh = min(fb.trim_wall_height_mm, pack[2])
    ti = info.get("tray")
    pocket_xy = list(ti["inner_mm"]) if ti else [cav_hi[0] - cav_lo[0], cav_hi[1] - cav_lo[1]]
    gauge_rows = []

    def plug(part_tail, name, lx, ly, h, label_txt, rule):
        sh = _frame(lx, ly, h, pw, 0.0, 0.0, 0.0)
        # label tab on the long side
        tab_w, tab_l = max(lx, 28.0), ga.engraving_height_mm + 3
        tab = box([-tab_w / 2, ly / 2 - 0.2, 0.0], [tab_w / 2, ly / 2 + tab_l, fb.label_plate_thickness_mm])
        sh = fuse(sh, tab)
        sh = engrave(sh, label_txt, [0, ly / 2 + tab_l / 2 + 0.1, fb.label_plate_thickness_mm], [0, 0, 1], [1, 0, 0], min(ga.engraving_height_mm, tab_l - 1.5), ga.engraving_depth_mm, out, f"{no}-{part_tail}")
        p = GenPart(f"{no}-{part_tail}", name, "fit_gauge", sh, mat.id, "print")
        feat(p, "gauge", ga, outline_mm=[round(lx, 2), round(ly, 2)], height_mm=round(h, 2), label=label_txt)
        p.shape = geo.single_solid(p.shape, p.part_no)
        out.parts.append(p)
        gauge_rows.append({"part_no": p.part_no, "outline_mm": [round(lx, 2), round(ly, 2)], "height_mm": round(h, 2), "label": label_txt})
        return p
    which = "battery" if kind == "battery" else "payload"
    if which in gauges or (kind == "battery" and "battery" in gauges):
        gx, gy = pack[0] - tol, pack[1] - tol
        plug("GGO", f"{kind.title()} GO gauge", gx, gy, ghh, f"GO {gx:.1f}x{gy:.1f}", ga.rule_id)
        nx, ny = pocket_xy[0] + ngm + tol, pocket_xy[1] + ngm + tol
        plug("GNG", f"{kind.title()} NO-GO gauge", nx, ny, ghh, f"NOGO {nx:.1f}x{ny:.1f}", ga.rule_id)
        F(out, "fitcheck.gauge", "PASS", f"GO gauge {gx:.2f} x {gy:.2f} mm (pack {pack[0]:g} x {pack[1]:g} minus tolerance {tol:g}); NO-GO gauge {nx:.2f} x {ny:.2f} mm (pocket {pocket_xy[0]:.2f} x {pocket_xy[1]:.2f} + margin {ngm:g} + tolerance {tol:g}); {ga.rule_id}.",
          ga.rule_id, ga.version, f"{no}-GGO")
    elif which not in gauges:
        F(out, "fitcheck.gauge", "INFO", f"No {which} gauge: '{which}' is not in the selected gauge list.", ga.rule_id, ga.version)
    zinfo = env["zone_info"] or {}
    conn = next((c for c in res["connectors"] if c["checked"] and c["role"] == "power" and c["footprint"]), None)
    cn_part = None
    if "connector_footprint" in gauges:
        if conn is None:
            F(out, "fitcheck.connector_gauge", "WARN", "No connector footprint is known (the connector check was skipped or the footprint is missing), so no connector gauge was generated. The mandatory fit-check items "
              "connector_footprint and connector_mating stay open until a footprint is entered and the set is regenerated, or an approver records a waiver.", ga.rule_id, ga.version, None,
              "Measure the connector housing, enter connector_footprint_mm and generate again.")
            items_missing += ["connector_footprint", "connector_mating"]
        else:
            hs = conn["footprint"]["housing_mm"]
            cn_part = plug("GCN", f"Connector gauge {conn['id']}", hs[1], hs[2], min(hs[0], 25.0), f"CON {hs[1]:g}x{hs[2]:g}", ga.rule_id)
    if "keep_out" in gauges and zinfo:
        wu, wv = zinfo["width_mm"]
        plug("GKO", "Connector access keep-out gauge", wu, wv, min(zinfo["depth_mm"], 40.0), f"KEEPOUT {wu:g}x{wv:g}x{zinfo['depth_mm']:g}", pb.connector_zone.rule_id)

    # --- clearance step gauge
    gap = round(pocket + pb.clearance.min_clearance_side_mm, 4)
    n = fb.step_gauge_count
    stp = fb.step_gauge_step_mm
    tabw = fb.step_gauge_nominal_width_mm
    pitch = 10.0
    sg = box([0, 0, 0], [n * pitch, tabw, 1.2])
    widths = []
    for k in range(n):
        wk = round(gap + (k - (n - 1) / 2.0) * stp, 4)
        widths.append(wk)
        sg = fuse(sg, box([k * pitch, 0, 0], [k * pitch + pitch - 2.0, tabw, max(wk, 1.3)]))
    sg = engrave(sg, f"{widths[0]:.2f}-{widths[-1]:.2f}", [n * pitch / 2, tabw / 2, 1.2], [0, 0, 1], [1, 0, 0], min(ga.engraving_height_mm, tabw - 0.6), ga.engraving_depth_mm * 0.5, out, f"{no}-STP")
    sp = GenPart(f"{no}-STP", "Clearance step gauge", "fit_step", sg, mat.id, "print")
    feat(sp, "step_gauge", fb, steps=n, step_mm=stp, widths_mm=widths)
    sp.shape = geo.single_solid(sp.shape, sp.part_no)
    out.parts.append(sp)
    F(out, "fitcheck.step_gauge", "PASS", f"Step gauge with {n} steps of {stp:g} mm from {widths[0]:g} to {widths[-1]:g} mm, centred on the side gap {gap:g} mm (pocket clearance {pocket:g} + side clearance {pb.clearance.min_clearance_side_mm:g}).",
      fb.rule_id, fb.version, sp.part_no)

    # --- canopy fit-check: opening plate + flat cover that drops into it
    if canopy is not None:
        ci = canopy.info
        L, W = ci["opening_mm"]
        cx, cy = ci["centre_mm"]
        cn = rs.canopy
        r = ci["corner_radius_mm"]
        fit = cn.canopy.fit_clearance_mm
        bt = fb.base_plate_thickness_mm
        zb = 0.0
        opn = rounded_rect_prism(cx, cy, L + 2 * fb.datum_pin_diameter_mm * 3, W + 2 * fb.datum_pin_diameter_mm * 3, r + fb.datum_pin_diameter_mm * 3, zb, zb + bt).cut(
            rounded_rect_prism(cx, cy, L, W, r, zb - 1, zb + bt + 1))
        opn = engrave(opn, f"{no} OPENING {L:.0f}x{W:.0f}", [cx, cy + W / 2 + fb.datum_pin_diameter_mm * 1.5, zb + bt], [0, 0, 1], [1, 0, 0], min(ga.engraving_height_mm, fb.datum_pin_diameter_mm * 2), ga.engraving_depth_mm, out, f"{no}-OPN")
        op = GenPart(f"{no}-OPN", "Fit-check canopy opening plate", "fit_canopy_opening", geo.single_solid(opn, f"{no}-OPN"), mat.id, "print")
        feat(op, "opening_plate", cn.opening, opening_mm=[L, W])
        out.parts.append(op)
        cov = rounded_rect_prism(cx, cy, L - 2 * fit, W - 2 * fit, max(r - fit, 0.0), zb, zb + cn.canopy.thickness_print_mm)
        fr, fd = bf.canopy.finger_notch_radius_mm, bf.canopy.finger_notch_depth_mm
        cov = cut(cov, cyl([cx - (L / 2 - fit) - (fr - fd), cy, zb - 1], 2, 2 * fr, cn.canopy.thickness_print_mm + 2)) if fd < fr and W > 2 * fr else cov
        cov = engrave(cov, f"{no} CVR", [cx, cy, zb + cn.canopy.thickness_print_mm], [0, 0, 1], [1, 0, 0], min(ga.engraving_height_mm, W / 4), ga.engraving_depth_mm * 0.5, out, f"{no}-CFC")
        cv = GenPart(f"{no}-CFC", "Fit-check flat canopy cover", "fit_canopy_cover", geo.single_solid(cov, f"{no}-CFC"), mat.id, "print")
        feat(cv, "flat_cover", cn.canopy, thickness_mm=cn.canopy.thickness_print_mm, fit_clearance_mm=fit)
        out.parts.append(cv)

    # --- mass, orientation, plates, time estimate (FIT-PRT-001 profile)
    from dronecad.generate.design import print_part_mass
    from dronecad.generate.orientation import choose_orientation, layout_plates, tessellate
    proc = rs.process("print")
    est_rows, total_h = [], 0.0
    te = ff.time_estimate
    for p in out.parts:
        kg, note = print_part_mass(p.shape, mat, proc, pr.infill_pct, [p.shape])
        p.mass_kg, p.mass_note = kg, note + f"; fit-check infill {pr.infill_pct:g} %, {pr.wall_line_count} wall lines ({pr.rule_id})"
        if te is not None:
            eff_cm3 = kg / (1e-9 * mat.density_kg_m3 * (1 + mat.mass_allowance_pct / 100.0)) / 1000.0
            rate = te.rate_cm3_per_h(printer.id, mat.id)
            h = eff_cm3 / rate * te.layer_time_factor_ratio
            total_h += h
            est_rows.append({"part_no": p.part_no, "deposited_cm3": round(eff_cm3, 2), "hours": round(h, 3)})
    info = {"gauges": gauge_rows, "step_widths_mm": widths, "trim_z_mm": round(z_cut, 2), "datum_pins_mm": [[round(a, 2), round(b, 2)] for a, b in pins], "missing_items": items_missing,
            "print_profile": {"infill_pct": pr.infill_pct, "wall_line_count": pr.wall_line_count, "rule_id": pr.rule_id},
            "time_estimate": None if te is None else {"hours": round(total_h, 2), "per_part": est_rows, "rule_id": te.rule_id,
                                                      "basis": f"deposited volume / {te.default_deposition_cm3_per_h:g} cm3/h x {te.layer_time_factor_ratio:g}; an ESTIMATE, the slicer is authoritative"}}
    if te is None:
        F(out, "fitcheck.time", "INFO", "No print-time estimate: the time_estimate section of fitcheck.yaml is absent.", ff.print_profile.rule_id, ff.print_profile.version)
    if pr.include_frame_slice:
        F(out, "fitcheck.frame_slice", "INFO", "FIT-PRT-001 include_frame_slice is true, but a slice of the host frame is not generated: the host geometry is never copied. Bring the real fuselage frame to the fit check.",
          pr.rule_id, pr.version)
    if pr.region_margin_mm:
        F(out, "fitcheck.region", "INFO", f"The whole bay footprint is printed; region_margin_mm {pr.region_margin_mm:g} (FIT-PRT-001) is not used in this version.", pr.rule_id, pr.version)
    out.info = info
    return out


def items_for(res: dict, rs, fit_out: Out, has_canopy: bool, swappable: bool, has_harness_channel: bool, has_iface: bool, tray_travel_needed: float | None) -> list[dict]:
    """The record checklist of this set: every FIT-REC-001 item that applies, with what to check. Mandatory items always stay (open until tested or waived)."""
    rec = rs.fitcheck.record
    kind = res["item"]["kind"]
    missing = set(fit_out.info.get("missing_items", []))
    base = {
        "battery_go": ("GO gauge and the real " + kind + " enter the pocket", "Put the GO gauge and then the real item into the printed pocket (tray or coaster).", None),
        "battery_nogo": ("NO-GO gauge does not enter the pocket", "Try the NO-GO gauge: it must NOT go in; a pocket this loose is too large.", None),
        "payload_go": ("Payload interface plate: GO", "Offer the real payload mounting face to the interface plate.", None),
        "payload_nogo": ("Payload interface plate: NO-GO", "The NO-GO gauge must not enter.", None),
        "connector_footprint": ("Real connector housing passes the window", "Pass the real mated connector (and the connector gauge) through the window / cable hole.", None),
        "connector_mating": ("Connector mates and unmates with the access zone free", "Mate and unmate the real connector in the fitted coaster; the keep-out gauge shows the free zone.", None),
        "latch": ("Position latch clicks into every detent", "Slide the tray through all detents; the latch must click and hold, and release by hand.", None),
        "tray_travel": ("Tray travel covers the CG range", "Measure the tray travel with the real battery in the coaster.", {"min": tray_travel_needed, "unit": "mm"} if tray_travel_needed else None),
        "harness_cable": ("Cable runs in the channel without strain", "Route the real harness through the window and channel; check the bend radius.", None),
        "bay_mass": ("Printed bay mass matches the estimate", "Weigh the printed set (record grams).", None),
        "canopy_battery_tool": ("Battery and tool pass the canopy opening", "Pass the real battery and a hand / tool through the opening plate.", None),
        "canopy_finger": ("Finger notch is usable", "Lift the flat cover out of the opening plate with a finger.", None),
        "canopy_latch": ("Latch features engage", "Check the latch points on the real fuselage with the template.", None),
    }
    applies = {"battery_go", "battery_nogo", "connector_footprint", "connector_mating", "bay_mass"}
    if swappable:
        applies |= {"latch", "tray_travel"}
    if has_harness_channel:
        applies.add("harness_cable")
    if has_canopy:
        applies |= {"canopy_battery_tool", "canopy_finger", "canopy_latch"}
    if has_iface:
        applies |= {"payload_go", "payload_nogo"}
    out = []
    for it in list(rec.mandatory_items) + [i for i in rec.optional_items if i not in rec.mandatory_items]:
        mand = it in rec.mandatory_items
        if not mand and it not in applies:
            continue
        label, how, exp = base.get(it, (it, "", None))
        out.append({"id": it, "label": label, "how": how, "mandatory": mand, "testable": it not in missing, "expected": exp,
                    "blocked_reason": ("No connector footprint was available when this set was generated, so there is no gauge for it; enter the measured footprint and generate again, or an approver records a waiver."
                                       if it in missing else None)})
    return out
