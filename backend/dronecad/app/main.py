"""FastAPI app. Run:  uvicorn dronecad.app.main:app   (see README)."""
from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from dronecad.geometry.ingest import SUPPORTED
from dronecad.geometry.native_formats import native_format_message

REFERENCE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".pdf", ".svg", ".dxf"}      # sketches and reference images: stored, never silently turned into geometry
from dronecad.mass.rollup import PartMassInput, part_mass, rollup
from dronecad.rules import RuleSetManager

from .db import Design, Part, Project, Upload, make_engine, make_sessionmaker
from .jobs import JobRunner
from .pipeline import PART_CLASSES, ensure_upload_files, original_path, upload_dir
from .settings import Settings
from .storage import get_store

PartClass = Literal["wing", "horizontal_tail", "vertical_tail", "control_surface", "fuselage", "component", "unknown"]


class ConfirmIn(BaseModel):
    part_class: PartClass
    unit_scale: float = Field(gt=0, description="factor that converts file units to mm")
    apply_orientation: bool = True
    material_id: Optional[str] = None
    accept_unit_scale: bool = Field(False, description="must be true when ingest flagged the unit scale for confirmation")
    confirmed_by: str = Field(min_length=1)
    confirmed_params: dict = Field(default_factory=dict, description="user-edited values; geometry is not altered by them")


class DesignIn(BaseModel):
    method: Literal["print", "composite", "foam_plastic", "metal", "hybrid"] = "print"
    printer_id: Optional[str] = None
    material_id: Optional[str] = None
    segments: Optional[int] = Field(None, ge=1, le=40)
    infill_pct: Optional[float] = Field(None, ge=0, le=100)
    fuselage_upload_id: Optional[int] = Field(None, description="mount this wing on that confirmed fuselage upload")
    wing_x_mm: Optional[float] = None
    components: list[dict] = Field(default_factory=list, description="components to install: [{component_id, label, span_frac, chord_frac, rotate_90}]")
    quick_release: bool = Field(False, description="tool-free quick-release segment joints (plug-and-play)")
    default_retention: Literal["screws", "snap", "auto"] = Field("screws", description="hatch cover retention for components that do not set their own 'retention'")
    control_surfaces: list[dict] = Field(default_factory=list, description="control surfaces: [{name, polygon_mm} or {name, span_from_frac, span_to_frac, hinge_chord_frac}] (composite/foam_plastic here; print via /control-surfaces)")
    created_by: str = Field(min_length=1)


class ControlSurfacesIn(BaseModel):
    control_surfaces: list[dict]
    created_by: str = Field(min_length=1)


class ComponentsIn(BaseModel):
    components: list[dict]
    created_by: str = Field(min_length=1)
    default_retention: Optional[Literal["screws", "snap", "auto"]] = Field(None, description="hatch retention default; None keeps the design's current default")


def _with_retention(items, default):
    """Fill each component's 'retention' from the design default; 422 with the actionable message on a bad value."""
    from dronecad.generate.components import with_default_retention
    from dronecad.generate.model import GenerationError
    try:
        return with_default_retention(items, default or "screws")
    except GenerationError as e:
        raise HTTPException(422, f"{e.message} {e.hint}")


class PointMassesIn(BaseModel):
    point_masses: list = Field(description="[{name, mass_g, x_mm, y_mm, z_mm, box_mm?: [dx, dy, dz]}] in the design frame "
                                           "(X aft, Y starboard, Z up); not mirrored. [] clears the list.")
    updated_by: str = Field(min_length=1, max_length=100)


class RulePreviewIn(BaseModel):
    file: str
    yaml_text: str


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    parent_id: int | None = None
    kind: str = Field(default="project", pattern="^(project|master)$")
    code: str = Field(default="", max_length=20)
    description: str = Field(default="", max_length=1000)


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    parent_id: int | None = None
    move: bool = False                     # parent_id is only applied when move is true (null = move to top level)
    code: str | None = Field(default=None, max_length=20)
    description: str | None = Field(default=None, max_length=1000)


class MaterialIn(BaseModel):
    material_id: Optional[str]


def create_app(settings: Settings | None = None) -> FastAPI:
    st = settings or Settings.from_env()
    engine = make_engine(st.database_url)
    sm = make_sessionmaker(engine)
    rules = RuleSetManager(st.config_dir / "rules", st.config_dir / "schemas", st.state_dir / "rules_state")
    runner = JobRunner(st.job_backend, sm, st.state_dir, lambda: rules.active, st.redis_url)
    from .impact import trace_impact
    rules.impact_fn = lambda old, new, ch: trace_impact(sm, old, new, ch)
    app = FastAPI(title="DroneCAD API", version="0.3.0")
    app.state.rules, app.state.sm, app.state.settings = rules, sm, st

    def db():
        with sm() as s:
            yield s

    def get_upload(s, uid: int) -> Upload:
        up = s.get(Upload, uid)
        if not up:
            raise HTTPException(404, f"upload {uid} not found")
        return up

    def part_dict(p: Part, rs) -> dict:
        n = part_mass(PartMassInput(p.part_no, p.name, p.volume_m3, tuple(p.centroid_m) if p.centroid_m else None,
                                    p.material_id, p.volume_trusted), rs)
        d = n.to_dict()
        return {"part_no": p.part_no, "name": p.name, "part_class": p.part_class, "upload_id": p.upload_id,
                "material_id": p.material_id, "bbox_mm": p.bbox_mm, "mesh_derived": p.mesh_derived,
                "volume_cm3": None if p.volume_m3 is None else round(p.volume_m3 * 1e6, 3),
                "volume_trusted": p.volume_trusted, "mass": d,
                "status": "OK" if d["complete"] else "INCOMPLETE"}

    def upload_dict(up: Upload) -> dict:
        return {"id": up.id, "project_id": up.project_id, "filename": up.filename, "status": up.status,
                "part_hint": up.part_hint, "error": up.error, "ingest": up.ingest, "confirm": up.confirm,
                "ruleset_id": up.ruleset_id, "rules_stale": bool(up.ruleset_id and up.ruleset_id != rules.active.ruleset_id),
                "created_at": up.created_at.isoformat(), "sha256": up.sha256}

    @app.get("/api/health")
    def health():
        return {"ok": True, "ruleset_id": rules.active.ruleset_id, "startup_issues": len(rules.startup_issues)}

    @app.get("/api/rules/active")
    def rules_active():
        rs = rules.active
        return {**rs.summary(),
                "disclaimer": "Rule checks against the configured rule set only; not a structural analysis or certification.",
                "print_defaults": {"infill_pct": rs.process("print").default_infill_pct, "layer_height_mm": rs.process("print").layer_height_mm,
                                   "wall_line_count": rs.process("print").wall_line_count, "line_width_mm": rs.process("print").line_width_mm},
                "printers": [{"id": p.id, "vendor": p.vendor, "model": p.model, "build_volume_mm": p.build_volume_mm,
                              "nozzle_diameter_mm": p.nozzle_diameter_mm, "nozzle_material": p.nozzle_material, "enclosed": p.enclosed,
                              "supported_materials": p.supported_materials, "default": p.id == rs.printers.default_printer}
                             for p in rs.printers.printers],
                "materials": [{"id": m.id, "family": m.family, "density_kg_m3": m.density_kg_m3,
                               "mass_allowance_pct": m.mass_allowance_pct, "rule_id": m.rule_id,
                               "processes": m.processes} for m in rs.materials.materials]}

    @app.get("/api/dashboard")
    def dashboard(s=Depends(db)):
        s.expire_all()
        rs = rules.active
        projects, tot_mass, tot_designs, open_warn, open_fail, parts_n = [], 0.0, 0, 0, 0, 0
        for p in s.query(Project).order_by(Project.id.desc()):
            ups = []
            for u in p.uploads:
                a = (u.ingest or {}).get("analysis") or {}
                prm = a.get("params") or {}
                ups.append({"id": u.id, "filename": u.filename, "status": u.status,
                            "part_class": (u.confirm or {}).get("part_class") or a.get("part_class"),
                            "plan": {k: prm.get(k) for k in ("semispan_mm", "root_chord_mm", "tip_chord_mm", "le_sweep_deg")} if "semispan_mm" in prm else None})
                parts_n += len(u.parts)
            ds = s.query(Design).filter(Design.project_id == p.id).order_by(Design.id.desc()).all()
            latest = next((d for d in ds if d.status == "READY"), None) or (ds[0] if ds else None)
            row = {"id": p.id, "name": p.name, "created_at": p.created_at.isoformat(), "uploads": ups, "designs": len(ds), "latest_design": None}
            if latest:
                f = [x for x in (latest.findings or []) if x["check"] != "analysis.structural"]
                row["latest_design"] = {"id": latest.id, "number": latest.number, "status": latest.status, "state": latest.state,
                                        "method": latest.method, "summary": latest.summary, "error": latest.error,
                                        "warn": sum(1 for x in f if x["status"] == "WARN"), "fail": sum(1 for x in f if x["status"] == "FAIL")}
                if latest.status == "READY":
                    tot_designs += 1
                    tot_mass += (latest.summary or {}).get("panel_mass_kg", 0.0)
                    open_warn += row["latest_design"]["warn"]
                    open_fail += row["latest_design"]["fail"]
            projects.append(row)
        # mission log: newest first
        events = []
        for p in s.query(Project):
            for u in p.uploads:
                events.append((u.created_at, f"File uploaded {u.filename} / {p.name}", "upload"))
                if (u.confirm or {}).get("confirmed_at"):
                    events.append((datetime.fromisoformat(u.confirm["confirmed_at"]), f"Geometry confirmed {u.filename} as {u.confirm.get('part_class', '').replace('_', ' ')}", "confirm"))
            for dd in s.query(Design).filter(Design.project_id == p.id):
                events.append((dd.created_at, f"Design v{dd.number} {dd.method.replace('_', ' ')} {dd.status.lower()} / {p.name}", "design"))
        for a in rules.audit():
            if a.get("event") in ("activated", "proposed", "rejected", "startup_fallback"):
                events.append((datetime.fromisoformat(a["ts"]), f"Rule set {a['event']} {a.get('file', '')}".strip(), "rules"))
        utc = lambda t: (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)      # SQLite drops the timezone
        events = [(utc(t), txt, k) for t, txt, k in events]
        events.sort(key=lambda e: e[0], reverse=True)
        activity = [{"ts": t.isoformat(), "text": txt, "kind": k} for t, txt, k in events[:14]]
        featured = None
        best = s.query(Design).filter(Design.status == "READY").order_by(Design.id.desc()).first()
        if best:
            bp = s.get(Project, best.project_id)
            up0 = s.get(Upload, best.upload_id)
            prm = ((up0.ingest or {}).get("analysis") or {}).get("params") or {}
            featured = {"project_id": bp.id, "project_name": bp.name, "design_id": best.id, "number": best.number, "method": best.method, "summary": best.summary,
                        "ruleset_id": best.ruleset_id, "part_class": (up0.confirm or {}).get("part_class"),
                        "params": {k: prm.get(k) for k in ("semispan_mm", "root_chord_mm", "tip_chord_mm", "le_sweep_deg", "dihedral_deg", "length_mm", "max_width_mm", "max_height_mm")},
                        "plan": {k: prm.get(k) for k in ("semispan_mm", "root_chord_mm", "tip_chord_mm", "le_sweep_deg")} if "semispan_mm" in prm else None}
        return {"activity": activity, "featured": featured,
                "stats": {"uploads": sum(len(pr["uploads"]) for pr in projects), "projects": len(projects), "designs": tot_designs, "parts": parts_n, "panel_mass_g": round(tot_mass * 1000, 1),
                          "open_warnings": open_warn, "open_failures": open_fail},
                "ruleset": {"id": rs.ruleset_id, "placeholder_files": len(rs.placeholder_files), "rule_count": len(rs.rule_index)},
                "printers": [{"id": x.id, "model": f"{x.vendor} {x.model}", "build_volume_mm": x.build_volume_mm, "enclosed": x.enclosed,
                              "nozzle": f"{x.nozzle_diameter_mm:g} mm {x.nozzle_material.replace('_', ' ')}", "materials": x.supported_materials,
                              "default": x.id == rs.printers.default_printer} for x in rs.printers.printers],
                "projects": projects}

    @app.post("/api/rules/preview")
    def rules_preview(body: RulePreviewIn):
        """Live validation + diff + impact on stored designs for an Admin edit. Stores nothing."""
        return rules.preview_edit(body.file, body.yaml_text)

    @app.get("/api/projects")
    def list_projects(s=Depends(db)):
        out = []
        for p in s.query(Project).order_by(Project.id.desc()):
            out.append({"id": p.id, "name": p.name, "created_at": p.created_at.isoformat(),
                        "uploads": [{"id": u.id, "filename": u.filename, "status": u.status} for u in p.uploads]})
        return out

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectIn, s=Depends(db)):
        if body.parent_id is not None and not s.get(Project, body.parent_id):
            raise HTTPException(404, f"Parent project {body.parent_id} not found.")
        p = Project(name=body.name.strip(), parent_id=body.parent_id, kind=body.kind, code=body.code.strip().upper(), description=body.description)
        s.add(p); s.commit()
        return {"id": p.id, "name": p.name, "parent_id": p.parent_id, "kind": p.kind, "code": p.code}

    @app.patch("/api/projects/{pid}")
    def patch_project(pid: int, body: ProjectPatch, s=Depends(db)):
        from dronecad.app import master as mst
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        if body.move:
            if body.parent_id is not None:
                if not s.get(Project, body.parent_id):
                    raise HTTPException(404, f"Parent project {body.parent_id} not found.")
                if mst.would_cycle(s, pid, body.parent_id):
                    raise HTTPException(422, "A project cannot be moved inside itself or one of its own sub-projects.")
            p.parent_id = body.parent_id
        if body.name is not None: p.name = body.name.strip()
        if body.code is not None: p.code = body.code.strip().upper()
        if body.description is not None: p.description = body.description
        s.commit()
        return {"id": p.id, "name": p.name, "parent_id": p.parent_id, "code": p.code}

    @app.get("/api/master-tree")
    def master_tree(s=Depends(db)):
        """All top-level projects as trees with rolled-up numbers."""
        from dronecad.app import master as mst
        return [mst.node(s, p, rules.active.ruleset_id) for p in mst.children(s, None)]

    @app.get("/api/projects/{pid}/tree")
    def project_tree(pid: int, s=Depends(db)):
        from dronecad.app import master as mst
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        return mst.node(s, p, rules.active.ruleset_id)

    @app.get("/api/projects/{pid}/vault")
    def project_vault(pid: int, s=Depends(db)):
        from dronecad.app import master as mst
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        return mst.vault(st.state_dir, s, p)

    @app.get("/api/projects/{pid}/vault/file")
    def vault_file(pid: int, project_id: int, path: str, s=Depends(db)):
        from dronecad.app import master as mst
        root = s.get(Project, pid)
        q = s.get(Project, project_id)
        if not root or not q or (q.id != root.id and q.id not in {x.id for x in mst.descendants(s, root.id)}):
            raise HTTPException(404, "file not in this project")
        for f in mst.vault_files(st.state_dir, s, q):
            if f["path"] == path:
                return FileResponse(f["src"], filename=path.rsplit("/", 1)[-1])
        raise HTTPException(404, "file not found")

    @app.get("/api/projects/{pid}/master-package")
    def master_package(pid: int, s=Depends(db)):
        from fastapi.responses import Response
        from dronecad.app import master as mst
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        data = mst.master_zip(st.state_dir, s, p, rules.active.ruleset_id)
        return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{mst.slug(p.code or p.name)}-master-package-DRAFT.zip"'})

    @app.get("/api/projects/{pid}")
    def get_project(pid: int, s=Depends(db)):
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        return {"id": p.id, "name": p.name, "parent_id": p.parent_id, "kind": p.kind, "code": p.code, "description": p.description,
                "uploads": [upload_dict(u) for u in p.uploads]}

    @app.post("/api/projects/{pid}/uploads", status_code=201)
    async def upload(pid: int, file: UploadFile = File(...), part_hint: str = Form("auto"), s=Depends(db)):
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        name = Path(file.filename or "upload").name
        ext = Path(name).suffix.lower()
        reference = ext in REFERENCE_EXT
        if ext not in SUPPORTED and not reference:
            native = native_format_message(ext)
            if native:
                raise HTTPException(415, native)
            raise HTTPException(415, f"File type '{ext}' is not supported. 3D CAD: {', '.join(sorted(SUPPORTED))}. "
                                     f"Sketches and reference images: {', '.join(sorted(REFERENCE_EXT))}.")
        if part_hint != "auto" and part_hint not in PART_CLASSES:
            raise HTTPException(422, f"part_hint must be 'auto' or one of {PART_CLASSES}")
        data = await file.read()
        if len(data) > st.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"File is larger than {st.max_upload_mb} MB.")
        if not data:
            raise HTTPException(422, "The uploaded file is empty.")
        up = Upload(project_id=pid, filename=name, ext=ext, sha256=hashlib.sha256(data).hexdigest(), part_hint=part_hint,
                    status="REFERENCE" if reference else "UPLOADED")
        s.add(up); s.commit()
        original_path(st.state_dir, up).write_bytes(data)       # the original is stored once and never modified
        get_store().sync_up(upload_dir(st.state_dir, up.id), f"uploads/{up.id}")
        if not reference:
            runner.enqueue("ingest", up.id)
        s.refresh(up)
        return upload_dict(up)

    @app.get("/api/uploads/{uid}")
    def get_upload_ep(uid: int, s=Depends(db)):
        s.expire_all()
        return upload_dict(get_upload(s, uid))

    @app.post("/api/uploads/{uid}/confirm")
    def confirm(uid: int, body: ConfirmIn, s=Depends(db)):
        up = get_upload(s, uid)
        if up.status not in ("AWAITING_CONFIRMATION", "READY"):
            raise HTTPException(409, f"Upload is {up.status}; it can only be confirmed when AWAITING_CONFIRMATION (or re-confirmed when READY).")
        a = up.ingest["analysis"]
        if a["unit_needs_confirmation"] and not body.accept_unit_scale:
            raise HTTPException(422, "The unit scale was flagged during ingest and needs your explicit confirmation: "
                                     + " ".join(n for n in a["notes"] if "unit" in n.lower() or "metre" in n.lower() or "inch" in n.lower())
                                     + " Send accept_unit_scale=true with the unit_scale you choose.")
        if body.material_id:
            try:
                rules.active.material(body.material_id)
            except StopIteration:
                raise HTTPException(422, f"Unknown material '{body.material_id}' in rule set {rules.active.ruleset_id}.")
        up.confirm = {**body.model_dump(), "confirmed_at": datetime.now(timezone.utc).isoformat(),
                      "detected_params": a["params"], "proposed_unit_scale": a["unit_scale"]}
        s.commit()
        runner.enqueue("publish", up.id)
        s.refresh(up)
        return upload_dict(up)

    @app.get("/api/uploads/{uid}/glb")
    def glb(uid: int, s=Depends(db)):
        up = get_upload(s, uid)
        f = upload_dir(st.state_dir, uid) / "model.glb"
        if not f.exists():
            get_store().sync_down(f"uploads/{uid}", upload_dir(st.state_dir, uid))
        if up.status != "READY" or not f.exists():
            raise HTTPException(409, f"No model yet (status {up.status}).")
        return FileResponse(f, media_type="model/gltf-binary", filename=f"{up.filename}.glb")

    @app.get("/api/uploads/{uid}/original")
    def original(uid: int, s=Depends(db)):
        up = get_upload(s, uid)
        return FileResponse(original_path(st.state_dir, up), filename=up.filename)

    @app.get("/api/uploads/{uid}/parts")
    def parts(uid: int, s=Depends(db)):
        up = get_upload(s, uid)
        return {"upload": upload_dict(up), "parts": [part_dict(p, rules.active) for p in up.parts]}

    @app.put("/api/parts/{part_no}/material")
    def set_material(part_no: str, body: MaterialIn, s=Depends(db)):
        p = s.query(Part).filter(Part.part_no == part_no).first()
        if not p:
            raise HTTPException(404, "part not found")
        if body.material_id:
            try:
                rules.active.material(body.material_id)
            except StopIteration:
                raise HTTPException(422, f"Unknown material '{body.material_id}'.")
        p.material_id = body.material_id
        s.commit()
        return part_dict(p, rules.active)

    # ------------------------------------------------------------ Phase 2: designs
    def design_dict(d: Design, full: bool = True) -> dict:
        out = {"id": d.id, "project_id": d.project_id, "upload_id": d.upload_id, "number": d.number, "method": d.method,
               "status": d.status, "state": d.state, "options": d.options, "ruleset_id": d.ruleset_id,
               "rules_stale": bool(d.ruleset_id and d.ruleset_id != rules.active.ruleset_id), "error": d.error,
               "created_by": d.created_by, "created_at": d.created_at.isoformat(), "kernel": d.kernel,
               "summary": d.summary}
        if full:
            out["notes"] = d.notes or []
            out["findings"] = d.findings or []
            out["plates"] = d.plates or []
            out["disclaimer"] = ("Rule checks against the configured rule set only; not a structural analysis or certification. "
                                 "State is DRAFT until a human approves a release.")
            out["parts"] = [{"part_no": p.part_no, "name": p.name, "kind": p.kind, "material_id": p.material_id,
                             "material_rule_id": p.material_rule_id, "process": p.process, "standard": p.standard, "qty": p.qty,
                             "mass_kg": p.mass_kg, "mass_g": None if p.mass_kg is None else round(p.mass_kg * 1000, 2),
                             "mass_note": p.mass_note, "volume_cm3": None if p.volume_m3 is None else round(p.volume_m3 * 1e6, 3),
                             "centroid_mm": [round(c * 1000, 2) for c in p.centroid_m] if p.centroid_m else None,
                             "bbox_mm": p.bbox_mm, "features": p.features, "orientation": p.orientation} for p in d.parts]
            from dronecad.generate.naming import describe          # plain-language label, assembly, sub-group and numbered item for each part
            nm = describe(d.parts)
            for row in out["parts"]:
                n_ = nm[row["part_no"]]
                row.update({"label": n_.label, "assembly": n_.assembly, "subgroup": n_.subgroup, "item": n_.item, "sub_item": n_.sub_item, "asm_item": n_.asm_item})
        return out

    @app.post("/api/uploads/{uid}/designs", status_code=201)
    def create_design(uid: int, body: DesignIn, s=Depends(db)):
        up = get_upload(s, uid)
        if up.status != "READY":
            raise HTTPException(409, f"Confirm the geometry first (upload is {up.status}).")
        if body.method not in ("print", "composite", "foam_plastic"):
            raise HTTPException(501, f"The '{body.method}' build method is not available yet. Available now: print, composite, foam_plastic.")
        rs = rules.active
        if body.method in ("composite", "foam_plastic"):
            if not up.parts or up.parts[0].part_class not in ("wing", "horizontal_tail", "vertical_tail", "control_surface"):
                raise HTTPException(422, f"The {body.method} method builds lifting surfaces (wing, tail); this upload is not one.")
            if body.fuselage_upload_id is not None:
                raise HTTPException(422, "Wing-to-fuselage joints are available for the print method only so far.")
            for c in body.components:
                if c.get("component_id") not in rs.components:
                    raise HTTPException(422, f"Unknown component '{c.get('component_id')}'. Known: {', '.join(sorted(rs.components))}.")
            n = s.query(Design).filter(Design.project_id == up.project_id).count() + 1
            d = Design(project_id=up.project_id, upload_id=up.id, number=n, method=body.method, created_by=body.created_by.strip(),
                       options={"printer_id": None, "material_id": None, "segments": None, "infill_pct": None, "fuselage_upload_id": None, "wing_x_mm": None,
                                "components": _with_retention(body.components, body.default_retention), "default_retention": body.default_retention, "control_surfaces": body.control_surfaces})
            s.add(d); s.commit()
            runner.enqueue("generate", d.id)
            s.refresh(d)
            return design_dict(d, full=False)
        if body.printer_id:
            try:
                pr = rs.printer(body.printer_id)
            except StopIteration:
                raise HTTPException(422, f"Unknown printer '{body.printer_id}' in rule set {rs.ruleset_id}.")
        else:
            pr = rs.printer()
        if body.material_id and body.material_id not in pr.supported_materials:
            raise HTTPException(422, f"Printer '{pr.id}' is not configured to print '{body.material_id}' (allowed: {', '.join(pr.supported_materials)}).")
        if body.fuselage_upload_id is not None:
            fu = s.get(Upload, body.fuselage_upload_id)
            if not fu or fu.project_id != up.project_id:
                raise HTTPException(422, "fuselage_upload_id must be an upload in the same project.")
            if fu.status != "READY" or not fu.parts or fu.parts[0].part_class != "fuselage":
                raise HTTPException(422, "The fuselage upload must be confirmed and classified as a fuselage.")
            if not up.parts or up.parts[0].part_class not in ("wing", "horizontal_tail"):
                raise HTTPException(422, "Only a wing can be mounted on a fuselage here (this upload is not a wing).")
        n = s.query(Design).filter(Design.project_id == up.project_id).count() + 1
        d = Design(project_id=up.project_id, upload_id=up.id, number=n, method=body.method, created_by=body.created_by.strip(),
                   options={"printer_id": pr.id, "material_id": body.material_id or pr.supported_materials[0],
                            "segments": body.segments, "infill_pct": body.infill_pct,
                            "fuselage_upload_id": body.fuselage_upload_id, "wing_x_mm": body.wing_x_mm, "components": _with_retention(body.components, body.default_retention), "quick_release": body.quick_release,
                            "default_retention": body.default_retention})
        for c in body.components:
            if c.get("component_id") not in rs.components:
                raise HTTPException(422, f"Unknown component '{c.get('component_id')}'. Known: {', '.join(sorted(rs.components))}.")
        s.add(d); s.commit()
        runner.enqueue("generate", d.id)
        s.refresh(d)
        return design_dict(d, full=False)

    @app.get("/api/components")
    def list_components():
        out = []
        for cid, cf in sorted(rules.active.components.items()):
            c = cf.component
            out.append({"id": cid, "type": c.component_type, "name": c.display_name, "rule_id": c.rule_id, "mass_g": c.mass_g,
                        "dimensions_mm": [c.dimensions.length_mm, c.dimensions.width_mm, c.dimensions.height_mm],
                        "sections": list(c.installable_in_sections), "needs_hatch": c.requires_access_hatch})
        return out

    @app.post("/api/designs/{did}/components", status_code=201)
    def design_set_components(did: int, body: ComponentsIn, s=Depends(db)):
        """Change the installed components: creates a NEW design version (same options, new component list) so the CAD,
        assembly, parts, mass and documents are all regenerated together. The old version stays for comparison."""
        old = get_design(s, did)
        if old.method not in ("print", "composite", "foam_plastic"):
            raise HTTPException(422, "Component installation is available for the print, composite and foam_plastic methods only for now.")
        rs = rules.active
        for c in body.components:
            if c.get("component_id") not in rs.components:
                raise HTTPException(422, f"Unknown component '{c.get('component_id')}'. Known: {', '.join(sorted(rs.components))}.")
        n = s.query(Design).filter(Design.project_id == old.project_id).count() + 1
        d = Design(project_id=old.project_id, upload_id=old.upload_id, number=n, method=old.method, created_by=body.created_by.strip(),
                   options={**old.options, "components": _with_retention(body.components, body.default_retention or old.options.get("default_retention")),
                            "default_retention": body.default_retention or old.options.get("default_retention") or "screws", "previous_design_id": old.id})
        s.add(d); s.commit()
        runner.enqueue("generate", d.id)
        s.refresh(d)
        return design_dict(d, full=False)

    @app.get("/api/uploads/{uid}/sketch-template.dxf")
    def sketch_template(uid: int, s=Depends(db)):
        """A DXF of this wing's real plan outline with an example control-surface polygon to edit."""
        from fastapi.responses import Response
        from dronecad.generate.control_surface import sketch_template_dxf
        from dronecad.geometry.ingest import load_cad
        up = get_upload(s, uid)
        if up.status != "READY":
            raise HTTPException(409, "Confirm the geometry first; the template is drawn from the confirmed wing.")
        ensure_upload_files(st.state_dir, up.id)
        stp = upload_dir(st.state_dir, up.id) / "normalized.step"
        mesh = load_cad(stp if stp.exists() else original_path(st.state_dir, up)).mesh
        return Response(sketch_template_dxf(mesh), media_type="application/dxf", headers={"Content-Disposition": 'attachment; filename="wing-plan-template.dxf"'})

    @app.get("/api/uploads/{uid}/sketch-polygons")
    def sketch_polygons(uid: int, s=Depends(db)):
        """Read the closed outlines of an uploaded DXF/SVG sketch (span, aft) in mm, for preview before applying."""
        from dronecad.generate.control_surface import parse_sketch
        from dronecad.generate.model import GenerationError as GE
        up = get_upload(s, uid)
        if up.status != "REFERENCE":
            raise HTTPException(422, "This upload is not a sketch/reference file.")
        try:
            polys = parse_sketch(original_path(st.state_dir, up).read_bytes(), up.ext)
        except GE as e:
            raise HTTPException(422, f"{e.message} {e.hint}")
        return {"upload_id": uid, "polygons_mm": [[list(p) for p in poly] for poly in polys]}

    @app.post("/api/designs/{did}/control-surfaces", status_code=201)
    def design_set_control_surfaces(did: int, body: ControlSurfacesIn, s=Depends(db)):
        """New design version with this control-surface list (each: name + polygon_mm, or span_from_frac/span_to_frac/hinge_chord_frac).
        Existing components are kept and re-checked against the new surfaces; a conflict fails the new version with the reason."""
        old = get_design(s, did)
        if old.method not in ("print", "composite", "foam_plastic"):
            raise HTTPException(422, "Control surfaces are available for the print, composite and foam_plastic methods only for now.")
        n = s.query(Design).filter(Design.project_id == old.project_id).count() + 1
        d = Design(project_id=old.project_id, upload_id=old.upload_id, number=n, method=old.method, created_by=body.created_by.strip(),
                   options={**old.options, "control_surfaces": body.control_surfaces, "previous_design_id": old.id})
        s.add(d); s.commit()
        runner.enqueue("generate", d.id)
        s.refresh(d)
        return design_dict(d, full=False)

    def get_design(s, did: int) -> Design:
        d = s.get(Design, did)
        if not d:
            raise HTTPException(404, f"design {did} not found")
        return d

    @app.get("/api/designs/{did}")
    def get_design_ep(did: int, s=Depends(db)):
        s.expire_all()
        return design_dict(get_design(s, did))

    @app.get("/api/projects/{pid}/designs")
    def list_designs(pid: int, s=Depends(db)):
        return [design_dict(d, full=False) for d in s.query(Design).filter(Design.project_id == pid).order_by(Design.id.desc())]

    def design_dir(did: int) -> Path:
        d = st.state_dir / "designs" / str(did)
        if not (d / "model.glb").exists():
            get_store().sync_down(f"designs/{did}", d)         # written by a worker on another host
        return d

    @app.get("/api/designs/{did}/glb")
    def design_glb(did: int, s=Depends(db)):
        d = get_design(s, did)
        f = design_dir(did) / "model.glb"
        if d.status != "READY" or not f.exists():
            raise HTTPException(409, f"No model yet (status {d.status}).")
        return FileResponse(f, media_type="model/gltf-binary", filename=f"design-{did}.glb")

    @app.get("/api/designs/{did}/export")
    def design_export(did: int, s=Depends(db)):
        from dronecad.export.package import zip_package
        d = get_design(s, did)
        src = design_dir(did) / "package"
        if d.status != "READY" or not src.exists():
            raise HTTPException(409, f"No package yet (status {d.status}).")
        from dronecad.mass.balance import BalanceError
        from .balance_service import refresh_package
        try:                                                     # balance section always reflects the current point masses
            refresh_package(src, balance_or_http(s, d))
        except HTTPException as e:
            refresh_package(src, None, BalanceError("BALANCE_NOT_RUN", str(e.detail)))
        z = design_dir(did) / f"manufacturing-package-design-{did}-DRAFT.zip"
        zip_package(src, z)
        return FileResponse(z, media_type="application/zip", filename=z.name)

    # ------------------------------------------------------------ Phase 3: centre of gravity and balance
    snapshots: dict = {}

    def balance_rules_for(d: Design):
        """The design's own recorded rule set when it has balance rules, else the active one (said so in a WARN finding)."""
        from dronecad.rules import RuleValidationError
        act = rules.active
        if not d.ruleset_id or d.ruleset_id == act.ruleset_id:
            return act, []
        if d.ruleset_id not in snapshots:
            try:
                snapshots[d.ruleset_id] = rules.get_snapshot(d.ruleset_id)
            except (KeyError, RuleValidationError):
                snapshots[d.ruleset_id] = None
        own = snapshots[d.ruleset_id]
        if own is not None and own.balance is not None:
            return own, []
        return act, [{"check": "balance.ruleset", "status": "WARN", "rule_id": act.balance.cg_limits.rule_id if act.balance else None,
                      "rule_version": act.balance.cg_limits.version if act.balance else None, "part_no": None, "location_mm": None,
                      "message": f"This design was generated with rule set {d.ruleset_id}, which has no balance rules (or its snapshot is unavailable); "
                                 f"the balance is checked against the active rule set {act.ruleset_id}.",
                      "suggested_fix": "Regenerate the design with the active rule set so geometry and balance use the same rules."}]

    def balance_or_http(s, d: Design, **kw) -> dict:
        from dronecad.mass.balance import BalanceError
        from .balance_service import design_balance
        if d.status != "READY":
            raise HTTPException(409, f"BALANCE_NOT_READY: design {d.id} is {d.status}; the balance needs the generated parts. Wait for READY or regenerate it.")
        rs, extra = balance_rules_for(d)
        try:
            rep = design_balance(d, s.get(Upload, d.upload_id), d.parts, rs, **kw)
        except BalanceError as e:
            raise HTTPException(409 if e.code == "BALANCE_RULES_MISSING" else 422, f"{e.code}: {e.message} {e.hint}".strip())
        rep["findings"] = extra + rep["findings"]
        return rep

    @app.get("/api/designs/{did}/balance")
    def design_balance_ep(did: int, movable: Optional[str] = None, target: Literal["nearest", "middle"] = "nearest",
                          ballast_x_mm: Optional[float] = None, s=Depends(db)):
        """CG, %MAC, MAC, envelope, mass, moments of inertia, findings and a correction suggestion, computed on the fly from the
        stored parts and point masses. Read-only: the suggestion never moves anything."""
        s.expire_all()
        if ballast_x_mm is not None and (ballast_x_mm != ballast_x_mm or abs(ballast_x_mm) > 100000):
            raise HTTPException(422, "ballast_x_mm must be a finite number within +/-100000 mm.")
        return balance_or_http(s, get_design(s, did), movable=movable, target=target, ballast_x_mm=ballast_x_mm)

    @app.put("/api/designs/{did}/point-masses")
    def design_point_masses(did: int, body: PointMassesIn, s=Depends(db)):
        """Store the user's point masses (battery, payload, motor ...) on THIS design version (Design.options). Point masses do
        not change geometry, so no new version is created; who/when is recorded and the package's balance section is rewritten."""
        from dronecad.mass.balance import BalanceError, parse_point_masses
        from .balance_service import refresh_package
        d = get_design(s, did)
        if d.state in ("APPROVED", "RELEASED"):
            raise HTTPException(409, f"POINT_MASSES_LOCKED: design {d.id} is {d.state}; its documents are approved. Create a new design version to change the balance.")
        if d.status != "READY":
            raise HTTPException(409, f"BALANCE_NOT_READY: design {d.id} is {d.status}; point masses can be set once it is READY.")
        try:
            pms = parse_point_masses(body.point_masses)
        except BalanceError as e:
            raise HTTPException(422, f"{e.code}: {e.message} {e.hint}".strip())
        when = datetime.now(timezone.utc).isoformat()
        who = body.updated_by.strip()
        log = list((d.options or {}).get("point_masses_log") or [])[-99:]
        log.append({"by": who, "at": when, "count": len(pms), "total_g": round(sum(p.mass_kg for p in pms) * 1000, 3)})
        d.options = {**(d.options or {}), "point_masses": [p.to_dict() for p in pms], "point_masses_updated": {"by": who, "at": when},
                     "point_masses_log": log}
        s.commit()
        rep = balance_or_http(s, d)
        pkg = st.state_dir / "designs" / str(d.id) / "package"
        if not pkg.exists():
            get_store().sync_down(f"designs/{d.id}", pkg.parent)
        if refresh_package(pkg, rep):
            get_store().sync_up(pkg.parent, f"designs/{d.id}")
        return rep

    @app.get("/api/projects/{pid}/mass")
    def mass(pid: int, s=Depends(db)):
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        rs = rules.active
        inputs = [PartMassInput(x.part_no, x.name, x.volume_m3, tuple(x.centroid_m) if x.centroid_m else None,
                                x.material_id, x.volume_trusted, parent=u.filename)
                  for u in p.uploads if u.status == "READY" for x in u.parts]
        tree = rollup(inputs, rs, p.name).to_dict()
        return {"ruleset_id": rs.ruleset_id, "placeholder_rules": not rs.is_released,
                "unit_note": "SI internally (kg, m); *_g and *_mm are display values.",
                "tree": tree}

    static = Path(os.environ.get("DRONECAD_STATIC_DIR", st.config_dir.parent / "frontend" / "dist"))
    if (static / "index.html").exists():
        from fastapi.responses import FileResponse as _FR
        from fastapi.staticfiles import StaticFiles
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):          # client-side routes fall back to index.html; unknown /api paths stay 404
            if path.startswith("api/"):
                raise HTTPException(404, "not found")
            f = static / path
            return _FR(f if path and f.is_file() else static / "index.html")

    return app


def app_factory() -> FastAPI:       # uvicorn --factory dronecad.app.main:app_factory
    return create_app()
