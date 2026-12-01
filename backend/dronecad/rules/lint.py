"""Lint the JSON Schemas themselves: every numeric property must carry a unit (or unitless) suffix."""
from __future__ import annotations

from .schemas import SchemaSet
from .units import has_valid_unit_name


def _is_numeric(sub: dict, defs: dict) -> bool:
    if "$ref" in sub:
        name = sub["$ref"].split("/")[-1]
        return _is_numeric(defs.get(name, {}), defs) if name in defs else False
    t = sub.get("type")
    ts = t if isinstance(t, list) else [t]
    if "number" in ts or "integer" in ts:
        return True
    if t == "array":
        return _is_numeric(sub.get("items", {}), defs)
    return False


def lint_schema_units(schemas: SchemaSet) -> list[str]:
    """Return a list of 'schema: property' names that are numeric but have no unit suffix."""
    defs = schemas.schemas["common"].get("$defs", {})
    bad: list[str] = []

    def walk(node, where: str):
        if isinstance(node, dict):
            for key, sub in (node.get("properties") or {}).items():
                if isinstance(sub, dict) and _is_numeric(sub, defs) and not has_valid_unit_name(key):
                    bad.append(f"{where}: '{key}'")
            for v in node.values():
                walk(v, where)
        elif isinstance(node, list):
            for v in node:
                walk(v, where)

    for name, s in schemas.schemas.items():
        walk(s, f"{name}.schema.yaml")
    return sorted(set(bad))
