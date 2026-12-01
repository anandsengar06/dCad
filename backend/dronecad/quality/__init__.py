"""Inspection and quality plan derived from the design's tolerances (docs/QUALITY_PLAN.md).

characteristics : key characteristics per part / interface / finished unit: nominal, tolerance (process-achievable from
                  dfm_processes.yaml or the tighter functional tolerance from quality.yaml), classification, gauge (10:1 / 4:1
                  accuracy rule), datum scheme
stacks          : worst-case and RSS tolerance stack-ups at the interfaces that matter, margins and dominant tolerances
sampling        : deterministic sample-size lookup in the ISO 2859-1 / Z1.4-like table stored in quality.yaml
plan            : sampling / SPC / gauge R&R, control plan, incoming and tooling inspection, weigh-and-balance acceptance and
                  the QC checkpoint list (ids QC-<station>-<nn>, exported as data for the work-instruction module)
report          : inspection_plan.md, control_plan.csv, characteristics.csv, the printable FAI form (HTML / Markdown)

RULE-CHECKED ONLY: not a structural analysis, not a measurement-system qualification, not an airworthiness certification.
Rule values are PLACEHOLDER until the company releases them. Deterministic: no randomness, sorted output.
"""
import re

DISCLAIMER = ("Quality plan: rule-checked inspection planning against the configured rule set (quality.yaml, dfm_processes.yaml, "
              "balance.yaml). NOT a structural analysis, NOT a measurement-system qualification (gauge R&R items are reminders) and "
              "NOT an airworthiness certification. Sampling tables are ISO 2859-1 / ANSI Z1.4-LIKE example data - verify against the "
              "standard. Rule values marked PLACEHOLDER are examples, not approved engineering or quality data.")

# Checkpoint id scheme shared with the work-instruction module (docs/QUALITY_PLAN.md): QC-<station>-<nn>, station = 3 capital
# letters from quality.yaml stations (QLT-QC-001), nn = 2+ digit sequence within the station in plan order.
CHECKPOINT_ID_PATTERN = re.compile(r"^QC-[A-Z]{3}-[0-9]{2,}$")


def checkpoint_id(station: str, n: int) -> str:
    if not re.fullmatch(r"[A-Z]{3}", station or "") or n < 1:
        raise QualityError("BAD_CHECKPOINT_ID", f"Cannot form a checkpoint id from station {station!r} and number {n!r}.",
                           "Station codes are 3 capital letters (quality.yaml stations); numbers start at 1.")
    return f"QC-{station}-{n:02d}"


class QualityError(Exception):
    """The quality plan cannot be computed. Always actionable: code + message + hint."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}
