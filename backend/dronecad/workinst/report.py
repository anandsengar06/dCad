"""assembly_work_instructions.md (numbered document, one page per station, step tables) and .csv (one row per step) from the
same data the JSON carries. PDF is not produced: no PDF library is installed in this build (print the Markdown instead)."""
from __future__ import annotations

import csv
import io

CSV_HEADER = ["station", "station_name", "step", "title", "parts", "qty", "methods", "joints", "tools", "torque_n_m", "torque_rules",
              "adhesive", "open_time_min", "fixture_clamp_min", "full_cure_h", "fixture", "time_s", "qc_checkpoints", "ppe", "rule_ids"]
PAGE_BREAK = '<div style="page-break-before: always"></div>'


def _min(s):
    return f"{s / 60:g}" if s is not None else ""


def _torque_text(t: dict) -> str:
    return "NOT DEFINED (stop)" if t["missing"] else f"{t['torque_n_m']:g} N m ±{t['tolerance_pct']:g}%"


def plan_csv(p: dict) -> str:
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(CSV_HEADER)
    for st in p["stations"]:
        for s in st["steps"]:
            wr.writerow([st["code"], st["name"], s["id"], s["title"], " ".join(x["part_no"] for x in s["parts"]), sum(x["qty"] for x in s["parts"]),
                         " ".join(s["methods"]), " ".join(s["joints"]), "; ".join(s["tools"]),
                         "; ".join(f"{t['part_no']}={_torque_text(t)}" for t in s["torque"]), " ".join(t["rule_id"] or "MISSING" for t in s["torque"]),
                         " ".join(a["id"] for a in s["adhesives"]), " ".join(_min(a["open_time_s"]) for a in s["adhesives"]),
                         " ".join(_min(a["fixture_clamp_s"]) for a in s["adhesives"]), " ".join(f"{a['full_cure_h']:g}" for a in s["adhesives"]),
                         s.get("fixture_id") or "", s["time_s"], " ".join(s["qc"]), "; ".join(s["ppe"]), " ".join(s["rule_ids"])])
    return buf.getvalue()


def plan_markdown(p: dict, title: str, stored: dict | None = None) -> str:
    L = p["line"]
    md = [f"# Assembly work instructions - {title}", "", "State: **DRAFT / UNRELEASED** (rule-generated; not released for production use).", "",
          f"> **{p['disclaimer']}**", "",
          f"Rule set `{p['ruleset_id']}`" + (" - **PLACEHOLDER rule values (workinst.yaml)**" if p["placeholder_rules"] else "") + ".  "
          f"Volume {p['volume']['aircraft_per_month']:,.0f} aircraft/month" + (f", takt {L['takt_min']:g} min ({L['takt_rule_id']})." if L.get("takt_s") else ", takt unknown."), ""]
    if stored:
        md += [f"Accepted choices recorded by **{stored.get('by', '?')}** at {stored.get('at', '?')}" + (f" - note: {stored['note']}" if stored.get("note") else "") + ".", ""]
    md += ["## Contents", ""]
    for i, st in enumerate(p["stations"], 1):
        md.append(f"{i}. [{st['code']} - {st['name']}](#{st['code'].lower()}) - {len(st['steps'])} steps, {st['work_s'] / 60:.1f} min"
                  + (" (mirror of the starboard wing)" if st.get("mirror_of") else ""))
    md += [f"{len(p['stations']) + 1}. Line balance", f"{len(p['stations']) + 2}. Jigs and fixtures", f"{len(p['stations']) + 3}. Quality checkpoints (hand-off to the inspection plan)",
           f"{len(p['stations']) + 4}. Joint list", f"{len(p['stations']) + 5}. Findings and rules used", "",
           "How to read a step: take the listed parts from the kit, follow the numbered instructions, tighten to the listed torque, respect the "
           "adhesive open time and fixture-clamp time, then sign the step and record its QC checkpoint. Names and item numbers match `nomenclature.csv`; "
           "the part number in brackets is the stable engineering id.", ""]
    for i, st in enumerate(p["stations"], 1):
        b = st["balance"]
        md += [PAGE_BREAK, "", f'<a id="{st["code"].lower()}"></a>', f"## {i}. Station {st['code']} - {st['name']}", "",
               f"Station rule `{st['rule_id']}` v{st['rule_version']}. Work content **{st['work_s'] / 60:.1f} min** (target {st['target_time_s'] / 60:g} min"
               + (f", takt {b['takt_s'] / 60:.2f} min, {b['parallel_stations']} parallel station(s), utilisation {b['utilisation_pct']:g} %" if b.get("takt_s") else "") + ")."
               + (f" Fixture: **{st['fixture_id']}**." if st.get("fixture_id") else ""), ""]
        if b.get("fixtures_in_loop"):
            md += [f"Cure: longest fixture-clamp time {st['max_fixture_clamp_s'] / 60:g} min -> **{b['fixtures_in_loop']} fixture(s) in the loop**; "
                   f"full cure {st['max_full_cure_h']:g} h -> {b['wip_units_curing']} sub-assemblies curing (work in progress) before load or test.", ""]
        md += ["**Safety (PPE):** " + " ".join(p["safety"]["general"]) + f" (`{p['safety']['rule_id']}`)", ""]
        md += ["| Step | What | Parts | Method | Torque / cure | Time | QC |", "|---|---|---|---|---|---|---|"]
        for s in st["steps"]:
            tq = "; ".join(f"{_torque_text(t)}" for t in s["torque"])
            cu = "; ".join(f"{a['id']}: open {_min(a['open_time_s'])} min, clamp {_min(a['fixture_clamp_s'])} min, cure {a['full_cure_h']:g} h" for a in s["adhesives"])
            parts = ", ".join(f"{x['label']} ({x['part_no']})" + (f" x{x['qty']}" if x["qty"] > 1 else "") for x in s["parts"][:8]) + (" ..." if len(s["parts"]) > 8 else "")
            md.append(f"| {s['id']} | {s['title']} | {parts or '-'} | {', '.join(s['methods']) or '-'} | {'; '.join(x for x in (tq, cu) if x) or '-'} | "
                      f"{s['time_s']:g} s | {' '.join(s['qc']) or '-'} |")
        md.append("")
        for s in st["steps"]:
            md += [f"### {s['id']} {s['title']}", ""]
            md += [f"{k}. {t}" for k, t in enumerate(s["instructions"], 1)]
            if s["tools"]:
                md.append(f"- Tools: {'; '.join(s['tools'])}")
            if s["ppe"]:
                md.append(f"- PPE: {'; '.join(s['ppe'])}")
            for v in s["verification"]:
                md.append(f"- Check: {v}")
            if s["qc"]:
                md.append(f"- Record QC checkpoint(s): {' '.join(s['qc'])}")
            md += [f"- Rules: {' '.join(f'`{r}`' for r in s['rule_ids'])}", "- Signed: ________  Date: ________", ""]
        md += [f"**Station gate {st.get('gate', '')}**: all steps signed, all checkpoints recorded.", ""]
    md += [PAGE_BREAK, "", f"## {len(p['stations']) + 1}. Line balance", ""]
    if L.get("takt_s"):
        md += [f"Takt {L['takt_min']:g} min at {p['volume']['aircraft_per_month']:,.0f} aircraft/month ({L['takt_rule_id']}); line balance target "
               f"{L['line_balance_pct']:g} % ({L['labour_rule_id']}). Total work {L['total_work_s'] / 60:.1f} min per aircraft -> about "
               f"{L['operators_on_line']:g} operators on the line, {L['workstations']} workstations, line efficiency {L['line_efficiency_pct']:g} %, "
               f"bottleneck {L['bottleneck']}.", "", "| Station | Work (min) | Target (min) | Parallel | Utilisation | Fixtures in loop | Curing WIP | Load |", "|---|---|---|---|---|---|---|---|"]
        mx = max((st["work_s"] for st in p["stations"]), default=1) or 1
        for st in p["stations"]:
            b = st["balance"]
            bar = "#" * max(1, round(st["work_s"] / mx * 20)) if st["work_s"] else ""
            md.append(f"| {st['code']} | {st['work_s'] / 60:.1f} | {st['target_time_s'] / 60:g} | {b['parallel_stations']} | {b['utilisation_pct']:g} % | "
                      f"{b['fixtures_in_loop']} | {b['wip_units_curing']} | `{bar}` |")
        md += ["", f"Formula: {L['formula']}.", ""]
    else:
        md += ["Takt unknown (no dfm_processes.yaml): line balance not computed.", ""]
    md += [f"## {len(p['stations']) + 2}. Jigs and fixtures", ""]
    for f in p["fixtures"]:
        md += [f"### {f['id']} - {f['kind']}", "", f"- Purpose: {f['purpose']}", f"- Rule: `{f['rule_id']}` v{f['rule_version']}; station {f['station']}",
               f"- Quantity: **{f['quantity']}** ({f['quantity_basis']})", f"- Material: {f['material']}",
               f"- {'GENERATED: ' + ', '.join(x['name'] for x in f['files']) if f.get('files') else ('GENERATED (geometry in the JSON; files in the package)' if f['generated'] else f.get('definition_only', 'Definition only.'))}"]
        for d in f["datums"]:
            loc = d.get("at_mm") or d.get("from_mm") or d.get("z_mm") or d.get("x_mm") or d.get("station_mm")
            md.append(f"  - Datum {d['datum']} ({d['kind']}): {d['what']}" + (f" @ {loc}" if loc is not None else ""))
        for c in f["clamp_points"]:
            md.append(f"  - Clamp: {c['what']} @ {c['at_mm']}")
        if f["kind"] == "drilling template" and f.get("geometry"):
            for h in f["geometry"]["holes"]:
                md.append(f"  - Hole for {h['for']}: {h['diameter_mm']:g} mm at s = {h['s_mm']:g} mm from the root end "
                          f"(aircraft {h['aircraft_mm']}; diameter from the {h['diameter_source']})")
        md.append("")
    md += [f"## {len(p['stations']) + 3}. Quality checkpoints (hand-off to the inspection plan)", "", p["checkpoint_scheme"], "",
           "| Id | Station | Step | Kind | Characteristic | Acceptance |", "|---|---|---|---|---|---|"]
    md += [f"| {c['id']} | {c['station']} | {c['step'] or '-'} | {c['kind']} | {c['characteristic']} | {c['acceptance']} |" for c in p["checkpoints"]]
    md += ["", f"## {len(p['stations']) + 4}. Joint list", "", "Joints are inferred from touching parts and the generated joint hardware; the method of each is a "
           "rule default until a person records an accepted choice.", "", "| Joint | Part A | Part B | Method | Hardware | Basis | Step |", "|---|---|---|---|---|---|---|"]
    md += [f"| {j['id']} | {j['a_label']} ({j['a']}) | {j['b_label']} ({j['b']}) | {j['method']}{' / ' + j['adhesive'] if j.get('adhesive') else ''} | "
           f"{', '.join(j['hardware']) or '-'} | {j['basis']} | {j['step'] or '-'} |" for j in p["joints"]]
    md += ["", f"## {len(p['stations']) + 5}. Findings and rules used", ""]
    md += [f"- **{f['status']}** `{f['code']}` {f.get('rule_id') or ''}: {f['message']} Hint: {f['hint']}" for f in p["findings"]] or ["- none"]
    md += ["", "Rules used: " + " ".join(f"`{r}`" for r in p["rule_ids_used"]), "", f"PDF: {p['pdf']}.", ""]
    return "\n".join(md)
