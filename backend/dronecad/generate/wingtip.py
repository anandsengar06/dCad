"""Generated wingtips and winglets (winglets.yaml, WGL-* rules, docs/WINGLETS.md).

A person picks a tip for a wing design (plain rounded cap, blended winglet, raked tip, one of the owner's winglet types, or their own
winglet STEP). The tip is a GENERATED FEATURE: it is built here from the wing's own tip section and merged onto the generated parts of a
NEW design version. The uploaded wing and the version the tip was picked on are never changed.

First principles:
  1. The tip continues the wing's airfoil: every tip station is the wing's tip section (taken WGL-GEO-001 tip_section_offset_mm inside
     the tip face), scaled by the station's chord (geometrically similar, so thickness / chord stays the same), moved along the tip path
     and turned by the toe-out. A wing whose tip is already shaped (chord at the tip much smaller than a little inboard) is refused with
     WINGLET_TIP_NOT_FLAT: DroneCAD never cuts or reshapes the drawn wing to make room for a tip.
  2. Paths: rounded cap - straight on along the span, thickness and chord closing on a quarter ellipse; raked - straight on along the span
     with the leading edge swept back and the chord tapering; blended - the leading edge runs round a blend radius from the span direction
     into the canted fin direction, then straight up the fin; the fin is swept (leading edge moves aft with height), tapered and toed out
     (the toe grows from 0 at the wing to its full value in the fin, so the wing joint is not twisted). An optional lower fin (split
     winglet) bends down the same way.
  3. The loft must be one valid, non-self-intersecting solid (WINGLET_LOFT_FAILED otherwise): every station outline is a simple polygon,
     the kernel's validity check passes and the loft volume matches the volume its stations give (a folded or crossed loft does not);
     the blend radius must be at least WGL-GEO-001 min_blend_radius_thickness_ratio x the tip thickness, else the inner side of the bend
     folds over itself (WINGLET_PARAM_OUT_OF_RANGE).
  4. Per method (WGL-MFG-001): printed - fused into the outboard printed segment when that still fits the printer (merge_if_fits), else
     its own printed part on a locating key bonded to the segment; EPP - split on the shell parting line and moulded with the upper and
     lower shell; composite - a skin shell split on the chord line and laid up with the upper and lower skin.
  5. Checks with findings: thinnest tip vs the process minimum, fits the printer / foam tool, the port tip is the exact mirror image
     with its toe-out also outward (handed part, WI-HAND-001), parameters inside WGL-RNG-001.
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
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.geometry.polygon import orient

from . import geom
from .model import Feature, Finding, GenerationError, GenJoint, GenPart

NOT_ANALYSIS = "Rule-checked only: not an aerodynamic or structural analysis and not an airworthiness certification."
STEP_TYPE_ID = "step"
MIN_PIECE_AREA_MM2 = 0.5
CAP_END_FRACTION = 0.97          # the rounded cap ends at this fraction of its length (a zero-thickness end cannot be lofted)
LOFT_VOLUME_TOL = 0.30           # loft volume within 30 % of the station-area estimate, else the loft folded (geometry check, not a rule)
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

    def describe(self) -> dict:
        out = {"type_id": self.type_id, "label": self.label, "shape": self.shape, "rule_id": self.rule_id, "rule_version": self.rule_version,
               "params": dict(self.params), "owner_type": self.owner_type}
        if self.shape == "step":
            out.update({"step_sha256": self.step_sha256, "step_name": self.step_name})
        return out


def resolve_spec(rs, wingtip: dict, step_dir: Optional[Path] = None) -> TipSpec:
    """The TipSpec of a design option {type_id, ...}. Unknown or no longer valid types fail loudly; a type is only ever taken from the
    loaded (validated) winglets.yaml, so an invalid owner type can never be used."""
    W = winglet_rules(rs)
    tid = str((wingtip or {}).get("type_id") or "")
    if tid == STEP_TYPE_ID:
        S = W.step_upload
        sha = str(wingtip.get("step_sha256") or "")
        sid = str(wingtip.get("step_id") or "")
        f = (Path(step_dir) / f"{sid}.step") if (step_dir is not None and sid) else None
        if f is None or not f.exists():
            raise GenerationError("WINGLET_STEP_MISSING", f"The uploaded winglet STEP '{wingtip.get('step_name') or sid}' is not stored on this server.",
                                  "Upload the winglet STEP again on the design's Wingtip tab.")
        return TipSpec(STEP_TYPE_ID, f"Uploaded winglet ({wingtip.get('step_name') or 'STEP'})", "step", S.rule_id, S.version, {}, False, f, sha,
                       wingtip.get("step_name"))
    t = W.type(tid)
    if t is None:
        known = ", ".join(x.id for x in W.all_types())
        raise GenerationError("WINGLET_TYPE_UNKNOWN", f"Winglet type '{tid}' is not in winglets.yaml of rule set {rs.ruleset_id} (known: {known}).",
                              "Pick a tip from the list on the Wingtip tab; an owner type that failed validation is never offered.")
    return TipSpec(t.id, t.label, t.shape, t.rule_id, t.version, t.params(), t in W.owner_types)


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
    return TipFrame(y0, y1, semi, sec, le, te, c, t, local)


# ------------------------------------------------------------------ stations along the tip path
@dataclass
class Station:
    origin: np.ndarray              # 3D position of the leading edge
    U: np.ndarray                   # chordwise unit vector (always +X)
    V: np.ndarray                   # thickness unit vector (perpendicular to the path and to U)
    scale: float                    # chord / wingtip chord
    toe_deg: float = 0.0            # rotation in the (U, V) plane about the quarter chord
    squash: float = 1.0             # rounded cap: thickness factor about the mid-thickness line
    shrink: float = 1.0             # rounded cap: chord factor about the mid-chord
    arc_mm: float = 0.0             # distance along the path from the tip face


def _mid_line(local: Polygon):
    """u -> mid-thickness v of the local section (clamped to the chord)."""
    x0, _, x1, _ = local.bounds
    us = np.linspace(x0 + 1e-3, x1 - 1e-3, 81)
    mids = []
    for u in us:
        q = geom.z_range_at_x(local, float(u))
        mids.append((q[0] + q[1]) / 2 if q else 0.0)
    return lambda u: float(np.interp(min(max(u, x0), x1), us, mids))


def _map_points(pts: np.ndarray, st: Station, chord: float, mid) -> np.ndarray:
    u, v = pts[:, 0].astype(float), pts[:, 1].astype(float)
    if st.squash != 1.0 or st.shrink != 1.0:
        m = np.array([mid(x) for x in u])
        v = m + st.squash * (v - m)
        uc = chord / 2.0
        u = uc + st.shrink * (u - uc)
    u, v = u * st.scale, v * st.scale
    if st.toe_deg:
        a = math.radians(st.toe_deg)
        pu = 0.25 * chord * st.scale
        du = u - pu
        u, v = pu + du * math.cos(a) - v * math.sin(a), du * math.sin(a) + v * math.cos(a)
    return np.column_stack([u, v])


def station_poly(local: Polygon, st: Station, chord: float, mid) -> Polygon:
    ring = np.array(orient(local, 1.0).exterior.coords)[:-1]
    p = Polygon(_map_points(ring, st, chord, mid))
    return p if p.is_valid else p.buffer(0)


def _to3d(pts2: np.ndarray, st: Station) -> list:
    return [cq.Vector(*map(float, st.origin + u * st.U + v * st.V)) for u, v in pts2]


def _stations_straight(F: TipFrame, y_start: float, length: float, n: int, sweep_deg: float, end_scale: float, cap: bool = False) -> list[Station]:
    out = []
    lead = F.y1 - y_start
    X, Y, Z = np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0])
    if lead > 1e-9:
        out.append(Station(np.array([F.le[0], y_start, F.le[1]]), X, Z, 1.0, arc_mm=-lead))
    for k in range(n + 1):
        f = k / n
        s = f * length * (CAP_END_FRACTION if cap else 1.0)
        if cap:
            e = math.sqrt(max(0.0, 1.0 - (s / length) ** 2))
            out.append(Station(np.array([F.le[0], F.y1 + s, F.le[1]]), X, Z, 1.0, squash=e, shrink=0.6 + 0.4 * e, arc_mm=s))
        else:
            dx = math.tan(math.radians(sweep_deg)) * s
            out.append(Station(np.array([F.le[0] + dx, F.y1 + s, F.le[1]]), X, Z, 1.0 + (end_scale - 1.0) * f, arc_mm=s))
    return out


def _stations_bent(F: TipFrame, y_start: float, height: float, cant_deg: float, radius: float, sweep_deg: float, end_scale: float,
                   toe_deg: float, n_bend: int, n_fin: int, down: bool = False) -> list[Station]:
    """Leading edge from the tip face round a blend radius into the canted fin (up, or down for a lower fin)."""
    sz = -1.0 if down else 1.0
    theta = math.radians(90.0 - cant_deg)
    rise_arc = radius * (1.0 - math.cos(theta))
    straight = (height - rise_arc) / math.sin(theta)
    X = np.array([1.0, 0, 0])
    pts = []                                             # (y, z, phi, s)
    lead = F.y1 - y_start
    if lead > 1e-9:
        pts.append((y_start, F.le[1], 0.0, -lead))
    for k in range(n_bend + 1):
        phi = theta * k / n_bend
        pts.append((F.y1 + radius * math.sin(phi), F.le[1] + sz * radius * (1.0 - math.cos(phi)), phi, radius * phi))
    ye, ze = pts[-1][0], pts[-1][1]
    for k in range(1, n_fin + 1):
        d = straight * k / n_fin
        pts.append((ye + d * math.cos(theta), ze + sz * d * math.sin(theta), theta, radius * theta + d))
    total = radius * theta + straight
    out = []
    for y, z, phi, s in pts:
        T = np.array([0.0, math.cos(phi), sz * math.sin(phi)])
        V = np.cross(X, T)
        f = max(0.0, s) / total
        dx = math.tan(math.radians(sweep_deg)) * abs(z - F.le[1])
        toe = toe_deg * (math.sin(phi) / math.sin(theta) if theta > 1e-9 else 1.0)
        out.append(Station(np.array([F.le[0] + dx, y, z]), X, V, 1.0 + (end_scale - 1.0) * f, toe_deg=-toe if down else toe, arc_mm=s))
    return out


def tip_paths(F: TipFrame, spec: TipSpec, W, y_start: float) -> list[list[Station]]:
    """One station list per lofted piece (blended with a lower fin: two)."""
    G, p = W.geometry, spec.params
    if spec.shape == "rounded_cap":
        L = p["cap_length_pct_chord"] / 100.0 * F.chord
        return [_stations_straight(F, y_start, L, G.fin_stations_count + 3, 0.0, 1.0, cap=True)]
    if spec.shape == "raked":
        L = p["span_extension_pct_semispan"] / 100.0 * F.semispan
        return [_stations_straight(F, y_start, L, G.fin_stations_count, p["sweep_deg"], p["tip_chord_pct"] / 100.0)]
    if spec.shape == "blended":
        H = p["height_pct_semispan"] / 100.0 * F.semispan
        R = p["blend_radius_height_pct"] / 100.0 * H
        _check_radius(F, spec, W, R, "blend radius", "blend_radius_height_pct")
        paths = [_stations_bent(F, y_start, H, p["cant_deg"], R, p["sweep_deg"], p["tip_chord_pct"] / 100.0, p["toe_out_deg"],
                                G.bend_stations_count, G.fin_stations_count)]
        if "lower_fin_height_pct_semispan" in p:
            Hl = p["lower_fin_height_pct_semispan"] / 100.0 * F.semispan
            Rl = p["blend_radius_height_pct"] / 100.0 * Hl
            _check_radius(F, spec, W, Rl, "lower fin blend radius", "blend_radius_height_pct")
            th = math.radians(90.0 - p["lower_fin_cant_deg"])
            if Rl * (1.0 - math.cos(th)) >= Hl * 0.999:
                raise GenerationError("WINGLET_PARAM_OUT_OF_RANGE", f"{spec.rule_id}: the lower fin's blend radius uses its whole height.",
                                      f"Use a smaller blend_radius_height_pct or more lower_fin_cant_deg in {spec.rule_id}.")
            paths.append(_stations_bent(F, y_start, Hl, p["lower_fin_cant_deg"], Rl, p["sweep_deg"], p["tip_chord_pct"] / 100.0, p["toe_out_deg"],
                                        G.bend_stations_count, G.fin_stations_count, down=True))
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


# ------------------------------------------------------------------ lofting
def _loft(stations: list[Station], polys: list[Polygon], n: int, what: str, check_volume: bool = True, ruled: bool = False) -> cq.Solid:
    wires = []
    for st, p in zip(stations, polys):
        pts = geom.ring_points(p, n)
        wires.append(cq.Wire.makePolygon(_to3d(pts, st), close=True))
    try:
        s = cq.Solid.makeLoft(wires, ruled)
    except Exception as e:  # noqa: BLE001
        raise GenerationError("WINGLET_LOFT_FAILED", f"The CAD kernel could not loft the {what} ({e}).", "Pick another tip or change the winglet type's values.")
    est = 0.0
    for k in range(1, len(stations)):
        nrm = np.cross(stations[k].U, stations[k].V) + np.cross(stations[k - 1].U, stations[k - 1].V)
        d = abs(float(np.dot(stations[k].origin - stations[k - 1].origin, nrm / np.linalg.norm(nrm))))   # spacing along the section normal
        est += 0.5 * (polys[k].area + polys[k - 1].area) * d
    bad = [k for k, p in enumerate(polys) if not (p.is_valid and p.exterior.is_simple)]
    if bad:
        raise GenerationError("WINGLET_LOFT_FAILED", f"The {what} outline crosses itself at station {bad[0] + 1} of {len(polys)}.",
                              "Pick another tip or change the winglet type's values.")
    if not s.isValid() or s.Volume() <= 0:
        raise GenerationError("WINGLET_LOFT_FAILED", f"The {what} loft is not one valid, non-self-intersecting solid.",
                              "Use a larger blend radius, less sweep or a taller winglet; or pick another tip.")
    if check_volume and est > 0 and abs(s.Volume() - est) > LOFT_VOLUME_TOL * est:
        raise GenerationError("WINGLET_LOFT_FAILED", f"The {what} loft volume {s.Volume():.0f} mm3 is far from the {est:.0f} mm3 its stations give: the loft folded.",
                              "Use a larger blend radius or fewer extreme values; or pick another tip.")
    return s


def _largest(g) -> Optional[Polygon]:
    if isinstance(g, MultiPolygon):
        g = max(g.geoms, key=lambda p: p.area)
    if g.is_empty or not isinstance(g, Polygon) or g.area < MIN_PIECE_AREA_MM2:
        return None
    return g


def parting_local(F: TipFrame, kind: str) -> np.ndarray:
    """Parting polyline of the tip section in local (u, v): the LE-TE chord line, or the mid-thickness line (EPP mid_thickness)."""
    lu, lv = 0.0, 0.0
    tu, tv = F.te[0] - F.le[0], F.te[1] - F.le[1]
    if kind != "mid_thickness":
        return np.array([[lu, lv], [tu, tv]])
    pts = [(lu, lv)]
    for u in (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, 26)[1:-1])):
        x = float(u) * tu
        q = geom.z_range_at_x(F.local, x)
        pts.append((x, (q[0] + q[1]) / 2 if q else tv * float(u)))
    pts.append((tu, tv))
    return np.array(pts)


@dataclass
class TipGeom:
    solid: cq.Shape                         # the whole tip (one solid)
    pieces: list                            # station lists of each lofted piece
    polys: list                             # station polygons of each piece (local, mm)
    min_thickness_mm: float                 # thinnest end of the tip (each piece's last station)
    extents: dict                           # height_mm / span_mm / tip_chord_mm ...
    upper: Optional[cq.Shape] = None
    lower: Optional[cq.Shape] = None


def _fuse_all(solids: list, what: str):
    out = solids[0]
    for s in solids[1:]:
        out = geom.checked_boolean("fuse", out, s, "WINGLET_LOFT_FAILED", f"joining the {what}", "Pick another tip or change the lower fin values.")
    sol = out.Solids()
    if len(sol) != 1:
        raise GenerationError("WINGLET_LOFT_FAILED", f"The {what} did not join into one solid ({len(sol)} pieces).", "Pick another tip or change the lower fin values.")
    return sol[0]


def build_tip(mesh, spec: TipSpec, W, y_start: Optional[float] = None, halves: Optional[str] = None, skin_mm: Optional[float] = None) -> TipGeom:
    """The parametric tip for this wing. y_start < tip face = reach into the wing (merged tips). halves: None | 'chord_plane' |
    'mid_thickness' builds the upper / lower halves split on that parting line as well. skin_mm: build the halves as skin shells of that
    thickness (composite), the end of the tip closed."""
    F = tip_frame(mesh, W)
    G = W.geometry
    y_start = F.y1 if y_start is None else y_start
    mid = _mid_line(F.local)
    paths = tip_paths(F, spec, W, y_start)
    solids, polys_all, thin = [], [], []
    for k, sts in enumerate(paths):
        polys = [station_poly(F.local, st, F.chord, mid) for st in sts]
        polys_all.append(polys)
        solids.append(_loft(sts, polys, G.ring_points_count, f"{spec.label.lower()} ({'lower fin' if k else 'tip'})"))
        thin.append(max_thickness(polys[-1])[0])
    solid = _fuse_all(solids, spec.label.lower()) if len(solids) > 1 else solids[0]
    ext = _extents(F, spec, paths)
    tg = TipGeom(solid, paths, polys_all, round(min(thin), 3), ext)
    if halves:
        tg.upper, tg.lower = _split_halves(tg.solid, F, paths, polys_all, mid, halves, skin_mm, G, spec)
    return tg


def _halfplane_poly(line: np.ndarray, up: bool, shift: float = 0.0, far: float = 1e4) -> Polygon:
    """Region above (up) or below the parting polyline [(u, v), ...] (u increasing). shift > 0 moves the boundary that far into the
    other half (an inner loft that reaches past the parting line, so the skin halves are cut cleanly with no coplanar faces)."""
    s_ = -shift if up else shift
    pts = [(float(u), float(v) + s_) for u, v in line]
    pts = [(pts[0][0] - far, pts[0][1])] + pts + [(pts[-1][0] + far, pts[-1][1])]
    cap = far if up else -far
    return Polygon(pts + [(pts[-1][0], cap), (pts[0][0], cap)]).buffer(0)


def _dense(line: np.ndarray, n: int = 61) -> np.ndarray:
    """The parting polyline resampled to n points along u (the rounded cap squashes the section about its curved mid-line, so a
    two-point chord line must be carried point by point, not as a straight segment)."""
    u = np.linspace(line[0, 0], line[-1, 0], n)
    return np.column_stack([u, np.interp(u, line[:, 0], line[:, 1])])


def _split_halves(solid, F: TipFrame, paths, polys_all, mid, halves: str, skin_mm, G, spec: TipSpec):
    """Upper / lower halves of the tip, lofted from each station outline split on the parting line carried along the stations (no
    boolean split of the whole tip). With skin_mm each half is a skin of that thickness, open along the parting line and at the root
    like the wing skins, closed at the end of the tip."""
    line = _dense(parting_local(F, halves))
    n = G.ring_points_count
    ups, lows = [], []
    for sts, polys in zip(paths, polys_all):
        u_p, l_p, ui_p, li_p, i_st = [], [], [], [], []
        inner_ok = skin_mm is not None
        for k, (st, p) in enumerate(zip(sts, polys)):
            ln = _map_points(line, st, F.chord, mid)
            up, lo = _largest(p.intersection(_halfplane_poly(ln, True))), _largest(p.intersection(_halfplane_poly(ln, False)))
            if up is None or lo is None:
                raise GenerationError("WINGLET_LOFT_FAILED", f"The {spec.label.lower()} cannot be split on the parting line {st.arc_mm:.1f} mm from the tip face.",
                                      "Pick another tip.")
            u_p.append(up); l_p.append(lo)
            if inner_ok and k < len(sts) - 1:                      # never the last station: the end of the tip stays closed laminate
                inn = p.buffer(-skin_mm, join_style=2)
                ui = _largest(inn.intersection(_halfplane_poly(ln, True, shift=1.0))) if not inn.is_empty else None
                li = _largest(inn.intersection(_halfplane_poly(ln, False, shift=1.0))) if not inn.is_empty else None
                if ui is None or li is None or max_thickness(ui)[0] < MIN_CORE_MM or max_thickness(li)[0] < MIN_CORE_MM:
                    inner_ok = False                              # thinner than two skins from here on: solid laminate to the end
                else:
                    ui_p.append(ui); li_p.append(li); i_st.append(st)
        # ruled lofts (straight between stations, the kind the wing skins are cut from): the two halves share exactly the same parting
        # faces, so they never overlap each other (smooth lofts of each half bulge differently between stations) and the booleans are robust
        uh, lh = _loft(sts, u_p, n, "upper half of the tip", ruled=True), _loft(sts, l_p, n, "lower half of the tip", ruled=True)
        if skin_mm is not None and len(i_st) >= 2:
            i_st = [_shifted(i_st[0], -1.0)] + i_st                  # start inside the wing: the skin is open at the root
            for half, ip, what in ((0, [ui_p[0]] + ui_p, "upper"), (1, [li_p[0]] + li_p, "lower")):
                inner = _loft(i_st, ip, n, f"inside of the {what} tip skin", check_volume=False, ruled=True)
                h = uh if half == 0 else lh
                h = geom.largest_solid(geom.checked_boolean("cut", h, inner, "WINGLET_LOFT_FAILED", f"hollowing the {what} tip skin", "Pick another tip."))
                uh, lh = (h, lh) if half == 0 else (uh, h)
        ups.append(uh); lows.append(lh)
    up = _fuse_all(ups, "upper halves") if len(ups) > 1 else ups[0]
    lo = _fuse_all(lows, "lower halves") if len(lows) > 1 else lows[0]
    return up, lo


def _shifted(st: Station, ds: float) -> Station:
    """The station moved ds mm along the tip path (positive = outboard, along the path tangent V x U)."""
    nrm = np.cross(st.V, st.U)
    return Station(st.origin + ds * nrm / np.linalg.norm(nrm), st.U, st.V, st.scale, st.toe_deg, st.squash, st.shrink, st.arc_mm + ds)


def _extents(F: TipFrame, spec: TipSpec, paths) -> dict:
    main = paths[0]
    last = main[-1]
    out = {"wingtip_chord_mm": round(F.chord, 2), "wingtip_thickness_mm": round(F.thickness, 2), "semispan_mm": round(F.semispan, 2),
           "end_chord_mm": round(F.chord * last.scale * last.shrink, 2)}
    if spec.shape == "blended":
        out["height_mm"] = round(float(last.origin[2] - F.le[1]), 2)
        out["outboard_mm"] = round(float(last.origin[1] - F.y1), 2)
        if len(paths) > 1:
            out["lower_fin_height_mm"] = round(float(F.le[1] - paths[1][-1].origin[2]), 2)
    else:
        out["span_extension_mm"] = round(float(last.origin[1] - F.y1), 2)
    return out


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
def _face_outline(face, n_per_edge: int = 40) -> Optional[Polygon]:
    """Outer wire of a planar face projected on (x, z)."""
    w = face.outerWire()                                          # sampled along the whole wire (edge order and direction as the wire runs:
    m = max(3, n_per_edge * len(w.Edges()))                       # a STEP round trip can store edges reversed)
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
    return Finding("wingtip.thickness", "PASS" if ok else "FAIL", f"Thinnest end of the {spec.label.lower()} is {tg_min:.2f} mm; {method.replace('_', ' ')} needs at "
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
    if spec.shape == "step":
        tip, srep = step_tip(spec, mesh, W)
        tg_min, ext = None, {"wingtip_chord_mm": round(F.chord, 2), "step_check": srep}
        merged_tip = None
        findings.append(Finding("wingtip.step_root", "PASS", f"Uploaded winglet root face matches the wingtip section: outline within {srep['outline_deviation_mm']:.2f} mm, "
                                f"area within {srep['area_deviation_pct']:.1f} % ({srep['rule_id']}).", srep["rule_id"], srep["rule_version"]))
    else:
        merged_tip = build_tip(mesh, spec, W, y_start=F.y1 - G.root_overlap_mm)
        tg_min, ext = merged_tip.min_thickness_mm, merged_tip.extents
        tip = None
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
    findings += [thickness_check(tg_min, "print", W, spec, tip_part_no or seg.part_no), mirror_check(whole, spec, _hand_rule(rs))]
    s = _summary(spec, attach, [tip_part_no or seg.part_no], ext, W, {"reason": reason, "outboard_segment": seg.part_no})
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
        tg_min, ext = None, {"wingtip_chord_mm": round(F.chord, 2), "step_check": srep}
        findings.append(Finding("wingtip.step_root", "PASS", f"Uploaded winglet root face matches the wingtip section: outline within {srep['outline_deviation_mm']:.2f} mm, "
                                f"area within {srep['area_deviation_pct']:.1f} % ({srep['rule_id']}).", srep["rule_id"], srep["rule_version"]))
        whole = tip
    else:
        tg = build_tip(mesh, spec, W, y_start=F.y1 - G.root_overlap_mm, halves=kind)
        up, lo, tg_min, ext, whole = tg.upper, tg.lower, tg.min_thickness_mm, tg.extents, tg.solid
    for shell, half, what in ((shu, up, "upper"), (shl, lo, "lower")):
        if half is None:
            continue
        shell.shape = merge(shell.shape, half, f"moulding the tip into the {what} EPP shell {shell.part_no}")
        shell.features.append(_tip_feature(spec, ext, f"moulded_with_{what}_shell"))
    findings += [thickness_check(tg_min, "epp_moulded", W, spec, shu.part_no), mirror_check(whole, spec, _hand_rule(rs)), _epp_fit(rs, [shu, shl])]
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
        tg_min, ext, whole = None, {"wingtip_chord_mm": round(F.chord, 2), "step_check": srep}, tip
        findings.append(Finding("wingtip.step_root", "PASS", f"Uploaded winglet root face matches the wingtip section: outline within {srep['outline_deviation_mm']:.2f} mm, "
                                f"area within {srep['area_deviation_pct']:.1f} % ({srep['rule_id']}).", srep["rule_id"], srep["rule_version"]))
    else:
        tg = build_tip(mesh, spec, W, y_start=F.y1 - G.root_overlap_mm, halves="chord_plane", skin_mm=skin_t)
        up, lo, tg_min, ext, whole = tg.upper, tg.lower, tg.min_thickness_mm, tg.extents, tg.solid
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
    findings += [thickness_check(tg_min, "composite", W, spec, sku.part_no), mirror_check(whole, spec, _hand_rule(rs)), fit]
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
        m = json.loads(mf.read_text())
        for f in sorted(d.iterdir()):
            m.setdefault("files", {})[str(f.relative_to(pkg))] = hashlib.sha256(f.read_bytes()).hexdigest()
        mf.write_text(json.dumps(m, indent=1, sort_keys=True))
