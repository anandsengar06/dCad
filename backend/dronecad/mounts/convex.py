"""Exact distances between convex solids by alternating projection (deterministic, no sampling).

Sets: `Box` (axis-aligned) and `Revolve` (a solid of revolution about an axis: disc, cylinder, cone / frustum). Both are convex, so
alternating nearest-point projections between two of them converge to a pair of closest points (von Neumann / Cheney-Goldstein);
the distance is then exact up to the stated tolerance. A body of revolution is projected in its meridian half-plane (axial t,
radial rho): the nearest point of a point lies in the same meridian plane, so a 2-D projection onto the convex profile polygon is exact.
Units are whatever the caller uses (mm in this package). distance() returns 0.0 when the sets touch or intersect.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

TOL = 1e-7
MAX_ITER = 4000


def unit(v) -> np.ndarray:
    a = np.asarray(v, float)
    n = float(np.linalg.norm(a))
    if not math.isfinite(n) or n < 1e-12:
        raise ValueError("a direction vector must be finite and not zero")
    return a / n


def _closest_on_segment(p, a, b):
    ab = b - a
    d = float(ab @ ab)
    if d < 1e-18:
        return a.copy()
    t = min(1.0, max(0.0, float((p - a) @ ab) / d))
    return a + t * ab


def _inside_convex_polygon(p, poly) -> bool:
    n = len(poly)
    sign = 0.0
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        if abs(cross) < 1e-12:
            continue
        if sign == 0.0:
            sign = math.copysign(1.0, cross)
        elif math.copysign(1.0, cross) != sign:
            return False
    return True


def project_polygon(p, poly) -> np.ndarray:
    """Nearest point of a convex polygon (2-D, any winding; a 2-vertex 'polygon' is a segment) to p."""
    p = np.asarray(p, float)
    poly = [np.asarray(q, float) for q in poly]
    if len(poly) == 1:
        return poly[0].copy()
    if len(poly) >= 3 and _inside_convex_polygon(p, poly):
        return p.copy()
    best, bd = None, float("inf")
    for i in range(len(poly) if len(poly) > 2 else 1):
        c = _closest_on_segment(p, poly[i], poly[(i + 1) % len(poly)])
        d = float((c - p) @ (c - p))
        if d < bd:
            best, bd = c, d
    return best


@dataclass(frozen=True)
class Box:
    lo: tuple
    hi: tuple

    def project(self, p) -> np.ndarray:
        return np.minimum(np.maximum(np.asarray(p, float), self.lo), self.hi)

    def centre(self) -> np.ndarray:
        return (np.asarray(self.lo, float) + np.asarray(self.hi, float)) / 2.0

    def aabb(self):
        return np.asarray(self.lo, float), np.asarray(self.hi, float)


@dataclass(frozen=True)
class Revolve:
    """Solid of revolution about the axis through `origin` along unit `axis`; `profile` = convex polygon of (t, rho) with rho >= 0."""
    origin: tuple
    axis: tuple
    profile: tuple

    def project(self, p) -> np.ndarray:
        o, a = np.asarray(self.origin, float), np.asarray(self.axis, float)
        d = np.asarray(p, float) - o
        t = float(d @ a)
        perp = d - t * a
        rho = float(np.linalg.norm(perp))
        q = project_polygon((t, rho), self.profile)
        radial = perp / rho if rho > 1e-12 else _any_perp(a)        # on the axis any meridian plane will do
        return o + q[0] * a + q[1] * radial

    def centre(self) -> np.ndarray:
        o, a = np.asarray(self.origin, float), np.asarray(self.axis, float)
        ts = [q[0] for q in self.profile]
        return o + a * (min(ts) + max(ts)) / 2.0

    def aabb(self):
        """World box that contains the solid (exact: each extreme ring of a body of revolution has a known axis-aligned extent)."""
        o, a = np.asarray(self.origin, float), np.asarray(self.axis, float)
        lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
        for t, rho in self.profile:
            c = o + a * t
            ext = rho * np.sqrt(np.maximum(0.0, 1.0 - a * a))        # per-axis half extent of a circle of radius rho normal to a
            lo, hi = np.minimum(lo, c - ext), np.maximum(hi, c + ext)
        return lo, hi


def _any_perp(a):
    k = int(np.argmin(np.abs(a)))
    e = np.zeros(3)
    e[k] = 1.0
    v = np.cross(a, e)
    return v / np.linalg.norm(v)


def disc(centre, axis, radius: float, half_band: float = 0.0) -> Revolve:
    """A flat disc (half_band 0) or a thin cylinder of height 2 x half_band centred on `centre`, axis `axis`."""
    ax = unit(axis)
    h = float(half_band)
    prof = ((-h, 0.0), (-h, float(radius)), (h, float(radius)), (h, 0.0)) if h > 0 else ((0.0, 0.0), (0.0, float(radius)))
    return Revolve(tuple(map(float, centre)), tuple(map(float, ax)), prof)


def cylinder(base, axis, radius: float, length: float) -> Revolve:
    """Solid cylinder from `base` along `axis` for `length`."""
    ax = unit(axis)
    return Revolve(tuple(map(float, base)), tuple(map(float, ax)), ((0.0, 0.0), (0.0, float(radius)), (float(length), float(radius)), (float(length), 0.0)))


def cone(base, axis, r0: float, r1: float, length: float) -> Revolve:
    """Frustum from radius r0 at `base` to radius r1 at `length` along `axis` (r0 = 0 gives a pointed cone)."""
    ax = unit(axis)
    prof = [(0.0, 0.0)]
    if r0 > 0:
        prof.append((0.0, float(r0)))
    prof.append((float(length), float(r1)))
    prof.append((float(length), 0.0))
    return Revolve(tuple(map(float, base)), tuple(map(float, ax)), tuple(prof))


def distance(a, b, tol: float = TOL, max_iter: int = MAX_ITER) -> tuple[float, np.ndarray, np.ndarray]:
    """(distance, closest point on a, closest point on b). 0.0 when the sets touch or overlap."""
    x = a.centre()
    y = b.project(x)
    prev = float("inf")
    for _ in range(max_iter):
        x = a.project(y)
        y = b.project(x)
        d = float(np.linalg.norm(x - y))
        if d < tol or abs(prev - d) < tol * 1e-3:
            break
        prev = d
    d = float(np.linalg.norm(x - y))
    return (0.0 if d < 1e-6 else d), x, y


def support_min(rev: Revolve, direction) -> float:
    """min over the solid of revolution of (direction . p): exact lowest extent of the solid along a direction."""
    n = unit(direction)
    o, a = np.asarray(rev.origin, float), np.asarray(rev.axis, float)
    na = float(n @ a)
    perp = float(np.linalg.norm(n - na * a))
    return min(float(n @ o) + t * na - rho * perp for t, rho in rev.profile)
