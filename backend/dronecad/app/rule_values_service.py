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

FEWER VALUES TO FILL IN (owner's roadmap item 8):
* "Processes we use" (GET/PUT /api/rules/values/processes, table `rule_value_processes`, hash-chained audit entry): rule files of a
  process the factory does not use (PROCESS_FILES, an explicit reviewed list) are listed under "Not used here" and left out of the
  headline count of values to fill. Never chosen = nothing hidden. Hiding is a view only: the file is still loaded, validated,
  openable and editable exactly as before, and a hidden file never changes a check or the rule set id. A file whose rule ids a
  READY stored design cites is never hidden.
* One source confirms many values: `source_all` on preview / apply is used for every edit without its own `source`; each value is
  still recorded separately in meta.value_confirmations. A value can be confirmed unchanged (new == old): its number is not
  rewritten, only its confirmation is added.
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
from .access import current, http_error, who
from .board_service import process_of
from .db import Base, Design, now

DISCLAIMER = ("Rule-checked only: DroneCAD checks designs against these rule values. It is not a structural analysis and not an "
              "airworthiness certification. Enter only values you can source (datasheet, test report, drawing, calculation).")
MIN_SOURCE = 5
RELEASE_HEADER = ("# RELEASED RULE VALUES: every value below was entered with its source "
                  "(see meta.value_confirmations: who, when, change id).")
_LOCK = threading.Lock()

# The processes the owner can tick under "Processes we use" (key -> words on the page). Only processes that own rule files are
# listed: unticking one can only move its files under "Not used here"; it never hides a general file.
PROCESSES: dict[str, str] = {
    "printing_3d": "3D printing",
    "cnc": "CNC machining",
    "epp": "EPP foam",
    "injection_moulding": "Injection moulding",
    "vacuum_casting": "Vacuum casting",
}
# Explicit, reviewed list: rule file -> the ONE process it belongs to. Checked against each file's own header comment. Every file
# not listed here is general and is never hidden (test: every listed file exists in the shipped rule set).
PROCESS_FILES: dict[str, str] = {
    "cnc.yaml": "cnc",                            # CNC machining: machines, stock, tools, threads, plate cutting / nesting
    "vacuum_casting.yaml": "vacuum_casting",      # silicone moulds + PU resin cast under vacuum (masters are printed, but the
                                                  # file's values are all about the casting workshop, so it belongs here)
    "moulding.yaml": "injection_moulding",        # mould-ready checks: parting, draft, gates, clamp force, shrink, ejection
    "epp.yaml": "epp",                            # steam-chest moulded EPP shells (the epp_moulded design method)
    "printers.yaml": "printing_3d",               # printer profiles for the 3D-print generator
    "fitcheck.yaml": "printing_3d",               # print-first fit checks: bays / trays are PRINTED in-house and fit-checked;
                                                  # a factory that never prints cannot run them, so they follow 3D printing
}
# Not mapped on purpose (they mix processes, so they stay general): processes.yaml, dfm_processes.yaml, techniques.yaml,
# materials.yaml, quality.yaml, workinst.yaml, monthly_quantity.yaml, variants.yaml ...


def used_process(process: Optional[str], kind: str = "", standard: bool = False, tag: Optional[str] = None) -> Optional[str]:
    """PROCESSES key of a stored design part, from the board's reading of the stored process words (board_service.process_of)
    plus the stored words for machining and vacuum casting; None for anything else (bought, composite, foam cut, not set)."""
    key, _ = process_of(process, kind, standard, tag)
    if key == "print":
        return "printing_3d"
    if key == "epp_mould":
        return "epp"
    if key == "injection_mould":
        return "injection_moulding"
    if key != "in_house":
        return None
    p = (tag or process or "").strip()
    if p in ("machined", "plate_cut") or p.startswith("cnc"):       # techniques.yaml: CNC milled / turned / routed, laser or CNC plate cut
        return "cnc"
    if p.startswith("vacuum_cast"):
        return "vacuum_casting"
    return None


class RuleValueProcesses(Base):
    """The owner's "Processes we use" (one row, id 1). No row = never chosen = nothing hidden."""
    __tablename__ = "rule_value_processes"
    id: Mapped[int] = mapped_column(primary_key=True)
    processes: Mapped[list] = mapped_column(JSON, default=list)
    updated_by: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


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
    source_all: str = Field("", max_length=1000, description="one source for every edit that has no source of its own (typed once by the person)")
    reason: str = Field("", max_length=2000)
    name: str = Field("", max_length=100, description="optional name of the person, recorded when nobody is signed in")


class ProcessesIn(BaseModel):
    processes: list[str] = Field(max_length=20, description="keys of the processes the factory uses (see GET /api/rules/values/processes)")
    name: str = Field("", max_length=100)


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

    def normalise(self, rel: str, edits: list[EditIn], source_all: str = "") -> tuple[list[dict], list[dict]]:
        """(normalised edits, issues). Issues are CODE + message + hint per value. An edit's own source wins over source_all."""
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
            src = (e.source or "").strip() or (source_all or "").strip()
            if len(src) < MIN_SOURCE:
                issues.append({"code": "RULE_VALUE_SOURCE_MISSING", "message": f"{where}: a source or justification is required (at least {MIN_SOURCE} characters).",
                               "hint": "Name the datasheet, test report, drawing or calculation, with its revision or date, e.g. 'Supplier datasheet XT60 rev 3, p.2'.", **base})
                continue
            out.append({"rule_id": key[0], "field": key[1], "old": v.value, "new": tok, "unit": v.unit, "source": src, "path": v.path,
                        "unchanged": same_value(v.value, tok)})
        return out, issues

    def build_text(self, rel: str, kind: str, edits: list[dict], *, by: str, when: str, change_id: str) -> str:
        rs = self.rules.active
        text, meta = rs.texts[rel], rs.data[rel]["meta"]
        if kind == "release":
            return rewrite(rel, text, [], [], file_version=bump(meta["file_version"], "release"), status="RELEASED", header_note=RELEASE_HEADER)
        confs = [{"rule": e["rule_id"], "field": e["field"], "value": e["new"], "unit": e["unit"], "source": e["source"],
                  "entered_by": by, "entered_at": when, "change_id": change_id} for e in edits]
        # a value confirmed unchanged keeps its number token as written (25.0 stays 25.0); only its confirmation is added
        return rewrite(rel, text, [(e["rule_id"], e["field"], e["new"]) for e in edits if not same_value(e["old"], e["new"])], confs,
                       file_version=bump(meta["file_version"], "values"))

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

    def design_rule_ids(self, s) -> dict[int, set]:
        """READY design id -> the rule ids it cites (findings, part features, part material)."""
        out: dict[int, set] = {}
        for d in s.query(Design).filter(Design.status == "READY"):
            ids = {f.get("rule_id") for f in (d.findings or []) if f.get("rule_id")}
            for part in d.parts:
                ids |= {f.get("rule_id") for f in (part.features or []) if f.get("rule_id")}
                if part.material_rule_id:
                    ids.add(part.material_rule_id)
            out[d.id] = ids
        return out

    def where_used(self, s) -> Counter:
        c: Counter = Counter()
        for ids in self.design_rule_ids(s).values():
            c.update(ids)
        return c

    # ---------------------------------------------------------------- processes we use
    def chosen_processes(self, s) -> Optional[RuleValueProcesses]:
        return s.get(RuleValueProcesses, 1)

    def processes_in_designs(self, s) -> dict[str, int]:
        """PROCESSES key -> number of READY stored designs with at least one part made that way (information only)."""
        from .assembly_make import make_params
        c: Counter = Counter()
        for d in s.query(Design).filter(Design.status == "READY"):
            seen = set()
            for dp in d.parts:
                mk = make_params(dp) or {}
                tag = mk.get("process_family") if mk.get("build") in ("as_drawn", "bought") else None
                k = used_process(dp.process, dp.kind, bool(dp.standard), tag)
                if k:
                    seen.add(k)
            c.update(seen)
        return {k: c.get(k, 0) for k in PROCESSES}

    def visibility(self, s) -> dict[str, dict]:
        """file -> {process, hidden, designs_using}. Only PROCESS_FILES can be hidden, only when the owner chose and did not tick
        the process, and never while a READY design cites one of the file's rule ids."""
        rs = self.rules.active
        row = self.chosen_processes(s)
        ticked = set(row.processes) if row is not None else None
        file_ids: dict[str, set] = {}
        for rid, ref in rs.rule_index.items():
            file_ids.setdefault(ref.file, set()).add(rid)
        designs = self.design_rule_ids(s) if any(rel in PROCESS_FILES for rel in rs.texts) else {}
        out = {}
        for rel in rs.texts:
            proc = PROCESS_FILES.get(rel)
            n = 0
            if proc:
                ids = file_ids.get(rel, set()) | {v.rule_id for v in self.cat()[rel]}
                n = sum(1 for d_ids in designs.values() if d_ids & ids)
            off = proc is not None and ticked is not None and proc not in ticked
            out[rel] = {"process": proc, "process_label": PROCESSES.get(proc, "") if proc else "", "process_off": off,
                        "hidden": off and n == 0, "designs_using": n}
        return out

    def processes_out(self, s) -> dict:
        row = self.chosen_processes(s)
        used = self.processes_in_designs(s)
        rs = self.rules.active
        return {"chosen": row is not None, "processes": list(row.processes) if row is not None else None,
                "updated_by": row.updated_by if row is not None else None, "updated_at": _iso(row.updated_at) if row is not None else None,
                "options": [{"key": k, "label": lbl, "files": sorted(f for f, p in PROCESS_FILES.items() if p == k and f in rs.texts),
                             "designs": used[k]} for k, lbl in PROCESSES.items()]}

    def set_processes(self, s, p, body: ProcessesIn) -> dict:
        bad = [x for x in body.processes if x not in PROCESSES]
        if bad:
            raise http_error(422, "RULE_PROCESS_UNKNOWN", f"unknown process {', '.join(repr(b) for b in bad)}.",
                             f"Use only these keys: {', '.join(PROCESSES)}.")
        chosen = [k for k in PROCESSES if k in set(body.processes)]          # fixed order, no duplicates
        by, role = who(p, body.name)
        row = self.chosen_processes(s)
        before = list(row.processes) if row is not None else None
        if row is None:
            row = RuleValueProcesses(id=1)
            s.add(row)
        row.processes, row.updated_by, row.updated_at = chosen, by, now()
        audit.append(s, actor=by, actor_role=role, action="rule_values.processes_set", entity_type="rule_settings", entity_id="processes",
                     detail={"from": before, "to": chosen, "auth_mode": self.access.mode,
                             "note": "View only: no rule file, check or rule set id changes."}, commit=False)
        s.commit()
        return self.processes_out(s)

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
    Base.metadata.create_all(sm.kw["bind"], tables=[RuleValueChange.__table__, RuleValueProcesses.__table__])
    svc = RuleValuesService(sm, rules, access)
    app.state.rule_values = svc

    def db():
        with sm() as s:
            yield s

    def invalid(errs: list[dict]):
        raise HTTPException(422, {"code": "RULE_VALUES_INVALID", "message": f"{len(errs)} problem(s): nothing was written.",
                                  "hint": "Correct the values listed below, preview again and apply.", "issues": errs})

    @app.get("/api/rules/values")
    def overview(request: Request, s=Depends(db)):
        """Every rule file with its progress (confirmed / total values), status and whether it is hidden under "Not used here"."""
        rs = rules.active
        vis = svc.visibility(s)
        files = [{**svc.file_info(rel), **vis[rel]} for rel in sorted(rs.texts)]
        shown = [f for f in files if not f["hidden"]]
        return {"ruleset_id": rs.ruleset_id, "disclaimer": DISCLAIMER, "mode": access.mode, "you": svc.you(current(request)), "files": files,
                "processes": svc.processes_out(s),
                "totals": {"files": len(files), "released": sum(1 for f in files if f["status"] == "RELEASED"),
                           "values": sum(f["total"] for f in files), "confirmed": sum(f["confirmed"] for f in files),
                           "to_fill_all": sum(f["total"] - f["confirmed"] for f in files),
                           "to_fill": sum(f["total"] - f["confirmed"] for f in shown),
                           "hidden_files": len(files) - len(shown), "hidden_values": sum(f["total"] for f in files if f["hidden"])}}

    @app.get("/api/rules/values/processes")
    def get_processes(s=Depends(db)):
        """The owner's "Processes we use" and, as information only, which processes the stored designs use."""
        return svc.processes_out(s)

    @app.put("/api/rules/values/processes")
    def put_processes(body: ProcessesIn, request: Request):
        """Set "Processes we use" (one person, audited). A view setting only: no rule file, check or rule set id changes."""
        p = current(request)
        with _LOCK, sm() as s:
            return svc.set_processes(s, p, body)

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
        return {**svc.file_info(file), **svc.visibility(s)[file], "ruleset_id": rs.ruleset_id, "disclaimer": DISCLAIMER, "you": svc.you(current(request)), "values": out,
                "changes": [svc.change_dict(ch) for ch in changes]}

    @app.post("/api/rules/values/preview")
    def preview(body: ValuesIn, request: Request):
        """Validate the values exactly as the loader would and show the impact on stored designs. Stores nothing."""
        svc.file_or_404(body.file)
        edits, issues = svc.normalise(body.file, body.edits, body.source_all)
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
            edits, issues = svc.normalise(body.file, body.edits, body.source_all)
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
