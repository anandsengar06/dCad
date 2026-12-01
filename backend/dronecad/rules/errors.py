from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class ValidationIssue:
    """One precisely located problem in a rule file."""
    file: str                 # path relative to the rules dir, e.g. "structure.yaml"
    path: str                 # field path, e.g. "rib_rules[0].rib_spacing_mm" ("" = whole file)
    message: str
    source: str               # yaml | schema | model | crossref | units
    severity: str = "ERROR"   # ERROR blocks loading; WARNING does not
    line: int | None = None   # 1-based line in the YAML text when known
    rule_id: str | None = None

    def format(self) -> str:
        loc = f"{self.file}"
        if self.line:
            loc += f":{self.line}"
        where = f" at '{self.path}'" if self.path else ""
        rid = f" [{self.rule_id}]" if self.rule_id else ""
        return f"{self.severity} ({self.source}) {loc}{where}{rid}: {self.message}"

    def to_dict(self) -> dict:
        return asdict(self)


class RuleValidationError(Exception):
    """Raised when a rule set cannot be loaded. Carries every issue found."""

    def __init__(self, issues: list[ValidationIssue]):
        self.issues = issues
        errs = [i for i in issues if i.severity == "ERROR"]
        super().__init__(f"{len(errs)} rule validation error(s):\n" + "\n".join(i.format() for i in errs))
