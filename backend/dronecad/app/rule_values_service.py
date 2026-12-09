"""Fill in real rule values: the guided path from PLACEHOLDER example values to RELEASED rule files.

Every value edit is a PROPOSAL stored in `rule_value_changes`; nothing touches the rule files until a second person (not the
author) approves it. Approval reuses the rule store's own gate (RuleSetManager.propose -> approve -> activate): the same
schema + model + cross-file validation the loader uses, the distinct-approver check, the atomic write, the snapshot and the
rule-store audit log. On top of that it writes a hash-chained audit entry, bumps meta.file_version and records, per value,
the source the engineer gave, who proposed it, who approved it and when (meta.value_confirmations). The rule set id changes
with every approved change, so designs record which set they used.

Setting meta.status RELEASED is a separate change of its own (kind 'release'), allowed only when every value of that file is
confirmed, and approved by a second person like any other change. Authentication off (DRONECAD_AUTH=off) cannot attribute
changes to people, so submitting and deciding are refused there, exactly like the design release sign-off; previews work.

Nothing here suggests a value: the engineer types the value AND its source. Rule-checked only: not a structural analysis or
an airworthiness certification.
"""
from __future__ import annotations

import threading
from collections import Counter
from datetime import datetime, timezone
from typing import Optional, Union

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import JSON, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from dronecad.rules.errors import RuleValidationError
from dronecad.rules.loader import kind_of
from dronecad.rules.manager import ApprovalError
from dronecad.rules.values import (PLACEHOLDER, RuleValueError, bump, catalogue, confirmations, is_confirmed, number_token,
                                   rewrite, same_value)

from . import audit
from .access import current, http_error
from .db import Base, Design, now
from .release import same_person

DISCLAIMER = ("Rule-checked only: DroneCAD checks designs against these rule values. It is not a structural analysis and not an "
              "airworthiness certification. Enter only values you can source (datasheet, test report, drawing, calculation).")
MIN_SOURCE = 5
MIN_COMMENT = 3
RELEASE_HEADER = ("# RELEASED RULE VALUES: every value below was entered with its source and approved by a second person "
                  "(see meta.value_confirmations).")
_LOCK = threading.Lock()


class RuleValueChange(Base):
    """One proposed change of one rule file: new values with their sources (kind 'values') or the release of the file (kind 'release')."""
    __tablename__ = "rule_value_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))                               # values | release
    file: Mapped[str] = mapped_column(String(200), index=True)
    status: Mapped[str] = mapped_column(String(12), default="PENDING")          # PENDING | APPLIED | REJECTED | WITHDRAWN
    edits: Mapped[list] = mapped_column(JSON, default=list)                     # [{rule_id, field, old, new, unit, source}]
    reason: Mapped[str] = mapped_column(Text, default="")
    author: Mapped[str] = mapped_column(String(100))
    author_role: Mapped[str] = mapped_column(String(40), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    base_ruleset_id: Mapped[str] = mapped_column(String(40))
    base_file_version: Mapped[str] = mapped_column(String(20))
    preview: Mapped[dict] = mapped_column(JSON, default=dict)                   # validation result and impact at submission
    decided_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    applied_ruleset_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    applied_file_version: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    @property
    def change_id(self) -> str:
        return f"RVC-{self.id}"


class EditIn(BaseModel):
    rule_id: str = Field(min_length=1, max_length=60)
    field: str = Field(min_length=1, max_length=200)
    value: Union[str, int, float] = Field(description="the real value, in the unit shown for the field")
    source: str = Field("", max_length=1000, description="datasheet, test report, drawing or calculation the value comes from")


class ValuesIn(BaseModel):
    file: str = Field(min_length=1, max_length=200)
    edits: list[EditIn] = Field(min_length=1, max_length=400)
    reason: str = Field("", max_length=2000)


class ReleaseIn(BaseModel):
    file: str = Field(min_length=1, max_length=200)
    reason: str = Field("", max_length=2000)


class DecideIn(BaseModel):
    comment: str = Field("", max_length=2000)


def _iso(t: datetime | None) -> str | None:
    if t is None:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).isoformat()


ISSUE_CODES = {"yaml": "RULE_YAML_INVALID", "schema": "RULE_SCHEMA_INVALID", "model": "RULE_MODEL_INVALID",
               "crossref": "RULE_CROSSREF_INVALID", "units": "RULE_UNITS_INVALID"}


def issue_out(i: dict) -> dict:
    """A loader ValidationIssue (as dict) as CODE + message + hint."""
    kind = kind_of(i["file"]) or "the"
    hint = {
        "schema": f"The number is outside the allowed range or of the wrong type in config/schemas/{kind}.schema.yaml. Check the value and the unit shown next to it.",
        "model": "A rule between fields is broken (for example a minimum above a maximum). Change the related value in the same change, or correct this one.",
        "crossref": "Another rule file disagrees with this value. Check the rule named here; change the other file first (its own approved change) if it is the one that is wrong.",
        "yaml": "The file could not be read after the change. Report this: values are written as plain numbers.",
    }.get(i["source"], "Correct the value and preview again.")
    where = f"{i['file']}" + (f":{i['line']}" if i.get("line") else "") + (f" at '{i['path']}'" if i.get("path") else "") + \
            (f" [{i['rule_id']}]" if i.get("rule_id") else "")
    return {"code": ISSUE_CODES.get(i["source"], "RULE_INVALID"), "message": f"{where}: {i['message']}", "hint": hint,
            "severity": i.get("severity", "ERROR"), "file": i["file"], "path": i.get("path", ""), "line": i.get("line"),
            "rule_id": i.get("rule_id")}


class RuleValuesService:
    def __init__(self, sm, rules, access):
        self.sm, self.rules, self.access = sm, rules, access
        self._cat: tuple[str, dict] = ("", {})

    # ------------------------------------------------------------------ catalogue (cached per rule set)
    def cat(self) -> dict:
        rs = self.rules.active
        if self._cat[0] != rs.ruleset_id:
            self._cat = (rs.ruleset_id, {rel: catalogue(rel, txt) for rel, txt in sorted(rs.texts.items())})
        return self._cat[1]

    def file_or_404(self, rel: str):
        rs = self.rules.active
        if rel not in rs.texts:
            raise http_error(404, "RULE_FILE_UNKNOWN", f"'{rel}' is not a file of the active rule set {rs.ruleset_id}.",
                             "Pick a file from the list on the Rule values page (GET /api/rules/values).")
        return rs

    def counts(self, rel: str) -> tuple[int, int, int]:
        rs = self.rules.active
        conf = confirmations(rs.data[rel])
        vals = self.cat()[rel]
        done = sum(1 for v in vals if is_confirmed(v, conf))
        return len(vals), done, sum(1 for v in vals if v.value == PLACEHOLDER)

    def file_info(self, s, rel: str) -> dict:
        rs = self.rules.active
        meta = rs.data[rel]["meta"]
        total, done, ph = self.counts(rel)
        pend = s.query(RuleValueChange).filter(RuleValueChange.file == rel, RuleValueChange.status == "PENDING").count()
        return {"file": rel, "status": meta["status"], "file_version": meta["file_version"], "description": meta["description"],
                "total": total, "confirmed": done, "placeholders_left": ph, "pending_changes": pend,
                "release": self.release_check(s, rel, quiet=True)}

    def release_check(self, s, rel: str, quiet: bool = False) -> dict:
        rs = self.rules.active
        meta = rs.data[rel]["meta"]
        total, done, _ = self.counts(rel)
        why = None
        if meta["status"] == "RELEASED":
            why = ("RULE_FILE_ALREADY_RELEASED", f"{rel} is already RELEASED.", "Nothing to do. Value changes still go through approval.")
        elif done < total:
            why = ("RULE_VALUES_NOT_ALL_CONFIRMED", f"{total - done} of {total} values of {rel} are not confirmed yet.",
                   "Enter each remaining value with its source and get each change approved; then release the file.")
        elif s.query(RuleValueChange).filter(RuleValueChange.file == rel, RuleValueChange.status == "PENDING").count():
            why = ("RULE_CHANGE_PENDING", f"{rel} has a change waiting for approval.", "Approve, reject or withdraw it first.")
        if why and not quiet:
            raise http_error(409, *why)
        return {"allowed": why is None, "code": why[0] if why else None, "reason": f"{why[0]}: {why[1]} Hint: {why[2]}" if why else ""}

    # ------------------------------------------------------------------ people
    def identity(self, p, what: str):
        if p is None:
            raise http_error(401, "AUTH_REQUIRED", f"sign in to {what}.", "Sign in.")
        if p.anonymous:
            raise http_error(403, "RULE_VALUES_NEED_IDENTITY", f"rule value changes record named people and need a second person "
                             f"to approve, so you cannot {what} while authentication is off (DRONECAD_AUTH=off).",
                             "Run the server with DRONECAD_AUTH=on (or local on the desktop) and sign in. Previews work without it.")
        if "edit_rules" not in p.permissions:
            raise http_error(403, "PERMISSION_DENIED", f"'{p.username}' (role '{p.role}') lacks the 'edit_rules' permission.",
                             "Ask an administrator for a role with 'edit_rules' (rule_admin or admin in roles.yaml).")

    def you(self, p) -> dict:
        try:
            self.identity(p, "propose or approve rule values")
            return {"can_submit": True, "can_approve": True, "reason": "", "username": p.username}
        except HTTPException as e:
            return {"can_submit": False, "can_approve": False, "reason": str(e.detail), "username": p.username if p else None}

    def can(self, p, ch: RuleValueChange, action: str) -> dict:
        try:
            self.identity(p, f"{action} a rule value change")
            if ch.status != "PENDING":
                raise http_error(409, "RULE_CHANGE_NOT_PENDING", f"{ch.change_id} is {ch.status}.", "Refresh the page.")
            mine = same_person(p, ch.author)
            if action in ("approve", "reject") and mine:
                raise http_error(403, "SEPARATION_OF_DUTIES", f"'{p.username}' proposed {ch.change_id} and cannot {action} it.",
                                 "A second person with the edit_rules permission must decide. You can withdraw your own change.")
            if action == "withdraw" and not mine:
                raise http_error(403, "WITHDRAW_NOT_ALLOWED", f"only the author ({ch.author}) can withdraw {ch.change_id}.",
                                 "Reject it with a comment instead.")
            return {"allowed": True, "reason": ""}
        except HTTPException as e:
            return {"allowed": False, "reason": str(e.detail)}

    # ------------------------------------------------------------------ edits -> text
    def normalise(self, s, rel: str, edits: list[EditIn], *, exclude_change: int | None = None) -> tuple[list[dict], list[dict]]:
        """(normalised edits, issues). Issues are CODE + message + hint per value."""
        rs = self.rules.active
        vals = {(v.rule_id, v.field): v for v in self.cat()[rel]}
        pending = {}
        q = s.query(RuleValueChange).filter(RuleValueChange.file == rel, RuleValueChange.status == "PENDING")
        for ch in q:
            if ch.id != exclude_change:
                for e in ch.edits:
                    pending[(e["rule_id"], e["field"])] = ch.change_id
        out, issues, seen = [], [], set()
        for e in edits:
            key = (e.rule_id.strip(), e.field.strip())
            where = f"{rel} {key[0]} {key[1]}"
            v = vals.get(key)
            if v is None:
                issues.append({"code": "RULE_VALUE_UNKNOWN", "message": f"{where}: no such value in the active rule set {rs.ruleset_id}.",
                               "hint": "Reload the page; only listed values can be changed here.", "rule_id": key[0], "field": key[1]})
                continue
            if key in seen:
                issues.append({"code": "RULE_VALUE_DUPLICATE", "message": f"{where}: entered twice in one change.", "hint": "Keep one entry.",
                               "rule_id": key[0], "field": key[1]})
                continue
            seen.add(key)
            if key in pending:
                issues.append({"code": "RULE_VALUE_ALREADY_PENDING", "message": f"{where}: {pending[key]} already changes this value and waits for approval.",
                               "hint": f"Approve, reject or withdraw {pending[key]} first.", "rule_id": key[0], "field": key[1]})
                continue
            try:
                tok = number_token(e.value)
            except RuleValueError as err:
                issues.append({"code": err.code, "message": f"{where}: {err.message}", "hint": err.hint, "rule_id": key[0], "field": key[1]})
                continue
            src = (e.source or "").strip()
            if len(src) < MIN_SOURCE:
                issues.append({"code": "RULE_VALUE_SOURCE_MISSING", "message": f"{where}: a source or justification is required (at least {MIN_SOURCE} characters).",
                               "hint": "Name the datasheet, test report, drawing or calculation, with its revision or date, e.g. 'Supplier datasheet XT60 rev 3, p.2'.",
                               "rule_id": key[0], "field": key[1]})
                continue
            out.append({"rule_id": key[0], "field": key[1], "old": v.value, "new": tok, "unit": v.unit, "source": src, "path": v.path})
        return out, issues

    def build_text(self, rel: str, kind: str, edits: list[dict], *, approver: str, when: str, change_id: str, author: str) -> str:
        rs = self.rules.active
        text = rs.texts[rel]
        meta = rs.data[rel]["meta"]
        if kind == "release":
            return rewrite(rel, text, [], [], file_version=bump(meta["file_version"], "release"), status="RELEASED", header_note=RELEASE_HEADER)
        confs = [{"rule": e["rule_id"], "field": e["field"], "value": e["new"], "unit": e["unit"], "source": e["source"],
                  "proposed_by": author, "approved_by": approver, "approved_at": when, "change_id": change_id} for e in edits]
        return rewrite(rel, text, [(e["rule_id"], e["field"], e["new"]) for e in edits], confs,
                       file_version=bump(meta["file_version"], "values"))

    def preview(self, rel: str, kind: str, edits: list[dict], author: str) -> dict:
        """Same validation as the loader (RuleSetManager.preview_edit) on the text approval would write, plus the impact on stored designs."""
        rs = self.rules.active
        try:
            text = self.build_text(rel, kind, edits, approver="(second person, on approval)", when=datetime.now(timezone.utc).isoformat(),
                                   change_id="RVC-new", author=author or "(you)")
        except RuleValueError as e:
            return {"valid": False, "issues": [e.to_dict()], "rule_changes": [], "affected_parts": None, "text_diff": "",
                    "base_ruleset_id": rs.ruleset_id, "candidate_ruleset_id": None}
        r = self.rules.preview_edit(rel, text)
        issues = [issue_out(i) for i in r["issues"] if i["severity"] == "ERROR" or (i["file"] == rel and i["path"] != "meta.status")]
        return {"valid": r["valid"], "issues": issues, "rule_changes": r["rule_changes"], "affected_parts": r["affected_parts"],
                "text_diff": r["text_diff"], "base_ruleset_id": rs.ruleset_id, "candidate_ruleset_id": r["candidate_ruleset_id"],
                "candidate_note": "Indicative: the final rule set id also includes the approver's name and date."}

    # ------------------------------------------------------------------ rows
    def change_dict(self, ch: RuleValueChange, p) -> dict:
        return {"id": ch.id, "change_id": ch.change_id, "kind": ch.kind, "file": ch.file, "status": ch.status, "edits": ch.edits,
                "reason": ch.reason, "author": ch.author, "created_at": _iso(ch.created_at), "base_ruleset_id": ch.base_ruleset_id,
                "base_file_version": ch.base_file_version, "preview": ch.preview, "decided_by": ch.decided_by, "decided_at": _iso(ch.decided_at),
                "decision_comment": ch.decision_comment, "applied_ruleset_id": ch.applied_ruleset_id, "applied_file_version": ch.applied_file_version,
                "you_can": {a: self.can(p, ch, a) for a in ("approve", "reject", "withdraw")}}

    def where_used(self, s) -> Counter:
        c: Counter = Counter()
        for d in s.query(Design).filter(Design.status == "READY"):
            ids = {f.get("rule_id") for f in (d.findings or []) if f.get("rule_id")}
            for part in d.parts:
                ids |= {f.get("rule_id") for f in (part.features or []) if f.get("rule_id")}
                if part.material_rule_id:
                    ids.add(part.material_rule_id)
            c.update(ids)
        return c


def install_rule_values(app, settings, sm, rules, access):
    svc = RuleValuesService(sm, rules, access)
    app.state.rule_values = svc

    def db():
        with sm() as s:
            yield s

    def load(s, cid: int) -> RuleValueChange:
        ch = s.get(RuleValueChange, cid)
        if ch is None:
            raise http_error(404, "RULE_CHANGE_NOT_FOUND", f"rule value change RVC-{cid} does not exist.", "Refresh the Rule values page.")
        return ch

    def fail(e: RuleValueError):
        raise HTTPException(e.status, e.to_dict())

    def refused(s, p, action: str, rel: str, e: HTTPException, **detail):
        audit.append(s, actor=p.username if p else "", actor_role=p.role if p else "", action="rule_values.refused", entity_type="rule_file",
                     entity_id=rel, detail={"attempted": action, "status": e.status_code, "error": str(e.detail), **detail})

    @app.get("/api/rules/values")
    def overview(request: Request, s=Depends(db)):
        """Every rule file with its progress (confirmed / total values), status and pending changes."""
        rs = rules.active
        files = [svc.file_info(s, rel) for rel in sorted(rs.texts)]
        return {"ruleset_id": rs.ruleset_id, "disclaimer": DISCLAIMER, "mode": access.mode, "you": svc.you(current(request)),
                "files": files, "totals": {"files": len(files), "released": sum(1 for f in files if f["status"] == "RELEASED"),
                                           "values": sum(f["total"] for f in files), "confirmed": sum(f["confirmed"] for f in files)},
                "pending_changes": s.query(RuleValueChange).filter(RuleValueChange.status == "PENDING").count()}

    @app.get("/api/rules/values/file")
    def file_values(request: Request, file: str = Query(..., max_length=200), s=Depends(db)):
        """Every value of one file: rule_id, description, current value, unit, confirmation (source, approver, date), pending change, where used."""
        rs = svc.file_or_404(file)
        conf = confirmations(rs.data[file])
        pend = {}
        changes = s.query(RuleValueChange).filter(RuleValueChange.file == file).order_by(RuleValueChange.id.desc()).all()
        for ch in changes:
            if ch.status == "PENDING":
                for e in ch.edits:
                    pend[(e["rule_id"], e["field"])] = {"change_id": ch.change_id, "id": ch.id, "new": e["new"], "author": ch.author}
        used = svc.where_used(s)
        out = []
        for v in svc.cat()[file]:
            c = is_confirmed(v, conf)
            stale = conf.get((v.rule_id, v.field)) if c is None else None
            out.append({**v.to_dict(), "placeholder": v.value == PLACEHOLDER, "confirmed": c,
                        "confirmation_outdated": stale, "pending": pend.get((v.rule_id, v.field)),
                        "used_by_designs": used.get(v.rule_id, 0)})
        p = current(request)
        return {**svc.file_info(s, file), "ruleset_id": rs.ruleset_id, "disclaimer": DISCLAIMER, "you": svc.you(p), "values": out,
                "changes": [svc.change_dict(ch, p) for ch in changes[:50]]}

    @app.post("/api/rules/values/preview")
    def preview(body: ValuesIn, request: Request, s=Depends(db)):
        """Validate the proposed values exactly as the loader would and show the impact on stored designs. Stores nothing."""
        svc.file_or_404(body.file)
        p = current(request)
        edits, issues = svc.normalise(s, body.file, body.edits)
        if issues:
            return {"valid": False, "issues": issues, "rule_changes": [], "affected_parts": None, "text_diff": "",
                    "base_ruleset_id": rules.active.ruleset_id, "candidate_ruleset_id": None, "edits": edits}
        return {**svc.preview(body.file, "values", edits, p.username if p and not p.anonymous else ""), "edits": edits}

    @app.post("/api/rules/values/changes", status_code=201)
    def submit(body: ValuesIn, request: Request):
        """Propose new values (each with its source). Validated like the loader; stored as PENDING until a second person approves."""
        p = current(request)
        with sm() as s:
            svc.identity(p, "propose rule values")
            rs = svc.file_or_404(body.file)
            edits, issues = svc.normalise(s, body.file, body.edits)
            pv = svc.preview(body.file, "values", edits, p.username) if not issues else None
            if issues or not pv["valid"]:
                errs = issues or [i for i in pv["issues"] if i["severity"] == "ERROR"]
                audit.append(s, actor=p.username, actor_role=p.role, action="rule_values.rejected_invalid", entity_type="rule_file", entity_id=body.file,
                             detail={"issues": errs[:20], "edits": [{k: str(e.value) if k == "value" else getattr(e, k) for k in ("rule_id", "field", "value")} for e in body.edits][:50]})
                raise HTTPException(422, {"code": "RULE_VALUES_INVALID", "message": f"{len(errs)} problem(s): the change was not stored and no rule file changed.",
                                          "hint": "Correct the values listed below and try again.", "issues": errs})
            ch = RuleValueChange(kind="values", file=body.file, edits=edits, reason=body.reason.strip(), author=p.username, author_role=p.role,
                                 base_ruleset_id=rs.ruleset_id, base_file_version=rs.data[body.file]["meta"]["file_version"],
                                 preview={k: pv[k] for k in ("rule_changes", "affected_parts", "candidate_ruleset_id", "issues")})
            s.add(ch)
            s.flush()
            audit.append(s, actor=p.username, actor_role=p.role, action="rule_values.submitted", entity_type="rule_file", entity_id=body.file,
                         to_state="PENDING", detail={"change_id": ch.change_id, "edits": edits, "reason": ch.reason,
                                                     "base_ruleset_id": rs.ruleset_id}, commit=False)
            s.commit()
            return svc.change_dict(ch, p)

    @app.post("/api/rules/values/release", status_code=201)
    def submit_release(body: ReleaseIn, request: Request):
        """Propose setting meta.status RELEASED: only when every value of the file is confirmed. A second person approves it."""
        p = current(request)
        with sm() as s:
            svc.identity(p, "release a rule file")
            rs = svc.file_or_404(body.file)
            try:
                svc.release_check(s, body.file)
            except HTTPException as e:
                refused(s, p, "release_submit", body.file, e)
                raise
            pv = svc.preview(body.file, "release", [], p.username)
            if not pv["valid"]:
                raise HTTPException(422, {"code": "RULE_VALUES_INVALID", "message": "the released file would not validate; nothing changed.",
                                          "hint": "Correct the problems listed below first.", "issues": [i for i in pv["issues"] if i["severity"] == "ERROR"]})
            total, done, _ = svc.counts(body.file)
            ch = RuleValueChange(kind="release", file=body.file, edits=[], reason=body.reason.strip(), author=p.username, author_role=p.role,
                                 base_ruleset_id=rs.ruleset_id, base_file_version=rs.data[body.file]["meta"]["file_version"],
                                 preview={"rule_changes": pv["rule_changes"], "affected_parts": pv["affected_parts"], "confirmed": done, "total": total})
            s.add(ch)
            s.flush()
            audit.append(s, actor=p.username, actor_role=p.role, action="rule_file.release_submitted", entity_type="rule_file", entity_id=body.file,
                         from_state="PLACEHOLDER", to_state="PENDING", detail={"change_id": ch.change_id, "confirmed": done, "total": total,
                                                                               "reason": ch.reason}, commit=False)
            s.commit()
            return svc.change_dict(ch, p)

    @app.get("/api/rules/values/changes")
    def list_changes(request: Request, status: Optional[str] = Query(None, max_length=12), file: Optional[str] = Query(None, max_length=200),
                     s=Depends(db)):
        q = s.query(RuleValueChange)
        if status:
            q = q.filter(RuleValueChange.status == status.upper())
        if file:
            q = q.filter(RuleValueChange.file == file)
        p = current(request)
        return [svc.change_dict(ch, p) for ch in q.order_by(RuleValueChange.id.desc()).limit(200)]

    @app.post("/api/rules/values/changes/{cid}/approve")
    def approve(cid: int, body: DecideIn, request: Request):
        """A second person approves: the file is rewritten (values, sources, approver, date, version) through the rule store's gate."""
        p = current(request)
        with _LOCK, sm() as s:
            ch = load(s, cid)
            a = svc.can(p, ch, "approve")
            if not a["allowed"]:
                svc.identity(p, "approve a rule value change")         # 401 / 403 identity errors first
                e = _err_from(a["reason"])
                refused(s, p, "approve", ch.file, e, change_id=ch.change_id)
                raise e
            rs = svc.file_or_404(ch.file)
            if ch.kind == "release":
                try:
                    total, done, _ = svc.counts(ch.file)
                    if done < total:
                        raise http_error(409, "RULE_VALUES_NOT_ALL_CONFIRMED", f"{total - done} of {total} values of {ch.file} are no longer confirmed.",
                                         "Someone changed the file since the release was proposed. Confirm the values again, then propose the release again.")
                    if rs.data[ch.file]["meta"]["status"] == "RELEASED":
                        raise http_error(409, "RULE_FILE_ALREADY_RELEASED", f"{ch.file} is already RELEASED.", "Reject or withdraw this change.")
                except HTTPException as e:
                    refused(s, p, "approve", ch.file, e, change_id=ch.change_id)
                    raise
            else:
                cur = {(v.rule_id, v.field): v for v in svc.cat()[ch.file]}
                stale = [e for e in ch.edits if (e["rule_id"], e["field"]) not in cur or not same_value(cur[(e["rule_id"], e["field"])].value, e["old"])]
                if stale:
                    e = http_error(409, "RULE_VALUES_STALE", f"{len(stale)} value(s) of {ch.change_id} changed in {ch.file} since it was proposed "
                                   f"(e.g. {stale[0]['rule_id']} {stale[0]['field']}).",
                                   "Reject this change; the author proposes it again against the current values.")
                    refused(s, p, "approve", ch.file, e, change_id=ch.change_id)
                    raise e
            when = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            old_id, old_ver = rs.ruleset_id, rs.data[ch.file]["meta"]["file_version"]
            try:
                text = svc.build_text(ch.file, ch.kind, ch.edits, approver=p.username, when=when, change_id=ch.change_id, author=ch.author)
                prop = rules.propose(ch.file, text, author=ch.author, note=f"{ch.change_id}: {ch.reason}".strip())
                rules.approve(prop.proposal_id, p.username)
                new_rs = rules.activate(prop.proposal_id)
            except RuleValueError as e:
                fail(e)
            except RuleValidationError as e:
                errs = [issue_out(i.to_dict()) for i in e.issues if i.severity == "ERROR"]
                raise HTTPException(422, {"code": "RULE_VALUES_INVALID", "message": f"{len(errs)} problem(s) with the current rule set: nothing was written.",
                                          "hint": "Another change may conflict. Reject this change and propose it again.", "issues": errs})
            except ApprovalError as e:
                raise http_error(409, "RULE_APPROVAL_REFUSED", str(e), "Refresh and try again.")
            ch.status, ch.decided_by, ch.decided_at = "APPLIED", p.username, datetime.now(timezone.utc)
            ch.decision_comment = body.comment.strip()
            ch.applied_ruleset_id, ch.applied_file_version = new_rs.ruleset_id, new_rs.file_versions.get(ch.file)
            action = "rule_file.released" if ch.kind == "release" else "rule_values.applied"
            audit.append(s, actor=p.username, actor_role=p.role, action=action, entity_type="rule_file", entity_id=ch.file,
                         from_state="PENDING", to_state="APPLIED",
                         detail={"change_id": ch.change_id, "author": ch.author, "approver": p.username, "approved_at": when,
                                 "edits": ch.edits, "reason": ch.reason, "comment": ch.decision_comment,
                                 "from_ruleset_id": old_id, "to_ruleset_id": new_rs.ruleset_id,
                                 "from_file_version": old_ver, "to_file_version": ch.applied_file_version,
                                 "file_status": new_rs.data[ch.file]["meta"]["status"]}, commit=False)
            s.commit()
            return {**svc.change_dict(ch, p), "from_ruleset_id": old_id, "ruleset_id": new_rs.ruleset_id}

    def decide(cid: int, body: DecideIn, request: Request, action: str):
        p = current(request)
        with sm() as s:
            ch = load(s, cid)
            a = svc.can(p, ch, action)
            if not a["allowed"]:
                svc.identity(p, f"{action} a rule value change")
                e = _err_from(a["reason"])
                refused(s, p, action, ch.file, e, change_id=ch.change_id)
                raise e
            if action == "reject" and len(body.comment.strip()) < MIN_COMMENT:
                raise http_error(422, "COMMENT_REQUIRED", f"say why you reject {ch.change_id} (at least {MIN_COMMENT} characters).",
                                 "The author reads it to correct the values.")
            ch.status = "REJECTED" if action == "reject" else "WITHDRAWN"
            ch.decided_by, ch.decided_at, ch.decision_comment = p.username, datetime.now(timezone.utc), body.comment.strip()
            audit.append(s, actor=p.username, actor_role=p.role, action=f"rule_values.{'rejected' if action == 'reject' else 'withdrawn'}",
                         entity_type="rule_file", entity_id=ch.file, from_state="PENDING", to_state=ch.status,
                         detail={"change_id": ch.change_id, "author": ch.author, "comment": ch.decision_comment, "kind": ch.kind}, commit=False)
            s.commit()
            return svc.change_dict(ch, p)

    @app.post("/api/rules/values/changes/{cid}/reject")
    def reject(cid: int, body: DecideIn, request: Request):
        return decide(cid, body, request, "reject")

    @app.post("/api/rules/values/changes/{cid}/withdraw")
    def withdraw(cid: int, body: DecideIn, request: Request):
        return decide(cid, body, request, "withdraw")

    return svc


def _err_from(reason: str) -> HTTPException:
    code = reason.split(":", 1)[0]
    status = {"RULE_CHANGE_NOT_PENDING": 409, "SEPARATION_OF_DUTIES": 403, "WITHDRAW_NOT_ALLOWED": 403,
              "RULE_VALUES_NEED_IDENTITY": 403, "PERMISSION_DENIED": 403, "AUTH_REQUIRED": 401}.get(code, 409)
    return HTTPException(status, reason)
