"""Per-part geometry measurements for DFM, from a triangle mesh in mm (aircraft frame). Pure and deterministic.

Methods (all bounded in time by fixed sample/ray budgets, no randomness):
* Wall thickness - "shoot inward" ray method with a sphere cap: points are placed on the surface by area-stratified sampling
  (fixed low-discrepancy sequence), a ray is cast from each point against its outward normal; the first hit length is capped by
  the diameter of the largest empty sphere at the ray midpoint (nearest-surface distance x 2). Exact for parallel walls; near
  sharp edges and in bulky solids it is an estimate: min / 10th percentile come from the raw rays (never thinner than the wall
  crossed), median / 90th / max from the capped values (rays running along a wall are cut back).
* Envelope - oriented bounding box (axis-aligned box when it is as tight).
* Flat plate - the faces are either parallel to the thinnest box axis at its two extreme levels or perpendicular to it
  (a 2-D profile extruded through the thickness: profile-cut eligible).
* Tube / rod - the side faces are parallel to the longest axis and their vertices lie on one (rod) or two (tube) radii, and the
  volume matches the annulus.
* Draft along a pull axis - per triangle asin(|n . d|); triangles below a limit are grouped into connected regions with area and
  location.
* Undercut along the pull axis - visibility test: a face that looks along +d (or -d) must see free space along +d (or -d) from its
  centroid; if a ray hits the part it is an undercut for a two-half mould split normal to d.
* Sharp inside corners - concave mesh edges whose dihedral angle exceeds 30 deg (no fillet modelled).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np
import trimesh

AXES = {"x": np.array([1.0, 0.0, 0.0]), "y": np.array([0.0, 1.0, 0.0]), "z": np.array([0.0, 0.0, 1.0])}
AUTO_ORDER = ("z", "y", "x")                # tie-break order for the automatic pull axis


@dataclass(frozen=True)
class GeoConfig:
    max_thickness_samples: int = 512
    min_thickness_samples: int = 48
    ray_triangle_budget: int = 15_000_000   # rays x triangles per thickness pass
    max_visibility_rays: int = 4000         # per pull direction sign
    chunk_elems: int = 400_000              # rays x triangles per vectorised block (memory bound)
    sharp_edge_deg: float = 30.0
    max_regions: int = 10
    cloud_points: int = 20000               # surface points for the inscribed-sphere cap of the wall thickness


def _r(v, n=3):
    return None if v is None else round(float(v), n)


# ------------------------------------------------------------------ ray casting (Moller-Trumbore, vectorised, first hit)
def first_hits(origins: np.ndarray, dirs: np.ndarray, tris: np.ndarray, t_min: float, chunk_elems: int) -> np.ndarray:
    """Distance to the first triangle hit along each ray (inf when none). origins/dirs (R,3), tris (T,3,3)."""
    R, T = len(origins), len(tris)
    out = np.full(R, np.inf)
    if R == 0 or T == 0:
        return out
    v0 = tris[:, 0]
    e1 = tris[:, 1] - v0
    e2 = tris[:, 2] - v0
    step = max(1, chunk_elems // T)
    for a in range(0, R, step):
        o = origins[a:a + step][:, None, :]
        d = dirs[a:a + step][:, None, :]
        p = np.cross(d, e2[None, :, :])
        det = np.einsum("rtk,tk->rt", p, e1)
        ok = np.abs(det) > 1e-12
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        s = o - v0[None, :, :]
        u = np.einsum("rtk,rtk->rt", s, p) * inv
        q = np.cross(s, e1[None, :, :])
        v = np.einsum("rtk,rtk->rt", np.broadcast_to(d, q.shape), q) * inv
        t = np.einsum("tk,rtk->rt", e2, q) * inv
        hit = ok & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > t_min)
        t = np.where(hit, t, np.inf)
        out[a:a + step] = t.min(axis=1)
    return out


def stratified_points(mesh: trimesh.Trimesh, n: int) -> tuple[np.ndarray, np.ndarray]:
    """n surface points spread by area (deterministic R2 low-discrepancy sequence); returns (points, triangle index)."""
    area = mesh.area_faces
    cum = np.cumsum(area)
    total = cum[-1]
    k = np.arange(n, dtype=float)
    idx = np.searchsorted(cum, (k + 0.5) / n * total)
    idx = np.clip(idx, 0, len(area) - 1)
    g = 1.32471795724474602596
    a1, a2 = 1.0 / g, 1.0 / (g * g)
    r1 = (0.5 + a1 * k) % 1.0
    r2 = (0.5 + a2 * k) % 1.0
    fold = r1 + r2 > 1.0
    r1 = np.where(fold, 1.0 - r1, r1)
    r2 = np.where(fold, 1.0 - r2, r2)
    tri = mesh.triangles[idx]
    pts = tri[:, 0] + r1[:, None] * (tri[:, 1] - tri[:, 0]) + r2[:, None] * (tri[:, 2] - tri[:, 0])
    return pts, idx


def wall_thickness(mesh: trimesh.Trimesh, cfg: GeoConfig) -> dict:
    """Local wall per sample point: the inward ray length t, capped by the diameter of the largest sphere centred at the ray
    midpoint (2 x its distance to a dense surface point cloud). The cap removes the over-reads of rays that run along a wall
    or the length of a solid; it never reduces a parallel-wall reading (the cloud lies on the surface, so its distance is never
    below the true distance)."""
    from scipy.spatial import cKDTree
    T = len(mesh.faces)
    n = int(min(cfg.max_thickness_samples, max(cfg.min_thickness_samples, cfg.ray_triangle_budget // max(T, 1))))
    pts, idx = stratified_points(mesh, n)
    normals = mesh.face_normals[idx]
    scale = float(np.linalg.norm(mesh.extents)) or 1.0
    t = first_hits(pts, -normals, mesh.triangles, t_min=scale * 1e-7, chunk_elems=cfg.chunk_elems)
    ok = np.isfinite(t) & (t > 1e-3)
    if not ok.any():
        return {"method": "ray_inward_sphere_capped", "samples": n, "valid": 0, "min_mm": None, "p10_mm": None, "median_mm": None,
                "p90_mm": None, "max_mm": None, "min_location_mm": None, "note": "no inward hit: open or inverted mesh, thickness unknown"}
    cloud = np.vstack([mesh.vertices, mesh.triangles_center, stratified_points(mesh, cfg.cloud_points)[0]])
    mids = pts[ok] - normals[ok] * t[ok, None] / 2
    dist, _ = cKDTree(cloud).query(mids)
    raw = t[ok]
    capped = np.minimum(raw, 2 * dist)
    capped = np.where(capped > 1e-3, capped, raw)
    # thin side from the raw rays (a ray never reads thinner than the wall it crosses; the sphere cap would under-read next to
    # convex edges), thick side from the capped values (rays along a wall or through a bulky solid would over-read)
    lo10 = np.percentile(raw, 10)
    mid, hi90 = np.percentile(capped, [50, 90])
    k = int(np.argmin(raw))
    return {"method": "ray_inward_sphere_capped", "samples": n, "valid": int(ok.sum()), "min_mm": _r(raw.min()), "p10_mm": _r(lo10),
            "median_mm": _r(mid), "p90_mm": _r(hi90), "max_mm": _r(capped.max()),
            "min_location_mm": [_r(v, 1) for v in pts[ok][k]],
            "note": "" if ok.sum() >= 0.8 * n else f"only {int(ok.sum())} of {n} rays found a wall (open mesh or inverted normals)"}


# ------------------------------------------------------------------ box, plate, tube
def frame(mesh: trimesh.Trimesh) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(axes 3x3 rows, extents, centre) of the tightest box; the axis-aligned box is used when it is as tight (stable output)."""
    lo, hi = mesh.bounds
    ext = hi - lo
    aab = (np.eye(3), ext, (lo + hi) / 2)
    try:
        obb = mesh.bounding_box_oriented
        e = np.asarray(obb.primitive.extents, float)
        if np.prod(e) < np.prod(ext) * 0.98:
            Tm = np.asarray(obb.primitive.transform, float)
            return Tm[:3, :3].T.copy(), e, Tm[:3, 3].copy()
    except Exception:  # noqa: BLE001 - degenerate (flat) meshes: keep the axis-aligned box
        pass
    return aab


def plate_shape(mesh, axes, ext) -> dict:
    k = int(np.argmin(ext))
    t_ax = axes[k]
    thick = float(ext[k])
    others = sorted(float(v) for i, v in enumerate(ext) if i != k)
    nd = np.abs(mesh.face_normals @ t_ax)
    area = mesh.area_faces
    total = float(area.sum()) or 1.0
    cap = nd > math.cos(math.radians(2))
    side = nd < math.sin(math.radians(2))
    proj = mesh.triangles_center @ t_ax
    vproj = mesh.vertices @ t_ax
    lo, hi = vproj.min(), vproj.max()
    tol = max(0.02 * thick, 0.05)
    at_level = (np.abs(proj - lo) < tol) | (np.abs(proj - hi) < tol)
    cap_area = float(area[cap].sum())
    cap_lvl = float(area[cap & at_level].sum())
    other = float(area[~cap & ~side].sum())
    ok = (cap_area > 0.2 * total and cap_lvl >= 0.99 * cap_area and other <= 0.01 * total
          and thick > 0 and others[0] / thick >= 3.0)
    return {"is_plate": bool(ok), "thickness_mm": _r(thick), "profile_mm": [_r(others[1]), _r(others[0])],
            "cap_area_pct": _r(100 * cap_area / total, 1), "off_axis_area_pct": _r(100 * other / total, 2),
            "thickness_axis": [_r(v, 4) for v in t_ax]}


def tube_shape(mesh, axes, ext, centre) -> dict:
    k = int(np.argmax(ext))
    a = axes[k]
    L = float(ext[k])
    cross = [float(v) for i, v in enumerate(ext) if i != k]
    res = {"is_tube": False, "kind": None, "od_mm": None, "id_mm": None, "wall_mm": None, "length_mm": _r(L),
           "axis": [_r(v, 4) for v in a]}
    if max(cross) <= 0 or L / max(cross) < 3.0 or abs(cross[0] - cross[1]) > 0.03 * max(cross):
        return res
    nd = np.abs(mesh.face_normals @ a)
    area = mesh.area_faces
    side = nd < math.sin(math.radians(3))
    if area[side].sum() < 0.8 * area.sum():
        return res
    vids = np.unique(mesh.faces[side].ravel())
    if len(vids) < 3:                                 # no side faces (zero-area / degenerate mesh): not a tube
        return res
    rel = mesh.vertices[vids] - centre
    radial = rel - np.outer(rel @ a, a)
    r = np.linalg.norm(radial, axis=1)
    R = float(r.max())
    if R <= 0 or abs(2 * R - max(cross)) > 0.03 * max(cross):
        return res
    if r.max() - r.min() <= 0.01 * R:                 # every side vertex on one radius: rod
        ri = 0.0
    else:                                             # two radius clusters split at the midpoint: tube (thin skins too)
        outer = r >= (r.max() + r.min()) / 2
        inner_r = r[~outer]
        ri = float(np.median(inner_r))
        if r[outer].min() < 0.99 * R or inner_r.min() < 0.99 * ri or inner_r.max() > 1.01 * ri or ri <= 0:
            return res
    if mesh.is_watertight and mesh.volume > 0:
        ideal = math.pi * (R * R - ri * ri) * L
        if abs(mesh.volume - ideal) > 0.06 * mesh.volume:
            return res
    res.update({"is_tube": True, "kind": "tube" if ri > 0 else "rod", "od_mm": _r(2 * R), "id_mm": _r(2 * ri),
                "wall_mm": _r(R - ri) if ri > 0 else _r(R)})
    return res


def rotational_shape(mesh, axes, ext, centre, tol_deg: float = 2.0, min_area_pct: float = 92.0, max_cross_ratio: float = 1.05,
                     min_curved_pct: float = 20.0) -> dict:
    """Surface of revolution about one box axis (turned part): the two cross-section extents are equal within `max_cross_ratio`
    and >= `min_area_pct` of the area has normals in the plane through the axis. Per triangle the radial direction is the
    bisector of its two angularly most separated vertices (exact for tessellated cylinders and cones); faces normal to the axis
    (shoulders, end faces) count as rotational. At least `min_curved_pct` of the area must be curved (normals along no box axis), so
    square and other polygon bars are not turned parts. Returns axis, max diameter, length and the rotational area share."""
    res = {"is_rotational": False, "axis": None, "axis_index": None, "max_diameter_mm": None, "length_mm": None, "rotational_area_pct": 0.0}
    area = mesh.area_faces
    total = float(area.sum()) or 1.0
    best = None
    for k in range(3):
        cross = [float(ext[i]) for i in range(3) if i != k]
        if min(cross) <= 0 or max(cross) / min(cross) > max_cross_ratio:
            continue
        a = axes[k] / np.linalg.norm(axes[k])
        rel = mesh.vertices - centre
        radial = rel - np.outer(rel @ a, a)
        rn = np.linalg.norm(radial, axis=1)
        R = float(rn.max())
        if R <= 0:
            continue
        unit = np.where(rn[:, None] > 1e-9 * R, radial / np.maximum(rn, 1e-12)[:, None], 0.0)
        u = unit[mesh.faces]                                              # (F, 3, 3) unit radial per vertex
        d01, d02, d12 = (u[:, 0] * u[:, 1]).sum(1), (u[:, 0] * u[:, 2]).sum(1), (u[:, 1] * u[:, 2]).sum(1)
        pair = np.argmin(np.stack([d01, d02, d12], 1), axis=1)
        i0 = np.array([0, 0, 1])[pair]
        i1 = np.array([1, 2, 2])[pair]
        idx = np.arange(len(mesh.faces))
        mid = u[idx, i0] + u[idx, i1]
        mn = np.linalg.norm(mid, axis=1)
        mid = mid / np.maximum(mn, 1e-12)[:, None]
        t = np.cross(np.broadcast_to(a, mid.shape), mid)
        n = mesh.face_normals
        along = np.abs(n @ a) > math.cos(math.radians(tol_deg))
        ok = along | ((mn > 1e-9) & (np.abs((n * t).sum(1)) < math.sin(math.radians(tol_deg))))
        pct = 100.0 * float(area[ok].sum()) / total
        aligned = (np.abs(n @ np.asarray(axes, float).T) > math.cos(math.radians(tol_deg))).any(1)
        curved = 100.0 * float(area[ok & ~aligned].sum()) / total
        if curved < min_curved_pct:
            pct = min(pct, curved)
        if best is None or pct > best[0]:
            best = (pct, k, a, R)
    if best is None:
        return res
    pct, k, a, R = best
    res.update({"axis": [_r(v, 4) for v in a], "axis_index": int(k), "max_diameter_mm": _r(2 * R), "length_mm": _r(ext[k]),
                "rotational_area_pct": _r(pct, 2), "is_rotational": bool(pct >= min_area_pct)})
    return res


# ------------------------------------------------------------------ draft, undercut, sharp corners
def _regions(mesh, mask: np.ndarray, values: np.ndarray, cfg: GeoConfig) -> list[dict]:
    """Connected regions of flagged triangles: area, min value, area-weighted centre, bbox; largest first."""
    ids = np.nonzero(mask)[0]
    if len(ids) == 0:
        return []
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    pos = -np.ones(len(mask), dtype=int)
    pos[ids] = np.arange(len(ids))
    adj = mesh.face_adjacency
    keep = mask[adj[:, 0]] & mask[adj[:, 1]]
    e = pos[adj[keep]]
    g = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(len(ids), len(ids))) if len(e) else coo_matrix((len(ids), len(ids)))
    _, lab = connected_components(g, directed=False)
    area = mesh.area_faces[ids]
    cen = mesh.triangles_center[ids]
    out = []
    for L in np.unique(lab):
        sel = lab == L
        a = float(area[sel].sum())
        c = (cen[sel] * area[sel, None]).sum(0) / a if a > 0 else cen[sel].mean(0)
        tri = mesh.triangles[ids[sel]].reshape(-1, 3)
        out.append({"area_mm2": _r(a, 1), "min_value": _r(values[ids[sel]].min(), 2), "triangles": int(sel.sum()),
                    "centre_mm": [_r(v, 1) for v in c], "bbox_mm": [_r(v, 1) for v in (*tri.min(0), *tri.max(0))]})
    out.sort(key=lambda r: (-r["area_mm2"], r["centre_mm"]))
    return out[:cfg.max_regions]


def draft_angles_deg(mesh, d: np.ndarray) -> np.ndarray:
    return np.degrees(np.arcsin(np.clip(np.abs(mesh.face_normals @ d), 0.0, 1.0)))


def axis_first_hits(origins: np.ndarray, k: int, sign: float, tris: np.ndarray, t_min: float, chunk_elems: int) -> np.ndarray:
    """first_hits for rays parallel to coordinate axis k (direction sign * e_k), accelerated by a uniform 2-D grid over the
    two other coordinates (only triangles whose projected box covers the ray's cell are tested). Same results as first_hits."""
    R, T = len(origins), len(tris)
    out = np.full(R, np.inf)
    if R == 0 or T == 0:
        return out
    uv = [i for i in range(3) if i != k]
    P = tris[:, :, uv]
    lo, hi = P.min(axis=1), P.max(axis=1)
    gmin, gmax = lo.min(axis=0), hi.max(axis=0)
    G = int(np.clip(np.sqrt(T), 1, 256))
    cell = np.where(gmax - gmin > 0, (gmax - gmin) / G, 1.0)
    i0 = np.clip(np.floor((lo - gmin) / cell).astype(int), 0, G - 1)
    i1 = np.clip(np.floor((hi - gmin) / cell).astype(int), 0, G - 1)
    nx, ny = i1[:, 0] - i0[:, 0] + 1, i1[:, 1] - i0[:, 1] + 1
    cnt = nx * ny
    tri_rep = np.repeat(np.arange(T), cnt)
    offs = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    ny_rep = np.repeat(ny, cnt)
    keys = (np.repeat(i0[:, 0], cnt) + offs // ny_rep) * G + np.repeat(i0[:, 1], cnt) + offs % ny_rep
    order = np.lexsort((tri_rep, keys))
    keys, tri_rep = keys[order], tri_rep[order]
    ruv = origins[:, uv]
    inside = np.all((ruv >= gmin - 1e-9) & (ruv <= gmax + 1e-9), axis=1)
    rc = np.clip(np.floor((ruv - gmin) / cell).astype(int), 0, G - 1)
    rkey = rc[:, 0] * G + rc[:, 1]
    d = np.zeros(3)
    d[k] = sign
    ids = np.nonzero(inside)[0]
    if len(ids) == 0:
        return out
    ukeys, inv = np.unique(rkey[ids], return_inverse=True)
    starts = np.searchsorted(keys, ukeys, side="left")
    stops = np.searchsorted(keys, ukeys, side="right")
    # every (ray, candidate triangle) pair at once instead of one Python call per grid cell; the arithmetic per pair is the same
    # as first_hits (same operations in the same order), so the distances are bit-identical (tests/test_dfm_raycast_speed.py)
    v0 = tris[:, 0]
    e1 = tris[:, 1] - v0
    e2 = tris[:, 2] - v0
    ncand = (stops - starts)[inv]
    pos = 0
    budget = max(1, int(chunk_elems))
    while pos < len(ids):                                   # blocks of rays whose pair count stays within the memory budget
        c = np.cumsum(ncand[pos:])
        end = pos + max(1, int(np.searchsorted(c, budget, side="right")))
        r_ids, n_c = ids[pos:end], ncand[pos:end]
        st = starts[inv[pos:end]]
        npair = int(n_c.sum())
        if npair:
            ray_of = np.repeat(np.arange(len(r_ids)), n_c)
            off = np.arange(npair) - np.repeat(np.cumsum(n_c) - n_c, n_c)
            tri = tri_rep[np.repeat(st, n_c) + off]
            o = origins[r_ids][ray_of]
            dd = np.broadcast_to(d, o.shape)
            E1, E2, V0 = e1[tri], e2[tri], v0[tri]
            p = np.cross(dd, E2)
            det = np.einsum("rk,rk->r", p, E1)
            ok = np.abs(det) > 1e-12
            iv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
            sv = o - V0
            u = np.einsum("rk,rk->r", sv, p) * iv
            q = np.cross(sv, E1)
            v = np.einsum("rk,rk->r", dd, q) * iv
            t = np.einsum("rk,rk->r", E2, q) * iv
            hit = ok & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > t_min)
            t = np.where(hit, t, np.inf)
            best = np.full(len(r_ids), np.inf)
            np.minimum.at(best, ray_of, t)
            out[r_ids] = best
        pos = end
    return out


def _points_in_triangles(tris: np.ndarray, counts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """counts[i] points inside triangle i (R2 low-discrepancy, deterministic); returns (points, owner index)."""
    owner = np.repeat(np.arange(len(tris)), counts)
    k = (np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts)).astype(float)
    g = 1.32471795724474602596
    r1 = (0.5 + k / g) % 1.0
    r2 = (0.5 + k / (g * g)) % 1.0
    fold = r1 + r2 > 1.0
    r1, r2 = np.where(fold, 1.0 - r1, r1), np.where(fold, 1.0 - r2, r2)
    t = tris[owner]
    return t[:, 0] + r1[:, None] * (t[:, 1] - t[:, 0]) + r2[:, None] * (t[:, 2] - t[:, 0]), owner


def undercuts(mesh, axis: str, cfg: GeoConfig) -> tuple[np.ndarray, np.ndarray]:
    """Occluded fraction per triangle for a two-half mould split normal to the pull axis: a face looking along +d (or -d) must
    see free space along +d (or -d). Area-stratified sample points per facing triangle (at least one each, up to
    cfg.max_visibility_rays per sign); returns (fraction 0..1 per triangle, tested mask)."""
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
        if len(ids) > cfg.max_visibility_rays:                    # too many faces: the largest ones, index as tie-break
            order = np.lexsort((ids, -area[ids]))
            ids = np.sort(ids[order[:cfg.max_visibility_rays]])
            counts = np.ones(len(ids), dtype=int)
        else:
            a = area[ids]
            counts = np.maximum(1, np.floor(a / a.sum() * cfg.max_visibility_rays)).astype(int)
        pts, owner = _points_in_triangles(mesh.triangles[ids], counts)
        # pull every sample 10 % towards its triangle's centroid: the first R2 sample of a triangle lies exactly on its v1-v2 edge,
        # and a ray from an edge where a step wall starts grazes the neighbouring face's edge (a false undercut of the whole
        # triangle at rib ends / steps; seen on a real customer file)
        c = mesh.triangles_center[ids][owner]
        pts = c + 0.9 * (pts - c)
        hit = np.isfinite(axis_first_hits(pts, k, sgn, mesh.triangles, scale * 1e-6, cfg.chunk_elems))
        occl = np.bincount(owner, weights=hit.astype(float), minlength=len(ids))
        frac[ids] = occl / counts
        tested[ids] = True
    return frac, tested


def pull_report(mesh, axis: str, draft_limits: list[float], cfg: GeoConfig) -> dict:
    d = AXES[axis]
    dr = draft_angles_deg(mesh, d)
    area = mesh.area_faces
    total = float(area.sum()) or 1.0
    frac, tested = undercuts(mesh, axis, cfg)
    nd = mesh.face_normals @ d
    facing = np.abs(nd) > math.sin(math.radians(0.5))
    tested_area = float(area[tested].sum())
    est = bool(tested_area < float(area[facing].sum()) * (1 - 1e-9))
    uc_area = float((area * frac).sum())
    if est and tested_area > 0:
        uc_area *= float(area[facing].sum()) / tested_area
    uc = frac >= 0.5
    lim = max(draft_limits) if draft_limits else 0.0
    low_by_limit = {f"{v:g}": _r(float(area[dr < v - 1e-9].sum()), 1) for v in sorted(set(draft_limits))}
    return {"axis": axis, "min_draft_deg": _r(dr.min(), 2), "low_draft_area_mm2": low_by_limit,
            "low_draft_regions": _regions(mesh, dr < lim - 1e-9, dr, cfg) if lim > 0 else [], "low_draft_limit_deg": lim,
            "undercut_area_mm2": _r(uc_area, 1), "undercut_area_pct": _r(100 * uc_area / total, 2), "undercut_estimated": est,
            "undercut_regions": _regions(mesh, uc, dr, cfg)}


def sharp_inside_corners(mesh, cfg: GeoConfig) -> dict:
    try:
        ang = mesh.face_adjacency_angles
        convex = mesh.face_adjacency_convex
    except Exception:  # noqa: BLE001
        return {"count": None, "length_mm": None, "locations_mm": []}
    sel = (ang > math.radians(cfg.sharp_edge_deg)) & ~convex
    e = mesh.face_adjacency_edges[sel]
    if len(e) == 0:
        return {"count": 0, "length_mm": 0.0, "locations_mm": []}
    p = mesh.vertices[e]
    ln = np.linalg.norm(p[:, 1] - p[:, 0], axis=1)
    mid = p.mean(axis=1)
    order = np.lexsort((mid[:, 2], mid[:, 1], mid[:, 0], -ln))
    return {"count": int(len(e)), "length_mm": _r(ln.sum(), 1), "locations_mm": [[_r(v, 1) for v in mid[i]] for i in order[:cfg.max_regions]]}


def shape_key(mesh: trimesh.Trimesh, grid_mm: float = 0.05) -> str:
    """Hash of the vertex set relative to the bounding-box corner, snapped to `grid_mm`: identical for translated copies of a part,
    different for the mirror image of a chiral part (which needs its own tool or a family mould)."""
    import hashlib
    if not len(mesh.vertices):
        return ""
    v = np.round((np.asarray(mesh.vertices, float) - mesh.bounds[0]) / grid_mm).astype(np.int64)
    v = v[np.lexsort(v.T[::-1])]
    return hashlib.sha256(v.tobytes() + str(len(mesh.faces)).encode()).hexdigest()[:16]


# ------------------------------------------------------------------ entry point
@dataclass
class PartGeometry:
    triangles: int
    watertight: bool
    volume_cm3: float | None
    area_dm2: float
    bbox_mm: list
    extents_mm: list                  # box extents, largest first
    wall: dict
    plate: dict
    tube: dict
    uniform_thickness: bool
    rotational: dict                  # surface of revolution (turned part), dronecad.dfm.geometry.rotational_shape
    pull: dict                        # chosen pull report
    pull_axis: str
    pull_candidates: list = field(default_factory=list)
    sharp_corners: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)
    shape_key: str = ""               # translation-invariant shape hash: equal only for congruent copies (a mirror copy differs)

    def to_dict(self) -> dict:
        return asdict(self)


def analyse(mesh: trimesh.Trimesh, pull: str = "auto", draft_limits: list[float] | None = None, cfg: GeoConfig = GeoConfig()) -> PartGeometry:
    """Measure one part. `pull` is 'auto' (the axis with the least undercut, then least low-draft area; z, y, x on ties) or x/y/z."""
    if pull not in ("auto", *AXES):
        raise ValueError(f"pull must be auto, x, y or z (got {pull!r})")
    draft_limits = [float(v) for v in (draft_limits or []) if v > 0]
    notes = []
    axes, ext, centre = frame(mesh)
    wt = mesh.is_watertight
    if not wt:
        notes.append("Mesh is not watertight: volume, wall thickness and undercut results are unreliable.")
    vol = float(mesh.volume) if wt else None
    wall = wall_thickness(mesh, cfg)
    plate = plate_shape(mesh, axes, ext)
    tube = tube_shape(mesh, axes, ext, centre)
    rot = rotational_shape(mesh, axes, ext, centre)
    if plate["is_plate"]:
        wall = {**wall, "plate_thickness_mm": plate["thickness_mm"]}
    if tube["is_tube"]:
        wall = {**wall, "tube_wall_mm": tube["wall_mm"]}
    uniform = bool(wall["p10_mm"] and wall["p90_mm"] and wall["p90_mm"] <= 1.15 * wall["p10_mm"])
    cands = [pull_report(mesh, ax, draft_limits, cfg) for ax in (AUTO_ORDER if pull == "auto" else (pull,))]
    key = lambda r: (round(r["undercut_area_mm2"], 0), round(max([0.0, *r["low_draft_area_mm2"].values()]), 0))
    chosen = min(cands, key=key) if pull == "auto" else cands[0]
    summary = [{"axis": c["axis"], "undercut_area_mm2": c["undercut_area_mm2"], "low_draft_area_mm2": c["low_draft_area_mm2"],
                "min_draft_deg": c["min_draft_deg"]} for c in cands]
    lo, hi = mesh.bounds
    return PartGeometry(triangles=int(len(mesh.faces)), watertight=bool(wt), volume_cm3=None if vol is None else _r(vol / 1000, 4),
                        area_dm2=_r(mesh.area / 1e4, 4), bbox_mm=[_r(v, 2) for v in (*lo, *hi)],
                        extents_mm=[_r(v, 2) for v in sorted(ext, reverse=True)], wall=wall, plate=plate, tube=tube,
                        uniform_thickness=uniform, rotational=rot, pull=chosen, pull_axis=chosen["axis"], pull_candidates=summary,
                        sharp_corners=sharp_inside_corners(mesh, cfg), notes=notes, shape_key=shape_key(mesh))
