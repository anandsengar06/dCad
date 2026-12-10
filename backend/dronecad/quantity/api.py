"""FastAPI routes for the project monthly quantity (installed by create_app via install_quantity). docs/MONTHLY_QUANTITY.md

GET    /api/monthly-quantity/recommend?units_per_month=&part_class=&composite_units_per_month=   recommendation per part class (no project)
GET    /api/projects/{pid}/monthly-quantity      the project's quantity (or 'not set'), the recommendation per part, the bands, overrides
PUT    /api/projects/{pid}/monthly-quantity      set / replace {units_per_month, composite_units_per_month?, updated_by}
DELETE /api/projects/{pid}/monthly-quantity      clear: every technique choice behaves exactly as without the feature (idempotent)
Errors: QUANTITY_RULES_MISSING / TECHNIQUES_RULES_MISSING (409), BAD_QUANTITY / BAD_COMPOSITE_QUANTITY / UNKNOWN_PART_CLASS (422),
project not found (404). Nothing here changes geometry or a choice already made.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import DISCLAIMER, QuantityError
from .recommend import bands_table, check_quantity, classify, recommend, recommend_class


class QuantityIn(BaseModel):
    units_per_month: float = Field(description="expected aircraft per month (whole number, QTY-INP-001 range)")
    composite_units_per_month: Optional[float] = Field(None, description="how many of them are the composite variant (QTY-CMP-001); 0 / omitted = none")
    updated_by: str = Field(min_length=1, max_length=100, description="who states the quantity (replaced by the signed-in person when auth is on)")
    note: str = Field("", max_length=500)


def part_class_of(source_class: Optional[str]) -> Optional[str]:
    from dronecad.techniques.catalogue import ROLE_CLASS, UPLOAD_CLASS
    if not source_class:
        return None
    return UPLOAD_CLASS.get(source_class) or ROLE_CLASS.get(source_class)


def project_quantity(project) -> Optional[dict]:
    q = getattr(project, "monthly_quantity", None)
    return q if q and q.get("units_per_month") else None


def rec_for(rs, project, source_class: Optional[str]) -> Optional[dict]:
    """The recommendation for one part of a project, or None when the project has no quantity or the part no class. Raises QuantityError
    (409) when the quantity is set but the rules are missing: never a silent fallback."""
    q = project_quantity(project)
    cls = part_class_of(source_class)
    if q is None or cls is None:
        return None
    return recommend_class(rs, int(q["units_per_month"]), cls, int(q.get("composite_units_per_month") or 0))


def quantity_note(rs, project, source_class: Optional[str], chosen_technique_id: str) -> Optional[dict]:
    """What to store with a technique choice: whether it follows the project's quantity recommendation or overrides it. None when the
    project has no quantity (behaviour exactly as before). Never raises: a missing rule file is stored as 'not checked'."""
    if project_quantity(project) is None:
        return None
    try:
        rec = rec_for(rs, project, source_class)
    except QuantityError as e:
        return {"basis": "not_checked", "override": False, "code": e.code, "message": e.message}
    if rec is None:
        return {"basis": "no_part_class", "override": False, "units_per_month": int(project.monthly_quantity["units_per_month"])}
    return classify(rec, chosen_technique_id)


def install_quantity(app, st, sm, rules) -> None:
    r = APIRouter()

    def db():
        with sm() as s:
            yield s

    def http(e: QuantityError):
        return HTTPException(e.status, e.detail())

    @r.get("/api/monthly-quantity/recommend")
    def recommend_route(units_per_month: float, part_class: Optional[str] = None, composite_units_per_month: Optional[float] = None):
        """The process per part class for a stated monthly quantity, one plain sentence each with the rule ids."""
        try:
            return recommend(rules.active, units_per_month, part_class, composite_units_per_month or 0)
        except QuantityError as e:
            raise http(e)

    def view(s, p) -> dict:
        from dronecad.app.db import Design
        from dronecad.techniques.api import choices_of
        from dronecad.techniques.db import TechniqueChoice
        rs = rules.active
        q = project_quantity(p)
        qf = getattr(rs, "monthly_quantity", None)
        out = {"project_id": p.id, "set": q is not None, "quantity": q, "disclaimer": DISCLAIMER,
               "note": "Optional. Not set means every process is chosen as before (by hand or from the default volume).",
               "rules": None, "bands": [], "parts": [], "designs": [], "overrides": [], "error": None}
        if qf is not None:
            out["rules"] = {"rule_id": qf.input.rule_id, "rule_version": qf.input.version, "min_per_month": qf.input.min_units_per_month_count,
                            "max_per_month": qf.input.max_units_per_month_count, "composite_rule_id": qf.composite.rule_id,
                            "composite_max_per_month": qf.composite.max_units_per_month_count,
                            "placeholder": "monthly_quantity.yaml" in rs.placeholder_files}
            if rs.techniques is not None:
                out["bands"] = bands_table(rs)
        elif q is not None:
            out["error"] = QuantityError("QUANTITY_RULES_MISSING", f"Rule set {rs.ruleset_id} has no monthly_quantity.yaml.",
                                         "Add config/rules/monthly_quantity.yaml through the rule approval flow, or clear the quantity.").to_dict()
        designs = s.query(Design).filter(Design.project_id == p.id).order_by(Design.id.asc()).all()
        latest_design = {}
        for d in designs:
            latest_design[d.upload_id] = d

        def recommend_or_error(source_class):
            try:
                return rec_for(rs, p, source_class), None
            except QuantityError as e:
                return None, e.to_dict()

        for up in sorted(p.uploads, key=lambda u: u.id):
            ch = choices_of(s, "upload", up.id)["current"]
            if up.status == "READY":
                rows = [(x.part_no, x.name, x.part_class, True) for x in sorted(up.parts, key=lambda x: x.part_no)]
            else:
                a = (up.ingest or {}).get("analysis") or {}
                rows = [(None, up.filename, a.get("part_class"), False)] if a.get("part_class") and (up.ingest or {}).get("source_kind") != "assembly" else []
            for part_no, name, src, confirmed in rows:
                rec, err = recommend_or_error(src)
                current = None
                if part_no and part_no in ch:
                    current = {"technique_id": ch[part_no]["technique_id"], "by": ch[part_no]["by"], "at": ch[part_no]["at"], "source": "choice"}
                elif up.id in latest_design and (latest_design[up.id].options or {}).get("technique_id"):
                    d = latest_design[up.id]
                    current = {"technique_id": d.options["technique_id"], "by": d.created_by, "at": d.created_at.isoformat(), "source": f"design v{d.number}"}
                out["parts"].append({"upload_id": up.id, "filename": up.filename, "part_no": part_no, "name": name, "source_class": src,
                                     "part_class": part_class_of(src), "confirmed": confirmed, "recommendation": rec, "error": err,
                                     "current": current, "follows": None if (rec is None or current is None) else classify(rec, current["technique_id"]),
                                     "uncovered": q is not None and rec is None and err is None})
        ids = {"upload": [u.id for u in p.uploads], "design": [d.id for d in designs]}
        rows = []
        for kind, tids in ids.items():
            if tids:
                rows += (s.query(TechniqueChoice).filter(TechniqueChoice.target_kind == kind, TechniqueChoice.target_id.in_(tids)).all())
        for c in sorted(rows, key=lambda c: c.id):
            qn = (c.data or {}).get("quantity") or {}
            if qn.get("override"):
                out["overrides"].append({"target_kind": c.target_kind, "target_id": c.target_id, "part_no": c.part_no, "chosen_technique_id": c.technique_id,
                                         "recommended_technique_id": qn.get("recommended_technique_id"), "band_rule_id": qn.get("band_rule_id"),
                                         "units_per_month": qn.get("units_per_month"), "sentence": qn.get("sentence"), "note": (c.data or {}).get("note", ""),
                                         "by": c.created_by, "at": c.created_at.isoformat()})
        return out

    def project_or_404(s, pid: int):
        from dronecad.app.db import Project
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        return p

    @r.get("/api/projects/{pid}/monthly-quantity")
    def get_quantity(pid: int, s=Depends(db)):
        return view(s, project_or_404(s, pid))

    @r.put("/api/projects/{pid}/monthly-quantity")
    def put_quantity(pid: int, body: QuantityIn, s=Depends(db)):
        """Set or replace the project's expected monthly quantity. Validated loudly against QTY-INP-001; changes no geometry and no choice
        already made (choices made before keep their own record)."""
        p = project_or_404(s, pid)
        try:
            n, c = check_quantity(rules.active, body.units_per_month, body.composite_units_per_month or 0)
        except QuantityError as e:
            raise http(e)
        prev = project_quantity(p)
        p.monthly_quantity = {"units_per_month": n, "composite_units_per_month": c, "set_by": body.updated_by.strip(),
                              "set_at": datetime.now(timezone.utc).isoformat(), "note": body.note,
                              "previous_units_per_month": prev["units_per_month"] if prev else None,
                              "rule_id": rules.active.monthly_quantity.input.rule_id}
        s.commit()
        return view(s, p)

    @r.delete("/api/projects/{pid}/monthly-quantity")
    def delete_quantity(pid: int, s=Depends(db)):
        """Not set: every technique choice behaves exactly as without the feature. Idempotent."""
        p = project_or_404(s, pid)
        p.monthly_quantity = None
        s.commit()
        return view(s, p)

    app.include_router(r)
