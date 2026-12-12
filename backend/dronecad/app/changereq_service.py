"""Change requests and the comparison of design version N against N+1 (docs/CHANGE_REQUESTS.md, rules CHG-* in changereq.yaml).

A change request records WHY a version should change (reason, requested change as free text, who, when); it never changes a design and
never releases anything: the new version is made with the normal routes (new-version, components, ...) and goes through the normal
review and approval. The comparison is a pure function of the two stored versions, the active rule set and the accepted choices.
Carry-over of accepted moulding / production / CNC choices is OFFERED for unchanged part numbers and applied only when a person confirms.

Installed with one line in app/main.py:  install_changereq(app, st, sm, rules, runner)
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from dronecad.changereq import ChangeReqError, carry as carry_mod, diff as diff_mod, docs as docs_mod, report as report_mod
from dronecad.rules.cr_common import CrRuleError, require_changereq

from . import audit
from .access import current
from .accounts_db import ReleaseRecord
from .cnc_service import CncChoice
from .db import ChangeRequest, ChangeRequestEvent, Design, ProductionAssumption, Project, Upload, next_design_number
from .moulding_service import MouldingChoice, family_of
from .release import RELEASED_LIKE, effective_state

FMT = Literal["json", "md", "html", "csv", "xlsx"]
FROZEN_TARGET = ("APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN")


def _err(status: int, code: str, message: str, hint: str = "") -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, "hint": hint})


def http(e) -> HTTPException:
    return _err(e.status, e.code, e.message, e.hint)


class ChangeRequestIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=4000)
    requested_by: str = Field("", max_length=100, description="who asks; the signed-in user is used automatically when authentication is on")
    patch: dict = Field(default_factory=dict, description="the requested change as a free description, e.g. {battery: '4S1500 -> 6S4P pack', payload_kg: 3}")
    new_design_id: Optional[int] = None


class ChangeRequestPatch(BaseModel):
    status: Optional[str] = None
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    reason: Optional[str] = Field(None, min_length=1, max_length=4000)
    patch: Optional[dict] = None
    new_design_id: Optional[int] = None
    note: str = Field("", max_length=1000)
    updated_by: str = Field("", max_length=100)


class CompareIn(BaseModel):
    new_design_id: Optional[int] = None
    updated_by: str = Field("", max_length=100)


class CarryItem(BaseModel):
    store: Literal["moulding", "production", "cnc"]
    part_no: str = Field(min_length=1, max_length=60, description="'(design)' for the design-level production assumption")


class CarryIn(BaseModel):
    items: list[CarryItem] = Field(min_length=1)
    confirmed_by: str = Field("", max_length=100)
    note: str = Field("", max_length=1000)


class NewVersionIn(BaseModel):
    created_by: str = Field("", max_length=100)


# ---------------------------------------------------------------------------------------------------- snapshots
def _raw_choices(s, model, did: int) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in s.query(model).filter(model.target_kind == "design", model.target_id == did).order_by(model.id.asc()):
        out[r.part_no] = dict(r.data or {})
    return out


def _production(s, did: int) -> dict | None:
    a = (s.query(ProductionAssumption).filter(ProductionAssumption.target_kind == "design", ProductionAssumption.target_id == did)
         .order_by(ProductionAssumption.id.desc()).first())
    return None if a is None else dict(a.data or {})


def stored_choices(s, did: int) -> dict:
    return {"moulding": _raw_choices(s, MouldingChoice, did), "cnc": _raw_choices(s, CncChoice, did), "production": _production(s, did)}


def part_rows(d) -> list[dict]:
    out = []
    for p in d.parts:
        rid = {f.get("rule_id") for f in (p.features or []) if f.get("rule_id")}
        if p.material_rule_id:
            rid.add(p.material_rule_id)
        out.append({"part_no": p.part_no, "name": p.name, "kind": p.kind, "material_id": p.material_id, "process": p.process, "qty": int(p.qty or 1),
                    "standard": bool(p.standard), "mass_g": None if p.mass_kg is None else round(p.mass_kg * 1000, 3),
                    "volume_cm3": None if p.volume_m3 is None else round(p.volume_m3 * 1e6, 4),
                    "centroid_mm": None if not p.centroid_m else [round(c * 1000, 3) for c in p.centroid_m], "bbox_mm": p.bbox_mm,
                    "rule_ids": sorted(rid)})
    return out


def bom_rows(s, d, rs) -> list[dict]:
    from dronecad.sourcing import bom_view
    from dronecad.sourcing.core import SOURCING_COLUMNS, bom_item_key
    from .db import Upload
    from .sourcing_service import all_records, by_item, design_part_dicts
    parts = design_part_dicts(d, rs, s.get(Upload, d.upload_id))
    recs = all_records(s) if rs.sourcing is not None else []
    view = bom_view(parts, by_item(recs), rs.sourcing, None, "") if recs else None
    srows = {r["part_no"]: r for r in view["rows"]} if view else {}
    out = []
    for p in parts:
        r = srows.get(p["part_no"])
        k = bom_item_key(p)
        row = {"part_no": p["part_no"], "name": p["name"], "qty": p["qty"], "make_buy": "Buy" if k else "Make", "material": p["material_id"],
               "process": p["process"], "mass_g_each": p["mass_g"]}
        for c in SOURCING_COLUMNS:
            row[c] = (r or {}).get(c) if c not in ("supplier", "supplier_pn", "currency", "sourcing_status") else ((r or {}).get(c) or "")
        out.append(row)
    return out


def tooling_rows(parts: list[dict], choices: dict, rs) -> list[dict]:
    """One mould per moulded part number and one CNC program per machined part number, from the stored parts and accepted choices."""
    from .cnc_service import selection
    out = []
    for p in parts:
        mc, cc = (choices.get("moulding") or {}).get(p["part_no"], {}), (choices.get("cnc") or {}).get(p["part_no"], {})
        mat = mc.get("material") or p["material_id"]
        proc = mc.get("process")
        if proc == "none":
            fam = None
        elif proc:
            fam = proc
        else:
            fam, _ = family_of(rs, None, mat, p["standard"], p["kind"])
        if fam:
            out.append({"tool_id": f"MOULD-{p['part_no']}", "kind": "mould", "family": fam, "material_id": mat, "parts": [p["part_no"]]})
        try:
            sel, _ = selection(rs, None, cc.get("material") or p["material_id"], p["standard"], p["kind"], cc)
        except Exception:                                   # noqa: BLE001 - a missing cnc rule must not break the comparison; no CNC tool is listed
            sel = "no"
        if sel == "yes":
            out.append({"tool_id": f"CNC-{p['part_no']}", "kind": "cnc_program", "family": "machined", "material_id": p["material_id"], "parts": [p["part_no"]]})
    return sorted(out, key=lambda t: t["tool_id"])


def balance_of(d, up, rs) -> dict:
    from dronecad.mass.balance import BalanceError
    from .balance_service import design_balance
    try:
        r = design_balance(d, up, d.parts, rs)
        return {"total_mass_g": r.get("total_mass_g"), "cg_mm": r.get("cg_mm"), "cg_pct_mac": r.get("cg_pct_mac")}
    except BalanceError as e:
        return {"error": {"code": e.code, "message": e.message, "hint": getattr(e, "hint", "")}}


def snapshot(s, d, rs, rules=None) -> dict:
    """`rules` (the RuleManager) adds the balance (CG) findings exactly as the release gate evaluates them to the design findings, so the
    findings delta and its counts are design + balance like every other pass / review / fail view (balance_service.balance_check)."""
    from .balance_service import balance_check
    parts = part_rows(d)
    ch = stored_choices(s, d.id)
    bc = balance_check(s, d, rules) if rules is not None else None
    keys = ("check", "status", "rule_id", "part_no", "message")
    return {"design": {"id": d.id, "number": d.number, "state": effective_state(d), "method": d.method, "ruleset_id": d.ruleset_id,
                       "options": d.options or {}},
            "parts": parts, "balance": balance_of(d, s.get(Upload, d.upload_id), rs),
            "findings": [{k: f.get(k) for k in keys} for f in [*(d.findings or []), *((bc or {}).get("findings") or [])]],
            "balance_check": None if bc is None else {"status": "not_checked" if bc["error"] else "checked", "code": bc["code"], "error": bc["error"]},
            "bom": bom_rows(s, d, rs), "tooling": tooling_rows(parts, ch, rs), "choices": ch}


def released_info(s, a, b) -> list[dict]:
    """Released-like versions of the project older than b whose packages the comparison reports on (frozen records, read only)."""
    out = []
    for d in s.query(Design).filter(Design.project_id == a.project_id, Design.id != b.id).order_by(Design.number):
        if effective_state(d) not in RELEASED_LIKE or (d.id != a.id and d.number >= b.number):
            continue
        rec = s.query(ReleaseRecord).filter(ReleaseRecord.design_id == d.id).first()
        if rec is None:
            continue
        files = [{"path": k, "sha256": v} for k, v in sorted(((rec.record or {}).get("package") or {}).get("files", {}).items())]
        out.append({"design_id": d.id, "number": d.number, "state": effective_state(d), "record_sha256": rec.record_sha256, "files": files})
    return out


def compare_designs(s, rules, a_id: int, b_id: int) -> dict:
    """The full comparison of design a (N) with design b (N+1). Raises ChangeReqError / CrRuleError (actionable)."""
    rs = rules.active
    cf = require_changereq(rs)
    if a_id == b_id:
        raise ChangeReqError("COMPARE_SAME_DESIGN", "Both versions are the same design.", "Pick two different versions.")
    a, b = s.get(Design, a_id), s.get(Design, b_id)
    for did, d in ((a_id, a), (b_id, b)):
        if d is None:
            raise ChangeReqError("DESIGN_NOT_FOUND", f"design {did} not found.", "Use an id from the project's design list.", 404)
        if d.status != "READY":
            raise ChangeReqError("COMPARE_NOT_READY", f"design {did} is {d.status}; the comparison needs the generated parts.",
                                 "Wait until the version is READY (or regenerate it).", 409)
    if a.project_id != b.project_id:
        raise ChangeReqError("COMPARE_DIFFERENT_PROJECT", f"design {a_id} belongs to project {a.project_id} and design {b_id} to project {b.project_id}.",
                             "Only versions of the same project can be compared.")
    sa, sb = snapshot(s, a, rs, rules), snapshot(s, b, rs, rules)
    cmp = diff_mod.compare(sa, sb, cf)
    docs = docs_mod.staleness(cmp, cf, released_info(s, a, b))
    carry = carry_mod.offers(cmp, sa["choices"], sb["choices"], cf.carry_over)
    full = report_mod.assemble(cmp, docs, carry, cf)
    if rs.placeholder_files:
        full["placeholder_rules"] = "changereq.yaml" in rs.placeholder_files
    return full


# ---------------------------------------------------------------------------------------------------- service
def cr_dict(r: ChangeRequest, events: list | None = None) -> dict:
    d = {"id": r.id, "project_id": r.project_id, "base_design_id": r.base_design_id, "new_design_id": r.new_design_id, "title": r.title,
         "reason": r.reason, "requested_by": r.requested_by, "requested_at": r.requested_at.isoformat(), "status": r.status, "patch": r.patch or {},
         "comparison_sha": r.comparison_sha}
    if events is not None:
        d["events"] = [ev_dict(e) for e in events]
    return d


def ev_dict(e: ChangeRequestEvent) -> dict:
    return {"id": e.id, "at": e.at.isoformat(), "actor": e.actor, "kind": e.kind, "from_status": e.from_status, "to_status": e.to_status, "detail": e.detail}


def install_append_only(engine) -> None:
    """Refuse UPDATE / DELETE on change_request_events at the database level (same mechanism as the audit trail). Idempotent."""
    t = "change_request_events"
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


def install_changereq(app, settings, sm, rules, runner=None) -> None:
    from fastapi import APIRouter
    router = APIRouter()
    eng = sm.kw.get("bind")
    if eng is not None:
        install_append_only(eng)

    def db():
        with sm() as s:
            yield s

    def cfile():
        try:
            return require_changereq(rules.active)
        except CrRuleError as e:
            raise http(e)

    def who(request: Request, given: Optional[str]) -> tuple[str, str]:
        p = current(request)
        if p is not None and not p.anonymous:
            return p.username, p.role
        if given and given.strip():
            return given.strip()[:100], ""
        raise _err(422, "ACTOR_MISSING", "Say who makes this change.", "Pass the name of the person (the signed-in user is used automatically when authentication is on).")

    def get_cr(s, cid: int) -> ChangeRequest:
        r = s.get(ChangeRequest, cid)
        if r is None:
            raise _err(404, "CHANGE_REQUEST_NOT_FOUND", f"change request {cid} not found.", "Use an id from the project's change request list.")
        return r

    def event(s, r, actor, role, kind, frm="", to="", detail=None, action=None):
        s.add(ChangeRequestEvent(change_request_id=r.id, actor=actor, kind=kind, from_status=frm, to_status=to, detail=detail or {}))
        audit.append(s, actor=actor, actor_role=role, action=action or f"changereq.{kind}", entity_type="change_request", entity_id=r.id,
                     from_state=frm, to_state=to, detail={"project_id": r.project_id, "base_design_id": r.base_design_id,
                                                          "new_design_id": r.new_design_id, **(detail or {})}, commit=False)

    def link_new(s, r, new_id: int):
        n = s.get(Design, new_id)
        if n is None:
            raise _err(404, "DESIGN_NOT_FOUND", f"design {new_id} not found.", "Use a design id of this project.")
        if n.project_id != r.project_id:
            raise _err(422, "CHANGE_REQUEST_WRONG_PROJECT", f"design {new_id} belongs to project {n.project_id}, the change request to project {r.project_id}.",
                       "Link a version of the same project.")
        if new_id == r.base_design_id:
            raise _err(422, "CHANGE_REQUEST_SAME_DESIGN", "The new version must differ from the base version.", "Create the next version first (POST .../new-version).")
        r.new_design_id = new_id

    meta = lambda cf: {"statuses": list(cf.record.statuses), "initial_status": cf.record.initial_status, "terminal_statuses": list(cf.record.terminal_statuses),
                       "min_reason_chars": cf.record.min_reason_chars_count, "required_fields": list(cf.record.required_fields),
                       "tooling_eur_values": cf.tooling.report_eur_values, "block_release_with_open_change_request": cf.release.block_release_with_open_change_request,
                       "rule_ids": [cf.record.rule_id, cf.tolerances.rule_id, cf.documents.rule_id, cf.release.rule_id, cf.carry_over.rule_id, cf.tooling.rule_id],
                       "carry_over_stores": list(cf.carry_over.carry_over_stores)}

    # ------------------------------------------------------------ CRUD
    @router.get("/api/change-requests/meta")
    def meta_ep():
        return meta(cfile())

    @router.post("/api/designs/{did}/change-requests", status_code=201)
    def create(did: int, body: ChangeRequestIn, request: Request, s=Depends(db)):
        cf = cfile()
        d = s.get(Design, did)
        if d is None:
            raise _err(404, "DESIGN_NOT_FOUND", f"design {did} not found.", "Use an id from the project's design list.")
        who_, role = who(request, body.requested_by)
        if len(body.reason.strip()) < cf.record.min_reason_chars_count:
            raise _err(422, "REASON_TOO_SHORT", f"The reason needs at least {cf.record.min_reason_chars_count} characters ({cf.record.rule_id}).",
                       "Say why the change is needed: it is part of the record.")
        if "requested_option_patch" in cf.record.required_fields and not body.patch:
            raise _err(422, "PATCH_REQUIRED", f"The requested change (patch) is required ({cf.record.rule_id}).",
                       "Describe the requested change, e.g. {\"battery\": \"4S1500 -> 6S4P pack\"}.")
        r = ChangeRequest(project_id=d.project_id, base_design_id=d.id, title=body.title.strip(), reason=body.reason.strip(), requested_by=who_,
                          status=cf.record.initial_status, patch=body.patch)
        if body.new_design_id is not None:
            link_new(s, r, body.new_design_id)
        s.add(r)
        s.flush()
        event(s, r, who_, role, "created", "", r.status, {"title": r.title, "base_version": d.number, "base_state": effective_state(d), "patch": r.patch})
        s.commit()
        return cr_dict(r, s.query(ChangeRequestEvent).filter(ChangeRequestEvent.change_request_id == r.id).order_by(ChangeRequestEvent.id).all())

    @router.get("/api/projects/{pid}/change-requests")
    def list_(pid: int, s=Depends(db)):
        if s.get(Project, pid) is None:
            raise _err(404, "PROJECT_NOT_FOUND", f"project {pid} not found.", "")
        return [cr_dict(r) for r in s.query(ChangeRequest).filter(ChangeRequest.project_id == pid).order_by(ChangeRequest.id.desc())]

    @router.get("/api/change-requests/{cid}")
    def get(cid: int, s=Depends(db)):
        r = get_cr(s, cid)
        return cr_dict(r, s.query(ChangeRequestEvent).filter(ChangeRequestEvent.change_request_id == cid).order_by(ChangeRequestEvent.id).all())

    @router.patch("/api/change-requests/{cid}")
    def patch(cid: int, body: ChangeRequestPatch, request: Request, s=Depends(db)):
        cf = cfile()
        r = get_cr(s, cid)
        who_, role = who(request, body.updated_by)
        if r.status in cf.record.terminal_statuses:
            raise _err(409, "CHANGE_REQUEST_CLOSED", f"change request {cid} is {r.status} ({cf.record.rule_id}); the record is kept as it is.",
                       "Open a new change request instead.")
        frm, changed = r.status, {}
        if body.status is not None and body.status != r.status:
            if body.status not in cf.record.statuses:
                raise _err(422, "BAD_STATUS", f"'{body.status}' is not a status ({', '.join(cf.record.statuses)}).", f"Use one of the statuses of {cf.record.rule_id}.")
            r.status = body.status
        if body.title is not None and body.title.strip() != r.title:
            changed["title"] = {"from": r.title, "to": body.title.strip()}
            r.title = body.title.strip()
        if body.reason is not None and body.reason.strip() != r.reason:
            if len(body.reason.strip()) < cf.record.min_reason_chars_count:
                raise _err(422, "REASON_TOO_SHORT", f"The reason needs at least {cf.record.min_reason_chars_count} characters ({cf.record.rule_id}).", "")
            changed["reason"] = {"from": r.reason, "to": body.reason.strip()}
            r.reason = body.reason.strip()
        if body.patch is not None and body.patch != r.patch:
            changed["patch"] = {"from": r.patch, "to": body.patch}
            r.patch = body.patch
        if body.new_design_id is not None and body.new_design_id != r.new_design_id:
            changed["new_design_id"] = {"from": r.new_design_id, "to": body.new_design_id}
            link_new(s, r, body.new_design_id)
        if not changed and r.status == frm:
            return cr_dict(r)
        event(s, r, who_, role, "status" if r.status != frm else "edited", frm, r.status, {**changed, "note": body.note})
        s.commit()
        return cr_dict(r, s.query(ChangeRequestEvent).filter(ChangeRequestEvent.change_request_id == cid).order_by(ChangeRequestEvent.id).all())

    @router.post("/api/change-requests/{cid}/new-version", status_code=201)
    def new_version(cid: int, body: NewVersionIn, request: Request, s=Depends(db)):
        """Create version N+1 as a copy of the base version's options (like POST /api/designs/{id}/new-version) and link it. The requested change
        itself is then made with the usual routes (components, control surfaces, point masses); a patch is a description, never applied automatically."""
        cfile()
        r = get_cr(s, cid)
        if r.new_design_id is not None:
            raise _err(409, "NEW_VERSION_EXISTS", f"change request {cid} is already linked to design {r.new_design_id}.", "Compare it, or open a new change request.")
        who_, role = who(request, body.created_by)
        old = s.get(Design, r.base_design_id)
        n = next_design_number(s, old.project_id)
        opts = {k: v for k, v in (old.options or {}).items() if k not in ("point_masses_log",)}
        d = Design(project_id=old.project_id, upload_id=old.upload_id, number=n, method=old.method, created_by=who_,
                   options={**opts, "previous_design_id": old.id, "change_request_id": r.id})
        s.add(d)
        s.flush()
        r.new_design_id = d.id
        audit.append(s, actor=who_, actor_role=role, action="design.new_version", entity_type="design", entity_id=d.id, to_state="DRAFT",
                     detail={"from_design_id": old.id, "from_version": old.number, "from_state": effective_state(old), "version": n, "change_request_id": r.id}, commit=False)
        event(s, r, who_, role, "new_version", r.status, r.status, {"new_design_id": d.id, "new_version": n})
        s.commit()
        if runner is not None:
            runner.enqueue("generate", d.id)
        return {"change_request": cr_dict(r), "design": {"id": d.id, "number": d.number, "status": d.status, "previous_design_id": old.id}}

    # ------------------------------------------------------------ comparison
    def run_compare(s, a: int, b: int) -> dict:
        try:
            return compare_designs(s, rules, a, b)
        except (ChangeReqError, CrRuleError) as e:
            raise http(e)

    def respond(c: dict, fmt: str, name: str, cr: dict | None = None):
        title = "Change comparison" if cr is None else f"Change request {cr['id']}"
        if fmt == "json":
            return c
        if fmt == "md":
            return Response(report_mod.markdown(c, title, cr), media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="{name}.md"'})
        if fmt == "html":
            return HTMLResponse(report_mod.html_report(c, title, cr))
        if fmt == "csv":
            return Response(report_mod.csv_report(c), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
        return Response(report_mod.xlsx_bytes(c, title), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})

    @router.get("/api/designs/{a}/compare/{b}")
    def compare_ep(a: int, b: int, format: FMT = "json", s=Depends(db)):
        """Compare any two READY versions of one project (no change request needed). Read only."""
        s.expire_all()
        return respond(run_compare(s, a, b), format, f"comparison-design-{a}-vs-{b}")

    def pair(s, r: ChangeRequest) -> tuple[int, int]:
        if r.new_design_id is None:
            raise _err(409, "NO_NEW_VERSION", f"change request {r.id} has no new version yet.",
                       "Create it (POST /api/change-requests/{id}/new-version) or link an existing design (PATCH new_design_id).")
        return r.base_design_id, r.new_design_id

    @router.post("/api/change-requests/{cid}/compare")
    def compare_cr(cid: int, body: CompareIn, request: Request, s=Depends(db)):
        """Run the comparison, store its hash on the request and record the event (who / when / hash)."""
        cfile()
        r = get_cr(s, cid)
        who_, role = who(request, body.updated_by)
        if body.new_design_id is not None and body.new_design_id != r.new_design_id:
            link_new(s, r, body.new_design_id)
        a, b = pair(s, r)
        c = run_compare(s, a, b)
        prev = r.comparison_sha
        r.comparison_sha = c["comparison_sha"]
        event(s, r, who_, role, "compared", r.status, r.status, {"comparison_sha": c["comparison_sha"], "previous_sha": prev, "base_design_id": a, "new_design_id": b,
                                                              "documents_out_of_date": c["documents"]["out_of_date_count"], "parts": c["parts"]["counts"]})
        s.commit()
        return {"change_request": cr_dict(r), "comparison": c}

    @router.get("/api/change-requests/{cid}/comparison")
    def comparison(cid: int, s=Depends(db)):
        s.expire_all()
        r = get_cr(s, cid)
        c = run_compare(s, *pair(s, r))
        return {"change_request": cr_dict(r), "comparison": c, "matches_stored_sha": (r.comparison_sha == c["comparison_sha"]) if r.comparison_sha else None}

    @router.get("/api/change-requests/{cid}/report")
    def report(cid: int, format: FMT = "md", s=Depends(db)):
        s.expire_all()
        r = get_cr(s, cid)
        c = run_compare(s, *pair(s, r))
        return respond(c, format, f"change-request-{cid}", cr_dict(r))

    @router.get("/api/change-requests/{cid}/documents")
    def documents(cid: int, s=Depends(db)):
        s.expire_all()
        r = get_cr(s, cid)
        c = run_compare(s, *pair(s, r))
        return {"change_request_id": cid, "comparison_sha": c["comparison_sha"], **c["documents"]}

    @router.get("/api/designs/{did}/stale-documents")
    def stale_documents(did: int, s=Depends(db)):
        """Release hint (report only, blocks nothing unless CHG-REL-001 is switched on): which documents of this version are out of date
        relative to the newest later READY version of the project."""
        s.expire_all()
        cf = cfile()
        d = s.get(Design, did)
        if d is None:
            raise _err(404, "DESIGN_NOT_FOUND", f"design {did} not found.", "")
        newer = (s.query(Design).filter(Design.project_id == d.project_id, Design.number > d.number, Design.status == "READY")
                 .order_by(Design.number.desc()).first())
        open_crs = [cr_dict(x) for x in s.query(ChangeRequest).filter(ChangeRequest.base_design_id == did).all() if x.status not in cf.record.terminal_statuses]
        if newer is None:
            return {"design_id": did, "newer_design_id": None, "documents_out_of_date": [], "open_change_requests": open_crs,
                    "blocks_release": False, "rule_id": cf.release.rule_id}
        c = run_compare(s, did, newer.id)
        stale = [x for x in c["documents"]["documents"] if x["status"] == "OUT_OF_DATE"]
        return {"design_id": did, "newer_design_id": newer.id, "newer_version": newer.number, "comparison_sha": c["comparison_sha"],
                "documents_out_of_date": [{"id": x["id"], "label": x["label"], "changed_inputs": x["changed_inputs"]} for x in stale],
                "open_change_requests": open_crs, "rule_id": cf.documents.rule_id,
                "blocks_release": bool(open_crs and cf.release.block_release_with_open_change_request), "release_rule_id": cf.release.rule_id}

    # ------------------------------------------------------------ carry-over of accepted choices (a person confirms)
    @router.get("/api/change-requests/{cid}/carry-over")
    def carry_offers(cid: int, s=Depends(db)):
        s.expire_all()
        r = get_cr(s, cid)
        c = run_compare(s, *pair(s, r))
        return {"change_request_id": cid, "new_design_id": r.new_design_id, "comparison_sha": c["comparison_sha"], **c["carry_over"]}

    @router.post("/api/change-requests/{cid}/carry-choices", status_code=201)
    def carry_confirm(cid: int, body: CarryIn, request: Request, s=Depends(db)):
        """Apply the listed offers to N+1: a person names each item. Only items that are offered NOW are accepted (offers are recomputed here);
        nothing outside the list is touched; the choices are appended with who / when and the source; the audit trail records the event."""
        cf = cfile()
        r = get_cr(s, cid)
        who_, role = who(request, body.confirmed_by)
        a, b = pair(s, r)
        tgt = s.get(Design, b)
        if effective_state(tgt) in FROZEN_TARGET:
            raise _err(409, "CARRY_TARGET_FROZEN", f"design {b} (v{tgt.number}) is {effective_state(tgt)}; its choices are frozen.",
                       "Create a new version and carry the choices to that one.")
        c = run_compare(s, a, b)
        offered = {(o["store"], o["part_no"]): o for o in c["carry_over"]["offers"]}
        withheld = {(w["store"], w["part_no"] or "(design)"): w for w in c["carry_over"]["withheld"]}
        todo, seen = [], set()
        for it in body.items:
            k = (it.store, it.part_no)
            if k in seen:
                continue
            seen.add(k)
            if k not in offered:
                w = withheld.get(k)
                raise _err(422, "CARRY_NOT_OFFERED", f"{it.store} choice for '{it.part_no}' is not on the offer list"
                           + (f": {w['reason']}" if w else " (the part has no accepted choice on the base version)") + ".",
                           "Only unchanged part numbers can be carried over (CHG-CAR-001). Nothing was applied.")
            if offered[k]["state"] == "already_present":
                continue
            todo.append(offered[k])
        applied = []
        for o in todo:
            prov = {"carried_over": {"from_design_id": a, "change_request_id": cid, "confirmed_by": who_, "rule_id": cf.carry_over.rule_id}}
            if o["store"] == "moulding":
                s.add(MouldingChoice(target_kind="design", target_id=b, part_no=o["part_no"], data={**o["choice"], **prov}, created_by=who_))
            elif o["store"] == "cnc":
                s.add(CncChoice(target_kind="design", target_id=b, part_no=o["part_no"], data={**o["choice"], **prov}, created_by=who_))
            else:
                s.add(ProductionAssumption(target_kind="design", target_id=b, data={**o["choice"], **prov}, created_by=who_))
            applied.append({"store": o["store"], "part_no": o["part_no"], "overwrote": o["state"] == "overwrites_existing"})
        event(s, r, who_, role, "carry_over", r.status, r.status,
              {"applied": applied, "requested": [f"{i.store}:{i.part_no}" for i in body.items], "already_present": len(body.items) - len(applied),
               "comparison_sha": c["comparison_sha"], "note": body.note, "rule_id": cf.carry_over.rule_id}, action="changereq.carry_over")
        s.commit()
        return {"applied": applied, "skipped_already_present": len(body.items) - len(applied), "new_design_id": b, "confirmed_by": who_}

    app.include_router(router)
    app.state.changereq = {"compare": lambda s, a, b: compare_designs(s, rules, a, b)}
