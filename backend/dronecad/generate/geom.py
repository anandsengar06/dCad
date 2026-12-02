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


# ------------------------------------------------------------------ boolean / envelope guards
# A corrupted result must never become a design. Every check below works on the exact B-rep geometry (never on a stored
# triangulation, which can be stale or garbage) and fails loudly with a code, the numbers and a hint.
BBOX_TOL_MM = 0.5                     # slack for bbox containment (tolerances, fuzzy booleans)
VOL_TOL_REL = 1e-3                    # relative slack for volume bookkeeping (OCC volume integration noise on B-splines is ~1e-4)


def exact_bbox(shape) -> tuple[float, float, float, float, float, float]:
    """(xmin, ymin, zmin, xmax, ymax, zmax) of the B-rep geometry, ignoring any triangulation stored on the faces."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, b, False, False)
    if b.IsVoid():
        raise GenerationError("EMPTY_RESULT", "A geometry operation produced an empty shape.", "Check the input geometry.")
    return tuple(float(v) for v in b.Get())


def bbox_inside(inner, outer, tol: float = BBOX_TOL_MM) -> bool:
    return all(inner[i] >= outer[i] - tol for i in range(3)) and all(inner[i] <= outer[i] + tol for i in range(3, 6))


def bbox_union(a, b):
    return tuple(min(a[i], b[i]) for i in range(3)) + tuple(max(a[i], b[i]) for i in range(3, 6))


def _fmt_bb(b) -> str:
    return f"x {b[0]:.1f}..{b[3]:.1f}, y {b[1]:.1f}..{b[4]:.1f}, z {b[2]:.1f}..{b[5]:.1f} mm"


def checked_boolean(op: str, shape, tool, code: str, what: str, hint: str, tol: float = BBOX_TOL_MM):
    """One boolean (op = 'cut' | 'fuse' | 'intersect') of ONE tool, validated before it is used:
      * the result is a valid, non-empty solid;
      * its bbox stays inside what the operation can produce (cut/intersect: inside the host; fuse: inside host U tool);
      * its volume changes by no more than the tool can explain (cut: V0 - Vtool <= V <= V0; fuse: max(V0, Vt) <= V <= V0 + Vt;
        intersect: V <= min(V0, Vt)).
    Anything else is a silently corrupted OCC result and raises GenerationError(code) with the numbers."""
    try:
        res = getattr(shape, op)(tool)
    except Exception as e:  # noqa: BLE001
        raise GenerationError(code, f"The CAD kernel failed on {what} ({e}).", hint)
    validate_boolean(op, shape, tool, res, code, what, hint, tol)
    return res


def validate_boolean(op: str, shape, tool, res, code: str, what: str, hint: str, tol: float = BBOX_TOL_MM) -> None:
    """Check an already computed boolean result; see checked_boolean."""
    if res is None or not res.Solids():
        raise GenerationError(code, f"{what}: the CAD kernel returned no solid.", hint)
    if not res.isValid():
        raise GenerationError(code, f"{what}: the CAD kernel returned an invalid solid.", hint)
    b0, br = exact_bbox(shape), exact_bbox(res)
    bt = exact_bbox(tool) if tool.Solids() else b0
    v0, vt, vr = shape.Volume(), tool.Volume(), res.Volume()
    vtol = VOL_TOL_REL * (v0 + vt) + 1.0
    lim = bbox_union(b0, bt) if op == "fuse" else b0
    if not bbox_inside(br, lim, tol):
        raise GenerationError(code, f"{what}: the result's bounding box ({_fmt_bb(br)}) grew beyond what the operation can produce "
                                    f"({_fmt_bb(lim)}): the CAD kernel returned a corrupted solid.", hint)
    if op == "cut":
        ok = v0 - vt - vtol <= vr <= v0 + vtol and vr > 0
        expect = f"{max(v0 - vt, 0):.0f}..{v0:.0f}"
    elif op == "fuse":
        ok = max(v0, vt) - vtol <= vr <= v0 + vt + vtol
        expect = f"{max(v0, vt):.0f}..{v0 + vt:.0f}"
    else:
        ok = 0 < vr <= min(v0, vt) + vtol
        expect = f"0..{min(v0, vt):.0f}"
    if not ok:
        raise GenerationError(code, f"{what}: the result's volume {vr:.0f} mm3 is outside what the operation can produce ({expect} mm3 "
                                    f"from {v0:.0f} mm3 and a {vt:.0f} mm3 tool): the CAD kernel returned a corrupted solid.", hint)


def check_parts_inside(parts, envelope, stage: str, tol: float = 1.0, allowance=None) -> None:
    """Post-integration guard: every printed part's exact bbox must lie inside `envelope` (bbox of the original wing) + tol.
    `allowance(part)` may return extra (dx_lo, dy_lo, dz_lo, dx_hi, dy_hi, dz_hi) mm for features that legitimately stand
    proud of the outline (a control horn under the skin)."""
    for p in parts:
        if getattr(p, "process", None) != "print":
            continue
        bb = exact_bbox(p.shape)
        extra = allowance(p) if allowance else (0, 0, 0, 0, 0, 0)
        lim = tuple(envelope[i] - extra[i] for i in range(3)) + tuple(envelope[i] + extra[i] for i in range(3, 6))
        if not bbox_inside(bb, lim, tol):
            raise GenerationError("GEOMETRY_OUTSIDE_ENVELOPE",
                                  f"After {stage}, part {p.part_no} spans {_fmt_bb(bb)}, outside the original wing ({_fmt_bb(lim)}, +{tol:g} mm): "
                                  "a CAD operation produced a corrupted part, so no design was produced.",
                                  "Move or resize the last component / control surface you added and generate again; report it if it persists.")


def check_mesh_matches(shape, mesh, part_no: str, tol: float = 1.0) -> None:
    """The triangulation used for orientation, balance and export must match the B-rep it came from."""
    bb = exact_bbox(shape)
    mb = (*[float(v) for v in mesh.bounds[0]], *[float(v) for v in mesh.bounds[1]])
    if len(mesh.vertices) == 0 or not (bbox_inside(mb, bb, tol) and bbox_inside(bb, mb, tol)):
        raise GenerationError("MESH_CORRUPTED", f"The triangulation of {part_no} spans {_fmt_bb(mb) if len(mesh.vertices) else 'nothing'} "
                                                f"but the part itself spans {_fmt_bb(bb)}.",
                              "Move the last component or control surface slightly and generate again; report it if it persists.")
