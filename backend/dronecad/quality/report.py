"""inspection_plan.md, control_plan.csv, characteristics.csv and the first-article inspection (FAI) form (HTML + Markdown),
all from the same plan dict. Deterministic text (no clock): the date / inspector fields of the FAI form are left blank."""
from __future__ import annotations

import csv
import html
import io

CONTROL_HEADER = ["checkpoint", "station", "process_step", "part_no", "characteristic", "description", "classification", "nominal", "lower",
                  "upper", "unit", "measurement_method", "sample_size", "frequency", "spc", "reaction_plan", "rule_ids"]
CHAR_HEADER = ["id", "key", "part_no", "part_name", "kind", "description", "classification", "nominal", "tol_minus", "tol_plus", "lower", "upper",
               "unit", "tolerance_source", "capability", "datums", "location_mm", "stage", "station", "checkpoint", "gauge_production",
               "gauge_production_rule", "gauge_fai", "required_accuracy", "gauge_ratio", "spc", "rule_ids", "notes"]


def _n(v, d=4):
    if v is None:
        return ""
    return f"{v:.{d}f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def _loc(l):
    return "" if not l else "(" + ", ".join("-" if v is None else f"{v:g}" for v in l) + ")"


def control_csv(plan: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(CONTROL_HEADER)
    for r in plan["control_plan"]:
        w.writerow([r["checkpoint"] or "", r["station"], r["process_step"], r["part_no"], r["characteristic"], r["description"], r["classification"],
                    _n(r["nominal"]), _n(r["lower"]), _n(r["upper"]), r["unit"], r["method"], r["sample_size"] if r["sample_size"] is not None else "",
                    r["frequency"], r["spc"], r["reaction_plan"], " ".join(r["rule_ids"])])
    for inc in plan["incoming"]:
        w.writerow([next((c["id"] for c in plan["checkpoints"] if c["stage"] == "incoming" and c["title"].startswith(f"Incoming: {inc['category'].replace('_', ' ')}")), ""),
                    "INC", f"Incoming - {inc['category']}", " ".join(inc["parts"]), "", "; ".join(inc["checks"]), "major", "", "", "", "",
                    inc["certificate"], (inc["sample"] or {}).get("sample_size", "per lot"), inc["frequency"], "",
                    "Quarantine the delivery / lot; return or 100 % sort; supplier corrective action.", inc["rule_id"]])
    for t in plan["tooling"]:
        w.writerow([next((c["id"] for c in plan["checkpoints"] if c["stage"] == "tooling" and c["part_no"] == t["part_no"]), ""), "TLG",
                    f"Tooling - {t['process']} ({t['tool_class']})", t["part_no"], "", "; ".join(t["checks"]), "major", "", "", "", "",
                    "first-off FAI + wear check", "", f"first-off; every {t['wear_check_every_shots']} shots", "",
                    "Stop the tool; repair and re-qualify (first-off FAI).", " ".join(t["rule_ids"])])
    return out.getvalue()


def characteristics_csv(plan: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(CHAR_HEADER)
    for c in plan["characteristics"]:
        g, f = c["gauge"], c["fai_gauge"]
        w.writerow([c["id"], c["key"], c["part_no"], c["part_name"], c["kind"], c["name"], c["classification"], _n(c["nominal"]), _n(c["tol_minus"]),
                    _n(c["tol_plus"]), _n(c["lower"]), _n(c["upper"]), c["unit"], c["tolerance_source"], c["capability"], c["datum_refs"],
                    _loc(c["location_mm"]), c["stage"], c.get("station", ""), c.get("checkpoint") or "", g.get("gauge") or "", g.get("rule") or "",
                    f.get("gauge") or "", _n(g.get("required_accuracy")), _n(g.get("ratio")),
                    (f"X-bar/R n={c['spc']['subgroup_size']} every {c['spc']['every_parts']} Cpk>={c['spc']['cpk_target']}" if c.get("spc") else ""),
                    " ".join(c["rule_ids"]), " | ".join(c["notes"])])
    return out.getvalue()


def _tbl(head: list[str], rows: list[list]) -> str:
    esc = lambda s: str(s).replace("|", "/").replace("\n", " ")
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(esc(x) for x in r) + " |" for r in rows]) + "\n"


def plan_markdown(plan: dict, title: str) -> str:
    s, v = plan["summary"], plan["volume"]
    L = [f"# Inspection and quality plan - {title}", "",
         f"> **{plan['disclaimer']}**", "",
         f"Rule set `{plan['ruleset_id']}`" + (" - **PLACEHOLDER rule values** (quality.yaml)" if plan["placeholder_rules"] else "") +
         f". Volume **{v['aircraft_per_month']:,.0f} aircraft/month** ({v['aircraft_per_year']:,.0f}/year); {v['lots_per_month']} production lots and "
         f"{v['deliveries_per_month']} deliveries per month; in-process interval factor {v['interval_factor']:g} ({v['rule_id']}).", ""]
    ch = plan.get("choices")
    if ch:
        L += [f"Stored choices by **{ch.get('by')}** at {ch.get('at')}: volume {ch.get('volume_per_month')}/month, "
              f"{len(ch.get('class_overrides') or {})} reclassification(s), plan {'ACCEPTED' if ch.get('accepted') else 'not accepted'}"
              + (f" - {ch.get('note')}" if ch.get("note") else "") + ".", ""]
    L += ["## 1. Summary", "",
          _tbl(["Characteristics", "Critical", "Major", "Minor", "Checkpoints", "SPC", "Stacks PASS/WARN/FAIL", "Findings WARN/FAIL"],
               [[s["characteristics"], s["critical"], s["major"], s["minor"], s["checkpoints"], s["spc_characteristics"],
                 f"{s['stacks']['PASS']}/{s['stacks']['WARN']}/{s['stacks']['FAIL']}", f"{s['findings']['WARN']}/{s['findings']['FAIL']}"]]),
          "## 2. Findings", ""]
    L += [f"- **{f['status']}** `{f['check']}` {('`' + f['rule_id'] + '`') if f['rule_id'] else ''} {f['message']}" + (f" Fix: {f['suggested_fix']}" if f["suggested_fix"] else "")
          for f in plan["findings"] if f["status"] != "PASS"] or ["- No WARN or FAIL findings."]
    L += ["", "## 3. Datum schemes", "", _tbl(["Part", "Category", "A", "B", "C", "Rule"],
          [[d["part_no"], d["category"]] + [next((f"{x['feature']}: {x['description']}" for x in d["datums"] if x["label"] == lab), "-") for lab in "ABC"] + [d["rule_id"]]
           for d in plan["datums"]])]
    L += ["## 4. Key characteristics", "", "Balloon numbers C### are the FAI form rows. Tolerance source and every rule id are in characteristics.csv.", "",
          _tbl(["#", "Part", "Characteristic", "Class", "Nominal", "Lower", "Upper", "Unit", "Production gauge", "FAI gauge", "Checkpoint"],
               [[c["id"], c["part_no"], c["name"], c["classification"], _n(c["nominal"]), _n(c["lower"]), _n(c["upper"]), c["unit"],
                 f"{c['gauge'].get('gauge') or 'NONE'} {c['gauge'].get('rule') or ''}", c["fai_gauge"].get("gauge") or "NONE", c.get("checkpoint") or ""]
                for c in plan["characteristics"]])]
    L += ["## 5. Tolerance stack-ups", "", "Worst case = sum of tolerances; RSS = square root of the sum of squares; one-sided contributors "
          "(misalignments) only reduce a clearance.", "",
          _tbl(["Stack", "Status", "Nominal", "Worst case", "RSS", "Limits", "Margin WC low/high", "Dominant", "Rule"],
               [[s_.get("name") or s_["id"], s_["status"], _n(s_.get("nominal")), f"{_n(s_.get('wc_min'))}..{_n(s_.get('wc_max'))}" if "wc_min" in s_ else "-",
                 f"{_n(s_.get('rss_min'))}..{_n(s_.get('rss_max'))}" if "rss_min" in s_ else "-",
                 f"{_n(s_.get('lower_limit'))}..{_n(s_.get('upper_limit'))}" if "lower_limit" in s_ else "-",
                 f"{_n(s_.get('wc_margin_low'))}/{_n(s_.get('wc_margin_high'))}" if "wc_margin_low" in s_ else "-", ", ".join(s_.get("dominant") or []) or s_.get("message", ""),
                 s_["rule_id"]] for s_ in plan["stacks"]])]
    for s_ in plan["stacks"]:
        if s_["status"] == "NOT_APPLICABLE":
            continue
        L += [f"**{s_['name']}** ({s_['rule_id']}, {s_['status']}, {len(s_['instances'])} instance(s))", "",
              _tbl(["Contributor", "Characteristic", "Nominal", "+/- T", "Sensitivity", "Share of RSS %"],
                   [[c["label"], c["characteristic"] or "assumed", _n(c["nominal"]), _n(c["tol"]), _n(c["sensitivity"]) + (" (one-sided)" if c.get("one_sided") else ""),
                     _n(c["share_rss_pct"], 1)] for c in s_["contributors"]])]
    L += ["## 6. Sampling and inspection frequency by class", "",
          _tbl(["Class", "Count", "Final inspection", "Level / AQL", "In process", "SPC", "Cpk target", "GR&R accept / marginal", "Rule"],
               [[c["classification"], c["count"], c["final_inspection"].replace("_", " "), f"{c['inspection_level']} / {c['aql_pct']:g} %",
                 f"first {c['first_off']}, then 1 every {c['in_process_every']}", f"X-bar/R n={c['subgroup_size']} every {c['subgroup_every']}" if c["spc_chart"] != "none" else "-",
                 f"{c['cpk_target']:g}", f"{c['gauge_rr_max_pct']:g} % / {c['gauge_rr_marginal_pct']:g} %", c["rule_id"]] for c in plan["class_plans"]]),
          "Sample sizes by monthly volume (one aircraft-quantity item; production lot = aircraft per month / lots per month; "
          "ISO 2859-1 / Z1.4-LIKE table, verify):", "",
          _tbl(["Aircraft / month", "Lot", "Critical", "Major (n, Ac/Re)", "Minor (n, Ac/Re)"],
               [[f"{r['aircraft_per_month']:,.0f}", r["production_lot_per_aircraft_item"]] +
                [("100 %" if r["classes"][k]["hundred_percent"] else f"n={r['classes'][k]['sample_size']} ({r['classes'][k]['accept']}/{r['classes'][k]['reject']}) letter {r['classes'][k]['code_letter']}")
                 for k in ("critical", "major", "minor")] for r in plan["sampling_by_volume"]])]
    L += ["## 7. SPC", ""]
    L += [_tbl(["Characteristic", "Part", "Chart", "Subgroup", "Every", "Subgroups / month", "Cpk >=", "Gauge"],
               [[f"{x['characteristic']} {x['name']}", x["part_no"], x["chart"], x["subgroup_size"], x["every_parts"], _n(x["subgroups_per_month"], 1),
                 _n(x["cpk_target"]), x["gauge"] or "NONE"] for x in plan["spc"]])] if plan["spc"] else ["No SPC characteristics."]
    L += ["Control limits from the first 25 subgroups after first-article approval; recalculate after any process change.", "",
          "## 8. Gauge R&R reminders (not a measurement-system qualification)", ""]
    L += [f"- {g['text']} Characteristics: {', '.join(g['characteristics'][:12])}{' ...' if len(g['characteristics']) > 12 else ''}." for g in plan["gauge_rr"]] or ["- none"]
    L += ["", "## 9. QC checkpoints (ids for the work instructions)", "",
          f"Id format `{plan['checkpoint_scheme']['format']}` ({plan['checkpoint_scheme']['rule_id']}). {plan['checkpoint_scheme']['stability']}", "",
          _tbl(["Id", "Station", "Checkpoint", "Class", "Characteristics", "Frequency", "Reaction plan"],
               [[c["id"], f"{c['station']} {c['station_name']}", c["title"], c["classification"], ", ".join(c["characteristic_ids"][:10]) + (" ..." if len(c["characteristic_ids"]) > 10 else ""),
                 c["frequency"], c["reaction_plan"]] for c in plan["checkpoints"]])]
    L += ["## 10. Incoming inspection", "",
          _tbl(["Category", "Parts / processes", "Certificate", "Checks", "Frequency", "Rule"],
               [[i["category"], ", ".join(i["parts"][:6]), i["certificate"], "; ".join(i["checks"]), i["frequency"], i["rule_id"]] for i in plan["incoming"]])
          if plan["incoming"] else "No purchased parts or materials matched an incoming rule.\n"]
    L += ["## 11. Tooling (first-off and wear checks)", "",
          _tbl(["Part", "Process", "Tool class", "Tool life (shots)", "Shots / month", "Wear check every", "First-off", "Rule"],
               [[t["part_no"], t["process"], t["tool_class"], f"{t['tool_life_shots']:,}", _n(t["shots_per_month"], 0), f"{t['wear_check_every_shots']:,} shots",
                 t["first_off"], t["rule_id"]] for t in plan["tooling"]]) if plan["tooling"] else "No tooled processes.\n"]
    fin = [c for c in plan["characteristics"] if c["stage"] == "final"]
    L += ["## 12. Weigh-and-balance acceptance (final inspection, every unit)", ""]
    L += [_tbl(["#", "Item", "Nominal", "Accept from", "Accept to", "Unit", "Gauge", "Basis"],
               [[c["id"], c["name"], _n(c["nominal"], 2), _n(c["lower"], 2), _n(c["upper"], 2), c["unit"], c["gauge"].get("gauge") or "NONE", c["tolerance_source"]]
                for c in fin])] if fin else ["No weigh-and-balance limits (see findings)."]
    fa = plan["first_article"]
    L += ["## 13. First-article inspection", "", f"{fa['instruction']} ({fa['rule_id']}). {fa['parts_per_cavity']} part(s) per cavity. Triggers:", ""]
    L += [f"- {t}" for t in fa["triggers"]]
    L += ["", "The printable FAI form is fai_form.html (and fai_form.md) with every characteristic and blank measured / pass columns.", "",
          "## 14. Rule ids used", "", ", ".join(f"`{r}`" for r in plan["rule_ids_used"]), ""]
    if plan.get("notes"):
        L += ["## Notes", ""] + [f"- {n}" for n in plan["notes"]] + [""]
    L += ["---", plan["disclaimer"], ""]
    return "\n".join(L)


def fai_markdown(plan: dict, title: str) -> str:
    L = [f"# First-article inspection (FAI) form - {title}", "", f"> {plan['disclaimer']}", "",
         f"Rule set `{plan['ruleset_id']}` | Plan target {plan['target'].get('kind', '')} {plan['target'].get('id', '')} | "
         f"{plan['first_article']['rule_id']}", "",
         "Part / assembly: ______________  Revision: ______  Tool / cavity: ______  Material lot: ______  Reason (trigger): ______________",
         "", "Inspector: ______________  Date: __________  Approved by (quality): ______________  Date: __________", "",
         _tbl(["#", "Part", "Characteristic", "Class", "Nominal", "Lower", "Upper", "Unit", "FAI gauge", "Measured", "Pass / fail"],
              [[c["id"], c["part_no"], c["name"], c["classification"], _n(c["nominal"]), _n(c["lower"]), _n(c["upper"]), c["unit"],
                c["fai_gauge"].get("gauge") or "NONE", "", ""] for c in plan["characteristics"]]),
         "Attach: material certificates, process parameter record, gauge calibration ids. All characteristics must pass before series release.", ""]
    return "\n".join(L)


def fai_html(plan: dict, title: str) -> str:
    e = html.escape
    rows = "\n".join(
        f"<tr class='{e(c['classification'])}'><td>{e(c['id'])}</td><td>{e(c['part_no'])}</td><td>{e(c['name'])}</td><td>{e(c['classification'])}</td>"
        f"<td class='n'>{e(_n(c['nominal']))}</td><td class='n'>{e(_n(c['lower']))}</td><td class='n'>{e(_n(c['upper']))}</td><td>{e(c['unit'])}</td>"
        f"<td>{e(c['fai_gauge'].get('gauge') or 'NONE')}</td><td class='blank'></td><td class='blank'></td></tr>" for c in plan["characteristics"])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>FAI form - {e(title)}</title>
<style>
body{{font:12px/1.35 Arial,Helvetica,sans-serif;color:#111;margin:16mm}}
h1{{font-size:18px;margin:0 0 6px}} .warn{{border:1px solid #b45309;background:#fff7ed;padding:6px;margin:8px 0}}
table{{border-collapse:collapse;width:100%}} th,td{{border:1px solid #999;padding:3px 5px;vertical-align:top}} th{{background:#eee;text-align:left}}
td.n{{text-align:right;font-variant-numeric:tabular-nums}} td.blank{{min-width:70px}} tr.critical td:first-child{{font-weight:bold}}
.hdr td{{border:1px solid #999;height:22px}} .hdr td.l{{width:18%;background:#f6f6f6}}
@media print{{body{{margin:8mm}} tr{{page-break-inside:avoid}} thead{{display:table-header-group}}}}
</style></head><body>
<h1>First-article inspection (FAI) form - {e(title)}</h1>
<div class="warn">{e(plan['disclaimer'])}</div>
<p>Rule set <code>{e(plan['ruleset_id'])}</code>; first-article rule {e(plan['first_article']['rule_id'])}; {len(plan['characteristics'])} characteristics.</p>
<table class="hdr"><tr><td class="l">Part / assembly</td><td></td><td class="l">Revision</td><td></td></tr>
<tr><td class="l">Tool / cavity</td><td></td><td class="l">Material lot</td><td></td></tr>
<tr><td class="l">Reason (trigger)</td><td colspan="3"></td></tr>
<tr><td class="l">Inspector / date</td><td></td><td class="l">Quality approval / date</td><td></td></tr></table>
<p></p>
<table><thead><tr><th>#</th><th>Part</th><th>Characteristic</th><th>Class</th><th>Nominal</th><th>Lower</th><th>Upper</th><th>Unit</th><th>FAI gauge</th><th>Measured</th><th>Pass / fail</th></tr></thead>
<tbody>
{rows}
</tbody></table>
<p>Attach: material certificates, process parameter record, gauge calibration ids. All characteristics must pass before series release.</p>
</body></html>
"""
