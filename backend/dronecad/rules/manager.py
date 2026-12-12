"""Versioned rule store with an approval gate.

Lifecycle of an edit:   validate_edit (live, no state)  ->  propose  ->  approve  ->  activate
 * An invalid edit is REFUSED: the active rule set never changes and the exact field/error is returned.
 * Activation needs an approval (by a different person by default) and a base that is still current.
 * Every step is appended to an audit log (who, when, what, diff). Activated sets are snapshotted so
   any design can later be re-run against the exact rule set it recorded.
 * On startup, if the files on disk are invalid, the last valid snapshot stays active and the issues
   are exposed in `startup_issues`.
"""
from __future__ import annotations

import json
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .diff import RuleChange, diff_data, unified_text_diff
from .errors import RuleValidationError, ValidationIssue
from .loader import read_texts, schema_set, validate_texts
from .ruleset import RuleSet


class ApprovalError(Exception):
    pass


@dataclass
class Proposal:
    proposal_id: str
    file: str
    author: str
    note: str
    base_ruleset_id: str
    new_text: str
    candidate_id: str
    text_diff: str
    rule_changes: list[RuleChange]
    warnings: list[ValidationIssue]
    status: str = "PENDING"                   # PENDING | APPROVED | ACTIVATED
    approved_by: str | None = None
    impact: dict | None = None

    def preview(self) -> dict:
        return {"proposal_id": self.proposal_id, "file": self.file, "status": self.status,
                "base_ruleset_id": self.base_ruleset_id, "candidate_ruleset_id": self.candidate_id,
                "rule_changes": [c.to_dict() for c in self.rule_changes],
                "warnings": [w.to_dict() for w in self.warnings],
                "affected_parts": self.impact}


class RuleSetManager:
    def __init__(self, rules_dir: Path, schema_dir: Path, state_dir: Path, *,
                 require_distinct_approver: bool = True,
                 clock: Callable[[], datetime] | None = None):
        self.rules_dir, self.schema_dir, self.state_dir = Path(rules_dir), Path(schema_dir), Path(state_dir)
        self.require_distinct_approver = require_distinct_approver
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.state_dir.mkdir(parents=True, exist_ok=True)
        (self.state_dir / "snapshots").mkdir(exist_ok=True)
        self._proposals: dict[str, Proposal] = {}
        self.impact_fn: Callable | None = None      # (old RuleSet, candidate RuleSet, rule_changes) -> dict; set by the app
        self.startup_issues: list[ValidationIssue] = []
        self._active = self._startup_load()

    # ------------------------------------------------------------------ state
    @property
    def active(self) -> RuleSet:
        return self._active

    @property
    def audit_path(self) -> Path:
        return self.state_dir / "audit.jsonl"

    def audit(self) -> list[dict]:
        if not self.audit_path.exists():
            return []
        return [json.loads(line) for line in self.audit_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _log(self, event: str, **fields):
        rec = {"ts": self._clock().isoformat(), "event": event, **fields}
        with self.audit_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")

    def _snapshot(self, rs: RuleSet):
        d = self.state_dir / "snapshots" / rs.ruleset_id
        for rel, text in rs.texts.items():
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        (self.state_dir / "active.json").write_text(json.dumps(
            {"ruleset_id": rs.ruleset_id, "file_versions": rs.file_versions}, indent=2), encoding="utf-8")

    def get_snapshot(self, ruleset_id: str) -> RuleSet:
        """Reload the exact rule set a design recorded, for reproduction."""
        d = self.state_dir / "snapshots" / ruleset_id
        if not d.is_dir():
            raise KeyError(f"no snapshot for rule set {ruleset_id}")
        rs, issues = validate_texts(read_texts(d), self.schema_dir)
        if rs is None:
            raise RuleValidationError(issues)
        return rs

    def _startup_load(self) -> RuleSet:
        rs, issues = validate_texts(read_texts(self.rules_dir), self.schema_dir)
        if rs is not None:
            self._snapshot(rs)
            self._log("startup_loaded", ruleset_id=rs.ruleset_id)
            return rs
        self.startup_issues = issues
        self._log("startup_invalid", issues=[i.to_dict() for i in issues if i.severity == "ERROR"])
        marker = self.state_dir / "active.json"
        if marker.exists():
            last = json.loads(marker.read_text(encoding="utf-8"))["ruleset_id"]
            try:
                rs = self.get_snapshot(last)
                self._log("startup_fallback", ruleset_id=last)
                return rs
            except (KeyError, RuleValidationError):
                pass
        raise RuleValidationError(issues)

    # ------------------------------------------------------------------ edits
    def validate_edit(self, rel: str, new_text: str) -> list[ValidationIssue]:
        """Live validation for the Admin editor. Pure: no state is changed."""
        texts = dict(self._active.texts)
        texts[rel] = new_text
        _, issues = validate_texts(texts, self.schema_dir)
        return issues

    def preview_edit(self, rel: str, new_text: str) -> dict:
        """Live preview for the Admin editor: validation issues, rule-level diff and impact on stored designs.
        Pure: nothing is stored, nothing is audited, the active rule set never changes."""
        texts = dict(self._active.texts)
        old_text = texts.get(rel, "")
        texts[rel] = new_text
        rs, issues = validate_texts(texts, self.schema_dir)
        out = {"valid": rs is not None, "issues": [i.to_dict() for i in issues], "rule_changes": [], "text_diff": "",
               "candidate_ruleset_id": rs.ruleset_id if rs else None, "affected_parts": None}
        if rs is not None:
            changes = diff_data(self._active.data, rs.data)
            out["rule_changes"] = [c.to_dict() for c in changes]
            out["text_diff"] = unified_text_diff(rel, old_text, new_text)
            if self.impact_fn:
                out["affected_parts"] = self.impact_fn(self._active, rs, changes)
        return out

    def propose(self, rel: str, new_text: str, author: str, note: str = "") -> Proposal:
        texts = dict(self._active.texts)
        old_text = texts.get(rel, "")
        texts[rel] = new_text
        rs, issues = validate_texts(texts, self.schema_dir)
        if rs is None:
            self._log("rejected", file=rel, author=author,
                      issues=[i.to_dict() for i in issues if i.severity == "ERROR"])
            raise RuleValidationError(issues)       # active set untouched
        p = Proposal(proposal_id=uuid.uuid4().hex[:10], file=rel, author=author, note=note,
                     base_ruleset_id=self._active.ruleset_id, new_text=new_text,
                     candidate_id=rs.ruleset_id, text_diff=unified_text_diff(rel, old_text, new_text),
                     rule_changes=diff_data(self._active.data, rs.data),
                     warnings=[i for i in issues if i.severity == "WARNING"])
        if self.impact_fn:
            p.impact = self.impact_fn(self._active, rs, p.rule_changes)
        self._proposals[p.proposal_id] = p
        self._log("proposed", proposal_id=p.proposal_id, file=rel, author=author, note=note,
                  base_ruleset_id=p.base_ruleset_id, candidate_ruleset_id=p.candidate_id,
                  diff=p.text_diff, rule_changes=[c.to_dict() for c in p.rule_changes])
        return p

    def approve(self, proposal_id: str, approver: str) -> Proposal:
        p = self._proposals[proposal_id]
        if self.require_distinct_approver and approver == p.author:
            raise ApprovalError("the author of a change cannot approve it")
        p.status, p.approved_by = "APPROVED", approver
        self._log("approved", proposal_id=proposal_id, approver=approver)
        return p

    def activate(self, proposal_id: str) -> RuleSet:
        p = self._proposals[proposal_id]
        if p.status != "APPROVED":
            raise ApprovalError("proposal must be approved before activation")
        if p.base_ruleset_id != self._active.ruleset_id:
            raise ApprovalError("stale proposal: the active rule set changed since it was proposed; re-propose")
        texts = dict(self._active.texts)
        texts[p.file] = p.new_text
        rs, issues = validate_texts(texts, self.schema_dir)      # re-validate right before writing
        if rs is None:
            raise RuleValidationError(issues)
        target = self.rules_dir / p.file
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(p.new_text)
        os.replace(tmp, target)                                   # atomic on POSIX
        self._snapshot(rs)
        self._active = rs
        p.status = "ACTIVATED"
        self._log("activated", proposal_id=proposal_id, file=p.file, author=p.author,
                  approver=p.approved_by, ruleset_id=rs.ruleset_id, base_ruleset_id=p.base_ruleset_id)
        return rs

    def apply_direct(self, rel: str, new_text: str, actor: str, note: str = "", expected_ruleset_id: str | None = None) -> RuleSet:
        """Single-person write used by the 'Fill in real rule values' screen (the owner chose no second-person approval there).
        Same validation as the loader; an invalid text is REFUSED and nothing is written. Atomic write, snapshot, audit."""
        if expected_ruleset_id is not None and expected_ruleset_id != self._active.ruleset_id:
            raise ApprovalError("stale: the active rule set changed since this text was built")
        texts = dict(self._active.texts)
        old_text = texts.get(rel, "")
        texts[rel] = new_text
        rs, issues = validate_texts(texts, self.schema_dir)
        if rs is None:
            self._log("rejected", file=rel, author=actor, issues=[i.to_dict() for i in issues if i.severity == "ERROR"])
            raise RuleValidationError(issues)
        base = self._active.ruleset_id
        target = self.rules_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new_text)
        os.replace(tmp, target)
        self._snapshot(rs)
        self._active = rs
        self._log("activated", file=rel, author=actor, approver=None, note=note, ruleset_id=rs.ruleset_id, base_ruleset_id=base,
                  single_person=True, diff=unified_text_diff(rel, old_text, new_text))
        return rs
