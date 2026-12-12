"""Components and tool-free quick-release on FUSELAGE section designs (print method). docs/REMAINING_SCOPE.md section 3 / 4.

The printed fuselage is generated with the barrel laid along +Y (the segmenting axis of the lifting-surface engine) and rotated back. The component engine
(`components.integrate_components`) and the fuselage quick-release (`fuselage_qr`) work in that GENERATOR frame, so the finished parts are rotated into it,
extended, and rotated back; summary points are rotated back too. Mapping: generator x = -original y, generator y = original x, z unchanged.
Meaning of the placement fractions on a fuselage: span_frac 0..1 runs from the nose end (smallest X) to the tail end of the section, chord_frac 0..1 across
the width (0 = +Y side, 1 = -Y side, 0.5 = centre line); the access hatch is in the lower skin (-Z) and cables run toward the nose end.
Control surfaces are NOT generated on fuselage parts (they belong to lifting surfaces, also when those are joined to a fuselage: see the joined design).
"""
from __future__ import annotations

import math

import numpy as np
import trimesh

from .model import Finding, GenerationError


def _rot_xy(x: float, y: float, deg: float) -> tuple[float, float]:
    c, s_ = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return x * c - y * s_, x * s_ + y * c


def _rotate_parts(parts, deg: float) -> None:
    for p in parts:
        p.shape = p.shape.rotate((0, 0, 0), (0, 0, 1), deg)
        p.infill_zones = [z.rotate((0, 0, 0), (0, 0, 1), deg) for z in p.infill_zones]
        for f in p.features:
            if f.location_mm:
                x, y = _rot_xy(f.location_mm[0], f.location_mm[1], deg)
                f.location_mm = [round(x, 2), round(y, 2), f.location_mm[2]]


def _back(summary: list[dict]) -> list[dict]:
    """Rotate the points of a component summary from the generator frame back to the original frame."""
    out = []
    for c in summary:
        c = dict(c)
        for key in ("arm_point_mm", "channel_xy_mm"):
            if c.get(key):
                x, y = _rot_xy(c[key][0], c[key][1], -90.0)
                c[key] = [round(x, 2), round(y, 2)] + list(c[key][2:])
        if c.get("envelope_mm"):
            p0, p1 = c["envelope_mm"]
            a, b = _rot_xy(p0[0], p0[1], -90.0), _rot_xy(p1[0], p1[1], -90.0)
            c["envelope_mm"] = [[round(min(a[0], b[0]), 2), round(min(a[1], b[1]), 2), p0[2]], [round(max(a[0], b[0]), 2), round(max(a[1], b[1]), 2), p1[2]]]
        if c.get("chord_x_mm") is not None:
            c["lateral_y_mm"] = round(-float(c.pop("chord_x_mm")), 1)
        if c.get("arm_slot"):
            c["arm_slot"] = {**c["arm_slot"], "frame": "generator (x = -Y, y = X)"}
        c["frame"] = "original (fuselage along X)"
        out.append(c)
    return out


def integrate_fuselage(parts, solid, mesh, rs, info: dict, base_no: str, components=None, quick_release: bool = False):
    """Install components and/or section quick-release pins in a printed fuselage design (parts in the original frame). Returns (findings, summary_extra, notes)."""
    findings: list[Finding] = []
    extra: dict = {}
    notes: list[str] = []
    R = info["rules"]
    solid_g = solid.rotate((0, 0, 0), (0, 0, 1), 90)
    mesh_g = mesh.copy()
    mesh_g.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 0, 1]))
    _rotate_parts(parts, 90.0)
    try:
        if components:
            from .components import Placement, integrate_components
            cf, placed = integrate_components(parts, mesh_g, rs, R, info, Placement.parse(components), base_no, solid_g, section="fuselage")
            findings += cf
            extra["components"] = _back(placed)
            notes.append(f"{len(placed)} component(s) installed in the fuselage: " + ", ".join(c["label"] for c in placed) + ".")
        if quick_release:
            from .fuselage_qr import integrate_fuselage_quick_release
            qf, qsum = integrate_fuselage_quick_release(parts, solid_g, mesh_g, rs, R, info, base_no)
            findings += qf
            if info.get("joint_classes"):
                extra["joint_classes"] = info["joint_classes"]
            if qsum:
                extra["quick_release"] = [{**q, "x_mm": round(-q["x_mm"], 1), "y_mm_original_x": q["y_mm"]} for q in qsum]
                notes.append(f"Plug-and-play: {len(qsum)} tool-free quick-release pin(s) at the fuselage section joints (rule {qsum[0]['rule_id']}).")
            elif info.get("joint_classes"):
                notes.append("Quick-release: no fuselage section joint is a field joint (JNT-FLD-001), so the sections are joined at the factory and get no quick-release pins.")
            else:
                findings.append(Finding("joint.fuselage_quick_release", "WARN", "Quick-release was requested but the fuselage is a single section: there is no joint to release.", None, None, None, None,
                                        "Use more sections (a larger fuselage or a smaller printer) or turn quick-release off."))
    finally:
        _rotate_parts(parts, -90.0)
    return findings, extra, notes
