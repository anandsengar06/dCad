"""mounts.yaml: motor, propeller and landing-gear mount rules (MNT-* rules, docs/MOUNTS.md). 19 rules, all PLACEHOLDER.

The mounts are generated from dimensions the USER enters (bolt pattern, can, shaft, propeller, arm tube, leg tube, host bolt
pattern); the file holds no motor, propeller, gear or supplier data. It sizes the printed mount around those dimensions and sets
the clearance a propeller must keep. The five MNT-FLG items are always WARN, never PASS. Optional file: without it the mount
features answer MOUNTS_RULES_MISSING (409), never a silent default.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .cr_common import Text
from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, Strict

FlagTopic = Literal["thrust_load_path", "vibration", "motor_heat", "fastener_retention", "prop_strike"]
FLAG_TOPICS: tuple[str, ...] = ("thrust_load_path", "vibration", "motor_heat", "fastener_retention", "prop_strike")
Count = Annotated[int, Field(ge=1, le=1000)]
Pos = Annotated[float, Field(gt=0, le=1_000_000)]
NonNeg = Annotated[float, Field(ge=0, le=1_000_000)]
PosG = Annotated[float, Field(gt=0, le=1_000_000)]
Deg45 = Annotated[float, Field(ge=0, le=45)]


class MntDefaults(Rule):
    """MNT-DEF-001: default printed material and the most mounts kept on one design."""
    material_id: Ident
    max_items_count: Count
    thread_protrusion_mm: NonNegMm


class MntFastener(Rule):
    """MNT-FST-001..006: one screw size (ISO 4762 screw + ISO 4032 nut), nominal standard dimensions, placeholder masses."""
    id: Ident
    standard: Annotated[str, Field(min_length=1, max_length=40)]
    thread_diameter_mm: PosMm
    head_diameter_mm: PosMm
    head_height_mm: PosMm
    mass_g: PosG
    reference_length_mm: PosMm
    lengths_mm: Annotated[list[PosMm], Field(min_length=1)]
    nut_across_flats_mm: PosMm
    nut_height_mm: PosMm
    nut_mass_g: PosG

    @model_validator(mode="after")
    def _check(self):
        if sorted(set(self.lengths_mm)) != list(self.lengths_mm):
            raise ValueError(f"{self.id}: lengths_mm must be ascending and unique")
        if self.head_diameter_mm <= self.thread_diameter_mm:
            raise ValueError(f"{self.id}: head_diameter_mm must exceed thread_diameter_mm")
        return self


class MntMotor(Rule):
    """MNT-MOT-001: motor plate."""
    plate_thickness_min_mm: PosMm
    plate_thickness_per_can_diameter_ratio: NonNeg
    head_pocket_clearance_mm: NonNegMm
    head_pocket_floor_mm: PosMm
    center_bore_clearance_mm: NonNegMm
    edge_distance_fallback_diameters: Pos
    min_thread_engagement_diameters: Pos
    thread_bottom_margin_mm: NonNegMm
    corner_radius_mm: NonNegMm
    default_prop_plane_gap_mm: NonNegMm


class MntTubeClamp(Rule):
    """MNT-ARM-001: split clamp saddle on a round arm tube."""
    clamp_wall_mm: PosMm
    bore_clearance_mm: NonNegMm
    slit_width_mm: PosMm
    saddle_length_diameters: Pos
    pinch_fastener_id: Ident
    pinch_bolt_count: Count
    tool_access_clearance_mm: NonNegMm


class MntFlange(Rule):
    """MNT-FLN-001: flat flange to a host bolt pattern."""
    flange_thickness_min_mm: PosMm
    host_bolt_min_gap_mm: NonNegMm


class MntGear(Rule):
    """MNT-GER-001: landing-gear leg socket on a pad."""
    pad_thickness_min_mm: PosMm
    socket_wall_mm: PosMm
    socket_depth_diameters: Pos
    socket_bore_clearance_mm: NonNegMm
    retention_fastener_id: Ident
    retention_screw_count: Count


class MntClearance(Rule):
    """MNT-CLR-001: propeller clearance limits."""
    min_tip_to_structure_mm: NonNegMm
    min_tip_to_antenna_mm: NonNegMm
    min_tip_to_prop_mm: NonNegMm
    min_tip_to_ground_mm: NonNegMm
    prop_band_thickness_mm: PosMm
    tip_flex_allowance_pct: Pct
    ground_pitch_deg: Deg45
    ground_roll_deg: Deg45
    warn_margin_pct: Pct


class MntKeepOut(Rule):
    """MNT-KOT-001: keep-out margins."""
    motor_margin_mm: NonNegMm
    mount_margin_mm: NonNegMm
    wheel_sweep_margin_mm: NonNegMm


class MntFlag(Rule):
    """MNT-FLG-001..005: checklist item, always emitted as WARN, never PASS."""
    topic: FlagTopic
    status_emitted: Literal["WARN"]
    text: Text
    required_signoff_role: Ident


class MountsFile(Strict):
    meta: Meta
    defaults: MntDefaults
    fasteners: Annotated[list[MntFastener], Field(min_length=1)]
    motor_mount: MntMotor
    tube_clamp: MntTubeClamp
    flange: MntFlange
    gear_mount: MntGear
    prop_clearance: MntClearance
    keep_out: MntKeepOut
    flags: Annotated[list[MntFlag], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        ids = [f.id for f in self.fasteners]
        if len(set(ids)) != len(ids):
            raise ValueError("fastener ids must be unique")
        topics = [f.topic for f in self.flags]
        if len(set(topics)) != len(topics):
            raise ValueError("flags must have one item per topic")
        miss = [t for t in FLAG_TOPICS if t not in topics]
        if miss:
            raise ValueError(f"flags: topics {miss} are missing (all five MNT-FLG items are always emitted)")
        return self

    def fastener(self, fid: str) -> Optional[MntFastener]:
        return next((f for f in self.fasteners if f.id == fid), None)


def run_mounts_crossrefs(mf: MountsFile | None, materials, printers, roles) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if mf is None:
        return out
    F = "mounts.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    for path, fid, owner in (("tube_clamp.pinch_fastener_id", mf.tube_clamp.pinch_fastener_id, mf.tube_clamp.rule_id),
                             ("gear_mount.retention_fastener_id", mf.gear_mount.retention_fastener_id, mf.gear_mount.rule_id)):
        if mf.fastener(fid) is None:
            err(path, f"screw size '{fid}' is not in the fasteners table of mounts.yaml", owner)
    if materials is not None:
        m = next((x for x in materials.materials if x.id == mf.defaults.material_id), None)
        if m is None:
            err("defaults.material_id", f"material '{mf.defaults.material_id}' is not defined in materials.yaml", mf.defaults.rule_id)
        elif "print" not in m.processes:
            err("defaults.material_id", f"material '{m.id}' cannot be printed (processes: {', '.join(m.processes)})", mf.defaults.rule_id)
        elif printers is not None:
            dp = next((p for p in printers.printers if p.id == printers.default_printer), None)
            if dp is not None and m.id not in dp.supported_materials:
                err("defaults.material_id", f"material '{m.id}' is not supported by the default printer '{dp.id}' (supports {', '.join(dp.supported_materials)})",
                    mf.defaults.rule_id, "WARNING")
    if roles is not None:
        known = {r.id for r in roles.roles}
        for i, f in enumerate(mf.flags):
            if f.required_signoff_role not in known:
                err(f"flags[{i}].required_signoff_role", f"role '{f.required_signoff_role}' is not defined in roles.yaml", f.rule_id)
    return out
