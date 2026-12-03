"""Carry-over of accepted choices to N+1 (CHG-CAR-001). Pure: lists what MAY be offered; nothing is applied here.

Per part number, only when the part is unchanged between N and N+1 (same geometry within CHG-TOL-001, same material, process, kind and
features). Changed, added and removed parts get no offer. A person confirms every item through the service; the app never accepts a
choice on its own. The production assumption is design-level (volume, process, material, pull axis): offered only when no part changed.
"""
from __future__ import annotations

from .diff import canonical, _core


def part_block(row: dict) -> str | None:
    """None when the part's choices may be offered, else why not."""
    st = row["status"]
    if st == "removed":
        return "part does not exist in N+1"
    if st == "added":
        return "part is new in N+1 (no accepted choice exists for it)"
    ch = row["changes"]
    if row.get("geometry_changed"):
        return "geometry changed beyond the CHG-TOL-001 tolerance: re-run the analysis, then accept again"
    for k in ("material_id", "process", "kind", "features"):
        if k in ch:
            return f"{k} changed: the accepted choice was made for different input"
    return None


def offers(cmp: dict, base_choices: dict, new_choices: dict, rule) -> dict:
    """{offers: [...], withheld: [...]} for the stores in rule.carry_over_stores.

    base_choices / new_choices: {moulding: {part_no: data}, cnc: {part_no: data}, production: data | None} (raw stored data)."""
    stores = list(rule.carry_over_stores)
    rows = {r["part_no"]: r for r in cmp["parts"]["rows"]}
    out, withheld = [], []
    for store in stores:
        if store == "production":
            data, cur = base_choices.get("production"), new_choices.get("production")
            if not data:
                continue
            blockers = sorted(no for no, r in rows.items() if part_block(r))
            if blockers:
                withheld.append({"store": "production", "part_no": None, "reason": f"design-level assumption: {len(blockers)} part(s) changed or added/removed "
                                 f"({', '.join(blockers[:6])}{' ...' if len(blockers) > 6 else ''}); enter the assumptions for N+1 deliberately",
                                 "rule_id": rule.rule_id})
                continue
            out.append(_offer("production", "(design)", None, data, cur, rule))
            continue
        for no in sorted(base_choices.get(store) or {}):
            r = rows.get(no)
            if r is None:
                withheld.append({"store": store, "part_no": no, "reason": "part does not exist in N+1", "rule_id": rule.rule_id})
                continue
            why = part_block(r) if rule.only_unchanged_part_numbers else None
            if why:
                withheld.append({"store": store, "part_no": no, "reason": why, "rule_id": rule.rule_id})
                continue
            out.append(_offer(store, no, r, base_choices[store][no], (new_choices.get(store) or {}).get(no), rule))
    return {"rule_id": rule.rule_id, "require_person_confirmation": True, "default_selected": bool(rule.offer_default_per_part),
            "offers": out, "withheld": withheld}


def _offer(store, part_no, row, data, current, rule) -> dict:
    same = current is not None and canonical(_core(current)) == canonical(_core(data))
    return {"id": f"{store}:{part_no}", "store": store, "part_no": part_no, "choice": _core(data) or {},
            "geometry_sha": (row or {}).get("geometry_sha_b"), "within_tolerance_only": bool((row or {}).get("within_tolerance_only")),
            "qty_changed": bool(row and "qty" in row["changes"]),
            "state": "already_present" if same else ("overwrites_existing" if current is not None else "offered"),
            "existing_on_new": _core(current), "default_selected": bool(rule.offer_default_per_part) and not same, "rule_id": rule.rule_id}
