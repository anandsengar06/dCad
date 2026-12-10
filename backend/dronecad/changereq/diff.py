"""Pure comparison of two design snapshots (version N = `a`, version N+1 = `b`). Deterministic: same inputs, same output, same hash.

Snapshot (built by app/changereq_service.py; plain dicts so tests can fabricate them):
  design   {id, number, state, method, ruleset_id, options}
  parts    [{part_no, name, kind, material_id, process, qty, standard, mass_g, volume_cm3, centroid_mm[3]|None, bbox_mm[6]|None, rule_ids[]}]
  balance  {total_mass_g, cg_mm[3], cg_pct_mac|None} | {error:{code,message,hint}} | None
  findings [{check, status, rule_id, part_no, message}]
  bom      [{part_no, name, qty, make_buy, material, process, mass_g_each, supplier, supplier_pn, unit_price, currency, lead_time_days, moq,
             sourcing_status}]
  tooling  [{tool_id, kind, family, material_id, parts[]}]
  choices  {moulding: {part_no: data}, cnc: {part_no: data}, production: data | None}

Rules used: CHG-TOL-001 (tolerances, warnings), CHG-TLG-001 (tooling policy), CHG-DOC-001 (docs.py), CHG-CAR-001 (carry.py).
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

SEV = {"FAIL": 2, "WARN": 1, "PASS": 0}
MASS_NOISE_G = 0.005          # below this a mass difference is rounding noise, not a change
CG_NOISE_MM = 0.01
OPTION_NOISE = {"point_masses_log", "previous_design_id", "point_masses_updated"}


def canonical(v: Any) -> str:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def sha(v: Any) -> str:
    return hashlib.sha256(canonical(v).encode()).hexdigest()


def _r(v, n=3):
    return None if v is None else round(float(v), n)


def geometry_sha(p: dict) -> str:
    """Identity of a part's geometry as stored (rounded metrics + material + process + feature rule ids). Equal hash = unchanged."""
    return sha({"v": _r(p.get("volume_cm3"), 3), "bb": [_r(x, 2) for x in (p.get("bbox_mm") or [])],
                "c": [_r(x, 2) for x in (p.get("centroid_mm") or [])], "m": p.get("material_id"), "pr": p.get("process"),
                "k": p.get("kind"), "f": sorted(p.get("rule_ids") or [])})[:16]


def _maxabs(a, b):
    if not a or not b or len(a) != len(b):
        return None
    return max(abs(float(x) - float(y)) for x, y in zip(a, b))


def compare_part(pa: dict, pb: dict, tol: dict) -> dict:
    """Field deltas of one part number present in both versions (CHG-TOL-001 decides what counts as geometry change)."""
    d: dict[str, Any] = {}
    va, vb = pa.get("volume_cm3"), pb.get("volume_cm3")
    vol_pct = None
    if va is not None and vb is not None:
        vol_pct = (abs(vb - va) / va * 100.0) if va else (0.0 if vb == 0 else 100.0)
        if vol_pct > tol["part_volume_tol_pct"]:
            d["volume_cm3"] = {"a": _r(va), "b": _r(vb), "delta": _r(vb - va), "delta_pct": _r(vol_pct, 2)}
    elif va != vb:
        d["volume_cm3"] = {"a": _r(va), "b": _r(vb), "delta": None, "delta_pct": None}
    bb = _maxabs(pa.get("bbox_mm"), pb.get("bbox_mm"))
    if bb is not None and bb > tol["part_position_tol_mm"]:
        d["bbox_mm"] = {"a": pa["bbox_mm"], "b": pb["bbox_mm"], "max_delta_mm": _r(bb, 2)}
    elif bb is None and pa.get("bbox_mm") != pb.get("bbox_mm"):
        d["bbox_mm"] = {"a": pa.get("bbox_mm"), "b": pb.get("bbox_mm"), "max_delta_mm": None}
    cc = _maxabs(pa.get("centroid_mm"), pb.get("centroid_mm"))
    if cc is not None and cc > tol["part_position_tol_mm"]:
        d["centroid_mm"] = {"a": pa["centroid_mm"], "b": pb["centroid_mm"], "max_delta_mm": _r(cc, 2)}
    geometry_changed = bool(d)
    ma, mb = pa.get("mass_g"), pb.get("mass_g")
    # mass is derived from volume x density: a mass difference inside the volume tolerance (same material) is tolerated, not a change
    if (geometry_changed or pa.get("material_id") != pb.get("material_id")) and (
            (ma is None) != (mb is None) or (ma is not None and abs(mb - ma) > MASS_NOISE_G)):
        d["mass_g"] = {"a": _r(ma, 2), "b": _r(mb, 2), "delta": None if ma is None or mb is None else _r(mb - ma, 2)}
    for f in ("material_id", "process", "kind", "qty", "name"):
        if pa.get(f) != pb.get(f):
            d[f] = {"a": pa.get(f), "b": pb.get(f)}
    ra, rb = set(pa.get("rule_ids") or []), set(pb.get("rule_ids") or [])
    if ra != rb:
        d["features"] = {"added_rule_ids": sorted(rb - ra), "removed_rule_ids": sorted(ra - rb)}
    ga, gb = geometry_sha(pa), geometry_sha(pb)
    return {"part_no": pa["part_no"], "name": pb.get("name") or pa.get("name"), "status": "changed" if d else "unchanged",
            "geometry_changed": geometry_changed, "changes": d, "geometry_sha_a": ga, "geometry_sha_b": gb,
            "within_tolerance_only": (ga != gb and not d), "rule_id": tol["rule_id"]}


def compare_parts(a: list[dict], b: list[dict], tol: dict) -> dict:
    A, B = {p["part_no"]: p for p in a}, {p["part_no"]: p for p in b}
    rows = []
    for no in sorted(set(A) | set(B)):
        if no not in B:
            rows.append({"part_no": no, "name": A[no].get("name"), "kind": A[no].get("kind"), "status": "removed", "geometry_changed": True, "changes": {},
                         "geometry_sha_a": geometry_sha(A[no]), "geometry_sha_b": None, "within_tolerance_only": False,
                         "mass_g_a": A[no].get("mass_g"), "mass_g_b": None, "rule_id": tol["rule_id"]})
        elif no not in A:
            rows.append({"part_no": no, "name": B[no].get("name"), "kind": B[no].get("kind"), "status": "added", "geometry_changed": True, "changes": {},
                         "geometry_sha_a": None, "geometry_sha_b": geometry_sha(B[no]), "within_tolerance_only": False,
                         "mass_g_a": None, "mass_g_b": B[no].get("mass_g"), "rule_id": tol["rule_id"]})
        else:
            rows.append(compare_part(A[no], B[no], tol))
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("added", "removed", "changed", "unchanged")}
    return {"rule_id": tol["rule_id"], "tolerances": {k: tol[k] for k in ("part_volume_tol_pct", "part_position_tol_mm")},
            "counts": counts, "rows": rows}


def _delta(a, b, n=2):
    if a is None or b is None:
        return {"a": _r(a, n), "b": _r(b, n), "delta": None}
    return {"a": _r(a, n), "b": _r(b, n), "delta": _r(b - a, n)}


def compare_mass_cg(ba: dict | None, bb: dict | None, tol: dict) -> dict:
    out: dict[str, Any] = {"rule_id": tol["rule_id"], "available": False, "findings": []}
    errs = [x["error"] for x in (ba, bb) if x and x.get("error")]
    if ba is None or bb is None or errs:
        out["reason"] = (errs[0] if errs else {"code": "BALANCE_UNAVAILABLE", "message": "no balance report for one of the versions", "hint": ""})
        return out
    out["available"] = True
    out["total_mass_g"] = _delta(ba.get("total_mass_g"), bb.get("total_mass_g"))
    ta, tb = ba.get("total_mass_g"), bb.get("total_mass_g")
    out["total_mass_g"]["delta_pct"] = None if not ta or tb is None else _r((tb - ta) / ta * 100, 2)
    ca, cb = ba.get("cg_mm") or [None] * 3, bb.get("cg_mm") or [None] * 3
    out["cg_x_mm"], out["cg_y_mm"], out["cg_z_mm"] = _delta(ca[0], cb[0]), _delta(ca[1], cb[1]), _delta(ca[2], cb[2])
    out["cg_pct_mac"] = _delta(ba.get("cg_pct_mac"), bb.get("cg_pct_mac"))
    p = out["total_mass_g"]["delta_pct"]
    if p is not None and abs(p) > tol["mass_delta_warn_pct"]:
        out["findings"].append({"status": "WARN", "rule_id": tol["rule_id"], "check": "compare.mass",
                                "message": f"Total mass changes by {p:+.2f} % ({out['total_mass_g']['a']} g -> {out['total_mass_g']['b']} g); "
                                           f"the warning threshold is {tol['mass_delta_warn_pct']} %."})
    d = out["cg_pct_mac"]["delta"]
    if d is not None and abs(d) > tol["cg_delta_warn_pct_mac"]:
        out["findings"].append({"status": "WARN", "rule_id": tol["rule_id"], "check": "compare.cg",
                                "message": f"CG moves by {d:+.2f} % MAC ({out['cg_pct_mac']['a']} -> {out['cg_pct_mac']['b']}); "
                                           f"the warning threshold is {tol['cg_delta_warn_pct_mac']} % MAC."})
    if out["cg_pct_mac"]["delta"] is None:
        out["note"] = "CG in % MAC is not available for one of the versions (no wing plan); the CG shift is given in mm only."
    return out


def _fkey(f: dict) -> tuple:
    return (f.get("check") or "", f.get("rule_id") or "", f.get("part_no") or "")


def compare_findings(fa: list[dict], fb: list[dict]) -> dict:
    """New / resolved / changed FAIL and WARN between the versions, keyed by (check, rule id, part). PASS entries only matter as 'resolved to PASS'."""
    A, B = {}, {}
    for f in fa:
        k = _fkey(f)
        if k not in A or SEV.get(f.get("status"), 0) > SEV.get(A[k].get("status"), 0):
            A[k] = f
    for f in fb:
        k = _fkey(f)
        if k not in B or SEV.get(f.get("status"), 0) > SEV.get(B[k].get("status"), 0):
            B[k] = f
    new, resolved, changed = [], [], []
    row = lambda k, f, **kw: {"check": k[0], "rule_id": k[1] or None, "part_no": k[2] or None, "message": f.get("message", ""), **kw}
    for k in sorted(set(A) | set(B)):
        sa, sb = (A[k]["status"] if k in A else None), (B[k]["status"] if k in B else None)
        va, vb = SEV.get(sa, -1), SEV.get(sb, -1)
        if sa == sb:
            continue
        if vb >= 1 and va < 1:
            new.append(row(k, B[k], status=sb, was=sa))
        elif va >= 1 and vb < 1:
            resolved.append(row(k, A[k], status=sa, now=sb))
        elif va >= 1 and vb >= 1:
            changed.append(row(k, B[k], status_a=sa, status_b=sb))
    cnt = lambda fs, s: sum(1 for f in fs if f.get("status") == s)
    return {"new": new, "resolved": resolved, "changed": changed,
            "counts_a": {s: cnt(fa, s) for s in ("PASS", "WARN", "FAIL")}, "counts_b": {s: cnt(fb, s) for s in ("PASS", "WARN", "FAIL")}}


SOURCING_COLS = ("supplier", "supplier_pn", "unit_price", "currency", "lead_time_days", "moq", "sourcing_status")


def compare_bom(a: list[dict], b: list[dict]) -> dict:
    A, B = {r["part_no"]: r for r in a}, {r["part_no"]: r for r in b}
    rows = []
    for no in sorted(set(A) | set(B)):
        ra, rb = A.get(no), B.get(no)
        if ra is None or rb is None:
            r = rb or ra
            rows.append({"part_no": no, "name": r.get("name"), "status": "added" if ra is None else "removed", "changes": {},
                         "qty_a": None if ra is None else ra.get("qty"), "qty_b": None if rb is None else rb.get("qty")})
            continue
        ch = {}
        for f in ("name", "qty", "make_buy", "material", "process", "mass_g_each", *SOURCING_COLS):
            if ra.get(f) != rb.get(f):
                ch[f] = {"a": ra.get(f), "b": rb.get(f)}
        rows.append({"part_no": no, "name": rb.get("name"), "status": "changed" if ch else "unchanged", "changes": ch,
                     "qty_a": ra.get("qty"), "qty_b": rb.get("qty")})
    return {"counts": {k: sum(1 for r in rows if r["status"] == k) for k in ("added", "removed", "changed", "unchanged")}, "rows": rows}


def _cost(rows: list[dict]) -> tuple[dict, list[str]]:
    tot: dict[str, float] = {}
    unpriced = []
    for r in rows:
        p, cur = r.get("unit_price"), r.get("currency")
        if p is None or not cur:
            if r.get("make_buy") == "Buy":
                unpriced.append(r["part_no"])
            continue
        tot[cur] = tot.get(cur, 0.0) + float(p) * int(r.get("qty") or 1)
    return tot, sorted(unpriced)


def compare_cost(a: list[dict], b: list[dict]) -> dict:
    """Cost delta ONLY from recorded unit prices of purchased parts, per currency. No price is estimated; a missing price is listed, not filled."""
    ta, ua = _cost(a)
    tb, ub = _cost(b)
    cur = sorted(set(ta) | set(tb))
    return {"basis": "recorded unit prices of the supplier directory x BOM quantity (the directory as it is now, applied to both versions)",
            "per_currency": [{"currency": c, "a": _r(ta.get(c, 0.0), 2), "b": _r(tb.get(c, 0.0), 2), "delta": _r(tb.get(c, 0.0) - ta.get(c, 0.0), 2)}
                             for c in cur],
            "unpriced_purchased_parts_a": ua, "unpriced_purchased_parts_b": ub,
            "note": "" if cur else "No recorded prices: no cost delta is given (nothing is estimated)."}


def compare_tooling(a: list[dict], b: list[dict], part_rows: list[dict], pol: dict) -> dict:
    """Tools whose part membership changed or whose parts changed (CHG-TLG-001). No EUR value unless report_eur_values is on AND the family has a rework cost."""
    A, B = {t["tool_id"]: t for t in a}, {t["tool_id"]: t for t in b}
    touched = {r["part_no"] for r in part_rows if r["status"] != "unchanged"}
    geom = {r["part_no"] for r in part_rows if r["status"] in ("added", "removed") or r.get("geometry_changed")
            or any(k in r["changes"] for k in ("material_id", "process", "features"))}
    rework = {x["family"]: x["rework_cost_eur"] for x in pol.get("tool_rework_cost_eur_by_family", [])}
    same = {r["part_no"] for r in part_rows if r["status"] in ("unchanged", "changed")}   # parts present in both versions
    rows, pending = [], []
    for tid in sorted(set(A) | set(B)):
        ta, tb = A.get(tid), B.get(tid)
        t = tb or ta
        if (ta is None or tb is None) and all(p in same for p in t["parts"]):
            # the part exists in both versions: the tool differs only because an accepted choice exists on one version and not on the other
            pending.append({"tool_id": tid, "kind": t.get("kind"), "family": t.get("family"), "parts": sorted(t["parts"]), "rule_id": pol["rule_id"],
                            "reason": "part exists in both versions; the accepted choice that defines this tool exists only on " + ("N" if tb is None else "N+1")
                                      + (" (carry-over pending, see the carry-over list)" if tb is None else "")})
            continue
        if ta is None:
            st, why = "new", "tool needed for N+1 only"
        elif tb is None:
            st, why = "obsolete", "tool no longer needed in N+1"
        else:
            pa, pb = sorted(ta["parts"]), sorted(tb["parts"])
            hit = sorted(set(pa) & geom | set(pb) & geom)
            if pa != pb:
                st, why = "membership_changed", f"parts {pa} -> {pb}"
            elif hit and pol.get("flag_tools_whose_parts_changed", True):
                st, why = "rework_needed", f"parts changed: {', '.join(hit)}"
            else:
                continue
        row = {"tool_id": tid, "kind": t.get("kind"), "family": t.get("family"), "status": st, "reason": why,
               "parts_a": sorted(ta["parts"]) if ta else [], "parts_b": sorted(tb["parts"]) if tb else [], "rule_id": pol["rule_id"]}
        if pol.get("report_eur_values"):
            row["rework_cost_eur"] = rework.get(t.get("family"))
        rows.append(row)
    out = {"rule_id": pol["rule_id"], "tool_count_a": len(A), "tool_count_b": len(B), "affected": rows,
           "eur_values_reported": bool(pol.get("report_eur_values")), "pending_choices": pending,
           "basis": "tools are derived from the stored parts and the accepted moulding / CNC choices (one tool per moulded part number; "
                    "mirror / identical-part sharing needs the full moulding report)",
           "unaffected_tool_count": len(set(A) & set(B)) - sum(1 for r in rows if r["status"] in ("membership_changed", "rework_needed"))}
    if pol.get("report_eur_values"):
        out["rework_total_eur"] = _r(sum(r.get("rework_cost_eur") or 0 for r in rows if r["status"] in ("rework_needed", "membership_changed")), 2)
    return out


def compare_options(oa: dict, ob: dict) -> list[dict]:
    keys = sorted((set(oa) | set(ob)) - OPTION_NOISE)
    return [{"option": k, "a": oa.get(k), "b": ob.get(k)} for k in keys if canonical(oa.get(k)) != canonical(ob.get(k))]


def choice_changes(a: dict, b: dict, common: set[str]) -> dict:
    """Accepted choices that differ between the versions for part numbers present in both (an input of 'process_choices')."""
    out = {}
    for store in ("moulding", "cnc"):
        ca, cb = a.get(store) or {}, b.get(store) or {}
        diffs = sorted(no for no in common if canonical(_core(ca.get(no))) != canonical(_core(cb.get(no))))
        if diffs:
            out[store] = diffs
    pa, pb = _core(a.get("production")), _core(b.get("production"))
    if canonical(pa) != canonical(pb):
        out["production"] = ["(design-level assumptions)"]
    return out


def _core(d):
    if not d:
        return None
    return {k: v for k, v in d.items() if k not in ("by", "at", "carried_over")}


def compare(a: dict, b: dict, rules) -> dict:
    """Full comparison. `rules` is the typed changereq.yaml (ChangeReqFile). Returns the JSON-able report (no timestamps) with its sha256."""
    T, L = rules.tolerances, rules.tooling
    tol = {"rule_id": T.rule_id, "part_volume_tol_pct": T.part_volume_tol_pct, "part_position_tol_mm": T.part_position_tol_mm,
           "mass_delta_warn_pct": T.mass_delta_warn_pct, "cg_delta_warn_pct_mac": T.cg_delta_warn_pct_mac}
    pol = {"rule_id": L.rule_id, "flag_tools_whose_parts_changed": L.flag_tools_whose_parts_changed, "report_eur_values": L.report_eur_values,
           "tool_rework_cost_eur_by_family": [x.model_dump() for x in L.tool_rework_cost_eur_by_family]}
    parts = compare_parts(a["parts"], b["parts"], tol)
    common = {p["part_no"] for p in a["parts"]} & {p["part_no"] for p in b["parts"]}
    cmp = {
        "format": "dronecad.change_comparison/1",
        "a": {k: a["design"].get(k) for k in ("id", "number", "state", "method", "ruleset_id")},
        "b": {k: b["design"].get(k) for k in ("id", "number", "state", "method", "ruleset_id")},
        "rule_ids": sorted({T.rule_id, L.rule_id, rules.documents.rule_id, rules.carry_over.rule_id, rules.release.rule_id}),
        "parts": parts,
        "options": compare_options(a["design"].get("options") or {}, b["design"].get("options") or {}),
        "mass_cg": compare_mass_cg(a.get("balance"), b.get("balance"), tol),
        "findings": {**compare_findings(a.get("findings") or [], b.get("findings") or []),
                     # the findings are design + balance (CG) checks; whether the balance part could be run in each version
                     "scope": "design + balance" if (a.get("balance_check") or b.get("balance_check")) else "design",
                     "balance_a": a.get("balance_check"), "balance_b": b.get("balance_check")},
        "bom": compare_bom(a.get("bom") or [], b.get("bom") or []),
        "cost": compare_cost(a.get("bom") or [], b.get("bom") or []),
        "tooling": compare_tooling(a.get("tooling") or [], b.get("tooling") or [], parts["rows"], pol),
        "choice_changes": choice_changes(a.get("choices") or {}, b.get("choices") or {}, common),
        "ruleset_changed": (a["design"].get("ruleset_id") != b["design"].get("ruleset_id")),
    }
    return cmp


def seal(cmp: dict) -> dict:
    """Attach the stable comparison hash (sha256 of the canonical JSON of everything else) and return the comparison."""
    body = {k: v for k, v in cmp.items() if k != "comparison_sha"}
    return {**body, "comparison_sha": sha(body)}
