"""Load the YAML-written JSON Schemas from /config/schemas into a `referencing` registry."""
from __future__ import annotations

from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from .yamlio import parse

# rule file (relative path) -> schema file stem. components/*.yaml share one schema.
KIND_BY_FILE = {
    "materials.yaml": "materials",
    "processes.yaml": "processes",
    "structure.yaml": "structure",
    "joints.yaml": "joints",
    "mass_budget.yaml": "mass_budget",
    "printers.yaml": "printers",
    "airworthiness_checks.yaml": "airworthiness_checks",
    "balance.yaml": "balance",          # optional: without it the balance (CG) check cannot run; validation warns
    "ingest_classification.yaml": "ingest_classification",   # optional: assembly import thresholds (built-in defaults without it)
    "dfm_processes.yaml": "dfm_processes",   # optional: DFM / production plan (cannot run without it; validation warns)
    "roles.yaml": "roles",              # optional: roles/permissions/release policy (built-in defaults without it)
    "moulding.yaml": "moulding",        # optional: mould-ready geometry / moulding checks (cannot run without it)
    "variants.yaml": "variants",        # optional: product variants (variant sets cannot be created without it)
    "quality.yaml": "quality",          # optional: inspection and quality plan (cannot run without it; validation warns)
    "workinst.yaml": "workinst",        # optional: assembly work instructions, torque / cure steps, fixtures (cannot run without it)
    "techniques.yaml": "techniques",    # optional: manufacturing technique catalogue and suitability screening (cannot run without it)
    "epp.yaml": "epp",                  # optional: EPP moulded design method rules (the epp_moulded method cannot run without it)
    "cnc.yaml": "cnc",                  # optional: CNC machining rules (the CNC analysis / nesting cannot run without it)
    # change-request roadmap (docs/CHANGE_REQUESTS_PLAN.md); every file optional, the feature answers *_RULES_MISSING without it
    "connectors.yaml": "connectors",    # optional: connector catalogue (CON-*)
    "payload_bays.yaml": "payload_bays",   # optional: battery / payload bay rules (PBY-*)
    "payload_interfaces.yaml": "payload_interfaces",   # optional: swappable payload interfaces (PIF-*)
    "changereq.yaml": "changereq",      # optional: change-request comparison rules (CHG-*)
    "canopy.yaml": "canopy",            # optional: fuselage canopy rules (CNP-*)
    "fitcheck.yaml": "fitcheck",        # optional: print-first fit-check rules (FIT-*)
    "sourcing.yaml": "sourcing",        # optional: supplier directory policy and BOM sourcing findings (SRC-*)
    "material_import.yaml": "material_import",   # optional: material library import / release / assignment rules (MAT-IMP-*)
    "bay_generator.yaml": "bay_generator",   # optional: printable bay / canopy / fit-check generator rules (BGN-*)
    "harness.yaml": "harness",          # optional: wiring harness planning rules (HAR-*)
    "keepout.yaml": "keepout",          # optional: antenna / GPS keep-out zone rules (KOZ-*)
    "mounts.yaml": "mounts",             # optional: motor / propeller / landing-gear mount rules (MNT-*)
    "recovery.yaml": "recovery",         # optional: parachute recovery bay + hatch rules (RCV-*)
    "remaining.yaml": "remaining",      # optional: remaining-scope rules (RMN-*): linkage, living hinge, fuselage quick-release, mesh guard, snapshot parity
    "vacuum_casting.yaml": "vacuum_casting",   # optional: silicone-mould vacuum casting rules (VCS-*)
    "monthly_quantity.yaml": "monthly_quantity",   # optional: monthly quantity -> technique per part class (QTY-*)
    "winglets.yaml": "winglets",        # optional: wingtips and winglets (WGL-*): built-in tips, owner winglet types, STEP upload checks
}
COMPONENT_KIND = "component"


def kind_of(relpath: str) -> str | None:
    if relpath in KIND_BY_FILE:
        return KIND_BY_FILE[relpath]
    if relpath.startswith("components/") and relpath.endswith(".yaml") and relpath.count("/") == 1:
        return COMPONENT_KIND
    return None


class SchemaSet:
    def __init__(self, schema_dir: Path):
        self.dir = Path(schema_dir)
        self.schemas: dict[str, dict] = {}
        resources = []
        for p in sorted(self.dir.glob("*.schema.yaml")):
            data, _ = parse(p.read_text(encoding="utf-8"))
            stem = p.name.removesuffix(".schema.yaml")
            self.schemas[stem] = data
            resources.append((data["$id"], Resource.from_contents(data, default_specification=DRAFT202012)))
        self.registry = Registry().with_resources(resources)

    def validator(self, kind: str) -> Draft202012Validator:
        return Draft202012Validator(self.schemas[kind], registry=self.registry)

    def check_all_schemas(self) -> list[str]:
        """Return meta-schema errors for the schemas themselves (should be empty)."""
        errs = []
        for name, s in self.schemas.items():
            try:
                Draft202012Validator.check_schema(s)
            except Exception as e:  # noqa: BLE001
                errs.append(f"{name}.schema.yaml: {e}")
        return errs
