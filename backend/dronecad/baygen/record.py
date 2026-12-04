"""Fit-check record: pure validation and gate logic (FIT-REC-001, FIT-LNK-001). Append-only events; the LATEST event of an item decides its state.

Events (dicts):  kind 'print'  = who printed it, on which printer / material, hashes of the printed parts (the FIT-REC-001 required record fields);
                 kind 'result' = PASS (passed) or FAIL (failed) of one checklist item, with measured value, note and optional attachment;
                 kind 'waiver' = an approver waives one item (a missing PASS), with a reason.
The record is bound to one generated set (its input hash); nothing here edits history. Gate states: PASSED, WAIVED, BLOCKED_FAILED, BLOCKED_OPEN.
The EPP bay / canopy step is NOT built; FIT-LNK-001 only decides whether the gate would let it start.
"""
from __future__ import annotations

from . import BayError

MIN_WAIVER_REASON = 20
MIN_FAIL_NOTE = 3
ATTACH_TYPES = {"image/png", "image/jpeg", "image/webp", "application/pdf", "text/plain", "text/csv"}
ATTACH_MAX_BYTES = 10 * 1024 * 1024


def latest_by_item(events: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for e in sorted(events, key=lambda x: x["id"]):
        if e["kind"] in ("result", "waiver") and e.get("item"):
            out[e["item"]] = e
    return out


def header(events: list[dict]) -> dict | None:
    pr = [e for e in sorted(events, key=lambda x: x["id"]) if e["kind"] == "print"]
    return pr[-1] if pr else None


def state(rec_rule, link_rule, items: list[dict], events: list[dict]) -> dict:
    """Gate and per-item status from the checklist `items` (each {id, mandatory, ...}) and the events."""
    lat = latest_by_item(events)
    hd = header(events)
    rows, failed, open_m, waived = [], [], [], []
    for it in items:
        e = lat.get(it["id"])
        st = "open" if e is None else ("waived" if e["kind"] == "waiver" else ("passed" if e["status"] == rec_rule.pass_status else "failed"))
        rows.append({**it, "status": st, "event_id": None if e is None else e["id"], "by": None if e is None else e["actor"], "at": None if e is None else e["at"],
                     "measured_value": None if e is None else e.get("measured_value"), "unit": None if e is None else e.get("unit"), "note": None if e is None else e.get("note"),
                     "attachment_id": None if e is None else e.get("attachment_id")})
        if st == "failed":
            failed.append(it["id"])
        elif st == "open" and it["mandatory"]:
            open_m.append(it["id"])
        elif st == "waived":
            waived.append(it["id"])
    missing_fields = []
    if hd is None:
        missing_fields = list(rec_rule.required_record_fields)
    reasons: list[str] = []
    if failed:
        gate = "BLOCKED_FAILED"
        reasons.append("failed item(s): " + ", ".join(failed))
    elif hd is None:
        gate = "BLOCKED_OPEN"
        reasons.append("the print has not been recorded (who printed it, printer, material, part hashes)")
    elif open_m:
        gate = "BLOCKED_OPEN"
        reasons.append("mandatory item(s) still open: " + ", ".join(open_m))
    elif waived:
        gate = "WAIVED"
        reasons.append("waived item(s): " + ", ".join(waived))
    else:
        gate = "PASSED"
    if failed and open_m:
        reasons.append("mandatory item(s) still open: " + ", ".join(open_m))
    status = rec_rule.pass_status if gate in ("PASSED", "WAIVED") else (rec_rule.fail_status if gate == "BLOCKED_FAILED" else rec_rule.initial_status)
    allowed = (gate == "PASSED") or (gate == "WAIVED" and link_rule.waiver_allowed) if link_rule.epp_requires_passed_fit_check else True
    return {"gate": gate, "record_status": status, "epp_step_allowed": bool(allowed), "epp_step_built": False, "reasons": reasons, "items": rows,
            "failed": failed, "open_mandatory": open_m, "waived": waived, "header": hd, "required_record_fields": list(rec_rule.required_record_fields), "missing_fields": missing_fields,
            "rule_ids": [rec_rule.rule_id, link_rule.rule_id], "link": {"epp_requires_passed_fit_check": link_rule.epp_requires_passed_fit_check, "waiver_allowed": link_rule.waiver_allowed}}


def _text(v, what, lo, hi=500):
    if not isinstance(v, str) or len(v.strip()) < lo:
        raise BayError("FITCHECK_INPUT_INVALID", f"{what} needs at least {lo} characters.", "Say what you saw or measured: it is part of the record.", 422)
    return v.strip()[:hi]


def validate_print(raw: dict, set_printer: str, set_material: str) -> dict:
    extra = sorted(set(raw) - {"printed_by", "printer_id", "material_id", "note", "created_by"})
    if extra:
        raise BayError("FITCHECK_INPUT_INVALID", f"Unknown field(s): {', '.join(extra)}.", "Allowed: printed_by, printer_id, material_id, note.", 422)
    return {"printed_by": _text(raw.get("printed_by"), "printed_by (who printed the parts)", 2, 100), "printer_id": (raw.get("printer_id") or set_printer),
            "material_id": (raw.get("material_id") or set_material), "note": (raw.get("note") or "")[:500]}


def validate_result(raw: dict, item: dict, rec_rule, attach_ok) -> dict:
    extra = sorted(set(raw) - {"item", "status", "measured_value", "unit", "note", "attachment_id", "created_by"})
    if extra:
        raise BayError("FITCHECK_INPUT_INVALID", f"Unknown field(s): {', '.join(extra)}.", "Allowed: item, status, measured_value, unit, note, attachment_id.", 422)
    st = raw.get("status")
    if isinstance(st, str) and st.upper() in ("PASS", "FAIL"):
        st = rec_rule.pass_status if st.upper() == "PASS" else rec_rule.fail_status        # PASS / FAIL are accepted spellings of the rule's statuses
    if st not in (rec_rule.pass_status, rec_rule.fail_status):
        raise BayError("FITCHECK_INPUT_INVALID", f"status must be '{rec_rule.pass_status}' or '{rec_rule.fail_status}' (a waiver has its own route).", f"Use {rec_rule.pass_status} or {rec_rule.fail_status}.", 422)
    mv = raw.get("measured_value")
    if mv is not None and (isinstance(mv, bool) or not isinstance(mv, (int, float)) or mv != mv or abs(mv) > 1e9):
        raise BayError("FITCHECK_INPUT_INVALID", "measured_value must be a number.", "Leave it out when nothing was measured.", 422)
    unit = (raw.get("unit") or "")[:20]
    note = (raw.get("note") or "").strip()[:500]
    if st == rec_rule.fail_status and len(note) < MIN_FAIL_NOTE:
        raise BayError("FITCHECK_INPUT_INVALID", "A FAIL needs a note saying what did not fit.", "Say what happened (e.g. 'battery 0.6 mm too wide at the connector end').", 422)
    if st == rec_rule.pass_status:
        if not item["testable"]:
            raise BayError("FITCHECK_ITEM_NOT_TESTABLE", f"Item '{item['id']}' cannot be passed: {item['blocked_reason']}", "Enter the missing data and generate the set again, or ask an approver for a waiver.", 409)
        ex = item.get("expected")
        if ex and mv is not None:
            if ex.get("min") is not None and mv < ex["min"] - 1e-9 or ex.get("max") is not None and mv > ex["max"] + 1e-9:
                raise BayError("FITCHECK_VALUE_OUT_OF_BAND", f"Measured {mv:g} {unit or ex.get('unit', '')} is outside the expected band {ex.get('min')} to {ex.get('max')} for '{item['id']}'; it cannot be a PASS.",
                               "Record a FAIL, or an approver may record a waiver with a reason.", 422)
    att = raw.get("attachment_id")
    if att is not None and not attach_ok(att):
        raise BayError("FITCHECK_ATTACHMENT_UNKNOWN", f"Attachment {att} does not exist for this set.", "Upload the file first (POST .../fitcheck/attachments), then reference its id.", 422)
    return {"item": item["id"], "status": st, "measured_value": None if mv is None else float(mv), "unit": unit, "note": note, "attachment_id": att}


def validate_waiver(raw: dict, item: dict, rec_rule, role: str) -> dict:
    extra = sorted(set(raw) - {"item", "reason", "attachment_id", "created_by"})
    if extra:
        raise BayError("FITCHECK_INPUT_INVALID", f"Unknown field(s): {', '.join(extra)}.", "Allowed: item, reason, attachment_id.", 422)
    if not rec_rule.waiver_allowed:
        raise BayError("FITCHECK_WAIVER_NOT_ALLOWED", f"Waivers are switched off in {rec_rule.rule_id}.", "Record a PASS after a successful fit check.", 403)
    if role not in rec_rule.waiver_roles:
        raise BayError("FITCHECK_WAIVER_ROLE", f"Role '{role}' may not waive a fit-check item ({rec_rule.rule_id} allows: {', '.join(rec_rule.waiver_roles)}).", "Ask a person with that role.", 403)
    reason = _text(raw.get("reason"), "The waiver reason", MIN_WAIVER_REASON, 1000)
    return {"item": item["id"], "status": "waived", "measured_value": None, "unit": "", "note": reason, "attachment_id": raw.get("attachment_id")}
