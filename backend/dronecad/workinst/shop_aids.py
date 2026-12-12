"""Printed shop aids made from the generated geometry: tooling for a station, not aircraft parts (they are not in the aircraft BOM or
mass; they are listed as fixtures with their print files and get their own kitting step).

Sleeve drill jig (WI-FIX-SDJ, workinst.yaml fixtures.sleeve_drill_jig). A bought spar sleeve gets a cross hole for the wing-root
quick-release pin (feature tube_cross_hole on the generated sleeve: diameter, distance from the sleeve's outboard end, aircraft position).
The jig is a printed block with a bore that slides over the sleeve, an end stop that the sleeve's outboard end touches (s = 0), and a
drill guide square to the sleeve axis at s = the generated hole position, so every sleeve is drilled at the same place. First principles:
  - located only from the generated geometry: sleeve axis = the bbox axis whose two cross extents are equal (the diameter), the outboard
    end = the sleeve end that is from_outboard_end_mm from the hole centre; the drill axis is square to the sleeve axis, along the
    aircraft z axis (the quick-release pin is vertical) unless the sleeve itself runs along z.
  - nothing is guessed: a sleeve whose geometry does not give these (no cross-hole feature, no matching end) gets no jig.
Rule-checked only: the jig is not a precision fixture; a hardened drill bush pressed into the guide is recommended (rule material text).
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Optional

import numpy as np


def _r(v, n=2):
    return None if v is None else round(float(v), n)


def _sleeve_axis(b: list) -> Optional[tuple[int, float]]:
    """(axis index, outer diameter) from the bbox: the axis whose two cross extents agree best (a round tube)."""
    ext = [b[3] - b[0], b[4] - b[1], b[5] - b[2]]
    best = None
    for ax in range(3):
        o = [ext[k] for k in range(3) if k != ax]
        mis = abs(o[0] - o[1])
        if best is None or mis < best[0] - 1e-9:
            best = (mis, ax, (o[0] + o[1]) / 2)
    if best is None or best[0] > 0.05 * best[2]:
        return None
    return best[1], best[2]


def sleeve_jig_geometry(parts, rule) -> list[dict]:
    """One jig per bought sleeve with a generated cross hole. Deterministic (part number order)."""
    out = []
    for p in sorted(parts, key=lambda q: q.part_no):
        if p.kind != "spar_sleeve" or not p.bbox_mm:
            continue
        for f in p.features:
            pr = f.get("params") or {}
            if f.get("kind") != "tube_cross_hole" or pr.get("from_outboard_end_mm") is None or not f.get("location_mm"):
                continue
            ax_od = _sleeve_axis(p.bbox_mm)
            if ax_od is None:
                continue
            ax, od = ax_od
            b, loc = p.bbox_mm, f["location_mm"]
            s = float(pr["from_outboard_end_mm"])
            ends = [(abs(abs(loc[ax] - b[ax]) - s), "low", b[ax]), (abs(abs(b[ax + 3] - loc[ax]) - s), "high", b[ax + 3])]
            mis, end, at = min(ends)
            if mis > 1.0:
                continue
            drill_ax = 2 if ax != 2 else 0
            length = s + float(pr["diameter_mm"]) / 2 + rule.margin_mm
            out.append({"sleeve": p.part_no, "sleeve_label": p.label or p.name, "axis": "xyz"[ax], "drill_axis": "xyz"[drill_ax],
                        "outboard_end": end, "outboard_end_mm": _r(at, 2), "sleeve_od_mm": _r(od, 2), "hole_s_mm": _r(s, 2),
                        "hole_diameter_mm": _r(pr["diameter_mm"], 3), "drill_diameter_mm": _r(float(pr["diameter_mm"]) + rule.drill_clearance_mm, 3),
                        "bore_diameter_mm": _r(od + 2 * rule.bore_clearance_mm, 3), "length_mm": _r(length, 2),
                        "aircraft_mm": [_r(v, 2) for v in loc], "source_rule_id": f.get("rule_id")})
            break
    return out


def sleeve_jig_solid(g: dict, rule):
    """The printed jig in its own frame: sleeve axis along +X from the end stop face (X = 0), drill along Z at X = hole_s_mm."""
    import cadquery as cq
    rb = g["bore_diameter_mm"] / 2
    half = rb + rule.wall_mm
    L = g["length_mm"]
    body = cq.Solid.makeBox(L + rule.stop_thickness_mm, 2 * half, 2 * half, cq.Vector(-rule.stop_thickness_mm, -half, -half))
    rd = g["drill_diameter_mm"] / 2
    boss = cq.Solid.makeCylinder(rd + rule.wall_mm, rule.guide_length_mm, cq.Vector(g["hole_s_mm"], 0, half - 0.01), cq.Vector(0, 0, 1))
    shape = body.fuse(boss)
    bore = cq.Solid.makeCylinder(rb, L + 1, cq.Vector(0, 0, 0), cq.Vector(1, 0, 0))
    relief = cq.Solid.makeCylinder(max(rb - rule.stop_lip_mm, 0.5), rule.stop_thickness_mm + 2, cq.Vector(-rule.stop_thickness_mm - 1, 0, 0), cq.Vector(1, 0, 0))
    drill = cq.Solid.makeCylinder(rd, 2 * half + rule.guide_length_mm + 2, cq.Vector(g["hole_s_mm"], 0, -half - 1), cq.Vector(0, 0, 1))
    shape = shape.cut(bore).cut(relief).cut(drill).clean()
    return shape


def write_sleeve_jig(g: dict, rule, out: Path, fid: str) -> list[dict]:
    import cadquery as cq
    from dronecad.generate.orientation import tessellate
    out.mkdir(parents=True, exist_ok=True)
    sh = sleeve_jig_solid(g, rule)
    files = []
    step = out / f"{fid}.step"
    cq.exporters.export(cq.Workplane(obj=sh), str(step), exportType="STEP")
    from .fixtures import _norm_step
    _norm_step(step)
    files.append({"name": step.name, "kind": "step", "what": "printed sleeve drill jig (X = sleeve axis from the end stop, Z = drill axis)"})
    m = tessellate(sh, 0.02)
    stl = out / f"{fid}.stl"
    m.export(stl)
    files.append({"name": stl.name, "kind": "stl", "what": "print file (lay it on the end stop face)"})
    for f in files:
        f["sha256"] = hashlib.sha256((out / f["name"]).read_bytes()).hexdigest()
    return files


def sleeve_jig_id(g: dict) -> str:
    return f"FX-SDRILL-{g['sleeve']}"


def sleeve_jig_steps(parts, w) -> list[dict]:
    """Kitting steps: drill each sleeve's cross hole with its printed jig (before the sleeve is bonded)."""
    rule = getattr(w.fixtures, "sleeve_drill_jig", None)
    if rule is None:
        return []
    steps = []
    for g in sleeve_jig_geometry(parts, rule):
        fid = sleeve_jig_id(g)
        steps.append({"title": f"Drill the quick-release hole in {g['sleeve_label']} with jig {fid}",
                      "parts": [{"part_no": g["sleeve"], "label": g["sleeve_label"], "qty": 1}],
                      "joints": [], "methods": [], "tools": [f"Printed sleeve drill jig {fid}", f"Drill {g['drill_diameter_mm']:g} mm", "Bench vice with soft jaws"],
                      "torque": [], "adhesives": [],
                      "instructions": [f"Slide jig {fid} onto the sleeve until its outboard end touches the end stop.",
                                       f"Drill the {g['hole_diameter_mm']:g} mm cross hole through both walls through the jig guide "
                                       f"({g['hole_s_mm']:g} mm from the outboard end, along the aircraft {g['drill_axis'].upper()} axis when fitted).",
                                       "Remove the jig and deburr both holes."],
                      "verification": [f"A {g['hole_diameter_mm']:g} mm pin gauge passes both holes; hole centre {g['hole_s_mm']:g} mm from the outboard end."],
                      "ppe": ["Safety glasses"], "time_s": float(rule.drill_time_s), "fixture_id": fid,
                      "rule_ids": sorted({rule.rule_id} | ({g["source_rule_id"]} if g.get("source_rule_id") else set())), "qc": [], "after": []})
    return steps


# ------------------------------------------------------------------ cut gauges (WI-FIX-CUT)
# Bought stock cut to length on the line: spar tubes (feature spar_tube length_mm), wire pushrods (feature pushrod length_mm) and pushrod
# guide tubes (feature guide_tube length_mm). One printed stop gauge per distinct stock + diameter + length: a groove the stock lies in,
# an end stop at s = 0 and a saw slot across the groove at s = length, so every piece is cut to the same length without measuring.
# The length comes only from the generated feature; the diameter from the feature, else from the part's bbox (two equal cross extents).
_CUT_STOCK = (("spar_tube", "SPAR", "spar tube", ("od_mm", "outer_diameter_mm")),
              ("pushrod", "ROD", "pushrod wire", ("diameter_mm",)),
              ("guide_tube", "PGT", "pushrod guide tube", ("outer_diameter_mm",)))


def cut_gauge_geometry(parts, rule) -> list[dict]:
    """One gauge per (stock, diameter, length), parts listed; deterministic order. Lengths above max_gauge_length_mm are definition only."""
    groups: dict[tuple, dict] = {}
    for p in sorted(parts, key=lambda q: q.part_no):
        for kind, tag, what, dkeys in _CUT_STOCK:
            f = next((f for f in p.features if f.get("kind") == kind and (f.get("params") or {}).get("length_mm")), None)
            if f is None:
                continue
            pr = f["params"]
            d = next((float(pr[k]) for k in dkeys if pr.get(k)), None)
            if d is None and p.bbox_mm:
                ax = _sleeve_axis(p.bbox_mm)
                d = ax[1] if ax else None
            if d is None:
                continue
            L = round(float(pr["length_mm"]), 1)
            key = (tag, round(d, 2), L)
            g = groups.setdefault(key, {"id": f"FX-CUT-{tag}{d:g}-{L:g}", "stock": what, "stock_tag": tag, "diameter_mm": round(d, 2), "length_mm": L,
                                        "groove_width_mm": round(d + 2 * rule.groove_clearance_mm, 2), "parts": [], "rule_ids": set(),
                                        "printable": L + rule.stop_thickness_mm + rule.saw_slot_width_mm + rule.extra_length_mm <= rule.max_gauge_length_mm})
            g["parts"].append({"part_no": p.part_no, "label": p.label or p.name, "qty": p.qty * (2 if p.mirrored else 1)})
            if f.get("rule_id"):
                g["rule_ids"].add(f["rule_id"])
            break
    out = []
    for k in sorted(groups):
        g = groups[k]
        g["rule_ids"] = sorted(g["rule_ids"])
        out.append(g)
    return out


def cut_gauge_solid(g: dict, rule):
    """Gauge in its own frame: stock axis along +X, end stop face at X = 0, saw slot from X = length to X = length + slot width."""
    import cadquery as cq
    w, L = g["groove_width_mm"], g["length_mm"]
    depth = max(g["diameter_mm"] * 0.6, 2.0)                                   # groove deeper than the stock radius: it cannot roll out
    x0, x1 = -rule.stop_thickness_mm, L + rule.saw_slot_width_mm + rule.extra_length_mm
    width = w + 2 * rule.wall_mm
    height = rule.floor_mm + depth
    body = cq.Solid.makeBox(x1 - x0, width, height, cq.Vector(x0, -width / 2, -rule.floor_mm))
    groove = cq.Solid.makeBox(x1 + 1, w, depth + 1, cq.Vector(0, -w / 2, 0))
    slot = cq.Solid.makeBox(rule.saw_slot_width_mm, width + 2, depth + rule.floor_mm / 2 + 1, cq.Vector(L, -width / 2 - 1, -rule.floor_mm / 2))
    return body.cut(groove).cut(slot).clean()


def write_cut_gauge(g: dict, rule, out: Path, fid: str) -> list[dict]:
    import cadquery as cq
    from dronecad.generate.orientation import tessellate
    from .fixtures import _norm_step
    out.mkdir(parents=True, exist_ok=True)
    sh = cut_gauge_solid(g, rule)
    step = out / f"{fid}.step"
    cq.exporters.export(cq.Workplane(obj=sh), str(step), exportType="STEP")
    _norm_step(step)
    stl = out / f"{fid}.stl"
    tessellate(sh, 0.02).export(stl)
    files = [{"name": step.name, "kind": "step", "what": f"printed cut gauge: end stop at 0, saw slot at {g['length_mm']:g} mm"},
             {"name": stl.name, "kind": "stl", "what": "print file (groove up)"}]
    for f in files:
        f["sha256"] = hashlib.sha256((out / f["name"]).read_bytes()).hexdigest()
    return files


def cut_gauge_steps(parts, w) -> list[dict]:
    rule = getattr(w.fixtures, "cut_gauge", None)
    if rule is None:
        return []
    steps = []
    for g in cut_gauge_geometry(parts, rule):
        n = sum(p["qty"] for p in g["parts"])
        how = (f"Lay the {g['stock']} in the groove of gauge {g['id']}, push it against the end stop and cut through the saw slot."
               if g["printable"] else f"Set the saw's length stop to {g['length_mm']:g} mm (longer than a printable gauge; {g['id']} is a definition only) and cut.")
        steps.append({"title": f"Cut {g['stock']} {g['diameter_mm']:g} mm to {g['length_mm']:g} mm" + (f" with gauge {g['id']}" if g["printable"] else ""),
                      "parts": [dict(p) for p in g["parts"]], "joints": [], "methods": [],
                      "tools": ([f"Printed cut gauge {g['id']}"] if g["printable"] else ["Saw with a length stop"]) + ["Fine-tooth saw or tube cutter", "Deburring tool"],
                      "torque": [], "adhesives": [],
                      "instructions": [how, "Deburr both ends; for tubes, chamfer the inside edge lightly."],
                      "verification": [f"Length {g['length_mm']:g} mm (check the first piece of the batch with a rule or calliper)."],
                      "ppe": ["Safety glasses", "Dust mask when cutting carbon"] if g["stock_tag"] == "SPAR" else ["Safety glasses"],
                      "time_s": float(rule.cut_time_s) * n, "fixture_id": g["id"],
                      "rule_ids": sorted({rule.rule_id, *g["rule_ids"]}), "qc": [], "after": []})
    return steps


# ------------------------------------------------------------------ foam router templates (WI-FIX-ROUTE)
# Component pockets in hot-wire cut foam cores are a secondary operation (feature component_pocket with secondary_operation on a
# foam_core part). One flat template per core with pockets: a plate laid on the core, located by two fences glued along its REF lines
# (the core's root face, v = 0, and its leading-edge side, u = 0, from the core's generated bounding box), with each pocket opening grown by
# the guide-bush offset ((bush OD - cutter diameter) / 2) so a router with that bush cuts exactly the generated pocket footprint.
# Output: a DXF flat pattern (CUT / REF / ENGRAVE layers, kerf compensated). The plunge depth is set by the operator from the step.


def router_template_geometry(parts, rule) -> list[dict]:
    out = []
    off = (rule.guide_bush_outer_diameter_mm - rule.cutter_diameter_mm) / 2
    for p in sorted(parts, key=lambda q: q.part_no):
        if p.kind != "foam_core" or not p.bbox_mm:
            continue
        b = p.bbox_mm
        pockets, refused = [], []
        for f in p.features:
            pr = f.get("params") or {}
            if f.get("kind") != "component_pocket" or not pr.get("secondary_operation") or not f.get("location_mm") or not pr.get("pocket_mm"):
                continue
            c, s = f["location_mm"], pr["pocket_mm"]
            x0, x1 = max(c[0] - s[0] / 2, b[0]), min(c[0] + s[0] / 2, b[3])
            y0, y1 = max(c[1] - s[1] / 2, b[1]), min(c[1] + s[1] / 2, b[4])
            if x1 - x0 <= 0 or y1 - y0 <= 0:
                continue
            what = pr.get("label") or pr.get("component") or "pocket"
            if min(x1 - x0, y1 - y0) < rule.cutter_diameter_mm - 1e-9:
                refused.append(f"{what}: the {x1 - x0:.1f} x {y1 - y0:.1f} mm pocket is narrower than the {rule.cutter_diameter_mm:g} mm cutter")
                continue
            depth = max(0.0, min(c[2] + s[2] / 2, b[5]) - b[2])               # from the core's lower face (bbox) to the pocket top
            pockets.append({"for": what, "u_mm": [_r(x0 - b[0]), _r(x1 - b[0])], "v_mm": [_r(y0 - b[1]), _r(y1 - b[1])],
                            "opening_u_mm": [_r(x0 - b[0] - off), _r(x1 - b[0] + off)], "opening_v_mm": [_r(y0 - b[1] - off), _r(y1 - b[1] + off)],
                            "depth_from_lower_face_mm": _r(depth, 1), "aircraft_mm": [_r(v) for v in c], "rule_id": f.get("rule_id")})
        if not pockets and not refused:
            continue
        out.append({"id": f"FX-ROUTE-{p.part_no}", "core": p.part_no, "core_label": p.label or p.name, "core_mm": [_r(b[3] - b[0]), _r(b[4] - b[1])],
                    "core_origin_mm": [_r(b[0]), _r(b[1])], "bush_offset_mm": _r(off, 3), "pockets": pockets, "refused": refused,
                    "plate_mm": [_r(-rule.fence_mm), _r(-rule.fence_mm), _r(b[3] - b[0] + rule.plate_margin_mm), _r(b[4] - b[1] + rule.plate_margin_mm)]})
    return out


def write_router_template(g: dict, rule, out: Path, fid: str) -> list[dict]:
    from .fixtures import _dxf_doc, _fixed_dxf_meta
    out.mkdir(parents=True, exist_ok=True)
    doc = _dxf_doc()
    msp = doc.modelspace()
    k = rule.kerf_mm / 2
    u0, v0, u1, v1 = g["plate_mm"]
    msp.add_lwpolyline([(u0 - k, v0 - k), (u1 + k, v0 - k), (u1 + k, v1 + k), (u0 - k, v1 + k)], close=True, dxfattribs={"layer": "CUT"})
    for pk in g["pockets"]:
        a0, a1 = pk["opening_u_mm"]
        b0, b1 = pk["opening_v_mm"]
        msp.add_lwpolyline([(a0 + k, b0 + k), (a1 - k, b0 + k), (a1 - k, b1 - k), (a0 + k, b1 - k)], close=True, dxfattribs={"layer": "CUT"})
        p0, p1 = pk["u_mm"]
        q0, q1 = pk["v_mm"]
        msp.add_lwpolyline([(p0, q0), (p1, q0), (p1, q1), (p0, q1)], close=True, dxfattribs={"layer": "REF"})
        tx = msp.add_text(f"{pk['for']} DEPTH {pk['depth_from_lower_face_mm']:g}", height=3.0, dxfattribs={"layer": "ENGRAVE"})
        tx.set_placement((a0, b1 + 2))
    cu, cv = g["core_mm"]
    msp.add_lwpolyline([(0, 0), (cu, 0), (cu, cv), (0, cv)], close=True, dxfattribs={"layer": "REF"})        # core outline (bbox)
    msp.add_line((u0, 0), (u1, 0), dxfattribs={"layer": "REF"})                                              # fence: root face
    msp.add_line((0, v0), (0, v1), dxfattribs={"layer": "REF"})                                              # fence: leading-edge side
    tx = msp.add_text(f"{fid} - FENCES ON REF LINES: ROOT FACE V=0, LE SIDE U=0 - BUSH {rule.guide_bush_outer_diameter_mm:g} / CUTTER {rule.cutter_diameter_mm:g}",
                      height=3.5, dxfattribs={"layer": "ENGRAVE"})
    tx.set_placement((u0 + 2, v1 - 6))
    name = f"{fid}.dxf"
    with _fixed_dxf_meta():
        doc.saveas(out / name)
    return [{"name": name, "kind": "dxf", "what": "foam router template flat pattern (u chordwise from the core's leading-edge side, v spanwise from its root face)",
             "sha256": hashlib.sha256((out / name).read_bytes()).hexdigest()}]


def router_template_steps(parts, w) -> list[dict]:
    rule = getattr(w.fixtures, "router_template", None)
    if rule is None:
        return []
    steps = []
    for g in router_template_geometry(parts, rule):
        if not g["pockets"]:
            continue
        steps.append({"title": f"Rout the component pocket(s) in {g['core_label']} with template {g['id']}",
                      "parts": [{"part_no": g["core"], "label": g["core_label"], "qty": 1}], "joints": [], "methods": [],
                      "tools": [f"Router template {g['id']}", f"Router with a {rule.guide_bush_outer_diameter_mm:g} mm guide bush and a {rule.cutter_diameter_mm:g} mm cutter",
                                "Depth gauge"], "torque": [], "adhesives": [],
                      "instructions": [f"Lay the template on the core with the fences against its root face and leading-edge side, and tape it down."]
                                      + [f"{pk['for']}: rout inside the opening to {pk['depth_from_lower_face_mm']:g} mm above the core's lower face." for pk in g["pockets"]]
                                      + ["Vacuum the foam dust; check the component sits in its pocket."],
                      "verification": ["Each component drops into its pocket with the fit allowance; no foam left on the pocket floor."],
                      "ppe": ["Safety glasses", "Hearing protection", "Dust mask"], "time_s": float(rule.route_time_s) * len(g["pockets"]), "fixture_id": g["id"],
                      "rule_ids": sorted({rule.rule_id, *[pk["rule_id"] for pk in g["pockets"] if pk.get("rule_id")]}), "qc": [], "after": []})
    return steps
