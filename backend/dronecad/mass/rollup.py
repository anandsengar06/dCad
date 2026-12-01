"""Mass and CG rollup. Canonical SI (kg, m). Mass = volume x density x (1 + allowance), rule-driven.

Hierarchy: assembly -> subassembly (one per upload) -> part. A node with unassigned or untrusted parts is
reported as incomplete; incomplete parts are excluded from the sum, never guessed.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from dronecad.rules.ruleset import RuleSet


@dataclass
class PartMassInput:
    part_no: str
    name: str
    volume_m3: float | None
    centroid_m: tuple[float, float, float] | None
    material_id: str | None
    volume_trusted: bool = True
    parent: str = ""                 # subassembly id/name


@dataclass
class MassNode:
    id: str
    name: str
    level: str                       # assembly | subassembly | part
    mass_kg: float | None
    cg_m: tuple[float, float, float] | None
    complete: bool
    note: str = ""
    material_id: str | None = None
    material_rule_id: str | None = None
    rule_version: int | None = None
    children: list["MassNode"] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {"id": self.id, "name": self.name, "level": self.level, "mass_kg": self.mass_kg,
             "mass_g": None if self.mass_kg is None else round(self.mass_kg * 1000, 3),
             "cg_m": self.cg_m, "cg_mm": None if self.cg_m is None else [round(c * 1000, 2) for c in self.cg_m],
             "complete": self.complete, "note": self.note, "material_id": self.material_id,
             "material_rule_id": self.material_rule_id, "rule_version": self.rule_version}
        if self.children:
            d["children"] = [c.to_dict() for c in self.children]
        return d


def part_mass(p: PartMassInput, rs: RuleSet) -> MassNode:
    if p.material_id is None:
        return MassNode(p.part_no, p.name, "part", None, p.centroid_m, False, "No material assigned.")
    if not p.volume_trusted or p.volume_m3 is None:
        return MassNode(p.part_no, p.name, "part", None, p.centroid_m, False,
                        "Volume not trusted (open mesh); mass not computed.", p.material_id)
    try:
        m = rs.material(p.material_id)
    except StopIteration:
        return MassNode(p.part_no, p.name, "part", None, p.centroid_m, False,
                        f"Material '{p.material_id}' does not exist in rule set {rs.ruleset_id}.", p.material_id)
    kg = p.volume_m3 * m.density_kg_m3 * (1 + m.mass_allowance_pct / 100.0)
    return MassNode(p.part_no, p.name, "part", kg, p.centroid_m, True,
                    f"{p.volume_m3 * 1e6:.2f} cm3 x {m.density_kg_m3:g} kg/m3"
                    + (f" (+{m.mass_allowance_pct:g}% allowance)" if m.mass_allowance_pct else ""),
                    p.material_id, m.rule_id, m.version)


def _sum(nodes: list[MassNode]):
    known = [n for n in nodes if n.mass_kg is not None]
    total = sum(n.mass_kg for n in known)
    if total > 0:
        cg = tuple(float(x) for x in sum(np.array(n.cg_m) * n.mass_kg for n in known if n.cg_m) / total)
    else:
        cg = None
    complete = all(n.complete for n in nodes) and bool(nodes)
    return (total if known else None), cg, complete


def rollup(parts: list[PartMassInput], rs: RuleSet, assembly_name: str = "Assembly") -> MassNode:
    by_parent: dict[str, list[MassNode]] = {}
    for p in parts:
        by_parent.setdefault(p.parent, []).append(part_mass(p, rs))
    subs = []
    for name in sorted(by_parent):
        ch = by_parent[name]
        m, cg, ok = _sum(ch)
        missing = sum(1 for c in ch if not c.complete)
        subs.append(MassNode(name, name, "subassembly", m, cg, ok,
                             f"{missing} part(s) excluded from the sum." if missing else "", children=ch))
    m, cg, ok = _sum(subs)
    missing = sum(1 for s in subs if not s.complete)
    return MassNode("assembly", assembly_name, "assembly", m, cg, ok,
                    f"INCOMPLETE: {missing} subassembl{'y' if missing == 1 else 'ies'} have excluded parts; the total is a lower bound."
                    if missing else "", children=subs)
