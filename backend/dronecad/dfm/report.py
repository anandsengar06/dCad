"""production_plan.md and production_plan.csv, written from the same plan dict the API returns (so they cannot disagree)."""
from __future__ import annotations

import csv
import io

CSV_HEADER = ["part_no", "name", "qty_per_aircraft", "make_buy", "category", "chosen_process", "status", "material_id", "mass_g",
              "unit_eur_low", "unit_eur_high", "tooling_eur_low", "tooling_eur_high", "tool_sets", "machines_needed", "cycle_s",
              "ranking", "fail_count", "warn_count", "rule_id"]


def _e(v, n=2):
    return "-" if v is None else f"{v:,.{n}f}"


def _chosen(r):
    return next((o for o in r["options"] if o["process"] == r.get("chosen_process")), None)


def plan_csv(plan: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_HEADER)
    for r in plan["parts"]:
        o = _chosen(r)
        c = (o or {}).get("cost") or {}
        fnd = (o or {}).get("findings") or []
        w.writerow([r["part_no"], r["name"], r["qty"], r["make_buy"], r["category"], r.get("chosen_process") or "", (o or {}).get("status", ""),
                    c.get("material_id", ""), c.get("mass_g", ""), *(c.get("unit_eur") or ["", ""]), *(c.get("tooling_eur") or ["", ""]),
                    c.get("tool_sets", ""), c.get("machines_needed", ""), c.get("cycle_s", ""), " > ".join(r.get("ranking") or []),
                    sum(1 for f in fnd if f["status"] == "FAIL"), sum(1 for f in fnd if f["status"] == "WARN"),
                    (o or {}).get("rule_id") or r.get("rule_id", "")])
    w.writerow([])
    w.writerow(["# " + plan["disclaimer"]])
    return buf.getvalue()


def plan_markdown(plan: dict, title: str, stored: dict | None = None) -> str:
    v = plan["volume"]
    a = plan["assembly"]
    t = plan["totals"]
    L = [f"# Production plan - {title}", "", f"> **{plan['disclaimer']}**", ""]
    if plan["placeholder_rules"]:
        L += ["> The DFM rules (dfm_processes.yaml) are **PLACEHOLDER** values: every number below is an example, not a quote.", ""]
    L += [f"Rule set `{plan['ruleset_id']}`. Volume **{v['aircraft_per_month']:,.0f} aircraft/month** ({v['aircraft_per_year']:,.0f}/year)."
          + (f" Preferred process: `{plan['preferred_process']}`." if plan.get("preferred_process") else ""), ""]
    if stored:
        L += [f"Stored assumptions: set by {stored.get('by')} at {stored.get('at')}.", ""]
    L += ["## Scenarios", "", "| Aircraft/month | Parts cost per aircraft (EUR) | Tooling (EUR) | Tool sets | Takt (min) | Operators on line | Headcount (all shifts) |",
          "|---:|---:|---:|---:|---:|---:|---:|"]
    for s in plan["scenarios"]:
        L.append(f"| {s['aircraft_per_month']:,} | {_e(s['parts_cost_eur_per_aircraft'][0])} - {_e(s['parts_cost_eur_per_aircraft'][1])} | "
                 f"{_e(s['tooling_eur'][0], 0)} - {_e(s['tooling_eur'][1], 0)} | {s['tool_sets']} | {s['takt_min']} | {s['operators_on_line']} | {s['headcount_all_shifts']} |")
    L += ["", t["note"], "", "## Bill of materials (make / buy)", "",
          "| Part | Qty | Make/buy | Process | Status | Material | Unit cost EUR (low-high) | Tooling EUR | Tool sets | Ranking |",
          "|---|---:|---|---|---|---|---:|---:|---:|---|"]
    for r in plan["parts"]:
        o = _chosen(r)
        c = (o or {}).get("cost") or {}
        L.append(f"| {r['part_no']} {r['name']} | {r['qty']} | {r['make_buy']} | {r.get('chosen_process') or r['category']} | {(o or {}).get('status', '-')} | "
                 f"{c.get('material_id', '-')} | {_e((c.get('unit_eur') or [None])[0])} - {_e((c.get('unit_eur') or [None, None])[1])} | "
                 f"{_e((c.get('tooling_eur') or [None])[0], 0)} - {_e((c.get('tooling_eur') or [None, None])[1], 0)} | {c.get('tool_sets', '-')} | "
                 f"{' > '.join(r.get('ranking') or []) or '-'} |")
    nc = [r for r in plan["parts"] if r["category"] == "not_costed"]
    if nc:
        L += ["", "## Not costed", ""] + [f"- {r['part_no']} {r['name']}: {r['reason']}" for r in nc]
    pc = plan.get("purchased_parts_cost")
    if pc:                                                  # only present when the supplier directory holds a recorded price (sourcing_service.py)
        L += ["", "## Purchased parts cost (recorded prices only)", ""]
        if "error" in pc:
            L += [f"**NOT COMPUTED** - {pc['error']['code']}: {pc['error']['message']} {pc['error']['hint']}"]
        else:
            L += [f"- {cur}: {v:g} per aircraft" for cur, v in pc["by_currency"].items()] + [pc["note"]]
            L += [f"- {u['item_key']} {u['name']} x{u['qty']}: {pc['unpriced_label']}" for u in pc["unpriced"]]
    if t.get("tool_groups") is not None:
        L += ["", "## Shared tooling", "", f"{t['tool_sets']} tool sets ({t.get('tool_sets_if_dedicated')} if every part had its own); "
              f"{t.get('machines_needed')} machines ({t.get('machines_needed_if_dedicated')} if dedicated). {t.get('sharing_note', '')}", ""]
        L += [f"- {g['process']}: {', '.join(g['parts'])} - {g['kind']}, {g['tool_sets']} tool set(s), "
              f"{_e(g['tooling_eur'][0], 0)} - {_e(g['tooling_eur'][1], 0)} EUR" for g in t["tool_groups"] if len(g["parts"]) > 1]
    buy = [r for r in plan["parts"] if r["make_buy"] == "buy"]
    L += ["", "## Purchased parts", ""] + ([f"- {r['part_no']} {r['name']} x{r['qty']} ({r.get('chosen_process') or r['category']})" for r in buy] or ["- none"])
    L += ["", "## Break-even between processes (per part)", ""]
    any_be = False
    for r in plan["parts"]:
        for b in r["break_even"]:
            any_be = True
            L.append(f"- {r['part_no']}: {b['a']} vs {b['b']} at about {b['aircraft_per_month']:,} aircraft/month. {b['text']}")
    if not any_be:
        L.append("- No crossing between the feasible processes at positive volume.")
    L += ["", "## DFM findings (chosen process)", ""]
    for r in plan["parts"]:
        o = _chosen(r)
        for f in (o or {}).get("findings") or []:
            if f["status"] != "PASS":
                L.append(f"- **{f['status']}** {r['part_no']} `{f['rule_id']}` {f['check']}: {f['message']} Fix: {f['suggested_fix']}"
                         + (f" (at {f['location_mm']} mm)" if f.get("location_mm") else ""))
        if r["category"] == "no_feasible_process":
            L.append(f"- **FAIL** {r['part_no']}: no configured process can make it; reasons per process:")
            for x in r["options"]:
                reasons = "; ".join(f"`{f['rule_id']}` {f['message']}" for f in x["findings"] if f["status"] == "FAIL")
                L.append(f"  - {x['process']}: {reasons}")
    L += ["", "## Assembly", "",
          f"- Joints: {a['joints']['bonded_or_joined']} bonded/joined, {a['joints']['fastened']} fastened ({a['joints']['method']}; `{a['rule_id']}`).",
          f"- Labour {a['labour_h_per_aircraft']} h per aircraft (placeholder model); takt {a['takt_min']} min; {a['operators_on_line']} operators on the line; "
          f"{a['headcount_all_shifts']} people over all shifts. {a['formula']}.", "", "### Fixtures and jigs", ""]
    for fx in a["fixtures"]:
        L.append(f"- {fx['id']} {fx['kind']} x{fx['quantity_in_loop']}: {', '.join(fx['parts'][:12])}{' ...' if len(fx['parts']) > 12 else ''}. {fx['reason']}")
    if plan.get("mirror_pairs"):
        L += ["", "### Mirror pairs (one family tool can make both)", ""] + [f"- {x[0]} / {x[1]}" for x in plan["mirror_pairs"]]
    asm = plan["assumptions"]
    L += ["", "## Assumptions", "", f"- Plant (`{asm['plant']['rule_id']}`): {asm['plant']}", f"- Cost model: {asm['cost_model']}",
          f"- Not included: {asm['excluded']}", f"- {asm['materials_gap']}", "", "## Rules used", "", ", ".join(f"`{x}`" for x in plan["rule_ids_used"]),
          "", plan["disclaimer"], ""]
    return "\n".join(L)
