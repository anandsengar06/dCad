"""Deterministic nesting of plate profiles on standard sheets, DXF per sheet and an SVG preview.

Method (bounding-box shelf packing, first-fit decreasing height; no randomness, no optimiser):
1. every profile is turned so the long side of its minimum rotated rectangle lies along X and moved to the origin;
2. a mirror pair (left / right part) is one unit: A, spacing, B side by side (CNC-PLT-001 mirror_pairs_together);
3. units are sorted by height, then width, then part number (largest first) and placed left to right on shelves: a unit goes on
   the first shelf of the current sheet with room (x + w <= sheet width - margin, h <= shelf height); else a new shelf
   (y = previous shelf + its height + spacing) if it fits under the sheet margin; else a new sheet. A unit is turned 90 deg only
   when it does not fit the usable width the other way. Parts are `part_spacing_mm` apart and `sheet_margin_mm` from the edges;
   the spacing must be >= the router tool diameter (rule check), so the cutter passes between neighbours.
4. utilisation = sum of true part areas (profile minus inner loops) / sheet area.
DXF layers: CUT (outer profile and non-drilled inner loops, nominal geometry - the CAM system applies tool-radius / kerf
compensation), HOLES (round inner loops matching a library drill), ENGRAVE (part number), TABS (bridge segments), SHEET (outline).
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

from shapely import affinity
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient


def _r(v, n=2):
    return None if v is None else round(float(v), n)


def normalise(poly: Polygon) -> tuple[Polygon, float]:
    """Turn the long side of the minimum rotated rectangle onto X and move the bounds to the origin. Returns (polygon, angle deg)."""
    mrr = poly.minimum_rotated_rectangle
    c = list(mrr.exterior.coords)[:-1]
    best = None
    for i in range(len(c)):
        a, b = c[i], c[(i + 1) % len(c)]
        ln = math.hypot(b[0] - a[0], b[1] - a[1])
        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180.0
        key = (-round(ln, 6), round(ang, 6))
        if best is None or key < best[0]:
            best = (key, ang)
    ang = best[1] if best else 0.0
    if abs(ang) < 1e-6 or abs(ang - 180.0) < 1e-6:
        ang = 0.0
    p = affinity.rotate(poly, -ang, origin=(0, 0)) if ang else poly
    # keep the axis-aligned box when it is as tight (stable output for rectangles)
    if (poly.bounds[2] - poly.bounds[0]) * (poly.bounds[3] - poly.bounds[1]) <= (p.bounds[2] - p.bounds[0]) * (p.bounds[3] - p.bounds[1]) + 1e-6:
        p, ang = poly, 0.0
        if (p.bounds[3] - p.bounds[1]) > (p.bounds[2] - p.bounds[0]) + 1e-9:
            p, ang = affinity.rotate(p, 90, origin=(0, 0)), 90.0
    b = p.bounds
    p = affinity.translate(p, -b[0], -b[1])
    return orient(p, 1.0), ang


def nest(items: list[dict], sheet_w: float, sheet_h: float, margin: float, spacing: float, pairs: Optional[list] = None,
         max_sheets: int = 10000) -> dict:
    """items: [{key, part_no, poly (normalised Polygon), area_mm2}] (one entry per copy). pairs: [(key_a, key_b)] placed together.
    Returns {sheets: [{index, placements: [...], used_area_mm2, utilisation_pct}], unplaced: [...]}. Positions in mm."""
    by = {it["key"]: it for it in items}
    units, done = [], set()
    for a, b in pairs or []:
        if a in by and b in by and a not in done and b not in done:
            A, B = by[a], by[b]
            wa, ha = A["poly"].bounds[2], A["poly"].bounds[3]
            wb, hb = B["poly"].bounds[2], B["poly"].bounds[3]
            units.append({"members": [(A, 0.0), (B, wa + spacing)], "w": wa + spacing + wb, "h": max(ha, hb), "name": min(A["part_no"], B["part_no"]),
                          "key": a})
            done |= {a, b}
    for it in items:
        if it["key"] in done:
            continue
        units.append({"members": [(it, 0.0)], "w": it["poly"].bounds[2], "h": it["poly"].bounds[3], "name": it["part_no"], "key": it["key"]})
    uw, uh = sheet_w - 2 * margin, sheet_h - 2 * margin
    for u in units:
        u["rot"] = False
        if u["w"] > uw + 1e-9 and u["h"] <= uw + 1e-9 and u["w"] <= uh + 1e-9:
            u["rot"] = True
            u["w"], u["h"] = u["h"], u["w"]
    units.sort(key=lambda u: (-round(u["h"], 6), -round(u["w"], 6), u["name"], str(u["key"])))
    sheets: list[dict] = []
    unplaced = []
    for u in units:
        if u["w"] > uw + 1e-9 or u["h"] > uh + 1e-9:
            unplaced.append({"part_no": u["name"], "w_mm": _r(u["w"]), "h_mm": _r(u["h"]), "reason": "larger than the usable sheet"})
            continue
        placed = False
        for sh in sheets[-1:]:                       # first fit on the current (last) sheet only: earlier sheets are closed
            for shelf in sh["shelves"]:
                if shelf["x"] + u["w"] <= sheet_w - margin + 1e-9 and u["h"] <= shelf["h"] + 1e-9:
                    _place(sh, u, shelf["x"], shelf["y"])
                    shelf["x"] += u["w"] + spacing
                    placed = True
                    break
            if not placed:
                y = sh["next_y"]
                if y + u["h"] <= sheet_h - margin + 1e-9:
                    shelf = {"y": y, "h": u["h"], "x": margin}
                    sh["shelves"].append(shelf)
                    sh["next_y"] = y + u["h"] + spacing
                    _place(sh, u, shelf["x"], shelf["y"])
                    shelf["x"] += u["w"] + spacing
                    placed = True
        if not placed:
            if len(sheets) >= max_sheets:
                unplaced.append({"part_no": u["name"], "reason": f"more than {max_sheets} sheets"})
                continue
            sh = {"index": len(sheets) + 1, "placements": [], "shelves": [], "next_y": margin}
            sheets.append(sh)
            shelf = {"y": margin, "h": u["h"], "x": margin}
            sh["shelves"].append(shelf)
            sh["next_y"] = margin + u["h"] + spacing
            _place(sh, u, margin, margin)
            shelf["x"] += u["w"] + spacing
    area = sheet_w * sheet_h
    for sh in sheets:
        used = sum(p["area_mm2"] for p in sh["placements"])
        sh["used_area_mm2"] = _r(used, 1)
        sh["utilisation_pct"] = _r(100.0 * used / area, 2)
        sh["parts"] = len(sh["placements"])
        del sh["shelves"], sh["next_y"]
    return {"sheet_mm": [sheet_w, sheet_h], "margin_mm": margin, "spacing_mm": spacing, "sheets": sheets, "unplaced": unplaced}


def _place(sh: dict, u: dict, x: float, y: float) -> None:
    for it, dx in u["members"]:
        p = it["poly"]
        if u["rot"]:                                   # turn 90 deg: (x, y) -> (h - y, x) inside the unit box
            p = affinity.rotate(p, 90, origin=(0, 0))
            b = p.bounds
            p = affinity.translate(p, -b[0], -b[1])
            px, py = x, y + dx
        else:
            px, py = x + dx, y
        placed = affinity.translate(p, px, py)
        sh["placements"].append({"part_no": it["part_no"], "key": it["key"], "x_mm": _r(px, 3), "y_mm": _r(py, 3), "rotated_90": bool(u["rot"]),
                                 "w_mm": _r(placed.bounds[2] - placed.bounds[0], 3), "h_mm": _r(placed.bounds[3] - placed.bounds[1], 3),
                                 "area_mm2": float(it["area_mm2"]), "_poly": placed, "_holes": it.get("holes", [])})


def kits_per_sheet(kit: list[dict], sheet_w, sheet_h, margin, spacing, pairs, cap_parts: int = 400) -> tuple[int, Optional[dict]]:
    """Largest K such that K complete kits (one aircraft set each) fit on ONE sheet; (0, None) when one kit needs several sheets."""
    best = (0, None)
    k = 1
    while k * len(kit) <= cap_parts:
        items, prs = [], []
        for j in range(k):
            for it in kit:
                items.append({**it, "key": f"{it['key']}#{j + 1}"})
            prs += [(f"{a}#{j + 1}", f"{b}#{j + 1}") for a, b in pairs or []]
        n = nest(items, sheet_w, sheet_h, margin, spacing, prs, max_sheets=2)
        if len(n["sheets"]) != 1 or n["unplaced"]:
            break
        best = (k, n)
        k += 1
    return best


# ------------------------------------------------------------------ tabs, DXF, SVG
def tabs_for(poly: Polygon, rule) -> list[dict]:
    """Bridge positions along the outer contour, evenly spaced by arc length from its first vertex (CNC-PLT-001)."""
    if not rule.tabs:
        return []
    ring = poly.exterior
    L = ring.length
    n = max(rule.min_tabs_count, int(math.ceil(L / rule.tab_spacing_mm - 1e-9)))
    out = []
    for i in range(n):
        s = (i + 0.5) * L / n
        a = ring.interpolate(max(0.0, s - rule.tab_width_mm / 2))
        b = ring.interpolate(min(L, s + rule.tab_width_mm / 2))
        out.append({"a": (a.x, a.y), "b": (b.x, b.y)})
    return out


def write_sheet_dxf(path: Path, sheet: dict, sheet_mm, rule, drill_ok) -> None:
    """One sheet as DXF (mm). drill_ok(diameter) -> True when the round loop is drilled (HOLES layer) rather than contoured."""
    import ezdxf
    from dronecad.workinst.fixtures import _fixed_dxf_meta
    with _fixed_dxf_meta():
        doc = ezdxf.new("R2010", setup=True)
        doc.header["$INSUNITS"] = 4
        for name, color in (("CUT", 1), ("HOLES", 3), ("ENGRAVE", 5), ("TABS", 6), ("SHEET", 8)):
            doc.layers.add(name, color=color)
        msp = doc.modelspace()
        W, H = sheet_mm
        msp.add_lwpolyline([(0, 0), (W, 0), (W, H), (0, H)], close=True, dxfattribs={"layer": "SHEET"})
        for p in sheet["placements"]:
            poly = p["_poly"]
            msp.add_lwpolyline([(round(x, 4), round(y, 4)) for x, y in list(poly.exterior.coords)[:-1]], close=True, dxfattribs={"layer": "CUT"})
            for ring in poly.interiors:
                d = _round_diameter(ring)
                if d is not None and drill_ok(d[0]):
                    msp.add_circle((round(d[1], 4), round(d[2], 4)), round(d[0] / 2, 4), dxfattribs={"layer": "HOLES"})
                else:
                    msp.add_lwpolyline([(round(x, 4), round(y, 4)) for x, y in list(ring.coords)[:-1]], close=True, dxfattribs={"layer": "CUT"})
            rp = poly.representative_point()
            t = msp.add_text(p["part_no"], height=rule.engrave_text_height_mm, dxfattribs={"layer": "ENGRAVE"})
            t.set_placement((round(rp.x, 3), round(rp.y, 3)), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
            for tb in tabs_for(poly, rule):
                msp.add_line(tuple(round(v, 4) for v in tb["a"]), tuple(round(v, 4) for v in tb["b"]), dxfattribs={"layer": "TABS"})
        doc.saveas(path)


def _round_diameter(ring) -> Optional[tuple[float, float, float]]:
    import numpy as np
    from .geometry import arc_coverage_deg, fit_circle
    pts = np.asarray(ring.coords)[:-1]
    if len(pts) < 6:
        return None
    c, r, res = fit_circle(pts)
    if r <= 0 or res / r > 0.03 or arc_coverage_deg(pts, c) < 300:
        return None
    return (2 * r, float(c[0]), float(c[1]))


def sheet_svg(sheet: dict, sheet_mm, title: str = "") -> str:
    """Deterministic SVG preview (mm units, y up flipped to screen)."""
    W, H = sheet_mm
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:g} {H:g}" width="100%" preserveAspectRatio="xMidYMid meet">',
           f'<title>{_esc(title)}</title>',
           f'<rect x="0" y="0" width="{W:g}" height="{H:g}" fill="none" stroke="#888" stroke-width="{max(W, H) / 400:.3g}"/>']
    sw = max(W, H) / 600
    for p in sheet["placements"]:
        poly = p["_poly"]
        d = "M" + " L".join(f"{x:.2f},{H - y:.2f}" for x, y in list(poly.exterior.coords)[:-1]) + " Z"
        for ring in poly.interiors:
            d += " M" + " L".join(f"{x:.2f},{H - y:.2f}" for x, y in list(ring.coords)[:-1]) + " Z"
        out.append(f'<path d="{d}" fill="rgba(80,160,255,0.25)" fill-rule="evenodd" stroke="#3a8eff" stroke-width="{sw:.3g}"><title>{_esc(p["part_no"])}</title></path>')
        rp = poly.representative_point()
        fs = max(min(p["h_mm"] * 0.3, W / 60), 2.0)
        out.append(f'<text x="{rp.x:.1f}" y="{H - rp.y:.1f}" font-size="{fs:.1f}" text-anchor="middle" dominant-baseline="middle" fill="#ddd">{_esc(p["part_no"])}</text>')
    out.append("</svg>")
    return "\n".join(out)


def _esc(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
