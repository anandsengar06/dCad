"""FastAPI app. Run:  uvicorn dronecad.app.main:app   (see README)."""
from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from dronecad.geometry.ingest import SUPPORTED
from dronecad.geometry.native_formats import native_format_message

REFERENCE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".pdf", ".svg", ".dxf"}      # sketches and reference images: stored, never silently turned into geometry
from dronecad.mass.rollup import PartMassInput, part_mass, rollup
from dronecad.rules import RuleSetManager

from dronecad import progress
from .db import Design, Part, Project, Upload, make_engine, make_sessionmaker, next_design_number
from . import accounts_db  # noqa: F401  (registers the users / audit / release tables before create_all)
from . import moulding_service  # noqa: F401  (registers the moulding_choices table before create_all)
from . import sourcing_service  # noqa: F401  (registers the sourcing_suppliers / sourcing_records tables before create_all)
from . import rule_values_service  # noqa: F401  (registers the rule_value_changes table before create_all)
from . import materials_service  # noqa: F401  (registers the material_proposals / body_material_assignments tables before create_all)
from . import orientation_service  # noqa: F401  (registers the upload_orientations table before create_all)
from . import remember_service  # noqa: F401  (registers the revision_links table before create_all)
from .jobs import JobRunner
from .scaling import scale_factor, scaled_params
from .balance_service import balance_check, check_counts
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
    method: Literal["print", "composite", "foam_plastic", "epp_moulded", "metal", "hybrid"] = "print"
    technique_id: Optional[str] = Field(None, description="techniques.yaml id chosen in the technique picker; must map to `method` (stored on the design)")
    volume_per_month: Optional[float] = Field(None, gt=0, le=10_000_000, description="epp_moulded: aircraft per month for the moulding / tooling checks")
    draft_fix: bool = Field(False, description="epp_moulded: ask the moulding module for its DERIVED draft-corrected copy (recorded only; design geometry unchanged)")
    printer_id: Optional[str] = None
    material_id: Optional[str] = None
    segments: Optional[int] = Field(None, ge=1, le=40)
    infill_pct: Optional[float] = Field(None, ge=0, le=100)
    fuselage_upload_id: Optional[int] = Field(None, description="mount this wing on that confirmed fuselage upload")
    wing_x_mm: Optional[float] = None
    components: list[dict] = Field(default_factory=list, description="components to install: [{component_id, label, span_frac, chord_frac, rotate_90}]")
    quick_release: bool = Field(False, description="tool-free quick-release segment joints (plug-and-play)")
    default_retention: Literal["screws", "snap", "auto"] = Field("auto", description="hatch cover retention for components that do not set their own 'retention'; default auto = snap-fit where the JNT-SNP-001 check passes, otherwise screws")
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
    from dronecad.generate.components import DEFAULT_RETENTION, with_default_retention
    from dronecad.generate.model import GenerationError
    try:
        return with_default_retention(items, default or DEFAULT_RETENTION)
    except GenerationError as e:
        raise HTTPException(422, f"{e.message} {e.hint}")


class ProductionAssumptionsIn(BaseModel):
    volume_per_month: float = Field(gt=0, le=10_000_000, description="aircraft per month")
    process: Optional[str] = Field(None, description="preferred DFM process id (used where feasible)")
    material: Optional[str] = Field(None, description="material id override for made parts (used where the process lists it)")
    pull: Literal["auto", "x", "y", "z"] = "auto"
    note: str = Field("", max_length=1000)
    updated_by: str = Field(min_length=1, max_length=100)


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
    cg_target: dict | None = None          # optional design CG target {mode, value, tolerance?, source?}; omit / null = skipped


class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    parent_id: int | None = None
    move: bool = False                     # parent_id is only applied when move is true (null = move to top level)
    code: str | None = Field(default=None, max_length=20)
    description: str | None = Field(default=None, max_length=1000)


class MaterialIn(BaseModel):
    material_id: Optional[str]


AsmRole = Literal["skin", "rib_plate", "core", "spar_tube", "hardware", "block", "complex", "unknown"]
ProcessFamily = Literal["foam_moulded", "injection_moulded", "composite", "purchased", "plate_cut", "printed", "foam_cut",   # + techniques.yaml families
                        "machined", "cnc_milled_metal_fitting", "cnc_turned_hardware", "cnc_routed_plate"]                # + CNC machining (docs/CNC.md)


class BodyConfirmIn(BaseModel):
    index: int = Field(ge=0, description="body index (file order, as listed by GET /api/uploads/{id}/bodies)")
    role: Optional[AsmRole] = Field(None, description="None keeps the proposed role")
    material_id: Optional[str] = None
    include: bool = Field(True, description="false = not a part, not in mass (e.g. a duplicate body)")
    accept_volume: bool = Field(False, description="INVALID bodies only: use the computed volume for mass anyway")
    process_family: Optional[ProcessFamily] = Field(None, description="free production tag for later manufacturing (DFM) steps")
    name: Optional[str] = Field(None, max_length=200)
    deleted: Optional[bool] = Field(None, description="true = soft-delete the body (restorable), false = restore it, omitted = keep its recorded state (docs/ASSEMBLY_SKIP.md)")
    deleted_reason: Optional[str] = Field(None, max_length=500)


class AssemblyConfirmIn(BaseModel):
    confirmed_by: str = Field(min_length=1, max_length=100)
    apply_orientation: bool = Field(False, description="apply the proposed axis permutation to aircraft axes (X aft, Y starboard, Z up)")
    default_material_id: Optional[str] = Field(None, description="material for bodies that do not name one")
    bodies: list[BodyConfirmIn] = Field(default_factory=list, description="overrides per body; unlisted bodies keep the proposal")
    confirm_dependents: bool = Field(False, description="re-confirming that changes which bodies are included while DRAFT / READY designs depend on the upload")


def glb_file(request, f: Path, filename: str):
    """A 3D model file with validation caching: the browser keeps it and asks "still the same?" (ETag from size + mtime) on the next visit,
    and gets an empty 304 when it is, instead of downloading the whole model again. Always revalidated, so a changed file is never shown stale."""
    stt = f.stat()
    tag = f'"glb-{stt.st_size:x}-{stt.st_mtime_ns:x}"'
    hdr = {"ETag": tag, "Cache-Control": "no-cache"}
    if request is not None and tag in [t.strip() for t in (request.headers.get("if-none-match") or "").split(",")]:
        return Response(status_code=304, headers=hdr)
    return FileResponse(f, media_type="model/gltf-binary", filename=filename, headers=hdr)


def create_app(settings: Settings | None = None) -> FastAPI:
    st = settings or Settings.from_env()
    engine = make_engine(st.database_url)
    sm = make_sessionmaker(engine)
    rules = RuleSetManager(st.config_dir / "rules", st.config_dir / "schemas", st.state_dir / "rules_state")
    runner = JobRunner(st.job_backend, sm, st.state_dir, lambda: rules.active, st.redis_url, database_url=st.database_url)
    if st.job_backend in ("thread", "process"):
        try:
            runner.recover_interrupted()      # work left running by an earlier stop must not stay 'Ingesting' / 'Making' for ever
        except Exception as e:  # noqa: BLE001  (recovery is a convenience: the app still starts)
            __import__("logging").getLogger(__name__).error("recovering interrupted jobs failed: %r", e)
    from .impact import trace_impact
    rules.impact_fn = lambda old, new, ch: trace_impact(sm, old, new, ch)
    app = FastAPI(title="DroneCAD API", version="0.7.3")
    app.state.rules, app.state.sm, app.state.settings = rules, sm, st
    progress.install(app)                                      # GET /api/progress/{kind}/{id}/{analysis} (progress.py)
    # identity, permissions (every route below gets the guard), audit trail, release sign-off: see access.py / release.py
    from .access import Access, AccessMiddleware, make_guard
    from .auth_api import install_auth
    from .release import RELEASED_LIKE, effective_state, install_release
    accounts_db.install_append_only_triggers(engine)
    access = Access(st, sm, rules)
    app.state.access = access
    app.router.dependencies.append(Depends(make_guard(access)))
    app.add_middleware(AccessMiddleware, access=access)
    install_auth(app, access)
    release_svc = install_release(app, st, sm, rules, runner)
    from dronecad.variants.api import install_variants      # product variants from one source design (docs/VARIANTS.md)
    install_variants(app, st, sm, rules, runner)
    from .workinst_service import install_workinst            # assembly work instructions, torque / cure steps, fixtures (docs/WORK_INSTRUCTIONS.md)
    install_workinst(app, st, sm, rules)
    from .shopfloor_service import install_shopfloor          # shop-floor mode: picture steps + tick-off checklist per unit (append-only ticks)
    install_shopfloor(app, st, sm, rules)
    from .board_service import install_board                  # batch status board: every part, process, status, monthly quantity (read-only)
    install_board(app, st, sm, rules)
    from dronecad.techniques.api import install_techniques, record_design_choice, technique_for_design   # technique catalogue + selector (docs/TECHNIQUES.md)
    install_techniques(app, st, sm, rules)
    from dronecad.quantity.api import install_quantity      # project monthly quantity -> process per part (docs/MONTHLY_QUANTITY.md)
    install_quantity(app, st, sm, rules)
    sourcing_service.install_sourcing(app, st, sm, rules)       # supplier directory, BOM sourcing columns / findings (docs/SOURCING.md)
    from dronecad.remaining.api import install_remaining       # remaining scope: linkage kinematics, living hinge, mesh guard, snapshot parity (docs/REMAINING_SCOPE.md)
    install_remaining(app, st, sm, rules, runner)
    from .changereq_service import install_changereq; install_changereq(app, st, sm, rules, runner)   # change requests, version comparison (docs/CHANGE_REQUESTS.md)
    rule_values_service.install_rule_values(app, st, sm, rules, access)                       # fill in real rule values, one person with a source per value (docs/USER_GUIDE.md)
    from dronecad.demo.api import install_demo; install_demo(app, st, sm, rules)                       # built-in demo project (docs/DEMO_PROJECT.md)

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
                "volume_trusted": p.volume_trusted, "mass": d, "process_family": getattr(p, "process_family", None),
                "status": "OK" if d["complete"] else "INCOMPLETE"}

    def upload_dict(up: Upload) -> dict:
        an = (up.ingest or {}).get("analysis")
        return {"scale_factor": scale_factor(up.confirm, an), "params_mm": scaled_params(up.confirm, an) if an else None, "id": up.id, "project_id": up.project_id, "filename": up.filename, "status": up.status,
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
        balance_not_checked: list[dict] = []
        for p in s.query(Project).order_by(Project.id.desc()):
            ups = []
            for u in p.uploads:
                a = (u.ingest or {}).get("analysis") or {}
                prm = scaled_params(u.confirm, a)        # lengths at the CONFIRMED unit scale
                ups.append({"id": u.id, "filename": u.filename, "status": u.status,
                            "part_class": (u.confirm or {}).get("part_class") or a.get("part_class"),
                            "plan": {k: prm.get(k) for k in ("semispan_mm", "root_chord_mm", "tip_chord_mm", "le_sweep_deg")} if "semispan_mm" in prm else None})
                parts_n += 0 if p.demo_key else len(u.parts)
            ds = s.query(Design).filter(Design.project_id == p.id).order_by(Design.id.desc()).all()
            latest = next((d for d in ds if d.status == "READY"), None) or (ds[0] if ds else None)
            if p.demo_key:       # the demo project holds many designs made one after another: its card keeps ONE stable picture (the first made, the wing), not whichever finished last
                latest = next((d for d in reversed(ds) if d.status == "READY"), latest)
            row = {"id": p.id, "name": p.name, "created_at": p.created_at.isoformat(), "uploads": ups, "designs": len(ds), "latest_design": None,
                   "demo": bool(p.demo_key)}
            if latest:
                # pass / review / fail of design + balance (CG) checks: the same numbers as the design page KPI and the release gate
                cc = check_counts(latest.findings, balance_check(s, latest, rules)) if latest.status == "READY" else None
                row["latest_design"] = {"id": latest.id, "number": latest.number, "status": latest.status, "state": latest.state,
                                        "method": latest.method, "summary": latest.summary, "error": latest.error, "checks": cc,
                                        "warn": cc["WARN"] if cc else 0, "fail": cc["FAIL"] if cc else 0}
                if latest.status == "READY" and not p.demo_key:          # the demo project is never counted in real statistics
                    tot_designs += 1
                    tot_mass += (latest.summary or {}).get("panel_mass_kg", 0.0)
                    open_warn += row["latest_design"]["warn"]
                    open_fail += row["latest_design"]["fail"]
                    if cc["balance"] == "not_checked":
                        balance_not_checked.append({"project_id": p.id, "design_id": latest.id, "code": cc["balance_code"]})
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
        demo_pids = [x for (x,) in s.query(Project.id).filter(Project.demo_key.isnot(None))]
        best = s.query(Design).filter(Design.status == "READY", Design.project_id.notin_(demo_pids)).order_by(Design.id.desc()).first()
        if best:
            bp = s.get(Project, best.project_id)
            up0 = s.get(Upload, best.upload_id)
            prm = scaled_params(up0.confirm, (up0.ingest or {}).get("analysis"))
            featured = {"project_id": bp.id, "project_name": bp.name, "design_id": best.id, "number": best.number, "method": best.method, "summary": best.summary,
                        "checks": check_counts(best.findings, balance_check(s, best, rules)),
                        "ruleset_id": best.ruleset_id, "part_class": (up0.confirm or {}).get("part_class"),
                        "params": {k: prm.get(k) for k in ("semispan_mm", "root_chord_mm", "tip_chord_mm", "le_sweep_deg", "dihedral_deg", "length_mm", "max_width_mm", "max_height_mm")},
                        "plan": {k: prm.get(k) for k in ("semispan_mm", "root_chord_mm", "tip_chord_mm", "le_sweep_deg")} if "semispan_mm" in prm else None}
        return {"activity": activity, "featured": featured,
                "stats": {"uploads": sum(len(pr["uploads"]) for pr in projects if not pr["demo"]), "projects": sum(1 for pr in projects if not pr["demo"]), "designs": tot_designs, "parts": parts_n, "panel_mass_g": round(tot_mass * 1000, 1),
                          "open_warnings": open_warn, "open_failures": open_fail, "checks_scope": "design + balance",
                          "balance_not_checked": balance_not_checked},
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
            out.append({"id": p.id, "name": p.name, "created_at": p.created_at.isoformat(), "demo": bool(p.demo_key),
                        "uploads": [{"id": u.id, "filename": u.filename, "status": u.status} for u in p.uploads]})
        return out

    @app.post("/api/projects", status_code=201)
    def create_project(body: ProjectIn, s=Depends(db)):
        if body.parent_id is not None and not s.get(Project, body.parent_id):
            raise HTTPException(404, f"Parent project {body.parent_id} not found.")
        cgt = None
        if body.cg_target is not None:                               # optional: validated loudly, never silently dropped
            cgt = checked_cg_target(body.cg_target, None)
        p = Project(name=body.name.strip(), parent_id=body.parent_id, kind=body.kind, code=body.code.strip().upper(), description=body.description,
                    cg_target=cgt)
        s.add(p); s.commit()
        return {"id": p.id, "name": p.name, "parent_id": p.parent_id, "kind": p.kind, "code": p.code, "cg_target": p.cg_target}

    # ------------------------------------------------------------ optional design CG target (per project)
    def project_has_mac(s, p: Project) -> bool:
        from .balance_service import wing_plan
        return any(wing_plan(u, None)[0] is not None for u in p.uploads)

    def checked_cg_target(raw, p: Project | None) -> dict:
        """Validate loudly (CODE: message hint, 422); % MAC needs a wing MAC in the project. Nothing is coerced or ignored."""
        from dronecad.mass.balance import BalanceError, parse_design_target
        try:
            tg = parse_design_target(raw)
            if tg["mode"] == "pct_mac" and (p is None or not project_has_mac(None, p)):
                raise BalanceError("DESIGN_TARGET_NEEDS_MAC", "A design CG target in % MAC needs the wing MAC, but this project has no confirmed wing upload with a measured planform.",
                                   "Give the target as an X position in mm (mode x_mm), or upload and confirm the wing first, then set it in % MAC.")
        except BalanceError as e:
            raise HTTPException(422, f"{e.code}: {e.message} {e.hint}".strip())
        return tg

    def cg_target_view(p: Project) -> dict:
        tr = rules.active.balance.design_cg_target if rules.active.balance else None
        return {"set": bool(p.cg_target), "target": p.cg_target or None, "mac_available": project_has_mac(None, p),
                "rule": None if tr is None else {"rule_id": tr.rule_id, "rule_version": tr.version, "default_tolerance_mm": tr.default_tolerance_mm,
                                                 "default_tolerance_pct_mac": tr.default_tolerance_pct_mac,
                                                 "fail_beyond_tolerance_factor": tr.fail_beyond_tolerance_factor,
                                                 "placeholder": "balance.yaml" in rules.active.placeholder_files},
                "note": "Optional. 'Skipped' (no target) means the CG is checked against the company envelope only."}

    def project_or_404(s, pid: int) -> Project:
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        return p

    @app.get("/api/projects/{pid}/cg-target")
    def get_cg_target(pid: int, s=Depends(db)):
        return cg_target_view(project_or_404(s, pid))

    @app.put("/api/projects/{pid}/cg-target")
    def put_cg_target(pid: int, body: dict = Body(...), s=Depends(db)):
        """Set or replace the project's design CG target {mode: x_mm|pct_mac, value, tolerance?, source?}. Every design of the project
        is then checked against it. It changes no geometry or stored mass."""
        p = project_or_404(s, pid)
        p.cg_target = checked_cg_target(body, p)
        s.commit()
        return cg_target_view(p)

    @app.delete("/api/projects/{pid}/cg-target")
    def delete_cg_target(pid: int, s=Depends(db)):
        """Skip / clear the target: the balance then behaves exactly as without the feature. Idempotent."""
        p = project_or_404(s, pid)
        p.cg_target = None
        s.commit()
        return cg_target_view(p)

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
        return [mst.node(s, p, rules) for p in mst.children(s, None)]

    @app.get("/api/projects/{pid}/tree")
    def project_tree(pid: int, s=Depends(db)):
        from dronecad.app import master as mst
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        return mst.node(s, p, rules)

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
        data = mst.master_zip(st.state_dir, s, p, rules)
        return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{mst.slug(p.code or p.name)}-master-package-DRAFT.zip"'})

    @app.get("/api/projects/{pid}")
    def get_project(pid: int, s=Depends(db)):
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        return {"id": p.id, "name": p.name, "parent_id": p.parent_id, "kind": p.kind, "code": p.code, "description": p.description,
                "cg_target": p.cg_target or None, "monthly_quantity": p.monthly_quantity or None, "demo": bool(p.demo_key),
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
        if (up.ingest or {}).get("source_kind") == "assembly":
            raise HTTPException(409, f"ASSEMBLY_UPLOAD: '{up.filename}' is a multi-body assembly; confirm its bodies with "
                                     f"PUT /api/uploads/{uid}/bodies (roles, materials, process family per body).")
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
    def glb(uid: int, request: Request, s=Depends(db)):
        up = get_upload(s, uid)
        f = upload_dir(st.state_dir, uid) / "model.glb"
        if not f.exists():
            get_store().sync_down(f"uploads/{uid}", upload_dir(st.state_dir, uid))
        if up.status != "READY" or not f.exists():
            pv = upload_dir(st.state_dir, uid) / "preview.glb"            # assembly: body preview (nodes named B001...) before confirmation
            if up.status == "AWAITING_CONFIRMATION" and pv.exists():
                return glb_file(request, pv, f"{up.filename}.preview.glb")
            raise HTTPException(409, f"No model yet (status {up.status}).")
        return glb_file(request, f, f"{up.filename}.glb")

    @app.get("/api/uploads/{uid}/bodies")
    def upload_bodies(uid: int, s=Depends(db)):
        """Multi-body upload: every body with its proposed role (confidence, reason citing the ING-* rule), volume, area,
        extents, centroid, status, mirror partner and issues; plus findings, mirror pairs, axes and (after confirmation) mass."""
        from .assembly_service import bodies_view, is_assembly_upload
        s.expire_all()
        up = get_upload(s, uid)
        if not is_assembly_upload(up):
            raise HTTPException(404 if up.status not in ("UPLOADED", "INGESTING") else 409,
                                f"NOT_AN_ASSEMBLY: upload {uid} is {up.status} and has no multi-body record"
                                + (" yet; poll GET /api/uploads/{id} until AWAITING_CONFIRMATION." if up.status in ("UPLOADED", "INGESTING") else
                                   " (single-body uploads use /confirm)."))
        eff, lib_findings = materials_service.view_context(s, rules.active, up)
        return bodies_view(up, eff, lib_findings)

    @app.put("/api/uploads/{uid}/bodies")
    @app.post("/api/uploads/{uid}/bodies")
    def confirm_bodies(uid: int, body: AssemblyConfirmIn, s=Depends(db)):
        """Confirm (or override) the role of each body and assign materials / process family; then parts, mass and GLB are built."""
        from .assembly_service import bodies_view, build_confirm, is_assembly_upload
        up = get_upload(s, uid)
        if not is_assembly_upload(up):
            raise HTTPException(409, f"NOT_AN_ASSEMBLY: upload {uid} is not a multi-body assembly; use POST /api/uploads/{uid}/confirm.")
        if up.status not in ("AWAITING_CONFIRMATION", "READY"):
            raise HTTPException(409, f"Upload is {up.status}; it can only be confirmed when AWAITING_CONFIRMATION (or re-confirmed when READY).")
        try:
            new_confirm = build_confirm(up, body, rules.active)
        except ValueError as e:
            raise HTTPException(422, str(e))
        from .body_skip import check_confirm_change
        check_confirm_change(s, up, new_confirm, body.confirm_dependents)       # 409 BODY_DELETE_BLOCKED_DEPENDENTS (docs/ASSEMBLY_SKIP.md)
        up.confirm = new_confirm
        s.commit()
        runner.enqueue("publish", up.id)
        s.expire_all()
        up = get_upload(s, uid)
        eff, lib_findings = materials_service.view_context(s, rules.active, up)
        return bodies_view(up, eff, lib_findings)

    orientation_service.install_orientation(app, st, sm, rules, db, get_upload, runner)       # saved model orientation, 90-degree steps (docs/ORIENTATION.md)
    from .body_skip import install_body_skip
    install_body_skip(app, st, sm, rules, db, get_upload)                         # skip / delete / restore bodies (docs/ASSEMBLY_SKIP.md)
    from .assembly_make import install_assembly_make
    install_assembly_make(app, st, sm, rules, db, get_upload, runner)            # one Make for the whole airframe -> one production pack (docs/ASSEMBLY_MAKE.md)
    remember_service.install_remember(app, st, sm, rules, db, get_upload, runner)  # remember decisions across revisions (docs/REMEMBER_DECISIONS.md)
    materials_service.install_materials(app, st, sm, rules, db, get_upload)       # material library import / release / per-body assignment (docs/MATERIALS.md)

    @app.get("/api/uploads/{uid}/original")
    def original(uid: int, s=Depends(db)):
        up = get_upload(s, uid)
        return FileResponse(original_path(st.state_dir, up), filename=up.filename)

    @app.get("/api/uploads/{uid}/parts")
    def parts(uid: int, s=Depends(db)):
        up = get_upload(s, uid)
        return {"upload": upload_dict(up), "parts": [part_dict(p, materials_service.effective_rules(s, rules.active)) for p in up.parts]}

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
        return part_dict(p, materials_service.effective_rules(s, rules.active))

    # ------------------------------------------------------------ Phase 2: designs
    def design_dict(d: Design, full: bool = True) -> dict:
        out = {"id": d.id, "project_id": d.project_id, "upload_id": d.upload_id, "number": d.number, "method": d.method,
               "status": d.status, "state": effective_state(d), "options": d.options, "ruleset_id": d.ruleset_id,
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
        if (up.ingest or {}).get("source_kind") == "assembly":
            raise HTTPException(422, f"ASSEMBLY_NOT_SUPPORTED: '{up.filename}' is a multi-body assembly ({len(up.parts)} parts); a build method "
                                     "makes one wing, tail or fuselage section. Make the whole airframe in one go with GET /api/uploads/{id}/make-plan "
                                     "and POST /api/uploads/{id}/make (one production pack), or export one section as its own STEP file and upload it.")
        if body.method not in ("print", "composite", "foam_plastic", "epp_moulded"):
            raise HTTPException(501, f"The '{body.method}' build method is not available yet. Available now: print, composite, foam_plastic, epp_moulded.")
        rs = rules.active
        tech = technique_for_design(rs, body.method, body.technique_id)
        if body.method in ("composite", "foam_plastic", "epp_moulded"):
            allowed = ("wing", "horizontal_tail", "vertical_tail", "control_surface") + (("fuselage",) if body.method == "epp_moulded" else ())
            if not up.parts or up.parts[0].part_class not in allowed:
                raise HTTPException(422, f"The {body.method} method builds {'lifting surfaces and fuselage sections' if body.method == 'epp_moulded' else 'lifting surfaces (wing, tail)'}; this upload is not one.")
            if body.method == "epp_moulded" and rs.epp is None:
                raise HTTPException(409, f"EPP_RULES_MISSING: rule set {rs.ruleset_id} has no epp.yaml. Add config/rules/epp.yaml through the rule approval flow.")
            if body.method == "epp_moulded" and up.parts[0].part_class == "fuselage" and (body.components or body.control_surfaces):
                raise HTTPException(422, "COMPONENTS_WING_ONLY: push-fit pockets and control surfaces are generated in EPP lifting surfaces only for now.")
            if body.fuselage_upload_id is not None:
                raise HTTPException(422, "Wing-to-fuselage joints are available for the print method only so far.")
            for c in body.components:
                if c.get("component_id") not in rs.components:
                    raise HTTPException(422, f"Unknown component '{c.get('component_id')}'. Known: {', '.join(sorted(rs.components))}.")
            n = next_design_number(s, up.project_id)
            d = Design(project_id=up.project_id, upload_id=up.id, number=n, method=body.method, created_by=body.created_by.strip(),
                       options={"printer_id": None, "material_id": None, "segments": None, "infill_pct": None, "fuselage_upload_id": None, "wing_x_mm": None,
                                "components": _with_retention(body.components, body.default_retention), "default_retention": body.default_retention, "control_surfaces": body.control_surfaces,
                                "technique_id": tech, **({"volume_per_month": body.volume_per_month, "draft_fix": body.draft_fix} if body.method == "epp_moulded" else {})})
            s.add(d); s.commit()
            record_design_choice(s, rs, d, body.created_by.strip(), up.project, up.parts[0].part_class if up.parts else None); s.commit()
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
        n = next_design_number(s, up.project_id)
        d = Design(project_id=up.project_id, upload_id=up.id, number=n, method=body.method, created_by=body.created_by.strip(),
                   options={"printer_id": pr.id, "material_id": body.material_id or pr.supported_materials[0],
                            "segments": body.segments, "infill_pct": body.infill_pct,
                            "fuselage_upload_id": body.fuselage_upload_id, "wing_x_mm": body.wing_x_mm, "components": _with_retention(body.components, body.default_retention), "quick_release": body.quick_release,
                            "default_retention": body.default_retention, "technique_id": tech})
        for c in body.components:
            if c.get("component_id") not in rs.components:
                raise HTTPException(422, f"Unknown component '{c.get('component_id')}'. Known: {', '.join(sorted(rs.components))}.")
        s.add(d); s.commit()
        record_design_choice(s, rs, d, body.created_by.strip(), up.project, up.parts[0].part_class if up.parts else None); s.commit()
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
        if old.method not in ("print", "composite", "foam_plastic", "epp_moulded"):
            raise HTTPException(422, "Component installation is available for the print, composite, foam_plastic and epp_moulded methods only for now.")
        rs = rules.active
        for c in body.components:
            if c.get("component_id") not in rs.components:
                raise HTTPException(422, f"Unknown component '{c.get('component_id')}'. Known: {', '.join(sorted(rs.components))}.")
        n = next_design_number(s, old.project_id)
        d = Design(project_id=old.project_id, upload_id=old.upload_id, number=n, method=old.method, created_by=body.created_by.strip(),
                   options={**old.options, "components": _with_retention(body.components, body.default_retention or old.options.get("default_retention")),
                            "default_retention": body.default_retention or old.options.get("default_retention") or "auto", "previous_design_id": old.id})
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
        if (up.ingest or {}).get("source_kind") == "assembly":
            raise HTTPException(422, "ASSEMBLY_NOT_SUPPORTED: the sketch template is drawn from a single confirmed wing, not a multi-body assembly.")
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
        if old.method not in ("print", "composite", "foam_plastic", "epp_moulded"):
            raise HTTPException(422, "Control surfaces are available for the print, composite, foam_plastic and epp_moulded methods only for now.")
        n = next_design_number(s, old.project_id)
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
        d = get_design(s, did)
        out = design_dict(d)
        # The balance (CG) findings are evaluated by the release gate, not stored in d.findings. They are returned here, separately and
        # unchanged, so the page can show them next to the design checks (BAL-CG-001 FAIL blocks release whatever the design checks say).
        out["balance_check"] = balance_check(s, d, rules)          # same function as the release gate (release_svc.balance_gate)
        out["checks"] = check_counts(d.findings, out["balance_check"])
        return out

    @app.get("/api/projects/{pid}/designs")
    def list_designs(pid: int, s=Depends(db)):
        """Design versions of a project. `checks` = pass / review / fail of design + balance checks (balance computed from the stored
        parts and point masses: arithmetic, no geometry), so the list agrees with the design page and the release gate."""
        out = []
        for d in s.query(Design).filter(Design.project_id == pid).order_by(Design.id.desc()):
            row = design_dict(d, full=False)
            row["checks"] = check_counts(d.findings, balance_check(s, d, rules)) if d.status == "READY" else None
            out.append(row)
        return out

    def design_dir(did: int) -> Path:
        d = st.state_dir / "designs" / str(did)
        if not (d / "model.glb").exists():
            get_store().sync_down(f"designs/{did}", d)         # written by a worker on another host
        return d

    @app.get("/api/designs/{did}/glb")
    def design_glb(did: int, request: Request, s=Depends(db)):
        d = get_design(s, did)
        f = design_dir(did) / "model.glb"
        if d.status != "READY" or not f.exists():
            raise HTTPException(409, f"No model yet (status {d.status}).")
        return glb_file(request, f, f"design-{did}.glb")

    @app.get("/api/designs/{did}/export")
    def design_export(did: int, s=Depends(db)):
        from dronecad.export.package import zip_package
        d = get_design(s, did)
        if effective_state(d) in RELEASED_LIKE:                  # released content is frozen: serve the released zip, never regenerate
            rz = app.state.release.released_zip(d)
            if rz is None:
                raise HTTPException(409, f"RELEASE_PACKAGE_MISSING: design {did} is {effective_state(d)} but its released package is not on disk. "
                                         "Hint: restore state/releases/{did} from backup; it is never regenerated.")
            return FileResponse(rz, media_type="application/zip", filename=rz.name)
        src = design_dir(did) / "package"
        if d.status != "READY" or not src.exists():
            raise HTTPException(409, f"No package yet (status {d.status}).")
        from dronecad.mass.balance import BalanceError
        from .balance_service import refresh_package
        try:                                                     # balance section always reflects the current point masses
            refresh_package(src, balance_or_http(s, d))
        except HTTPException as e:
            refresh_package(src, None, BalanceError("BALANCE_NOT_RUN", str(e.detail)))
        from .production_service import write_package_files       # production plan with the stored (or default) assumptions
        try:
            pl, stored = production_or_http(s, "design", d, ProductionQuery())
            write_package_files(src, pl, f"design v{d.number}", stored)
        except HTTPException as e:
            write_package_files(src, None, f"design v{d.number}", error={"code": "PRODUCTION_PLAN_NOT_RUN", "message": str(e.detail), "hint": ""})
        app.state.moulding_package(s, d, src)                     # moulding report, tooling list, inserts (moulding_service.py)
        app.state.workinst_package(s, d, src)                     # assembly/ work instructions + fixtures (workinst_service.py)
        app.state.quality_package(s, d, src)                      # inspection / quality plan, control plan, FAI form (quality_service.py)
        app.state.cnc_package(s, d, src)                          # cnc/ machining briefs, nested sheets, stock blanks, cnc_plan.csv (cnc_service.py)
        app.state.mounts_package(s, d, src)                       # mounts/ STEP, STL, bom, keep-outs when mounts are applied (mounts_service.py)
        app.state.recovery_package(s, d, src)                     # recovery/ hatch + bay, cone, canopy variant when applied (recovery_service.py)
        app.state.sourcing_package(s, d, src)                     # supplier columns in bom.csv / bom.xlsx + sourcing_findings.csv when a directory exists (sourcing_service.py)
        app.state.harness_package(s, d, src)                      # harness table / BOM section when a harness was entered (harness_service.py, docs/HARNESS.md)
        app.state.keepout_package(s, d, src)                      # antenna keep-out section when antennas exist (keepout_service.py, docs/KEEPOUT.md)
        from dronecad.demo.guard import is_demo_design, mark_package
        demo = is_demo_design(s, d)
        if demo:                                                  # DEMO notice + line in every readable file, DEMO in the file name
            mark_package(src, f"design v{d.number} of the demo project")
        z = design_dir(did) / f"manufacturing-package-design-{did}-{'DEMO' if demo else 'DRAFT'}.zip"
        zip_package(src, z)
        return FileResponse(z, media_type="application/zip", filename=z.name)

    # ------------------------------------------------------------ Phase 3: centre of gravity and balance
    snapshots: dict = {}

    def balance_rules_for(d: Design, need_target_rule: bool = False):
        """The design's own recorded rule set when it has balance rules, else the active one (said so in a WARN finding).
        need_target_rule: the project has a design CG target, so the rule set must also define BAL-TGT-001."""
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
        if own is not None and own.balance is not None and (own.balance.design_cg_target is not None or not need_target_rule):
            return own, []
        return act, [{"check": "balance.ruleset", "status": "WARN", "rule_id": act.balance.cg_limits.rule_id if act.balance else None,
                      "rule_version": act.balance.cg_limits.version if act.balance else None, "part_no": None, "location_mm": None,
                      "message": f"This design was generated with rule set {d.ruleset_id}, which has no balance rules (or its snapshot is unavailable); "
                                 f"the balance is checked against the active rule set {act.ruleset_id}.",
                      "suggested_fix": "Regenerate the design with the active rule set so geometry and balance use the same rules."}]

    def balance_or_http(s, d: Design, **kw) -> dict:
        from dronecad.mass.balance import BalanceError
        from .balance_service import design_balance, project_design_target
        if d.status != "READY":
            raise HTTPException(409, f"BALANCE_NOT_READY: design {d.id} is {d.status}; the balance needs the generated parts. Wait for READY or regenerate it.")
        cgt = project_design_target(d)                           # None = the optional design CG target is skipped
        rs, extra = balance_rules_for(d, cgt is not None)
        try:
            rep = design_balance(d, s.get(Upload, d.upload_id), d.parts, rs, design_target=cgt, **kw)
        except BalanceError as e:
            raise HTTPException(409 if e.code == "BALANCE_RULES_MISSING" else 422, f"{e.code}: {e.message} {e.hint}".strip())
        rep["findings"] = extra + rep["findings"]
        return rep

    @app.get("/api/designs/{did}/balance")
    def design_balance_ep(did: int, movable: Optional[str] = None, target: Optional[Literal["nearest", "middle", "design"]] = None,
                          ballast_x_mm: Optional[float] = None, s=Depends(db)):
        """CG, %MAC, MAC, envelope, mass, moments of inertia, findings and a correction suggestion, computed on the fly from the
        stored parts and point masses. Read-only: the suggestion never moves anything. `target` defaults to 'design' when the project
        has a design CG target (then the report also has a design_target block), else 'nearest' (exactly the behaviour without the feature)."""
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

    # ------------------------------------------------------------ DFM / production plan (estimates, rule checks only)
    class ProductionQuery(BaseModel):
        volume_per_month: Optional[float] = None
        volume: Optional[float] = None            # aircraft per year
        process: Optional[str] = None
        material: Optional[str] = None
        pull: Optional[Literal["auto", "x", "y", "z"]] = None

    def stored_assumptions(s, kind: str, tid: int) -> dict | None:
        from .db import ProductionAssumption
        a = (s.query(ProductionAssumption).filter(ProductionAssumption.target_kind == kind, ProductionAssumption.target_id == tid)
             .order_by(ProductionAssumption.id.desc()).first())
        return None if a is None else {**a.data, "by": a.created_by, "at": a.created_at.isoformat()}

    @progress.tracked("production", kind_arg="kind", id_arg="obj", obj_arg=True)    # progress feedback (progress.py); result unchanged
    def production_or_http(s, kind: str, obj, q: "ProductionQuery") -> tuple[dict, dict | None]:
        from dronecad.dfm import DfmError
        from . import production_service as ps
        rs = rules.active
        if obj.status != "READY":
            raise HTTPException(409, f"PRODUCTION_NOT_READY: {kind} {obj.id} is {obj.status}; the production plan needs its parts and model. "
                                     "Confirm the upload / wait for the design to be READY.")
        if rs.dfm is None:
            raise HTTPException(409, f"DFM_RULES_MISSING: rule set {rs.ruleset_id} has no dfm_processes.yaml. Add config/rules/dfm_processes.yaml "
                                     "(shipped with DroneCAD) through the rule approval flow.")
        if q.volume is not None and q.volume_per_month is not None:
            raise HTTPException(422, "BAD_VOLUME: give either volume (aircraft per year) or volume_per_month, not both.")
        stored = stored_assumptions(s, kind, obj.id)
        st_ = stored or {}
        proj_q = (s.get(Project, obj.project_id).monthly_quantity or {}).get("units_per_month")     # project monthly quantity (docs/MONTHLY_QUANTITY.md)
        vpm = q.volume_per_month if q.volume_per_month is not None else (q.volume / 12 if q.volume is not None else
                                                                       st_.get("volume_per_month") or proj_q or rs.dfm.plant.default_volumes_per_month_count[0])
        vol_from_project = q.volume_per_month is None and q.volume is None and not st_.get("volume_per_month") and bool(proj_q)
        pull = q.pull or st_.get("pull") or "auto"
        prefer = q.process if q.process is not None else st_.get("process")
        material = q.material if q.material is not None else st_.get("material")
        cache = st.state_dir / "dfm_cache"
        try:
            if kind == "upload":
                ensure_upload_files(st.state_dir, obj.id)
                parts = ps.upload_parts(obj, upload_dir(st.state_dir, obj.id) / "model.glb", pull, ps.draft_limits(rs), cache)
            else:
                parts = ps.design_parts(obj, s.get(Upload, obj.upload_id), design_dir(obj.id) / "model.glb", pull, ps.draft_limits(rs), cache, rs)
            cnc_notes = app.state.cnc_production(parts, rs, kind, obj, (upload_dir(st.state_dir, obj.id) if kind == "upload" else design_dir(obj.id)) / "model.glb",
                                                 float(vpm), s) if getattr(app.state, "cnc_production", None) else []   # CNC estimates (cnc_service.py)
            plan = ps.plan_for(parts, rs, volume_per_month=vpm, prefer=prefer or None, material=material or None, assumptions=stored,
                               mirror_pairs=ps.upload_mirror_pairs(obj) if kind == "upload" else None)
            if cnc_notes:
                plan.setdefault("notes", []).extend(cnc_notes)
            lib_f = materials_service.plan_findings(s, rs, parts, obj if kind == "upload" else None)       # MAT-IMP-001 / 002 for library materials; [] (nothing added) otherwise
            if lib_f:
                plan["material_findings"] = lib_f
                plan.setdefault("notes", []).extend(f"{f['rule_id']} {f['status']}: {f['message']}" for f in lib_f)
        except DfmError as e:
            raise HTTPException(409 if e.code == "DFM_RULES_MISSING" else 422, f"{e.code}: {e.message} {e.hint}".strip())
        plan.update({"target": {"kind": kind, "id": obj.id}, "pull": pull})
        if vol_from_project:
            plan["volume_source"] = "project monthly quantity"
            plan.setdefault("notes", []).append(f"Volume {int(proj_q):,} aircraft per month is the project's monthly quantity (set on the project; "
                                                "docs/MONTHLY_QUANTITY.md).")
        if kind == "design":
            app.state.sourcing_plan_hook(s, obj, plan)               # adds purchased_parts_cost only when a recorded price exists (sourcing_service.py)
        if kind == "design" and obj.ruleset_id and obj.ruleset_id != rs.ruleset_id:
            plan.setdefault("notes", []).append(f"The design was generated with rule set {obj.ruleset_id}; the production plan uses the active "
                                                f"rule set {rs.ruleset_id}.")
        return plan, stored

    def _production_get(s, kind, obj, q, fmt):
        from fastapi.responses import Response
        from dronecad.dfm.report import plan_csv, plan_markdown
        plan, stored = production_or_http(s, kind, obj, q)
        if fmt == "json":
            return plan
        title = f"{kind} {obj.id}" + (f" ({obj.filename})" if kind == "upload" else f" (v{obj.number})")
        if fmt == "md":
            return Response(plan_markdown(plan, title, stored), media_type="text/markdown",
                            headers={"Content-Disposition": f'attachment; filename="production_plan-{kind}-{obj.id}.md"'})
        return Response(plan_csv(plan), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="production_plan-{kind}-{obj.id}.csv"'})

    def _save_assumptions(s, kind, obj, body: ProductionAssumptionsIn):
        from .db import ProductionAssumption
        rs = rules.active
        if rs.dfm is not None and body.process and body.process not in {p.id for p in rs.dfm.processes}:
            raise HTTPException(422, f"UNKNOWN_PROCESS: '{body.process}' is not in dfm_processes.yaml. Use one of: "
                                     f"{', '.join(p.id for p in rs.dfm.processes)}.")
        if body.material:
            try:
                rs.material(body.material)
            except StopIteration:
                raise HTTPException(422, f"UNKNOWN_MATERIAL: '{body.material}' is not in materials.yaml.")
        data = body.model_dump(exclude={"updated_by"})
        s.add(ProductionAssumption(target_kind=kind, target_id=obj.id, data=data, created_by=body.updated_by.strip()))
        s.commit()
        hist = [{"by": a.created_by, "at": a.created_at.isoformat(), **a.data} for a in
                s.query(ProductionAssumption).filter(ProductionAssumption.target_kind == kind, ProductionAssumption.target_id == obj.id)
                .order_by(ProductionAssumption.id.desc()).limit(20)]
        return {"current": hist[0], "history": hist}

    @app.get("/api/uploads/{uid}/production")
    def upload_production(uid: int, volume_per_month: Optional[float] = None, volume: Optional[float] = None, process: Optional[str] = None,
                          material: Optional[str] = None, pull: Optional[Literal["auto", "x", "y", "z"]] = None,
                          format: Literal["json", "md", "csv"] = "json", s=Depends(db)):
        """DFM findings, process comparison, cost-estimate ranges, break-even and the assembly production plan for a confirmed upload.
        Query values override the stored assumptions. Rule checks and estimates only."""
        s.expire_all()
        return _production_get(s, "upload", get_upload(s, uid), ProductionQuery(volume_per_month=volume_per_month, volume=volume,
                               process=process, material=material, pull=pull), format)

    @app.get("/api/designs/{did}/production")
    def design_production(did: int, volume_per_month: Optional[float] = None, volume: Optional[float] = None, process: Optional[str] = None,
                          material: Optional[str] = None, pull: Optional[Literal["auto", "x", "y", "z"]] = None,
                          format: Literal["json", "md", "csv"] = "json", s=Depends(db)):
        s.expire_all()
        return _production_get(s, "design", get_design(s, did), ProductionQuery(volume_per_month=volume_per_month, volume=volume,
                               process=process, material=material, pull=pull), format)

    @app.post("/api/uploads/{uid}/production/assumptions", status_code=201)
    def upload_production_assumptions(uid: int, body: ProductionAssumptionsIn, s=Depends(db)):
        """Store the chosen volume / process / material / pull axis with who and when (append-only history)."""
        return _save_assumptions(s, "upload", get_upload(s, uid), body)

    @app.post("/api/designs/{did}/production/assumptions", status_code=201)
    def design_production_assumptions(did: int, body: ProductionAssumptionsIn, s=Depends(db)):
        return _save_assumptions(s, "design", get_design(s, did), body)

    # ------------------------------------------------------------ inspection and quality plan (quality_service.py)
    from .quality_service import install_quality
    install_quality(app, rules=rules, db=db, get_upload=get_upload, get_design=get_design, production_or_http=production_or_http,
                    ProductionQuery=ProductionQuery, balance_or_http=balance_or_http)

    @app.get("/api/projects/{pid}/mass")
    def mass(pid: int, s=Depends(db)):
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        rs = rules.active
        inputs = [PartMassInput(x.part_no, x.name, x.volume_m3, tuple(x.centroid_m) if x.centroid_m else None,
                                x.material_id, x.volume_trusted, parent=u.filename)
                  for u in p.uploads if u.status == "READY" for x in u.parts]
        eff = materials_service.effective_rules(s, rs)
        tree = rollup(inputs, eff, p.name).to_dict()
        out = {"ruleset_id": rs.ruleset_id, "placeholder_rules": not rs.is_released,
               "unit_note": "SI internally (kg, m); *_g and *_mm are display values.",
               "tree": tree}
        if eff is not rs:                       # library materials in use: MAT-IMP-001 / 002 findings (absent otherwise)
            lib_f = materials_service.material_findings(rs, eff._lib, [(x.part_no, x.material_id) for u in p.uploads if u.status == "READY" for x in u.parts])
            if lib_f:
                out["material_findings"] = lib_f
        return out

    moulding_service.install(app, st, sm, rules, get_upload, get_design, design_dir)   # mould-ready geometry checks (docs/MOULDING.md)
    from . import cnc_service
    cnc_service.install(app, st, sm, rules, get_upload, get_design, design_dir)        # CNC machining analysis, nesting (docs/CNC.md)
    from .payload_service import install_payload; install_payload(app, st, sm, rules, db, get_design, get_upload, balance_or_http)   # WP-C swappable payload mode (docs/PAYLOAD_SWAP.md)
    from .bay_service import install_bay; install_bay(app, st, sm, rules)             # WP-B1 battery / payload bay sizing and fit check (docs/BAY_CHECK.md)
    from .baygen_service import install_baygen; install_baygen(app, st, sm, rules)     # printable bay / canopy / fit-check sets and the fit-check record (docs/BAY_GENERATOR.md)
    from .harness_service import install_harness; install_harness(app, st, sm, rules, get_design)    # wiring harness planning (docs/HARNESS.md)
    from .keepout_service import install_keepout; install_keepout(app, st, sm, rules, get_design, get_upload)    # antenna / GPS keep-out zones (docs/KEEPOUT.md)
    app.state.release.record_hooks += [("harness", app.state.harness_record), ("keepout", app.state.keepout_record)]   # release record sections
    from .mounts_service import install_mounts; install_mounts(app, st, sm, rules)    # motor / prop / landing-gear mounts, prop clearance (docs/MOUNTS.md)
    from .recovery_service import install_recovery; install_recovery(app, st, sm, rules)   # parachute recovery bay + hatch, deployment keep-out (docs/RECOVERY.md)

    from .trash import install_trash; install_trash(app, st, sm, rules, db)       # move to trash, restore, delete forever (docs/TRASH.md)
    from .fixit_service import install_fixit; install_fixit(app, st, sm, rules, db, get_design, release_svc, runner)   # fix-it buttons: corrected copy as a new version (docs/FIX_IT.md)
    from .winglet_service import install_winglets; install_winglets(app, st, sm, rules, db, get_design, get_upload, runner)   # wingtips / winglets, Winglet types page (docs/WINGLETS.md)

    static = Path(os.environ.get("DRONECAD_STATIC_DIR", st.config_dir.parent / "frontend" / "dist"))
    if (static / "index.html").exists():
        from fastapi.responses import FileResponse as _FR
        from fastapi.staticfiles import StaticFiles

        class HashedAssets(StaticFiles):
            """Vite names every built file after its content hash, so a file under /assets never changes: the browser may keep it for a
            year and never ask again. (index.html is not under /assets and is always revalidated, so a new build is picked up at once.)"""
            async def get_response(self, path, scope):
                r = await super().get_response(path, scope)
                if r.status_code in (200, 304):
                    r.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                return r

        app.mount("/assets", HashedAssets(directory=static / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):          # client-side routes fall back to index.html; unknown /api paths stay 404
            if path.startswith("api/"):
                raise HTTPException(404, "not found")
            f = static / path
            if path and f.is_file():
                return _FR(f)
            return _FR(static / "index.html", headers={"Cache-Control": "no-cache"})

    # Added LAST so it is the outermost middleware: every other middleware (e.g. the DEMO stamp) sees the plain body first.
    # Compress text answers (JSON, JS, CSS): the app's JS and the larger JSON lists shrink 3-6x over a network. Already-compressed and binary
    # downloads (zip packages, GLB models, images, fonts) are passed through untouched so the desktop app does not spend CPU on them.
    from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5,
                       exclude_content_types=DEFAULT_EXCLUDED_CONTENT_TYPES + ("model/gltf-binary", "application/octet-stream", "application/step", "model/step"))
    return app


def app_factory() -> FastAPI:       # uvicorn --factory dronecad.app.main:app_factory
    return create_app()
