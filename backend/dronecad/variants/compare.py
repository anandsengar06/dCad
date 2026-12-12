"""Variant comparison: per-variant rows, deltas against the reference variant, the combined BOM with variant part numbers,
common / variant-specific parts and the variant matrix documents (Markdown, CSV). Pure functions of the per-variant rows.

Variant part numbers (stable, documented in docs/VARIANTS.md):
  * a part that is IDENTICAL in two or more variants of the set keeps its design part number (e.g. WNG-001-SPAR);
  * every other part gets the variant's suffix from variants.yaml: <part_no>-<part_suffix> (e.g. WNG-001-F01-VF).
  Identical = same part number in the design, same kind, material, process and standard flag; purchased / standard parts
  also need the same name (it carries the size); made parts need the same volume (common_part_volume_tolerance_pct) and
  centroid (common_part_position_tolerance_mm). Suffixes come from the rule file, never from database ids, so the same set
  composition always gives the same numbers.
"""
from __future__ import annotations

import csv
import io
import math

from . import DISCLAIMER


def _r(v, n=2):
    return None if v is None else round(float(v), n)


# ------------------------------------------------------------------ deltas
def _level(d, limit) -> str:
    if d is None:
        return "n/a"
    if abs(d) < 1e-9:
        return "same"
    return "warn" if limit is not None and abs(d) > limit else "ok"


def cost_mid(row) -> float | None:
    c = row.get("cost") or {}
    u = c.get("unit_eur")
    return None if not u or u[0] is None or u[1] is None else (u[0] + u[1]) / 2.0


def delta_table(rows: list[dict], reference: str, cmp_rule) -> list[dict]:
    """Mass / CG / cost / part-count delta of every variant against the reference (hand-checkable)."""
    ref = next((r for r in rows if r["key"] == reference), None)
    out = []
    for r in rows:
        d = {"key": r["key"], "reference": reference, "mass_g": r.get("mass_g"), "cg_x_mm": (r.get("cg_mm") or [None])[0],
             "cg_pct_mac": r.get("cg_pct_mac"), "cost_mid_eur": _r(cost_mid(r)), "part_count": r.get("part_count")}
        if ref is None:
            out.append({**d, "levels": {}})
            continue
        dm = None if r.get("mass_g") is None or ref.get("mass_g") is None else r["mass_g"] - ref["mass_g"]
        dmp = None if dm is None or not ref["mass_g"] else 100.0 * dm / ref["mass_g"]
        rx, x = (ref.get("cg_mm") or [None])[0], d["cg_x_mm"]
        dcx = None if rx is None or x is None else x - rx
        dpct = None if r.get("cg_pct_mac") is None or ref.get("cg_pct_mac") is None else r["cg_pct_mac"] - ref["cg_pct_mac"]
        cm, cr = cost_mid(r), cost_mid(ref)
        dc = None if cm is None or cr is None else cm - cr
        dcp = None if dc is None or not cr else 100.0 * dc / cr
        dp = None if r.get("part_count") is None or ref.get("part_count") is None else r["part_count"] - ref["part_count"]
        d.update({"d_mass_g": _r(dm), "d_mass_pct": _r(dmp), "d_cg_x_mm": _r(dcx), "d_cg_pct_mac": _r(dpct),
                  "d_cost_eur": _r(dc), "d_cost_pct": _r(dcp), "d_part_count": dp,
                  "levels": {"mass": _level(dmp, cmp_rule.mass_delta_warn_pct), "cg": _level(dpct, cmp_rule.cg_delta_warn_pct_mac),
                             "cost": _level(dcp, cmp_rule.cost_delta_warn_pct), "parts": _level(dp, None)},
                  "rule_id": cmp_rule.rule_id})
        out.append(d)
    return out


# ------------------------------------------------------------------ combined BOM
def _same(a: dict, b: dict, cmp_rule) -> bool:
    for k in ("kind", "material_id", "process", "standard"):
        if a.get(k) != b.get(k):
            return False
    if a.get("standard") or a.get("process") == "purchased":
        return a.get("name") == b.get("name")
    va, vb = a.get("volume_cm3"), b.get("volume_cm3")
    if va is not None and vb is not None:
        ref = max(abs(va), abs(vb), 1e-12)
        if 100.0 * abs(va - vb) / ref > cmp_rule.common_part_volume_tolerance_pct:
            return False
    ca, cb = a.get("centroid_mm"), b.get("centroid_mm")
    if ca and cb and math.dist(ca, cb) > cmp_rule.common_part_position_tolerance_mm:
        return False
    return True


def combined_bom(rows: list[dict], suffix: dict[str, str], cmp_rule) -> dict:
    """rows: variant rows (rule order) with bom [{part_no, name, kind, material_id, process, process_family, qty, mass_g,
    volume_cm3, centroid_mm, standard}]. Returns {rows, common, specific} with a 'used in variants' column."""
    order = [r["key"] for r in rows]
    groups: dict[str, list[tuple[str, dict]]] = {}
    for r in rows:
        for p in r.get("bom") or []:
            groups.setdefault(p["part_no"], []).append((r["key"], p))
    out = []
    for base in sorted(groups):
        clusters: list[list[tuple[str, dict]]] = []
        for key, p in groups[base]:
            for c in clusters:
                if _same(c[0][1], p, cmp_rule):
                    c.append((key, p))
                    break
            else:
                clusters.append([(key, p)])
        main = max(range(len(clusters)), key=lambda i: (len({k for k, _ in clusters[i]}), -i))
        for i, c in enumerate(clusters):
            used = sorted({k for k, _ in c}, key=order.index)
            common = i == main and len(used) >= 2
            rep = c[0][1]
            vno = base if common else f"{base}-{suffix[used[0]]}"
            out.append({"variant_part_no": vno, "part_no": base, "name": rep.get("name"), "kind": rep.get("kind"),
                        "material_id": rep.get("material_id"), "process": rep.get("process"),
                        "process_family": {k: p.get("process_family") for k, p in c},
                        "qty": {k: p.get("qty") for k, p in c}, "mass_g": {k: p.get("mass_g") for k, p in c},
                        "standard": bool(rep.get("standard")), "used_in": used, "common": common})
    out.sort(key=lambda x: (not x["common"], x["variant_part_no"]))
    return {"rows": out, "common": [x["variant_part_no"] for x in out if x["common"]],
            "specific": {k: [x["variant_part_no"] for x in out if not x["common"] and k in x["used_in"]] for k in order},
            "scheme": "Parts identical in two or more variants keep the design part number; all other parts get <part_no>-<variant suffix> "
                      "(suffixes from variants.yaml)."}


# ------------------------------------------------------------------ documents
def _fmt(v, n=1, unit=""):
    if v is None:
        return "-"
    return f"{v:,.{n}f}{unit}"


def _sign(v, n=1, unit=""):
    if v is None:
        return "-"
    return f"{v:+,.{n}f}{unit}"


def matrix_markdown(cmp: dict) -> str:
    rows, deltas = cmp["variants"], {d["key"]: d for d in cmp["deltas"]}
    L = [f"# Variant matrix - {cmp['name']}", "", f"Source: {cmp['source']['label']} (upload {cmp['source']['upload_id']}, sha256 "
         f"{cmp['source']['sha256'][:12]}...). Rule set {cmp['ruleset_id']}" + (" (PLACEHOLDER values)" if cmp.get("placeholder_rules") else "")
         + f". Reference variant: **{cmp['reference']}**.", "", f"> {DISCLAIMER}", "",
         "## Variants", "", "| Variant | Method | Design | Status | Mass (g) | CG x (mm) | CG % MAC | Parts | Process families | "
                            "Unit cost (EUR) | Checks PASS/WARN/FAIL (design + balance) |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        fam = ", ".join(f"{k} {v}" for k, v in sorted((r.get("process_families") or {}).items())) or "-"
        c = (r.get("cost") or {}).get("unit_eur")
        cost = f"{c[0]:,.2f}-{c[1]:,.2f}" if c and c[0] is not None else (r.get("cost_error") or "-")
        fc = r.get("findings") or {}
        des = f"v{r['number']} (#{r['design_id']})" if r.get("design_id") else "mapped bodies"
        L.append(f"| {r['display_name']} (`{r['key']}`, {r['part_suffix']}) | {r['method']} | {des} | {r.get('status') or '-'} | "
                 f"{_fmt(r.get('mass_g'))} | {_fmt((r.get('cg_mm') or [None])[0])} | {_fmt(r.get('cg_pct_mac'), 2)} | {r.get('part_count') or 0} | "
                 f"{fam} | {cost} | {fc.get('PASS', 0)}/{fc.get('WARN', 0)}/{fc.get('FAIL', 0)}"
                 f"{' (balance not checked: ' + str(fc.get('balance_code')) + ')' if fc.get('balance') == 'not_checked' else ''} |")
    L += ["", f"## Deltas against `{cmp['reference']}`", "", "| Variant | d mass (g) | d mass (%) | d CG x (mm) | d CG (% MAC) | d unit cost (%) | d parts |",
          "|---|---|---|---|---|---|---|"]
    for r in rows:
        d = deltas[r["key"]]
        L.append(f"| {r['key']} | {_sign(d.get('d_mass_g'))} | {_sign(d.get('d_mass_pct'))} | {_sign(d.get('d_cg_x_mm'))} | "
                 f"{_sign(d.get('d_cg_pct_mac'), 2)} | {_sign(d.get('d_cost_pct'))} | {_sign(d.get('d_part_count'), 0)} |")
    bp = cmp.get("battery_plan") or {}
    L += ["", "## One battery position for every variant", "", f"{bp.get('text', '-')} ({bp.get('rule_id', '')})", ""]
    if bp.get("per_variant"):
        L += ["| Variant | Battery x now (mm) | Allowed window (mm) | Battery x needed (mm) | CG % MAC now | CG % MAC after |", "|---|---|---|---|---|---|"]
        for p in bp["per_variant"]:
            L.append(f"| {p['key']} | {_fmt(p['battery_x_now_mm'])} | {_fmt(p['window_mm'][0])} to {_fmt(p['window_mm'][1])} | "
                     f"{_fmt(p['battery_x_needed_mm'])} | {_fmt(p['cg_pct_mac_now'], 2)} | {_fmt(p['cg_pct_mac_after'], 2)} |")
    L += ["", "## Interfaces and shared hardware (identity across variants)", "", "| Status | Rule | Check | Variant | Message |", "|---|---|---|---|---|"]
    for f in cmp["findings"]:
        L.append(f"| {f['status']} | {f['rule_id']} | {f['check']} | {f.get('variant') or '-'} | {f['message'].replace('|', '/')} |")
    keys = [r["key"] for r in rows]
    L += ["", "## Combined BOM", "", cmp["bom"]["scheme"], "", "| Part no | Name | Kind | Material | " + " | ".join(f"qty {k}" for k in keys)
          + " | Used in variants |", "|---|---|---|---|" + "---|" * len(keys) + "---|"]
    for b in cmp["bom"]["rows"]:
        L.append(f"| {b['variant_part_no']} | {b['name']} | {b['kind']} | {b['material_id']} | "
                 + " | ".join(str(b["qty"].get(k, "")) for k in keys) + f" | {', '.join(b['used_in'])} |")
    L += ["", f"Common parts ({len(cmp['bom']['common'])}): " + (", ".join(cmp["bom"]["common"]) or "none"), ""]
    for k in keys:
        sp = cmp["bom"]["specific"].get(k) or []
        L.append(f"Specific to {k} ({len(sp)}): " + (", ".join(sp) or "none"))
    L += ["", "## Propagation record", ""]
    from .propagation import record_markdown
    L.append(record_markdown(cmp.get("propagation_record") or []))
    return "\n".join(L) + "\n"


def matrix_csv(cmp: dict) -> str:
    """One row per variant (summary + deltas), machine-readable."""
    deltas = {d["key"]: d for d in cmp["deltas"]}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["variant", "display_name", "method", "part_suffix", "design_id", "design_version", "status", "mass_g", "cg_x_mm", "cg_pct_mac",
                "part_count", "process_families", "unit_cost_low_eur", "unit_cost_high_eur", "tooling_low_eur", "tooling_high_eur", "pass", "warn",
                "fail", "d_mass_g", "d_mass_pct", "d_cg_x_mm", "d_cg_pct_mac", "d_cost_pct", "reference", "ruleset_id", "balance_check"])
    for r in cmp["variants"]:
        d = deltas[r["key"]]
        c = r.get("cost") or {}
        u, t = c.get("unit_eur") or [None, None], c.get("tooling_eur") or [None, None]
        fc = r.get("findings") or {}
        w.writerow([r["key"], r["display_name"], r["method"], r["part_suffix"], r.get("design_id") or "", r.get("number") or "", r.get("status") or "",
                    _r(r.get("mass_g")), _r((r.get("cg_mm") or [None])[0]), _r(r.get("cg_pct_mac")), r.get("part_count"),
                    ";".join(f"{k}={v}" for k, v in sorted((r.get("process_families") or {}).items())), u[0], u[1], t[0], t[1],
                    fc.get("PASS", 0), fc.get("WARN", 0), fc.get("FAIL", 0), d.get("d_mass_g"), d.get("d_mass_pct"), d.get("d_cg_x_mm"),
                    d.get("d_cg_pct_mac"), d.get("d_cost_pct"), cmp["reference"], cmp["ruleset_id"],
                    # pass/warn/fail above = design + balance checks; "not_checked:<CODE>" when the balance check could not be run
                    (f"not_checked:{fc.get('balance_code')}" if fc.get("balance") == "not_checked" else fc.get("balance") or "")])
    return buf.getvalue()


def bom_csv(cmp: dict) -> str:
    keys = [r["key"] for r in cmp["variants"]]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["variant_part_no", "design_part_no", "name", "kind", "material_id", "process", "standard", "common",
                *[f"qty_{k}" for k in keys], *[f"mass_g_{k}" for k in keys], *[f"process_family_{k}" for k in keys], "used_in_variants"])
    for b in cmp["bom"]["rows"]:
        w.writerow([b["variant_part_no"], b["part_no"], b["name"], b["kind"], b["material_id"], b["process"], b["standard"], b["common"],
                    *[b["qty"].get(k, "") for k in keys], *[_r(b["mass_g"].get(k), 3) if b["mass_g"].get(k) is not None else "" for k in keys],
                    *[b["process_family"].get(k, "") or "" for k in keys], ";".join(b["used_in"])])
    return buf.getvalue()


def findings_csv(findings: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["status", "rule_id", "rule_version", "check", "variant", "reference", "message", "suggested_fix"])
    for f in findings:
        w.writerow([f["status"], f["rule_id"], f["rule_version"], f["check"], f.get("variant") or "", f.get("reference") or "", f["message"],
                    f.get("suggested_fix") or ""])
    return buf.getvalue()


# ------------------------------------------------------------------ shared hardware (VAR-HW-*)
def hardware_findings(rows: list[dict], var_rules, reference: str, assembly: bool) -> list[dict]:
    """Every shared-hardware rule: the matching purchased items must be the same in every variant (one stock item)."""
    from . import finding
    from .interfaces import tube_spec
    out = []
    keys = [r["key"] for r in rows if r.get("bom") is not None]
    for h in var_rules.shared_hardware:
        check = f"variant.hardware.{h.id}"
        specs: dict[str, object] = {}
        for r in rows:
            if r.get("bom") is None:
                continue
            if h.match_component_type and not assembly:
                specs[r["key"]] = sorted({c.get("component_id") for c in r.get("components") or [] if c.get("type") == h.match_component_type})
            elif assembly and h.match_role:
                specs[r["key"]] = sorted({(b.get("material_id"), (b.get("process_family") or "")) for b in r["bom"] if b.get("kind") == h.match_role})
            elif not assembly and h.match_kind:
                items = [b for b in r["bom"] if b.get("kind") == h.match_kind]
                if h.match_kind == "spar_tube":
                    ts = tube_spec(r.get("parts") or items)
                    specs[r["key"]] = [] if ts is None else [[ts.get("od_mm"), ts.get("wall_mm"), ts.get("length_mm")]]
                else:
                    specs[r["key"]] = sorted({(b.get("name"), b.get("material_id")) for b in items})
            else:
                specs[r["key"]] = None
        live = {k: v for k, v in specs.items() if v is not None}
        if not live or all(not v for v in live.values()):
            out.append(finding(check, "PASS", f"No '{h.id}' hardware in any variant; nothing to share.", h, reference=reference))
            continue
        ref = live.get(reference)
        for k in keys:
            if k == reference or k not in live:
                continue
            a, b = ref or [], live[k]
            same = a == b
            if not same and h.match_kind == "spar_tube" and a and b and h.dimension_tolerance_mm is not None:
                same = all(x is not None and y is not None and abs(float(x) - float(y)) <= h.dimension_tolerance_mm for x, y in zip(a[0], b[0]))
            msg = (f"'{h.id}' is the same in '{k}' and '{reference}': {b}" if same else
                   f"'{h.id}' differs: '{k}' uses {b or 'none'}, reference '{reference}' uses {a or 'none'}")
            out.append(finding(check, "PASS" if same else h.severity_when_missing, msg, h, variant=k, reference=reference,
                               fix="" if same else "Use one hardware specification for every variant (shared inputs / one spar rule), "
                                                   "or accept a separate stock item per variant.",
                               details={"reference": a, "variant": b}))
    return out
