"""remaining.yaml: rules for the REMAINING-SCOPE items (docs/REMAINING_SCOPE.md). All values PLACEHOLDER.

RMN-LNK-001 servo linkage / control horn kinematic limits (arm length, servo rotation, pushrod angle),
RMN-SAS-001 servo arm slot through the servo hatch cover (arm thickness, clearance, swing, margins),
RMN-PRD-001 printed pushrod family (standard lengths), RMN-PGT-001 pushrod guide tube in a straight printed channel (tube size, clearances, wall, min bend radius),
RMN-LHG-001 living-hinge option for printed and EPP control surfaces (thickness, flex length, per-material allowable strain),
RMN-FQR-001 tool-free quick-release at fuselage section joints (cross pin through both joint bulkheads),
RMN-MSH-001 mesh sliver guard for uploaded mesh-based wings (STL / OBJ),
RMN-SNP-001 snapshot parity (rule-set snapshot stored with a design against its recorded ruleset_id and the active set).
Every check is kinematic / geometric screening: no structural analysis, no fatigue life, no airworthiness claim. Optional file: without it
the features answer REMAINING_RULES_MISSING (409), never a silent default.
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, Strict

HingeProcess = Literal["print", "epp"]
HINGE_PROCESSES: tuple[str, ...] = ("print", "epp")


class RmnLinkage(Rule):
    """RMN-LNK-001: kinematic limits of the servo arm - pushrod - control horn linkage."""
    servo_arm_length_mm: PosMm
    arm_length_options_mm: Annotated[list[PosMm], Field(min_length=1, max_length=20)]
    servo_max_rotation_deg: Annotated[float, Field(gt=0, le=180)]
    min_servo_reserve_pct: Annotated[float, Field(ge=0, le=100)]
    max_pushrod_angle_deg: Annotated[float, Field(gt=0, lt=90)]
    min_horn_radius_mm: PosMm
    max_arm_to_horn_ratio: Annotated[float, Field(gt=0, le=20)]
    min_rod_length_mm: PosMm
    sweep_step_deg: Annotated[float, Field(gt=0, le=30)]

    @model_validator(mode="after")
    def _check(self):
        if self.servo_arm_length_mm not in self.arm_length_options_mm:
            raise ValueError("servo_arm_length_mm must be one of arm_length_options_mm (the default arm is a stocked arm)")
        if len(set(self.arm_length_options_mm)) != len(self.arm_length_options_mm):
            raise ValueError("arm_length_options_mm must be unique")
        return self


class RmnServoArmSlot(Rule):
    """RMN-SAS-001: slot for the servo arm / pushrod end through a servo hatch cover, sized from the arm swing (not hard-coded)."""
    arm_thickness_mm: PosMm
    side_clearance_mm: NonNegMm
    swing_angle_deg: Annotated[float, Field(gt=0, le=180)]
    length_margin_mm: NonNegMm
    edge_margin_mm: NonNegMm


class RmnGuideTube(Rule):
    """RMN-PGT-001: pushrod guide tube bonded into a straight printed channel (tube size, clearances, wall, min bend radius)."""
    tube_outer_diameter_mm: PosMm
    tube_inner_diameter_mm: PosMm
    rod_clearance_mm: NonNegMm
    channel_clearance_mm: NonNegMm
    min_wall_mm: PosMm
    min_bend_radius_mm: PosMm
    tube_material: Ident

    @model_validator(mode="after")
    def _check(self):
        if self.tube_inner_diameter_mm >= self.tube_outer_diameter_mm:
            raise ValueError("pushrod_guide_tube: tube_inner_diameter_mm must be smaller than tube_outer_diameter_mm")
        return self


class RmnPrintedPushrod(Rule):
    """RMN-PRD-001: printed pushrod family (rod + eye at each end) in standard centre-to-centre lengths."""
    rod_diameter_mm: PosMm
    eye_outer_diameter_mm: PosMm
    eye_hole_diameter_mm: PosMm
    eye_thickness_mm: PosMm
    max_adjust_mm: NonNegMm
    standard_lengths_mm: list[PosMm]

    @model_validator(mode="after")
    def _check(self):
        if not self.standard_lengths_mm:
            raise ValueError("printed_pushrod: standard_lengths_mm must list at least one length")
        if list(self.standard_lengths_mm) != sorted(set(self.standard_lengths_mm)):
            raise ValueError("printed_pushrod: standard_lengths_mm must be strictly increasing (no duplicates)")
        if self.eye_hole_diameter_mm >= self.eye_outer_diameter_mm:
            raise ValueError("printed_pushrod: eye_hole_diameter_mm must be smaller than eye_outer_diameter_mm")
        if self.rod_diameter_mm > self.eye_outer_diameter_mm:
            raise ValueError("printed_pushrod: rod_diameter_mm must not exceed eye_outer_diameter_mm")
        return self


class HingeMaterial(Strict):
    material: Ident
    process: HingeProcess
    allowable_strain_pct: Annotated[float, Field(gt=0, le=100)]
    min_thickness_mm: PosMm


class RmnLivingHinge(Rule):
    """RMN-LHG-001: living (integral thin-web) hinge. Surface strain of a uniformly bent strip eps = t * theta / (2 * L) (theta in rad)."""
    hinge_thickness_mm: PosMm
    flex_length_mm: PosMm
    max_deflection_deg: Annotated[float, Field(gt=0, le=90)]
    warn_utilisation_ratio: Annotated[float, Field(gt=0, le=1)]
    print_flat_required: bool
    materials: Annotated[list[HingeMaterial], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        keys = Counter((m.material, m.process) for m in self.materials)
        for k, n in keys.items():
            if n > 1:
                raise ValueError(f"material '{k[0]}' for process '{k[1]}' is listed {n} times")
        return self

    def limit_for(self, material: str, process: str):
        return next((m for m in self.materials if m.material == material and m.process == process), None)


class RmnFuselageQr(Rule):
    """RMN-FQR-001: quick-release cross pin lying in the joint plane between two fuselage sections, through both joint bulkheads."""
    pin_fastener: Ident
    pins_per_joint_count: Literal[1, 2]
    hole_clearance_mm: NonNegMm
    min_feature_gap_mm: PosMm
    tool_free: bool


class RmnMeshGuard(Rule):
    """RMN-MSH-001: mesh sliver guard thresholds (absolute triangle height, shortest edge and local wall thickness of an uploaded mesh)."""
    min_triangle_height_mm: Annotated[float, Field(ge=0, le=100)]
    min_edge_length_mm: Annotated[float, Field(ge=0, le=100)]
    min_thickness_mm: Annotated[float, Field(ge=0, le=1000)]
    thickness_sample_count: Annotated[int, Field(ge=10, le=20000)]
    warn_flagged_pct: Pct
    fail_flagged_pct: Pct
    max_listed_locations_count: Annotated[int, Field(ge=1, le=100)]

    @model_validator(mode="after")
    def _check(self):
        if self.fail_flagged_pct < self.warn_flagged_pct:
            raise ValueError("fail_flagged_pct must not be below warn_flagged_pct")
        return self


class RmnSnapshot(Rule):
    """RMN-SNP-001: snapshot parity (the rule snapshot stored for a design must hash to the design's ruleset_id)."""
    require_snapshot: bool
    report_active_diff: bool
    max_listed_files_count: Annotated[int, Field(ge=1, le=200)]


class RmnPartCount(Rule):
    """RMN-PCT-001: part-count report thresholds (near-identical parts, handed parts that may be symmetric, variant families)."""
    volume_tol_pct: Pct
    dim_tol_mm: Annotated[float, Field(ge=0, le=100)]
    symmetry_tol_pct: Pct
    max_variants_per_family_count: Annotated[int, Field(ge=1, le=100)]
    max_listed_groups_count: Annotated[int, Field(ge=1, le=200)]


class RmnNextSteps(Rule):
    """RMN-NXT-001: the 'what next' suggestions (stuck threshold and list length)."""
    stuck_after_s: Annotated[float, Field(ge=10, le=86400)]
    max_suggestions_count: Annotated[int, Field(ge=1, le=10)]


class RemainingFile(Strict):
    meta: Meta
    linkage: RmnLinkage
    servo_arm_slot: Optional[RmnServoArmSlot] = None
    pushrod_guide_tube: Optional[RmnGuideTube] = None
    printed_pushrod: Optional[RmnPrintedPushrod] = None
    living_hinge: RmnLivingHinge
    fuselage_quick_release: RmnFuselageQr
    mesh_guard: RmnMeshGuard
    snapshot: RmnSnapshot
    part_count: Optional[RmnPartCount] = None
    next_steps: Optional[RmnNextSteps] = None


def run_remaining_crossrefs(rf: RemainingFile | None, materials, joints) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if rf is None:
        return out
    F = "remaining.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    mats = {m.id for m in materials.materials} if materials is not None else None
    if mats is not None:
        for i, m in enumerate(rf.living_hinge.materials):
            if m.material not in mats:
                err(f"living_hinge.materials[{i}].material", f"material '{m.material}' is not defined in materials.yaml", rf.living_hinge.rule_id)
        gt = rf.pushrod_guide_tube
        if gt is not None and gt.tube_material not in mats:
            err("pushrod_guide_tube.tube_material", f"material '{gt.tube_material}' is not defined in materials.yaml", gt.rule_id)
    if joints is not None:
        fids = {f.id for f in joints.fastener_library}
        if rf.fuselage_quick_release.pin_fastener not in fids:
            err("fuselage_quick_release.pin_fastener", f"fastener '{rf.fuselage_quick_release.pin_fastener}' is not in the fastener library of joints.yaml",
                rf.fuselage_quick_release.rule_id)
    return out
