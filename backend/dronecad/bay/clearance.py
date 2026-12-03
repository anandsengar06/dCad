"""Envelope versus the available space (WP-B1): per-face margins, what fits and what no longer fits. Check only, nothing is cut.

Frame: aircraft X aft, Y starboard, Z up (mm). A box is {"min": [x, y, z], "max": [x, y, z]}. The six faces are named
fore (-X), aft (+X), port (-Y), starboard (+Y), bottom (-Z), top (+Z).

The available space is a `Host`:
  * BoxHost            an interior box (typed by the user, or a design's outer box shrunk by the wall);
  * MeshHost           a closed outer surface sliced at X stations: the section polygon (in the Y-Z plane) the reference point lies in; when
                       that section has a cavity (hollow shell) the cavity is the interior, otherwise the silhouette shrunk by `wall_mm`.
Margin of a face = the straight-line distance, along the face normal, from the face to the interior boundary (negative = the face
sticks out by that much). Sampled along the face edge (corners included) and at every X station; the minimum is reported.
Deterministic: fixed stations, no randomness.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry import box as sbox
from shapely.ops import unary_union

FACES = ("fore", "aft", "port", "starboard", "bottom", "top")
FACE_LABEL = {"fore": "fore (-X)", "aft": "aft (+X)", "port": "port (-Y)", "starboard": "starboard (+Y)", "bottom": "bottom (-Z)", "top": "top (+Z)"}
N_STATIONS = 9                      # X stations sampled across the box (ends included)
N_EDGE = 7                          # sample points per face edge (corners included)
FAR = 1.0e6


def r2(v) -> float:
    v = round(float(v), 2)
    return 0.0 if v == 0 else v


def box_dict(lo, hi) -> dict:
    return {"min": [r2(v) for v in lo], "max": [r2(v) for v in hi]}


def box_size(b: dict) -> list[float]:
    return [r2(b["max"][k] - b["min"][k]) for k in range(3)]


def union_box(boxes: list[dict]) -> dict:
    return box_dict([min(b["min"][k] for b in boxes) for k in range(3)], [max(b["max"][k] for b in boxes) for k in range(3)])


# ------------------------------------------------------------------ hosts
class BoxHost:
    """An interior box: constant section along X."""

    def __init__(self, lo, hi, source: str, wall_mm: float | None = None, note: str = ""):
        self.lo, self.hi = [float(v) for v in lo], [float(v) for v in hi]
        if any(self.hi[k] <= self.lo[k] for k in range(3)):
            raise ValueError("interior box has a zero or negative size")
        self.source, self.wall_mm, self.note = source, wall_mm, note
        self.x_range = (self.lo[0], self.hi[0])
        self._poly = sbox(self.lo[1], self.lo[2], self.hi[1], self.hi[2])

    def interior_at(self, x: float, ref_yz) -> Polygon | None:
        return self._poly if self.lo[0] - 1e-9 <= x <= self.hi[0] + 1e-9 else None

    def describe(self) -> dict:
        return {"source": self.source, "wall_mm": self.wall_mm, "interior_box_mm": box_dict(self.lo, self.hi), "note": self.note}


def _rings_to_geom(rings: list[np.ndarray]):
    """Even-odd fill of closed rings (outer silhouette, cavity, ...): a ring inside a ring is a hole."""
    polys = []
    for r in rings:
        if len(r) >= 3:
            p = Polygon(r).buffer(0)
            if not p.is_empty and p.area > 1e-9:
                polys.append(p)
    polys.sort(key=lambda p: -p.area)
    g = Polygon()
    for p in polys:
        g = g.symmetric_difference(p)
    return g


class MeshHost:
    """A closed surface (trimesh, mm) sliced by planes x = const. `wall_mm` shrinks a solid silhouette; a cavity is used as it is."""

    def __init__(self, mesh, wall_mm: float | None, source: str, note: str = ""):
        self.mesh, self.wall_mm, self.source, self.note = mesh, wall_mm, source, note
        b = mesh.bounds
        self.x_range = (float(b[0][0]), float(b[1][0]))
        self.bounds = [[float(v) for v in b[0]], [float(v) for v in b[1]]]
        self._cache: dict = {}
        self.used_cavity = False

    def interior_at(self, x: float, ref_yz) -> Polygon | None:
        key = (round(x, 6), round(ref_yz[0], 6), round(ref_yz[1], 6))
        if key in self._cache:
            return self._cache[key]
        out = None
        sl = self.mesh.section(plane_origin=[x, 0.0, 0.0], plane_normal=[1.0, 0.0, 0.0]) if self.x_range[0] <= x <= self.x_range[1] else None
        if sl is not None:
            rings = [np.asarray(d)[:, 1:3] for d in sl.discrete]
            g = _rings_to_geom(rings)
            pt = Point(ref_yz[0], ref_yz[1])
            polys = list(g.geoms) if hasattr(g, "geoms") else ([g] if not g.is_empty else [])
            for p in polys:
                if Polygon(p.exterior).contains(pt):
                    hole = next((Polygon(i) for i in p.interiors if Polygon(i).contains(pt)), None)
                    if hole is not None:
                        out, self.used_cavity = hole, True
                    elif p.contains(pt):
                        if self.wall_mm is None:
                            raise ValueError("wall_mm is needed to shrink a solid host silhouette")
                        q = p.buffer(-self.wall_mm)
                        if not q.is_empty:
                            out = max(list(q.geoms), key=lambda z: z.area) if hasattr(q, "geoms") else q
                    break
        self._cache[key] = out
        return out

    def describe(self) -> dict:
        return {"source": self.source, "wall_mm": self.wall_mm, "outer_bounds_mm": box_dict(*self.bounds), "note": self.note,
                "cavity_used": self.used_cavity}


# ------------------------------------------------------------------ margins
def _ray_distance(poly: Polygon, p: Point, d: tuple[float, float]) -> float:
    """Signed distance from p to the polygon boundary along d: positive when p is inside (distance to the exit), negative when
    outside (minus the distance to the polygon)."""
    if not poly.contains(p) and not poly.touches(p):
        return -float(poly.distance(p))
    line = LineString([(p.x, p.y), (p.x + d[0] * FAR, p.y + d[1] * FAR)])
    hit = line.intersection(poly.boundary)
    if hit.is_empty:
        return FAR
    return float(min(math.hypot(x - p.x, y - p.y) for x, y in _coords_of(hit)))


def _coords_of(g):
    if g.is_empty:
        return []
    if hasattr(g, "geoms"):
        return [c for sub in g.geoms for c in _coords_of(sub)]
    return [(c[0], c[1]) for c in g.coords]


def stations(lo_x: float, hi_x: float) -> list[float]:
    return [lo_x + (hi_x - lo_x) * i / (N_STATIONS - 1) for i in range(N_STATIONS)]


def section_margins(poly: Polygon, y0, y1, z0, z1) -> dict:
    """Margins of the four lateral faces of the rectangle [y0, y1] x [z0, z1] in the Y-Z section polygon."""
    ys = [y0 + (y1 - y0) * i / (N_EDGE - 1) for i in range(N_EDGE)]
    zs = [z0 + (z1 - z0) * i / (N_EDGE - 1) for i in range(N_EDGE)]
    return {
        "port": min(_ray_distance(poly, Point(y0, z), (-1.0, 0.0)) for z in zs),
        "starboard": min(_ray_distance(poly, Point(y1, z), (1.0, 0.0)) for z in zs),
        "bottom": min(_ray_distance(poly, Point(y, z0), (0.0, -1.0)) for y in ys),
        "top": min(_ray_distance(poly, Point(y, z1), (0.0, 1.0)) for y in ys),
    }


def fit_box(host, box: dict, ref_yz=None) -> dict:
    """Margins of one box in the host. Returns {fits, margins_mm{face}, worst_station_x_mm, outside_host_x_mm, overlap_area_mm2}.
    A margin is the room left beyond that face (>= 0 fits); negative = the face sticks out by that much."""
    lo, hi = box["min"], box["max"]
    ref = ref_yz or ((lo[1] + hi[1]) / 2.0, (lo[2] + hi[2]) / 2.0)
    margins = {f: FAR for f in FACES}
    margins["fore"], margins["aft"] = lo[0] - host.x_range[0], host.x_range[1] - hi[0]
    worst_x, outside, area = None, [], 0.0
    rect = sbox(lo[1], lo[2], hi[1], hi[2])
    for x in stations(max(lo[0], host.x_range[0]) if hi[0] > host.x_range[0] else lo[0], min(hi[0], host.x_range[1]) if lo[0] < host.x_range[1] else hi[0]):
        poly = host.interior_at(x, ref)
        if poly is None:
            outside.append(r2(x))
            continue
        m = section_margins(poly, lo[1], hi[1], lo[2], hi[2])
        for f, v in m.items():
            if v < margins[f]:
                margins[f] = v
                worst_x = r2(x)
        area = max(area, rect.difference(poly).area)
    for f in ("port", "starboard", "bottom", "top"):
        if margins[f] == FAR:                                    # no station inside the host along the box: nothing to measure
            margins[f] = -FAR
    if outside:
        for f in ("port", "starboard", "bottom", "top"):
            margins[f] = min(margins[f], -FAR)
    fits = all(v >= -1e-9 for v in margins.values()) and not outside and area <= 1e-6
    shown = {f: (None if abs(v) >= FAR else r2(v)) for f, v in margins.items()}
    return {"fits": bool(fits), "margins_mm": shown, "worst_station_x_mm": worst_x, "outside_host_x_mm": outside, "overlap_area_mm2": r2(area),
            "worst_margin_mm": None if any(v is None for v in shown.values()) else min(shown.values())}


# ------------------------------------------------------------------ what no longer fits
def overlap_mm(a: dict, b: dict) -> list[float] | None:
    """Overlap depth per axis of two boxes, or None when they do not overlap (touching counts as no overlap)."""
    o = [min(a["max"][k], b["max"][k]) - max(a["min"][k], b["min"][k]) for k in range(3)]
    return [r2(v) for v in o] if all(v > 1e-9 for v in o) else None


def contains_box(outer: dict, inner: dict) -> bool:
    return all(outer["min"][k] <= inner["min"][k] + 1e-9 and outer["max"][k] >= inner["max"][k] - 1e-9 for k in range(3))


@dataclass(frozen=True)
class OtherItem:
    """Something already in the aircraft that the new envelope could now collide with."""
    name: str
    kind: str                       # component | point_mass | body
    box: dict
    ref: str = ""                   # part_no / point mass name


def what_no_longer_fits(envelope_boxes: list[dict], others: list[OtherItem]) -> list[dict]:
    """Every other item whose box overlaps one of the new envelope boxes, with the overlap per axis. Before = free of the new bay,
    after = collides. Items that do not overlap are not listed."""
    out = []
    for it in others:
        best = None
        for eb in envelope_boxes:
            o = overlap_mm(eb, it.box)
            if o is not None and (best is None or min(o) > min(best)):
                best = o
        if best is not None:
            out.append({"name": it.name, "kind": it.kind, "ref": it.ref, "box_mm": it.box, "before": "free of the new bay (no overlap)",
                        "after": f"overlaps the new bay envelope by {best[0]:g} x {best[1]:g} x {best[2]:g} mm (X x Y x Z)", "overlap_mm": best})
    out.sort(key=lambda r: (r["kind"], r["name"], r["ref"]))
    return out
