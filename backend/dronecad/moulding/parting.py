"""Parting line, core / cavity halves, undercuts with side actions, shut-offs and signed draft per face. Mesh in mm.

Conventions (documented in docs/MOULDING.md):
* The mould opens along the pull axis D (x, y or z). A face whose outward normal points along +D belongs to the "+D half"
  (its steel sits on the +D side of the part and withdraws along +D); -D likewise. Side walls (within the rule's tolerance of
  parallel to D) that sit between both halves belong to the NON-ejection half (the cavity), so the parting line runs along the
  edge where the ejection half meets the rest; for a box ejected downwards that is the bottom edge loop.
* The ejection (core, moving) half is chosen by a rule unless the user picks it: the half holding more RECESSED surface (points
  further than 1% of the part size inside its convex hull: pockets, the inside of a shell) grips the part on opening, so it is
  the core; a tie gives -D.
* Side walls next to only one half go with it (a rib's walls belong to the half that forms the rib); see halves().
* Signed draft of a face = asin(h * n.D) where h = +1/-1 is its half: positive = the steel releases, 0 = a straight wall.
Deterministic: area-stratified fixed samples, sorted outputs, explicit tie-breaks.
"""
from __future__ import annotations

import math

import numpy as np
import trimesh

from dronecad.dfm.geometry import AXES, GeoConfig, axis_first_hits, stratified_points

SIGNS = {"+": 1, "-": -1}


def _r(v, n=3):
    return None if v is None else round(float(v), n) + 0.0          # + 0.0: never print -0


def perp_axes(axis: str) -> tuple[int, int]:
    k = "xyz".index(axis)
    return tuple(i for i in range(3) if i != k)          # (u, v) coordinate indices


def label_regions(mesh: trimesh.Trimesh, mask: np.ndarray) -> np.ndarray:
    """Connected-component label per triangle for the flagged triangles (-1 elsewhere); labels ordered by lowest triangle index."""
    lab = -np.ones(len(mask), dtype=int)
    ids = np.nonzero(mask)[0]
    if len(ids) == 0:
        return lab
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    pos = -np.ones(len(mask), dtype=int)
    pos[ids] = np.arange(len(ids))
    adj = mesh.face_adjacency
    keep = mask[adj[:, 0]] & mask[adj[:, 1]]
    e = pos[adj[keep]]
    g = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(len(ids), len(ids))) if len(e) else coo_matrix((len(ids), len(ids)))
    _, comp = connected_components(g, directed=False)
    # stable relabel: by the smallest triangle index in each component
    first = {}
    for i, c in zip(ids, comp):
        first.setdefault(int(c), int(i))
    order = {c: k for k, c in enumerate(sorted(first, key=lambda c: first[c]))}
    lab[ids] = [order[int(c)] for c in comp]
    return lab


def region_summary(mesh, sel: np.ndarray) -> dict:
    area = mesh.area_faces[sel]
    a = float(area.sum())
    cen = mesh.triangles_center[sel]
    c = (cen * area[:, None]).sum(0) / a if a > 0 else cen.mean(0)
    tri = mesh.triangles[sel].reshape(-1, 3)
    return {"area_mm2": _r(a, 1), "triangles": int(sel.sum()), "centre_mm": [_r(v, 1) for v in c],
            "bbox_mm": [_r(v, 1) for v in (*tri.min(0), *tri.max(0))]}


def recessed_side(mesh: trimesh.Trimesh, d: np.ndarray, n_pts: int = 3000) -> tuple[int, dict]:
    """Ejection-side rule: +1 / -1 for the half holding more recessed surface (see module doc); ties give -1."""
    pts, idx = stratified_points(mesh, n_pts)
    try:
        hull = mesh.convex_hull
        hn, hv = hull.face_normals, hull.triangles[:, 0]
    except Exception:  # noqa: BLE001 - degenerate (flat) meshes have no volume hull
        return -1, {"plus": 0, "minus": 0, "rule": "convex hull unavailable (flat part): -D"}
    tol = 0.01 * (float(np.linalg.norm(mesh.extents)) or 1.0)
    depth = np.full(len(pts), np.inf)
    off = (hn * hv).sum(1)
    for a in range(0, len(pts), 2000):
        depth[a:a + 2000] = (off[None, :] - pts[a:a + 2000] @ hn.T).min(axis=1)
    rec = depth > tol
    nd = mesh.face_normals[idx] @ d
    eps = math.sin(math.radians(0.5))
    plus, minus = int((rec & (nd > eps)).sum()), int((rec & (nd < -eps)).sum())
    side = 1 if plus > minus + max(1, int(0.01 * n_pts)) else -1
    return side, {"plus": plus, "minus": minus, "samples": n_pts,
                  "rule": "the half with more recessed surface (pockets, shell inside) holds the part: ejection side; tie -> -D"}


def halves(mesh, axis: str, eject: int, side_tol_deg: float) -> np.ndarray:
    """Half sign per triangle (+1 / -1). Faces facing along +D / -D belong to that half. A connected patch of side walls goes to
    the half of its neighbours when they all belong to one half (a rib's walls go with its top and root: same steel), otherwise
    (walls between both halves, e.g. the outside of a box or a through hole) to the non-ejection half (-eject), so the parting
    line runs along the walls' ejection-side edge."""
    nd = mesh.face_normals @ AXES[axis]
    eps = math.sin(math.radians(side_tol_deg))
    h = np.where(nd > eps, 1, np.where(nd < -eps, -1, 0)).astype(int)
    side = h == 0
    if side.any():
        lab = label_regions(mesh, side)
        adj = mesh.face_adjacency
        a, b = adj[:, 0], adj[:, 1]
        sel = side[a] ^ side[b]
        sa = np.where(side[a[sel]], a[sel], b[sel])          # the side face of each mixed pair
        nb = np.where(side[a[sel]], b[sel], a[sel])          # its non-side neighbour
        nreg = int(lab.max()) + 1
        plus = np.bincount(lab[sa], weights=(h[nb] > 0).astype(float), minlength=nreg)
        minus = np.bincount(lab[sa], weights=(h[nb] < 0).astype(float), minlength=nreg)
        reg_h = np.where((plus > 0) & (minus == 0), 1, np.where((minus > 0) & (plus == 0), -1, -eject))
        h[side] = reg_h[lab[side]]
    return h


def undercut_fraction(mesh, axis: str, cfg: GeoConfig) -> tuple[np.ndarray, np.ndarray]:
    """As dronecad.dfm.geometry.undercuts, but every sample point is pulled 10 % towards its triangle's centroid, so no sample
    sits exactly on a triangle edge where a neighbouring wall starts (that gave single-triangle false undercuts at rib ends)."""
    from dronecad.dfm.geometry import _points_in_triangles
    d = AXES[axis]
    k = "xyz".index(axis)
    nd = mesh.face_normals @ d
    eps = math.sin(math.radians(0.5))
    frac = np.zeros(len(nd))
    tested = np.zeros(len(nd), dtype=bool)
    scale = float(np.linalg.norm(mesh.extents)) or 1.0
    area = mesh.area_faces
    for sgn in (1.0, -1.0):
        ids = np.nonzero(sgn * nd > eps)[0]
        if len(ids) == 0:
            continue
        if len(ids) > cfg.max_visibility_rays:
            order = np.lexsort((ids, -area[ids]))
            ids = np.sort(ids[order[:cfg.max_visibility_rays]])
            counts = np.ones(len(ids), dtype=int)
        else:
            a = area[ids]
            counts = np.maximum(1, np.floor(a / a.sum() * cfg.max_visibility_rays)).astype(int)
        pts, owner = _points_in_triangles(mesh.triangles[ids], counts)
        c = mesh.triangles_center[ids][owner]
        pts = c + 0.9 * (pts - c)
        hit = np.isfinite(axis_first_hits(pts, k, sgn, mesh.triangles, scale * 1e-6, cfg.chunk_elems))
        frac[ids] = np.bincount(owner, weights=hit.astype(float), minlength=len(ids)) / counts
        tested[ids] = True
    return frac, tested


def _order_loop(edges: np.ndarray) -> list[int] | None:
    """Ordered vertex cycle for a simple closed loop given as an (n,2) edge list; None when not a simple cycle."""
    nb: dict[int, list[int]] = {}
    for a, b in edges:
        nb.setdefault(int(a), []).append(int(b))
        nb.setdefault(int(b), []).append(int(a))
    if any(len(v) != 2 for v in nb.values()):
        return None
    start = min(nb)
    loop, prev, cur = [start], None, start
    while True:
        a, b = sorted(nb[cur])
        nxt = a if a != prev else b
        if nxt == start:
            break
        loop.append(nxt)
        prev, cur = cur, nxt
        if len(loop) > len(nb):
            return None
    return loop if len(loop) == len(nb) else None


def _shoelace(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def parting_line(mesh, axis: str, h: np.ndarray, planar_tol: float) -> dict:
    """Edges where the two halves meet, grouped into loops (outer silhouette + inner shut-off loops)."""
    k = "xyz".index(axis)
    iu, iv = perp_axes(axis)
    adj = mesh.face_adjacency
    cut = h[adj[:, 0]] != h[adj[:, 1]]
    edges = mesh.face_adjacency_edges[cut]
    V = mesh.vertices
    if len(edges) == 0:
        return {"length_mm": 0.0, "edges": 0, "loops": [], "planar": False, "level_mm": None, "level_range_mm": None,
                "segments_mm": [], "edge_vertices": np.zeros((0, 2), int)}
    ln = np.linalg.norm(V[edges[:, 1]] - V[edges[:, 0]], axis=1)
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    nv = len(V)
    g = coo_matrix((np.ones(len(edges)), (edges[:, 0], edges[:, 1])), shape=(nv, nv))
    _, comp = connected_components(g, directed=False)
    ecomp = comp[edges[:, 0]]
    loops = []
    for c in sorted(set(ecomp.tolist()), key=lambda c: int(edges[ecomp == c].min())):
        es = edges[ecomp == c]
        vids = np.unique(es)
        lv = V[vids, k]
        order = _order_loop(es)
        area = None
        poly = None
        if order is not None:
            poly = V[order][:, [iu, iv]]
            area = abs(_shoelace(poly))
        lo, hi = V[vids].min(0), V[vids].max(0)
        loops.append({"length_mm": _r(ln[ecomp == c].sum(), 2), "vertices": int(len(vids)), "level_min_mm": _r(lv.min(), 3),
                      "level_max_mm": _r(lv.max(), 3), "simple": order is not None, "enclosed_area_mm2": _r(area, 1),
                      "centre_mm": [_r(v, 1) for v in (lo + hi) / 2], "bbox_mm": [_r(v, 1) for v in (*lo, *hi)],
                      "_order": order, "_poly": poly})
    # outer = largest enclosed area (non-simple loops last); others inside it are shut-offs (through holes / windows)
    loops.sort(key=lambda L: (-(L["enclosed_area_mm2"] or -1.0), L["centre_mm"]))
    from shapely.geometry import Point, Polygon
    for i, L in enumerate(loops):
        L["id"] = f"PL-{i + 1:02d}"
        L["role"] = "outer"
        if i > 0 and L["_poly"] is not None:
            p = Point(*L["_poly"].mean(0))
            inside = sum(1 for M in loops[:i] if M["_poly"] is not None and len(M["_poly"]) >= 3 and Polygon(M["_poly"]).contains(p))
            L["role"] = "shut_off" if inside % 2 == 1 else "outer"
    allv = np.unique(edges)
    lv = V[allv, k]
    rng = float(lv.max() - lv.min())
    segs = [[_r(v, 2) for v in (*V[a], *V[b])] for a, b in edges[:4000]]
    return {"length_mm": _r(ln.sum(), 2), "edges": int(len(edges)), "loops": loops, "planar": bool(rng <= planar_tol),
            "level_mm": _r(float(np.median(lv)), 3), "level_range_mm": _r(rng, 3), "segments_mm": segs, "edge_vertices": edges}


def side_actions(mesh, axis: str, uc: np.ndarray, cfg: GeoConfig, max_rays: int = 200) -> list[dict]:
    """One proposed side action per connected undercut region: the in-plane direction (perpendicular to the pull) along which the
    region sees the most free space; 'slide' when at least half of its points are free that way (external), else 'lifter'
    (internal undercut: lifter / collapsible core)."""
    lab = label_regions(mesh, uc)
    out = []
    scale = float(np.linalg.norm(mesh.extents)) or 1.0
    iu, iv = perp_axes(axis)
    for L in range(int(lab.max()) + 1 if (lab >= 0).any() else 0):
        sel = lab == L
        ids = np.nonzero(sel)[0]
        if len(ids) > max_rays:
            ids = ids[np.lexsort((ids, -mesh.area_faces[ids]))[:max_rays]]
        pts = mesh.triangles_center[ids] + mesh.face_normals[ids] * scale * 1e-6
        best = None
        for k, sgn, name in ((iu, 1.0, f"+{'xyz'[iu]}"), (iu, -1.0, f"-{'xyz'[iu]}"), (iv, 1.0, f"+{'xyz'[iv]}"), (iv, -1.0, f"-{'xyz'[iv]}")):
            hit = np.isfinite(axis_first_hits(pts, k, sgn, mesh.triangles, scale * 1e-6, cfg.chunk_elems))
            free = float(1.0 - hit.mean())
            if best is None or free > best[1] + 1e-9:
                best = (name, free)
        reg = region_summary(mesh, sel)
        reg.update({"id": f"UC-{L + 1:02d}", "action": "slide" if best[1] >= 0.5 else "lifter", "direction": best[0],
                    "free_pct": _r(100 * best[1], 1)})
        out.append(reg)
    out.sort(key=lambda r: (-r["area_mm2"], r["centre_mm"]))
    for i, r in enumerate(out):
        r["id"] = f"UC-{i + 1:02d}"
    return out


def projected_outline(mesh, axis: str):
    """Shapely (multi)polygon of the part's shadow along the pull axis (union of the triangles facing +D), in (u, v) mm."""
    import shapely
    from shapely.geometry import Polygon
    iu, iv = perp_axes(axis)
    nd = mesh.face_normals @ AXES[axis]
    sel = nd > 1e-9
    if not sel.any():
        sel = nd < -1e-9
    tri = mesh.triangles[sel][:, :, [iu, iv]]
    a2 = np.abs((tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1]) - (tri[:, 2, 0] - tri[:, 0, 0]) * (tri[:, 1, 1] - tri[:, 0, 1]))
    tri = tri[a2 > 1e-10]
    if len(tri) == 0:
        return Polygon()
    polys = shapely.polygons(tri)
    u = shapely.union_all(polys, grid_size=1e-6)
    return u.buffer(0)


def signed_draft(mesh, axis: str, h: np.ndarray) -> np.ndarray:
    nd = mesh.face_normals @ AXES[axis]
    return np.degrees(np.arcsin(np.clip(h * nd, -1.0, 1.0)))


def analyse(mesh, axis: str, eject: str, rules, family: str, finish: str, cfg: GeoConfig = GeoConfig()) -> dict:
    """Parting / undercut / shut-off / draft analysis of one part for a given pull axis. `eject` is '+', '-' or 'auto'."""
    P = rules.parting
    d = AXES[axis]
    eject_info = {"chosen_by": "user"}
    if eject == "auto":
        e, info = recessed_side(mesh, d)
        eject_info = {"chosen_by": "rule", **info}
    else:
        e = SIGNS[eject]
    h = halves(mesh, axis, e, P.side_face_tolerance_deg)
    pl = parting_line(mesh, axis, h, P.planar_tolerance_mm)
    frac, tested = undercut_fraction(mesh, axis, cfg)
    uc = frac >= 0.5
    acts = side_actions(mesh, axis, uc, cfg)
    dr = signed_draft(mesh, axis, h)
    drule = rules.draft_rule(family)
    ej = rules.ejection_rule(family)
    cosmetic = ej.cosmetic_side if ej else "cavity"
    cos_half = -e if cosmetic == "cavity" else e if cosmetic == "core" else 0
    req = np.full(len(h), drule.min_draft_polished_deg)
    if finish == "textured" and cos_half != 0:
        req[h == cos_half] = drule.min_draft_textured_deg
    deficient = (dr < req - 1e-9) & ~uc
    area = mesh.area_faces
    lab = label_regions(mesh, deficient)
    defs = []
    for L in range(int(lab.max()) + 1 if (lab >= 0).any() else 0):
        sel = lab == L
        reg = region_summary(mesh, sel)
        n = mesh.face_normals[sel]
        planar = bool(np.all(n @ n[0] > math.cos(math.radians(0.5))))
        half = int(h[np.nonzero(sel)[0][0]])
        reg.update({"min_draft_deg": _r(dr[sel].min(), 2), "required_deg": _r(req[sel].max(), 2),
                    "half": "core" if half == e else "cavity", "planar": planar,
                    "surface": "textured" if finish == "textured" and half == cos_half else "polished"})
        defs.append(reg)
    defs.sort(key=lambda r: (-r["area_mm2"], r["centre_mm"]))
    for i, r in enumerate(defs):
        r["id"] = f"DR-{i + 1:02d}"
    # shut-offs: inner loops; the walls touching them need the shut-off draft
    shutoffs = []
    for L in pl["loops"]:
        if L["role"] != "shut_off":
            continue
        vs = set(L["_order"] or [])
        touch = np.isin(mesh.faces, np.fromiter(vs, int)).any(axis=1) & (np.abs(dr) < 45)
        mind = float(dr[touch].min()) if touch.any() else None
        outer = pl["loops"][0]
        tol = P.planar_tolerance_mm
        flat = (L["level_max_mm"] - L["level_min_mm"] <= tol and outer["level_max_mm"] - outer["level_min_mm"] <= tol
                and abs(L["level_min_mm"] - outer["level_min_mm"]) <= tol)
        kind = "through_hole_shut_off" if flat else "internal_parting_loop"
        shutoffs.append({"id": L["id"], "kind": kind, "centre_mm": L["centre_mm"], "bbox_mm": L["bbox_mm"],
                         "perimeter_mm": L["length_mm"], "wall_min_draft_deg": _r(mind, 2),
                         "risk": "high" if mind is not None and mind < P.shutoff_min_draft_deg - 1e-9 else "normal"})
    if not pl["planar"] and pl["edges"]:
        shutoffs.append({"id": "PL-STEP", "kind": "stepped_parting_line", "centre_mm": None, "bbox_mm": None,
                         "perimeter_mm": pl["length_mm"], "wall_min_draft_deg": None, "risk": "high",
                         "level_range_mm": pl["level_range_mm"]})
    bins = [(-90, 0), (0, 0.5), (0.5, 1), (1, 2), (2, 3), (3, 90.01)]
    hist = [{"from_deg": a, "to_deg": min(b, 90), "area_mm2": _r(area[(dr >= a) & (dr < b) & ~uc].sum(), 1)} for a, b in bins]
    lv = mesh.vertices @ d
    cls = np.where(uc, 3, np.where(deficient, 2, np.where(h == e, 1, 0))).astype(np.int8)
    return {"axis": axis, "eject": "+" if e > 0 else "-", "eject_info": eject_info, "core_half": "+" if e > 0 else "-",
            "cavity_half": "-" if e > 0 else "+", "cosmetic_side": cosmetic, "finish": finish,
            "draft_rule_id": drule.rule_id, "draft_rule_version": drule.version,
            "required_draft_deg": {"polished": drule.min_draft_polished_deg, "textured": drule.min_draft_textured_deg},
            "parting_line": {k: v for k, v in pl.items() if k not in ("edge_vertices", "loops")},
            "loops": [{k: v for k, v in L.items() if not k.startswith("_")} for L in pl["loops"]],
            "undercut_area_mm2": _r(float((area * frac).sum()), 1), "undercut_estimated": bool((~tested & (np.abs(mesh.face_normals @ d) > math.sin(math.radians(0.5)))).any()),
            "side_actions": acts, "shut_offs": shutoffs, "draft_deficiencies": defs,
            "deficient_area_mm2": _r(area[deficient].sum(), 1), "min_draft_deg": _r(dr[~uc].min() if (~uc).any() else None, 2),
            "draft_histogram": hist, "depth_mm": _r(lv.max() - lv.min(), 3), "level_range_mm": [_r(lv.min(), 3), _r(lv.max(), 3)],
            "_h": h, "_e": e, "_dr": dr, "_req": req, "_uc": uc, "_deficient": deficient, "_class": cls, "_pl": pl}
