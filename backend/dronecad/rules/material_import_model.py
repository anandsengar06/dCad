"""material_import.yaml: material library import limits, release policy, downstream findings and the placeholder material
(MAT-IMP-* rules, roadmap item 7). All values PLACEHOLDER. Optional file: without it the import API answers
MATERIAL_IMPORT_RULES_MISSING (409); nothing falls back to a silent default.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, Process, Rule, Strict

Severity = Literal["WARN", "FAIL"]


class ImportLimits(Rule):
    """MAT-IMP-003"""
    max_rows_count: Annotated[int, Field(ge=1, le=10000)]
    max_text_chars_count: Annotated[int, Field(ge=1000, le=5_000_000)]
    min_source_note_chars_count: Annotated[int, Field(ge=1, le=500)]


class ReleasePolicy(Rule):
    """MAT-IMP-004"""
    require_release_note: bool
    min_release_note_chars_count: Annotated[int, Field(ge=1, le=500)]
    releaser_may_be_importer: bool


class UnreleasedUse(Rule):
    """MAT-IMP-001"""
    severity: Severity


class NoProcessMapping(Rule):
    """MAT-IMP-002"""
    severity: Severity


class PlaceholderMaterial(Rule):
    """MAT-IMP-005"""
    placeholder_material_id: Ident
    severity: Severity


# Same values as dronecad/geometry/assembly.py ROLES / PROCESS_FAMILIES and the library FAMILIES (a drift test compares them; the rules
# package does not import the geometry code).
BodyRole = Literal["skin", "rib_plate", "core", "spar_tube", "hardware", "block", "complex", "unknown"]
BodyProcessFamily = Literal["foam_moulded", "injection_moulded", "composite", "purchased", "plate_cut", "printed", "foam_cut", "machined",
                            "cnc_milled_metal_fitting", "cnc_turned_hardware", "cnc_routed_plate"]
LibFamily = Literal["composite", "foam", "polymer", "metal", "wood"]


class AutoMapping(Strict):
    """One ordered mapping of MAT-AUTO-001: body role and / or process family -> what a released library material must carry."""
    role: Optional[BodyRole] = None
    process_family: Optional[BodyProcessFamily] = None
    accepts_families: Annotated[list[LibFamily], Field(min_length=1)]
    requires_processes_any: list[Process] = Field(default_factory=list)
    preferred_ids: list[Ident] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self):
        if self.role is None and self.process_family is None:
            raise ValueError("a mapping needs a role and / or a process_family")
        for f in ("accepts_families", "requires_processes_any", "preferred_ids"):
            v = getattr(self, f)
            if len(set(v)) != len(v):
                raise ValueError(f"{f} must be unique")
        return self


class AutoAssign(Rule):
    """MAT-AUTO-001"""
    mappings: Annotated[list[AutoMapping], Field(min_length=1)]


class AutoUnmatched(Rule):
    """MAT-AUTO-002"""
    ambiguous_policy: Literal["lowest_id", "leave_unassigned"]
    max_bodies_per_apply_count: Annotated[int, Field(ge=1, le=5000)]


class MaterialImportFile(Strict):
    meta: Meta
    import_limits: ImportLimits
    release_policy: ReleasePolicy
    unreleased_use: UnreleasedUse
    no_process_mapping: NoProcessMapping
    placeholder_material: PlaceholderMaterial
    auto_assign: Optional[AutoAssign] = None            # optional: without them the auto-assign API answers MATERIAL_AUTO_RULES_MISSING (409)
    auto_unmatched: Optional[AutoUnmatched] = None


def run_material_import_crossrefs(mi: MaterialImportFile | None, materials) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if mi is None:
        return out
    if materials is not None and mi.placeholder_material.placeholder_material_id not in {m.id for m in materials.materials}:
        out.append(ValidationIssue("material_import.yaml", "placeholder_material.placeholder_material_id",
                                   f"material '{mi.placeholder_material.placeholder_material_id}' is not defined in materials.yaml", "crossref",
                                   rule_id=mi.placeholder_material.rule_id))
    return out
