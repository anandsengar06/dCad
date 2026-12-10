"""Per-part CNC report, the assembly CNC plan (nesting, machine hours by scenario), the machining brief, cnc_plan.csv and the export
files. Deterministic: parts in the order given, sorted lists with explicit tie-breaks, rounded numbers."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Optional

import numpy as np
import trimesh
from shapely import affinity
from shapely.geometry import Polygon

from . import DISCLAIMER, CncError, TAG_CLASS
from .estimate import (MACHINE_FOR, _f, checks, choose_stock, classify_holes, cost, cycle, pick_machine, pick_stock, plant_capacity,
                       setups)
from .geometry import AX, analyse, inside_corners
from .nesting import kits_per_sheet, nest, normalise, sheet_svg, write_sheet_dxf

COMPATIBLE = {"plate": ("router_2_5d", "laser"), "prismatic": ("mill_3axis",), "turned": ("lathe", "mill_3axis"), "needs_5axis": ("mill_3axis",)}
CSV_HEADER = ["part_no", "name", "qty_per_aircraft", "class", "machine", "stock", "stock_form", "stock_blank_mm", "buy_to_fly", "setups",
              "cycle_s", "unit_eur_low", "unit_eur_high", "machine_hours_per_month", "machines_needed", "fail", "warn", "rule_ids"]


def _r(v, n=3):
    return None if v is None else round(float(v), n)


def rules_or_error(rs):
    if rs is None or getattr(rs, "cnc", None) is None:
        rid = getattr(rs, "ruleset_id", "?")
        raise CncError("CNC_RULES_MISSING", f"Rule set {rid} has no cnc.yaml, so machines, stock, tools, cutting data and nesting rules are not "
                       "defined.", "Add config/rules/cnc.yaml (shipped with DroneCAD) through the rule approval flow.")
    return rs.cnc


def profile_dict(poly: Polygon) -> dict:
    return {"outer": [[round(x, 3), round(y, 3)] for x, y in list(poly.exterior.coords)[:-1]],
            "holes": [[[round(x, 3), round(y, 3)] for x, y in list(r.coords)[:-1]] for r in poly.interiors]}


def polygon_of(pd: dict) -> Polygon:
    return Polygon(pd["outer"], pd["holes"])


# ------------------------------------------------------------------ one part
def part_report(mesh: trimesh.Trimesh, *, part_no: str, name: str, rs, material_id: Optional[str] = None, qty: int = 1,
                volume_per_month: float = 1000.0, stock_choice: Optional[str] = None, machine_choice: Optional[str] = None,
                finishes: Optional[list] = None, tag: Optional[str] = None, scenarios: Optional[list] = None) -> tuple[dict, dict]:
    """(report, internals). Raises CncError for missing rules / unknown choices / unusable meshes."""
    rules = rules_or_error(rs)
    if not (volume_per_month > 0) or volume_per_month > 10_000_000:
        raise CncError("BAD_VOLUME", f"Volume {volume_per_month!r} aircraft/month is not usable.", "Give a positive number up to 10,000,000.")
    A = analyse(mesh, rules)
    klass = A["class"]
    notes = list(A["notes"])
    if tag in TAG_CLASS and TAG_CLASS[tag] != klass:
        notes.append(f"The body tag '{tag}' says {TAG_CLASS[tag]}, the geometry says {klass} ({A['class_reason']}); the geometry class is used "
                     "for the estimate - check the tag or the model.")
    machine, msrc = pick_machine(rules, klass, machine_choice)
    if machine.kind not in COMPATIBLE[klass]:
        raise CncError("MACHINE_NOT_SUITABLE", f"Machine '{machine.id}' ({machine.kind}) cannot make a {klass} part ({part_no}).",
                       f"Use one of: {', '.join(m.id for m in rules.machines if m.kind in COMPATIBLE[klass])}.")
    if machine.kind == "mill_3axis" and klass == "turned":
        klass_est = "prismatic"
        notes.append("Turned part milled on request (machine choice): estimated as a prismatic part from block stock.")
    else:
        klass_est = klass
    stock, ssrc = pick_stock(rules, klass_est, material_id, stock_choice)
    if stock is None:
        raise CncError("NO_STOCK_MATERIAL", f"cnc.yaml has no stock material for a {klass_est} part ({part_no}).", "Add a stock material to cnc.yaml.")
    holes = classify_holes(A, rules, klass_est)
    # plate: nesting orientation, blank, parts per sheet
    profile, ppsheet, plate_mass_g, blank = None, None, None, None
    if klass_est == "plate" and (A.get("_profile") or {}).get("ok"):
        poly, ang = normalise(A["_profile"]["polygon"])
        profile = {"profile": profile_dict(poly), "angle_deg": _r(ang, 3), "area_mm2": _r(poly.area, 2), "w_mm": _r(poly.bounds[2], 3), "h_mm": _r(poly.bounds[3], 3)}
        blank = (poly.bounds[2], poly.bounds[3])
    stock_info = choose_stock(A, klass_est if klass_est != "needs_5axis" else "prismatic", stock, rules, blank)
    if profile is not None and stock_info.get("ok"):
        pc = rules.plate_cutting
        sw, sh = sorted(stock.sheet_size_mm, reverse=True)
        n = nest([{"key": f"{part_no}#{i}", "part_no": part_no, "poly": polygon_of(profile["profile"]), "area_mm2": profile["area_mm2"]} for i in range(400)],
                 sw, sh, pc.sheet_margin_mm, pc.part_spacing_mm, max_sheets=1)
        ppsheet = len(n["sheets"][0]["placements"]) if n["sheets"] else 0
        if ppsheet:
            sheet_mass = sw * sh * stock_info["thickness_mm"] * 1e-9 * stock.density_kg_m3 * 1000
            plate_mass_g = sheet_mass / ppsheet
            stock_info.update({"sheet_mm": [sw, sh], "parts_per_sheet": ppsheet, "parts_per_sheet_capped": ppsheet >= 400,
                               "sheet_utilisation_pct": _r(100.0 * ppsheet * profile["area_mm2"] / (sw * sh), 2),
                               "material_per_part_g": _r(plate_mass_g, 3)})
        else:
            stock_info.update({"ok": False, "reason": f"the profile {profile['w_mm']:g} x {profile['h_mm']:g} mm does not fit a {sw:g} x {sh:g} mm sheet"})
    su = setups(A, holes, klass_est, rules, stock_info)
    # inside corners with the floors reachable from the chosen setups
    L = A["_local"]
    ops = {s["direction"] for s in su["setups"] if s["direction"] != "cross"}
    floor_ok = np.zeros(len(L.m.faces), bool)
    for dname, regs in A["_floors"].items():
        if dname in ops or dname in su["feature_directions"]:
            for r in regs:
                if r["visible"] or r["partly_visible"]:
                    floor_ok[r["_faces"]] = True
    if klass_est == "plate":
        axes = {AX.index(A["plate"]["axis"])}
    elif klass_est == "turned":
        axes = set()
    else:
        axes = {AX.index(d[1]) for d in ops}
    A["_corners"] = inside_corners(L, rules.classification, A["_hole_faces"], floor_ok, axes) if axes else []
    F = checks(A, holes, klass_est, rules, stock, stock_info, machine, su, part_no)
    fins = list(dict.fromkeys([rules.cost.default_finish, *(finishes or [])]))
    for fid in fins:
        f = rules.finish(fid)
        if f is None:
            raise CncError("UNKNOWN_FINISH", f"Finish '{fid}' is not defined in cnc.yaml.", f"Use one of: {', '.join(x.id for x in rules.finishes)}.")
        if stock.material_class not in f.material_classes:
            F.append(_f("cnc.finish", "WARN", f"Finish '{fid}' does not apply to {stock.material_class} ({stock.label}); it is costed but should be removed.",
                        f, part_no, f"Use one of: {', '.join(stock.finishes)}."))
    cyc = cycle(A, holes, klass_est, rules, stock, stock_info, machine, su, ppsheet) if stock_info.get("ok") else None
    area = A.get("area_mm2") or 0.0
    c = cost(rules, rs, stock, stock_info, machine, cyc, su["count"], qty, volume_per_month, fins, area, plate_mass_g) if cyc else None
    scen = []
    for v in scenarios or []:
        if cyc is None:
            break
        sc = cost(rules, rs, stock, stock_info, machine, cyc, su["count"], qty, float(v), fins, area, plate_mass_g)
        scen.append({"aircraft_per_month": v, "unit_eur": sc["unit_eur"], "machine_hours_per_month": sc["machine_hours_per_month"],
                     "machines_needed": sc["machines_needed"], "batch_size": sc["batch_size"]})
    build_up = max([rules.finish(f).build_up_mm for f in fins] or [0.0])
    corners = A["_corners"]
    crit = critical_features(A, holes, klass_est, rules, machine, su, build_up)
    rule_ids = sorted({x for x in [A["class_rule_id"], machine.rule_id, stock.rule_id, rules.allowances.rule_id, rules.setups.rule_id,
                                     rules.tooling.rule_id, rules.cost.rule_id, (cyc or {}).get("cutting_rule_id"),
                                     rules.plate_cutting.rule_id if klass_est == "plate" else None,
                                     *[h.get("thread_rule_id") for h in holes], *[f["rule_id"] for f in F],
                                     *[r["rule_id"] for r in (c or {}).get("finishes", [])], *[k["rule_id"] for k in crit]] if x})
    rep = {"part_no": part_no, "name": name, "qty": qty, "material_id": material_id, "tag": tag, "class": klass, "class_estimated_as": klass_est,
           "class_reason": A["class_reason"], "class_rule_id": A["class_rule_id"],
           "machine": {"id": machine.id, "kind": machine.kind, "label": machine.label, "rule_id": machine.rule_id, "chosen_by": msrc,
                       "dfm_process": machine.dfm_process, "achievable_tolerance_mm": machine.achievable_tolerance_mm,
                       "position_tolerance_mm": machine.position_tolerance_mm, "flatness_tolerance_mm": machine.flatness_tolerance_mm,
                       "bore_tolerance_mm": machine.bore_tolerance_mm},
           "stock": {**stock_info, "material_class": stock.material_class, "machinability_class": stock.machinability_class, "chosen_by": ssrc,
                     "price_eur_per_kg": stock.price_eur_per_kg, "density_kg_m3": stock.density_kg_m3},
           "geometry": {k: A[k] for k in ("extents_mm", "bbox_mm", "volume_mm3", "area_mm2", "watertight", "triangles", "free_form_area_pct", "frame",
                                          "thickness_axis")},
           "rotational": A["rotational"], "plate": A.get("plate"), "turned": A.get("turned"), "profile": profile, "holes": holes, "bosses": A["bosses"],
           "corners": {"count": len(corners), "min_radius_mm": _r(min([x["radius_mm"] for x in corners] or [None]) if corners else None, 3),
                       "below_tool_radius": sum(1 for x in F if x["check"] == "cnc.corner" and x["status"] == "FAIL"), "list": corners[:50]},
           "wall": {k: (A.get("wall") or {}).get(k) for k in ("min_mm", "p10_mm", "median_mm", "min_location_mm", "note")},
           "setups": su, "cycle": cyc, "cost": c, "scenarios": scen, "finishes": fins, "finish_build_up_mm": build_up,
           "critical_features": crit, "datums": datums(A, klass_est, su), "findings": F, "notes": notes,
           "counts": {s: sum(1 for f in F if f["status"] == s) for s in ("FAIL", "WARN", "INFO", "PASS")}, "rule_ids": rule_ids}
    return rep, {"analysis": A, "stock_rule": stock, "machine": machine}


def datums(A: dict, klass: str, su: dict) -> list[dict]:
    if klass == "turned":
        ax = A["turned"]["axis"]
        return [{"datum": "A", "feature": f"Turning axis {ax} (centre line of the main diameter)"},
                {"datum": "B", "feature": f"Shoulder / end face normal to {ax} at the chuck side"}]
    if klass == "plate":
        return [{"datum": "A", "feature": f"Plate face (normal {A['plate']['axis']}), bottom face on the vacuum bed"},
                {"datum": "B", "feature": "Largest drilled hole axis, else the longest straight profile edge"},
                {"datum": "C", "feature": "Second hole axis, else the profile edge at 90 deg to B"}]
    p = su["primary"]
    opp = ("-" if p[0] == "+" else "+") + p[1]
    others = [a for a in AX if a != p[1]]
    return [{"datum": "A", "feature": f"Face facing {opp} (seating face in OP10 after facing), normal {opp}"},
            {"datum": "B", "feature": f"Side face normal -{others[0]} (fixed vice jaw / fixture stop)"},
            {"datum": "C", "feature": f"End face normal -{others[1]} (fixture stop)"}]


def critical_features(A, holes, klass, rules, machine, su, build_up) -> list[dict]:
    """Inspection hooks: characteristics of the machined part with the machine-class tolerance and the gauge (CNC-QC-*)."""
    out = []

    def add(kind, name, nominal, tol, loc=None, extra=""):
        r = rules.inspection_rule(kind)
        if r is None:
            return
        out.append({"kind": kind, "name": name, "nominal_mm": _r(nominal, 4), "tolerance_mm": _r(tol, 4), "classification": r.classification,
                    "gauge": r.gauge, "rule_id": r.rule_id, "location_mm": loc, "note": extra})
    for h in holes:
        if h["kind"] == "enclosed":
            continue
        if h["operation"] == "tap":
            add("machined_thread", f"{h['id']} {h['thread']} thread", h["diameter_mm"], None, h["location_mm"], h.get("thread_gauge") or "")
        elif h["operation"] == "bore" or (h["kind"] == "blind" and h["diameter_mm"] >= 6):
            add("machined_bore_diameter", f"{h['id']} bore d {h['diameter_mm']:g}", h["diameter_mm"], machine.bore_tolerance_mm, h["location_mm"],
                "mask during anodising" if build_up else "")
        else:
            add("machined_hole_diameter", f"{h['id']} hole d {h['diameter_mm']:g}", h["diameter_mm"], machine.achievable_tolerance_mm, h["location_mm"])
        add("machined_hole_position", f"{h['id']} position", 0.0, machine.position_tolerance_mm, h["location_mm"], "to datums A|B|C")
    if klass in ("prismatic", "plate", "needs_5axis"):
        add("machined_flatness", "Datum face A flatness", 0.0, machine.flatness_tolerance_mm, None)
    if klass == "turned":
        add("turned_diameter", f"Main diameter d {A['turned']['max_diameter_mm']:g}", A["turned"]["max_diameter_mm"], machine.achievable_tolerance_mm)
    return out


# ------------------------------------------------------------------ assembly
def nesting_plan(rows: list[dict], rules, vpm: float, mirror_pairs: list, sheets_cap: int = 400) -> list[dict]:
    """One nest per (stock, thickness): the one-aircraft kit layout, kits per sheet and sheets per N aircraft."""
    pc = rules.plate_cutting
    groups: dict[tuple, list] = {}
    for r in rows:
        if r["class_estimated_as"] != "plate" or not r.get("profile") or not (r["stock"] or {}).get("ok"):
            continue
        groups.setdefault((r["stock"]["stock_id"], r["stock"]["thickness_mm"]), []).append(r)
    out = []
    for gi, ((sid, t), rs_) in enumerate(sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1])), 1):
        stock = rules.stock(sid)
        sw, sh = sorted(stock.sheet_size_mm, reverse=True)
        kit, profiles = [], {}
        for r in sorted(rs_, key=lambda r: r["part_no"]):
            profiles[r["part_no"]] = r["profile"]["profile"]
            for i in range(int(r["qty"])):
                kit.append({"key": f"{r['part_no']}~{i + 1}", "part_no": r["part_no"], "poly": polygon_of(r["profile"]["profile"]), "area_mm2": r["profile"]["area_mm2"]})
        names = {r["part_no"] for r in rs_}
        prs = []
        if pc.mirror_pairs_together:
            for a, b in mirror_pairs or []:
                if a in names and b in names:
                    qa = next(int(r["qty"]) for r in rs_ if r["part_no"] == a)
                    qb = next(int(r["qty"]) for r in rs_ if r["part_no"] == b)
                    prs += [(f"{a}~{i + 1}", f"{b}~{i + 1}") for i in range(min(qa, qb))]
        kit_area = sum(it["area_mm2"] for it in kit)
        one = nest(kit, sw, sh, pc.sheet_margin_mm, pc.part_spacing_mm, prs)
        K, rep = kits_per_sheet(kit, sw, sh, pc.sheet_margin_mm, pc.part_spacing_mm, prs, cap_parts=sheets_cap)
        if K >= 1:
            prod = rep
            per_n = lambda n, K=K: math.ceil(n / K - 1e-9)
            basis = f"{K} complete aircraft kit(s) per sheet, repeated; sheets for N aircraft = ceil(N / {K})"
        else:
            prod = one
            S = len(one["sheets"])
            per_n = lambda n, S=S: n * S
            basis = f"one aircraft kit needs {S} sheets (partial sheets are not shared between kits - an upper bound)"
        strip = lambda n: [{"index": s["index"], "parts": s["parts"], "utilisation_pct": s["utilisation_pct"], "used_area_mm2": s["used_area_mm2"],
                            "placements": [{k: v for k, v in p.items() if not k.startswith("_")} for p in s["placements"]]} for s in n["sheets"]]
        sheets_month = per_n(vpm)
        gid = f"G{gi}-{sid}-{t:g}mm".replace(".", "p")
        out.append({"group": gid, "stock_id": sid, "stock_rule_id": stock.rule_id, "label": stock.label, "thickness_mm": t, "sheet_mm": [sw, sh],
                    "rule_id": pc.rule_id, "spacing_mm": pc.part_spacing_mm, "margin_mm": pc.sheet_margin_mm, "router_tool_diameter_mm": pc.router_tool_diameter_mm,
                    "kerf_note": "CUT / HOLES layers carry the nominal profile; the CAM system applies the tool-radius (router) or kerf (laser) compensation; "
                                 f"parts are {pc.part_spacing_mm:g} mm apart (>= the {pc.router_tool_diameter_mm:g} mm cutter).",
                    "parts": sorted(names), "parts_per_aircraft": len(kit), "kit_area_mm2": _r(kit_area, 1),
                    "kit_layout": {"sheets": strip(one), "unplaced": one["unplaced"]}, "kits_per_sheet": K,
                    "production_layout": {"sheets": strip(prod), "unplaced": prod["unplaced"]},
                    "utilisation_pct": _r(100.0 * (K * kit_area if K else kit_area) / (sw * sh * (1 if K else len(one["sheets"]))), 2) if (K or one["sheets"]) else None,
                    "sheets_per_aircraft": _r(1.0 / K if K else len(one["sheets"]), 4), "basis": basis,
                    "sheets_for": [{"aircraft": n, "sheets": per_n(n)} for n in (1, 10, 100, 1000)] + [{"aircraft": vpm, "sheets": sheets_month, "per_month": True}],
                    "sheets_per_month": sheets_month, "profiles": profiles, "mirror_pairs": [list(p) for p in mirror_pairs or [] if p[0] in names and p[1] in names],
                    "tabs": {"enabled": pc.tabs, "width_mm": pc.tab_width_mm, "thickness_mm": pc.tab_thickness_mm, "spacing_mm": pc.tab_spacing_mm,
                             "min_count": pc.min_tabs_count}})
    return out


def cnc_report(rows: list[dict], rs, *, volume_per_month: float, not_machined: list, mirror_pairs: list, scenarios: Optional[list] = None) -> dict:
    rules = rules_or_error(rs)
    scen_v = list(scenarios if scenarios is not None else (rs.dfm.plant.default_volumes_per_month_count if rs.dfm else [1000, 3000, 5000]))
    nests = nesting_plan(rows, rules, volume_per_month, mirror_pairs)
    cap = plant_capacity(rules, rs)
    # machine hours by machine and scenario
    table = []
    for m in rules.machines:
        mine = [r for r in rows if r["machine"]["id"] == m.id and r["cost"]]
        if not mine:
            continue
        line = {"machine": m.id, "label": m.label, "kind": m.kind, "rule_id": m.rule_id, "parts": [r["part_no"] for r in mine], "scenarios": []}
        for v in scen_v:
            hrs = sum(next((s["machine_hours_per_month"] for s in r["scenarios"] if float(s["aircraft_per_month"]) == float(v)), 0.0) for r in mine)
            avail = cap["hours_per_month"] * cap["max_loading_pct"] / 100.0
            line["scenarios"].append({"aircraft_per_month": v, "machine_hours_per_month": _r(hrs, 1),
                                      "machines_needed": max(1, math.ceil(hrs / avail - 1e-9)) if hrs > 0 else 0})
        table.append(line)
    totals = []
    for v in scen_v:
        lo = hi = 0.0
        for r in rows:
            s = next((s for s in r["scenarios"] if float(s["aircraft_per_month"]) == float(v)), None)
            if s:
                lo += s["unit_eur"][0] * r["qty"]
                hi += s["unit_eur"][1] * r["qty"]
        totals.append({"aircraft_per_month": v, "machined_parts_eur_per_aircraft": [_r(lo, 2), _r(hi, 2)],
                       "machines": {t["machine"]: next(s["machines_needed"] for s in t["scenarios"] if float(s["aircraft_per_month"]) == float(v)) for t in table},
                       "sheets_per_month": {n["group"]: (math.ceil(v / n["kits_per_sheet"] - 1e-9) if n["kits_per_sheet"] else v * len(n["kit_layout"]["sheets"])) for n in nests}})
    counts = {s: sum(r["counts"][s] for r in rows) for s in ("FAIL", "WARN", "INFO", "PASS")}
    used = sorted({x for r in rows for x in r["rule_ids"]} | {n["rule_id"] for n in nests} | {n["stock_rule_id"] for n in nests} | {cap["rule_id"]})
    return {"disclaimer": DISCLAIMER, "ruleset_id": rs.ruleset_id, "placeholder_rules": "cnc.yaml" in rs.placeholder_files,
            "volume": {"aircraft_per_month": volume_per_month}, "parts": rows, "not_machined": not_machined, "nesting": nests,
            "machine_hours": table, "scenarios": totals, "capacity": cap, "counts": counts,
            "summary": {"machined_parts": len(rows), "by_class": {k: sum(1 for r in rows if r["class"] == k) for k in ("plate", "prismatic", "turned", "needs_5axis")},
                        "unit_eur_per_aircraft": next((t["machined_parts_eur_per_aircraft"] for t in totals if float(t["aircraft_per_month"]) == float(volume_per_month)), None)},
            "dxf_params": {"plate": {k: getattr(rules.plate_cutting, k) for k in ("tabs", "tab_width_mm", "tab_spacing_mm", "min_tabs_count",
                                                                                    "engrave_text_height_mm")},
                           "drills_mm": list(rules.tooling.drill_diameters_mm), "drill_tol_mm": rules.tooling.drill_match_tolerance_mm,
                           "max_drilled_mm": rules.tooling.max_drilled_hole_diameter_mm},
            "options": {"machines": [{"id": m.id, "label": m.label, "kind": m.kind} for m in rules.machines],
                        "stocks": [{"id": s.id, "label": s.label, "material_class": s.material_class} for s in rules.stock_materials],
                        "finishes": [{"id": f.id, "label": f.label, "material_classes": list(f.material_classes)} for f in rules.finishes]},
            "gcode": "not generated: toolpaths are programmed in the customer's CAM system from the source model (no G-code is claimed machine-ready)",
            "rule_ids_used": used}


# ------------------------------------------------------------------ text outputs
def _fmt(v, unit="") -> str:
    if v is None:
        return "-"
    if isinstance(v, (list, tuple)):
        return " x ".join(f"{x:g}" for x in v) + unit
    return f"{v:g}{unit}"


def machining_brief(r: dict, title: str = "", choice: Optional[dict] = None) -> str:
    s, m, c, cy = r["stock"], r["machine"], r["cost"] or {}, r["cycle"] or {}
    L = [f"# Machining brief - {r['part_no']} {r['name']}", "", f"{title}".strip(), "",
         f"> {DISCLAIMER}", "",
         "## Part", "",
         f"* Class: **{r['class']}**" + (f" (estimated as {r['class_estimated_as']})" if r['class_estimated_as'] != r['class'] else "") + f" - {r['class_reason']}",
         f"* Quantity per aircraft: {r['qty']}; material on the part: {r['material_id'] or '-'}",
         f"* Envelope (part frame): {_fmt(r['geometry']['extents_mm'], ' mm')}; volume {_fmt(_r((r['geometry']['volume_mm3'] or 0) / 1000, 3), ' cm3')}",
         "", "## Machine and stock", "",
         f"* Machine: {m['label']} ({m['id']}, {m['rule_id']}, chosen by {m['chosen_by']})",
         f"* Stock: {s.get('label')} ({s.get('stock_id')}, {s.get('stock_rule_id')}, chosen by {s.get('chosen_by')}), {s.get('form', '-')} "
         + (f"d {s['diameter_mm']:g} x {s['length_mm']:g} mm" if s.get("form") == "bar" else f"{_fmt(s.get('blank_mm'), ' mm')}") + (f", sheet {_fmt(s.get('sheet_mm'), ' mm')}, {s.get('parts_per_sheet')} per sheet" if s.get("sheet_mm") else ""),
         f"* Stock mass {_fmt(s.get('stock_mass_g'), ' g')}, part mass {_fmt(s.get('part_mass_g'), ' g')}, removal {_fmt(s.get('removal_mm3'), ' mm3')}, "
         f"buy-to-fly {_fmt(s.get('buy_to_fly'))}" + ("" if s.get("ok") else f" - **NO STOCK: {s.get('reason')}**"),
         "", "## Setups (flip-over strategy)", "", "| Op | Access | Features | Strategy |", "|---|---|---|---|"]
    for op in r["setups"]["setups"]:
        L.append(f"| {op['op']} | {op['direction']} | {'; '.join(op['reasons'])} | {op['strategy']} |")
    L += ["", "## Datums", ""] + [f"* {d['datum']}: {d['feature']}" for d in r["datums"]]
    L += ["", "## Holes, threads and bores", "", "| Id | Axis | d mm | depth mm | Type | Operation | Thread / drill | Location mm |", "|---|---|---|---|---|---|---|---|"]
    for h in r["holes"]:
        L.append(f"| {h['id']} | {h['axis']} | {h['diameter_mm']:g} | {h['depth_mm']:g} | {h['kind']} | {h['operation']} | "
                 f"{h['thread'] or (('drill ' + str(h['drill_mm'])) if h['drill_mm'] else '-')}{(' (clearance ' + h['clearance_for'] + ')') if h['clearance_for'] else ''} | {_fmt(h['location_mm'])} |")
    if not r["holes"]:
        L.append("| - | | | | | | | |")
    L += ["", "## Critical features and inspection hooks", "", "| Characteristic | Nominal mm | Tolerance +/- mm | Class | Gauge | Rule |", "|---|---|---|---|---|---|"]
    for k in r["critical_features"]:
        L.append(f"| {k['name']} | {_fmt(k['nominal_mm'])} | {_fmt(k['tolerance_mm'])} | {k['classification']} | {k['gauge']}{(' - ' + k['note']) if k['note'] else ''} | {k['rule_id']} |")
    L += ["", "## Finishing", ""] + [f"* {f['label']} ({f['rule_id']}): {f['eur']:g} EUR/part, build-up {f['build_up_mm']:g} mm per surface, lead time {f['lead_time_h']:g} h"
                                    for f in c.get("finishes", [])]
    if r["finish_build_up_mm"]:
        L.append(f"* Mask bores and threads that must stay to size (build-up {r['finish_build_up_mm']:g} mm per surface).")
    L += ["", "## Cycle time and cost (ESTIMATE)", "",
          f"* Cycle {_fmt(cy.get('cycle_s'), ' s')} per part ({cy.get('formula', '-')})",
          f"* Terms: " + ", ".join(f"{k} {v}" for k, v in cy.items() if k.endswith("_s") and not k.endswith("_per_s") and k != "cycle_s"),
          f"* At {c.get('volume_per_month', '-')} aircraft/month: {c.get('parts_per_month')} parts, batch {c.get('batch_size')}, unit {'-'.join(f'{x:g}' for x in c['unit_eur']) if c.get('unit_eur') else '-'} EUR, "
          f"{c.get('machine_hours_per_month')} machine h/month, {c.get('machines_needed')} machine(s)"]
    L += ["", "## Findings", ""] + [f"* **{f['status']}** {f['check']} ({f['rule_id']}): {f['message']}" + (f" Fix: {f['suggested_fix']}" if f["suggested_fix"] else "")
                                    for f in r["findings"]]
    if r["notes"]:
        L += ["", "## Notes", ""] + [f"* {n}" for n in r["notes"]]
    if choice:
        L += ["", f"Stored choices: {json.dumps({k: v for k, v in choice.items() if k not in ('by', 'at')}, sort_keys=True)} by {choice.get('by')} at {choice.get('at')}."]
    L += ["", "No G-code: program the part in your CAM system from the source model; the machinist / CAM programmer remains responsible for "
              "toolpaths, feeds and speeds, fixturing and the first-off inspection.", ""]
    return "\n".join(L)


def plan_csv(rep: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_HEADER)
    for r in rep["parts"]:
        c = r["cost"] or {}
        w.writerow([r["part_no"], r["name"], r["qty"], r["class"], r["machine"]["id"], r["stock"].get("stock_id"), r["stock"].get("form", ""),
                    "x".join(f"{v:g}" for v in r["stock"].get("blank_mm") or []), r["stock"].get("buy_to_fly", ""), r["setups"]["count"],
                    (r["cycle"] or {}).get("cycle_s", ""), (c.get("unit_eur") or ["", ""])[0], (c.get("unit_eur") or ["", ""])[1],
                    c.get("machine_hours_per_month", ""), c.get("machines_needed", ""), r["counts"]["FAIL"], r["counts"]["WARN"], ";".join(r["rule_ids"])])
    return buf.getvalue()


def report_markdown(rep: dict, title: str, choices: Optional[dict] = None) -> str:
    L = [f"# CNC machining plan - {title}", "", f"> {rep['disclaimer']}", "",
         f"Rule set {rep['ruleset_id']}{' (cnc.yaml PLACEHOLDER values)' if rep['placeholder_rules'] else ''}; volume {rep['volume']['aircraft_per_month']:g} aircraft/month; "
         f"capacity basis: {rep['capacity']['source']}.", "",
         "## Machined parts", "", "| Part | Class | Machine | Stock | Setups | Cycle s | Unit EUR | h/month | FAIL/WARN |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rep["parts"]:
        c = r["cost"] or {}
        L.append(f"| {r['part_no']} | {r['class']} | {r['machine']['id']} | {r['stock'].get('stock_id')} {_fmt(r['stock'].get('blank_mm'))} | {r['setups']['count']} | "
                 f"{_fmt((r['cycle'] or {}).get('cycle_s'))} | {_fmt(c.get('unit_eur'))} | {_fmt(c.get('machine_hours_per_month'))} | {r['counts']['FAIL']}/{r['counts']['WARN']} |")
    if rep["not_machined"]:
        L += ["", "## Not machined", ""] + [f"* {n['part_no']} {n.get('name', '')}: {n['reason']}" for n in rep["not_machined"]]
    L += ["", "## Machine hours by scenario", "", "| Machine | " + " | ".join(f"{s['aircraft_per_month']:g}/month" for s in rep["scenarios"]) + " |",
          "|---|" + "---|" * len(rep["scenarios"])]
    for t in rep["machine_hours"]:
        L.append(f"| {t['label']} | " + " | ".join(f"{s['machine_hours_per_month']:g} h, {s['machines_needed']} machine(s)" for s in t["scenarios"]) + " |")
    L += ["", "## Nesting", ""]
    for n in rep["nesting"]:
        L.append(f"* {n['group']} ({n['label']} {n['thickness_mm']:g} mm, sheet {_fmt(n['sheet_mm'], ' mm')}): {n['parts_per_aircraft']} parts per aircraft, "
                 f"{n['basis']}, utilisation {n['utilisation_pct']}%, {n['sheets_per_month']} sheets/month.")
    L += ["", f"G-code: {rep['gcode']}.", ""]
    return "\n".join(L)


# ------------------------------------------------------------------ export
def _norm_step(path: Path) -> None:
    from dronecad.workinst.fixtures import _norm_step as ns
    ns(path)


def blank_step(path: Path, r: dict) -> bool:
    """STEP of the stock blank (derived artefact) placed around the part in the part's box frame axes; source untouched."""
    import cadquery as cq
    s = r["stock"]
    if not s.get("ok") or r["class_estimated_as"] == "plate":
        return False
    fr = r["geometry"]["frame"]
    ext = r["geometry"]["extents_mm"]
    if s["form"] == "bar":
        ax = "XYZ".index(r["turned"]["axis"])
        D, Lb = s["diameter_mm"], s["length_mm"]
        solid = cq.Workplane("XY").circle(D / 2).extrude(Lb).translate((0, 0, -Lb / 2)).val()
        rot = {0: ((0, 1, 0), 90), 1: ((1, 0, 0), -90), 2: None}[ax]
        if rot:
            solid = solid.rotate((0, 0, 0), rot[0], rot[1])
    else:
        b = s["blank_mm"]
        solid = cq.Workplane("XY").box(b[0], b[1], b[2]).val()
    # the blank is centred on the part's box centre in the part frame; world = axes^T . local + centre
    Ax = np.asarray(fr["axes"], float)
    c = np.asarray(fr["centre_mm"], float)
    if fr.get("box_centre_local_mm"):
        solid = solid.translate(tuple(float(v) for v in fr["box_centre_local_mm"]))
    U, _, Vt = np.linalg.svd(Ax.T)                     # re-orthonormalise the (rounded) frame axes
    R = U @ Vt
    if np.linalg.det(R) < 0:
        R[:, 2] *= -1
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    tr = gp_Trsf()
    tr.SetValues(*[float(v) for i in range(3) for v in (R[i, 0], R[i, 1], R[i, 2], c[i])])
    solid = cq.Shape.cast(BRepBuilderAPI_Transform(solid.wrapped, tr, True).Shape())
    cq.exporters.export(cq.Workplane().add(solid), str(path), exportType="STEP")
    _norm_step(path)
    return True


def write_files(out: Path, rep: dict, title: str, choices: Optional[dict] = None) -> dict:
    """cnc/ folder: per part machining_brief.md, cnc_part.json, stock_blank.step (turned / prismatic); per nest group the sheet DXFs and
    SVGs; cnc_plan.csv, cnc_plan.md, cnc_plan.json and cnc_manifest.json (sha256 of every file). Returns {relative path: sha256}."""
    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}

    def put(rel: str, data: bytes | str):
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data.encode() if isinstance(data, str) else data)
        files[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    for r in rep["parts"]:
        d = r["part_no"]
        put(f"{d}/machining_brief.md", machining_brief(r, title, (choices or {}).get(d)))
        put(f"{d}/cnc_part.json", json.dumps(r, indent=1, sort_keys=True, default=str))
        try:
            p = out / d / "stock_blank.step"
            if blank_step(p, r):
                files[f"{d}/stock_blank.step"] = hashlib.sha256(p.read_bytes()).hexdigest()
        except Exception as e:  # noqa: BLE001 - written into the folder, never hidden
            put(f"{d}/stock_blank_NOT_WRITTEN.txt", f"STOCK_BLANK_FAILED: {type(e).__name__}: {e}\n")
    for n in rep["nesting"]:
        for which in ("production_layout", "kit_layout"):
            for sh in n[which]["sheets"]:
                stem = f"nesting/{n['group']}/{'sheet' if which == 'production_layout' else 'kit_sheet'}_{sh['index']:02d}"
                p = out / f"{stem}.dxf"
                p.parent.mkdir(parents=True, exist_ok=True)
                sheet_dxf(p, n, sh, rep)
                files[f"{stem}.dxf"] = hashlib.sha256(p.read_bytes()).hexdigest()
                put(f"{stem}.svg", sheet_svg_of(n, sh))
    put("cnc_plan.csv", plan_csv(rep))
    put("cnc_plan.md", report_markdown(rep, title, choices))
    put("cnc_plan.json", json.dumps(rep, indent=1, sort_keys=True, default=str))
    man = {"title": title, "ruleset_id": rep["ruleset_id"], "disclaimer": rep["disclaimer"], "derived_artefacts":
           "stock_blank.step and the nested sheets are DERIVED artefacts; the source geometry is unchanged", "files": dict(sorted(files.items()))}
    (out / "cnc_manifest.json").write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")
    files["cnc_manifest.json"] = hashlib.sha256((out / "cnc_manifest.json").read_bytes()).hexdigest()
    return files


def placed(n: dict, pl: dict) -> Polygon:
    poly = polygon_of(n["profiles"][pl["part_no"]])
    if pl["rotated_90"]:
        poly = affinity.rotate(poly, 90, origin=(0, 0))
        b = poly.bounds
        poly = affinity.translate(poly, -b[0], -b[1])
    return affinity.translate(poly, pl["x_mm"], pl["y_mm"])


def _with_polys(n: dict, sh: dict) -> dict:
    return {**sh, "placements": [{**p, "_poly": placed(n, p)} for p in sh["placements"]]}


def sheet_dxf(path: Path, n: dict, sh: dict, rep: dict) -> None:
    from types import SimpleNamespace
    dp = rep["dxf_params"]
    rule = SimpleNamespace(**dp["plate"])
    write_sheet_dxf(path, _with_polys(n, sh), n["sheet_mm"], rule,
                    lambda d: d <= dp["max_drilled_mm"] + 1e-9 and any(abs(d - x) <= dp["drill_tol_mm"] + 1e-9 for x in dp["drills_mm"]))


def sheet_svg_of(n: dict, sh: dict) -> str:
    return sheet_svg(_with_polys(n, sh), n["sheet_mm"], f"{n['group']} sheet {sh['index']}")



# ------------------------------------------------------------------ volume-dependent cost on a cached geometry row
def recost(row: dict, rs, vpm: float, scenarios: list) -> dict:
    """The row's cost at `vpm` and its scenario costs, from its stored cycle, stock and setups (no geometry work)."""
    rules = rules_or_error(rs)
    if not row.get("cycle") or not (row.get("stock") or {}).get("ok"):
        return {**row, "cost": None, "scenarios": []}
    stock = rules.stock(row["stock"]["stock_id"])
    machine = rules.machine(row["machine"]["id"])
    if stock is None or machine is None:
        raise CncError("CNC_RULES_CHANGED", f"Stock '{row['stock']['stock_id']}' or machine '{row['machine']['id']}' is no longer in cnc.yaml.",
                       "Re-run the CNC analysis.")
    pm = row["stock"].get("material_per_part_g")
    area = row["geometry"].get("area_mm2") or 0.0
    c = cost(rules, rs, stock, row["stock"], machine, row["cycle"], row["setups"]["count"], row["qty"], vpm, row["finishes"], area, pm)
    scen = []
    for v in scenarios:
        sc = cost(rules, rs, stock, row["stock"], machine, row["cycle"], row["setups"]["count"], row["qty"], float(v), row["finishes"], area, pm)
        scen.append({"aircraft_per_month": v, "unit_eur": sc["unit_eur"], "machine_hours_per_month": sc["machine_hours_per_month"],
                     "machines_needed": sc["machines_needed"], "batch_size": sc["batch_size"]})
    return {**row, "cost": c, "scenarios": scen}


def dfm_estimate(row: dict, rs, vpm: float) -> Optional[dict]:
    """The CNC estimate in the form the production plan's cost model takes (dronecad.dfm.plan.PartIn.cnc[process])."""
    r = recost(row, rs, vpm, [])
    c = r["cost"]
    if not c:
        return None
    return {"material_eur": c["material_eur"], "cycle_s": r["cycle"]["cycle_s"], "machine_eur": c["machine_eur"],
            "labour_s": rs.cnc.cost.labour_per_part_s, "finish_eur": c["finish_eur"], "setup_eur": c["setup_eur"],
            "rule_ids": sorted({row["machine"]["rule_id"], row["stock"]["stock_rule_id"], c["cost_rule_id"], r["cycle"]["cutting_rule_id"]})}
