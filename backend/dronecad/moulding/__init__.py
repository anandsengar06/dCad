"""Mould-ready geometry and moulding checks (docs/MOULDING.md).

parting  : pull direction (DFM pull-axis logic), core / cavity half per face, parting line loops and length, undercuts with a
           proposed side action (slide / lifter), through-hole shut-offs, signed draft per face against the moulding.yaml rule
draftfix : an optional DERIVED draft-corrected copy of simple prismatic / ribbed parts (planar side walls tilted about their
           parting-line edge); curved or complex faces are refused with a code and a hint, the source mesh is never changed
gating   : injection gates (count from the flow-length / wall rule), flow ratio per gate, weld-line locations, shot, clamp force
           and press; bead-foam wall / fusion-thickness / uniformity checks and fill-gun grid
ejection : ejector pin proposal on flat faces of the ejection (core) half, never on the cosmetic side
tooling  : shrink-scaled cavity size, warpage risk, cavities from the DFM cycle model, mould size / weight, SPI class, the per-part
           moulding report and the assembly tooling list
export   : core / cavity insert solids (STL, STEP when small enough), tooling_brief.md, report markdown / CSV

RULE CHECKS AND ESTIMATES ONLY: not a mould-flow simulation, not a tool design, not a structural analysis and not an
airworthiness certification. Deterministic (fixed sampling, sorted output); all units mm / g / N internally for geometry,
display in mm, tonnes and kg. Rule values are PLACEHOLDER until released.
"""

DISCLAIMER = ("Moulding report: rule checks and ESTIMATES against moulding.yaml (and dfm_processes.yaml). Not a mould-flow simulation, "
              "not a tool design or toolmaker approval, not a structural analysis and not an airworthiness certification. "
              "Rule values marked PLACEHOLDER are examples, not approved engineering data.")


class MouldingError(Exception):
    """A moulding step cannot be done. Always actionable: code + message + hint."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}
