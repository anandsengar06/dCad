"""Generated wingtips and winglets (winglets.yaml, WGL-* rules, docs/WINGLETS.md).

A person picks a tip for a wing design (plain rounded cap, blended winglet, raked tip, one of the owner's winglet types, or their own
winglet STEP). The tip is a GENERATED FEATURE: it is built here from the wing's own tip section and merged onto the generated parts of a
NEW design version. The uploaded wing and the version the tip was picked on are never changed.

First principles:
  1. The tip continues the wing's airfoil: the wing's tip section (taken WGL-GEO-001 tip_section_offset_mm inside the tip face) becomes one
     smooth closed curve (lightly smoothed, sharp trailing edge kept sharp); every tip section is that curve scaled by the section's chord
     (geometrically similar, so thickness / chord stays the same), moved along the tip path and turned by the toe-out, drawn as one spline
     with the same parameters on every section. A wing whose tip is already shaped (chord at the tip much smaller than a little inboard)
     is refused with WINGLET_TIP_NOT_FLAT: DroneCAD never cuts or reshapes the drawn wing to make room for a tip.
  2. Smooth surface: one cubic B-spline loft (never ruled) through the sections, starting with lead-in sections inside the wing that follow
     the wing's own sweep, dihedral and taper (then cut at the root plane), so the tip leaves the wing tangent to it; every tip ends in a
     rounded end (quarter-ellipse thickness, superellipse planform, camber flattening) closing on one point. Paths: rounded cap - the
     rounded end alone; raked - straight on along the span, the sweep growing from zero and the chord tapering with it, then the rounded
     end; blended - the leading edge turns into the canted fin along a curvature-continuous curve (curvature 0 -> at most 1 / blend
     radius -> 0), straight up the fin, rounded end; sweep, taper and toe-out grow with zero slope from the wing. An optional lower fin
     (split winglet) bends down the same way.
  3. The loft must be one valid, closed solid (WINGLET_LOFT_FAILED otherwise, never a faceted fallback): every section outline is simple,
     the kernel's validity check passes and the loft volume matches the volume its sections give (a folded or crossed loft does not); the
     blend radius must be at least WGL-GEO-001 min_blend_radius_thickness_ratio x the tip thickness (WINGLET_PARAM_OUT_OF_RANGE). The bend
     of the surface where the tip meets the wing is measured and reported (wingtip.smoothness, WARN above max_surface_kink_deg).
  4. Per method (WGL-MFG-001): printed - fused into the outboard printed segment when that still fits the printer (merge_if_fits), else
     its own printed part on a locating key bonded to the segment; EPP - split on the shell parting line and moulded with the upper and
     lower shell; composite - a skin shell split on the chord line and laid up with the upper and lower skin.
  5. Checks with findings: thinnest full section vs the process minimum, smoothness at the wing, fits the printer / foam tool, the port
     tip is the exact mirror image with its toe-out also outward (handed part, WI-HAND-001), parameters inside WGL-RNG-001.
  6. An uploaded winglet STEP is used exactly as drawn (never scaled or reshaped): one valid solid whose root face lies on the wing tip
     face and matches the tip section within WGL-STP-001, else it fails loudly (WINGLET_STEP_*).
Deterministic: the same wing, rule set and choice give the same solids and numbers. Frame: X aft, Y span (root at min Y), Z up, mm.
RULE CHECKED ONLY: not an aerodynamic analysis, not a structural analysis and not an airworthiness certification.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cadquery as cq
import numpy as np
from shapely import affinity
from shapely.geometry import LineString, Polygon

from dronecad import progress
from . import geom
from .model import Feature, Finding, GenerationError, GenJoint, GenPart

NOT_ANALYSIS = "Rule-checked only: not an aerodynamic or structural analysis and not an airworthiness certification."
STEP_TYPE_ID = "step"
SHARP_TE_MM = 0.05               # a trailing edge thinner than this on the wing is made exactly sharp on the tip (geometry tolerance, not a rule)
LOFT_VOLUME_TOL = 0.30           # loft volume within 30 % of the station-area estimate, else the loft folded (geometry check, not a rule)
PARTING_MIN_SHARE = 0.2          # a split tip's parting line stays at least this share of the local thickness inside either surface
GEOMETRY_TAG = "g2"              # changes whenever the generated tip shape changes (names cached tip previews)
TIP_MESH_LINEAR_MM = 0.05        # display mesh of parts with a generated tip: absolute chord deviation (not a rule; the CAD solid is exact)
TIP_MESH_ANGULAR_RAD = 0.08      # ... and angle between neighbouring triangles
LEAD_IN_PCT_CHORD = 3.0          # lead-in sections this far apart inside the wing, cut off after lofting (construction aid, not a rule)
MAKES = ("print", "same_as_wing")  # how the tip itself is made on an EPP or composite wing (winglets.yaml WGL-MFG-002)
MIN_CORE_MM = 1.0                # composite tip: the hollow inside a skin half ends where it gets thinner than this (then solid laminate to the end)


# ------------------------------------------------------------------ rules and the chosen tip
def winglet_rules(rs, where: str = "Wingtip"):
    W = getattr(rs, "winglets", None)
    if W is None:
        raise GenerationError("WINGLET_RULES_MISSING", f"{where}: rule set {rs.ruleset_id} has no winglets.yaml, so no wingtip can be generated.",
                              "Add config/rules/winglets.yaml (a placeholder copy is shipped with DroneCAD) through the rule approval flow.")
    return W


@dataclass
class TipSpec:
    """The tip of one design: a winglet type from winglets.yaml, or an uploaded STEP (shape 'step')."""
    type_id: str
    label: str
    shape: str                               # rounded_cap | blended | raked | step
    rule_id: str
    rule_version: int
    params: dict = field(default_factory=dict)
    owner_type: bool = False
    step_file: Optional[Path] = None         # STEP winglets: the stored, wing-frame STEP file
    step_sha256: Optional[str] = None
    step_name: Optional[str] = None
    make: str = "same_as_wing"               # EPP / composite wings: 'print' (own printed part, WGL-MFG-002) or 'same_as_wing'

    def describe(self) -> dict:
        out = {"type_id": self.type_id, "label": self.label, "shape": self.shape, "rule_id": self.rule_id, "rule_version": self.rule_version,
               "params": dict(self.params), "owner_type": self.owner_type, "make": self.make}
        if self.shape == "step":
            out.update({"step_sha256": self.step_sha256, "step_name": self.step_name})
        return out


def resolve_spec(rs, wingtip: dict, step_dir: Optional[Path] = None) -> TipSpec:
    """The TipSpec of a design option {type_id, ...}. Unknown or no longer valid types fail loudly; a type is only ever taken from the
    loaded (validated) winglets.yaml, so an invalid owner type can never be used."""
    W = winglet_rules(rs)
    tid = str((wingtip or {}).get("type_id") or "")
    make = str((wingtip or {}).get("make") or "same_as_wing")    # versions made before WGL-MFG-002 were made like the wing: they rebuild the same
    if make not in MAKES:
        raise GenerationError("WINGLET_MAKE_UNKNOWN", f"Tip make '{make}' is not known (known: {', '.join(MAKES)}).",
                              "Pick '3D printed' or 'same as the wing' on the Wingtip tab.")
    if tid == STEP_TYPE_ID:
        S = W.step_upload
        sha = str(wingtip.get("step_sha256") or "")
        sid = str(wingtip.get("step_id") or "")
        f = (Path(step_dir) / f"{sid}.step") if (step_dir is not None and sid) else None
        if f is None or not f.exists():
            raise GenerationError("WINGLET_STEP_MISSING", f"The uploaded winglet STEP '{wingtip.get('step_name') or sid}' is not stored on this server.",
                                  "Upload the winglet STEP again on the design's Wingtip tab.")
        return TipSpec(STEP_TYPE_ID, f"Uploaded winglet ({wingtip.get('step_name') or 'STEP'})", "step", S.rule_id, S.version, {}, False, f, sha,
                       wingtip.get("step_name"), make)
    t = W.type(tid)
    if t is None:
        known = ", ".join(x.id for x in W.all_types())
        raise GenerationError("WINGLET_TYPE_UNKNOWN", f"Winglet type '{tid}' is not in winglets.yaml of rule set {rs.ruleset_id} (known: {known}).",
                              "Pick a tip from the list on the Wingtip tab; an owner type that failed validation is never offered.")
    return TipSpec(t.id, t.label, t.shape, t.rule_id, t.version, t.params(), t in W.owner_types, make=make)


# ------------------------------------------------------------------ the wing's tip section
@dataclass
class TipFrame:
    y0: float
    y1: float
    semispan: float
    section: Polygon                # tip section in (x, z)
    le: tuple                       # (x, z) leading edge (min x)
    te: tuple                       # (x, z) trailing edge (mean of the points within 0.5 mm of max x)
    chord: float
    thickness: float                # max thickness of the tip section (z extent at one x)
    local: Polygon                  # section in local (u, v) = (x - le_x, z - le_z)
    slope_x: float = 0.0            # the wing's leading edge moves this far aft per mm of span at the tip (sweep)
    slope_z: float = 0.0            # ... and this far up (dihedral)
    slope_scale: float = 0.0        # its chord grows by this fraction per mm of span (negative = tapers outward)


def max_thickness(poly: Polygon, n: int = 61) -> tuple[float, float]:
    """(max z-extent at one x, the x where it is) of a section polygon in (x, z) or (u, v)."""
    x0, _, x1, _ = poly.bounds
    best, bx = 0.0, x0
    for x in np.linspace(x0 + 1e-3 * (x1 - x0), x1 - 1e-3 * (x1 - x0), n):
        g = LineString([(x, -1e5), (x, 1e5)]).intersection(poly)
        if g.is_empty:
            continue
        h = g.bounds[3] - g.bounds[1]
        if h > best:
            best, bx = float(h), float(x)
    return best, bx


def _le_te(poly: Polygon) -> tuple[tuple, tuple]:
    pts = np.array(poly.exterior.coords)
    le = pts[pts[:, 0].argmin()]
    te = pts[pts[:, 0] >= pts[:, 0].max() - 0.5].mean(axis=0)
    return (float(le[0]), float(le[1])), (float(te[0]), float(te[1]))


def tip_frame(mesh, W) -> TipFrame:
    G = W.geometry
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    semi = y1 - y0
    sec = geom.slice_polygon(mesh, y1 - G.tip_section_offset_mm)
    inb = geom.slice_polygon(mesh, y1 - G.flat_tip_inboard_pct_semispan / 100.0 * semi)
    le, te = _le_te(sec)
    c, ci = te[0] - le[0], inb.bounds[2] - inb.bounds[0]
    if c <= 1.0 or ci <= 0 or c / ci < G.flat_tip_min_chord_ratio:
        raise GenerationError("WINGLET_TIP_NOT_FLAT", f"The wing's chord {G.tip_section_offset_mm:g} mm inside the tip is {c:.1f} mm, but {ci:.1f} mm "
                              f"{G.flat_tip_inboard_pct_semispan:g} % of the half-span further in (ratio {c / ci if ci else 0:.2f}, needs at least "
                              f"{G.flat_tip_min_chord_ratio:g}, {G.rule_id}): the wing already has a shaped tip, and DroneCAD never cuts or reshapes the drawn wing.",
                              "Upload the wing with a flat, cut-off tip (the tip shape is then generated), or keep the drawn tip and pick no generated tip.")
    local = affinity.translate(sec, -le[0], -le[1])
    t, _ = max_thickness(sec)
    # the wing's own spanwise slopes at the tip (from a section 10 mm further in), carried into the tip so it leaves the wing tangent
    dy = 10.0
    sin_ = geom.slice_polygon(mesh, y1 - G.tip_section_offset_mm - dy)
    le_i, te_i = _le_te(sin_)
    ci_ = te_i[0] - le_i[0]
    sx, sz = (le[0] - le_i[0]) / dy, (le[1] - le_i[1]) / dy
    ss = (c - ci_) / (dy * c) if ci_ > 0 else 0.0
    return TipFrame(y0, y1, semi, sec, le, te, c, t, local, float(np.clip(sx, -1, 1)), float(np.clip(sz, -1, 1)), float(np.clip(ss, -0.05, 0.05)))


# ------------------------------------------------------------------ the tip section as one smooth curve
@dataclass
class Contour:
    """The wing's tip section as one smooth closed curve in local (u, v) (u aft from the leading edge, v up), parameter phi in [0, 2 pi]:
    phi 0 = upper trailing edge, pi = leading edge, 2 pi = lower trailing edge, u = (1 - sin(phi / 2)) x chord: the points crowd round
    the leading edge (u is stationary there, so the curve runs smoothly round the nose) and are even towards the trailing edge (u is not
    stationary there, so each surface meets it as a straight wedge). Taken from the mesh slice and lightly smoothed (WGL-GEO-001
    section_smoothing_mm) so the slice's facets do not show as ripples. Every tip section is this curve mapped and sampled at the SAME
    phi values: the same point order and the same parameters on every section, so the loft has no twist or wrinkle."""
    u0: float                               # leading edge u (about 0)
    u1: float                               # trailing edge u
    phi: np.ndarray                         # dense parameter grid
    v: np.ndarray                           # v at each phi (smoothed)
    gap: float                              # trailing-edge thickness; 0 = sharp trailing edge (both sides end in one point)
    centre: Optional[np.ndarray] = None     # (u, v) line the rounded end closes about; None = the mid-thickness line

    def u_of(self, phi):
        return self.u0 + (self.u1 - self.u0) * (1.0 - np.sin(0.5 * np.asarray(phi, float)))

    def phi_upper(self, u):
        """phi of the upper-surface point at chord position u (the lower one is 2 pi - that)."""
        r = np.clip(1.0 - (np.asarray(u, float) - self.u0) / (self.u1 - self.u0), 0.0, 1.0)
        return 2.0 * np.arcsin(r)

    def v_of(self, phi):
        return np.interp(phi, self.phi, self.v)

    def points(self, phi) -> np.ndarray:
        phi = np.asarray(phi, float)
        return np.column_stack([self.u_of(phi), self.v_of(phi)])

    @staticmethod
    def side(phi) -> np.ndarray:
        return np.where(np.asarray(phi, float) <= math.pi, 1.0, -1.0)

    def mid(self, u):
        """v of the line the rounded end closes about (the mid-thickness line, or the parting line of split tips) at chord position u."""
        u = np.clip(np.asarray(u, float), self.u0, self.u1)
        if self.centre is not None:
            return np.interp(u, self.centre[:, 0], self.centre[:, 1])
        th = self.phi_upper(u)
        return 0.5 * (self.v_of(th) + self.v_of(2.0 * math.pi - th))


def section_contour(local: Polygon, smoothing_mm: float, n: int) -> Contour:
    """Smooth closed curve of a local section polygon (see Contour)."""
    from scipy.interpolate import UnivariateSpline
    x0, _, x1, _ = local.bounds
    C = Contour(float(x0), float(x1), np.zeros(0), np.zeros(0), 0.0)
    th = np.linspace(0.0, math.pi, n + 1)
    hi, lo = [], []
    for x in C.u_of(th):
        q = geom.z_range_at_x(local, float(min(max(x, x0 + 1e-4), x1 - 1e-3)))
        if q is None:
            raise GenerationError("WINGLET_SECTION_INVALID", f"The wing's tip section has no material {x - x0:.1f} mm behind the leading edge.",
                                  "Check that the wing ends in one flat, cut-off tip face.")
        hi.append(q[1]); lo.append(q[0])
    phi = np.concatenate([th, 2.0 * math.pi - th[::-1][1:]])           # upper TE -> LE -> lower TE
    v = np.concatenate([hi[:-1], [0.5 * (hi[-1] + lo[-1])], lo[::-1][1:]])
    dense = np.linspace(0.0, 2.0 * math.pi, 16 * n + 1)
    vd = UnivariateSpline(phi, v, k=5, s=len(phi) * smoothing_mm ** 2)(dense) if smoothing_mm > 0 else np.interp(dense, phi, v)
    # a trailing edge thinner than SHARP_TE_MM is made exactly sharp (both surfaces end in one point), else kept at its thickness
    t_up, t_lo = float(vd[0]), float(vd[-1])
    if t_up - t_lo < SHARP_TE_MM:
        t_up = t_lo = 0.5 * (t_up + t_lo)
    w = np.cos(0.5 * dense) ** 8                                        # acts only near the trailing edge
    vd = vd + np.where(dense <= math.pi, (t_up - vd[0]) * w, (t_lo - vd[-1]) * w)
    C.phi, C.v, C.gap = dense, np.asarray(vd, float), max(0.0, t_up - t_lo)
    return C


# ------------------------------------------------------------------ sections along the tip path
@dataclass
class Station:
    origin: np.ndarray              # 3D position of the leading edge
    U: np.ndarray                   # chordwise unit vector (always +X)
    V: np.ndarray                   # thickness unit vector (perpendicular to the path and to U)
    scale: float                    # chord / wingtip chord
    toe_deg: float = 0.0            # rotation in the (U, V) plane about the quarter chord
    squash: float = 1.0             # rounded end: thickness factor about the mid-thickness line (0 at the end point)
    shrink: float = 1.0             # rounded end: chord factor about the end-cap centre (0 at the end point)
    arc_mm: float = 0.0             # distance along the path from the tip face


@dataclass
class TipPath:
    stations: list                  # sections from the root to the last section of the rounded end
    apex: np.ndarray                # 3D end point of the rounded end (the loft closes on it)
    fin_end: int                    # index of the last full section (the rounded end starts after it)
    le_end: np.ndarray              # leading edge of the end station (for the extents)


def _map_points(pts: np.ndarray, st: Station, C: Contour, uc: float, side=None) -> np.ndarray:
    """Station coordinates (mm, in the station's (U, V) plane) of local contour points: squash / shrink of the rounded end, chord scale,
    the trailing edge kept as thick as on the wing, toe-out about the quarter chord."""
    u, v = pts[:, 0].astype(float), pts[:, 1].astype(float)
    if st.squash != 1.0 or st.shrink != 1.0:
        # rounded end: the thickness closes about the centre line and the chord about the cap centre, and the centre line itself
        # flattens with the chord, so the whole section closes on one point (no tall sliver left at the end)
        m, mc = C.mid(u), float(C.mid(uc))
        v = mc + st.shrink * (m - mc) + st.squash * (v - m)
        u = uc + st.shrink * (u - uc)
    u, v = u * st.scale, v * st.scale
    if C.gap > 0 and side is not None and st.scale != 1.0:
        d = 0.5 * C.gap * st.squash * (1.0 - st.scale)
        v = v + np.asarray(side, float) * d * np.clip(u / (C.u1 * st.scale), 0.0, 1.0) ** 2
    if st.toe_deg:
        a = math.radians(st.toe_deg)
        pu = 0.25 * C.u1 * st.scale
        du = u - pu
        u, v = pu + du * math.cos(a) - v * math.sin(a), du * math.sin(a) + v * math.cos(a)
    return np.column_stack([u, v])


def _to3d(pts2: np.ndarray, st: Station) -> list:
    return [cq.Vector(*map(float, st.origin + u * st.U + v * st.V)) for u, v in pts2]


def station_poly(C: Contour, st: Station, uc: float, n: int = 400) -> Polygon:
    """The station's section as a dense polygon in its plane (for the checks: simple outline, area, thickness)."""
    phi = np.linspace(0.0, 2.0 * math.pi, n + 1)[:-1]
    p = Polygon(_map_points(C.points(phi), st, C, uc, C.side(phi)))
    return p if p.is_valid else p.buffer(0)


def _q3(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3.0 - 2.0 * x)                          # smoothstep: 0 -> 1 with zero slope at both ends


def _q5(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * x * (x * (6.0 * x - 15.0) + 10.0)         # smootherstep: zero slope and zero curvature at both ends


def _fade(s: float, L: float) -> float:
    """w(s) = integral of (1 - smoothstep(s / L)): w = s inboard of the tip face, w'(0) = 1, w' = 0 from L on."""
    if s <= 0:
        return s
    x = min(s / L, 1.0)
    return L * (x - x ** 3 + 0.5 * x ** 4)


def _continue_wing(sts: list, F: TipFrame, fade: float) -> None:
    """Carry the wing's own spanwise slopes (leading-edge sweep, dihedral, chord taper) into the tip and fade them out, so the tip
    surface leaves the wing tangent to it: no crease at the joint."""
    for st in sts:
        w = _fade(st.arc_mm, fade)
        st.origin = st.origin + np.array([F.slope_x * w, 0.0, F.slope_z * w])
        st.scale = st.scale * (1.0 + F.slope_scale * w)


def _cap(base: Station, T: np.ndarray, length: float, dx_per_mm: float, n: int, p: float, dscale_per_mm: float = 0.0) -> list:
    """Sections of the rounded end after the base section, along T: the thickness closes on a quarter ellipse and the chord on a
    superellipse of exponent p about the end-cap centre (both meet the base section with zero slope), the last one of zero size. The
    leading edge keeps moving dx_per_mm aft and the chord keeps tapering dscale_per_mm (as just before the end), so the leading and
    trailing edge lines run on into the rounded end without a bend."""
    out = []
    for k in range(1, n + 1):
        psi = 0.5 * math.pi * k / n
        s = length * math.sin(psi)
        e = math.cos(psi) if k < n else 0.0
        ce = (1.0 - math.sin(psi) ** p) ** (1.0 / p) if k < n else 0.0
        out.append(Station(base.origin + s * T + np.array([dx_per_mm * s, 0.0, 0.0]), base.U, base.V, base.scale + dscale_per_mm * s, base.toe_deg,
                           e, ce, base.arc_mm + s))
    return out


def _lead_arcs(F: TipFrame) -> list:
    """Lead-in sections inside the wing (they follow the wing's own slopes): the loft passes through them and is then cut off at the root,
    so its surface at the tip face has the wing's direction, not a free end of the spline."""
    d = LEAD_IN_PCT_CHORD / 100.0 * F.chord
    return [-2.0 * d, -d]


def _finish(sts: list, C: Contour, F: TipFrame, G, fin_end: int) -> TipPath:
    _continue_wing(sts, F, G.wing_slope_fade_pct_chord / 100.0 * F.chord)
    end = sts[-1]
    uc = G.end_cap_centre_pct_chord / 100.0 * C.u1
    apex = np.array(_to3d(_map_points(np.array([[uc, float(C.mid(uc))]]), end, C, uc), end)[0].toTuple())
    return TipPath(sts[:-1], apex, fin_end, end.origin)


def _path_straight(C: Contour, F: TipFrame, G, y_start: float, length: float, sweep_deg: float, end_scale: float, cap_only: bool) -> TipPath:
    """Plain rounded cap (cap_only: the whole length is the rounded end) or raked tip (a straight part whose sweep and taper grow from
    zero at the wing, then a rounded end)."""
    X, Y, Z = np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0])
    out = [Station(np.array([F.le[0], F.y1 + s, F.le[1]]), X, Z, 1.0, arc_mm=s) for s in _lead_arcs(F)]
    if cap_only:
        base = Station(np.array([F.le[0], F.y1, F.le[1]]), X, Z, 1.0, arc_mm=0.0)
        out.append(base)
        fe = len(out) - 1
        return _finish(out + _cap(base, Y, length, 0.0, G.cap_stations_count, G.end_cap_planform_exponent_ratio), C, F, G, fe)
    # raked: the leading edge sweep grows from zero over sweep_blend_pct of the straight part (integral of smootherstep), and the chord
    # tapers in step with it (chord = wing chord - taper x leading-edge travel), so after the blend both edges are straight lines; the
    # rounded end carries both lines on. Where the edges converge fast, the rounded end is kept short enough that they do not cross.
    t = math.tan(math.radians(sweep_deg))
    cap_len = min(G.end_cap_length_pct_chord / 100.0 * end_scale * F.chord, 0.6 * length)

    def ramp(s, Ls):
        Sr = max(G.sweep_blend_pct / 100.0 * Ls, 1e-6)
        x = min(s / Sr, 1.0)
        return Sr * (x ** 6 - 3.0 * x ** 5 + 2.5 * x ** 4) + max(0.0, s - Sr)
    for _ in range(2):
        Ls = length - cap_len
        k_sc = (1.0 - end_scale) / ramp(Ls, Ls)                       # chord lost per mm of leading-edge travel (scale units)
        if k_sc > 0:
            cap_len = min(cap_len, 0.7 * end_scale / k_sc)
    Ls = length - cap_len
    k_sc = (1.0 - end_scale) / ramp(Ls, Ls)
    n = G.fin_stations_count + 2
    for k in range(n + 1):
        s = Ls * k / n
        D = ramp(s, Ls)
        out.append(Station(np.array([F.le[0] + t * D, F.y1 + s, F.le[1]]), X, Z, 1.0 - k_sc * D, arc_mm=s))
    fe = len(out) - 1
    return _finish(out + _cap(out[-1], Y, cap_len, t, G.cap_stations_count, G.end_cap_planform_exponent_ratio, -k_sc), C, F, G, fe)


def _path_bent(C: Contour, F: TipFrame, G, y_start: float, height: float, cant_deg: float, radius: float, sweep_deg: float, end_scale: float,
               toe_deg: float, spec: TipSpec, down: bool = False) -> TipPath:
    """Blended winglet: the leading edge turns from the span direction into the canted fin along a curve whose curvature grows from zero
    at the wing to at most 1 / blend radius and falls back to zero in the fin (curvature-continuous: no crease where the bend starts or
    ends), runs straight up the fin and ends in a rounded end. Sweep, taper and toe-out grow with zero slope from the wing. Lower fin
    (split winglet): the same, bending down."""
    sz = -1.0 if down else 1.0
    theta = math.radians(90.0 - cant_deg)
    Sb = 1.875 * theta * radius                     # a smootherstep turn of theta over Sb has max curvature 1.875 theta / Sb = 1 / radius
    m = 4000
    ss = np.linspace(0.0, Sb, m + 1)
    ph = theta * np.array([_q5(x) for x in ss / Sb])
    yy = np.concatenate([[0.0], np.cumsum(0.5 * (np.cos(ph[1:]) + np.cos(ph[:-1])) * (Sb / m))])
    zz = np.concatenate([[0.0], np.cumsum(0.5 * (np.sin(ph[1:]) + np.sin(ph[:-1])) * (Sb / m))])
    rise = float(zz[-1])
    cap_len = G.end_cap_length_pct_chord / 100.0 * end_scale * F.chord
    Ls = (height - rise) / math.sin(theta) - cap_len
    fade = G.wing_slope_fade_pct_chord / 100.0 * F.chord             # the wing's continued dihedral counts towards the fin height
    Ls -= sz * F.slope_z * _fade(Sb + Ls + cap_len, fade) / math.sin(theta)
    if Ls <= 0.05 * height:
        raise GenerationError("WINGLET_PARAM_OUT_OF_RANGE", f"{spec.rule_id} '{spec.label}': the blend (radius {radius:.1f} mm, rising {rise:.1f} mm) and "
                              f"the rounded end ({cap_len:.1f} mm) use up the {height:.1f} mm {'lower fin' if down else 'winglet'} height on this wing "
                              f"({G.rule_id}).", f"Use a taller winglet, a smaller blend_radius_height_pct or more cant in {spec.rule_id}; or pick another tip.")
    X = np.array([1.0, 0, 0])
    tsw = math.tan(math.radians(sweep_deg))
    total = Sb + Ls
    arcs = _lead_arcs(F) + [Sb * k / G.bend_stations_count for k in range(G.bend_stations_count + 1)] + \
        [Sb + Ls * k / G.fin_stations_count for k in range(1, G.fin_stations_count + 1)]
    out = []
    for s in arcs:
        if s <= 0:
            phi, y, z = 0.0, s, 0.0
        elif s <= Sb:
            phi, y, z = theta * _q5(s / Sb), float(np.interp(s, ss, yy)), float(np.interp(s, ss, zz))
        else:
            phi, y, z = theta, float(yy[-1]) + (s - Sb) * math.cos(theta), rise + (s - Sb) * math.sin(theta)
        V = np.cross(X, np.array([0.0, math.cos(phi), sz * math.sin(phi)]))
        toe = toe_deg * _q5(max(s, 0.0) / Sb)
        out.append(Station(np.array([F.le[0] + tsw * z, F.y1 + y, F.le[1] + sz * z]), X, V, 1.0 + (end_scale - 1.0) * _q5(max(s, 0.0) / total),
                           toe_deg=-toe if down else toe, arc_mm=s))
    fe = len(out) - 1
    T = np.array([0.0, math.cos(theta), sz * math.sin(theta)])
    return _finish(out + _cap(out[-1], T, cap_len, tsw * math.sin(theta), G.cap_stations_count, G.end_cap_planform_exponent_ratio), C, F, G, fe)


def tip_paths(C: Contour, F: TipFrame, spec: TipSpec, W, y_start: float) -> list:
    """One path per lofted piece (blended with a lower fin: two)."""
    G, p = W.geometry, spec.params
    if spec.shape == "rounded_cap":
        return [_path_straight(C, F, G, y_start, p["cap_length_pct_chord"] / 100.0 * F.chord, 0.0, 1.0, cap_only=True)]
    if spec.shape == "raked":
        return [_path_straight(C, F, G, y_start, p["span_extension_pct_semispan"] / 100.0 * F.semispan, p["sweep_deg"], p["tip_chord_pct"] / 100.0,
                               cap_only=False)]
    if spec.shape == "blended":
        H = p["height_pct_semispan"] / 100.0 * F.semispan
        R = p["blend_radius_height_pct"] / 100.0 * H
        _check_radius(F, spec, W, R, "blend radius", "blend_radius_height_pct")
        paths = [_path_bent(C, F, G, y_start, H, p["cant_deg"], R, p["sweep_deg"], p["tip_chord_pct"] / 100.0, p["toe_out_deg"], spec)]
        if "lower_fin_height_pct_semispan" in p:
            Hl = p["lower_fin_height_pct_semispan"] / 100.0 * F.semispan
            Rl = p["blend_radius_height_pct"] / 100.0 * Hl
            _check_radius(F, spec, W, Rl, "lower fin blend radius", "blend_radius_height_pct")
            paths.append(_path_bent(C, F, G, y_start, Hl, p["lower_fin_cant_deg"], Rl, p["sweep_deg"], p["tip_chord_pct"] / 100.0, p["toe_out_deg"],
                                    spec, down=True))
        return paths
    raise GenerationError("WINGLET_TYPE_UNKNOWN", f"Winglet shape '{spec.shape}' cannot be generated.", "Pick another tip.")


def _check_radius(F: TipFrame, spec: TipSpec, W, R: float, what: str, param: str) -> None:
    G = W.geometry
    need = G.min_blend_radius_thickness_ratio * F.thickness
    if R < need:
        raise GenerationError("WINGLET_PARAM_OUT_OF_RANGE", f"{spec.rule_id} '{spec.label}': the {what} on this wing is {R:.1f} mm, but the tip is "
                              f"{F.thickness:.1f} mm thick and the blend needs at least {G.min_blend_radius_thickness_ratio:g} x that = {need:.1f} mm "
                              f"({G.rule_id}); a tighter bend folds the inner skin over itself.",
                              f"Raise {param} or the winglet height in {spec.rule_id} (Winglet types page / rule values), or pick another tip.")


# ------------------------------------------------------------------ smooth section curves and the loft
def _spline(pts3: list, tangents=None) -> cq.Edge:
    """Interpolating B-spline through the points at fixed, evenly spaced parameters (the same on every section)."""
    return cq.Edge.makeSpline(pts3, tangents=tangents, parameters=list(np.linspace(0.0, 1.0, len(pts3))), scale=False)


def _tangent3(C: Contour, st: Station, uc: float, phi: float, h: float = 1e-4, one_sided: int = 0) -> cq.Vector:
    """Unit direction of the mapped section curve at phi (increasing phi), in 3D, so two curves that meet there join smoothly.
    one_sided +1 / -1: a secant over h forward / backward (at the trailing edge, where u is stationary in phi)."""
    lo_, hi_ = (phi - h, phi + h) if not one_sided else ((phi, phi + h) if one_sided > 0 else (phi - h, phi))
    a, b = (_map_points(C.points([x]), st, C, uc, C.side([x])) for x in (lo_, hi_))
    d = (b - a)[0]
    v = d[0] * st.U + d[1] * st.V
    return cq.Vector(*map(float, v / np.linalg.norm(v)))


def section_wire(C: Contour, st: Station, uc: float, n: int) -> cq.Wire:
    """The whole section as one smooth spline (sharp trailing edge) or a spline plus the straight trailing edge."""
    phi = np.linspace(0.0, 2.0 * math.pi, 2 * n + 1)
    p2 = _map_points(C.points(phi), st, C, uc, C.side(phi))
    if C.gap == 0.0:
        p2[-1] = p2[0]
    pts = _to3d(p2, st)
    e = _spline(pts)
    if C.gap == 0.0:
        return cq.Wire.assembleEdges([e])
    return cq.Wire.assembleEdges([e, cq.Edge.makeLine(pts[-1], pts[0])])


def _loft(wires: list, apex, what: str) -> cq.Solid:
    """Smooth B-spline loft through the section curves (not ruled), closing on the apex point when given. There is no fallback to a
    faceted loft: if the kernel cannot make the smooth one, generation fails loudly."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from OCP.gp import gp_Pnt
    try:
        b = BRepOffsetAPI_ThruSections(True, False, 1e-6)
        b.CheckCompatibility(False)              # the sections are built compatible: same edges, same start point, same parameters
        b.SetMaxDegree(3)                        # cubic across the sections: passes through them without the overshoot of a high-degree fit
        for w in wires:
            b.AddWire(w.wrapped)
        if apex is not None:
            b.AddVertex(BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, apex))).Vertex())
        b.Build()
        if not b.IsDone():
            raise RuntimeError("the loft did not finish")
        sol = cq.Shape.cast(b.Shape()).Solids()
    except Exception as e:  # noqa: BLE001
        raise GenerationError("WINGLET_LOFT_FAILED", f"The CAD kernel could not make the smooth loft of the {what} ({e}).",
                              "Pick another tip or change the winglet type's values (larger blend radius, less sweep).")
    if len(sol) != 1:
        raise GenerationError("WINGLET_LOFT_FAILED", f"The smooth loft of the {what} is not one solid ({len(sol)} pieces).",
                              "Pick another tip or change the winglet type's values.")
    return sol[0]


def _check_loft(s, stations: list, polys: list, apex, what: str, check_volume: bool = True) -> None:
    bad = [k for k, p in enumerate(polys) if not (isinstance(p, Polygon) and p.is_valid and p.exterior.is_simple)]
    if bad:
        raise GenerationError("WINGLET_LOFT_FAILED", f"The {what} outline crosses itself at section {bad[0] + 1} of {len(polys)}.",
                              "Pick another tip or change the winglet type's values.")
    if not s.isValid() or _avol(s) <= 0:
        raise GenerationError("WINGLET_LOFT_FAILED", f"The {what} loft is not one valid, closed, non-self-intersecting solid.",
                              "Use a larger blend radius, less sweep or a taller winglet; or pick another tip.")
    if not check_volume:
        return
    est = 0.0
    for k in range(1, len(stations)):
        nrm = np.cross(stations[k].U, stations[k].V) + np.cross(stations[k - 1].U, stations[k - 1].V)
        d = abs(float(np.dot(stations[k].origin - stations[k - 1].origin, nrm / np.linalg.norm(nrm))))   # spacing along the section normal
        est += 0.5 * (polys[k].area + polys[k - 1].area) * d
    nrm = np.cross(stations[-1].U, stations[-1].V)
    est += 0.5 * polys[-1].area * abs(float(np.dot(np.asarray(apex) - stations[-1].origin, nrm / np.linalg.norm(nrm))))
    v = _avol(s)
    if est > 0 and abs(v - est) > LOFT_VOLUME_TOL * est:
        raise GenerationError("WINGLET_LOFT_FAILED", f"The {what} loft volume {v:.0f} mm3 is far from the {est:.0f} mm3 its sections give: the loft folded.",
                              "Use a larger blend radius or fewer extreme values; or pick another tip.")


def parting_local(C: Contour, kind: str, n: int = 60) -> np.ndarray:
    """Parting line of the tip section in local (u, v) from the leading edge to the trailing edge: the LE-TE chord line, or the
    mid-thickness line (EPP mid_thickness). Kept inside the section (at least PARTING_MIN_SHARE of the local thickness from either
    surface): on a cambered section the straight chord line can run outside the lower surface near the trailing edge."""
    th = np.linspace(math.pi, 0.0, n + 1)                            # at the same chord positions as the section curve points
    u = C.u_of(th)
    hi, lo = C.v_of(th), C.v_of(2.0 * math.pi - th)
    mid = 0.5 * (hi + lo)
    if kind == "mid_thickness":
        v = mid
    else:
        le_v, te_v = float(C.v_of(math.pi)), float(0.5 * (C.v_of(0.0) + C.v_of(2.0 * math.pi)))
        v = le_v + (te_v - le_v) * (u - C.u0) / (C.u1 - C.u0)
    v = np.clip(v, lo + PARTING_MIN_SHARE * (hi - lo), hi - PARTING_MIN_SHARE * (hi - lo))
    v[0], v[-1] = C.v_of(math.pi), mid[-1]                           # starts on the leading edge point, ends on the trailing edge
    return np.column_stack([u, v])


@dataclass
class TipGeom:
    solid: cq.Shape                         # the whole tip (one solid)
    pieces: list                            # TipPath of each lofted piece
    polys: list                             # section polygons of each piece (in the section plane, mm)
    min_thickness_mm: float                 # thinnest full section before the rounded end (each piece)
    extents: dict                           # height_mm / span_mm / end_chord_mm ...
    upper: Optional[cq.Shape] = None
    lower: Optional[cq.Shape] = None
    contour: Optional[Contour] = None
    joint_kink_deg: Optional[float] = None  # largest surface bend where the tip meets the wing (smoothness check)


def _fuse_all(solids: list, what: str):
    out = solids[0]
    for s in solids[1:]:
        out = geom.checked_boolean("fuse", out, s, "WINGLET_LOFT_FAILED", f"joining the {what}", "Pick another tip or change the lower fin values.")
    sol = out.Solids()
    if len(sol) != 1:
        raise GenerationError("WINGLET_LOFT_FAILED", f"The {what} did not join into one solid ({len(sol)} pieces).", "Pick another tip or change the lower fin values.")
    return sol[0]


def _cut_root(s, y: float, what: str):
    """The loft cut off at the root plane y (the lead-in inside the wing removed): one valid solid, else it fails loudly."""
    box = geom.box_at(-1e5, 1e5, y, 1e5, -1e5, 1e5)
    out = geom.largest_solid(geom.checked_boolean("intersect", s, box, "WINGLET_LOFT_FAILED", f"cutting the {what} at the wing tip face",
                                                  "Pick another tip or change the winglet type's values."))
    if not out.isValid():
        raise GenerationError("WINGLET_LOFT_FAILED", f"The {what} cut at the wing tip face is not a valid solid.", "Pick another tip.")
    return out


def build_tip(mesh, spec: TipSpec, W, y_start: Optional[float] = None, halves: Optional[str] = None, skin_mm: Optional[float] = None) -> TipGeom:
    """The parametric tip for this wing: smooth B-spline lofts through the mapped tip section, closed by a rounded end. Its flat root face lies ON
    the wing's flat tip face (y_start, default the tip face): the tip surface runs on from the wing skin there, so a tip reaching into the
    wing would run almost exactly along the skin, which the kernel cannot join reliably; face to face it joins cleanly. halves: None | 'chord_plane' | 'mid_thickness' builds the upper / lower halves split on that
    parting line as well (smooth too). skin_mm: build the halves as skin shells of that thickness (composite)."""
    F = tip_frame(mesh, W)
    G = W.geometry
    n = max(24, G.ring_points_count // 2)
    C = section_contour(F.local, G.section_smoothing_mm, n)
    if halves:                                   # split tips: the rounded end closes about the parting line, so both halves end in the same point
        C.centre = parting_local(C, halves, n)
    y_start = F.y1 if y_start is None else y_start
    uc = G.end_cap_centre_pct_chord / 100.0 * C.u1
    paths = tip_paths(C, F, spec, W, y_start)
    solids, polys_all, thin = [], [], []
    for k, P in enumerate(paths):
        what = f"{spec.label.lower()} ({'lower fin' if k else 'tip'})"
        polys = [station_poly(C, st, uc) for st in P.stations]
        polys_all.append(polys)
        s = _loft([section_wire(C, st, uc, n) for st in P.stations], P.apex, what)
        _check_loft(s, P.stations, polys, P.apex, what)
        solids.append(_cut_root(s, y_start, what))
        thin.append(max_thickness(polys[P.fin_end])[0])
    solid = _fuse_all(solids, spec.label.lower()) if len(solids) > 1 else solids[0]
    tg = TipGeom(solid, paths, polys_all, round(min(thin), 3), _extents(F, spec, paths), contour=C)
    tg.joint_kink_deg = joint_kink_deg(tg, mesh, F, G)
    if halves:
        tg.upper, tg.lower = _split_halves(C, paths, halves, skin_mm, spec, uc, n, y_start)
    return tg


def _toe(pts: np.ndarray, st: Station, C: Contour) -> np.ndarray:
    if not st.toe_deg:
        return pts
    a = math.radians(st.toe_deg)
    pu = 0.25 * C.u1 * st.scale
    du = pts[:, 0] - pu
    return np.column_stack([pu + du * math.cos(a) - pts[:, 1] * math.sin(a), du * math.sin(a) + pts[:, 1] * math.cos(a)])


def _half_wires(C: Contour, st: Station, uc: float, line: np.ndarray, n: int) -> tuple:
    """Upper and lower half section wires, split at the leading edge point (phi = pi, where the parting line starts). Each half's outer
    curve is its half of the one smooth section (the same parameters on every section, and the section's own tangent at the leading
    edge, so the two outer surfaces join smoothly there); both halves are closed by the SAME parting curve (no overlap, no gap)."""
    up_phi, lo_phi = np.linspace(0.0, math.pi, n + 1), np.linspace(math.pi, 2.0 * math.pi, n + 1)
    up = _to3d(_map_points(C.points(up_phi), st, C, uc, C.side(up_phi)), st)
    lo = _to3d(_map_points(C.points(lo_phi), st, C, uc, C.side(lo_phi)), st)
    pr = _to3d(_map_points(line, st, C, uc), st)
    pr[0] = lo[0] = up[-1]
    if C.gap == 0.0:
        pr[-1] = lo[-1] = up[0]
    t_le = _tangent3(C, st, uc, math.pi)
    e_up = _spline(up, tangents=[_tangent3(C, st, uc, 0.0, 1e-4, +1), t_le])
    e_lo = _spline(lo, tangents=[t_le, _tangent3(C, st, uc, 2.0 * math.pi, 1e-4, -1)])
    e_pr = _spline(pr)
    if C.gap == 0.0:
        return cq.Wire.assembleEdges([e_up, e_pr]), cq.Wire.assembleEdges([e_lo, e_pr])
    return (cq.Wire.assembleEdges([e_up, e_pr, cq.Edge.makeLine(pr[-1], up[0])]),
            cq.Wire.assembleEdges([e_lo, cq.Edge.makeLine(lo[-1], pr[-1]), e_pr]))


def _inner_wire(C: Contour, st: Station, uc: float, line: np.ndarray, skin: float, upper: bool, n: int):
    """The inside of one composite skin half at this section, or None where that half is too thin for a core gap (solid laminate there):
    the section curve offset inward by the skin thickness, from where the half is at least skin + MIN_CORE_MM thick round to 1 mm past
    the parting line at the nose, closed along the parting line shifted 1 mm into the other half."""
    st0 = Station(st.origin, st.U, st.V, st.scale, 0.0, st.squash, st.shrink, st.arc_mm)
    ln = _map_points(line, st0, C, uc)
    phis = np.linspace(1e-3, 2.0 * math.pi - 1e-3, 1601)
    P = _map_points(C.points(phis), st0, C, uc, C.side(phis))
    d = np.gradient(P, axis=0)
    nrm = np.column_stack([d[:, 1], -d[:, 0]])
    nrm /= np.linalg.norm(nrm, axis=1)[:, None]
    Q = P - skin * nrm                                          # inward offset (the curve runs counter-clockwise)

    def lv(u):
        return np.interp(u, ln[:, 0], ln[:, 1])
    sgn = 1.0 if upper else -1.0
    side = phis <= math.pi if upper else phis > math.pi
    ok = np.nonzero(side & (sgn * (P[:, 1] - lv(P[:, 0])) >= skin + MIN_CORE_MM))[0]
    if not len(ok):
        return None
    g = sgn * (Q[:, 1] - (lv(Q[:, 0]) - sgn * 1.0))               # < 0: past the parting line shifted 1 mm into the other half
    idx = np.arange(len(phis))
    if upper:
        ia = ok[0]
        cand = np.nonzero((idx > ia) & (g < 0))[0]
        if not len(cand):
            return None
        seg = Q[ia:cand[0] + 1]
    else:
        ia = ok[-1]
        cand = np.nonzero((idx < ia) & (g < 0))[0]
        if not len(cand):
            return None
        seg = Q[cand[-1]:ia + 1][::-1]
    if len(seg) < 8:
        return None
    seg = seg[np.linspace(0, len(seg) - 1, n + 1).round().astype(int)]
    uu = np.linspace(float(seg[-1][0]), float(seg[0][0]), 25)
    pl = np.column_stack([uu, lv(uu) - sgn * 1.0])
    pl[0] = seg[-1]
    o3, p3 = _to3d(_toe(seg, st, C), st), _to3d(_toe(pl, st, C), st)
    w = cq.Wire.assembleEdges([_spline(o3), _spline(p3), cq.Edge.makeLine(p3[-1], o3[0])])
    try:
        ok_face = cq.Face.makeFromWires(w).isValid()
    except Exception:  # noqa: BLE001 - the kernel cannot even build the face: same case as an invalid one
        ok_face = False
    if not ok_face:                                     # the offset folds over itself this close to the end: solid laminate from here
        return None
    return w


def _split_halves(C: Contour, paths, halves: str, skin_mm, spec: TipSpec, uc: float, n: int, y_start: float):
    """Upper / lower halves of the tip, lofted smoothly from each section split on the parting line (no boolean split of the whole tip).
    With skin_mm each half is a skin of that thickness, open along the parting line and at the root like the wing skins, closed at the
    end of the tip."""
    line = C.centre if C.centre is not None else parting_local(C, halves, n)
    ups, lows = [], []
    for P in paths:
        uw, lw = zip(*[_half_wires(C, st, uc, line, n) for st in P.stations])
        uh = _cut_root(_loft(list(uw), P.apex, "upper half of the tip"), y_start, "upper half of the tip")
        lh = _cut_root(_loft(list(lw), P.apex, "lower half of the tip"), y_start, "lower half of the tip")
        for h, what in ((uh, "upper"), (lh, "lower")):
            if not h.isValid() or _avol(h) <= 0:
                raise GenerationError("WINGLET_LOFT_FAILED", f"The {what} half of the {spec.label.lower()} is not a valid solid.", "Pick another tip.")
        if skin_mm is not None:
            hs = [uh, lh]
            for half in (0, 1):
                inner, ist = [], []
                for st in P.stations:
                    w = _inner_wire(C, st, uc, line, skin_mm, half == 0, n)
                    if w is None:
                        break                                           # thinner than two skins from here on: solid laminate to the end
                    inner.append(w); ist.append(st)
                if len(ist) < 4 or ist[2].arc_mm < 0:                   # needs to reach past the root (the lead-in sections are inside the wing)
                    continue
                what = f"inside of the {'upper' if half == 0 else 'lower'} tip skin"
                # the hollow starts inside the wing (the skin is open at the root) and ends at the last section where the kernel cuts it
                # cleanly; from there on the tip is solid laminate (the very thin end sections touch the outer surface tangentially)
                done = None
                for m in range(len(inner), 3, -1):
                    il = _loft(inner[:m], None, what)
                    if not il.isValid():
                        continue
                    r = hs[half].cut(il)
                    if r.isValid() and len(r.Solids()) == 1:
                        done = r.Solids()[0]
                        break
                if done is None:
                    raise GenerationError("WINGLET_LOFT_FAILED", f"The CAD kernel could not hollow the {what} ({skin_mm:g} mm skin).",
                                          "Pick another tip or another skin thickness.")
                hs[half] = done
            uh, lh = hs
        ups.append(uh); lows.append(lh)
    up = _fuse_all(ups, "upper halves") if len(ups) > 1 else ups[0]
    lo = _fuse_all(lows, "lower halves") if len(lows) > 1 else lows[0]
    return up, lo


def _extents(F: TipFrame, spec: TipSpec, paths) -> dict:
    main = paths[0]
    end = main.stations[main.fin_end]
    out = {"wingtip_chord_mm": round(F.chord, 2), "wingtip_thickness_mm": round(F.thickness, 2), "semispan_mm": round(F.semispan, 2),
           "end_chord_mm": round(F.chord * end.scale, 2)}
    if spec.shape == "blended":
        out["height_mm"] = round(float(main.le_end[2] - F.le[1]), 2)
        out["outboard_mm"] = round(float(main.apex[1] - F.y1), 2)
        if len(paths) > 1:
            out["lower_fin_height_mm"] = round(float(F.le[1] - paths[1].le_end[2]), 2)
    else:
        out["span_extension_mm"] = round(float(main.apex[1] - F.y1), 2)
    return out


# ------------------------------------------------------------------ surface quality
def tessellate_tip(shape):
    """Display mesh of a part that carries a generated tip (3D view, GLB, tip previews): an absolute deflection fine enough that the
    smooth tip surface does not look faceted (display only; the CAD solid itself is exact)."""
    from .orientation import tessellate
    return tessellate(shape, TIP_MESH_LINEAR_MM, angular=TIP_MESH_ANGULAR_RAD, absolute=True)


def joint_kink_deg(tg: TipGeom, mesh, F: TipFrame, G, n: int = 48) -> float:
    """Largest angle (deg) between the tip surface and the wing surface where they meet, at n points round the tip face: the tip's
    surface normal there (from the lofted B-spline face) against the wing's surface normal (its section curve direction x its spanwise
    direction between the smoothed sections at the tip face and 10 mm inboard). The trailing-edge corner itself is left out (sharp by
    design). A G1 (tangent-continuous) joint gives about 0."""
    sec_in = geom.slice_polygon(mesh, F.y1 - G.tip_section_offset_mm - 10.0)
    loc_in = affinity.translate(sec_in, -F.le[0], -F.le[1])
    nn = max(24, G.ring_points_count // 2)
    Ci = section_contour(loc_in, G.section_smoothing_mm, nn)
    Co = tg.contour
    dy = 10.0
    worst = 0.0
    phis = np.linspace(0.15, 2.0 * math.pi - 0.15, n)
    faces = [f for f in tg.solid.Faces() if f.geomType() != "PLANE"]        # the lofted surface, not the flat root face
    for ph in phis:
        po, pi_ = Co.points([ph])[0], Ci.points([ph])[0]
        p = np.array([F.le[0] + po[0], F.y1, F.le[1] + po[1]])
        span = np.array([po[0] - pi_[0], dy, po[1] - pi_[1]])
        a, b = Co.points([ph - 1e-3])[0], Co.points([ph + 1e-3])[0]
        tan = np.array([b[0] - a[0], 0.0, b[1] - a[1]])
        nw = np.cross(tan, span)
        nw /= np.linalg.norm(nw)
        vx = cq.Vertex.makeVertex(*map(float, p))
        best = min(faces, key=lambda f: f.distance(vx))
        nt = np.array(best.normalAt(cq.Vector(*map(float, p))).toTuple())
        c = abs(float(np.dot(nw, nt)))
        worst = max(worst, math.degrees(math.acos(min(1.0, c))))
    return round(worst, 2)


def smoothness_check(tg_kink: Optional[float], W, spec: TipSpec, part_no: Optional[str]) -> Finding:
    G = W.geometry
    if tg_kink is None:
        return Finding("wingtip.smoothness", "PASS", f"Uploaded winglet used exactly as drawn: its surface is not reshaped or checked for smoothness here ({G.rule_id}).",
                       G.rule_id, G.version, part_no)
    ok = tg_kink <= G.max_surface_kink_deg + 1e-9
    return Finding("wingtip.smoothness", "PASS" if ok else "WARN",
                   f"The {spec.label.lower()} surface runs on from the wing with a bend of at most {tg_kink:.1f} deg where they meet (allowed "
                   f"{G.max_surface_kink_deg:g} deg, {G.rule_id}); the tip itself is one smooth lofted surface with a rounded end. {NOT_ANALYSIS}",
                   G.rule_id, G.version, part_no, None, "" if ok else "Sand the joint smooth, or report this wing: its tip section could not be matched closely.")


def _avol(shape) -> float:
    """Volume by adaptive Gauss integration (Shape.Volume() is off by up to ~10 % on B-spline faces; same method as the EPP checks)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    if not shape.Solids():
        return 0.0
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, p, 1e-6, True)
    return abs(p.Mass())


def merge(host, tool, what: str, code: str = "WINGLET_MERGE_FAILED", hint: str = "The tip root must touch the wing tip face; pick another tip."):
    """host fused with the tip piece, verified: one valid solid, box inside host U tool, volume between max(host, tool) and host + tool
    (adaptive volumes, 0.2 % slack). Anything else is a corrupted kernel result and fails loudly."""
    try:
        res = host.fuse(tool)
    except Exception as e:  # noqa: BLE001
        raise GenerationError(code, f"The CAD kernel failed on {what} ({e}).", hint)
    sol = res.Solids() if res is not None else []
    if len(sol) != 1 or not sol[0].isValid():
        raise GenerationError(code, f"{what}: the result is not one valid solid ({len(sol)} pieces).", hint)
    r = sol[0]
    if not geom.bbox_inside(geom.exact_bbox(r), geom.bbox_union(geom.exact_bbox(host), geom.exact_bbox(tool)), geom.BBOX_TOL_MM):
        raise GenerationError(code, f"{what}: the result grew beyond the two pieces: the CAD kernel returned a corrupted solid.", hint)
    v0, vt, vr = _avol(host), _avol(tool), _avol(r)
    tol = 0.002 * (v0 + vt) + 1.0
    if not (max(v0, vt) - tol <= vr <= v0 + vt + tol):
        raise GenerationError(code, f"{what}: the result's volume {vr:.0f} mm3 is outside {max(v0, vt):.0f}..{v0 + vt:.0f} mm3: the CAD kernel "
                              "returned a corrupted solid.", hint)
    return r


# ------------------------------------------------------------------ uploaded STEP winglets
OUTLINE_STEP_MM = 0.25                       # outline sampling step: fine enough that a smooth curved root edge is not cut short at the nose


def _face_outline(face, n_per_edge: int = 40) -> Optional[Polygon]:
    """Outer wire of a planar face projected on (x, z), sampled at least every OUTLINE_STEP_MM along the wire (a coarse sampling of one
    long smooth edge would cut across the leading edge and look like a mismatch that is not there)."""
    w = face.outerWire()                                          # sampled along the whole wire (edge order and direction as the wire runs:
    m = max(3, n_per_edge * len(w.Edges()), int(math.ceil(w.Length() / OUTLINE_STEP_MM)))   # a STEP round trip can store edges reversed)
    pts = []
    for t in np.linspace(0.0, 1.0, m, endpoint=False):
        p = w.positionAt(float(t))
        pts.append((p.x, p.z))
    if len(pts) < 3:
        return None
    p = Polygon(pts)
    return p if p.is_valid else p.buffer(0)


def check_step_tip(solid, mesh, W) -> tuple[cq.Shape, dict]:
    """Checks on an uploaded winglet (already in the wing frame): one valid solid, a root face on the wing tip face that matches the tip
    section within WGL-STP-001, outboard of the wing, a sensible size. Never scales or reshapes it. Returns (solid, report)."""
    S = W.step_upload
    F = tip_frame(mesh, W)
    sols = solid.Solids() if solid is not None else []
    if len(sols) != 1:
        raise GenerationError("WINGLET_STEP_INVALID", f"The winglet STEP holds {len(sols)} solids; it must be exactly one closed solid.",
                              "Export the winglet alone, as one solid body, from your CAD.")
    s = sols[0]
    if not s.isValid() or s.Volume() <= 0:
        raise GenerationError("WINGLET_STEP_INVALID", "The winglet STEP solid is not valid (open, self-intersecting or zero volume).",
                              "Repair it in your CAD (closed solid, no gaps) and export it again.")
    bb = geom.exact_bbox(s)
    ext = max(bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2])
    ratio = ext / F.chord
    if not (S.min_extent_tip_chord_ratio <= ratio <= S.max_extent_tip_chord_ratio):
        raise GenerationError("WINGLET_STEP_SIZE", f"The winglet is {ext:.1f} mm at its largest, {ratio:.2f} x the {F.chord:.1f} mm wingtip chord; "
                              f"{S.min_extent_tip_chord_ratio:g}..{S.max_extent_tip_chord_ratio:g} x is accepted ({S.rule_id}). DroneCAD never scales a winglet.",
                              "Check the export units (mm) and that the file holds the winglet only; then upload again.")
    if bb[1] < F.y1 - S.root_plane_tolerance_mm:
        raise GenerationError("WINGLET_STEP_OVERLAPS_WING", f"The winglet reaches {F.y1 - bb[1]:.1f} mm inside the wing tip face (y {F.y1:.1f} mm); "
                              f"at most {S.root_plane_tolerance_mm:g} mm is accepted ({S.rule_id}).",
                              "Draw the winglet from the wing tip face outward, in the same coordinates as the wing, and export it again.")
    cos_tol = math.cos(math.radians(S.root_angle_tolerance_deg))
    best = None
    for f in s.Faces():
        if f.geomType() != "PLANE":
            continue
        nrm = f.normalAt()
        c = f.Center()
        if abs(nrm.y) < cos_tol or abs(c.y - F.y1) > S.root_plane_tolerance_mm:
            continue
        if best is None or f.Area() > best.Area():
            best = f
    if best is None:
        raise GenerationError("WINGLET_STEP_ROOT_NOT_FOUND", f"The winglet has no flat root face on the wing tip face (y {F.y1:.1f} mm within "
                              f"{S.root_plane_tolerance_mm:g} mm, facing along the span within {S.root_angle_tolerance_deg:g} deg, {S.rule_id}).",
                              "Draw the winglet in the same coordinates as the wing, starting with a flat root face on the wing tip face, and export it again.")
    out = _face_outline(best)
    sec = F.section
    if out is None or out.is_empty:
        raise GenerationError("WINGLET_STEP_ROOT_NOT_FOUND", "The winglet root face outline could not be read.", "Export the winglet again as a clean solid.")
    haus = float(out.exterior.hausdorff_distance(sec.exterior))
    darea = abs(out.area - sec.area) / sec.area * 100.0
    rep = {"rule_id": S.rule_id, "rule_version": S.version, "root_y_mm": round(float(best.Center().y), 3), "outline_deviation_mm": round(haus, 3),
           "area_deviation_pct": round(darea, 3), "extent_mm": round(ext, 2), "extent_tip_chord_ratio": round(ratio, 3),
           "volume_mm3": round(s.Volume(), 1)}
    if haus > S.root_outline_tolerance_mm or darea > S.root_area_tolerance_pct:
        raise GenerationError("WINGLET_STEP_ROOT_MISMATCH", f"The winglet root face does not match the wingtip section: outline up to {haus:.2f} mm away "
                              f"(max {S.root_outline_tolerance_mm:g} mm), area {darea:.1f} % different (max {S.root_area_tolerance_pct:g} %), {S.rule_id}. "
                              "DroneCAD never scales or reshapes an uploaded winglet to make it fit.",
                              "Start the winglet in your CAD from the wing's own tip section (same airfoil, same place) and export it again.")
    return s, rep


def step_tip(spec: TipSpec, mesh, W) -> tuple[cq.Shape, dict]:
    try:
        shp = cq.importers.importStep(str(spec.step_file)).val()
    except Exception as e:  # noqa: BLE001
        raise GenerationError("WINGLET_STEP_INVALID", f"The winglet STEP could not be read ({e}).", "Export it again as STEP AP214 / AP242.")
    return check_step_tip(shp, mesh, W)


def split_step(solid, F: TipFrame, what: str):
    """Upper / lower halves of an uploaded winglet on the plane through the tip chord line, along the span (a flat parting surface: a
    winglet whose fin leans across it is moulded with the upper half; checked by the moulding analysis like every EPP part)."""
    le, te = np.array([F.le[0], F.le[1]]), np.array([F.te[0], F.te[1]])
    e = (te - le) / np.linalg.norm(te - le)
    n = np.array([-e[1], e[0]])
    if n[1] < 0:
        n = -n
    big = 1e4
    bb = geom.exact_bbox(solid)
    c = np.array([(F.le[0] + F.te[0]) / 2, (F.le[1] + F.te[1]) / 2])
    pts = [c - big * e, c + big * e, c + big * e + big * n, c - big * e + big * n]
    w = cq.Wire.makePolygon([cq.Vector(float(x), float(bb[1] - 5), float(z)) for x, z in pts], close=True)
    tool = cq.Solid.extrudeLinear(cq.Face.makeFromWires(w), cq.Vector(0, float(bb[4] - bb[1] + 10), 0))
    up = solid.intersect(tool)
    lo = solid.cut(tool)
    if not up.Solids() or not lo.Solids():
        return (geom.largest_solid(up) if up.Solids() else None), (geom.largest_solid(lo) if lo.Solids() else None)
    return geom.largest_solid(up), geom.largest_solid(lo)


# ------------------------------------------------------------------ checks shared by every method
def mirror_check(tip, spec: TipSpec, rule_hand_id: Optional[str]) -> Finding:
    """The port tip is the mirror image of the starboard tip about the centre plane: valid, same volume, mirrored box; a toed-out fin
    keeps its leading edge outward on both sides."""
    m = tip.mirror("XZ")
    b, bm = geom.exact_bbox(tip), geom.exact_bbox(m)
    ok = m.isValid() and abs(m.Volume() - tip.Volume()) <= 1e-6 * tip.Volume() + 1e-3 and all(
        abs(x - y) < 1e-3 for x, y in zip((b[0], -b[4], b[2], b[3], -b[1], b[5]), bm))
    msg = (f"Port (left) tip is the exact mirror image of the starboard tip ({m.Volume() / 1000:.2f} cm3 both sides)" if ok
           else "The mirrored port tip does not match the starboard tip (volume or extent differ)")
    toe = spec.params.get("toe_out_deg")
    if toe:
        msg += f"; toe-out {toe:g} deg turns the leading edge outward on both sides"
    return Finding("wingtip.mirror", "PASS" if ok else "FAIL", msg + f" (handed parts, {rule_hand_id or 'WI-HAND-001'}).", rule_hand_id or spec.rule_id,
                   None, None, None, "" if ok else "Report this: the generated tip cannot be mirrored cleanly.")


def thickness_check(tg_min: Optional[float], method: str, W, spec: TipSpec, part_no: Optional[str]) -> Finding:
    M = W.manufacturing
    need = M.min_tip_thickness_mm(method)
    if tg_min is None:
        return Finding("wingtip.thickness", "WARN", f"The thinnest point of the uploaded winglet is not measured; it must be at least {need:g} mm thick for "
                       f"{method.replace('_', ' ')} ({M.rule_id}).", M.rule_id, M.version, part_no, None, "Check the winglet end thickness in your CAD.")
    ok = tg_min >= need - 1e-9
    return Finding("wingtip.thickness", "PASS" if ok else "FAIL", f"Thinnest section of the {spec.label.lower()} before its rounded end is {tg_min:.2f} mm; {method.replace('_', ' ')} needs at "
                   f"least {need:g} mm ({M.rule_id}).", M.rule_id, M.version, part_no, None,
                   "" if ok else f"Pick a tip with a larger end chord (tip_chord_pct), or a thicker airfoil; or another build method.")


def params_check(spec: TipSpec, W) -> Finding:
    if spec.shape == "step":
        return Finding("wingtip.parameters", "PASS", "Uploaded winglet used exactly as drawn (not scaled or reshaped).", spec.rule_id, spec.rule_version)
    R = W.ranges
    txt = ", ".join(f"{k} {v:g}" for k, v in sorted(spec.params.items()))
    return Finding("wingtip.parameters", "PASS", f"{spec.label} ({spec.rule_id} v{spec.rule_version}): {txt}; every value inside {R.rule_id}.",
                   spec.rule_id, spec.rule_version)


def _tip_feature(spec: TipSpec, tg_ext: dict, attach: str) -> Feature:
    return Feature("wingtip", spec.rule_id, spec.rule_version, {"type_id": spec.type_id, "label": spec.label, "shape": spec.shape, "attach": attach,
                                                                 **{k: v for k, v in spec.params.items()}, **tg_ext})


def _summary(spec: TipSpec, attach: str, parts: list, tg_ext: dict, W, extra: dict | None = None) -> dict:
    return {**spec.describe(), "attach": attach, "parts": parts, "extents": tg_ext, "recommended": spec.type_id == W.selection.recommended_type,
            "disclaimer": NOT_ANALYSIS, **(extra or {})}


def _check_target(rs, W, method: str, part_class: str) -> None:
    sel = W.selection
    if method not in sel.methods:
        raise GenerationError("WINGLET_METHOD_NOT_SUPPORTED", f"A generated wingtip is made for the {', '.join(sel.methods)} methods ({sel.rule_id}); "
                              f"this design is '{method}'.", "Use the print, EPP moulded or composite method for a wing with a generated tip.")
    if part_class not in sel.part_classes:
        raise GenerationError("WINGLET_PART_CLASS_NOT_SUPPORTED", f"A generated wingtip is added to {', '.join(sel.part_classes)} uploads ({sel.rule_id}); "
                              f"this upload is a {part_class.replace('_', ' ')}.", "Pick no tip for this part.")


# ------------------------------------------------------------------ printed wings
def integrate_print(parts: list, mesh, rs, R, info: dict, spec: TipSpec, base_no: str, part_class: str = "wing") -> tuple[list, dict, dict]:
    """Tip on a printed wing: fused into the outboard segment (merge_if_fits, when it still fits the printer) or its own printed part on a
    locating key bonded to that segment. Returns (findings, summary, extra {tip, wing_with_tip})."""
    from .print_wing import fits_printer
    W = winglet_rules(rs)
    _check_target(rs, W, "print", part_class)
    M, G = W.manufacturing, W.geometry
    F = tip_frame(mesh, W)
    segs = sorted([p for p in parts if p.kind == "print_segment"], key=lambda p: geom.exact_bbox(p.shape)[4])
    if not segs:
        raise GenerationError("WINGLET_NO_SEGMENT", "The printed wing has no segment to attach the tip to.", "Report this.")
    seg = segs[-1]
    findings = [params_check(spec, W)]
    ph = progress.Phases({"shape": 6, "fit": 10})                  # measured on the demo wing (seconds): tip surface, then fitting it on
    ph.next("shape", "Shaping the wingtip")
    if spec.shape == "step":
        tip, srep = step_tip(spec, mesh, W)
        tg_min, ext = None, {"wingtip_chord_mm": round(F.chord, 2), "step_check": srep}
        merged_tip = None
        findings.append(Finding("wingtip.step_root", "PASS", f"Uploaded winglet root face matches the wingtip section: outline within {srep['outline_deviation_mm']:.2f} mm, "
                                f"area within {srep['area_deviation_pct']:.1f} % ({srep['rule_id']}).", srep["rule_id"], srep["rule_version"]))
    else:
        merged_tip = build_tip(mesh, spec, W)
        tg_min, ext = merged_tip.min_thickness_mm, merged_tip.extents
        tip = None
    ph.next("fit", "Fitting the wingtip to the wing")
    bore = _spar_bore(info, R, F)                                   # the spar tube runs up to the tip face: nothing of the tip may reach into it
    if merged_tip is not None and bore is not None:
        merged_tip.solid = geom.largest_solid(geom.checked_boolean("cut", merged_tip.solid, bore, "WINGLET_MERGE_FAILED", "clearing the spar bore at the tip",
                                                                   "Report this."))
    margin = R.proc.plate_margin_mm
    attach = "own_part"
    reason = ""
    if spec.shape != "step" and M.print_attach == "merge_if_fits":
        fused = merge(seg.shape, merged_tip.solid, f"merging the tip into {seg.part_no}",
                      hint="Set print_attach to own_part in winglets.yaml, or pick another tip.")
        bb = geom.exact_bbox(fused)
        if fits_printer(bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2], R.printer, margin):
            seg.shape = fused
            seg.infill_zones = list(seg.infill_zones) + [merged_tip.solid]
            seg.features.append(_tip_feature(spec, ext, "merged"))
            seg.name = f"{seg.name} with {spec.label.lower()}"
            attach = "merged"
            reason = f"fused into the outboard segment {seg.part_no}: it still fits the {R.printer.id} ({M.rule_id} print_attach merge_if_fits)"
        else:
            reason = (f"its own printed part: the outboard segment with the tip ({bb[3] - bb[0]:.0f} x {bb[4] - bb[1]:.0f} x {bb[5] - bb[2]:.0f} mm) would not fit "
                      f"the {R.printer.id} ({M.rule_id} print_attach merge_if_fits)")
    elif spec.shape == "step":
        reason = f"its own printed part: an uploaded winglet is used exactly as drawn, so it is printed on its own and bonded on a locating key ({M.rule_id})"
    else:
        reason = f"its own printed part ({M.rule_id} print_attach own_part)"
    tip_part_no = None
    if attach == "own_part":
        if tip is None:
            tip = build_tip(mesh, spec, W).solid                        # starts on the tip face: no overlap with the segment
            if bore is not None and tip.intersect(bore).Solids():
                tip = geom.largest_solid(geom.checked_boolean("cut", tip, bore, "WINGLET_KEY_FAILED", "clearing the spar end in the tip", "Report this."))
        key, pocket, probe, kp = _locating_key(F, M, spec)
        if bore is not None:
            key = geom.largest_solid(geom.checked_boolean("cut", key, bore, "WINGLET_KEY_FAILED", "clearing the spar bore at the locating key", "Report this."))
        inside = tip.intersect(probe)
        if not inside.Solids() or abs(_avol(inside) - probe.Volume()) > 0.01 * probe.Volume():
            raise GenerationError("WINGLET_KEY_DOES_NOT_FIT", f"The {M.key_width_mm:g} x {kp['length_mm']:.1f} x {M.key_depth_mm:g} mm locating key pocket "
                                  f"({M.rule_id}) does not lie inside the {spec.label.lower()} with {M.key_min_wall_mm:g} mm of wall.",
                                  f"Reduce key_depth_mm / key_width_mm in {M.rule_id}, or set print_attach to merge_if_fits.")
        tip = geom.largest_solid(geom.checked_boolean("cut", tip, pocket, "WINGLET_KEY_FAILED", "cutting the key pocket into the tip", "Report this."))
        seg.shape = merge(seg.shape, key, f"adding the locating key to {seg.part_no}", "WINGLET_KEY_FAILED", "Report this.")
        seg.features.append(Feature("wingtip_key", M.rule_id, M.version, {"for": "wingtip", **kp}, [round(kp["x_mm"], 2), round(F.y1, 2), round(kp["z_mm"], 2)]))
        tip_part_no = f"{base_no}-TIP"
        tp = GenPart(tip_part_no, f"Printed wingtip ({spec.label})", "wingtip", tip, R.material.id, "print",
                     features=[_tip_feature(spec, ext, "own_part"),
                               Feature("wingtip_key_pocket", M.rule_id, M.version, {"clearance_mm": M.key_fit_clearance_mm, **kp})],
                     material_rule_id=R.material.rule_id, infill_zones=[tip])
        tp.joints.append(GenJoint("wingtip_key_bond", seg.part_no, tip_part_no, M.rule_id, M.version, method="bond",
                                  params={"wingtip": {"label": spec.label, "type_rule_id": spec.rule_id, "key_length_mm": kp["length_mm"],
                                                      "key_width_mm": M.key_width_mm, "key_depth_mm": M.key_depth_mm, "rule_id": M.rule_id}}))
        parts.append(tp)
    whole = tip if tip is not None else merged_tip.solid
    findings += [thickness_check(tg_min, "print", W, spec, tip_part_no or seg.part_no),
                 smoothness_check(merged_tip.joint_kink_deg if merged_tip is not None else None, W, spec, tip_part_no or seg.part_no),
                 mirror_check(whole, spec, _hand_rule(rs))]
    s = _summary(spec, attach, [tip_part_no or seg.part_no], ext, W, {"reason": reason, "outboard_segment": seg.part_no})
    ph.done()
    return findings, s, {"tip": whole}


def print_fit_finding(parts: list, summary: dict, R) -> Finding:
    """After orientation: does the printed part that carries the tip fit the printer bed (the same check as print.build_volume)?"""
    pno = summary["parts"][0]
    p = next(q for q in parts if q.part_no == pno)
    o = p.orientation or {}
    ok = bool(o.get("fits"))
    sz = o.get("size_mm") or []
    dims = " x ".join(f"{v:.0f}" for v in sz) if sz else "?"
    return Finding("wingtip.fit", "PASS" if ok else "FAIL", f"{pno} with the tip prints {dims} mm on the {R.printer.id} build volume "
                   f"{' x '.join(f'{v:g}' for v in R.printer.build_volume_mm)} mm: {'fits' if ok else 'does not fit'} ({R.printer.rule_id}).",
                   R.printer.rule_id, R.printer.version, pno, None, "" if ok else "Use a larger printer, or set print_attach to own_part in winglets.yaml.")


def _spar_bore(info: dict, R, F: TipFrame):
    """The spar tube's hole near the tip face (spar axis, tube radius + hole clearance), from 10 mm inside the wing to just past the spar end."""
    ax = info.get("axis")
    if not ax or getattr(R, "spar", None) is None:
        return None
    p0, p1 = np.array(ax[0], float), np.array(ax[1], float)
    d = (p1 - p0) / np.linalg.norm(p1 - p0)
    if abs(d[1]) < 1e-6:
        return None
    if d[1] < 0:
        d = -d
    a = p1 + d * ((F.y1 - 10.0 - p1[1]) / d[1])
    y_end = max(F.y1, float(max(p0[1], p1[1]))) + 0.5              # to just past the spar end (it may stand a little proud of the tip face)
    L = (y_end - (F.y1 - 10.0)) / d[1]
    r = R.spar.outer_diameter_mm / 2 + R.proc.hole_clearance_mm
    return cq.Solid.makeCylinder(r, L, cq.Vector(*map(float, a)), cq.Vector(*map(float, d)))


def _hand_rule(rs) -> Optional[str]:
    w = getattr(rs, "workinst", None)
    h = getattr(w, "handedness", None) if w is not None else None
    return h.rule_id if h is not None else None


def _locating_key(F: TipFrame, M, spec: TipSpec):
    """Key on the segment's tip face (into the tip) at the thickest part of the section, and the pocket it fits in the tip."""
    L = M.key_length_pct_chord / 100.0 * F.chord
    w, d, c, wall = M.key_width_mm, M.key_depth_mm, M.key_fit_clearance_mm, M.key_min_wall_mm
    best = None
    for f in np.linspace(0.15, 0.65, 51):
        xc = F.le[0] + float(f) * F.chord
        hs = [geom.z_range_at_x(F.section, float(x)) for x in np.linspace(xc - L / 2, xc + L / 2, 9)]
        if any(h is None for h in hs):
            continue
        lo, hi = max(h[0] for h in hs), min(h[1] for h in hs)
        room = hi - lo
        if best is None or room > best[0]:
            best = (room, xc, (lo + hi) / 2)
    need = w + 2 * c + 2 * wall
    if best is None or best[0] < need:
        raise GenerationError("WINGLET_KEY_DOES_NOT_FIT", f"The tip section has at most {best[0] if best else 0:.1f} mm of thickness over a {L:.1f} mm long key; "
                              f"the {w:g} mm key with {c:g} mm clearance and {wall:g} mm wall needs {need:.1f} mm ({M.rule_id}).",
                              f"Reduce key_width_mm / key_length_pct_chord in {M.rule_id}, or set print_attach to merge_if_fits.")
    _, xc, zc = best
    key = geom.box_at(xc - L / 2, xc + L / 2, F.y1 - 0.5, F.y1 + d, zc - w / 2, zc + w / 2)
    pocket = geom.box_at(xc - L / 2 - c, xc + L / 2 + c, F.y1 - 0.2, F.y1 + d + c, zc - w / 2 - c, zc + w / 2 + c)
    # the pocket with its wall all round, from the tip face outward: this must lie wholly inside the tip
    probe = geom.box_at(xc - L / 2 - c - wall, xc + L / 2 + c + wall, F.y1, F.y1 + d + c + wall, zc - w / 2 - c - wall, zc + w / 2 + c + wall)
    return key, pocket, probe, {"length_mm": round(L, 2), "width_mm": w, "depth_mm": d, "x_mm": round(xc, 3), "z_mm": round(zc, 3)}


# ------------------------------------------------------------------ a printed tip on an EPP or composite wing (WGL-MFG-002)
PRINT_CHECKS_FOR_TIP = ("print.material_on_printer", "print.nozzle", "print.layer_height", "print.build_volume", "print.supports",
                        "print.layer_direction", "print.plates")
PLUG_INTO_TIP_MM = 0.5            # the plug starts this far inside the tip so the two fuse into one solid (construction aid, not a rule)


def tip_print_rules(rs, T):
    """The print rules of a printed tip on an EPP / composite wing: WGL-MFG-002's printer (null: the default printer) and material."""
    from .print_wing import PrintOptions, pick_rules
    return pick_rules(rs, PrintOptions(T.printer_id, T.material_id), need_spar=False)


def _plug_section(mesh, y: float, inset_mm: float, what: str) -> Polygon:
    try:
        return geom.inset(geom.slice_polygon(mesh, y), inset_mm, what, y)
    except GenerationError as e:
        raise GenerationError("WINGLET_PLUG_TOO_THIN", f"The wing is too thin at the tip for the printed tip's plug: {e.message}",
                              "Lower the plug inset or gap in WGL-MFG-002, or make the tip the same way as the wing.") from e


def integrate_printed_tip(parts: list, mesh, rs, info: dict, spec: TipSpec, base_no: str, method: str, part_class: str = "wing",
                          supports_accepted=()) -> tuple[list, dict, dict]:
    """The tip as its OWN PRINTED PART on an EPP moulded or composite wing (WGL-MFG-002 make 'print'). Its root carries a plug: the wing's
    own section a little inside the wing surface (EPP: epp_plug_inset_mm of foam left round it; composite: the skin plus the glue gap),
    reaching plug_depth_mm into the wing. EPP: the socket (plug + plug_fit_clearance_mm) is cut into the upper and lower shells. Composite:
    the plug sits inside the skins on a glue gap and closes the panel end in place of the tip closeout rib(s), which are left out; the plug
    keeps clear of the spar tube, spar caps and web (cut round them). The tip then runs through the print rules exactly like a printed
    wing segment: orientation, supports (accepted per part), layer direction, build volume, print material and mass, thinnest section.
    A tip that cannot be printed (too big for the printer) fails loudly with WINGLET_TIP_TOO_BIG_TO_PRINT."""
    from dronecad.validate.print_checks import run_print_checks
    from .design import print_part_mass
    from .orientation import choose_orientation, layout_plates, tessellate
    W = winglet_rules(rs)
    _check_target(rs, W, method, part_class)
    T, M = W.tip_make, W.manufacturing
    Rp = tip_print_rules(rs, T)
    F = tip_frame(mesh, W)
    findings = [params_check(spec, W)]
    if spec.shape == "step":
        tip, srep = step_tip(spec, mesh, W)
        tg_min, ext, kink = None, {"wingtip_chord_mm": round(F.chord, 2), "step_check": srep}, None
        findings.append(Finding("wingtip.step_root", "PASS", f"Uploaded winglet root face matches the wingtip section: outline within {srep['outline_deviation_mm']:.2f} mm, "
                                f"area within {srep['area_deviation_pct']:.1f} % ({srep['rule_id']}).", srep["rule_id"], srep["rule_version"]))
    else:
        tg = build_tip(mesh, spec, W)
        tip, tg_min, ext, kink = tg.solid, tg.min_thickness_mm, tg.extents, tg.joint_kink_deg
    # --- the plug: the wing section inset, from plug_depth_mm inside the wing to just inside the tip
    if method == "epp_moulded":
        hosts = [p for p in parts if p.part_no.endswith(("-SHU", "-SHL"))]
        inset_mm, what = T.epp_plug_inset_mm, "EPP wall round the plug"
    else:
        hosts = [p for p in parts if p.part_no.endswith(("-SKU", "-SKL"))]
        skin_t = info["rules"].skin.skin_thickness_mm
        inset_mm, what = skin_t + T.composite_plug_gap_mm, "skin and glue gap round the plug"
    if len(hosts) != 2:
        raise GenerationError("WINGLET_NO_HOST", f"The {method.replace('_', ' ')} wing has no upper and lower {'shell' if method == 'epp_moulded' else 'skin'} "
                              "to bond the printed tip to.", "Report this.")
    ya = F.y1 - T.plug_depth_mm
    pa = _plug_section(mesh, ya, inset_mm, what)
    pb = _plug_section(mesh, F.y1 - W.geometry.tip_section_offset_mm, inset_mm, what)
    t_plug, _ = max_thickness(pb)
    if t_plug < T.min_plug_thickness_mm - 1e-9:
        raise GenerationError("WINGLET_PLUG_TOO_THIN", f"The printed tip's plug is at most {t_plug:.1f} mm thick at the wing tip ({inset_mm:g} mm in from the "
                              f"wing surface); it must be at least {T.min_plug_thickness_mm:g} mm ({T.rule_id}).",
                              f"Lower the plug inset / gap in {T.rule_id}, or make the tip the same way as the wing.")
    plug = geom.loft_polygons([(ya, pa), (F.y1 + PLUG_INTO_TIP_MM, pb)])
    removed, kept_clear = [], []
    if method == "composite":                                       # the plug closes the panel end: the tip closeout rib is not made
        for p in list(parts):
            if p.kind != "rib" or geom.exact_bbox(p.shape)[1] < ya - 1e-6:
                continue
            c = p.shape.intersect(plug)
            if c.Solids() and c.Volume() > 1e-3:
                parts.remove(p)
                removed.append(p.part_no)
        if removed:
            info["layup"] = [e for e in info.get("layup", []) if e["part_no"] not in removed]
    whole = geom.largest_solid(geom.checked_boolean("fuse", tip, plug, "WINGLET_PLUG_FAILED", "joining the plug to the printed tip",
                                                    f"Lower plug_depth_mm in {T.rule_id}, or make the tip the same way as the wing."))
    for p in parts:                                                 # the printed tip keeps clear of every other part it meets (spar, caps, web ...)
        if p in hosts or geom.exact_bbox(p.shape)[4] < ya - 1e-6:
            continue
        c = whole.intersect(p.shape)
        if not c.Solids() or c.Volume() < 1e-3:
            continue
        whole = geom.largest_solid(geom.checked_boolean("cut", whole, p.shape, "WINGLET_PLUG_FAILED", f"keeping the printed tip clear of {p.part_no}",
                                                        f"Lower plug_depth_mm in {T.rule_id}, or make the tip the same way as the wing."))
        kept_clear.append(p.part_no)
    if not whole.isValid():
        raise GenerationError("WINGLET_PLUG_FAILED", "The printed tip with its plug is not one valid solid.",
                              f"Lower plug_depth_mm in {T.rule_id}, or make the tip the same way as the wing.")
    if method == "epp_moulded":                                     # the socket in the shells: the plug with its fit clearance
        sa = _plug_section(mesh, ya - T.plug_fit_clearance_mm, inset_mm - T.plug_fit_clearance_mm, what)
        sb = _plug_section(mesh, F.y1 - W.geometry.tip_section_offset_mm, inset_mm - T.plug_fit_clearance_mm, what)
        socket = geom.loft_polygons([(ya - T.plug_fit_clearance_mm, sa), (F.y1 + 1.0, sb)])
        for h in hosts:
            h.shape = geom.largest_solid(geom.checked_boolean("cut", h.shape, socket, "WINGLET_PLUG_FAILED", f"cutting the tip socket into {h.part_no}",
                                                              f"Lower plug_depth_mm in {T.rule_id}, or make the tip the same way as the wing."))
            h.features.append(Feature("wingtip_socket", T.rule_id, T.version, {"depth_mm": T.plug_depth_mm, "clearance_mm": T.plug_fit_clearance_mm,
                                                                               "inset_mm": inset_mm}, [round(F.le[0], 2), round(F.y1, 2), round(F.le[1], 2)]))
    # --- the printed part, run through the print rules
    tip_no = f"{base_no}-TIP"
    plug_p = {"depth_mm": T.plug_depth_mm, "inset_mm": round(inset_mm, 3), "thickness_mm": round(t_plug, 2),
              "fit": "socket" if method == "epp_moulded" else "inside_skins"}
    tp = GenPart(tip_no, f"Printed wingtip ({spec.label})", "wingtip", whole, Rp.material.id, "print",
                 features=[_tip_feature(spec, ext, "printed_plug_bond"), Feature("wingtip_plug", T.rule_id, T.version, plug_p)],
                 material_rule_id=Rp.material.rule_id, infill_zones=[whole])
    infill = Rp.proc.default_infill_pct
    tp.mass_kg, tp.mass_note = print_part_mass(whole, Rp.material, Rp.proc, infill, tp.infill_zones)
    pm = tessellate(whole)
    geom.check_mesh_matches(whole, pm, tip_no)
    tp.orientation = choose_orientation(pm, Rp.printer, Rp.proc, structural=True, span_axis=(0, 1, 0))
    if not tp.orientation["fits"]:
        sz = " x ".join(f"{v:.0f}" for v in tp.orientation["size_mm"])
        raise GenerationError("WINGLET_TIP_TOO_BIG_TO_PRINT", f"The printed {spec.label.lower()} ({sz} mm with its plug) does not fit the {Rp.printer.id} build volume "
                              f"{' x '.join(f'{v:g}' for v in Rp.printer.build_volume_mm)} mm ({Rp.printer.rule_id}, {T.rule_id}).",
                              f"Make the tip the same way as the wing, pick a smaller tip, or set a larger printer in {T.rule_id}.")
    plates = layout_plates([(tip_no, tp.orientation["size_mm"][0], tp.orientation["size_mm"][1])], Rp.printer, Rp.proc)
    pf = run_print_checks([tp], rs, Rp, info, plates, infill, "wing", (), None, supports_accepted)
    findings += [f for f in pf if f.check in PRINT_CHECKS_FOR_TIP]
    glue = "the socket in the upper and lower EPP shells" if method == "epp_moulded" else "inside the upper and lower skins (glue gap)"
    for h in hosts:
        tp.joints.append(GenJoint("wingtip_plug_bond", h.part_no, tip_no, T.rule_id, T.version, method="bond",
                                  params={"wingtip": {"label": spec.label, "type_rule_id": spec.rule_id, "rule_id": T.rule_id, "plug": True,
                                                      "plug_depth_mm": T.plug_depth_mm, "fit": plug_p["fit"], "into": glue,
                                                      "gap_mm": T.plug_fit_clearance_mm if method == "epp_moulded" else T.composite_plug_gap_mm}}))
    parts.append(tp)
    findings.append(Finding("wingtip.joint", "PASS", f"{tip_no} bonds on a {T.plug_depth_mm:g} mm plug into {glue}; plug at most {t_plug:.1f} mm thick "
                            f"(at least {T.min_plug_thickness_mm:g} mm){'; kept clear of ' + ', '.join(kept_clear) if kept_clear else ''}"
                            f"{'; the plug closes the panel end in place of the tip closeout rib ' + ', '.join(removed) if removed else ''} ({T.rule_id}).",
                            T.rule_id, T.version, tip_no))
    fit = print_fit_finding([tp], {"parts": [tip_no]}, Rp)
    findings += [thickness_check(tg_min, "print", W, spec, tip_no), smoothness_check(kink, W, spec, tip_no), mirror_check(whole, spec, _hand_rule(rs)), fit]
    reason = (f"its own printed part ({Rp.material.id} on the {Rp.printer.id}), bonded on a plug into {glue} ({T.rule_id} make print; "
              f"{M.rule_id} thinnest printed tip)")
    info["wingtip_dfm_process"] = T.dfm_process
    s = _summary(spec, "printed_plug_bond", [tip_no], ext, W, {"reason": reason, "make": "print", "make_rule_id": T.rule_id, "make_rule_version": T.version,
                                                                "printer_id": Rp.printer.id, "material_id": Rp.material.id, "mass_g": round(tp.mass_kg * 1000.0, 1),
                                                                "closeout_ribs_left_out": removed})
    return findings, s, {"tip": whole}


# ------------------------------------------------------------------ EPP moulded wings
def integrate_epp(parts: list, mesh, rs, R, info: dict, spec: TipSpec, part_class: str = "wing") -> tuple[list, dict, dict]:
    """Tip moulded in one piece with the outer wing: its upper / lower halves (split on the shell parting line) fused into the upper and
    lower EPP shells. The moulding analysis that runs afterwards checks the merged shells (wall, draft, tool size)."""
    W = winglet_rules(rs)
    _check_target(rs, W, "epp_moulded", part_class)
    G = W.geometry
    F = tip_frame(mesh, W)
    shu = next(p for p in parts if p.part_no.endswith("-SHU"))
    shl = next(p for p in parts if p.part_no.endswith("-SHL"))
    kind = R.shell.lifting_surface_parting
    findings = [params_check(spec, W)]
    if spec.shape == "step":
        tip, srep = step_tip(spec, mesh, W)
        up, lo = split_step(tip, F, spec.label)
        tg_min, ext, kink = None, {"wingtip_chord_mm": round(F.chord, 2), "step_check": srep}, None
        findings.append(Finding("wingtip.step_root", "PASS", f"Uploaded winglet root face matches the wingtip section: outline within {srep['outline_deviation_mm']:.2f} mm, "
                                f"area within {srep['area_deviation_pct']:.1f} % ({srep['rule_id']}).", srep["rule_id"], srep["rule_version"]))
        whole = tip
    else:
        tg = build_tip(mesh, spec, W, halves=kind)
        up, lo, tg_min, ext, whole, kink = tg.upper, tg.lower, tg.min_thickness_mm, tg.extents, tg.solid, tg.joint_kink_deg
    for shell, half, what in ((shu, up, "upper"), (shl, lo, "lower")):
        if half is None:
            continue
        shell.shape = merge(shell.shape, half, f"moulding the tip into the {what} EPP shell {shell.part_no}")
        shell.features.append(_tip_feature(spec, ext, f"moulded_with_{what}_shell"))
    findings += [thickness_check(tg_min, "epp_moulded", W, spec, shu.part_no), smoothness_check(kink, W, spec, shu.part_no),
                 mirror_check(whole, spec, _hand_rule(rs)), _epp_fit(rs, [shu, shl])]
    s = _summary(spec, "moulded_with_shells", [shu.part_no, shl.part_no], ext, W,
                 {"reason": f"moulded in one piece with the outer wing: upper half with {shu.part_no}, lower half with {shl.part_no} ({kind.replace('_', ' ')} parting, {R.shell.rule_id})"})
    return findings, s, {"tip": whole}


def _epp_fit(rs, shells) -> Finding:
    mo = getattr(rs, "moulding", None)
    foam = getattr(mo, "foam", None) if mo is not None else None
    tool = getattr(foam, "max_tool_size_mm", None) if foam is not None else None
    if not tool:
        return Finding("wingtip.fit", "WARN", "No foam tool size rule (moulding.yaml MLD-FOAM-001 max_tool_size_mm), so the moulded shells with the tip are not "
                       "checked against a tool.", winglet_rules(rs).manufacturing.rule_id, winglet_rules(rs).manufacturing.version, shells[0].part_no, None,
                       "Add the foam tool size to moulding.yaml.")
    lim = sorted(float(v) for v in tool)
    worst = []
    for p in shells:
        b = geom.exact_bbox(p.shape)
        plan = sorted((b[3] - b[0], b[4] - b[1]))
        if any(a > l + 1e-9 for a, l in zip(plan, lim)):
            worst.append(f"{p.part_no} {plan[1]:.0f} x {plan[0]:.0f} mm")
    ok = not worst
    return Finding("wingtip.fit", "PASS" if ok else "FAIL", ("EPP shells with the tip fit the foam tool " if ok else "EPP shell(s) with the tip are larger than the foam tool: "
                   + "; ".join(worst) + ". Tool ") + f"{lim[1]:g} x {lim[0]:g} mm ({foam.rule_id}).", foam.rule_id, foam.version, None, None,
                   "" if ok else "Pick a smaller tip or a larger steam-chest tool.")


# ------------------------------------------------------------------ composite wings
def integrate_composite(parts: list, mesh, rs, R, info: dict, spec: TipSpec, part_class: str = "wing") -> tuple[list, dict, dict]:
    """Tip laid up with the outer panel: a skin shell of the wing skin thickness, split on the chord line (the mould split), its upper half
    fused into the upper skin and its lower half into the lower skin (one layup and mould with the panel). The tip end is closed."""
    W = winglet_rules(rs)
    _check_target(rs, W, "composite", part_class)
    G = W.geometry
    F = tip_frame(mesh, W)
    sku = next(p for p in parts if p.part_no.endswith("-SKU"))
    skl = next(p for p in parts if p.part_no.endswith("-SKL"))
    skin_t = R.skin.skin_thickness_mm
    findings = [params_check(spec, W)]
    if spec.shape == "step":
        tip, srep = step_tip(spec, mesh, W)
        root = max((f for f in tip.Faces() if f.geomType() == "PLANE" and abs(f.Center().y - F.y1) <= W.step_upload.root_plane_tolerance_mm),
                   key=lambda f: f.Area())
        try:
            shell = tip.hollow([root], -skin_t)
        except Exception as e:  # noqa: BLE001
            raise GenerationError("WINGLET_SHELL_FAILED", f"The uploaded winglet could not be made into a {skin_t:g} mm skin shell ({e}).",
                                  "Simplify the winglet (no very thin edges) and upload it again.")
        if not shell.isValid() or not shell.Solids():
            raise GenerationError("WINGLET_SHELL_FAILED", f"The uploaded winglet could not be made into a valid {skin_t:g} mm skin shell.",
                                  "Simplify the winglet (no very thin edges) and upload it again.")
        up, lo = split_step(geom.largest_solid(shell), F, spec.label)
        tg_min, ext, whole, kink = None, {"wingtip_chord_mm": round(F.chord, 2), "step_check": srep}, tip, None
        findings.append(Finding("wingtip.step_root", "PASS", f"Uploaded winglet root face matches the wingtip section: outline within {srep['outline_deviation_mm']:.2f} mm, "
                                f"area within {srep['area_deviation_pct']:.1f} % ({srep['rule_id']}).", srep["rule_id"], srep["rule_version"]))
    else:
        tg = build_tip(mesh, spec, W, halves="chord_plane", skin_mm=skin_t)
        up, lo, tg_min, ext, whole, kink = tg.upper, tg.lower, tg.min_thickness_mm, tg.extents, tg.solid, tg.joint_kink_deg
    for skin, half, what in ((sku, up, "upper"), (skl, lo, "lower")):
        if half is None:
            continue
        skin.shape = merge(skin.shape, half, f"laying the tip up with the {what} skin {skin.part_no}")
        skin.features.append(_tip_feature(spec, ext, f"laid_up_with_{what}_skin"))
    for e in info.get("layup", []):                                  # the skins grew: ply area follows the new laminate
        if e["part_no"] in (sku.part_no, skl.part_no):
            p = sku if e["part_no"] == sku.part_no else skl
            e["area_mm2_per_ply"] = round(p.shape.Volume() / e["target_thickness_mm"], 1)
    fit = Finding("wingtip.fit", "WARN", "No composite mould size rule in this rule set, so the outer panel mould with the tip is not checked against a "
                  "mould or oven size (WGL-MFG-001 sets no composite mould limit).", W.manufacturing.rule_id, W.manufacturing.version, sku.part_no, None,
                  "Check the mould and oven size by hand.")
    findings += [thickness_check(tg_min, "composite", W, spec, sku.part_no), smoothness_check(kink, W, spec, sku.part_no),
                 mirror_check(whole, spec, _hand_rule(rs)), fit]
    s = _summary(spec, "laid_up_with_skins", [sku.part_no, skl.part_no], ext, W,
                 {"reason": f"laid up with the outer panel: upper half in {sku.part_no}, lower half in {skl.part_no} (chord-line mould split, {R.skin.rule_id} skin {skin_t:g} mm)"})
    return findings, s, {"tip": whole}


def wing_with_tip(solid, tip, mesh, rs) -> Optional[cq.Shape]:
    """The wing CAD with the tip merged (for the package): the confirmed wing solid fused with the tip. None when the kernel cannot."""
    try:
        r = solid.fuse(tip)
        return geom.largest_solid(r) if r.Solids() else None
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ storage and package files
def step_dir(state_dir) -> Path:
    """Where uploaded winglet STEP files live (already moved into the wing frame, content-addressed by their id)."""
    return Path(state_dir) / "winglet_steps"


def write_package_files(pkg: Path, tip, wing_solid) -> None:
    """package/wingtip/tip.step (the tip alone, starboard) and package/wingtip/wing_with_tip.step (the drawn wing with the tip merged,
    for checking the whole outline in other CAD), then the manifest hashes of both."""
    import hashlib
    import json
    d = Path(pkg) / "wingtip"
    d.mkdir(parents=True, exist_ok=True)
    cq.exporters.export(cq.Workplane(obj=tip), str(d / "tip.step"), exportType="STEP")
    whole = wing_with_tip(wing_solid, tip, None, None)
    if whole is not None:
        cq.exporters.export(cq.Workplane(obj=whole), str(d / "wing_with_tip.step"), exportType="STEP")
    mf = Path(pkg) / "manifest.json"
    if mf.exists():
        m = json.loads(mf.read_text(encoding="utf-8"))
        for f in sorted(d.iterdir()):
            m.setdefault("files", {})[f.relative_to(pkg).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
        mf.write_text(json.dumps(m, indent=1, sort_keys=True), encoding="utf-8")
