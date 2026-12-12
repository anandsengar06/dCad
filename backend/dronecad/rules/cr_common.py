"""Shared pieces of the change-request rule files (connectors, payload bays, payload interfaces, change requests, canopy,
fit check): the PLACEHOLDER-or-number type, the coded error for a missing optional file, and the access helpers that
later features call so that a rule set without one of the files fails loudly (409) instead of using a silent default.

Everything the engineers have not released is marked with the literal string ``PLACEHOLDER`` (never a made-up datasheet
number) and ``verified: false`` where a source exists but no engineer has opened it.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional, Union

from pydantic import Field

PLACEHOLDER = "PLACEHOLDER"
Ph = Literal["PLACEHOLDER"]
# a positive number, or the explicit PLACEHOLDER marker (value unknown / not yet released)
PosNum = Annotated[float, Field(gt=0, le=1_000_000_000)]
PosNumOrPh = Union[PosNum, Ph]
NonNegNum = Annotated[float, Field(ge=0, le=1_000_000_000)]
NonNegNumOrPh = Union[NonNegNum, Ph]
Text = Annotated[str, Field(min_length=1, max_length=500)]
ShortText = Annotated[str, Field(min_length=1, max_length=120)]


def is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class CrRuleError(Exception):
    """A change-request feature cannot run. Always actionable: code + message + hint (+ HTTP status for the API layer)."""

    def __init__(self, code: str, message: str, hint: str = "", status: int = 409):
        super().__init__(message)
        self.code, self.message, self.hint, self.status = code, message, hint, status

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}


_FILES = {
    "connectors": ("CONNECTORS_RULES_MISSING", "connectors.yaml", "the connector catalogue (CON-* rules)"),
    "payload_bays": ("PAYLOAD_BAYS_RULES_MISSING", "payload_bays.yaml", "the battery / payload bay rules (PBY-* rules)"),
    "payload_interfaces": ("PAYLOAD_INTERFACES_RULES_MISSING", "payload_interfaces.yaml", "the swappable payload interfaces (PIF-* rules)"),
    "changereq": ("CHANGEREQ_RULES_MISSING", "changereq.yaml", "the change-request comparison rules (CHG-* rules)"),
    "canopy": ("CANOPY_RULES_MISSING", "canopy.yaml", "the fuselage canopy rules (CNP-* rules)"),
    "fitcheck": ("FITCHECK_RULES_MISSING", "fitcheck.yaml", "the print-first fit-check rules (FIT-* rules)"),
    "sourcing": ("SOURCING_RULES_MISSING", "sourcing.yaml", "the supplier directory policy and BOM sourcing findings (SRC-* rules)"),
    "vacuum_casting": ("VACUUM_CASTING_RULES_MISSING", "vacuum_casting.yaml", "the vacuum casting rules (VCS-* rules)"),
    "material_import": ("MATERIAL_IMPORT_RULES_MISSING", "material_import.yaml", "the material library import and assignment rules (MAT-IMP-* rules)"),
    "bay_generator": ("BAY_GENERATOR_RULES_MISSING", "bay_generator.yaml", "the printable bay, canopy and fit-check generator rules (BGN-* rules)"),
    "harness": ("HARNESS_RULES_MISSING", "harness.yaml", "the wiring harness planning rules (HAR-* rules)"),
    "keepout": ("KEEPOUT_RULES_MISSING", "keepout.yaml", "the antenna / GPS keep-out zone rules (KOZ-* rules)"),
    "mounts": ("MOUNTS_RULES_MISSING", "mounts.yaml", "the motor, propeller and landing-gear mount rules (MNT-* rules)"),
    "recovery": ("RECOVERY_RULES_MISSING", "recovery.yaml", "the parachute recovery bay and hatch rules (RCV-* rules)"),
    "monthly_quantity": ("QUANTITY_RULES_MISSING", "monthly_quantity.yaml", "the monthly quantity -> process rules (QTY-* rules)"),
    "winglets": ("WINGLET_RULES_MISSING", "winglets.yaml", "the wingtip and winglet rules (WGL-* rules)"),
}


def require_rules(rs, kind: str):
    """Return the typed rule file `kind` of rule set `rs` or raise `<KIND>_RULES_MISSING` (409). Never a silent default."""
    code, fname, what = _FILES[kind]
    f = getattr(rs, kind, None)
    if f is None:
        raise CrRuleError(code, f"Rule set {rs.ruleset_id} has no {fname}, so {what} cannot be used.",
                          f"Add config/rules/{fname} (a shipped placeholder copy exists) through the rule approval flow.")
    return f


def require_connectors(rs):
    return require_rules(rs, "connectors")


def require_payload_bays(rs):
    return require_rules(rs, "payload_bays")


def require_payload_interfaces(rs):
    return require_rules(rs, "payload_interfaces")


def require_changereq(rs):
    return require_rules(rs, "changereq")


def require_canopy(rs):
    return require_rules(rs, "canopy")


def require_fitcheck(rs):
    return require_rules(rs, "fitcheck")


def require_bay_generator(rs):
    return require_rules(rs, "bay_generator")


def require_sourcing(rs):
    return require_rules(rs, "sourcing")


def require_mounts(rs):
    return require_rules(rs, "mounts")


def require_recovery(rs):
    return require_rules(rs, "recovery")


def connector_footprint(rs, connector_id: str) -> dict:
    """Housing and panel cut-out of a catalogue connector for the fit-check gauge and the bay pocket.

    Refuses with CONNECTOR_FOOTPRINT_MISSING (409) while any housing value is the PLACEHOLDER marker or null: a footprint is never
    guessed. Unknown ids answer CONNECTOR_UNKNOWN (404-style, status 422)."""
    cf = require_connectors(rs)
    c = cf.connector(connector_id)
    if c is None:
        raise CrRuleError("CONNECTOR_UNKNOWN", f"Connector '{connector_id}' is not in connectors.yaml.",
                          "Use an id from GET connectors (the catalogue) or add the connector to connectors.yaml.", status=422)
    if not c.footprint_known:
        raise CrRuleError("CONNECTOR_FOOTPRINT_MISSING",
                          f"Connector '{connector_id}' ({c.rule_id}) has no measured housing size: housing_mm is {c.housing_mm}.",
                          "Measure the connector (or take the manufacturer drawing for the exact part number), enter housing_mm and "
                          "panel_cutout_mm in connectors.yaml through the rule approval flow, then repeat. The app never prints a made-up size.")
    return {"connector_id": c.id, "rule_id": c.rule_id, "housing_mm": list(c.housing_mm),
            "panel_cutout_mm": list(c.panel_cutout_mm) if c.panel_cutout_mm and all(is_number(x) for x in c.panel_cutout_mm) else None,
            "verified": c.verified}
