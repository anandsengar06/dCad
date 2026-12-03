"""Harness length estimate and wire mass (PBY-CBL-001), WP-B1. Rule check only: no current, voltage-drop, heat or EMI analysis.

Model (stated so it can be re-computed by hand): the cable leaves the connector exit along the exit axis and runs axis-aligned to the
destination. With V = destination - exit point and the exit direction d:
    routed = |V.d| + the other two axis legs (largest first)            if V.d >= 0
    routed = |V.d| + 2 R + the other two axis legs                      if the destination is behind the exit (a U-bend of radius R)
    length = (routed + tray travel) x (1 + slack_pct / 100)             tray travel keeps the cable long enough at both tray ends
R = max(component min bend radius, min_bend_radius_factor x cable diameter). The straight-line distance |V| is reported as the lower bound.
Wire mass = length x wire_mass_g_per_m of the chosen wire class. Corner radii shorten a real cable slightly; the estimate is conservative.
A leg between two bends needs 2 R of straight length, the first / last leg R when a bend follows / precedes it (WARN when shorter).
"""
from __future__ import annotations

import math

from . import BayError
from .clearance import r2


def wire_class(pb, wanted: str | None, default: str):
    cid = wanted or default
    w = next((w for w in pb.cable.wire_classes if w.id == cid), None)
    if w is None:
        raise BayError("BAY_INPUT_INVALID", f"wire class '{cid}' is not in {pb.cable.rule_id}.", f"Known: {', '.join(x.id for x in pb.cable.wire_classes)}.", 422)
    return w


def estimate(pb, *, exit_axis: int, exit_sign: int, exit_point_mm, dest_mm, cable_diameter_mm: float, min_bend_radius_mm: float,
             wire, travel_mm: float = 0.0) -> dict:
    cb = pb.cable
    R = max(min_bend_radius_mm, cb.min_bend_radius_factor * cable_diameter_mm)
    V = [float(dest_mm[k]) - float(exit_point_mm[k]) for k in range(3)]
    a = V[exit_axis] * exit_sign
    others = sorted((k for k in range(3) if k != exit_axis), key=lambda k: (-abs(V[k]), k))
    backtrack = a < -1e-9
    legs = [("XYZ"[exit_axis], abs(a))] + [("XYZ"[k], abs(V[k])) for k in others]
    legs = [(n, l) for n, l in legs if l > 1e-9]
    bends = max(len(legs) - 1, 0) + (2 if backtrack else 0)
    routed = sum(l for _, l in legs) + (2 * R if backtrack else 0.0)
    straight = math.sqrt(sum(v * v for v in V))
    total = (routed + travel_mm) * (1 + cb.slack_pct / 100.0)
    short = []
    if not backtrack and bends >= 1:
        for i, (n, l) in enumerate(legs):
            need = R if i in (0, len(legs) - 1) else 2 * R
            if l < need - 1e-9:
                short.append({"leg_axis": n, "length_mm": r2(l), "needs_mm": r2(need)})
    mass = total / 1000.0 * wire.wire_mass_g_per_m
    return {"rule_id": cb.rule_id, "rule_version": cb.version, "straight_line_mm": r2(straight), "routed_mm": r2(routed), "travel_added_mm": r2(travel_mm),
            "slack_pct": cb.slack_pct, "length_mm": r2(total), "max_run_mm": cb.max_run_mm, "within_max_run": total <= cb.max_run_mm + 1e-9,
            "bend_radius_mm": r2(R), "bend_radius_basis": f"max(component {min_bend_radius_mm:g} mm, {cb.min_bend_radius_factor:g} x cable diameter {cable_diameter_mm:g} mm)",
            "bends": bends, "backtrack": backtrack, "legs": [{"axis": n, "length_mm": r2(l)} for n, l in legs], "short_legs": short,
            "wire_class": wire.id, "wire_mass_g_per_m": wire.wire_mass_g_per_m, "wire_mass_g": round(mass, 2),
            "exit_point_mm": [r2(v) for v in exit_point_mm], "destination_mm": [r2(v) for v in dest_mm],
            "formula": "length = (routed + tray travel) x (1 + slack/100); mass = length/1000 x wire_mass_g_per_m"}
