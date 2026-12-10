"""Monthly quantity drives the manufacturing process (docs/MONTHLY_QUANTITY.md).

recommend : pure functions: the quantity band (QTY-BND-*) of a stated monthly quantity, the technique it names per part class, the
            technique DroneCAD can generate meanwhile, one plain sentence per recommendation (with rule ids), tooling facts taken from
            existing rule values (dfm_processes.yaml), and whether a person's choice follows or overrides the recommendation
api       : GET/PUT/DELETE /api/projects/{pid}/monthly-quantity, GET /api/monthly-quantity/recommend

The quantity is optional per project. Not set = every technique choice behaves exactly as without the feature. A choice that differs
from the recommendation is recorded as an override (who / when / what was recommended), never silently replaced.
SCREENING ONLY: not a quote, not a process qualification, not a structural analysis and not an airworthiness certification.
"""

DISCLAIMER = ("Process recommendation from the monthly quantity: rule-based screening against monthly_quantity.yaml (QTY-* rules) and "
              "techniques.yaml. Rule-checked is not a structural analysis and not an airworthiness certification; not a quote and not a "
              "process qualification. Rule values marked PLACEHOLDER are examples, not approved engineering or commercial data.")


class QuantityError(Exception):
    """Always actionable: code + message + hint, with the HTTP status the API answers."""

    def __init__(self, code: str, message: str, hint: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.hint, self.status = code, message, hint, status

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}

    def detail(self) -> str:
        return f"{self.code}: {self.message} {self.hint}".strip()
