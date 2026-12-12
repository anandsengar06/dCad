"""Validation pipeline: YAML syntax -> JSON Schema -> Pydantic -> unit-name lint -> cross-file checks.

`validate_texts` works on in-memory text, so Admin edits can be validated live without touching disk.
`load_ruleset` reads a directory and raises RuleValidationError if anything is wrong.
"""
from __future__ import annotations

from pathlib import Path
import re
from dataclasses import replace
from typing import Any

from pydantic import ValidationError

from .crossrefs import run_crossref_checks
from .errors import RuleValidationError, ValidationIssue
from .models import (BalanceFile, ChecksFile, ComponentFile, JointsFile, MassBudgetFile, MaterialsFile,
                     PrintersFile, ProcessesFile, StructureFile)
from .models import IngestClassificationFile
from .crossrefs import run_ingest_crossrefs
from .ruleset import RuleRef, RuleSet, collect_rules, compute_ruleset_id
from .schemas import SchemaSet, kind_of
from .yamlio import YamlSyntaxError, format_path, line_of, parse

_MODEL_BY_KIND = {
    "materials": MaterialsFile, "processes": ProcessesFile, "structure": StructureFile,
    "joints": JointsFile, "mass_budget": MassBudgetFile, "airworthiness_checks": ChecksFile,
    "component": ComponentFile, "printers": PrintersFile, "balance": BalanceFile,
}
REQUIRED_FILES = ("materials.yaml", "processes.yaml", "structure.yaml", "joints.yaml",
                  "mass_budget.yaml", "airworthiness_checks.yaml", "printers.yaml")
# Optional files: validated exactly like the others when present; when absent the feature that needs them cannot run and
# validation reports a WARNING (so older rule-set snapshots without them still reload for design reproduction).
OPTIONAL_FILES = {"balance.yaml": "the centre-of-gravity and balance check (BAL-* rules) cannot run until it is added"}
# multi-body (assembly) import thresholds: without the file the assembly import uses built-in defaults (ING-* rules not traceable)
_MODEL_BY_KIND["ingest_classification"] = IngestClassificationFile
OPTIONAL_FILES["ingest_classification.yaml"] = ("the multi-body (assembly) import uses built-in default thresholds and its role "
                                                "proposals cannot cite ING-* rules until it is added")

# DFM / production planning (dfm_processes.yaml): without it the production plan endpoints answer DFM_RULES_MISSING
from .models import DfmProcessesFile
from .crossrefs import run_dfm_crossrefs
_MODEL_BY_KIND["dfm_processes"] = DfmProcessesFile
OPTIONAL_FILES["dfm_processes.yaml"] = "the DFM / production plan (DFM-* rules) cannot run until it is added"

# Roles, permission matrix, release sign-off policy, login limits (roles.yaml): without it the built-in defaults apply
from .roles import RolesFile, run_roles_crossrefs
_MODEL_BY_KIND["roles"] = RolesFile
OPTIONAL_FILES["roles.yaml"] = "the server uses the built-in default roles, release policy (REL-SOD-001) and login limits"

# Mould-ready geometry and moulding checks (moulding.yaml): without it the moulding endpoints answer MOULDING_RULES_MISSING
from .moulding_model import MouldingFile, run_moulding_crossrefs
_MODEL_BY_KIND["moulding"] = MouldingFile
OPTIONAL_FILES["moulding.yaml"] = "the moulding checks and tooling list (MLD-* rules) cannot run until it is added"

# Product variants from one source design (variants.yaml): without it the variant endpoints answer VARIANT_RULES_MISSING
from .variants_model import VariantsFile, run_variants_crossrefs
_MODEL_BY_KIND["variants"] = VariantsFile
OPTIONAL_FILES["variants.yaml"] = "product variants (VAR-* rules: variant sets, interface identity checks) cannot be created until it is added"

# Inspection and quality plan (quality.yaml): without it the quality endpoints answer QUALITY_RULES_MISSING
from .quality_model import QualityFile, run_quality_crossrefs
_MODEL_BY_KIND["quality"] = QualityFile
OPTIONAL_FILES["quality.yaml"] = "the inspection and quality plan (QLT-* rules: characteristics, stacks, sampling, control plan) cannot run until it is added"

# Assembly work instructions, torque / cure steps, jigs and fixtures (workinst.yaml): without it the endpoints answer WORKINST_RULES_MISSING
from .workinst import WorkInstFile, run_workinst_crossrefs
_MODEL_BY_KIND["workinst"] = WorkInstFile
OPTIONAL_FILES["workinst.yaml"] = "assembly work instructions, torque / cure steps and fixtures (WI-* rules) cannot be generated until it is added"

# Manufacturing technique catalogue (techniques.yaml) and the EPP moulded design method (epp.yaml), docs/TECHNIQUES.md:
# without them the technique endpoints answer TECHNIQUES_RULES_MISSING and the epp_moulded method fails with EPP_RULES_MISSING
from .techniques_model import EppFile, TechniquesFile, run_epp_crossrefs, run_techniques_crossrefs
_MODEL_BY_KIND["techniques"] = TechniquesFile
_MODEL_BY_KIND["epp"] = EppFile
OPTIONAL_FILES["techniques.yaml"] = "the manufacturing technique catalogue and suitability screening (TEC-* rules) cannot run until it is added"
OPTIONAL_FILES["epp.yaml"] = "the EPP moulded design method (EPP-* rules) cannot generate designs until it is added"

# CNC machining (cnc.yaml), docs/CNC.md: without it the CNC endpoints answer CNC_RULES_MISSING
from .cnc_model import CncFile, run_cnc_crossrefs
_MODEL_BY_KIND["cnc"] = CncFile
OPTIONAL_FILES["cnc.yaml"] = "the CNC machining analysis, nesting and machined-part estimates (CNC-* rules) cannot run until it is added"

# Change-request roadmap files (docs/CHANGE_REQUESTS_PLAN.md): all optional; an older rule-set snapshot without them still loads (with a
# warning) and the feature that needs one answers <FILE>_RULES_MISSING (409) through rules/cr_common.py instead of using a silent default.
from .connectors_model import ConnectorsFile, run_component_connector_crossrefs, run_connectors_crossrefs
from .payload_bays_model import PayloadBaysFile, run_payload_bays_crossrefs
from .payload_interfaces_model import PayloadInterfacesFile, run_payload_interfaces_crossrefs
from .changereq_model import ChangeReqFile, run_changereq_crossrefs
from .canopy_model import CanopyFile, run_canopy_crossrefs
from .fitcheck_model import FitCheckFile, run_fitcheck_crossrefs
_MODEL_BY_KIND.update({"connectors": ConnectorsFile, "payload_bays": PayloadBaysFile, "payload_interfaces": PayloadInterfacesFile,
                       "changereq": ChangeReqFile, "canopy": CanopyFile, "fitcheck": FitCheckFile})
OPTIONAL_FILES["connectors.yaml"] = "the connector catalogue (CON-* rules) and connector fit checks cannot run until it is added"
OPTIONAL_FILES["payload_bays.yaml"] = "the battery and payload bay rules (PBY-* rules) cannot run until it is added"
OPTIONAL_FILES["payload_interfaces.yaml"] = "swappable payload interfaces and the swap check (PIF-* rules) cannot run until it is added"
OPTIONAL_FILES["changereq.yaml"] = "change-request comparison, document staleness and carry-over (CHG-* rules) cannot run until it is added"
OPTIONAL_FILES["canopy.yaml"] = "the fuselage canopy generator and its checks (CNP-* rules) cannot run until it is added"
OPTIONAL_FILES["fitcheck.yaml"] = "the print-first fit check (FIT-* rules) cannot run until it is added"

# Supplier directory policy and BOM sourcing findings (sourcing.yaml, docs/SOURCING.md): without it the sourcing features answer SOURCING_RULES_MISSING
from .sourcing_model import SourcingFile
_MODEL_BY_KIND["sourcing"] = SourcingFile
OPTIONAL_FILES["sourcing.yaml"] = "the supplier directory policy and BOM sourcing findings (SRC-* rules) cannot run until it is added"
# Material library import / per-body assignment (roadmap item 7): optional; the import API answers MATERIAL_IMPORT_RULES_MISSING without it.
from .material_import_model import MaterialImportFile, run_material_import_crossrefs
_MODEL_BY_KIND["material_import"] = MaterialImportFile
OPTIONAL_FILES["material_import.yaml"] = "importing, releasing and assigning library materials (MAT-IMP-* rules) cannot run until it is added"
# Printable bay / canopy / fit-check generator (wave 3, docs/BAY_GENERATOR.md): optional; the generator answers BAY_GENERATOR_RULES_MISSING without it.
from .bay_generator_model import BayGeneratorFile, run_bay_generator_crossrefs
_MODEL_BY_KIND["bay_generator"] = BayGeneratorFile
OPTIONAL_FILES["bay_generator.yaml"] = "the printable bay, canopy and fit-check generator (BGN-* rules) cannot run until it is added"

# Wiring harness planning (harness.yaml, docs/HARNESS.md) and antenna / GPS keep-out zones (keepout.yaml, docs/KEEPOUT.md): optional; the features
# answer HARNESS_RULES_MISSING / KEEPOUT_RULES_MISSING without them.
from .harness_model import HarnessFile, run_harness_crossrefs
from .keepout_model import KeepoutFile, run_keepout_crossrefs
_MODEL_BY_KIND.update({"harness": HarnessFile, "keepout": KeepoutFile})
OPTIONAL_FILES["harness.yaml"] = "wiring harness planning (HAR-* rules: wire classes, voltage drop, routing, pinouts, harness BOM) cannot run until it is added"
OPTIONAL_FILES["keepout.yaml"] = "antenna / GPS keep-out zones and their overlap check (KOZ-* rules) cannot run until it is added"

# Motor / propeller / landing-gear mounts (mounts.yaml, docs/MOUNTS.md) and the parachute recovery bay + hatch (recovery.yaml, docs/RECOVERY.md):
# optional; the features answer MOUNTS_RULES_MISSING / RECOVERY_RULES_MISSING without them.
from .mounts_model import MountsFile, run_mounts_crossrefs
from .recovery_model import RecoveryFile, run_recovery_crossrefs
_MODEL_BY_KIND["mounts"] = MountsFile
_MODEL_BY_KIND["recovery"] = RecoveryFile
OPTIONAL_FILES["mounts.yaml"] = "the motor, propeller and landing-gear mount generator and prop-clearance check (MNT-* rules) cannot run until it is added"
OPTIONAL_FILES["recovery.yaml"] = "the parachute recovery bay, hatch and deployment-path check (RCV-* rules) cannot run until it is added"

# Remaining-scope rules (remaining.yaml, docs/REMAINING_SCOPE.md): linkage kinematics, living hinge, fuselage quick-release, mesh guard, snapshot parity
from .remaining_model import RemainingFile, run_remaining_crossrefs
_MODEL_BY_KIND["remaining"] = RemainingFile
OPTIONAL_FILES["remaining.yaml"] = "servo linkage checks, the living-hinge option, fuselage quick-release, the mesh sliver guard and snapshot parity (RMN-* rules) cannot run until it is added"

# Silicone-mould vacuum casting (vacuum_casting.yaml), docs/VACUUM_CASTING.md: without it the vacuum casting features answer
# VACUUM_CASTING_RULES_MISSING
from .vacuum_casting_model import VacuumCastingFile, run_vacuum_casting_crossrefs
_MODEL_BY_KIND["vacuum_casting"] = VacuumCastingFile
OPTIONAL_FILES["vacuum_casting.yaml"] = "the vacuum casting checks, silicone moulds and casting sheets (VCS-* rules) cannot run until it is added"

# Monthly quantity -> manufacturing technique per part class (monthly_quantity.yaml), docs/MONTHLY_QUANTITY.md: without it the
# quantity recommendation answers QUANTITY_RULES_MISSING and every technique choice works exactly as before
from .monthly_quantity_model import MonthlyQuantityFile, run_monthly_quantity_crossrefs
_MODEL_BY_KIND["monthly_quantity"] = MonthlyQuantityFile
OPTIONAL_FILES["monthly_quantity.yaml"] = "the monthly quantity recommendation of a process per part (QTY-* rules) cannot run until it is added"

# Wingtips and winglets (winglets.yaml), docs/WINGLETS.md: without it no tip can be generated (WINGLET_RULES_MISSING) and every wing
# design works exactly as before
from .winglets_model import WingletsFile
_MODEL_BY_KIND["winglets"] = WingletsFile
OPTIONAL_FILES["winglets.yaml"] = "generated wingtips and winglets (WGL-* rules: plain, blended, raked and the owner's winglet types) cannot be made until it is added"

_SCHEMA_CACHE: dict[str, SchemaSet] = {}


def schema_set(schema_dir: Path) -> SchemaSet:
    key = str(Path(schema_dir).resolve())
    if key not in _SCHEMA_CACHE:
        _SCHEMA_CACHE[key] = SchemaSet(Path(schema_dir))
    return _SCHEMA_CACHE[key]


def read_texts(rules_dir: Path) -> dict[str, str]:
    rules_dir = Path(rules_dir)
    texts: dict[str, str] = {}
    for p in sorted(rules_dir.rglob("*.yaml")):
        rel = p.relative_to(rules_dir).as_posix()
        if kind_of(rel):
            texts[rel] = p.read_text(encoding="utf-8")
    return texts


def _rule_id_at(data: Any, path: list) -> str | None:
    """Nearest enclosing rule_id for an error path (so errors name the rule that produced them)."""
    node, found = data, None
    try:
        if isinstance(node, dict) and "rule_id" in node:
            found = node["rule_id"]
        for key in path:
            node = node[key]
            if isinstance(node, dict) and isinstance(node.get("rule_id"), str):
                found = node["rule_id"]
    except (KeyError, IndexError, TypeError):
        pass
    return found


def _validate_one(rel: str, text: str, schemas: SchemaSet):
    """Return (data, model_or_None, issues) for a single file."""
    issues: list[ValidationIssue] = []
    kind = kind_of(rel)
    if kind is None:
        return None, None, [ValidationIssue(rel, "", "not a recognised rule file name", "yaml")]
    try:
        data, tree = parse(text)
    except YamlSyntaxError as e:
        return None, None, [ValidationIssue(rel, "", f"YAML syntax error: {e.message}", "yaml", line=e.line)]
    if not isinstance(data, dict):
        return data, None, [ValidationIssue(rel, "", "top level of the file must be a mapping", "yaml", line=1)]

    # --- JSON Schema (primary contract; exact field + error)
    schema_errors = sorted(schemas.validator(kind).iter_errors(data), key=lambda e: list(e.absolute_path))
    for e in schema_errors:
        path = list(e.absolute_path)
        msg = e.message
        if e.validator == "required":
            msg = msg  # "'x' is a required property" -> path is the parent object
        elif e.validator == "additionalProperties":
            msg = msg.replace("were unexpected", "is not allowed").replace("was unexpected", "is not allowed")
        issues.append(ValidationIssue(rel, format_path(path), _short(msg), "schema",
                                      line=line_of(tree, path), rule_id=_rule_id_at(data, path)))
    if schema_errors:
        return data, None, issues

    # --- Pydantic (typed model + cross-field rules)
    try:
        model = _MODEL_BY_KIND[kind].model_validate(data)
    except ValidationError as e:
        for d in e.errors():
            path = list(d["loc"])
            issues.append(ValidationIssue(rel, format_path(path), d["msg"].removeprefix("Value error, "), "model",
                                          line=line_of(tree, path), rule_id=_rule_id_at(data, path)))
        return data, None, issues
    return data, model, issues


def _line_for_path(tree, path: str):
    if tree is None:
        return None
    toks: list = []
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        toks.append(int(part[1:-1]) if part.startswith("[") else part)
    return line_of(tree, toks)


def _short(msg: str) -> str:
    return msg if len(msg) <= 300 else msg[:297] + "..."


def validate_texts(texts: dict[str, str], schema_dir: Path) -> tuple[RuleSet | None, list[ValidationIssue]]:
    """Validate a complete set of rule texts. Returns (RuleSet or None, issues incl. warnings)."""
    schemas = schema_set(schema_dir)
    issues: list[ValidationIssue] = []
    data: dict[str, Any] = {}
    models: dict[str, Any] = {}

    for req in REQUIRED_FILES:
        if req not in texts:
            issues.append(ValidationIssue(req, "", "required rule file is missing", "yaml"))
    for opt, effect in OPTIONAL_FILES.items():
        if opt not in texts:
            issues.append(ValidationIssue(opt, "", f"optional rule file is missing: {effect}. Copy it from the shipped "
                                          "config/rules folder and adapt the values.", "yaml", severity="WARNING"))
    for rel in sorted(texts):
        d, m, iss = _validate_one(rel, texts[rel], schemas)
        issues += iss
        if d is not None:
            data[rel] = d
        if m is not None:
            models[rel] = m

    comps = {m.component.id: (rel, m) for rel, m in models.items() if kind_of(rel) == "component"}
    issues += run_crossref_checks(
        data, models.get("materials.yaml"), models.get("processes.yaml"), models.get("structure.yaml"),
        models.get("joints.yaml"), models.get("mass_budget.yaml"), models.get("airworthiness_checks.yaml"), comps, models.get("printers.yaml"),
        models.get("balance.yaml"))
    issues += run_ingest_crossrefs(models.get("ingest_classification.yaml"), models.get("airworthiness_checks.yaml"))
    issues += run_dfm_crossrefs(models.get("dfm_processes.yaml"), models.get("materials.yaml"))
    issues += run_roles_crossrefs(models.get("roles.yaml"))
    issues += run_moulding_crossrefs(models.get("moulding.yaml"), models.get("materials.yaml"), models.get("dfm_processes.yaml"))
    issues += run_variants_crossrefs(models.get("variants.yaml"), models.get("materials.yaml"), models.get("dfm_processes.yaml"), models.get("printers.yaml"))
    issues += run_workinst_crossrefs(models.get("workinst.yaml"), models.get("joints.yaml"), models.get("airworthiness_checks.yaml"), models.get("balance.yaml"),
                                     models.get("epp.yaml"))
    issues += run_quality_crossrefs(models.get("quality.yaml"), models.get("dfm_processes.yaml"), models.get("airworthiness_checks.yaml"))
    issues += run_techniques_crossrefs(models.get("techniques.yaml"), models.get("materials.yaml"), models.get("dfm_processes.yaml"))
    issues += run_epp_crossrefs(models.get("epp.yaml"), models.get("materials.yaml"), models.get("structure.yaml"), models.get("moulding.yaml"),
                                models.get("dfm_processes.yaml"), models.get("joints.yaml"))
    issues += run_cnc_crossrefs(models.get("cnc.yaml"), models.get("materials.yaml"), models.get("dfm_processes.yaml"), models.get("workinst.yaml"))
    issues += run_connectors_crossrefs(models.get("connectors.yaml"))
    issues += run_payload_interfaces_crossrefs(models.get("payload_interfaces.yaml"), models.get("connectors.yaml"), models.get("joints.yaml"))
    issues += run_component_connector_crossrefs(comps, models.get("connectors.yaml"), models.get("payload_interfaces.yaml"))
    issues += run_payload_bays_crossrefs(models.get("payload_bays.yaml"), models.get("joints.yaml"), models.get("roles.yaml"), comps)
    issues += run_changereq_crossrefs(models.get("changereq.yaml"), models.get("roles.yaml"))
    issues += run_canopy_crossrefs(models.get("canopy.yaml"), models.get("joints.yaml"), models.get("roles.yaml"), models.get("payload_bays.yaml"))
    issues += run_fitcheck_crossrefs(models.get("fitcheck.yaml"), models.get("processes.yaml"), models.get("printers.yaml"), models.get("materials.yaml"),
                                     models.get("roles.yaml"))

    issues += run_material_import_crossrefs(models.get("material_import.yaml"), models.get("materials.yaml"))
    issues += run_bay_generator_crossrefs(models.get("bay_generator.yaml"), models.get("joints.yaml"), models.get("processes.yaml"), models.get("roles.yaml"))
    issues += run_harness_crossrefs(models.get("harness.yaml"), models.get("roles.yaml"), models.get("connectors.yaml"))
    issues += run_keepout_crossrefs(models.get("keepout.yaml"), models.get("materials.yaml"), models.get("roles.yaml"), comps, models.get("payload_bays.yaml"))
    issues += run_mounts_crossrefs(models.get("mounts.yaml"), models.get("materials.yaml"), models.get("printers.yaml"), models.get("roles.yaml"))
    issues += run_recovery_crossrefs(models.get("recovery.yaml"), models.get("materials.yaml"), models.get("printers.yaml"), models.get("joints.yaml"),
                                     models.get("roles.yaml"), models.get("canopy.yaml"))
    issues += run_remaining_crossrefs(models.get("remaining.yaml"), models.get("materials.yaml"), models.get("joints.yaml"))
    issues += run_vacuum_casting_crossrefs(models.get("vacuum_casting.yaml"), models.get("materials.yaml"), models.get("printers.yaml"),
                                           models.get("joints.yaml"))
    issues += run_monthly_quantity_crossrefs(models.get("monthly_quantity.yaml"), models.get("techniques.yaml"), models.get("variants.yaml"))

    # attach line numbers to cross-file issues (they only know a field path)
    trees = {}
    for rel in texts:
        try:
            trees[rel] = parse(texts[rel])[1]
        except YamlSyntaxError:
            pass
    issues = [replace(i, line=_line_for_path(trees.get(i.file), i.path)) if i.line is None and i.path else i
              for i in issues]

    # meta.file must match the file name for single-file kinds
    for rel, mdl in models.items():
        if kind_of(rel) != "component" and mdl.meta.file != rel.removesuffix(".yaml"):
            issues.append(ValidationIssue(rel, "meta.file", f"meta.file '{mdl.meta.file}' must equal "
                                          f"'{rel.removesuffix('.yaml')}'", "model"))

    if any(i.severity == "ERROR" for i in issues):
        return None, issues

    placeholders = tuple(sorted(rel for rel, m in models.items() if m.meta.status == "PLACEHOLDER"))
    for rel in placeholders:
        issues.append(ValidationIssue(rel, "meta.status", "values are PLACEHOLDER examples, not approved "
                                      "engineering data", "model", severity="WARNING"))
    index = {}
    for rel, path, node in collect_rules(data):
        index[node["rule_id"]] = RuleRef(node["rule_id"], node["version"], rel, path)
    rs = RuleSet(
        ruleset_id=compute_ruleset_id(data),
        file_versions={rel: m.meta.file_version for rel, m in sorted(models.items())},
        placeholder_files=placeholders,
        data=data, texts=dict(texts),
        materials=models["materials.yaml"], processes=models["processes.yaml"],
        structure=models["structure.yaml"], joints=models["joints.yaml"],
        mass_budget=models["mass_budget.yaml"], checks=models["airworthiness_checks.yaml"],
        printers=models["printers.yaml"],
        balance=models.get("balance.yaml"),
        ingest_classification=models.get("ingest_classification.yaml"),
        dfm=models.get("dfm_processes.yaml"),
        roles=models.get("roles.yaml"),
        moulding=models.get("moulding.yaml"),
        variants=models.get("variants.yaml"),
        workinst=models.get("workinst.yaml"),
        quality=models.get("quality.yaml"),
        techniques=models.get("techniques.yaml"),
        epp=models.get("epp.yaml"),
        cnc=models.get("cnc.yaml"),
        connectors=models.get("connectors.yaml"),
        payload_bays=models.get("payload_bays.yaml"),
        payload_interfaces=models.get("payload_interfaces.yaml"),
        changereq=models.get("changereq.yaml"),
        canopy=models.get("canopy.yaml"),
        fitcheck=models.get("fitcheck.yaml"),
        sourcing=models.get("sourcing.yaml"),
        material_import=models.get("material_import.yaml"),
        bay_generator=models.get("bay_generator.yaml"),
        harness=models.get("harness.yaml"),
        keepout=models.get("keepout.yaml"),
        mounts=models.get("mounts.yaml"),
        recovery=models.get("recovery.yaml"),
        remaining=models.get("remaining.yaml"),
        vacuum_casting=models.get("vacuum_casting.yaml"),
        monthly_quantity=models.get("monthly_quantity.yaml"),
        winglets=models.get("winglets.yaml"),
        components={cid: cf for cid, (_, cf) in comps.items()},
        rule_index=index,
        warnings=tuple(i for i in issues if i.severity == "WARNING"),
    )
    return rs, issues


def load_ruleset(rules_dir: Path, schema_dir: Path) -> RuleSet:
    """Load and validate a rules directory. Raises RuleValidationError listing every problem."""
    rs, issues = validate_texts(read_texts(rules_dir), schema_dir)
    if rs is None:
        raise RuleValidationError(issues)
    return rs
