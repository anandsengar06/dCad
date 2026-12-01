"""Per-part CNC geometry analysis from a closed triangle mesh in mm. Pure, deterministic and bounded (triangle cap from CNC-CLS-001,
axis-aligned ray casts only, no random sampling).

Everything is measured in the part's box frame (dronecad.dfm.geometry.frame: the axis-aligned box unless an oriented box is clearly
tighter); "X / Y / Z" below are the frame axes, reported back in the aircraft frame with their world vectors.

* Faces: a normal within axis_tolerance_deg of an axis is "along" it; within that of perpendicular it is a wall for that axis;
  neither along nor perpendicular to any axis = free-form (compound angle / double curvature).
* Holes: connected wall faces perpendicular to one axis, joined across concave or flat edges below 45 deg, whose vertices lie on one
  circle (algebraic least-squares fit, rms residual / radius below hole_circle_fit_tolerance_ratio), whose normals point at the
  centre (concave) and that cover >= hole_min_arc_coverage_deg. Through / blind from an axis ray at mid depth in both senses (a hit
  at the end within 0.7 r - a flat or drill-point floor - is a closed end).
* Inside corners: concave mesh edges parallel to an axis. A turn above sharp_corner_min_turn_deg is a sharp corner (radius 0);
  smaller turns are facets of a tessellated fillet whose radius is chord / (2 sin(turn / 2)) with the narrower adjacent facet as
  the chord (exact for the inner facets of a regular tessellation). Edges where one face is a floor reachable along an access
  direction perpendicular to the edge are floor corners (a flat end mill leaves them sharp) and are not flagged.
* Floors and access: faces along an axis direction d that lie below the part's extreme level along d (by recess_tolerance_mm) are
  machined floors reached from d; each connected floor region is tested for visibility with rays along d from its largest
  triangles (hit = undercut: T-slot cutter, extra setup or 5-axis). Blind holes are reached from their open end, through holes from
  a direction already needed (else +axis).
* Plate: every face along or perpendicular to the thinnest axis, <= plate_max_off_axis_area_pct other area, >= 90 % of the cap area
  at the two extreme levels, profile / thickness >= plate_min_profile_to_thickness_ratio. The 2-D profile is the union of the top
  cap triangles (shapely), with inner loops (round ones are holes).
* Turned: dronecad.dfm.geometry.rotational_shape with the CNC-CLS-001 thresholds.
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np
import trimesh

from . import CncError
from dronecad.dfm.geometry import GeoConfig, axis_first_hits, frame, rotational_shape, wall_thickness

AX = "XYZ"
DIR_ORDER = ("+Z", "-Z", "+X", "-X", "+Y", "-Y")


def _r(v, n=3):
    return None if v is None else round(float(v), n)


def dir_of(name: str) -> tuple[int, float]:
    return AX.index(name[1]), (1.0 if name[0] == "+" else -1.0)


def _components(n: int, edges: np.ndarray) -> np.ndarray:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    if n == 0:
        return np.zeros(0, int)
    if len(edges) == 0:
        return np.arange(n)
    g = coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(n, n))
    _, lab = connected_components(g, directed=False)
    return lab


def fit_circle(pts: np.ndarray) -> tuple[np.ndarray, float, float]:
    """Algebraic (Kasa) least-squares circle through 2-D points: (centre, radius, rms residual)."""
    A = np.c_[pts[:, 0], pts[:, 1], np.ones(len(pts))]
    b = -(pts[:, 0] ** 2 + pts[:, 1] ** 2)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    c = np.array([-sol[0] / 2, -sol[1] / 2])
    rr = c @ c - sol[2]
    r = math.sqrt(rr) if rr > 0 else 0.0
    res = float(np.sqrt(np.mean((np.linalg.norm(pts - c, axis=1) - r) ** 2))) if r > 0 else math.inf
    return c, r, res


def arc_coverage_deg(pts: np.ndarray, c: np.ndarray) -> float:
    ang = np.sort(np.degrees(np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])))
    if len(ang) < 2:
        return 0.0
    gaps = np.diff(np.r_[ang, ang[0] + 360.0])
    return float(360.0 - gaps.max())


class Local:
    """The mesh in its box frame (mm) with face classes; to_world() maps points back to the aircraft frame."""

    def __init__(self, mesh: trimesh.Trimesh, tol_deg: float):
        axes, ext, centre = frame(mesh)
        self.axes = np.asarray(axes, float)
        self.centre = np.asarray(centre, float)
        self.obb = not np.allclose(self.axes, np.eye(3))
        v = (np.asarray(mesh.vertices, float) - self.centre) @ self.axes.T
        self.m = trimesh.Trimesh(v, np.asarray(mesh.faces), process=False)
        self.lo, self.hi = self.m.bounds
        self.ext = self.hi - self.lo
        n = self.m.face_normals
        ct, st = math.cos(math.radians(tol_deg)), math.sin(math.radians(tol_deg))
        self.n = n
        self.along = np.abs(n) > ct                          # (F, 3)
        self.perp = np.abs(n) < st                           # (F, 3)
        self.free = ~self.along.any(1) & ~self.perp.any(1)
        self.area = self.m.area_faces
        self.cent = self.m.triangles_center
        self.tris = np.asarray(self.m.triangles, float)
        self.tol_deg = tol_deg

    def to_world(self, p) -> list:
        return [_r(x, 2) for x in (np.asarray(p, float) @ self.axes + self.centre)]

    def world_dir(self, name: str) -> list:
        k, s = dir_of(name)
        return [_r(x, 4) for x in s * self.axes[k]]


# ------------------------------------------------------------------ holes
def find_holes(L: Local, cls) -> tuple[list[dict], np.ndarray, list[dict]]:
    """(holes, boolean mask of hole-wall faces, convex cylinders / bosses)."""
    m = L.m
    adj = m.face_adjacency
    ang = m.face_adjacency_angles
    convex = m.face_adjacency_convex
    used = np.zeros(len(m.faces), bool)
    holes, bosses = [], []
    for k in range(3):
        for mode in ("hole", "boss"):
            cand = L.perp[:, k] & ~used
            ids = np.nonzero(cand)[0]
            if len(ids) < 3:
                continue
            pos = -np.ones(len(m.faces), int)
            pos[ids] = np.arange(len(ids))
            conc_ok = (~convex) if mode == "hole" else convex
            kp = cand[adj[:, 0]] & cand[adj[:, 1]] & (ang < math.radians(45.0)) & (conc_ok | (ang < 1e-6))
            lab = _components(len(ids), pos[adj[kp]])
            uv = [i for i in range(3) if i != k]
            for L_ in np.unique(lab):
                fs = ids[lab == L_]
                if len(fs) < 3 or (mode == "hole" and used[fs].any()):
                    continue
                vids = np.unique(m.faces[fs].ravel())
                P = m.vertices[vids][:, uv]
                c, r, res = fit_circle(P)
                if r <= 0 or res / r > cls.hole_circle_fit_tolerance_ratio:
                    continue
                if arc_coverage_deg(P, c) < cls.hole_min_arc_coverage_deg:
                    continue
                n2 = L.n[fs][:, uv]
                to_c = c - L.cent[fs][:, uv]
                to_c /= np.maximum(np.linalg.norm(to_c, axis=1), 1e-12)[:, None]
                s = float(np.average((n2 * to_c).sum(1), weights=L.area[fs]))
                zk = m.vertices[vids][:, k]
                z0, z1 = float(zk.min()), float(zk.max())
                if mode == "hole" and s > 0.9:
                    used[fs] = True
                    holes.append({"axis": AX[k], "k": k, "centre2": c, "uv": uv, "r": r, "z0": z0, "z1": z1, "faces": fs, "fit_rms_mm": res})
                elif mode == "boss" and s < -0.9:
                    bosses.append({"axis": AX[k], "diameter_mm": _r(2 * r), "length_mm": _r(z1 - z0)})
    # hole floors (flat or drill point) belong to the hole: faces inside the circle at or just beyond a closed end
    for h in holes:
        k, uv = h["k"], h["uv"]
        rad = np.linalg.norm(L.cent[:, uv] - h["centre2"], axis=1)
        z = L.cent[:, k]
        near_end = ((z >= h["z0"] - h["r"] - 0.05) & (z <= h["z0"] + 0.05)) | ((z >= h["z1"] - 0.05) & (z <= h["z1"] + h["r"] + 0.05))
        fl = np.nonzero((rad < h["r"] + 1e-6) & near_end & ~L.perp[:, k])[0]
        used[fl] = True
        h["floor_faces"] = fl
    # through / blind: axis rays from mid depth both ways
    for h in holes:
        k, uv = h["k"], h["uv"]
        mid = np.zeros(3)
        mid[uv[0]], mid[uv[1]] = h["centre2"]
        mid[k] = (h["z0"] + h["z1"]) / 2
        half = (h["z1"] - h["z0"]) / 2
        lim = half + 0.7 * h["r"] + 0.05
        o = mid[None, :]
        plus = float(axis_first_hits(o, k, 1.0, L.tris, 1e-6, 400_000)[0])
        minus = float(axis_first_hits(o, k, -1.0, L.tris, 1e-6, 400_000)[0])
        h["open_plus"], h["open_minus"] = plus > lim, minus > lim
    out = []
    holes.sort(key=lambda h: (h["axis"], round(-h["r"], 3), round(float(h["centre2"][0]), 2), round(float(h["centre2"][1]), 2), round(h["z0"], 2)))
    for i, h in enumerate(holes, 1):
        k = h["k"]
        p0 = np.zeros(3)
        p0[h["uv"][0]], p0[h["uv"][1]] = h["centre2"]
        p0[k] = (h["z0"] + h["z1"]) / 2
        kind = "through" if h["open_plus"] and h["open_minus"] else "blind" if (h["open_plus"] or h["open_minus"]) else "enclosed"
        opens = [d for d, ok in ((f"+{h['axis']}", h["open_plus"]), (f"-{h['axis']}", h["open_minus"])) if ok]
        out.append({"id": f"H{i}", "axis": h["axis"], "diameter_mm": _r(2 * h["r"]), "depth_mm": _r(h["z1"] - h["z0"]), "kind": kind,
                    "open_directions": opens, "centre_local_mm": [_r(x, 2) for x in p0], "location_mm": L.to_world(p0),
                    "fit_rms_mm": _r(h["fit_rms_mm"], 4), "_faces": h["faces"]})
    return out, used, bosses


# ------------------------------------------------------------------ floors, access, undercuts
def floor_regions(L: Local, setups_rule, exclude: np.ndarray) -> dict[str, list[dict]]:
    """Per direction: connected faces along d. 'recessed' regions lie below the extreme level along d; each region gets a visibility
    test along d (rays from its up to 5 largest triangles)."""
    m = L.m
    adj = m.face_adjacency
    out: dict[str, list[dict]] = {}
    for name in DIR_ORDER:
        k, s = dir_of(name)
        sel = (L.n[:, k] * s > math.cos(math.radians(L.tol_deg))) & ~exclude
        ids = np.nonzero(sel)[0]
        regs = []
        if len(ids):
            pos = -np.ones(len(m.faces), int)
            pos[ids] = np.arange(len(ids))
            kp = sel[adj[:, 0]] & sel[adj[:, 1]]
            lab = _components(len(ids), pos[adj[kp]])
            extreme = L.hi[k] if s > 0 else L.lo[k]
            for g in np.unique(lab):
                fs = ids[lab == g]
                level = float(np.average(L.cent[fs][:, k], weights=L.area[fs]))
                depth = abs(extreme - level)
                a = float(L.area[fs].sum())
                big = fs[np.lexsort((fs, -L.area[fs]))][:5]
                origins = L.cent[big] + s * 1e-4 * np.eye(3)[k]
                hits = axis_first_hits(origins, k, s, L.tris, 1e-4, 400_000)
                vis = np.isinf(hits)
                side = []
                if depth > setups_rule.recess_tolerance_mm:     # reachable as a wall by the side of a tool along a perpendicular axis
                    off = L.cent[big] + s * 0.05 * np.eye(3)[k]
                    for d2 in DIR_ORDER:
                        k2, s2 = dir_of(d2)
                        if k2 == k:
                            continue
                        if np.isinf(axis_first_hits(off, k2, s2, L.tris, 1e-4, 400_000)).all():
                            side.append(d2)
                cen = (L.cent[fs] * L.area[fs, None]).sum(0) / max(a, 1e-12)
                P = L.m.vertices[np.unique(m.faces[fs].ravel())]
                uv = [i for i in range(3) if i != k]
                span = P[:, uv].max(0) - P[:, uv].min(0)
                regs.append({"direction": name, "area_mm2": _r(a, 1), "depth_mm": _r(depth, 3), "recessed": depth > setups_rule.recess_tolerance_mm,
                             "visible": bool(vis.all()), "partly_visible": bool(vis.any() and not vis.all()), "side_access": side,
                             "width_mm": _r(float(span.min()), 2),
                             "length_mm": _r(float(span.max()), 2), "centre_local_mm": [_r(x, 2) for x in cen], "location_mm": L.to_world(cen),
                             "_faces": fs})
        regs.sort(key=lambda r: (-r["area_mm2"], r["centre_local_mm"]))
        out[name] = regs
    return out


# ------------------------------------------------------------------ inside corners
def inside_corners(L: Local, cls, hole_faces: np.ndarray, floor_ok: np.ndarray, access_axes: Optional[set] = None) -> list[dict]:
    """Concave edges parallel to an axis (vertical inside corners for a tool along that axis), grouped by their 2-D position, with a
    radius estimate. floor_ok: faces that are floors reachable along a direction perpendicular to the edge (corner allowed sharp)."""
    m = L.m
    adj = m.face_adjacency
    ang = m.face_adjacency_angles
    convex = m.face_adjacency_convex
    ev = m.face_adjacency_edges
    conc = (~convex) & (ang > math.radians(0.5)) & ~hole_faces[adj[:, 0]] & ~hole_faces[adj[:, 1]]
    if not conc.any():
        return []
    # planar patches (for the facet width = chord of a tessellated fillet)
    flat = ang < 1e-5
    plab = _components(len(m.faces), adj[flat])
    P0, P1 = m.vertices[ev[:, 0]], m.vertices[ev[:, 1]]
    d = P1 - P0
    ln = np.linalg.norm(d, axis=1)
    du = d / np.maximum(ln, 1e-12)[:, None]
    ct = math.cos(math.radians(L.tol_deg))
    width_cache: dict[tuple[int, int], float] = {}
    out = []
    for k in range(3):
        if access_axes is not None and k not in access_axes:
            continue
        sel = conc & (np.abs(du[:, k]) > ct)
        idx = np.nonzero(sel)[0]
        if len(idx) == 0:
            continue
        uv = [i for i in range(3) if i != k]
        for e in idx:
            fa, fb = adj[e]
            # floor corner: one face is a reachable floor along a direction perpendicular to the edge
            if (floor_ok[fa] and abs(L.n[fa, k]) < 0.5) or (floor_ok[fb] and abs(L.n[fb, k]) < 0.5):
                continue
            turn = math.degrees(float(ang[e]))
            ws = []
            for f in (fa, fb):
                key = (int(plab[f]), k)
                if key not in width_cache:
                    fs = np.nonzero(plab == plab[f])[0]
                    vv = m.vertices[np.unique(m.faces[fs].ravel())][:, uv]
                    nn = L.n[f][uv]
                    t = np.array([-nn[1], nn[0]])
                    tn = np.linalg.norm(t)
                    width_cache[key] = float(np.ptp(vv @ (t / tn))) if tn > 1e-9 else 0.0
                ws.append(width_cache[key])
            if turn > cls.sharp_corner_min_turn_deg:
                r = 0.0
            else:
                r = min(ws) / (2 * math.sin(math.radians(turn) / 2))
            mid = (P0[e] + P1[e]) / 2
            out.append({"axis": AX[k], "turn_deg": turn, "radius_mm": r, "p2": tuple(np.round(mid[uv], 2)), "z": (min(P0[e][k], P1[e][k]), max(P0[e][k], P1[e][k])),
                        "mid": mid})
    # group by axis and 2-D position (one corner line = one finding)
    groups: dict[tuple, dict] = {}
    for c in out:
        key = (c["axis"], c["p2"])
        g = groups.get(key)
        if g is None:
            groups[key] = {"axis": c["axis"], "radius_mm": c["radius_mm"], "turn_deg": c["turn_deg"], "z0": c["z"][0], "z1": c["z"][1], "mid": c["mid"]}
        else:
            g["radius_mm"] = min(g["radius_mm"], c["radius_mm"])
            g["turn_deg"] = max(g["turn_deg"], c["turn_deg"])
            g["z0"], g["z1"] = min(g["z0"], c["z"][0]), max(g["z1"], c["z"][1])
    res = []
    for (ax, p2), g in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        k = AX.index(ax)
        mid = np.array(g["mid"], float)
        mid[k] = (g["z0"] + g["z1"]) / 2
        res.append({"axis": ax, "radius_mm": _r(g["radius_mm"], 3), "turn_deg": _r(g["turn_deg"], 1), "height_mm": _r(g["z1"] - g["z0"], 2),
                    "sharp": g["turn_deg"] > cls.sharp_corner_min_turn_deg, "location_mm": L.to_world(mid), "centre_local_mm": [_r(x, 2) for x in mid]})
    return res


# ------------------------------------------------------------------ plate profile
def plate_profile(L: Local, k: int) -> dict:
    """2-D profile (shapely Polygon, mm, in the plate frame u, v) from the top cap triangles; inner loops classified round / not."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    uv = [i for i in range(3) if i != k]
    top = np.nonzero((L.n[:, k] > math.cos(math.radians(L.tol_deg))) & (np.abs(L.cent[:, k] - L.hi[k]) < max(0.02 * L.ext[k], 0.05)))[0]
    polys = []
    for f in top:
        t = L.tris[f][:, uv]
        p = Polygon([tuple(np.round(x, 4)) for x in t])
        if p.area > 1e-9:
            polys.append(p)
    if not polys:
        return {"ok": False}
    shape = unary_union(polys).buffer(0)
    shape = shape.simplify(0.001, preserve_topology=True)
    islands = 1
    if shape.geom_type == "MultiPolygon":
        islands = len(shape.geoms)
        shape = max(shape.geoms, key=lambda g: (g.area, g.bounds))
    loops = []
    for ring in shape.interiors:
        pts = np.asarray(ring.coords)[:-1]
        c, r, res = fit_circle(pts) if len(pts) >= 3 else (np.zeros(2), 0.0, math.inf)
        round_ = r > 0 and res / r < 0.03 and arc_coverage_deg(pts, c) > 300
        loops.append({"round": bool(round_), "diameter_mm": _r(2 * r) if round_ else None, "centre_uv_mm": [_r(c[0], 3), _r(c[1], 3)] if round_ else None,
                      "perimeter_mm": _r(ring.length, 2), "area_mm2": _r(Polygon(ring).area, 2)})
    return {"ok": True, "polygon": shape, "uv": uv, "islands": islands, "outer_perimeter_mm": _r(shape.exterior.length, 2), "loops": loops,
            "area_mm2": _r(shape.area, 2)}


# ------------------------------------------------------------------ entry point
def analyse(mesh: trimesh.Trimesh, rules) -> dict:
    """Machinability of one part (cnc.yaml rules). Returns a JSON-able dict plus private '_' entries (local frame, faces)."""
    cls, su = rules.classification, rules.setups
    if len(mesh.faces) == 0:
        raise CncError("CNC_EMPTY_MESH", "The part has no triangles.", "Re-publish the upload / regenerate the design.")
    if len(mesh.faces) > cls.max_analysis_triangles_count:
        raise CncError("CNC_MESH_TOO_LARGE", f"The part has {len(mesh.faces):,} triangles; the CNC analysis handles up to "
                       f"{cls.max_analysis_triangles_count:,} ({cls.rule_id}).", "Machined parts are small: check the part selection, or raise the "
                       "limit in cnc.yaml through the rule approval flow.")
    L = Local(mesh, cls.axis_tolerance_deg)
    wt = bool(mesh.is_watertight)
    vol = float(abs(mesh.volume)) if wt else None
    area = float(mesh.area)
    notes = [] if wt else ["Mesh is not watertight: volume, removal volume and hole ends are unreliable."]
    holes, hole_faces, bosses = find_holes(L, cls)
    floors = floor_regions(L, su, hole_faces)
    total = float(L.area.sum()) or 1.0
    free_pct = 100.0 * float(L.area[L.free & ~hole_faces].sum()) / total
    # plate
    k_t = int(np.argmin(L.ext))
    ct = math.cos(math.radians(cls.axis_tolerance_deg))
    cap = np.abs(L.n[:, k_t]) > ct
    side = L.perp[:, k_t]
    other = float(L.area[~cap & ~side].sum())
    lvl_tol = max(0.02 * L.ext[k_t], 0.05)
    at_lvl = (np.abs(L.cent[:, k_t] - L.lo[k_t]) < lvl_tol) | (np.abs(L.cent[:, k_t] - L.hi[k_t]) < lvl_tol)
    cap_a = float(L.area[cap].sum())
    prof = sorted((float(L.ext[i]) for i in range(3) if i != k_t))
    plate_ok = (L.ext[k_t] > 0 and cap_a > 0.2 * total and float(L.area[cap & at_lvl].sum()) >= 0.9 * cap_a
                and 100.0 * other / total <= cls.plate_max_off_axis_area_pct and prof[0] / L.ext[k_t] >= cls.plate_min_profile_to_thickness_ratio)
    rot = rotational_shape(L.m, np.eye(3), L.ext, (L.lo + L.hi) / 2, cls.axis_tolerance_deg, cls.turned_min_rotational_area_pct,
                           cls.turned_max_cross_section_ratio)
    if plate_ok and (not rot["is_rotational"] or prof[0] / L.ext[k_t] >= 6.0):
        klass = "plate"
        reason = (f"flat plate {prof[1]:.1f} x {prof[0]:.1f} x {L.ext[k_t]:.2f} mm: every face along or across the thickness axis "
                  f"{AX[k_t]} ({100 * other / total:.2f}% other <= {cls.plate_max_off_axis_area_pct:g}%), profile / thickness "
                  f"{prof[0] / L.ext[k_t]:.1f} >= {cls.plate_min_profile_to_thickness_ratio:g}: 2.5D profile cut (router / laser)")
    elif rot["is_rotational"]:
        klass = "turned"
        reason = (f"{rot['rotational_area_pct']:.1f}% of the surface is rotationally symmetric about {AX[rot['axis_index']]} (>= "
                  f"{cls.turned_min_rotational_area_pct:g}%), round cross-section: turned part (lathe)")
    elif free_pct <= cls.prismatic_max_free_form_area_pct:
        klass = "prismatic"
        reason = (f"{100 - free_pct:.1f}% of the surface is along / across the principal axes or on hole walls (free-form "
                  f"{free_pct:.1f}% <= {cls.prismatic_max_free_form_area_pct:g}%): prismatic part for a 3-axis mill")
    else:
        klass = "needs_5axis"
        reason = (f"{free_pct:.1f}% of the surface is free-form / compound-angle (> {cls.prismatic_max_free_form_area_pct:g}%): not "
                  "machinable on a 3-axis mill in a few setups; needs 5-axis machining, a different process or a redesign")
    res = {"class": klass, "class_reason": f"{cls.rule_id}: {reason}", "class_rule_id": cls.rule_id, "class_rule_version": cls.version,
           "frame": {"axes": [[_r(x, 6) for x in row] for row in L.axes], "centre_mm": [_r(x, 3) for x in L.centre], "oriented_box": L.obb,
                     "box_centre_local_mm": [_r(x, 4) for x in (L.lo + L.hi) / 2]},
           "extents_mm": [_r(x, 3) for x in L.ext], "bbox_mm": [_r(v, 2) for v in (*mesh.bounds[0], *mesh.bounds[1])],
           "volume_mm3": _r(vol, 2), "area_mm2": _r(area, 2), "watertight": wt, "triangles": int(len(mesh.faces)),
           "free_form_area_pct": _r(free_pct, 2), "rotational": rot, "holes": [{k: v for k, v in h.items() if not k.startswith("_")} for h in holes],
           "bosses": bosses, "notes": notes, "thickness_axis": AX[k_t]}
    res["_local"], res["_holes"], res["_floors"], res["_hole_faces"] = L, holes, floors, hole_faces
    if klass == "plate":
        pp = plate_profile(L, k_t)
        res["plate"] = {"thickness_mm": _r(L.ext[k_t], 3), "axis": AX[k_t], "profile_mm": [_r(prof[1], 2), _r(prof[0], 2)],
                        "outer_perimeter_mm": pp.get("outer_perimeter_mm"), "loops": pp.get("loops", []), "profile_area_mm2": pp.get("area_mm2"),
                        "islands": pp.get("islands")}
        res["_profile"] = pp
    if klass == "turned":
        res["turned"] = {"axis": AX[rot["axis_index"]], "max_diameter_mm": rot["max_diameter_mm"], "length_mm": rot["length_mm"],
                         "axis_world": rot["axis"] and [_r(x, 4) for x in (np.asarray(rot["axis"]) @ L.axes)]}
    # wall thickness (bounded ray budget, the DFM method)
    try:
        res["wall"] = wall_thickness(mesh, GeoConfig(max_thickness_samples=256, min_thickness_samples=48))
    except Exception as e:  # noqa: BLE001 - measurement failure is reported, never guessed
        res["wall"] = {"min_mm": None, "p10_mm": None, "median_mm": None, "note": f"wall thickness not measured: {type(e).__name__}"}
    return res
