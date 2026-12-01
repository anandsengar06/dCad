"""Assembly work instructions, jig and fixture definitions, torque and cure steps (the 'Assembly' gap).

parts     : WiPart (one part as the work instructions see it), classification (category / family / hardware method, WI-CLS-001),
            sub-assembly zones (wing L/R, fuselage, tail, final; WI-ZONE-001)
joints    : the joint graph - touching bounding boxes + generated joint hardware -> joints classified by joining method
            (screw, snap fit, press fit, bond, hot-melt / weld, insert-moulded, quick-release pin, hinge pin, ...), each with a rule id
sequence  : precedence (WI-PREC-*) + deterministic topological sort (WI-SEQ-001 tie-breakers) -> steps per station, torque and
            adhesive / cure data, quality checkpoints QC-<station>-<nn>, end-of-line tests, line balance against the takt of the
            production plan (DFM-PLANT-001), fixtures in the loop = cure (fixture-clamp) time / takt
fixtures  : jig and fixture definitions (datums, clamp points, material, quantity) and generated cradle saddles / base plates /
            drilling templates (DXF flat patterns + STEP) where the geometry allows; everything else is 'definition only'
report    : assembly_work_instructions.md / .csv from the same data (PDF is not produced: no PDF library is installed)
plan      : the entry point work_instructions(...)

Pure functions of (parts, rule set, volume, accepted choices). No randomness, sorted iteration, fixed tie-breakers.
RULE-CHECKED WORK INSTRUCTIONS ONLY - see DISCLAIMER.
"""

DISCLAIMER = ("Assembly work instructions generated from the configured rules (workinst.yaml) and the design geometry. They are rule-checked "
              "instructions, NOT a structural analysis, NOT a process qualification and NOT an airworthiness certification. Torque values, "
              "cure times, labour times and PPE text are PLACEHOLDER rule values that company engineers must replace with values from their "
              "qualified processes before use on a production line.")


class WorkInstError(Exception):
    """Work instructions cannot be generated. Always actionable: code + message + hint."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}
