"""canopy.yaml: fuselage canopy (access hatch) rules (CNP-* rules, plan sections 12 and 13). 17 rules, all PLACEHOLDER.

User decision 2026-12-02: no single option is imposed. ALL latch types (magnet_pin, quarter_turn, cam, hook, screws, snap), both
opening styles (hinged with a selectable hinge side, removable) and all sealing options (none, drip_lip, gasket_groove) are offered
and chosen per design. Every option has an `enabled` flag so the engineers can switch off options the company does not allow;
a list whose options are all disabled is rejected. The five CNP-FLG items are always emitted as WARN (never PASS): structure,
retention in flight, ingress, vibration, aerodynamics. Magnet pull force, latch loads and seal values are engineers' values and are
NOT provided. Optional file: without it the canopy features answer CANOPY_RULES_MISSING (409).
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .cr_common import Text
from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, RuleId, Strict

LatchType = Literal["magnet_pin", "quarter_turn", "cam", "hook", "screws", "snap"]
LATCH_TYPES: tuple[str, ...] = ("magnet_pin", "quarter_turn", "cam", "hook", "screws", "snap")
OpeningStyle = Literal["hinged", "removable"]
OPENING_STYLES: tuple[str, ...] = ("hinged", "removable")
SealOption = Literal["none", "drip_lip", "gasket_groove"]
SEAL_OPTIONS: tuple[str, ...] = ("none", "drip_lip", "gasket_groove")
HingeSide = Literal["front", "rear", "port", "starboard"]
HINGE_SIDES: tuple[str, ...] = ("front", "rear", "port", "starboard")
SwapDirection = Literal["top", "rear", "side"]
FlagTopic = Literal["structure", "retention_in_flight", "ingress", "vibration", "aerodynamics"]
FLAG_TOPICS: tuple[str, ...] = ("structure", "retention_in_flight", "ingress", "vibration", "aerodynamics")
Count = Annotated[int, Field(ge=1, le=1000)]


def _need_enabled(items, name: str):
    if not any(i.enabled for i in items):
        raise ValueError(f"{name}: every option is disabled; at least one must be enabled (the enabled option list is empty)")


class CnpOpening(Rule):
    """CNP-OPN-001: opening sizing."""
    battery_clearance_mm: NonNegMm
    finger_tool_clearance_mm: NonNegMm
    avionics_reach_mm: NonNegMm
    min_opening_length_mm: PosMm
    min_opening_width_mm: PosMm
    corner_radius_mm: NonNegMm
    swap_directions_allowed: Annotated[list[SwapDirection], Field(min_length=1)]
    bay_rule_ids: Annotated[list[RuleId], Field(min_length=1)]          # PBY-* rules the clearance zones come from

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.swap_directions_allowed)) != len(self.swap_directions_allowed):
            raise ValueError("swap_directions_allowed must be unique")
        return self


class CnpRim(Rule):
    """CNP-RIM-001: rim and ledge."""
    ledge_width_mm: PosMm
    ledge_depth_mm: PosMm
    rim_thickening_mm: NonNegMm
    doubler_width_mm: NonNegMm
    doubler_thickness_mm: NonNegMm
    edge_frame_thickness_mm: PosMm
    flush_step_mm: NonNegMm


class CnpCanopy(Rule):
    """CNP-CAN-001: canopy part."""
    thickness_print_mm: PosMm
    thickness_epp_mm: PosMm
    thickness_composite_mm: PosMm
    fit_clearance_mm: NonNegMm
    edge_overlap_mm: NonNegMm
    mass_density_note: Text


class CnpLatch(Rule):
    """CNP-LAT-001..006: one per latch type; the fields of the chosen type must be present. Magnet pull force and latch loads are NOT provided."""
    latch_type: LatchType
    enabled: bool
    label: Annotated[str, Field(min_length=1, max_length=80)]
    hardware_mass_g: Annotated[float, Field(ge=0, le=100000)]
    magnet_diameter_mm: Optional[PosMm] = None
    magnet_count: Optional[Count] = None
    peg_diameter_mm: Optional[PosMm] = None
    pocket_clearance_mm: Optional[NonNegMm] = None
    quarter_turn_receiver_mm: Optional[PosMm] = None
    cam_throw_mm: Optional[PosMm] = None
    hook_engagement_mm: Optional[PosMm] = None
    fastener: Optional[Ident] = None
    fastener_count: Optional[Count] = None
    snap_rule_id: Optional[RuleId] = None

    @model_validator(mode="after")
    def _check(self):
        need = {"magnet_pin": ("magnet_diameter_mm", "magnet_count", "peg_diameter_mm", "pocket_clearance_mm"),
                "quarter_turn": ("quarter_turn_receiver_mm",), "cam": ("cam_throw_mm",), "hook": ("hook_engagement_mm",),
                "screws": ("fastener", "fastener_count"), "snap": ("snap_rule_id",)}[self.latch_type]
        miss = [f for f in need if getattr(self, f) is None]
        if miss:
            raise ValueError(f"latch_type '{self.latch_type}' needs {', '.join(miss)}")
        return self


class HingeSideOption(Strict):
    id: HingeSide
    enabled: bool


class CnpHinge(Rule):
    """CNP-HNG-001: hinge (reuses the pin_hinge joint rule fields); the selectable hinge sides."""
    sides: Annotated[list[HingeSideOption], Field(min_length=1)]
    pin_diameter_mm: PosMm
    knuckle_length_mm: PosMm
    knuckle_count: Count
    max_open_angle_deg: Annotated[float, Field(gt=0, le=180)]
    joint_rule_id: RuleId

    @model_validator(mode="after")
    def _check(self):
        ids = [s.id for s in self.sides]
        if len(set(ids)) != len(ids):
            raise ValueError("hinge sides must be unique")
        _need_enabled(self.sides, "hinge sides")
        return self


class CnpSeal(Rule):
    """CNP-SEL-001: seal geometry. Flag only: no ingress analysis, no sourced values (take them from a gasket supplier datasheet)."""
    groove_width_mm: PosMm
    groove_depth_mm: PosMm
    gasket_section_mm: PosMm
    drip_lip_height_mm: PosMm
    drip_lip_width_mm: PosMm
    flag_only: Literal[True]


class CnpIntegration(Rule):
    """CNP-INT-001: merge with the root-pin hatch, CG shift warning, generated by default."""
    merge_with_rule_id: RuleId
    cg_shift_warn_pct_mac: Pct
    default_enabled: bool


class CnpFlag(Rule):
    """CNP-FLG-001..005: checklist item, always emitted as WARN, never PASS."""
    topic: FlagTopic
    status_emitted: Literal["WARN"]
    text: Text
    required_signoff_role: Ident


class OptionEntry(Strict):
    id: Ident
    label: Annotated[str, Field(min_length=1, max_length=80)]
    enabled: bool
    effect_note: Text                 # what the option changes (pockets, hardware, mass), shown next to the chooser


class CanopyOptions(Strict):
    """Selectable options that are not rules of their own (no rule_id): opening style and sealing. Latch types are the CNP-LAT rules."""
    opening_styles: Annotated[list[OptionEntry], Field(min_length=1)]
    sealing: Annotated[list[OptionEntry], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        for name, items, allowed in (("opening_styles", self.opening_styles, OPENING_STYLES), ("sealing", self.sealing, SEAL_OPTIONS)):
            ids = [o.id for o in items]
            if len(set(ids)) != len(ids):
                raise ValueError(f"{name} ids must be unique")
            bad = [i for i in ids if i not in allowed]
            if bad:
                raise ValueError(f"{name}: unknown option(s) {bad}; allowed: {', '.join(allowed)}")
            miss = [a for a in allowed if a not in ids]
            if miss:
                raise ValueError(f"{name}: option(s) {miss} are missing; list every option and use enabled: false to switch one off")
            _need_enabled(items, name)
        return self


class CanopyFile(Strict):
    meta: Meta
    options: CanopyOptions
    opening: CnpOpening
    rim: CnpRim
    canopy: CnpCanopy
    latch_types: Annotated[list[CnpLatch], Field(min_length=1)]
    hinge: CnpHinge
    seal: CnpSeal
    integration: CnpIntegration
    flags: Annotated[list[CnpFlag], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        types = [l.latch_type for l in self.latch_types]
        if len(set(types)) != len(types):
            raise ValueError("latch_types must have one entry per latch type")
        miss = [t for t in LATCH_TYPES if t not in types]
        if miss:
            raise ValueError(f"latch_types: {miss} are missing; list every latch type and use enabled: false to switch one off")
        _need_enabled(self.latch_types, "latch_types")
        topics = [f.topic for f in self.flags]
        if len(set(topics)) != len(topics):
            raise ValueError("flags must have one item per topic")
        miss = [t for t in FLAG_TOPICS if t not in topics]
        if miss:
            raise ValueError(f"flags: topics {miss} are missing (all five CNP-FLG items are always emitted)")
        return self

    def latch(self, latch_type: str) -> Optional[CnpLatch]:
        return next((l for l in self.latch_types if l.latch_type == latch_type), None)

    def enabled_latch_types(self) -> list[str]:
        return [l.latch_type for l in self.latch_types if l.enabled]

    def enabled_opening_styles(self) -> list[str]:
        return [o.id for o in self.options.opening_styles if o.enabled]

    def enabled_sealing(self) -> list[str]:
        return [o.id for o in self.options.sealing if o.enabled]

    def enabled_hinge_sides(self) -> list[str]:
        return [s.id for s in self.hinge.sides if s.enabled]


def run_canopy_crossrefs(cf: CanopyFile | None, joints, roles, payload_bays) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if cf is None:
        return out
    F = "canopy.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    if joints is not None:
        fast = {f.id for f in joints.fastener_library}
        by_rule = {j.rule_id: j for j in joints.joint_types}

        def need(path: str, rid: str, kind: str, owner: str):
            j = by_rule.get(rid)
            if j is None:
                err(path, f"joint rule '{rid}' is not defined in joints.yaml", owner)
            elif j.joint_type != kind:
                err(path, f"joint rule '{rid}' is a {j.joint_type} rule; a {kind} rule is needed", owner)

        for i, l in enumerate(cf.latch_types):
            if l.fastener is not None and l.fastener not in fast:
                err(f"latch_types[{i}].fastener", f"fastener '{l.fastener}' is not in the fastener library (joints.yaml)", l.rule_id)
            if l.snap_rule_id is not None:
                need(f"latch_types[{i}].snap_rule_id", l.snap_rule_id, "snap_fit", l.rule_id)
        need("hinge.joint_rule_id", cf.hinge.joint_rule_id, "pin_hinge", cf.hinge.rule_id)
        need("integration.merge_with_rule_id", cf.integration.merge_with_rule_id, "access_hatch", cf.integration.rule_id)
    if roles is not None:
        known = {r.id for r in roles.roles}
        for i, f in enumerate(cf.flags):
            if f.required_signoff_role not in known:
                err(f"flags[{i}].required_signoff_role", f"role '{f.required_signoff_role}' is not defined in roles.yaml", f.rule_id)
    if payload_bays is not None:
        have = {payload_bays.clearance.rule_id, payload_bays.swell.rule_id, payload_bays.retention.rule_id, payload_bays.vent.rule_id,
                payload_bays.connector_zone.rule_id, payload_bays.cable.rule_id, payload_bays.tray.rule_id, payload_bays.hatch.rule_id,
                payload_bays.antenna.rule_id} | {f.rule_id for f in payload_bays.flags}
        for i, rid in enumerate(cf.opening.bay_rule_ids):
            if rid not in have:
                err(f"opening.bay_rule_ids[{i}]", f"rule '{rid}' is not defined in payload_bays.yaml", cf.opening.rule_id)
    else:
        err("opening.bay_rule_ids", "payload_bays.yaml is missing: the connector access zone and tray travel used to size the opening cannot be resolved",
            cf.opening.rule_id, "WARNING")
    if cf.rim.rim_thickening_mm > 0 and cf.rim.flush_step_mm > cf.rim.ledge_depth_mm:
        err("rim.flush_step_mm", "flush_step_mm is deeper than the ledge: the canopy would not sit on the ledge", cf.rim.rule_id)
    return out
