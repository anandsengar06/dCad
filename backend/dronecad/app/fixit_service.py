"""Fix-it endpoints (docs/FIX_IT.md). A fix makes a CORRECTED COPY: version N+1 through the normal generation job; the upload and the
current version are never changed.

    GET  /api/designs/{did}/fixes          what can be fixed here (preview: option old -> new, unit, rule_id), what cannot and why,
                                           and the 'fix all' set. Writes nothing.
    POST /api/designs/{did}/fixes/apply    {fix_ids, basis, created_by} -> new version (201), note "Corrected copy of vN: ..." + audit entry.
    GET  /api/designs/{did}/fix-result     for a corrected copy: each fix cleared or not, before / after counts (once READY).

Errors are {code, message, hint}: FIX_NOT_READY, FIX_NOT_AVAILABLE, FIX_STALE, FIX_CONFLICT, FIX_EMPTY, FIX_ALREADY_MADE,
FIX_NOT_A_CORRECTED_COPY.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import audit
from .db import Design, Upload, next_design_number
from .fixit import FIXABLE_ERRORS, NOT_ANALYSIS, FixError, apply_options, basis_of, counts, note_of, propose, still_open


class FixApplyIn(BaseModel):
    fix_ids: list[str] = Field(description="fix ids from GET /api/designs/{id}/fixes (one fix, or the fix_all set)")
    basis: str = Field(min_length=1, description="the basis returned with the preview; refused as FIX_STALE when the version changed since")
    created_by: str = Field(min_length=1, max_length=100)


def install_fixit(app, st, sm, rules, db, get_design, release_svc, runner) -> None:
    from .access import current
    from .assembly_make import make_params

    def http(e: FixError) -> HTTPException:
        return HTTPException(e.status, e.to_dict())

    def balance_of(s, d: Design) -> dict | None:
        """The balance report exactly as the release gate (and the design page) evaluates it; None when it cannot be computed."""
        if d.status != "READY":
            return None
        from .balance_service import design_balance
        try:
            rs, _ = release_svc._design_rules(d)
            if rs.balance is None:
                rs = rules.active
            return design_balance(d, s.get(Upload, d.upload_id), d.parts, rs)
        except Exception:                                           # noqa: BLE001 - shown as 'not fixable here' via the missing report
            return None

    def view(s, d: Design) -> dict:
        failed_fixable = d.status == "FAILED" and (d.error or {}).get("code") in FIXABLE_ERRORS
        if d.status != "READY" and not failed_fixable:
            raise FixError(409, "FIX_NOT_READY", f"Design {d.id} (v{d.number}) is {d.status}; fixes are worked out from a finished version.",
                           "Wait until it is READY, then open it again." if d.status != "FAILED" else "Follow the error's hint, or make it another way.")
        from dronecad.generate.naming import describe
        nm = describe(d.parts)
        parts = [{"part_no": p.part_no, "label": nm[p.part_no].label, "process": p.process} for p in d.parts]
        as_drawn = [p.part_no for p in d.parts if (make_params(p) or {}).get("build") == "as_drawn"]
        bal = balance_of(s, d)
        pr = None
        pid = (d.options or {}).get("printer_id")
        if d.method == "print":
            try:
                p_ = rules.active.printer(pid)
                pr = {"id": p_.id, "build_volume_mm": list(p_.build_volume_mm), "rule_id": p_.rule_id, "rule_version": p_.version}
            except Exception:                                       # noqa: BLE001
                pr = None
        out = propose(method=d.method, options=d.options or {}, findings=d.findings or [], balance=bal, parts=parts, as_drawn=as_drawn, printer=pr,
                      error=d.error if d.status == "FAILED" else None, part_class=getattr(s.get(Upload, d.upload_id), "part_class", None),
                      control_surfaces=(d.summary or {}).get("control_surfaces"))
        out.update({"design_id": d.id, "number": d.number, "method": d.method, "state": d.state,
                    "basis": basis_of(d.id, d.options or {}, d.findings or [], (bal or {}).get("findings") or [], d.ruleset_id, d.error if d.status == "FAILED" else None),
                    "status": d.status,
                    "counts": counts(list(d.findings or []) + list((bal or {}).get("findings") or [])),
                    "disclaimer": NOT_ANALYSIS + " A fix makes a corrected copy as a new version; your file and this version are not changed."})
        return out

    @app.get("/api/designs/{did}/fixes")
    def list_fixes(did: int, s=Depends(db)):
        """What DroneCAD can fix itself on this version, what exactly would change, and what it cannot fix (with the reason). Writes nothing."""
        s.expire_all()
        d = get_design(s, did)
        try:
            return view(s, d)
        except FixError as e:
            raise http(e)

    @app.post("/api/designs/{did}/fixes/apply", status_code=201)
    def apply_fixes(did: int, body: FixApplyIn, request: Request, s=Depends(db)):
        """Make a corrected copy (version N+1) with exactly the chosen fixes, through the normal generation job; all checks run again on it.
        The upload and this version are not changed. Records 'Corrected copy of vN: ...' on the new version and an audit entry."""
        s.expire_all()
        d = get_design(s, did)
        p = current(request)
        who = p.username if p is not None and not p.anonymous else body.created_by.strip()
        try:
            ids = list(dict.fromkeys(body.fix_ids))
            if not ids:
                raise FixError(422, "FIX_EMPTY", "No fix was chosen.", "Pick a fix from GET /api/designs/{id}/fixes, or send its fix_all.fix_ids.")
            v = view(s, d)
            if body.basis != v["basis"]:
                raise FixError(409, "FIX_STALE", f"Design {d.id} (v{d.number}) changed after the preview was made (point masses, checks or rules).",
                               "Open the fixes again and check the preview before making the copy.", basis=v["basis"])
            avail = {f["fix_id"]: f for f in v["fixes"]}
            missing = [i for i in ids if i not in avail]
            if missing:
                raise FixError(422, "FIX_NOT_AVAILABLE", f"Not available on v{d.number}: {', '.join(missing)}.",
                               "Only the fixes listed by GET /api/designs/{id}/fixes can be applied; the others are fixed in your CAD.",
                               available=sorted(avail))
            chosen = [avail[i] for i in sorted(ids, key=lambda i: [f["fix_id"] for f in v["fixes"]].index(i))]
            if any(f["kind"] == "ballast" for f in chosen) and any(f["changes_geometry"] for f in chosen):
                raise FixError(422, "FIX_CONFLICT", "The ballast is computed from this version's masses, and another chosen fix changes the parts.",
                               "Apply the other fixes first; the ballast is computed again on the corrected copy.")
            for o in s.query(Design).filter(Design.project_id == d.project_id).all():
                cc = (o.options or {}).get("corrected_copy") or {}
                if cc.get("of_design_id") == d.id and cc.get("basis") == v["basis"] and sorted(cc.get("fix_ids") or []) == sorted(ids) and o.status != "FAILED":
                    raise FixError(409, "FIX_ALREADY_MADE", f"This corrected copy already exists: design {o.id} (v{o.number}).",
                                   "Open that version instead of making the same copy again.", design_id=o.id, number=o.number)
        except FixError as e:
            raise http(e)
        when = datetime.now(timezone.utc).isoformat()
        opts = apply_options(d.options or {}, chosen)
        if any(f["kind"] == "ballast" for f in chosen):
            opts["point_masses_updated"] = {"by": who, "at": when}
        note = note_of(d.number, chosen)
        rec = [{"fix_id": f["fix_id"], "kind": f["kind"], "title": f["title"], "rule_id": f["rule_id"], "rule_version": f["rule_version"],
                "check": f["check"], "part_no": f["part_no"], "changes": f["changes"], "clears": f["clears"], "note": f.get("note", ""), "was": f.get("status")} for f in chosen]
        n = next_design_number(s, d.project_id)
        nd = Design(project_id=d.project_id, upload_id=d.upload_id, number=n, method=d.method, created_by=who,
                    options={**opts, "previous_design_id": d.id,
                             "corrected_copy": {"of_design_id": d.id, "of_number": d.number, "fix_ids": [f["fix_id"] for f in chosen], "fixes": rec,
                                                "basis": v["basis"], "note": note, "by": who, "at": when, "before": v["counts"]}})
        s.add(nd)
        s.flush()
        audit.append(s, actor=who, actor_role=p.role if p is not None else "", action="design.corrected_copy", entity_type="design", entity_id=nd.id,
                     to_state="DRAFT", detail={"from_design_id": d.id, "from_version": d.number, "version": n, "note": note,
                                               "fixes": [{"fix_id": f["fix_id"], "rule_id": f["rule_id"], "changes": [{k: c[k] for k in ("option", "old", "new")} for c in f["changes"]]} for f in chosen]},
                     commit=False)
        s.commit()
        runner.enqueue("generate", nd.id)
        s.refresh(nd)
        return {"design": {"id": nd.id, "number": nd.number, "status": nd.status, "previous_design_id": d.id}, "note": note, "fixes": rec}

    @app.get("/api/designs/{did}/fix-result")
    def fix_result(did: int, s=Depends(db)):
        """For a corrected copy: did each fix clear the finding it was meant to clear? Before / after counts. Computed from the stored checks
        and the balance report of the new version, as the release gate evaluates them."""
        s.expire_all()
        d = get_design(s, did)
        cc = (d.options or {}).get("corrected_copy")
        if not cc:
            raise HTTPException(404, {"code": "FIX_NOT_A_CORRECTED_COPY", "message": f"Design {d.id} (v{d.number}) is not a corrected copy.",
                                      "hint": "Fix results exist only for versions made with 'Make corrected copy'."})
        base = {"design_id": d.id, "number": d.number, "of_design_id": cc["of_design_id"], "of_number": cc["of_number"], "note": cc["note"],
                "status": d.status, "before": cc.get("before"), "by": cc.get("by"), "at": cc.get("at"), "disclaimer": NOT_ANALYSIS}
        if d.status not in ("READY", "FAILED"):
            return {**base, "ready": False, "fixes": [{**{k: f[k] for k in ("fix_id", "title", "rule_id")}, "cleared": None} for f in cc["fixes"]],
                    "error": d.error}
        bal = balance_of(s, d)
        after = list(d.findings or []) + list((bal or {}).get("findings") or [])
        res = []
        for f in cc["fixes"]:
            left = still_open(f, after, d.status, d.error)
            now = "FAIL" if any(x.get("status") == "FAIL" for x in left) else ("WARN" if left else "PASS")
            res.append({"fix_id": f["fix_id"], "title": f["title"], "rule_id": f["rule_id"], "cleared": not left,
                        "was": f.get("was"), "now": now, "still": [x.get("message", "") for x in left][:5]})
        fixed = sum(1 for r in res if r["cleared"])
        return {**base, "ready": True, "error": d.error if d.status == "FAILED" else None, "fixes": res, "fixed": fixed, "not_cleared": len(res) - fixed, "after": counts(after)}
