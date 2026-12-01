"""Suitability screening of the manufacturing techniques (pure functions, no I/O).

Verdict per technique = the worst of three rule-based tests (TEC-SEL-001 + the technique's own rule):
  1. part class  : the class is in applies_to, else not_suitable;
  2. volume      : inside [volume_min, volume_max] -> recommended; inside [min / possible_band_factor, max x possible_band_factor] ->
                   possible; further out -> not_suitable;
  3. DFM (only when a measured part is given): the existing dronecad.dfm.plan.feasibility of the part against each of the technique's
     primary DFM processes. A FAIL of a 'blocking' check (envelope, shape, tube) in EVERY primary process -> not_suitable; any other
     FAIL in every process -> possible (the change needed is listed). No DFM process / no dfm_processes.yaml -> 'not checked' (info).
A technique without a generator ('definition_only') keeps its verdict but is marked generator_available = false with the technique
to use meanwhile. Every reason carries the rule id it comes from.
"""
from __future__ import annotations

import math
from typing import Optional

from . import DISCLAIMER, TechniqueError

VERDICTS = ("recommended", "possible", "not_suitable")
RANK = {v: i for i, v in enumerate(VERDICTS)}
UPLOAD_CLASS = {"wing": "wing", "horizontal_tail": "tail", "vertical_tail": "tail", "control_surface": "control_surface",
                "fuselage": "fuselage", "component": "fittings"}
ROLE_CLASS = {"rib_plate": "rib_plate", "spar_tube": "spar", "hardware": "fittings", "complex": "fittings"}
LEAD_TIME_TEXT = {"days": "days", "weeks": "weeks", "months": "months"}


def _reason(code: str, effect: str, text: str, rule) -> dict:
    return {"code": code, "effect": effect, "text": text, "rule_id": getattr(rule, "rule_id", None), "rule_version": getattr(rule, "version", None)}


def volume_test(t, sel, vpm: float) -> tuple[str, dict, float]:
    """(verdict, reason, distance) - distance = log10 distance outside the window (0 inside), used for sorting."""
    lo, hi, k = t.volume_min_per_month_count, t.volume_max_per_month_count, sel.possible_band_factor
    if lo <= vpm <= hi:
        return "recommended", _reason("VOLUME_IN_WINDOW", "ok", f"{vpm:,.0f} per month is inside the {lo:,}-{hi:,} per month window.", t), 0.0
    d = math.log10(lo / vpm) if vpm < lo else math.log10(vpm / hi)
    if lo / k <= vpm <= hi * k:
        side = "below" if vpm < lo else "above"
        return "possible", _reason("VOLUME_NEAR_WINDOW", "lowers", f"{vpm:,.0f} per month is {side} the {lo:,}-{hi:,} window but within x{k:g} of it "
                                   f"({sel.rule_id}).", sel), d
    side = "below" if vpm < lo else "above"
    return "not_suitable", _reason("VOLUME_OUTSIDE", "blocks", f"{vpm:,.0f} per month is far {side} the {lo:,}-{hi:,} window (more than x{k:g} "
                                   f"away, {sel.rule_id}).", sel), d


def dfm_test(t, sel, rs, part) -> tuple[str, list[dict], list[dict]]:
    """(verdict, reasons, per-process rows) from dronecad.dfm.plan.feasibility (reused, not duplicated)."""
    from dronecad.dfm.plan import feasibility
    if not t.dfm_processes:
        return "recommended", [_reason("DFM_NOT_CHECKED", "info", "No DFM process rule exists for this technique, so the envelope and shape were not "
                                       "checked.", t)], []
    if rs.dfm is None:
        return "recommended", [_reason("DFM_RULES_MISSING", "info", "dfm_processes.yaml is missing: envelope and shape were not checked.", sel)], []
    procs = {p.id: p for p in rs.dfm.processes}
    rows, blocked, failed = [], 0, 0
    reasons: list[dict] = []
    for pid in t.dfm_processes:
        proc = procs[pid]
        status, fs, _facts = feasibility(part, proc)
        fails = [f for f in fs if f["status"] == "FAIL"]
        block = [f for f in fails if f["check"] in sel.blocking_dfm_checks]
        rows.append({"process": pid, "rule_id": proc.rule_id, "status": status, "envelope_mm": list(proc.max_envelope_mm),
                     "fails": [{"check": f["check"], "message": f["message"], "rule_id": f["rule_id"]} for f in fails]})
        blocked += bool(block)
        failed += bool(fails)
    if blocked == len(t.dfm_processes):
        first = next(f for r in rows for f in r["fails"] if f["check"] in sel.blocking_dfm_checks)
        reasons.append({"code": "DFM_BLOCKED", "effect": "blocks", "text": f"{first['message']} (every listed process: {', '.join(t.dfm_processes)}; "
                        f"{sel.rule_id})", "rule_id": first["rule_id"], "rule_version": None})
        return "not_suitable", reasons, rows
    if failed == len(t.dfm_processes):
        first = next(f for r in rows for f in r["fails"])
        reasons.append({"code": "DFM_CHANGES_NEEDED", "effect": "lowers", "text": f"Needs a design change: {first['message']}", "rule_id": first["rule_id"],
                        "rule_version": None})
        return "possible", reasons, rows
    ok = next(r for r in rows if not r["fails"])
    reasons.append({"code": "DFM_FITS", "effect": "ok", "text": f"The part fits the {ok['process']} envelope {' x '.join(f'{v:g}' for v in ok['envelope_mm'])} mm "
                    "and its shape limits.", "rule_id": ok["rule_id"], "rule_version": None})
    return "recommended", reasons, rows


def technique_row(t, tf, rs, vpm: float, part_class: Optional[str], part=None, index: int = 0) -> dict:
    sel = tf.selection
    verdicts, reasons = [], []
    if part_class is not None:
        if part_class in t.applies_to:
            reasons.append(_reason("CLASS_OK", "ok", f"Makes {part_class.replace('_', ' ')} parts.", t))
            verdicts.append("recommended")
        else:
            reasons.append(_reason("CLASS_NOT_MADE", "blocks", f"Does not make {part_class.replace('_', ' ')} parts (makes: "
                                   f"{', '.join(c.replace('_', ' ') for c in t.applies_to)}).", t))
            verdicts.append("not_suitable")
    v, r, dist = volume_test(t, sel, vpm)
    verdicts.append(v)
    reasons.append(r)
    dfm_rows = []
    if part is not None:
        v2, r2, dfm_rows = dfm_test(t, sel, rs, part)
        verdicts.append(v2)
        reasons += r2
    gen = t.generator_method != "definition_only"
    gen_for_class = gen and (part_class is None or part_class in t.generator_part_classes)
    if not gen:
        alt = tf.technique(t.use_instead)
        reasons.append(_reason("NO_GENERATOR", "info", f"Definition only: DroneCAD has no generator for this technique yet; use "
                               f"'{alt.label if alt else t.use_instead}' meanwhile.", t))
    elif part_class is not None and not gen_for_class and part_class in t.applies_to:
        reasons.append(_reason("GENERATOR_CLASS", "info", f"The {t.generator_method} generator does not build {part_class.replace('_', ' ')} parts yet "
                               f"(it builds: {', '.join(c.replace('_', ' ') for c in t.generator_part_classes)}).", t))
    verdict = max(verdicts, key=lambda x: RANK[x])
    procs = {p.id: p for p in rs.dfm.processes} if rs.dfm else {}
    dfm_info = [{"process": pid, "rule_id": procs[pid].rule_id, "tooling_cost_min_eur": procs[pid].tooling_cost_min_eur,
                 "tooling_cost_max_eur": procs[pid].tooling_cost_max_eur, "tooling_lead_time_weeks": procs[pid].tooling_lead_time_weeks,
                 "envelope_mm": list(procs[pid].max_envelope_mm), "machine": procs[pid].machine} for pid in t.dfm_processes if pid in procs]
    return {"id": t.id, "label": t.label, "summary": t.summary, "rule_id": t.rule_id, "rule_version": t.version,
            "applies_to": list(t.applies_to), "generator_method": t.generator_method, "generator_part_classes": list(t.generator_part_classes),
            "generator_available": gen, "generator_available_for_class": gen_for_class, "use_instead": t.use_instead,
            "dfm_processes": list(t.dfm_processes), "process_family": t.process_family,
            "volume_window": {"min_per_month": t.volume_min_per_month_count, "max_per_month": t.volume_max_per_month_count},
            "tooling_required": t.tooling_required, "lead_time_class": t.lead_time_class, "materials": list(t.materials),
            "generates": list(t.generates), "limitations": list(t.limitations), "pros": list(t.pros), "cons": list(t.cons),
            "verdict": verdict, "reasons": reasons, "volume_distance": round(dist, 4), "dfm": dfm_info, "dfm_feasibility": dfm_rows,
            "catalogue_index": index}


def evaluate(rs, *, volume_per_month: Optional[float] = None, part_class: Optional[str] = None, part=None, part_info: Optional[dict] = None) -> dict:
    """The whole catalogue screened for one volume / part class / (optional) measured dronecad.dfm.plan.PartIn. Sorted: verdict, then
    distance of the volume from the window, then catalogue order."""
    tf = rs.techniques
    if tf is None:
        raise TechniqueError("TECHNIQUES_RULES_MISSING", f"Rule set {rs.ruleset_id} has no techniques.yaml.",
                             "Add config/rules/techniques.yaml (shipped with DroneCAD) through the rule approval flow.", 409)
    from dronecad.rules.techniques_model import PART_CLASSES
    vpm = float(volume_per_month) if volume_per_month is not None else float(tf.selection.default_volume_per_month_count)
    if not (0 < vpm <= 10_000_000) or math.isnan(vpm):
        raise TechniqueError("BAD_VOLUME", f"volume_per_month must be between 0 and 10,000,000 aircraft per month (got {volume_per_month}).",
                             "Give the expected aircraft per month, e.g. 1000.")
    if part_class is not None and part_class not in PART_CLASSES:
        raise TechniqueError("UNKNOWN_PART_CLASS", f"Unknown part class '{part_class}'.", f"Use one of: {', '.join(PART_CLASSES)}.")
    rows = [technique_row(t, tf, rs, vpm, part_class, part, i) for i, t in enumerate(tf.techniques)]
    rows.sort(key=lambda r: (RANK[r["verdict"]], r["volume_distance"], r["catalogue_index"]))
    return {"ruleset_id": rs.ruleset_id, "placeholder": "techniques.yaml" in rs.placeholder_files, "selection_rule_id": tf.selection.rule_id,
            "volume_per_month": vpm, "volume_source": "request" if volume_per_month is not None else "rule default",
            "part_class": part_class, "part": part_info, "part_classes": list(PART_CLASSES), "verdicts": list(VERDICTS),
            "counts": {v: sum(1 for r in rows if r["verdict"] == v) for v in VERDICTS}, "techniques": rows, "disclaimer": DISCLAIMER}
