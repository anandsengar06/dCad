from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from .models import (BalanceFile, ChecksFile, ComponentFile, JointsFile, MassBudgetFile, MaterialsFile,
                     PrintersFile, ProcessesFile, StructureFile)


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


@dataclass(frozen=True)
class RuleRef:
    """Where a rule lives. Every generated feature stores the rule_id (+version) that produced it."""
    rule_id: str
    version: int
    file: str
    path: str


@dataclass(frozen=True)
class RuleSet:
    """An immutable, fully validated set of company design rules."""
    ruleset_id: str                          # content hash of the parsed data, e.g. "rs-3fa9c1d20b44"
    file_versions: dict[str, str]            # relpath -> meta.file_version
    placeholder_files: tuple[str, ...]       # files still marked PLACEHOLDER
    data: dict[str, Any]                     # relpath -> plain parsed data (for diff/snapshot)
    texts: dict[str, str]                    # relpath -> original YAML text (for snapshot/export)
    materials: MaterialsFile
    processes: ProcessesFile
    structure: StructureFile
    joints: JointsFile
    mass_budget: MassBudgetFile
    checks: ChecksFile
    printers: PrintersFile
    components: dict[str, ComponentFile]     # component id -> file
    rule_index: dict[str, RuleRef] = field(default_factory=dict)
    warnings: tuple[Any, ...] = ()
    balance: BalanceFile | None = None       # optional file; None = the balance (CG) check cannot run with this set
    ingest_classification: Any = None        # optional IngestClassificationFile; None = assembly import uses built-in defaults
    dfm: Any = None                          # optional DfmProcessesFile (dfm_processes.yaml); None = no production plan
    roles: Any = None                        # optional RolesFile (roles.yaml); None = built-in default roles/release policy
    moulding: Any = None                     # optional MouldingFile (moulding.yaml); None = no moulding checks / tooling list
    variants: Any = None                     # optional VariantsFile (variants.yaml); None = no variant sets
    quality: Any = None                      # optional QualityFile (quality.yaml); None = no inspection / quality plan
    workinst: Any = None                     # optional WorkInstFile (workinst.yaml); None = no work instructions / fixtures
    techniques: Any = None                   # optional TechniquesFile (techniques.yaml); None = no technique catalogue / selector
    epp: Any = None                          # optional EppFile (epp.yaml); None = the epp_moulded design method cannot run
    cnc: Any = None                          # optional CncFile (cnc.yaml); None = no CNC machining analysis / nesting
    connectors: Any = None                   # optional ConnectorsFile (connectors.yaml); None = CONNECTORS_RULES_MISSING
    payload_bays: Any = None                 # optional PayloadBaysFile (payload_bays.yaml); None = PAYLOAD_BAYS_RULES_MISSING
    payload_interfaces: Any = None           # optional PayloadInterfacesFile; None = PAYLOAD_INTERFACES_RULES_MISSING
    changereq: Any = None                    # optional ChangeReqFile (changereq.yaml); None = CHANGEREQ_RULES_MISSING
    canopy: Any = None                       # optional CanopyFile (canopy.yaml); None = CANOPY_RULES_MISSING
    fitcheck: Any = None                     # optional FitCheckFile (fitcheck.yaml); None = FITCHECK_RULES_MISSING
    sourcing: Any = None                     # optional SourcingFile (sourcing.yaml); None = SOURCING_RULES_MISSING
    vacuum_casting: Any = None               # optional VacuumCastingFile (vacuum_casting.yaml); None = VACUUM_CASTING_RULES_MISSING
    material_import: Any = None              # optional MaterialImportFile (material_import.yaml); None = MATERIAL_IMPORT_RULES_MISSING
    bay_generator: Any = None                # optional BayGeneratorFile (bay_generator.yaml); None = BAY_GENERATOR_RULES_MISSING
    harness: Any = None                      # optional HarnessFile (harness.yaml); None = HARNESS_RULES_MISSING
    keepout: Any = None                      # optional KeepoutFile (keepout.yaml); None = KEEPOUT_RULES_MISSING
    mounts: Any = None                       # optional MountsFile (mounts.yaml); None = MOUNTS_RULES_MISSING
    recovery: Any = None                     # optional RecoveryFile (recovery.yaml); None = RECOVERY_RULES_MISSING
    remaining: Any = None                    # optional RemainingFile (remaining.yaml); None = REMAINING_RULES_MISSING
    monthly_quantity: Any = None             # optional MonthlyQuantityFile (monthly_quantity.yaml); None = QUANTITY_RULES_MISSING
    winglets: Any = None                     # optional WingletsFile (winglets.yaml); None = WINGLET_RULES_MISSING

    # ---- convenience lookups (typed) ----
    def material(self, mid: str):
        return next(m for m in self.materials.materials if m.id == mid)

    def process(self, name: str):
        return next(p for p in self.processes.processes if p.process == name)

    def fastener(self, fid: str):
        return next(f for f in self.joints.fastener_library if f.id == fid)

    def printer(self, pid: str | None = None):
        pid = pid or self.printers.default_printer
        return next(p for p in self.printers.printers if p.id == pid)

    def component(self, cid: str):
        return self.components[cid].component

    def connector(self, cid: str):
        """A catalogue connector by id, or None (also None when connectors.yaml is absent: use cr_common.require_connectors to fail loudly)."""
        return self.connectors.connector(cid) if self.connectors is not None else None

    @property
    def is_released(self) -> bool:
        return not self.placeholder_files

    def trace(self, rule_id: str) -> RuleRef:
        """Resolve a rule_id recorded on a generated feature back to its source."""
        return self.rule_index[rule_id]

    def summary(self) -> dict:
        return {"ruleset_id": self.ruleset_id, "file_versions": self.file_versions,
                "placeholder_files": list(self.placeholder_files), "rule_count": len(self.rule_index)}


def compute_ruleset_id(data: dict[str, Any]) -> str:
    h = hashlib.sha256(canonical_json(data).encode()).hexdigest()
    return "rs-" + h[:12]


def collect_rules(data: dict[str, Any]) -> list[tuple[str, str, dict]]:
    """Find every mapping that has a rule_id: returns (relpath, path, node)."""
    found: list[tuple[str, str, dict]] = []

    def walk(rel: str, node: Any, path: str):
        if isinstance(node, dict):
            if "rule_id" in node:
                found.append((rel, path, node))
            for k, v in node.items():
                walk(rel, v, f"{path}.{k}" if path else k)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(rel, v, f"{path}[{i}]")

    for rel in sorted(data):
        walk(rel, data[rel], "")
    return found
