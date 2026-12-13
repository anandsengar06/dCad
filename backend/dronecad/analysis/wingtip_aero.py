"""Wingtip cruise estimate (winglets.yaml WGL-AERO-001, docs/WINGLETS.md "Cruise estimate"): how much each tip changes the induced
drag, the total cruise drag, L/D, range / endurance and the wing-root bending load, against the wing as drawn (no tip).

Method (deterministic, numpy only, no randomness):
* Lifting surface: the mean surface (leading edge -> trailing edge chord lines) of the wing panel, from mesh slices, followed by the
  tip's own sections (its real cant, sweep, toe-out, taper and height, the rounded end closing on its end point). The panel is
  mirrored about the aircraft centre line (y = 0), so a lone wing panel gives a whole wing.
* Vortex lattice: a fixed grid of horseshoe vortices (bound leg on the panel quarter chord, trailing legs along the panel edges to
  the trailing edge, then along the flight direction), control points at the panel three-quarter chord, flow tangency solved with one dense linear solve. Spanwise panels
  are spaced by sin() towards the wing tip, chordwise panels evenly. Flat panels: camber is left out; it shifts the angle of
  attack, not the induced drag at a given lift.
* Forces in the Trefftz plane (far behind the wing): lift from the strip circulations, induced drag from the strip circulations and
  the downwash of the trailing vortex sheet, Richardson-extrapolated from the grid and the half-as-fine grid. Span efficiency e = CL^2 / (pi AR CDi) with the wing's own span and area as reference
  (so a winglet can show e above the wing without it).
* Cruise: lift = weight (the aircraft mass plus both added tips). Parasitic drag = q Cf FF S_wet for the wing, the rest of the
  aircraft as a rule ratio of the wing's, plus the tips' added wetted area. Range and endurance at a fixed cruise speed with the
  same propulsion and energy scale with 1 / drag.
* Root bending: the moment of the strip loads of one half about the panel root (x axis), at the same total lift: a load estimate
  only, never a strength check.

Every number cites WGL-AERO-001 and its version. Estimate only: not CFD or flight test. Rule-checked is not a structural analysis
and not an airworthiness certification."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np

from dronecad.generate.model import GenerationError

G0 = 9.80665                      # standard gravity, m/s2 (physical constant, not a rule)
NOTE = ("Estimate from a vortex-lattice model at the cruise point - not CFD or flight test. "
        "Rule-checked ≠ structural analysis ≠ airworthiness.")
FAR_WAKE = 1.0e3                  # trailing legs reach this many spans downstream (numerical, not a rule)
MODEL_TAG = "vlm2"                 # changes whenever the model changes (names cached lattice solutions)


@dataclass
class Surface:
    """One half (right) lifting surface as chord lines, root to end, in metres: le[i], te[i] (3D)."""
    le: np.ndarray
    te: np.ndarray


@dataclass
class VlmResult:
    cl: float
    cdi: float
    e: float
    s_ref: float
    b_ref: float
    alpha_deg: float
    lift_n: float
    di_n: float
    root_moment_nm: float


def isa_density(alt_m: float) -> float:
    """ICAO standard atmosphere density (troposphere, up to 11 km)."""
    return 1.225 * (1.0 - 2.25577e-5 * alt_m) ** 4.2559


def _interp(t: np.ndarray, tk: np.ndarray, pts: np.ndarray) -> np.ndarray:
    return np.column_stack([np.interp(tk, t, pts[:, j]) for j in range(3)])


def _edges(surf: Surface, n_half: int) -> tuple[np.ndarray, np.ndarray]:
    """Spanwise panel edges (le, te) for the whole span: mirrored left half (y -> -y), then the right half. Edges are placed along the
    quarter-chord line by arc length, dense towards the wing tip (sin spacing)."""
    q = surf.le + 0.25 * (surf.te - surf.le)
    ds = np.linalg.norm(np.diff(q, axis=0), axis=1)
    keep = np.concatenate([[True], ds > 1e-9])                   # repeated sections add nothing
    le, te, q = surf.le[keep], surf.te[keep], q[keep]
    t = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))])
    tk = t[-1] * np.sin(0.5 * math.pi * np.arange(n_half + 1) / n_half)
    L, T = _interp(t, tk, le), _interp(t, tk, te)
    m = np.array([1.0, -1.0, 1.0])
    first = 0 if L[0, 1] > 1e-9 else 1                            # a root off the centre line: the gap is bridged (carry-through)
    Ll, Tl = (L[::-1] * m)[: len(L) - first], (T[::-1] * m)[: len(T) - first]
    return np.vstack([Ll, L]), np.vstack([Tl, T])


def _segment_velocity(P: np.ndarray, A: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Velocity at points P (n, 3) induced by unit-circulation straight segments A -> B (m, 3): array (n, m, 3)."""
    r1 = P[:, None, :] - A[None, :, :]
    r2 = P[:, None, :] - B[None, :, :]
    r0 = (B - A)[None, :, :]
    c = np.cross(r1, r2)
    c2 = np.einsum("ijk,ijk->ij", c, c)
    n1, n2 = np.linalg.norm(r1, axis=2), np.linalg.norm(r2, axis=2)
    scale_len = np.einsum("ijk,ijk->ij", r0, r0)
    ok = (c2 > 1e-12 * scale_len) & (n1 > 1e-12) & (n2 > 1e-12)
    with np.errstate(divide="ignore", invalid="ignore"):
        k = np.einsum("ijk,ijk->ij", r0, r1 / n1[..., None] - r2 / n2[..., None]) / (4.0 * math.pi * c2)
    k = np.where(ok, k, 0.0)
    return c * k[..., None]


def vlm(surf: Surface, n_half: int, n_chord: int, root: Optional[np.ndarray] = None) -> dict:
    """Unit solution (freestream 1 m/s along +x, density 1): strip circulations for angle of attack 0 and per radian, and the Trefftz
    plane geometry. root: the point the root bending moment is taken about (default the right panel's root quarter chord)."""
    Le, Te = _edges(surf, n_half)
    ne = len(Le)
    f = np.arange(n_chord + 1) / n_chord
    P = Le[:, None, :] + (Te - Le)[:, None, :] * f[None, :, None]            # (edges, chord points, 3)
    A, B = P[:-1, :-1], P[1:, :-1]
    C, D = P[1:, 1:], P[:-1, 1:]
    p1 = (A + 0.25 * (D - A)).reshape(-1, 3)
    p2 = (B + 0.25 * (C - B)).reshape(-1, 3)
    cp = (0.5 * ((A + 0.75 * (D - A)) + (B + 0.75 * (C - B)))).reshape(-1, 3)
    nrm = np.cross(C - A, B - D).reshape(-1, 3)
    nrm /= np.linalg.norm(nrm, axis=1)[:, None]
    span = float(np.ptp(Le[:, 1])) or 1.0
    far = np.array([FAR_WAKE * span, 0.0, 0.0])
    # trailing legs follow the panel edge lines to the trailing edge, then run downstream along +x (they never pierce the panels
    # behind, which made twisted or cambered tips ill-conditioned on fine grids)
    ne_, nc = P.shape[0], n_chord
    npt = len(cp)
    seg_a, seg_b = P[:, :-1].reshape(-1, 3), P[:, 1:].reshape(-1, 3)
    v_edge = _segment_velocity(cp, seg_a, seg_b).reshape(npt, ne_, nc, 3)                  # edge e, chord segment k -> k+1
    v_far = _segment_velocity(cp, P[:, -1], P[:, -1] + far)                                 # (npt, edges, 3)
    chain = np.flip(np.cumsum(np.flip(v_edge, axis=2), axis=2), axis=2) + v_far[:, :, None, :]   # from chord point k downstream
    Bq = P[:, :-1] + 0.25 * (P[:, 1:] - P[:, :-1])                                          # bound points on each edge, per chord row
    v_bq = _segment_velocity(cp, Bq.reshape(-1, 3), P[:, 1:].reshape(-1, 3)).reshape(npt, ne_, nc, 3)
    after = np.concatenate([chain[:, :, 1:], v_far[:, :, None, :]], axis=2)                 # chain from chord point i + 1
    leg = v_bq + after                                                                      # (npt, edge, row, 3): bound point -> far
    v_bound = _segment_velocity(cp, p1, p2).reshape(npt, ne_ - 1, nc, 3)
    v = (v_bound + leg[:, 1:] - leg[:, :-1]).reshape(npt, -1, 3)
    M = np.einsum("ijk,ik->ij", v, nrm)
    rhs = np.column_stack([-nrm[:, 0], -nrm[:, 2]])                          # alpha = 0 (flow along +x) and d/d(alpha) (flow along +z)
    G = np.linalg.solve(M, rhs)
    ns = ne - 1
    Gs = G.reshape(ns, n_chord, 2).sum(axis=1)                               # strip circulation (alpha 0, per rad)
    T = P[:, -1, 1:]                                                          # trailing edge points in the Trefftz plane (y, z)
    Q = (P[:, 0] + 0.25 * (P[:, -1] - P[:, 0]))[:, 1:]                       # quarter-chord edge points
    if root is None:
        r0 = ne - 1 - n_half
        root = Q[r0]
    return {"Gs": Gs, "T": T, "Q": Q, "edges_le": Le, "edges_te": Te, "root": np.asarray(root, float), "right_from": ne - 1 - n_half}


def _trefftz(T: np.ndarray, g: np.ndarray) -> tuple[float, float]:
    """Lift per (rho U^2) and induced drag per rho for strip circulations g (unit freestream)."""
    gam = np.concatenate([[0.0], g]) - np.concatenate([g, [0.0]])           # trailing vortex at each edge: left strip - right strip
    d = T[1:] - T[:-1]
    ds = np.linalg.norm(d, axis=1)
    n = np.column_stack([-d[:, 1], d[:, 0]]) / np.where(ds > 0, ds, 1.0)[:, None]
    mid = 0.5 * (T[1:] + T[:-1])
    r = mid[:, None, :] - T[None, :, :]
    r2 = np.einsum("ijk,ijk->ij", r, r)
    with np.errstate(divide="ignore", invalid="ignore"):
        w = np.where(r2 > 1e-18, gam[None, :] / (2.0 * math.pi * r2), 0.0)
    vel = np.stack([-(w * r[..., 1]).sum(axis=1), (w * r[..., 0]).sum(axis=1)], axis=1)
    vn = np.einsum("ij,ij->i", vel, n)
    lift = float(np.sum(g * d[:, 0]))
    drag = float(-0.5 * np.sum(g * vn * ds))
    return lift, drag


def ref_geometry(surf: Surface) -> tuple[float, float]:
    """Projected (x-y) area and span of the whole (mirrored) surface, m2 and m."""
    c = surf.te[:, 0] - surf.le[:, 0]
    y = 0.5 * (surf.le[:, 1] + surf.te[:, 1])
    s_half = float(np.sum(0.5 * (c[1:] + c[:-1]) * np.abs(np.diff(y))))
    y_root = max(0.0, float(y[0]))
    s_gap = 2.0 * y_root * float(c[0])                                       # a gap to the centre line counts as carry-through
    return 2.0 * s_half + s_gap, 2.0 * float(np.max(np.abs(y)))


def _trim(sol: dict, lift_n: float, rho: float, u: float) -> tuple[float, np.ndarray, float]:
    """Angle of attack (rad) for the required lift, the strip circulations there (m2/s) and the induced drag (N)."""
    G0s, G1s = sol["Gs"][:, 0], sol["Gs"][:, 1]
    T = sol["T"]
    l0, _ = _trefftz(T, G0s)
    l1, _ = _trefftz(T, G1s)
    if abs(l1) < 1e-12:
        raise GenerationError("WINGTIP_AERO_NO_LIFT", "The lifting surface makes no lift with angle of attack (degenerate geometry).",
                              "Check that the wing was read as a wing (span along Y, chord along X).")
    alpha = (lift_n / (rho * u * u) - l0) / l1
    g = (G0s + alpha * G1s) * u
    return alpha, g, rho * _trefftz(T, g)[1]


def solve_cruise(sol: dict, lift_n: float, rho: float, u: float, s_ref: float, b_ref: float, coarse: Optional[dict] = None) -> VlmResult:
    """Trim the unit solution to the required lift (angle of attack), then CL, CDi, e and the root moment of one half. With the
    solution on the half-as-fine grid (coarse), the induced drag is Richardson-extrapolated (2 D_fine - D_coarse): the Trefftz-plane
    drag of a discrete vortex sheet converges as 1/n, and this removes that leading error (elliptic wing: e 1.015 -> 0.998)."""
    alpha, g, di = _trim(sol, lift_n, rho, u)
    if coarse is not None:
        di = 2.0 * di - _trim(coarse, lift_n, rho, u)[2]
    lift = rho * u * _trefftz(sol["T"], g)[0]
    q = 0.5 * rho * u * u
    cl, cdi = lift / (q * s_ref), di / (q * s_ref)
    ar = b_ref * b_ref / s_ref
    e = cl * cl / (math.pi * ar * cdi) if cdi > 0 else float("nan")
    Q, i0 = sol["Q"], sol["right_from"]
    d = Q[i0 + 1:] - Q[i0:-1]
    F = rho * u * g[i0:][:, None] * np.column_stack([-d[:, 1], d[:, 0]])    # strip force (y, z) = rho U Gamma (x x dl)
    r = 0.5 * (Q[i0 + 1:] + Q[i0:-1]) - sol["root"]
    m = float(np.sum(r[:, 0] * F[:, 1] - r[:, 1] * F[:, 0]))
    return VlmResult(cl, cdi, e, s_ref, b_ref, math.degrees(alpha), lift, di, m)


# ------------------------------------------------------------------ inputs (cruise point), validated loudly
@dataclass
class CruiseInputs:
    mass_kg: float
    speed_mps: float
    altitude_m: float
    density_kg_m3: float
    mass_source: str
    speed_source: str
    density_source: str


def _num(name: str, v, lo: float, hi: float, unit: str, rule: str, words: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise GenerationError("WINGTIP_AERO_INPUT_INVALID", f"The {words} '{v}' is not a number.", f"Type a number in {unit}.")
    if not math.isfinite(x) or not (lo <= x <= hi):
        raise GenerationError("WINGTIP_AERO_INPUT_OUT_OF_RANGE", f"The {words} {x:g} {unit} is outside {lo:g}..{hi:g} {unit} ({rule}).",
                              f"Type a {words} between {lo:g} and {hi:g} {unit}, or change the limits in winglets.yaml ({rule}).")
    return x


def resolve_inputs(A, mass_kg=None, speed_mps=None, altitude_m=None, density_kg_m3=None, mass_default: Optional[float] = None,
                   mass_default_source: str = "") -> CruiseInputs:
    """Cruise point from the request, else the design (mass) or the rule's defaults. Every value is range-checked against
    WGL-AERO-001; anything missing or invalid fails loudly with CODE + message + hint."""
    rid = f"{A.rule_id} v{A.version}"
    if mass_kg is None or mass_kg == "":
        if mass_default is not None:
            m, msrc = mass_default, mass_default_source
        else:
            m, msrc = A.default_mass_kg, f"default mass ({rid}, PLACEHOLDER)"
    else:
        m, msrc = mass_kg, "typed in"
    m = _num("mass_kg", m, A.min_mass_kg, A.max_mass_kg, "kg", rid, "aircraft mass")
    if speed_mps is None or speed_mps == "":
        v, vsrc = A.default_cruise_speed_m_per_s, f"default cruise speed ({rid}, PLACEHOLDER)"
    else:
        v, vsrc = speed_mps, "typed in"
    v = _num("speed_mps", v, A.min_cruise_speed_m_per_s, A.max_cruise_speed_m_per_s, "m/s", rid, "cruise speed")
    if density_kg_m3 not in (None, ""):
        rho = _num("density_kg_m3", density_kg_m3, A.min_density_kg_m3, A.max_density_kg_m3, "kg/m3", rid, "air density")
        alt, dsrc = float("nan"), "typed in (air density)"
    else:
        if altitude_m in (None, ""):
            alt, dsrc = A.default_altitude_m, f"default altitude ({rid}, PLACEHOLDER), standard atmosphere"
        else:
            alt, dsrc = altitude_m, "typed in (altitude), standard atmosphere"
        alt = _num("altitude_m", alt, A.min_altitude_m, A.max_altitude_m, "m", rid, "altitude")
        rho = isa_density(alt)
    return CruiseInputs(m, v, alt, rho, msrc, vsrc, dsrc)


# ------------------------------------------------------------------ the comparison
@dataclass
class TipAero:
    """One configuration: its half surface (wing + tip sections, metres) and its wetted-area and mass change for ONE tip."""
    type_id: str
    label: str
    rule_id: str
    rule_version: int
    surface: Surface
    added_wetted_m2: float = 0.0
    added_mass_kg: float = 0.0
    sols: Optional[tuple] = None              # (fine, coarse) unit solutions when already computed (they do not depend on the cruise point)


def unit_solutions(surface: Surface, A, root=None) -> tuple[dict, dict]:
    """The lattice unit solutions on the rule's grid and the half-as-fine grid (independent of the cruise point, so they can be cached)."""
    fine = vlm(surface, A.span_panels_half_count, A.chord_panels_count, root)
    return fine, vlm(surface, A.span_panels_half_count // 2, A.chord_panels_count, fine["root"] if root is None else root)


def sol_to_json(sol: dict) -> dict:
    return {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in sol.items() if k in ("Gs", "T", "Q", "root", "right_from")}


def sol_from_json(d: dict) -> dict:
    return {k: (np.array(v, float) if k != "right_from" else int(v)) for k, v in d.items()}


def _pct(new: float, old: float) -> float:
    return round(100.0 * (new / old - 1.0), 2) if old else float("nan")


def root_of(base: TipAero, A) -> np.ndarray:
    """The wing-root point every configuration's bending moment is taken about: the root quarter chord of the wing as drawn."""
    if base.sols is not None:
        return base.sols[0]["root"]
    q = base.surface.le[0] + 0.25 * (base.surface.te[0] - base.surface.le[0])
    return q[1:].copy()


def compare(base: TipAero, tips: list[TipAero], inp: CruiseInputs, A, wing_wetted_half_m2: float) -> dict:
    """The cruise comparison of each tip against the wing as drawn, at the same cruise speed and air density, with lift = weight
    (aircraft mass plus both tips). Rounded, so the same inputs give byte-identical output."""
    rid = {"rule_id": A.rule_id, "rule_version": A.version}
    rho, u = inp.density_kg_m3, inp.speed_mps
    q = 0.5 * rho * u * u
    s_ref, b_ref = ref_geometry(base.surface)
    rows = []
    d0_wing = q * A.skin_friction_factor * A.form_factor * 2.0 * wing_wetted_half_m2
    d0_rest = d0_wing * A.rest_of_aircraft_parasitic_ratio
    for t in [base] + tips:
        sol, coarse = t.sols if t.sols is not None else unit_solutions(t.surface, A, root_of(base, A))
        w = (inp.mass_kg + 2.0 * t.added_mass_kg) * G0
        r = solve_cruise(sol, w, rho, u, s_ref, b_ref, coarse)
        if r.cl > A.max_cruise_lift_factor:
            raise GenerationError("WINGTIP_AERO_CL_TOO_HIGH", f"At {u:g} m/s the wing needs CL {r.cl:.2f} to carry {w / G0:.2f} kg; the estimate is "
                                  f"limited to CL {A.max_cruise_lift_factor:g} ({A.rule_id} v{A.version}).",
                                  "Type a higher cruise speed or a lower aircraft mass (the wing would be near stall).")
        d0_tip = q * A.skin_friction_factor * A.tip_form_factor * 2.0 * t.added_wetted_m2
        dp = d0_wing + d0_rest + d0_tip
        dt = r.di_n + dp
        rows.append({"type_id": t.type_id, "label": t.label, "rule_id": t.rule_id, "rule_version": t.rule_version,
                     "cl": round(r.cl, 4), "cdi": round(r.cdi, 6), "e": round(r.e, 4), "alpha_deg": round(r.alpha_deg, 3),
                     "induced_drag_n": round(r.di_n, 4), "parasitic_drag_n": round(dp, 4), "tip_parasitic_drag_n": round(d0_tip, 4),
                     "total_drag_n": round(dt, 4), "l_over_d": round(w / dt, 3), "weight_n": round(w, 3),
                     "root_moment_nm": round(r.root_moment_nm, 4), "added_mass_g": round(2.0 * t.added_mass_kg * 1000.0, 1),
                     "added_mass_per_tip_g": round(t.added_mass_kg * 1000.0, 1), "added_wetted_cm2": round(t.added_wetted_m2 * 1e4, 1),
                     "span_m": round(ref_geometry(t.surface)[1], 4), **rid})
    b = rows[0]
    for r in rows:
        r["vs_no_tip"] = {"induced_drag_pct": _pct(r["induced_drag_n"], b["induced_drag_n"]),
                          "total_drag_pct": _pct(r["total_drag_n"], b["total_drag_n"]),
                          "l_over_d_pct": _pct(r["l_over_d"], b["l_over_d"]),
                          "range_endurance_pct": _pct(b["total_drag_n"], r["total_drag_n"]),
                          "root_moment_pct": _pct(r["root_moment_nm"], b["root_moment_nm"])}
    return {"inputs": {"mass_kg": round(inp.mass_kg, 4), "mass_source": inp.mass_source, "speed_mps": round(inp.speed_mps, 3),
                       "speed_source": inp.speed_source, "altitude_m": None if math.isnan(inp.altitude_m) else round(inp.altitude_m, 1),
                       "density_kg_m3": round(inp.density_kg_m3, 5), "density_source": inp.density_source},
            "reference": {"area_m2": round(s_ref, 5), "span_m": round(b_ref, 4), "aspect_ratio": round(b_ref * b_ref / s_ref, 3),
                          "wing_wetted_m2": round(2.0 * wing_wetted_half_m2, 5)},
            "model": {"span_panels_half_count": A.span_panels_half_count, "chord_panels_count": A.chord_panels_count, "skin_friction_factor": A.skin_friction_factor,
                      "form_factor": A.form_factor, "tip_form_factor": A.tip_form_factor,
                      "rest_of_aircraft_parasitic_ratio": A.rest_of_aircraft_parasitic_ratio, "max_cruise_lift_factor": A.max_cruise_lift_factor},
            "rows": rows, "note": NOTE, **rid}


# ------------------------------------------------------------------ geometry from the design (wing mesh, generated tips)
def wing_surface(mesh, W) -> tuple[Surface, float, float]:
    """The wing panel's chord lines from mesh slices (WGL-AERO-001 wing_sections_count, root to the tip section), its wetted area
    (mesh area without the root face, m2) and the area of its flat tip face (m2, covered when a tip is added)."""
    from dronecad.generate import geom
    from dronecad.generate.wingtip import _le_te
    A, G = W.aero, W.geometry
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    ys = np.linspace(y0, y1 - G.tip_section_offset_mm, A.wing_sections_count)
    le, te = [], []
    for y in ys:
        (lx, lz), (tx, tz) = _le_te(geom.slice_polygon(mesh, float(y)))
        le.append((lx, y, lz))
        te.append((tx, y, tz))
    fa = mesh.area_faces
    ny = mesh.face_normals[:, 1]
    cy = mesh.triangles_center[:, 1]
    root = (np.abs(ny) > 0.9) & (cy < y0 + 1.0)
    tipf = (np.abs(ny) > 0.9) & (cy > y1 - 1.0)
    return Surface(np.array(le) / 1000.0, np.array(te) / 1000.0), float(fa[~root].sum()) / 1e6, float(fa[tipf].sum()) / 1e6


def tip_geometry(mesh, spec, W, tip_face_m2: float) -> dict:
    """The chord lines of a generated tip (its first lofted path: the main fin or extension; the lower fin of a blended type with one
    is not modelled), its added wetted area for ONE tip (m2: tip surface - its root face - the wing tip face it covers) and its volume
    (m3). JSON-ready (cached per wing, rule set and type)."""
    from dronecad.generate import wingtip as wt
    tg = wt.build_tip(mesh, spec, W)
    C, P = tg.contour, tg.pieces[0]
    uc = W.geometry.end_cap_centre_pct_chord / 100.0 * C.u1
    phis = np.array([math.pi, 0.0, 2.0 * math.pi])
    le, te = [], []
    for st in P.stations:
        if st.arc_mm < 0.0:                                            # lead-in sections inside the wing
            continue
        uv = wt._map_points(C.points(phis), st, C, uc)
        p3 = [st.origin + u * st.U + v * st.V for u, v in uv]
        le.append(p3[0])
        te.append(0.5 * (p3[1] + p3[2]))
    le.append(np.asarray(P.apex, float))
    te.append(np.asarray(P.apex, float))
    area = sum(f.Area() for f in tg.solid.Faces())
    root = sum(f.Area() for f in tg.solid.Faces() if f.geomType() == "PLANE")
    return {"le": (np.array(le) / 1000.0).round(9).tolist(), "te": (np.array(te) / 1000.0).round(9).tolist(),
            "added_wetted_m2": round(max(0.0, (area - root) / 1e6 - tip_face_m2), 9), "volume_m3": round(wt._avol(tg.solid) / 1e9, 12),
            "surface_m2": round(area / 1e6, 9), "lower_fin_left_out": len(tg.pieces) > 1}


def printed_mass_kg(volume_m3: float, surface_m2: float, material, proc) -> float:
    """Printed mass of a tip (kg), the same estimate as a printed wing part (generate/design.py print_part_mass): walls of
    wall_line_count x line_width_mm solid, the core inside them at the process default infill, + the material's mass allowance."""
    v = volume_m3 * 1e9
    core = max(0.0, v - surface_m2 * 1e6 * proc.wall_line_count * proc.line_width_mm)
    eff = v - core * (1 - proc.default_infill_pct / 100.0)
    return eff * 1e-9 * material.density_kg_m3 * (1 + material.mass_allowance_pct / 100.0)


def join(wing: Surface, tip: dict) -> Surface:
    """Wing chord lines followed by the tip's (the tip starts on the wing tip face)."""
    return Surface(np.vstack([wing.le, np.array(tip["le"])]), np.vstack([wing.te, np.array(tip["te"])]))
