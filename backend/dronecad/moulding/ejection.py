"""Ejector pin proposal (MLD-EJ-*). Mesh in mm. Deterministic.

Candidate faces: flat faces of the ejection (core) half that face the core steel (within max_face_tilt_deg of the pull axis),
never on the cosmetic side named by the rule. Connected candidate faces form pads; a pin of diameter D fits where the pad,
shrunk by D/2 + edge clearance, still contains the pin centre. Candidates are a grid (pin_grid_spacing_mm, centred on the pads'
bounding box) plus one representative point per pad (small pads); they are taken in grid order and kept when they are at least
max(min_pin_spacing_mm, D + clearance) from every pin already kept, up to max_pins_count. The largest diameter giving at least
min_pins_count pins is used; otherwise the one giving the most pins (larger first), with a WARN.
"""
from __future__ import annotations

import math

import numpy as np

from dronecad.dfm.geometry import AXES

from .parting import label_regions, perp_axes


def _r(v, n=3):
    return None if v is None else round(float(v), n) + 0.0          # + 0.0: never print -0


def pads(mesh, part: dict, tilt_deg: float):
    import shapely
    axis = part["axis"]
    d = AXES[axis]
    e = part["_e"]
    nd = mesh.face_normals @ d
    cand = (part["_h"] == e) & (e * nd >= math.cos(math.radians(tilt_deg))) & ~part["_uc"]
    lab = label_regions(mesh, cand)
    iu, iv = perp_axes(axis)
    out = []
    for L in range(int(lab.max()) + 1 if (lab >= 0).any() else 0):
        sel = lab == L
        tri = mesh.triangles[sel][:, :, [iu, iv]]
        poly = shapely.union_all(shapely.polygons(tri), grid_size=1e-6).buffer(0)
        if poly.is_empty:                  # sliver triangles that snap away on the grid: no face to push on (empty bounds are NaN)
            continue
        lev = float((mesh.triangles_center[sel] @ d).mean())
        out.append({"poly": poly, "level": lev, "area": float(mesh.area_faces[sel].sum())})
    return out


def propose(mesh, part: dict, rule) -> dict:
    from shapely.geometry import Point
    axis = part["axis"]
    k = "xyz".index(axis)
    iu, iv = perp_axes(axis)
    res = {"rule_id": rule.rule_id, "rule_version": rule.version, "cosmetic_side": rule.cosmetic_side, "pins": [], "pin_diameter_mm": None,
           "push_direction": f"{'-' if part['_e'] > 0 else '+'}{axis}", "candidate_area_mm2": 0.0, "status": "PASS", "message": ""}
    if rule.cosmetic_side == "core":
        res.update({"status": "WARN", "message": "The ejection (core) side is the cosmetic side by rule: no pins proposed; use a stripper plate, "
                    "sleeves or air ejection."})
        return res
    P = pads(mesh, part, rule.max_face_tilt_deg)
    res["candidate_area_mm2"] = _r(sum(p["area"] for p in P), 1)
    if not P:
        res.update({"status": "WARN", "message": "No flat face on the ejection side to push on: use a stripper plate, blade ejectors or "
                    "sleeves around bosses (toolmaker)."})
        return res
    allb = np.array([p["poly"].bounds for p in P])
    x0, y0 = allb[:, 0].min(), allb[:, 1].min()
    x1, y1 = allb[:, 2].max(), allb[:, 3].max()
    s = rule.pin_grid_spacing_mm
    if ((x1 - x0) / s + 1) * ((y1 - y0) / s + 1) > 40000:
        s = s * math.sqrt(((x1 - x0) / s + 1) * ((y1 - y0) / s + 1) / 40000)

    def centred(a, b):                     # grid points centred in [a, b] at spacing s
        n = int(math.floor((b - a) / s + 1e-9))
        return (a + b) / 2 - n * s / 2 + s * np.arange(n + 1)
    us, vs = centred(x0, x1), centred(y0, y1)
    grid = [(float(u), float(v)) for v in vs for u in us]
    best = None
    for D in sorted(rule.pin_diameters_mm, reverse=True):
        er = [p["poly"].buffer(-(D / 2 + rule.edge_clearance_mm)) for p in P]
        cands = grid + [(rp.x, rp.y) for rp in (g.representative_point() for g in er if not g.is_empty)]
        gap = max(rule.min_pin_spacing_mm, D + rule.edge_clearance_mm)
        kept = []
        for (u, v) in cands:
            pt = Point(u, v)
            j = next((i for i, g in enumerate(er) if not g.is_empty and g.contains(pt)), None)
            if j is None:
                continue
            if any(math.hypot(u - a, v - b) < gap - 1e-9 for a, b, _ in kept):
                continue
            kept.append((u, v, j))
            if len(kept) >= rule.max_pins_count:
                break
        if best is None or len(kept) > len(best[1]) or len(kept) >= rule.min_pins_count:
            best = (D, kept)
        if len(kept) >= rule.min_pins_count:
            break
    D, kept = best
    pins = []
    for i, (u, v, j) in enumerate(kept):
        p = np.zeros(3)
        p[iu], p[iv], p[k] = u, v, P[j]["level"]
        pins.append({"id": f"E{i + 1}", "location_mm": [_r(c, 2) for c in p], "diameter_mm": D})
    res.update({"pins": pins, "pin_diameter_mm": D, "pin_count": len(pins)})
    if len(pins) < rule.min_pins_count:
        res.update({"status": "WARN", "message": f"Only {len(pins)} pin(s) fit (rule minimum {rule.min_pins_count}, smallest diameter {D:g} mm): "
                    "add flat ejection pads or use a stripper plate / blade ejectors."})
    else:
        res["message"] = (f"{len(pins)} ejector pin(s) of {D:g} mm on flat ejection-side faces, spacing >= "
                          f"{max(rule.min_pin_spacing_mm, D + rule.edge_clearance_mm):g} mm, none on the cosmetic {rule.cosmetic_side} side.")
    return res
