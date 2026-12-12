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
