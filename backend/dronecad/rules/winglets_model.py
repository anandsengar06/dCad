"""winglets.yaml: wingtip and winglet shapes (WGL-* rules, docs/WINGLETS.md).

WGL-SEL-001 which tip is recommended and where a tip can be generated, WGL-GEO-001 how the tip is built from the wing's tip section,
WGL-RNG-001 the allowed range of every type parameter, the built-in types (WGL-PLN-001 plain rounded cap, WGL-BLD-001 blended winglet,
WGL-RKD-001 raked tip), the owner's own types (WGL-OWN-nnn, written by the Winglet types page), WGL-MFG-001 how a tip is made per build
method, WGL-MFG-002 whether the tip on an EPP or composite wing is printed or made like the wing, WGL-STP-001 the checks on an uploaded winglet STEP and WGL-AERO-001 the cruise estimate shown when picking a tip.

Every type is checked here when the file loads: the parameters its shape needs are present, the ones it cannot use are absent, each
value lies inside WGL-RNG-001 and a blended winglet's blend radius fits inside its height. A file with one bad type does not load, so an
invalid type is never offered or used. Optional file: without it no tip can be generated (WINGLET_RULES_MISSING). All values PLACEHOLDER.
"""
from __future__ import annotations

import math
import re
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .models import Ident, Meta, Rule, Strict

Pct = Annotated[float, Field(ge=0, le=100)]
Deg = Annotated[float, Field(ge=-90, le=90)]
PosNum = Annotated[float, Field(gt=0, le=1000)]
Shape = Literal["rounded_cap", "blended", "raked"]
OWNER_RULE_RE = re.compile(r"^WGL-OWN-\d{3}$")

# parameter -> (range field prefix in WGL-RNG-001, words for messages)
PARAMS: dict[str, str] = {
    "height_pct_semispan": "height (% of half-span)", "cant_deg": "cant (deg)", "sweep_deg": "sweep (deg)",
    "tip_chord_pct": "tip chord (% of wingtip chord)", "toe_out_deg": "toe-out (deg)", "blend_radius_height_pct": "blend radius (% of height)",
    "span_extension_pct_semispan": "span extension (% of half-span)", "cap_length_pct_chord": "cap length (% of wingtip chord)",
    "lower_fin_height_pct_semispan": "lower fin height (% of half-span)", "lower_fin_cant_deg": "lower fin cant (deg)",
}
REQUIRED: dict[str, tuple[str, ...]] = {
    "rounded_cap": ("cap_length_pct_chord",),
    "blended": ("height_pct_semispan", "cant_deg", "sweep_deg", "tip_chord_pct", "toe_out_deg", "blend_radius_height_pct"),
    "raked": ("span_extension_pct_semispan", "sweep_deg", "tip_chord_pct"),
}
OPTIONAL: dict[str, tuple[str, ...]] = {"blended": ("lower_fin_height_pct_semispan", "lower_fin_cant_deg")}


class WglSelection(Rule):
    """WGL-SEL-001: the recommended tip, and which part classes / build methods can get a generated tip."""
    recommended_type: Ident
    part_classes: Annotated[list[Literal["wing", "horizontal_tail", "vertical_tail"]], Field(min_length=1)]
    methods: Annotated[list[Literal["print", "epp_moulded", "composite"]], Field(min_length=1)]


class WglGeometry(Rule):
    """WGL-GEO-001: tip section, flat-tip test, overlap, sampling, the rounded end, smoothing and the blend-radius / surface-kink limits."""
    tip_section_offset_mm: Annotated[float, Field(gt=0, le=10)]
    flat_tip_inboard_pct_semispan: Annotated[float, Field(gt=0, le=30)]
    flat_tip_min_chord_ratio: Annotated[float, Field(gt=0, le=1)]
    ring_points_count: Annotated[int, Field(ge=24, le=400)]
    bend_stations_count: Annotated[int, Field(ge=3, le=40)]
    fin_stations_count: Annotated[int, Field(ge=2, le=40)]
    cap_stations_count: Annotated[int, Field(ge=4, le=40)]
    min_blend_radius_thickness_ratio: Annotated[float, Field(ge=1, le=10)]
    end_cap_length_pct_chord: Annotated[float, Field(gt=0, le=100)]
    end_cap_centre_pct_chord: Annotated[float, Field(ge=20, le=80)]
    end_cap_planform_exponent_ratio: Annotated[float, Field(ge=2, le=8)]
    sweep_blend_pct: Annotated[float, Field(gt=0, le=100)]
    wing_slope_fade_pct_chord: Annotated[float, Field(gt=0, le=200)]
    section_smoothing_mm: Annotated[float, Field(ge=0, le=0.5)]
    max_surface_kink_deg: Annotated[float, Field(gt=0, le=30)]


class WglRanges(Rule):
    """WGL-RNG-001: allowed range of every type parameter."""
    min_height_pct_semispan: Pct
    max_height_pct_semispan: Pct
    min_cant_deg: Deg
    max_cant_deg: Deg
    min_sweep_deg: Deg
    max_sweep_deg: Deg
    min_tip_chord_pct: Pct
    max_tip_chord_pct: Pct
    min_toe_out_deg: Deg
    max_toe_out_deg: Deg
    min_blend_radius_height_pct: Pct
    max_blend_radius_height_pct: Pct
    min_span_extension_pct_semispan: Pct
    max_span_extension_pct_semispan: Pct
    min_cap_length_pct_chord: Pct
    max_cap_length_pct_chord: Pct
    min_lower_fin_height_pct_semispan: Pct
    max_lower_fin_height_pct_semispan: Pct
    min_lower_fin_cant_deg: Deg
    max_lower_fin_cant_deg: Deg

    @model_validator(mode="after")
    def _check(self):
        for p in PARAMS:
            if getattr(self, f"min_{p}") > getattr(self, f"max_{p}"):
                raise ValueError(f"min_{p} must be <= max_{p}")
        return self

    def bounds(self, p: str) -> tuple[float, float]:
        return float(getattr(self, f"min_{p}")), float(getattr(self, f"max_{p}"))


class WingletType(Rule):
    """One tip shape (built-in or the owner's). Which parameters it carries depends on its shape (REQUIRED / OPTIONAL above)."""
    id: Ident
    label: Annotated[str, Field(min_length=1, max_length=60)]
    shape: Shape
    height_pct_semispan: Optional[Pct] = None
    cant_deg: Optional[Deg] = None
    sweep_deg: Optional[Deg] = None
    tip_chord_pct: Optional[Pct] = None
    toe_out_deg: Optional[Deg] = None
    blend_radius_height_pct: Optional[Pct] = None
    span_extension_pct_semispan: Optional[Pct] = None
    cap_length_pct_chord: Optional[Pct] = None
    lower_fin_height_pct_semispan: Optional[Pct] = None
    lower_fin_cant_deg: Optional[Deg] = None
    source: Optional[Annotated[str, Field(min_length=5, max_length=1000)]] = None
    added_by: Optional[Annotated[str, Field(min_length=1, max_length=100)]] = None
    added_at: Optional[Annotated[str, Field(min_length=10, max_length=40)]] = None
    change_id: Optional[Annotated[str, Field(min_length=1, max_length=40)]] = None

    @model_validator(mode="after")
    def _shape_fields(self):
        need, opt = REQUIRED[self.shape], OPTIONAL.get(self.shape, ())
        missing = [p for p in need if getattr(self, p) is None]
        if missing:
            raise ValueError(f"{self.rule_id} ({self.shape}) needs {', '.join(missing)}")
        extra = [p for p in PARAMS if p not in need and p not in opt and getattr(self, p) is not None]
        if extra:
            raise ValueError(f"{self.rule_id} ({self.shape}) cannot use {', '.join(extra)}")
        fins = [getattr(self, p) is None for p in opt]
        if opt and any(fins) and not all(fins):
            raise ValueError(f"{self.rule_id}: a lower fin needs both lower_fin_height_pct_semispan and lower_fin_cant_deg")
        return self

    def params(self) -> dict:
        return {p: float(getattr(self, p)) for p in PARAMS if getattr(self, p) is not None}

    @property
    def has_lower_fin(self) -> bool:
        return self.lower_fin_height_pct_semispan is not None


class WglManufacturing(Rule):
    """WGL-MFG-001: printed tip merged or own part (with a locating key), minimum tip thickness per process."""
    print_attach: Literal["merge_if_fits", "own_part"]
    key_length_pct_chord: Annotated[float, Field(gt=0, le=80)]
    key_width_mm: PosNum
    key_depth_mm: PosNum
    key_fit_clearance_mm: Annotated[float, Field(ge=0, le=2)]
    key_min_wall_mm: PosNum
    print_min_tip_thickness_mm: PosNum
    epp_min_tip_thickness_mm: PosNum
    composite_min_tip_thickness_mm: PosNum

    def min_tip_thickness_mm(self, method: str) -> float:
        return float({"print": self.print_min_tip_thickness_mm, "epp_moulded": self.epp_min_tip_thickness_mm,
                      "composite": self.composite_min_tip_thickness_mm}[method])


class WglTipMake(Rule):
    """WGL-MFG-002: how the tip itself is made on an EPP moulded or composite wing - printed on its own (default) and bonded on a plug
    into a socket in the wing tip, or the same way as the wing. A printed tip runs through the print rules of the printer named here."""
    default_make: Literal["print", "same_as_wing"]
    printer_id: Optional[Annotated[str, Field(min_length=1, max_length=60)]]
    material_id: Annotated[str, Field(min_length=1, max_length=60)]
    dfm_process: Annotated[str, Field(min_length=1, max_length=60)]
    plug_depth_mm: Annotated[float, Field(gt=0, le=100)]
    epp_plug_inset_mm: Annotated[float, Field(gt=0, le=30)]
    composite_plug_gap_mm: Annotated[float, Field(ge=0, le=3)]
    plug_fit_clearance_mm: Annotated[float, Field(ge=0, le=2)]
    min_plug_thickness_mm: PosNum


class WglStepUpload(Rule):
    """WGL-STP-001: an uploaded winglet STEP - root face match tolerances and the sensible size window."""
    root_plane_tolerance_mm: PosNum
    root_angle_tolerance_deg: Annotated[float, Field(gt=0, le=45)]
    root_outline_tolerance_mm: PosNum
    root_area_tolerance_pct: Annotated[float, Field(gt=0, le=100)]
    min_extent_tip_chord_ratio: PosNum
    max_extent_tip_chord_ratio: PosNum

    @model_validator(mode="after")
    def _check(self):
        if self.min_extent_tip_chord_ratio >= self.max_extent_tip_chord_ratio:
            raise ValueError("min_extent_tip_chord_ratio must be < max_extent_tip_chord_ratio")
        return self


class WglAero(Rule):
    """WGL-AERO-001: the cruise estimate shown when picking a tip (vortex lattice + skin friction): default cruise point, accepted input
    ranges, drag model values and the lattice grid. An estimate only: not CFD or flight test."""
    default_mass_kg: Annotated[float, Field(gt=0, le=1000)]
    min_mass_kg: Annotated[float, Field(gt=0, le=1000)]
    max_mass_kg: Annotated[float, Field(gt=0, le=1000)]
    default_cruise_speed_m_per_s: Annotated[float, Field(gt=0, le=200)]
    min_cruise_speed_m_per_s: Annotated[float, Field(gt=0, le=200)]
    max_cruise_speed_m_per_s: Annotated[float, Field(gt=0, le=200)]
    default_altitude_m: Annotated[float, Field(ge=-500, le=11000)]
    min_altitude_m: Annotated[float, Field(ge=-500, le=11000)]
    max_altitude_m: Annotated[float, Field(ge=-500, le=11000)]
    min_density_kg_m3: Annotated[float, Field(gt=0, le=2)]
    max_density_kg_m3: Annotated[float, Field(gt=0, le=2)]
    max_cruise_lift_factor: Annotated[float, Field(gt=0, le=3)]
    skin_friction_factor: Annotated[float, Field(gt=0, le=0.1)]
    form_factor: Annotated[float, Field(ge=1, le=3)]
    tip_form_factor: Annotated[float, Field(ge=1, le=3)]
    rest_of_aircraft_parasitic_ratio: Annotated[float, Field(ge=0, le=20)]
    span_panels_half_count: Annotated[int, Field(ge=8, le=200, multiple_of=2)]
    chord_panels_count: Annotated[int, Field(ge=1, le=20)]
    wing_sections_count: Annotated[int, Field(ge=4, le=100)]

    @model_validator(mode="after")
    def _check(self):
        for lo, d, hi in (("min_mass_kg", "default_mass_kg", "max_mass_kg"), ("min_cruise_speed_m_per_s", "default_cruise_speed_m_per_s", "max_cruise_speed_m_per_s"),
                          ("min_altitude_m", "default_altitude_m", "max_altitude_m")):
            if not (getattr(self, lo) <= getattr(self, d) <= getattr(self, hi)) or getattr(self, lo) >= getattr(self, hi):
                raise ValueError(f"{lo} <= {d} <= {hi} is required, with {lo} < {hi}")
        if self.min_density_kg_m3 >= self.max_density_kg_m3:
            raise ValueError("min_density_kg_m3 must be < max_density_kg_m3")
        return self


def type_problems(t: WingletType, R: WglRanges) -> list[str]:
    """Every reason `t` is not usable under the ranges R (empty = fine). Also used by the Winglet types page preview."""
    out = []
    for p, v in t.params().items():
        lo, hi = R.bounds(p)
        if not (lo - 1e-9 <= v <= hi + 1e-9):
            out.append(f"{t.rule_id} '{t.label}': {PARAMS[p]} {v:g} is outside {lo:g}..{hi:g} ({R.rule_id})")
    if t.shape == "blended":
        theta = math.radians(90.0 - float(t.cant_deg))
        rise = (float(t.blend_radius_height_pct) / 100.0) * (1.0 - math.cos(theta))
        if rise >= 0.999:
            out.append(f"{t.rule_id} '{t.label}': the blend radius ({t.blend_radius_height_pct:g} % of the height) at {t.cant_deg:g} deg cant uses the "
                       "whole winglet height, so no fin is left; use a smaller blend radius or more cant")
        if t.cant_deg is not None and t.cant_deg >= 90:
            out.append(f"{t.rule_id} '{t.label}': a cant of 90 deg or more is not a winglet")
    return out


class WingletsFile(Strict):
    meta: Meta
    selection: WglSelection
    geometry: WglGeometry
    ranges: WglRanges
    builtin_types: Annotated[list[WingletType], Field(min_length=1, max_length=10)]
    owner_types: Annotated[list[WingletType], Field(max_length=200)]
    manufacturing: WglManufacturing
    tip_make: WglTipMake
    step_upload: WglStepUpload
    aero: WglAero

    @model_validator(mode="after")
    def _check(self):
        every = list(self.builtin_types) + list(self.owner_types)
        ids = [t.id for t in every]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"winglet type ids must be unique: {', '.join(dup)}")
        rids = [t.rule_id for t in every]
        dup = sorted({i for i in rids if rids.count(i) > 1})
        if dup:
            raise ValueError(f"winglet type rule ids must be unique: {', '.join(dup)}")
        for t in self.owner_types:
            if not OWNER_RULE_RE.match(t.rule_id):
                raise ValueError(f"owner winglet type {t.rule_id}: owner types use rule ids WGL-OWN-001 ... WGL-OWN-999")
            if t.id in ("step",):
                raise ValueError(f"owner winglet type {t.rule_id}: id 'step' is reserved for uploaded STEP winglets")
            if not t.source:
                raise ValueError(f"owner winglet type {t.rule_id}: a source is required (where the values come from)")
        for t in self.builtin_types:
            if OWNER_RULE_RE.match(t.rule_id):
                raise ValueError(f"built-in winglet type {t.rule_id}: WGL-OWN-* rule ids are kept for the owner's types")
        if self.selection.recommended_type not in ids:
            raise ValueError(f"selection.recommended_type '{self.selection.recommended_type}' is not a winglet type id")
        probs = [p for t in every for p in type_problems(t, self.ranges)]
        if probs:
            raise ValueError("; ".join(probs))
        return self

    def all_types(self) -> list[WingletType]:
        return list(self.builtin_types) + list(self.owner_types)

    def type(self, type_id: str) -> Optional[WingletType]:
        return next((t for t in self.all_types() if t.id == type_id), None)
