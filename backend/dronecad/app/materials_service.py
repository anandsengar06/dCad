"""Material library (roadmap item 7): import, release and per-body assignment.

* Imported materials live in the `material_proposals` table, NEVER in config/rules/materials.yaml (the company's released rule
  file is not touched). An entry is `proposed` (unverified) until a person with the `release_materials` permission releases it;
  only released entries can be assigned to bodies. A released entry can be revoked.
* `body_material_assignments` holds the person's per-body choice for one assembly upload (an assembly version). Bodies without a
  record behave exactly as before (the material of the confirmation, e.g. its default). Assignments survive a re-confirmation.
* Everything downstream reads Part.material_id as before. The only addition: where a part's material is a library entry,
  mass uses its density through a thin rule-set proxy (`effective_rules`), and plans carry MAT-IMP-001 / MAT-IMP-002 findings.
  With no library entry in use, `effective_rules` returns the rule set itself: results are byte-identical to before.
* Rules: config/rules/material_import.yaml (MAT-IMP-001..005, optional file; without it the API answers
  MATERIAL_IMPORT_RULES_MISSING 409). Every state change writes a hash-chained audit entry.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from dronecad.materials.auto import MAPPING_RULE, STATUSES, Candidate, input_hash, suggest
from dronecad.materials.library import entry_fingerprint, parse_library
from dronecad.rules.cr_common import CrRuleError, require_rules

from . import audit
from .access import current
from .db import Base, now


# ------------------------------------------------------------------ tables
class MaterialProposal(Base):
    """One imported material: proposed (unverified) -> released (verified by a person) -> revoked."""
    __tablename__ = "material_proposals"
    id: Mapped[int] = mapped_column(primary_key=True)
    material_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(120))
    family: Mapped[str] = mapped_column(String(20))
    data: Mapped[dict] = mapped_column(JSON, default=dict)                  # the validated entry (SI, field names carry units)
    fingerprint: Mapped[str] = mapped_column(String(32))
    source_note: Mapped[str] = mapped_column(Text, default="")
    source_file: Mapped[str] = mapped_column(String(300), default="")
    source_sha256: Mapped[str] = mapped_column(String(64), default="")
    source_format: Mapped[str] = mapped_column(String(8), default="")
    imported_by: Mapped[str] = mapped_column(String(100), default="")
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)           # false until released
    released: Mapped[bool] = mapped_column(Boolean, default=False)
    released_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    released_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    release_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    released_fingerprint: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    revoked_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoke_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    @property
    def status(self) -> str:
        return "released" if self.released else ("revoked" if self.revoked_at else "proposed")


class BodyMaterialAssignment(Base):
    """The material a person assigned to one body of an assembly upload. No row = the confirmation's material (placeholder default)."""
    __tablename__ = "body_material_assignments"
    __table_args__ = (UniqueConstraint("upload_id", "body_index", name="uq_body_material"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"), index=True)
    body_index: Mapped[int] = mapped_column(Integer)
    material_id: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(10))                          # rules | library
    assigned_by: Mapped[str] = mapped_column(String(100))
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    basis: Mapped[str] = mapped_column(String(10), default="manual", server_default="manual")        # manual | auto (MAT-AUTO-*)
    basis_rule_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)                 # the rule of an auto assignment


class MaterialAutoRun(Base):
    """One confirmed auto-assign: who, which rule versions, what changed per body (the rows' state before and after). The undo
    restores exactly those rows from `changes`; it is never rewritten, only marked undone."""
    __tablename__ = "material_auto_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"), index=True)
    actor: Mapped[str] = mapped_column(String(100))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ruleset_id: Mapped[str] = mapped_column(String(80), default="")
    rule_id: Mapped[str] = mapped_column(String(40), default="MAT-AUTO-001")
    rule_version: Mapped[int] = mapped_column(Integer, default=1)
    preview_hash: Mapped[str] = mapped_column(String(64), default="")
    scope: Mapped[dict] = mapped_column(JSON, default=dict)
    changes: Mapped[list] = mapped_column(JSON, default=list)
    undone_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    undone_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)


# ------------------------------------------------------------------ library lookup + rule-set proxy
@dataclass(frozen=True)
class LibMaterial:
    """What the mass roll-up needs from a library entry (duck-types rules.models.Material for density / allowance)."""
    id: str
    name: str
    family: str
    density_kg_m3: float
    mass_allowance_pct: float
    rule_id: str
    version: int
    released: bool
    status: str
    processes: tuple = ()
    source: str = "library"


def lib_lookup(s, rs) -> dict[str, LibMaterial]:
    """Every library entry (released or not: an unreleased one still computes mass, with a WARN) by id."""
    rows = s.query(MaterialProposal).order_by(MaterialProposal.material_id).all()
    if not rows:
        return {}
    mi = getattr(rs, "material_import", None)
    out = {}
    for r in rows:
        rule = (mi.unreleased_use if not r.released else mi.no_process_mapping) if mi is not None else None
        out[r.material_id] = LibMaterial(r.material_id, r.name, r.family, float(r.data["density_kg_m3"]),
                                         float(r.data.get("mass_allowance_pct") or 0.0),
                                         rule.rule_id if rule else ("MAT-IMP-001" if not r.released else "MAT-IMP-002"),
                                         rule.version if rule else 1, r.released, r.status, tuple(r.data.get("processes") or ()))
    return out


class LibRuleSet:
    """The active rule set plus library materials for `material()` lookups. Everything else is the rule set itself."""

    def __init__(self, rs, lib: dict[str, LibMaterial]):
        self._rs, self._lib = rs, lib

    def __getattr__(self, name):
        return getattr(self._rs, name)

    def material(self, mid: str):
        try:
            return self._rs.material(mid)
        except StopIteration:
            m = self._lib.get(mid)
            if m is None:
                raise
            return m


def effective_rules(s, rs):
    """rs itself when the library is empty (byte-identical results), else a proxy that also knows library materials."""
    lib = lib_lookup(s, rs)
    return LibRuleSet(rs, lib) if lib else rs


def material_findings(rs, lib: dict[str, LibMaterial], used: list[tuple[str, Optional[str]]]) -> list[dict]:
    """MAT-IMP-001 (unreleased) / MAT-IMP-002 (released, no process / price rule) for library materials in `used` [(part_no, material_id)]."""
    mi = getattr(rs, "material_import", None)
    by_mat: dict[str, list[str]] = {}
    for part_no, mid in used:
        if mid and mid in lib:
            by_mat.setdefault(mid, []).append(part_no)
    out = []
    for mid in sorted(by_mat):
        m, parts = lib[mid], by_mat[mid]
        shown = ", ".join(parts[:12]) + (f" ... (+{len(parts) - 12})" if len(parts) > 12 else "")
        if not m.released:
            sev = mi.unreleased_use.severity if mi else "WARN"
            out.append({"check": "material.unreleased", "status": sev, "rule_id": m.rule_id, "rule_version": m.version, "material_id": mid,
                        "part_nos": parts, "message": f"{len(parts)} part(s) use the imported material '{mid}' which is {m.status.upper()} "
                        f"(not verified / released for use): mass and plans built on it are not released data ({shown}).",
                        "suggested_fix": "Ask a user with the release_materials permission (engineer) to verify and release it, or assign a released material."})
        else:
            sev = mi.no_process_mapping.severity if mi else "WARN"
            out.append({"check": "material.no_process_rule", "status": sev, "rule_id": m.rule_id, "rule_version": m.version, "material_id": mid,
                        "part_nos": parts, "message": f"{len(parts)} part(s) use the library material '{mid}', which is not in materials.yaml: mass uses its "
                        f"density, but process, price and stock rules do not know it, so production / moulding / CNC plans fall back to the rule "
                        f"defaults for those parts ({shown}).",
                        "suggested_fix": "Add the material to materials.yaml and the DFM / moulding / CNC rule files through the rule approval flow when the engineers have released its data."})
    return out


def used_pairs(parts) -> list[tuple[str, Optional[str]]]:
    return [(p.part_no, p.material_id) for p in parts]


def body_state(rs, up, s) -> list[dict]:
    A = up.ingest["assembly"]
    c = up.confirm if (up.confirm or {}).get("kind") == "assembly" else None
    asg = assignments_for(s, up.id)
    mi = getattr(rs, "material_import", None)
    ph = mi.placeholder_material.placeholder_material_id if mi is not None else None
    parts = {}
    for p in up.parts:
        i = body_index_of(p.part_no)
        if i is not None:
            parts[i] = p
    from . import body_skip
    sk = body_skip.states(up)
    rows = []
    for bd in A["bodies"]:
        i = bd["index"]
        if sk[i]["deleted"]:                      # soft-deleted bodies are not listed (assembly_service / body_skip.py)
            continue
        cb = c["bodies"][i] if c else None
        a = asg.get(i)
        conf_mat = cb["material_id"] if cb else None
        eff = a.material_id if a else conf_mat
        include = sk[i]["include"]
        rows.append({"index": i, "label": bd["label"], "part_no": parts[i].part_no if (i in parts and up.status == "READY") else None,
                     "name": cb["name"] if cb else bd["name"], "role": cb["role"] if cb else bd["role"]["role"], "proposed_role": bd["role"]["role"],
                     "process_family": cb.get("process_family") if cb else None, "include": include, "status": bd["status"],
                     "confirmed_material_id": conf_mat, "assignment": None if a is None else {
                         "material_id": a.material_id, "source": a.source, "by": a.assigned_by, "at": a.assigned_at.isoformat(),
                         "basis": a.basis or "manual", "rule_id": a.basis_rule_id},
                     "material_id": eff, "material_source": "assignment" if a else ("confirmation" if conf_mat else "none"),
                     "placeholder": a is None and (conf_mat is None or conf_mat == ph)})
    return rows



def placeholder_finding(s, rs, up) -> list[dict]:
    """MAT-IMP-005 for an assembly upload that has at least one assignment but bodies still on the placeholder (a project that never
    assigned anything keeps its plans unchanged). [] otherwise."""
    mi = getattr(rs, "material_import", None)
    if mi is None or up is None or not (up.ingest or {}).get("source_kind") == "assembly" or not assignments_for(s, up.id):
        return []
    rows = [r for r in body_state(rs, up, s) if r["include"]]
    ph = [r for r in rows if r["placeholder"]]
    return [placeholder_dict(mi, len(ph), len(rows), [r["label"] for r in ph])] if ph else []


def placeholder_dict(mi, n_ph: int, n_inc: int, labels: list[str], n_none: int = 0) -> dict:
    ph = mi.placeholder_material.placeholder_material_id
    return {"check": "material.placeholder", "status": mi.placeholder_material.severity, "rule_id": mi.placeholder_material.rule_id,
            "rule_version": mi.placeholder_material.version, "material_id": ph, "part_nos": labels[:50],
            "message": f"{n_ph} of {n_inc} included bodies have no assigned material and still carry the placeholder "
                       f"({ph}{' or no material' if n_none else ''}): mass, process choices and costs for them are placeholders.",
            "suggested_fix": "Assign the real material per body (bulk by role or process family) from the released materials."}


def view_context(s, rs, up):
    """(rule set for mass, extra findings) for the bodies view: (rs, None) when no library entry is in use."""
    lib = lib_lookup(s, rs)
    ph = placeholder_finding(s, rs, up)
    if not lib:
        return rs, (ph or None)
    return LibRuleSet(rs, lib), (material_findings(rs, lib, used_pairs(up.parts)) if up.status == "READY" else []) + ph


def plan_findings(s, rs, parts, upload=None) -> list[dict]:
    """Findings for a production plan: `parts` are PartIn rows (part_no, material_id). [] when no library material is used and the
    upload (an assembly) has no assignment."""
    lib = lib_lookup(s, rs)
    return (material_findings(rs, lib, [(p.part_no, p.material_id) for p in parts]) if lib else []) + placeholder_finding(s, rs, upload)


def assignments_for(s, upload_id: int) -> dict[int, BodyMaterialAssignment]:
    return {a.body_index: a for a in s.query(BodyMaterialAssignment).filter(BodyMaterialAssignment.upload_id == upload_id).all()}


def body_index_of(part_no: str) -> Optional[int]:
    try:
        return int(part_no.rsplit("-B", 1)[1]) - 1
    except (IndexError, ValueError):
        return None


# ------------------------------------------------------------------ auto-assign (MAT-AUTO-001 / 002)
def _auto_rules(rs):
    mi = getattr(rs, "material_import", None)
    if mi is None or mi.auto_assign is None or mi.auto_unmatched is None:
        raise err(409, "MATERIAL_AUTO_RULES_MISSING", "config/rules/material_import.yaml has no auto_assign (MAT-AUTO-001) / auto_unmatched (MAT-AUTO-002) section.",
                  "Add the two sections (see the shipped material_import.yaml), then reload the rules; nothing is assigned without them.")
    return mi.auto_assign, mi.auto_unmatched


def released_candidates(s) -> list[Candidate]:
    """RELEASED library materials only, by id (rule-file materials, proposed and revoked entries are never candidates)."""
    return [Candidate(m.material_id, m.name, m.family, tuple(m.data.get("processes") or ()), m.released_fingerprint or m.fingerprint)
            for m in s.query(MaterialProposal).filter(MaterialProposal.released.is_(True)).order_by(MaterialProposal.material_id)]


def _snap(a: Optional[BodyMaterialAssignment]) -> Optional[dict]:
    return None if a is None else {"material_id": a.material_id, "source": a.source, "basis": a.basis or "manual", "rule_id": a.basis_rule_id,
                                   "by": a.assigned_by, "at": a.assigned_at.isoformat()}


def auto_state(s, rs, uid: int) -> dict:
    """What the assignment table needs to show the Auto-assign button: are the rules there, how many released materials exist, the last run."""
    mi = getattr(rs, "material_import", None)
    last = s.query(MaterialAutoRun).filter(MaterialAutoRun.upload_id == uid, MaterialAutoRun.undone_at.is_(None)).order_by(MaterialAutoRun.id.desc()).first()
    return {"available": bool(mi is not None and mi.auto_assign is not None and mi.auto_unmatched is not None),
            "rule_id": MAPPING_RULE, "released_library_count": s.query(MaterialProposal).filter(MaterialProposal.released.is_(True)).count(),
            "last_run": None if last is None else {"id": last.id, "by": last.actor, "at": last.at.isoformat(), "count": len(last.changes), "rule_id": last.rule_id,
                                                   "rule_version": last.rule_version},
            "can_undo": last is not None}


def compute_auto_preview(s, rs, up, scope: str, indexes, roles, process_families, replace_manual: bool) -> dict:
    """The deterministic preview: one row per body in scope (status will_assign / keep_manual / no_match / ambiguous / excluded / unchanged),
    summary counts and the hash of every input. Writes nothing."""
    aa, un = _auto_rules(rs)
    mi = rs.material_import
    ph = mi.placeholder_material.placeholder_material_id
    lib = released_candidates(s)
    asg = assignments_for(s, up.id)
    n_bodies = len(up.ingest["assembly"]["bodies"])
    for i in indexes or []:
        if not 0 <= i < n_bodies:
            raise err(422, "BODY_UNKNOWN", f"Body index {i} does not exist (bodies 0..{n_bodies - 1}).", "Use the index from GET /api/uploads/{id}/bodies.")
    parts_by = {}
    for p in up.parts:
        i = body_index_of(p.part_no)
        if i is not None:
            parts_by[i] = p.part_no
    rows, not_in_scope = [], 0
    for b in body_state(rs, up, s):
        i = b["index"]
        a = asg.get(i)
        in_scope = (scope == "all" or (scope == "unassigned" and a is None) or (scope == "selected" and i in (indexes or []))
                    or (scope == "role" and b["role"] in (roles or [])) or (scope == "process_family" and b["process_family"] in (process_families or [])))
        if not in_scope:
            not_in_scope += 1
            continue
        cur = _snap(a)
        row = {"index": i, "label": b["label"], "part_no": b["part_no"], "name": b["name"], "role": b["role"], "process_family": b["process_family"],
               "include": b["include"], "current": cur, "confirmed_material_id": b["confirmed_material_id"], "suggestion": None, "rule_id": None,
               "reason": "", "hint": "", "status": "", "replaces": None, "candidates": []}
        if not b["include"]:
            row.update(status="excluded", reason="Excluded from the model on the confirm step: auto-assign never touches excluded bodies.")
        elif a is not None and (a.basis or "manual") == "manual" and not replace_manual:
            row.update(status="keep_manual", reason=f"Your manual choice {a.material_id} (by {a.assigned_by}) is kept.",
                       hint="Tick 'also replace manual choices' to let auto-assign replace it.")
        elif a is None and b["confirmed_material_id"] and b["confirmed_material_id"] != ph and not replace_manual:
            row.update(status="keep_manual", reason=f"The material chosen at confirmation ({b['confirmed_material_id']}) is kept: it is not the placeholder.",
                       hint="Tick 'also replace manual choices' to let auto-assign replace it.")
        else:
            sg = suggest(aa, un, b["role"], b["process_family"], lib)
            row.update(status=sg.status, rule_id=sg.rule_id, reason=sg.reason, hint=sg.hint, candidates=sg.candidates, mapping_index=sg.mapping_index)
            if sg.status == "will_assign":
                row["suggestion"] = {"material_id": sg.material_id, "name": sg.material_name}
                if a is not None and a.material_id == sg.material_id and (a.basis or "manual") == "auto" and a.basis_rule_id == sg.rule_id:
                    row.update(status="unchanged", reason=f"Already auto-assigned {sg.material_id} ({sg.rule_id}).", hint="")
                else:
                    row["replaces"] = None if a is None else (a.basis or "manual")
                    if a is not None:
                        row["reason"] += f" Replaces the {'manual' if row['replaces'] == 'manual' else 'earlier auto'} assignment {a.material_id}."
            elif a is None and b["confirmed_material_id"] and b["confirmed_material_id"] != ph:
                row["reason"] += f" The confirmation's material {b['confirmed_material_id']} stays."
        rows.append(row)
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in STATUSES}
    counts.update(in_scope=len(rows), not_in_scope=not_in_scope, replaces_manual=sum(1 for r in rows if r["status"] == "will_assign" and r["replaces"] == "manual"))
    groups: dict[tuple, dict] = {}
    for r in rows:
        if r["status"] in ("no_match", "ambiguous"):
            g = groups.setdefault((r["status"], r["reason"], r["hint"]), {"status": r["status"], "reason": r["reason"], "hint": r["hint"], "count": 0, "labels": []})
            g["count"] += 1
            g["labels"].append(r["label"])
    h = input_hash({"v": 1, "upload": up.id, "status": up.status, "ruleset": rs.ruleset_id, "scope": scope, "indexes": sorted(indexes or []), "roles": sorted(roles or []),
                    "process_families": sorted(process_families or []), "replace_manual": bool(replace_manual),
                    "rules": [aa.rule_id, aa.version, un.rule_id, un.version], "library": [[c.id, c.fingerprint] for c in lib],
                    "rows": [[r["index"], r["status"], (r["suggestion"] or {}).get("material_id"), r["rule_id"], r["current"], r["confirmed_material_id"], r["role"], r["process_family"]] for r in rows]})
    return {"upload_id": up.id, "ruleset_id": rs.ruleset_id, "rule_id": aa.rule_id, "rule_version": aa.version, "unmatched_rule_id": un.rule_id,
            "unmatched_rule_version": un.version, "ambiguous_policy": un.ambiguous_policy, "scope": scope, "replace_manual": bool(replace_manual),
            "released_library_count": len(lib), "preview_hash": h, "counts": counts, "groups": sorted(groups.values(), key=lambda g: (g["status"], g["reason"])),
            "rows": rows,
            "note": "A preview only: nothing is assigned until you confirm it. Suggestions come from rules MAT-AUTO-001 / MAT-AUTO-002 (PLACEHOLDER mapping) and only "
                    "ever name RELEASED library materials."}


# ------------------------------------------------------------------ API
class ReleaseIn(BaseModel):
    released_by: str = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=2000, description="what was checked and against which source (datasheet, test report)")


class RevokeIn(BaseModel):
    revoked_by: str = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=2000)


class DiscardIn(BaseModel):
    discarded_by: str = Field(min_length=1, max_length=100)


class AssignItem(BaseModel):
    index: int = Field(ge=0)
    material_id: Optional[str] = Field(None, description="None clears the assignment (back to the confirmation's material)")


class AssignBulk(BaseModel):
    material_id: Optional[str] = None
    indexes: Optional[list[int]] = None
    roles: Optional[list[str]] = Field(None, description="confirmed role (or the proposed role before confirmation)")
    process_families: Optional[list[str]] = None
    only_unassigned: bool = False
    all_bodies: bool = Field(False, description="select every included body (needed when no other selector is given)")


class AssignIn(BaseModel):
    assigned_by: str = Field(min_length=1, max_length=100)
    items: list[AssignItem] = Field(default_factory=list)
    bulk: Optional[AssignBulk] = None
    note: str = Field(default="", max_length=500)


class AutoScopeIn(BaseModel):
    scope: str = Field("unassigned", pattern="^(unassigned|all|selected|role|process_family)$",
                       description="unassigned (default: bodies without an assignment) | all | selected (indexes) | role (roles) | process_family (process_families)")
    indexes: Optional[list[int]] = None
    roles: Optional[list[str]] = None
    process_families: Optional[list[str]] = None
    replace_manual: bool = Field(False, description="also replace manual assignments and the confirmation's own material (default: never)")


class AutoApplyIn(AutoScopeIn):
    preview_hash: str = Field(min_length=8, max_length=64, description="the preview_hash of the preview the person looked at")
    skip_indexes: list[int] = Field(default_factory=list, description="rows the person unticked in the preview")
    confirm: bool = False
    assigned_by: str = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=500)


class AutoUndoIn(BaseModel):
    assigned_by: str = Field(min_length=1, max_length=100)
    confirm: bool = False


def err(status: int, code: str, message: str, hint: str = "") -> HTTPException:
    return HTTPException(status, f"{code}: {message}" + (f" Hint: {hint}" if hint else ""))


def _who(request: Request, claimed: str) -> tuple[str, str]:
    """(actor, role): a named user's identity always wins over what the client sent."""
    p = current(request)
    if p is not None and not p.anonymous:
        return p.username, p.role
    return claimed.strip(), (p.role if p is not None else "")


def _need_rules(rs):
    try:
        return require_rules(rs, "material_import")
    except CrRuleError as e:
        raise err(e.status, e.code, e.message, e.hint)


def entry_dict(m: MaterialProposal) -> dict:
    return {"id": m.material_id, "name": m.name, "family": m.family, "status": m.status, "revision": m.revision, "verified": m.verified, "released": m.released,
            "data": m.data, "fingerprint": m.fingerprint, "source_note": m.source_note, "source_file": m.source_file, "source_sha256": m.source_sha256,
            "source_format": m.source_format, "imported_by": m.imported_by, "imported_at": m.imported_at.isoformat(),
            "released_by": m.released_by, "released_at": m.released_at.isoformat() if m.released_at else None, "release_note": m.release_note,
            "released_fingerprint": m.released_fingerprint, "revoked_by": m.revoked_by,
            "revoked_at": m.revoked_at.isoformat() if m.revoked_at else None, "revoke_note": m.revoke_note,
            "source": "library", "selectable": m.released}


def rule_material_dict(m) -> dict:
    return {"id": m.id, "name": m.id, "family": m.family, "density_kg_m3": m.density_kg_m3, "mass_allowance_pct": m.mass_allowance_pct,
            "rule_id": m.rule_id, "processes": list(m.processes), "source": "rules", "selectable": True}


def selectable(s, rs) -> list[dict]:
    rows = [rule_material_dict(m) for m in rs.materials.materials]
    for m in s.query(MaterialProposal).filter(MaterialProposal.released.is_(True)).order_by(MaterialProposal.material_id):
        rows.append({"id": m.material_id, "name": m.name, "family": m.family, "density_kg_m3": m.data["density_kg_m3"],
                     "mass_allowance_pct": m.data.get("mass_allowance_pct") or 0.0, "rule_id": None, "processes": list(m.data.get("processes") or []),
                     "source": "library", "selectable": True, "verified": True})
    return rows


def install_materials(app, st, sm, rules, db, get_upload):
    from .assembly_service import is_assembly_upload

    @app.get("/api/materials")
    def list_materials(s=Depends(db)):
        """Company rule-file materials (released data, read-only here) and the imported material proposals with their status."""
        rs = rules.active
        mi = getattr(rs, "material_import", None)
        return {"ruleset_id": rs.ruleset_id, "placeholder_files": list(rs.placeholder_files),
                "rules_file": mi is not None,
                "policy": None if mi is None else {
                    "import_limits": mi.import_limits.model_dump(), "release_policy": mi.release_policy.model_dump(),
                    "unreleased_use": mi.unreleased_use.model_dump(), "no_process_mapping": mi.no_process_mapping.model_dump(),
                    "placeholder_material": mi.placeholder_material.model_dump()},
                "rules": [rule_material_dict(m) for m in rs.materials.materials],
                "library": [entry_dict(m) for m in s.query(MaterialProposal).order_by(MaterialProposal.material_id)],
                "disclaimer": "Imported materials are PROPOSALS: unverified until an engineer releases them; they never change materials.yaml. "
                              "Values are placeholders until the engineers release real data."}

    @app.post("/api/materials/import")
    async def import_materials(request: Request, file: UploadFile = File(...), source_note: str = Form(""), imported_by: str = Form(""),
                               dry_run: bool = Form(False), s=Depends(db)):
        """Validate a CSV / YAML of materials and store them as unverified proposals (all or nothing; row-level errors).
        dry_run=true validates only and writes nothing."""
        rs = rules.active
        mi = _need_rules(rs)
        lim = mi.import_limits
        actor, role = _who(request, imported_by)
        if not actor:
            raise err(422, "MAT_IMPORTER_MISSING", "Say who is importing (imported_by).", "Send imported_by with your name.")
        note = source_note.strip()
        if len(note) < lim.min_source_note_chars_count:
            raise err(422, "MAT_SOURCE_NOTE_MISSING", f"A source note of at least {lim.min_source_note_chars_count} characters is required (rule {lim.rule_id}).",
                      "Say where the numbers come from (datasheet, supplier, test report, engineer name).")
        data = await file.read()
        res = parse_library(file.filename or "materials", data, max_rows=lim.max_rows_count, max_chars=lim.max_text_chars_count,
                            existing_rule_ids={m.id for m in rs.materials.materials})
        existing = {m.material_id: m for m in s.query(MaterialProposal).all()}
        replaced, new = [], []
        for e in res.entries:
            old = existing.get(e["id"])
            if old is not None and old.released:
                res.errors.append(_row_err_released(e["id"], old))
            elif old is not None:
                replaced.append(e["id"])
            else:
                new.append(e["id"])
        if res.errors:
            res.entries = []
            audit.append(s, actor=actor, actor_role=role, action="material.import_rejected", entity_type="material", entity_id=file.filename or "",
                         to_state="rejected", detail={"file": file.filename, "sha256": res.sha256, "format": res.fmt, "rows": res.rows_read,
                                                      "errors": len(res.errors), "codes": sorted({e.code for e in res.errors}), "source_note": note[:200]})
            raise HTTPException(422, {"code": "MATERIAL_IMPORT_INVALID",
                                      "message": f"{len(res.errors)} error(s) in {file.filename}: nothing was imported (the file is accepted whole or not at all; rule {lim.rule_id}).",
                                      "hint": "Fix every listed row and import again. Imported materials are only proposals until an engineer releases them.",
                                      "rows_read": res.rows_read, "errors": [e.to_dict() for e in res.errors]})
        out = {"file": file.filename, "format": res.fmt, "sha256": res.sha256, "rows_read": res.rows_read, "new": new, "replaced": replaced,
               "aliases_applied": res.aliases_applied, "dry_run": dry_run, "entries": res.entries,
               "note": "Entries are UNVERIFIED proposals: they cannot be assigned to bodies until a user with the release_materials permission releases them."}
        if dry_run:
            return out
        for e in res.entries:
            old = existing.get(e["id"])
            fp = entry_fingerprint(e)
            vals = dict(name=e["name"], family=e["family"], data=e, fingerprint=fp, source_note=note, source_file=(file.filename or "")[:300],
                        source_sha256=res.sha256, source_format=res.fmt, imported_by=actor, imported_at=now(), verified=False, released=False,
                        released_by=None, released_at=None, release_note=None, released_fingerprint=None, revoked_by=None, revoked_at=None, revoke_note=None)
            if old is None:
                s.add(MaterialProposal(material_id=e["id"], revision=1, **vals))
            else:
                for k, v in vals.items():
                    setattr(old, k, v)
                old.revision += 1
        s.commit()
        audit.append(s, actor=actor, actor_role=role, action="material.imported", entity_type="material", entity_id=file.filename or "", to_state="proposed",
                     detail={"file": file.filename, "sha256": res.sha256, "format": res.fmt, "source_note": note, "new": new, "replaced": replaced,
                             "fingerprints": {e["id"]: entry_fingerprint(e) for e in res.entries}, "rule_id": lim.rule_id})
        from fastapi.responses import JSONResponse
        from fastapi.encoders import jsonable_encoder
        return JSONResponse(jsonable_encoder(out), status_code=201)

    def _entry(s, mid: str) -> MaterialProposal:
        m = s.query(MaterialProposal).filter(MaterialProposal.material_id == mid).first()
        if m is None:
            raise err(404, "MAT_NOT_FOUND", f"No imported material '{mid}'.", "GET /api/materials lists the imported proposals; rule-file materials are not changed here.")
        return m

    @app.post("/api/materials/{mid}/release")
    def release_material(mid: str, body: ReleaseIn, request: Request, s=Depends(db)):
        """Verify an imported material and release it for use (permission release_materials). Records who, when, why and the exact values."""
        mi = _need_rules(rules.active)
        pol = mi.release_policy
        actor, role = _who(request, body.released_by)
        m = _entry(s, mid)
        if m.released:
            raise err(409, "MAT_ALREADY_RELEASED", f"'{mid}' was released by {m.released_by}.", "Revoke it first if the data changed, then import and release the new revision.")
        note = body.note.strip()
        if pol.require_release_note and len(note) < pol.min_release_note_chars_count:
            raise err(422, "MAT_RELEASE_NOTE_MISSING", f"A release note of at least {pol.min_release_note_chars_count} characters is required (rule {pol.rule_id}).",
                      "Say what you checked and against which source (datasheet, test).")
        if not pol.releaser_may_be_importer and actor == m.imported_by:
            raise err(403, "MAT_RELEASE_SELF", f"'{actor}' imported '{mid}' and may not also release it (rule {pol.rule_id}).",
                      "Ask a second person with the release_materials permission.")
        before = m.status
        m.released, m.verified = True, True
        m.released_by, m.released_at, m.release_note, m.released_fingerprint = actor, now(), note, m.fingerprint
        m.revoked_by = m.revoked_at = m.revoke_note = None
        s.commit()
        audit.append(s, actor=actor, actor_role=role, action="material.released", entity_type="material", entity_id=mid, from_state=before, to_state="released",
                     detail={"revision": m.revision, "fingerprint": m.fingerprint, "note": note, "imported_by": m.imported_by, "source_note": m.source_note,
                             "values": m.data, "rule_id": pol.rule_id})
        return entry_dict(m)

    @app.post("/api/materials/{mid}/revoke")
    def revoke_material(mid: str, body: RevokeIn, request: Request, s=Depends(db)):
        """Withdraw a release. Bodies that still use it keep it but carry a MAT-IMP-001 finding."""
        mi = _need_rules(rules.active)
        pol = mi.release_policy
        actor, role = _who(request, body.revoked_by)
        m = _entry(s, mid)
        if not m.released:
            raise err(409, "MAT_NOT_RELEASED", f"'{mid}' is {m.status}, not released.", "Only a released material can be revoked.")
        note = body.note.strip()
        if len(note) < pol.min_release_note_chars_count:
            raise err(422, "MAT_RELEASE_NOTE_MISSING", f"A note of at least {pol.min_release_note_chars_count} characters is required (rule {pol.rule_id}).", "Say why the release is withdrawn.")
        m.released, m.verified = False, False
        m.revoked_by, m.revoked_at, m.revoke_note = actor, now(), note
        s.commit()
        n = s.query(BodyMaterialAssignment).filter(BodyMaterialAssignment.material_id == mid).count()
        audit.append(s, actor=actor, actor_role=role, action="material.revoked", entity_type="material", entity_id=mid, from_state="released", to_state="revoked",
                     detail={"note": note, "bodies_still_assigned": n, "rule_id": pol.rule_id})
        return {**entry_dict(m), "bodies_still_assigned": n}

    @app.post("/api/materials/{mid}/discard")
    def discard_material(mid: str, body: DiscardIn, request: Request, s=Depends(db)):
        """Delete a proposal that was never released and is not assigned to any body."""
        actor, role = _who(request, body.discarded_by)
        m = _entry(s, mid)
        if m.released:
            raise err(409, "MAT_ALREADY_RELEASED", f"'{mid}' is released.", "Revoke it first.")
        n = s.query(BodyMaterialAssignment).filter(BodyMaterialAssignment.material_id == mid).count()
        if n:
            raise err(409, "MAT_IN_USE", f"'{mid}' is still assigned to {n} body/bodies.", "Clear or change those assignments first.")
        s.delete(m)
        s.commit()
        audit.append(s, actor=actor, actor_role=role, action="material.discarded", entity_type="material", entity_id=mid, from_state=m.status, to_state="discarded",
                     detail={"fingerprint": m.fingerprint, "source_file": m.source_file})
        return {"discarded": mid}

    # -------------------------------------------------------------- per-body assignment
    @app.get("/api/uploads/{uid}/materials")
    def upload_materials(uid: int, s=Depends(db)):
        """Per-body material assignment state of an assembly upload: each body's role / process family / current material, the
        placeholder indicator (MAT-IMP-005), the materials that may be assigned and the MAT-IMP findings."""
        s.expire_all()
        up = get_upload(s, uid)
        if not is_assembly_upload(up):
            raise err(404, "NOT_AN_ASSEMBLY", f"upload {uid} has no multi-body record; per-body assignment applies to assemblies.", "Use PUT /api/parts/{part_no}/material for single parts.")
        rs = rules.active
        mi = getattr(rs, "material_import", None)
        rows = body_state(rs, up, s)
        inc = [r for r in rows if r["include"]]
        lib = lib_lookup(s, rs)
        findings = material_findings(rs, lib, [(r["label"], r["material_id"]) for r in inc])
        n_ph = sum(1 for r in inc if r["placeholder"])
        n_none = sum(1 for r in inc if r["material_id"] is None)
        ph = mi.placeholder_material.placeholder_material_id if mi is not None else None
        if mi is not None and n_ph:
            findings.append(placeholder_dict(mi, n_ph, len(inc), [r["label"] for r in inc if r["placeholder"]], n_none))
        return {"upload_id": uid, "status": up.status, "ruleset_id": rs.ruleset_id, "rules_file": mi is not None, "placeholder_material_id": ph,
                "counts": {"bodies": len(rows), "included": len(inc), "skipped": len(rows) - len(inc),
                           "deleted": len(up.ingest["assembly"]["bodies"]) - len(rows), "assigned": sum(1 for r in inc if r["assignment"]), "on_placeholder": n_ph,
                           "without_material": n_none, "auto_assigned": sum(1 for r in inc if r["assignment"] and r["assignment"]["basis"] == "auto")},
                "auto": auto_state(s, rs, uid),
                "bodies": rows, "selectable": selectable(s, rs), "findings": findings,
                "note": "Bodies without an assignment keep the material of the confirmation (the placeholder). Assignments are stored per upload and survive re-confirmation."}

    @app.put("/api/uploads/{uid}/materials/assignments")
    def assign_materials(uid: int, body: AssignIn, request: Request, s=Depends(db)):
        """Assign released materials (rule-file or library) to bodies: single items and / or one bulk selection (by role, process
        family, indexes, only unassigned). material_id null clears an assignment. Parts of a READY upload change at once (no geometry
        is touched); otherwise the assignment is applied when the bodies are confirmed."""
        up = get_upload(s, uid)
        rs = rules.active
        _need_rules(rs)
        if not is_assembly_upload(up):
            raise err(409, "NOT_AN_ASSEMBLY", f"upload {uid} is not a multi-body assembly.", "Use PUT /api/parts/{part_no}/material for single parts.")
        if up.status not in ("AWAITING_CONFIRMATION", "READY"):
            raise err(409, "ASSEMBLY_NOT_READY", f"upload is {up.status}; materials can be assigned once the bodies are read (AWAITING_CONFIRMATION) or confirmed (READY).",
                      "Wait for the import to finish.")
        if not body.items and body.bulk is None:
            raise err(422, "ASSIGN_EMPTY", "Nothing to assign.", "Send items [{index, material_id}] and / or a bulk selection.")
        actor, role = _who(request, body.assigned_by)
        n_bodies = len(up.ingest["assembly"]["bodies"])
        rows = {r["index"]: r for r in body_state(rs, up, s)}
        lib = {m.material_id: m for m in s.query(MaterialProposal).all()}
        rule_ids = {m.id for m in rs.materials.materials}

        def check(mid):
            if mid is None:
                return None
            if mid in rule_ids:
                return "rules"
            m = lib.get(mid)
            if m is None:
                raise err(422, "MAT_UNKNOWN", f"Material '{mid}' is neither in materials.yaml nor in the imported library.",
                          f"Rule-file materials: {', '.join(sorted(rule_ids))}. Imported: {', '.join(sorted(lib)) or '(none)'}.")
            if not m.released:
                raise err(422, "MAT_NOT_RELEASED", f"Material '{mid}' is {m.status}: only released materials can be assigned.",
                          "Ask a user with the release_materials permission (engineer) to verify and release it (Materials page).")
            return "library"

        target: dict[int, Optional[str]] = {}
        for it in body.items:
            if it.index >= n_bodies:
                raise err(422, "BODY_UNKNOWN", f"Body index {it.index} does not exist (bodies 0..{n_bodies - 1}).", "Use the index from GET /api/uploads/{id}/bodies.")
            if it.index not in rows:
                raise err(409, "BODY_DELETED", f"Body index {it.index} is deleted from this assembly.", "Restore it from the Deleted bodies list first.")
            if it.index in target:
                raise err(422, "BODY_DUPLICATE", f"Body index {it.index} is listed twice.", "")
            check(it.material_id)
            target[it.index] = it.material_id
        skipped = []
        if body.bulk is not None:
            b = body.bulk
            if not (b.indexes or b.roles or b.process_families or b.all_bodies):
                raise err(422, "BULK_NEEDS_SELECTOR", "A bulk assignment needs a selector.", "Give indexes, roles, process_families, or all_bodies=true.")
            check(b.material_id)
            for i in b.indexes or []:
                if not 0 <= i < n_bodies:
                    raise err(422, "BODY_UNKNOWN", f"Body index {i} does not exist (bodies 0..{n_bodies - 1}).", "")
                if i not in rows:
                    raise err(409, "BODY_DELETED", f"Body index {i} is deleted from this assembly.", "Restore it from the Deleted bodies list first.")
            for i, r in sorted(rows.items()):
                if b.indexes and i not in b.indexes:
                    continue
                if b.roles and r["role"] not in b.roles:
                    continue
                if b.process_families and r["process_family"] not in b.process_families:
                    continue
                if b.only_unassigned and r["assignment"] is not None:
                    continue
                if not r["include"] and not (b.indexes and i in b.indexes):
                    skipped.append(r["label"])
                    continue
                if i not in target:
                    target[i] = b.material_id
        existing = assignments_for(s, uid)
        changes = []
        for i in sorted(target):
            new = target[i]
            old = existing.get(i)
            old_mat = old.material_id if old else None
            if new == old_mat and (old is None or (old.basis or "manual") == "manual"):
                continue
            if new is None:
                s.delete(old)
            else:
                src = check(new)
                if old is None:
                    s.add(BodyMaterialAssignment(upload_id=uid, body_index=i, material_id=new, source=src, assigned_by=actor, assigned_at=now(), basis="manual"))
                else:
                    old.material_id, old.source, old.assigned_by, old.assigned_at, old.basis, old.basis_rule_id = new, src, actor, now(), "manual", None
            changes.append({"index": i, "label": rows[i]["label"], "part_no": rows[i]["part_no"], "from": old_mat or f"(confirmation: {rows[i]['confirmed_material_id'] or 'none'})", "to": new})
        s.flush()
        applied_parts = _sync_parts(s, up, uid, {c["index"] for c in changes})
        s.commit()
        if changes:
            audit.append(s, actor=actor, actor_role=role, action="material.assigned", entity_type="upload", entity_id=str(uid), from_state=up.status, to_state=up.status,
                         detail={"upload_id": uid, "filename": up.filename, "count": len(changes), "changes": changes, "note": body.note, "skipped_excluded": skipped,
                                 "parts_updated": applied_parts})
        view = upload_materials(uid, s)
        return {**view, "changed": changes, "skipped_excluded": skipped, "parts_updated": applied_parts}


    # -------------------------------------------------------------- auto-assign (preview -> confirmed apply -> undo)
    def _auto_upload(s, uid: int):
        up = get_upload(s, uid)
        _need_rules(rules.active)
        if not is_assembly_upload(up):
            raise err(409, "NOT_AN_ASSEMBLY", f"upload {uid} is not a multi-body assembly.", "Auto-assign works per body of an assembly upload; single parts use PUT /api/parts/{part_no}/material.")
        if up.status not in ("AWAITING_CONFIRMATION", "READY"):
            raise err(409, "ASSEMBLY_NOT_READY", f"upload is {up.status}; materials can be assigned once the bodies are read (AWAITING_CONFIRMATION) or confirmed (READY).",
                      "Wait for the import to finish.")
        return up

    def _check_scope(b: AutoScopeIn):
        need = {"selected": b.indexes, "role": b.roles, "process_family": b.process_families}
        if b.scope in need and not need[b.scope]:
            raise err(422, "AUTO_SCOPE_NEEDS_SELECTOR", f"Scope '{b.scope}' needs a selection.",
                      {"selected": "Send indexes [body indexes].", "role": "Send roles [role ids].", "process_family": "Send process_families [family ids]."}[b.scope])

    @app.post("/api/uploads/{uid}/materials/auto-preview")
    def auto_preview(uid: int, body: AutoScopeIn, s=Depends(db)):
        """PREVIEW of an auto-assign: per body the suggested RELEASED library material, its rule (MAT-AUTO-001 / 002), the reason and a status
        (will_assign / keep_manual / no_match / ambiguous / excluded / unchanged), summary counts and a stable input hash. Writes nothing."""
        s.expire_all()
        up = _auto_upload(s, uid)
        _check_scope(body)
        return compute_auto_preview(s, rules.active, up, body.scope, body.indexes, body.roles, body.process_families, body.replace_manual)

    @app.post("/api/uploads/{uid}/materials/auto-apply")
    def auto_apply(uid: int, body: AutoApplyIn, request: Request, s=Depends(db)):
        """APPLY a confirmed auto-assign: recomputes the preview on the server, refuses (AUTO_PREVIEW_STALE) when its hash differs from the one the
        person saw, then writes only the will_assign rows that were not unticked, with basis 'auto' and the rule id. One audit entry + a run record for undo."""
        s.expire_all()
        up = _auto_upload(s, uid)
        rs = rules.active
        _check_scope(body)
        actor, role = _who(request, body.assigned_by)
        if not actor:
            raise err(422, "ASSIGNER_MISSING", "Say who is assigning (assigned_by).", "Send assigned_by with your name.")
        if not body.confirm:
            raise err(422, "AUTO_CONFIRM_REQUIRED", "Auto-assign changes assignments, so it needs confirm=true after the person looked at the preview.", "Preview first, then apply with confirm=true.")
        pv = compute_auto_preview(s, rs, up, body.scope, body.indexes, body.roles, body.process_families, body.replace_manual)
        if pv["preview_hash"] != body.preview_hash:
            raise err(409, "AUTO_PREVIEW_STALE", "The bodies, assignments, released materials or rules changed since this preview was made.",
                      "Preview again and check the new result before applying.")
        skip = set(body.skip_indexes)
        todo = [r for r in pv["rows"] if r["status"] == "will_assign" and r["index"] not in skip]
        if not todo:
            raise err(422, "AUTO_NOTHING_TO_APPLY", "No row would be assigned" + (" (all were unticked)." if skip and pv["counts"]["will_assign"] else "."),
                      "Nothing matched: " + ("import and release the materials the rows need on the Materials page, or assign by hand." if pv["counts"]["no_match"] else "change the scope or tick 'also replace manual choices'."))
        limit = rs.material_import.auto_unmatched.max_bodies_per_apply_count
        if len(todo) > limit:
            raise err(422, "AUTO_TOO_MANY", f"{len(todo)} assignments exceed the limit of {limit} per apply (rule {pv['unmatched_rule_id']}).", "Apply in smaller scopes (by role or process family).")
        existing = assignments_for(s, uid)
        changes = []
        for r in todo:
            i, new = r["index"], r["suggestion"]["material_id"]
            old = existing.get(i)
            before = _snap(old)
            if old is None:
                s.add(BodyMaterialAssignment(upload_id=uid, body_index=i, material_id=new, source="library", assigned_by=actor, assigned_at=now(),
                                             basis="auto", basis_rule_id=r["rule_id"]))
            else:
                old.material_id, old.source, old.assigned_by, old.assigned_at, old.basis, old.basis_rule_id = new, "library", actor, now(), "auto", r["rule_id"]
            changes.append({"index": i, "label": r["label"], "part_no": r["part_no"], "from": before, "to": {"material_id": new, "source": "library", "basis": "auto",
                            "rule_id": r["rule_id"], "by": actor, "at": None}, "reason": r["reason"]})
        s.flush()
        for c_ in changes:
            c_["to"]["at"] = assignments_for(s, uid)[c_["index"]].assigned_at.isoformat()
        applied_parts = _sync_parts(s, up, uid, {c_["index"] for c_ in changes})
        scope = {"scope": body.scope, "indexes": body.indexes, "roles": body.roles, "process_families": body.process_families, "replace_manual": body.replace_manual,
                 "skipped_by_person": sorted(skip & {r["index"] for r in pv["rows"] if r["status"] == "will_assign"})}
        run = MaterialAutoRun(upload_id=uid, actor=actor, ruleset_id=rs.ruleset_id, rule_id=pv["rule_id"], rule_version=pv["rule_version"], preview_hash=pv["preview_hash"],
                              scope=scope, changes=changes)
        s.add(run)
        s.commit()
        audit.append(s, actor=actor, actor_role=role, action="material.auto_assigned", entity_type="upload", entity_id=str(uid), from_state=up.status, to_state=up.status,
                     detail={"upload_id": uid, "filename": up.filename, "run_id": run.id, "count": len(changes), "rule_id": pv["rule_id"], "rule_version": pv["rule_version"],
                             "unmatched_rule_id": pv["unmatched_rule_id"], "unmatched_rule_version": pv["unmatched_rule_version"], "ruleset_id": rs.ruleset_id,
                             "preview_hash": pv["preview_hash"], "scope": scope, "changes": changes, "note": body.note, "parts_updated": applied_parts,
                             "replaced_manual": sum(1 for c_ in changes if c_["from"] and c_["from"]["basis"] == "manual"),
                             "not_assigned": {k: pv["counts"][k] for k in ("keep_manual", "no_match", "ambiguous", "excluded", "unchanged")}})
        view = upload_materials(uid, s)
        return {**view, "changed": changes, "run_id": run.id, "parts_updated": applied_parts, "skipped_excluded": [], "rule_id": pv["rule_id"], "rule_version": pv["rule_version"]}

    @app.post("/api/uploads/{uid}/materials/auto-undo")
    def auto_undo(uid: int, body: AutoUndoIn, request: Request, s=Depends(db)):
        """Undo the LAST auto-assign of this upload: each row it changed goes back to exactly what it was (including 'no assignment'), unless
        someone changed that row since, in which case it is left alone and listed."""
        up = _auto_upload(s, uid)
        rs = rules.active
        actor, role = _who(request, body.assigned_by)
        if not actor:
            raise err(422, "ASSIGNER_MISSING", "Say who is undoing (assigned_by).", "Send assigned_by with your name.")
        if not body.confirm:
            raise err(422, "AUTO_CONFIRM_REQUIRED", "Undo changes assignments, so it needs confirm=true.", "Send confirm=true after the person agreed.")
        run = s.query(MaterialAutoRun).filter(MaterialAutoRun.upload_id == uid, MaterialAutoRun.undone_at.is_(None)).order_by(MaterialAutoRun.id.desc()).first()
        if run is None:
            raise err(404, "AUTO_NOTHING_TO_UNDO", "There is no auto-assign of this upload to undo.", "Only the most recent, not yet undone auto-assign can be undone.")
        existing = assignments_for(s, uid)
        restored, skipped = [], []
        for c_ in run.changes:
            i, cur, to = c_["index"], existing.get(c_["index"]), c_["to"]
            same = cur is not None and (cur.material_id, cur.basis, cur.basis_rule_id, cur.assigned_by) == (to["material_id"], "auto", to["rule_id"], to["by"])
            if not same:
                skipped.append({"index": i, "label": c_["label"], "reason": "changed since the auto-assign (by someone else or by a later assignment): left as it is"})
                continue
            fr = c_["from"]
            if fr is None:
                s.delete(cur)
            else:
                cur.material_id, cur.source, cur.basis, cur.basis_rule_id, cur.assigned_by = fr["material_id"], fr["source"], fr["basis"], fr["rule_id"], fr["by"]
                cur.assigned_at = datetime.fromisoformat(fr["at"])
            restored.append({"index": i, "label": c_["label"], "from": to["material_id"], "to": None if fr is None else fr["material_id"]})
        s.flush()
        applied_parts = _sync_parts(s, up, uid, {r_["index"] for r_ in restored})
        run.undone_at, run.undone_by = now(), actor
        s.commit()
        audit.append(s, actor=actor, actor_role=role, action="material.auto_undone", entity_type="upload", entity_id=str(uid), from_state=up.status, to_state=up.status,
                     detail={"upload_id": uid, "run_id": run.id, "restored": restored, "skipped_changed_since": skipped, "ruleset_id": rs.ruleset_id, "parts_updated": applied_parts})
        view = upload_materials(uid, s)
        return {**view, "restored": restored, "skipped": skipped, "run_id": run.id, "parts_updated": applied_parts}


def _sync_parts(s, up, uid: int, indexes) -> int:
    """For a READY upload the parts' material id follows the assignments (same parts, same geometry: only the material id changes)."""
    if up.status != "READY":
        return 0
    asg = assignments_for(s, uid)
    conf = {b_["index"]: b_["material_id"] for b_ in (up.confirm or {}).get("bodies", [])}
    n = 0
    for p in up.parts:
        i = body_index_of(p.part_no)
        if i is None or i not in indexes:
            continue
        p.material_id = asg[i].material_id if i in asg else conf.get(i)
        n += 1
    return n


def _row_err_released(mid, old):
    from dronecad.materials.library import RowError
    return RowError(0, "MAT_ALREADY_RELEASED", f"id '{mid}' is already released (by {old.released_by}); an import never overwrites a released material.",
                    "Use a new id for the new revision, or revoke the old release first (Materials page).", "id", mid)
