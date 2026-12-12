"""Glue between stored uploads / designs and the pure work-instruction module (dronecad.workinst): builds the part list (naming
layer labels, mirrored wing parts, confirmed process families), reads the part meshes from the stored model GLB for the fixture
saddles, stores accepted choices (append-only, who / when) and writes the package files. Never changes geometry.

Routes (installed by install_workinst):
  GET  /api/{uploads|designs}/{id}/work-instructions?volume_per_month=&format=json|md|csv
  GET  /api/{uploads|designs}/{id}/fixtures?volume_per_month=
  GET  /api/{uploads|designs}/{id}/fixtures/files/{fixture_id}/{name}      generated DXF / STEP
  GET  /api/{uploads|designs}/{id}/work-instructions/stations/{code}.svg     exploded view of one station's parts
  POST /api/{uploads|designs}/{id}/work-instructions/choices                 accepted joint methods / volume / acceptance (who, when)
Accepted choices are stored in the production_assumptions table with target_kind 'wi_upload' / 'wi_design' (no new table)."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from dronecad import progress
from dronecad.workinst import DISCLAIMER, WorkInstError
from dronecad.workinst.parts import WiPart

PROCESS_FAMILY = {"print": "printed", "composite": "composite", "foam": "foam_moulded", "purchased": "purchased", "sheet": "plate_cut",
                  "metal": "purchased", "laser": "plate_cut"}
CACHE_VERSION = "wi-files-1"
_CONTACTS: dict[str, dict] = {}           # GLB sha256 -> {(gap, bbox pairs): mesh-confirmed pairs}; the mesh check is the slow part
_MESHES: dict[str, dict] = {}             # GLB sha256 -> meshes (small LRU)
PKG_DIR = "assembly"
Fmt = Literal["json", "md", "csv"]


class JointChoice(BaseModel):
    method: str
    adhesive: Optional[str] = None


class WorkInstChoicesIn(BaseModel):
    volume_per_month: Optional[float] = Field(None, gt=0, le=10_000_000)
    joint_choices: dict[str, JointChoice] = Field(default_factory=dict, description="'PARTA|PARTB' -> accepted joining method (+ adhesive)")
    accepted: bool = Field(False, description="the person accepts these work instructions for this design / upload version")
    note: str = Field("", max_length=1000)
    updated_by: str = Field(min_length=1, max_length=100)


# ------------------------------------------------------------------ part lists
def design_parts(d, upload) -> list[WiPart]:
    from dronecad.generate.naming import describe
    from .assembly_make import as_drawn_tag
    from .balance_service import mirrored_fn
    mirrored = mirrored_fn(d.summary, upload.parts[0].part_no if upload and upload.parts else None)
    names = describe(d.parts)
    out = []
    for p in d.parts:
        n = names.get(p.part_no)
        tag = as_drawn_tag(p)          # assembly Make: a body carried as drawn / bought keeps its role and confirmed family, like an upload body
        out.append(WiPart(p.part_no, p.name, p.kind, "upload" if tag else "design", int(p.qty or 1), p.material_id, tag or PROCESS_FAMILY.get(p.process),
                          [float(v) for v in p.bbox_mm] if p.bbox_mm else None, list(p.features or []), bool(mirrored(p.part_no)),
                          n.label if n else p.name, n.item if n else "", bool(p.standard)))
    return out


def upload_parts(up) -> list[WiPart]:
    out = []
    for p in up.parts:
        out.append(WiPart(p.part_no, p.name, p.part_class, "upload", 1, p.material_id, getattr(p, "process_family", None),
                          [float(v) for v in p.bbox_mm] if p.bbox_mm else None, [], False, p.name, ""))
    return out


def load_meshes(glb: Path) -> tuple[Optional[dict], Optional[dict]]:
    """(meshes, contact cache) for a stored model GLB, cached by its content hash."""
    if not glb.exists():
        return None, None
    from .production_service import load_glb_meshes
    sha = hashlib.sha256(glb.read_bytes()).hexdigest()
    if sha not in _MESHES:
        progress.stage("Loading the part meshes from the model")
        if len(_MESHES) >= 8:
            old = next(iter(_MESHES))
            _MESHES.pop(old)
            _CONTACTS.pop(old, None)
        _MESHES[sha] = load_glb_meshes(glb)
    return _MESHES[sha], _CONTACTS.setdefault(sha, {})


# ------------------------------------------------------------------ files
def ensure_fixture_files(plan: dict, cache_root: Path, rs) -> Path:
    """Write the generated fixtures' DXF / STEP once per geometry (content-addressed cache) and fill each fixture's file list."""
    from dronecad.workinst.fixtures import write_fixture_files
    gen = [{"id": f["id"], "kind": f["kind"], "station": f["station"], "geometry": f["geometry"]} for f in plan["fixtures"] if f.get("generated") and f.get("geometry")]
    key = hashlib.sha256((CACHE_VERSION + json.dumps(gen, sort_keys=True, default=str) + rs.ruleset_id).encode()).hexdigest()[:24]
    d = cache_root / key
    index = d / "files.json"
    files = None
    if index.exists():
        try:
            files = json.loads(index.read_text(encoding="utf-8"))
            if not all((d / x["path"]).is_file() for fl in files.values() for x in fl):
                files = None                                  # partial / stale cache entry: regenerate
        except (OSError, ValueError, KeyError, TypeError):
            files = None
    if files is None:
        cache_root.mkdir(parents=True, exist_ok=True)
        import os
        import threading
        tmp = cache_root / f"{key}.tmp-{os.getpid()}-{threading.get_ident()}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)                               # also when no fixture is generated (no meshes): empty index
        write_fixture_files(plan["fixtures"], tmp, rs.workinst)
        files = {f["id"]: f["files"] for f in plan["fixtures"] if f.get("files")}
        (tmp / "files.json").write_text(json.dumps(files, sort_keys=True), encoding="utf-8")
        shutil.rmtree(d, ignore_errors=True)
        try:
            tmp.rename(d)
        except OSError:                                       # another request finished the same entry first
            shutil.rmtree(tmp, ignore_errors=True)
    for f in plan["fixtures"]:
        f["files"] = files.get(f["id"], [])
    return d


def station_svg(plan: dict, meshes: Optional[dict], code: str) -> str:
    """Exploded isometric view of one station's parts (the starboard parts for the mirrored port station)."""
    import numpy as np
    from dronecad.export.documents import _CSS, _feature_edges, _svg_view, explode_offsets
    st = next((s for s in plan["stations"] if s["code"] == code), None)
    if st is None:
        raise WorkInstError("UNKNOWN_STATION", f"Station '{code}' is not in these work instructions.", "Use a station code from the station list.")
    nos = sorted({p["part_no"] for s in st["steps"] for p in s["parts"]})
    if st.get("mirror_of"):
        src = next(s for s in plan["stations"] if s["id"] == st["mirror_of"])
        nos = sorted({p["part_no"] for s in src["steps"] for p in s["parts"]})
    if not nos and st["id"] == "final":
        nos = sorted({p["part_no"] for p in plan["parts"]})
    ms = {n: meshes[n] for n in nos if meshes and n in meshes}
    W, H = 900, 560
    if not ms:
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} 80" width="{W}" height="80"><rect width="100%" height="100%" fill="#fff"/>{_CSS}'
                f'<text x="14" y="40">{code}: no part geometry to draw for this station.</text></svg>')
    kinds = {p["part_no"]: ("component" if p["category"] == "component" else "fastener" if p["hardware"] else "print_segment") for p in plan["parts"]}
    smooth = {p["part_no"] for p in plan["parts"] if p["hardware"] or p["category"] == "spar"}     # round parts: draw tessellation lines
    edges = {n: _feature_edges(m, 0.3 if n in smooth else 28.0) for n, m in ms.items()}
    centres = {n: m.bounds.mean(0) for n, m in ms.items()}
    allv = np.concatenate([m.vertices for m in ms.values()])
    off = explode_offsets(centres, allv.mean(0), kinds, 0.5)
    if st.get("mirror_of"):
        for n in edges:
            edges[n] = edges[n] * np.array([1.0, -1.0, 1.0])
            off[n] = off[n] * np.array([1.0, -1.0, 1.0])
    g, _ = _svg_view(edges, kinds, "iso", W, H - 20, f"STATION {code} - {st['name']} (exploded, isometric)", labels=True, offsets=off)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}"><rect width="100%" height="100%" fill="#fff"/>{_CSS}{g}'
            f'<text x="14" y="{H - 8}">Offsets for visualisation only. Part numbers shown without the assembly prefix.</text></svg>')


def write_package_files(pkg: Path, plan: Optional[dict], title: str, stored: Optional[dict], cache_dir: Optional[Path], meshes: Optional[dict],
                        error: Optional[dict] = None) -> bool:
    """assembly/assembly_work_instructions.md / .csv / .json, assembly/fixtures/<id>/*.dxf|.step, assembly/stations/<code>.svg in a
    design package (idempotent) and their manifest hashes. A plan that cannot be computed is written as such, never hidden."""
    from dronecad.workinst.report import plan_csv, plan_markdown
    if not pkg.exists():
        return False
    out = pkg / PKG_DIR
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    if plan is not None:
        (out / "assembly_work_instructions.md").write_text(plan_markdown(plan, title, stored), encoding="utf-8")
        (out / "assembly_work_instructions.csv").write_text(plan_csv(plan), encoding="utf-8")
        if cache_dir is not None and cache_dir.exists():
            for f in plan["fixtures"]:
                for x in f.get("files") or []:
                    src = cache_dir / x["path"]
                    if src.exists():
                        (out / "fixtures" / f["id"]).mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(src, out / "fixtures" / x["path"])
        (out / "stations").mkdir()
        for st in plan["stations"]:
            if st["code"] in ("KIT", "TST"):
                continue
            (out / "stations" / f"{st['code']}.svg").write_text(station_svg(plan, meshes, st["code"]), encoding="utf-8")
        slim = json.loads(json.dumps(plan))
        (out / "assembly_work_instructions.json").write_text(json.dumps(slim, indent=1, sort_keys=True), encoding="utf-8")
        (out / "README.txt").write_text("Assembly work instructions (DRAFT / UNRELEASED).\n" + DISCLAIMER + "\n\nassembly_work_instructions.md  numbered "
                                        "document, one page per station\nassembly_work_instructions.csv  one row per step\nassembly_work_instructions.json  "
                                        "full data (joints, sequence, stations, fixtures, QC checkpoints, findings, rule ids)\nfixtures/<id>/  generated "
                                        "fixture flat patterns (DXF, mm) and STEP (aircraft frame)\nstations/<code>.svg  exploded view per station\n"
                                        "PDF: not produced (no PDF library installed); print the Markdown.\n", encoding="utf-8")
    else:
        (out / "assembly_work_instructions.md").write_text(f"# Assembly work instructions - {title}\n\n**NOT COMPUTED** - {error['code']}: {error['message']} "
                                                           f"{error.get('hint', '')}\n\n{DISCLAIMER}\n", encoding="utf-8")
        (out / "assembly_work_instructions.json").write_text(json.dumps({"error": error}, indent=1, sort_keys=True), encoding="utf-8")
    mf = pkg / "manifest.json"
    if mf.exists():
        man = json.loads(mf.read_text(encoding="utf-8"))
        files = {k: v for k, v in man.setdefault("files", {}).items() if not k.startswith(PKG_DIR + "/")}
        for p in sorted(out.rglob("*")):
            if p.is_file():
                files[p.relative_to(pkg).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
        man["files"] = files
        mf.write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")
    return True


# ------------------------------------------------------------------ routes
def install_workinst(app, st, sm, rules) -> None:
    from fastapi import Depends, HTTPException
    from fastapi.responses import FileResponse, Response
    from .db import Design, ProductionAssumption, Upload
    from .pipeline import ensure_upload_files, upload_dir
    from .storage import get_store

    def db():
        with sm() as s:
            yield s

    def target(s, kind: str, tid: int):
        obj = s.get(Upload if kind == "upload" else Design, tid)
        if obj is None:
            raise HTTPException(404, f"{kind} {tid} not found")
        return obj

    def design_dir(did: int) -> Path:
        d = st.state_dir / "designs" / str(did)
        if not (d / "model.glb").exists():
            get_store().sync_down(f"designs/{did}", d)
        return d

    def glb_of(kind, obj) -> Path:
        if kind == "upload":
            ensure_upload_files(st.state_dir, obj.id)
            return upload_dir(st.state_dir, obj.id) / "model.glb"
        return design_dir(obj.id) / "model.glb"

    def stored_choices(s, kind, tid) -> Optional[dict]:
        a = (s.query(ProductionAssumption).filter(ProductionAssumption.target_kind == "wi_" + kind, ProductionAssumption.target_id == tid)
             .order_by(ProductionAssumption.id.desc()).first())
        return None if a is None else {**a.data, "by": a.created_by, "at": a.created_at.isoformat()}

    def balance_of(s, kind, obj) -> Optional[dict]:
        if kind != "design":
            return None
        try:
            from .balance_service import design_balance
            rs = rules.active
            return design_balance(obj, s.get(Upload, obj.upload_id), obj.parts, rs) if rs.balance is not None else None
        except Exception:      # noqa: BLE001 - the CG test step then cites the rule only; never blocks the instructions
            return None

    @progress.tracked("workinst", kind_arg="kind", id_arg="obj", obj_arg=True)
    def compute(s, kind, obj, volume_per_month: Optional[float], with_files: bool = True) -> tuple[dict, Optional[dict], Optional[dict], Optional[Path]]:
        from dronecad.workinst.plan import work_instructions
        rs = rules.active
        if obj.status != "READY":
            raise HTTPException(409, f"WORKINST_NOT_READY: {kind} {obj.id} is {obj.status}; work instructions need its parts and model. "
                                     "Confirm the upload / wait for the design to be READY.")
        if rs.workinst is None:
            raise HTTPException(409, f"WORKINST_RULES_MISSING: rule set {rs.ruleset_id} has no workinst.yaml. Add config/rules/workinst.yaml "
                                     "(shipped with DroneCAD) through the rule approval flow.")
        stored = stored_choices(s, kind, obj.id)
        sc = stored or {}
        vpm = volume_per_month or sc.get("volume_per_month") or (rs.dfm.plant.default_volumes_per_month_count[0] if rs.dfm else 1000)
        parts = upload_parts(obj) if kind == "upload" else design_parts(obj, s.get(Upload, obj.upload_id))
        meshes, contact_cache = load_meshes(glb_of(kind, obj))
        title = f"{kind} {obj.id}" + (f" ({obj.filename})" if kind == "upload" else f" (v{obj.number})")
        progress.stage("Building joints, stations and steps")
        try:
            plan = work_instructions(parts, rs, volume_per_month=float(vpm), overrides=sc.get("joint_choices") and
                                     {k: {**v, "by": sc.get("by")} for k, v in sc["joint_choices"].items()},
                                     meshes=meshes, balance=balance_of(s, kind, obj), title=title, contact_cache=contact_cache,
                                     gen_joints=((obj.summary or {}).get("joints") or None) if kind == "design" else None)
        except WorkInstError as e:
            raise HTTPException(409 if e.code == "WORKINST_RULES_MISSING" else 422, f"{e.code}: {e.message} {e.hint}".strip())
        plan.update({"target": {"kind": kind, "id": obj.id}, "stored_choices": stored})
        if kind == "design" and obj.ruleset_id and obj.ruleset_id != rs.ruleset_id:
            plan.setdefault("notes", []).append(f"The design was generated with rule set {obj.ruleset_id}; the work instructions use the active rule set {rs.ruleset_id}.")
        cache = None
        if with_files:
            progress.stage("Generating fixture files")
            cache = ensure_fixture_files(plan, st.state_dir / "workinst_cache", rs)
            base = f"/api/{kind}s/{obj.id}/fixtures/files"
            for f in plan["fixtures"]:
                for x in f["files"]:
                    x["url"] = f"{base}/{x['path']}"
        return plan, stored, meshes, cache

    def get_wi(s, kind, tid, volume_per_month, fmt):
        from dronecad.workinst.report import plan_csv, plan_markdown
        obj = target(s, kind, tid)
        plan, stored, _, _ = compute(s, kind, obj, volume_per_month)
        if fmt == "json":
            return plan
        name = f"assembly_work_instructions-{kind}-{tid}"
        if fmt == "md":
            return Response(plan_markdown(plan, plan["title"], stored), media_type="text/markdown",
                            headers={"Content-Disposition": f'attachment; filename="{name}.md"'})
        return Response(plan_csv(plan), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})

    def get_fixtures(s, kind, tid, volume_per_month):
        obj = target(s, kind, tid)
        plan, _, _, _ = compute(s, kind, obj, volume_per_month)
        return {"disclaimer": plan["disclaimer"], "target": plan["target"], "ruleset_id": plan["ruleset_id"], "line": plan["line"],
                "fixtures": plan["fixtures"], "placeholder_rules": plan["placeholder_rules"]}

    def get_file(s, kind, tid, fid, name):
        if not re.fullmatch(r"[A-Za-z0-9._-]+", fid) or not re.fullmatch(r"[A-Za-z0-9._@%-]+\.(dxf|step)", name):
            raise HTTPException(404, "file not found")
        obj = target(s, kind, tid)
        _, _, _, cache = compute(s, kind, obj, None)
        f = (cache / fid / name) if cache else None
        if f is None or not f.is_file():
            raise HTTPException(404, f"FIXTURE_FILE_NOT_FOUND: {fid}/{name} is not a generated fixture file of this {kind}.")
        return FileResponse(f, media_type="application/dxf" if name.endswith(".dxf") else "model/step", filename=name)

    def get_svg(s, kind, tid, code):
        obj = target(s, kind, tid)
        plan, _, meshes, _ = compute(s, kind, obj, None, with_files=False)
        try:
            return Response(station_svg(plan, meshes, code), media_type="image/svg+xml")
        except WorkInstError as e:
            raise HTTPException(404, f"{e.code}: {e.message}")

    def post_choices(s, kind, tid, body: WorkInstChoicesIn):
        from dronecad.workinst.plan import validate_overrides
        obj = target(s, kind, tid)
        rs = rules.active
        if rs.workinst is None:
            raise HTTPException(409, f"WORKINST_RULES_MISSING: rule set {rs.ruleset_id} has no workinst.yaml.")
        if kind == "design" and getattr(obj, "state", None) in ("APPROVED", "RELEASED"):
            raise HTTPException(409, f"WORKINST_LOCKED: design {obj.id} is {obj.state}; create a new design version to change its work instructions.")
        ch = {k: v.model_dump(exclude_none=True) for k, v in body.joint_choices.items()}
        try:
            validate_overrides(rs.workinst, ch)
            if ch and obj.status == "READY":
                known = {p.part_no for p in obj.parts}
                for k in ch:
                    miss = [x for x in k.split("|") if x not in known]
                    if miss:
                        raise WorkInstError("UNKNOWN_PART", f"Joint choice '{k}' names part(s) {', '.join(miss)} that are not in this {kind}.",
                                            "Copy the joint key from the joint list.")
        except WorkInstError as e:
            raise HTTPException(422, f"{e.code}: {e.message} {e.hint}".strip())
        data = {"volume_per_month": body.volume_per_month, "joint_choices": ch, "accepted": body.accepted, "note": body.note.strip()}
        if body.accepted and obj.status == "READY":
            plan, _, _, _ = compute(s, kind, obj, body.volume_per_month, with_files=False)
            data["accepted_plan_sha256"] = hashlib.sha256(json.dumps({k: plan[k] for k in ("joints", "stations", "rule_ids_used")}, sort_keys=True,
                                                                     default=str).encode()).hexdigest()
        s.add(ProductionAssumption(target_kind="wi_" + kind, target_id=obj.id, data=data, created_by=body.updated_by.strip()))
        s.commit()
        hist = [{"by": a.created_by, "at": a.created_at.isoformat(), **a.data} for a in
                s.query(ProductionAssumption).filter(ProductionAssumption.target_kind == "wi_" + kind, ProductionAssumption.target_id == obj.id)
                .order_by(ProductionAssumption.id.desc()).limit(20)]
        return {"current": hist[0], "history": hist}

    @app.get("/api/uploads/{uid}/work-instructions")
    def upload_wi(uid: int, volume_per_month: Optional[float] = None, format: Fmt = "json", s=Depends(db)):
        """Assembly work instructions for a confirmed upload (e.g. a multi-body assembly): joint graph, stations, steps with torque and
        cure data, line balance, fixtures, QC checkpoints. Rule-checked instructions only (placeholder rule values)."""
        s.expire_all()
        return get_wi(s, "upload", uid, volume_per_month, format)

    @app.get("/api/designs/{did}/work-instructions")
    def design_wi(did: int, volume_per_month: Optional[float] = None, format: Fmt = "json", s=Depends(db)):
        s.expire_all()
        return get_wi(s, "design", did, volume_per_month, format)

    @app.get("/api/uploads/{uid}/fixtures")
    def upload_fx(uid: int, volume_per_month: Optional[float] = None, s=Depends(db)):
        s.expire_all()
        return get_fixtures(s, "upload", uid, volume_per_month)

    @app.get("/api/designs/{did}/fixtures")
    def design_fx(did: int, volume_per_month: Optional[float] = None, s=Depends(db)):
        s.expire_all()
        return get_fixtures(s, "design", did, volume_per_month)

    @app.get("/api/uploads/{uid}/fixtures/files/{fid}/{name}")
    def upload_fx_file(uid: int, fid: str, name: str, s=Depends(db)):
        return get_file(s, "upload", uid, fid, name)

    @app.get("/api/designs/{did}/fixtures/files/{fid}/{name}")
    def design_fx_file(did: int, fid: str, name: str, s=Depends(db)):
        return get_file(s, "design", did, fid, name)

    @app.get("/api/uploads/{uid}/work-instructions/stations/{code}.svg")
    def upload_station_svg(uid: int, code: str, s=Depends(db)):
        return get_svg(s, "upload", uid, code)

    @app.get("/api/designs/{did}/work-instructions/stations/{code}.svg")
    def design_station_svg(did: int, code: str, s=Depends(db)):
        return get_svg(s, "design", did, code)

    @app.post("/api/uploads/{uid}/work-instructions/choices", status_code=201)
    def upload_choices(uid: int, body: WorkInstChoicesIn, s=Depends(db)):
        """Store accepted joint methods / volume / acceptance with who and when (append-only history)."""
        return post_choices(s, "upload", uid, body)

    @app.post("/api/designs/{did}/work-instructions/choices", status_code=201)
    def design_choices(did: int, body: WorkInstChoicesIn, s=Depends(db)):
        return post_choices(s, "design", did, body)

    app.state.workinst_package = lambda s, d, pkg: _package_for(s, d, pkg, compute)
    app.state.workinst_compute = compute          # shop-floor mode reuses the same plan (shopfloor_service.py): no second sequencer


def _package_for(s, d, pkg: Path, compute) -> None:
    """Called from the design export: write the assembly/ files into the package (or the error, never hidden). Never breaks an
    unrelated export: if the instructions or the fixture files cannot be produced, the package says so (code + message) and the
    export continues; the cause is logged."""
    import logging
    from fastapi import HTTPException
    title = f"design v{d.number}"
    try:
        try:
            plan, stored, meshes, cache = compute(s, "design", d, None)
        except HTTPException:
            raise
        except Exception as e:                                # fixture CAD / cache failure: instructions without the files
            logging.getLogger(__name__).warning("work-instruction fixture files not written for design %s: %s", d.id, e)
            plan, stored, meshes, cache = compute(s, "design", d, None, with_files=False)
            plan.setdefault("notes", []).append(f"FIXTURE_FILES_NOT_WRITTEN: {type(e).__name__}: {e}. Fetch them from /fixtures.")
        write_package_files(pkg, plan, title, stored, cache, meshes)
    except HTTPException as e:
        write_package_files(pkg, None, title, None, None, None, error={"code": "WORK_INSTRUCTIONS_NOT_RUN", "message": str(e.detail), "hint": ""})
    except Exception as e:                                    # noqa: BLE001 - recorded in the package, export continues
        logging.getLogger(__name__).exception("work instructions not written for design %s", d.id)
        try:
            write_package_files(pkg, None, title, None, None, None, error={"code": "WORK_INSTRUCTIONS_NOT_RUN",
                                "message": f"{type(e).__name__}: {e}", "hint": "See the server log; GET /work-instructions shows the cause."})
        except Exception:                                     # noqa: BLE001
            logging.getLogger(__name__).exception("could not record the work-instruction error in the package")
