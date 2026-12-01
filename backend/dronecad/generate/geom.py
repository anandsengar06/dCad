"""2D section helpers used by the print generator (slice -> polygon -> offset -> loft)."""
from __future__ import annotations

import math

import numpy as np
import trimesh
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.geometry.polygon import orient

import cadquery as cq

from .model import GenerationError


def slice_polygon(mesh: trimesh.Trimesh, y: float) -> Polygon:
    """Section of a lifting-surface mesh at span position y, as a polygon in (x, z)."""
    lo, hi = mesh.bounds[0][1], mesh.bounds[1][1]
    y = min(max(y, lo + 0.05), hi - 0.05)               # never slice exactly on an end cap
    path = mesh.section(plane_origin=[0, y, 0], plane_normal=[0, 1, 0])
    if path is None or not len(path.discrete):
        raise GenerationError("SECTION_FAILED", f"Could not slice the wing at y={y:.1f} mm.",
                              "The uploaded geometry may have gaps; re-export it as a closed solid.")
    polys = []
    for loop in path.discrete:
        if len(loop) >= 4:
            p = Polygon(np.asarray(loop)[:, [0, 2]])
            if p.is_valid and p.area > 1e-6:
                polys.append(p)
    if not polys:
        raise GenerationError("SECTION_FAILED", f"Slice at y={y:.1f} mm gave no valid section.", "Check the model for self-intersections.")
    return max(polys, key=lambda p: p.area)


def inset(poly: Polygon, t: float, what: str, y: float) -> Polygon:
    q = poly.buffer(-t)
    if isinstance(q, MultiPolygon):
        q = max(q.geoms, key=lambda g: g.area)
    if q.is_empty or q.area < 1.0:
        raise GenerationError("SKIN_TOO_THICK", f"The {what} of {t:g} mm leaves no interior at y={y:.1f} mm "
                              "(the section is thinner than twice the skin).",
                              "Reduce skin_thickness_mm in the rule set or choose a thicker airfoil/section.")
    return q


def ring_points(poly: Polygon, n: int) -> np.ndarray:
    """n points around the outline, CCW, starting at the leading edge (min x), uniform in arclength."""
    ring = np.array(orient(poly, 1.0).exterior.coords)[:-1]
    ring = np.roll(ring, -int(ring[:, 0].argmin()), axis=0)
    closed = np.vstack([ring, ring[:1]])
    seg = np.linalg.norm(np.diff(closed, axis=0), axis=1)
    s = np.r_[0, np.cumsum(seg)] / seg.sum()
    u = np.linspace(0, 1, n, endpoint=False)
    return np.column_stack([np.interp(u, s, closed[:, 0]), np.interp(u, s, closed[:, 1])])


def loft_polygons(polys: list[tuple[float, Polygon]], n: int = 96) -> cq.Solid:
    wires = []
    for y, p in polys:
        pts = ring_points(p, n)
        wires.append(cq.Wire.makePolygon([cq.Vector(float(x), float(y), float(z)) for x, z in pts], close=True))
    s = cq.Solid.makeLoft(wires, True)
    if not s.isValid() or s.Volume() <= 0:
        raise GenerationError("CAVITY_FAILED", "Could not build the interior cavity of a segment.", "Try a different segment count.")
    return s


def prism(poly: Polygon, y0: float, y1: float) -> cq.Solid:
    """Extrude a polygon along Y keeping EVERY vertex (no resampling, so small notches survive)."""
    poly = poly.simplify(0.02, preserve_topology=True)            # drops collinear/near-duplicate vertices OCC rejects
    ring = list(orient(poly, 1.0).exterior.coords)[:-1]
    pts = [ring[0]] + [q for p_, q in zip(ring, ring[1:]) if math.dist(p_, q) > 0.01]      # drop (near) zero-length edges
    wire = cq.Wire.makePolygon([cq.Vector(float(x), float(y0), float(z)) for x, z in pts], close=True)
    s = cq.Solid.extrudeLinear(cq.Face.makeFromWires(wire), cq.Vector(0, float(y1 - y0), 0))
    if not s.isValid() or abs(s.Volume()) <= 0:
        raise GenerationError("PRISM_FAILED", "A rib could not be built from its outline.", "Check rib and spar rule values.")
    return s


def z_range_at_x(poly: Polygon, x: float):
    g = LineString([(x, -1e5), (x, 1e5)]).intersection(poly)
    if g.is_empty:
        return None
    b = g.bounds
    return b[1], b[3]


def circle(x: float, z: float, r: float) -> Polygon:
    return Point(x, z).buffer(r, 32)


def rect(x: float, z: float, w: float, h: float) -> Polygon:
    return Polygon([(x - w / 2, z - h / 2), (x + w / 2, z - h / 2), (x + w / 2, z + h / 2), (x - w / 2, z + h / 2)])


def box_at(x0, x1, y0, y1, z0, z1) -> cq.Solid:
    return cq.Solid.makeBox(x1 - x0, y1 - y0, z1 - z0, cq.Vector(x0, y0, z0))


def cylinder_y(x, z, y0, y1, r) -> cq.Solid:
    return cq.Solid.makeCylinder(r, y1 - y0, cq.Vector(x, y0, z), cq.Vector(0, 1, 0))


def largest_solid(shape: cq.Shape) -> cq.Solid:
    sol = shape.Solids()
    if not sol:
        raise GenerationError("EMPTY_RESULT", "A boolean operation produced no solid.", "Check the input geometry.")
    return max(sol, key=lambda s: s.Volume())
