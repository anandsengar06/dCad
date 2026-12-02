"""payload_interfaces.yaml: swappable payload interface definitions and swap-check policy (PIF-* rules, plan 2.2).

An interface is defined once (mounting pattern, connector slots that reference connectors.yaml ids, mass range, CG offset range).
`protocol_tag` / `bus_tag` are metadata tags only: nothing in the software implements a protocol. Everything is PLACEHOLDER.
Optional file: without it the swappable payload features answer PAYLOAD_INTERFACES_RULES_MISSING.
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .cr_common import is_number
from .errors import ValidationIssue
from .models import CgOffsetRange, Dimensions, Face, Ident, Meta, MountHole, NonNegMm, PosMm, Rule, Strict
from .connectors_model import ROLE_USES

SlotRole = Literal["power", "data", "power_data"]
SwapLoad = Literal["min", "max", "named_candidates"]
SwapCheck = Literal["cg_envelope", "bay_fit", "mass_limit", "connector_compat", "interface_compat"]
BallastPosition = Literal["on_tray", "nose", "tail", "user_defined"]
Tag = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_]*$", max_length=64)]


class PatternKind(Strict):
    id: Ident
    label: Annotated[str, Field(min_length=1, max_length=80)]
    enabled: bool


class PifDefinition(Rule):
    """PIF-DEF-001: allowed mounting pattern kinds (engineers can disable kinds) and the metadata-only status of protocol tags."""
    mounting_pattern_kinds: Annotated[list[PatternKind], Field(min_length=1)]
    protocol_bus_tags_metadata_only: Literal[True]

    @model_validator(mode="after")
    def _check(self):
        ids = [k.id for k in self.mounting_pattern_kinds]
        if len(set(ids)) != len(ids):
            raise ValueError("mounting_pattern_kinds ids must be unique")
        if not any(k.enabled for k in self.mounting_pattern_kinds):
            raise ValueError("at least one mounting_pattern_kinds entry must be enabled (the enabled option list is empty)")
        return self


class InterfacePattern(Strict):
    kind: Ident
    face: Face
    plate_length_mm: PosMm
    plate_width_mm: PosMm
    holes: list[MountHole]


class ConnectorSlot(Strict):
    slot_id: Ident
    connector_id: Ident
    role: SlotRole
    position_mm: Annotated[list[Annotated[float, Field(ge=-100000, le=100000)]], Field(min_length=2, max_length=2)]   # [u, v] on the plate
    blind_mate_required: bool


class PifInterface(Rule):
    """PIF-IFC-nnn: one swappable payload interface."""
    id: Ident
    display_name: Annotated[str, Field(min_length=1, max_length=80)]
    mounting_pattern: InterfacePattern
    connector_slots: Annotated[list[ConnectorSlot], Field(min_length=1)]
    envelope_mm: Dimensions
    mass_min_g: Annotated[float, Field(gt=0, le=1_000_000)]
    mass_max_g: Annotated[float, Field(gt=0, le=1_000_000)]
    cg_offset_range_mm: CgOffsetRange
    protocol_tag: Optional[Tag] = None          # metadata only, e.g. a protocol name; never implemented
    bus_tag: Optional[Tag] = None               # metadata only

    @model_validator(mode="after")
    def _check(self):
        if self.mass_min_g > self.mass_max_g:
            raise ValueError("mass_min_g must be <= mass_max_g")
        ids = [s.slot_id for s in self.connector_slots]
        if len(set(ids)) != len(ids):
            raise ValueError("connector_slots slot_id values must be unique")
        return self


class PifSwap(Rule):
    """PIF-SWP-001: swap check policy: which loads are checked, which checks must PASS, the envelope tolerance."""
    loads_checked: Annotated[list[SwapLoad], Field(min_length=1)]
    required_pass_checks: Annotated[list[SwapCheck], Field(min_length=1)]
    envelope_tolerance_mm: NonNegMm
    check_bay_fit_largest_envelope: bool
    check_mass_limit: bool

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.loads_checked)) != len(self.loads_checked):
            raise ValueError("loads_checked must be unique")
        if len(set(self.required_pass_checks)) != len(self.required_pass_checks):
            raise ValueError("required_pass_checks must be unique")
        return self


class PifBallast(Rule):
    """PIF-BAL-001: ballast policy."""
    allow_ballast: bool
    max_ballast_g: Annotated[float, Field(ge=0, le=1_000_000)]
    ballast_positions: list[BallastPosition]
    tray_may_move: bool

    @model_validator(mode="after")
    def _check(self):
        if not self.allow_ballast and self.max_ballast_g != 0:
            raise ValueError("max_ballast_g must be 0 when allow_ballast is false")
        if self.allow_ballast and not self.ballast_positions:
            raise ValueError("allow_ballast: true needs at least one ballast_positions entry (the enabled option list is empty)")
        if len(set(self.ballast_positions)) != len(self.ballast_positions):
            raise ValueError("ballast_positions must be unique")
        return self


class PifCompat(Rule):
    """PIF-CMP-001: a payload component declares interface_id; a mismatch of pattern or connectors is reported with this severity."""
    match_mounting_pattern: bool
    match_connector_slots: bool
    pattern_position_tolerance_mm: NonNegMm
    severity_on_mismatch: Literal["FAIL", "WARN"]


class PayloadInterfacesFile(Strict):
    meta: Meta
    definition: PifDefinition
    interfaces: Annotated[list[PifInterface], Field(min_length=1)]
    swap: PifSwap
    ballast: PifBallast
    compatibility: PifCompat

    def interface(self, iid: str) -> Optional[PifInterface]:
        return next((i for i in self.interfaces if i.id == iid), None)


def run_payload_interfaces_crossrefs(pf: PayloadInterfacesFile | None, connectors, joints) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if pf is None:
        return out
    F = "payload_interfaces.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    for k, v in Counter(i.id for i in pf.interfaces).items():
        if v > 1:
            err("interfaces", f"interface id '{k}' is defined {v} times")
    enabled = {k.id for k in pf.definition.mounting_pattern_kinds if k.enabled}
    known = {k.id for k in pf.definition.mounting_pattern_kinds}
    fast = {f.id for f in joints.fastener_library} if joints is not None else None
    for i, itf in enumerate(pf.interfaces):
        kind = itf.mounting_pattern.kind
        if kind not in known:
            err(f"interfaces[{i}].mounting_pattern.kind", f"mounting pattern kind '{kind}' is not defined in PIF-DEF-001 mounting_pattern_kinds", itf.rule_id)
        elif kind not in enabled:
            err(f"interfaces[{i}].mounting_pattern.kind", f"mounting pattern kind '{kind}' is disabled in PIF-DEF-001 (enabled: false)", itf.rule_id)
        if fast is not None:
            for h, hole in enumerate(itf.mounting_pattern.holes):
                if hole.fastener not in fast:
                    err(f"interfaces[{i}].mounting_pattern.holes[{h}].fastener", f"fastener '{hole.fastener}' is not in the fastener library (joints.yaml)", itf.rule_id)
        for s, slot in enumerate(itf.connector_slots):
            path = f"interfaces[{i}].connector_slots[{s}]"
            if connectors is None:
                err(f"{path}.connector_id", f"connector '{slot.connector_id}' cannot be checked: connectors.yaml is missing from this rule set", itf.rule_id)
                continue
            c = connectors.connector(slot.connector_id)
            if c is None:
                err(f"{path}.connector_id", f"connector '{slot.connector_id}' is not defined in connectors.yaml", itf.rule_id)
                continue
            if c.use not in ROLE_USES[slot.role]:
                err(f"{path}.role", f"connector '{slot.connector_id}' is a {c.use} connector ({c.rule_id}); it cannot serve the '{slot.role}' role of slot '{slot.slot_id}'", itf.rule_id)
            if slot.blind_mate_required and not c.blind_mate:
                err(f"{path}.blind_mate_required", f"slot '{slot.slot_id}' requires a blind-mate connector but '{slot.connector_id}' ({c.rule_id}) has blind_mate: false", itf.rule_id)
            if not c.verified:
                err(f"{path}.connector_id", f"connector '{slot.connector_id}' ({c.rule_id}) is not verified", c.rule_id, "WARNING")
    return out
