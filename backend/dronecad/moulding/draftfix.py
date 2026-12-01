"""Optional DERIVED draft-corrected copy of a simple prismatic / ribbed part. Never touches the source mesh.

Only planar side walls are corrected: each deficient planar face is tilted about its hinge line (the face's edge nearest the
parting line, i.e. its lowest level along the direction its mould half withdraws) until its draft equals the rule minimum. Every
vertex of a tilted face is moved to the point nearest its old position that lies on all of its faces' planes (tilted planes for
corrected faces, unchanged planes for the others). Anything that is not clearly safe is REFUSED with a code and a hint instead of
guessed: open meshes, curved (tessellated) faces, partly deficient faces, corrections above the rule maximum, vertices whose
planes do not meet in one point, flipped faces, a draft not reached or a new undercut. The result is recorded as a change with
before / after volumes; the source geometry stays the reference.
"""
from __future__ import annotations

import hashlib
import math

import numpy as np
import trimesh

from dronecad.dfm.geometry import AXES, GeoConfig

from .parting import undercut_fraction as undercuts

from . import MouldingError


def _r(v, n=3):
    return None if v is None else round(float(v), n) + 0.0          # + 0.0: never print -0


def mesh_hash(m: trimesh.Trimesh) -> str:
    h = hashlib.sha256()
    h.update(np.round(np.asarray(m.vertices, float), 6).tobytes())
    h.update(np.asarray(m.faces, np.int64).tobytes())
    return h.hexdigest()


def correct_draft(mesh: trimesh.Trimesh, axis: str, part: dict, rules, cfg: GeoConfig = GeoConfig()) -> tuple[trimesh.Trimesh | None, dict]:
    """(derived mesh or None, change record). Raises MouldingError when the correction is not safe."""
    R = rules.draft_correction
    d = AXES[axis]
    h, dr, req, deficient = part["_h"], part["_dr"], part["_req"], part["_deficient"]
    base = {"rule_id": R.rule_id, "rule_version": R.version, "draft_rule_id": part["draft_rule_id"], "source_sha256": mesh_hash(mesh)}
    if not deficient.any():
        return None, {**base, "status": "not_needed", "message": "Every face already meets the draft rule; nothing to correct."}
    if not mesh.is_watertight:
        raise MouldingError("MOULD_DRAFT_OPEN_MESH", "The part mesh is not closed, so a corrected solid cannot be checked.",
                            "Repair the body (closed, outward normals) and run the check again; correct the draft in CAD meanwhile.")
    F = len(mesh.faces)
    facet_of = -np.ones(F, dtype=int)
    for i, fc in enumerate(mesh.facets):
        facet_of[fc] = i
    nf = len(mesh.facets)
    lone = np.nonzero(facet_of < 0)[0]
    facet_of[lone] = nf + np.arange(len(lone))
    n_groups = nf + len(lone)
    groups = [[] for _ in range(n_groups)]
    for t in range(F):
        groups[facet_of[t]].append(t)
    defg = sorted({int(g) for g in facet_of[deficient]})
    for g in defg:
        tri = np.asarray(groups[g])
        if not deficient[tri].all():
            c = mesh.triangles_center[tri].mean(0)
            raise MouldingError("MOULD_DRAFT_PARTIAL_FACE", f"Face near {[_r(v, 1) for v in c]} mm is only partly below the draft rule "
                                "(a stepped or undercut face), so tilting it would change more than the deficient area.",
                                "Correct this face in CAD; the derived variant is only made for plain planar side walls.")
    # curved surfaces: neighbouring deficient faces meeting at a shallow dihedral angle are one tessellated curved face
    adj, ang = mesh.face_adjacency, mesh.face_adjacency_angles
    ga, gb = facet_of[adj[:, 0]], facet_of[adj[:, 1]]
    dset = np.zeros(n_groups, bool)
    dset[defg] = True
    shallow = dset[ga] & dset[gb] & (ga != gb) & (ang < math.radians(R.planar_face_min_edge_angle_deg))
    if shallow.any():
        e = mesh.face_adjacency_edges[np.nonzero(shallow)[0][0]]
        loc = [_r(v, 1) for v in mesh.vertices[e].mean(0)]
        raise MouldingError("MOULD_DRAFT_CURVED_FACE", f"The deficient faces near {loc} mm form a curved surface (tessellated, neighbouring "
                            f"facets meet at less than {R.planar_face_min_edge_angle_deg:g} deg), so no planar tilt applies.",
                            "Add draft to curved faces in CAD (e.g. a draft feature or a tapered sketch); the derived variant only tilts "
                            "planar walls about their parting edge.")
    V = np.asarray(mesh.vertices, float)
    planes = {}
    changed = []
    for g in range(n_groups):
        tri = groups[g]
        n = mesh.face_normals[tri[0]]
        planes[g] = (n, float(n @ mesh.triangles_center[tri[0]]))
    for g in defg:
        tri = np.asarray(groups[g])
        n = mesh.face_normals[tri[0]]
        hf = int(h[tri[0]])
        cur = float(dr[tri].min())
        target = float(req[tri].max())
        deficit = target - cur
        if deficit > R.max_correction_deg + 1e-9:
            c = mesh.triangles_center[tri].mean(0)
            raise MouldingError("MOULD_DRAFT_TOO_LARGE", f"Face near {[_r(v, 1) for v in c]} mm needs {deficit:.2f} deg more draft, above the "
                                f"{R.max_correction_deg:g} deg a derived correction may apply ({R.rule_id}).",
                                "This is a redesign, not a correction: change the wall in CAD or pick another pull axis.")
        w = n - (n @ d) * d
        if np.linalg.norm(w) < 1e-9:
            continue
        w = w / np.linalg.norm(w)
        t1 = math.radians(target)
        n2 = math.cos(t1) * w + hf * math.sin(t1) * d
        vids = np.unique(mesh.faces[tri])
        lev = V[vids] @ d * hf
        p0 = V[vids[np.argmin(lev)]]
        planes[g] = (n2, float(n2 @ p0))
        changed.append({"face_triangles": len(tri), "area_mm2": _r(mesh.area_faces[tri].sum(), 1),
                        "centre_mm": [_r(v, 1) for v in mesh.triangles_center[tri].mean(0)], "half": part["core_half"] if hf == part["_e"] else part["cavity_half"],
                        "draft_before_deg": _r(cur, 3), "draft_after_deg": _r(target, 3),
                        "hinge_level_mm": _r(float(p0 @ d), 3)})
    # per vertex: nearest point on all incident planes
    touched = np.unique(mesh.faces[np.isin(facet_of, defg)])
    vfaces = mesh.vertex_faces
    newV = V.copy()
    scale = float(np.linalg.norm(mesh.extents)) or 1.0
    tol = 1e-6 * scale + 1e-9
    for v in touched:
        gs = sorted({int(facet_of[t]) for t in vfaces[v] if t >= 0})
        A = np.array([planes[g][0] for g in gs])
        b = np.array([planes[g][1] for g in gs])
        x = V[v] + np.linalg.pinv(A) @ (b - A @ V[v])
        if np.abs(A @ x - b).max() > tol * 10:
            raise MouldingError("MOULD_DRAFT_COMPLEX_VERTEX", f"At {[_r(c, 2) for c in V[v]]} mm the corrected faces and their neighbours "
                                "do not meet in one point, so the tilt cannot be applied without changing other faces.",
                                "Correct the draft in CAD at this corner (complex or curved neighbourhood).")
        newV[v] = x
    out = trimesh.Trimesh(newV, mesh.faces.copy(), process=False)
    move = np.linalg.norm(newV - V, axis=1)
    # checks: no flipped faces, draft reached, closed, positive volume, no new undercut
    dots = (out.face_normals * mesh.face_normals).sum(1)
    if (dots < math.cos(math.radians(R.max_correction_deg + 1.0))).any() or not out.is_watertight or out.volume <= 0:
        raise MouldingError("MOULD_DRAFT_RESULT_INVALID", "Tilting the walls would fold or invert faces (e.g. a rib thinner than its draft "
                            "loss), so no corrected variant is produced.", "Thicken the rib / wall or correct the draft in CAD.")
    nd2 = out.face_normals @ d
    dr2 = np.degrees(np.arcsin(np.clip(h * nd2, -1, 1)))
    mask = np.isin(facet_of, defg)
    if (dr2[mask] < req[mask] - 1e-6).any():
        raise MouldingError("MOULD_DRAFT_RESULT_INVALID", "The corrected faces do not reach the required draft.", "Correct the draft in CAD.")
    uc0 = float((mesh.area_faces * undercuts(mesh, axis, cfg)[0]).sum())
    uc1 = float((out.area_faces * undercuts(out, axis, cfg)[0]).sum())
    if uc1 > uc0 + 1.0:
        raise MouldingError("MOULD_DRAFT_RESULT_INVALID", f"The corrected variant has {uc1 - uc0:.1f} mm2 more undercut than the source.",
                            "Correct the draft in CAD.")
    v0, v1 = float(mesh.volume), float(out.volume)
    rec = {**base, "status": "derived", "kind": "draft_correction", "derived_sha256": mesh_hash(out),
           "change_id": "MLD-DRV-" + mesh_hash(out)[:10].upper(), "axis": axis,
           "volume_before_mm3": _r(v0, 1), "volume_after_mm3": _r(v1, 1), "volume_delta_mm3": _r(v1 - v0, 1),
           "volume_delta_pct": _r(100 * (v1 - v0) / v0, 3) if v0 else None, "max_vertex_move_mm": _r(move.max(), 4),
           "faces_changed": changed, "faces_changed_count": len(changed),
           "message": f"Derived copy: {len(changed)} planar wall(s) tilted about their parting-side edge to the rule draft; the source part "
                      "is unchanged and stays the reference until a person accepts this change.",
           "method": "material-side tilt about the hinge edge nearest the parting line (walls lose material away from the parting line)"}
    return out, rec
