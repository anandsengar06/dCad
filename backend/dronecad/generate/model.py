"""Shared result types for the manufacturing-design generators."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class GenerationError(Exception):
    """The design cannot be generated from this input + rule set. Always actionable."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}


def pilot_hole_mm(fastener, where: str) -> float:
    """Pilot / tap-drill diameter a screw cuts its thread into, from its fastener rule (joints.yaml pilot_hole_diameter_mm).
    Never guessed from the thread size: a fastener without it fails loudly."""
    d = getattr(fastener, "pilot_hole_diameter_mm", None)
    if d is None:
        raise GenerationError("PILOT_HOLE_RULE_MISSING", f"{where}: fastener '{fastener.id}' ({fastener.rule_id}) has no pilot_hole_diameter_mm, so its "
                              "pilot / tap-drill hole cannot be sized.", f"Add pilot_hole_diameter_mm to {fastener.rule_id} in config/rules/joints.yaml "
                              "through the rule approval flow.")
    return float(d)


@dataclass
class Feature:
    """One generated feature, traceable to the rule that produced it."""
    kind: str                       # shell | rib | bulkhead | spar_hole | tongue | groove | pin_hole | lightening_hole
    rule_id: str
    rule_version: int
    params: dict = field(default_factory=dict)
    location_mm: list[float] | None = None

    def to_dict(self) -> dict:
        return {"kind": self.kind, "rule_id": self.rule_id, "rule_version": self.rule_version,
                "params": self.params, "location_mm": self.location_mm}


@dataclass
class GenPart:
    part_no: str
    name: str
    kind: str                       # print_segment | spar_tube | dowel_pin
    shape: Any                      # cadquery Shape, aircraft frame, mm
    material_id: str
    process: str                    # print | purchased
    standard: bool = False          # purchased/standard part (tube, dowel)
    features: list[Feature] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    qty: int = 1
    mass_kg: float | None = None
    mass_note: str = ""
    material_rule_id: str | None = None
    orientation: dict | None = None  # filled by orientation.py for printed parts
    infill_zones: list = field(default_factory=list)   # solids marking thick regions that get an infilled core (bulkheads)


@dataclass
class Finding:
    check: str                      # e.g. print.build_volume
    status: str                     # PASS | WARN | FAIL
    message: str
    rule_id: str | None = None
    rule_version: int | None = None
    part_no: str | None = None
    location_mm: list[float] | None = None
    suggested_fix: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class DesignResult:
    parts: list[GenPart]
    findings: list[Finding]
    notes: list[str]
    summary: dict
    plates: list[dict] = field(default_factory=list)
    extra: dict = field(default_factory=dict)      # bulky generator output for the package writer (cut paths, flat patterns)
