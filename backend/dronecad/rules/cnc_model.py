"""cnc.yaml: CNC machining rules (docs/CNC.md).

Pydantic models (typed access + cross-field checks) and the cross-file checks the loader runs (materials, DFM processes and
workinst joining methods / adhesives exist, unique ids, one cutting-data rule per material class used, every finish exists, tap
drills below the nominal diameter). Optional file: without it the CNC endpoints answer CNC_RULES_MISSING.
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Rule, Strict, Vec3

MaterialClass = Literal["aluminium", "stainless", "titanium", "wood", "composite", "plastic"]
MATERIAL_CLASSES: tuple[str, ...] = ("aluminium", "stainless", "titanium", "wood", "composite", "plastic")
JointFamily = Literal["foam_moulded", "injection_moulded", "composite", "plate_cut", "printed", "machined", "purchased", "any"]
Money = Annotated[float, Field(ge=0, le=100_000_000)]
Seconds = Annotated[float, Field(ge=0, le=10_000_000)]
Rate = Annotated[float, Field(gt=0, le=10_000_000)]
Ratio = Annotated[float, Field(gt=0, le=1000)]
Text = Annotated[str, Field(min_length=1, max_length=300)]
MmList = list[PosMm]


def _ascending(v: list[float], name: str) -> None:
    if any(b <= a for a, b in zip(v, v[1:])):
        raise ValueError(f"{name} must be strictly ascending")


class CncClassification(Rule):
    axis_tolerance_deg: Annotated[float, Field(gt=0, le=15)]
    plate_min_profile_to_thickness_ratio: Annotated[float, Field(ge=1, le=1000)]
    plate_max_off_axis_area_pct: Pct
    turned_min_rotational_area_pct: Pct
    turned_max_cross_section_ratio: Annotated[float, Field(ge=1, le=2)]
    prismatic_max_free_form_area_pct: Pct
    sharp_corner_min_turn_deg: Annotated[float, Field(gt=0, le=90)]
    hole_min_arc_coverage_deg: Annotated[float, Field(ge=90, le=360)]
    hole_circle_fit_tolerance_ratio: Annotated[float, Field(gt=0, le=0.5)]
    max_analysis_triangles_count: Annotated[int, Field(ge=100, le=5_000_000)]


class CncSetups(Rule):
    recess_tolerance_mm: PosMm
    max_setups_3axis_count: Annotated[int, Field(ge=1, le=6)]
    facing_flip: bool


class CncAllowances(Rule):
    block_allowance_mm: NonNegMm
    plate_thickness_allowance_mm: NonNegMm
    bar_diameter_allowance_mm: NonNegMm
    bar_length_allowance_mm: NonNegMm
    saw_kerf_mm: NonNegMm


class CncMachine(Rule):
    id: Ident
    kind: Literal["mill_3axis", "router_2_5d", "laser", "lathe"]
    label: Text
    envelope_mm: Vec3
    machine_rate_eur_per_h: Money
    setup_s: Seconds
    load_unload_s: Seconds
    tool_change_s: Seconds
    rapid_overhead_pct: Pct
    achievable_tolerance_mm: PosMm
    position_tolerance_mm: PosMm
    flatness_tolerance_mm: PosMm
    bore_tolerance_mm: PosMm
    max_turning_diameter_mm: Optional[PosMm] = None
    max_turning_length_mm: Optional[PosMm] = None
    dfm_process: Ident

    @model_validator(mode="after")
    def _check(self):
        if any(v <= 0 for v in self.envelope_mm):
            raise ValueError("envelope_mm values must be positive")
        if self.kind == "lathe" and (self.max_turning_diameter_mm is None or self.max_turning_length_mm is None):
            raise ValueError("a lathe needs max_turning_diameter_mm and max_turning_length_mm")
        return self


class CncStock(Rule):
    id: Ident
    material: Optional[Ident] = None
    label: Text
    material_class: MaterialClass
    density_kg_m3: Annotated[float, Field(gt=0, le=25000)]
    machinability_class: Literal["A", "B", "C", "D"]
    price_eur_per_kg: Money
    plate_thicknesses_mm: MmList
    bar_diameters_mm: MmList
    sheet_size_mm: Annotated[list[PosMm], Field(min_length=2, max_length=2)]
    min_wall_mm: PosMm
    min_feature_mm: PosMm
    finishes: list[Ident]

    @model_validator(mode="after")
    def _check(self):
        _ascending(self.plate_thicknesses_mm, "plate_thicknesses_mm")
        _ascending(self.bar_diameters_mm, "bar_diameters_mm")
        if not self.plate_thicknesses_mm and not self.bar_diameters_mm:
            raise ValueError("a stock material needs plate_thicknesses_mm or bar_diameters_mm")
        return self


class CncTooling(Rule):
    end_mill_diameters_mm: Annotated[MmList, Field(min_length=1)]
    preferred_corner_tool_diameter_mm: PosMm
    max_pocket_depth_to_diameter_ratio: Ratio
    drill_diameters_mm: Annotated[MmList, Field(min_length=1)]
    drill_match_tolerance_mm: PosMm
    max_hole_depth_to_diameter_ratio: Ratio
    max_drilled_hole_diameter_mm: PosMm
    roughing_tool_diameter_mm: PosMm
    chamfer_tool: bool

    @model_validator(mode="after")
    def _check(self):
        _ascending(self.end_mill_diameters_mm, "end_mill_diameters_mm")
        _ascending(self.drill_diameters_mm, "drill_diameters_mm")
        if self.preferred_corner_tool_diameter_mm < self.end_mill_diameters_mm[0]:
            raise ValueError("preferred_corner_tool_diameter_mm must be >= the smallest end mill")
        return self

    @property
    def min_corner_radius_mm(self) -> float:
        return self.end_mill_diameters_mm[0] / 2.0


class CncThread(Rule):
    thread: Annotated[str, Field(pattern=r"^M[0-9]+(\.[0-9]+)?$")]
    nominal_diameter_mm: PosMm
    pitch_mm: PosMm
    tap_drill_mm: PosMm
    clearance_hole_mm: PosMm
    min_engagement_ratio: Ratio
    gauge: Text

    @model_validator(mode="after")
    def _check(self):
        if self.tap_drill_mm >= self.nominal_diameter_mm:
            raise ValueError("tap_drill_mm must be smaller than nominal_diameter_mm")
        if self.clearance_hole_mm <= self.nominal_diameter_mm:
            raise ValueError("clearance_hole_mm must be larger than nominal_diameter_mm")
        return self


class CncCutting(Rule):
    material_class: MaterialClass
    cutting_speed_m_per_min: Rate
    max_depth_of_cut_mm: PosMm
    roughing_removal_rate_mm3_per_s: Rate
    finishing_area_rate_mm2_per_s: Rate
    drilling_feed_mm_per_min: Rate
    contour_feed_mm_per_min: Rate
    contour_depth_per_pass_mm: PosMm
    turning_removal_rate_mm3_per_s: Rate


class CncPlateCutting(Rule):
    router_tool_diameter_mm: PosMm
    laser_kerf_mm: PosMm
    part_spacing_mm: NonNegMm
    sheet_margin_mm: NonNegMm
    min_hole_edge_distance_ratio: Ratio
    min_web_ratio: Ratio
    tabs: bool
    tab_width_mm: PosMm
    tab_thickness_mm: PosMm
    tab_spacing_mm: PosMm
    min_tabs_count: Annotated[int, Field(ge=0, le=50)]
    engrave_text_height_mm: PosMm
    mirror_pairs_together: bool
    pierce_s: Seconds
    sheet_load_s: Seconds

    @model_validator(mode="after")
    def _check(self):
        if self.part_spacing_mm < self.router_tool_diameter_mm:
            raise ValueError("part_spacing_mm must be >= router_tool_diameter_mm (the cutter has to pass between parts)")
        return self


class CncFinish(Rule):
    id: Ident
    label: Text
    material_classes: Annotated[list[MaterialClass], Field(min_length=1)]
    cost_per_part_eur: Money
    area_cost_eur_per_m2: Money
    build_up_mm: NonNegMm
    lead_time_h: Annotated[float, Field(ge=0, le=10000)]


class CncCost(Rule):
    batches_per_month_count: Annotated[int, Field(ge=1, le=1000)]
    labour_per_part_s: Seconds
    scrap_pct: Pct
    unit_cost_low_factor: Annotated[float, Field(gt=0, le=10)]
    unit_cost_high_factor: Annotated[float, Field(gt=0, le=10)]
    machine_hours_per_month_h: Annotated[float, Field(gt=0, le=744)]
    labour_rate_eur_per_h: Money
    max_loading_pct: Annotated[float, Field(gt=0, le=100)]
    default_finish: Ident

    @model_validator(mode="after")
    def _check(self):
        if self.unit_cost_low_factor > self.unit_cost_high_factor:
            raise ValueError("unit_cost_low_factor must be <= unit_cost_high_factor")
        return self


class CncMetalJoint(Rule):
    family_other: JointFamily
    method: Literal["press_fit", "bond", "screw", "alignment_pin"]
    joint: Text
    adhesive: Optional[Ident] = None
    instruction: Annotated[str, Field(min_length=1, max_length=500)]

    @model_validator(mode="after")
    def _check(self):
        if self.method == "bond" and not self.adhesive:
            raise ValueError("a bonded metal joint must name its adhesive")
        if self.method != "bond" and self.adhesive:
            raise ValueError("only a bonded metal joint names an adhesive")
        return self


class CncAdhesive(Rule):
    id: Ident
    name: Text
    surface_prep: Text
    mix: Text
    mix_s: Seconds
    apply_s: Seconds
    open_time_s: Seconds
    fixture_clamp_s: Seconds
    full_cure_h: Annotated[float, Field(ge=0, le=10000)]
    conditions: Text
    ppe: list[Text]


class CncTorque(Rule):
    thread_diameter_mm: PosMm
    receiving: Literal["tapped_metal"]
    torque_n_m: Annotated[float, Field(gt=0, le=1000)]
    tolerance_pct: Annotated[float, Field(ge=0, le=50)]
    threadlocker: Text
    tool: Text


class CncStep(Strict):
    title: Text
    instruction: Annotated[str, Field(min_length=1, max_length=500)]
    verification: Text
    time_s: Seconds


class CncPartSteps(Rule):
    steps: Annotated[list[CncStep], Field(min_length=1)]


class CncInspection(Rule):
    kind: Literal["machined_hole_diameter", "machined_hole_position", "machined_bore_diameter", "machined_thread", "machined_flatness",
                  "turned_diameter"]
    classification: Literal["critical", "major", "minor"]
    tolerance_from: Literal["achievable", "position", "flatness", "bore", "thread_gauge"]
    gauge: Text


class CncFile(Strict):
    meta: Meta
    classification: CncClassification
    setups: CncSetups
    allowances: CncAllowances
    machines: Annotated[list[CncMachine], Field(min_length=1)]
    stock_materials: Annotated[list[CncStock], Field(min_length=1)]
    tooling: CncTooling
    threads: Annotated[list[CncThread], Field(min_length=1)]
    cutting: Annotated[list[CncCutting], Field(min_length=1)]
    plate_cutting: CncPlateCutting
    finishes: Annotated[list[CncFinish], Field(min_length=1)]
    cost: CncCost
    metal_joints: Annotated[list[CncMetalJoint], Field(min_length=1)]
    joint_adhesives: list[CncAdhesive]
    joint_torque: list[CncTorque]
    machined_part_steps: CncPartSteps
    inspection: Annotated[list[CncInspection], Field(min_length=1)]

    # ---- typed lookups
    def machine(self, mid: str) -> Optional[CncMachine]:
        return next((m for m in self.machines if m.id == mid), None)

    def machine_of_kind(self, kind: str) -> Optional[CncMachine]:
        return next((m for m in self.machines if m.kind == kind), None)

    def stock(self, sid: str) -> Optional[CncStock]:
        return next((s for s in self.stock_materials if s.id == sid), None)

    def stock_for_material(self, material_id: Optional[str]) -> Optional[CncStock]:
        """Stock standing for a materials.yaml id (first listed wins), or a stock whose own id is that material id."""
        if not material_id:
            return None
        return next((s for s in self.stock_materials if s.material == material_id), None) or self.stock(material_id)

    def cutting_for(self, material_class: str) -> Optional[CncCutting]:
        return next((c for c in self.cutting if c.material_class == material_class), None)

    def finish(self, fid: str) -> Optional[CncFinish]:
        return next((f for f in self.finishes if f.id == fid), None)

    def thread_for_tap_drill(self, d: float, tol: float) -> Optional[CncThread]:
        best = None
        for t in self.threads:
            e = abs(t.tap_drill_mm - d)
            if e <= tol + 1e-9 and (best is None or e < best[0]):
                best = (e, t)
        return best[1] if best else None

    def adhesive(self, aid: Optional[str]) -> Optional[CncAdhesive]:
        return next((a for a in self.joint_adhesives if a.id == aid), None) if aid else None

    def torque_for(self, thread_diameter_mm: float) -> Optional[CncTorque]:
        return next((t for t in self.joint_torque if abs(t.thread_diameter_mm - thread_diameter_mm) < 1e-6), None)

    def joint_rule(self, other_family: Optional[str]) -> Optional[CncMetalJoint]:
        """Joint rule for a machined part joined to a part of `other_family`: the exact family first, then 'any'."""
        exact = next((j for j in self.metal_joints if j.family_other == other_family), None)
        return exact or next((j for j in self.metal_joints if j.family_other == "any"), None)

    def inspection_rule(self, kind: str) -> Optional[CncInspection]:
        return next((i for i in self.inspection if i.kind == kind), None)


def run_cnc_crossrefs(cf: CncFile | None, materials, dfm, workinst) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if cf is None:
        return out
    F = "cnc.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    for name, items, key in (("machines", cf.machines, "id"), ("stock_materials", cf.stock_materials, "id"), ("finishes", cf.finishes, "id"),
                             ("threads", cf.threads, "thread"), ("cutting", cf.cutting, "material_class"),
                             ("joint_adhesives", cf.joint_adhesives, "id"), ("inspection", cf.inspection, "kind"),
                             ("metal_joints", cf.metal_joints, "family_other")):
        for k, v in Counter(getattr(x, key) for x in items).items():
            if v > 1:
                err(name, f"{key} '{k}' is defined {v} times in {name}")
    for k, v in Counter(t.thread_diameter_mm for t in cf.joint_torque).items():
        if v > 1:
            err("joint_torque", f"thread_diameter_mm {k:g} has {v} torque rules; expected one")
    for kind in ("mill_3axis", "router_2_5d", "lathe"):
        if cf.machine_of_kind(kind) is None:
            err("machines", f"no machine of kind '{kind}': the {kind.replace('_', ' ')} estimates cannot be made")
    if not any(j.family_other == "any" for j in cf.metal_joints):
        err("metal_joints", "no catch-all metal joint rule (family_other: any): some joints to machined parts would have no method")
    classes = {s.material_class for s in cf.stock_materials}
    for c in sorted(classes):
        if cf.cutting_for(c) is None:
            err("cutting", f"no cutting-data rule for material_class '{c}' used by stock_materials")
    fin = {f.id for f in cf.finishes}
    for i, s in enumerate(cf.stock_materials):
        for j, f in enumerate(s.finishes):
            if f not in fin:
                err(f"stock_materials[{i}].finishes[{j}]", f"finish '{f}' is not defined in finishes", s.rule_id)
            elif s.material_class not in cf.finish(f).material_classes:
                err(f"stock_materials[{i}].finishes[{j}]", f"finish '{f}' does not apply to material_class '{s.material_class}'", s.rule_id)
    if cf.cost.default_finish not in fin:
        err("cost.default_finish", f"default_finish '{cf.cost.default_finish}' is not defined in finishes", cf.cost.rule_id)
    mat_ids = {m.id for m in materials.materials} if materials else None
    for i, s in enumerate(cf.stock_materials):
        if s.material and mat_ids is not None and s.material not in mat_ids:
            err(f"stock_materials[{i}].material", f"material '{s.material}' is not defined in materials.yaml", s.rule_id)
    if dfm is not None:
        ids = {p.id for p in dfm.processes}
        for i, m in enumerate(cf.machines):
            if m.dfm_process not in ids:
                err(f"machines[{i}].dfm_process", f"DFM process '{m.dfm_process}' is not defined in dfm_processes.yaml", m.rule_id)
    else:
        err("machines", "dfm_processes.yaml is missing: machined parts cannot compete in the production plan, and the CNC capacity uses "
            "the fallback hours of CNC-COST-001", cf.cost.rule_id, "WARNING")
    own = {a.id for a in cf.joint_adhesives}
    wi_ad = {a.id for a in workinst.adhesives} if workinst is not None else set()
    wi_m = {m.method for m in workinst.joining_methods} if workinst is not None else None
    for i, j in enumerate(cf.metal_joints):
        if j.adhesive and j.adhesive not in own | wi_ad:
            err(f"metal_joints[{i}].adhesive", f"adhesive '{j.adhesive}' is defined neither in joint_adhesives nor in workinst.yaml", j.rule_id)
        if wi_m is not None and j.method not in wi_m:
            err(f"metal_joints[{i}].method", f"joining method '{j.method}' has no rule in workinst.yaml joining_methods", j.rule_id)
    for k in sorted(own & wi_ad):
        err("joint_adhesives", f"adhesive id '{k}' is also defined in workinst.yaml; use one id per adhesive", None)
    if workinst is None:
        err("metal_joints", "workinst.yaml is missing: the metal joint methods and machined-part steps are not used in work instructions",
            cf.metal_joints[0].rule_id, "WARNING")
    return out
