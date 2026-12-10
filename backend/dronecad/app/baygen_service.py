"""Printable bay / canopy / fit-check sets (docs/BAY_GENERATOR.md, rules BGN-* / FIT-* in bay_generator.yaml and fitcheck.yaml, CNP-* in canopy.yaml).

    GET  /api/baygen/options                      selectable bay options, every canopy latch / opening / sealing option, fit-check gauges
    POST /api/designs/{id}/bay-sets               check the bay at the wanted position, then GENERATE a new printable part set (the design is never changed)
    GET  /api/designs/{id}/bay-sets   GET /api/bay-sets   sets with their fit-check gate state
    GET  /api/bay-sets/{sid}   .../download (zip)   .../bom.csv
    GET  /api/bay-sets/{sid}/cg                   CG before / after adding the printed parts (preview only)
    POST /api/bay-sets/{sid}/point-masses         ADD the set's masses to the design (explicit action; refused for approved / released designs)
    GET  /api/bay-sets/{sid}/fitcheck             checklist state + gate;  GET .../fitcheck/gate  (the gate only; the EPP step is NOT built)
    POST /api/bay-sets/{sid}/fitcheck/print       record who printed the fit-check parts (printer, material, part hashes)
    POST /api/bay-sets/{sid}/fitcheck/events      PASS / FAIL of one item with the measured value, note, optional attachment
    POST /api/bay-sets/{sid}/fitcheck/waivers     an approver waives one item with a reason
    POST /api/bay-sets/{sid}/fitcheck/attachments raw file body (?filename=), photo / pdf / csv, sha256 recorded;  GET .../attachments/{aid}

The fit-check events and attachments are APPEND-ONLY (database triggers refuse UPDATE and DELETE, like the audit trail).
Installed with one line in app/main.py:  install_baygen(app, st, sm, rules)
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, select, text
from sqlalchemy.orm import Mapped, mapped_column

from dronecad.baygen import BayError, canopy as canopy_mod, geo, record as rec_mod
from dronecad.baygen import generate as gen_mod
from dronecad.baygen.package import write_set
from dronecad.bay.check import input_hash as bay_input_hash, parse_request as bay_parse_request, run_check
from dronecad.mass.balance import BalanceError, PointMass, parse_point_masses
from dronecad.rules.cr_common import CrRuleError, require_bay_generator, require_fitcheck, require_payload_bays

from . import audit
from .access import current
from .db import Base, Design, now


class BaySet(Base):
    """One generated printable set (bay shell / tray, optional canopy, fit-check parts). The package is on disk under <state>/baygen/<id>."""
    __tablename__ = "bay_sets"
    id: Mapped[int] = mapped_column(primary_key=True)
    design_id: Mapped[int] = mapped_column(ForeignKey("designs.id"), index=True)
    project_id: Mapped[int] = mapped_column(Integer, index=True)
    label: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    input_hash: Mapped[str] = mapped_column(String(64), index=True)
    ruleset_id: Mapped[str] = mapped_column(String(40), default="")
    request: Mapped[dict] = mapped_column(JSON, default=dict)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class BayFitEvent(Base):
    """Append-only fit-check record: kind print | result | waiver. The latest event of an item decides its state; nothing is edited or deleted."""
    __tablename__ = "bay_fit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    set_id: Mapped[int] = mapped_column(ForeignKey("bay_sets.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    actor: Mapped[str] = mapped_column(String(100), default="")
    actor_role: Mapped[str] = mapped_column(String(40), default="")
    kind: Mapped[str] = mapped_column(String(20))
    item: Mapped[str | None] = mapped_column(String(60), nullable=True)
    status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    measured_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(20), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    attachment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class BayFitAttachment(Base):
    """Append-only attachment (photo / pdf / csv) of a fit-check record; the file lives under <state>/baygen/<set>/attachments."""
    __tablename__ = "bay_fit_attachments"
    id: Mapped[int] = mapped_column(primary_key=True)
    set_id: Mapped[int] = mapped_column(ForeignKey("bay_sets.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    actor: Mapped[str] = mapped_column(String(100), default="")
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(80))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))              # the file is <state>/baygen/<set>/attachments/<id>_<filename>


def _err(status: int, code: str, message: str, hint: str = "") -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, "hint": hint})


def _http(e) -> HTTPException:
    return _err(getattr(e, "status", 422), e.code, e.message, e.hint)


def install_append_only(engine) -> None:
    """Refuse UPDATE / DELETE on the fit-check tables at the database level (same mechanism as the audit trail). Idempotent."""
    for t in ("bay_fit_events", "bay_fit_attachments"):
        with engine.begin() as c:
            if engine.dialect.name == "sqlite":
                for op in ("UPDATE", "DELETE"):
                    c.execute(text(f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} "
                                   f"BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY: {t} rows cannot be changed or deleted'); END;"))
            elif engine.dialect.name == "postgresql":
                c.execute(text("CREATE OR REPLACE FUNCTION dronecad_append_only() RETURNS trigger AS $$ BEGIN "
                               "RAISE EXCEPTION 'APPEND_ONLY: % rows cannot be changed or deleted', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql"))
                c.execute(text(f"DROP TRIGGER IF EXISTS {t}_append_only ON {t}"))
                c.execute(text(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION dronecad_append_only()"))


def _safe_name(n: str) -> str:
    n = re.sub(r"[^A-Za-z0-9._-]+", "_", (n or "").strip().split("/")[-1].split("\\")[-1])[:80].strip("._")
    return n or "file"


def _iso(dt) -> str:
    return dt.replace(tzinfo=dt.tzinfo or timezone.utc).isoformat() if dt else ""


def install_baygen(app, st, sm, rules) -> None:
    eng = sm.kw.get("bind")
    if eng is not None:
        Base.metadata.create_all(eng, tables=[BaySet.__table__, BayFitEvent.__table__, BayFitAttachment.__table__])
        install_append_only(eng)
    root = Path(st.state_dir) / "baygen"

    def db():
        with sm() as s:
            yield s

    def get_set(s, sid: int) -> BaySet:
        b = s.get(BaySet, sid)
        if b is None:
            raise _err(404, "BAYSET_NOT_FOUND", f"bay set {sid} not found", "Use an id from the design's bay-set list.")
        return b

    def fit_rules():
        try:
            fc = require_fitcheck(rules.active)
        except CrRuleError as e:
            raise _http(e)
        return fc.record, fc.link

    def events_of(s, sid: int) -> list[dict]:
        rows = s.execute(select(BayFitEvent).where(BayFitEvent.set_id == sid).order_by(BayFitEvent.id)).scalars().all()
        return [{"id": e.id, "at": _iso(e.at), "actor": e.actor, "actor_role": e.actor_role, "kind": e.kind, "item": e.item, "status": e.status, "measured_value": e.measured_value,
                 "unit": e.unit, "note": e.note, "attachment_id": e.attachment_id, "detail": e.detail or {}} for e in rows]

    def attachments_of(s, sid: int) -> list[dict]:
        rows = s.execute(select(BayFitAttachment).where(BayFitAttachment.set_id == sid).order_by(BayFitAttachment.id)).scalars().all()
        return [{"id": a.id, "at": _iso(a.at), "actor": a.actor, "filename": a.filename, "content_type": a.content_type, "size_bytes": a.size_bytes, "sha256": a.sha256} for a in rows]

    def gate_of(s, b: BaySet) -> dict:
        rr, ll = fit_rules()
        return rec_mod.state(rr, ll, (b.data or {}).get("fit_items") or [], events_of(s, b.id))

    def brief(s, b: BaySet, full: bool = False) -> dict:
        d = b.data or {}
        sm_ = d.get("summary") or {}
        g = None
        try:
            g = gate_of(s, b)
        except HTTPException:
            g = None
        out = {"id": b.id, "design_id": b.design_id, "project_id": b.project_id, "label": b.label, "created_by": b.created_by, "created_at": _iso(b.created_at), "input_hash": b.input_hash,
               "ruleset_id": b.ruleset_id, "printer_id": sm_.get("printer_id"), "material_id": sm_.get("material_id"), "item": sm_.get("item"), "swappable": sm_.get("swappable"),
               "counts": sm_.get("counts"), "printed_mass_g": sm_.get("printed_mass_g"), "has_canopy": bool((sm_.get("info") or {}).get("canopy")), "has_fitcheck": bool(d.get("fit_items")),
               "part_numbers": [p["part_no"] for p in sm_.get("parts", [])],
               "gate": None if g is None else {"gate": g["gate"], "record_status": g["record_status"], "epp_step_allowed": g["epp_step_allowed"], "epp_step_built": False, "reasons": g["reasons"]},
               "state": "DRAFT / UNRELEASED"}
        if full:
            out.update({"request": b.request, "summary": sm_, "findings": d.get("findings", []), "flags": d.get("flags", []), "bom": d.get("bom", []), "plates": d.get("plates", []),
                        "fit_plates": d.get("fit_plates", []), "fit_items": d.get("fit_items", []), "cg": d.get("cg"), "check": d.get("check"), "notes": d.get("notes", []),
                        "files": d.get("files", []), "disclaimer": sm_.get("disclaimer"), "gate_detail": g})
        return out

    def who(request: Request, body: dict | None) -> tuple[str, str]:
        p = current(request)
        if p is not None and not p.anonymous:
            return p.username, p.role
        name = ((body or {}).get("created_by") or request.query_params.get("by") or "").strip()
        if name:
            return name[:100], (p.role if p is not None else "")
        raise _err(422, "ACTOR_MISSING", "Say who records this.", "Pass created_by (the signed-in user is used automatically when authentication is on).")

    # ------------------------------------------------------------ options
    @app.get("/api/baygen/options")
    def options():
        rs = rules.active
        try:
            bf = require_bay_generator(rs)
        except CrRuleError as e:
            raise _http(e)
        out: dict[str, Any] = {"bay": {"mount": ["flange", "none"], "ribs": True, "cable_channel": True, "retention_types": ["strap", "clip", "screws"], "rule_ids": [bf.shell.rule_id, bf.tray.rule_id, bf.latch.rule_id]},
                               "printers": [{"id": p.id, "supported_materials": list(p.supported_materials), "build_volume_mm": list(p.build_volume_mm)} for p in rs.printers.printers],
                               "placeholder_files": list(rs.placeholder_files), "payload_interfaces": [], "canopy": None, "fitcheck": None}
        try:
            out["canopy"] = canopy_mod.options_catalogue(rs)
        except Exception:
            out["canopy"] = None
        if rs.fitcheck is not None:
            fc = rs.fitcheck
            out["fitcheck"] = {"default_gauges": list(fc.gauges.default_gauges), "mandatory_items": list(fc.record.mandatory_items), "optional_items": list(fc.record.optional_items),
                               "waiver_roles": list(fc.record.waiver_roles), "statuses": list(fc.record.statuses), "rule_ids": [fc.record.rule_id, fc.link.rule_id], "attachment_types": sorted(rec_mod.ATTACH_TYPES),
                               "attachment_max_bytes": rec_mod.ATTACH_MAX_BYTES}
        try:
            pb = require_payload_bays(rs)
            out["payload_interfaces"] = [{"id": i.id, "kind": i.kind, "generated": i.kind == "bolt_plate"} for i in getattr(getattr(pb, "swap", None), "interfaces", []) or []]
        except Exception:
            pass
        out["disclaimer"] = gen_mod.DISCLAIMER
        return out

    # ------------------------------------------------------------ generate
    def make_cg_fn(ctx):
        def cg_fn(mass_items: list[dict]):
            try:
                from dronecad.bay.check import _cg_summary
                pms = [PointMass(m["name"], m["mass_g"] * 1e-3, tuple(c * 1e-3 for c in m["centroid_mm"])) for m in mass_items]
                before = ctx.balance(list(ctx.point_masses))
                after = ctx.balance(list(ctx.point_masses) + pms)
            except (BalanceError, ValueError) as e:
                return {"before": None, "after": None, "shift_pct_mac": None, "note": f"CG not computed: {getattr(e, 'message', e)}"}
            sh = None
            if before["cg_pct_mac"] is not None and after["cg_pct_mac"] is not None:
                sh = round(after["cg_pct_mac"] - before["cg_pct_mac"], 2)
            return {"before": _cg_summary(before), "after": _cg_summary(after), "shift_x_mm": round(after["cg_mm"][0] - before["cg_mm"][0], 2), "shift_pct_mac": sh,
                    "note": "Printed parts are added as point masses at their centroids on top of the design's own point masses. Hardware with unknown mass is NOT included."}
        return cg_fn

    @app.post("/api/designs/{did}/bay-sets")
    def generate(did: int, request: Request, body: dict = Body(...), s=Depends(db)):
        d = s.get(Design, did)
        if d is None:
            raise _err(404, "DESIGN_NOT_FOUND", f"design {did} not found", "Use an id from the project page.")
        rs = rules.active
        who_ = current(request)
        actor = (who_.username if who_ is not None else "") or "anonymous"
        label = str((body or {}).get("label") or "")[:200] if isinstance(body, dict) else ""
        raw = {k: v for k, v in (body or {}).items() if k != "label"}
        try:
            req = gen_mod.parse_request(raw, rs)
            check_body = gen_mod.check_request_for(req)
            bay_req = bay_parse_request(check_body, require_payload_bays(rs))
            s.expire_all()
            ctx = request.app.state.bay_design_context(s, d, bay_req)
            ih = hashlib.sha256(json.dumps({"bay_input": bay_input_hash(bay_req, ctx), "req": {k: v for k, v in req.items() if k != "check"}, "ruleset": rs.ruleset_id,
                                            "gen": 1}, sort_keys=True, default=str).encode()).hexdigest()
            hit = s.execute(select(BaySet).where(BaySet.design_id == did, BaySet.input_hash == ih)).scalars().first()
            if hit is not None and (root / str(hit.id) / "manifest.json").exists():
                return {**brief(s, hit, True), "reused": True}
            res = run_check(ctx, check_body)
            b = BaySet(design_id=did, project_id=d.project_id, label=label, created_by=actor, input_hash=ih, ruleset_id=rs.ruleset_id, request={k: v for k, v in raw.items()}, data={})
            s.add(b)
            s.flush()
            set_no = f"{b.id:03d}"
            sr = gen_mod.generate_set(res, ctx.host, rs, req, set_no, make_cg_fn(ctx))
            out_dir = root / str(b.id)
            meta = {"label": label or f"Bay set {set_no} for design {did}", "printer_id": sr.summary["printer_id"], "material_id": sr.summary["material_id"], "ruleset_id": rs.ruleset_id,
                    "placeholder_files": list(rs.placeholder_files), "input_hash": ih, "set_no": set_no, "design_id": did}
            man = write_set(out_dir, sr, meta)
            b.data = {"summary": sr.summary, "findings": [f.to_dict() for f in sr.findings], "flags": sr.extras["flags"], "bom": sr.bom, "plates": sr.plates, "fit_plates": sr.fit_plates,
                      "fit_items": sr.fit_items, "cg": sr.summary.get("cg"), "notes": sr.notes, "files": sorted(man["files"]), "part_hashes": man["part_hashes"],
                      "check": {k: res[k] for k in ("envelope", "fit", "tray", "canopy", "connectors", "overall") if k in res}}
            b.label = meta["label"]
            audit.append(s, actor=actor, actor_role=who_.role if who_ is not None else "", action="baygen.generate", entity_type="bay_set", entity_id=b.id,
                         detail={"design_id": did, "input_hash": ih, "ruleset_id": rs.ruleset_id, "parts": [p.part_no for p in sr.parts], "printer_id": meta["printer_id"],
                                 "material_id": meta["material_id"]}, commit=False)
            s.commit()
        except (BayError, CrRuleError) as e:
            s.rollback()
            raise _http(e)
        except BalanceError as e:
            s.rollback()
            raise _http(BayError(e.code, e.message, e.hint, 409))
        except HTTPException:
            s.rollback()
            raise
        return {**brief(s, b, True), "reused": False}

    # ------------------------------------------------------------ read
    @app.get("/api/designs/{did}/bay-sets")
    def list_for_design(did: int, s=Depends(db)):
        if s.get(Design, did) is None:
            raise _err(404, "DESIGN_NOT_FOUND", f"design {did} not found", "Use an id from the project page.")
        rows = s.execute(select(BaySet).where(BaySet.design_id == did).order_by(BaySet.id.desc())).scalars().all()
        return {"design_id": did, "sets": [brief(s, b) for b in rows]}

    @app.get("/api/bay-sets")
    def list_all(project_id: int | None = None, s=Depends(db)):
        q = select(BaySet).order_by(BaySet.id.desc()).limit(200)
        if project_id is not None:
            q = q.where(BaySet.project_id == project_id)
        return {"sets": [brief(s, b) for b in s.execute(q).scalars().all()]}

    @app.get("/api/bay-sets/{sid}")
    def get_one(sid: int, s=Depends(db)):
        return brief(s, get_set(s, sid), True)

    @app.get("/api/bay-sets/{sid}/download")
    def download(sid: int, s=Depends(db)):
        get_set(s, sid)
        d = root / str(sid)
        if not (d / "manifest.json").exists():
            raise _err(404, "BAYSET_FILES_MISSING", f"The files of bay set {sid} are not on this server.", "Generate the set again.")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(d.rglob("*")):
                if p.is_file() and "attachments" not in p.relative_to(d).parts:
                    zi = zipfile.ZipInfo(p.relative_to(d).as_posix(), date_time=(2020, 1, 1, 0, 0, 0))
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    z.writestr(zi, p.read_bytes())
        return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="bay_set_{sid:03d}.zip"'})

    @app.get("/api/bay-sets/{sid}/bom.csv")
    def bom_csv(sid: int, s=Depends(db)):
        get_set(s, sid)
        f = root / str(sid) / "bom.csv"
        if not f.exists():
            raise _err(404, "BAYSET_FILES_MISSING", f"The BOM of bay set {sid} is not on this server.", "Generate the set again.")
        return FileResponse(f, media_type="text/csv", filename=f"bay_set_{sid:03d}_bom.csv")

    @app.get("/api/bay-sets/{sid}/cg")
    def cg_preview(sid: int, request: Request, s=Depends(db)):
        b = get_set(s, sid)
        return {"set_id": sid, "cg": (b.data or {}).get("cg"), "added_masses": [{"name": p["part_no"], "mass_g": p["mass_g"], "centroid_mm": p["centroid_mm"]} for p in (b.data or {}).get("summary", {}).get("parts", []) if p.get("in_aircraft")],
                "note": "Preview from generation time. Nothing is added to the design until you use 'Add to design masses'."}

    # ------------------------------------------------------------ explicit: add the printed masses to the design
    @app.post("/api/bay-sets/{sid}/point-masses")
    def add_point_masses(sid: int, request: Request, body: dict = Body(default={}), s=Depends(db)):
        b = get_set(s, sid)
        d = s.get(Design, b.design_id)
        if d is None:
            raise _err(404, "DESIGN_NOT_FOUND", f"design {b.design_id} not found", "The design of this set was removed.")
        if d.state in ("APPROVED", "RELEASED"):
            raise _err(409, "POINT_MASSES_LOCKED", f"Design {d.id} is {d.state}; its documents are approved.", "Create a new design version to change the balance.")
        if d.status != "READY":
            raise _err(409, "BALANCE_NOT_READY", f"Design {d.id} is {d.status}; point masses can be set once it is READY.", "Wait until the design is READY.")
        p = current(request)
        actor = (p.username if p is not None else "") or "anonymous"
        parts = [x for x in (b.data or {}).get("summary", {}).get("parts", []) if x.get("in_aircraft")]
        mine = {x["part_no"] for x in (b.data or {}).get("summary", {}).get("parts", [])}          # masses of this set from an earlier click are replaced, not duplicated
        keep = [m for m in ((d.options or {}).get("point_masses") or []) if m.get("name") not in mine]
        new = []
        for x in parts:
            bb = x["bbox_mm"]
            new.append({"name": x["part_no"], "mass_g": x["mass_g"], "x_mm": x["centroid_mm"][0], "y_mm": x["centroid_mm"][1], "z_mm": x["centroid_mm"][2],
                        "box_mm": [round(max(bb["max"][k] - bb["min"][k], 0.1), 2) for k in range(3)]})
        try:
            pms = parse_point_masses(keep + new)
        except BalanceError as e:
            raise _err(422, e.code, e.message, e.hint)
        when = datetime.now(timezone.utc).isoformat()
        log = list((d.options or {}).get("point_masses_log") or [])[-99:]
        log.append({"by": actor, "at": when, "count": len(pms), "total_g": round(sum(m.mass_kg for m in pms) * 1000, 3), "source": f"bay set {b.id}"})
        d.options = {**(d.options or {}), "point_masses": [m.to_dict() for m in pms], "point_masses_updated": {"by": actor, "at": when}, "point_masses_log": log}
        audit.append(s, actor=actor, actor_role=p.role if p is not None else "", action="baygen.point_masses", entity_type="bay_set", entity_id=b.id,
                     detail={"design_id": d.id, "added": [n["name"] for n in new], "replaced_previous": len(keep) != len((d.options or {}).get("point_masses") or [])}, commit=False)
        s.commit()
        return {"set_id": b.id, "design_id": d.id, "added": new, "point_masses_total": len(pms),
                "note": "The masses were added to the design's point masses (same as the Balance page). Geometry is unchanged. Open the Balance page to see the new CG."}

    # ------------------------------------------------------------ fit-check record
    def item_of(b: BaySet, item_id) -> dict:
        for it in (b.data or {}).get("fit_items") or []:
            if it["id"] == item_id:
                return it
        raise _err(422, "FITCHECK_ITEM_UNKNOWN", f"'{item_id}' is not an item of this set's checklist.",
                   f"Items: {', '.join(i['id'] for i in (b.data or {}).get('fit_items') or []) or 'none (generate the set with the fit-check on)'}.")

    def add_event(s, b: BaySet, actor: str, role: str, kind: str, v: dict, action: str, detail: dict | None = None) -> BayFitEvent:
        e = BayFitEvent(set_id=b.id, actor=actor, actor_role=role, kind=kind, item=v.get("item"), status=v.get("status"), measured_value=v.get("measured_value"), unit=v.get("unit") or "",
                        note=v.get("note") or "", attachment_id=v.get("attachment_id"), detail=detail or {})
        s.add(e)
        s.flush()
        audit.append(s, actor=actor, actor_role=role, action=action, entity_type="bay_set", entity_id=b.id,
                     detail={"event_id": e.id, "item": v.get("item"), "status": v.get("status"), "measured_value": v.get("measured_value"), "attachment_id": v.get("attachment_id")}, commit=False)
        return e

    @app.get("/api/bay-sets/{sid}/fitcheck")
    def fit_state(sid: int, s=Depends(db)):
        b = get_set(s, sid)
        g = gate_of(s, b)
        return {"set_id": sid, "design_id": b.design_id, "state": g, "events": events_of(s, sid), "attachments": attachments_of(s, sid), "part_hashes": (b.data or {}).get("part_hashes", {}),
                "gauges": ((b.data or {}).get("summary", {}).get("info", {}).get("fitcheck") or {}).get("gauges", []), "disclaimer": gen_mod.DISCLAIMER}

    @app.get("/api/bay-sets/{sid}/fitcheck/gate")
    def fit_gate(sid: int, s=Depends(db)):
        b = get_set(s, sid)
        g = gate_of(s, b)
        return {"set_id": sid, "design_id": b.design_id, "gate": g["gate"], "record_status": g["record_status"], "epp_step_allowed": g["epp_step_allowed"], "epp_step_built": False,
                "reasons": g["reasons"], "failed": g["failed"], "open_mandatory": g["open_mandatory"], "waived": g["waived"], "rule_ids": g["rule_ids"],
                "note": "The EPP bay / canopy step is not built yet; this is the state it will read (FIT-LNK-001)."}

    @app.post("/api/bay-sets/{sid}/fitcheck/print")
    def fit_print(sid: int, request: Request, body: dict = Body(...), s=Depends(db)):
        b = get_set(s, sid)
        rr, _ = fit_rules()
        sm_ = (b.data or {}).get("summary", {})
        try:
            v = rec_mod.validate_print(body, sm_.get("printer_id", ""), sm_.get("material_id", ""))
        except BayError as e:
            raise _http(e)
        actor, role = who(request, body)
        det = {"printed_by": v["printed_by"], "printer_id": v["printer_id"], "material_id": v["material_id"], "part_hashes": (b.data or {}).get("part_hashes", {}), "input_hash": b.input_hash}
        e = add_event(s, b, actor, role, "print", {"note": v["note"]}, "baygen.fitcheck.print", det)
        s.commit()
        return {"event_id": e.id, "state": gate_of(s, b)}

    @app.post("/api/bay-sets/{sid}/fitcheck/events")
    def fit_event(sid: int, request: Request, body: dict = Body(...), s=Depends(db)):
        b = get_set(s, sid)
        rr, _ = fit_rules()
        evs = events_of(s, sid)
        if rec_mod.header(evs) is None:
            raise _err(409, "FITCHECK_PRINT_NOT_RECORDED", "Record who printed the fit-check parts before recording results.", "POST .../fitcheck/print first.")
        item = item_of(b, body.get("item"))
        atts = {a["id"] for a in attachments_of(s, sid)}
        try:
            v = rec_mod.validate_result(body, item, rr, lambda a: a in atts)
        except BayError as e:
            raise _http(e)
        actor, role = who(request, body)
        e = add_event(s, b, actor, role, "result", v, "baygen.fitcheck.result")
        s.commit()
        return {"event_id": e.id, "state": gate_of(s, b)}

    @app.post("/api/bay-sets/{sid}/fitcheck/waivers")
    def fit_waiver(sid: int, request: Request, body: dict = Body(...), s=Depends(db)):
        b = get_set(s, sid)
        rr, _ = fit_rules()
        item = item_of(b, body.get("item"))
        actor, role = who(request, body)
        atts = {a["id"] for a in attachments_of(s, sid)}
        if body.get("attachment_id") is not None and body["attachment_id"] not in atts:
            raise _err(422, "FITCHECK_ATTACHMENT_UNKNOWN", f"Attachment {body['attachment_id']} does not exist for this set.", "Upload the file first.")
        p = current(request)
        eff = role
        if p is not None and p.anonymous and role not in rr.waiver_roles and rr.waiver_roles:
            eff = rr.waiver_roles[0]                  # authentication is OFF: the anonymous principal acts as admin and may waive; the event still records who / role as given
            role = "anonymous"
        try:
            v = rec_mod.validate_waiver(body, item, rr, eff)
        except BayError as e:
            raise _http(e)
        e = add_event(s, b, actor, role, "waiver", v, "baygen.fitcheck.waiver")
        s.commit()
        return {"event_id": e.id, "state": gate_of(s, b)}

    @app.post("/api/bay-sets/{sid}/fitcheck/attachments")
    async def fit_attach(sid: int, request: Request, filename: str = "file", s=Depends(db)):
        b = get_set(s, sid)
        data = await request.body()
        ct = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        if ct not in rec_mod.ATTACH_TYPES:
            raise _err(415, "FITCHECK_ATTACHMENT_TYPE", f"Content type '{ct or 'none'}' is not accepted.", f"Allowed: {', '.join(sorted(rec_mod.ATTACH_TYPES))}.")
        if not data:
            raise _err(422, "FITCHECK_ATTACHMENT_EMPTY", "The file is empty.", "Choose a non-empty file.")
        if len(data) > rec_mod.ATTACH_MAX_BYTES:
            raise _err(413, "FITCHECK_ATTACHMENT_TOO_LARGE", f"{len(data)} bytes; the limit is {rec_mod.ATTACH_MAX_BYTES} bytes.", "Reduce the photo size.")
        actor, _role = who(request, None)
        a = BayFitAttachment(set_id=sid, actor=actor, filename=_safe_name(filename), content_type=ct, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        s.add(a)
        s.flush()
        rel = f"attachments/{a.id}_{a.filename}"
        (root / str(sid) / "attachments").mkdir(parents=True, exist_ok=True)
        (root / str(sid) / rel).write_bytes(data)
        audit.append(s, actor=actor, actor_role="", action="baygen.fitcheck.attachment", entity_type="bay_set", entity_id=sid,
                     detail={"attachment_id": a.id, "filename": a.filename, "sha256": a.sha256, "size_bytes": a.size_bytes}, commit=False)
        s.commit()
        return {"id": a.id, "filename": a.filename, "sha256": a.sha256, "size_bytes": a.size_bytes}

    @app.get("/api/bay-sets/{sid}/fitcheck/attachments/{aid}")
    def fit_attachment(sid: int, aid: int, s=Depends(db)):
        a = s.get(BayFitAttachment, aid)
        if a is None or a.set_id != sid:
            raise _err(404, "FITCHECK_ATTACHMENT_NOT_FOUND", f"attachment {aid} not found for set {sid}", "Use an id from the fit-check record.")
        f = root / str(sid) / f"attachments/{a.id}_{a.filename}"
        if not f.exists():
            raise _err(404, "FITCHECK_ATTACHMENT_NOT_FOUND", "The file is not on this server.", "Upload it again.")
        return FileResponse(f, media_type=a.content_type, filename=a.filename)
