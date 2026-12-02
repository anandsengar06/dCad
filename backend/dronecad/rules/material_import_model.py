"""material_import.yaml: material library import limits, release policy, downstream findings and the placeholder material
(MAT-IMP-* rules, roadmap item 7). All values PLACEHOLDER. Optional file: without it the import API answers
MATERIAL_IMPORT_RULES_MISSING (409); nothing falls back to a silent default.
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .errors import ValidationIssue
from .models import Ident, Meta, Rule, Strict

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


class MaterialImportFile(Strict):
    meta: Meta
    import_limits: ImportLimits
    release_policy: ReleasePolicy
    unreleased_use: UnreleasedUse
    no_process_mapping: NoProcessMapping
    placeholder_material: PlaceholderMaterial


def run_material_import_crossrefs(mi: MaterialImportFile | None, materials) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if mi is None:
        return out
    if materials is not None and mi.placeholder_material.placeholder_material_id not in {m.id for m in materials.materials}:
        out.append(ValidationIssue("material_import.yaml", "placeholder_material.placeholder_material_id",
                                   f"material '{mi.placeholder_material.placeholder_material_id}' is not defined in materials.yaml", "crossref",
                                   rule_id=mi.placeholder_material.rule_id))
    return out
