"""payload_bays.yaml: battery and payload bay rules (PBY-* rules, docs/CHANGE_REQUESTS_PLAN.md 2.1).

All values are PLACEHOLDER. The always-emitted checklist items PBY-FLG-001..006 are flags for engineers (structure, vibration,
thermal, EMI / ingress, aerodynamics, battery fire containment): they are WARN or INFO and never PASS. `ui_defaults` holds the
editable form defaults of the swap check (UAV class 5-35 kg, payload 0.2-5 kg, batteries swappable): they are NOT rules (no rule_id,
not in the rule index, never enforced by a check). Optional file: without it the bay features answer PAYLOAD_BAYS_RULES_MISSING.
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .cr_common import Text
from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, Strict, Vec3

Retention = Literal["strap", "strap_pad", "latch", "screws"]
HatchRetention = Literal["snap", "screws", "latch"]
FlagTopic = Literal["structure_at_mounts", "vibration", "thermal", "emi_ingress", "aerodynamic_fov", "battery_fire_containment"]
FLAG_TOPICS: tuple[str, ...] = ("structure_at_mounts", "vibration", "thermal", "emi_ingress", "aerodynamic_fov", "battery_fire_containment")
EppClearanceStatus = Literal["needs_trial_part", "trial_part_measured"]
Pos = Annotated[float, Field(gt=0, le=100000)]


class PbyClearance(Rule):
    """PBY-CLR-001: minimum bay clearances per face group and pocket clearances per process."""
    min_clearance_side_mm: NonNegMm
    min_clearance_top_mm: NonNegMm
    min_clearance_bottom_mm: NonNegMm
    min_clearance_fore_mm: NonNegMm
    min_clearance_aft_mm: NonNegMm
    epp_pocket_clearance_mm: NonNegMm
    epp_pocket_clearance_status: EppClearanceStatus      # needs_trial_part until a printed-then-moulded trial part measured it
    trial_part_ref: Optional[Annotated[str, Field(min_length=1, max_length=200)]] = None
    print_pocket_clearance_mm: NonNegMm

    @model_validator(mode="after")
    def _check(self):
        if self.epp_pocket_clearance_status == "trial_part_measured" and not self.trial_part_ref:
            raise ValueError("epp_pocket_clearance_status trial_part_measured needs trial_part_ref (the fit-check record or trial part id)")
        return self


class PbySwell(Rule):
    """PBY-SWL-001: swell allowance by cell format on the pack dimensions. Flag only, not a safety claim."""
    pouch_swell_thickness_pct: Pct
    pouch_swell_length_pct: Pct
    cylindrical_swell_diameter_pct: Pct
    cylindrical_swell_length_pct: Pct
    flag_only: Literal[True]


class PbyRetention(Rule):
    """PBY-RET-001: retention choices, strap slot, pad and orientation key sizes. Batteries are swappable by default (latch)."""
    retention_choices: Annotated[list[Retention], Field(min_length=1)]
    default_retention: Retention
    strap_slot_width_mm: PosMm
    strap_slot_thickness_mm: PosMm
    pad_thickness_mm: NonNegMm
    orientation_key_size_mm: PosMm

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.retention_choices)) != len(self.retention_choices):
            raise ValueError("retention_choices must be unique")
        if self.default_retention not in self.retention_choices:
            raise ValueError("default_retention must be one of retention_choices")
        return self


class PbyVent(Rule):
    """PBY-VNT-001: vent opening as a share of the bay face. Checks the geometry opening only, never a thermal result."""
    vent_open_area_min_pct: Pct
    flag_only: Literal[True]


class PbyConnectorZone(Rule):
    """PBY-CON-001: connector access zone in front of the connector exit and the mate / unmate path."""
    access_zone_depth_mm: PosMm
    access_zone_width_mm: PosMm
    mate_path_clearance_mm: NonNegMm
    hot_swap_flag_text: Text                              # emitted as WARN, never PASS (arcing, inrush, polarity)


class WireClass(Strict):
    id: Ident
    label: Annotated[str, Field(min_length=1, max_length=80)]
    wire_mass_g_per_m: Annotated[float, Field(gt=0, le=10000)]


class PbyCable(Rule):
    """PBY-CBL-001: harness slack, bend radius factor, wire mass per metre by gauge class, longest run."""
    slack_pct: Pct
    min_bend_radius_factor: Annotated[float, Field(ge=1, le=100)]       # x cable outer diameter
    wire_classes: Annotated[list[WireClass], Field(min_length=1)]
    max_run_mm: PosMm

    @model_validator(mode="after")
    def _check(self):
        ids = [w.id for w in self.wire_classes]
        if len(set(ids)) != len(ids):
            raise ValueError("wire_classes ids must be unique")
        return self


class PbyTray(Rule):
    """PBY-TRY-001: tray travel (the CG adjustment range), slot width, detent pitch."""
    max_tray_travel_mm: PosMm
    slot_width_mm: PosMm
    detent_pitch_mm: PosMm

    @model_validator(mode="after")
    def _check(self):
        if self.detent_pitch_mm > self.max_tray_travel_mm:
            raise ValueError("detent_pitch_mm must not exceed max_tray_travel_mm")
        return self


class PbyHatch(Rule):
    """PBY-HAT-001: fuselage hatch opening margin, cover thickness and retention (snap reuses a joints.yaml snap rule)."""
    opening_margin_mm: NonNegMm
    cover_thickness_mm: PosMm
    retention: HatchRetention
    snap_rule_id: Optional[Annotated[str, Field(pattern=r"^[A-Z]{2,6}(-[A-Z0-9]+)+$")]] = None

    @model_validator(mode="after")
    def _check(self):
        if self.retention == "snap" and not self.snap_rule_id:
            raise ValueError("retention snap needs snap_rule_id (a snap_fit rule of joints.yaml, e.g. JNT-SNP-001)")
        return self


class AntennaZone(Strict):
    component_id: Ident
    zone_box_mm: Vec3
    keep_clear_of: Annotated[list[Literal["metal", "carbon", "battery", "motor"]], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        if any(v <= 0 for v in self.zone_box_mm):
            raise ValueError("zone_box_mm values must be positive")
        return self


class PbyAntenna(Rule):
    """PBY-ANT-001: antenna clearance box per antenna component and what it must stay clear of (flag only, no RF analysis)."""
    zones: Annotated[list[AntennaZone], Field(min_length=1)]
    flag_only: Literal[True]


class PbyFlag(Rule):
    """PBY-FLG-001..006: checklist item emitted on every bay report (WARN or INFO, never PASS)."""
    topic: FlagTopic
    status_emitted: Literal["WARN", "INFO"]
    text: Text
    required_signoff_role: Ident


class UiDefaultsNote(Strict):
    """Editable defaults of the swap-check form. NOT rules: no rule_id, never enforced by a check."""
    is_rule: Literal[False]
    editable: Literal[True]
    uav_class_mass_range_kg: Annotated[list[Annotated[float, Field(gt=0, le=100000)]], Field(min_length=2, max_length=2)]
    payload_mass_range_kg: Annotated[list[Annotated[float, Field(gt=0, le=100000)]], Field(min_length=2, max_length=2)]
    batteries_swappable: bool
    note: Text

    @model_validator(mode="after")
    def _check(self):
        for name in ("uav_class_mass_range_kg", "payload_mass_range_kg"):
            lo, hi = getattr(self, name)
            if lo > hi:
                raise ValueError(f"{name} must be [min, max] with min <= max")
        return self


class PayloadBaysFile(Strict):
    meta: Meta
    ui_defaults: UiDefaultsNote
    clearance: PbyClearance
    swell: PbySwell
    retention: PbyRetention
    vent: PbyVent
    connector_zone: PbyConnectorZone
    cable: PbyCable
    tray: PbyTray
    hatch: PbyHatch
    antenna: PbyAntenna
    flags: Annotated[list[PbyFlag], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        topics = [f.topic for f in self.flags]
        if len(set(topics)) != len(topics):
            raise ValueError("flags must have one item per topic")
        return self

    def flag(self, topic: str) -> Optional[PbyFlag]:
        return next((f for f in self.flags if f.topic == topic), None)


def run_payload_bays_crossrefs(pf: PayloadBaysFile | None, joints, roles, comps: dict) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if pf is None:
        return out
    F = "payload_bays.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    missing = [t for t in FLAG_TOPICS if pf.flag(t) is None]
    if missing:
        err("flags", f"checklist topics without a PBY-FLG item: {', '.join(missing)} (every bay report must emit all six flags)")
    if pf.clearance.epp_pocket_clearance_status == "needs_trial_part":
        err("clearance.epp_pocket_clearance_mm", "the EPP pocket clearance is a PLACEHOLDER that needs a trial part (print first, then measure): do not use it for "
            "an EPP bay before a fit-check record sets it", pf.clearance.rule_id, "WARNING")
    if joints is not None and pf.hatch.snap_rule_id:
        snap = {j.rule_id for j in joints.joint_types if j.joint_type == "snap_fit"}
        if pf.hatch.snap_rule_id not in snap:
            err("hatch.snap_rule_id", f"snap_rule_id '{pf.hatch.snap_rule_id}' is not a snap_fit rule of joints.yaml", pf.hatch.rule_id)
    if roles is not None:
        known = {r.id for r in roles.roles}
        for i, f in enumerate(pf.flags):
            if f.required_signoff_role not in known:
                err(f"flags[{i}].required_signoff_role", f"role '{f.required_signoff_role}' is not defined in roles.yaml", f.rule_id)
    for i, z in enumerate(pf.antenna.zones):
        hit = comps.get(z.component_id) if comps else None
        if comps and hit is None:
            err(f"antenna.zones[{i}].component_id", f"component '{z.component_id}' is not defined in components/", pf.antenna.rule_id)
        elif hit is not None and hit[1].component.component_type != "antenna":
            err(f"antenna.zones[{i}].component_id", f"component '{z.component_id}' is a {hit[1].component.component_type} component, not an antenna", pf.antenna.rule_id)
    return out
