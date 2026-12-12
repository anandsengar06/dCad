"""Multi-body (assembly) import of STEP/IGES files: one entry per body, nothing dropped, nothing silently changed.

A body is a solid, a shell that is not part of a solid, or a loose face. For each body:
  * closed shell  -> orientation checked (negative enclosed volume = reversed normals -> flipped, logged as
                     ORIENTATION_FLIPPED, no shape change), made into a solid (BRepBuilderAPI_MakeSolid + ShapeFix_Solid),
                     validated (BRepCheck); volume, area, bbox, centroid, inertia recorded.
  * open shell / loose face -> kept as a SURFACE body (status OPEN_SURFACE) with every free edge counted and located.
                     It is never closed, merged or dropped, and it is excluded from mass.
  * invalid closed body -> geometry kept unchanged, status INVALID, volume not trusted unless a person accepts it.
Roles (skin, rib/plate, spar/tube, hardware, block, complex) are geometric PROPOSALS that cite the ING-* rule that
produced them; they are only used after a person confirms them. Bodies are never merged or reordered: body index = file
order, which is what makes labels (B001...) and part numbers stable.

No heavy per-solid boolean healing runs here (it does not scale to thousands of faces). The original file is only read.
Units: OCCT reads STEP/IGES in millimetres (file units converted by the reader), so everything here is mm; the API
converts to SI at the boundary like the rest of the ingest.
"""
from __future__ import annotations

import hashlib
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import trimesh

from dronecad import progress
from .errors import IngestError

ROLES = ("skin", "rib_plate", "core", "spar_tube", "hardware", "block", "complex", "unknown")
ROLE_LABEL = {"skin": "Skin / shell", "rib_plate": "Rib / plate", "core": "Core / solid panel", "spar_tube": "Spar / tube", "hardware": "Rod / pin / hardware",
              "block": "Block / former / bulkhead", "complex": "Complex (motor / electronics-like)", "unknown": "Unknown"}
PROCESS_FAMILIES = ("foam_moulded", "injection_moulded", "composite", "purchased", "plate_cut", "printed", "foam_cut",   # last two: techniques.yaml
                    "machined", "cnc_milled_metal_fitting", "cnc_turned_hardware", "cnc_routed_plate")          # CNC machining (docs/CNC.md)
AXES = "XYZ"


# ------------------------------------------------------------------ thresholds (rule file, else built-in defaults)
def _defaults():
    """Built-in copy of config/rules/ingest_classification.yaml used only when a rule set lacks that optional file."""
    R = lambda rid, **kw: SimpleNamespace(rule_id=rid, version=1, **kw)       # noqa: E731
    return SimpleNamespace(
        detection=R("ING-DET-001", min_bodies_for_assembly_count=2, min_solids_for_assembly_count=2),
        viewer_mesh=R("ING-MESH-001", linear_deflection_ratio=0.002, min_linear_deflection_mm=0.05, max_linear_deflection_mm=3.0,
                      angular_deflection_deg=30, large_body_face_count=300, large_body_coarsening_factor=3, max_total_triangle_count=3000000),
        orientation_repair=R("ING-ORI-001"), invalid_body=R("ING-INV-001"), axes=R("ING-AXES-001"),
        open_surface=R("ING-OPEN-001", max_reported_free_edges_count=24),
        min_size=R("ING-SIZE-001", min_extent_mm=1.0),
        duplicate=R("ING-DUP-001", max_volume_diff_pct=0.1, max_centroid_distance_mm=0.5),
        mirror=R("ING-MIR-001", max_volume_diff_pct=0.5, position_tolerance_mm=1.0, extent_tolerance_mm=1.0, inertia_tolerance_pct=2.0),
        interference=R("ING-INT-001", max_pairs_count=25, max_pair_face_count=400, max_total_time_s=30),
        hardware=R("ING-CLS-HW", max_length_mm=60, max_width_mm=15),
        small_plate=R("ING-CLS-SPLATE", max_thickness_to_width_ratio=0.45, min_length_mm=8, max_cylindrical_area_pct=20),
        tube=R("ING-CLS-TUBE", min_length_to_width_ratio=6, max_cross_section_aspect_ratio=1.5, min_cylindrical_area_pct=50),
        slab=R("ING-CLS-SLAB", max_thickness_to_width_ratio=0.25, min_solidity_ratio=0.5),
        core=R("ING-CLS-CORE", min_thickness_mm=12),
        skin=R("ING-CLS-SKIN", max_wall_mm=3.0, min_depth_to_wall_ratio=5, min_length_mm=150),
        complex=R("ING-CLS-CPLX", min_face_count=100),
        block=R("ING-CLS-BLK", min_fill_ratio=0.3),
        from_rules=False)


def thresholds(rs=None):
    ing = getattr(rs, "ingest_classification", None) if rs is not None else None
    return ing if ing is not None else _defaults()


def _r(x, n=3):
    """Round for stable JSON (determinism across runs and platforms at display precision)."""
    if x is None:
        return None
    if isinstance(x, (list, tuple, np.ndarray)):
        return [_r(v, n) for v in x]
    v = round(float(x), n)
    return 0.0 if v == 0 else v


def _finding(check, status, message, rule, body=None, location=None, fix=""):
    return {"check": check, "status": status, "message": message, "rule_id": getattr(rule, "rule_id", None),
            "rule_version": getattr(rule, "version", None), "body": body, "part_no": None,
            "location_mm": _r(location, 1) if location is not None else None, "suggested_fix": fix}


# ------------------------------------------------------------------ reading (XDE for names/colours, plain reader as fallback)
@dataclass
class RawBody:
    shape: object                 # TopoDS_Shape (SOLID | SHELL | FACE), located
    source_type: str              # SOLID | SHELL | FACE
    name: str | None
    color: list | None
    product: str | None = None      # name of the product/part the body belongs to (not a body name when it holds many bodies)


def _iter(shape, kind, avoid=None):
    from OCP.TopExp import TopExp_Explorer
    e = TopExp_Explorer(shape, kind, avoid) if avoid is not None else TopExp_Explorer(shape, kind)
    while e.More():
        yield e.Current()
        e.Next()


def _count(shape, kind) -> int:
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from OCP.TopExp import TopExp
    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, kind, m)
    return m.Extent()


def explode_bodies(shape) -> list[tuple[object, str]]:
    """Solids, then shells outside solids, then faces outside shells, in file order (deterministic)."""
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID
    out = [(s, "SOLID") for s in _iter(shape, TopAbs_SOLID)]
    out += [(s, "SHELL") for s in _iter(shape, TopAbs_SHELL, TopAbs_SOLID)]
    out += [(f, "FACE") for f in _iter(shape, TopAbs_FACE, TopAbs_SHELL)]
    return out


def _label_name(lab) -> str | None:
    from OCP.TDataStd import TDataStd_Name
    n = TDataStd_Name()
    if lab.FindAttribute(TDataStd_Name.GetID_s(), n):
        s = n.Get().ToExtString().strip()
        return s or None
    return None


def _shape_color(ctool, shape, lab=None):
    from OCP.Quantity import Quantity_Color
    from OCP.XCAFDoc import XCAFDoc_ColorType
    c = Quantity_Color()
    for t in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen):
        if ctool.GetColor(shape, t, c):
            return [round(c.Red(), 4), round(c.Green(), 4), round(c.Blue(), 4)]
    return None


def read_with_names(path: Path, ext: str):
    """Return (whole_shape, [RawBody], file_root_name). Uses the XDE (CAF) reader so product/body names and colours from
    the file are preserved; leaves of the assembly tree are exploded into bodies in tree order."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS_Compound
    from OCP.BRep import BRep_Builder
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool

    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    if ext in (".step", ".stp"):
        from OCP.STEPCAFControl import STEPCAFControl_Reader
        rd = STEPCAFControl_Reader()
    else:
        from OCP.IGESCAFControl import IGESCAFControl_Reader
        rd = IGESCAFControl_Reader()
    rd.SetNameMode(True)
    rd.SetColorMode(True)
    if rd.ReadFile(str(path)) != IFSelect_RetDone:
        raise IngestError("PARSE_FAILED", f"Could not read '{path.name}': the reader rejected the file.",
                          "The file is corrupt or uses unsupported entities; export it again as STEP AP214/AP242.")
    if not rd.Transfer(doc):
        raise IngestError("PARSE_FAILED", f"Could not transfer the geometry of '{path.name}'.",
                          "Export it again as STEP AP214/AP242 with solids or surfaces.")
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    free = TDF_LabelSequence()
    st.GetFreeShapes(free)
    raw: list[RawBody] = []
    root_name = None

    def walk(lab, loc, inherited_name):
        name = _label_name(lab) or inherited_name
        if XCAFDoc_ShapeTool.IsReference_s(lab):
            ref = TDF_Label()
            XCAFDoc_ShapeTool.GetReferredShape_s(lab, ref)
            walk(ref, loc.Multiplied(XCAFDoc_ShapeTool.GetLocation_s(lab)), _label_name(lab) or _label_name(ref) or inherited_name)
            return
        if XCAFDoc_ShapeTool.IsAssembly_s(lab):
            ch = TDF_LabelSequence()
            XCAFDoc_ShapeTool.GetComponents_s(lab, ch)
            for i in range(1, ch.Length() + 1):
                walk(ch.Value(i), loc, name)
            return
        shp = XCAFDoc_ShapeTool.GetShape_s(lab)
        if shp.IsNull():
            return
        # names given to sub-shapes (e.g. individual bodies of a multi-body part)
        sub_names = []
        subs = TDF_LabelSequence()
        XCAFDoc_ShapeTool.GetSubShapes_s(lab, subs)
        for i in range(1, subs.Length() + 1):
            s = XCAFDoc_ShapeTool.GetShape_s(subs.Value(i))
            nm = _label_name(subs.Value(i))
            if nm and not s.IsNull():
                sub_names.append((s, nm))
        bodies = explode_bodies(shp)
        for k, (b, kind) in enumerate(bodies):
            nm = next((n for s, n in sub_names if s.IsSame(b)), None)
            if nm is None and name and len(bodies) == 1:
                nm = name                          # a single-body product: its name is the body's name
            col = _shape_color(ct, b) or _shape_color(ct, shp, lab)
            raw.append(RawBody(b.Moved(loc) if not loc.IsIdentity() else b, kind, nm, col, name))

    for i in range(1, free.Length() + 1):
        if root_name is None:
            root_name = _label_name(free.Value(i))
        walk(free.Value(i), TopLoc_Location(), None)
    comp = TopoDS_Compound()
    bld = BRep_Builder()
    bld.MakeCompound(comp)
    for r in raw:
        bld.Add(comp, r.shape)
    return comp, raw, root_name


def count_bodies(shape) -> dict:
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID
    n_solid = sum(1 for _ in _iter(shape, TopAbs_SOLID))
    n_shell = sum(1 for _ in _iter(shape, TopAbs_SHELL, TopAbs_SOLID))
    n_face = sum(1 for _ in _iter(shape, TopAbs_FACE, TopAbs_SHELL))
    return {"solids": n_solid, "loose_shells": n_shell, "loose_faces": n_face, "faces": _count(shape, TopAbs_FACE)}


def is_assembly(counts: dict, T) -> bool:
    d = T.detection
    loose = counts["loose_shells"] + counts["loose_faces"]
    bodies = counts["solids"] + loose
    if loose and bodies >= d.min_bodies_for_assembly_count and (counts["loose_shells"] or counts["solids"]):
        return True
    return counts["solids"] >= d.min_solids_for_assembly_count


# ------------------------------------------------------------------ per-body geometry
def _props(shape, volume: bool):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    (BRepGProp.VolumeProperties_s if volume else BRepGProp.SurfaceProperties_s)(shape, g)
    return g


def _bbox(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    # tight box: Add_s bounds the untrimmed surfaces' control points, so a body split off another (an aileron cut from its wing in CAD)
    # reported the whole wing's box; AddOptimal_s bounds the trimmed faces (no triangulation used)
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    return list(b.Get())


def _inertia(g) -> np.ndarray:
    m = g.MatrixOfInertia()
    return np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])


def free_edges(shape, max_listed: int) -> dict:
    """Edges used by exactly one face (seams and degenerated edges excluded). Listed with location for the user."""
    from OCP.BRep import BRep_Tool
    from OCP.GCPnts import GCPnts_AbscissaPoint
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape, TopTools_IndexedMapOfShape
    from OCP.TopoDS import TopoDS
    fmap = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, fmap)
    m = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, m)
    out, lo, hi = [], None, None
    for i in range(1, m.Extent() + 1):
        e = TopoDS.Edge_s(m.FindKey(i))
        if BRep_Tool.Degenerated_s(e):
            continue
        faces = list(m.FindFromIndex(i))
        uniq = {fmap.FindIndex(f) for f in faces}
        if len(uniq) != 1:
            continue
        f = TopoDS.Face_s(faces[0])
        if BRep_Tool.IsClosed_s(e, f):            # seam of a periodic face: used twice by the same face
            continue
        bb = _bbox(e)
        try:
            c = BRepAdaptor_Curve(e)
            length = GCPnts_AbscissaPoint.Length_s(c)
            p = c.Value((c.FirstParameter() + c.LastParameter()) / 2)
            mid = [p.X(), p.Y(), p.Z()]
        except Exception:  # noqa: BLE001 - a broken edge still gets reported by its box
            length, mid = None, [(bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2]
        fi = min(uniq)
        st = str(BRepAdaptor_Surface(f).GetType()).split(".")[-1].replace("GeomAbs_", "")
        out.append({"bbox_mm": _r(bb, 2), "mid_mm": _r(mid, 2), "length_mm": _r(length, 2), "face_index": fi, "face_type": st})
        lo = np.minimum(lo, bb[:3]) if lo is not None else np.array(bb[:3])
        hi = np.maximum(hi, bb[3:]) if hi is not None else np.array(bb[3:])
    out.sort(key=lambda d: (d["face_index"], d["mid_mm"]))
    return {"count": len(out), "bbox_mm": _r(list(lo) + list(hi), 2) if out else None,
            "total_length_mm": _r(sum(d["length_mm"] or 0 for d in out), 1),
            "faces": sorted({d["face_index"] for d in out}), "edges": out[:max_listed], "listed": min(len(out), max_listed)}


def _surface_type_areas(shape) -> dict:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    areas: dict[str, float] = {}
    for f in _iter(shape, TopAbs_FACE):
        st = str(BRepAdaptor_Surface(TopoDS.Face_s(f)).GetType()).split(".")[-1].replace("GeomAbs_", "")
        areas[st] = areas.get(st, 0.0) + _props(f, False).Mass()
    return areas


def tessellate(shape, defl_mm: float, ang_deg: float) -> trimesh.Trimesh:
    """Fast triangulation extraction (BRepMesh), honouring face orientation and location. Serial meshing for determinism."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    BRepMesh_IncrementalMesh(shape, defl_mm, False, math.radians(ang_deg), False)
    V, F, off = [], [], 0
    for f in _iter(shape, TopAbs_FACE):
        face = TopoDS.Face_s(f)
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:
            continue
        tr = loc.Transformation()
        n = tri.NbNodes()
        pts = np.empty((n, 3))
        for k in range(1, n + 1):
            p = tri.Node(k).Transformed(tr)
            pts[k - 1] = (p.X(), p.Y(), p.Z())
        nt = tri.NbTriangles()
        t = np.empty((nt, 3), dtype=np.int64)
        for k in range(1, nt + 1):
            t[k - 1] = tri.Triangle(k).Get()
        t -= 1
        if face.Orientation() == TopAbs_REVERSED:
            t = t[:, ::-1]
        V.append(pts)
        F.append(t + off)
        off += n
    if not V:
        return trimesh.Trimesh(vertices=np.zeros((0, 3)), faces=np.zeros((0, 3), dtype=np.int64), process=False)
    return trimesh.Trimesh(vertices=np.vstack(V), faces=np.vstack(F), process=False)


def _deflection(T, diag: float, n_faces: int) -> float:
    vm = T.viewer_mesh
    d = min(max(diag * vm.linear_deflection_ratio, vm.min_linear_deflection_mm), vm.max_linear_deflection_mm)
    if n_faces > vm.large_body_face_count:
        d = min(d * vm.large_body_coarsening_factor, vm.max_linear_deflection_mm * vm.large_body_coarsening_factor)
    return d


@dataclass
class Body:
    index: int
    label: str
    name: str
    name_source: str
    color: list | None
    source_type: str
    product: str | None = None
    kind: str = "solid"                       # solid | surface
    status: str = "OK"                        # OK | REPAIRED | OPEN_SURFACE | INVALID
    n_faces: int = 0
    volume_mm3: float | None = None
    area_mm2: float = 0.0
    bbox_mm: list = field(default_factory=list)
    centroid_mm: list = field(default_factory=list)
    inertia: list | None = None               # central inertia (volume or area weighted), for mirror detection
    extents_mm: list = field(default_factory=list)       # world-axis bbox extents
    box_dims_mm: list = field(default_factory=list)      # sorted (largest first) dims of the tighter of AABB / principal box
    surface_area_pct: dict = field(default_factory=dict)
    valid: bool = True
    closed: bool = True
    volume_trusted: bool = True
    free_edges: dict | None = None
    changes: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    role: dict = field(default_factory=dict)
    mirror: dict | None = None
    duplicate_of: int | None = None
    mesh_triangles: int = 0
    deflection_mm: float = 0.0
    shape: object = None                      # TopoDS (solid for closed bodies), not serialised
    mesh: trimesh.Trimesh | None = None

    def to_dict(self) -> dict:
        return {"index": self.index, "label": self.label, "name": self.name, "name_source": self.name_source, "product": self.product, "color": self.color,
                "source_type": self.source_type, "kind": self.kind, "status": self.status, "n_faces": self.n_faces,
                "volume_mm3": _r(self.volume_mm3, 1), "volume_cm3": None if self.volume_mm3 is None else _r(self.volume_mm3 / 1000, 3),
                "area_mm2": _r(self.area_mm2, 1), "bbox_mm": _r(self.bbox_mm, 2), "extents_mm": _r(self.extents_mm, 2),
                "box_dims_mm": _r(self.box_dims_mm, 2), "centroid_mm": _r(self.centroid_mm, 2),
                "surface_area_pct": {k: _r(v, 1) for k, v in sorted(self.surface_area_pct.items())},
                "valid": self.valid, "closed": self.closed, "volume_trusted": self.volume_trusted, "free_edges": self.free_edges,
                "changes": self.changes, "issues": self.issues, "role": self.role, "mirror": self.mirror,
                "duplicate_of": self.duplicate_of, "mesh_triangles": self.mesh_triangles, "deflection_mm": _r(self.deflection_mm, 4)}


def _issue(code, severity, message, hint, rule, location=None):
    return {"code": code, "severity": severity, "message": message, "hint": hint, "rule_id": rule.rule_id,
            "location_mm": _r(location, 1) if location is not None else None}


def analyse_body(i: int, rb: RawBody, T) -> Body:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeFix import ShapeFix_Solid
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    label = f"B{i + 1:03d}"
    b = Body(i, label, rb.name or label, "file" if rb.name else "generated", rb.color, rb.source_type, product=rb.product)
    shape = rb.shape
    b.n_faces = _count(shape, TopAbs_FACE)
    bb = _bbox(shape)
    b.bbox_mm = bb
    b.extents_mm = [bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]]
    sa = _surface_type_areas(shape)
    b.area_mm2 = float(sum(sa.values()))
    b.surface_area_pct = {k: 100 * v / b.area_mm2 for k, v in sa.items()} if b.area_mm2 > 0 else {}
    fe = free_edges(shape, T.open_surface.max_reported_free_edges_count)
    centre = [(bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2]

    if rb.source_type == "FACE" or fe["count"] > 0:
        # ---- open surface: kept as is, diagnosed, never closed or dropped
        b.kind, b.status, b.closed, b.volume_trusted, b.free_edges = "surface", "OPEN_SURFACE", False, False, fe
        g = _props(shape, False)
        c = g.CentreOfMass()
        b.centroid_mm, b.inertia = [c.X(), c.Y(), c.Z()], _inertia(g).tolist()
        b.valid = bool(BRepCheck_Analyzer(shape).IsValid())
        what = "a single face" if b.n_faces == 1 else f"{'a shell' if rb.source_type == 'SHELL' else 'a body'} of {b.n_faces} faces"
        b.issues.append(_issue(
            "OPEN_SURFACE", "WARN",
            f"{label} is an open surface ({what}, {b.area_mm2 / 1e6:.4f} m2) with {fe['count']} free edge(s) "
            f"({fe['total_length_mm']} mm in total) within {fe['bbox_mm']} mm; it encloses no volume and is excluded from mass.",
            "Close the gaps or add the missing faces in your CAD system (free edges listed with their locations), or give "
            "this surface a thickness and export it as a solid.", T.open_surface, fe["bbox_mm"] and [
                (fe["bbox_mm"][0] + fe["bbox_mm"][3]) / 2, (fe["bbox_mm"][1] + fe["bbox_mm"][4]) / 2, (fe["bbox_mm"][2] + fe["bbox_mm"][5]) / 2]))
        b.shape = shape
        return b

    # ---- closed: orientation, solid, validity
    b.free_edges = fe
    if rb.source_type == "SHELL":
        v0 = _props(shape, True).Mass()
        shell = TopoDS.Shell_s(shape)
        if v0 < 0:
            shell = TopoDS.Shell_s(shell.Reversed())
            b.changes.append({"code": "ORIENTATION_FLIPPED", "rule_id": T.orientation_repair.rule_id,
                              "detail": f"flipped shell orientation (enclosed volume was {v0 / 1000:.3f} cm3, reversed normals), no shape change",
                              "volume_delta_pct": 0.0, "requires_confirmation": False})
        mk = BRepBuilderAPI_MakeSolid(shell)
        solid = mk.Solid()
        fix = ShapeFix_Solid(solid)
        fix.Perform()
        fixed = fix.Shape()
        if not fixed.IsSame(solid):                # only then is a second (expensive) volume integration needed
            vs, vf = abs(v0), _props(fixed, True).Mass()
            if vf > 0 and abs(vf - vs) <= 1e-6 * max(vs, 1.0):
                solid = fixed                      # ShapeFix only rebuilt topology (e.g. re-oriented into a valid solid)
            else:
                # never take a geometry-changing fix silently: keep the unfixed solid and say so
                b.issues.append(_issue("SHAPEFIX_REJECTED", "INFO", f"ShapeFix_Solid would change the volume of {label} from "
                                       f"{vs / 1000:.3f} to {vf / 1000:.3f} cm3; the orientation-fixed solid is kept unchanged.",
                                       "No action needed unless the body is reported INVALID.", T.invalid_body))
        b.changes.append({"code": "SHELL_TO_SOLID", "rule_id": T.orientation_repair.rule_id,
                          "detail": "closed shell made into a solid (BRepBuilderAPI_MakeSolid + ShapeFix_Solid), no shape change",
                          "volume_delta_pct": 0.0, "requires_confirmation": False})
        shape = solid
    else:
        v0 = _props(shape, True).Mass()
        if v0 < 0:
            shape = shape.Reversed()
            b.changes.append({"code": "ORIENTATION_FLIPPED", "rule_id": T.orientation_repair.rule_id,
                              "detail": f"flipped solid orientation (volume was {v0 / 1000:.3f} cm3), no shape change",
                              "volume_delta_pct": 0.0, "requires_confirmation": False})
    g = _props(shape, True)
    vol = g.Mass()
    c = g.CentreOfMass()
    b.volume_mm3, b.centroid_mm, b.inertia = vol, [c.X(), c.Y(), c.Z()], _inertia(g).tolist()
    b.valid = bool(BRepCheck_Analyzer(shape).IsValid())
    b.shape = shape
    if b.changes and any(ch["code"] == "ORIENTATION_FLIPPED" for ch in b.changes):
        b.status = "REPAIRED"
    if vol <= 0 or abs(vol) < 1e-9:
        b.valid, b.volume_trusted = False, False
        b.issues.append(_issue("ZERO_VOLUME", "FAIL", f"{label} is closed but encloses no volume ({vol:.3g} mm3).",
                               "Remove the degenerate body or rebuild it in CAD.", T.invalid_body, centre))
    if not b.valid:
        b.status, b.volume_trusted = "INVALID", False
        b.issues.append(_issue(
            "INVALID_BODY", "WARN",
            f"{label} is closed but fails the B-rep validity check (e.g. self-intersecting or badly trimmed faces); its geometry "
            f"is kept unchanged and its computed volume ({vol / 1000:.2f} cm3) is not trusted, so it is excluded from mass "
            "unless you accept the volume.", "Run 'check geometry' / repair in your CAD system and re-export, or accept the volume "
            "on the assembly confirm page if it looks right.", T.invalid_body, centre))
    return b


def mesh_body(b: Body, T) -> None:
    diag = float(np.linalg.norm(b.extents_mm))
    b.deflection_mm = _deflection(T, diag, b.n_faces)
    m = tessellate(b.shape, b.deflection_mm, T.viewer_mesh.angular_deflection_deg)
    if b.kind == "solid" and len(m.faces):
        m.merge_vertices()
    b.mesh = m
    b.mesh_triangles = int(len(m.faces))


def box_dims(b: Body) -> None:
    """Dimensions of the tighter of the world AABB and the principal-axis box (from the mesh vertices)."""
    aabb = sorted(b.extents_mm, reverse=True)
    dims = aabb
    if b.mesh is not None and len(b.mesh.vertices) >= 4 and b.inertia is not None:
        w, vecs = np.linalg.eigh(np.array(b.inertia))
        P = (b.mesh.vertices - np.array(b.centroid_mm)) @ vecs
        obb = sorted(np.ptp(P, axis=0).tolist(), reverse=True)
        if np.prod(obb) < 0.98 * np.prod(aabb):
            dims = obb
    b.box_dims_mm = [float(x) for x in dims]


# ------------------------------------------------------------------ classification (proposal only)
def _ray_hits(mesh: trimesh.Trimesh, origin: np.ndarray, direction: np.ndarray) -> np.ndarray:
    """Distances along a ray to every triangle it crosses (vectorised Moller-Trumbore; no spatial index needed)."""
    if mesh is None or not len(mesh.faces):
        return np.zeros(0)
    tri = mesh.triangles
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    p = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, p)
    ok = np.abs(det) > 1e-12
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    s = origin - tri[:, 0]
    u = np.einsum("ij,ij->i", s, p) * inv
    q = np.cross(s, e1)
    v = (q @ direction) * inv
    d = np.einsum("ij,ij->i", e2, q) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (d > 1e-9)
    return np.sort(d[hit])


def _cavity(b: Body, wall: float) -> bool | None:
    """True when the middle of the body's box is EMPTY and walled on both sides along the thin axis (a skin around a
    cavity), False when it is in material or open on a side (a plate web, a ring former). None when undecidable."""
    if b.mesh is None or not len(b.mesh.faces) or b.inertia is None:
        return None
    centre = (np.array(b.bbox_mm[:3]) + np.array(b.bbox_mm[3:])) / 2
    ext = np.array(b.extents_mm)
    thin = np.zeros(3)
    thin[int(np.argmin(ext))] = 1.0
    votes = []
    for off in (0.0, 0.17, -0.17):                       # three parallel rays (robust to a hole exactly in the middle)
        o = centre.copy()
        long_ax = int(np.argmax(ext))
        o[long_ax] += off * ext[long_ax]
        up, dn = _ray_hits(b.mesh, o, thin), _ray_hits(b.mesh, o, -thin)
        votes.append(bool(len(up) and len(dn) and up[0] > 0.75 * wall and dn[0] > 0.75 * wall and len(up) % 2 == 0 and len(dn) % 2 == 0))
    return sum(votes) >= 2


def classify(b: Body, T) -> dict:
    d1, d2, d3 = (max(x, 1e-9) for x in b.box_dims_mm)
    feats = {"dims_mm": _r([d1, d2, d3], 2), "faces": b.n_faces}
    cyl = b.surface_area_pct.get("Cylinder", 0.0)
    feats["cylindrical_area_pct"] = _r(cyl, 1)

    def out(role, conf, reason, rule):
        lab = "high" if conf >= 0.75 else "medium" if conf >= 0.5 else "low"
        return {"role": role, "label": ROLE_LABEL[role], "confidence": _r(conf, 2), "confidence_label": lab,
                "rule_id": rule.rule_id, "rule_version": rule.version, "reason": f"{rule.rule_id}: {reason}", "features": feats}

    if b.kind == "surface":
        return out("skin", 0.55, f"open surface of {b.n_faces} face(s), {b.area_mm2 / 1e6:.3f} m2, no thickness; a skin-like "
                   "sheet (excluded from mass until it is a closed solid)", T.skin)
    V, A = b.volume_mm3 or 0.0, max(b.area_mm2, 1e-9)
    wall = 2 * V / A                                # exact for a thin slab/skin of uniform thickness
    fill = V / (d1 * d2 * d3)
    feats.update({"wall_mm": _r(wall, 3), "fill_ratio": _r(fill, 3)})
    hw, tb, sl, co, sk, cx, bk = T.hardware, T.tube, T.slab, T.core, T.skin, T.complex, T.block
    if d1 <= hw.max_length_mm and d2 <= hw.max_width_mm:
        sp = getattr(T, "small_plate", None)        # optional rule: older rule sets propose every small body as hardware
        if sp is not None and d3 / d2 <= sp.max_thickness_to_width_ratio and d1 >= sp.min_length_mm and cyl <= sp.max_cylindrical_area_pct:
            return out("rib_plate", 0.7, f"small flat body {d1:.1f} x {d2:.1f} x {d3:.1f} mm: thickness/width {d3 / d2:.2f} <= "
                       f"{sp.max_thickness_to_width_ratio:g}, length >= {sp.min_length_mm:g} mm and {cyl:.0f}% round surface <= "
                       f"{sp.max_cylindrical_area_pct:g}%: a small rib or plate, not a rod / pin / fastener", sp)
        conf = 0.85 if d1 <= 0.7 * hw.max_length_mm else 0.65
        return out("hardware", conf, f"small body {d1:.1f} x {d2:.1f} x {d3:.1f} mm (length <= {hw.max_length_mm:g} mm, "
                   f"width <= {hw.max_width_mm:g} mm)", hw)
    if d1 / d2 >= tb.min_length_to_width_ratio and d2 / d3 <= tb.max_cross_section_aspect_ratio and cyl >= tb.min_cylindrical_area_pct:
        conf = 0.9 if cyl >= 80 else 0.7
        return out("spar_tube", conf, f"long axis ratio {d1 / d2:.1f} >= {tb.min_length_to_width_ratio:g}, cross-section "
                   f"{d2:.1f} x {d3:.1f} mm (ratio {d2 / d3:.2f} <= {tb.max_cross_section_aspect_ratio:g}), {cyl:.0f}% cylindrical area", tb)
    flat = d3 / d2 <= sl.max_thickness_to_width_ratio
    solidity = wall / d3
    feats["solidity_ratio"] = _r(solidity, 3)
    if flat and solidity >= sl.min_solidity_ratio:
        if d3 >= co.min_thickness_mm:
            return out("core", 0.75, f"flat solid {d1:.0f} x {d2:.0f} x {d3:.1f} mm, solid through the thickness (solidity "
                       f"{solidity:.2f} >= {sl.min_solidity_ratio:g}) and {d3:.1f} mm >= {co.min_thickness_mm:g} mm thick: "
                       "core / solid panel (e.g. foam wing or tail core)", co)
        conf = 0.9 if d3 / d2 <= sl.max_thickness_to_width_ratio / 2 else 0.7
        return out("rib_plate", conf, f"flat slab {d1:.0f} x {d2:.0f} x {d3:.1f} mm: thickness/width {d3 / d2:.3f} <= "
                   f"{sl.max_thickness_to_width_ratio:g} and solid through the thickness (2V/A = {wall:.2f} mm, solidity "
                   f"{solidity:.2f} >= {sl.min_solidity_ratio:g}), thinner than {co.min_thickness_mm:g} mm", sl)
    thin = wall <= sk.max_wall_mm and d3 / wall >= sk.min_depth_to_wall_ratio
    cav = _cavity(b, wall) if thin else None
    feats["cavity"] = cav
    if thin and cav and d1 >= sk.min_length_mm:
        conf = 0.85 if b.n_faces < cx.min_face_count else 0.6
        return out("skin", conf, f"thin wall: effective thickness 2V/A = {wall:.2f} mm <= {sk.max_wall_mm:g} mm around an empty "
                   f"cavity, envelope {d1:.0f} x {d2:.0f} x {d3:.0f} mm (depth/wall {d3 / wall:.0f} >= {sk.min_depth_to_wall_ratio:g}, "
                   f"length >= {sk.min_length_mm:g} mm)", sk)
    if b.n_faces >= cx.min_face_count:
        return out("complex", 0.6, f"{b.n_faces} faces (>= {cx.min_face_count}) and no simple shape matched: many small "
                   "features, motor/electronics/bracket-like", cx)
    if flat:
        return out("rib_plate", 0.55, f"flat envelope {d1:.0f} x {d2:.0f} x {d3:.1f} mm (thickness/width {d3 / d2:.3f} <= "
                   f"{sl.max_thickness_to_width_ratio:g}) but not solid through the thickness (solidity {solidity:.2f}): pocketed or "
                   "flanged rib, plate, former or bulkhead", sl)
    if fill >= bk.min_fill_ratio:
        return out("block", 0.6 if fill >= 0.5 else 0.5, f"compact body {d1:.0f} x {d2:.0f} x {d3:.0f} mm filling "
                   f"{100 * fill:.0f}% of its box (>= {100 * bk.min_fill_ratio:.0f}%)", bk)
    if thin:
        return out("skin", 0.4, f"thin wall (2V/A = {wall:.2f} mm) but no clear enclosed cavity or shorter than "
                   f"{sk.min_length_mm:g} mm: a small shell, cover or bracket?", sk)
    return out("unknown", 0.2, f"no rule matched (box {d1:.0f} x {d2:.0f} x {d3:.0f} mm, wall {wall:.2f} mm, fill {fill:.2f})", bk)


# ------------------------------------------------------------------ cross-body: duplicates, mirrors, axes
def _size(b: Body) -> float:
    return b.volume_mm3 if b.kind == "solid" and b.volume_mm3 else b.area_mm2


def find_duplicates(bodies: list[Body], T) -> list[list[int]]:
    D = T.duplicate
    groups: list[list[int]] = []
    solids = sorted((b for b in bodies if b.kind == "solid" and b.volume_mm3 and b.volume_mm3 > 0), key=lambda b: (b.volume_mm3, b.index))
    for k, a in enumerate(solids):
        if a.duplicate_of is not None:
            continue
        grp = [a.index]
        for c in solids[k + 1:]:
            if (c.volume_mm3 - a.volume_mm3) / a.volume_mm3 * 100 > D.max_volume_diff_pct:
                break
            if c.duplicate_of is None and np.linalg.norm(np.subtract(a.centroid_mm, c.centroid_mm)) <= D.max_centroid_distance_mm:
                c.duplicate_of = a.index
                grp.append(c.index)
        if len(grp) > 1:
            groups.append(sorted(grp))
    for g in groups:
        for j in g[1:]:
            bodies[j].duplicate_of = g[0]
    return sorted(groups)


def find_mirror_pairs(bodies: list[Body], T) -> list[dict]:
    """Pairs related by a reflection about a plane normal to X, Y or Z: equal size, equal extents, centroids equal on the
    two in-plane axes, and reflected inertia equal (distinguishes a mirror copy from a translated copy of a chiral body)."""
    M = T.mirror
    cand = sorted((b for b in bodies if _size(b) > 0 and b.inertia is not None and b.duplicate_of is None), key=lambda b: (_size(b), b.index))
    scored = []
    for k, a in enumerate(cand):
        sa = _size(a)
        for c in cand[k + 1:]:
            if (_size(c) - sa) / sa * 100 > M.max_volume_diff_pct:
                break
            if a.kind != c.kind:
                continue
            ca, cc = np.array(a.centroid_mm), np.array(c.centroid_mm)
            if np.max(np.abs(np.subtract(a.extents_mm, c.extents_mm))) > M.extent_tolerance_mm:
                continue
            for ax in range(3):
                others = [x for x in range(3) if x != ax]
                if np.max(np.abs(ca[others] - cc[others])) > M.position_tolerance_mm:
                    continue
                if abs(ca[ax] - cc[ax]) <= 2 * M.position_tolerance_mm:
                    continue                      # same place: duplicate or coincident, not a mirror pair
                S = np.eye(3)
                S[ax, ax] = -1
                Ia, Ic = np.array(a.inertia), np.array(c.inertia)
                scale = max(np.abs(Ia).max(), 1e-12)
                err_m = np.abs(S @ Ia @ S - Ic).max() / scale * 100
                if err_m > M.inertia_tolerance_pct:
                    continue
                err = np.max(np.abs(ca[others] - cc[others])) + abs((_size(c) - sa) / sa)
                scored.append((round(float(err), 6), a.index, c.index, ax, float((ca[ax] + cc[ax]) / 2), float(err_m)))
    # prefer the plane most candidates agree on (an aircraft's centre plane), then the best match
    votes = [sum(1 for s in scored if s[3] == a) for a in range(3)]
    dom = max(range(3), key=lambda a: (votes[a], -a))
    scored.sort(key=lambda s: (s[3] != dom, s))
    used, pairs = set(), []
    for err, i, j, ax, plane, err_m in scored:
        if i in used or j in used:
            continue
        used |= {i, j}
        pairs.append({"a": i, "b": j, "axis": AXES[ax], "plane_mm": _r(plane, 2), "inertia_mismatch_pct": _r(err_m, 3),
                      "rule_id": M.rule_id})
    pairs.sort(key=lambda p: (p["a"], p["b"]))
    for p in pairs:
        bodies[p["a"]].mirror = {"partner": p["b"], "partner_label": bodies[p["b"]].label, "axis": p["axis"], "plane_mm": p["plane_mm"]}
        bodies[p["b"]].mirror = {"partner": p["a"], "partner_label": bodies[p["a"]].label, "axis": p["axis"], "plane_mm": p["plane_mm"]}
    return pairs


def principal_axes(bodies: list[Body], pairs: list[dict], T) -> dict:
    los = np.min([b.bbox_mm[:3] for b in bodies], axis=0)
    his = np.max([b.bbox_mm[3:] for b in bodies], axis=0)
    ext = his - los
    notes = []
    span, plane = None, None
    if pairs:
        votes: dict[str, list[float]] = {}
        for p in pairs:
            votes.setdefault(p["axis"], []).append(p["plane_mm"])
        ax = max(sorted(votes), key=lambda a: len(votes[a]))
        span = AXES.index(ax)
        plane = float(np.median(votes[ax]))
        notes.append(f"span axis {ax}: normal of the mirror plane {ax} = {plane:.1f} mm shared by {len(votes[ax])} of {len(pairs)} mirror pair(s)")
        conf = "medium"
    else:
        span = int(np.argmax(ext))
        notes.append(f"no mirror pairs: span axis {AXES[span]} taken as the longest extent")
        conf = "low"
    rest = [a for a in range(3) if a != span]
    length = max(rest, key=lambda a: (ext[a], -a))
    height = [a for a in rest if a != length][0]
    # rotation proposal: file length axis -> X (aft, sign kept), height -> Z (up, sign kept), span -> Y chosen so det(R) = +1
    R = np.zeros((3, 3))
    R[0, length] = 1.0
    R[2, height] = 1.0
    R[1, span] = 1.0
    if np.linalg.det(R) < 0:
        R[1, span] = -1.0
    notes.append("nose direction cannot be known from geometry: the file's +" + AXES[length] + " is assumed to point aft; "
                 "starboard follows from a right-handed frame. Check it in the viewer before confirming.")
    return {"bbox_mm": _r(list(los) + list(his), 1), "extents_mm": _r(ext, 1),
            "length_axis": AXES[length], "span_axis": AXES[span], "height_axis": AXES[height],
            "length_mm": _r(ext[length], 1), "span_mm": _r(ext[span], 1), "height_mm": _r(ext[height], 1),
            "mirror_plane": None if plane is None else {"axis": AXES[span], "at_mm": _r(plane, 2)},
            "rotation_to_aircraft": R.tolist(), "is_identity": bool(np.allclose(R, np.eye(3))),
            "confidence": conf, "rule_id": T.axes.rule_id, "notes": notes}


SCREEN_MAX_POINTS = 200           # sample points per body and direction for the mesh screen (deterministic stride)
SCREEN_MAX_TIME_S = 60.0          # total time for the mesh screen of all overlapping pairs; pairs beyond it stay "not screened"


def _winding(points: np.ndarray, tris: np.ndarray, chunk_elems: int = 2_000_000) -> np.ndarray:
    """Generalised winding number of each point w.r.t. a triangle mesh (|w| ~ 1 inside a closed mesh, 0 outside, 0.5 on it)."""
    out = np.zeros(len(points))
    if len(points) == 0 or len(tris) == 0:
        return out
    step = max(1, chunk_elems // len(tris))
    for s in range(0, len(points), step):
        p = points[s:s + step][:, None, :]
        a, b, c = tris[None, :, 0] - p, tris[None, :, 1] - p, tris[None, :, 2] - p
        la, lb, lc = np.linalg.norm(a, axis=2), np.linalg.norm(b, axis=2), np.linalg.norm(c, axis=2)
        det = np.einsum("ptk,ptk->pt", a, np.cross(b, c))
        den = la * lb * lc + np.einsum("ptk,ptk->pt", a, b) * lc + np.einsum("ptk,ptk->pt", b, c) * la + np.einsum("ptk,ptk->pt", c, a) * lb
        out[s:s + step] = np.arctan2(det, den).sum(axis=1) / (2 * np.pi)
    return np.abs(out)


def _surface_distance(points: np.ndarray, tris: np.ndarray, chunk_elems: int = 1_000_000) -> np.ndarray:
    """Exact distance from each point to the nearest triangle (brute force, chunked)."""
    from trimesh.triangles import closest_point
    out = np.full(len(points), np.inf)
    if not len(points) or not len(tris):
        return out
    step = max(1, chunk_elems // len(tris))
    for s in range(0, len(points), step):
        p = points[s:s + step]
        q = closest_point(np.tile(tris, (len(p), 1, 1)), np.repeat(p, len(tris), axis=0))
        out[s:s + step] = np.linalg.norm(q - np.repeat(p, len(tris), axis=0), axis=1).reshape(len(p), len(tris)).min(axis=1)
    return out


def screen_points(m: trimesh.Trimesh) -> np.ndarray:
    """Vertices, triangle centres and area-spread surface points of a body (a tube through a thin rib has no vertex inside it)."""
    from dronecad.dfm.geometry import stratified_points
    if not len(m.faces):
        return np.zeros((0, 3))
    return np.vstack([m.vertices, m.triangles_center, stratified_points(m, 4000)[0]])


def mesh_penetration(ma: trimesh.Trimesh, mb: trimesh.Trimesh, depth_mm: float, tol_mm: float = 0.0,
                     pa: np.ndarray | None = None, pb: np.ndarray | None = None, ta=None, tb=None) -> dict:
    """Fast screen on the tessellated meshes: vertices / triangle centres of one body that lie INSIDE the other (winding number
    > 0.75) by more than `depth_mm` + `tol_mm` (tol = the two bodies' tessellation deflections: a chord of a curved face can
    cut up to the deflection into a neighbour that only touches it). Coincident (bonded) faces sit on the surface and do not
    count. A pair with no such point is very likely clear; it is not a proof (edge-through-face crossings without a vertex
    inside are missed). Only closed, consistently wound meshes are used as the 'inside' test."""
    lo = np.maximum(ma.bounds[0], mb.bounds[0]) - depth_mm
    hi = np.minimum(ma.bounds[1], mb.bounds[1]) + depth_mm
    n, deepest, usable = 0, 0.0, 0
    from scipy.spatial import cKDTree
    thr = depth_mm + tol_mm
    for m1, m2, p1, t2, p2 in ((ma, mb, pa, tb, pb), (mb, ma, pb, ta, pa)):
        if not len(m1.faces) or not len(m2.faces) or not (m2.is_watertight and m2.is_winding_consistent):
            continue
        usable += 1
        pts = screen_points(m1) if p1 is None else p1
        pts = pts[np.all((pts >= lo) & (pts <= hi), axis=1)]
        if len(pts) > SCREEN_MAX_POINTS:
            pts = pts[np.linspace(0, len(pts) - 1, SCREEN_MAX_POINTS).astype(int)]
        if not len(pts):
            continue
        # the distance to points ON m2's surface is never below the true distance to it: points within `thr` of that cloud
        # cannot be deep inside, so only the rest go through the (expensive) winding number and exact distance
        tree = t2 if t2 is not None else cKDTree(screen_points(m2) if p2 is None else p2)
        far = tree.query(pts)[0] > thr
        pts = pts[far]
        if not len(pts):
            continue
        inside = pts[_winding(pts, m2.triangles) > 0.75]
        if not len(inside):
            continue
        dist = _surface_distance(inside, m2.triangles)
        deep = dist > thr
        n += int(deep.sum())
        if deep.any():
            deepest = max(deepest, float(dist[deep].max()))
    return {"penetrating_points": n, "deepest_mm_approx": _r(deepest, 3), "screened": usable > 0}


def _max_depth(rs) -> float:
    chk = next((c for c in rs.checks.checks if c.check_type == "interference"), None) if getattr(rs, "checks", None) else None
    return float(chk.parameters.get("max_interference_mm", 0.05)) if chk else 0.05


def interference(bodies: list[Body], T, rs) -> tuple[list[dict], dict]:
    """Existing interference check (validate.composite_checks.check_interference) applied pair by pair, limited to solid
    bodies whose bounding boxes overlap, capped by pair count, face count and time (each cap reported)."""
    from dronecad.validate.composite_checks import check_interference
    import cadquery as cq
    _wrap = cq.Shape.cast
    C = T.interference
    sol = [b for b in bodies if b.kind == "solid" and b.status != "INVALID" and b.duplicate_of is None]
    pairs = []
    for k, a in enumerate(sol):
        for c in sol[k + 1:]:
            A, B = a.bbox_mm, c.bbox_mm
            if A[3] < B[0] or B[3] < A[0] or A[4] < B[1] or B[4] < A[1] or A[5] < B[2] or B[5] < A[2]:
                continue
            ov = np.prod([max(0.0, min(A[k + 3], B[k + 3]) - max(A[k], B[k])) for k in range(3)])
            small = min(np.prod(a.extents_mm), np.prod(c.extents_mm))
            pairs.append((-round(float(ov / small) if small > 0 else 0.0, 6), a.n_faces + c.n_faces, a.index, c.index, a, c))
    # deterministic order: pairs whose boxes overlap most (likely real interpenetration) first, then cheapest
    pairs = [(a, c) for *_, a, c in sorted(pairs, key=lambda p: p[:4])]
    # mesh screen of EVERY overlapping pair (fast, approximate), so the capped exact B-rep check is spent on the pairs that
    # really penetrate instead of the first 25 by box overlap; pairs the screen did not reach (time cap) keep the old order
    depth = _max_depth(rs)
    screen: dict[tuple[int, int], dict] = {}
    spts: dict[int, np.ndarray] = {}
    trees: dict = {}
    t_s = time.monotonic()
    for a, c in progress.each(pairs, "Interference: mesh screen of overlapping body pairs"):
        if time.monotonic() - t_s > SCREEN_MAX_TIME_S:
            break
        if a.mesh is None or c.mesh is None:
            continue
        for b in (a, c):
            if b.index not in spts:
                from scipy.spatial import cKDTree
                spts[b.index] = screen_points(b.mesh)
                trees[b.index] = cKDTree(spts[b.index]) if len(spts[b.index]) else None
        r = mesh_penetration(a.mesh, c.mesh, depth, a.deflection_mm + c.deflection_mm, spts[a.index], spts[c.index],
                             trees[a.index], trees[c.index])
        if r.pop("screened"):
            screen[(a.index, c.index)] = r
    flagged = {k for k, v in screen.items() if v["penetrating_points"]}
    pairs.sort(key=lambda ac: (0 if (ac[0].index, ac[1].index) in flagged else 1,
                               -(screen.get((ac[0].index, ac[1].index)) or {}).get("deepest_mm_approx", 0.0)))
    out, checked, skipped_faces, t0, timed_out = [], 0, 0, time.monotonic(), False
    exact: set[tuple[int, int]] = set()
    for a, c in progress.each(pairs, "Interference: exact check of body pairs"):
        if checked >= C.max_pairs_count:
            break
        if a.n_faces + c.n_faces > C.max_pair_face_count:
            skipped_faces += 1
            continue
        if time.monotonic() - t0 > C.max_total_time_s:
            timed_out = True
            break
        checked += 1
        exact.add((a.index, c.index))
        pa = SimpleNamespace(part_no=a.label, shape=_wrap(a.shape))
        pc = SimpleNamespace(part_no=c.label, shape=_wrap(c.shape))
        try:
            for f in check_interference([pa, pc], rs):
                if f.status != "PASS":
                    d = f.to_dict()
                    nm = lambda b: b.label if b.name == b.label else f"{b.label} ({b.name})"      # noqa: E731
                    d["message"] = d["message"].replace(f"{a.label} and {c.label}", f"{nm(a)} and {nm(c)}")
                    d.update({"body": a.index, "other_body": c.index, "part_no": None, "check": "assembly.interference"})
                    out.append(d)
            sc = screen.get((a.index, c.index))
            if sc and sc["penetrating_points"] and not any(f.get("body") == a.index and f.get("other_body") == c.index for f in out):
                # the exact boolean found nothing although the mesh screen sees points well inside: never report that as clear
                out.append(_finding("assembly.interference", "WARN", f"{a.label} and {c.label}: the exact B-rep check found no overlap, but "
                                    f"{sc['penetrating_points']} mesh point(s) lie up to ~{sc['deepest_mm_approx']:g} mm inside the other body "
                                    "(the boolean may have failed on these bodies). Check this pair in CAD.", C, a.index, a.centroid_mm,
                                    "Measure the pair in CAD; repair either body if the boolean fails there too."))
                out[-1]["other_body"] = c.index
        except Exception as e:  # noqa: BLE001 - a failing boolean is reported, never hidden
            out.append(_finding("assembly.interference", "WARN", f"Interference of {a.label} and {c.label} could not be computed ({e}).",
                                C, a.index, a.centroid_mm, "Check both bodies for validity."))
    unconfirmed = sorted(((screen[k]["deepest_mm_approx"], k) for k in flagged - exact), reverse=True)
    lab = {b.index: b.label for b in bodies}
    if unconfirmed:
        out.append(_finding("assembly.interference_screen", "WARN",
                            f"{len(unconfirmed)} more body pair(s) appear to interpenetrate on the tessellated meshes (points of one body more "
                            f"than {depth:g} mm inside the other) but were not confirmed with the exact B-rep check (pair / time cap): "
                            + ", ".join(f"{lab[i]}/{lab[j]} (~{d:g} mm)" for d, (i, j) in unconfirmed[:30])
                            + (" ..." if len(unconfirmed) > 30 else "") + ".", C,
                            fix="Check these pairs in CAD (an embedded part that should be subtracted from a core, or a real clash); raise the "
                                "ING-INT-001 caps for exact volumes."))
    stats_screen = {"screened": len(screen), "screen_flagged": len(flagged), "screen_clear": len(screen) - len(flagged),
                    "screen_clear_unchecked": sum(1 for k in screen if k not in flagged and k not in exact),
                    "not_screened": len(pairs) - len(screen), "flagged_unconfirmed": len(unconfirmed),
                    "screen_tolerance": "rule depth + both bodies' tessellation deflection",
                    "screen_flagged_pairs": [{"a": i, "b": j, "a_label": lab[i], "b_label": lab[j], **screen[(i, j)],
                                              "exact_checked": (i, j) in exact} for (i, j) in sorted(flagged)],
                    "screen_method": "winding-number vertex-in-solid test on the tessellated meshes (approximate; not a proof of clearance)",
                    "screen_max_points": SCREEN_MAX_POINTS, "screen_max_time_s": SCREEN_MAX_TIME_S}
    stats = {"overlapping_pairs": len(pairs), "checked": checked, "skipped_face_cap": skipped_faces, **stats_screen,
             "not_checked_pair_cap": max(0, len(pairs) - checked - skipped_faces) if not timed_out else None,
             "timed_out": timed_out, "max_pairs": C.max_pairs_count, "max_pair_faces": C.max_pair_face_count}
    return out, stats


# ------------------------------------------------------------------ top level
@dataclass
class Assembly:
    filename: str
    root_name: str | None
    counts: dict
    bodies: list[Body]
    mirror_pairs: list[dict]
    duplicates: list[list[int]]
    axes: dict
    findings: list[dict]
    changes: list[dict]
    warnings: list[str]
    interference_stats: dict
    rules_from_file: bool
    timing_s: dict = field(default_factory=dict)

    def summary(self) -> dict:
        bs = self.bodies
        n = lambda f: sum(1 for b in bs if f(b))       # noqa: E731
        return {"bodies": len(bs), "closed": n(lambda b: b.kind == "solid"), "open_surfaces": n(lambda b: b.kind == "surface"),
                "repaired": n(lambda b: any(c["code"] == "ORIENTATION_FLIPPED" for c in b.changes)),
                "invalid": n(lambda b: b.status == "INVALID"), "valid_closed": n(lambda b: b.kind == "solid" and b.status in ("OK", "REPAIRED")),
                "mirror_pairs": len(self.mirror_pairs), "duplicate_groups": len(self.duplicates),
                "faces": self.counts.get("faces"), "triangles": sum(b.mesh_triangles for b in bs),
                "volume_trusted_cm3": _r(sum(b.volume_mm3 for b in bs if b.volume_trusted and b.volume_mm3) / 1000, 2),
                "roles": {r: n(lambda b, r=r: b.role.get("role") == r) for r in ROLES}}

    def to_dict(self) -> dict:
        return {"filename": self.filename, "root_name": self.root_name, "counts": self.counts, "summary": self.summary(),
                "axes": self.axes, "mirror_pairs": self.mirror_pairs, "duplicates": self.duplicates,
                "interference": self.interference_stats, "findings": self.findings, "changes": self.changes, "warnings": self.warnings,
                "rules_from_file": self.rules_from_file, "bodies": [b.to_dict() for b in self.bodies],
                "units": "mm (file units converted by the STEP/IGES reader); volumes mm3/cm3"}


def build_assembly(path: Path, raw: list[RawBody], counts: dict, root_name: str | None, rs=None, check_interference: bool = True) -> Assembly:
    T = thresholds(rs)
    tm: dict[str, float] = {}
    t = time.monotonic()
    bodies = [analyse_body(i, rb, T) for i, rb in enumerate(progress.each(raw, "Analysing bodies (validity, volume, free edges)"))]
    tm["bodies"] = time.monotonic() - t
    t = time.monotonic()
    for b in progress.each(bodies, "Meshing bodies"):
        mesh_body(b, T)
        box_dims(b)
    tm["mesh"] = time.monotonic() - t
    for b in progress.each(bodies, "Classifying bodies (roles)"):
        b.role = classify(b, T)
    progress.stage("Finding duplicate bodies and mirror pairs")
    dups = find_duplicates(bodies, T)
    pairs = find_mirror_pairs(bodies, T)
    for p in pairs:                       # mirror copies are the same part: propose the same role (the more confident one)
        a, c = bodies[p["a"]], bodies[p["b"]]
        if a.role["role"] != c.role["role"]:
            win, lose = (a, c) if (a.role["confidence"], -a.index) >= (c.role["confidence"], -c.index) else (c, a)
            old = lose.role
            lose.role = {**win.role, "confidence": _r(min(win.role["confidence"], 0.6), 2),
                         "confidence_label": "medium" if min(win.role["confidence"], 0.6) >= 0.5 else "low",
                         "reason": f"{T.mirror.rule_id}: mirror copy of {win.label} ({win.role['reason']}); on its own this body "
                                   f"was proposed as {old['role']} ({old['reason']})", "features": old["features"]}
    progress.stage("Finding the aircraft axes")
    axes = principal_axes(bodies, pairs, T) if bodies else {}
    F: list[dict] = []
    for b in bodies:
        if max(b.extents_mm) < T.min_size.min_extent_mm:
            b.issues.append(_issue("BODY_TOO_SMALL", "WARN", f"{b.label} is only {max(b.extents_mm):.3f} mm across (< {T.min_size.min_extent_mm:g} mm): "
                                   "probably a stray or degenerate body.", "Delete it in CAD if it is not a real part.", T.min_size, b.centroid_mm))
        if b.duplicate_of is not None:
            o = bodies[b.duplicate_of]
            b.issues.append(_issue("DUPLICATE_BODY", "WARN", f"{b.label} duplicates {o.label} (same volume within {T.duplicate.max_volume_diff_pct:g}% "
                                   f"and centroid within {T.duplicate.max_centroid_distance_mm:g} mm): probably imported twice.",
                                   "Exclude one of them on the confirm page (it would be counted twice in mass) or delete it in CAD.", T.duplicate, b.centroid_mm))
    # findings (geometry; mass findings are added when materials are confirmed)
    for b in bodies:
        for iss in b.issues:
            F.append(_finding(f"assembly.{iss['code'].lower()}", "WARN" if iss["severity"] in ("WARN", "INFO") and iss["code"] != "ZERO_VOLUME" else "FAIL",
                              iss["message"], SimpleNamespace(rule_id=iss["rule_id"], version=1), b.index, iss["location_mm"], iss["hint"]))
    flipped = [b for b in bodies if any(c["code"] == "ORIENTATION_FLIPPED" for c in b.changes)]
    F.append(_finding("assembly.orientation", "PASS", f"{len(flipped)} closed bod{'y' if len(flipped) == 1 else 'ies'} had reversed normals and "
                      "were flipped (no shape change, each logged as ORIENTATION_FLIPPED)" if flipped else "No body needed an orientation flip.",
                      T.orientation_repair))
    opens = [b for b in bodies if b.kind == "surface"]
    if not opens:
        F.append(_finding("assembly.open_surface", "PASS", "Every body is closed (no open surfaces).", T.open_surface))
    stats = {"overlapping_pairs": 0, "checked": 0, "skipped": "interference check disabled"}
    if check_interference and rs is not None:
        t = time.monotonic()
        inter, stats = interference(bodies, T, rs)
        tm["interference"] = time.monotonic() - t
        F.extend(inter)
        msg = (f"Interference: {stats['checked']} of {stats['overlapping_pairs']} bounding-box-overlapping body pairs checked exactly "
               f"({stats['skipped_face_cap']} skipped: more than {stats['max_pair_faces']} faces together"
               + (f"; {stats['not_checked_pair_cap']} not checked: pair cap {stats['max_pairs']} reached" if stats.get("not_checked_pair_cap") else "")
               + ("; stopped at the time limit" if stats["timed_out"] else "") + "). "
               + (f"Mesh screen of {stats.get('screened', 0)} pair(s): {stats.get('screen_clear', 0)} clear, {stats.get('screen_flagged', 0)} "
                  f"penetrating ({stats.get('flagged_unconfirmed', 0)} of them not confirmed exactly)"
                  + (f", {stats['not_screened']} not screened (open/inconsistent mesh or time cap)" if stats.get("not_screened") else "") + "."))
        # a pair is covered when it was checked exactly or the mesh screen found it clear (approximate)
        unchecked = max(0, stats["overlapping_pairs"] - stats["checked"] - stats.get("screen_clear_unchecked", 0))
        F.append(_finding("assembly.interference_coverage", "PASS" if unchecked == 0 else "WARN",
                          msg + ("" if unchecked == 0 else " Unchecked pairs may still interfere; this is not a full clash analysis."),
                          T.interference, fix="" if unchecked == 0 else "Raise the caps in ingest_classification.yaml (ING-INT-001) for a fuller check."))
    tri = sum(b.mesh_triangles for b in bodies)
    warnings = []
    if tri > T.viewer_mesh.max_total_triangle_count:
        warnings.append(f"VIEWER_MESH_LARGE: {tri} triangles (> {T.viewer_mesh.max_total_triangle_count}, {T.viewer_mesh.rule_id}); the viewer may be slow.")
    if counts.get("loose_faces") and not counts.get("loose_shells") and not counts.get("solids"):
        warnings.append("LOOSE_FACES: the file holds only loose faces; each face is its own surface body. Export bodies as solids or closed shells.")
    changes = [{"body": b.index, "label": b.label, **c} for b in bodies for c in b.changes]
    return Assembly(path.name, root_name, counts, bodies, pairs, dups, axes, F, changes, warnings, stats,
                    rules_from_file=getattr(T, "from_rules", True) is not False, timing_s={k: round(v, 2) for k, v in tm.items()})


def load_assembly(path: str | Path, rs=None, check_interference: bool = True) -> Assembly:
    """Read a STEP/IGES file body by body. Raises IngestError only when nothing at all is usable."""
    path = Path(path)
    ext = path.suffix.lower()
    t0 = time.monotonic()
    progress.stage("Reading the STEP/IGES file (names, colours, bodies)")
    shape, raw, root = read_with_names(path, ext)
    t_read = time.monotonic() - t0
    counts = count_bodies(shape)
    if not raw:
        raise IngestError("NO_SOLID", f"'{path.name}' has no faces or solids (only curves/points).",
                          "This looks like a 2D/wireframe file. For airfoils use DXF; otherwise export bodies as solids.")
    A = build_assembly(path, raw, counts, root, rs, check_interference)
    A.timing_s = {"read": round(t_read, 2), **A.timing_s, "total": round(time.monotonic() - t0, 2)}
    return A


# ------------------------------------------------------------------ mesh cache (so publish does not re-read a 60 MB file)
def save_meshes(A: Assembly, out: Path, source_sha256: str) -> None:
    arrs = {"sha256": np.array(source_sha256)}
    for b in A.bodies:
        arrs[f"v{b.index}"] = np.asarray(b.mesh.vertices, dtype=np.float64)
        arrs[f"f{b.index}"] = np.asarray(b.mesh.faces, dtype=np.int64)
    with open(out, "wb") as fh:
        np.savez_compressed(fh, **arrs)


def load_meshes(path: Path, source_sha256: str) -> dict[int, trimesh.Trimesh] | None:
    if not path.exists():
        return None
    z = np.load(path, allow_pickle=False)
    if str(z["sha256"]) != source_sha256:
        return None
    out = {}
    for k in z.files:
        if k.startswith("v"):
            i = int(k[1:])
            out[i] = trimesh.Trimesh(vertices=z[k], faces=z[f"f{i}"], process=False)
    return out


def fingerprint(d: dict) -> str:
    """Stable hash of an assembly dict without timings (used by tests and to detect re-ingest differences)."""
    import json
    return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()
