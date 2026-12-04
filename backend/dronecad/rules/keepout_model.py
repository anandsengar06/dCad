"""keepout.yaml: antenna / GPS keep-out zone rules (KOZ-* rules, docs/KEEPOUT.md). All values PLACEHOLDER.

GEOMETRY ONLY: the check grows a box around each antenna and flags the carbon, metal, battery, motor and ESC items that overlap it.
There is no RF analysis (no propagation, pattern, detuning, ground plane, shielding or interference). The KOZ-FLG-* checklist flags are
WARN or INFO and never PASS. Optional file: without it the keep-out features answer KEEPOUT_RULES_MISSING (409).
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .cr_common import Text
from .errors import ValidationIssue
from .models import ComponentType, Ident, Meta, NonNegMm, Rule, Strict

SourceKind = Literal["carbon", "metal", "battery", "motor", "esc"]
SOURCE_KINDS: tuple[str, ...] = ("carbon", "metal", "battery", "motor", "esc")
FlagTopic = Literal["rf_propagation", "interference_emi", "sky_view_orientation", "unmodelled_geometry"]
FLAG_TOPICS: tuple[str, ...] = ("rf_propagation", "interference_emi", "sky_view_orientation", "unmodelled_geometry")
MaterialFamily = Literal["composite", "foam", "polymer", "metal", "wood"]


class AntennaKind(Strict):
    id: Ident
    label: Annotated[str, Field(min_length=1, max_length=80)]


class KozAntennas(Rule):
    """KOZ-ANT-001: the antenna kinds a person can enter."""
    kinds: Annotated[list[AntennaKind], Field(min_length=1)]
    component_default_kind: Ident

    @model_validator(mode="after")
    def _check(self):
        ids = [k.id for k in self.kinds]
        if len(set(ids)) != len(ids):
            raise ValueError("antenna kind ids must be unique")
        if self.component_default_kind not in ids:
            raise ValueError(f"component_default_kind '{self.component_default_kind}' is not one of the kinds {ids}")
        return self


class DistanceRow(Strict):
    antenna_kind: Ident
    carbon_mm: NonNegMm
    metal_mm: NonNegMm
    battery_mm: NonNegMm
    motor_mm: NonNegMm
    esc_mm: NonNegMm

    def distance(self, source_kind: str) -> float:
        return float(getattr(self, f"{source_kind}_mm"))


class KozDistances(Rule):
    """KOZ-DST-001: keep-out distance per antenna kind and source kind."""
    per_antenna_kind: Annotated[list[DistanceRow], Field(min_length=1)]

    def row(self, antenna_kind: str) -> Optional[DistanceRow]:
        return next((r for r in self.per_antenna_kind if r.antenna_kind == antenna_kind), None)


class ComponentTypeMap(Strict):
    component_type: ComponentType
    source_kind: SourceKind


class ProposalKeywords(Strict):
    source_kind: SourceKind
    keywords: Annotated[list[Annotated[str, Field(min_length=2, max_length=40)]], Field(min_length=1)]


class KozSources(Rule):
    """KOZ-SRC-001: which design items count as which source kind."""
    carbon_material_ids: list[Ident]
    metal_material_families: list[MaterialFamily]
    component_type_map: list[ComponentTypeMap]
    proposal_keywords: list[ProposalKeywords]

    def kind_for_component_type(self, ctype: str) -> Optional[str]:
        return next((m.source_kind for m in self.component_type_map if m.component_type == ctype), None)


class KozCheck(Rule):
    """KOZ-CHK-001: how an overlap is decided and reported."""
    overlap_tolerance_mm: NonNegMm
    overlap_status: Literal["WARN", "INFO"]
    mirror_wing_panel: bool


class KozSeparation(Rule):
    """KOZ-SEP-001: minimum gap between the boxes of two different antennas."""
    enabled: bool
    min_antenna_gap_mm: NonNegMm


class KozFlag(Rule):
    """KOZ-FLG-001..004: checklist item emitted on every keep-out report (WARN or INFO, never PASS)."""
    topic: FlagTopic
    status_emitted: Literal["WARN", "INFO"]
    text: Text
    required_signoff_role: Ident


class KeepoutFile(Strict):
    meta: Meta
    antennas: KozAntennas
    distances: KozDistances
    sources: KozSources
    check: KozCheck
    separation: KozSeparation
    flags: Annotated[list[KozFlag], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        topics = [f.topic for f in self.flags]
        if len(set(topics)) != len(topics):
            raise ValueError("flags must have one item per topic")
        return self

    def flag(self, topic: str) -> Optional[KozFlag]:
        return next((f for f in self.flags if f.topic == topic), None)


def run_keepout_crossrefs(kf: KeepoutFile | None, materials, roles, comps: dict, payload_bays) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if kf is None:
        return out
    F = "keepout.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    kinds = [k.id for k in kf.antennas.kinds]
    have = Counter(r.antenna_kind for r in kf.distances.per_antenna_kind)
    for k, n in have.items():
        if n > 1:
            err("distances.per_antenna_kind", f"antenna kind '{k}' has {n} distance rows", kf.distances.rule_id)
        if k not in kinds:
            err("distances.per_antenna_kind", f"antenna kind '{k}' is not one of the antenna kinds {kinds}", kf.distances.rule_id)
    for k in kinds:
        if k not in have:
            err("distances.per_antenna_kind", f"antenna kind '{k}' has no distance row: its zones cannot be built", kf.distances.rule_id)
    missing = [t for t in FLAG_TOPICS if kf.flag(t) is None]
    if missing:
        err("flags", f"checklist topics without a KOZ-FLG item: {', '.join(missing)} (every keep-out report must emit all four flags)")
    if materials is not None:
        ids = {m.id for m in materials.materials}
        for i, m in enumerate(kf.sources.carbon_material_ids):
            if m not in ids:
                err(f"sources.carbon_material_ids[{i}]", f"material '{m}' is not defined in materials.yaml", kf.sources.rule_id)
    if roles is not None:
        known = {r.id for r in roles.roles}
        for i, f in enumerate(kf.flags):
            if f.required_signoff_role not in known:
                err(f"flags[{i}].required_signoff_role", f"role '{f.required_signoff_role}' is not defined in roles.yaml", f.rule_id)
    if payload_bays is None:
        err("distances", "payload_bays.yaml is missing: the antenna clearance boxes of PBY-ANT-001 are not available, only the KOZ-DST-001 distances are used",
            kf.distances.rule_id, "WARNING")
    return out
