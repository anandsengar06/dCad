"""Assemble the final comparison (with document staleness and carry-over offers), the comparison findings and the downloadable
reports: Markdown, HTML, CSV, XLSX. Deterministic (no timestamps in anything that is hashed)."""
from __future__ import annotations

import csv
import html
import io

from . import DISCLAIMER
from .diff import seal


def _f(status, rule_id, check, message, **kw):
    return {"status": status, "rule_id": rule_id, "check": check, "message": message, **kw}


def summary_findings(cmp: dict, rules) -> list[dict]:
    """Findings of the comparison itself; each carries the CHG-* rule (or the original rule id of a validation finding)."""
    out = list(cmp["mass_cg"].get("findings") or [])
    for side, label in (("balance_a", "N"), ("balance_b", "N+1")):
        bc = cmp["findings"].get(side)
        if bc and bc.get("status") == "not_checked":
            out.append(_f("WARN", "BAL-CG-001", "compare.balance_not_checked",
                          f"Balance not checked in {label}: {bc.get('code')}. {bc.get('error') or ''}".strip()
                          + " Its CG findings are missing from the findings delta."))
    for f in cmp["findings"]["new"]:
        out.append(_f(f["status"], f["rule_id"], "compare.new_finding", f"New in N+1: {f['check']}" + (f" ({f['part_no']})" if f["part_no"] else "") + f": {f['message']}"))
    for f in cmp["findings"]["resolved"]:
        out.append(_f("PASS", f["rule_id"], "compare.resolved_finding", f"Resolved in N+1: {f['check']}" + (f" ({f['part_no']})" if f["part_no"] else "")))
    D = cmp["documents"]
    if D["out_of_date_count"]:
        out.append(_f("WARN", D["rule_id"], "compare.documents_out_of_date",
                      f"{D['out_of_date_count']} document(s) generated from N are out of date for N+1: "
                      + ", ".join(d["id"] for d in D["documents"] if d["status"] == "OUT_OF_DATE") + "."))
    for r in D["released_packages"]:
        if r["files_to_reissue"]:
            out.append(_f("WARN", D["rule_id"], "compare.released_package_stale",
                          f"Released package of v{r['number']} (design {r['design_id']}, {r['state']}) has {len(r['files_to_reissue'])} file(s) to reissue; "
                          "the released version itself stays frozen."))
    T = cmp["tooling"]
    n = sum(1 for r in T["affected"])
    if n:
        out.append(_f("WARN", T["rule_id"], "compare.tooling", f"{n} tool(s) are affected: " + ", ".join(r["tool_id"] for r in T["affected"]) + ". No EUR value is given."
                      if not T["eur_values_reported"] else f"{n} tool(s) are affected."))
    C = cmp["carry_over"]
    if C["offers"] or C["withheld"]:
        out.append(_f("INFO", C["rule_id"], "compare.carry_over", f"{len(C['offers'])} accepted choice(s) can be offered for carry-over (a person confirms each), "
                                                                  f"{len(C['withheld'])} withheld because the part changed or is new."))
    if not out:
        out.append(_f("PASS", rules.tolerances.rule_id, "compare.no_change", "No difference above the CHG-TOL-001 tolerances was found."))
    return out


def assemble(cmp: dict, docs: dict, carry: dict, rules) -> dict:
    full = {**cmp, "documents": docs, "carry_over": carry, "disclaimer": DISCLAIMER,
            "placeholder_rules": True}
    full["summary"] = {"findings": summary_findings(full, rules),
                       "parts": cmp["parts"]["counts"], "documents_out_of_date": docs["out_of_date_count"],
                       "release_policy": {"rule_id": rules.release.rule_id, "block_release_with_open_change_request": rules.release.block_release_with_open_change_request}}
    return seal(full)


# ---------------------------------------------------------------------------------------------------- tables (shared by md / html / csv / xlsx)
def _fmt(v):
    return "" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))


def tables(c: dict) -> list[tuple[str, list[str], list[list]]]:
    """[(title, header, rows)] of every delta table in the report."""
    t = []
    t.append(("Geometry: parts", ["part_no", "name", "status", "changed", "delta", "rule_id"],
              [[r["part_no"], r.get("name") or "", r["status"], ", ".join(sorted(r["changes"])) if r["status"] == "changed" else ("within tolerance" if r.get("within_tolerance_only") else ""),
                _part_delta(r), r["rule_id"]] for r in c["parts"]["rows"] if r["status"] != "unchanged"]))
    m = c["mass_cg"]
    if m.get("available"):
        t.append(("Mass and CG", ["quantity", "N", "N+1", "delta"],
                  [[k, m[key]["a"], m[key]["b"], m[key]["delta"]] for k, key in (("total mass g", "total_mass_g"), ("CG x mm", "cg_x_mm"), ("CG y mm", "cg_y_mm"),
                                                                              ("CG z mm", "cg_z_mm"), ("CG % MAC", "cg_pct_mac"))]))
    else:
        t.append(("Mass and CG", ["quantity", "N", "N+1", "delta"], [["not available", (m.get("reason") or {}).get("code", ""), (m.get("reason") or {}).get("message", ""), ""]]))
    F = c["findings"]
    bal = lambda b: "not included" if not b else ("included" if b.get("status") == "checked" else f"balance not checked: {b.get('code')}")
    t.append((f"Checks per version ({F.get('scope', 'design')})", ["version", "PASS", "REVIEW", "FAIL", "balance"],
              [[k, n.get("PASS", 0), n.get("WARN", 0), n.get("FAIL", 0), bal(b)] for k, n, b in (("N", F["counts_a"], F.get("balance_a")), ("N+1", F["counts_b"], F.get("balance_b")))]))
    t.append(("Findings delta", ["change", "status", "rule_id", "check", "part_no", "message"],
              [["new", f["status"], f["rule_id"], f["check"], f["part_no"], f["message"]] for f in F["new"]]
              + [["resolved", f["status"] + " -> " + str(f["now"]), f["rule_id"], f["check"], f["part_no"], f["message"]] for f in F["resolved"]]
              + [["changed", f"{f['status_a']} -> {f['status_b']}", f["rule_id"], f["check"], f["part_no"], f["message"]] for f in F["changed"]]))
    t.append(("BOM delta", ["part_no", "name", "status", "qty N", "qty N+1", "changes"],
              [[r["part_no"], r.get("name") or "", r["status"], r["qty_a"], r["qty_b"], "; ".join(f"{k}: {_fmt(v['a'])} -> {_fmt(v['b'])}" for k, v in r["changes"].items())]
               for r in c["bom"]["rows"] if r["status"] != "unchanged"]))
    t.append(("Cost delta (recorded prices only)", ["currency", "N", "N+1", "delta"], [[x["currency"], x["a"], x["b"], x["delta"]] for x in c["cost"]["per_currency"]]
              or [["", "", "", c["cost"]["note"]]]))
    T = c["tooling"]
    cols = ["tool_id", "kind", "family", "status", "reason"] + (["rework_cost_eur"] if T["eur_values_reported"] else []) + ["rule_id"]
    t.append(("Tooling and process delta", cols, [[r[k] if k in r else "" for k in cols] for r in T["affected"]]
              + [[r["tool_id"], r["kind"], r["family"], "choice_pending", r["reason"]] + [""] * (len(cols) - 5) for r in T.get("pending_choices", [])]))
    t.append(("Documents (CHG-DOC-001)", ["document", "status", "changed inputs", "rule_id"],
              [[d["id"], d["status"], ", ".join(d["changed_inputs"]), d["rule_id"]] for d in c["documents"]["documents"]]))
    t.append(("Released packages to reissue", ["design", "version", "state", "file", "document", "rule_id"],
              [[r["design_id"], r["number"], r["state"], f["path"], f["document_id"], r["rule_id"]] for r in c["documents"]["released_packages"] for f in r["files_to_reissue"]]))
    t.append(("Carry-over offers (a person confirms)", ["store", "part_no", "state", "choice", "rule_id"],
              [[o["store"], o["part_no"], o["state"], ", ".join(f"{k}={_fmt(v)}" for k, v in sorted(o["choice"].items())), o["rule_id"]] for o in c["carry_over"]["offers"]]
              + [[w["store"], w["part_no"] or "(design)", "withheld", w["reason"], w["rule_id"]] for w in c["carry_over"]["withheld"]]))
    return t


def _part_delta(r):
    if r["status"] == "added":
        return f"mass {_fmt(r.get('mass_g_b'))} g"
    if r["status"] == "removed":
        return f"mass {_fmt(r.get('mass_g_a'))} g"
    ch = r["changes"]
    bits = []
    if "volume_cm3" in ch:
        bits.append(f"volume {_fmt(ch['volume_cm3']['delta_pct'])} %")
    if "mass_g" in ch:
        bits.append(f"mass {_fmt(ch['mass_g']['delta'])} g")
    for k in ("bbox_mm", "centroid_mm"):
        if k in ch:
            bits.append(f"{k.split('_')[0]} {_fmt(ch[k]['max_delta_mm'])} mm")
    for k in ("material_id", "process", "qty"):
        if k in ch:
            bits.append(f"{k} {ch[k]['a']} -> {ch[k]['b']}")
    return "; ".join(bits)


def _head(c: dict, title: str) -> str:
    a, b = c["a"], c["b"]
    return (f"{title}: version {a['number']} (design {a['id']}, {a['state']}) -> version {b['number']} (design {b['id']}, {b['state']})")


def markdown(c: dict, title: str = "Change comparison", cr: dict | None = None) -> str:
    L = [f"# {_head(c, title)}", "", f"> {DISCLAIMER}", ""]
    if cr:
        L += [f"Change request #{cr['id']}: **{cr['title']}** (status {cr['status']}, requested by {cr['requested_by']})", "", f"Reason: {cr['reason']}", ""]
    L += [f"Comparison hash (sha256): `{c['comparison_sha']}`  ", "Rules: " + ", ".join(c["rule_ids"]), "", "## Summary", ""]
    for f in c["summary"]["findings"]:
        L.append(f"- **{f['status']}** `{f.get('rule_id') or '-'}` {f['message']}")
    L.append("")
    for ttl, hdr, rows in tables(c):
        L += [f"## {ttl}", ""]
        if not rows:
            L += ["Nothing to report.", ""]
            continue
        L += ["| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
        L += ["| " + " | ".join(_fmt(x).replace("|", "/").replace("\n", " ") for x in r) + " |" for r in rows]
        L.append("")
    L += ["Released versions are frozen; this report never changes them. A change request never releases a version; the normal review and approval applies.", ""]
    return "\n".join(L)


def html_report(c: dict, title: str = "Change comparison", cr: dict | None = None) -> str:
    e = html.escape
    body = [f"<h1>{e(_head(c, title))}</h1>", f"<p class='warn'>{e(DISCLAIMER)}</p>"]
    if cr:
        body.append(f"<p>Change request #{cr['id']}: <b>{e(cr['title'])}</b> (status {e(cr['status'])}, by {e(cr['requested_by'])})<br>Reason: {e(cr['reason'])}</p>")
    body.append(f"<p>Comparison hash: <code>{c['comparison_sha']}</code><br>Rules: {e(', '.join(c['rule_ids']))}</p><h2>Summary</h2><ul>")
    body += [f"<li><b>{e(f['status'])}</b> <code>{e(str(f.get('rule_id') or '-'))}</code> {e(f['message'])}</li>" for f in c["summary"]["findings"]]
    body.append("</ul>")
    for ttl, hdr, rows in tables(c):
        body.append(f"<h2>{e(ttl)}</h2>")
        if not rows:
            body.append("<p>Nothing to report.</p>")
            continue
        body.append("<table><tr>" + "".join(f"<th>{e(h)}</th>" for h in hdr) + "</tr>"
                    + "".join("<tr>" + "".join(f"<td>{e(_fmt(x))}</td>" for x in r) + "</tr>" for r in rows) + "</table>")
    css = ("body{font:14px system-ui,sans-serif;margin:24px;max-width:1100px;color:#1b1f23;background:#fff}table{border-collapse:collapse;margin:8px 0;width:100%}"
           "th,td{border:1px solid #c8ccd0;padding:4px 8px;text-align:left;vertical-align:top}th{background:#eef1f4}.warn{background:#fff4d6;padding:8px}"
           "code{background:#eef1f4;padding:1px 4px}@media(prefers-color-scheme:dark){body{background:#14171a;color:#e6e8ea}th{background:#232a30}"
           "th,td{border-color:#3a434b}.warn{background:#3a2f12}code{background:#232a30}}")
    return f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>{e(title)}</title><style>{css}</style></head><body>{''.join(body)}</body></html>"


def csv_report(c: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["section", "comparison_sha", c["comparison_sha"]])
    for ttl, hdr, rows in tables(c):
        w.writerow([])
        w.writerow([ttl])
        w.writerow(hdr)
        for r in rows:
            w.writerow([_fmt(x) for x in r])
    return out.getvalue()


def xlsx_bytes(c: dict, title: str = "Change comparison") -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append([_head(c, title)])
    ws.append(["comparison_sha", c["comparison_sha"]])
    ws.append([DISCLAIMER])
    ws.append([])
    ws.append(["status", "rule_id", "check", "message"])
    for f in c["summary"]["findings"]:
        ws.append([f["status"], f.get("rule_id") or "", f["check"], f["message"]])
    for ttl, hdr, rows in tables(c):
        sh = wb.create_sheet(ttl.split(" (")[0][:31].replace("/", "-").replace(":", ""))
        sh.append(hdr)
        for r in rows:
            sh.append([x if isinstance(x, (int, float, str)) or x is None else str(x) for x in r])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
