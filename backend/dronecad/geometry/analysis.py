"""Part classification, orientation/unit proposals and parameter extraction.

Everything works on a tessellated mesh with axis-aligned slicing, deterministic and rule-free: nothing here
decides anything silently. The output is a PROPOSAL the user confirms on the Geometry Confirmation page.

Target frame: X aft, Y starboard, Z up. Lifting surfaces: root LE at the origin, span along +Y.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import trimesh

from .airfoil import naca4

SMALL_PART_MAX_MM = 100.0          # anything smaller in every direction is a component, not an airframe part
SPAN_TO_CHORD_MIN = 1.6            # span/chord for a lifting surface
THICK_TO_CHORD_MAX = 0.35
FUSELAGE_FINENESS_MIN = 1.5
WING_MIN_SEMISPAN_MM = 400.0       # heuristic split wing vs horizontal tail when the user gives no hint
STATIONS = (0.03, 0.2, 0.4, 0.6, 0.8, 0.97)


@dataclass
class Analysis:
    part_class: str
    confidence: str                     # high | medium | low
    unit_scale: float                   # factor to reach mm (proposal)
    unit_needs_confirmation: bool
    rotation: list                      # 3x3, applied after scaling: p' = R @ p + t
    translation_mm: list
    params: dict
    flags: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self):
        return self.__dict__.copy()


# ------------------------------------------------------------------ helpers
def _section_loop(mesh: trimesh.Trimesh, axis: int, value: float) -> np.ndarray | None:
    """Largest closed loop of the slice at axis=value, as (n,3). None if the plane misses the mesh."""
    n = np.zeros(3); n[axis] = 1.0
    o = np.zeros(3); o[axis] = value
    path = mesh.section(plane_origin=o, plane_normal=n)
    if path is None or not len(path.discrete):
        return None
    loops = sorted(path.discrete, key=lambda a: -len(a))
    # choose the loop with largest 2D extent
    best = max(loops, key=lambda a: np.ptp(a, axis=0).sum())
    return np.asarray(best)


def _polygon_centroid(p: np.ndarray) -> np.ndarray:
    x, y = p[:, 0], p[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cr = x * y1 - x1 * y
    a = cr.sum() / 2
    if abs(a) < 1e-12:
        return p.mean(axis=0)
    return np.array([((x + x1) * cr).sum() / (6 * a), ((y + y1) * cr).sum() / (6 * a)])


def _farthest_pair(p: np.ndarray) -> tuple[int, int]:
    idx = np.linspace(0, len(p) - 1, min(len(p), 300)).astype(int)
    q = p[idx]
    d = np.linalg.norm(q[:, None, :] - q[None, :, :], axis=2)
    i, j = np.unravel_index(np.argmax(d), d.shape)
    return int(idx[i]), int(idx[j])


def section_geometry(loop3: np.ndarray, cols: tuple[int, int]) -> dict:
    """Chord geometry of an airfoil-like slice. cols = which two coordinates form the section plane
    (chord-ish axis first, thickness-ish second). Returns LE/TE points in that plane."""
    p = loop3[:, list(cols)]
    c = _polygon_centroid(p)
    i, j = _farthest_pair(p)
    a, b = p[i], p[j]
    te_guess, le_guess = (a, b) if np.linalg.norm(a - c) > np.linalg.norm(b - c) else (b, a)
    e = te_guess - le_guess
    e /= np.linalg.norm(e)
    proj = (p - le_guess) @ e
    le = p[np.argmin(proj)]
    chord = float(proj.max() - (le - le_guess) @ e)
    te_band = p[proj >= proj.max() - 0.03 * chord]
    te = te_band.mean(axis=0)
    e = (te - le) / np.linalg.norm(te - le)
    chord = float(np.linalg.norm(te - le))
    return {"pts": p, "le": le, "te": te, "chord": chord, "e": e, "centroid": c,
            "angle_deg": math.degrees(math.atan2(le[1] - te[1], te[0] - le[0]))}


def _upper_lower(sec: dict, ngrid: int = 60):
    """Upper/lower surface heights (unit chord) on a cosine grid, in the chord frame."""
    p, le, e, c = sec["pts"], sec["le"], sec["e"], sec["chord"]
    n = np.array([-e[1], e[0]])                      # chord-normal (up for X-aft, Z-up frame when e=+x)
    u = ((p - le) @ e) / c
    v = ((p - le) @ n) / c
    uv = np.column_stack([u, v])
    grid = (1 - np.cos(np.linspace(0, math.pi, ngrid))) / 2
    up, lo = np.full(ngrid, np.nan), np.full(ngrid, np.nan)
    a, b = uv, np.roll(uv, -1, axis=0)
    for k, g in enumerate(grid):
        lo_u, hi_u = np.minimum(a[:, 0], b[:, 0]), np.maximum(a[:, 0], b[:, 0])
        m = (lo_u <= g) & (g <= hi_u) & (hi_u > lo_u)
        if not m.any():
            continue
        t = (g - a[m, 0]) / (b[m, 0] - a[m, 0])
        vs = a[m, 1] + t * (b[m, 1] - a[m, 1])
        up[k], lo[k] = vs.max(), vs.min()
    return grid, up, lo


_NACA_CACHE: dict | None = None


def _naca_bank():
    global _NACA_CACHE
    if _NACA_CACHE is None:
        grid = (1 - np.cos(np.linspace(0, math.pi, 60))) / 2
        bank = {}
        for m in range(0, 10):
            for p in ([0] if m == 0 else range(2, 8)):
                for t in range(6, 25):
                    code = f"{m}{p}{t:02d}"
                    pts = np.array(naca4(code, 80))
                    le = int(np.argmin(pts[:, 0]))
                    upper = pts[: le + 1][::-1]
                    lower = pts[le:]
                    bank[code] = (np.interp(grid, upper[:, 0], upper[:, 1]),
                                  np.interp(grid, lower[:, 0], lower[:, 1]))
        _NACA_CACHE = {"grid": grid, "bank": bank}
    return _NACA_CACHE


def fit_airfoil(sec: dict) -> dict:
    grid, up, lo = _upper_lower(sec)
    ok = ~(np.isnan(up) | np.isnan(lo))
    thick = (up - lo)[ok]
    camber = ((up + lo) / 2)[ok]
    res = {"max_thickness_pct": round(float(thick.max()) * 100, 2),
           "max_thickness_at_pct_chord": round(float(grid[ok][np.argmax(thick)]) * 100, 1),
           "max_camber_pct": round(float(np.abs(camber).max()) * 100, 2),
           "camber_sign": float(np.sign(camber[np.argmax(np.abs(camber))])) if np.abs(camber).max() > 0.002 else 0.0}
    bank = _naca_bank()
    best, best_rms = None, 1e9
    for code, (bu, bl) in bank["bank"].items():
        rms = float(np.sqrt(np.mean(np.r_[(bu[ok] - up[ok]) ** 2, (bl[ok] - lo[ok]) ** 2])))
        if rms < best_rms:
            best, best_rms = code, rms
    quality = "good" if best_rms < 0.004 else "approximate" if best_rms < 0.01 else "custom"
    res.update({"designation": f"NACA {best}" if quality != "custom" else "custom",
                "nearest_naca": f"NACA {best}", "fit_rms_chord": round(best_rms, 5), "fit_quality": quality})
    return res


def _fit_line(y: np.ndarray, v: np.ndarray):
    A = np.column_stack([np.ones_like(y), y])
    coef, *_ = np.linalg.lstsq(A, v, rcond=None)
    resid = float(np.sqrt(np.mean((A @ coef - v) ** 2)))
    return float(coef[0]), float(coef[1]), resid


def _rot_cols(axes_signs: list[tuple[int, int]]) -> np.ndarray:
    """Rotation R whose rows are the new X,Y,Z expressed in old coordinates."""
    R = np.zeros((3, 3))
    for row, (ax, sgn) in enumerate(axes_signs):
        R[row, ax] = sgn
    return R


# ------------------------------------------------------------------ main entry
def propose_units(mesh: trimesh.Trimesh) -> tuple[float, bool, list[str]]:
    big = float(mesh.extents.max())
    if big < 5.0:
        return 1000.0, True, [f"Largest dimension is {big:g} in file units; looks like METRES. Proposed scale x1000 (to mm)."]
    if big < 25.0:
        return 1.0, True, [f"Largest dimension is only {big:g} units. Could be inches or cm; please confirm the unit scale."]
    if big > 20000.0:
        return 1.0, True, [f"Largest dimension is {big:g} mm (> 20 m). Please confirm the unit scale."]
    return 1.0, False, []


def analyse(mesh_in: trimesh.Trimesh, hint: str | None = None, unit_scale: float | None = None) -> Analysis:
    """Analyse a mesh (any scale/orientation) and propose scale, orientation and parameters.
    If `unit_scale` is given (user override) it replaces the proposal."""
    flags: list[str] = []
    notes: list[str] = []
    prop_scale, need_unit, unit_notes = propose_units(mesh_in)
    scale = unit_scale if unit_scale else prop_scale
    notes += unit_notes
    mesh = mesh_in.copy()
    mesh.apply_scale(scale)

    ext = mesh.extents
    order = list(np.argsort(-ext))               # axes sorted by extent, largest first
    a1, a2, a3 = order
    e1, e2, e3 = ext[a1], ext[a2], ext[a3]

    # ---- classify
    cls, conf = "unknown", "low"
    if e1 < SMALL_PART_MAX_MM:
        cls, conf = "component", "medium"
    elif e1 / e2 >= SPAN_TO_CHORD_MIN and e3 / e2 <= THICK_TO_CHORD_MAX:
        cls = "wing" if e1 / 2 >= WING_MIN_SEMISPAN_MM or e1 >= WING_MIN_SEMISPAN_MM else "horizontal_tail"
        conf = "medium"
        notes.append("Wing vs tail is a size heuristic; confirm or change the part class.")
    elif e1 / e2 >= FUSELAGE_FINENESS_MIN:
        cls, conf = "fuselage", "medium"
    if hint and hint != "auto":
        if hint != cls:
            notes.append(f"User hint '{hint}' overrides detected class '{cls}'.")
        cls, conf = hint, "high"

    params: dict = {"extents_mm": [round(float(x), 3) for x in ext]}
    if cls in ("wing", "horizontal_tail", "vertical_tail", "control_surface"):
        return _lifting(mesh, cls, conf, scale, need_unit, flags, notes, params, (a1, a2, a3))
    if cls == "fuselage":
        return _fuselage(mesh, conf, scale, need_unit, flags, notes, params, order)
    # component / unknown: keep orientation, centre on bbox
    c = mesh.bounds.mean(axis=0)
    params.update({"dimensions_mm": [round(float(x), 3) for x in ext]})
    if cls == "unknown":
        flags.append("UNCLASSIFIED: could not classify; choose a part class.")
    return Analysis(cls, conf, scale, need_unit, np.eye(3).tolist(), (-c).tolist(), params, flags, notes)


def _lifting(mesh, cls, conf, scale, need_unit, flags, notes, params, axes) -> Analysis:
    a1, a2, a3 = axes
    span_ax, chord_ax, thick_ax = a1, a2, a3
    lo, hi = mesh.bounds[0][span_ax], mesh.bounds[1][span_ax]
    span = hi - lo
    d = 0.015 * span

    def chord_at(value):
        loop = _section_loop(mesh, span_ax, value)
        if loop is None:
            raise ValueError("slice missed the mesh")
        return section_geometry(loop, (chord_ax, thick_ax)), loop

    s_lo, _ = chord_at(lo + d)
    s_hi, _ = chord_at(hi - d)
    # root = larger chord end
    if abs(s_lo["chord"] - s_hi["chord"]) < 0.02 * max(s_lo["chord"], s_hi["chord"]):
        root_low = True
        flags.append("ROOT_AMBIGUOUS: both ends have the same chord (rectangular planform); root assumed at the lower end - confirm.")
    else:
        root_low = s_lo["chord"] > s_hi["chord"]
    span_sign = 1 if root_low else -1
    root_sec = s_lo if root_low else s_hi
    # chord direction sign: LE -> TE along chord axis
    le_to_te = root_sec["te"][0] - root_sec["le"][0]
    chord_sign = 1 if le_to_te >= 0 else -1
    R = _rot_cols([(chord_ax, chord_sign), (span_ax, span_sign), (-1, 0)])
    R[2] = np.cross(R[0], R[1])                               # Z = X x Y  (right-handed, up)
    if root_sec["te"][0] != root_sec["te"][0]:
        pass
    # translation: root-section LE to origin (in rotated frame)
    le3 = np.zeros(3)
    le3[chord_ax] = root_sec["le"][0]
    le3[thick_ax] = root_sec["le"][1]
    le3[span_ax] = (lo + d) if root_low else (hi - d)
    # exact root plane is at the span end, not d inside
    le3[span_ax] = lo if root_low else hi
    t = -(R @ le3)

    def place(R_, t_):
        m = mesh.copy()
        m.apply_transform(np.block([[R_, t_[:, None]], [np.zeros((1, 3)), np.ones((1, 1))]]))
        return m

    def measure(m):
        ys = np.array([m.bounds[0][1] + f * np.ptp(m.bounds[:, 1]) for f in STATIONS])
        out = []
        for y in ys:
            loop = _section_loop(m, 1, y)
            sec = section_geometry(loop, (0, 2))
            qc = sec["le"] + 0.25 * (sec["te"] - sec["le"])
            out.append({"y_mm": float(y), "chord_mm": sec["chord"], "le_x_mm": float(sec["le"][0]),
                        "le_z_mm": float(sec["le"][1]), "qc_z_mm": float(qc[1]), "angle_deg": sec["angle_deg"], "sec": sec})
        return out

    m2 = place(R, t)
    rows = measure(m2)
    # pass 2: put the origin exactly on the (fitted) root leading edge, not on a slice 1.5% inside the root
    Y0 = np.array([r["y_mm"] for r in rows])
    x_at0 = _fit_line(Y0, np.array([r["le_x_mm"] for r in rows]))[0]
    z_at0 = _fit_line(Y0, np.array([r["le_z_mm"] for r in rows]))[0]
    t = t - np.array([x_at0, 0.0, z_at0])
    m2 = place(R, t)
    rows = measure(m2)
    Y = np.array([r["y_mm"] for r in rows])
    c0, c1, c_res = _fit_line(Y, np.array([r["chord_mm"] for r in rows]))
    x0, x1, x_res = _fit_line(Y, np.array([r["le_x_mm"] for r in rows]))
    z0, z1, z_res = _fit_line(Y, np.array([r["qc_z_mm"] for r in rows]))
    a0, a1_, a_res = _fit_line(Y, np.array([r["angle_deg"] for r in rows]))
    span_y = float(np.ptp(m2.bounds[:, 1]))
    root_chord, tip_chord = c0, c0 + c1 * span_y
    params.update({
        "span_mm": round(span_y, 2),
        "semispan_mm": round(span_y, 2),
        "root_chord_mm": round(root_chord, 2), "tip_chord_mm": round(tip_chord, 2),
        "taper_ratio": round(tip_chord / root_chord, 4),
        "le_sweep_deg": round(math.degrees(math.atan(x1)), 2),
        "dihedral_deg": round(math.degrees(math.atan(z1)), 2),
        "tip_twist_deg": round(a1_ * span_y, 2),            # tip minus root, nose-up positive
        "mean_aero_chord_mm": round((2 / 3) * root_chord * (1 + (tip_chord / root_chord) + (tip_chord / root_chord) ** 2)
                                    / (1 + tip_chord / root_chord), 2),
        "aspect_ratio_panel": round(span_y / ((root_chord + tip_chord) / 2), 2),
    })
    root_af = fit_airfoil(rows[0]["sec"])
    tip_af = fit_airfoil(rows[-1]["sec"])
    params["root_airfoil"], params["tip_airfoil"] = root_af, tip_af
    params["stations"] = [{"y_mm": round(r["y_mm"], 2), "span_pct": round(100 * (r["y_mm"] - Y.min()) / max(np.ptp(Y), 1e-9), 1),
                           "chord_mm": round(r["chord_mm"], 2), "le_x_mm": round(r["le_x_mm"], 2),
                           "qc_z_mm": round(r["qc_z_mm"], 2), "incidence_deg": round(r["angle_deg"], 2)} for r in rows]
    params["linearity_residual_mm"] = {"chord": round(c_res, 3), "le_x": round(x_res, 3), "qc_z": round(z_res, 3)}
    if max(c_res, x_res, z_res) > 0.005 * span_y:
        flags.append("NONLINEAR_PLANFORM: chord/sweep/dihedral are not linear along the span; reported values are "
                     "linear fits and the station table is more accurate.")
    if root_af["camber_sign"] < 0:
        flags.append("SECTION_INVERTED_OR_LEFT_HAND: the cambered section appears upside-down in the proposed frame. "
                     "This can mean a left-hand panel or an inverted upload; confirm before use.")
    if root_af["fit_quality"] == "custom":
        notes.append("Airfoil does not match a NACA 4-digit section closely; it will be used as extracted coordinates.")
    notes.append("Orientation proposal: root leading edge at the origin, span +Y, chord +X (aft), Z up.")
    rot_is_identity = np.allclose(R, np.eye(3))
    if not rot_is_identity:
        notes.append("Rotation required to reach aircraft axes (will be applied only after you confirm).")
    return Analysis(cls, conf, scale, need_unit, R.tolist(), t.tolist(), params, flags, notes)


def _fuselage(mesh, conf, scale, need_unit, flags, notes, params, order) -> Analysis:
    long_ax = order[0]
    R = {0: np.eye(3),
         1: np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], float),     # new X=y, Y=z, Z=x
         2: np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]], float)}[int(long_ax)]   # new X=z, Y=x, Z=y
    m2 = mesh.copy()
    m2.apply_transform(np.block([[R, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))
    b = m2.bounds
    centre_yz = (b[0][1:] + b[1][1:]) / 2
    t = np.array([-b[0][0], -centre_yz[0], -centre_yz[1]])
    m2.apply_translation(t)
    L = float(np.ptp(m2.bounds[:, 0]))
    stations = []
    for f in (0.02, 0.25, 0.5, 0.75, 0.98):
        x = f * L
        loop = _section_loop(m2, 0, x)
        if loop is None:
            continue
        w, h = np.ptp(loop[:, 1]), np.ptp(loop[:, 2])
        area = abs(0.5 * np.sum(loop[:, 1] * np.roll(loop[:, 2], -1) - np.roll(loop[:, 1], -1) * loop[:, 2]))
        stations.append({"x_mm": round(x, 2), "x_pct": round(f * 100, 1), "width_mm": round(float(w), 2),
                         "height_mm": round(float(h), 2), "area_mm2": round(float(area), 1)})
    mw, mh = float(np.ptp(m2.bounds[:, 1])), float(np.ptp(m2.bounds[:, 2]))
    params.update({"length_mm": round(L, 2), "max_width_mm": round(mw, 2), "max_height_mm": round(mh, 2),
                   "fineness_ratio": round(L / max(math.sqrt(mw * mh), 1e-9), 2), "stations": stations})
    if not np.allclose(R, np.eye(3)):
        flags.append("AXES_PERMUTED: long axis moved to X.")
    flags.append("NOSE_AND_UP_UNDETERMINED: a barrel section does not show which end is the nose or which side is up; "
                 "confirm (flip options will be offered with the full fuselage).")
    notes.append("Fuselage origin: forward end at X=0, centred in Y/Z.")
    return Analysis("fuselage", conf, scale, need_unit, R.tolist(), t.tolist(), params, flags, notes)


def apply_to_mesh(mesh: trimesh.Trimesh, scale: float, R, t) -> trimesh.Trimesh:
    """Apply the confirmed scale + rigid transform (the same math used on the B-rep)."""
    m = mesh.copy()
    m.apply_scale(scale)
    T = np.eye(4)
    T[:3, :3] = np.asarray(R)
    T[:3, 3] = np.asarray(t)
    m.apply_transform(T)
    return m
