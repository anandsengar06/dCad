"""Pure recommendation of a technique per part class from a stated monthly quantity (no I/O, deterministic).

Reuses the technique screening (dronecad.techniques.catalogue.technique_row) for the verdict at the stated quantity and the DFM tooling
facts; nothing is invented: every number shown comes from a rule value (techniques.yaml, dfm_processes.yaml, monthly_quantity.yaml).
"""
from __future__ import annotations

import math
from typing import Optional

from . import DISCLAIMER, QuantityError

PLURAL = {"wing": "Wings", "tail": "Tail surfaces", "fuselage": "Fuselage parts", "control_surface": "Control surfaces", "fittings": "Fittings",
          "spar": "Spars", "rib_plate": "Ribs and plates"}


def require(rs):
    qf = getattr(rs, "monthly_quantity", None)
    if qf is None:
        raise QuantityError("QUANTITY_RULES_MISSING", f"Rule set {rs.ruleset_id} has no monthly_quantity.yaml, so no process can be recommended "
                            "from the monthly quantity.", "Add config/rules/monthly_quantity.yaml (a shipped placeholder copy exists) through the "
                            "rule approval flow, or clear the project's monthly quantity to choose processes by hand as before.", 409)
    if rs.techniques is None:
        raise QuantityError("TECHNIQUES_RULES_MISSING", f"Rule set {rs.ruleset_id} has no techniques.yaml; the quantity bands name techniques "
                            "from it.", "Add config/rules/techniques.yaml through the rule approval flow.", 409)
    return qf


def check_quantity(rs, units, composite_units=0) -> tuple[int, int]:
    """Validate a stated quantity against QTY-INP-001. Loud: BAD_QUANTITY with the accepted range."""
    qf = require(rs)
    inp = qf.input
    lo, hi = inp.min_units_per_month_count, inp.max_units_per_month_count

    def as_int(v, name):
        if isinstance(v, bool) or v is None:
            raise QuantityError("BAD_QUANTITY", f"{name} must be a whole number of aircraft per month (got {v!r}).",
                                f"Type a number between {lo:,} and {hi:,} ({inp.rule_id}).")
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise QuantityError("BAD_QUANTITY", f"{name} must be a number (got {v!r}).", f"Type a number between {lo:,} and {hi:,} ({inp.rule_id}).") from None
        if math.isnan(f) or f != int(f):
            raise QuantityError("BAD_QUANTITY", f"{name} must be a whole number of aircraft per month (got {v!r}).",
                                f"Round it to whole aircraft, between {lo:,} and {hi:,} ({inp.rule_id}).")
        return int(f)

    n = as_int(units, "units_per_month")
    if not lo <= n <= hi:
        raise QuantityError("BAD_QUANTITY", f"{n:,} aircraft per month is outside the accepted range {lo:,}-{hi:,} ({inp.rule_id}).",
                            f"Type a number between {lo:,} and {hi:,}, or ask an engineer to widen {inp.rule_id} in monthly_quantity.yaml.")
    c = as_int(composite_units, "composite_units_per_month") if composite_units not in (None, "") else 0
    if not 0 <= c <= n:
        raise QuantityError("BAD_COMPOSITE_QUANTITY", f"composite_units_per_month must be between 0 and the monthly quantity {n:,} (got {c:,}).",
                            "Give how many of the monthly aircraft are the composite variant, or 0.")
    return n, c


def _band_dict(b) -> dict:
    return {"id": b.id, "label": b.label, "rule_id": b.rule_id, "rule_version": b.version, "from_per_month": b.from_units_per_month_count,
            "to_per_month": b.to_units_per_month_count, "reason": b.reason}


def _tooling(rs, row: dict, units: int) -> list[dict]:
    """Tooling facts of the technique's DFM processes, read from dfm_processes.yaml rule values (nothing invented): tooling cost range,
    tooling lead time, and how many months one tool lasts at this quantity (tool life shots x cavities / parts per month, one part per
    aircraft assumed)."""
    if rs.dfm is None:
        return []
    procs = {p.id: p for p in rs.dfm.processes}
    out = []
    for d in row["dfm"]:
        p = procs.get(d["process"])
        if p is None:
            continue
        months = (p.tool_life_shots_count * p.cavities_count) / units if row["tooling_required"] else None
        out.append({"process": p.id, "rule_id": p.rule_id, "machine": p.machine, "tooling_cost_min_eur": p.tooling_cost_min_eur,
                    "tooling_cost_max_eur": p.tooling_cost_max_eur, "tooling_lead_time_weeks": p.tooling_lead_time_weeks,
                    "tool_life_shots_count": p.tool_life_shots_count, "cavities_count": p.cavities_count,
                    "tool_life_months_at_quantity": None if months is None else round(months, 1),
                    "basis": "dfm_processes.yaml rule values; one part per aircraft assumed"})
    return out


def _make_with(tf, t, part_class: str):
    """The technique DroneCAD generates for this part: the recommended one when it has a generator for the class, else its use_instead."""
    if t.generator_method != "definition_only" and part_class in t.generator_part_classes:
        return t
    alt = tf.technique(t.use_instead) if t.use_instead else None
    if alt is not None and alt.generator_method != "definition_only" and part_class in alt.generator_part_classes:
        return alt
    return None


def recommend_class(rs, units: int, part_class: str, composite_units: int = 0) -> dict:
    """The recommendation for one part class at a (validated) monthly quantity."""
    from dronecad.techniques.catalogue import technique_row
    from dronecad.rules.techniques_model import PART_CLASSES
    qf = require(rs)
    if part_class not in PART_CLASSES:
        raise QuantityError("UNKNOWN_PART_CLASS", f"Unknown part class '{part_class}'.", f"Use one of: {', '.join(PART_CLASSES)}.")
    tf = rs.techniques
    band = qf.band_for(units)
    if band is None:     # cannot happen with a validated file and quantity; fail loudly rather than guess
        raise QuantityError("QUANTITY_NO_BAND", f"No QTY-BND rule covers {units:,} per month.", "Fix the bands in monthly_quantity.yaml.", 409)
    t = tf.technique(band.technique_for(part_class))
    row = technique_row(t, tf, rs, float(units), part_class)
    mw = _make_with(tf, t, part_class)
    who = PLURAL[part_class]
    sentence = f"{who} at about {units:,} a month: {t.label}, because {band.reason} ({band.rule_id}, {t.rule_id})."
    note = None
    if mw is None:
        note = f"DroneCAD cannot generate {t.label} for this part yet and has no stand-in; make it from your CAD ({t.rule_id})."
    elif mw.id != t.id:
        note = f"DroneCAD cannot generate {t.label} for this part yet, so it makes the {mw.label} version meanwhile ({t.rule_id}, {mw.rule_id})."
    comp = None
    c = qf.composite
    if composite_units > 0 and part_class in c.part_classes:
        ct = tf.technique(c.technique)
        crow = technique_row(ct, tf, rs, float(composite_units), part_class)
        over = composite_units > c.max_units_per_month_count
        comp = {"rule_id": c.rule_id, "rule_version": c.version, "variant": c.variant, "units_per_month": composite_units,
                "technique": {"id": ct.id, "label": ct.label, "rule_id": ct.rule_id, "verdict": crow["verdict"], "generator_method": ct.generator_method},
                "above_limit": over, "max_units_per_month": c.max_units_per_month_count,
                "sentence": (f"The {composite_units:,} composite units a month: {ct.label}, because {c.reason} ({c.rule_id}, {ct.rule_id})."
                             if not over else
                             f"{composite_units:,} composite units a month is above the {c.max_units_per_month_count:,} limit of {c.rule_id}; "
                             f"{ct.label} is not recommended at that rate ({ct.rule_id}).")}
    return {"part_class": part_class, "units_per_month": units, "band": _band_dict(band),
            "technique": {"id": t.id, "label": t.label, "rule_id": t.rule_id, "rule_version": t.version, "process_family": t.process_family,
                          "verdict": row["verdict"], "reasons": row["reasons"], "generator_method": t.generator_method,
                          "tooling_required": t.tooling_required, "lead_time_class": t.lead_time_class},
            "make_with": None if mw is None else {"id": mw.id, "label": mw.label, "rule_id": mw.rule_id, "generator_method": mw.generator_method},
            "sentence": sentence, "note": note, "tooling": _tooling(rs, row, units), "composite": comp}


def recommend(rs, units, part_class: Optional[str] = None, composite_units=0) -> dict:
    """Recommendation for one part class, or every part class when none is given."""
    from dronecad.rules.techniques_model import PART_CLASSES
    from dronecad.techniques.catalogue import UPLOAD_CLASS
    n, c = check_quantity(rs, units, composite_units)
    # an upload's own class (e.g. 'horizontal_tail') maps to its technique part class ('tail'), as the technique screen does
    if part_class and part_class not in PART_CLASSES:
        part_class = UPLOAD_CLASS.get(part_class, part_class)
    classes = [part_class] if part_class else list(PART_CLASSES)
    return {"ruleset_id": rs.ruleset_id, "placeholder": "monthly_quantity.yaml" in rs.placeholder_files, "units_per_month": n,
            "composite_units_per_month": c, "recommendations": [recommend_class(rs, n, k, c) for k in classes], "disclaimer": DISCLAIMER}


def bands_table(rs) -> list[dict]:
    """Every band with its technique per part class (the table on the Advanced panel and in docs)."""
    from dronecad.rules.techniques_model import PART_CLASSES
    qf = require(rs)
    tf = rs.techniques
    out = []
    for b in qf.bands:
        row = _band_dict(b)
        row["processes"] = {}
        for k in PART_CLASSES:
            t = tf.technique(b.technique_for(k))
            row["processes"][k] = {"id": t.id, "label": t.label, "rule_id": t.rule_id}
        out.append(row)
    return out


def classify(rec: Optional[dict], chosen_technique_id: str) -> dict:
    """Whether a person's choice follows the recommendation. `rec` = recommend_class(...) or None (quantity not set / no class)."""
    if rec is None:
        return {"basis": "no_quantity", "override": False}
    ok = {rec["technique"]["id"]} | ({rec["make_with"]["id"]} if rec["make_with"] else set())
    if rec.get("composite") and not rec["composite"]["above_limit"]:       # the project states composite units: composite follows too
        ok.add(rec["composite"]["technique"]["id"])
    follows = chosen_technique_id in ok
    return {"basis": "quantity", "override": not follows, "units_per_month": rec["units_per_month"], "band_rule_id": rec["band"]["rule_id"],
            "recommended_technique_id": rec["technique"]["id"], "recommended_rule_id": rec["technique"]["rule_id"],
            "make_with_technique_id": rec["make_with"]["id"] if rec["make_with"] else None, "chosen_technique_id": chosen_technique_id,
            "sentence": rec["sentence"]}
