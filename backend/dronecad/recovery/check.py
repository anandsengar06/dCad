"""The recovery check: the pure orchestrator behind POST /api/designs/{id}/recovery/check (docs/RECOVERY.md). Same contract as mounts.check."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Callable

import numpy as np

from dronecad.mass.balance import BalanceError, PointMass
from dronecad.mounts import build as mbuild
from dronecad.mounts import dfm as dfm_mod
from dronecad.mounts.convex import Box, cone, disc, distance
from dronecad.mounts.inputs import box, err, num, only_keys, r1, rl, text, vec3
from dronecad.rules.cr_common import require_recovery

from . import DISCLAIMER, RecoveryError
from .build import AXES, build

CODE_VERSION = 1
RANK = {"FAIL": 3, "WARN": 2, "PASS": 1, "INFO": 0}
TOP = {"position_mm", "direction", "parachute", "latch_type", "material_id", "printer_id", "obstacles", "props", "use_design_parts", "dfm", "volume_per_month"}
OBSTACLE_KINDS = ("fuselage", "wing", "canopy", "tail", "antenna", "payload", "other")


@dataclass
class Context:
    rs: object
    obstacles: list[dict] = field(default_factory=list)
    props: list[dict] = field(default_factory=list)              # from the stored mounts result: {item, centre_mm, axis, radius_mm, band_mm}
    point_masses: list[PointMass] = field(default_factory=list)
    balance: Callable[[list[PointMass]], dict] | None = None
    notes: list[str] = field(default_factory=list)
    fingerprint: dict = field(default_factory=dict)


def parse_request(raw, rs) -> dict:
    rf = require_recovery(rs)
    only_keys(raw, TOP, "request")
    d = raw.get("direction", "up")
    if d not in rf.defaults.directions_allowed:
        raise err("direction", f"is {d!r}; allowed: {', '.join(rf.defaults.directions_allowed)}.", "", "RECOVERY_DIRECTION_INVALID")
    p = raw.get("parachute")
    only_keys(p, {"canopy_diameter_mm", "packed_diameter_mm", "packed_length_mm", "mass_g", "line_length_mm"}, "parachute")
    par = {"canopy_diameter_mm": num(p, "canopy_diameter_mm", "parachute", 100, 20000, strict_lo=True), "packed_diameter_mm": num(p, "packed_diameter_mm", "parachute", 20, 1000, strict_lo=True),
           "packed_length_mm": num(p, "packed_length_mm", "parachute", 20, 2000, strict_lo=True), "mass_g": num(p, "mass_g", "parachute", 0, 50000, strict_lo=True),
           "line_length_mm": num(p, "line_length_mm", "parachute", 0, 30000, required=False, default=0.0)}
    printer_id = raw.get("printer_id") or rs.printers.default_printer
    try:
        printer = rs.printer(printer_id)
    except StopIteration:
        raise err("printer_id", f"printer {printer_id!r} is not in printers.yaml.", "", "RECOVERY_PRINTER_UNKNOWN")
    mid = raw.get("material_id") or rf.defaults.material_id
    try:
        mat = rs.material(mid)
    except StopIteration:
        raise err("material_id", f"material {mid!r} is not in materials.yaml.", "", "RECOVERY_MATERIAL_UNKNOWN")
    if mid not in printer.supported_materials or "print" not in mat.processes:
        raise err("material_id", f"material {mid!r} cannot be printed on printer {printer.id}.", "Choose a material the printer supports.", "RECOVERY_MATERIAL_NOT_ON_PRINTER")
    lt = raw.get("latch_type") or rf.hatch.default_latch_type
    if lt not in rf.hatch.allowed_latch_types:
        raise err("latch_type", f"is {lt!r}; allowed: {', '.join(rf.hatch.allowed_latch_types)} (RCV-HAT-001).", "", "RECOVERY_LATCH_INVALID")
    obstacles = []
    for j, o in enumerate(raw.get("obstacles") or []):
        only_keys(o, {"name", "kind", "box_mm"}, f"obstacles[{j}]")
        k = o.get("kind", "other")
        if k not in OBSTACLE_KINDS:
            raise err(f"obstacles[{j}].kind", f"is {k!r}; it must be one of {', '.join(OBSTACLE_KINDS)}.")
        obstacles.append({"name": text(o, "name", f"obstacles[{j}]", required=True), "kind": k, "box_mm": box(o.get("box_mm"), f"obstacles[{j}].box_mm")})
    props = []
    for j, o in enumerate(raw.get("props") or []):
        only_keys(o, {"name", "centre_mm", "axis", "diameter_mm"}, f"props[{j}]")
        props.append({"item": text(o, "name", f"props[{j}]", required=True), "centre_mm": vec3(o.get("centre_mm"), f"props[{j}].centre_mm"), "axis": vec3(o.get("axis", [0, 0, 1]), f"props[{j}].axis", unit=True),
                      "radius_mm": num(o, "diameter_mm", f"props[{j}]", 10, 3000, strict_lo=True) / 2, "band_mm": 6.0})
    return {"position_mm": vec3(raw.get("position_mm"), "position_mm"), "direction": d, "parachute": par, "latch_type": lt, "material_id": mid, "printer_id": printer.id, "obstacles": obstacles, "props": props,
            "use_design_parts": bool(raw.get("use_design_parts", True)), "dfm": bool(raw.get("dfm", True)), "volume_per_month": num(raw, "volume_per_month", "request", 0, 10_000_000, required=False, strict_lo=True)}


def input_hash(req: dict, ctx: Context) -> str:
    return hashlib.sha256(json.dumps({"v": CODE_VERSION, "request": req, "ruleset": ctx.rs.ruleset_id, "obstacles": ctx.obstacles, "props": ctx.props, "context": ctx.fingerprint},
                                     sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _grade(gap, need, warn):
    return "FAIL" if gap < need else ("WARN" if gap < need * (1 + warn / 100) else "PASS")


def _hw(rows):
    return sum(r["qty"] * (r["mass_g_each"] or 0.0) for r in rows)


def run_check(ctx: Context, raw: dict) -> dict:
    rs = ctx.rs
    rf = require_recovery(rs)
    req = parse_request(raw, rs)
    printer, proc = rs.printer(req["printer_id"]), rs.process("print")
    b = build(req, rs, proc)
    x, y, z, o = b["frame"]
    findings = list(b["findings"])
    par = req["parachute"]
    dep, integ = rf.deployment, rf.integration
    Do = b["dims"]["opening_diameter_mm"]
    # ---- deployment cone
    Lc = dep.cone_length_canopy_diameters * par["canopy_diameter_mm"] + par["line_length_mm"]
    r0 = Do / 2
    r1_ = r0 + Lc * math.tan(math.radians(dep.cone_half_angle_deg))
    base = o + z * dep.cone_start_margin_mm
    cn = cone(base, z, r0, r1_, Lc)
    cone_d = {"base_mm": rl(base), "axis": rl(z, 4), "base_radius_mm": r1(r0), "end_radius_mm": r1(r1_), "length_mm": r1(Lc), "half_angle_deg": dep.cone_half_angle_deg, "rule_id": dep.rule_id,
              "basis": f"length = {dep.cone_length_canopy_diameters:g} x canopy diameter {par['canopy_diameter_mm']:g} mm + line length {par['line_length_mm']:g} mm"}
    obs, hosts = [], []
    for ob in [dict(x_, source="user") for x_ in req["obstacles"]] + (list(ctx.obstacles) if req["use_design_parts"] else []):
        lo, hi = ob["box_mm"]["min"], ob["box_mm"]["max"]
        if ob.get("source") != "user" and all(lo[k] - 2 <= o[k] <= hi[k] + 2 for k in range(3)):
            hosts.append(ob["name"])
            continue
        obs.append(ob)
    if hosts:
        ctx.notes.append(f"Design part(s) {', '.join(repr(h) for h in hosts)} contain the hatch centre: treated as the host, not as a deployment obstacle.")
    for ob in obs:
        need = dep.min_path_to_antenna_mm if ob["kind"] == "antenna" else dep.min_path_to_structure_mm
        dist, pa, pb = distance(cn, Box(tuple(ob["box_mm"]["min"]), tuple(ob["box_mm"]["max"])))
        st = _grade(dist, need, integ.warn_margin_pct)
        findings.append({"check": f"deploy.{ob['kind']}", "status": st, "rule_id": dep.rule_id, "rule_version": dep.version, "item": "hatch",
                         "message": f"Deployment cone is {dist:.1f} mm from {ob['kind']} '{ob['name']}'; {dep.rule_id} needs {need:g} mm.",
                         "suggested_fix": "" if st == "PASS" else "Move the hatch, reduce the line length, or move the obstacle out of the cone.",
                         "details": {"obstacle": ob["name"], "distance_mm": r1(dist), "required_mm": need, "obstacle_source": ob.get("source", "user")}})
    allp = list(ctx.props) + req["props"]
    for p in allp:
        dd = disc(p["centre_mm"], p["axis"], p["radius_mm"], p.get("band_mm", 6.0) / 2)
        dist, pa, pb = distance(cn, dd)
        st = _grade(dist, dep.min_path_to_prop_mm, integ.warn_margin_pct)
        findings.append({"check": "deploy.prop", "status": st, "rule_id": dep.rule_id, "rule_version": dep.version, "item": "hatch",
                         "message": f"Deployment cone is {dist:.1f} mm from propeller disc {p['item']}; {dep.rule_id} needs {dep.min_path_to_prop_mm:g} mm (the propeller keeps spinning until the motors stop).",
                         "suggested_fix": "" if st == "PASS" else "Move the hatch away from the propeller discs or point the cone away from them.",
                         "details": {"prop": p["item"], "distance_mm": r1(dist), "required_mm": dep.min_path_to_prop_mm}})
    if not obs and not allp:
        findings.append({"check": "deploy.none", "status": "WARN", "rule_id": dep.rule_id, "rule_version": dep.version, "item": "hatch",
                         "message": "No tail, antenna, structure or propeller data was available, so the deployment path was not checked against anything.",
                         "suggested_fix": "Enter obstacles (tail, antennas, wing) or add the Mounts tab propellers; design part boxes are used when 'use design parts' is on.", "details": {}})
    # ---- mass, BOM, DFM
    hw_g = _hw(b["hardware"])
    pts = []
    for name, key, rid in (("Recovery hatch", "hatch", rf.hatch.rule_id), ("Recovery bay", "bay", rf.bay.rule_id)):
        part = b["parts"][key]
        c = part["shape"].Center()
        m = part["mass_kg"] * 1000 + (hw_g if key == "hatch" else 0.0)
        pts.append({"name": name, "mass_g": r1(m, 3), "pos_mm": rl([c.x, c.y, c.z]), "source": "generated printed part" + (" + latch hardware" if key == "hatch" else ""), "rule_id": rid})
    pc = o - z * (b["dims"]["bay_length_mm"] / 2)
    pts.append({"name": "Parachute", "mass_g": par["mass_g"], "pos_mm": rl(pc), "source": "user-entered parachute mass at the bay centre", "rule_id": rf.bay.rule_id})
    notes = list(ctx.notes)
    bal = {"before": None, "after": None, "error": None}
    from dronecad.mounts.check import _cg_findings, _cg_view
    new = [PointMass(p["name"], p["mass_g"] * 1e-3, tuple(v * 1e-3 for v in p["pos_mm"])) for p in pts]
    if ctx.balance is not None:
        try:
            try:
                bal["before"] = _cg_view(ctx.balance(list(ctx.point_masses)))
            except BalanceError as e:
                if e.code != "NO_MASS":
                    raise
                notes.append("The model has no mass or centroid yet, so there is no CG before.")
            rep = ctx.balance(list(ctx.point_masses) + new)
            bal["after"] = _cg_view(rep)
            for f in _cg_findings(rep, "after adding the recovery system"):
                f["check"] = f["check"].replace("mount.cg", "recovery.cg")
                findings.append(f)
            bb, aa = bal["before"], bal["after"]
            if bb and aa and bb.get("cg_pct_mac") is not None and aa.get("cg_pct_mac") is not None:
                sh = aa["cg_pct_mac"] - bb["cg_pct_mac"]
                st = "WARN" if abs(sh) > integ.cg_shift_warn_pct_mac else "PASS"
                findings.append({"check": "recovery.cg_shift", "status": st, "rule_id": integ.rule_id, "rule_version": integ.version, "item": "hatch",
                                 "message": f"Adding the recovery system moves the CG by {sh:+.2f} % MAC (warn above {integ.cg_shift_warn_pct_mac:g} %).",
                                 "suggested_fix": "" if st == "PASS" else "Move the bay or rebalance the batteries / ballast.", "details": {"shift_pct_mac": r1(sh, 3)}})
        except BalanceError as e:
            bal["error"] = {"code": e.code, "message": e.message, "hint": e.hint}
            findings.append({"check": "recovery.cg", "status": "WARN", "rule_id": None, "rule_version": None, "message": f"CG not computed: {e.message}", "suggested_fix": e.hint, "details": {"code": e.code}})
    dfm_out = {}
    for key, pn in (("hatch", "RCV-HATCH"), ("bay", "RCV-BAY")):
        if req["dfm"]:
            fake = SimpleNamespace(shape_local=b["parts"][key]["shape_local"], item={"id": key, "material_id": req["material_id"]})
            dfm_out[key] = dfm_mod.run(fake, rs, printer, proc, req["volume_per_month"], pn)
            if dfm_out[key].get("computed"):
                for f in dfm_out[key]["plan"]["findings"]:
                    findings.append({"check": f["check"], "status": f["status"], "rule_id": f.get("rule_id"), "rule_version": None, "message": f"{key}: {f['message']}", "suggested_fix": f.get("suggested_fix", ""), "details": {"part": key}, "item": key})
            else:
                findings.append({"check": "recovery.dfm", "status": "WARN", "rule_id": None, "rule_version": None, "message": f"{key}: DFM not computed: {dfm_out[key]['error']['message']}", "suggested_fix": dfm_out[key]["error"]["hint"], "details": {}, "item": key})
        else:
            dfm_out[key] = {"computed": False, "skipped": True}
    for fl in rf.flags:
        findings.append({"check": f"recovery.flag.{fl.topic}", "status": "WARN", "rule_id": fl.rule_id, "rule_version": fl.version, "message": fl.text, "suggested_fix": f"Sign-off role: {fl.required_signoff_role}.",
                         "details": {"topic": fl.topic, "required_signoff_role": fl.required_signoff_role}})
    bom = []
    for key, pn, nm in (("hatch", "RCV-HATCH", "Recovery hatch"), ("bay", "RCV-BAY", "Recovery bay shell")):
        bom.append({"part_no": pn, "name": nm, "qty": 1, "make_buy": "make", "process": f"print ({printer.id})", "material_id": req["material_id"], "mass_g_each": r1(b["parts"][key]["mass_kg"] * 1000, 3),
                    "rule_id": rf.hatch.rule_id if key == "hatch" else rf.bay.rule_id, "source": "generated", "supplier": None, "note": b["parts"][key]["mass_note"]})
    for h in b["hardware"]:
        bom.append({"part_no": "RCV-HW", "name": h["name"], "qty": h["qty"], "make_buy": "buy", "process": "standard part", "material_id": None, "mass_g_each": h["mass_g_each"], "rule_id": h["rule_id"],
                    "source": "rule table", "supplier": None, "note": h["note"]})
    bom.append({"part_no": "RCV-CHUTE", "name": f"Parachute, canopy {par['canopy_diameter_mm']:g} mm as entered", "qty": 1, "make_buy": "buy", "process": "purchased", "material_id": None, "mass_g_each": par["mass_g"],
                "rule_id": None, "source": "user-entered", "supplier": None, "note": "No supplier or datasheet data is held."})
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0, "INFO": 0}
    for f in findings:
        counts[f["status"]] += 1
    parts_out = {}
    for key in ("hatch", "bay"):
        p = b["parts"][key]
        parts_out[key] = {"mass_g": r1(p["mass_kg"] * 1000, 3), "mass_note": p["mass_note"], "bbox_mm": [r1(v) for v in mbuild._world_box(p["shape"])], "dfm": dfm_out[key],
                          "features": [{"kind": f.kind, "rule_id": f.rule_id, "rule_version": f.rule_version, "params": f.params, "location_mm": f.location_mm} for f in p["features"]]}
    latch = b["latch"]
    variant = {"interface_version": 1, "variant_id": integ.canopy_variant_id, "rule_id": integ.rule_id, "kind": "hatch",
               "opening": {"shape": "round", "diameter_mm": Do, "centre_mm": rl(o), "normal": rl(z, 4)},
               "rim": {"ledge_width_mm": b["src"]["ledge_width_mm"], "ledge_depth_mm": b["src"]["ledge_depth_mm"], "fit_clearance_mm": b["src"]["fit_clearance_mm"], "rule_ids": b["src"]["rule_ids"]},
               "latch": {"type": latch["type"], "rule_id": latch["rule_id"], "hardware_mass_g": latch["hardware_mass_g"]}, "part": {"part_no": "RCV-HATCH", "thickness_mm": b["dims"]["hatch_thickness_mm"], "mass_g": parts_out["hatch"]["mass_g"]},
               "keep_out_cone": cone_d,
               "note": "Everything a canopy generator needs to take over this opening: the opening, the rim and fit rules it already shares (CNP-RIM-001, CNP-CAN-001), the latch and the keep-out cone. It does not generate a canopy."}
    return {"disclaimer": DISCLAIMER, "ruleset_id": rs.ruleset_id, "placeholder_rules": "recovery.yaml" in rs.placeholder_files, "printer_id": printer.id, "request": req,
            "rule_ids": {"recovery": [rf.defaults.rule_id, rf.bay.rule_id, rf.hatch.rule_id, rf.deployment.rule_id, rf.integration.rule_id], "canopy": b["src"]["rule_ids"] if rs.canopy is not None and rf.hatch.use_canopy_rules else []},
            "dims": b["dims"], "contributions": b["contributions"], "parts": parts_out, "hardware": b["hardware"], "cone": cone_d, "mass_points": pts, "balance": bal, "bom": bom, "canopy_variant": variant,
            "keepouts": [{"id": "KO-RCV-CONE", "item": "hatch", "kind": "deployment_cone", "shape": "cone", "rule_id": dep.rule_id, **cone_d, "box_mm": {"min": rl(cn.aabb()[0]), "max": rl(cn.aabb()[1])}}],
            "findings": findings, "counts": counts, "overall": max(findings, key=lambda f: RANK[f["status"]])["status"], "notes": notes,
            "limitations": ["The deployment path is a rigid cone; obstacle boxes from design parts are bounding boxes (conservative); a part containing the hatch centre is treated as the host.",
                            "Latch types other than screws and magnet_pin list hardware but generate no latch geometry.", "Rule-checked only: descent rate, deployment reliability and attachment loads are NOT analysed."]}
