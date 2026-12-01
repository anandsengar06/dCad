"""Manufacturing technique catalogue and selector (docs/TECHNIQUES.md).

catalogue : pure suitability screening of every technique in techniques.yaml for a monthly volume, a part class and (optionally)
            one measured part: volume window, part class, DFM envelope / shape via the existing dfm.plan.feasibility
api       : GET /api/techniques, GET /api/techniques/{id}, technique choices per upload body / design (append-only, who / when)
db        : the technique_choices table

SCREENING ONLY: not a quote, not a process qualification, not a structural analysis and not an airworthiness certification.
Deterministic: catalogue order is the rule-file order; sorting has explicit tie-breaks.
"""

DISCLAIMER = ("Technique suitability: rule-based screening against techniques.yaml (volume window, part class) and dfm_processes.yaml "
              "(envelope and shape). Not a quote, not a process qualification, not a structural analysis and not an airworthiness "
              "certification. Rule values marked PLACEHOLDER are examples, not approved engineering or commercial data.")


class TechniqueError(Exception):
    """Always actionable: code + message + hint, with the HTTP status the API answers."""

    def __init__(self, code: str, message: str, hint: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.hint, self.status = code, message, hint, status

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}

    def detail(self) -> str:
        return f"{self.code}: {self.message} {self.hint}".strip()
