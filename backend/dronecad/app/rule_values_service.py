"""Fill in real rule values: the guided path from PLACEHOLDER example values to RELEASED rule files.

ONE PERSON, NO APPROVAL STEP (the owner's choice for this screen): after a valid preview, Apply writes the rule file straight
away in every authentication mode. What stays strict:
* the same schema + model + cross-file validation the loader uses (RuleSetManager.preview_edit / apply_direct): an invalid
  value is never written, problems come back as CODE + message + hint;
* a source / justification is required for every value; nothing is pre-filled or suggested;
* per value the file records the source, who entered it (signed-in user, 'Desktop owner' in desktop mode, or an optional typed
  name), the date and the change id (meta.value_confirmations); meta.file_version is bumped; a hash-chained audit entry and a
  history row (`rule_value_changes`) are written; the rule set id changes, so designs record which set they used;
* the targeted rewrite is re-parsed and compared before use (RULE_WRITE_MISMATCH), and a value that changed since the page was
  loaded is refused (RULE_VALUES_STALE);
* RELEASED is its own action, refused with RULE_VALUES_NOT_ALL_CONFIRMED until every value of the file is confirmed.
The design release sign-off (release.py) is unchanged. Rule-checked only: not a structural analysis or airworthiness certification.
"""
from __future__ import annotations

import threading
from collections import Counter
from datetime import datetime, timezone
from typing import Optional, Union

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import JSON, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from dronecad.rules.diff import diff_data
from dronecad.rules.errors import RuleValidationError
from dronecad.rules.loader import kind_of
from dronecad.rules.manager import ApprovalError
from dronecad.rules.values import (PLACEHOLDER, RuleValueError, bump, catalogue, confirmations, is_confirmed, number_token,
                                   rewrite, same_value)

from . import audit
from .access import current, http_error
from .db import Base, Design, now

DISCLAIMER = ("Rule-checked only: DroneCAD checks designs against these rule values. It is not a structural analysis and not an "
              "airworthiness certification. Enter only values you can source (datasheet, test report, drawing, calculation).")
MIN_SOURCE = 5
RELEASE_HEADER = ("# RELEASED RULE VALUES: every value below was entered with its source "
                  "(see meta.value_confirmations: who, when, change id).")
_LOCK = threading.Lock()


class RuleValueChange(Base):
    """History: one applied change of one rule file (kind 'values': new values with their sources; kind 'release')."""
    __tablename__ = "rule_value_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))                               # values | release
    file: Mapped[str] = mapped_column(String(200), index=True)
    status: Mapped[str] = mapped_column(String(12), default="APPLIED")
    edits: Mapped[list] = mapped_column(JSON, default=list)                     # [{rule_id, field, old, new, unit, source}]
    reason: Mapped[str] = mapped_column(Text, default="")
    author: Mapped[str] = mapped_column(String(100))                            # who entered it (see who())
    author_role: Mapped[str] = mapped_column(String(40), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    base_ruleset_id: Mapped[str] = mapped_column(String(40))
    base_file_version: Mapped[str] = mapped_column(String(20))
    preview: Mapped[dict] = mapped_column(JSON, default=dict)                   # rule changes and impact at the time of applying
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
    expected: Optional[Union[str, int, float]] = Field(None, description="the value the person saw; a different value in the file is refused (RULE_VALUES_STALE)")


class ValuesIn(BaseModel):
    file: str = Field(min_length=1, max_length=200)
    edits: list[EditIn] = Field(min_length=1, max_length=400)
    reason: str = Field("", max_length=2000)
    name: str = Field("", max_length=100, description="optional name of the person, recorded when nobody is signed in")


class ReleaseIn(BaseModel):
    file: str = Field(min_length=1, max_length=200)
    reason: str = Field("", max_length=2000)
    name: str = Field("", max_length=100)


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
        "crossref": "Another rule file disagrees with this value. Check the rule named here; change the other file first if it is the one that is wrong.",
        "yaml": "The file could not be read after the change. Report this: values are written as plain numbers.",
    }.get(i["source"], "Correct the value and preview again.")
    where = f"{i['file']}" + (f":{i['line']}" if i.get("line") else "") + (f" at '{i['path']}'" if i.get("path") else "") + \
            (f" [{i['rule_id']}]" if i.get("rule_id") else "")
    return {"code": ISSUE_CODES.get(i["source"], "RULE_INVALID"), "message": f"{where}: {i['message']}", "hint": hint,
            "severity": i.get("severity", "ERROR"), "file": i["file"], "path": i.get("path", ""), "line": i.get("line"),
            "rule_id": i.get("rule_id")}


def who(p, typed: str = "") -> tuple[str, str]:
    """(name recorded with the values, role). Signed-in users are recorded by their user name (a typed name cannot override it);
    the desktop owner as 'Desktop owner' (or the typed name); with authentication off the typed name, else 'not named'."""
    typed = " ".join((typed or "").split())[:100]
    if p is None:
        return typed or "not named", ""
    if p.anonymous:
        return typed or "not named (authentication off)", ""
    if p.source == "local_owner":
        return typed or "Desktop owner", p.role
    return p.username, p.role


class RuleValuesService:
    def __init__(self, sm, rules, access):
        self.sm, self.rules, self.access = sm, rules, access
        self._cat: tuple[str, dict] = ("", {})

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
        return len(vals), sum(1 for v in vals if is_confirmed(v, conf)), sum(1 for v in vals if v.value == PLACEHOLDER)

    def file_info(self, rel: str) -> dict:
        meta = self.rules.active.data[rel]["meta"]
        total, done, ph = self.counts(rel)
        return {"file": rel, "status": meta["status"], "file_version": meta["file_version"], "description": meta["description"],
                "total": total, "confirmed": done, "placeholders_left": ph, "release": self.release_check(rel, quiet=True)}

    def release_check(self, rel: str, quiet: bool = False) -> dict:
        meta = self.rules.active.data[rel]["meta"]
        total, done, _ = self.counts(rel)
        why = None
        if meta["status"] == "RELEASED":
            why = ("RULE_FILE_ALREADY_RELEASED", f"{rel} is already RELEASED.", "Nothing to do. Value changes are still checked and recorded.")
        elif done < total:
            why = ("RULE_VALUES_NOT_ALL_CONFIRMED", f"{total - done} of {total} values of {rel} are not confirmed yet.",
                   "Enter each remaining value with its source and apply it; then release the file.")
        if why and not quiet:
            raise http_error(409, *why)
        return {"allowed": why is None, "code": why[0] if why else None, "reason": f"{why[0]}: {why[1]} Hint: {why[2]}" if why else ""}

    def you(self, p) -> dict:
        name, _ = who(p)
        named = p is not None and not p.anonymous and p.source != "local_owner"
        return {"recorded_as": name, "name_field": not named, "mode": self.access.mode}

    def normalise(self, rel: str, edits: list[EditIn]) -> tuple[list[dict], list[dict]]:
        """(normalised edits, issues). Issues are CODE + message + hint per value."""
        rs = self.rules.active
        vals = {(v.rule_id, v.field): v for v in self.cat()[rel]}
        out, issues, seen = [], [], set()
        for e in edits:
            key = (e.rule_id.strip(), e.field.strip())
            where = f"{rel} {key[0]} {key[1]}"
            base = {"rule_id": key[0], "field": key[1]}
            v = vals.get(key)
            if v is None:
                issues.append({"code": "RULE_VALUE_UNKNOWN", "message": f"{where}: no such value in the active rule set {rs.ruleset_id}.",
                               "hint": "Reload the page; only listed values can be changed here.", **base})
                continue
            if key in seen:
                issues.append({"code": "RULE_VALUE_DUPLICATE", "message": f"{where}: entered twice in one change.", "hint": "Keep one entry.", **base})
                continue
            seen.add(key)
            if e.expected is not None and not same_value(v.value, e.expected):
                issues.append({"code": "RULE_VALUES_STALE", "message": f"{where}: the file now holds {v.value}, not {e.expected} as shown when you started.",
                               "hint": "Reload the page to see the current value, then enter yours again.", **base})
                continue
            try:
                tok = number_token(e.value)
            except RuleValueError as err:
                issues.append({"code": err.code, "message": f"{where}: {err.message}", "hint": err.hint, **base})
                continue
            src = (e.source or "").strip()
            if len(src) < MIN_SOURCE:
                issues.append({"code": "RULE_VALUE_SOURCE_MISSING", "message": f"{where}: a source or justification is required (at least {MIN_SOURCE} characters).",
                               "hint": "Name the datasheet, test report, drawing or calculation, with its revision or date, e.g. 'Supplier datasheet XT60 rev 3, p.2'.", **base})
                continue
            out.append({"rule_id": key[0], "field": key[1], "old": v.value, "new": tok, "unit": v.unit, "source": src, "path": v.path})
        return out, issues

    def build_text(self, rel: str, kind: str, edits: list[dict], *, by: str, when: str, change_id: str) -> str:
        rs = self.rules.active
        text, meta = rs.texts[rel], rs.data[rel]["meta"]
        if kind == "release":
            return rewrite(rel, text, [], [], file_version=bump(meta["file_version"], "release"), status="RELEASED", header_note=RELEASE_HEADER)
        confs = [{"rule": e["rule_id"], "field": e["field"], "value": e["new"], "unit": e["unit"], "source": e["source"],
                  "entered_by": by, "entered_at": when, "change_id": change_id} for e in edits]
        return rewrite(rel, text, [(e["rule_id"], e["field"], e["new"]) for e in edits], confs, file_version=bump(meta["file_version"], "values"))

    def preview(self, rel: str, kind: str, edits: list[dict], by: str) -> dict:
        """Same validation as the loader on exactly the text Apply would write (bar the date and change id), plus the impact."""
        rs = self.rules.active
        try:
            text = self.build_text(rel, kind, edits, by=by, when=datetime.now(timezone.utc).replace(microsecond=0).isoformat(), change_id="RVC-new")
        except RuleValueError as e:
            return {"valid": False, "issues": [e.to_dict()], "rule_changes": [], "affected_parts": None, "text_diff": "",
                    "base_ruleset_id": rs.ruleset_id, "candidate_ruleset_id": None}
        r = self.rules.preview_edit(rel, text)
        issues = [issue_out(i) for i in r["issues"] if i["severity"] == "ERROR" or (i["file"] == rel and i["path"] != "meta.status")]
        return {"valid": r["valid"], "issues": issues, "rule_changes": r["rule_changes"], "affected_parts": r["affected_parts"],
                "text_diff": r["text_diff"], "base_ruleset_id": rs.ruleset_id, "candidate_ruleset_id": r["candidate_ruleset_id"]}

    def change_dict(self, ch: RuleValueChange) -> dict:
        return {"id": ch.id, "change_id": ch.change_id, "kind": ch.kind, "file": ch.file, "status": ch.status, "edits": ch.edits,
                "reason": ch.reason, "author": ch.author, "created_at": _iso(ch.created_at), "base_ruleset_id": ch.base_ruleset_id,
                "base_file_version": ch.base_file_version, "preview": ch.preview, "applied_ruleset_id": ch.applied_ruleset_id,
                "applied_file_version": ch.applied_file_version}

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

    def apply(self, s, p, rel: str, kind: str, edits: list[dict], reason: str, typed_name: str) -> dict:
        """Write the change now (one person). Validated like the loader; nothing is written when anything is wrong."""
        by, role = who(p, typed_name)
        rs = self.rules.active
        old_id, old_ver = rs.ruleset_id, rs.data[rel]["meta"]["file_version"]
        ch = RuleValueChange(kind=kind, file=rel, edits=edits, reason=reason.strip(), author=by, author_role=role,
                             base_ruleset_id=old_id, base_file_version=old_ver, status="APPLIED")
        s.add(ch)
        s.flush()                                                     # the change id goes into the file
        when = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        try:
            text = self.build_text(rel, kind, edits, by=by, when=when, change_id=ch.change_id)
            new_rs = self.rules.apply_direct(rel, text, by, note=f"{ch.change_id}: {ch.reason}".strip(), expected_ruleset_id=old_id)
        except RuleValueError as e:
            s.rollback()
            raise HTTPException(e.status, e.to_dict())
        except RuleValidationError as e:
            s.rollback()
            errs = [issue_out(i.to_dict()) for i in e.issues if i.severity == "ERROR"]
            audit.append(s, actor=by, actor_role=role, action="rule_values.rejected_invalid", entity_type="rule_file", entity_id=rel,
                         detail={"issues": errs[:20], "kind": kind})
            raise HTTPException(422, {"code": "RULE_VALUES_INVALID", "message": f"{len(errs)} problem(s): nothing was written.",
                                      "hint": "Correct the values listed below, preview again and apply.", "issues": errs})
        except ApprovalError:
            s.rollback()
            raise http_error(409, "RULE_VALUES_STALE", "the rule set changed while this change was being applied; nothing was written.",
                             "Reload the page and apply again.")
        ch.applied_ruleset_id, ch.applied_file_version = new_rs.ruleset_id, new_rs.file_versions.get(rel)
        ch.preview = {"rule_changes": [c.to_dict() for c in diff_data(rs.data, new_rs.data)]}
        action = "rule_file.released" if kind == "release" else "rule_values.applied"
        audit.append(s, actor=by, actor_role=role, action=action, entity_type="rule_file", entity_id=rel,
                     from_state=rs.data[rel]["meta"]["status"], to_state=new_rs.data[rel]["meta"]["status"],
                     detail={"change_id": ch.change_id, "entered_by": by, "entered_at": when, "edits": edits, "reason": ch.reason,
                             "from_ruleset_id": old_id, "to_ruleset_id": new_rs.ruleset_id, "from_file_version": old_ver,
                             "to_file_version": ch.applied_file_version, "auth_mode": self.access.mode}, commit=False)
        s.commit()
        return {**self.change_dict(ch), "from_ruleset_id": old_id, "ruleset_id": new_rs.ruleset_id}


def install_rule_values(app, settings, sm, rules, access):
    svc = RuleValuesService(sm, rules, access)
    app.state.rule_values = svc

    def db():
        with sm() as s:
            yield s

    def invalid(errs: list[dict]):
        raise HTTPException(422, {"code": "RULE_VALUES_INVALID", "message": f"{len(errs)} problem(s): nothing was written.",
                                  "hint": "Correct the values listed below, preview again and apply.", "issues": errs})

    @app.get("/api/rules/values")
    def overview(request: Request):
        """Every rule file with its progress (confirmed / total values) and status."""
        rs = rules.active
        files = [svc.file_info(rel) for rel in sorted(rs.texts)]
        return {"ruleset_id": rs.ruleset_id, "disclaimer": DISCLAIMER, "mode": access.mode, "you": svc.you(current(request)), "files": files,
                "totals": {"files": len(files), "released": sum(1 for f in files if f["status"] == "RELEASED"),
                           "values": sum(f["total"] for f in files), "confirmed": sum(f["confirmed"] for f in files)}}

    @app.get("/api/rules/values/file")
    def file_values(request: Request, file: str = Query(..., max_length=200), s=Depends(db)):
        """Every value of one file: rule_id, description, current value, unit, confirmation (source, who, date), where used."""
        rs = svc.file_or_404(file)
        conf = confirmations(rs.data[file])
        used = svc.where_used(s)
        out = []
        for v in svc.cat()[file]:
            c = is_confirmed(v, conf)
            out.append({**v.to_dict(), "placeholder": v.value == PLACEHOLDER, "confirmed": c,
                        "confirmation_outdated": conf.get((v.rule_id, v.field)) if c is None else None, "used_by_designs": used.get(v.rule_id, 0)})
        changes = s.query(RuleValueChange).filter(RuleValueChange.file == file).order_by(RuleValueChange.id.desc()).limit(50).all()
        return {**svc.file_info(file), "ruleset_id": rs.ruleset_id, "disclaimer": DISCLAIMER, "you": svc.you(current(request)), "values": out,
                "changes": [svc.change_dict(ch) for ch in changes]}

    @app.post("/api/rules/values/preview")
    def preview(body: ValuesIn, request: Request):
        """Validate the values exactly as the loader would and show the impact on stored designs. Stores nothing."""
        svc.file_or_404(body.file)
        edits, issues = svc.normalise(body.file, body.edits)
        if issues:
            return {"valid": False, "issues": issues, "rule_changes": [], "affected_parts": None, "text_diff": "",
                    "base_ruleset_id": rules.active.ruleset_id, "candidate_ruleset_id": None, "edits": edits}
        return {**svc.preview(body.file, "values", edits, who(current(request), body.name)[0]), "edits": edits}

    @app.post("/api/rules/values/apply")
    def apply(body: ValuesIn, request: Request):
        """Write the values now (one person, every auth mode). Each needs a source; validated like the loader first."""
        p = current(request)
        with _LOCK, sm() as s:
            svc.file_or_404(body.file)
            edits, issues = svc.normalise(body.file, body.edits)
            if issues:
                stale = [i for i in issues if i["code"] == "RULE_VALUES_STALE"]
                if stale:
                    raise HTTPException(409, {"code": "RULE_VALUES_STALE", "message": f"{len(stale)} value(s) changed since you loaded the page; nothing was written.",
                                              "hint": "Reload the page, check the current values and enter yours again.", "issues": issues})
                invalid(issues)
            return svc.apply(s, p, body.file, "values", edits, body.reason, body.name)

    @app.post("/api/rules/values/release")
    def release(body: ReleaseIn, request: Request):
        """Set meta.status RELEASED now: only when every value of the file is confirmed (RULE_VALUES_NOT_ALL_CONFIRMED otherwise)."""
        p = current(request)
        with _LOCK, sm() as s:
            svc.file_or_404(body.file)
            try:
                svc.release_check(body.file)
            except HTTPException as e:
                by, role = who(p, body.name)
                audit.append(s, actor=by, actor_role=role, action="rule_values.refused", entity_type="rule_file", entity_id=body.file,
                             detail={"attempted": "release", "status": e.status_code, "error": str(e.detail)})
                raise
            return svc.apply(s, p, body.file, "release", [], body.reason, body.name)

    @app.get("/api/rules/values/changes")
    def list_changes(file: Optional[str] = Query(None, max_length=200), s=Depends(db)):
        q = s.query(RuleValueChange)
        if file:
            q = q.filter(RuleValueChange.file == file)
        return [svc.change_dict(ch) for ch in q.order_by(RuleValueChange.id.desc()).limit(200)]

    return svc
