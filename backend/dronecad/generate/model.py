"""Shared result types for the manufacturing-design generators."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class GenerationError(Exception):
    """The design cannot be generated from this input + rule set. Always actionable."""

    def __init__(self, code: str, message: str, hint: str = ""):
        super().__init__(message)
        self.code, self.message, self.hint = code, message, hint

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}


def pilot_hole_mm(fastener, where: str) -> float:
    """Pilot / tap-drill diameter a screw cuts its thread into, from its fastener rule (joints.yaml pilot_hole_diameter_mm).
    Never guessed from the thread size: a fastener without it fails loudly."""
    d = getattr(fastener, "pilot_hole_diameter_mm", None)
    if d is None:
        raise GenerationError("PILOT_HOLE_RULE_MISSING", f"{where}: fastener '{fastener.id}' ({fastener.rule_id}) has no pilot_hole_diameter_mm, so its "
                              "pilot / tap-drill hole cannot be sized.", f"Add pilot_hole_diameter_mm to {fastener.rule_id} in config/rules/joints.yaml "
                              "through the rule approval flow.")
    return float(d)


def stock_dowel(rs, pin_rule, need_mm: float, where: str):
    """Round a dowel pin UP to the next stocked length (joints.yaml dowel_pin_stock). Returns (length_mm, stock rule).
    Fails loudly when no stock entry matches the pin diameter + material, or when no stocked length is long enough."""
    pp = pin_rule.typed_parameters()
    st = rs.joints.dowel_stock(pp.pin_diameter_mm, pp.pin_material) if rs.joints is not None else None
    if st is None:
        raise GenerationError("DOWEL_STOCK_MISSING", f"{where}: no dowel_pin_stock entry for {pp.pin_diameter_mm:g} mm {pp.pin_material} dowels "
                              f"({pin_rule.rule_id}), so their standard length cannot be chosen.",
                              f"Add a dowel_pin_stock entry (diameter_mm {pp.pin_diameter_mm:g}, material {pp.pin_material}) with the lengths you stock "
                              "to config/rules/joints.yaml through the rule approval flow.")
    L = st.length_for(need_mm)
    if L is None:
        raise GenerationError("DOWEL_LENGTH_NOT_STOCKED", f"{where}: the dowel pins need at least {need_mm:.1f} mm, longer than the longest stocked "
                              f"{pp.pin_diameter_mm:g} mm dowel ({max(st.standard_lengths_mm):g} mm, {st.rule_id}).",
                              f"Add a longer standard length to {st.rule_id} in config/rules/joints.yaml through the rule approval flow.")
    return L, st


@dataclass
class Feature:
    """One generated feature, traceable to the rule that produced it."""
    kind: str                       # shell | rib | bulkhead | spar_hole | tongue | groove | pin_hole | lightening_hole
    rule_id: str
    rule_version: int
    params: dict = field(default_factory=dict)
    location_mm: list[float] | None = None

    def to_dict(self) -> dict:
        return {"kind": self.kind, "rule_id": self.rule_id, "rule_version": self.rule_version,
                "params": self.params, "location_mm": self.location_mm}


@dataclass
class GenJoint:
    """One joint a generator CREATED, explicit (not inferred from touching geometry): its type, the two parts it joins, the rule
    that sized it and the hardware (fasteners, pins, inserts) used. Kept on the GenPart that owns it (usually the part made second
    or the hardware) and collected with joint_list(); the work instructions and the BOM read this list instead of guessing.
    part_b may be the hardware itself for a 'fit into' joint (an insert into its boss, a snap cap into its bore)."""
    joint_type: str                 # segment_tongue_dowel | spar_in_part | quick_release_pin | shell_parting | root_fitting_socket | ...
    part_a: str
    part_b: str
    rule_id: str | None
    rule_version: int | None = None
    hardware: list[str] = field(default_factory=list)       # part numbers of the fasteners / pins / inserts used
    params: dict = field(default_factory=dict)              # sizes, counts, retention ... as the generator decided them
    method: str | None = None                               # joining method when the generator decides it (tape hinge, spar retention)

    def key(self) -> tuple:
        a, b = sorted((self.part_a, self.part_b))
        return (a, b, self.joint_type, tuple(sorted(self.hardware)))


def joint_list(parts) -> list[dict]:
    """The explicit joints of a generated part set, deterministic order and ids GJ-001 ... Joints that name a part no longer in the
    set (a part removed by a later generator step) are left out; the same joint recorded twice is listed once."""
    have = {p.part_no for p in parts}
    seen: dict[tuple, GenJoint] = {}
    params: dict[tuple, dict] = {}
    for p in sorted(parts, key=lambda q: q.part_no):            # part order of the input does not change the list
        for j in getattr(p, "joints", None) or []:
            if j.part_a in have and j.part_b in have and all(h in have for h in j.hardware) and j.part_a != j.part_b:
                k = j.key()
                seen.setdefault(k, j)
                for pk, pv in j.params.items():                 # the same joint recorded twice: first value of each parameter kept
                    params.setdefault(k, {}).setdefault(pk, pv)
    out = []
    for i, k in enumerate(sorted(seen), 1):
        j = seen[k]
        a, b = sorted((j.part_a, j.part_b))
        out.append({"id": f"GJ-{i:03d}", "joint_type": j.joint_type, "part_a": a, "part_b": b, "rule_id": j.rule_id, "rule_version": j.rule_version,
                    "hardware": sorted(j.hardware), "params": dict(params.get(k, {})), "method": j.method})
    return out


@dataclass
class GenPart:
    part_no: str
    name: str
    kind: str                       # print_segment | spar_tube | dowel_pin
    shape: Any                      # cadquery Shape, aircraft frame, mm
    material_id: str
    process: str                    # print | purchased
    standard: bool = False          # purchased/standard part (tube, dowel)
    features: list[Feature] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    qty: int = 1
    mass_kg: float | None = None
    mass_note: str = ""
    material_rule_id: str | None = None
    orientation: dict | None = None  # filled by orientation.py for printed parts
    infill_zones: list = field(default_factory=list)   # solids marking thick regions that get an infilled core (bulkheads)
    joints: list = field(default_factory=list)         # GenJoint records this part owns (joint_list collects them)


@dataclass
class Finding:
    check: str                      # e.g. print.build_volume
    status: str                     # PASS | WARN | FAIL
    message: str
    rule_id: str | None = None
    rule_version: int | None = None
    part_no: str | None = None
    location_mm: list[float] | None = None
    suggested_fix: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class DesignResult:
    parts: list[GenPart]
    findings: list[Finding]
    notes: list[str]
    summary: dict
    plates: list[dict] = field(default_factory=list)
    extra: dict = field(default_factory=dict)      # bulky generator output for the package writer (cut paths, flat patterns)

    @property
    def joints(self) -> list[dict]:
        """The explicit list of joints the generators created (see GenJoint / joint_list)."""
        return joint_list(self.parts)
