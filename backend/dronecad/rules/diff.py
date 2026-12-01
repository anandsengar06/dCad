"""Rule-level diff between two rule sets (or two parsed-data dicts)."""
from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any

from .ruleset import collect_rules


@dataclass
class RuleChange:
    rule_id: str
    kind: str                       # added | removed | changed
    file: str
    fields: dict[str, tuple[Any, Any]] = field(default_factory=dict)   # field -> (old, new)

    def to_dict(self) -> dict:
        return {"rule_id": self.rule_id, "kind": self.kind, "file": self.file,
                "fields": {k: {"old": a, "new": b} for k, (a, b) in self.fields.items()}}


def _flat(node: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(node, dict):
        for k, v in node.items():
            out.update(_flat(v, f"{prefix}.{k}" if prefix else k))
    else:
        out[prefix] = node
    return out


def diff_data(old: dict[str, Any], new: dict[str, Any]) -> list[RuleChange]:
    o = {n["rule_id"]: (rel, n) for rel, _, n in collect_rules(old)}
    n = {x["rule_id"]: (rel, x) for rel, _, x in collect_rules(new)}
    changes: list[RuleChange] = []
    for rid in sorted(set(o) | set(n)):
        if rid not in n:
            changes.append(RuleChange(rid, "removed", o[rid][0]))
        elif rid not in o:
            changes.append(RuleChange(rid, "added", n[rid][0]))
        else:
            fo, fn = _flat(o[rid][1]), _flat(n[rid][1])
            delta = {k: (fo.get(k), fn.get(k)) for k in sorted(set(fo) | set(fn)) if fo.get(k) != fn.get(k)}
            if delta or o[rid][0] != n[rid][0]:
                changes.append(RuleChange(rid, "changed", n[rid][0], delta))
    return changes


def unified_text_diff(rel: str, old: str, new: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        f"a/{rel}", f"b/{rel}"))
