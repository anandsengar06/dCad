"""Design for manufacture (DFM) and production planning.

geometry  : per-part mesh measurements (wall thickness, envelope, plate/tube shape, draft, undercuts, sharp inside corners)
feasibility: those measurements against the per-process limits of dfm_processes.yaml (every finding carries a rule_id)
cost      : estimate ranges per part and process (material, machine, labour, scrap, tooling amortisation), ranking, break-even
plan      : assembly-level production plan (BOM make/buy, joints, fixtures, takt/labour, capacity: tools and machines needed)
report    : production_plan.md / production_plan.csv from the same data

RULE CHECKS AND ESTIMATES ONLY: not a structural analysis, not a process qualification, not an airworthiness or production
approval. Rule values are PLACEHOLDER until the company releases them. Deterministic: no randomness, fixed sampling, sorted output.
"""

DISCLAIMER = ("Production plan: rule checks and cost/capacity ESTIMATES against the configured DFM rules (dfm_processes.yaml). "
              "Not a quote, not a structural analysis, not a process qualification and not an airworthiness or production approval. "
              "Rule values marked PLACEHOLDER are examples, not approved engineering or commercial data.")


class DfmError(Exception):
    """The production plan cannot be computed. Always actionable: code + message + hint."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}
