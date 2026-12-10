"""Glue between stored uploads/designs and the pure quality-plan module (dronecad.quality). Takes the chosen process per part
from the production plan (same volume), the features and masses from the stored parts, the balance report for designs, and
the newest stored quality choices. Never changes geometry.

Routes (installed by install_quality, permission by access.py prefixes: GET = view, POST under /api/designs = generate_design,
under /api/uploads = upload):
  GET  /api/{uploads|designs}/{id}/quality?volume_per_month=&format=json|md|csv|characteristics_csv|fai_html|fai_md
  POST /api/{uploads|designs}/{id}/quality/choices   (append-only, who / when)
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from dronecad.quality import DISCLAIMER, QualityError
from dronecad.quality.characteristics import QPart
from dronecad.quality.plan import QualityInput, quality_plan

from dronecad import progress
from .db import Base, now

PACKAGE_FILES = ("inspection_plan.md", "control_plan.csv", "characteristics.csv", "fai_form.html", "fai_form.md", "quality_plan.json")
Format = Literal["json", "md", "csv", "characteristics_csv", "fai_html", "fai_md"]


class QualityChoice(Base):
    """Accepted quality-plan choices (volume, reclassifications, acceptance) for an upload or design. Append-only: the newest row
    for a target is the current one; older rows are the history (who / when)."""
    __tablename__ = "quality_choices"
    id: Mapped[int] = mapped_column(primary_key=True)
    target_kind: Mapped[str] = mapped_column(String(10), index=True)
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class QualityChoicesIn(BaseModel):
    volume_per_month: Optional[float] = Field(None, gt=0, le=10_000_000, description="aircraft per month used for lot sizes and sampling")
    class_overrides: dict[str, Literal["critical", "major", "minor"]] = Field(default_factory=dict,
                                                                             description="characteristic key (part|kind|n) -> classification")
    accepted: bool = Field(False, description="the plan is accepted for production use")
    note: str = Field("", max_length=1000)
    updated_by: str = Field(min_length=1, max_length=100)


def stored_choices(s, kind: str, tid: int) -> Optional[dict]:
    c = (s.query(QualityChoice).filter(QualityChoice.target_kind == kind, QualityChoice.target_id == tid)
         .order_by(QualityChoice.id.desc()).first())
    return None if c is None else {**c.data, "by": c.created_by, "at": c.created_at.isoformat()}


def qparts_from(kind: str, obj, plan: dict, rs) -> tuple[list[QPart], list[str]]:
    """QPart per part: chosen DFM process and geometry from the production plan; features / mass / purchased flag from the
    stored part. Upload bodies with a confirmed process_family use the mapped DFM process (QLT-TOL-001)."""
    from dronecad.mass.rollup import PartMassInput, part_mass
    rows = {r["part_no"]: r for r in plan["parts"]}
    notes: list[str] = []
    out: list[QPart] = []
    fam_map = {fp.process_family: fp.dfm_process for fp in rs.quality.tolerance_model.process_family_processes} if rs.quality else {}
    for p in obj.parts:
        r = rows.get(p.part_no) or {}
        hw = r.get("category") == "purchased_hardware"
        proc = r.get("chosen_process")
        if kind == "design":
            purchased = bool(p.standard) or hw
            if p.standard and not hw:                           # a bought (standard) part keeps a purchased process when one is feasible
                buy = next((o["process"] for o in r.get("options") or [] if o.get("family") == "purchased" and o.get("status") != "infeasible"), None)
                if buy and buy != proc:
                    notes.append(f"{p.part_no}: standard (bought) part - tolerance of process {buy}, not the production plan's cheapest {proc}.")
                    proc = buy
            mass_g = None if p.mass_kg is None else p.mass_kg * 1000
            out.append(QPart(p.part_no, p.name, p.kind, int(r.get("qty") or p.qty or 1), p.material_id, purchased, p.bbox_mm, list(p.features or []),
                             mass_g, None if hw else proc, "", r.get("geometry"), "design"))
        else:
            fam = getattr(p, "process_family", None)
            if fam and fam in fam_map:
                if proc != fam_map[fam]:
                    notes.append(f"{p.part_no}: confirmed process family '{fam}' -> tolerance of process {fam_map[fam]} "
                                 f"(the production plan's cheapest process is {proc or 'none'}).")
                proc = fam_map[fam]
            n = part_mass(PartMassInput(p.part_no, p.name, p.volume_m3, tuple(p.centroid_m) if p.centroid_m else None, p.material_id,
                                        p.volume_trusted), rs)
            purchased = hw or fam == "purchased" or p.part_class == "hardware"
            geo = r.get("geometry")
            if r.get("category") == "not_costed" and geo:     # open surface / invalid body: a ray 'wall' through it is meaningless
                geo = {**geo, "wall": {}}
                notes.append(f"{p.part_no}: {r.get('reason')} - no wall-thickness characteristic is planned for it.")
            out.append(QPart(p.part_no, p.name, p.part_class, int(r.get("qty") or 1), p.material_id, purchased, p.bbox_mm, [],
                             None if n.mass_kg is None else n.mass_kg * 1000,
                             None if (hw and proc is None) else proc, "", geo, "upload"))
    return out, notes


def write_package_files(pkg: Path, plan: Optional[dict], title: str, error: Optional[dict] = None) -> bool:
    """The quality files in a design package (idempotent) and their manifest hashes. A plan that cannot be computed is written
    as such (code, message, hint), never hidden. Returns False when there is no package."""
    from dronecad.quality.report import characteristics_csv, control_csv, fai_html, fai_markdown, plan_markdown
    if not pkg.exists():
        return False
    if plan is not None:
        (pkg / "inspection_plan.md").write_text(plan_markdown(plan, title), encoding="utf-8")
        (pkg / "control_plan.csv").write_text(control_csv(plan), encoding="utf-8")
        (pkg / "characteristics.csv").write_text(characteristics_csv(plan), encoding="utf-8")
        (pkg / "fai_form.html").write_text(fai_html(plan, title), encoding="utf-8")
        (pkg / "fai_form.md").write_text(fai_markdown(plan, title), encoding="utf-8")
        (pkg / "quality_plan.json").write_text(json.dumps(plan, indent=1, sort_keys=True), encoding="utf-8")
    else:
        (pkg / "inspection_plan.md").write_text(f"# Inspection and quality plan - {title}\n\n**NOT COMPUTED** - {error['code']}: {error['message']} "
                                                f"{error.get('hint', '')}\n\n{DISCLAIMER}\n", encoding="utf-8")
        (pkg / "quality_plan.json").write_text(json.dumps({"error": error}, indent=1, sort_keys=True), encoding="utf-8")
        for n in ("control_plan.csv", "characteristics.csv", "fai_form.html", "fai_form.md"):
            (pkg / n).unlink(missing_ok=True)
    mf = pkg / "manifest.json"
    if mf.exists():
        man = json.loads(mf.read_text(encoding="utf-8"))
        files = man.setdefault("files", {})
        for n in PACKAGE_FILES:
            if (pkg / n).exists():
                files[n] = hashlib.sha256((pkg / n).read_bytes()).hexdigest()
            else:
                files.pop(n, None)
        mf.write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")
    return True


def install_quality(app, *, rules, db, get_upload, get_design, production_or_http, ProductionQuery, balance_or_http) -> None:
    """Register the quality routes and app.state.quality_package (used by the design package export)."""
    sm = app.state.sm
    Base.metadata.create_all(sm.kw["bind"], tables=[QualityChoice.__table__])

    @progress.tracked("quality", kind_arg="kind", id_arg="obj", obj_arg=True)
    def compute(s, kind: str, obj, vpm: Optional[float]) -> dict:
        rs = rules.active
        if rs.quality is None:
            raise HTTPException(409, f"QUALITY_RULES_MISSING: rule set {rs.ruleset_id} has no quality.yaml. Hint: add config/rules/quality.yaml "
                                     "(shipped with DroneCAD) through the rule approval flow.")
        ch = stored_choices(s, kind, obj.id)
        if vpm is None and ch and ch.get("volume_per_month"):
            vpm = float(ch["volume_per_month"])
        try:
            plan, _ = production_or_http(s, kind, obj, ProductionQuery(volume_per_month=vpm))
        except HTTPException as e:
            raise HTTPException(e.status_code, f"{e.detail} (the quality plan takes each part's process and tolerance from the production plan)")
        vpm = float(plan["volume"]["aircraft_per_month"])
        progress.stage("Deriving inspection characteristics from the production plan")
        parts, notes = qparts_from(kind, obj, plan, rs)
        cnc_rows = app.state.cnc_rows(s, kind, obj) if getattr(app.state, "cnc_rows", None) else {}     # machined parts (cnc_service.py)
        for p in parts:
            r = cnc_rows.get(p.part_no)
            if r is not None:
                p.machining = {"machine": r["machine"]["id"], "class": r["class"], "critical_features": r["critical_features"],
                               "achievable_tolerance_mm": r["machine"]["achievable_tolerance_mm"]}
        balance, bnote = None, None
        if kind == "design":
            try:
                balance = balance_or_http(s, obj)
            except HTTPException as e:
                bnote = str(e.detail)
        contacts = []
        if kind == "upload" and rs.dfm is not None:
            from dronecad.dfm.plan import contacts as _contacts
            sp = sorted(parts, key=lambda p: p.part_no)
            idx = [i for i, p in enumerate(sp) if not p.purchased]
            sub = [sp[i] for i in idx]
            contacts = [(idx[a], idx[b]) for a, b in _contacts(sub, rs.dfm.assembly.contact_gap_mm)]
        title = f"{kind} {obj.id}" + (f" ({obj.filename})" if kind == "upload" else f" (v{obj.number})")
        summary = (obj.summary or {}) if kind == "design" else {}
        if kind == "design" and obj.ruleset_id and obj.ruleset_id != rs.ruleset_id:
            notes.append(f"The design was generated with rule set {obj.ruleset_id}; the quality plan uses the active rule set {rs.ruleset_id}.")
        progress.stage("Building the inspection and control plan")
        try:
            q = quality_plan(QualityInput(parts, vpm, {"kind": kind, "id": obj.id, "title": title}, summary, balance, bnote, contacts, ch,
                                          notes + list(plan.get("notes") or [])), rs)
        except QualityError as e:
            raise HTTPException(409 if e.code.endswith("_MISSING") else 422, f"{e.code}: {e.message} Hint: {e.hint}".strip())
        q["production_link"] = {"aircraft_per_month": vpm, "ruleset_id": plan.get("ruleset_id"),
                                "chosen_process": {r["part_no"]: r.get("chosen_process") for r in plan["parts"]}}
        return q

    def get(kind, obj, s, vpm, fmt):
        from dronecad.quality.report import characteristics_csv, control_csv, fai_html, fai_markdown, plan_markdown
        if vpm is not None and not (0 < vpm <= 10_000_000):
            raise HTTPException(422, "BAD_VOLUME: volume_per_month must be > 0 and <= 10,000,000 aircraft per month.")
        q = compute(s, kind, obj, vpm)
        if fmt == "json":
            return q
        title = q["target"]["title"]
        name = f"{kind}-{obj.id}"
        body, mt, fn = {"md": (lambda: plan_markdown(q, title), "text/markdown", f"inspection_plan-{name}.md"),
                        "csv": (lambda: control_csv(q), "text/csv", f"control_plan-{name}.csv"),
                        "characteristics_csv": (lambda: characteristics_csv(q), "text/csv", f"characteristics-{name}.csv"),
                        "fai_html": (lambda: fai_html(q, title), "text/html", f"fai_form-{name}.html"),
                        "fai_md": (lambda: fai_markdown(q, title), "text/markdown", f"fai_form-{name}.md")}[fmt]
        return Response(body(), media_type=mt, headers={"Content-Disposition": f'attachment; filename="{fn}"'})

    def save(s, kind, obj, body: QualityChoicesIn):
        import re
        if kind == "design" and getattr(obj, "state", "DRAFT") in ("APPROVED", "RELEASED", "SUPERSEDED", "WITHDRAWN"):
            raise HTTPException(409, f"QUALITY_CHOICES_LOCKED: design {obj.id} is {obj.state}; its documents are approved. Create a new design "
                                     "version to change the quality plan.")
        bad = [k for k in body.class_overrides if not re.fullmatch(r"[^|]{1,60}\|[a-z_]{2,40}\|[0-9]{1,4}", k)]
        if bad:
            raise HTTPException(422, f"BAD_CHARACTERISTIC_KEY: {bad[:3]} are not characteristic keys (part|kind|n, as listed in the plan).")
        data = body.model_dump(exclude={"updated_by"})
        s.add(QualityChoice(target_kind=kind, target_id=obj.id, data=data, created_by=body.updated_by.strip()))
        s.commit()
        hist = [{"by": c.created_by, "at": c.created_at.isoformat(), **c.data} for c in
                s.query(QualityChoice).filter(QualityChoice.target_kind == kind, QualityChoice.target_id == obj.id)
                .order_by(QualityChoice.id.desc()).limit(20)]
        return {"current": hist[0], "history": hist}

    @app.get("/api/uploads/{uid}/quality")
    def upload_quality(uid: int, volume_per_month: Optional[float] = None, format: Format = "json", s=Depends(db)):
        """Key characteristics, tolerance stacks, sampling / SPC / control plan, incoming, tooling, weigh-and-balance and QC checkpoints for a
        confirmed upload (e.g. a multi-body assembly). Rule-checked planning only."""
        s.expire_all()
        return get("upload", get_upload(s, uid), s, volume_per_month, format)

    @app.get("/api/designs/{did}/quality")
    def design_quality(did: int, volume_per_month: Optional[float] = None, format: Format = "json", s=Depends(db)):
        s.expire_all()
        return get("design", get_design(s, did), s, volume_per_month, format)

    @app.post("/api/uploads/{uid}/quality/choices", status_code=201)
    def upload_quality_choices(uid: int, body: QualityChoicesIn, s=Depends(db)):
        """Store the accepted volume, reclassifications and acceptance with who and when (append-only history)."""
        return save(s, "upload", get_upload(s, uid), body)

    @app.post("/api/designs/{did}/quality/choices", status_code=201)
    def design_quality_choices(did: int, body: QualityChoicesIn, s=Depends(db)):
        return save(s, "design", get_design(s, did), body)

    def package(s, d, pkg: Path) -> None:
        title = f"design v{d.number}"
        try:
            write_package_files(pkg, compute(s, "design", d, None), title)
        except HTTPException as e:
            write_package_files(pkg, None, title, error={"code": "QUALITY_PLAN_NOT_RUN", "message": str(e.detail), "hint": ""})

    app.state.quality_package = package
