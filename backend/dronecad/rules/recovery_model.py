"""recovery.yaml: parachute recovery bay and hatch rules (RCV-* rules, docs/RECOVERY.md). 10 rules, all PLACEHOLDER.

The parachute is described by dimensions the USER enters from the manufacturer's datasheet; the file holds no parachute,
release-mechanism or supplier data. It sizes the bay and the hatch part (reusing the canopy rim / fit / latch rules when
canopy.yaml is present), sets the deployment-path keep-out cone and its clearances, and carries the canopy-variant id a future
canopy generator uses. The five RCV-FLG items are always WARN, never PASS. Optional file: without it the recovery features answer
RECOVERY_RULES_MISSING (409).
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .canopy_model import LATCH_TYPES, LatchType
from .cr_common import Text
from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, RuleId, Strict

Direction = Literal["up", "down", "forward", "aft", "port", "starboard"]
DIRECTIONS: tuple[str, ...] = ("up", "down", "forward", "aft", "port", "starboard")
FlagTopic = Literal["descent_rate", "deployment_reliability", "attachment_loads", "hatch_retention", "regulatory"]
FLAG_TOPICS: tuple[str, ...] = ("descent_rate", "deployment_reliability", "attachment_loads", "hatch_retention", "regulatory")
Count = Annotated[int, Field(ge=1, le=1000)]
Pos = Annotated[float, Field(gt=0, le=1_000_000)]


class RcvDefaults(Rule):
    """RCV-DEF-001: default material, directions a hatch may face."""
    material_id: Ident
    directions_allowed: Annotated[list[Direction], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.directions_allowed)) != len(self.directions_allowed):
            raise ValueError("directions_allowed must be unique")
        return self


class RcvBay(Rule):
    """RCV-BAY-001: bay around the entered packed parachute."""
    pack_radial_clearance_mm: NonNegMm
    pack_length_clearance_mm: NonNegMm
    bay_wall_mm: PosMm


class RcvHatch(Rule):
    """RCV-HAT-001: the hatch part."""
    hatch_thickness_mm: PosMm
    opening_margin_mm: NonNegMm
    use_canopy_rules: bool
    ledge_width_mm: PosMm
    ledge_depth_mm: PosMm
    fit_clearance_mm: NonNegMm
    corner_radius_mm: NonNegMm
    canopy_rule_ids: Annotated[list[RuleId], Field(min_length=1)]
    allowed_latch_types: Annotated[list[LatchType], Field(min_length=1)]
    default_latch_type: LatchType
    fallback_fastener_id: Ident
    fallback_fastener_count: Count

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.allowed_latch_types)) != len(self.allowed_latch_types):
            raise ValueError("allowed_latch_types must be unique")
        if self.default_latch_type not in self.allowed_latch_types:
            raise ValueError("default_latch_type must be one of allowed_latch_types")
        return self


class RcvDeployment(Rule):
    """RCV-DEP-001: deployment-path keep-out cone."""
    cone_half_angle_deg: Annotated[float, Field(gt=0, le=80)]
    cone_length_canopy_diameters: Pos
    cone_start_margin_mm: NonNegMm
    min_path_to_prop_mm: NonNegMm
    min_path_to_antenna_mm: NonNegMm
    min_path_to_structure_mm: NonNegMm


class RcvIntegration(Rule):
    """RCV-INT-001: canopy-variant interface id, CG shift warning, warning band."""
    canopy_variant_id: Ident
    cg_shift_warn_pct_mac: Pct
    warn_margin_pct: Pct


class RcvFlag(Rule):
    """RCV-FLG-001..005: checklist item, always emitted as WARN, never PASS."""
    topic: FlagTopic
    status_emitted: Literal["WARN"]
    text: Text
    required_signoff_role: Ident


class RecoveryFile(Strict):
    meta: Meta
    defaults: RcvDefaults
    bay: RcvBay
    hatch: RcvHatch
    deployment: RcvDeployment
    integration: RcvIntegration
    flags: Annotated[list[RcvFlag], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        topics = [f.topic for f in self.flags]
        if len(set(topics)) != len(topics):
            raise ValueError("flags must have one item per topic")
        miss = [t for t in FLAG_TOPICS if t not in topics]
        if miss:
            raise ValueError(f"flags: topics {miss} are missing (all five RCV-FLG items are always emitted)")
        return self


def run_recovery_crossrefs(rf: RecoveryFile | None, materials, printers, joints, roles, canopy) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if rf is None:
        return out
    F = "recovery.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    if materials is not None:
        m = next((x for x in materials.materials if x.id == rf.defaults.material_id), None)
        if m is None:
            err("defaults.material_id", f"material '{rf.defaults.material_id}' is not defined in materials.yaml", rf.defaults.rule_id)
        elif "print" not in m.processes:
            err("defaults.material_id", f"material '{m.id}' cannot be printed (processes: {', '.join(m.processes)})", rf.defaults.rule_id)
        elif printers is not None:
            dp = next((p for p in printers.printers if p.id == printers.default_printer), None)
            if dp is not None and m.id not in dp.supported_materials:
                err("defaults.material_id", f"material '{m.id}' is not supported by the default printer '{dp.id}'", rf.defaults.rule_id, "WARNING")
    if joints is not None and rf.hatch.fallback_fastener_id not in {f.id for f in joints.fastener_library}:
        err("hatch.fallback_fastener_id", f"fastener '{rf.hatch.fallback_fastener_id}' is not in the fastener library (joints.yaml)", rf.hatch.rule_id)
    if canopy is not None:
        have = {canopy.opening.rule_id, canopy.rim.rule_id, canopy.canopy.rule_id, canopy.hinge.rule_id, canopy.seal.rule_id, canopy.integration.rule_id} | \
               {l.rule_id for l in canopy.latch_types} | {f.rule_id for f in canopy.flags}
        for i, rid in enumerate(rf.hatch.canopy_rule_ids):
            if rid not in have:
                err(f"hatch.canopy_rule_ids[{i}]", f"rule '{rid}' is not defined in canopy.yaml", rf.hatch.rule_id)
        for i, lt in enumerate(rf.hatch.allowed_latch_types):
            if canopy.latch(lt) is None:
                err(f"hatch.allowed_latch_types[{i}]", f"latch type '{lt}' has no rule in canopy.yaml", rf.hatch.rule_id)
    elif rf.hatch.use_canopy_rules:
        err("hatch.use_canopy_rules", "canopy.yaml is missing: the ledge, fit and latch values of recovery.yaml are used instead of the canopy rules",
            rf.hatch.rule_id, "WARNING")
    if roles is not None:
        known = {r.id for r in roles.roles}
        for i, f in enumerate(rf.flags):
            if f.required_signoff_role not in known:
                err(f"flags[{i}].required_signoff_role", f"role '{f.required_signoff_role}' is not defined in roles.yaml", f.rule_id)
    return out
