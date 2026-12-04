"""harness.yaml: wiring harness planning rules (HAR-* rules, docs/HARNESS.md). All values PLACEHOLDER.

The file holds NO supplier data and NO wire standard: the wire table is a set of generic classes with round example numbers. DroneCAD
selects a class from a current and a length, estimates a routed length and a resistive voltage drop and lists a bill of materials; it
does not analyse heat, EMI, vibration, protection or connector mating (the HAR-FLG-* checklist flags are WARN or INFO, never PASS).
Optional file: without it the harness features answer HARNESS_RULES_MISSING (409), never a silent default.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .cr_common import Text
from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, Strict

LinkKind = Literal["power", "signal", "data"]
LINK_KINDS: tuple[str, ...] = ("power", "signal", "data")
FlagTopic = Literal["thermal_insulation", "fusing_short_circuit", "emi_crosstalk", "vibration_strain_relief", "mating_polarity", "wire_standard"]
FLAG_TOPICS: tuple[str, ...] = ("thermal_insulation", "fusing_short_circuit", "emi_crosstalk", "vibration_strain_relief", "mating_polarity", "wire_standard")
Conductors = Annotated[int, Field(ge=1, le=64)]


class WireClass(Strict):
    id: Ident
    label: Annotated[str, Field(min_length=1, max_length=80)]
    max_current_a: Annotated[float, Field(gt=0, le=100000)]
    resistance_per_m_mohm: Annotated[float, Field(gt=0, le=1_000_000)]
    mass_g_per_m: Annotated[float, Field(gt=0, le=100000)]
    outer_diameter_mm: PosMm


class HarWire(Rule):
    """HAR-WIRE-001: the wire class table, smallest to largest."""
    classes: Annotated[list[WireClass], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        ids = [c.id for c in self.classes]
        if len(set(ids)) != len(ids):
            raise ValueError("wire class ids must be unique")
        cur = [c.max_current_a for c in self.classes]
        if cur != sorted(cur) or len(set(cur)) != len(cur):
            raise ValueError("wire classes must be ordered by a strictly increasing max_current_a (smallest first): the selection takes the first that fits")
        return self

    def get(self, cid: str) -> Optional[WireClass]:
        return next((c for c in self.classes if c.id == cid), None)


class HarSelection(Rule):
    """HAR-SEL-001: current margin and the default conductor count per link kind."""
    current_margin_factor: Annotated[float, Field(ge=1, le=10)]
    default_power_conductors_count: Conductors
    default_signal_conductors_count: Conductors
    default_data_conductors_count: Conductors

    def default_conductors(self, kind: str) -> int:
        return {"power": self.default_power_conductors_count, "signal": self.default_signal_conductors_count, "data": self.default_data_conductors_count}[kind]


class HarVoltageDrop(Rule):
    """HAR-VDR-001: resistive voltage drop limits."""
    applies_to_kinds: Annotated[list[LinkKind], Field(min_length=1)]
    warn_drop_pct: Annotated[float, Field(gt=0, le=100)]
    limit_drop_pct: Annotated[float, Field(gt=0, le=100)]
    round_trip: bool
    include_connector_resistance: bool

    @model_validator(mode="after")
    def _check(self):
        if self.limit_drop_pct < self.warn_drop_pct:
            raise ValueError("limit_drop_pct must be >= warn_drop_pct")
        if len(set(self.applies_to_kinds)) != len(self.applies_to_kinds):
            raise ValueError("applies_to_kinds must be unique")
        return self


class HarRouting(Rule):
    """HAR-RTE-001: routed length allowances."""
    slack_pct: Pct
    bend_allowance_mm: NonNegMm
    termination_allowance_mm: NonNegMm
    max_run_mm: PosMm


class HarConnectorRating(Rule):
    """HAR-CON-001: connector rating check."""
    current_margin_factor: Annotated[float, Field(ge=1, le=10)]
    warn_rating_unknown: bool
    warn_rating_conflict: bool
    warn_unverified: bool


class HarPinout(Rule):
    """HAR-PIN-001: pinout policy (pinouts are entered by people, never invented)."""
    require_pinout: bool
    require_pin_count_match: bool
    max_pins_per_connector_count: Annotated[int, Field(ge=1, le=1000)]


class HarBom(Rule):
    """HAR-BOM-001: harness BOM policy."""
    cut_waste_pct: Pct
    sleeving_coverage_pct: Pct
    terminals_per_conductor_end_count: Annotated[int, Field(ge=0, le=10)]


class HarFlag(Rule):
    """HAR-FLG-001..006: checklist item emitted on every harness report (WARN or INFO, never PASS)."""
    topic: FlagTopic
    status_emitted: Literal["WARN", "INFO"]
    text: Text
    required_signoff_role: Ident


class HarnessFile(Strict):
    meta: Meta
    wire: HarWire
    selection: HarSelection
    voltage_drop: HarVoltageDrop
    routing: HarRouting
    connector_rating: HarConnectorRating
    pinout: HarPinout
    bom: HarBom
    flags: Annotated[list[HarFlag], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        topics = [f.topic for f in self.flags]
        if len(set(topics)) != len(topics):
            raise ValueError("flags must have one item per topic")
        return self

    def flag(self, topic: str) -> Optional[HarFlag]:
        return next((f for f in self.flags if f.topic == topic), None)


def run_harness_crossrefs(hf: HarnessFile | None, roles, connectors) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if hf is None:
        return out
    F = "harness.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    missing = [t for t in FLAG_TOPICS if hf.flag(t) is None]
    if missing:
        err("flags", f"checklist topics without a HAR-FLG item: {', '.join(missing)} (every harness report must emit all six flags)")
    if roles is not None:
        known = {r.id for r in roles.roles}
        for i, f in enumerate(hf.flags):
            if f.required_signoff_role not in known:
                err(f"flags[{i}].required_signoff_role", f"role '{f.required_signoff_role}' is not defined in roles.yaml", f.rule_id)
    if connectors is None:
        err("wire", "connectors.yaml is missing: the connector rating check and the harness connector list need the connector catalogue", hf.wire.rule_id, "WARNING")
    return out
