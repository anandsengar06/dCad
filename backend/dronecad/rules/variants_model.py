"""variants.yaml: product variants from one source design (docs/VARIANTS.md).

Pydantic models (typed access + cross-field checks) and the cross-file checks the loader runs (materials, DFM processes,
unique ids / suffixes, reference variant). Optional file: without it the variant endpoints answer VARIANT_RULES_MISSING.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, NonNegMm, Pct, PosMm, Process, Rule, Strict

ProcessFamily = Literal["foam_moulded", "injection_moulded", "composite", "purchased", "plate_cut", "printed", "machined"]
BodyRole = Literal["skin", "rib_plate", "core", "spar_tube", "hardware", "block", "complex", "unknown"]
Severity = Literal["PASS", "WARN", "FAIL"]
InterfaceKind = Literal["root_joint", "spar", "component_pockets", "hinge_lines", "mounting_holes"]
SharedInput = Literal["components", "control_surfaces", "quick_release", "default_retention", "point_masses"]
INTERFACE_KINDS: tuple[str, ...] = ("root_joint", "spar", "component_pockets", "hinge_lines", "mounting_holes")
BODY_ROLES: tuple[str, ...] = ("skin", "rib_plate", "core", "spar_tube", "hardware", "block", "complex", "unknown")


class RoleEntry(Strict):
    role: BodyRole
    process_family: ProcessFamily
    material: Ident
    dfm_process: Optional[Ident] = None
    thickness_override_mm: Optional[PosMm] = None


class ProcessEntry(Strict):
    design_process: Process | Literal["purchased"]
    process_family: ProcessFamily
    dfm_process: Optional[Ident] = None


class DesignOptions(Strict):
    printer_id: Optional[Ident] = None
    material_id: Optional[Ident] = None
    infill_pct: Optional[Pct] = None
    segments_count: Optional[Annotated[int, Field(ge=1, le=40)]] = None
    quick_release: Optional[bool] = None


class VariantDef(Rule):
    id: Ident
    display_name: Annotated[str, Field(min_length=1, max_length=100)]
    part_suffix: Annotated[str, Field(pattern=r"^V[A-Z0-9]{1,3}$")]
    design_method: Literal["print", "composite", "foam_plastic"]
    design_options: Optional[DesignOptions] = None
    machined_parts: Literal["keep", "remap"] = "keep"           # machined-tagged bodies keep their process unless 'remap' (docs/CNC.md)
    role_map: Annotated[list[RoleEntry], Field(min_length=1)]
    process_map: Annotated[list[ProcessEntry], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        roles = [r.role for r in self.role_map]
        dup = sorted({r for r in roles if roles.count(r) > 1})
        if dup:
            raise ValueError(f"role_map lists role(s) {dup} more than once")
        procs = [p.design_process for p in self.process_map]
        dupp = sorted({p for p in procs if procs.count(p) > 1})
        if dupp:
            raise ValueError(f"process_map lists design_process {dupp} more than once")
        if self.design_options is not None and self.design_method != "print" and any(
                v is not None for v in self.design_options.model_dump().values()):
            raise ValueError("design_options apply to the print method only (the composite and foam_plastic generators take their "
                             "values from structure.yaml); remove them or change design_method to print")
        return self

    def role(self, role: str) -> RoleEntry | None:
        return next((r for r in self.role_map if r.role == role), None)

    def for_process(self, design_process: str) -> ProcessEntry | None:
        return next((p for p in self.process_map if p.design_process == design_process), None)


class InterfaceRule(Rule):
    interface: InterfaceKind
    position_tolerance_mm: PosMm
    diameter_tolerance_mm: Optional[PosMm] = None
    feature_kinds: Optional[Annotated[list[Ident], Field(min_length=1)]] = None
    severity_on_mismatch: Severity
    severity_when_not_modelled: Severity

    @model_validator(mode="after")
    def _check(self):
        if self.interface == "mounting_holes" and not self.feature_kinds:
            raise ValueError("the mounting_holes interface needs feature_kinds (the generated feature kinds that are mounting holes)")
        if self.interface != "mounting_holes" and self.feature_kinds:
            raise ValueError("feature_kinds applies to the mounting_holes interface only")
        return self


class SharedHardware(Rule):
    id: Ident
    match_kind: Optional[Ident] = None
    match_role: Optional[BodyRole] = None
    match_component_type: Optional[Ident] = None
    dimension_tolerance_mm: Optional[PosMm] = None
    severity_when_missing: Severity

    @model_validator(mode="after")
    def _check(self):
        if not (self.match_kind or self.match_role or self.match_component_type):
            raise ValueError("give at least one of match_kind (design part kind), match_role (assembly body role) or match_component_type")
        return self


class VariantComparison(Rule):
    reference_variant: Ident
    mass_delta_warn_pct: Pct
    cg_delta_warn_pct_mac: Pct
    cost_delta_warn_pct: Annotated[float, Field(ge=0, le=10000)]
    default_volume_per_month_count: Annotated[int, Field(ge=1, le=10_000_000)]
    common_part_volume_tolerance_pct: Pct
    common_part_position_tolerance_mm: NonNegMm


class VariantBalance(Rule):
    battery_point_mass_name: Annotated[str, Field(min_length=1, max_length=100)]
    max_battery_position_spread_mm: NonNegMm
    severity_on_spread: Severity


class VariantPropagation(Rule):
    shared_inputs: Annotated[list[SharedInput], Field(min_length=1)]
    severity_on_drift: Severity

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.shared_inputs)) != len(self.shared_inputs):
            raise ValueError("shared_inputs lists an input more than once")
        return self


class VariantsFile(Strict):
    meta: Meta
    variants: Annotated[list[VariantDef], Field(min_length=1)]
    interfaces: Annotated[list[InterfaceRule], Field(min_length=1)]
    shared_hardware: list[SharedHardware]
    comparison: VariantComparison
    balance: VariantBalance
    propagation: VariantPropagation

    def variant(self, vid: str) -> VariantDef | None:
        return next((v for v in self.variants if v.id == vid), None)

    def interface(self, kind: str) -> InterfaceRule | None:
        return next((i for i in self.interfaces if i.interface == kind), None)


def run_variants_crossrefs(var: VariantsFile | None, materials=None, dfm=None, printers=None) -> list[ValidationIssue]:
    """Unique variant ids / part suffixes / interfaces, the reference variant exists, every material is in materials.yaml, every
    DFM process is in dfm_processes.yaml (and lists the material), print options name a configured printer / material."""
    out: list[ValidationIssue] = []
    if var is None:
        return out
    F = "variants.yaml"
    for key, label in (("id", "variant id"), ("part_suffix", "part_suffix")):
        seen: dict[str, int] = {}
        for i, v in enumerate(var.variants):
            val = getattr(v, key)
            if val in seen:
                out.append(ValidationIssue(F, f"variants[{i}].{key}", f"{label} '{val}' is also used by variants[{seen[val]}]; it must be "
                                           "unique so variant part numbers stay distinct", "crossref", rule_id=v.rule_id))
            seen.setdefault(val, i)
    kinds: dict[str, int] = {}
    for i, it in enumerate(var.interfaces):
        if it.interface in kinds:
            out.append(ValidationIssue(F, f"interfaces[{i}].interface", f"interface '{it.interface}' is defined twice (also "
                                       f"interfaces[{kinds[it.interface]}])", "crossref", rule_id=it.rule_id))
        kinds.setdefault(it.interface, i)
    for k in INTERFACE_KINDS:
        if k not in kinds:
            out.append(ValidationIssue(F, "interfaces", f"interface '{k}' has no rule, so it is not checked across variants", "crossref",
                                       severity="WARNING"))
    hw = [h.id for h in var.shared_hardware]
    for i, h in enumerate(var.shared_hardware):
        if hw.count(h.id) > 1 and hw.index(h.id) != i:
            out.append(ValidationIssue(F, f"shared_hardware[{i}].id", f"shared hardware id '{h.id}' is used twice", "crossref", rule_id=h.rule_id))
    if var.variant(var.comparison.reference_variant) is None:
        out.append(ValidationIssue(F, "comparison.reference_variant", f"reference_variant '{var.comparison.reference_variant}' is not a "
                                   f"variant id (known: {', '.join(v.id for v in var.variants)})", "crossref", rule_id=var.comparison.rule_id))
    mat_ids = {m.id for m in materials.materials} if materials is not None else None
    procs = {p.id: p for p in dfm.processes} if dfm is not None else None
    for i, v in enumerate(var.variants):
        for j, r in enumerate(v.role_map):
            at = f"variants[{i}].role_map[{j}]"
            if mat_ids is not None and r.material not in mat_ids:
                out.append(ValidationIssue(F, f"{at}.material", f"material '{r.material}' is not defined in materials.yaml", "crossref",
                                           rule_id=v.rule_id))
            if r.dfm_process and procs is not None:
                p = procs.get(r.dfm_process)
                if p is None:
                    out.append(ValidationIssue(F, f"{at}.dfm_process", f"DFM process '{r.dfm_process}' is not defined in dfm_processes.yaml "
                                               f"(known: {', '.join(sorted(procs))})", "crossref", rule_id=v.rule_id))
                elif r.material not in p.materials:
                    out.append(ValidationIssue(F, f"{at}.material", f"material '{r.material}' is not listed for DFM process '{p.id}' "
                                               f"({', '.join(p.materials)}); the cost estimate would use '{p.materials[0]}' instead",
                                               "crossref", severity="WARNING", rule_id=v.rule_id))
        for j, pe in enumerate(v.process_map):
            if pe.dfm_process and procs is not None and pe.dfm_process not in procs:
                out.append(ValidationIssue(F, f"variants[{i}].process_map[{j}].dfm_process", f"DFM process '{pe.dfm_process}' is not "
                                           "defined in dfm_processes.yaml", "crossref", rule_id=v.rule_id))
        o = v.design_options
        if o is not None:
            if o.material_id and mat_ids is not None and o.material_id not in mat_ids:
                out.append(ValidationIssue(F, f"variants[{i}].design_options.material_id", f"material '{o.material_id}' is not defined in "
                                           "materials.yaml", "crossref", rule_id=v.rule_id))
            if o.printer_id and printers is not None and o.printer_id not in {p.id for p in printers.printers}:
                out.append(ValidationIssue(F, f"variants[{i}].design_options.printer_id", f"printer '{o.printer_id}' is not defined in "
                                           "printers.yaml", "crossref", rule_id=v.rule_id))
        missing = [r for r in ("skin", "core", "spar_tube", "hardware") if v.role(r) is None]
        if missing:
            out.append(ValidationIssue(F, f"variants[{i}].role_map", f"roles {missing} are not mapped; assembly bodies with those roles keep "
                                       "their confirmed material and process family in this variant", "crossref", severity="WARNING",
                                       rule_id=v.rule_id))
    return out
