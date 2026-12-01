"""The inspection and quality plan: characteristics, stacks, sampling / SPC / gauge R&R, control plan, incoming and tooling
inspection, weigh-and-balance acceptance and the QC checkpoint list. Pure function of (parts, rules, volume, balance, stored
choices). Deterministic: sorted inputs, sequential numbering, no randomness, no clock."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from . import CHECKPOINT_ID_PATTERN, DISCLAIMER, QualityError, checkpoint_id
from .characteristics import (CLASS_ORDER, Builder, QPart, _f, _r, category, datum_scheme, final_characteristics, mating_interfaces,
                              machined_characteristics, number, part_characteristics, pick_gauge)
from .sampling import SamplingError, lot_size, sample_plan
from .stacks import build_stacks


@dataclass
class QualityInput:
    parts: list[QPart]
    volume_per_month: float
    target: dict = field(default_factory=dict)              # {kind, id, title}
    summary: dict = field(default_factory=dict)             # design summary (kind, spar_axis_mm, control_surfaces ...)
    balance: Optional[dict] = None                          # dronecad.mass.balance report (designs)
    balance_note: Optional[str] = None                      # why there is no balance report
    contacts: list = field(default_factory=list)            # uploads: (i, j) index pairs of touching parts (sorted parts order)
    choices: Optional[dict] = None                          # stored accepted choices {volume_per_month, class_overrides, accepted, note, by, at}
    notes: list = field(default_factory=list)


def _band_factor(q, vpm: float):
    b = next((b for b in q.sampling.lots.volume_bands if vpm <= b.up_to_aircraft_per_month_count), q.sampling.lots.volume_bands[-1])
    return b.interval_factor_ratio, b


def _station_for(q, stage: str, family: Optional[str], purchased: bool):
    st = q.stations.list
    if stage in ("incoming", "assembly", "final", "tooling"):
        return next(s for s in st if s.stage == stage)
    s = next((s for s in st if s.stage == "part" and family and family in s.process_families), None)
    if s is None:
        return next(s for s in st if s.stage == "incoming") if purchased or not family else None
    return s


def _plan_text(cp, plan: Optional[dict], every: int) -> str:
    fin = "100 % at final check" if cp.final_inspection == "hundred_percent" else (
        f"lot sample n = {plan['sample_size']} (Ac {plan['accept']} / Re {plan['reject']}, level {plan['inspection_level']}, AQL {plan['aql_column_pct']:g} %)"
        if plan else "sampling plan not available")
    return f"first {cp.first_off_count} of each run; then 1 every {every}; {fin}"


def quality_plan(inp: QualityInput, rs) -> dict:
    q = rs.quality
    if q is None:
        raise QualityError("QUALITY_RULES_MISSING", f"Rule set {rs.ruleset_id} has no quality.yaml, so no characteristic classes, gauges, "
                           "stack limits or sampling tables are defined.", "Add config/rules/quality.yaml (shipped with DroneCAD) through the rule approval flow.")
    if not inp.parts:
        raise QualityError("NO_PARTS", "There are no parts to plan inspection for.", "Confirm the upload (or wait for the design to be READY) first.")
    vpm = inp.volume_per_month
    if not (isinstance(vpm, (int, float)) and math.isfinite(vpm) and 0 < vpm <= 10_000_000):
        raise QualityError("BAD_VOLUME", f"Volume {vpm!r} aircraft/month is not usable.", "Give a positive number up to 10,000,000.")
    findings: list[dict] = []
    parts = sorted(inp.parts, key=lambda p: p.part_no)
    summ = inp.summary or {}
    wing_like = summ.get("kind") in ("wing", "horizontal_tail", "vertical_tail") or any(p.source == "upload" and p.kind in ("wing", "horizontal_tail", "vertical_tail") for p in parts)
    if rs.dfm is None:
        findings.append(_f("quality.process_tolerance", "WARN", "dfm_processes.yaml is missing: process-achievable tolerances are unknown, so only "
                           "functional tolerances are set.", None, None, "Add config/rules/dfm_processes.yaml."))
    B = Builder(rs, findings)
    datums, cats = {}, {}
    for p in parts:
        cats[p.part_no] = category(p, wing_like)
        datums[p.part_no] = datum_scheme(p, cats[p.part_no], q, summ)
        part_characteristics(B, p, cats[p.part_no], wing_like, summ, datums[p.part_no])
        machined_characteristics(B, p, datums[p.part_no])          # CNC machined parts (cnc.yaml CNC-QC-*), no-op otherwise
    if inp.contacts and rs.dfm is not None:
        mating_interfaces(B, parts, inp.contacts)
    unit = QPart("UNIT", "Finished aircraft (per unit)", "unit", 1)
    known = [p.mass_g * p.qty for p in parts if p.mass_g is not None]
    final_characteristics(B, unit, inp.balance, sum(known) if known and len(known) == len(parts) else None, findings)
    if inp.balance is None and inp.balance_note:
        findings.append(_f("quality.balance", "WARN", f"Weigh-and-balance limits not derived: {inp.balance_note}", q.weigh_and_balance.rule_id, None,
                           "Fix the balance report (Balance tab) so final inspection gets CG and mass acceptance limits."))
    chars = B.items
    number(chars)
    by_key = {c["key"]: c for c in chars}

    # stored reclassification choices (who / when recorded)
    ch = inp.choices or {}
    for key, cls in sorted((ch.get("class_overrides") or {}).items()):
        c = by_key.get(key)
        if c is None:
            findings.append(_f("quality.choice", "WARN", f"Stored reclassification of '{key}' does not match any characteristic of this plan (the design "
                               "changed?).", None, None, "Review the stored choices and save them again."))
            continue
        if cls != c["classification"]:
            c["notes"].append(f"Reclassified {c['classification']} -> {cls} by {ch.get('by')} at {ch.get('at')} (rule default {c['classification_rule_id']}).")
            c["classification"] = cls
            c["reclassified"] = True

    # grouped WARN findings (one per cause, not per hole)
    for kind, pns in sorted(B.missing_rules.items()):
        findings.append(_f("quality.rule_missing", "WARN", f"quality.yaml has no characteristic rule for '{kind}' ({len(pns)} characteristic(s) on "
                           f"{', '.join(sorted(set(pns))[:6])}): classified 'minor' by default, tolerance from the process only.", None, sorted(set(pns))[0],
                           f"Add a characteristics entry with kind '{kind}' to quality.yaml."))
    grp: dict = {}
    for c in chars:
        if c["capability"] == "needs_secondary_operation":
            grp.setdefault((c["kind"], c["process"]), []).append(c)
    for (kind, proc), cs in sorted(grp.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        c0 = cs[0]
        findings.append(_f("quality.capability", "WARN", f"{len(cs)} '{kind}' characteristic(s) need +/-{c0['tol_plus']:g} mm but process {proc} achieves "
                           f"+/-{c0['process_tol']:g} mm ({', '.join(x['id'] for x in cs[:8])}{' ...' if len(cs) > 8 else ''}).",
                           c0["classification_rule_id"], c0["part_no"], "Put the tight tolerance in a jig-drilled / reamed secondary operation (one controlled "
                           "interface), or choose a more capable process; confirm with a capability study (Cpk) before production.", c0["location_mm"]))
    nogauge = [c for c in chars if c["band"] is not None and c["gauge"]["gauge"] is None]
    if nogauge:
        findings.append(_f("quality.gauge", "WARN", f"{len(nogauge)} characteristic(s) have no gauge in quality.yaml that meets the "
                           f"{q.gauging.minimum_tolerance_to_accuracy_ratio:g}:1 accuracy rule: " + "; ".join(f"{c['id']} {c['name']} (band {c['band']:g})"
                                                                                                           for c in nogauge[:6]), q.gauging.rule_id, nogauge[0]["part_no"],
                           "Add a more accurate gauge to quality.yaml or review the tolerance."))
    fallback = [c for c in chars if c["gauge"].get("rule") and c["gauge"]["rule"] != f"{q.gauging.preferred_tolerance_to_accuracy_ratio:g}:1"]
    if fallback:
        findings.append(_f("quality.gauge", "WARN", f"{len(fallback)} characteristic(s) only meet the {q.gauging.minimum_tolerance_to_accuracy_ratio:g}:1 "
                           f"gauge-accuracy rule, not {q.gauging.preferred_tolerance_to_accuracy_ratio:g}:1: " + ", ".join(c["id"] for c in fallback[:10]),
                           q.gauging.rule_id, fallback[0]["part_no"], "Acceptable with a gauge R&R study; otherwise use a more accurate gauge."))
    notol = [c for c in chars if c["band"] is None]
    if notol:
        findings.append(_f("quality.tolerance", "WARN", f"{len(notol)} characteristic(s) have no tolerance (no DFM process for the part): "
                           + ", ".join(f"{c['id']} ({c['part_no']})" for c in notol[:8]), None, notol[0]["part_no"],
                           "Choose a process in the production plan (or confirm the body's process family) so a process tolerance applies."))

    stacks = build_stacks(chars, rs, findings)

    # ---- stations, sampling, SPC, checkpoints
    factor, band = _band_factor(q, vpm)
    lots = q.sampling.lots
    fam = {p.id: p.family for p in (rs.dfm.processes if rs.dfm else [])}
    pinfo = {p.part_no: p for p in parts}
    pinfo["UNIT"] = unit
    class_rules = {}
    for cls in ("critical", "major", "minor"):
        cp = q.class_plan(cls)
        class_rules[cls] = {"classification": cls, "rule_id": cp.rule_id, "rule_version": cp.version, "final_inspection": cp.final_inspection,
                            "inspection_level": cp.inspection_level, "aql_pct": cp.aql_pct,
                            "in_process_every": max(1, int(round(cp.in_process_interval_count * factor))), "first_off": cp.first_off_count,
                            "spc_chart": cp.spc_chart, "subgroup_size": cp.subgroup_size_count,
                            "subgroup_every": max(1, int(round(cp.subgroup_interval_count * factor))), "cpk_target": cp.cpk_target_ratio,
                            "gauge_rr_max_pct": cp.gauge_rr_max_pct, "gauge_rr_marginal_pct": cp.gauge_rr_marginal_pct, "reaction_plan": cp.reaction_plan,
                            "count": sum(1 for c in chars if c["classification"] == cls)}

    def plan_for(cls: str, lot: int) -> Optional[dict]:
        cp = q.class_plan(cls)
        if cp.final_inspection == "hundred_percent":
            return {"lot_size": lot, "sample_size": lot, "hundred_percent": True, "accept": 0, "reject": 1, "rule_ids": [cp.rule_id],
                    "inspection_level": None, "aql_column_pct": None, "notes": ["100 % inspection by the class plan."]}
        try:
            r = sample_plan(q.sampling, lot, cp.inspection_level, cp.aql_pct)
            r["rule_ids"] = r["rule_ids"] + [cp.rule_id]
            return r
        except SamplingError as e:
            findings.append(_f("quality.sampling", "WARN", f"{e.code}: {e.message}", cp.rule_id, None, e.hint))
            return None

    station_of: dict[str, object] = {}
    for c in chars:
        p = pinfo.get(c["part_no"])
        famx = fam.get(p.process_id) if p and p.process_id else None
        s = _station_for(q, c["stage"], famx, bool(p and p.purchased))
        if s is None:
            s = next(x for x in q.stations.list if x.stage == "part")
            c["notes"].append(f"No station lists process family '{famx}'; checked at {s.code} ({q.stations.rule_id}).")
        station_of[c["id"]] = s
        c["station"] = s.code
        qty = p.qty if p else 1
        lot = lot_size(qty, vpm, lots.deliveries_per_month_count if c["stage"] == "incoming" else lots.lots_per_month_count)
        c["lot_size"] = lot
        c["sample"] = plan_for(c["classification"], lot)
        cr = class_rules[c["classification"]]
        if c["stage"] == "final":
            c["frequency"] = "every unit (100 %)"
        elif c["stage"] == "incoming":
            sp_ = c["sample"]
            c["frequency"] = (f"every delivery lot ({lot} pcs): " + ("100 %" if sp_ and sp_.get("hundred_percent") else
                              f"n = {sp_['sample_size']} (Ac {sp_['accept']} / Re {sp_['reject']}, level {sp_['inspection_level']}, AQL {sp_['aql_column_pct']:g} %)"
                              if sp_ else "sampling plan not available"))
        else:
            c["frequency"] = _plan_text(q.class_plan(c["classification"]), c["sample"], cr["in_process_every"])
        # SPC
        if c["spc_candidate"] and cr["spc_chart"] != "none" and c["band"]:
            g = c["gauge"] if c["gauge"].get("data") == "variable" else pick_gauge(q, c["measurement"], c["band"], abs(c["nominal"] or 0) or c["band"],
                                                                                     [x.id for x in q.gauges if x.data == "variable"])
            per_month = qty * vpm
            c["spc"] = {"chart": "X-bar / R", "subgroup_size": cr["subgroup_size"], "every_parts": cr["subgroup_every"],
                        "subgroups_per_month": _r(per_month / cr["subgroup_every"], 1), "cpk_target": cr["cpk_target"], "gauge": g.get("gauge"),
                        "control_limits": "from the first 25 subgroups after first-article approval; recalculate after any process change",
                        "rule_id": cr["rule_id"]}
        else:
            c["spc"] = None
    # incoming plan (purchased parts by kind, raw materials by the processes used)
    incoming = []
    for inc in q.incoming:
        ps = [p for p in parts if p.purchased and p.kind in inc.part_kinds] + [p for p in parts if p.process_id in inc.dfm_processes and p.kind not in inc.part_kinds]
        if not ps:
            continue
        piece = any(p.kind in inc.part_kinds for p in ps)
        qty = sum(p.qty for p in ps if p.kind in inc.part_kinds) if piece else None
        sp = None
        if piece:
            try:
                sp = sample_plan(q.sampling, lot_size(qty, vpm, lots.deliveries_per_month_count), inc.inspection_level, inc.aql_pct)
            except SamplingError as e:
                findings.append(_f("quality.sampling", "WARN", f"{e.code}: {e.message}", inc.rule_id, None, e.hint))
        incoming.append({"category": inc.category, "rule_id": inc.rule_id, "rule_version": inc.version, "description": inc.description,
                         "certificate": inc.certificate, "checks": list(inc.checks), "parts": sorted({p.part_no for p in ps}),
                         "processes": sorted({p.process_id for p in ps if p.process_id}), "kind": "piece parts" if piece else "material lots",
                         "qty_per_month": None if qty is None else _r(qty * vpm, 0), "sample": sp,
                         "frequency": (f"every delivery ({lots.deliveries_per_month_count}/month): n = {sp['sample_size']} (Ac {sp['accept']} / Re {sp['reject']})"
                                       if sp else "every supplier material lot: certificate check + listed tests before release to production")})
    # checkpoints: part / incoming / assembly per (station, part); final one per unit; then incoming materials and tooling
    groups: dict = {}
    for c in chars:
        if c["stage"] == "incoming" and any(c["part_no"] in inc_["parts"] for inc_ in incoming):
            continue                                            # listed under its incoming category checkpoint below
        groups.setdefault((c["station"], c["part_no"] if c["stage"] != "final" else "UNIT", c["stage"]), []).append(c)
    st_order = {s.code: i for i, s in enumerate(q.stations.list)}
    cps = []
    for (stn, pno, stage), cs in sorted(groups.items(), key=lambda kv: (st_order[kv[0][0]], kv[0][1], kv[0][2])):
        cls = min((c["classification"] for c in cs), key=lambda x: CLASS_ORDER[x])
        p = pinfo.get(pno)
        if stage == "final":
            freq = "every unit (100 %)"
        elif len({c["classification"] for c in cs}) == 1:
            freq = cs[0]["frequency"]
        else:
            freq = "; ".join(f"{k}: {class_rules[k]['final_inspection'].replace('_', ' ')}, 1 every {class_rules[k]['in_process_every']} in process"
                             for k in sorted({c['classification'] for c in cs}, key=lambda x: CLASS_ORDER[x]))
        cps.append({"station": stn, "stage": stage, "part_no": pno, "title": f"{'Inspect' if stage != 'final' else 'Weigh and balance'} "
                    f"{p.name if p else pno} ({pno})", "characteristic_ids": [c["id"] for c in cs], "classification": cls,
                    "frequency": freq,
                    "gauges": sorted({c["gauge"]["gauge"] for c in cs if c["gauge"].get("gauge")}),
                    "reaction_plan": class_rules[cls]["reaction_plan"],
                    "rule_ids": sorted({r for c in cs for r in c["rule_ids"][:1]} | {class_rules[cls]["rule_id"], q.stations.rule_id})})
    stn_inc = next(s for s in q.stations.list if s.stage == "incoming")
    for inc in incoming:
        ics = [c for c in chars if c["stage"] == "incoming" and c["part_no"] in inc["parts"]]
        inc["characteristics"] = [c["id"] for c in ics]
        cps.append({"station": stn_inc.code, "stage": "incoming", "part_no": None, "title": f"Incoming: {inc['category'].replace('_', ' ')} "
                    f"({', '.join(inc['parts'][:4])}{' ...' if len(inc['parts']) > 4 else ''})", "characteristic_ids": [c["id"] for c in ics],
                    "classification": min([c["classification"] for c in ics] or ["major"], key=lambda x: CLASS_ORDER[x]),
                    "frequency": inc["frequency"], "gauges": sorted({c["gauge"]["gauge"] for c in ics if c["gauge"].get("gauge")}), "reaction_plan": "Quarantine the delivery / material lot; return to supplier or 100 % sort; "
                    "supplier corrective action request.", "rule_ids": [inc["rule_id"], q.stations.rule_id]})
    # tooling
    tooling = []
    procs = {p.id: p for p in (rs.dfm.processes if rs.dfm else [])}
    classes = sorted(q.tooling, key=lambda t: t.max_shots_count)
    for p in parts:
        pr = procs.get(p.process_id or "")
        if p.purchased or pr is None or pr.tooling_cost_max_eur <= 0:
            continue
        tc = next((t for t in classes if t.max_shots_count >= pr.tool_life_shots_count), classes[-1] if classes else None)
        if tc is None:
            continue
        shots = p.qty * vpm / max(1, pr.cavities_count)
        fa = q.first_article
        tooling.append({"part_no": p.part_no, "process": pr.id, "process_rule_id": pr.rule_id, "tool_life_shots": pr.tool_life_shots_count,
                        "cavities": pr.cavities_count, "tool_class": tc.tool_class, "rule_id": tc.rule_id, "shots_per_month": _r(shots, 0),
                        "wear_check_every_shots": tc.wear_check_interval_shots_count,
                        "wear_checks_per_month": _r(shots / tc.wear_check_interval_shots_count, 2),
                        "first_off": f"full first-article inspection of {fa.parts_per_cavity_count} part(s) per cavity "
                                     f"({fa.parts_per_cavity_count * pr.cavities_count} parts) on every new or modified tool ({fa.rule_id})",
                        "checks": list(tc.checks), "rule_ids": [tc.rule_id, fa.rule_id, pr.rule_id]})
    stn_t = next(s for s in q.stations.list if s.stage == "tooling")
    for t in tooling:
        cps.append({"station": stn_t.code, "stage": "tooling", "part_no": t["part_no"], "title": f"Tool {t['tool_class']} for {t['part_no']} ({t['process']}): "
                    "first-off and wear check", "characteristic_ids": [c["id"] for c in chars if c["part_no"] == t["part_no"] and c["classification"] != "minor"],
                    "classification": "major", "frequency": f"first-off on every new / modified tool; wear check every {t['wear_check_every_shots']:,} shots "
                    f"(~{t['wear_checks_per_month']:g}/month)", "gauges": [], "reaction_plan": "Stop the tool; repair / re-qualify (first-off FAI) before restart.",
                    "rule_ids": t["rule_ids"] + [q.stations.rule_id]})
    cps.sort(key=lambda c: (st_order[c["station"]], c["part_no"] or "", c["title"]))
    count: dict[str, int] = {}
    for cp_ in cps:
        count[cp_["station"]] = count.get(cp_["station"], 0) + 1
        cp_["id"] = checkpoint_id(cp_["station"], count[cp_["station"]])
        cp_["station_name"] = next(s.name for s in q.stations.list if s.code == cp_["station"])
        for cid in cp_["characteristic_ids"]:
            c = next(x for x in chars if x["id"] == cid)
            if cp_["stage"] != "tooling":
                c["checkpoint"] = cp_["id"]
    # gauge R&R reminders
    grr: dict = {}
    for c in chars:
        for gg in (c["gauge"], (c.get("spc") or {})):
            gid = gg.get("gauge")
            if not gid or c["classification"] == "minor":
                continue
            g = q.gauge(gid)
            e = grr.setdefault(gid, {"gauge": gid, "gauge_type": g.gauge_type, "data": g.data, "rule_id": g.rule_id, "characteristics": [], "classes": set()})
            if c["id"] not in e["characteristics"]:
                e["characteristics"].append(c["id"])
            e["classes"].add(c["classification"])
    gauge_rr = []
    for gid, e in sorted(grr.items()):
        cls = min(e["classes"], key=lambda x: CLASS_ORDER[x])
        cr = class_rules[cls]
        study = ("Attribute agreement analysis (e.g. 30-50 parts incl. borderline parts, 3 appraisers x 2 trials)" if e["data"] == "attribute" else
                 "Variable gauge R&R (e.g. 10 parts x 3 operators x 3 trials, ANOVA or average-and-range)")
        gauge_rr.append({"gauge": gid, "gauge_type": e["gauge_type"], "data": e["data"], "characteristics": e["characteristics"], "classification": cls,
                         "study": study, "accept_max_pct": cr["gauge_rr_max_pct"], "marginal_max_pct": cr["gauge_rr_marginal_pct"],
                         "rule_ids": [e["rule_id"], cr["rule_id"]],
                         "text": f"REMINDER: {study} on {gid} before production; %GRR <= {cr['gauge_rr_max_pct']:g} % accept, <= {cr['gauge_rr_marginal_pct']:g} % "
                                 "marginal (decide), above = not acceptable. This plan does not qualify the measurement system."})
    # control plan rows
    control = []
    for c in chars:
        cr = class_rules[c["classification"]]
        sp = c.get("sample")
        control.append({"checkpoint": c.get("checkpoint"), "station": c["station"], "process_step": f"{station_of[c['id']].name} - {c['part_name']}",
                        "part_no": c["part_no"], "characteristic": c["id"], "description": c["name"], "classification": c["classification"],
                        "nominal": c["nominal"], "lower": c["lower"], "upper": c["upper"], "unit": c["unit"],
                        "method": (f"{c['gauge']['gauge']} ({c['gauge']['rule_id']}, {c['gauge']['rule']})" if c["gauge"].get("gauge") else "NO GAUGE - see findings"),
                        "sample_size": "100 %" if (sp and sp.get("hundred_percent")) or c["stage"] == "final" else (sp["sample_size"] if sp else None),
                        "frequency": c["frequency"], "spc": f"X-bar/R n={c['spc']['subgroup_size']} every {c['spc']['every_parts']}, Cpk >= {c['spc']['cpk_target']:g}"
                        if c.get("spc") else "", "reaction_plan": cr["reaction_plan"], "rule_ids": c["rule_ids"]})
    # sampling by volume (scenarios)
    vols = sorted({float(v) for v in ((rs.dfm.plant.default_volumes_per_month_count if rs.dfm else []) or [])} | {float(vpm)})
    by_volume = []
    for v in vols:
        row = {"aircraft_per_month": v, "production_lot_per_aircraft_item": lot_size(1, v, lots.lots_per_month_count), "classes": {}}
        f_, _ = _band_factor(q, v)
        for cls in ("critical", "major", "minor"):
            cp = q.class_plan(cls)
            lot = row["production_lot_per_aircraft_item"]
            if cp.final_inspection == "hundred_percent":
                pl = {"sample_size": lot, "hundred_percent": True, "accept": 0, "reject": 1}
            else:
                try:
                    pl = sample_plan(q.sampling, lot, cp.inspection_level, cp.aql_pct)
                except SamplingError:
                    pl = None
            row["classes"][cls] = {"sample_size": pl["sample_size"] if pl else None, "accept": pl["accept"] if pl else None,
                                   "reject": pl["reject"] if pl else None, "hundred_percent": bool(pl and pl.get("hundred_percent")),
                                   "code_letter": (pl or {}).get("plan_letter"), "in_process_every": max(1, int(round(cp.in_process_interval_count * f_)))}
        by_volume.append(row)
    fa = q.first_article
    fai = {"rule_id": fa.rule_id, "rule_version": fa.version, "triggers": list(fa.triggers), "parts_per_cavity": fa.parts_per_cavity_count,
           "characteristics": [c["id"] for c in chars], "count": len(chars),
           "instruction": "Measure every characteristic on the FAI form (FAI gauge column), attach material certificates and the process "
                          "parameters, sign off before series production. AS9102-style layout for reference only."}
    order = {"FAIL": 0, "WARN": 1, "PASS": 2}
    findings.sort(key=lambda f: (order.get(f["status"], 3), f["check"], f["part_no"] or "", f["message"]))
    used = sorted({r for c in chars for r in c["rule_ids"] if r} | {r for s in stacks for r in s.get("rule_ids", [])} |
                  {cr["rule_id"] for cr in class_rules.values()} | {q.sampling.code_letters.rule_id, q.sampling.single_normal.rule_id, lots.rule_id,
                                                                     q.stations.rule_id, fa.rule_id, q.datum_schemes.rule_id, q.tolerance_model.rule_id}
                  | {i["rule_id"] for i in incoming} | {r for t in tooling for r in t["rule_ids"]})
    counts = {k: sum(1 for c in chars if c["classification"] == k) for k in ("critical", "major", "minor")}
    st_counts = {k: sum(1 for s in stacks if s["status"] == k) for k in ("PASS", "WARN", "FAIL", "NOT_APPLICABLE")}
    return {
        "disclaimer": DISCLAIMER, "ruleset_id": rs.ruleset_id, "placeholder_rules": "quality.yaml" in rs.placeholder_files,
        "target": inp.target, "volume": {"aircraft_per_month": vpm, "aircraft_per_year": vpm * 12, "interval_factor": factor,
                                         "volume_band_up_to": band.up_to_aircraft_per_month_count, "lots_per_month": lots.lots_per_month_count,
                                         "deliveries_per_month": lots.deliveries_per_month_count, "rule_id": lots.rule_id},
        "summary": {"characteristics": len(chars), **counts, "parts": len(parts), "checkpoints": len(cps), "stacks": st_counts,
                    "findings": {k: sum(1 for f in findings if f["status"] == k) for k in ("PASS", "WARN", "FAIL")},
                    "spc_characteristics": sum(1 for c in chars if c.get("spc"))},
        "characteristics": chars, "datums": [{"part_no": k, **v} for k, v in sorted(datums.items())], "stacks": stacks,
        "class_plans": [class_rules[k] for k in ("critical", "major", "minor")], "sampling_by_volume": by_volume,
        "spc": [{"characteristic": c["id"], "name": c["name"], "part_no": c["part_no"], **c["spc"]} for c in chars if c.get("spc")],
        "gauge_rr": gauge_rr, "control_plan": control, "incoming": incoming, "tooling": tooling, "first_article": fai,
        "checkpoints": cps,
        "checkpoint_scheme": {"format": "QC-<station>-<nn>", "regex": CHECKPOINT_ID_PATTERN.pattern, "rule_id": q.stations.rule_id,
                              "stations": [{"code": s.code, "name": s.name, "stage": s.stage, "process_families": list(s.process_families)} for s in q.stations.list],
                              "stability": "Ids are sequential per station in plan order: stable for the same design version, rule set and stored choices. "
                                           "Reference them together with the characteristic keys (part|kind|n); see docs/QUALITY_PLAN.md."},
        "findings": findings, "choices": inp.choices, "notes": list(inp.notes),
        "rule_ids_used": used,
    }
