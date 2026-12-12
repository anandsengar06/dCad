"""moulding.yaml: mould-ready geometry and moulding check rules (docs/MOULDING.md).

Pydantic models (typed access + cross-field checks) and the cross-file checks the loader runs (materials exist, DFM processes
exist, unique ids, one draft / ejection rule per family, injection materials carry a flow limit, SPI classes ascending).
Optional file: without it the moulding endpoints answer MOULDING_RULES_MISSING. Also the wall-thickness map limits (MLD-WALL-*),
vent notes (MLD-VNT-*) and the mould pack (MLD-PACK-001): one wall / vent rule per injection and foam family, the foam wall map
agrees with the bead rule (MLD-FOAM-001) and the injection wall map with the DFM injection process.
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, Strict

Family = Literal["injection", "foam", "composite"]
FAMILIES: tuple[str, ...] = ("injection", "foam", "composite")
Deg30 = Annotated[float, Field(ge=0, le=30)]
Density = Annotated[float, Field(gt=0, le=20000)]
FracPct = Annotated[float, Field(gt=0, le=100)]
Cavities = Annotated[list[Annotated[int, Field(ge=1, le=64)]], Field(min_length=1)]


class MldParting(Rule):
    side_face_tolerance_deg: Annotated[float, Field(ge=0, le=10)]
    planar_tolerance_mm: PosMm
    shutoff_min_draft_deg: Deg30
    insert_margin_mm: PosMm
    max_step_triangles_count: Annotated[int, Field(ge=0, le=1_000_000)]


class MldDraft(Rule):
    process_family: Family
    min_draft_polished_deg: Deg30
    min_draft_textured_deg: Deg30

    @model_validator(mode="after")
    def _check(self):
        if self.min_draft_textured_deg < self.min_draft_polished_deg:
            raise ValueError("min_draft_textured_deg must be >= min_draft_polished_deg")
        return self


class MldDraftCorrection(Rule):
    planar_face_min_edge_angle_deg: Annotated[float, Field(ge=0, le=90)]
    max_correction_deg: Annotated[float, Field(gt=0, le=30)]


class _Tool(Rule):
    dfm_process: Ident
    mould_wall_margin_mm: NonNegMm
    steel_above_cavity_mm: NonNegMm
    stack_allowance_mm: NonNegMm
    tool_density_kg_m3: Density
    mould_solid_fraction_pct: FracPct


class MldInjection(_Tool):
    cavity_pressure_mpa: Annotated[float, Field(gt=0, le=300)]
    clamp_safety_factor: Annotated[float, Field(ge=1, le=3)]
    runner_allowance_pct: Pct
    max_gates_count: Annotated[int, Field(ge=1, le=64)]
    gate_search_radius_ratio: Annotated[float, Field(gt=0, le=1)]
    gate_side: Literal["cavity", "core"]
    cavity_options_count: Cavities
    max_shot_usage_pct: FracPct
    cavity_spacing_mm: NonNegMm
    family_mould_allowed: bool

    @model_validator(mode="after")
    def _check(self):
        if sorted(set(self.cavity_options_count)) != list(self.cavity_options_count):
            raise ValueError("cavity_options_count must be strictly ascending")
        return self


class MldFoam(_Tool):
    min_bead_layers_count: Annotated[int, Field(ge=1, le=20)]
    bead_diameter_mm: PosMm
    max_thickness_mm: PosMm
    max_wall_variation_ratio: Annotated[float, Field(ge=1, le=1000)]
    fill_gun_spacing_mm: PosMm
    cavity_options_count: Cavities
    cavity_spacing_mm: NonNegMm
    max_tool_size_mm: Annotated[list[Annotated[float, Field(gt=0, le=100000)]], Field(min_length=2, max_length=2)]
    family_mould_allowed: bool

    @property
    def min_wall_mm(self) -> float:
        return self.min_bead_layers_count * self.bead_diameter_mm

    @model_validator(mode="after")
    def _check(self):
        if sorted(set(self.cavity_options_count)) != list(self.cavity_options_count):
            raise ValueError("cavity_options_count must be strictly ascending")
        if self.max_thickness_mm <= self.min_bead_layers_count * self.bead_diameter_mm:
            raise ValueError("max_thickness_mm must be larger than min_bead_layers_count x bead_diameter_mm")
        return self


class MldComposite(_Tool):
    pass


class MldPress(Rule):
    id: Ident
    clamp_force_n: Annotated[float, Field(gt=0, le=1e9)]
    max_shot_weight_g: Annotated[float, Field(gt=0, le=1_000_000)]
    tie_bar_spacing_mm: Annotated[list[Annotated[float, Field(gt=0, le=100000)]], Field(min_length=2, max_length=2)]
    max_mould_height_mm: PosMm


class MldMaterial(Rule):
    material: Ident
    process_family: Family
    shrink_pct: Annotated[float, Field(ge=0, le=10)]
    max_flow_length_ratio: Optional[Annotated[float, Field(gt=0, le=2000)]] = None

    @model_validator(mode="after")
    def _check(self):
        if self.process_family == "injection" and self.max_flow_length_ratio is None:
            raise ValueError("max_flow_length_ratio is required for process_family 'injection'")
        return self


class MldEjection(Rule):
    process_family: Family
    pin_diameters_mm: Annotated[list[PosMm], Field(min_length=1)]
    pin_grid_spacing_mm: PosMm
    min_pin_spacing_mm: PosMm
    min_pins_count: Annotated[int, Field(ge=1, le=1000)]
    max_pins_count: Annotated[int, Field(ge=1, le=1000)]
    edge_clearance_mm: NonNegMm
    max_face_tilt_deg: Annotated[float, Field(ge=0, le=45)]
    cosmetic_side: Literal["cavity", "core", "none"]

    @model_validator(mode="after")
    def _check(self):
        if self.min_pins_count > self.max_pins_count:
            raise ValueError("min_pins_count must be <= max_pins_count")
        if sorted(set(self.pin_diameters_mm)) != list(self.pin_diameters_mm):
            raise ValueError("pin_diameters_mm must be strictly ascending")
        return self


class MldSpi(Rule):
    spi_class: Literal["101", "102", "103", "104", "105"]
    max_cycles_count: Annotated[int, Field(ge=1, le=10_000_000_000)]


class MldWall(Rule):
    """MLD-WALL-*: wall-thickness map limits of one process family (thin: short shot / bead fill; thick: sink / poor fusion)."""
    process_family: Literal["injection", "foam"]
    min_wall_mm: PosMm
    max_wall_mm: PosMm
    max_wall_variation_ratio: Annotated[float, Field(ge=1, le=1000)]
    spot_fail_area_pct: Annotated[float, Field(gt=0, le=100)]

    @model_validator(mode="after")
    def _check(self):
        if self.max_wall_mm <= self.min_wall_mm:
            raise ValueError("max_wall_mm must be larger than min_wall_mm")
        return self


class MldVent(Rule):
    """MLD-VNT-*: vent notes (injection air vents on the parting line, bead-foam steam vents on both halves)."""
    process_family: Literal["injection", "foam"]
    vent_kind: Literal["air_vent", "steam_vent"]
    vent_spacing_mm: PosMm
    vent_size_mm: PosMm

    @model_validator(mode="after")
    def _check(self):
        want = {"injection": "air_vent", "foam": "steam_vent"}[self.process_family]
        if self.vent_kind != want:
            raise ValueError(f"vent_kind must be '{want}' for process_family '{self.process_family}'")
        return self


class MldPack(Rule):
    """MLD-PACK-001: the mould pack for the toolmaker (Simple card issue count, wall-map sampling, part STEP limit, summary format)."""
    top_issues_count: Annotated[int, Field(ge=1, le=50)]
    wall_map_samples_count: Annotated[int, Field(ge=48, le=20000)]
    part_step_max_triangles_count: Annotated[int, Field(ge=0, le=1_000_000)]
    summary_format: Literal["html"]


class MouldingFile(Strict):
    meta: Meta
    parting: MldParting
    draft: Annotated[list[MldDraft], Field(min_length=1)]
    draft_correction: MldDraftCorrection
    injection: MldInjection
    foam: MldFoam
    composite: MldComposite
    presses: Annotated[list[MldPress], Field(min_length=1)]
    materials: Annotated[list[MldMaterial], Field(min_length=1)]
    ejection: Annotated[list[MldEjection], Field(min_length=1)]
    spi_classes: Annotated[list[MldSpi], Field(min_length=1)]
    wall: Annotated[list[MldWall], Field(min_length=1)]
    vents: Annotated[list[MldVent], Field(min_length=1)]
    mould_pack: MldPack

    def wall_rule(self, family: str) -> MldWall | None:
        return next((w for w in self.wall if w.process_family == family), None)

    def vent_rule(self, family: str) -> MldVent | None:
        return next((v for v in self.vents if v.process_family == family), None)

    def draft_rule(self, family: str) -> MldDraft | None:
        return next((d for d in self.draft if d.process_family == family), None)

    def ejection_rule(self, family: str) -> MldEjection | None:
        return next((e for e in self.ejection if e.process_family == family), None)

    def material(self, material: str | None, family: str) -> MldMaterial | None:
        return next((m for m in self.materials if m.material == material and m.process_family == family), None)

    def family(self, family: str):
        return {"injection": self.injection, "foam": self.foam, "composite": self.composite}[family]


def run_moulding_crossrefs(mf: MouldingFile | None, materials, dfm) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if mf is None:
        return out
    F = "moulding.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    for name, items in (("draft", mf.draft), ("ejection", mf.ejection), ("wall", mf.wall), ("vents", mf.vents)):
        for k, v in Counter(x.process_family for x in items).items():
            if v > 1:
                err(name, f"process_family '{k}' has {v} {name} rules; expected one")
    for fam in FAMILIES:
        if mf.draft_rule(fam) is None:
            err("draft", f"no draft rule for process_family '{fam}'")
    for fam in ("injection", "foam"):
        if mf.ejection_rule(fam) is None:
            err("ejection", f"no ejection rule for process_family '{fam}'")
    for fam in ("injection", "foam"):
        if mf.wall_rule(fam) is None:
            err("wall", f"no wall-thickness map rule for process_family '{fam}'")
        if mf.vent_rule(fam) is None:
            err("vents", f"no vent rule for process_family '{fam}'")
    wf = mf.wall_rule("foam")
    if wf is not None:                                   # the bead-foam wall map must agree with the bead-foam moulding rule
        bead_min = mf.foam.min_bead_layers_count * mf.foam.bead_diameter_mm
        i = mf.wall.index(wf)
        if wf.min_wall_mm < bead_min - 1e-9:
            err(f"wall[{i}].min_wall_mm", f"min_wall_mm {wf.min_wall_mm:g} mm is below {mf.foam.min_bead_layers_count} bead layers x "
                f"{mf.foam.bead_diameter_mm:g} mm = {bead_min:g} mm ({mf.foam.rule_id}): such a wall cannot fill with beads", wf.rule_id)
        if wf.max_wall_mm > mf.foam.max_thickness_mm + 1e-9:
            err(f"wall[{i}].max_wall_mm", f"max_wall_mm {wf.max_wall_mm:g} mm exceeds max_thickness_mm {mf.foam.max_thickness_mm:g} mm "
                f"of {mf.foam.rule_id}", wf.rule_id)
    vf = mf.vent_rule("foam")
    if vf is not None and vf.vent_size_mm >= mf.foam.bead_diameter_mm:
        err(f"vents[{mf.vents.index(vf)}].vent_size_mm", f"steam vent slot {vf.vent_size_mm:g} mm is not smaller than the "
            f"{mf.foam.bead_diameter_mm:g} mm bead ({mf.foam.rule_id}): beads would escape through the vents", vf.rule_id)
    for k, v in Counter(p.id for p in mf.presses).items():
        if v > 1:
            err("presses", f"press id '{k}' is defined {v} times")
    for k, v in Counter((m.material, m.process_family) for m in mf.materials).items():
        if v > 1:
            err("materials", f"material '{k[0]}' for '{k[1]}' is defined {v} times")
    mat_ids = {x.id for x in materials.materials} if materials else None
    for i, m in enumerate(mf.materials):
        if mat_ids is not None and m.material not in mat_ids:
            err(f"materials[{i}].material", f"material '{m.material}' is not defined in materials.yaml", m.rule_id)
    prev = 0
    for i, s in enumerate(mf.spi_classes):
        if s.max_cycles_count <= prev:
            err(f"spi_classes[{i}].max_cycles_count", "spi_classes must be listed with strictly increasing max_cycles_count", s.rule_id)
        prev = s.max_cycles_count
    if dfm is not None:
        ids = {p.id for p in dfm.processes}
        for name in ("injection", "foam", "composite"):
            r = getattr(mf, name)
            if r.dfm_process not in ids:
                err(f"{name}.dfm_process", f"DFM process '{r.dfm_process}' is not defined in dfm_processes.yaml", r.rule_id)
        wi = mf.wall_rule("injection")
        dp = next((p for p in dfm.processes if p.id == mf.injection.dfm_process), None)
        if wi is not None and dp is not None and (wi.min_wall_mm < dp.min_wall_mm - 1e-9 or wi.max_wall_mm > dp.max_wall_mm + 1e-9):
            err(f"wall[{mf.wall.index(wi)}]", f"injection wall map {wi.min_wall_mm:g}..{wi.max_wall_mm:g} mm is wider than the DFM process "
                f"{dp.id} wall range {dp.min_wall_mm:g}..{dp.max_wall_mm:g} mm ({dp.rule_id}); the two rules disagree", wi.rule_id, "WARNING")
    else:
        err("injection.dfm_process", "dfm_processes.yaml is missing: cycle times and tool life for the tooling list cannot be "
            "taken from the DFM process rules", mf.injection.rule_id, "WARNING")
    return out
