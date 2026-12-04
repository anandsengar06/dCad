"""Orchestrator: bay check result -> printable bay set (bay + optional canopy + optional fit-check) with mass, CG items, BOM rows, print orientation, plates and findings.

Pure given (check result, host, rule set, request): deterministic, no clock. Never changes the host. Returns a `SetResult`; the service stores the summary and the package files.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import trimesh

from dronecad.bay.clearance import fit_box
from dronecad.generate.design import print_part_mass
from dronecad.generate.model import Finding, GenPart
from dronecad.generate.orientation import choose_orientation, layout_plates, tessellate
from dronecad.rules.cr_common import CrRuleError, require_bay_generator, require_canopy, require_fitcheck, require_payload_bays

from . import DISCLAIMER, BayError, geo
from . import bay as bay_mod, canopy as canopy_mod, fitcheck as fit_mod
from .bay import Out

ALLOWED = {"bay", "canopy", "fitcheck", "printer_id", "material_id", "payload_interface_id"}
BAY_OPTS = {"mount", "ribs", "cable_channel"}


@dataclass
class SetResult:
    parts: list[GenPart]
    findings: list[Finding]
    bom: list[dict]
    plates: list[dict]
    fit_plates: list[dict]
    summary: dict
    mass_items: list[dict]
    fit_items: list[dict]
    notes: list[str] = field(default_factory=list)
    extras: dict = field(default_factory=dict)


def parse_request(raw: dict, rs) -> dict:
    if not isinstance(raw, dict):
        raise BayError("BAYSET_INPUT_INVALID", "The request body must be an object.", "Send a JSON object {check: {...}, bay?, canopy?, fitcheck?}.", 422)
    extra = sorted(set(raw) - ALLOWED - {"check"})
    if extra:
        raise BayError("BAYSET_INPUT_INVALID", f"Unknown field(s): {', '.join(extra)}.", f"Allowed: check (the bay-check request) and {', '.join(sorted(ALLOWED))}.", 422)
    if not isinstance(raw.get("check"), dict):
        raise BayError("BAYSET_INPUT_INVALID", "check is missing: give the bay-check request (battery / payload, position_mm, swappable, retention, ...).",
                       "The same body as POST /api/designs/{id}/bay/check; the generator runs that check first.", 422)
    bay = dict(raw.get("bay") or {})
    bad = sorted(set(bay) - BAY_OPTS)
    if bad:
        raise BayError("BAYSET_INPUT_INVALID", f"Unknown bay option(s): {', '.join(bad)}.", f"Allowed: {', '.join(sorted(BAY_OPTS))}.", 422)
    if bay.get("mount", "flange") not in ("flange", "none"):
        raise BayError("BAYSET_INPUT_INVALID", "bay.mount must be 'flange' or 'none'.", "Use mount: 'flange' or mount: 'none'.", 422)
    for k in ("ribs", "cable_channel"):
        if k in bay and not isinstance(bay[k], bool):
            raise BayError("BAYSET_INPUT_INVALID", f"bay.{k} must be true or false.", "Send a JSON boolean.", 422)
    fc = raw.get("fitcheck", True)
    if fc is not None and not isinstance(fc, (bool, dict)):
        raise BayError("BAYSET_INPUT_INVALID", "fitcheck must be true, false or {gauges: [...]}.", "Use fitcheck: true, false or {gauges: [battery, payload, connector_footprint, keep_out]}.", 422)
    if isinstance(fc, dict) and set(fc) - {"gauges"}:
        raise BayError("BAYSET_INPUT_INVALID", "fitcheck accepts only {gauges: [...]}.", "Use fitcheck: true, false or {gauges: [battery, payload, connector_footprint, keep_out]}.", 422)
    out = {"check": raw["check"], "bay": bay, "fitcheck": fc if fc else None, "printer_id": raw.get("printer_id"), "material_id": raw.get("material_id"),
           "payload_interface_id": raw.get("payload_interface_id")}
    out["canopy"] = canopy_mod.parse_options(rs, raw["canopy"]) if raw.get("canopy") is not None else None
    if raw.get("canopy") is not None:
        require_canopy(rs)
    return out


def check_request_for(req: dict) -> dict:
    """The bay-check body to run: the user's request plus the canopy opening when a canopy is wanted (the generator never edits what the user typed otherwise)."""
    c = dict(req["check"])
    if req["canopy"] is not None:
        c["canopy"] = {"swap_direction": "top", "opening_length_mm": req["canopy"]["opening_length_mm"], "opening_width_mm": req["canopy"]["opening_width_mm"]}
    return c


def _pick(rs, printer_id, material_id):
    try:
        printer = rs.printer(printer_id)
    except StopIteration:
        raise BayError("PRINTER_UNKNOWN", f"Printer '{printer_id}' is not in printers.yaml.", f"Known: {', '.join(p.id for p in rs.printers.printers)}.", 422)
    mid = material_id or printer.supported_materials[0]
    if mid not in printer.supported_materials:
        raise BayError("MATERIAL_NOT_ON_PRINTER", f"Printer '{printer.id}' is not configured to print '{mid}' (allowed: {', '.join(printer.supported_materials)}).", "Pick an allowed material.", 422)
    mat = rs.material(mid)
    if mat.requires_hardened_nozzle and printer.nozzle_material != "hardened_steel":
        raise BayError("NOZZLE_NOT_SUITABLE", f"'{mid}' is abrasive and needs a hardened-steel nozzle; '{printer.id}' has {printer.nozzle_material}.", "Choose another material or printer.", 422)
    return printer, mat


def generate_set(res: dict, host, rs, req: dict, set_no: str, cg_fn=None) -> SetResult:
    """res: result of run_check for check_request_for(req). cg_fn(mass_items) -> {"before": .., "after": ..} or None."""
    try:
        bf = require_bay_generator(rs)
        require_payload_bays(rs)
    except CrRuleError as e:
        raise BayError(e.code, e.message, e.hint, e.status)
    fit = res["fit"]
    if fit["status"] == "NOT_RUN":
        raise BayError("BAY_HOST_UNKNOWN", "There is no host geometry or typed available space, so the bay cannot be fitted.", "Type the available interior box (available_mm) or use a design with generated geometry.", 422)
    if fit["status"] != "FIT":
        bad = [r["label"] for r in fit["rows"] if not r["fits"]]
        raise BayError("BAY_ENVELOPE_DOES_NOT_FIT", f"The required bay envelope does not fit the host: {'; '.join(bad)}. Nothing was generated.",
                       "Move the wanted position, use a smaller item, change the swap direction or enlarge the host space (see the bay check), then generate again. The uploaded geometry is never changed.", 409)
    printer, mat = _pick(rs, req.get("printer_id"), req.get("material_id"))
    proc = rs.process("print")
    all_parts: list[GenPart] = []
    findings: list[Finding] = []
    bom: list[dict] = []
    notes: list[str] = []

    bay = bay_mod.build_bay(res, host, rs, mat, proc, set_no, req["bay"])
    all_parts += bay.parts
    findings += bay.findings
    bom += bay.bom
    # --- the generated shell must fit the host (flange, ribs, handle included)
    ob = {"min": [10 ** 9] * 3, "max": [-10 ** 9] * 3}
    for p in bay.parts:
        b = geo.bbox(p.shape)
        ob = {"min": [min(ob["min"][k], b["min"][k]) for k in range(3)], "max": [max(ob["max"][k], b["max"][k]) for k in range(3)]}
    r = fit_box(host, ob, (res["envelope"]["position_mm"][1], res["envelope"]["position_mm"][2]))
    if not r["fits"]:
        short = ", ".join(f"{f} short by {-v:g} mm" for f, v in r["margins_mm"].items() if v is not None and v < 0) or "outside the host section"
        raise BayError("BAY_SHELL_DOES_NOT_FIT", f"The printed shell outer box {[round(ob['max'][k] - ob['min'][k], 1) for k in range(3)]} mm (walls, flange, ribs, rails, handle) does not fit the host: {short}. Nothing was generated.",
                       "The shell is built OUTSIDE the bay envelope. Enlarge the host space, try bay mount 'none' or ribs false, or move / shrink the item. The shell is never shrunk silently.", 409)
    findings.append(Finding("bay.shell_fit", "PASS", f"The printed shell outer box {[round(ob['max'][k] - ob['min'][k], 1) for k in range(3)]} mm fits the host (smallest margin {r['worst_margin_mm']} mm).",
                            "BGN-SHL-001", 1, None, None, ""))

    # --- optional payload interface plate
    if req.get("payload_interface_id"):
        pl = _interface_plate(res, rs, mat, bf, set_no, req["payload_interface_id"], bay)
        all_parts.append(pl[0])
        findings += pl[1]
        bom += pl[2]

    # --- canopy
    can: Out | None = None
    if req["canopy"] is not None:
        can = canopy_mod.build_canopy(res, host, rs, mat, set_no, req["canopy"])
        all_parts += can.parts
        findings += can.findings
        bom += can.bom
    aircraft_parts = list(all_parts)

    # --- fit-check
    fit_out: Out | None = None
    if req["fitcheck"] is not None:
        try:
            require_fitcheck(rs)
        except CrRuleError as e:
            raise BayError(e.code, e.message, e.hint, e.status)
        fit_out = fit_mod.build_fitcheck(res, host, rs, mat, set_no, bay, can, printer, req["fitcheck"] if isinstance(req["fitcheck"], dict) else {})
        findings += fit_out.findings
        bom += fit_out.bom

    # --- mass, orientation, plates for the aircraft parts
    infill = proc.default_infill_pct
    mesh_of: dict[str, trimesh.Trimesh] = {}
    for p in all_parts:
        p.mass_kg, p.mass_note = print_part_mass(p.shape, mat, proc, infill, ())
        p.mass_note += " (thin walls print solid; set the infill in the slicer)"
    allp = all_parts + (fit_out.parts if fit_out else [])
    for p in allp:
        m = tessellate(p.shape)
        geo_ok = abs(m.volume - p.shape.Volume()) <= 0.02 * p.shape.Volume() + 1.0
        if not geo_ok:
            raise BayError("BAY_MESH_MISMATCH", f"The triangulation of {p.part_no} does not match its solid (volume {m.volume:.0f} vs {p.shape.Volume():.0f} mm3).", "Internal geometry error; report the input hash.", 500)
        p.orientation = _orient(m, printer, proc)
        mesh_of[p.part_no] = m
        o = p.orientation
        if not o["fits"]:
            findings.append(Finding("print.build_volume", "FAIL", f"{p.part_no} ({o['size_mm'][0]:.0f} x {o['size_mm'][1]:.0f} x {o['size_mm'][2]:.0f} mm) does not fit the {printer.id} build volume {printer.build_volume_mm} mm in any orientation.",
                                    proc.rule_id, proc.version, p.part_no, None, "Print on a larger printer or reduce the bay (smaller item, ribs false, flange none)."))
        else:
            findings.append(Finding("print.build_volume", "PASS", f"{p.part_no} fits the {printer.id} build volume ({o['size_mm'][0]:.0f} x {o['size_mm'][1]:.0f} x {o['size_mm'][2]:.0f} mm printed).", proc.rule_id, proc.version, p.part_no))
        if o["supports_needed"]:
            findings.append(Finding("print.supports", "WARN", f"{p.part_no} needs supports in its best orientation (overhang {o['overhang_area_mm2']:.0f} mm2, est. support {o['support_volume_mm3'] / 1000:.1f} cm3). {o['reason']}",
                                    proc.rule_id, proc.version, p.part_no, None, "Check the slicer's support preview; cavities and channels may be printed with tree supports."))
    # min wall / rib
    used = {"shell wall": bf.shell.wall_thickness_mm, "shell floor": bf.shell.floor_thickness_mm}
    if any(p.kind == "bay_tray" for p in bay.parts):
        used.update({"tray wall": bf.tray.wall_thickness_mm, "tray floor": bf.tray.floor_thickness_mm, "latch beam": bf.latch.beam_thickness_mm})
    if can is not None:
        rs_c = rs.canopy
        used.update({"canopy cover": rs_c.canopy.thickness_print_mm, "canopy frame": rs_c.rim.edge_frame_thickness_mm})
    lo_name = min(used, key=used.get)
    findings.append(Finding("print.min_wall", "PASS" if used[lo_name] >= proc.min_wall_thickness_mm - 1e-9 else "FAIL",
                            f"Thinnest wall used: {lo_name} {used[lo_name]:g} mm against the print minimum wall {proc.min_wall_thickness_mm:g} mm ({proc.rule_id}); ribs {bf.shell.rib_thickness_mm:g} mm against the minimum rib {proc.min_rib_thickness_mm:g} mm.",
                            proc.rule_id, proc.version, None, None, ""))
    plates = _plates(all_parts, printer, proc, 10 ** 6)
    fit_plates = _plates(fit_out.parts, printer, proc, rs.fitcheck.print_profile.max_parts_per_plate_count) if fit_out else []
    for pl in plates:
        pl["scope"] = "aircraft"
    for pl in fit_plates:
        pl["scope"] = "fitcheck"
    # --- BOM
    rows = []
    for p in all_parts:
        rows.append(_make_row(p, mat, True))
    if fit_out:
        for p in fit_out.parts:
            rows.append(_make_row(p, mat, False))
    rows += bom
    # --- mass items (aircraft parts that are fitted; the template is a tool) and CG
    mass_items = []
    for p in all_parts:
        if p.kind == "canopy_template":
            continue
        c = geo.centroid(p.shape)
        mass_items.append({"name": p.part_no, "part_no": p.part_no, "mass_g": round(p.mass_kg * 1000, 3), "centroid_mm": c, "box_mm": geo.bbox(p.shape), "kind": p.kind})
    unpositioned = [{"part_no": b["part_no"], "name": b["name"], "qty": b["qty"], "mass_each_g": b["mass_each_g"]} for b in bom if b["mass_each_g"] is not None and b["part_no"].split("-")[-1] not in ("FSCR", "FINS")]
    printed_g = sum(m["mass_g"] for m in mass_items)
    items = fit_mod.items_for(res, rs, fit_out, can is not None, bool(res["envelope"]["swappable"]), bool((bay.info.get("window") or {}).get("channel")), bool(req.get("payload_interface_id")),
                              res["tray"].get("travel_needed_mm") if res["tray"].get("status") == "OK" else None) if fit_out else []
    cg = cg_fn(mass_items) if cg_fn is not None else None
    if cg and can is not None and cg.get("shift_pct_mac") is not None:
        cr = rs.canopy.integration
        if abs(cg["shift_pct_mac"]) >= cr.cg_shift_warn_pct_mac:
            findings.append(Finding("canopy.cg_shift", "WARN", f"Adding the printed set moves the CG by {cg['shift_pct_mac']:+.2f} % MAC (>= {cr.cg_shift_warn_pct_mac:g} %, {cr.rule_id}).", cr.rule_id, cr.version, None, None, "Move masses or ballast; see the balance page."))
    if can is not None:
        cr = rs.canopy.integration
        findings.append(Finding("canopy.hatch_merge", "INFO", f"Merging the canopy with the root-pin hatch ({cr.merge_with_rule_id}) is not generated; the canopy is a separate printed set.", cr.rule_id, cr.version))
    # --- always-WARN flags
    flags = [{"rule_id": f.rule_id, "rule_version": f.version, "topic": f.topic, "status": f.status_emitted, "text": f.text, "required_signoff_role": f.required_signoff_role, "file": "bay_generator"} for f in bf.flags]
    flags += [{"rule_id": f["rule_id"], "rule_version": f["rule_version"], "topic": f["topic"], "status": f["status"], "text": f["text"], "required_signoff_role": f["required_signoff_role"], "file": f["file"]}
              for f in res["flags"] if not f["rule_id"].startswith("CNP") or can is not None for f in [{"rule_id": f["rule_id"], "rule_version": f["rule_version"], "topic": f["check"].replace("flag.", ""), "status": f["status"], "text": f["message"],
                                                                                                           "required_signoff_role": (f["suggested_fix"] or "").replace("Sign-off role: ", "").rstrip("."), "file": "canopy" if f["rule_id"].startswith("CNP") else "payload_bays"}]]
    counts = {s: sum(1 for f in findings if f.status == s) for s in ("PASS", "WARN", "FAIL", "INFO")}
    summary = {"printer_id": printer.id, "material_id": mat.id, "swappable": res["envelope"]["swappable"], "retention": res["envelope"]["retention"], "item": res["item"]["name"], "item_kind": res["item"]["kind"],
               "parts": [{"part_no": p.part_no, "name": p.name, "kind": p.kind, "mass_g": round(p.mass_kg * 1000, 2), "volume_cm3": round(p.shape.Volume() / 1000, 2), "bbox_mm": geo.bbox(p.shape),
                          "centroid_mm": geo.centroid(p.shape), "in_aircraft": p in all_parts and p.kind != "canopy_template", "orientation": {k: p.orientation[k] for k in ("build_direction", "size_mm", "fits", "supports_needed", "stable")},
                          "features": [f.to_dict() for f in p.features]} for p in allp],
               "printed_mass_g": round(printed_g, 2), "counts": counts, "plates": len(plates), "fit_plates": len(fit_plates), "info": {"bay": _jsonable(bay.info), "canopy": None if can is None else _jsonable(can.info),
                                                                                                                                       "fitcheck": None if fit_out is None else _jsonable(fit_out.info)},
               "unpositioned_hardware": unpositioned, "disclaimer": DISCLAIMER}
    if cg:
        summary["cg"] = cg
    return SetResult(allp, findings, rows, plates, fit_plates, summary, mass_items, items, notes, {"flags": flags, "meshes": mesh_of, "canopy_svg": None if can is None else can.info.get("svg"), "aircraft_parts": [p.part_no for p in all_parts]})


def _orient(mesh, printer, proc) -> dict:
    """Print orientation. A plate-like part (thinnest bounding-box side under 20 % of the next) is laid flat on its large face, best of the two flips; everything else uses the shared
    orientation chooser (least support, stable, fits the bed)."""
    import numpy as np
    from dronecad.generate import orientation as ori
    ext = np.asarray(mesh.bounds[1] - mesh.bounds[0], float)
    order = np.argsort(ext)
    if ext[order[0]] >= 0.2 * ext[order[1]]:
        return choose_orientation(mesh, printer, proc, structural=False)
    thin = int(order[0])
    best = None
    margin = proc.plate_margin_mm
    bed = [v - 2 * margin for v in printer.build_volume_mm]
    for sign in (1.0, -1.0):
        up = np.zeros(3)
        up[thin] = sign
        R = trimesh.geometry.align_vectors(up, [0, 0, 1])
        ev = ori._evaluate(mesh, R, proc.max_overhang_deg)
        fits = bool(np.all(ev["size"][np.argsort(-ev["size"])] <= np.array(sorted(bed, reverse=True)) + 1e-6)) or bool(np.all(ev["size"] <= np.array(bed) + 1e-6))
        key = (not fits, round(ev["support_vol"], 1), round(ev["overhang"], 1), -round(ev["contact"], 1), -sign)
        if best is None or key < best[0]:
            best = (key, up, R, ev, fits)
    _, up, R, ev, fits = best
    lo = mesh.copy()
    lo.apply_transform(R)
    T = np.eye(4)
    T[:3, 3] = -lo.bounds[0]
    M2 = T @ R
    supports = ev["overhang"] > ori.SUPPORT_AREA_FRACTION * ev["total_area"]
    return {"build_direction": f"flat on the large face ({'+-'[int(up[thin] < 0)]}{'XYZ'[thin]} up)", "up": [round(float(v), 4) for v in up], "yaw_deg": 0, "matrix": M2.tolist(),
            "size_mm": [round(float(x), 2) for x in ev["size"]], "fits": fits, "overhang_area_mm2": round(ev["overhang"], 1), "support_volume_mm3": round(ev["support_vol"], 1),
            "contact_area_mm2": round(ev["contact"], 1), "bridge_area_mm2": round(ev["bridge"], 1), "stable": ev["stable"], "supports_needed": bool(supports), "span_is_build_direction": False,
            "reason": "plate-like part laid flat on its large face (thin side up or down, the one with less support); supports " + ("needed" if supports else "not needed") +
                      f": overhang {ev['overhang']:.0f} mm2, est. support volume {ev['support_vol'] / 1000:.1f} cm3 (estimate, the slicer's support preview is authoritative)"}


def _jsonable(d):
    import json
    return json.loads(json.dumps(d, default=str))


def _make_row(p: GenPart, mat, aircraft: bool) -> dict:
    return {"part_no": p.part_no, "name": p.name, "qty": 1, "make_buy": "Make", "kind": p.kind, "material": mat.id, "process": "print",
            "mass_each_g": round(p.mass_kg * 1000, 2) if p.mass_kg is not None else None, "mass_basis": p.mass_note, "rule_id": p.features[0].rule_id if p.features else "",
            "in_aircraft": aircraft and p.kind != "canopy_template"}


def _plates(parts, printer, proc, max_per_plate: int) -> list[dict]:
    items = [(p.part_no, p.orientation["size_mm"][0], p.orientation["size_mm"][1]) for p in parts if p.orientation and p.orientation["fits"]]
    items.sort(key=lambda t: (-t[1] * t[2], t[0]))
    out: list[dict] = []
    for i in range(0, len(items), max_per_plate):
        chunk = items[i:i + max_per_plate]
        for pl in layout_plates(chunk, printer, proc):
            pl["index"] = len(out) + 1
            out.append(pl)
    return out


def _interface_plate(res, rs, mat, bf, set_no, iid, bay: Out):
    pif = getattr(rs, "payload_interfaces", None)
    if pif is None:
        raise BayError("PAYLOAD_INTERFACES_RULES_MISSING", "payload_interfaces.yaml is missing in this rule set.", "Add it through the rule approval flow.", 409)
    itf = next((i for i in pif.interfaces if i.id == iid), None)
    if itf is None:
        raise BayError("PAYLOAD_INTERFACE_UNKNOWN", f"Payload interface '{iid}' is not in payload_interfaces.yaml.", f"Known: {', '.join(i.id for i in pif.interfaces)}.", 422)
    mp = itf.mounting_pattern
    if mp.kind != "bolt_plate":
        raise BayError("PAYLOAD_KIND_NOT_GENERATED", f"Interface '{iid}' uses the mounting pattern '{mp.kind}'; only 'bolt_plate' is generated in this version.",
                       "Use a bolt_plate interface, or make the mount by hand. dovetail_rail, spring_latch_plate, round_bayonet and cam_lock need geometry rules that do not exist yet.", 422)
    env = res["envelope"]
    pk = env["pack_box"]
    t = bf.shell.floor_thickness_mm
    room = pb_room = (pk["min"][2] - env["body"]["min"][2])
    if t > room - 1e-9:
        raise BayError("BAY_PAYLOAD_PLATE_NO_ROOM", f"The interface plate ({t:g} mm) is thicker than the room under the payload ({room:g} mm).",
                       "Raise the wanted position z by the plate thickness and check again, or give a thinner floor rule through the rule approval flow.", 409)
    xc, yc = env["position_mm"][0], env["position_mm"][1]
    z0 = pk["min"][2] - t
    plate = geo.box([xc - mp.plate_length_mm / 2, yc - mp.plate_width_mm / 2, z0], [xc + mp.plate_length_mm / 2, yc + mp.plate_width_mm / 2, z0 + t])
    for h in mp.holes:
        plate = geo.cut(plate, geo.cyl([xc + h.u_mm, yc + h.v_mm, z0 - 1], 2, h.diameter_mm, t + 2))
    part = GenPart(f"{bf.numbering.bay_code}-{set_no}-IFC", f"Payload interface plate {itf.display_name}", "bay_interface", geo.single_solid(plate, "IFC"), mat.id, "print")
    from dronecad.generate.model import Feature
    part.features.append(Feature("interface_plate", itf.rule_id, itf.version, {"holes": len(mp.holes), "pattern": mp.kind}, [round(xc, 2), round(yc, 2), round(z0, 2)]))
    f = [Finding("bay.interface_plate", "PASS", f"Interface plate {mp.plate_length_mm:g} x {mp.plate_width_mm:g} mm with {len(mp.holes)} holes from {itf.rule_id}; thickness {t:g} mm fits under the payload ({room:g} mm room).", itf.rule_id, itf.version, part.part_no)]
    fb = []
    for h in mp.holes:
        pass
    fastners = {}
    for h in mp.holes:
        fastners[h.fastener] = fastners.get(h.fastener, 0) + 1
    for fid, n in fastners.items():
        fs = rs.fastener(fid)
        fb.append(bay_mod._buy(f"{part.part_no}-{fid}", f"Interface screw {fid}", n, fs.mass_g, fs.rule_id, fs.rule_id))
    return part, f, fb
