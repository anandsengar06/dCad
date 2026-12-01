"""Laser-cut flat patterns as DXF (millimetres). Kerf compensation: the outer cut path is offset OUTWARD by kerf/2 and
hole cut paths INWARD by kerf/2, so the finished part has the nominal size. Layers: CUT, ENGRAVE (part number), REF (nominal)."""
from __future__ import annotations

from pathlib import Path

import ezdxf
from shapely.geometry import Polygon


def _build(msp, fp: dict, dx: float, dz: float):
    k = fp["kerf_mm"] / 2
    nominal = Polygon(fp["outline"])
    cut = nominal.buffer(k, join_style=2, mitre_limit=2.0)
    msp.add_lwpolyline([(x + dx, z + dz) for x, z in list(cut.exterior.coords)[:-1]], close=True, dxfattribs={"layer": "CUT"})
    msp.add_lwpolyline([(x + dx, z + dz) for x, z in list(nominal.exterior.coords)[:-1]], close=True, dxfattribs={"layer": "REF"})
    for cx, cz, r in fp["holes"]:
        msp.add_circle((cx + dx, cz + dz), r - k, dxfattribs={"layer": "CUT"})
    b = nominal.bounds
    t = msp.add_text(fp["part_no"], height=3.0, dxfattribs={"layer": "ENGRAVE"})
    t.set_placement(((b[0] + b[2]) / 2 + dx - 20, (b[1] + b[3]) / 2 + dz - 1.5))
    return cut.bounds


def _doc():
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 4
    for name, color in (("CUT", 1), ("ENGRAVE", 5), ("REF", 8)):
        doc.layers.add(name, color=color)
    return doc


def write_flat_pattern(path: Path, fp: dict) -> tuple[float, float]:
    """One part, moved so the cut outline's lower-left corner is the origin. Returns (width, height) of the cut outline."""
    k = fp["kerf_mm"] / 2
    b = Polygon(fp["outline"]).buffer(k, join_style=2, mitre_limit=2.0).bounds
    doc = _doc()
    cb = _build(doc.modelspace(), fp, -b[0], -b[1])
    doc.saveas(path)
    return cb[2] - cb[0], cb[3] - cb[1]


def write_laser_sheet(path: Path, flats: list[dict], sheet_width_mm: float = 600.0, gap_mm: float = 5.0) -> dict:
    """All parts on one sheet, shelf-packed left to right, top to bottom (nesting is not optimised)."""
    doc = _doc()
    msp = doc.modelspace()
    x = y = row = 0.0
    placed = []
    for fp in sorted(flats, key=lambda f: -Polygon(f["outline"]).area):
        b = Polygon(fp["outline"]).buffer(fp["kerf_mm"] / 2, join_style=2, mitre_limit=2.0).bounds
        w, h = b[2] - b[0], b[3] - b[1]
        if x + w > sheet_width_mm and x > 0:
            x, y, row = 0.0, y + row + gap_mm, 0.0
        _build(msp, fp, x - b[0], y - b[1])
        placed.append({"part_no": fp["part_no"], "x": round(x, 2), "y": round(y, 2), "w": round(w, 2), "h": round(h, 2)})
        x += w + gap_mm
        row = max(row, h)
    doc.saveas(path)
    return {"sheet_width_mm": sheet_width_mm, "used_height_mm": round(y + row, 2), "placements": placed}
