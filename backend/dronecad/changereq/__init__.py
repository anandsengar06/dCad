"""Change-request comparison of design version N against N+1 (docs/CHANGE_REQUESTS.md, rules CHG-* in changereq.yaml).

Pure functions only here (no database, no HTTP): diff.py compares two design snapshots, docs.py applies the CHG-DOC-001 dependency
map, carry.py lists the accepted choices that may be offered for carry-over. app/changereq_service.py builds the snapshots from
the database and exposes the endpoints. Nothing in this package changes a design; released versions are frozen.
"""
from __future__ import annotations

DISCLAIMER = ("RULE-CHECKED COMPARISON ONLY. This report lists what differs between two stored design versions and which documents "
              "were produced from the older one. It is not a structural, thermal, EMI, aerodynamic or airworthiness analysis. Rule values "
              "marked PLACEHOLDER are examples, not approved engineering data. A person decides what is accepted.")


class ChangeReqError(Exception):
    """Always actionable: code + message + hint (+ HTTP status for the API layer)."""

    def __init__(self, code: str, message: str, hint: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.hint, self.status = code, message, hint, status

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}
