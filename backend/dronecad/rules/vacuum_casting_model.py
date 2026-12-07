"""vacuum_casting.yaml: silicone-mould vacuum casting rules (VCS-* rules, docs/VACUUM_CASTING.md section 4). All values PLACEHOLDER.

VCS-WSP-001 workshop (chamber, mixing cup, master printers), VCS-SPL-001 automatic split into cast segments, VCS-SIL-* silicones,
VCS-RES-* resins (each mapped to a materials.yaml material), VCS-MLD-001 mould box / parting board / cut ridge, VCS-GAT-001 sprue and
vents, VCS-UND-001 undercut depth per Shore hardness, VCS-PRT-001 part checks. Rule checks, estimates and starting-point geometry
only: no flow, bubble or cure simulation and no structural claim; PU castings are prototypes. Optional file: without it the
vacuum casting features answer VACUUM_CASTING_RULES_MISSING (409) and validation warns.
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, Money, NonNegMm, Pct, PosMm, Rule, Strict, Vec3
from .techniques_model import PartClassT

Label = Annotated[str, Field(min_length=1, max_length=60)]
Shore = Annotated[int, Field(ge=5, le=95)]
Ratio = Annotated[float, Field(gt=0, le=100)]
Hours = Annotated[float, Field(gt=0, le=1000)]
Secs = Annotated[float, Field(gt=0, le=100_000)]
Count = Annotated[int, Field(ge=1, le=10_000)]
Density = Annotated[float, Field(gt=0, le=25_000)]
Shrink = Annotated[float, Field(ge=0, le=10)]
BoxBuild = Literal["printed", "laser"]
JointKind = Literal["tongue_pins", "pins", "butt"]
Method = Literal["cut", "two_part"]
Fill = Literal["top", "bottom"]


class VcsWorkshop(Rule):
    """VCS-WSP-001: vacuum chamber, degassing headroom, largest mixing cup, master printers."""
    chamber_inner_mm: Vec3
    chamber_headroom_mm: NonNegMm
    max_cup_volume_cm3: Annotated[float, Field(gt=0, le=1_000_000)]
    master_printers: Annotated[list[Ident], Field(min_length=1)]
    default_box_build: BoxBuild
    max_pours_per_mould_count: Annotated[int, Field(ge=1, le=20)]

    @model_validator(mode="after")
    def _check(self):
        if any(v <= 0 for v in self.chamber_inner_mm):
            raise ValueError("chamber_inner_mm values must be positive")
        if self.chamber_headroom_mm >= self.chamber_inner_mm[2]:
            raise ValueError("chamber_headroom_mm must be smaller than the chamber inner height (chamber_inner_mm[2])")
        if len(set(self.master_printers)) != len(self.master_printers):
            raise ValueError("master_printers must be unique")
        return self


class VcsSplit(Rule):
    """VCS-SPL-001: automatic split of parts whose mould does not fit the chamber (section 5)."""
    auto_split: bool
    max_segments_count: Annotated[int, Field(ge=2, le=100)]
    cut_scan_window_mm: NonNegMm
    scan_step_mm: PosMm
    min_feature_distance_mm: NonNegMm
    min_cut_area_mm2: Annotated[float, Field(ge=0, le=1_000_000)]
    snap_to_rib_grid: bool
    default_joint: JointKind
    tongue_joint: Ident
    pin_joint: Ident
    adhesive: Annotated[str, Field(min_length=1, max_length=200)]
    clamp_h: Hours

    @model_validator(mode="after")
    def _check(self):
        if self.cut_scan_window_mm > 0 and self.scan_step_mm > self.cut_scan_window_mm:
            raise ValueError("scan_step_mm must be <= cut_scan_window_mm")
        return self


class VcsSilicone(Rule):
    """VCS-SIL-*: one moulding silicone (datasheet values)."""
    id: Ident
    label: Label
    hardness_shore_a: Shore
    density_kg_m3: Density
    mix_b_per_a_by_weight_ratio: Ratio
    pot_life_s: Secs
    demould_h: Hours
    linear_shrink_pct: Shrink
    degas_expansion_factor: Annotated[float, Field(ge=1, le=20)]
    castings_per_mould_count: Count
    price_eur_per_kg: Money


class VcsResin(Rule):
    """VCS-RES-*: one two-part PU casting resin (datasheet values); `material` names its materials.yaml entry."""
    id: Ident
    label: Label
    material: Ident
    density_kg_m3: Density
    mix_b_per_a_by_weight_ratio: Ratio
    pot_life_s: Secs
    demould_h: Hours
    linear_shrink_pct: Shrink
    min_wall_mm: PosMm
    max_wall_mm: PosMm
    price_eur_per_kg: Money

    @model_validator(mode="after")
    def _check(self):
        if self.min_wall_mm > self.max_wall_mm:
            raise ValueError("min_wall_mm must be <= max_wall_mm")
        return self


class VcsMould(Rule):
    """VCS-MLD-001: silicone wall / cover, mould box build, parting board, cut-guide ridge, default method."""
    silicone_wall_mm: PosMm
    top_cover_mm: PosMm
    printed_wall_mm: PosMm
    panel_thickness_mm: PosMm
    board_clearance_mm: NonNegMm
    key_count: Annotated[int, Field(ge=0, le=16)]
    key_diameter_mm: PosMm
    cut_ridge_height_mm: PosMm
    cut_ridge_width_mm: PosMm
    cut_ridge_default: bool
    default_method: Method
    volume_check_pct: Pct


class VcsGating(Rule):
    """VCS-GAT-001: sprue, funnel, runner clearance, vents, mixing loss."""
    default_fill: Fill
    sprue_diameter_mm: PosMm
    funnel_top_diameter_mm: PosMm
    funnel_height_mm: PosMm
    runner_clearance_mm: NonNegMm
    vent_diameter_mm: PosMm
    vent_spacing_mm: PosMm
    mix_loss_pct: Pct

    @model_validator(mode="after")
    def _check(self):
        if self.funnel_top_diameter_mm < self.sprue_diameter_mm:
            raise ValueError("funnel_top_diameter_mm must be >= sprue_diameter_mm")
        return self


class UndercutDepth(Strict):
    hardness_shore_a: Shore
    max_depth_mm: PosMm


class VcsUndercut(Rule):
    """VCS-UND-001: undercut depth the silicone stretches over, per Shore A; hard limit factor; deep zero-draft walls."""
    max_undercut_depth: Annotated[list[UndercutDepth], Field(min_length=1)]
    hard_limit_factor: Annotated[float, Field(ge=1, le=10)]
    deep_wall_mm: PosMm

    @model_validator(mode="after")
    def _check(self):
        shores = [u.hardness_shore_a for u in self.max_undercut_depth]
        if len(set(shores)) != len(shores):
            raise ValueError("max_undercut_depth has the same hardness_shore_a more than once")
        return self

    def depth_for(self, shore: int) -> float | None:
        return next((u.max_depth_mm for u in self.max_undercut_depth if u.hardness_shore_a == shore), None)


class VcsPart(Rule):
    """VCS-PRT-001: thin tall feature limit and the part classes vacuum casting is offered for."""
    max_feature_aspect_ratio: Annotated[float, Field(gt=0, le=1000)]
    part_classes: Annotated[list[PartClassT], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.part_classes)) != len(self.part_classes):
            raise ValueError("part_classes must be unique")
        return self


class VacuumCastingFile(Strict):
    meta: Meta
    workshop: VcsWorkshop
    split: VcsSplit
    silicones: Annotated[list[VcsSilicone], Field(min_length=1)]
    default_silicone: Ident
    resins: Annotated[list[VcsResin], Field(min_length=1)]
    default_resin: Ident
    mould: VcsMould
    gating: VcsGating
    undercut: VcsUndercut
    part: VcsPart

    @model_validator(mode="after")
    def _check(self):
        for name, items in (("silicones", self.silicones), ("resins", self.resins)):
            for k, v in Counter(x.id for x in items).items():
                if v > 1:
                    raise ValueError(f"{name} id '{k}' is defined {v} times")
        if self.silicone(self.default_silicone) is None:
            raise ValueError(f"default_silicone '{self.default_silicone}' is not one of the silicones")
        if self.resin(self.default_resin) is None:
            raise ValueError(f"default_resin '{self.default_resin}' is not one of the resins")
        return self

    def silicone(self, sid: str) -> VcsSilicone | None:
        return next((s for s in self.silicones if s.id == sid), None)

    def resin(self, rid: str) -> VcsResin | None:
        return next((r for r in self.resins if r.id == rid), None)


def run_vacuum_casting_crossrefs(vf: VacuumCastingFile | None, materials, printers, joints) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if vf is None:
        return out
    F = "vacuum_casting.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    if printers is not None:
        known = {p.id for p in printers.printers}
        for i, p in enumerate(vf.workshop.master_printers):
            if p not in known:
                err(f"workshop.master_printers[{i}]", f"printer '{p}' is not defined in printers.yaml", vf.workshop.rule_id)
    if joints is not None:
        jids = {j.id for j in joints.joint_types}
        for f in ("tongue_joint", "pin_joint"):
            j = getattr(vf.split, f)
            if j not in jids:
                err(f"split.{f}", f"joint type '{j}' is not defined in joints.yaml", vf.split.rule_id)
    if materials is not None:
        mats = {m.id: m for m in materials.materials}
        for i, r in enumerate(vf.resins):
            m = mats.get(r.material)
            if m is None:
                err(f"resins[{i}].material", f"material '{r.material}' is not defined in materials.yaml", r.rule_id)
            elif "vacuum_cast" not in m.processes:
                err(f"resins[{i}].material", f"material '{r.material}' does not list process 'vacuum_cast' in materials.yaml", r.rule_id)
    for i, s in enumerate(vf.silicones):
        if vf.undercut.depth_for(s.hardness_shore_a) is None:
            err(f"silicones[{i}].hardness_shore_a", f"Shore {s.hardness_shore_a} A has no entry in undercut.max_undercut_depth "
                f"({vf.undercut.rule_id}): the undercut check cannot run for '{s.id}'", s.rule_id)
    w = vf.workshop
    if vf.mould.silicone_wall_mm * 2 >= min(w.chamber_inner_mm[0], w.chamber_inner_mm[1]):
        err("mould.silicone_wall_mm", "two silicone walls do not leave any room for a part inside the chamber", vf.mould.rule_id)
    return out
