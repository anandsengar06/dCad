"""changereq.yaml: change-request records, comparison tolerances, document staleness, carry-over, release blocker, tooling delta
(CHG-* rules, plan 2.3). All values PLACEHOLDER. Defaults: carry-over is offered per part and a person confirms; tooling changes are
reported without EUR values; an open change request does NOT block release. Optional file: without it the change-request
features answer CHANGEREQ_RULES_MISSING (409).
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .errors import ValidationIssue
from .models import Ident, Meta, Pct, PosMm, NonNegMm, Rule, Strict

DocumentId = Literal["design_document", "bom", "findings", "balance", "assembly_instructions", "production_plan", "moulding_report",
                     "tooling_list", "cnc_report", "work_instructions", "quality_plan", "release_record", "variant_matrix"]
DOCUMENT_IDS: tuple[str, ...] = ("design_document", "bom", "findings", "balance", "assembly_instructions", "production_plan", "moulding_report",
                                 "tooling_list", "cnc_report", "work_instructions", "quality_plan", "release_record", "variant_matrix")
DocInput = Literal["geometry", "mass", "cg", "materials", "point_masses", "components", "rules", "process_choices"]
RecordField = Literal["title", "reason", "requested_by", "requested_option_patch", "base_version", "new_version", "linked_fit_check_id", "linked_documents"]
CarryStore = Literal["moulding", "production", "cnc"]


class ChgRecord(Rule):
    """CHG-REC-001: fields of a change-request record, its statuses and the minimum reason length."""
    required_fields: Annotated[list[RecordField], Field(min_length=1)]
    statuses: Annotated[list[Ident], Field(min_length=2)]
    initial_status: Ident
    terminal_statuses: Annotated[list[Ident], Field(min_length=1)]
    min_reason_chars_count: Annotated[int, Field(ge=1, le=1000)]

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.statuses)) != len(self.statuses):
            raise ValueError("statuses must be unique")
        if len(set(self.required_fields)) != len(self.required_fields):
            raise ValueError("required_fields must be unique")
        for need in ("reason", "requested_by", "base_version"):
            if need not in self.required_fields:
                raise ValueError(f"required_fields must contain '{need}' (a change request without it cannot be traced)")
        if self.initial_status not in self.statuses:
            raise ValueError("initial_status must be one of statuses")
        bad = [t for t in self.terminal_statuses if t not in self.statuses]
        if bad:
            raise ValueError(f"terminal_statuses {bad} are not in statuses")
        if self.initial_status in self.terminal_statuses:
            raise ValueError("initial_status must not be a terminal status")
        return self


class ChgTolerances(Rule):
    """CHG-TOL-001: comparison tolerances between design version N and N+1."""
    part_volume_tol_pct: Pct
    part_position_tol_mm: NonNegMm
    mass_delta_warn_pct: Pct
    cg_delta_warn_pct_mac: Pct


class DocDependency(Strict):
    id: DocumentId
    label: Annotated[str, Field(min_length=1, max_length=80)]
    depends_on: Annotated[list[DocInput], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError("depends_on must be unique")
        return self


class ChgDocuments(Rule):
    """CHG-DOC-001: document dependency map. A document is OUT OF DATE when any input it depends on changed between versions."""
    out_of_date_when: Literal["any_dependency_changed"]
    documents: Annotated[list[DocDependency], Field(min_length=1)]

    @model_validator(mode="after")
    def _check(self):
        ids = [d.id for d in self.documents]
        if len(set(ids)) != len(ids):
            raise ValueError("document ids must be unique")
        return self


class ChgRelease(Rule):
    """CHG-REL-001: optional release blocker (off by default) and who may waive it."""
    block_release_with_open_change_request: bool
    waivable: bool
    waivable_by_roles: list[Ident]

    @model_validator(mode="after")
    def _check(self):
        if self.block_release_with_open_change_request and self.waivable and not self.waivable_by_roles:
            raise ValueError("a waivable release blocker needs waivable_by_roles (which role may waive it)")
        return self


class ChgCarryOver(Rule):
    """CHG-CAR-001: carry-over of accepted choices to N+1 for unchanged part numbers. Offered per part; a person confirms."""
    carry_over_stores: Annotated[list[CarryStore], Field(min_length=1)]
    offer_default_per_part: bool
    require_person_confirmation: Literal[True]
    only_unchanged_part_numbers: bool

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.carry_over_stores)) != len(self.carry_over_stores):
            raise ValueError("carry_over_stores must be unique")
        return self


class ToolRework(Strict):
    family: Ident
    rework_cost_eur: Annotated[float, Field(ge=0, le=100_000_000)]


class ChgTooling(Rule):
    """CHG-TLG-001: tooling-delta policy. Tools whose parts changed are listed; EUR values only when report_eur_values is on."""
    flag_tools_whose_parts_changed: bool
    report_eur_values: bool
    tool_rework_cost_eur_by_family: list[ToolRework] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self):
        fam = [t.family for t in self.tool_rework_cost_eur_by_family]
        if len(set(fam)) != len(fam):
            raise ValueError("tool_rework_cost_eur_by_family families must be unique")
        if self.report_eur_values and not self.tool_rework_cost_eur_by_family:
            raise ValueError("report_eur_values: true needs tool_rework_cost_eur_by_family (no EUR value is ever invented)")
        return self


CarryItem = Literal["units", "orientation", "part_type", "material", "skip_delete", "name", "process_choice"]


class ChgRevisionMatch(Rule):
    """CHG-REM-001: remember decisions across revisions (docs/REMEMBER_DECISIONS.md). A body of a new upload is SAME as a body of the
    earlier confirmed revision when the names match and every stored fingerprint value is within these tolerances; the earlier answers
    are then offered and a person confirms them once. Beyond a tolerance the body is CHANGED and asked again."""
    match_by: Literal["name_and_fingerprint"]
    volume_tol_pct: Pct
    area_tol_pct: Pct
    extent_tol_mm: NonNegMm
    extent_tol_pct: Pct
    centroid_tol_mm: NonNegMm
    unit_extent_ratio_factor: Annotated[float, Field(ge=1.01, le=100)]
    carry: Annotated[list[CarryItem], Field(min_length=1)]
    require_person_confirmation: Literal[True]
    source_policy: Literal["latest_confirmed_same_kind"]

    @model_validator(mode="after")
    def _check(self):
        if len(set(self.carry)) != len(self.carry):
            raise ValueError("carry must be unique")
        return self


class ChangeReqFile(Strict):
    meta: Meta
    record: ChgRecord
    tolerances: ChgTolerances
    documents: ChgDocuments
    release: ChgRelease
    carry_over: ChgCarryOver
    tooling: ChgTooling
    revision_match: Optional[ChgRevisionMatch] = None       # optional section: older rule sets load; the feature answers REMEMBER_RULES_MISSING


def run_changereq_crossrefs(cf: ChangeReqFile | None, roles) -> list[ValidationIssue]:
    out: list[ValidationIssue] = []
    if cf is None:
        return out
    F = "changereq.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    have = {d.id for d in cf.documents.documents}
    missing = [d for d in DOCUMENT_IDS if d not in have]
    if missing:
        err("documents.documents", f"documents without a dependency entry: {', '.join(missing)}: staleness of these documents is not reported", cf.documents.rule_id, "WARNING")
    if roles is not None:
        known = {r.id for r in roles.roles}
        for i, r in enumerate(cf.release.waivable_by_roles):
            if r not in known:
                err(f"release.waivable_by_roles[{i}]", f"role '{r}' is not defined in roles.yaml", cf.release.rule_id)
    elif cf.release.waivable_by_roles:
        err("release.waivable_by_roles", "roles.yaml is missing: the waiver roles cannot be checked", cf.release.rule_id, "WARNING")
    if cf.release.block_release_with_open_change_request:
        err("release.block_release_with_open_change_request", "an open change request blocks release (the default is off): confirm the company wants this",
            cf.release.rule_id, "WARNING")
    return out
