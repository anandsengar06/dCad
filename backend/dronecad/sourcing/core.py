"""Item keys, BOM item resolution, chosen record, findings and purchased-parts cost. No database, no I/O, deterministic.

Records are plain dicts: {id, item_key, supplier_id, supplier, supplier_pn, unit_price, currency, lead_time_days, moq, preferred,
status, position, note}. Nothing here invents a supplier, part number, price or lead time: a missing value stays None and is
reported (or labelled), never defaulted."""
from __future__ import annotations

import re
from typing import Any, Optional

DISCLAIMER = ("Sourcing findings compare the supplier directory (entered by purchasing) with the BOM. They are not a supplier "
              "qualification and not a price quote. Threshold values in sourcing.yaml marked PLACEHOLDER are examples.")
KINDS = ("component", "connector", "fastener", "material", "free")
CURRENCY = re.compile(r"^[A-Z]{3}$")
SOURCING_COLUMNS = ("supplier", "supplier_pn", "unit_price", "currency", "lead_time_days", "moq", "alternates_count", "sourcing_status")


class SourcingError(Exception):
    """Always actionable: code + message + hint (+ HTTP status for the API layer)."""

    def __init__(self, code: str, message: str, hint: str = "", status: int = 422):
        super().__init__(message)
        self.code, self.message, self.hint, self.status = code, message, hint, status

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}


# ------------------------------------------------------------------ item keys
def catalogue(rs) -> list[dict]:
    """Every bought-in item the rule set knows, as {key, kind, ident, label, rule_id}. Sorted: kind order, then identifier."""
    out: list[dict] = []
    for cid, cf in sorted(rs.components.items()):
        c = cf.component
        out.append({"key": f"component:{c.rule_id}", "kind": "component", "ident": c.rule_id, "label": f"{c.display_name} ({c.id})", "rule_id": c.rule_id})
    if rs.connectors is not None:
        for c in sorted(rs.connectors.connectors, key=lambda x: x.rule_id):
            out.append({"key": f"connector:{c.rule_id}", "kind": "connector", "ident": c.rule_id, "label": f"{c.part_family_name} ({c.id})", "rule_id": c.rule_id})
    for f in sorted(rs.joints.fastener_library, key=lambda x: x.id):
        out.append({"key": f"fastener:{f.id}", "kind": "fastener", "ident": f.id, "label": f"{f.id} ({f.standard})", "rule_id": f.rule_id})
    for m in sorted(rs.materials.materials, key=lambda x: x.id):
        out.append({"key": f"material:{m.id}", "kind": "material", "ident": m.id, "label": f"{m.id} ({m.family})", "rule_id": m.rule_id})
    return out


def split_key(key: str) -> tuple[str, str]:
    kind, sep, ident = (key or "").partition(":")
    ident = re.sub(r"\s+", " ", ident).strip()
    if not sep or kind not in KINDS or not ident:
        raise SourcingError("ITEM_KEY_INVALID", f"Item key '{key}' is not '<kind>:<identifier>' with kind one of {', '.join(KINDS)}.",
                            "Examples: component:CMP-SRV-001, connector:CON-XT-001, fastener:m2_socket_8, material:<material id>, free:Foam sheet 5 mm.")
    if len(ident) > 120:
        raise SourcingError("ITEM_KEY_INVALID", f"Item key identifier is {len(ident)} characters; the limit is 120.", "Shorten the free-text item name.")
    return kind, ident


def normalize_item_key(rs, key: str) -> str:
    """Canonical key for a typed or free item. Component / connector accept the id or the rule id (stored as the rule id); a
    fastener accepts its id or rule id (stored as the id); materials and free text as given. Unknown catalogue items fail loudly."""
    kind, ident = split_key(key)
    if kind == "free":
        return f"free:{ident}"
    items = catalogue(rs)
    if kind == "connector" and rs.connectors is None:
        raise SourcingError("CONNECTORS_RULES_MISSING", f"Rule set {rs.ruleset_id} has no connectors.yaml, so connector item '{ident}' cannot be checked.",
                            "Add config/rules/connectors.yaml through the rule approval flow, or record the item as free text.", 409)
    for it in items:
        if it["kind"] != kind:
            continue
        low = ident.lower()
        if ident == it["ident"] or (it["rule_id"] and ident.upper() == it["rule_id"]) or low in _ids_of(rs, it):
            return it["key"]
    near = [it["ident"] for it in items if it["kind"] == kind][:8]
    raise SourcingError("ITEM_UNKNOWN", f"{kind} item '{ident}' is not in the {kind} rules of rule set {rs.ruleset_id}.",
                        f"Use one of: {', '.join(near) or 'none defined'}{' ...' if len(near) == 8 else ''}; or record the item as free:<name>.")


def _ids_of(rs, it) -> set[str]:
    """Short ids (servo_micro_9g, xt60) of a catalogue entry, lower-case."""
    kind, ident = it["kind"], it["ident"]
    if kind == "component":
        return {cf.component.id.lower() for cf in rs.components.values() if cf.component.rule_id == ident}
    if kind == "connector" and rs.connectors is not None:
        return {c.id.lower() for c in rs.connectors.connectors if c.rule_id == ident}
    return set()


def item_label(rs, key: str) -> str:
    kind, ident = split_key(key)
    if kind == "free":
        return ident
    for it in catalogue(rs):
        if it["key"] == key:
            return it["label"]
    return ident


# ------------------------------------------------------------------ BOM
def bom_item_key(p: dict) -> Optional[tuple[str, str]]:
    """(item key, label) of a BOM part that is bought in, else None (a made part has no sourcing). Order: a fastener / insert feature,
    an installed component feature, otherwise the material of a purchased part (spar tube, dowel, pushrod)."""
    if not (p.get("standard") or p.get("process") == "purchased"):
        return None
    feats = p.get("features") or []
    for f in feats:
        fid = (f.get("params") or {}).get("fastener_id")
        if fid and f.get("kind") in ("fastener", "insert"):
            return f"fastener:{fid}", p.get("name") or fid
    for f in feats:
        if f.get("kind") == "component" and f.get("rule_id"):
            return f"component:{f['rule_id']}", p.get("name") or f["rule_id"]
    if p.get("material_id") and p.get("material_id") != "component":
        return f"material:{p['material_id']}", p.get("name") or p["material_id"]
    return None


def bom_items(parts: list[dict]) -> list[dict]:
    """Bought-in items of a BOM, one per item key: total quantity, the part numbers and the first name seen. Sorted by key."""
    by: dict[str, dict] = {}
    for p in parts:
        k = bom_item_key(p)
        if k is None:
            continue
        it = by.setdefault(k[0], {"item_key": k[0], "name": k[1], "qty": 0, "part_nos": []})
        it["qty"] += int(p.get("qty") or 1)
        it["part_nos"].append(p["part_no"])
    return [by[k] for k in sorted(by)]


def choose_record(records: list[dict]) -> Optional[dict]:
    """The record a BOM line shows: the preferred one that is not blocked, else the first (by position) that is not blocked,
    else (everything blocked) the first. None when there is none."""
    rs_ = sorted(records, key=lambda r: (r["position"], r["id"]))
    usable = [r for r in rs_ if r["status"] != "blocked"]
    pref = next((r for r in usable if r["preferred"]), None)
    return pref or (usable[0] if usable else (rs_[0] if rs_ else None))


def _price(r: Optional[dict]) -> Optional[float]:
    return None if r is None or r.get("unit_price") is None else float(r["unit_price"])


def sourcing_findings(items: list[dict], records_by_item: dict[str, list[dict]], rules, volume_per_month: Optional[float]) -> tuple[list[dict], list[str]]:
    """(findings, notes). Only WARN; every finding carries its rule id and version. Items without a sourcing check are skipped
    silently only when the rule is switched off in sourcing.yaml; a skipped MOQ check (no planned volume) is said in the notes."""
    out: list[dict] = []
    notes: list[str] = []
    moq_on = rules.moq.enabled
    if moq_on and not volume_per_month:
        notes.append("MOQ finding (SRC-MOQ-001) skipped: no planned aircraft per month. Set the volume on the Production tab (stored assumptions) or pass volume_per_month.")

    def add(it, check, rule, msg, fix):
        out.append({"status": "WARN", "check": check, "rule_id": rule.rule_id, "rule_version": rule.version, "item_key": it["item_key"],
                    "part_no": it["part_nos"][0], "part_nos": it["part_nos"], "message": msg, "suggested_fix": fix})

    for it in items:
        recs = records_by_item.get(it["item_key"], [])
        nm = f"'{it['name']}' ({it['item_key']})"
        if not recs:
            if rules.no_supplier.enabled:
                add(it, "sourcing.no_supplier", rules.no_supplier, f"No supplier recorded for {nm}, quantity {it['qty']} per BOM.",
                    "Add a sourcing record for this item on the Sourcing page, or import the directory.")
            continue
        usable = [r for r in recs if r["status"] != "blocked"]
        ch = choose_record(recs)
        if rules.single_source.enabled and len(usable) == 1:
            add(it, "sourcing.single_source", rules.single_source, f"Single source for {nm}: only {usable[0]['supplier']} is recorded (no alternate that is not blocked).",
                "Record a second supplier as an alternate, or accept the single source in the design review.")
        if rules.lead_time.enabled:
            lt = ch.get("lead_time_days")
            if lt is None:
                if rules.lead_time.warn_when_missing:
                    add(it, "sourcing.lead_time", rules.lead_time, f"No lead time recorded for {nm} at {ch['supplier']}.", "Enter the supplier's lead time in days.")
            elif lt > rules.lead_time.lead_time_warn_days:
                add(it, "sourcing.lead_time", rules.lead_time, f"Lead time {lt:g} days for {nm} at {ch['supplier']} is over the {rules.lead_time.lead_time_warn_days:g} day threshold.",
                    "Check an alternate supplier, order earlier, or raise the threshold through the rule approval flow.")
        if rules.approval.enabled and ch["status"] != "approved":
            add(it, "sourcing.approval", rules.approval, f"Supplier {ch['supplier']} for {nm} is {ch['status']}, not approved.",
                "Complete the supplier approval and set the record to approved, or choose an approved alternate as preferred.")
        if moq_on and volume_per_month and ch.get("moq") is not None:
            need = it["qty"] * volume_per_month
            if ch["moq"] > need * rules.moq.moq_to_monthly_need_ratio:
                add(it, "sourcing.moq", rules.moq, f"MOQ {ch['moq']} of {ch['supplier']} for {nm} is above the monthly need {need:g} "
                    f"({it['qty']} per aircraft x {volume_per_month:g} aircraft/month x ratio {rules.moq.moq_to_monthly_need_ratio:g}).",
                    "Negotiate a smaller MOQ, order for several months, or choose an alternate with a lower MOQ.")
    out.sort(key=lambda f: (f["item_key"], f["rule_id"]))
    return out, notes


def purchased_cost(items: list[dict], records_by_item: dict[str, list[dict]], rules) -> dict:
    """Purchased-parts cost per aircraft from RECORDED unit prices of the chosen records only, per currency (no conversion).
    Items without a price are listed with the rule's label; nothing is estimated."""
    by_cur: dict[str, float] = {}
    priced, unpriced = [], []
    for it in items:
        ch = choose_record(records_by_item.get(it["item_key"], []))
        pr = _price(ch)
        if pr is None or not ch.get("currency"):
            unpriced.append({"item_key": it["item_key"], "name": it["name"], "qty": it["qty"], "reason": rules.pricing.unpriced_label})
            continue
        line = pr * it["qty"]
        by_cur[ch["currency"]] = by_cur.get(ch["currency"], 0.0) + line
        priced.append({"item_key": it["item_key"], "name": it["name"], "qty": it["qty"], "unit_price": pr, "currency": ch["currency"],
                       "line_total": round(line, 6), "supplier": ch["supplier"]})
    return {"rule_id": rules.pricing.rule_id, "by_currency": {k: round(v, 4) for k, v in sorted(by_cur.items())}, "priced": priced,
            "unpriced": unpriced, "unpriced_label": rules.pricing.unpriced_label,
            "note": "Sum of recorded unit prices x BOM quantity for the chosen supplier record; items without a price are NOT estimated "
                    "and are not in the sum. Currencies are never converted."}


def bom_view(parts: list[dict], records_by_item: dict[str, list[dict]], rules, volume_per_month: Optional[float],
             volume_source: str = "") -> dict:
    """The BOM with sourcing columns. `parts` are design part dicts (part_no, name, qty, kind, standard, process, material_id,
    features); `records_by_item` maps item key -> records. Deterministic: same inputs, same output."""
    items = bom_items(parts)
    fnd, notes = sourcing_findings(items, records_by_item, rules, volume_per_month)
    rows = []
    for p in parts:
        k = bom_item_key(p)
        recs = records_by_item.get(k[0], []) if k else []
        ch = choose_record(recs) if k else None
        rows.append({"part_no": p["part_no"], "name": p.get("name", ""), "qty": p.get("qty", 1), "kind": p.get("kind", ""),
                     "make_buy": "Buy" if k else "Make", "item_key": k[0] if k else "",
                     "supplier": ch["supplier"] if ch else "", "supplier_pn": (ch or {}).get("supplier_pn") or "",
                     "unit_price": _price(ch), "currency": (ch or {}).get("currency") or "",
                     "lead_time_days": (ch or {}).get("lead_time_days"), "moq": (ch or {}).get("moq"),
                     "alternates_count": (len(recs) - 1) if ch else 0 if k else None, "sourcing_status": ch["status"] if ch else ("" if k is None else "no record")})
    view = {"disclaimer": DISCLAIMER, "rule_ids": sorted({rules.directory.rule_id, rules.no_supplier.rule_id, rules.single_source.rule_id, rules.lead_time.rule_id,
                                                          rules.approval.rule_id, rules.moq.rule_id, rules.pricing.rule_id}),
            "volume_per_month": volume_per_month, "volume_source": volume_source, "items": items, "rows": rows, "findings": fnd, "notes": notes}
    if rules.pricing.show_purchased_cost:
        view["purchased_cost"] = purchased_cost(items, records_by_item, rules)
    return view
