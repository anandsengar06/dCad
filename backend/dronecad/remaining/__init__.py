"""Remaining-scope capabilities (docs/REMAINING_SCOPE.md): servo linkage kinematics, living hinge, mesh sliver guard, snapshot parity.

Pure, deterministic functions. Nothing here changes user geometry; every finding carries a rule_id from remaining.yaml (RMN-*)."""
from __future__ import annotations


class RemainingError(Exception):
    """A remaining-scope feature cannot run or the input is wrong. Always actionable: code + message + hint (+ HTTP status)."""

    def __init__(self, code: str, message: str, hint: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.hint, self.status = code, message, hint, status

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}


DISCLAIMER = ("Rule-checked, kinematic / geometric screening only: not a structural analysis, not a fatigue assessment and not an airworthiness "
              "certification. All rule values are PLACEHOLDER until company engineers release real ones.")


def require_remaining(rs):
    """The typed remaining.yaml of rule set `rs`, or REMAINING_RULES_MISSING (409). Never a silent default."""
    f = getattr(rs, "remaining", None)
    if f is None:
        raise RemainingError("REMAINING_RULES_MISSING", f"Rule set {rs.ruleset_id} has no remaining.yaml, so the linkage, living-hinge, fuselage quick-release, "
                             "mesh-guard and snapshot-parity checks cannot be used.",
                             "Add config/rules/remaining.yaml (a shipped placeholder copy exists) through the rule approval flow.", 409)
    return f
