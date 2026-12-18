"""Pydantic models for every rule file. These give typed access and enforce cross-field rules
that JSON Schema cannot express. Field names carry units (mm, g, kg_m3, mpa, deg, pct...).

The JSON Schemas in /config/schemas are the contract shown to engineers; a test guards against
drift between those schemas and these models.
"""
from __future__ import annotations

from typing import Annotated, ClassVar, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .cr_common import NonNegNumOrPh as _NonNegNumOrPh, PosNumOrPh as _PosNumOrPh

RuleId = Annotated[str, Field(pattern=r"^[A-Z]{2,6}(-[A-Z0-9]+)+$")]
Ident = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)]
Process = Literal["composite", "foam", "print", "metal", "sheet", "vacuum_cast"]
BuildMethod = Literal["composite", "foam_plastic", "print", "metal", "hybrid"]
Section = Literal["wing", "fuselage", "horizontal_tail", "vertical_tail", "control_surface"]
Face = Literal["+x", "-x", "+y", "-y", "+z", "-z"]
PosMm = Annotated[float, Field(gt=0, le=100000)]
NonNegMm = Annotated[float, Field(ge=0, le=100000)]
Pct = Annotated[float, Field(ge=0, le=100)]
Vec3 = Annotated[list[float], Field(min_length=3, max_length=3)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Rule(Strict):
    rule_id: RuleId
    version: Annotated[int, Field(ge=1)]
    description: Annotated[str, Field(min_length=10, max_length=500)]


class ValueConfirmation(Strict):
    """A rule value a person confirmed with its source; written by the rule-values screen.
    The key is 'rule', not 'rule_id', so a confirmation is never mistaken for a rule node."""
    rule: RuleId
    field: Annotated[str, Field(min_length=1, max_length=200)]
    value: Annotated[str, Field(min_length=1, max_length=64)]
    unit: Annotated[str, Field(min_length=1, max_length=40)]
    source: Annotated[str, Field(min_length=5, max_length=1000)]
    entered_by: Annotated[str, Field(min_length=1, max_length=100)]
    entered_at: Annotated[str, Field(min_length=10, max_length=40)]
    change_id: Annotated[str, Field(min_length=1, max_length=40)]


class Meta(Strict):
    schema_version: Literal[1]
    file: Ident
    file_version: Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
    status: Literal["PLACEHOLDER", "RELEASED"]
    description: Annotated[str, Field(min_length=10, max_length=500)]
    owner: Optional[str] = None
    value_confirmations: Optional[list[ValueConfirmation]] = None


# ---------------------------------------------------------------- materials
class Material(Rule):
    id: Ident
    family: Literal["composite", "foam", "polymer", "metal", "wood"]
    density_kg_m3: Annotated[float, Field(ge=5, le=20000)]
    thickness_min_mm: PosMm
    thickness_max_mm: PosMm
    allowable_tensile_mpa: Annotated[float, Field(gt=0, le=5000)]
    allowable_compressive_mpa: Annotated[float, Field(gt=0, le=5000)]
    allowable_shear_mpa: Annotated[float, Field(gt=0, le=5000)]
    mass_allowance_pct: Annotated[float, Field(ge=0, le=50)] = 0.0
    requires_hardened_nozzle: bool = False
    processes: Annotated[list[Process], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        if self.thickness_min_mm > self.thickness_max_mm:
            raise ValueError("thickness_min_mm must be <= thickness_max_mm")
        if len(set(self.processes)) != len(self.processes):
            raise ValueError("processes must be unique")
        return self


class MaterialsFile(Strict):
    meta: Meta
    materials: Annotated[list[Material], Field(min_length=1)]


# ---------------------------------------------------------------- processes
class ProcessRule(Rule):
    process: Process
    min_wall_thickness_mm: PosMm
    min_rib_thickness_mm: PosMm
    min_internal_radius_mm: NonNegMm
    tolerance_mm: PosMm
    ply_angles_deg: Optional[list[Annotated[float, Field(ge=-90, le=90)]]] = None
    ply_thickness_mm: Optional[PosMm] = None
    min_core_thickness_mm: Optional[PosMm] = None
    mould_draft_deg: Optional[Annotated[float, Field(ge=0, le=15)]] = None
    kerf_mm: Optional[NonNegMm] = None
    min_feature_size_mm: Optional[PosMm] = None
    build_volume_mm: Optional[Vec3] = None
    max_overhang_deg: Optional[Annotated[float, Field(ge=0, le=90)]] = None
    layer_height_mm: Optional[PosMm] = None
    line_width_mm: Optional[PosMm] = None
    wall_line_count: Optional[Annotated[int, Field(ge=1, le=20)]] = None
    default_infill_pct: Optional[Pct] = None
    hole_clearance_mm: Optional[NonNegMm] = None
    plate_margin_mm: Optional[NonNegMm] = None
    part_gap_mm: Optional[NonNegMm] = None

    _REQUIRED = {
        "composite": ("ply_angles_deg", "ply_thickness_mm", "min_core_thickness_mm", "mould_draft_deg"),
        "foam": ("kerf_mm",),
        "sheet": ("kerf_mm", "min_feature_size_mm"),
        "print": ("build_volume_mm", "max_overhang_deg", "layer_height_mm", "line_width_mm", "wall_line_count",
                  "default_infill_pct", "hole_clearance_mm", "plate_margin_mm", "part_gap_mm"),
        "metal": (),
        "vacuum_cast": (),
    }

    @model_validator(mode="after")
    def _check(self):
        for f in self._REQUIRED[self.process]:
            if getattr(self, f) is None:
                raise ValueError(f"'{f}' is required when process is '{self.process}'")
        return self


class ProcessesFile(Strict):
    meta: Meta
    processes: Annotated[list[ProcessRule], Field(min_length=1)]


# ---------------------------------------------------------------- printers
class Printer(Rule):
    id: Ident
    vendor: Annotated[str, Field(min_length=1)]
    model: Annotated[str, Field(min_length=1)]
    build_volume_mm: Vec3
    nozzle_diameter_mm: PosMm
    nozzle_material: Literal["brass", "hardened_steel"]
    min_layer_height_mm: PosMm
    max_layer_height_mm: PosMm
    enclosed: bool
    ams_slot_count: Annotated[int, Field(ge=0, le=16)]
    supported_materials: Annotated[list[Ident], Field(min_length=1)]
    export_formats: Annotated[list[Literal["3mf", "stl"]], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        if any(v <= 0 for v in self.build_volume_mm):
            raise ValueError("build_volume_mm values must be positive")
        if self.min_layer_height_mm > self.max_layer_height_mm:
            raise ValueError("min_layer_height_mm must be <= max_layer_height_mm")
        if len(set(self.supported_materials)) != len(self.supported_materials):
            raise ValueError("supported_materials must be unique")
        return self


class PrintersFile(Strict):
    meta: Meta
    default_printer: Ident
    printers: Annotated[list[Printer], Field(min_length=1)]


# ---------------------------------------------------------------- structure
class RibRule(Rule):
    applies_to_methods: Annotated[list[BuildMethod], Field(min_length=1)]
    process: Process
    material: Ident
    rib_spacing_mm: PosMm
    rib_thickness_mm: PosMm


class SparRule(Rule):
    applies_to_methods: Annotated[list[BuildMethod], Field(min_length=1)]
    process: Process
    material: Ident
    spar_type: Literal["tube", "cap_and_web", "box"]
    location_pct_chord: Annotated[float, Field(ge=5, le=90)]
    outer_diameter_mm: Optional[PosMm] = None
    wall_thickness_mm: Optional[PosMm] = None
    cap_width_mm: Optional[PosMm] = None
    cap_thickness_mm: Optional[PosMm] = None
    web_thickness_mm: Optional[PosMm] = None

    @model_validator(mode="after")
    def _check(self):
        need = {"tube": ("outer_diameter_mm", "wall_thickness_mm"),
                "cap_and_web": ("cap_width_mm", "cap_thickness_mm", "web_thickness_mm"),
                "box": ("cap_width_mm", "cap_thickness_mm", "web_thickness_mm")}[self.spar_type]
        for f in need:
            if getattr(self, f) is None:
                raise ValueError(f"'{f}' is required when spar_type is '{self.spar_type}'")
        if self.spar_type == "tube" and self.wall_thickness_mm * 2 >= self.outer_diameter_mm:
            raise ValueError("tube wall_thickness_mm must be less than half of outer_diameter_mm")
        return self


class SkinRule(Rule):
    applies_to_methods: Annotated[list[BuildMethod], Field(min_length=1)]
    process: Process
    material: Ident
    skin_thickness_mm: PosMm


class LighteningHoleRule(Rule):
    process: Process
    min_hole_diameter_mm: PosMm
    max_hole_height_ratio: Annotated[float, Field(gt=0, le=0.95)]
    min_edge_distance_mm: PosMm
    min_web_between_holes_mm: PosMm


class FoamCoreRule(Rule):
    material: Ident
    max_segment_length_mm: PosMm
    min_core_thickness_mm: PosMm
    wire_margin_mm: NonNegMm


class SafetyFactor(Rule):
    load_case: Literal["limit", "ultimate"]
    safety_factor: Annotated[float, Field(ge=1.0, le=10)]


class DeflectionRule(Rule):
    section: Section
    max_tip_deflection_pct_semispan: Pct


class StructureFile(Strict):
    meta: Meta
    rib_rules: list[RibRule]
    spar_rules: list[SparRule]
    skin_rules: list[SkinRule]
    lightening_hole_rules: list[LighteningHoleRule]
    foam_core_rules: list[FoamCoreRule]
    safety_factors: list[SafetyFactor]
    deflection_rules: list[DeflectionRule]


# ---------------------------------------------------------------- joints
class Fastener(Rule):
    id: Ident
    standard: Annotated[str, Field(min_length=1)]
    material: Ident
    thread_diameter_mm: PosMm
    length_mm: PosMm
    head_diameter_mm: PosMm
    head_height_mm: NonNegMm
    mass_g: Annotated[float, Field(gt=0, le=1000000)]
    tool: Annotated[str, Field(min_length=1)]
    pilot_hole_diameter_mm: Optional[PosMm] = None     # pilot / tap-drill hole the screw cuts its thread into (hatch frames, doublers)

    @model_validator(mode="after")
    def _check_pilot(self):
        if self.pilot_hole_diameter_mm is not None and self.pilot_hole_diameter_mm >= self.thread_diameter_mm:
            raise ValueError(f"pilot_hole_diameter_mm ({self.pilot_hole_diameter_mm:g}) must be smaller than thread_diameter_mm ({self.thread_diameter_mm:g}): "
                             "the screw must cut a thread into the hole wall")
        return self


class EdgeDistanceRule(Rule):
    material: Ident
    min_edge_distance_diameters: Annotated[float, Field(ge=1, le=10)]
    min_spacing_diameters: Annotated[float, Field(ge=1, le=20)]


class SparTubeSleeve(Strict):
    tube_outer_diameter_mm: PosMm
    sleeve_wall_thickness_mm: PosMm
    sleeve_length_mm: PosMm
    sleeve_clearance_mm: NonNegMm
    sleeve_material: Ident


class BoltPattern(Strict):
    fastener: Ident
    fastener_count: Annotated[int, Field(ge=1, le=64)]
    pitch_mm: PosMm
    doubler_thickness_mm: NonNegMm


class AlignmentPins(Strict):
    pin_diameter_mm: PosMm
    pin_count: Annotated[int, Field(ge=1, le=16)]
    fit_clearance_mm: NonNegMm
    pin_material: Ident


class TongueAndGroove(Strict):
    tongue_depth_mm: PosMm
    tongue_width_mm: PosMm
    fit_clearance_mm: NonNegMm


class QuickRelease(Strict):
    pin_fastener: Ident
    pin_count: Annotated[int, Field(ge=1, le=4)]
    boss_wall_mm: PosMm
    hole_clearance_mm: NonNegMm
    tool_free: bool


class ControlHorn(Strict):
    """Printed control horn (generate/horn.py): a base plate seated on the control surface's lower skin, an arm in the plane
    perpendicular to the hinge line that tapers from a filleted root to a full-round tip of diameter horn_width_mm centred on the
    clevis hole. hole_from_surface_mm = outermost (primary) hole below the skin; extra throw-adjustment holes step towards the
    skin by hole_pitch_mm along the arm. horn_height_mm is the depth allowed below the skin (design envelope)."""
    horn_height_mm: PosMm
    horn_width_mm: PosMm                     # arm width at the hole = diameter of the full-round tip
    horn_thickness_mm: PosMm                 # arm thickness (along the hinge line)
    hole_diameter_mm: PosMm
    hole_from_surface_mm: PosMm              # primary (outermost) clevis hole centre below the lower skin
    pushrod_diameter_mm: PosMm
    pushrod_material: Ident
    base_length_mm: PosMm                    # base plate, chordwise (perpendicular to the hinge line)
    base_width_mm: PosMm                     # base plate, along the hinge line
    base_thickness_mm: PosMm                 # base plate thickness under the skin
    base_corner_radius_mm: NonNegMm          # plan-view corner radius of the base plate
    root_fillet_radius_mm: NonNegMm          # fillet between the arm sides and the base plate
    hole_count: Annotated[int, Field(ge=1, le=3)]   # clevis holes for throw adjustment (1 = primary only)
    hole_pitch_mm: PosMm                     # centre spacing of the clevis holes along the arm
    hole_aft_of_hinge_line_mm: Annotated[float, Field(ge=-50, le=50)]   # primary hole, chordwise from the hinge line (0 = over it, < 0 in front)

    @model_validator(mode="after")
    def _check(self):
        tip_r = self.horn_width_mm / 2
        if self.hole_diameter_mm >= self.horn_width_mm:
            raise ValueError(f"hole_diameter_mm ({self.hole_diameter_mm:g}) must be smaller than horn_width_mm ({self.horn_width_mm:g}), the diameter of the round tip around the hole")
        if self.hole_from_surface_mm + tip_r > self.horn_height_mm + 1e-6:
            raise ValueError(f"hole_from_surface_mm + horn_width_mm/2 ({self.hole_from_surface_mm + tip_r:g}) exceeds horn_height_mm ({self.horn_height_mm:g}): the round tip would hang below the allowed horn depth")
        if self.base_corner_radius_mm * 2 >= min(self.base_length_mm, self.base_width_mm):
            raise ValueError(f"base_corner_radius_mm ({self.base_corner_radius_mm:g}) must be less than half the smaller base plate side ({min(self.base_length_mm, self.base_width_mm):g})")
        if self.base_width_mm < self.horn_thickness_mm + 2 * self.root_fillet_radius_mm:
            raise ValueError(f"base_width_mm ({self.base_width_mm:g}) must be at least horn_thickness_mm + 2 x root_fillet_radius_mm ({self.horn_thickness_mm + 2 * self.root_fillet_radius_mm:g})")
        if self.base_length_mm < self.horn_width_mm + 2 * max(self.base_corner_radius_mm, self.root_fillet_radius_mm):
            raise ValueError(f"base_length_mm ({self.base_length_mm:g}) must be at least horn_width_mm + 2 x max(base_corner_radius_mm, root_fillet_radius_mm) "
                             f"({self.horn_width_mm + 2 * max(self.base_corner_radius_mm, self.root_fillet_radius_mm):g}) so the arm root is wider than its tip")
        if self.hole_count > 1 and self.hole_pitch_mm <= self.hole_diameter_mm:
            raise ValueError(f"hole_pitch_mm ({self.hole_pitch_mm:g}) must exceed hole_diameter_mm ({self.hole_diameter_mm:g}) so the clevis holes do not merge")
        inner = self.hole_from_surface_mm - (self.hole_count - 1) * self.hole_pitch_mm - self.hole_diameter_mm / 2
        if inner < self.base_thickness_mm + self.root_fillet_radius_mm:
            raise ValueError(f"the clevis hole nearest the skin would start {inner:g} mm below it, inside the base plate and root fillet "
                             f"({self.base_thickness_mm + self.root_fillet_radius_mm:g} mm): reduce hole_count or hole_pitch_mm, or increase hole_from_surface_mm")
        return self


class PinHinge(Strict):
    hinge_count: Annotated[int, Field(ge=2, le=12)]
    pin_diameter_mm: PosMm
    pin_material: Ident
    lug_width_mm: PosMm
    fit_clearance_mm: NonNegMm
    end_margin_mm: NonNegMm
    # pin retention for wing control surfaces: the bore is blind at the tip end and a printed snap cap closes the root end
    cap_head_thickness_mm: Optional[PosMm] = None       # cap head (flange) outside the root end wall
    cap_head_overhang_mm: Optional[PosMm] = None        # radial overhang of the head beyond the bore
    cap_barb_undercut_mm: Optional[PosMm] = None        # radial barb overlap that snaps past the inner face of the root end wall
    cap_barb_length_mm: Optional[PosMm] = None          # barb length beyond the wall; must stay inside the hinge gap

    CAP_FIELDS: ClassVar[tuple] = ("cap_head_thickness_mm", "cap_head_overhang_mm", "cap_barb_undercut_mm", "cap_barb_length_mm")

    def missing_cap_fields(self) -> list[str]:
        return [k for k in self.CAP_FIELDS if getattr(self, k) is None]


class HatchRetention(Strict):
    """Access-hatch retention in laminate skins: bonded doubler ring inside the skin, flush cover with a flange on it, screws tapped into the doubler."""
    fastener: Ident
    fastener_count: Annotated[int, Field(ge=4, le=4)]          # one screw per corner of the opening
    doubler_material: Ident
    doubler_thickness_mm: PosMm
    doubler_bond_width_mm: PosMm
    # optional bonded flat (captive) nut on the inner face of the doubler: the screw passes through the doubler and threads into the nut.
    # All three together or none (then the screw is tapped into the doubler as before). Generic standard data, PLACEHOLDER (owner-authorised).
    nut_standard: Optional[Annotated[str, Field(min_length=1)]] = None
    nut_across_flats_mm: Optional[PosMm] = None
    nut_thickness_mm: Optional[PosMm] = None

    @model_validator(mode="after")
    def _nut_all_or_none(self):
        given = [v is not None for v in (self.nut_standard, self.nut_across_flats_mm, self.nut_thickness_mm)]
        if any(given) and not all(given):
            raise ValueError("nut_standard, nut_across_flats_mm and nut_thickness_mm must be given together (or all left out for a screw tapped into the doubler)")
        return self


class AccessHatch(Strict):
    """Access opening in the fuselage top skin over the tool-free wing root pin (JNT-QR-002): opening = pin head + 2 x hand clearance,
    printed flush cover in a recess, screwed into a printed frame at the edge distance."""
    fastener: Ident
    fastener_count: Literal[2, 4]                               # 2 = one per long side, 4 = two per long side
    hand_clearance_mm: PosMm
    fit_clearance_mm: NonNegMm


class SnapMaterialLimit(Strict):
    material: Ident
    allowable_strain_pct: Annotated[float, Field(gt=0, le=50)]
    flexural_modulus_mpa: Annotated[float, Field(gt=0, le=1000000)]


class SnapFit(Strict):
    """Snap-fit hatch cover (printed wings): in-plane cantilever beams in a flat printed cover plate, barbs into a groove in the solid frame wall.
    Strain check: eps = 1.5 * t * y / L^2 (rectangular cantilever, end deflection y) <= the printed material's allowable strain."""
    beam_count: Literal[2, 4]
    beam_length_mm: PosMm
    beam_thickness_mm: PosMm
    barb_length_mm: PosMm
    undercut_depth_mm: PosMm
    lead_in_angle_deg: Annotated[float, Field(gt=0, le=80)]
    retention_angle_deg: Annotated[float, Field(gt=0, le=90)]
    fit_clearance_mm: NonNegMm
    cover_plate_thickness_mm: PosMm
    friction_coefficient_ratio: Annotated[float, Field(ge=0, le=2)]
    positive_clamp_component_types: list[Literal["servo", "strobe_light", "antenna", "battery", "flight_controller", "payload", "other"]]
    material_limits: Annotated[list[SnapMaterialLimit], Field(min_length=1)]


_JOINT_PARAMS = {
    "snap_fit": SnapFit,
    "access_hatch": AccessHatch,
    "hatch_retention": HatchRetention,
    "pin_hinge": PinHinge,
    "control_horn": ControlHorn,
    "quick_release": QuickRelease,
    "spar_tube_sleeve": SparTubeSleeve,
    "bolt_pattern": BoltPattern,
    "alignment_pins": AlignmentPins,
    "tongue_and_groove": TongueAndGroove,
}


class JointType(Rule):
    id: Ident
    joint_type: Literal["spar_tube_sleeve", "bolt_pattern", "alignment_pins", "tongue_and_groove", "pin_hinge", "quick_release", "control_horn", "hatch_retention", "access_hatch", "snap_fit"]
    applies_to: Literal["wing_fuselage", "section_section", "tail_fuselage", "wing_control_surface", "component_hatch"]
    parameters: dict

    @model_validator(mode="after")
    def _check(self):
        # Validate the parameter block against the model for this joint_type; re-raise with a clear path.
        _JOINT_PARAMS[self.joint_type].model_validate(self.parameters)
        return self

    def typed_parameters(self) -> BaseModel:
        return _JOINT_PARAMS[self.joint_type].model_validate(self.parameters)


class DowelPinStock(Rule):
    """Standard (stocked) lengths of one dowel pin diameter + material. Generated dowel pins are rounded UP to the next listed length."""
    diameter_mm: PosMm
    material: Ident
    standard_lengths_mm: Annotated[list[PosMm], Field(min_length=1)]

    @model_validator(mode="after")
    def _check_lengths(self):
        if any(b <= a for a, b in zip(self.standard_lengths_mm, self.standard_lengths_mm[1:])):
            raise ValueError("standard_lengths_mm must be strictly ascending")
        return self

    def length_for(self, need_mm: float) -> Optional[float]:
        """Shortest stocked length >= need_mm (1 micrometre tolerance), or None when none is long enough."""
        return next((float(L) for L in self.standard_lengths_mm if L >= need_mm - 1e-3), None)


JointLocation = Literal["wing_fuselage", "tail_boom", "wing_segment", "fuselage_section"]


class JointClassEntry(Strict):
    """How joints at one location are classified: field (taken apart in the field), factory (closed once) or transport_split."""
    location: JointLocation
    joint_class: Literal["field", "factory", "transport_split"]
    reason: Annotated[str, Field(min_length=3, max_length=300)]
    max_transport_length_mm: Optional[PosMm] = None


class JointClassification(Rule):
    """JNT-FLD-001: field versus factory joints. Quick-release is generated only on field joints."""
    locations: Annotated[list[JointClassEntry], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        seen = [e.location for e in self.locations]
        if len(set(seen)) != len(seen):
            raise ValueError("joint_classification.locations: each location may be listed once")
        for e in self.locations:
            if e.joint_class == "transport_split":
                if e.location not in ("wing_segment", "fuselage_section"):
                    raise ValueError(f"joint_classification: transport_split applies to wing_segment / fuselage_section only, not {e.location}")
                if e.max_transport_length_mm is None:
                    raise ValueError(f"joint_classification: {e.location} is transport_split but has no max_transport_length_mm")
            elif e.max_transport_length_mm is not None:
                raise ValueError(f"joint_classification: max_transport_length_mm is only used with transport_split ({e.location})")
        return self

    def entry(self, location: str) -> Optional[JointClassEntry]:
        return next((e for e in self.locations if e.location == location), None)


class JointsFile(Strict):
    meta: Meta
    fastener_library: Annotated[list[Fastener], Field(min_length=1)]
    edge_distance_rules: Annotated[list[EdgeDistanceRule], Field(min_length=1)]
    joint_types: Annotated[list[JointType], Field(min_length=1)]
    dowel_pin_stock: Optional[list[DowelPinStock]] = None
    joint_classification: Optional[JointClassification] = None

    def dowel_stock(self, diameter_mm: float, material: str) -> Optional[DowelPinStock]:
        return next((d for d in self.dowel_pin_stock or [] if abs(d.diameter_mm - diameter_mm) < 1e-6 and d.material == material), None)


# ---------------------------------------------------------------- mass budget
class TotalBudget(Rule):
    max_empty_mass_g: Annotated[float, Field(gt=0, le=1000000)]
    tolerance_pct: Pct


class SectionBudget(Rule):
    section: Section
    max_mass_g: Annotated[float, Field(gt=0, le=1000000)]
    tolerance_pct: Pct


class CgEnvelope(Rule):
    datum: Literal["mac_leading_edge"]
    cg_min_pct_mac: Pct
    cg_max_pct_mac: Pct

    @model_validator(mode="after")
    def _check(self):
        if self.cg_min_pct_mac >= self.cg_max_pct_mac:
            raise ValueError("cg_min_pct_mac must be less than cg_max_pct_mac")
        return self


class MassBudgetFile(Strict):
    meta: Meta
    total_budget: TotalBudget
    section_budgets: Annotated[list[SectionBudget], Field(min_length=1)]
    cg_envelope: CgEnvelope


# ---------------------------------------------------------------- balance (CG envelope, all-up mass)
class CgLimits(Rule):
    """BAL-CG-001: allowed CG range in % MAC aft of the MAC leading edge, warn band, optional lateral limit."""
    datum: Literal["mac_leading_edge"]
    forward_limit_pct_mac: Pct
    aft_limit_pct_mac: Pct
    warn_margin_pct_mac: Pct
    max_lateral_offset_mm: Optional[NonNegMm] = None

    @model_validator(mode="after")
    def _check(self):
        if self.forward_limit_pct_mac >= self.aft_limit_pct_mac:
            raise ValueError("forward_limit_pct_mac must be less than aft_limit_pct_mac")
        if 2 * self.warn_margin_pct_mac >= self.aft_limit_pct_mac - self.forward_limit_pct_mac:
            raise ValueError("warn_margin_pct_mac must be less than half of (aft_limit_pct_mac - forward_limit_pct_mac), "
                             "otherwise every CG inside the envelope would be reported as WARN")
        return self


class MassLimits(Rule):
    """BAL-MASS-001: maximum all-up mass incl. point masses; WARN within warn_margin_pct below it."""
    max_total_mass_g: Annotated[float, Field(gt=0, le=1000000)]
    warn_margin_pct: Pct


class DesignCgTargetRule(Rule):
    """BAL-TGT-001: defaults for the optional per-project design CG target (tolerance band, WARN/FAIL multiple)."""
    default_tolerance_mm: PosMm
    default_tolerance_pct_mac: Annotated[float, Field(gt=0, le=100)]
    fail_beyond_tolerance_factor: Annotated[float, Field(gt=1, le=100)]


class BalanceFile(Strict):
    meta: Meta
    cg_limits: CgLimits
    mass_limits: MassLimits
    design_cg_target: Optional[DesignCgTargetRule] = None      # optional: older rule sets lack it (a design CG target then cannot be evaluated)


# ---------------------------------------------------------------- multi-body (assembly) import and role proposals
Count = Annotated[int, Field(ge=1, le=100000000)]
PosRatio = Annotated[float, Field(gt=0, le=1000)]


class IngDetection(Rule):
    """ING-DET-001: when a STEP/IGES file is imported body by body."""
    min_bodies_for_assembly_count: Count
    min_solids_for_assembly_count: Count


class IngViewerMesh(Rule):
    """ING-MESH-001: viewer tessellation per body (coarser for big/complex bodies)."""
    linear_deflection_ratio: Annotated[float, Field(gt=0, le=0.1)]
    min_linear_deflection_mm: PosMm
    max_linear_deflection_mm: PosMm
    angular_deflection_deg: Annotated[float, Field(gt=0, le=90)]
    large_body_face_count: Count
    large_body_coarsening_factor: Annotated[float, Field(ge=1, le=100)]
    max_total_triangle_count: Count

    @model_validator(mode="after")
    def _check(self):
        if self.min_linear_deflection_mm > self.max_linear_deflection_mm:
            raise ValueError("min_linear_deflection_mm must be <= max_linear_deflection_mm")
        return self


class IngOpenSurface(Rule):
    max_reported_free_edges_count: Count


class IngMinSize(Rule):
    min_extent_mm: PosMm


class IngDuplicate(Rule):
    max_volume_diff_pct: Pct
    max_centroid_distance_mm: NonNegMm


class IngMirror(Rule):
    max_volume_diff_pct: Pct
    position_tolerance_mm: PosMm
    extent_tolerance_mm: PosMm
    inertia_tolerance_pct: Pct


class IngInterference(Rule):
    max_pairs_count: Count
    max_pair_face_count: Count
    max_total_time_s: Annotated[float, Field(gt=0, le=3600)]


class IngHardware(Rule):
    max_length_mm: PosMm
    max_width_mm: PosMm

    @model_validator(mode="after")
    def _check(self):
        if self.max_width_mm > self.max_length_mm:
            raise ValueError("max_width_mm must be <= max_length_mm")
        return self


class IngSmallPlate(Rule):
    """ING-CLS-SPLATE: a small body (inside the ING-CLS-HW size) that is flat, long enough and has little round surface is a rib / plate,
    not hardware (assembly Make then proposes it as made in-house, TEC-MAKE-001). Rods, pins, tubes, nuts and washers stay hardware."""
    max_thickness_to_width_ratio: Annotated[float, Field(gt=0, le=1)]
    min_length_mm: PosMm
    max_cylindrical_area_pct: Pct


class IngControlSurfaceBody(Rule):
    """ING-CLS-CSB: in an assembly Make, a smaller lifting body touching a larger one (same technique) and fusing with it into one solid is
    its control surface, made with it in the same generator pass."""
    contact_tolerance_mm: Annotated[float, Field(ge=0, le=10)]
    max_span_ratio: Annotated[float, Field(gt=0, le=1)]
    max_chord_ratio: Annotated[float, Field(gt=0, le=1)]


class IngTube(Rule):
    min_length_to_width_ratio: PosRatio
    max_cross_section_aspect_ratio: Annotated[float, Field(ge=1, le=10)]
    min_cylindrical_area_pct: Pct


class IngSlab(Rule):
    max_thickness_to_width_ratio: Annotated[float, Field(gt=0, le=1)]
    min_solidity_ratio: Annotated[float, Field(gt=0, le=1)]


class IngCore(Rule):
    min_thickness_mm: PosMm


class IngSkin(Rule):
    max_wall_mm: PosMm
    min_depth_to_wall_ratio: PosRatio
    min_length_mm: PosMm


class IngComplex(Rule):
    min_face_count: Count


class IngBlock(Rule):
    min_fill_ratio: Annotated[float, Field(gt=0, le=1)]


class IngestClassificationFile(Strict):
    meta: Meta
    detection: IngDetection
    viewer_mesh: IngViewerMesh
    orientation_repair: Rule
    invalid_body: Rule
    open_surface: IngOpenSurface
    min_size: IngMinSize
    duplicate: IngDuplicate
    mirror: IngMirror
    axes: Rule
    interference: IngInterference
    hardware: IngHardware
    small_plate: Optional[IngSmallPlate] = None     # optional: older rule sets lack it (small flat bodies are then proposed as hardware)
    control_surface_body: Optional[IngControlSurfaceBody] = None   # optional: without it every lifting body is made on its own
    tube: IngTube
    slab: IngSlab
    core: IngCore
    skin: IngSkin
    complex: IngComplex
    block: IngBlock

    @model_validator(mode="after")
    def _check_small_plate(self):
        sp = self.small_plate
        if sp is not None and sp.min_length_mm > self.hardware.max_length_mm:
            raise ValueError(f"small_plate.min_length_mm ({sp.min_length_mm:g}) must be <= hardware.max_length_mm "
                             f"({self.hardware.max_length_mm:g}): the rule only looks at bodies inside the hardware size")
        return self


# ---------------------------------------------------------------- airworthiness checks
CheckType = Literal["load_path_continuity", "fastener_count", "edge_distance", "control_surface_clearance",
                    "access_hatch", "wire_routing", "min_thickness", "interference", "mass_budget",
                    "cg_envelope"]
# Parameters each check type MUST provide (name -> python type). Extend when a check gains options.
CHECK_REQUIRED_PARAMS: dict[str, dict[str, type]] = {
    "fastener_count": {"min_fasteners_per_joint_count": int, "min_thread_engagement_factor": (int, float)},
    "control_surface_clearance": {"min_clearance_mm": (int, float), "max_deflection_deg": (int, float)},
    "interference": {"max_interference_mm": (int, float)},
    "load_path_continuity": {"min_sleeve_engagement_factor": (int, float)},
}


class RegulatoryRef(Strict):
    framework: Annotated[str, Field(min_length=1)]
    clause: Annotated[str, Field(min_length=1)]


class Check(Rule):
    id: Ident
    check_type: CheckType
    enabled: bool
    severity_on_fail: Literal["WARN", "FAIL"]
    applies_to_sections: Annotated[list[Section], Field(min_length=1)]
    parameters: dict[str, Union[int, float, bool, str]]
    regulatory_refs: list[RegulatoryRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self):
        for name, typ in CHECK_REQUIRED_PARAMS.get(self.check_type, {}).items():
            if name not in self.parameters:
                raise ValueError(f"parameter '{name}' is required for check_type '{self.check_type}'")
            v = self.parameters[name]
            if isinstance(v, bool) or not isinstance(v, typ):
                raise ValueError(f"parameter '{name}' has wrong type for check_type '{self.check_type}'")
        return self


class ChecksFile(Strict):
    meta: Meta
    checks: Annotated[list[Check], Field(min_length=1)]


# ---------------------------------------------------------------- components
class Dimensions(Strict):
    length_mm: PosMm
    width_mm: PosMm
    height_mm: PosMm


class MountHole(Strict):
    u_mm: float
    v_mm: float
    diameter_mm: PosMm
    fastener: Ident


class MountingPattern(Strict):
    face: Face
    holes: list[MountHole]


class ConnectorExit(Strict):
    face: Face
    u_mm: float
    v_mm: float
    cable_diameter_mm: PosMm
    min_bend_radius_mm: NonNegMm


class KeepOutZone(Strict):
    name: Annotated[str, Field(min_length=1)]
    min_mm: Vec3
    max_mm: Vec3

    @model_validator(mode="after")
    def _check(self):
        if any(a >= b for a, b in zip(self.min_mm, self.max_mm)):
            raise ValueError("every min_mm coordinate must be less than the matching max_mm coordinate")
        return self


class KeepOut(Strict):
    margin_mm: NonNegMm
    zones: list[KeepOutZone] = Field(default_factory=list)


ComponentType = Literal["servo", "strobe_light", "antenna", "battery", "flight_controller", "payload", "other"]


class CgOffsetRange(Strict):
    min_mm: Vec3
    max_mm: Vec3

    @model_validator(mode="after")
    def _check(self):
        if any(a > b for a, b in zip(self.min_mm, self.max_mm)):
            raise ValueError("every min_mm coordinate must be <= the matching max_mm coordinate")
        return self


class BatteryInfo(Strict):
    """Optional battery metadata (change-request roadmap, docs/CHANGE_REQUESTS_PLAN.md 2.4). A number is a sourced figure or the
    explicit string PLACEHOLDER; `datasheet_ref` names the source. Not used by the existing generators."""
    cell_format: Literal["pouch", "cylindrical"]
    chemistry: Literal["lipo", "liion"]
    cells_series_count: Annotated[int, Field(ge=1, le=100)]
    cells_parallel_count: Annotated[int, Field(ge=1, le=100)]
    nominal_voltage_v: _PosNumOrPh
    capacity_mah: _PosNumOrPh
    max_continuous_a: _PosNumOrPh
    swell_group: Literal["pouch", "cylindrical"]
    datasheet_ref: Optional[str] = None

    @model_validator(mode="after")
    def _check(self):
        if self.swell_group != self.cell_format:
            raise ValueError("swell_group must equal cell_format (the swell allowance PBY-SWL-001 is chosen by cell format)")
        return self


class PayloadInfo(Strict):
    """Optional payload metadata. `mass_g` of the component stays the nominal mass; mass_min_g / mass_max_g bracket it."""
    payload_class: Literal["eo_ir_gimbal", "mapping_camera", "lidar", "parachute", "drop_mechanism", "comms_relay", "other"]
    interface_id: Optional[Ident] = None               # must exist in payload_interfaces.yaml
    mass_min_g: _PosNumOrPh
    mass_max_g: _PosNumOrPh
    cg_offset_range_mm: Optional[CgOffsetRange] = None
    protocol_tag: Optional[Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_]*$", max_length=64)]] = None     # metadata only, never implemented

    @model_validator(mode="after")
    def _check(self):
        if isinstance(self.mass_min_g, (int, float)) and isinstance(self.mass_max_g, (int, float)) and self.mass_min_g > self.mass_max_g:
            raise ValueError("mass_min_g must be <= mass_max_g")
        return self


class ComponentConnectorRef(Strict):
    """A connector this component carries; `id` must exist in connectors.yaml and its `use` must match `role`."""
    id: Ident
    role: Literal["power", "data"]
    mate_clearance_mm: _NonNegNumOrPh              # clearance needed around the mated connector (PLACEHOLDER until measured)


class Component(Rule):
    id: Ident
    component_type: ComponentType
    display_name: Annotated[str, Field(min_length=1)]
    datasheet_ref: Optional[str] = None
    dimensions: Dimensions
    mass_g: Annotated[float, Field(gt=0, le=1000000)]
    cg_offset_mm: Vec3 = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    mounting_pattern: MountingPattern
    connector_exit: ConnectorExit
    keep_out: KeepOut
    installable_in_sections: Annotated[list[Section], Field(min_length=1)]
    requires_access_hatch: bool
    # optional change-request extension (absent in older files; every existing component file stays valid)
    battery: Optional[BatteryInfo] = None
    payload: Optional[PayloadInfo] = None
    connectors: Optional[Annotated[list[ComponentConnectorRef], Field(min_length=1)]] = None

    @model_validator(mode="after")
    def _check_ext(self):
        if self.battery is not None and self.component_type != "battery":
            raise ValueError("the battery block is only allowed on a component with component_type battery")
        if self.payload is not None and self.component_type != "payload":
            raise ValueError("the payload block is only allowed on a component with component_type payload")
        if self.connectors is not None and len({c.id + "/" + c.role for c in self.connectors}) != len(self.connectors):
            raise ValueError("connectors must be unique per id and role")
        p = self.payload
        if p is not None and isinstance(p.mass_min_g, (int, float)) and isinstance(p.mass_max_g, (int, float)) \
                and not (p.mass_min_g <= self.mass_g <= p.mass_max_g):
            raise ValueError("payload.mass_min_g <= mass_g <= payload.mass_max_g must hold (mass_g is the nominal mass)")
        return self


class ComponentFile(Strict):
    meta: Meta
    component: Component


# ---------------------------------------------------------------- DFM / production planning (dfm_processes.yaml, optional)
DfmFamily = Literal["additive", "moulding", "foam_moulding", "composite", "cutting", "purchased", "forming", "machining"]
Money = Annotated[float, Field(ge=0, le=100_000_000)]
Seconds = Annotated[float, Field(ge=0, le=10_000_000)]


class DfmPlant(Rule):
    """DFM-PLANT-001: plant availability, labour rate, tooling amortisation, default aircraft-per-month scenarios."""
    shifts_per_day_count: Annotated[int, Field(ge=1, le=3)]
    hours_per_shift_h: Annotated[float, Field(gt=0, le=12)]
    working_days_per_month_count: Annotated[int, Field(ge=1, le=31)]
    oee_pct: Annotated[float, Field(gt=0, le=100)]
    labour_rate_eur_per_h: Money
    tooling_amortisation_months_count: Annotated[int, Field(ge=1, le=240)]
    max_loading_pct: Annotated[float, Field(gt=0, le=100)]
    default_volumes_per_month_count: Annotated[list[Annotated[int, Field(ge=1, le=1_000_000)]], Field(min_length=1, max_length=6)]

    @property
    def machine_hours_per_month(self) -> float:
        return self.shifts_per_day_count * self.hours_per_shift_h * self.working_days_per_month_count * self.oee_pct / 100.0

    @property
    def line_hours_per_month(self) -> float:
        return self.shifts_per_day_count * self.hours_per_shift_h * self.working_days_per_month_count


class DfmAssembly(Rule):
    """DFM-ASM-001: assembly labour model (placeholder minutes per joint/part), cure time in fixture, line balance."""
    bonded_joint_labour_s: Seconds
    fastened_joint_labour_s: Seconds
    part_handling_labour_s: Seconds
    end_of_line_test_s: Seconds
    bond_cure_s: Seconds
    line_balance_pct: Annotated[float, Field(gt=0, le=100)]
    hardware_max_dimension_mm: PosMm
    contact_gap_mm: NonNegMm


class DfmMaterialPrice(Rule):
    material: Ident
    process: Optional[Ident] = None
    price_eur_per_kg: Money


class DfmProcess(Rule):
    id: Ident
    family: DfmFamily
    intended_use: Literal["prototype_bridge", "production", "low_volume", "purchased"]
    machine: Annotated[str, Field(min_length=1, max_length=200)]
    materials: Annotated[list[Ident], Field(min_length=1)]
    shape_requirement: Literal["any", "flat_plate", "tube", "uniform_thickness", "rotational"]
    min_wall_mm: PosMm
    max_wall_mm: PosMm
    min_draft_deg: Annotated[float, Field(ge=0, le=30)]
    min_inside_radius_mm: NonNegMm
    max_rib_to_wall_ratio: Annotated[float, Field(gt=0, le=5)]
    max_wall_variation_ratio: Annotated[float, Field(ge=1, le=1000)]
    max_length_to_wall_ratio: Optional[Annotated[float, Field(gt=0, le=100000)]] = None
    max_envelope_mm: Vec3
    achievable_tolerance_mm: PosMm
    undercut_handling: Literal["not_applicable", "slides", "split_mould", "not_possible"]
    undercut_tooling_adder_eur: Money
    tooling_cost_min_eur: Money
    tooling_cost_max_eur: Money
    tooling_lead_time_weeks: Annotated[float, Field(ge=0, le=520)]
    tool_life_shots_count: Annotated[int, Field(ge=1, le=1_000_000_000)]
    cavities_count: Annotated[int, Field(ge=1, le=64)]
    machine_rate_eur_per_h: Money
    labour_per_part_s: Seconds
    labour_per_dm2_s: Seconds
    cycle_fixed_s: Seconds
    cycle_per_cm3_s: Seconds
    cycle_per_dm2_s: Seconds
    cycle_per_wall_mm2_s: Seconds
    material_utilisation_pct: Annotated[float, Field(gt=0, le=100)]
    scrap_pct: Pct
    unit_cost_low_factor: Annotated[float, Field(gt=0, le=10)]
    unit_cost_high_factor: Annotated[float, Field(gt=0, le=10)]
    min_economic_batch_count: Annotated[int, Field(ge=0, le=1_000_000_000)]
    tube_od_min_mm: Optional[PosMm] = None
    tube_od_max_mm: Optional[PosMm] = None
    max_stock_length_mm: Optional[PosMm] = None

    @model_validator(mode="after")
    def _check(self):
        if self.min_wall_mm > self.max_wall_mm:
            raise ValueError("min_wall_mm must be <= max_wall_mm")
        if self.tooling_cost_min_eur > self.tooling_cost_max_eur:
            raise ValueError("tooling_cost_min_eur must be <= tooling_cost_max_eur")
        if self.unit_cost_low_factor > self.unit_cost_high_factor:
            raise ValueError("unit_cost_low_factor must be <= unit_cost_high_factor")
        if any(v <= 0 for v in self.max_envelope_mm):
            raise ValueError("max_envelope_mm values must be positive")
        if len(set(self.materials)) != len(self.materials):
            raise ValueError("materials must be unique")
        if self.shape_requirement == "tube":
            for f in ("tube_od_min_mm", "tube_od_max_mm", "max_stock_length_mm"):
                if getattr(self, f) is None:
                    raise ValueError(f"'{f}' is required when shape_requirement is 'tube'")
            if self.tube_od_min_mm > self.tube_od_max_mm:
                raise ValueError("tube_od_min_mm must be <= tube_od_max_mm")
        return self


class DfmProcessesFile(Strict):
    meta: Meta
    plant: DfmPlant
    assembly: DfmAssembly
    material_prices: Annotated[list[DfmMaterialPrice], Field(min_length=1)]
    processes: Annotated[list[DfmProcess], Field(min_length=1)]

    def process(self, pid: str) -> DfmProcess:
        return next(p for p in self.processes if p.id == pid)

    def price(self, material: str, process: str) -> DfmMaterialPrice | None:
        """Process-specific price first, then the general price of the material."""
        exact = next((m for m in self.material_prices if m.material == material and m.process == process), None)
        return exact or next((m for m in self.material_prices if m.material == material and m.process is None), None)
