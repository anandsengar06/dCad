"""Print orientation scoring and plate layout. Deterministic; the reason for every choice is recorded.

Candidates: 6 build directions x 2 yaws (axis-aligned). Ranking (lexicographic):
  1. fits the build volume (minus margins)
  2. for structural parts: do not build along the span (layers would be weakest in bending)
  3. least estimated support volume, then least overhang area
  4. largest bed contact area, then candidate index (tie-break)
"""
from __future__ import annotations

import math

import numpy as np
import trimesh

SUPPORT_AREA_FRACTION = 0.01          # overhang above 1% of surface area -> "supports needed"
FLAT_TOL_MM = 0.3                     # a nearly flat face this close to the bed counts as bed contact
NEAR_FLAT_NZ = -0.95                  # normal z for "nearly flat, facing down"
BRIDGE_NZ = -0.99                     # flat downward faces away from the bed are bridges, not overhangs
BRIDGE_WEIGHT = 0.1                   # bridges cost far less than real overhangs when ranking
MIN_CONTACT_FRACTION = 0.10           # stable if contact >= 10% of the footprint (else the part tips / lifts)

_UPS = [(0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0)]
_UP_NAMES = ["+Z", "-Z", "+X", "-X", "+Y(span)", "-Y(span)"]


def _face_nodes(face):
    """Triangulation nodes (n x 3, world coordinates) and triangles of one face, or None when it has no triangulation."""
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location
    loc = TopLoc_Location()
    poly = BRep_Tool.Triangulation_s(face.wrapped, loc)
    if poly is None:
        return None
    tr = loc.Transformation()
    nodes = np.array([(q.X(), q.Y(), q.Z()) for q in (poly.Node(i).Transformed(tr) for i in range(1, poly.NbNodes() + 1))], float).reshape(-1, 3)
    return nodes, poly


def _loose_bbox(face):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    BRepBndLib.Add_s(face.wrapped, b, False)                  # from the geometry (control points), never from the triangulation
    return np.array(b.Get(), float)


def tessellate(shape, tol: float = 0.05, angular: float = 0.1, absolute: bool = False) -> trimesh.Trimesh:
    """Triangle mesh of a shape, with every face's triangulation checked against the face's own geometry.

    cadquery's Shape.tessellate()/mesh() meshes with a RELATIVE deflection and reuses any triangulation already stored on the
    faces. On a near-degenerate sliver face (a 0.001 mm2 face left where a hatch-frame pilot hole grazes an inner skin) OCC's
    relative mode returns nodes that are not on the face (at the origin, or uninitialised memory: one run gave a bbox of
    +/-3082 mm for a 326 mm wing segment, another made S01 look 605 mm long). That garbage fed BoundingBox(), the build-volume
    check, the balance extents and the exported STL/GLB. Normal faces are meshed exactly as before (so geometry derived from
    the mesh does not change); a face whose nodes fall outside its own geometric bounds is re-meshed alone with an ABSOLUTE
    deflection, which meshes it correctly. A face that still cannot be meshed sanely is left out (it is a sliver; the guard
    check_mesh_matches catches anything that would matter).

    absolute=True meshes the whole shape afresh with an ABSOLUTE deflection of tol mm and the given angular deflection (rad): used for
    smooth generated surfaces (wingtips), where the relative mode leaves one large B-spline face visibly faceted."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_Orientation
    if absolute:
        BRepTools.Clean_s(shape.wrapped)
        BRepMesh_IncrementalMesh(shape.wrapped, float(tol), False, float(angular), True)
    else:
        shape.mesh(tol, angular)
    verts: list = []
    tris: list = []
    off = 0
    for f in shape.Faces():
        got = _face_nodes(f)
        if got is not None and len(got[0]):
            lb = _loose_bbox(f)
            slack = 1.0 + 2 * tol
            if (got[0] < lb[:3] - slack).any() or (got[0] > lb[3:] + slack).any():
                BRepTools.Clean_s(f.wrapped)
                BRepMesh_IncrementalMesh(f.wrapped, float(tol), False, float(angular), False)
                got = _face_nodes(f)
                if got is not None and ((got[0] < lb[:3] - slack).any() or (got[0] > lb[3:] + slack).any()):
                    got = None
        if got is None:
            continue
        nodes, poly = got
        verts.extend(map(tuple, nodes))
        rev = f.wrapped.Orientation() == TopAbs_Orientation.TopAbs_REVERSED
        for t in poly.Triangles():                      # same winding convention as cadquery's Shape.tessellate
            a, b, c = t.Value(1) + off - 1, t.Value(2) + off - 1, t.Value(3) + off - 1
            tris.append((a, c, b) if rev else (a, b, c))
        off += len(nodes)
    m = trimesh.Trimesh(np.array(verts, float).reshape(-1, 3), np.array(tris, int).reshape(-1, 3), process=False)
    m.merge_vertices()
    return m


def _evaluate(mesh: trimesh.Trimesh, M: np.ndarray, max_overhang_deg: float):
    m = mesh.copy()
    m.apply_transform(M)
    lo = m.bounds[0]
    m.apply_translation(-lo)
    size = m.extents
    n, a, c = m.face_normals, m.area_faces, m.triangles_center
    nz = n[:, 2]
    contact = (c[:, 2] < FLAT_TOL_MM) & (nz < NEAR_FLAT_NZ)
    down = (-nz > math.sin(math.radians(max_overhang_deg))) & ~contact
    bridge = down & (nz < BRIDGE_NZ)
    over = down & ~bridge
    support_vol = float(np.sum(a[over] * (-nz[over]) * c[over, 2]) + BRIDGE_WEIGHT * np.sum(a[bridge] * c[bridge, 2]))
    footprint = max(float(size[0] * size[1]), 1e-9)
    return {"mat": m, "size": size, "contact": float(a[contact].sum()), "overhang": float(a[over].sum()),
            "bridge": float(a[bridge].sum()), "support_vol": support_vol, "total_area": float(a.sum()),
            "stable": bool(a[contact].sum() >= MIN_CONTACT_FRACTION * footprint)}


HULL_FACETS = 8                        # largest convex-hull facets tried as resting faces
HULL_MIN_AREA_FRACTION = 0.03


def _candidates(mesh) -> list[tuple[str, np.ndarray]]:
    """(label, up-vector). 6 axis directions plus the large convex-hull facets (natural resting poses,
    which handle dihedral/twist that make the underside non-parallel to any axis plane)."""
    cands = [(_UP_NAMES[i], np.array(u, float)) for i, u in enumerate(_UPS)]
    try:
        hull = mesh.convex_hull
        order = np.argsort(-hull.facets_area)[:HULL_FACETS]
        for k in order:
            if hull.facets_area[k] < HULL_MIN_AREA_FRACTION * hull.area:
                continue
            up = -np.asarray(hull.facets_normal[k], float)       # facet normal points outward; it goes down
            if any(np.allclose(up, c[1], atol=1e-3) for c in cands):
                continue
            cands.append((f"hull-facet({up[0]:+.2f},{up[1]:+.2f},{up[2]:+.2f})", up))
    except Exception:  # noqa: BLE001 - hull can fail on degenerate meshes; axis candidates still work
        pass
    return cands


def choose_orientation(mesh: trimesh.Trimesh, printer, proc, structural: bool, span_axis=(0, 1, 0)) -> dict:
    margin = proc.plate_margin_mm
    bed = [v - 2 * margin for v in printer.build_volume_mm]
    best = None
    for i, (label, up) in enumerate(_candidates(mesh)):
        R = trimesh.geometry.align_vectors(up, [0, 0, 1])
        for yaw in (0, 90):
            Rz = trimesh.transformations.rotation_matrix(math.radians(yaw), [0, 0, 1])
            M = Rz @ R
            ev = _evaluate(mesh, M, proc.max_overhang_deg)
            fits = bool(np.all(ev["size"] <= np.array(bed) + 1e-6))
            span_build = bool(structural and abs(float(np.dot(up, span_axis))) > 0.7)
            key = (not fits, not ev["stable"], span_build, round(ev["support_vol"], 1), round(ev["overhang"], 1), -round(ev["contact"], 1), i * 2 + (yaw == 90))
            if best is None or key < best[0]:
                best = (key, label, up, yaw, M, ev, fits, span_build)
    key, label, up, yaw, M, ev, fits, span_build = best
    lo = mesh.copy(); lo.apply_transform(M)
    T = np.eye(4); T[:3, 3] = -lo.bounds[0]
    M2 = T @ M
    supports = ev["overhang"] > SUPPORT_AREA_FRACTION * ev["total_area"]
    reasons = [f"build direction {label}, yaw {yaw} deg"]
    reasons.append("fits the build volume" if fits else "DOES NOT FIT the build volume in any axis-aligned orientation")
    if structural:
        reasons.append("layers are not stacked along the span (better bending strength)" if not span_build else "WARNING: layers stack along the span (weaker in bending)")
    reasons.append("stable on the bed" if ev["stable"] else "WARNING: small bed contact; use a brim or add a flat base")
    reasons.append(f"supports {'needed' if supports else 'not needed'}: overhang {ev['overhang']:.0f} mm2 beyond {proc.max_overhang_deg:g} deg, "
                   f"internal bridges {ev['bridge']:.0f} mm2, est. support volume {ev['support_vol'] / 1000:.1f} cm3; bed contact {ev['contact']:.0f} mm2 "
                   "(estimate - the slicer's support preview is authoritative)")
    return {"build_direction": label, "up": [round(float(v), 4) for v in up], "yaw_deg": yaw, "matrix": M2.tolist(),
            "size_mm": [round(float(x), 2) for x in ev["size"]], "fits": fits,
            "overhang_area_mm2": round(ev["overhang"], 1), "support_volume_mm3": round(ev["support_vol"], 1),
            "contact_area_mm2": round(ev["contact"], 1), "bridge_area_mm2": round(ev["bridge"], 1), "stable": ev["stable"],
            "supports_needed": bool(supports),
            "span_is_build_direction": span_build, "reason": "; ".join(reasons)}


def layout_plates(items: list[tuple[str, float, float]], printer, proc) -> list[dict]:
    """Shelf packing of oriented footprints (part_no, size_x, size_y). Returns plates with positions of each
    part's min corner in bed coordinates (origin at the bed corner)."""
    margin, gap = proc.plate_margin_mm, proc.part_gap_mm
    W, H = printer.build_volume_mm[0] - 2 * margin, printer.build_volume_mm[1] - 2 * margin
    plates: list[dict] = []

    def new():
        plates.append({"index": len(plates) + 1, "bed_mm": [printer.build_volume_mm[0], printer.build_volume_mm[1]],
                       "placements": [], "_x": 0.0, "_y": 0.0, "_row": 0.0})
        return plates[-1]

    for no, sx, sy in sorted(items, key=lambda t: (-t[1] * t[2], t[0])):
        if sx > W + 1e-6 or sy > H + 1e-6:
            raise ValueError(f"{no} footprint {sx:.0f}x{sy:.0f} mm exceeds the plate")
        placed = False
        for pl in plates or [new()]:
            x, y, row = pl["_x"], pl["_y"], pl["_row"]
            if x + sx > W + 1e-6:
                x, y, row = 0.0, y + row + gap, 0.0
            if y + sy <= H + 1e-6:
                pl["placements"].append({"part_no": no, "x": margin + x, "y": margin + y})
                pl["_x"], pl["_y"], pl["_row"] = x + sx + gap, y, max(row, sy)
                placed = True
                break
        if not placed:
            pl = new()
            pl["placements"].append({"part_no": no, "x": margin, "y": margin})
            pl["_x"], pl["_y"], pl["_row"] = sx + gap, 0.0, sy
    for pl in plates:
        for k in ("_x", "_y", "_row"):
            pl.pop(k)
    return plates
