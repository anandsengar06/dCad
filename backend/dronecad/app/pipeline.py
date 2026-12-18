"""The two geometry jobs. Pure functions of (stored upload, confirmation, active rule set).

ingest_job : load + heal + propose units/orientation + classify + extract params  -> AWAITING_CONFIRMATION
publish_job: apply ONLY what the user confirmed, create parts, GLB, mass inputs   -> READY
"""
from __future__ import annotations

import json
import logging
import traceback
from pathlib import Path

import cadquery as cq
import numpy as np

from dronecad.geometry.analysis import analyse, apply_to_mesh
from dronecad.geometry.errors import IngestError
from dronecad.geometry.gltf import PartGeo, export_glb
from dronecad.geometry.ingest import load_cad
from dronecad.rules.ruleset import RuleSet

from dronecad import progress
from .db import Part, Upload
from .storage import get_store

log = logging.getLogger("dronecad.pipeline")

CODE = {"wing": "WNG", "horizontal_tail": "HTL", "vertical_tail": "VTL", "control_surface": "CSF",
        "fuselage": "FUS", "component": "CMP", "unknown": "UNK"}
PART_CLASSES = tuple(CODE)


def upload_dir(state_dir: Path, upload_id: int) -> Path:
    d = state_dir / "uploads" / str(upload_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def ensure_upload_files(state_dir: Path, upload_id: int) -> None:
    """Make sure this host has the upload's files (pulls from the artifact store if another host wrote them)."""
    get_store().sync_down(f"uploads/{upload_id}", upload_dir(state_dir, upload_id))


def push_upload_files(state_dir: Path, upload_id: int) -> None:
    get_store().sync_up(upload_dir(state_dir, upload_id), f"uploads/{upload_id}")


def original_path(state_dir: Path, up: Upload) -> Path:
    return upload_dir(state_dir, up.id) / f"original{up.ext}"


@progress.tracked("ingest", kind="upload", id_arg="upload_id")
def ingest_job(sm, state_dir: Path, rules_getter, upload_id: int) -> None:
    with sm() as s:
        up = s.get(Upload, upload_id)
        up.status, up.error = "INGESTING", None
        s.commit()
        try:
            ensure_upload_files(state_dir, upload_id)
            progress.stage("Reading the CAD file")
            L = load_cad(original_path(state_dir, up), rs=rules_getter(), allow_assembly=True)
            if L.source_kind == "assembly":          # multi-body file: per-body record, roles proposed, nothing applied yet
                from .assembly_service import ingest_record
                up.ingest = ingest_record(L, up, upload_dir(state_dir, upload_id))
                push_upload_files(state_dir, upload_id)
                up.status = "AWAITING_CONFIRMATION"
                s.commit()
                return
            mg = _mesh_guard(L, rules_getter())          # sliver / thin-wall guard of uploaded meshes, BEFORE the analysis; never changes the mesh (docs/REMAINING_SCOPE.md)
            progress.stage("Analysing the geometry")
            a = analyse(L.mesh, None if up.part_hint == "auto" else up.part_hint)
            up.ingest = {
                "source_kind": L.source_kind, "mesh_derived": L.mesh_derived, "volume_trusted": L.volume_trusted,
                "n_solids": len(L.solids) if L.source_kind == "brep" else 1,
                "changes": [c.to_dict() for c in L.changes], "warnings": L.warnings,
                "analysis": a.to_dict(),
            }
            if mg is not None:
                up.ingest["mesh_guard"] = mg
            try:                                     # fingerprint for remembering decisions across revisions (CHG-REM-001): computed once, here
                from .remember_service import single_fingerprint
                up.ingest["fingerprint"] = single_fingerprint(L.mesh, a.unit_scale)
            except Exception as e:  # noqa: BLE001  (a missing fingerprint only means the next revision is asked again)
                log.warning("fingerprint not stored: %s", e)
            try:                                     # preview in the file's own axes (scaled to the proposed mm) so the orientation can be checked before confirming
                export_glb([PartGeo("PREVIEW", apply_to_mesh(L.mesh, a.unit_scale, np.eye(3), np.zeros(3)), None, {"preview": True})],
                           upload_dir(state_dir, upload_id) / "preview.glb")
                push_upload_files(state_dir, upload_id)
            except Exception as e:  # noqa: BLE001  (the preview is a convenience; ingest never fails because of it)
                log.warning("preview.glb not written: %s", e)
            up.status = "AWAITING_CONFIRMATION"
        except IngestError as e:
            up.status, up.error = "FAILED", e.to_dict()
            progress.fail(f"{e.code}: {e.message}")
        except Exception as e:  # noqa: BLE001
            progress.fail(f"INTERNAL: {e}")
            log.error("ingest crashed: %s", traceback.format_exc())
            up.status, up.error = "FAILED", {"code": "INTERNAL", "message": f"Unexpected error while reading the file: {e}",
                                             "hint": "This is a bug; please report the file."}
        s.commit()


def _mesh_guard(L, rs) -> dict | None:
    """Run the mesh sliver guard (rule RMN-MSH-001) on an uploaded mesh; adds one loud, coded warning per WARN / FAIL finding to L.warnings.
    Returns the report, or None for B-rep uploads / rule sets without remaining.yaml. The mesh is never changed and a failure of the guard
    itself is reported, never swallowed."""
    if L.source_kind != "mesh" or getattr(rs, "remaining", None) is None:
        return None
    from dronecad.geometry.analysis import propose_units
    from dronecad.remaining import mesh_guard
    R = rs.remaining.mesh_guard
    try:
        scale = propose_units(L.mesh)[0]
        rep = mesh_guard.analyse(L.mesh, R, scale)
    except Exception as e:  # noqa: BLE001
        L.warnings.append(f"MESH_GUARD_FAILED: the mesh sliver guard ({R.rule_id}) could not run: {e}. Hint: check the mesh by hand before confirming.")
        return {"rule_id": R.rule_id, "verdict": "WARN", "error": str(e), "findings": [], "locations": [], "changed_geometry": False}
    for f in rep["findings"]:
        if f["status"] != "PASS":
            where = next((l["hint"] for l in rep["locations"] if (f["code"].startswith("MESH_THIN") and l["category"] == "thin_wall") or (not f["code"].startswith("MESH_THIN") and l["category"] != "thin_wall")), "")
            L.warnings.append(f"{f['code']} [{f['status']}, {f['rule_id']}]: {f['message']}" + (f" Where: {where}." if where else "") + (f" Hint: {f['hint']}" if f["hint"] else ""))
    return rep


def _transform_shape(shape: cq.Shape, scale: float, R, t) -> cq.Shape:
    """Scale then apply the rigid transform p' = R p + t (same math as geometry.analysis.apply_to_mesh)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    sh = shape.scale(scale) if scale != 1.0 else shape
    M = np.hstack([np.asarray(R, float), np.asarray(t, float)[:, None]])
    tr = gp_Trsf()
    tr.SetValues(*[float(M[i][j]) for i in range(3) for j in range(4)])
    return cq.Shape.cast(BRepBuilderAPI_Transform(sh.wrapped, tr, True).Shape())


def publish_job(sm, state_dir: Path, rules_getter, upload_id: int) -> None:
    rs: RuleSet = rules_getter()
    with sm() as s:
        up = s.get(Upload, upload_id)
        up.status = "PUBLISHING"
        s.commit()
        try:
            ensure_upload_files(state_dir, upload_id)
            c = up.confirm
            if (up.ingest or {}).get("source_kind") == "assembly":
                from .assembly_service import publish
                publish(s, state_dir, up, rs, Part)
                up.ruleset_id = rs.ruleset_id
                push_upload_files(state_dir, upload_id)
                up.status = "READY"
                s.commit()
                return
            L = load_cad(original_path(state_dir, up))
            a = analyse(L.mesh, c["part_class"], unit_scale=c["unit_scale"])
            if c.get("apply_orientation", True):
                R, t = np.array(a.rotation), np.array(a.translation_mm)
            else:
                R, t = np.eye(3), np.zeros(3)
            from .orientation_service import apply_to_rt, stamp
            R, t = apply_to_rt(s, up, R, t)           # saved orientation (90-degree steps) applied after the proposal: S @ (R p + t)
            stamp(up, s)
            # existing part numbers for this class in the project (excluding this upload's old ones)
            code = CODE[c["part_class"]]
            for old in list(up.parts):
                s.delete(old)
            s.flush()
            from .db import taken_part_codes
            taken = taken_part_codes(s, up.project_id, up.id, code)
            k = 1
            while f"{k:03d}" in taken:
                k += 1
            base = f"{code}-{k:03d}"

            geos, rows = [], []
            n = len(L.solids) if L.source_kind == "brep" else 1
            for i in range(n):
                no = base if n == 1 else f"{base}-{i + 1:02d}"
                if L.source_kind == "brep":
                    sh = _transform_shape(L.solids[i], c["unit_scale"], R, t)
                    mesh = apply_to_mesh(L.solid_meshes[i], c["unit_scale"], R, t)
                    vol_mm3, cen = sh.Volume(), sh.Center()
                    centroid = [cen.x, cen.y, cen.z]
                    trusted = True
                else:
                    sh, mesh = None, apply_to_mesh(L.solid_meshes[0], c["unit_scale"], R, t)
                    trusted = L.volume_trusted and mesh.is_watertight
                    vol_mm3 = float(mesh.volume) if trusted else None
                    centroid = [float(x) for x in (mesh.center_mass if trusted else mesh.bounds.mean(axis=0))]
                bb = mesh.bounds
                p = Part(upload_id=up.id, part_no=no, name=f"{c['part_class'].replace('_', ' ').title()} - {up.filename}"
                         + (f" [{i + 1}/{n}]" if n > 1 else ""),
                         part_class=c["part_class"], material_id=c.get("material_id"),
                         volume_m3=None if vol_mm3 is None else vol_mm3 * 1e-9,
                         centroid_m=[x * 1e-3 for x in centroid],
                         bbox_mm=[round(float(x), 3) for x in bb.flatten()], volume_trusted=trusted,
                         mesh_derived=L.mesh_derived)
                s.add(p)
                rows.append(p)
                geos.append(PartGeo(no, mesh, sh, {"part_class": c["part_class"], "mesh_derived": L.mesh_derived}))
            d = upload_dir(state_dir, up.id)
            export_glb(geos, d / "model.glb")
            if L.source_kind == "brep":
                comp = cq.Compound.makeCompound([g.shape for g in geos])
                cq.exporters.export(cq.Workplane(obj=comp), str(d / "normalized.step"), exportType="STEP")
            up.ruleset_id = rs.ruleset_id
            push_upload_files(state_dir, upload_id)
            up.status = "READY"
        except IngestError as e:
            s.rollback()
            up = s.get(Upload, upload_id)
            up.status, up.error = "FAILED", e.to_dict()
        except Exception as e:  # noqa: BLE001
            s.rollback()
            log.error("publish crashed: %s", traceback.format_exc())
            up = s.get(Upload, upload_id)
            up.status, up.error = "FAILED", {"code": "INTERNAL", "message": f"Unexpected error while publishing: {e}",
                                             "hint": "This is a bug; please report the file."}
        s.commit()


# ---------------------------------------------------------------- Phase 2: design generation
LIFTING = ("wing", "horizontal_tail", "vertical_tail", "control_surface")
PRINTABLE = LIFTING + ("fuselage",)


def _balance_into_package(pkg: Path, d, up, stored_parts, rs) -> None:
    """Centre of gravity and balance section of the package documents, from the point masses stored on the design (carried
    over from the previous version's options). A balance that cannot be computed is written as such, never hidden."""
    from dronecad.mass.balance import BalanceError
    from .balance_service import design_balance, project_design_target, refresh_package
    try:
        refresh_package(pkg, design_balance(d, up, stored_parts, rs, design_target=project_design_target(d)))
    except BalanceError as e:
        refresh_package(pkg, None, e)


def _thicken_geometry(solid, mesh, k: float):
    """Scale thickness (z) by k about the section's mid-plane; x (chord) and y (span) unchanged. Deterministic."""
    import cadquery as cq
    import numpy as np
    bb = solid.BoundingBox()
    zc = (bb.zmin + bb.zmax) / 2.0
    M = np.eye(4); M[2, 2] = k; M[2, 3] = zc * (1.0 - k)
    m = mesh.copy(); m.apply_transform(M)
    g = cq.Matrix([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, k, zc * (1.0 - k)]])
    return solid.transformGeometry(g), m


def build_section(method: str, solid, mesh, rs: RuleSet, base_no: str, part_class: str, o: dict, wingtip=None):
    """Run the section generator of `method` (print | composite | foam_plastic | epp_moulded) on one normalised solid. Shared by the
    single-design job and the assembly Make (bodies built 'by generator'); a GenerationError is the actionable reason it cannot.
    wingtip: the resolved generated tip (generate/wingtip.py TipSpec) or None.
    o['thickness_scale'] (> 1, set only by the 'thicker wing' fix-it copy): the wing/tail is made thicker about its mid-plane first."""
    k = o.get("thickness_scale")
    if k and abs(float(k) - 1.0) > 1e-9 and part_class in ("wing", "horizontal_tail"):
        solid, mesh = _thicken_geometry(solid, mesh, float(k))
    if wingtip is not None and method == "foam_plastic":
        from dronecad.generate.model import GenerationError
        raise GenerationError("WINGLET_METHOD_NOT_SUPPORTED", "A generated wingtip is made for printed, EPP moulded and composite wings; the foam + plastic "
                              "method does not build one yet (winglets.yaml WGL-SEL-001).", "Use the print, EPP moulded or composite method, or pick no tip.")
    if method == "composite":
        from dronecad.generate.composite_design import build_composite_design
        return build_composite_design(solid, mesh, rs, base_no, components=o.get("components") or None, control_surfaces=o.get("control_surfaces") or None,
                                      wingtip=wingtip, part_class=part_class, supports_accepted=tuple(o.get("supports_accepted") or ()))
    if method == "foam_plastic":
        from dronecad.generate.foam_design import build_foam_design
        return build_foam_design(solid, mesh, rs, base_no, components=o.get("components") or None, control_surfaces=o.get("control_surfaces") or None)
    if method == "epp_moulded":                         # EPP moulded shells + spar channel + push-fit pockets (docs/TECHNIQUES.md)
        from dronecad.generate.epp_design import build_epp_design
        return build_epp_design(solid, mesh, rs, base_no, part_class, components=o.get("components") or None,
                                control_surfaces=o.get("control_surfaces") or None,
                                options={"volume_per_month": o.get("volume_per_month"), "draft_fix": bool(o.get("draft_fix")), "round_nose": o.get("round_nose", True) is not False,
                                         "supports_accepted": list(o.get("supports_accepted") or ())}, wingtip=wingtip)
    from dronecad.generate.design import build_print_design
    from dronecad.generate.print_wing import PrintOptions
    opts = PrintOptions(o.get("printer_id"), o.get("material_id"), o.get("segments"), o.get("infill_pct"), tuple(o.get("supports_accepted") or ()))
    return build_print_design(solid, mesh, rs, opts, base_no, "fuselage" if part_class == "fuselage" else "wing", components=o.get("components") or None,
                              control_surfaces=o.get("control_surfaces") or None, quick_release=bool(o.get("quick_release")),
                              wingtip=wingtip, part_class=part_class)


def write_section_package(method: str, pkg: Path, res, rs: RuleSet, meta: dict, o: dict, need_spar: bool = True) -> None:
    """The package writer of `method` (same files as a single design of that method)."""
    if method == "composite":
        from dronecad.export.package import write_composite_package
        write_composite_package(pkg, res, rs, meta)
    elif method == "foam_plastic":
        from dronecad.export.package import write_foam_package
        write_foam_package(pkg, res, rs, meta)
    elif method == "epp_moulded":
        from dronecad.export.epp_package import write_epp_package
        write_epp_package(pkg, res, rs, meta)
    else:
        from dronecad.export.package import write_package
        from dronecad.generate.print_wing import PrintOptions, pick_rules
        opts = PrintOptions(o.get("printer_id"), o.get("material_id"), o.get("segments"), o.get("infill_pct"), tuple(o.get("supports_accepted") or ()))
        write_package(pkg, res, rs, pick_rules(rs, opts, need_spar=need_spar), meta)


# Measured split of a single design's build time per method (seconds on the demo wing, docs/PERFORMANCE.md "Build progress"):
# reading the CAD, building the parts and checks, writing the production files, making the 3D model. Used only to size the pieces
# of the overall percent; each piece then moves by its real counts (segments, parts, files).
BUILD_SHARES = {"print": {"load": 3, "build": 60, "files": 19, "model": 5},
                "epp_moulded": {"load": 2, "build": 109, "files": 4, "model": 5},
                "composite": {"load": 2, "build": 100, "files": 15, "model": 6},
                "foam_plastic": {"load": 2, "build": 100, "files": 15, "model": 6}}


@progress.tracked("make", kind="design", id_arg="design_id")
def generate_job(sm, state_dir: Path, rules_getter, design_id: int) -> None:
    """Generate a manufacturing design (print method) for a confirmed upload. Pure function of
    (normalised geometry, rule set, options); records the rule-set id and kernel versions."""
    import cadquery
    from dronecad.generate.model import GenerationError
    from dronecad.generate.orientation import tessellate
    from dronecad.generate.print_wing import PrintOptions

    from .db import Design, DesignPart
    rs: RuleSet = rules_getter()
    with sm() as s:
        d = s.get(Design, design_id)
        d.status, d.error, d.ruleset_id = "GENERATING", None, rs.ruleset_id
        d.kernel = {"cadquery": cadquery.__version__}
        s.commit()
        try:
            up = s.get(Upload, d.upload_id)
            if up.status != "READY" or not up.parts:
                raise GenerationError("UPLOAD_NOT_CONFIRMED", "The source geometry is not confirmed yet.", "Confirm the geometry first.")
            if d.method == "assembly":                              # one Make for a whole multi-body upload (app/assembly_make.py, docs/ASSEMBLY_MAKE.md)
                if (up.ingest or {}).get("source_kind") != "assembly":
                    raise GenerationError("NOT_AN_ASSEMBLY", f"'{up.filename}' is not a multi-body assembly.", "Use a build method for single sections.")
                from .assembly_make import run_make
                run_make(s, state_dir, d, up, rs)
                if ((d.options or {}).get("corrected_copy") or {}).get("note"):
                    d.notes = [d.options["corrected_copy"]["note"]] + list(d.notes or [])
                d.status = "READY"
                s.commit()
                return
            if (up.ingest or {}).get("source_kind") == "assembly":
                raise GenerationError("ASSEMBLY_NOT_SUPPORTED", f"'{up.filename}' is a multi-body assembly ({len(up.parts)} parts); design "
                                      "generation builds one wing, tail or fuselage section at a time.",
                                      "Export the lifting surface or fuselage you want to build as its own STEP file and upload it.")
            if len(up.parts) != 1:
                raise GenerationError("ASSEMBLY_NOT_SUPPORTED", f"The upload has {len(up.parts)} solids; design generation needs one wing/tail solid.", "Upload one lifting surface per file.")
            src = up.parts[0]
            if src.part_class not in PRINTABLE:
                raise GenerationError("UNSUPPORTED_PART_CLASS", f"The print generator builds lifting surfaces and fuselage sections; this part is '{src.part_class}'.",
                                      "Components (servo, strobe, battery) are integrated into a section in Phase 3, not printed on their own.")
            ph = progress.Phases(BUILD_SHARES.get(d.method, BUILD_SHARES["print"]))
            ph.next("load", "Reading the CAD")
            ensure_upload_files(state_dir, up.id)
            step = upload_dir(state_dir, up.id) / "normalized.step"
            if not step.exists():
                raise GenerationError("NO_B_REP", "This upload is mesh-derived and has no B-rep to build from.", "Upload a STEP/IGES file.")
            solid = cq.importers.importStep(str(step)).val().Solids()[0]
            mesh = tessellate(solid, 0.05)
            o = d.options
            opts = PrintOptions(o.get("printer_id"), o.get("material_id"), o.get("segments"), o.get("infill_pct"), tuple(o.get("supports_accepted") or ()))
            tipspec = None
            if o.get("wingtip"):                                    # generated wingtip (docs/WINGLETS.md): resolved from the validated winglets.yaml only
                from dronecad.generate.wingtip import resolve_spec, step_dir
                tipspec = resolve_spec(rs, o["wingtip"], step_dir(state_dir))
                if o.get("fuselage_upload_id"):
                    raise GenerationError("WINGLET_METHOD_NOT_SUPPORTED", "A generated wingtip is not added to a joined wing + fuselage design yet.",
                                          "Pick the tip on the wing's own design, or pick no tip.")
            ph.next("build", "Building the parts and checks")
            if d.method in ("composite", "foam_plastic", "epp_moulded"):
                res = build_section(d.method, solid, mesh, rs, src.part_no, src.part_class, o, wingtip=tipspec)
            elif o.get("fuselage_upload_id"):
                from dronecad.generate.joint_wf import build_wing_fuselage_design
                fu = s.get(Upload, o["fuselage_upload_id"])
                ensure_upload_files(state_dir, fu.id)
                fstep = upload_dir(state_dir, fu.id) / "normalized.step"
                if not fstep.exists():
                    raise GenerationError("NO_B_REP", "The fuselage upload has no B-rep.", "Upload a STEP/IGES fuselage.")
                fsolid = cq.importers.importStep(str(fstep)).val().Solids()[0]
                res = build_wing_fuselage_design(solid, mesh, fsolid, tessellate(fsolid, 0.05), rs, opts, src.part_no, fu.parts[0].part_no,
                                                 o.get("wing_x_mm"), 0.0, components=o.get("components") or None,
                                                 control_surfaces=o.get("control_surfaces") or None, quick_release=bool(o.get("quick_release")))
            else:
                res = build_section("print", solid, mesh, rs, src.part_no, src.part_class, o, wingtip=tipspec)
            R = res.summary
            # persist parts
            stored = []
            for p in res.parts:
                bb = p.shape.BoundingBox()
                c = p.shape.Center()
                stored.append(DesignPart(design_id=d.id, part_no=p.part_no, name=p.name, kind=p.kind, material_id=p.material_id,
                                 material_rule_id=p.material_rule_id, process=p.process, standard=p.standard, qty=p.qty,
                                 mass_kg=p.mass_kg, mass_note=p.mass_note, volume_m3=p.shape.Volume() * 1e-9,
                                 centroid_m=[c.x * 1e-3, c.y * 1e-3, c.z * 1e-3],
                                 bbox_mm=[round(v, 3) for v in (bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax)],
                                 features=[f.to_dict() for f in p.features], orientation=p.orientation))
                s.add(stored[-1])
            # the generator's explicit joint list (generate/model.py joint_list) rides with the summary: work instructions, BOM and the
            # Assembly tab read it instead of inferring joints from touching parts
            d.summary, d.findings, d.notes, d.plates = {**res.summary, "joints": res.joints}, [f.to_dict() for f in res.findings], res.notes, res.plates
            if (o.get("corrected_copy") or {}).get("note"):          # fix-it: "Corrected copy of vN: <fixes> (rule ids)" (docs/FIX_IT.md)
                d.notes = [o["corrected_copy"]["note"]] + list(d.notes or [])
            # files
            out = upload_dir(state_dir, up.id).parent.parent / "designs" / str(d.id)
            meta = {"design_label": f"{up.project.name} / design v{d.number} ({src.part_no})", "ruleset_id": rs.ruleset_id,
                    "placeholder_files": list(rs.placeholder_files), "method": d.method, "design_id": d.id}
            ph.next("files", "Writing the production files")
            write_section_package(d.method, out / "package", res, rs, meta, o, need_spar=src.part_class != "fuselage" or bool(o.get("fuselage_upload_id")))
            if (res.extra or {}).get("wingtip"):
                from dronecad.generate.wingtip import write_package_files
                write_package_files(out / "package", res.extra["wingtip"]["tip"], solid)
            ph.next("model", "Making the 3D model")
            _balance_into_package(out / "package", d, up, stored, rs)
            from dronecad.generate.wingtip import tessellate_tip

            def _mesh(p):                     # parts that carry a generated tip get the fine display mesh, so the smooth tip does not look faceted
                return tessellate_tip(p.shape) if any(f.kind == "wingtip" for f in p.features) else tessellate(p.shape, 0.05)
            geos = [PartGeo(p.part_no, _mesh(p), p.shape, {"kind": p.kind, "process": p.process, "material": p.material_id})
                    for p in progress.each(res.parts, "Making the 3D model")]
            export_glb(geos, out / "model.glb")
            get_store().sync_up(out, f"designs/{d.id}")
            ph.done()
            d.status = "READY"
        except GenerationError as e:
            s.rollback()
            d = s.get(Design, design_id)
            d.status, d.error = "FAILED", e.to_dict()
            progress.fail(f"{e.code}: {e.message}")
        except Exception as e:  # noqa: BLE001
            s.rollback()
            log.error("generate crashed: %s", traceback.format_exc())
            d = s.get(Design, design_id)
            d.status, d.error = "FAILED", {"code": "INTERNAL", "message": f"Unexpected error while generating: {e}", "hint": "This is a bug; please report it."}
            progress.fail(f"INTERNAL: {e}")
        s.commit()
