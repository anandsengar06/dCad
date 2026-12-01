"""Load CAD/mesh files, heal them, and report EVERYTHING that was changed.

Nothing here modifies the user's file. The original stays on disk; healing happens on an in-memory copy and
each modification is recorded as a GeometryChange so it can be shown and (if beyond tolerance) confirmed.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path

import cadquery as cq
import numpy as np
import trimesh

from .errors import IngestError

STEP_EXT, IGES_EXT, MESH_EXT = {".step", ".stp"}, {".iges", ".igs"}, {".stl", ".obj"}
SUPPORTED = STEP_EXT | IGES_EXT | MESH_EXT
VOLUME_TOL_PCT = 0.05          # a healing step changing volume by more than this needs user confirmation
MESH_FILL_MAX_AREA_PCT = 0.5   # never auto-fill mesh holes larger than this share of surface area


@dataclass
class GeometryChange:
    kind: str                      # heal_shape | sew_shell | fill_mesh_holes | merge_vertices | ...
    detail: str
    volume_delta_pct: float = 0.0
    requires_confirmation: bool = False

    def to_dict(self):
        return asdict(self)


@dataclass
class Loaded:
    source_kind: str                         # "brep" | "mesh"
    filename: str
    solids: list = field(default_factory=list)          # cq.Shape (Solid) list when brep
    mesh: trimesh.Trimesh | None = None                 # analysis/tessellation mesh (whole file)
    solid_meshes: list = field(default_factory=list)    # one trimesh per solid (brep) or [mesh]
    changes: list[GeometryChange] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    volume_trusted: bool = True
    mesh_derived: bool = False
    assembly: object = None                             # geometry.assembly.Assembly when source_kind == "assembly"


def _tess(shape: cq.Shape, size_hint: float) -> trimesh.Trimesh:
    tol = max(size_hint * 1e-4, 1e-6)
    v, t = shape.tessellate(tol, 0.1)
    if not t:
        raise IngestError("EMPTY_TESSELLATION", "Shape produced no triangles.",
                          "The solid may be degenerate; re-export it from your CAD system.")
    m = trimesh.Trimesh(vertices=np.array([[p.x, p.y, p.z] for p in v]), faces=np.array(t), process=False)
    m.merge_vertices()
    return m


def _read_brep(path: Path, ext: str) -> cq.Shape:
    head = path.read_bytes()[:2048]
    if ext in STEP_EXT and b"ISO-10303-21" not in head:
        raise IngestError("NOT_STEP", f"'{path.name}' is not a valid STEP file (missing 'ISO-10303-21' header).",
                          "Export again as STEP AP203/AP214/AP242, or check the upload was not truncated.")
    try:
        if ext in STEP_EXT:
            wp = cq.importers.importStep(str(path))
            shape = wp.val() if len(wp.vals()) == 1 else cq.Compound.makeCompound(wp.vals())
        else:
            from OCP.IGESControl import IGESControl_Reader
            from OCP.IFSelect import IFSelect_RetDone
            rd = IGESControl_Reader()
            if rd.ReadFile(str(path)) != IFSelect_RetDone:
                raise ValueError("IGES reader could not parse the file")
            rd.TransferRoots()
            shape = cq.Shape.cast(rd.OneShape())
    except IngestError:
        raise
    except Exception as e:  # noqa: BLE001 - OCCT raises many types
        raise IngestError("PARSE_FAILED", f"Could not read '{path.name}': {e}",
                          "The file is corrupt or uses unsupported entities; export it again as STEP.") from e
    if shape is None or shape.isNull():
        raise IngestError("EMPTY_FILE", f"'{path.name}' contains no geometry.", "Check the export included bodies.")
    return shape


def _free_edge_count(shape: cq.Shape, tol: float) -> int:
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    fb = ShapeAnalysis_FreeBounds(shape.wrapped, tol, False, False)
    n = 0
    for w in (fb.GetClosedWires(), fb.GetOpenWires()):
        n += len(cq.Shape.cast(w).Edges()) if not w.IsNull() else 0
    return n


def _heal_brep(shape: cq.Shape, name: str, changes: list[GeometryChange]) -> list[cq.Shape]:
    """Return a list of valid Solids, or raise IngestError."""
    from OCP.ShapeFix import ShapeFix_Shape
    size = max(shape.BoundingBox().DiagonalLength, 1e-6)
    tol = size * 1e-5

    solids = shape.Solids()
    if not solids:
        faces = shape.Faces()
        if not faces:
            raise IngestError("NO_SOLID", f"'{name}' has no faces or solids (only curves/points).",
                              "This looks like a 2D/wireframe file. For airfoils use DXF; otherwise export bodies as solids.")
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
        sew = BRepBuilderAPI_Sewing(tol * 10)
        for f in faces:
            sew.Add(f.wrapped)
        sew.Perform()
        sewn = cq.Shape.cast(sew.SewedShape())
        free = _free_edge_count(sewn, tol * 10)
        if free:
            raise IngestError(
                "OPEN_SHELL",
                f"'{name}' is an open surface model: after sewing {len(faces)} faces, {free} free edge(s) remain, "
                "so it does not enclose a volume.",
                "Close the gaps / add the missing faces in your CAD system (look for a missing face), or export it as a solid.")
        shells = sewn.Shells()
        made = [cq.Solid.makeSolid(s) for s in shells]
        made = [s for s in made if s.Volume() > 0 and s.isValid()]
        if not made:
            raise IngestError("SHELL_TO_SOLID_FAILED", f"'{name}': sewn shell could not be turned into a valid solid.",
                              "Check face orientation and export it as a solid.")
        changes.append(GeometryChange("sew_shell", f"Sewed {len(faces)} faces into {len(made)} closed solid(s)."))
        solids = made

    out = []
    for i, s in enumerate(solids):
        if not s.isValid():
            v0 = s.Volume()
            fix = ShapeFix_Shape(s.wrapped)
            fix.Perform()
            fixed = cq.Shape.cast(fix.Shape())
            fs = fixed.Solids()
            if not fs or not fixed.isValid():
                raise IngestError("UNREPAIRABLE", f"Solid {i + 1} in '{name}' is invalid and automatic repair failed.",
                                  "Run 'check geometry / repair' in your CAD system and re-export.")
            d = 100 * abs(sum(x.Volume() for x in fs) - v0) / max(abs(v0), 1e-9)
            changes.append(GeometryChange("heal_shape", f"Repaired invalid solid {i + 1}.", d, d > VOLUME_TOL_PCT))
            s = fs[0] if len(fs) == 1 else cq.Compound.makeCompound(fs)
            out.extend(fs)
        else:
            out.append(s)
    out = [s for s in out if s.Volume() > 0] or out
    if any(abs(s.Volume()) < 1e-12 for s in out):
        raise IngestError("ZERO_VOLUME", f"'{name}' contains a solid with zero volume.", "Remove degenerate bodies.")
    return out


def _load_mesh(path: Path) -> Loaded:
    try:
        m = trimesh.load(str(path), force="mesh", process=False)
    except Exception as e:  # noqa: BLE001
        raise IngestError("PARSE_FAILED", f"Could not read mesh '{path.name}': {e}", "Re-export the mesh as binary STL or OBJ.") from e
    if not isinstance(m, trimesh.Trimesh) or len(m.faces) == 0:
        raise IngestError("EMPTY_FILE", f"'{path.name}' contains no triangles.", "Check the export.")
    L = Loaded("mesh", path.name, mesh=m, mesh_derived=True)
    n0 = len(m.vertices)
    m.merge_vertices()
    if len(m.vertices) != n0:
        L.changes.append(GeometryChange("merge_vertices", f"Merged {n0 - len(m.vertices)} duplicate vertices (no shape change)."))
    m.remove_unreferenced_vertices()
    if not m.is_watertight:
        holes_before = len(m.faces)
        area = m.area
        probe = m.copy()
        trimesh.repair.fill_holes(probe)
        added_area = probe.area - area
        if probe.is_watertight and 100 * added_area / area <= MESH_FILL_MAX_AREA_PCT:
            L.changes.append(GeometryChange(
                "fill_mesh_holes", f"Filled small holes ({len(probe.faces) - holes_before} triangles, "
                f"{100 * added_area / area:.2f}% of surface area).", 0.0, True))
            L.mesh = m = probe
        else:
            L.volume_trusted = False
            L.warnings.append(
                "MESH_NOT_WATERTIGHT: the mesh has open boundaries (holes) larger than the safe auto-fill limit. "
                "Volume and mass are NOT trusted and no B-rep can be reconstructed. Close the holes in the source and re-export.")
    if m.is_watertight and m.volume < 0:
        m.invert()
        L.changes.append(GeometryChange("fix_normals", "Flipped inverted triangle winding (no shape change)."))
    L.warnings.append("MESH_DERIVED: mesh input; geometry is best-effort and no parametric/B-rep model exists.")
    L.solid_meshes = [m]
    return L


def load_cad(path: str | Path, rs=None, allow_assembly: bool = False) -> Loaded:
    """Load one CAD file. With allow_assembly=True a STEP/IGES file with many bodies, or with loose shells/surfaces next to
    other bodies (ING-DET-001), is imported body by body (source_kind "assembly", see geometry.assembly) instead of being
    healed into a single model; open surfaces are then diagnosed per body instead of failing the whole file."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext not in SUPPORTED:
        raise IngestError("UNSUPPORTED_FORMAT", f"'{path.name}': file type '{ext}' is not supported for 3D CAD.",
                          f"Supported: {', '.join(sorted(SUPPORTED))}. DXF and sketches use the 2D inputs.")
    if not path.is_file() or path.stat().st_size == 0:
        raise IngestError("EMPTY_FILE", f"'{path.name}' is empty or missing.", "Upload the file again.")
    if ext in MESH_EXT:
        return _load_mesh(path)
    if allow_assembly:
        L = _try_assembly(path, ext, rs)
        if L is not None:
            return L
    shape = _read_brep(path, ext)
    L = Loaded("brep", path.name)
    solids = _heal_brep(shape, path.name, L.changes)
    L.solids = solids
    size = max(shape.BoundingBox().DiagonalLength, 1e-6)
    L.solid_meshes = [_tess(s, size) for s in solids]
    L.mesh = trimesh.util.concatenate(L.solid_meshes) if len(L.solid_meshes) > 1 else L.solid_meshes[0]
    return L


def _try_assembly(path: Path, ext: str, rs) -> Loaded | None:
    """Return an assembly Loaded when the file is multi-body (ING-DET-001), else None (the single-body path runs)."""
    from . import assembly as asm
    head = path.read_bytes()[:2048]
    if ext in STEP_EXT and b"ISO-10303-21" not in head:
        raise IngestError("NOT_STEP", f"'{path.name}' is not a valid STEP file (missing 'ISO-10303-21' header).",
                          "Export again as STEP AP203/AP214/AP242, or check the upload was not truncated.")
    import time
    t0 = time.monotonic()
    try:
        shape, raw, root = asm.read_with_names(path, ext)
    except IngestError:
        raise
    except Exception as e:  # noqa: BLE001 - OCCT raises many types
        raise IngestError("PARSE_FAILED", f"Could not read '{path.name}': {e}",
                          "The file is corrupt or uses unsupported entities; export it again as STEP.") from e
    counts = asm.count_bodies(shape)
    if not raw or not asm.is_assembly(counts, asm.thresholds(rs)):
        return None
    t_read = time.monotonic() - t0
    A = asm.build_assembly(path, raw, counts, root, rs)
    A.timing_s = {"read": round(t_read, 2), **A.timing_s, "total": round(time.monotonic() - t0, 2)}
    L = Loaded("assembly", path.name, assembly=A, warnings=list(A.warnings))
    L.changes = [GeometryChange(c["code"].lower(), f"{c['label']}: {c['detail']}", c["volume_delta_pct"], c["requires_confirmation"])
                 for c in A.changes if c["code"] == "ORIENTATION_FLIPPED"]
    n_shell = sum(1 for c in A.changes if c["code"] == "SHELL_TO_SOLID")
    if n_shell:
        L.changes.append(GeometryChange("shell_to_solid", f"{n_shell} closed shell(s) made into solids (BRepBuilderAPI_MakeSolid + "
                                        "ShapeFix_Solid), no shape change."))
    L.volume_trusted = all(b.volume_trusted for b in A.bodies)
    return L
