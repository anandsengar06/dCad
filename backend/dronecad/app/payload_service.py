"""Swappable payload mode: the project's own payload interface and options, and the swap CG check (docs/PAYLOAD_SWAP.md).

Tables (new, created by create_all; no ALTER): `payload_interfaces_user` (one definition per project) and `payload_options` (named
payloads of that interface). Endpoints:
  GET/PUT/DELETE /api/projects/{pid}/payload-interface      the user's interface (DELETE also removes its options)
  PUT            /api/projects/{pid}/payload-options        replace the named options
  DELETE         /api/projects/{pid}/payload-options/{name}
  POST           /api/designs/{did}/payload/swap-check      check-only; body may carry an unsaved interface / options
  POST           /api/uploads/{uid}/payload/swap-check      same for the upload's latest READY design (assemblies), check-only
  GET            /api/designs/{did}/payload/swap-report     stored definition -> json | md | csv
Nothing here moves a part or changes a stored mass. Installed by ONE call in main.py: install_payload(...).
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Optional

from fastapi import Body, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from dronecad.payload import DEFAULT_PAYLOAD_RANGE_KG, DEFAULT_UAV_CLASS_KG, PayloadError, parse_interface, parse_options, swap_check
from dronecad.rules.cr_common import CrRuleError, require_rules

from .access import current
from .db import Base, Design, Project, Upload, now


class PayloadInterfaceUser(Base):
    """The user's own payload interface of a project (the definition is validated JSON, see dronecad.payload.interface)."""
    __tablename__ = "payload_interfaces_user"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), unique=True, index=True)
    definition: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PayloadOption(Base):
    """One named payload option (mass, CG offset, envelope) of a project's interface."""
    __tablename__ = "payload_options"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_payload_option_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    position: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[dict] = mapped_column(JSON)
    updated_by: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


def http(e: Exception) -> HTTPException:
    if isinstance(e, (PayloadError, CrRuleError)):
        return HTTPException(e.status, f"{e.code}: {e.message}" + (f" Hint: {e.hint}" if e.hint else ""))
    raise e


def _who(request: Request, body: dict | None) -> str:
    p = current(request)
    if p is not None and not p.anonymous:
        return p.username
    return str((body or {}).get("updated_by") or "").strip()[:100]


def _rule_pair(rs):
    pif = getattr(rs, "payload_interfaces", None)
    cf = getattr(rs, "connectors", None)
    return None if pif is None or cf is None else (pif, cf)


def install_payload(app, st, sm, rules, db, get_design, get_upload, balance_fn):
    """balance_fn(session, design) -> the design balance report dict (raises HTTPException when not READY)."""
    Base.metadata.create_all(sm.kw["bind"], tables=[PayloadInterfaceUser.__table__, PayloadOption.__table__])

    def project_or_404(s, pid: int) -> Project:
        p = s.get(Project, pid)
        if not p:
            raise HTTPException(404, "project not found")
        return p

    def stored(s, pid: int):
        row = s.query(PayloadInterfaceUser).filter(PayloadInterfaceUser.project_id == pid).first()
        opts = s.query(PayloadOption).filter(PayloadOption.project_id == pid).order_by(PayloadOption.position, PayloadOption.id).all()
        return row, opts

    def defaults(rs) -> dict:
        pb = getattr(rs, "payload_bays", None)
        ui = pb.ui_defaults.model_dump() if pb is not None else {}
        return {"payload_mass_range_kg": list(ui.get("payload_mass_range_kg") or DEFAULT_PAYLOAD_RANGE_KG),
                "uav_class_mass_range_kg": list(ui.get("uav_class_mass_range_kg") or DEFAULT_UAV_CLASS_KG),
                "batteries_swappable": bool(ui.get("batteries_swappable", True)),
                "note": "Editable initial values of the form, not rules: no check enforces them."}

    def view(s, p: Project) -> dict:
        rs = rules.active
        row, opts = stored(s, p.id)
        pair = _rule_pair(rs)
        out = {"project_id": p.id, "interface": None, "options": [], "defaults": defaults(rs), "ruleset_id": rs.ruleset_id,
               "disclaimer": "The interface is your own definition; protocol and bus tags are metadata only. Not a structural, thermal, EMI or airworthiness analysis."}
        if row is not None:
            out["interface"] = {**row.definition, "revision": row.revision, "updated_by": row.updated_by, "updated_at": row.updated_at.isoformat()}
            out["options"] = [o.data for o in opts]
        if pair is None:
            out["rules_error"] = {"code": "PAYLOAD_INTERFACES_RULES_MISSING" if getattr(rs, "payload_interfaces", None) is None else "CONNECTORS_RULES_MISSING",
                                  "message": f"Rule set {rs.ruleset_id} lacks payload_interfaces.yaml or connectors.yaml, so the swap check and the catalogue lists are unavailable.",
                                  "hint": "Add the files through the rule approval flow (placeholder copies ship with DroneCAD)."}
            out.update(templates=[], mounting_kinds=[], connectors=[])
        else:
            pif, cf = pair
            out["templates"] = [{"id": i.id, "rule_id": i.rule_id, "display_name": i.display_name, "mass_range_kg": [i.mass_min_g / 1000, i.mass_max_g / 1000],
                                 "mounting_pattern": i.mounting_pattern.model_dump(), "connector_slots": [c.model_dump() for c in i.connector_slots],
                                 "envelope_mm": i.envelope_mm.model_dump(), "protocol_tag": i.protocol_tag, "bus_tag": i.bus_tag} for i in pif.interfaces]
            out["mounting_kinds"] = [{"id": k.id, "label": k.label} for k in pif.definition.mounting_pattern_kinds if k.enabled]
            out["connectors"] = [{"id": c.id, "rule_id": c.rule_id, "use": c.use, "family": c.family, "current_rating_a": c.current_rating_a if c.rating_known else None,
                                  "footprint_known": c.footprint_known, "verified": c.verified, "blind_mate": c.blind_mate} for c in cf.connectors]
            out["policy"] = {"swap": pif.swap.model_dump(), "ballast": pif.ballast.model_dump(), "compatibility": pif.compatibility.model_dump()}
        return out

    @app.get("/api/projects/{pid}/payload-interface")
    def get_payload_interface(pid: int, s=Depends(db)):
        """The project's payload interface and options, the editable defaults, the rule templates and the connector catalogue."""
        s.expire_all()
        return view(s, project_or_404(s, pid))

    @app.put("/api/projects/{pid}/payload-interface")
    def put_payload_interface(pid: int, request: Request, body: dict = Body(...), s=Depends(db)):
        """Create or replace the project's own payload interface (validated loudly: 422 CODE: message Hint). Existing options are kept
        unless they no longer validate against the new interface (then the request is refused and nothing is saved)."""
        p = project_or_404(s, pid)
        who = _who(request, body)
        raw = {k: v for k, v in body.items() if k != "updated_by"}
        try:
            pair = _rule_pair(rules.active)
            if pair is None:
                require_rules(rules.active, "payload_interfaces"); require_rules(rules.active, "connectors")
            iface = parse_interface(raw, pair)
            row, opts = stored(s, pid)
            for o in opts:
                parse_options([o.data], iface, pair)
        except (PayloadError, CrRuleError) as e:
            raise http(e)
        if row is None:
            s.add(PayloadInterfaceUser(project_id=pid, definition=iface, revision=1, updated_by=who, updated_at=now()))
        else:
            row.definition, row.revision, row.updated_by, row.updated_at = iface, row.revision + 1, who, now()
        s.commit()
        return view(s, p)

    @app.delete("/api/projects/{pid}/payload-interface")
    def delete_payload_interface(pid: int, s=Depends(db)):
        """Remove the interface AND its options. Idempotent. Designs and stored masses are untouched."""
        p = project_or_404(s, pid)
        s.query(PayloadOption).filter(PayloadOption.project_id == pid).delete()
        s.query(PayloadInterfaceUser).filter(PayloadInterfaceUser.project_id == pid).delete()
        s.commit()
        return view(s, p)

    @app.put("/api/projects/{pid}/payload-options")
    def put_payload_options(pid: int, request: Request, body: dict = Body(...), s=Depends(db)):
        """Replace the named payload options: {options: [{name, mass_kg, cg_offset_mm?, envelope_mm?, current_a?}]}."""
        p = project_or_404(s, pid)
        row, _ = stored(s, pid)
        if row is None:
            raise HTTPException(409, "PAYLOAD_INTERFACE_MISSING: this project has no payload interface yet. Hint: Define the interface first (PUT payload-interface); options belong to it.")
        who = _who(request, body)
        try:
            opts = parse_options(body.get("options"), row.definition, _rule_pair(rules.active))
        except PayloadError as e:
            raise http(e)
        s.query(PayloadOption).filter(PayloadOption.project_id == pid).delete()
        for i, o in enumerate(opts):
            s.add(PayloadOption(project_id=pid, name=o["name"], position=i, data=o, updated_by=who, updated_at=now()))
        s.commit()
        return view(s, p)

    @app.delete("/api/projects/{pid}/payload-options/{name}")
    def delete_payload_option(pid: int, name: str, s=Depends(db)):
        p = project_or_404(s, pid)
        n = s.query(PayloadOption).filter(PayloadOption.project_id == pid, PayloadOption.name == name).delete()
        if not n:
            raise HTTPException(404, f"PAYLOAD_OPTION_NOT_FOUND: no option named '{name}' in this project. Hint: Names are case-sensitive; see GET payload-interface.")
        s.commit()
        return view(s, p)

    # ------------------------------------------------------------------ the check
    def run_check(s, d: Design, body: dict) -> dict:
        extra = sorted(set(body) - {"interface", "options", "require_footprints", "battery_point_mass"})
        if extra:
            raise HTTPException(422, f"PAYLOAD_FIELD_UNKNOWN: Unknown field(s) in the swap-check request: {', '.join(extra)}. Hint: Allowed: interface, options, require_footprints, battery_point_mass.")
        rs = rules.active
        try:
            require_rules(rs, "payload_interfaces"); require_rules(rs, "payload_bays"); require_rules(rs, "connectors")
            pair = _rule_pair(rs)
            row, opts = stored(s, d.project_id)
            if body.get("interface") is not None:
                iface = parse_interface(body["interface"], pair)
                options = parse_options(body.get("options") or [], iface, pair)
            elif row is not None:
                iface = row.definition
                options = parse_options(body["options"], iface, pair) if body.get("options") is not None else [o.data for o in opts]
            else:
                raise PayloadError("PAYLOAD_INTERFACE_MISSING", f"Project {d.project_id} has no payload interface and none was sent.",
                                   "Define the interface (Payload swap page, or PUT /api/projects/{pid}/payload-interface), or send {interface, options} in the request.", 409)
            rf = body.get("require_footprints", False)
            if not isinstance(rf, bool):
                raise PayloadError("PAYLOAD_VALUE_INVALID", "require_footprints must be true or false.", "Use a boolean.")
            bal = balance_fn(s, d)
            rep = swap_check(bal, iface, options, rs, require_footprints=rf, battery_point_mass=body.get("battery_point_mass"))
        except (PayloadError, CrRuleError) as e:
            raise http(e)
        rep.update({"design_id": d.id, "project_id": d.project_id, "ruleset_id": rs.ruleset_id, "placeholder_rules": [f for f in ("payload_interfaces.yaml", "payload_bays.yaml", "connectors.yaml", "balance.yaml") if f in rs.placeholder_files],
                    "interface": iface, "options": options, "check_only": True,
                    "applied": "Nothing was moved or saved: this is a check. Point masses and geometry are unchanged."})
        return rep

    @app.post("/api/designs/{did}/payload/swap-check")
    def design_swap_check(did: int, body: dict = Body(default_factory=dict), s=Depends(db)):
        """Swap CG check at the lightest and heaviest payload and at each named option. Check-only (nothing is saved or moved)."""
        s.expire_all()
        return run_check(s, get_design(s, did), body)

    @app.post("/api/uploads/{uid}/payload/swap-check")
    def upload_swap_check(uid: int, body: dict = Body(default_factory=dict), s=Depends(db)):
        """Same check for an upload (assembly or part): uses its newest READY design for the balance state. Check-only."""
        s.expire_all()
        get_upload(s, uid)
        d = s.query(Design).filter(Design.upload_id == uid, Design.status == "READY").order_by(Design.id.desc()).first()
        if d is None:
            raise HTTPException(409, f"PAYLOAD_NO_READY_DESIGN: upload {uid} has no READY design, so there is no balance state to check. Hint: Generate a design from the upload first.")
        return run_check(s, d, body)

    @app.get("/api/designs/{did}/payload/swap-report")
    def design_swap_report(did: int, format: str = Query("json", pattern="^(json|md|csv)$"), s=Depends(db)):
        s.expire_all()
        rep = run_check(s, get_design(s, did), {})
        if format == "json":
            return rep
        if format == "csv":
            out = io.StringIO()
            w = csv.writer(out, lineterminator="\n")
            w.writerow(["case", "kind", "payload_g", "total_mass_g", "cg_x_mm", "cg_pct_mac", "verdict", "checks (rule ids)"])
            for t in rep["table"]:
                w.writerow([t["case"], t["kind"], t["mass_g"], t["total_mass_g"], t["cg_mm"][0], t["cg_pct_mac"], t["verdict"],
                            "; ".join(f"{k}={v['status']} ({v['rule_id']})" for k, v in t["checks"].items())])
            return PlainTextResponse(out.getvalue(), media_type="text/csv")
        return PlainTextResponse(report_md(rep), media_type="text/markdown")


def report_md(rep: dict) -> str:
    L = [f"# Payload swap check, design {rep.get('design_id')}", "", f"Verdict: **{rep['verdict']}**  (input hash `{rep['input_hash'][:16]}`)", "", rep["disclaimer"], "",
         "| Case | Payload g | Total g | CG x mm | CG % MAC | Verdict | Rule ids |", "|---|---|---|---|---|---|---|"]
    for t in rep["table"]:
        L.append(f"| {t['case']} | {t['mass_g']} | {t['total_mass_g']} | {t['cg_mm'][0]} | {t['cg_pct_mac']} | {t['verdict']} | {', '.join(t['rule_ids'])} |")
    L += ["", "## Findings", ""]
    for f in rep["findings"]:
        L.append(f"- **{f['status']}** [{f['rule_id']}] {f['message']}" + (f" (case: {f['case']})" if f.get("case") else ""))
    return "\n".join(L) + "\n"
