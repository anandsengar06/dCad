"""Airfoil generation (NACA 4-digit) and lofted lifting surfaces built with CadQuery.

Aircraft frame used everywhere in this project: X aft (nose -> tail), Y starboard, Z up, mm.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cadquery as cq


def naca4(code: str, n: int = 40) -> list[tuple[float, float]]:
    """Closed airfoil outline, unit chord, TE -> upper surface -> LE -> lower surface -> TE.
    Blunt trailing edge (standard open-TE coefficients). Cosine-spaced points."""
    m, p, t = int(code[0]) / 100, int(code[1]) / 10, int(code[2:]) / 100
    xs = [(1 - math.cos(math.pi * i / n)) / 2 for i in range(n + 1)]      # 0..1, dense at LE and TE

    def yt(x):
        return 5 * t * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1015 * x**4)

    def yc(x):
        if m == 0:
            return 0.0, 0.0
        if x < p:
            return m / p**2 * (2 * p * x - x**2), 2 * m / p**2 * (p - x)
        return m / (1 - p) ** 2 * ((1 - 2 * p) + 2 * p * x - x**2), 2 * m / (1 - p) ** 2 * (p - x)

    up, lo = [], []
    for x in xs:
        c, dy = yc(x)
        th = math.atan(dy)
        up.append((x - yt(x) * math.sin(th), c + yt(x) * math.cos(th)))
        lo.append((x + yt(x) * math.sin(th), c - yt(x) * math.cos(th)))
    return up[::-1] + lo[1:]          # TE-upper ... LE ... lower-TE


@dataclass(frozen=True)
class Station:
    y_mm: float            # span position
    chord_mm: float
    le_x_mm: float         # leading-edge position (sweep)
    z_mm: float            # vertical offset (dihedral)
    twist_deg: float       # nose-up positive, about quarter chord
    airfoil: str


def _section_wire(st: Station) -> cq.Wire:
    pts = naca4(st.airfoil)
    c = st.chord_mm
    th = math.radians(st.twist_deg)
    pivot = 0.25
    vecs = []
    for x, z in pts:
        dx, dz = (x - pivot) * c, z * c
        xr = dx * math.cos(th) + dz * math.sin(th)        # nose-up twist: rotate about Y axis
        zr = -dx * math.sin(th) + dz * math.cos(th)
        vecs.append(cq.Vector(st.le_x_mm + pivot * c + xr, st.y_mm, st.z_mm + zr))
    le_idx = min(range(len(pts)), key=lambda i: pts[i][0])
    upper = cq.Edge.makeSpline(vecs[: le_idx + 1])
    lower = cq.Edge.makeSpline(vecs[le_idx:])
    te = cq.Edge.makeLine(vecs[-1], vecs[0])
    return cq.Wire.assembleEdges([upper, lower, te])


def loft_surface(stations: list[Station]) -> cq.Solid:
    return cq.Solid.makeLoft([_section_wire(s) for s in stations], False)


def wing_panel(semispan_mm: float, root_chord_mm: float, tip_chord_mm: float, le_sweep_deg: float,
               dihedral_deg: float, tip_twist_deg: float, root_airfoil: str, tip_airfoil: str) -> cq.Solid:
    """One half-wing panel starting at y=0 (the centreline / fuselage side)."""
    root = Station(0.0, root_chord_mm, 0.0, 0.0, 0.0, root_airfoil)
    tip = Station(semispan_mm, tip_chord_mm,
                  semispan_mm * math.tan(math.radians(le_sweep_deg)),
                  semispan_mm * math.tan(math.radians(dihedral_deg)), tip_twist_deg, tip_airfoil)
    return loft_surface([root, tip])


def fuselage_section(length_mm: float, w0: float, h0: float, w1: float, h1: float, x0: float = 0.0) -> cq.Solid:
    """Elliptical-section fuselage barrel lofted along +X (aft)."""
    wp = (cq.Workplane("YZ", origin=(x0, 0, 0)).ellipse(w0 / 2, h0 / 2)
          .workplane(offset=length_mm).ellipse(w1 / 2, h1 / 2).loft(combine=True))
    return wp.val()
