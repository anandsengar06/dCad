"""connectors.yaml: connector catalogue (CON-* rules, docs/CONNECTORS_RESEARCH.md section 6).

A connector is a catalogue item with the fields the app needs for fit checks and for the metadata shown to engineers. DroneCAD
does not analyse current, heat, arcing, EMI, vibration or ingress: ratings are metadata and flags. Every number is either a figure
copied from the cited source (with `source_url`, `source_kind` and `verified: false` until an engineer opened the datasheet) or the
explicit string PLACEHOLDER. A connector whose housing is not fully known has `footprint_known == False` and every feature that
needs the footprint refuses with CONNECTOR_FOOTPRINT_MISSING (see `cr_common.connector_footprint`).

Optional file: without it the connector features answer CONNECTORS_RULES_MISSING (409) and validation warns.
"""
from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Optional

from pydantic import Field, model_validator

from .cr_common import Ph, PosNum, PosNumOrPh, Text, is_number
from .errors import ValidationIssue
from .models import Ident, Meta, Rule, Strict

ConnectorUse = Literal["battery_power", "payload_power", "payload_data", "payload_power_data"]
CONNECTOR_USES: tuple[str, ...] = ("battery_power", "payload_power", "payload_data", "payload_power_data")
Locking = Literal["none", "friction", "latch", "screw", "bayonet", "ratchet"]
SourceKind = Literal["mfr_datasheet", "mfr_datasheet_copy", "distributor", "retail", "measured", "placeholder"]
MassBasis = Literal["per_half", "mated_pair", "unknown"]
HousingBasis = Literal["unmated", "mated", "per_half", "unknown"]
# which catalogue `use` values satisfy a role asked by a component or an interface slot
ROLE_USES: dict[str, tuple[str, ...]] = {
    "power": ("payload_power", "payload_power_data"),
    "data": ("payload_data", "payload_power_data"),
    "power_data": ("payload_power_data",),
}
BATTERY_ROLE_USES: dict[str, tuple[str, ...]] = {"power": ("battery_power",), "data": ("payload_data", "payload_power_data")}
# sources that may carry `verified: true` (an engineer compared the number with the datasheet or a measured sample)
VERIFIABLE_KINDS = ("mfr_datasheet", "measured")


class Connector(Rule):
    id: Ident
    family: Annotated[str, Field(min_length=1, max_length=80)]
    part_family_name: Annotated[str, Field(min_length=1, max_length=120)]
    use: ConnectorUse
    current_rating_a: PosNumOrPh                       # continuous, as published by the cited source (PLACEHOLDER = unknown)
    peak_current_a: Optional[PosNum] = None            # momentary, as published
    voltage_rating_v: PosNumOrPh
    contact_resistance_mohm: Optional[PosNum] = None
    contacts_count: Optional[Annotated[int, Field(ge=1, le=1000)]] = None
    housing_mm: Optional[Annotated[list[PosNumOrPh], Field(min_length=3, max_length=3)]] = None       # [length, width, height]
    housing_basis: Optional[HousingBasis] = None       # which state the housing size describes
    panel_cutout_mm: Optional[Annotated[list[PosNumOrPh], Field(min_length=2, max_length=2)]] = None  # [width, height]
    mass_g: Optional[PosNumOrPh] = None
    mass_basis: Optional[MassBasis] = None
    mating_cycles_count: Optional[Annotated[int, Field(ge=1, le=100_000_000)]] = None
    locking: Locking
    blind_mate: bool
    blind_mate_float_mm: Optional[Annotated[list[PosNumOrPh], Field(min_length=2, max_length=2)]] = None   # [x, y] float
    anti_spark: bool
    ip_rating: Optional[Annotated[str, Field(pattern=r"^(PLACEHOLDER|IP[0-9X][0-9XK]{0,3})$")]] = None
    menu_default: bool = False                         # offered in the default menu of its use case (research section 7)
    rating_conflict: bool = False                      # sources disagree on the rating: read the datasheet (see notes)
    source_url: Annotated[str, Field(min_length=1, max_length=500)]
    extra_source_urls: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(default_factory=list)
    source_kind: SourceKind
    verified: bool
    notes: Text

    @property
    def footprint_known(self) -> bool:
        """True only when all three housing dimensions are real numbers (the gauge / pocket can be generated)."""
        return self.housing_mm is not None and all(is_number(x) for x in self.housing_mm)

    @property
    def rating_known(self) -> bool:
        return is_number(self.current_rating_a)

    @model_validator(mode="after")
    def _check(self):
        if self.blind_mate_float_mm is not None and not self.blind_mate:
            raise ValueError("blind_mate_float_mm only applies to a blind_mate connector")
        if self.peak_current_a is not None and is_number(self.current_rating_a) and self.peak_current_a < self.current_rating_a:
            raise ValueError("peak_current_a must be >= current_rating_a")
        if self.verified and self.source_kind not in VERIFIABLE_KINDS:
            raise ValueError(f"verified: true needs source_kind mfr_datasheet or measured, not '{self.source_kind}'")
        if self.source_kind in ("mfr_datasheet", "mfr_datasheet_copy", "distributor", "retail") and not self.source_url.startswith(("http://", "https://")):
            raise ValueError(f"source_kind '{self.source_kind}' needs an http(s) source_url, not '{self.source_url}'")
        if self.rating_conflict and len(self.notes) < 20:
            raise ValueError("rating_conflict: true needs notes that state the conflicting figures")
        if len(set(self.extra_source_urls)) != len(self.extra_source_urls):
            raise ValueError("extra_source_urls must be unique")
        return self


class ConnectorsFile(Strict):
    meta: Meta
    connectors: Annotated[list[Connector], Field(min_length=1)]

    def connector(self, cid: str) -> Optional[Connector]:
        return next((c for c in self.connectors if c.id == cid), None)

    def by_use(self, use: str) -> list[Connector]:
        return [c for c in self.connectors if c.use == use]


def run_connectors_crossrefs(cf: ConnectorsFile | None) -> list[ValidationIssue]:
    """Unique ids, and one WARNING per unverified connector / unknown footprint / unknown rating (the finding source the reports cite)."""
    out: list[ValidationIssue] = []
    if cf is None:
        return out
    F = "connectors.yaml"

    def err(path: str, msg: str, rule_id: str | None = None, sev: str = "ERROR"):
        out.append(ValidationIssue(file=F, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id))

    for k, v in Counter(c.id for c in cf.connectors).items():
        if v > 1:
            err("connectors", f"connector id '{k}' is defined {v} times")
    for i, c in enumerate(cf.connectors):
        if not c.verified:
            err(f"connectors[{i}].verified", f"connector '{c.id}' is NOT verified: its numbers come from {c.source_kind} ({c.source_url}) "
                "and no engineer has compared them with the datasheet or a measured sample; any report that uses it must say so", c.rule_id, "WARNING")
        if not c.footprint_known:
            err(f"connectors[{i}].housing_mm", f"connector '{c.id}' has no complete housing size (CONNECTOR_FOOTPRINT_MISSING): fit-check gauges, "
                "bay pockets and panel cut-outs cannot be generated for it until it is measured or taken from the drawing", c.rule_id, "WARNING")
        if not c.rating_known:
            err(f"connectors[{i}].current_rating_a", f"connector '{c.id}' has no current rating (PLACEHOLDER): current checks are skipped for it", c.rule_id, "WARNING")
    return out


def _role_ok(role: str, use: str, battery: bool) -> bool:
    table = BATTERY_ROLE_USES if battery else ROLE_USES
    return use in table.get(role, ())


def run_component_connector_crossrefs(comps: dict, connectors: ConnectorsFile | None, interfaces) -> list[ValidationIssue]:
    """Component `connectors[].id` exist in connectors.yaml and their `use` matches the role; `payload.interface_id` exists in
    payload_interfaces.yaml. `comps` maps component id -> (relpath, ComponentFile). Absent catalogue = ERROR for any component that lists connectors."""
    out: list[ValidationIssue] = []

    for cid, (rel, cf) in comps.items():
        comp = cf.component
        conns = getattr(comp, "connectors", None) or []
        payload = getattr(comp, "payload", None)

        def err(path: str, msg: str, sev: str = "ERROR", rule_id: str | None = None):
            out.append(ValidationIssue(file=rel, path=path, message=msg, source="crossref", severity=sev, rule_id=rule_id or comp.rule_id))

        for j, ref in enumerate(conns):
            if connectors is None:
                err(f"component.connectors[{j}].id", f"connector '{ref.id}' cannot be checked: connectors.yaml is missing or invalid in this rule set")
                continue
            c = connectors.connector(ref.id)
            if c is None:
                err(f"component.connectors[{j}].id", f"connector '{ref.id}' is not defined in connectors.yaml")
                continue
            if not _role_ok(ref.role, c.use, comp.component_type == "battery"):
                err(f"component.connectors[{j}].role", f"connector '{ref.id}' is a {c.use} connector ({c.rule_id}); it cannot serve the "
                    f"'{ref.role}' role of a {comp.component_type} component")
            if not c.verified:
                err(f"component.connectors[{j}].id", f"connector '{ref.id}' ({c.rule_id}) is not verified", "WARNING", c.rule_id)
        if payload is not None and payload.interface_id is not None:
            if interfaces is None:
                err("component.payload.interface_id", f"interface '{payload.interface_id}' cannot be checked: payload_interfaces.yaml is missing or invalid in this rule set")
            elif interfaces.interface(payload.interface_id) is None:
                err("component.payload.interface_id", f"interface '{payload.interface_id}' is not defined in payload_interfaces.yaml")
        if payload is not None and not (is_number(payload.mass_min_g) and is_number(payload.mass_max_g)):
            err("component.payload.mass_min_g", f"payload mass range of '{comp.id}' is PLACEHOLDER: the swap CG check at the lightest and heaviest payload cannot run for it", "WARNING")
    return out
