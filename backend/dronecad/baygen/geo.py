"""Small cadquery helpers for the bay generator. All coordinates are millimetres in the aircraft frame; boxes are [lo, hi] corner pairs."""
from __future__ import annotations

import cadquery as cq

from . import BayError


def box(lo, hi):
    return cq.Solid.makeBox(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], cq.Vector(*lo))


def cyl(start, axis: int, d: float, length: float):
    """Cylinder of diameter d from `start` along +axis (0 = X, 1 = Y, 2 = Z)."""
    v = [0.0, 0.0, 0.0]
    v[axis] = 1.0
    return cq.Solid.makeCylinder(d / 2.0, length, cq.Vector(*start), cq.Vector(*v))


def fuse(base, *others):
    r = base
    for o in others:
        if o is not None:
            r = r.fuse(o)
    return r.clean()


def cut(base, *others):
    r = base
    for o in others:
        if o is not None:
            r = r.cut(o)
    return r.clean()


def prism_xz(points, y0: float, y1: float):
    """Polygon given as (x, z) points, extruded along Y from y0 to y1."""
    wp = cq.Workplane("XZ", origin=(0, y1, 0)).polyline([(float(x), float(z)) for x, z in points]).close().extrude(y1 - y0)   # XZ normal is -Y
    return wp.val()


def prism_yz(points, x0: float, x1: float):
    """Polygon given as (y, z) points, extruded along X from x0 to x1."""
    return cq.Workplane("YZ", origin=(x0, 0, 0)).polyline([(float(y), float(z)) for y, z in points]).close().extrude(x1 - x0).val()


def rounded_rect_prism(cx: float, cy: float, lx: float, ly: float, r: float, z0: float, z1: float):
    """Rounded rectangle (centre cx, cy; size lx along X, ly along Y; corner radius r) extruded from z0 to z1."""
    r = max(0.0, min(r, lx / 2.0 - 1e-6, ly / 2.0 - 1e-6))
    w = cq.Workplane("XY", origin=(cx, cy, z0)).rect(lx, ly).extrude(z1 - z0)
    if r > 1e-9:
        w = w.edges("|Z").fillet(r)
    return w.val()


def bbox(shape) -> dict:
    b = shape.BoundingBox()
    return {"min": [round(b.xmin, 3), round(b.ymin, 3), round(b.zmin, 3)], "max": [round(b.xmax, 3), round(b.ymax, 3), round(b.zmax, 3)]}


def solid_count(shape) -> int:
    return len(shape.Solids())


def single_solid(shape, part_no: str):
    """A printed part must be ONE connected solid; anything else means a feature floats free."""
    n = solid_count(shape)
    if n != 1:
        raise BayError("BAY_PART_DISCONNECTED", f"Part {part_no} came out as {n} separate solids; a feature is not attached.",
                       "Internal geometry error for these inputs; check the rule values (wall, rail, latch sizes) and report the input hash.", 500)
    return shape


def centroid(shape) -> list[float]:
    c = shape.Center()
    return [round(c.x, 3), round(c.y, 3), round(c.z, 3)]
