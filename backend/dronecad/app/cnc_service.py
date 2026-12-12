"""Glue between stored uploads / designs and the pure CNC module (dronecad.cnc), plus its API routes (docs/CNC.md).

Reads the part meshes from the stored model GLB (one node per part, metres -> mm), decides which parts are machined (the assembly
`process_family` tag - 'machined' and the cnc_* technique ids, plate_cut -, then the material family and the geometry class; a
stored or query choice overrides), analyses every machined part once per model / rule set / choices (cached), re-costs it for any
volume, nests the plate parts and stores the user's choices append-only with who / when (CncChoice). Never changes geometry:
stock blanks and nested sheets are derived artefacts.

Routes (permissions by access.py prefixes: GET = view, POST under /api/designs = generate_design, under /api/uploads = upload):
  GET  /api/{uploads|designs}/{id}/cnc?volume_per_month=&part=&format=json|md|csv
  GET  /api/{uploads|designs}/{id}/cnc/nesting?volume_per_month=        (layouts + SVG previews)
  GET  /api/{uploads|designs}/{id}/cnc/nesting/{group}/{sheet}.dxf?layout=production|kit
  GET  /api/{uploads|designs}/{id}/cnc/export                           (ZIP of the cnc/ folder)
  POST /api/{uploads|designs}/{id}/cnc/choices                          (append-only, who / when)
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from dronecad import progress
from .db import Base, now

CACHE_VERSION = "cnc-2"   # 2: unsuitable stored machine choice falls back to automatic; open / invalid bodies excluded
Fmt = Literal["json", "md", "csv"]
Layout = Literal["production", "kit"]
_MEM: dict[str, dict] = {}
MAX_PARTS = 400
SKIP_FAMILIES = {"foam_moulded": "foam moulded part (body tag)", "injection_moulded": "injection-moulded part (body tag)",
                 "composite": "composite laminate (body tag)", "purchased": "purchased part (body tag)", "printed": "printed part (body tag)"}


class CncChoice(Base):
    """CNC choices a person accepted for one part (process machined / none, machine, stock material, finishes). Append-only: the newest
    row per (target, part) is current; older rows are the history."""
    __tablename__ = "cnc_choices"
    id: Mapped[int] = mapped_column(primary_key=True)
    target_kind: Mapped[str] = mapped_column(String(10), index=True)
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    part_no: Mapped[str] = mapped_column(String(60), index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CncChoiceIn(BaseModel):
    part_no: str = Field(min_length=1, max_length=60)
    process: Optional[Literal["machined", "none"]] = Field(None, description="None = from the body tag / material / geometry; 'none' = not machined")
    machine: Optional[str] = Field(None, description="cnc.yaml machine id (mill_3axis, router_2_5d, laser, lathe)")
    stock: Optional[str] = Field(None, description="cnc.yaml stock material id (al_6061_t6, al_7075_t6, ss_304, ti_6al4v, birch_ply ...)")
    finishes: list[str] = Field(default_factory=list, description="cnc.yaml finish ids on top of the default finish")
    note: str = Field("", max_length=1000)
    accepted_by: str = Field(min_length=1, max_length=100)


def latest_choices(s, kind: str, tid: int) -> dict[str, dict]:
    rows = s.query(CncChoice).filter(CncChoice.target_kind == kind, CncChoice.target_id == tid).order_by(CncChoice.id.asc()).all()
    return {r.part_no: {**r.data, "by": r.created_by, "at": r.created_at.isoformat()} for r in rows}


# ------------------------------------------------------------------ part selection
def selection(rs, tag: Optional[str], material_id: Optional[str], standard: bool, kind: str, choice: dict) -> tuple[str, str]:
    """('yes' | 'candidate' | 'no', reason). 'candidate' = analysed, kept when the geometry is a plate / prismatic / turned part."""
    from dronecad.cnc import MACHINED_TAGS
    proc = choice.get("process")
    if proc == "none":
        return "no", "excluded by choice"
    if proc == "machined":
        return "yes", "machined by choice"
    if tag in MACHINED_TAGS or tag == "plate_cut":
        return "yes", f"body tag {tag}"
    if tag in SKIP_FAMILIES:
        return "no", SKIP_FAMILIES[tag]
    if standard or kind in ("fastener", "dowel_pin", "component"):
        return "no", "purchased / standard part (choose 'machined' to make it)"
    if material_id:
        try:
            fam = rs.material(material_id).family
        except StopIteration:
            return "candidate", f"unknown material {material_id}"
        if fam in ("metal", "wood"):
            return "yes", f"material family {fam} ({material_id})"
        if fam == "composite":
            return "candidate", f"composite material {material_id}: machined only as a flat plate"
        return "no", f"material family {fam} ({material_id}) is moulded / printed, not machined (choose 'machined' to override)"
    return "candidate", "no tag and no material: machined when the geometry is a plate, prismatic or turned part"


def _key(glb: Path, rs, items: list) -> str:
    h = hashlib.sha256(glb.read_bytes())
    h.update(json.dumps([CACHE_VERSION, rs.ruleset_id, items], sort_keys=True, default=str).encode())
    return h.hexdigest()[:24]


def analyse_rows(rs, glb: Path, parts: list[dict], cache_dir: Optional[Path]) -> dict:
    """Geometry-level analysis of every selected part (volume independent; cached). parts: [{part_no, name, tag, material_id, qty,
    standard, kind, choice}]. Returns {rows, not_machined, mirror_pairs}."""
    from dronecad.cnc import CncError
    from dronecad.cnc.report import part_report
    from dronecad.dfm.plan import PartIn, mirror_pairs
    from .production_service import load_glb_meshes
    items = [{k: p.get(k) for k in ("part_no", "tag", "material_id", "qty", "standard", "kind", "excluded")} | {"choice": {k: p["choice"].get(k) for k in
             ("process", "machine", "stock", "finishes", "machine_asked")}} for p in parts]
    key = _key(glb, rs, items)
    if key in _MEM:
        return copy.deepcopy(_MEM[key])
    f = cache_dir / f"{key}.json" if cache_dir else None
    if f is not None and f.exists():
        res = json.loads(f.read_text(encoding="utf-8"))
        _MEM[key] = res
        return copy.deepcopy(res)
    progress.stage("Loading the part meshes from the model")
    meshes = load_glb_meshes(glb)
    if len(meshes) > 2000:
        raise CncError("TOO_MANY_PARTS", f"The model has {len(meshes)} parts; the CNC analysis handles up to 2000.", "Run it per sub-assembly upload.")
    env = sorted(max((m.envelope_mm for m in rs.cnc.machines), key=lambda e: sorted(e, reverse=True)), reverse=True)
    rows, notm, pins = [], [], []
    for p in progress.each(parts, "CNC analysis per part (class, setups, stock, tolerance)"):
        m = meshes.get(p["part_no"])
        sel, why = selection(rs, p["tag"], p["material_id"], p["standard"], p["kind"] or "", p["choice"])
        if m is None:
            notm.append({"part_no": p["part_no"], "name": p["name"], "reason": "no mesh in the stored model"})
            continue
        if p.get("excluded"):
            notm.append({"part_no": p["part_no"], "name": p["name"], "reason": p["excluded"]})
            continue
        if sel == "no":
            notm.append({"part_no": p["part_no"], "name": p["name"], "reason": why})
            continue
        ext = sorted((float(v) for v in m.extents), reverse=True)
        if sel == "candidate" and (any(a > b for a, b in zip(ext, env)) or len(m.faces) > rs.cnc.classification.max_analysis_triangles_count):
            notm.append({"part_no": p["part_no"], "name": p["name"], "reason": f"{why}; larger than every CNC machine envelope or mesh above the "
                         f"analysis limit ({rs.cnc.classification.rule_id})"})
            continue
        ch = p["choice"]
        ignored = ""
        try:
            try:
                r, _ = part_report(m, part_no=p["part_no"], name=p["name"], rs=rs, material_id=p["material_id"], qty=int(p["qty"]),
                                   stock_choice=ch.get("stock"), machine_choice=ch.get("machine"), finishes=ch.get("finishes") or [], tag=p["tag"])
            except CncError as e:
                if e.code != "MACHINE_NOT_SUITABLE" or not ch.get("machine") or ch.get("machine_asked"):
                    raise                         # asked for in this request: say no (422) instead of silently ignoring it
                # a stored machine choice that cannot make this geometry must not take the whole report down: the part is analysed
                # with the automatic machine and the ignored choice is said
                ignored = f"; machine choice '{ch.get('machine')}' NOT applied ({e.message} {e.hint})"
                r, _ = part_report(m, part_no=p["part_no"], name=p["name"], rs=rs, material_id=p["material_id"], qty=int(p["qty"]),
                                   stock_choice=ch.get("stock"), machine_choice=None, finishes=ch.get("finishes") or [], tag=p["tag"])
        except CncError as e:
            if e.code in ("UNKNOWN_MACHINE", "UNKNOWN_STOCK", "UNKNOWN_FINISH", "MACHINE_NOT_SUITABLE"):
                raise
            notm.append({"part_no": p["part_no"], "name": p["name"], "reason": f"{e.code}: {e.message}"})
            continue
        if sel == "candidate" and (r["class"] == "needs_5axis" or (why.startswith("composite") and r["class"] != "plate")):
            notm.append({"part_no": p["part_no"], "name": p["name"], "reason": f"{why}; geometry class {r['class']} ({r['class_reason']})"})
            continue
        r["selection_reason"] = why + ignored
        if ignored:
            r.setdefault("notes", []).append(ignored.lstrip("; "))
        rows.append(r)
        pins.append(PartIn(p["part_no"], p["name"], int(p["qty"]), p["material_id"], None, None, (r["geometry"]["volume_mm3"] or 0) / 1000.0,
                           r["geometry"]["bbox_mm"]))
    res = json.loads(json.dumps({"rows": rows, "not_machined": notm, "mirror_pairs": mirror_pairs(pins)}, default=str))
    if f is not None:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(res, sort_keys=True), encoding="utf-8")
    if len(_MEM) > 16:
        _MEM.pop(next(iter(_MEM)))
    _MEM[key] = res
    return copy.deepcopy(res)


def build_report(rs, base: dict, vpm: float) -> dict:
    from dronecad.cnc.report import cnc_report, recost
    scen = list(rs.dfm.plant.default_volumes_per_month_count) if rs.dfm else [1000, 3000, 5000]
    rows = [recost(r, rs, vpm, scen) for r in base["rows"]]
    return cnc_report(rows, rs, volume_per_month=vpm, not_machined=base["not_machined"], mirror_pairs=base["mirror_pairs"], scenarios=scen)


def attach_cnc_estimates(parts: list, rs, kind: str, obj, glb: Path, cache_dir: Path, vpm: float, choices: Optional[dict] = None, session=None) -> list[str]:
    """Production plan hook: CNC estimates (stock, removal, setups, finish) on the machined parts' PartIn.cnc so the cnc_* processes
    compete with their own model. Returns notes (never raises: a failed CNC analysis leaves the generic DFM model in place)."""
    from dronecad.cnc import CncError
    from dronecad.cnc.report import dfm_estimate
    if getattr(rs, "cnc", None) is None or rs.dfm is None or not glb.exists():
        return []
    try:
        base = analyse_rows(rs, glb, part_rows(kind, obj, choices or {}, None, session), cache_dir)
    except (CncError, HTTPException) as e:
        return [f"CNC estimates not used: {getattr(e, 'code', '')} {getattr(e, 'message', getattr(e, 'detail', e))}".strip()]
    by = {r["part_no"]: r for r in base["rows"]}
    dfm_ids = {p.id for p in rs.dfm.processes}
    n = 0
    for p in parts:
        r = by.get(p.part_no)
        if r is None or r["machine"]["dfm_process"] not in dfm_ids:
            continue
        est = dfm_estimate(r, rs, vpm)
        if est:
            p.cnc = {r["machine"]["dfm_process"]: est}
            p.purchased = False                     # made in-house (small machined parts are not catalogue hardware)
            n += 1
    return [f"{n} machined part(s) costed with the CNC module (stock, removal volume, setups, finish; cnc.yaml) for process(es) "
            f"{', '.join(sorted({r['machine']['dfm_process'] for r in base['rows']}))}."] if n else []


def part_rows(kind: str, obj, ch: dict, q: Optional[dict], session=None) -> list[dict]:
    from .db import Upload
    if kind == "upload":
        src = [(p.part_no, p.name, getattr(p, "process_family", None), p.material_id, 1, False, p.part_class) for p in obj.parts]
    else:
        from .balance_service import mirrored_fn
        up = obj.upload if hasattr(obj, "upload") else None
        if up is None and session is not None:
            up = session.get(Upload, obj.upload_id)
        mir = mirrored_fn(obj.summary, up.parts[0].part_no if up and up.parts else None)
        from .assembly_make import as_drawn_tag                 # assembly Make: bodies carried as drawn keep their confirmed process family as the tag
        src = [(p.part_no, p.name, as_drawn_tag(p), p.material_id or None, int(p.qty or 1) * (2 if mir(p.part_no) else 1), bool(p.standard), p.kind) for p in obj.parts]
    excl = {}
    if kind == "upload":
        from .production_service import upload_exclusions
        excl = upload_exclusions(obj)                     # open surfaces / unaccepted invalid bodies: no volume to machine or cost
    out = []
    for no, name, tag, mat, qty, std, k in src:
        c = dict(ch.get(no, {}))
        asked = False
        if q and (q.get("part") in (None, no)):
            for f in ("process", "machine", "stock"):
                if q.get(f):
                    c[f] = q[f]
                    asked = asked or f == "machine"
        out.append({"part_no": no, "name": name, "tag": tag, "material_id": mat, "qty": qty, "standard": std, "kind": k,
                    **({"excluded": excl[no].replace("not costed", "not machined", 1)} if no in excl else {}),
                    "choice": {"process": c.get("process"), "machine": c.get("machine"), "stock": c.get("stock"), "finishes": list(c.get("finishes") or []),
                               "machine_asked": asked}})
    return out


# ------------------------------------------------------------------ routes
def install(app, st, sm, rules, get_upload, get_design, design_dir):
    from dronecad.cnc import CncError
    from dronecad.cnc.report import machining_brief, plan_csv, report_markdown, sheet_dxf, sheet_svg_of, write_files
    from .db import ProductionAssumption
    from .pipeline import ensure_upload_files, upload_dir
    Base.metadata.create_all(sm.kw["bind"], tables=[CncChoice.__table__])

    def db():
        with sm() as s:
            yield s

    def target(s, kind, tid):
        obj = get_upload(s, tid) if kind == "upload" else get_design(s, tid)
        if obj.status != "READY":
            raise HTTPException(409, f"CNC_NOT_READY: {kind} {tid} is {obj.status}; the CNC analysis needs its parts and model. "
                                     "Confirm the upload / wait for the design to be READY.")
        rs = rules.active
        if rs.cnc is None:
            raise HTTPException(409, f"CNC_RULES_MISSING: rule set {rs.ruleset_id} has no cnc.yaml. Hint: add config/rules/cnc.yaml (shipped "
                                     "with DroneCAD) through the rule approval flow.")
        if kind == "upload":
            ensure_upload_files(st.state_dir, obj.id)
            glb = upload_dir(st.state_dir, obj.id) / "model.glb"
        else:
            glb = design_dir(obj.id) / "model.glb"
        if not glb.exists():
            raise HTTPException(409, f"CNC_NO_MODEL: {kind} {tid} has no stored model GLB. Hint: re-publish the upload / regenerate the design.")
        return obj, rs, glb

    def volume(s, kind, obj, rs, v) -> float:
        if v is not None:
            if not (0 < v <= 10_000_000):
                raise HTTPException(422, "BAD_VOLUME: volume_per_month must be > 0 and <= 10,000,000 aircraft per month.")
            return float(v)
        a = (s.query(ProductionAssumption).filter(ProductionAssumption.target_kind == kind, ProductionAssumption.target_id == obj.id)
             .order_by(ProductionAssumption.id.desc()).first())
        if a is not None and a.data.get("volume_per_month"):
            return float(a.data["volume_per_month"])
        return float(rs.dfm.plant.default_volumes_per_month_count[0]) if rs.dfm else 1000.0

    @progress.tracked("cnc", kind_arg="kind", id_arg="tid")
    def run(s, kind, tid, q: dict):
        obj, rs, glb = target(s, kind, tid)
        ch = latest_choices(s, kind, obj.id)
        rows = part_rows(kind, obj, ch, q, s)
        if q.get("part") and q["part"] not in {r["part_no"] for r in rows}:
            raise HTTPException(404, f"PART_NOT_FOUND: part '{q['part']}' is not in {kind} {obj.id}.")
        vpm = volume(s, kind, obj, rs, q.get("volume_per_month"))
        try:
            base = analyse_rows(rs, glb, rows, st.state_dir / "cnc_cache")
            rep = build_report(rs, base, vpm)
        except CncError as e:
            code = 409 if e.code.endswith("_MISSING") else 422
            raise HTTPException(code, f"{e.code}: {e.message} Hint: {e.hint}".strip())
        title = f"{kind} {obj.id}" + (f" ({obj.filename})" if kind == "upload" else f" (v{obj.number})")
        rep = {**rep, "target": {"kind": kind, "id": obj.id, "title": title}, "choices": ch, "selected_part": q.get("part")}
        if kind == "design" and obj.ruleset_id and obj.ruleset_id != rs.ruleset_id:
            rep.setdefault("notes", []).append(f"The design was generated with rule set {obj.ruleset_id}; the CNC analysis uses the active rule set {rs.ruleset_id}.")
        return obj, rs, glb, rep, ch

    def get_ep(kind, tid, q, fmt, s):
        s.expire_all()
        obj, rs, glb, rep, ch = run(s, kind, tid, q)
        if fmt == "json":
            return rep
        title = rep["target"]["title"]
        if fmt == "md":
            if q.get("part"):
                r = next((r for r in rep["parts"] if r["part_no"] == q["part"]), None)
                if r is None:
                    raise HTTPException(409, f"NOT_MACHINED: part '{q['part']}' is not analysed as a machined part (see not_machined).")
                return Response(machining_brief(r, title, ch.get(q["part"])), media_type="text/markdown",
                                headers={"Content-Disposition": f'attachment; filename="machining_brief-{q["part"]}.md"'})
            return Response(report_markdown(rep, title, ch), media_type="text/markdown",
                            headers={"Content-Disposition": f'attachment; filename="cnc_plan-{kind}-{obj.id}.md"'})
        return Response(plan_csv(rep), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="cnc_plan-{kind}-{obj.id}.csv"'})

    def nesting_ep(kind, tid, v, s):
        s.expire_all()
        _, _, _, rep, _ = run(s, kind, tid, {"volume_per_month": v})
        out = []
        for n in rep["nesting"]:
            g = {k: v_ for k, v_ in n.items() if k != "profiles"}
            for which in ("production_layout", "kit_layout"):
                g[which] = {**n[which], "sheets": [{**sh, "svg": sheet_svg_of(n, sh),
                                                    "dxf_url": f"/api/{kind}s/{tid}/cnc/nesting/{n['group']}/{sh['index']}.dxf?layout={which.split('_')[0]}"}
                                                   for sh in n[which]["sheets"]]}
            out.append(g)
        return {"disclaimer": rep["disclaimer"], "volume": rep["volume"], "groups": out, "ruleset_id": rep["ruleset_id"],
                "placeholder_rules": rep["placeholder_rules"]}

    def dxf_ep(kind, tid, group, sheet, layout, s):
        s.expire_all()
        _, _, _, rep, _ = run(s, kind, tid, {})
        n = next((n for n in rep["nesting"] if n["group"] == group), None)
        if n is None:
            raise HTTPException(404, f"NEST_GROUP_NOT_FOUND: '{group}' is not a nesting group of {kind} {tid}.")
        sh = next((x for x in n[f"{layout}_layout"]["sheets"] if x["index"] == sheet), None)
        if sh is None:
            raise HTTPException(404, f"SHEET_NOT_FOUND: sheet {sheet} is not in the {layout} layout of {group}.")
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s.dxf"
            sheet_dxf(p, n, sh, rep)
            data = p.read_bytes()
        return Response(data, media_type="application/dxf", headers={"Content-Disposition": f'attachment; filename="{group}-{layout}-sheet{sheet:02d}.dxf"'})

    def out_dir(kind, obj) -> Path:
        return (upload_dir(st.state_dir, obj.id) / "cnc") if kind == "upload" else (design_dir(obj.id) / "package" / "cnc")

    def export_files(kind, obj, rep, ch) -> tuple[Path, dict]:
        out = out_dir(kind, obj)
        if out.exists():
            import shutil
            shutil.rmtree(out)
        return out, write_files(out, rep, rep["target"]["title"], ch)

    def export_ep(kind, tid, s):
        s.expire_all()
        obj, _, _, rep, ch = run(s, kind, tid, {})
        out, files = export_files(kind, obj, rep, ch)
        if kind == "design":
            update_manifest(out.parent, files)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(out.rglob("*")):
                if p.is_file():
                    zi = zipfile.ZipInfo(f"cnc/{p.relative_to(out).as_posix()}", date_time=(2020, 1, 1, 0, 0, 0))
                    z.writestr(zi, p.read_bytes(), zipfile.ZIP_DEFLATED)
        return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="cnc-{kind}-{obj.id}-DRAFT.zip"'})

    def save_ep(kind, tid, body: CncChoiceIn, s):
        obj = get_upload(s, tid) if kind == "upload" else get_design(s, tid)
        rs = rules.active
        if rs.cnc is None:
            raise HTTPException(409, f"CNC_RULES_MISSING: rule set {rs.ruleset_id} has no cnc.yaml.")
        if body.part_no not in {p.part_no for p in obj.parts}:
            raise HTTPException(404, f"PART_NOT_FOUND: part '{body.part_no}' is not in {kind} {tid}.")
        if body.machine and rs.cnc.machine(body.machine) is None:
            raise HTTPException(422, f"UNKNOWN_MACHINE: '{body.machine}' is not in cnc.yaml. Use one of: {', '.join(m.id for m in rs.cnc.machines)}.")
        if body.stock and rs.cnc.stock(body.stock) is None:
            raise HTTPException(422, f"UNKNOWN_STOCK: '{body.stock}' is not in cnc.yaml. Use one of: {', '.join(m.id for m in rs.cnc.stock_materials)}.")
        bad = [f for f in body.finishes if rs.cnc.finish(f) is None]
        if bad:
            raise HTTPException(422, f"UNKNOWN_FINISH: {bad} not in cnc.yaml. Use: {', '.join(f.id for f in rs.cnc.finishes)}.")
        data = body.model_dump(exclude={"accepted_by", "part_no"})
        s.add(CncChoice(target_kind=kind, target_id=tid, part_no=body.part_no, data=data, created_by=body.accepted_by.strip()))
        s.commit()
        hist = [{"by": r.created_by, "at": r.created_at.isoformat(), **r.data} for r in
                s.query(CncChoice).filter(CncChoice.target_kind == kind, CncChoice.target_id == tid, CncChoice.part_no == body.part_no)
                .order_by(CncChoice.id.desc()).limit(20)]
        return {"part_no": body.part_no, "current": hist[0], "history": hist}

    @app.get("/api/uploads/{uid}/cnc")
    def upload_cnc(uid: int, volume_per_month: Optional[float] = None, part: Optional[str] = None, machine: Optional[str] = None,
                   stock: Optional[str] = None, process: Optional[Literal["machined", "none"]] = None, format: Fmt = "json", s=Depends(db)):
        """CNC machining analysis per machined part (class, DFM findings with locations, stock, setups, cycle time, cost range) plus
        nesting, machine hours by scenario and the plan totals. Query machine / stock / process override the stored choice for
        `part` (all parts when no part is given). format=md with part = that part's machining brief. Rule checks and ESTIMATES only."""
        return get_ep("upload", uid, {"volume_per_month": volume_per_month, "part": part, "machine": machine, "stock": stock, "process": process}, format, s)

    @app.get("/api/designs/{did}/cnc")
    def design_cnc(did: int, volume_per_month: Optional[float] = None, part: Optional[str] = None, machine: Optional[str] = None,
                   stock: Optional[str] = None, process: Optional[Literal["machined", "none"]] = None, format: Fmt = "json", s=Depends(db)):
        return get_ep("design", did, {"volume_per_month": volume_per_month, "part": part, "machine": machine, "stock": stock, "process": process}, format, s)

    @app.get("/api/uploads/{uid}/cnc/nesting")
    def upload_cnc_nesting(uid: int, volume_per_month: Optional[float] = None, s=Depends(db)):
        """Nested sheet layouts of the plate parts (one aircraft kit and the repeated production sheet) with SVG previews, utilisation and
        sheets per N aircraft; each sheet links its DXF."""
        return nesting_ep("upload", uid, volume_per_month, s)

    @app.get("/api/designs/{did}/cnc/nesting")
    def design_cnc_nesting(did: int, volume_per_month: Optional[float] = None, s=Depends(db)):
        return nesting_ep("design", did, volume_per_month, s)

    @app.get("/api/uploads/{uid}/cnc/nesting/{group}/{sheet}.dxf")
    def upload_cnc_dxf(uid: int, group: str, sheet: int, layout: Layout = "production", s=Depends(db)):
        """One nested sheet as DXF (layers CUT, HOLES, ENGRAVE, TABS, SHEET; nominal geometry - the CAM system applies compensation)."""
        return dxf_ep("upload", uid, group, sheet, layout, s)

    @app.get("/api/designs/{did}/cnc/nesting/{group}/{sheet}.dxf")
    def design_cnc_dxf(did: int, group: str, sheet: int, layout: Layout = "production", s=Depends(db)):
        return dxf_ep("design", did, group, sheet, layout, s)

    @app.get("/api/uploads/{uid}/cnc/export")
    def upload_cnc_export(uid: int, s=Depends(db)):
        """ZIP of the cnc/ folder: per part machining_brief.md, cnc_part.json and the stock blank STEP (derived); nested sheet DXF / SVG;
        cnc_plan.csv / .md / .json and cnc_manifest.json (sha256 of every file)."""
        return export_ep("upload", uid, s)

    @app.get("/api/designs/{did}/cnc/export")
    def design_cnc_export(did: int, s=Depends(db)):
        return export_ep("design", did, s)

    @app.post("/api/uploads/{uid}/cnc/choices", status_code=201)
    def upload_cnc_choices(uid: int, body: CncChoiceIn, s=Depends(db)):
        """Store the accepted process (machined / none), machine, stock material and finishes of one part with who and when (append-only)."""
        return save_ep("upload", uid, body, s)

    @app.post("/api/designs/{did}/cnc/choices", status_code=201)
    def design_cnc_choices(did: int, body: CncChoiceIn, s=Depends(db)):
        return save_ep("design", did, body, s)

    def package_hook(s, d, pkg: Path) -> None:
        """Design export: package/cnc/ with the stored choices (errors are written into the package, never hidden)."""
        try:
            obj, rs, glb, rep, ch = run(s, "design", d.id, {})
            out, files = export_files("design", obj, rep, ch)
            update_manifest(pkg, files)
        except Exception as e:  # noqa: BLE001 - the package is still built; the reason is written into it
            msg = e.detail if isinstance(e, HTTPException) else (f"{e.code}: {e.message} {e.hint}" if isinstance(e, CncError)
                                                                 else f"CNC_EXPORT_FAILED: {type(e).__name__}: {e}")
            (pkg / "cnc").mkdir(exist_ok=True)
            (pkg / "cnc" / "cnc_plan.md").write_text(f"# CNC machining plan\n\n**NOT COMPUTED** - {msg}\n", encoding="utf-8")
            update_manifest(pkg, {"cnc_plan.md": hashlib.sha256((pkg / "cnc" / "cnc_plan.md").read_bytes()).hexdigest()})
    app.state.cnc_package = package_hook

    def production_hook(parts, rs, kind, obj, glb, vpm, s) -> list[str]:
        return attach_cnc_estimates(parts, rs, kind, obj, glb, st.state_dir / "cnc_cache", vpm, latest_choices(s, kind, obj.id), s)
    app.state.cnc_production = production_hook

    def rows_hook(s, kind, obj) -> dict:
        """Machined part rows by part_no for the quality plan; {} when the CNC analysis cannot run (never raises)."""
        try:
            _, _, _, rep, _ = run(s, kind, obj.id, {})
            return {r["part_no"]: r for r in rep["parts"]}
        except Exception:  # noqa: BLE001 - the quality plan is still made without machined characteristics
            return {}
    app.state.cnc_rows = rows_hook


def update_manifest(pkg: Path, files: dict) -> None:
    mf = pkg / "manifest.json"
    if not mf.exists():
        return
    man = json.loads(mf.read_text(encoding="utf-8"))
    fl = man.setdefault("files", {})
    for k in [k for k in fl if k.startswith("cnc/")]:
        fl.pop(k)
    for k, v in files.items():
        fl[f"cnc/{k}"] = v
    mf.write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")
