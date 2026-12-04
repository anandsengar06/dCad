"""Harness report: routed length, wire class selection, voltage drop, connector ratings, pinouts and the BOM. Pure and deterministic
(no clock, no randomness). Every number is an ESTIMATE from placeholder rules; the formulas are stated in the output (`formulas`).

Per link (I = link current per conductor, A):
    path        = sum of axis-aligned (Manhattan) distances through [start, waypoints / channels, end]; a channel is entered at its nearer end
                  and followed along its points. Start / end = node position + connector offset (design frame, mm).
    routed      = path + bends x bend_allowance + 2 x termination_allowance                 (HAR-RTE-001)
    length      = routed x (1 + slack_pct / 100)           (or the user's length_override_mm, then taken as final)
    wire class  = smallest class with max_current_a >= I x margin (HAR-SEL-001) whose drop is <= warn_drop_pct (HAR-VDR-001); else the largest, with a finding
    R_total     = resistance_per_m x length / 1000 x (2 if round_trip) + contact resistance of the catalogued connectors of both ends   [mohm]
    drop        = I x R_total / 1000 [V];   drop_pct = 100 x drop / V_link
"""
from __future__ import annotations

import math
from typing import Optional

from . import DISCLAIMER
from .model import is_empty

STATUS_ORDER = {"PASS": 0, "INFO": 1, "WARN": 2, "FAIL": 3}


def _r(v: float, n: int = 3) -> float:
    v = round(float(v), n)
    return 0.0 if v == 0 else v


def _f(rule_id: str, status: str, code: str, subject: str, message: str, hint: str = "") -> dict:
    return {"rule_id": rule_id, "status": status, "code": code, "subject": subject, "message": message, "hint": hint}


def _l1(a, b) -> float:
    return sum(abs(float(a[k]) - float(b[k])) for k in range(3))


def _legs(a, b) -> int:
    return sum(1 for k in range(3) if abs(float(a[k]) - float(b[k])) > 1e-9)


def route(start, end, via: list[dict], channels: dict) -> dict:
    """Axis-aligned path length through waypoints and channels. Returns {path_mm, bends, points}."""
    pts: list[list[float]] = [list(start)]
    cur = list(start)
    for v in via:
        if "point_mm" in v:
            pts.append(list(v["point_mm"]))
        else:
            ch = channels[v["channel"]]["points_mm"]
            seq = ch if _l1(cur, ch[0]) <= _l1(cur, ch[-1]) else list(reversed(ch))     # nearer end first (ties: as drawn)
            pts.extend(list(p) for p in seq)
        cur = pts[-1]
    pts.append(list(end))
    path, legs = 0.0, 0
    for a, b in zip(pts, pts[1:]):
        path += _l1(a, b)
        legs += _legs(a, b)
    return {"path_mm": path, "bends": max(legs - 1, 0), "points": pts}


def build(inp: dict, rs, *, node_positions: Optional[dict] = None) -> dict:
    """The full report for a normalised input (model.parse_input). `rs` has .harness (required) and .connectors (optional)."""
    har = rs.harness
    cons = getattr(rs, "connectors", None)
    findings: list[dict] = []
    nodes = {n["id"]: n for n in inp["nodes"]}
    chans = {c["id"]: c for c in inp["channels"]}
    pos = dict(node_positions or {})
    nominal = (inp.get("settings") or {}).get("nominal_voltage_v")
    sel, vdr, rte, crt, pin, bom = har.selection, har.voltage_drop, har.routing, har.connector_rating, har.pinout, har.bom

    if is_empty(inp):
        findings.append(_f(pin.rule_id, "WARN", "HARNESS_EMPTY", "harness", "No harness has been entered for this design: nothing was checked.",
                           "Add nodes (battery, ESC, flight controller ...), their connectors and the links between them on the Harness tab."))

    def end_xyz(end: dict):
        n = nodes[end["node"]]
        p = n["position_mm"] or pos.get(end["node"])
        if p is None:
            return None
        off = next((c["offset_mm"] for c in n["connectors"] if c["id"] == end["connector"]), None) if end["connector"] else None
        return [p[k] + (off[k] if off else 0.0) for k in range(3)]

    def catalogue_of(end: dict):
        if not end["connector"] or cons is None:
            return None
        cid = next((c["connector_id"] for c in nodes[end["node"]]["connectors"] if c["id"] == end["connector"]), None)
        return cons.connector(cid) if cid else None

    links_out = []
    for l in sorted(inp["links"], key=lambda x: x["id"]):
        subj = f"link {l['id']}"
        I = l["current_a"]
        V = l["voltage_v"] if l["voltage_v"] is not None else nominal
        n_cond = l["conductors_count"] or sel.default_conductors(l["kind"])
        a, b = end_xyz(l["from"]), end_xyz(l["to"])
        row = {"id": l["id"], "name": l["name"], "kind": l["kind"], "from": l["from"], "to": l["to"], "current_a": I, "voltage_v": V,
               "conductors_count": n_cond, "findings": []}
        lf = row["findings"]
        # ---- routed length (HAR-RTE-001)
        if l["length_override_mm"] is not None:
            length = l["length_override_mm"]
            row["length"] = {"basis": "user length_override_mm", "length_mm": _r(length)}
            routed = None
        elif a is None or b is None:
            length = None
            missing = [e["node"] for e, p in ((l["from"], a), (l["to"], b)) if p is None]
            row["length"] = {"basis": "not computed", "length_mm": None}
            lf.append(_f(rte.rule_id, "WARN", "LENGTH_UNKNOWN", subj, f"No position for node(s) {', '.join(missing)} and no length override: the length, wire mass and voltage drop are not computed.",
                         "Enter the node position (mm, design frame: X aft, Y starboard, Z up) or a length override for this link."))
        else:
            rt = route(a, b, l["via"], chans)
            routed = rt["path_mm"] + rt["bends"] * rte.bend_allowance_mm + 2 * rte.termination_allowance_mm
            length = routed * (1 + rte.slack_pct / 100.0)
            row["length"] = {"basis": "estimate", "path_mm": _r(rt["path_mm"]), "bends": rt["bends"], "bend_allowance_mm": rte.bend_allowance_mm,
                             "termination_allowance_mm": rte.termination_allowance_mm, "slack_pct": rte.slack_pct, "routed_mm": _r(routed),
                             "length_mm": _r(length), "points_mm": [[_r(c, 2) for c in p] for p in rt["points"]]}
        if length is not None and length > rte.max_run_mm + 1e-9:
            lf.append(_f(rte.rule_id, "WARN", "RUN_TOO_LONG", subj, f"The run is {length:.0f} mm, above the maximum {rte.max_run_mm:g} mm of {rte.rule_id}.",
                         "Move the nodes closer, route through a shorter channel, or have an engineer accept a longer run."))
        # ---- wire class (HAR-SEL-001 / HAR-WIRE-001) and voltage drop (HAR-VDR-001)
        contact_mohm, contact_unknown = 0.0, []
        for e in (l["from"], l["to"]):
            c = catalogue_of(e)
            if c is not None and c.contact_resistance_mohm is not None:
                contact_mohm += c.contact_resistance_mohm
            elif e["connector"]:
                contact_unknown.append(f"{e['node']}/{e['connector']}")

        def drop_for(wc):
            if length is None or I is None or V is None:
                return None
            r_cable = wc.resistance_per_m_mohm * length / 1000.0 * (2 if vdr.round_trip else 1)
            r_tot = r_cable + (contact_mohm if vdr.include_connector_resistance else 0.0)
            dv = I * r_tot / 1000.0
            return {"r_cable_mohm": _r(r_cable), "r_contacts_mohm": _r(contact_mohm if vdr.include_connector_resistance else 0.0), "r_total_mohm": _r(r_tot),
                    "drop_v": _r(dv, 4), "drop_pct": _r(100.0 * dv / V, 3)}
        wire, wrow = None, {"rule_id": har.wire.rule_id}
        if I is None:
            lf.append(_f(sel.rule_id, "WARN", "CURRENT_MISSING", subj, "No current entered: the wire class and the voltage drop are not selected.", "Enter the link current in A (per conductor)."))
        else:
            need = I * sel.current_margin_factor
            check_drop = l["kind"] in vdr.applies_to_kinds
            if l["wire_class"]:
                wire = har.wire.get(l["wire_class"])
                wrow["basis"] = "user choice"
            else:
                wrow["basis"] = f"smallest class with max_current_a >= {need:.4g} A (I x {sel.current_margin_factor:g})" + (f" and drop <= {vdr.warn_drop_pct:g} %" if check_drop else "")
                cand = [c for c in har.wire.classes if c.max_current_a >= need - 1e-9]
                for c in cand:
                    d = drop_for(c) if check_drop else None
                    if d is None or d["drop_pct"] <= vdr.warn_drop_pct + 1e-9:
                        wire = c
                        break
                if wire is None:
                    wire = cand[-1] if cand else har.wire.classes[-1]
                    if not cand:
                        lf.append(_f(har.wire.rule_id, "FAIL", "NO_WIRE_CLASS", subj, f"{I:g} A x {sel.current_margin_factor:g} = {need:.4g} A is above the largest wire class ({wire.id}, {wire.max_current_a:g} A).",
                                     "Split the link into parallel conductors with a lower current each, or have engineers extend the wire table."))
            wrow.update({"class_id": wire.id, "label": wire.label, "max_current_a": wire.max_current_a, "required_a": _r(need, 4), "mass_g_per_m": wire.mass_g_per_m,
                         "outer_diameter_mm": wire.outer_diameter_mm})
            if I > wire.max_current_a + 1e-9:
                lf.append(_f(har.wire.rule_id, "FAIL", "WIRE_BELOW_CURRENT", subj, f"{wire.id} carries {wire.max_current_a:g} A, less than the link current {I:g} A.", "Choose a larger wire class."))
            elif need > wire.max_current_a + 1e-9 and l["wire_class"]:
                lf.append(_f(sel.rule_id, "WARN", "WIRE_BELOW_MARGIN", subj, f"{wire.id} carries {wire.max_current_a:g} A, below {I:g} A x {sel.current_margin_factor:g} = {need:.4g} A.", "Choose a larger wire class or accept the lower margin."))
            if check_drop:
                if V is None:
                    lf.append(_f(vdr.rule_id, "WARN", "VOLTAGE_MISSING", subj, "No voltage for this power link (and no nominal voltage in the settings): the voltage drop is not computed.", "Enter the link voltage or the nominal voltage."))
                elif length is None:
                    pass
                else:
                    d = drop_for(wire)
                    row["voltage_drop"] = {"rule_id": vdr.rule_id, **d, "warn_pct": vdr.warn_drop_pct, "limit_pct": vdr.limit_drop_pct, "round_trip": vdr.round_trip}
                    if contact_unknown and vdr.include_connector_resistance:
                        lf.append(_f(vdr.rule_id, "INFO", "CONTACT_RESISTANCE_UNKNOWN", subj, f"No catalogue contact resistance for {', '.join(contact_unknown)}: it is not in the drop.", "Pick the catalogue connector on the node, or accept the lower drop."))
                    if d["drop_pct"] > vdr.limit_drop_pct + 1e-9:
                        lf.append(_f(vdr.rule_id, "FAIL", "VOLTAGE_DROP_LIMIT", subj, f"Estimated drop {d['drop_pct']:.2f} % ({d['drop_v']:.3f} V) is above the limit {vdr.limit_drop_pct:g} %.", "Shorten the run, use a larger wire class or a higher voltage."))
                    elif d["drop_pct"] > vdr.warn_drop_pct + 1e-9:
                        lf.append(_f(vdr.rule_id, "WARN", "VOLTAGE_DROP_WARN", subj, f"Estimated drop {d['drop_pct']:.2f} % ({d['drop_v']:.3f} V) is above the warning level {vdr.warn_drop_pct:g} %.", "Shorten the run or use a larger wire class."))
        row["wire"] = wrow if wire is not None else None
        # ---- connector ratings (HAR-CON-001)
        crow = []
        for side in ("from", "to"):
            e = l[side]
            if not e["connector"]:
                continue
            c = catalogue_of(e)
            nm = f"{e['node']}/{e['connector']}"
            if c is None:
                if crt.warn_rating_unknown:
                    lf.append(_f(crt.rule_id, "WARN", "CONNECTOR_NOT_IN_CATALOGUE", subj, f"{nm} has no catalogue connector: its current rating is unknown.", "Pick a connector from the catalogue on the node (Harness tab)."))
                crow.append({"end": nm, "connector_id": None})
                continue
            crow.append({"end": nm, "connector_id": c.id, "current_rating_a": c.current_rating_a if c.rating_known else None, "verified": c.verified})
            if not c.rating_known:
                if crt.warn_rating_unknown:
                    lf.append(_f(crt.rule_id, "WARN", "CONNECTOR_RATING_UNKNOWN", subj, f"{c.id} ({nm}) has no published current rating in the catalogue (PLACEHOLDER).", "An engineer must enter the datasheet rating in connectors.yaml."))
            else:
                if I is not None and I * crt.current_margin_factor > c.current_rating_a + 1e-9:
                    lf.append(_f(crt.rule_id, "FAIL" if I > c.current_rating_a + 1e-9 else "WARN", "CONNECTOR_RATING_EXCEEDED", subj,
                                 f"{I:g} A x {crt.current_margin_factor:g} = {I * crt.current_margin_factor:.4g} A is above the {c.current_rating_a:g} A rating of {c.id} at {nm}.", "Choose a connector with a higher rating."))
                if crt.warn_rating_conflict and c.rating_conflict:
                    lf.append(_f(crt.rule_id, "WARN", "CONNECTOR_RATING_CONFLICT", subj, f"Sources disagree on the rating of {c.id}.", "Read the datasheet; see the connector notes."))
                if crt.warn_unverified and not c.verified:
                    lf.append(_f(crt.rule_id, "INFO", "CONNECTOR_RATING_UNVERIFIED", subj, f"The rating of {c.id} is not verified against a datasheet or a measurement.", "An engineer verifies it in connectors.yaml."))
        row["connectors"] = crow
        # ---- quantities for the BOM and the totals
        row["mass_g"] = None if wire is None or length is None else _r(wire.mass_g_per_m * length / 1000.0 * n_cond, 2)
        row["status"] = max((f["status"] for f in lf), key=lambda s: STATUS_ORDER[s], default="PASS")
        links_out.append(row)

    # ---- pinouts (HAR-PIN-001): never invented, an empty pinout is a loud warning
    used = {}
    for l in inp["links"]:
        for side in ("from", "to"):
            e = l[side]
            if e["connector"]:
                used.setdefault(f"{e['node']}/{e['connector']}", []).append(l["id"])
    pin_rows = []
    for key in sorted({f"{n['id']}/{c['id']}" for n in inp["nodes"] for c in n["connectors"]}):
        nid, cid = key.split("/")
        conn = next(c for c in nodes[nid]["connectors"] if c["id"] == cid)
        cat = cons.connector(conn["connector_id"]) if (cons is not None and conn["connector_id"]) else None
        rows = inp["pinouts"].get(key) or []
        info = {"key": key, "label": conn["label"], "connector_id": conn["connector_id"], "used_by_links": sorted(used.get(key, [])), "pins": rows, "pins_count": len(rows),
                "contacts_count": cat.contacts_count if cat is not None else None, "findings": []}
        if pin.require_pinout and not rows and (key in used or not used):
            info["findings"].append(_f(pin.rule_id, "WARN", "PINOUT_EMPTY", key, f"Connector {key} is {'used by ' + ', '.join(sorted(used[key])) if key in used else 'on the harness'} but has no pinout. DroneCAD never invents a pinout.",
                                       "Enter the pin table on the Harness tab or import a CSV / XLSX (node, connector, pin, signal)."))
        elif rows and pin.require_pin_count_match and info["contacts_count"] is not None and len(rows) != info["contacts_count"]:
            info["findings"].append(_f(pin.rule_id, "WARN", "PIN_COUNT_MISMATCH", key, f"{key} lists {len(rows)} pins, the catalogue connector {conn['connector_id']} has {info['contacts_count']} contacts.", "Complete the pin table or check the connector."))
        info["status"] = max((f["status"] for f in info["findings"]), key=lambda s: STATUS_ORDER[s], default="PASS")
        pin_rows.append(info)

    # ---- BOM (HAR-BOM-001): make / buy rows, no supplier data
    bom_rows = []
    wire_m: dict[str, float] = {}
    sleeve_m = 0.0
    terminals = 0
    unlen = []
    for r in links_out:
        if r["wire"] is not None and r["length"]["length_mm"] is not None:
            wire_m[r["wire"]["class_id"]] = wire_m.get(r["wire"]["class_id"], 0.0) + r["length"]["length_mm"] / 1000.0 * r["conductors_count"]
            sleeve_m += r["length"]["length_mm"] / 1000.0 * bom.sleeving_coverage_pct / 100.0
        else:
            unlen.append(r["id"])
        terminals += r["conductors_count"] * 2 * bom.terminals_per_conductor_end_count
    for cid in sorted(wire_m):
        w = har.wire.get(cid)
        bom_rows.append({"item": f"Wire {w.id}", "description": f"{w.label}, {w.outer_diameter_mm:g} mm OD", "qty": _r(wire_m[cid] * (1 + bom.cut_waste_pct / 100.0), 3), "unit": "m",
                         "make_buy": "buy", "basis": f"{wire_m[cid]:.3f} m + {bom.cut_waste_pct:g} % cut waste", "rule_id": bom.rule_id})
    cc: dict[str, int] = {}
    unc = 0
    for n in sorted(inp["nodes"], key=lambda x: x["id"]):
        for c in n["connectors"]:
            if c["connector_id"]:
                cc[c["connector_id"]] = cc.get(c["connector_id"], 0) + 1
            else:
                unc += 1
    for k in sorted(cc):
        cat = cons.connector(k) if cons is not None else None
        bom_rows.append({"item": f"Connector {k}", "description": (cat.part_family_name if cat else k), "qty": cc[k], "unit": "pcs", "make_buy": "buy",
                         "basis": "one per node connector (a mated pair counts both halves only if both are entered)", "rule_id": bom.rule_id})
    if unc:
        bom_rows.append({"item": "Connector (not specified)", "description": "node connector without a catalogue id", "qty": unc, "unit": "pcs", "make_buy": "buy",
                         "basis": "needs a catalogue pick before purchase", "rule_id": bom.rule_id})
    if terminals:
        bom_rows.append({"item": "Terminal", "description": "crimp / solder terminal, type not specified", "qty": terminals, "unit": "pcs", "make_buy": "buy",
                         "basis": f"{bom.terminals_per_conductor_end_count} per conductor end x 2 ends", "rule_id": bom.rule_id})
    if sleeve_m > 0:
        bom_rows.append({"item": "Sleeving", "description": "protective sleeving, size not specified", "qty": _r(sleeve_m, 3), "unit": "m", "make_buy": "buy",
                         "basis": f"routed length x {bom.sleeving_coverage_pct:g} % coverage", "rule_id": bom.rule_id})
    if inp["links"]:
        bom_rows.append({"item": "Wiring harness", "description": f"{len(inp['links'])} links, assembled in-house to the table of this report", "qty": 1, "unit": "pcs", "make_buy": "make",
                         "basis": "harness assembly", "rule_id": bom.rule_id})
    if unlen:
        findings.append(_f(bom.rule_id, "WARN", "BOM_INCOMPLETE", "bom", f"Wire and sleeving quantities exclude link(s) without a length or a wire class: {', '.join(sorted(unlen))}.", "Give them a length (positions or override) and a current."))

    # ---- flags (never PASS)
    flags = [{"rule_id": f.rule_id, "rule_version": f.version, "topic": f.topic, "status": f.status_emitted, "text": f.text, "required_signoff_role": f.required_signoff_role} for f in har.flags]
    all_f = findings + [x for r in links_out for x in r["findings"]] + [x for p in pin_rows for x in p["findings"]]
    checks_status = max((f["status"] for f in all_f), key=lambda s: STATUS_ORDER[s], default="PASS")
    status = max([checks_status] + [f["status"] for f in flags], key=lambda s: STATUS_ORDER[s])      # the flags are WARN: the overall result is never PASS
    total_len = sum(r["length"]["length_mm"] or 0.0 for r in links_out if r["length"]["length_mm"] is not None)
    return {
        "rule_ids": {"wire": har.wire.rule_id, "selection": sel.rule_id, "voltage_drop": vdr.rule_id, "routing": rte.rule_id, "connector_rating": crt.rule_id, "pinout": pin.rule_id, "bom": bom.rule_id},
        "placeholder_rules": True, "disclaimer": DISCLAIMER, "no_analysis": ["heat", "EMI", "vibration", "fusing", "polarity", "mating"],
        "status": status, "checks_status": checks_status, "signoff_required": True, "settings": inp["settings"],
        "totals": {"links_count": len(links_out), "nodes_count": len(inp["nodes"]), "wire_length_mm": _r(total_len, 1),
                   "wire_mass_g": _r(sum(r["mass_g"] or 0.0 for r in links_out), 2), "pinouts_missing": sum(1 for p in pin_rows if any(f["code"] == "PINOUT_EMPTY" for f in p["findings"]))},
        "nodes": [{"id": n["id"], "name": n["name"], "kind": n["kind"], "position_mm": n["position_mm"], "connectors": n["connectors"]} for n in sorted(inp["nodes"], key=lambda x: x["id"])],
        "channels": sorted(inp["channels"], key=lambda x: x["id"]), "links": links_out, "pinouts": pin_rows, "bom": bom_rows, "findings": all_f, "flags": flags,
        "formulas": {"routed": "path (Manhattan through waypoints / channels) + bends x bend_allowance + 2 x termination_allowance", "length": "routed x (1 + slack_pct / 100)",
                     "drop": "I x (resistance_per_m x length x (2 if round trip) + contact resistances) / 1000; pct = 100 x drop / V"},
    }
