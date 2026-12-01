"""GLB export: one node per part (name = part_no) plus sharp-edge line primitives.

glTF is metres by spec, so geometry is written in metres (canonical SI) in OUR aircraft frame
(X aft, Y starboard, Z up); the asset `extras` say so and the viewer sets camera.up = +Z.
Part metadata (material, mass, status, rule ids) is served by the API next to the GLB, keyed by part_no.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cadquery as cq
import numpy as np
import trimesh

FEATURE_ANGLE_DEG = 30.0


@dataclass
class PartGeo:
    part_no: str
    mesh_mm: trimesh.Trimesh
    shape: cq.Shape | None = None          # B-rep (exact edges) when available
    extras: dict = field(default_factory=dict)


def brep_edge_segments(shape: cq.Shape) -> np.ndarray:
    """(n,2,3) line segments (mm) from the B-rep's real edges (no tessellation artefacts)."""
    segs = []
    for e in shape.Edges():
        n = 2 if e.geomType() == "LINE" else 40
        pts = [e.positionAt(t) for t in np.linspace(0, 1, n)]
        arr = np.array([[p.x, p.y, p.z] for p in pts])
        segs.extend(np.stack([arr[:-1], arr[1:]], axis=1))
    return np.array(segs) if segs else np.zeros((0, 2, 3))


def mesh_edge_segments(mesh: trimesh.Trimesh) -> np.ndarray:
    ang = mesh.face_adjacency_angles
    sharp = ang > np.radians(FEATURE_ANGLE_DEG)
    e = mesh.face_adjacency_edges[sharp]
    segs = mesh.vertices[e]
    return np.asarray(segs)


def build_scene(parts: list[PartGeo]) -> tuple[trimesh.Scene, dict[str, np.ndarray]]:
    scene = trimesh.Scene()
    edges_out: dict[str, np.ndarray] = {}
    for p in parts:
        m = p.mesh_mm.copy()
        try:
            m.fix_normals()                       # consistent outward winding so every part is lit the same way
        except Exception:  # noqa: BLE001 - open meshes cannot be fixed; keep as is
            pass
        m.apply_scale(0.001)
        m.metadata = {"extras": dict(p.extras)}
        scene.add_geometry(m, node_name=p.part_no, geom_name=p.part_no)
        segs = brep_edge_segments(p.shape) if p.shape is not None else mesh_edge_segments(p.mesh_mm)
        edges_out[p.part_no] = segs
        if len(segs):
            path = trimesh.load_path(segs * 0.001)
            scene.add_geometry(path, node_name=f"{p.part_no}__edges", geom_name=f"{p.part_no}__edges")
    scene.metadata["extras"] = {"frame": "X aft, Y starboard, Z up", "unit": "m", "generator": "dronecad-phase1"}
    return scene, edges_out


def export_glb(parts: list[PartGeo], out: Path) -> None:
    scene, _ = build_scene(parts)
    out.write_bytes(scene.export(file_type="glb"))
