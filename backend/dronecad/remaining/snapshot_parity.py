"""Snapshot parity (rule RMN-SNP-001) - INTERPRETATION of the open item 'snapshot parity' (see docs/REMAINING_SCOPE.md section 2).

Every design records `ruleset_id` (a content hash of the parsed rules) and DroneCAD stores a snapshot of every activated rule set so a design can be
re-run against exactly that set. Parity here = the snapshot STORED for a design is complete and still means what was recorded:
  1. it exists (else SNAPSHOT_MISSING),
  2. it still loads under the current code and schemas (else SNAPSHOT_INVALID - this is what breaks when the schemas move on),
  3. its content hashes to the recorded ruleset_id (else SNAPSHOT_HASH_MISMATCH: the stored copy was edited or the hash scheme changed),
  4. against the ACTIVE rule set: identical (PASS) or different (WARN SNAPSHOT_DIFFERS_FROM_ACTIVE with the changed rule ids, never an error: designs are valid
     only against their own rule set).
Read-only; it changes nothing.
"""
from __future__ import annotations

from dronecad.rules.diff import diff_data
from dronecad.rules.errors import RuleValidationError
from dronecad.rules.ruleset import compute_ruleset_id


def check(rules_manager, ruleset_id: str, rules) -> dict:
    """`rules` = RmnSnapshot (policy). Returns {verdict, findings, changes, ...} for one recorded rule set id."""
    rid = rules.rule_id
    F: list[dict] = []
    changes: list[dict] = []

    def add(check_, status, code, msg, hint=""):
        F.append({"check": f"snapshot.{check_}", "status": status, "code": code, "message": msg, "hint": hint, "rule_id": rid})
    active = rules_manager.active
    snap = None
    if not ruleset_id:
        add("exists", "FAIL" if rules.require_snapshot else "WARN", "SNAPSHOT_NO_RULESET_ID", "The design records no ruleset_id, so no snapshot can be compared.", "Regenerate the design.")
    else:
        try:
            snap = rules_manager.get_snapshot(ruleset_id)
            add("exists", "PASS", "SNAPSHOT_FOUND", f"Snapshot of rule set {ruleset_id} found and loaded.")
        except KeyError:
            add("exists", "FAIL" if rules.require_snapshot else "WARN", "SNAPSHOT_MISSING", f"No snapshot of rule set {ruleset_id} is stored: the design cannot be re-run against exactly its rules.",
                "Restore state/snapshots/<ruleset_id> from a backup.")
        except RuleValidationError as e:
            first = next((i for i in e.issues if getattr(i, "severity", "ERROR") == "ERROR"), None)
            add("loads", "FAIL", "SNAPSHOT_INVALID", f"The stored snapshot of {ruleset_id} no longer validates under the current schemas: {first.file + ': ' + first.message if first else 'see rule validation'}.",
                "The schemas moved on since the snapshot was taken; keep the matching code version to reproduce this design or migrate the snapshot through the rule approval flow.")
        except Exception as e:  # noqa: BLE001
            add("loads", "FAIL", "SNAPSHOT_UNREADABLE", f"The stored snapshot of {ruleset_id} could not be read: {e}.", "Restore it from a backup.")
    if snap is not None:
        h = compute_ruleset_id(snap.data)
        if h == ruleset_id and snap.ruleset_id == ruleset_id:
            add("hash", "PASS", "SNAPSHOT_HASH_OK", f"The snapshot content hashes to {ruleset_id}, as recorded.")
        else:
            add("hash", "FAIL", "SNAPSHOT_HASH_MISMATCH", f"The snapshot content hashes to {h}, but the design recorded {ruleset_id}: the stored copy changed or the hash scheme changed.",
                "Do not trust this design against that snapshot; restore the snapshot from a backup.")
        if rules.report_active_diff:
            if active.ruleset_id == ruleset_id:
                add("active", "PASS", "SNAPSHOT_EQUALS_ACTIVE", "The active rule set is the one this design was generated with.")
            else:
                ch = diff_data(snap.data, active.data)
                changes = [c.to_dict() for c in ch][: rules.max_listed_files_count]
                add("active", "WARN", "SNAPSHOT_DIFFERS_FROM_ACTIVE", f"The active rule set {active.ruleset_id} differs from the design's {ruleset_id}: {len(ch)} rule(s) added, removed or changed. "
                    "The design stays valid against its own rules; regenerate it to use the new ones.", "Open the change list; regenerate through 'New version' when the changes matter.")
    verdict = "FAIL" if any(f["status"] == "FAIL" for f in F) else "WARN" if any(f["status"] == "WARN" for f in F) else "PASS"
    return {"rule_id": rid, "ruleset_id": ruleset_id, "active_ruleset_id": active.ruleset_id, "verdict": verdict, "findings": F, "changes": changes,
            "changes_total": (len(diff_data(snap.data, active.data)) if (snap is not None and active.ruleset_id != ruleset_id) else 0)}
