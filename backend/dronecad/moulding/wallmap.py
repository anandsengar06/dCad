"""Wall-thickness map and vent notes of one moulded part. Mesh in mm. Pure and deterministic (fixed area-stratified samples).

Wall map (rule MLD-WALL-INJ / MLD-WALL-FOAM):
* Samples: area-stratified surface points (dronecad.dfm.geometry.stratified_points), at most wall_map_samples_count and at most
  ray_triangle_budget / triangles, never fewer than min_thickness_samples.
* Thickness per sample: the inward ray length (first hit along -normal). The THIN side reads the raw ray (a ray never reads
  thinner than the wall it crosses); the THICK side reads the ray capped by the diameter of the largest empty sphere at its
  midpoint, as dfm.geometry.wall_thickness does (rays running along a wall or through a bulky solid would over-read).
* A sample is THIN when its raw ray is below min_wall_mm, THICK when its capped value is above max_wall_mm. A zone covering at
  least spot_fail_area_pct of the samples is a FAIL, a smaller one a WARN spot (located at its worst samples, at most 5,
  at least 5 % of the part diagonal apart).
* Uniformity = 90th percentile (capped) / 10th percentile (raw) of the wall, against max_wall_variation_ratio (as the DFM check).
* Per triangle (viewer map): the value of the nearest sample to the triangle centre.
What it means: injection - thin = short shot, thick = sink marks and voids, uneven = sink and warp; bead foam (EPP / EPO) -
thin = beads do not fill (below the EPP minimum wall), thick = poor fusion and long cooling, uneven = density and shrink vary.

Vents (rule MLD-VNT-*), NOTES for the toolmaker, not a vent design:
* injection air vents: one per vent_spacing_mm of parting line (at least one) plus one at each weld line (the last places to fill)
* bead-foam steam vents: a vent_spacing_mm grid on each tool half over the projected area of the part
"""
from __future__ import annotations

import math

import numpy as np
import trimesh

from dronecad.dfm.geometry import GeoConfig, first_hits, stratified_points

WHAT = {"injection": {"thin": "short shot (the plastic may not fill it)", "thick": "sink marks and voids", "uneven": "sink and warp"},
        "foam": {"thin": "poor bead fill (below the EPP minimum wall)", "thick": "poor fusion and long cooling", "uneven": "uneven density and shrink"}}


def _r(v, n=3):
    return None if v is None else round(float(v), n) + 0.0          # + 0.0: never print -0


def _spots(pts: np.ndarray, vals: np.ndarray, order: np.ndarray, sep: float, k: int = 5) -> list[dict]:
    """Up to k worst samples (in `order`), at least `sep` apart: the locations a person looks at."""
    out: list[np.ndarray] = []
    rows = []
    for j in order:
        p = pts[j]
        if any(np.linalg.norm(p - q) < sep for q in out):
            continue
        out.append(p)
        rows.append({"location_mm": [_r(v, 1) for v in p], "wall_mm": _r(vals[j], 2)})
        if len(rows) >= k:
            break
    return rows


def wall_map(mesh: trimesh.Trimesh, rule, n_samples: int, cfg: GeoConfig = GeoConfig()) -> tuple[dict, np.ndarray | None, list]:
    """(summary, wall per triangle or None, samples [[x, y, z, wall_mm]]). `rule` is a MldWall."""
    T = len(mesh.faces)
    n = int(min(n_samples, max(cfg.min_thickness_samples, cfg.ray_triangle_budget // max(T, 1))))
    base = {"rule_id": rule.rule_id, "rule_version": rule.version, "min_wall_mm": rule.min_wall_mm, "max_wall_mm": rule.max_wall_mm,
            "max_wall_variation_ratio": rule.max_wall_variation_ratio, "samples": n,
            "method": "inward ray per area-stratified sample; thin side raw ray, thick side sphere-capped (docs/MOULD_READY.md)"}
    pts, idx = stratified_points(mesh, n)
    normals = mesh.face_normals[idx]
    scale = float(np.linalg.norm(mesh.extents)) or 1.0
    t = first_hits(pts, -normals, mesh.triangles, t_min=scale * 1e-7, chunk_elems=cfg.chunk_elems)
    ok = np.isfinite(t) & (t > 1e-3)
    if ok.sum() < max(8, 0.5 * n):
        return {**base, "valid": int(ok.sum()), "status": "unknown", "min_mm": None, "max_mm": None, "p10_mm": None, "median_mm": None,
                "p90_mm": None, "variation_ratio": None, "thin_pct": None, "thick_pct": None, "thin_spots": [], "thick_spots": [],
                "note": "too few inward hits: open or inverted mesh, wall thickness unknown"}, None, []
    from scipy.spatial import cKDTree
    P, N, raw = pts[ok], normals[ok], t[ok]
    cloud = np.vstack([mesh.vertices, mesh.triangles_center, stratified_points(mesh, cfg.cloud_points)[0]])
    dist, _ = cKDTree(cloud).query(P - N * raw[:, None] / 2)
    capped = np.minimum(raw, 2 * dist)
    capped = np.where(capped > 1e-3, capped, raw)
    thin = raw < rule.min_wall_mm - 1e-9
    thick = capped > rule.max_wall_mm + 1e-9
    # the value a person sees at the sample: the raw ray up to the maximum wall (exact for parallel walls), the capped value above it
    # (never below the maximum wall when the raw ray is above it: the sphere cap under-reads next to convex edges)
    shown = np.where(raw <= rule.max_wall_mm, raw, np.maximum(capped, rule.max_wall_mm))
    shown = np.where(thick, capped, shown)
    p10 = float(np.percentile(raw, 10))                            # thin side from the raw rays, thick side from the capped values
    med, p90 = (float(v) for v in np.percentile(capped, [50, 90]))
    sep = 0.05 * scale
    summary = {**base, "valid": int(ok.sum()), "status": "measured", "min_mm": _r(raw.min(), 2), "max_mm": _r(capped.max(), 2),
               "p10_mm": _r(p10, 2), "median_mm": _r(med, 2), "p90_mm": _r(p90, 2), "variation_ratio": _r(p90 / p10, 2) if p10 > 1e-6 else None,
               "thin_pct": _r(100 * thin.mean(), 1), "thick_pct": _r(100 * thick.mean(), 1),
               "thin_spots": _spots(P, shown, np.nonzero(thin)[0][np.argsort(raw[thin], kind="stable")], sep),
               "thick_spots": _spots(P, shown, np.nonzero(thick)[0][np.argsort(-capped[thick], kind="stable")], sep),
               "note": ""}
    _, near = cKDTree(P).query(mesh.triangles_center)
    return summary, np.round(shown[near], 2), [[_r(v, 1) for v in p] + [_r(w, 2)] for p, w in zip(P, shown)]


def wall_findings(w: dict, rule, family: str) -> list[tuple]:
    """(check, status, message, rule, fix, location) tuples, as gating.* returns them."""
    what = WHAT[family]
    if w["status"] != "measured":
        return [("mould.wall_map", "WARN", f"Wall-thickness map not measured: {w['note']}.", rule, "Repair the mesh (closed, outward normals) and re-run.", None)]
    out = []
    for kind, pct, spots, lim, fix in (
            ("thin", w["thin_pct"], w["thin_spots"], f"below the {rule.min_wall_mm:g} mm minimum wall",
             f"Thicken to >= {rule.min_wall_mm:g} mm there (or blunt the edge)."),
            ("thick", w["thick_pct"], w["thick_spots"], f"above the {rule.max_wall_mm:g} mm maximum wall",
             "Core out the thick section to a uniform wall (with ribs for stiffness)." if family == "injection"
             else f"Hollow or split the section to <= {rule.max_wall_mm:g} mm.")):
        if not spots:
            continue
        st = "FAIL" if pct >= rule.spot_fail_area_pct - 1e-9 else "WARN"
        worst = spots[0]
        out.append(("mould.wall_" + kind, st, f"{kind.capitalize()} wall: {pct:g}% of the surface is {lim} (worst {worst['wall_mm']:g} mm, "
                    f"{len(spots)} spot{'s' if len(spots) != 1 else ''} marked): risk of {what[kind]}.", rule, fix, worst["location_mm"]))
    vr = w["variation_ratio"]
    if vr is not None and vr > rule.max_wall_variation_ratio + 1e-9:
        out.append(("mould.wall_uniformity", "WARN", f"Wall varies {vr:g}:1 (90th / 10th percentile {w['p90_mm']:g} / {w['p10_mm']:g} mm), above "
                    f"{rule.max_wall_variation_ratio:g}:1: risk of {what['uneven']}.", rule, "Make the wall more uniform.", None))
    if not out:
        out.append(("mould.wall_map", "PASS", f"Wall {w['min_mm']:g} to {w['max_mm']:g} mm (10th-90th percentile {w['p10_mm']:g}-{w['p90_mm']:g} mm) "
                    f"within {rule.min_wall_mm:g}-{rule.max_wall_mm:g} mm and {rule.max_wall_variation_ratio:g}:1.", rule, "", None))
    return out


def vents(rule, family: str, parting_length_mm: float, projected_area_mm2: float, weld_lines: list[dict]) -> dict:
    """Vent notes for the toolmaker (counts and where), from MLD-VNT-*."""
    if family == "injection":
        n_pl = max(1, math.ceil((parting_length_mm or 0.0) / rule.vent_spacing_mm - 1e-9))
        locs = [w["location_mm"] for w in weld_lines]
        return {"rule_id": rule.rule_id, "rule_version": rule.version, "kind": rule.vent_kind, "parting_line_vents": n_pl,
                "weld_line_vents": len(locs), "count": n_pl + len(locs), "locations_mm": locs, "size_mm": rule.vent_size_mm,
                "note": f"{n_pl} air vent(s) about every {rule.vent_spacing_mm:g} mm along the parting line plus one at each of the "
                        f"{len(locs)} weld line(s) (last places to fill); vent depth {rule.vent_size_mm:g} mm. The toolmaker designs the vents."}
    per = max(1, math.ceil((projected_area_mm2 or 0.0) / (rule.vent_spacing_mm ** 2) - 1e-9))
    return {"rule_id": rule.rule_id, "rule_version": rule.version, "kind": rule.vent_kind, "per_half": per, "count": 2 * per,
            "locations_mm": [], "size_mm": rule.vent_size_mm,
            "note": f"About {per} steam vents on each tool half ({rule.vent_spacing_mm:g} mm grid over the projected area), slot width "
                    f"{rule.vent_size_mm:g} mm, denser in thick sections. The toolmaker designs the vents."}
