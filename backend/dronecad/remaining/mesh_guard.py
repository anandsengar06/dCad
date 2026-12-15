"""Mesh sliver guard for uploaded mesh-based wings (STL / OBJ), rule RMN-MSH-001.

Detects, BEFORE anything is built from the mesh: zero-area and tiny-edge triangles, sliver triangles (height over the longest edge below the rule's
absolute minimum: a long thin loft triangle with a real height is NOT a sliver) and near-zero-thickness regions (the inward ray from sampled faces meets the opposite wall closer than the rule's minimum thickness). Findings carry a
CODE and a location hint (cell centre in the file's axes, the nearest span station and chord fraction, and the triangle ids). `analyse` never changes the mesh;
`repair_preview` only reports what a repair WOULD do (nothing is stored). `apply_repair` (explicit, confirmed by a person) makes a NEW mesh from a copy:
it drops zero-area and tiny-edge triangles and merges identical vertices, nothing else, and it refuses a repair that would open the surface or move
the outline. The caller stores the result as a new upload; the original file is never modified.
Thresholds are in mm of the CONFIRMED geometry: the file's unit scale (proposed by the analysis, or 1.0) converts the file lengths.
"""
from __future__ import annotations

import math

import numpy as np

from . import RemainingError

CELL_DIVISIONS = 12


def _tri_metrics(mesh):
    tri = np.asarray(mesh.triangles, float)                       # (n, 3, 3)
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    e = np.stack([np.linalg.norm(b - c, axis=1), np.linalg.norm(c - a, axis=1), np.linalg.norm(a - b, axis=1)], axis=1)   # edge opposite each vertex
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    longest = e.max(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        altitude = np.where(longest > 0, 2.0 * area / longest, 0.0)
        aspect = np.where(altitude > 0, longest / altitude, np.inf)
        # angles by the law of cosines at each vertex
        def ang(x, y, z):
            cosv = np.clip((y * y + z * z - x * x) / (2 * y * z), -1.0, 1.0)
            return np.degrees(np.arccos(cosv))
        A0, A1, A2 = ang(e[:, 0], e[:, 1], e[:, 2]), ang(e[:, 1], e[:, 2], e[:, 0]), ang(e[:, 2], e[:, 0], e[:, 1])
        min_angle = np.nanmin(np.stack([A0, A1, A2], axis=1), axis=1)
    min_angle = np.where(np.isfinite(min_angle) & (area > 0), min_angle, 0.0)
    return tri, e, area, aspect, min_angle


def analyse(mesh, rules, unit_scale: float = 1.0) -> dict:
    """`rules` = RmnMeshGuard, `mesh` = trimesh.Trimesh in file units, `unit_scale` = mm per file unit. Never modifies the mesh."""
    n = int(len(mesh.faces))
    if n == 0:
        raise RemainingError("MESH_GUARD_EMPTY", "The mesh has no triangles.", "Upload a mesh with at least one closed surface.")
    s = float(unit_scale)
    tri, e, area, aspect, min_angle = _tri_metrics(mesh)
    min_edge_mm = e.min(axis=1) * s
    zero = area <= 1e-18
    tiny = (~zero) & (min_edge_mm < rules.min_edge_length_mm)
    height_mm = np.where(np.isfinite(aspect) & (aspect > 0), e.max(axis=1) / np.where(np.isfinite(aspect) & (aspect > 0), aspect, 1.0), 0.0) * s   # altitude over the longest edge
    sliver = (~zero) & (~tiny) & (height_mm < rules.min_triangle_height_mm)
    flagged_tri = zero | tiny | sliver
    # near-zero thickness: deterministic strided sample, inward ray to the opposite wall
    thin_idx = np.array([], dtype=int)
    thickness_mm = None
    sampled = 0
    unhit = 0
    if rules.min_thickness_mm > 0:
        good = np.where(~zero)[0]
        if len(good):
            step = max(1, len(good) // rules.thickness_sample_count)
            idx = good[::step][: rules.thickness_sample_count]
            sampled = int(len(idx))
            normals = np.asarray(mesh.face_normals, float)[idx]
            centers = tri[idx].mean(axis=1)
            # inward = against the outward normal of a consistently wound closed mesh; an inside-out mesh (negative volume) is flipped
            try:
                flip = bool(mesh.is_watertight and mesh.volume < 0)
            except Exception:  # noqa: BLE001
                flip = False
            direction = normals if flip else -normals
            eps = max(1e-6 * float(np.linalg.norm(mesh.bounds[1] - mesh.bounds[0])), 1e-9)
            try:
                from trimesh.ray.ray_triangle import RayMeshIntersector
                loc, ir, _it = RayMeshIntersector(mesh).intersects_location(centers + direction * eps, direction, multiple_hits=False)
                d = np.full(len(idx), np.nan)
                if len(ir):
                    dist = np.linalg.norm(loc - (centers + direction * eps)[ir], axis=1) + eps
                    d[ir] = dist
                thickness_mm = d * s
                unhit = int(np.isnan(d).sum())
                thin_idx = idx[np.where(np.nan_to_num(thickness_mm, nan=np.inf) < rules.min_thickness_mm)[0]]
            except Exception as ex:  # noqa: BLE001  (a ray failure must not stop the guard; it is reported)
                thickness_mm = None
                unhit = sampled
                thin_note = f"thickness sampling failed: {ex}"
                return _assemble(mesh, rules, n, s, zero, tiny, sliver, thin_idx, sampled, unhit, tri, min_angle, aspect, min_edge_mm, extra_note=thin_note)
    return _assemble(mesh, rules, n, s, zero, tiny, sliver, thin_idx, sampled, unhit, tri, min_angle, aspect, min_edge_mm,
                     thickness_mm=thickness_mm, sample_idx=(idx if rules.min_thickness_mm > 0 and sampled else None))


def _assemble(mesh, rules, n, s, zero, tiny, sliver, thin_idx, sampled, unhit, tri, min_angle, aspect, min_edge_mm, extra_note=None, thickness_mm=None, sample_idx=None):
    flagged = np.where(zero | tiny | sliver)[0]
    pct = 100.0 * len(flagged) / n
    thin_pct = 100.0 * len(thin_idx) / sampled if sampled else 0.0
    lo, hi = np.asarray(mesh.bounds[0], float), np.asarray(mesh.bounds[1], float)
    ext = np.maximum(hi - lo, 1e-12)
    axis = int(np.argmax(ext))                                    # the longest file axis = the span / length of the part
    cell = ext / CELL_DIVISIONS
    cats = {"zero_area": np.where(zero)[0], "tiny_edge": np.where(tiny)[0], "sliver": np.where(sliver)[0], "thin_wall": thin_idx}
    hot: dict[tuple, dict] = {}
    for cat, ids in cats.items():
        for i in ids:
            c = tri[i].mean(axis=0)
            key = (cat,) + tuple(int(v) for v in np.minimum(((c - lo) / cell), CELL_DIVISIONS - 1))
            h = hot.setdefault(key, {"category": cat, "count": 0, "sum": np.zeros(3), "tri_ids": []})
            h["count"] += 1
            h["sum"] += c
            if len(h["tri_ids"]) < 5:
                h["tri_ids"].append(int(i))
    locs = []
    for key, h in sorted(hot.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        c = h["sum"] / h["count"]
        frac = float((c[axis] - lo[axis]) / ext[axis])
        locs.append({"category": h["category"], "count": h["count"], "centre_file_units": [round(float(v), 4) for v in c], "centre_mm": [round(float(v) * s, 3) for v in c],
                     "along_longest_axis": "xyz"[axis], "station_fraction": round(frac, 3), "station_mm": round(float(c[axis] - lo[axis]) * s, 2), "triangle_ids": h["tri_ids"],
                     "hint": f"near {'xyz'[axis]} = {float(c[axis]) * s:.1f} mm ({100 * frac:.0f} % along the {'xyz'[axis]} axis of the file), triangles {', '.join(map(str, h['tri_ids']))}"})
    locs = locs[: rules.max_listed_locations_count]
    fails, warns = [], []
    rid = rules.rule_id
    F: list[dict] = []

    def add(check, status, code, msg, hint=""):
        F.append({"check": f"mesh_guard.{check}", "status": status, "code": code, "message": msg, "hint": hint, "rule_id": rid})
    if zero.any():
        add("zero_area", "FAIL", "MESH_ZERO_AREA_TRIANGLES", f"{int(zero.sum())} zero-area (collapsed) triangle(s) of {n}: the surface has holes in the mesh logic and a solid / volume cannot be trusted. "
            f"First at {next(l['hint'] for l in locs if l['category'] == 'zero_area') if any(l['category'] == 'zero_area' for l in locs) else 'see locations'}.",
            "Repair the mesh in your mesh tool (remove degenerate faces, merge vertices) and upload again; DroneCAD never repairs silently.")
    if pct > rules.fail_flagged_pct:
        add("slivers", "FAIL", "MESH_SLIVERS_FAIL", f"{len(flagged)} of {n} triangles ({pct:.2f} %) are degenerate or sliver triangles (height over the longest edge under {rules.min_triangle_height_mm:g} mm, "
            f"or an edge under {rules.min_edge_length_mm:g} mm); the rule fails above {rules.fail_flagged_pct:g} %.", "Remesh or repair the model in your CAD / mesh tool and upload again.")
    elif len(flagged) and pct > rules.warn_flagged_pct:
        add("slivers", "WARN", "MESH_SLIVERS_WARN", f"{len(flagged)} of {n} triangles ({pct:.2f} %) are degenerate or sliver triangles; the rule warns above {rules.warn_flagged_pct:g} %. Section areas, volume and booleans on this mesh are less reliable near them.",
            "Check the listed locations; repair the mesh and upload again if they matter.")
    elif len(flagged):
        add("slivers", "PASS", "MESH_SLIVERS_FEW", f"{len(flagged)} of {n} triangles ({pct:.3f} %) are sliver / degenerate: below the {rules.warn_flagged_pct:g} % warning level.")
    else:
        add("slivers", "PASS", "MESH_SLIVERS_NONE", f"No degenerate or sliver triangles in {n} triangles.")
    if sampled:
        if len(thin_idx) and thin_pct > rules.fail_flagged_pct:
            add("thin_wall", "FAIL", "MESH_THIN_WALL_FAIL", f"{len(thin_idx)} of {sampled} sampled faces ({thin_pct:.1f} %) have the opposite wall closer than {rules.min_thickness_mm:g} mm: near-zero-thickness regions (a knife-edge trailing edge, an open or collapsed skin).", "Give the edge a real thickness in CAD, or check that the surface is closed.")
        elif len(thin_idx):
            add("thin_wall", "WARN", "MESH_THIN_WALL", f"{len(thin_idx)} of {sampled} sampled faces ({thin_pct:.1f} %) have the opposite wall closer than {rules.min_thickness_mm:g} mm (typically the trailing edge). Printing, moulding and cutting need a real thickness there.",
                "Check the listed locations; give the trailing edge a finite thickness if it is not intended.")
        else:
            add("thin_wall", "PASS", "MESH_THIN_WALL_NONE", f"None of {sampled} sampled faces has the opposite wall closer than {rules.min_thickness_mm:g} mm.")
        if unhit > 0:
            add("thickness_coverage", "WARN", "MESH_THICKNESS_UNMEASURED", f"{unhit} of {sampled} sampled faces had no opposite wall along the inward normal (open mesh or inconsistent normals): their thickness is unknown.",
                "Close the mesh and make the face normals consistent.")
    if extra_note:
        add("thickness_coverage", "WARN", "MESH_THICKNESS_FAILED", extra_note, "Report this mesh if it persists.")
    verdict = "FAIL" if any(f["status"] == "FAIL" for f in F) else "WARN" if any(f["status"] == "WARN" for f in F) else "PASS"
    return {"rule_id": rid, "verdict": verdict, "triangles": n, "unit_scale_mm_per_unit": s, "counts": {"zero_area": int(zero.sum()), "tiny_edge": int(tiny.sum()), "sliver": int(sliver.sum()),
            "flagged_total": int(len(flagged)), "thin_wall_sampled_faces": int(len(thin_idx)), "thin_wall_samples": int(sampled), "thickness_unmeasured": int(unhit)},
            "flagged_pct": round(pct, 4), "thin_wall_pct": round(thin_pct, 3),
            "min_angle_deg": round(float(np.min(min_angle[~zero])) if (~zero).any() else 0.0, 4),
            "thresholds": {"min_triangle_height_mm": rules.min_triangle_height_mm, "min_edge_length_mm": rules.min_edge_length_mm,
                           "min_thickness_mm": rules.min_thickness_mm, "warn_flagged_pct": rules.warn_flagged_pct, "fail_flagged_pct": rules.fail_flagged_pct},
            "locations": locs, "findings": F, "changed_geometry": False}


def repair_preview(mesh, rules, unit_scale: float = 1.0) -> dict:
    """What an explicit repair WOULD do (drop zero-area / tiny-edge triangles, merge identical vertices). Works on a COPY; nothing is stored or applied."""
    m = mesh.copy()
    before = {"triangles": int(len(m.faces)), "watertight": bool(m.is_watertight), "volume": float(m.volume) if m.is_watertight else None}
    tri, e, area, _asp, _ang = _tri_metrics(m)
    drop = (area <= 1e-18) | (e.min(axis=1) * float(unit_scale) < rules.min_edge_length_mm)
    keep = ~drop
    m.update_faces(keep)
    m.merge_vertices()
    m.remove_unreferenced_vertices()
    after = {"triangles": int(len(m.faces)), "watertight": bool(m.is_watertight), "volume": float(m.volume) if m.is_watertight else None}
    dv = None if before["volume"] is None or after["volume"] is None else after["volume"] - before["volume"]
    return {"applied": False, "rule_id": rules.rule_id, "would_remove_triangles": int(drop.sum()), "before": before, "after": after, "volume_change_file_units3": dv,
            "bbox_change_file_units": [round(float(v), 9) for v in (np.asarray(m.bounds) - np.asarray(mesh.bounds)).ravel()] if len(m.faces) else None,
            "note": ("Preview only: nothing was changed or stored. Sliver triangles that are not zero-area are NOT removed (that would change the surface); "
                     "repair the mesh in your mesh tool and upload the new file to use it.")}


MAX_REPAIR_BBOX_MM = 0.01       # a repair may not move the outline by more than this (dropping degenerate triangles moves nothing visible)


def _repair_copy(mesh, rules, unit_scale: float):
    m = mesh.copy()
    tri, e, area, _asp, _ang = _tri_metrics(m)
    drop = (area <= 1e-18) | (e.min(axis=1) * float(unit_scale) < rules.min_edge_length_mm)
    m.update_faces(~drop)
    m.merge_vertices()
    m.remove_unreferenced_vertices()
    return m, drop


def apply_repair(mesh, rules, unit_scale: float = 1.0):
    """The explicit repair: returns (repaired copy, report). Raises RemainingError (nothing changed) when there is nothing to repair, when it would
    open a closed surface, or when it would move the outline. Only zero-area / tiny-edge triangles are dropped; slivers with a real height stay."""
    if len(mesh.faces) == 0:
        raise RemainingError("MESH_GUARD_EMPTY", "The mesh has no triangles.", "Upload a mesh with at least one closed surface.")
    m, drop = _repair_copy(mesh, rules, unit_scale)
    n_drop = int(drop.sum())
    if n_drop == 0:
        raise RemainingError("MESH_REPAIR_NOTHING_TO_DO", "There are no zero-area or tiny-edge triangles to remove, so a repair would change nothing.",
                             "Nothing to do. Slivers with a real height are left alone: remesh in your CAD tool if they matter.", 409)
    if len(m.faces) == 0:
        raise RemainingError("MESH_REPAIR_EMPTY", "Every triangle is degenerate; nothing would be left.", "Upload a different file.", 422)
    wt_before, wt_after = bool(mesh.is_watertight), bool(m.is_watertight)
    if wt_before and not wt_after:
        raise RemainingError("MESH_REPAIR_OPENS_SURFACE", f"Removing {n_drop} triangle(s) would open a closed surface (a hole where they were), so the repair is refused.",
                             "Fix the mesh in your mesh tool (collapse the short edges and keep it closed) and upload it again.", 409)
    s = float(unit_scale)
    moved = float(np.abs((np.asarray(m.bounds) - np.asarray(mesh.bounds))).max()) * s
    if moved > MAX_REPAIR_BBOX_MM:
        raise RemainingError("MESH_REPAIR_MOVES_OUTLINE", f"The repair would move the outline by {moved:.3f} mm (limit {MAX_REPAIR_BBOX_MM:g} mm), so it is refused.",
                             "Repair the mesh in your mesh tool and upload it again.", 409)
    v0 = float(mesh.volume) if wt_before else None
    v1 = float(m.volume) if wt_after else None
    report = {"rule_id": rules.rule_id, "removed_triangles": n_drop, "triangles_before": int(len(mesh.faces)), "triangles_after": int(len(m.faces)),
              "watertight_before": wt_before, "watertight_after": wt_after, "volume_change_file_units3": None if v0 is None or v1 is None else v1 - v0,
              "outline_moved_mm": round(moved, 6), "kept": "Everything else is unchanged: sliver triangles with a real height, all vertex positions, all other faces."}
    return m, report
