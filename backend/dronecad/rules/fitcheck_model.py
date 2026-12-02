"""fitcheck.yaml: print-first fit-check rules (FIT-* rules, plan section 11). All values PLACEHOLDER.

FIT-PRT-001 interface-region print profile, FIT-GAU-001 gauges, FIT-TIM-001 print-time rate (optional: absent = the report says
'no estimate rule', never a guess), FIT-REC-001 record fields, items and statuses, FIT-LNK-001 link to the EPP / production step.
A fit check proves geometry fits and mates at the printed tolerance only; it makes no structural, thermal, EMI, ingress or
airworthiness claim. Optional file: without it the fit-check features answer FITCHECK_RULES_MISSING (409).
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, Strict

GaugeKind = Literal["battery", "payload", "connector_footprint", "keep_out", "canopy_battery_tool", "canopy_finger"]
FitItem = Literal["battery_go", "battery_nogo", "payload_go", "payload_nogo", "connector_footprint", "connector_mating", "latch",
                  "tray_travel", "harness_cable", "bay_mass", "canopy_battery_tool", "canopy_finger", "canopy_latch"]
FIT_ITEMS: tuple[str, ...] = ("battery_go", "battery_nogo", "payload_go", "payload_nogo", "connector_footprint", "connector_mating", "latch",
                              "tray_travel", "harness_cable", "bay_mass", "canopy_battery_tool", "canopy_finger", "canopy_latch")
RecordField = Literal["printed_by", "checked_by", "checked_at", "printer_id", "material_id", "part_hashes", "measured_notes"]
Pos = Annotated[float, Field(gt=0, le=1_000_000)]


class FitPrint(Rule):
    """FIT-PRT-001: fit-check print profile (reduced infill and walls, region margin around the interface)."""
    infill_pct: Annotated[float, Field(ge=0, le=100)]
    wall_line_count: Annotated[int, Field(ge=1, le=20)]
    region_margin_mm: NonNegMm
    include_frame_slice: bool
    max_parts_per_plate_count: Annotated[int, Field(ge=1, le=1000)]


class FitGauges(Rule):
    """FIT-GAU-001: go / no-go gauges."""
    nogo_margin_mm: PosMm
    gauge_tolerance_mm: NonNegMm
    plug_wall_thickness_mm: PosMm
    engraving_depth_mm: PosMm
    engraving_height_mm: PosMm
    default_gauges: Annotated[list[GaugeKind], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.default_gauges)) != len(self.default_gauges):
            raise ValueError("default_gauges must be unique")
        return self


class TimeOverride(Strict):
    printer: Ident
    material: Ident
    deposition_cm3_per_h: Pos


class FitTime(Rule):
    """FIT-TIM-001: print-time estimate rate; time_h = volume / rate x layer_time_factor. A labelled estimate ('slicer is authoritative')."""
    default_deposition_cm3_per_h: Pos
    layer_time_factor_ratio: Annotated[float, Field(ge=1, le=10)]
    overrides: list[TimeOverride] = Field(default_factory=list)

    def rate_cm3_per_h(self, printer: str, material: str) -> float:
        for o in self.overrides:
            if o.printer == printer and o.material == material:
                return o.deposition_cm3_per_h
        return self.default_deposition_cm3_per_h


class FitRecord(Rule):
    """FIT-REC-001: record fields, statuses, mandatory items and who may waive."""
    required_record_fields: Annotated[list[RecordField], Field(min_length=1)]
    statuses: Annotated[list[Ident], Field(min_length=2)]
    initial_status: Ident
    pass_status: Ident
    fail_status: Ident
    mandatory_items: Annotated[list[FitItem], Field(min_length=1)]
    optional_items: list[FitItem]
    waiver_allowed: bool
    waiver_roles: list[Ident]

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.statuses)) != len(self.statuses):
            raise ValueError("statuses must be unique")
        for name in ("initial_status", "pass_status", "fail_status"):
            if getattr(self, name) not in self.statuses:
                raise ValueError(f"{name} must be one of statuses")
        if len({self.initial_status, self.pass_status, self.fail_status}) != 3:
            raise ValueError("initial_status, pass_status and fail_status must be three different statuses")
        if len(set(self.mandatory_items)) != len(self.mandatory_items) or len(set(self.optional_items)) != len(self.optional_items):
            raise ValueError("mandatory_items and optional_items must be unique")
        both = set(self.mandatory_items) & set(self.optional_items)
        if both:
            raise ValueError(f"items {sorted(both)} are both mandatory and optional")
        if self.waiver_allowed and not self.waiver_roles:
            raise ValueError("waiver_allowed: true needs waiver_roles (which role may waive a missing PASS)")
        return self


class FitLink(Rule):
    """FIT-LNK-001: the EPP bay / canopy step requires a PASSED fit-check record for the same interface (or a recorded waiver)."""
    epp_requires_passed_fit_check: bool
    waiver_allowed: bool


class FitCheckFile(Strict):
    meta: Meta
    print_profile: FitPrint
    gauges: FitGauges
    time_estimate: Optional[FitTime] = None
    record: FitRecord
    link: FitLink


def run_fitcheck_crossrefs(ff: FitCheckFile | None, processes, printers, materials, roles) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if ff is None:
        return out
    F = "fitcheck.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    prn = next((p for p in processes.processes if p.process == "print"), None) if processes is not None else None
    if prn is not None:
        if prn.default_infill_pct is not None and ff.print_profile.infill_pct > prn.default_infill_pct:
            err("print_profile.infill_pct", f"fit-check infill {ff.print_profile.infill_pct:g} % is above the print default {prn.default_infill_pct:g} % ({prn.rule_id}): "
                "the fit-check profile is meant to be lighter", ff.print_profile.rule_id, "WARNING")
        if prn.layer_height_mm is not None and ff.gauges.engraving_depth_mm < prn.layer_height_mm:
            err("gauges.engraving_depth_mm", f"engraving depth {ff.gauges.engraving_depth_mm:g} mm is below one layer ({prn.layer_height_mm:g} mm, {prn.rule_id}): "
                "the text would not print", ff.gauges.rule_id, "WARNING")
    if ff.time_estimate is not None:
        ids = {p.id for p in printers.printers} if printers is not None else None
        mats = {m.id for m in materials.materials} if materials is not None else None
        seen = Counter((o.printer, o.material) for o in ff.time_estimate.overrides)
        for k, v in seen.items():
            if v > 1:
                err("time_estimate.overrides", f"override for printer '{k[0]}' and material '{k[1]}' is defined {v} times", ff.time_estimate.rule_id)
        for i, o in enumerate(ff.time_estimate.overrides):
            if ids is not None and o.printer not in ids:
                err(f"time_estimate.overrides[{i}].printer", f"printer '{o.printer}' is not defined in printers.yaml", ff.time_estimate.rule_id)
            if mats is not None and o.material not in mats:
                err(f"time_estimate.overrides[{i}].material", f"material '{o.material}' is not defined in materials.yaml", ff.time_estimate.rule_id)
    else:
        err("time_estimate", "no FIT-TIM-001 rule: fit-check reports say 'no estimate rule' instead of a print time", None, "WARNING")
    if roles is not None:
        known = {r.id for r in roles.roles}
        for i, r in enumerate(ff.record.waiver_roles):
            if r not in known:
                err(f"record.waiver_roles[{i}]", f"role '{r}' is not defined in roles.yaml", ff.record.rule_id)
    if ff.record.waiver_allowed != ff.link.waiver_allowed:
        err("link.waiver_allowed", "FIT-LNK-001 waiver_allowed differs from FIT-REC-001 waiver_allowed: a waiver would be allowed by one rule and refused by the other",
            ff.link.rule_id, "WARNING")
    return out
