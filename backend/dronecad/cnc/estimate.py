"""Stock, DFM checks, setups, cycle time and cost per part (cnc.yaml). Pure functions of the geometry analysis and the rules.

Stock (CNC-ALW-001 + the stock material's standard sizes):
  plate      smallest standard plate thickness >= part thickness + plate allowance (equal within 0.02 mm = no facing); blank = the
             profile's bounding rectangle in its nesting orientation x that thickness
  prismatic  block: the thinnest box side + 2 x allowance rounded UP to a standard plate thickness, the other two sides + 2 x allowance
  turned     smallest standard bar diameter >= max diameter + diameter allowance; length = part length + length allowance
  removal volume = stock volume - part volume (exact for a closed mesh); buy-to-fly = stock / part volume (= mass ratio).
Cycle time (cutting data of the stock's material class, CNC-CUT-*):
  mill / lathe  cutting = (removal - drilled hole volume) / roughing (or turning) rate + finished area / finishing area rate
                          + sum(drilled depth / drill feed) + sum(2 x tapped depth / drill feed)
                cycle   = cutting x (1 + rapid overhead) + tool changes x tool-change time + setups x load / unload
                tool changes = distinct tools + 2 x (setups - 1)  (roughing and finishing mill again in every extra setup)
  plate         cutting = contour length x passes / contour feed + drilled depth / drill feed + pockets and facing / roughing rate
                          + pierces x pierce time; per part + (sheet load + load / unload + tool changes) / parts per sheet
Per part: setup = setups x machine setup / batch size; cost = (material + machine (cycle + setup share) + labour + finish) x
(1 + scrap) x [low, high factor]. Machine hours / month = (cycle x parts + setups x setup time x batches) / 3600; machines =
ceil(hours / (available hours x max loading)).
"""
from __future__ import annotations

import math
from typing import Optional

from . import CncError


def _r(v, n=3):
    return None if v is None else round(float(v), n)


def _f(check, status, message, rule, part_no, fix="", loc=None) -> dict:
    return {"check": check, "status": status, "rule_id": getattr(rule, "rule_id", None), "rule_version": getattr(rule, "version", None),
            "part_no": part_no, "location_mm": loc, "message": message, "suggested_fix": fix}


MACHINE_FOR = {"plate": "router_2_5d", "prismatic": "mill_3axis", "turned": "lathe", "needs_5axis": "mill_3axis"}
DEFAULT_CLASS = {"plate": "wood", "prismatic": "aluminium", "turned": "aluminium", "needs_5axis": "aluminium"}


# ------------------------------------------------------------------ choices
def pick_machine(rules, klass: str, choice: Optional[str]):
    if choice:
        m = rules.machine(choice)
        if m is None:
            raise CncError("UNKNOWN_MACHINE", f"Machine '{choice}' is not defined in cnc.yaml.", f"Use one of: {', '.join(x.id for x in rules.machines)}.")
        return m, "choice"
    return rules.machine_of_kind(MACHINE_FOR[klass]), "class"


def pick_stock(rules, klass: str, material_id: Optional[str], choice: Optional[str]):
    if choice:
        s = rules.stock(choice)
        if s is None:
            raise CncError("UNKNOWN_STOCK", f"Stock material '{choice}' is not defined in cnc.yaml.",
                           f"Use one of: {', '.join(x.id for x in rules.stock_materials)}.")
        return s, "choice"
    s = rules.stock_for_material(material_id)
    if s is not None:
        return s, f"part material {material_id}"
    want = DEFAULT_CLASS[klass]
    need_bar = klass == "turned"
    s = next((x for x in rules.stock_materials if x.material_class == want and (x.bar_diameters_mm if need_bar else x.plate_thicknesses_mm)), None)
    return s, (f"default {want} stock (part material {material_id} has no CNC stock)" if material_id else f"default {want} stock (no material on the part)")


# ------------------------------------------------------------------ stock
def choose_stock(A: dict, klass: str, stock, rules, plate_blank_mm: Optional[tuple] = None) -> dict:
    """Standard stock that contains the part with the machining allowance. Returns dims, volume, removal, buy-to-fly, or ok False."""
    al = rules.allowances
    vol = A.get("volume_mm3")
    ext = A["extents_mm"]
    out = {"ok": False, "stock_id": stock.id, "stock_rule_id": stock.rule_id, "label": stock.label, "allowance_rule_id": al.rule_id}
    if klass == "plate":
        t = A["plate"]["thickness_mm"]
        need = t + al.plate_thickness_allowance_mm
        std = next((x for x in stock.plate_thicknesses_mm if x >= need - 0.02), None)
        if std is None:
            out["reason"] = f"no standard plate of {stock.label} is {need:g} mm or thicker (largest {max(stock.plate_thicknesses_mm or [0]):g} mm)"
            return out
        w, h = plate_blank_mm if plate_blank_mm else tuple(A["plate"]["profile_mm"])
        sv = w * h * std
        out.update({"ok": True, "form": "sheet", "thickness_mm": std, "facing_mm": _r(max(0.0, std - t), 3), "facing": std - t > 0.02,
                    "blank_mm": [_r(w, 2), _r(h, 2), std], "volume_mm3": _r(sv, 2)})
    elif klass == "turned":
        tu = A["turned"]
        dmax, length = tu["max_diameter_mm"], tu["length_mm"]
        need = dmax + al.bar_diameter_allowance_mm
        D = next((x for x in stock.bar_diameters_mm if x >= need - 1e-9), None)
        if D is None:
            out["reason"] = (f"no standard bar of {stock.label} is {need:g} mm or larger" + (f" (largest {max(stock.bar_diameters_mm):g} mm)"
                                                                                               if stock.bar_diameters_mm else " (no bar stock listed)"))
            return out
        Lb = length + al.bar_length_allowance_mm
        sv = math.pi * D * D / 4 * Lb
        out.update({"ok": True, "form": "bar", "diameter_mm": D, "length_mm": _r(Lb, 3), "blank_mm": [_r(Lb, 3), D, D], "volume_mm3": _r(sv, 3)})
    else:
        a = al.block_allowance_mm
        order = sorted(range(3), key=lambda i: (ext[i], i))
        kt = order[0]
        need = ext[kt] + 2 * a
        T = next((x for x in stock.plate_thicknesses_mm if x >= need - 1e-9), None)
        if T is None:
            out["reason"] = f"no standard plate of {stock.label} is {need:g} mm or thicker for a block (largest {max(stock.plate_thicknesses_mm or [0]):g} mm)"
            return out
        dims = [ext[i] + 2 * a for i in range(3)]
        dims[kt] = T
        sv = dims[0] * dims[1] * dims[2]
        out.update({"ok": True, "form": "block", "thickness_axis": "XYZ"[kt], "thickness_mm": T, "blank_mm": [_r(d, 3) for d in dims], "volume_mm3": _r(sv, 3)})
    if vol:
        out["part_volume_mm3"] = _r(vol, 3)
        out["removal_mm3"] = _r(out["volume_mm3"] - vol, 3)
        out["buy_to_fly"] = _r(out["volume_mm3"] / vol, 3)
        out["part_mass_g"] = _r(vol * 1e-9 * stock.density_kg_m3 * 1000, 3)
    out["stock_mass_g"] = _r(out["volume_mm3"] * 1e-9 * stock.density_kg_m3 * 1000, 3)
    return out


# ------------------------------------------------------------------ holes vs drills / taps
def classify_holes(A: dict, rules, klass: str) -> list[dict]:
    tl = rules.tooling
    out = []
    for h in A["holes"]:
        d = h["diameter_mm"]
        drill = min(tl.drill_diameters_mm, key=lambda x: (abs(x - d), x))
        drill = drill if abs(drill - d) <= tl.drill_match_tolerance_mm + 1e-9 else None
        thr = rules.thread_for_tap_drill(d, tl.drill_match_tolerance_mm)
        clr = next((t for t in rules.threads if abs(t.clearance_hole_mm - d) <= tl.drill_match_tolerance_mm + 1e-9), None)
        if thr is not None:
            op = "tap"
        elif d > tl.max_drilled_hole_diameter_mm:
            op = "bore"
        elif drill is not None:
            op = "drill"
        else:
            op = "nonstandard"
        out.append({**h, "operation": op, "drill_mm": drill, "thread": thr.thread if thr else None, "thread_rule_id": thr.rule_id if thr else None,
                    "thread_gauge": thr.gauge if thr else None, "clearance_for": clr.thread if clr else None,
                    "clearance_rule_id": clr.rule_id if clr else None, "depth_to_diameter": _r(h["depth_mm"] / d if d else None, 2)})
    return out


# ------------------------------------------------------------------ setups
def setups(A: dict, holes: list[dict], klass: str, rules, stock_info: dict) -> dict:
    """Access directions and the setup list (OP10, OP20 ...) with a flip-over strategy.

    Every recessed face region (and every hole) lists the directions it can be machined from: its own direction when it is visible
    along it (a floor), and the perpendicular directions whose rays from just off the face run free (a wall cut by the side of the
    tool). Regions with one option fix that direction; the rest are covered greedily by the direction that covers the most open
    elements (then the larger area, then the order +Z -Z +X -X +Y -Y). A region with no option is an undercut."""
    su = rules.setups
    if klass == "plate":
        allowed = {f"+{A['plate']['axis']}", f"-{A['plate']['axis']}"}
    elif klass == "turned":
        allowed = {f"+{A['turned']['axis']}", f"-{A['turned']['axis']}"}
    else:
        allowed = set(DIR_ORDER)
    elems, undercuts, cross = [], [], []
    if klass != "turned":                         # the lathe reaches every surface of revolution radially; only holes matter
        for name, regs in A["_floors"].items():
            for r in regs:
                if not r["recessed"]:
                    continue
                opts = ([name] if r["visible"] and name in allowed else []) + [d for d in r["side_access"] if d in allowed]
                if not opts and r["partly_visible"] and name in allowed:
                    opts = [name]
                if not opts or not r["visible"] and not r["side_access"]:
                    undercuts.append({"direction": name, "area_mm2": r["area_mm2"], "location_mm": r["location_mm"], "partly_visible": r["partly_visible"]})
                if opts:
                    elems.append({"kind": "floor" if name in opts else "wall", "face_direction": name, "opts": opts, "w": r["area_mm2"], "region": r,
                                  "label": (f"floor {r['area_mm2']:g} mm2 at depth {r['depth_mm']:.2f} mm (faces {name})" if name in opts
                                            else f"wall {r['area_mm2']:g} mm2 facing {name} (side of the tool)")})
    for h in holes:
        opts = [o for o in h["open_directions"] if o in allowed]
        if not h["open_directions"]:
            continue
        if not opts:
            cross.append(h)
            continue
        elems.append({"kind": "hole", "face_direction": None, "opts": opts, "w": math.pi * (h["diameter_mm"] / 2) ** 2, "hole": h["id"],
                      "label": f"{h['id']} {h['kind']} hole d {h['diameter_mm']:g}"})
    chosen: list[str] = []
    for e in elems:
        if len(e["opts"]) == 1 and e["opts"][0] not in chosen:
            chosen.append(e["opts"][0])
    left = [e for e in elems if not set(e["opts"]) & set(chosen)]
    while left:
        def score(d):
            cov = [e for e in left if d in e["opts"]]
            return (-len(cov), -round(sum(e["w"] for e in cov), 3), DIR_ORDER.index(d))
        best = min({d for e in left for d in e["opts"]}, key=score)
        chosen.append(best)
        left = [e for e in left if best not in e["opts"]]
    weight = {d: 0.0 for d in chosen}
    why: dict[str, list] = {d: [] for d in chosen}
    for e in elems:
        d = max([o for o in e["opts"] if o in chosen], key=lambda o: (weight[o], -DIR_ORDER.index(o)))
        e["direction"] = d
        weight[d] += e["w"]
        why[d].append(e["label"])
    feature_dirs = sorted(chosen, key=lambda d: (-round(weight[d], 3), DIR_ORDER.index(d)))
    if klass == "plate":
        primary = f"+{A['plate']['axis']}"
    elif klass == "turned":
        primary = f"+{A['turned']['axis']}"
    else:
        primary = feature_dirs[0] if feature_dirs else "+" + "XYZ"[min(range(3), key=lambda i: (A["extents_mm"][i], i))]
    ops = [primary]
    opp = ("-" if primary[0] == "+" else "+") + primary[1]
    facing = bool(su.facing_flip) if klass in ("prismatic", "needs_5axis") else bool(stock_info.get("facing")) if klass == "plate" else False
    if opp in weight or facing:
        ops.append(opp)
    for d in feature_dirs:
        if d not in ops:
            ops.append(d)
    rows = []
    for i, d in enumerate(ops, 1):
        reasons = list(why.get(d, []))
        if d == primary and not reasons:
            reasons.append("primary setup (profile and top face)")
        if d == opp and d not in weight:
            reasons.append("flip over to face the back of the oversize stock" if klass != "plate" else "flip to face the plate to thickness")
        flip = ("first setup: clamp on the stock, machine every feature reachable from " + d if i == 1 else
                "flip over 180 deg, locate on the machined datum face of OP10" if d == opp else
                f"turn the part so {d} faces the spindle; locate on the machined datum faces (soft jaws or a fixture plate)")
        rows.append({"op": f"OP{10 * i}", "direction": d, "direction_world": A["_local"].world_dir(d), "reasons": reasons[:12],
                     "more": max(0, len(reasons) - 12), "strategy": flip})
    if klass == "turned" and cross:
        rows.append({"op": f"OP{10 * (len(rows) + 1)}", "direction": "cross", "direction_world": None,
                     "reasons": [f"{len(cross)} cross hole(s) not along the turning axis: live tooling or a secondary mill setup"], "more": 0,
                     "strategy": "index the part in a V-block / collet fixture on the mill, or use the lathe's live tooling"})
    floors = [{"direction": e["direction"], "depth_mm": e["region"]["depth_mm"], "width_mm": e["region"]["width_mm"], "area_mm2": e["region"]["area_mm2"],
               "location_mm": e["region"]["location_mm"]} for e in elems if e["kind"] == "floor" and e["direction"] == e["face_direction"]]
    return {"rule_id": su.rule_id, "feature_directions": feature_dirs, "count": len(rows), "setups": rows, "undercuts": undercuts,
            "cross_holes": [h["id"] for h in cross], "primary": primary, "floors": floors}


DIR_ORDER = ("+Z", "-Z", "+X", "-X", "+Y", "-Y")


# ------------------------------------------------------------------ checks
def checks(A: dict, holes: list[dict], klass: str, rules, stock, stock_info: dict, machine, setup: dict, part_no: str) -> list[dict]:
    cls, tl, pc, su = rules.classification, rules.tooling, rules.plate_cutting, rules.setups
    F: list[dict] = []
    if klass == "needs_5axis":
        F.append(_f("cnc.class", "FAIL", A["class_reason"], cls, part_no, "Make the part prismatic (flats, holes and pockets along three axes), choose "
                    "5-axis machining (not in this rule set) or another process (moulding, printing)."))
    # envelope (stock blank in any orientation)
    blank = sorted(stock_info.get("blank_mm") or A["extents_mm"], reverse=True)
    env = sorted(machine.envelope_mm, reverse=True)
    if any(a > b + 1e-9 for a, b in zip(blank, env)):
        F.append(_f("cnc.envelope", "FAIL", f"Blank {blank[0]:g} x {blank[1]:g} x {blank[2]:g} mm does not fit the {machine.label} envelope "
                    f"{env[0]:g} x {env[1]:g} x {env[2]:g} mm.", machine, part_no, "Split the part or choose a larger machine class in cnc.yaml.",
                    A["bbox_mm"][:3]))
    if not stock_info.get("ok"):
        F.append(_f("cnc.stock", "FAIL", f"No standard stock: {stock_info.get('reason')}.", stock, part_no, "Add the stock size to cnc.yaml, or "
                    "change the part dimensions to fit a standard size."))
    # inside corners
    min_r = tl.min_corner_radius_mm if klass != "plate" or machine.kind != "router_2_5d" else pc.router_tool_diameter_mm / 2
    tool_txt = (f"the smallest end mill d {tl.end_mill_diameters_mm[0]:g} mm (r {min_r:g})" if klass != "plate" or machine.kind != "router_2_5d"
                else f"the router cutter d {pc.router_tool_diameter_mm:g} mm (r {min_r:g})")
    pref_r = tl.preferred_corner_tool_diameter_mm / 2
    corners = A.get("_corners") or []
    bad = [c for c in corners if c["radius_mm"] < min_r - 1e-6]
    for c in bad[:20]:
        F.append(_f("cnc.corner", "FAIL", f"{'Sharp' if c['sharp'] else 'Small'} inside corner (radius {c['radius_mm']:g} mm, edge along {c['axis']}, "
                    f"{c['height_mm']:g} mm high) is below {tool_txt}: a rotating tool cannot cut it.", tl if klass != "plate" else pc, part_no,
                    f"Add an inside radius >= {min_r:g} mm (better >= {pref_r:g} mm), a dog-bone relief, or accept EDM / laser cutting.", c["location_mm"]))
    if len(bad) > 20:
        F.append(_f("cnc.corner", "FAIL", f"{len(bad) - 20} more inside corners below r {min_r:g} mm.", tl, part_no))
    small = [c for c in corners if min_r - 1e-6 <= c["radius_mm"] < pref_r - 1e-6]
    if small:
        F.append(_f("cnc.corner", "WARN", f"{len(small)} inside corner(s) with radius {min(c['radius_mm'] for c in small):g}-{max(c['radius_mm'] for c in small):g} mm "
                    f"below the preferred tool radius {pref_r:g} mm: a small, slow tool is needed (longer cycle, tool wear).", tl, part_no,
                    f"Use radii >= {pref_r:g} mm where the design allows.", small[0]["location_mm"]))
    # holes
    for h in holes:
        if h["kind"] == "enclosed":
            F.append(_f("cnc.hole", "FAIL", f"{h['id']}: cylindrical cavity d {h['diameter_mm']:g} mm closed at both ends cannot be machined.", tl, part_no,
                        "Open it to a face or remove it.", h["location_mm"]))
            continue
        if h["operation"] == "tap":
            thr = next(t for t in rules.threads if t.thread == h["thread"])
            F.append(_f("cnc.thread", "INFO", f"{h['id']}: d {h['diameter_mm']:g} mm matches the {thr.thread} tap drill {thr.tap_drill_mm:g} mm - proposed as a "
                        f"{thr.thread} x {thr.pitch_mm:g} thread, checked with a {thr.gauge}.", thr, part_no,
                        "Confirm the thread on the drawing (or record another choice); the estimate includes tapping.", h["location_mm"]))
            if h["kind"] == "blind" and h["depth_mm"] < thr.min_engagement_ratio * thr.nominal_diameter_mm:
                F.append(_f("cnc.thread", "WARN", f"{h['id']}: blind {thr.thread} hole only {h['depth_mm']:g} mm deep; thread engagement needs >= "
                            f"{thr.min_engagement_ratio:g} x d = {thr.min_engagement_ratio * thr.nominal_diameter_mm:g} mm plus the tap lead.", thr, part_no,
                            "Deepen the hole or use a through hole / thread insert.", h["location_mm"]))
        elif h["operation"] == "nonstandard":
            near = min(tl.drill_diameters_mm, key=lambda x: (abs(x - h["diameter_mm"]), x))
            F.append(_f("cnc.hole_size", "WARN", f"{h['id']}: d {h['diameter_mm']:g} mm is not a library drill (nearest {near:g} mm) and not a tap drill: "
                        "it needs an interpolated or reamed hole.", tl, part_no, f"Use a standard drill size (e.g. {near:g} mm) unless the fit requires it.",
                        h["location_mm"]))
        if h["clearance_for"] and h["operation"] != "tap":
            F.append(_f("cnc.hole_size", "INFO", f"{h['id']}: d {h['diameter_mm']:g} mm is the clearance hole for {h['clearance_for']}.",
                        next(t for t in rules.threads if t.thread == h["clearance_for"]), part_no, "", h["location_mm"]))
        if h["depth_to_diameter"] and h["operation"] in ("drill", "tap", "nonstandard") and h["depth_to_diameter"] > tl.max_hole_depth_to_diameter_ratio:
            F.append(_f("cnc.deep_hole", "WARN", f"{h['id']}: depth {h['depth_mm']:g} mm / d {h['diameter_mm']:g} mm = {h['depth_to_diameter']:g} above "
                        f"{tl.max_hole_depth_to_diameter_ratio:g}: peck drilling or a gun drill (slower, straightness risk).", tl, part_no,
                        "Shorten the hole, drill from both sides or open it up.", h["location_mm"]))
    # pockets: depth / tool (floors machined from their own direction)
    for r in setup.get("floors", []):
        if not r["width_mm"]:
            continue
        tool = max([d for d in tl.end_mill_diameters_mm if d <= r["width_mm"] + 1e-9] or [tl.end_mill_diameters_mm[0]])
        ratio = r["depth_mm"] / tool
        if ratio > tl.max_pocket_depth_to_diameter_ratio:
            F.append(_f("cnc.pocket", "WARN", f"Pocket / step from {r['direction']}: depth {r['depth_mm']:g} mm with the largest fitting end mill d {tool:g} mm "
                        f"= {ratio:.1f} x d, above {tl.max_pocket_depth_to_diameter_ratio:g} (long tool, chatter, slow).", tl, part_no,
                        "Make the pocket shallower or wider, or machine it from both sides.", r["location_mm"]))
    # walls
    w = A.get("wall") or {}
    if klass != "turned" and w.get("p10_mm") is not None:
        if w["p10_mm"] < stock.min_wall_mm - 1e-9:
            F.append(_f("cnc.wall", "FAIL", f"Thin walls: 10th percentile {w['p10_mm']:g} mm below the {stock.label} minimum {stock.min_wall_mm:g} mm "
                        "(deflection and chatter while cutting).", stock, part_no, f"Thicken walls to >= {stock.min_wall_mm:g} mm.", w.get("min_location_mm")))
        elif w.get("min_mm") is not None and w["min_mm"] < stock.min_wall_mm - 1e-9:
            F.append(_f("cnc.thin_feature", "WARN", f"Local thin feature {w['min_mm']:g} mm below the {stock.label} minimum wall {stock.min_wall_mm:g} mm.",
                        stock, part_no, f"Thicken to >= {stock.min_wall_mm:g} mm or support it while machining.", w.get("min_location_mm")))
    # plate edge distance / webs
    pp = A.get("_profile") or {}
    if klass == "plate" and pp.get("ok"):
        poly = pp["polygon"]
        t = A["plate"]["thickness_mm"]
        need_e = pc.min_hole_edge_distance_ratio * t
        need_w = max(pc.min_web_ratio * t, stock.min_wall_mm)
        rings = list(poly.interiors)
        from shapely.geometry import LineString, Point, Polygon
        ext = LineString(poly.exterior.coords)
        loc = lambda x, y: A["_local"].to_world(_uvk(A, x, y))
        for i, ring in enumerate(rings):
            dist = ext.distance(LineString(ring.coords))
            if dist < need_e - 1e-6:
                c = Polygon(ring).centroid
                F.append(_f("cnc.edge_distance", "WARN", f"Cut-out {i + 1} is {dist:.2f} mm from the outer edge; plate rule >= {pc.min_hole_edge_distance_ratio:g} x "
                            f"thickness = {need_e:g} mm.", pc, part_no, "Move the hole inward or reduce it.", loc(c.x, c.y)))
            for j in range(i + 1, len(rings)):
                dw = LineString(ring.coords).distance(LineString(rings[j].coords))
                if dw < need_w - 1e-6:
                    c = Polygon(ring).centroid
                    F.append(_f("cnc.web", "WARN", f"Web between cut-outs {i + 1} and {j + 1} is {dw:.2f} mm; minimum {need_w:g} mm "
                                f"(rule {pc.min_web_ratio:g} x thickness, material minimum wall {stock.min_wall_mm:g} mm).", pc, part_no,
                                "Widen the web or merge the cut-outs.", loc(c.x, c.y)))
        if pp.get("islands", 1) > 1:
            F.append(_f("cnc.profile", "WARN", f"The top face has {pp['islands']} separate islands; only the largest is nested.", pc, part_no,
                        "Split the body into one part per profile."))
    # undercuts, setups
    for u in setup["undercuts"][:10]:
        F.append(_f("cnc.undercut", "WARN", f"Face region facing {u['direction']} ({u['area_mm2']:g} mm2) is {'partly ' if u['partly_visible'] else ''}hidden "
                    "behind other material: an undercut (T-slot / dovetail cutter, an extra setup or 5-axis).", su, part_no,
                    "Open the undercut to a face or split the part.", u["location_mm"]))
    if setup["count"] > su.max_setups_3axis_count:
        F.append(_f("cnc.setups", "WARN", f"{setup['count']} setups on a 3-axis machine (more than {su.max_setups_3axis_count}): every setup adds a "
                    "fixture, a re-zero and a tolerance step between faces.", su, part_no, "Group features on fewer faces, or use a 4th axis / 5-axis."))
    if klass == "turned" and setup["cross_holes"]:
        F.append(_f("cnc.turned_secondary", "WARN", f"Cross holes {', '.join(setup['cross_holes'])} are not along the turning axis: secondary "
                    "operation (live tooling or a mill setup).", su, part_no, "Accept the secondary operation, or move the holes onto the axis."))
    if not F or all(f["status"] == "INFO" for f in F):
        F.append(_f("cnc.process", "PASS", f"Meets the CNC rules for a {klass} part on the {machine.label}.", cls, part_no))
    order = {"FAIL": 0, "WARN": 1, "INFO": 2, "PASS": 3}
    F.sort(key=lambda f: (order[f["status"]], f["check"], f["message"]))
    return F


def _uvk(A, u, v):
    import numpy as np
    L = A["_local"]
    k = "XYZ".index(A["plate"]["axis"])
    uv = [i for i in range(3) if i != k]
    p = np.zeros(3)
    p[uv[0]], p[uv[1]] = u, v
    p[k] = L.hi[k]
    return p


# ------------------------------------------------------------------ cycle time and cost
def plant_capacity(rules, rs) -> dict:
    c = rules.cost
    if rs is not None and getattr(rs, "dfm", None) is not None:
        p = rs.dfm.plant
        return {"hours_per_month": p.machine_hours_per_month, "labour_rate_eur_per_h": p.labour_rate_eur_per_h, "max_loading_pct": p.max_loading_pct,
                "rule_id": p.rule_id, "source": "DFM-PLANT-001 (shifts x hours x days x OEE)"}
    return {"hours_per_month": c.machine_hours_per_month_h, "labour_rate_eur_per_h": c.labour_rate_eur_per_h, "max_loading_pct": c.max_loading_pct,
            "rule_id": c.rule_id, "source": "CNC-COST-001 fallback (no dfm_processes.yaml)"}


def cycle(A: dict, holes: list[dict], klass: str, rules, stock, stock_info: dict, machine, setup: dict, parts_per_sheet: Optional[int] = None) -> dict:
    """Cycle time per part (s) with every term."""
    cut = rules.cutting_for(stock.material_class)
    tl = rules.tooling
    drill_feed = cut.drilling_feed_mm_per_min / 60.0
    drilled = [h for h in holes if h["operation"] in ("drill", "tap") and h["kind"] != "enclosed"]
    drilled_vol = sum(math.pi * (h["diameter_mm"] / 2) ** 2 * h["depth_mm"] for h in drilled)
    drill_s = sum(h["depth_mm"] / drill_feed for h in drilled)
    tap_s = sum(2 * h["depth_mm"] / drill_feed for h in drilled if h["operation"] == "tap")
    hole_wall = sum(math.pi * h["diameter_mm"] * h["depth_mm"] for h in drilled)
    n_setups = max(1, setup["count"])
    tools = {"roughing": 1, "finishing": 1}
    for h in drilled:
        tools[f"drill {h['drill_mm'] if h['operation'] == 'drill' else next(t.tap_drill_mm for t in rules.threads if t.thread == h['thread'])}"] = 1
        if h["operation"] == "tap":
            tools[f"tap {h['thread']}"] = 1
    if tl.chamfer_tool:
        tools["chamfer"] = 1
    terms: dict = {"cutting_rule_id": cut.rule_id, "machine_rule_id": machine.rule_id, "drilled_holes": len(drilled), "drilled_volume_mm3": _r(drilled_vol, 2)}
    removal = stock_info.get("removal_mm3")
    if klass == "plate":
        pp = A.get("_profile") or {}
        t = A["plate"]["thickness_mm"]
        loops = A["plate"]["loops"]
        drilled_loops = [l for l in loops if l["round"] and l["diameter_mm"] <= tl.max_drilled_hole_diameter_mm
                         and abs(min(tl.drill_diameters_mm, key=lambda x: abs(x - l["diameter_mm"])) - l["diameter_mm"]) <= tl.drill_match_tolerance_mm + 1e-9]
        contour = (A["plate"]["outer_perimeter_mm"] or 0.0) + sum(l["perimeter_mm"] for l in loops if l not in drilled_loops)
        passes = 1 if machine.kind == "laser" else max(1, math.ceil(stock_info.get("thickness_mm", t) / cut.contour_depth_per_pass_mm - 1e-9))
        contour_s = contour * passes / (cut.contour_feed_mm_per_min / 60.0)
        d_s = len(drilled_loops) * stock_info.get("thickness_mm", t) / drill_feed
        pocket_vol = sum(r["area_mm2"] * r["depth_mm"] for name, regs in A["_floors"].items() for r in regs if r["recessed"] and name[1] == A["plate"]["axis"])
        facing_vol = (stock_info.get("facing_mm") or 0.0) * (A["plate"]["profile_area_mm2"] or 0.0)
        rough_s = (pocket_vol + facing_vol) / cut.roughing_removal_rate_mm3_per_s
        pierce_s = rules.plate_cutting.pierce_s * (1 + len([l for l in loops if l not in drilled_loops]))
        cutting = contour_s + d_s + rough_s + pierce_s
        tools = {"router cutter" if machine.kind != "laser" else "laser": 1, **({f"drill {l['diameter_mm']}": 1 for l in drilled_loops})}
        pps = max(1, parts_per_sheet or 1)
        sheet_s = rules.plate_cutting.sheet_load_s + machine.load_unload_s + len(tools) * machine.tool_change_s
        cyc = cutting * (1 + machine.rapid_overhead_pct / 100.0) + sheet_s / pps
        terms.update({"contour_length_mm": _r(contour, 1), "passes": passes, "contour_s": _r(contour_s, 2), "drill_s": _r(d_s, 2), "pocket_and_facing_mm3": _r(pocket_vol + facing_vol, 1),
                      "rough_s": _r(rough_s, 2), "pierce_s": _r(pierce_s, 2), "cutting_s": _r(cutting, 2), "parts_per_sheet": pps,
                      "sheet_handling_s": _r(sheet_s, 1), "tools": sorted(tools), "tool_changes": len(tools), "setups": n_setups, "cycle_s": _r(cyc, 2),
                      "formula": "cycle = (contour x passes / feed + drilled depth / drill feed + (pockets + facing) / roughing rate + pierces) x (1 + rapid) "
                                 "+ (sheet load + load/unload + tool changes) / parts per sheet"})
        return terms
    rate = cut.turning_removal_rate_mm3_per_s if klass == "turned" else cut.roughing_removal_rate_mm3_per_s
    rough_vol = max(0.0, (removal or 0.0) - drilled_vol)
    rough_s = rough_vol / rate
    fin_area = max(0.0, (A.get("area_mm2") or 0.0) - hole_wall)
    finish_s = fin_area / cut.finishing_area_rate_mm2_per_s
    cutting = rough_s + finish_s + drill_s + tap_s
    if klass == "turned":
        tools["parting"] = 1
    tool_changes = len(tools) + 2 * (n_setups - 1)
    cyc = cutting * (1 + machine.rapid_overhead_pct / 100.0) + tool_changes * machine.tool_change_s + n_setups * machine.load_unload_s
    terms.update({"removal_mm3": _r(removal, 3), "rough_volume_mm3": _r(rough_vol, 3), "removal_rate_mm3_per_s": rate, "rough_s": _r(rough_s, 3),
                  "finish_area_mm2": _r(fin_area, 2), "finishing_area_rate_mm2_per_s": cut.finishing_area_rate_mm2_per_s, "finish_s": _r(finish_s, 3),
                  "drill_s": _r(drill_s, 3), "tap_s": _r(tap_s, 3), "cutting_s": _r(cutting, 3), "rapid_overhead_pct": machine.rapid_overhead_pct,
                  "tools": sorted(tools), "tool_changes": tool_changes, "tool_change_s": machine.tool_change_s, "setups": n_setups,
                  "load_unload_s": machine.load_unload_s, "cycle_s": _r(cyc, 3),
                  "formula": "cycle = ((removal - drilled volume) / removal rate + finished area / finishing rate + drill + tap) x (1 + rapid) "
                             "+ (tools + 2 x (setups - 1)) x tool change + setups x load/unload"})
    return terms


def cost(rules, rs, stock, stock_info: dict, machine, cyc: dict, setup_count: int, qty: int, vpm: float, finishes: list, area_mm2: float,
         plate_material_g: Optional[float] = None) -> dict:
    c = rules.cost
    cap = plant_capacity(rules, rs)
    parts_month = vpm * qty
    batch = max(1, math.ceil(parts_month / c.batches_per_month_count - 1e-9))
    setup_batch_s = setup_count * machine.setup_s
    setup_eur = setup_batch_s / batch / 3600.0 * machine.machine_rate_eur_per_h
    mass_g = plate_material_g if plate_material_g is not None else (stock_info.get("stock_mass_g") or 0.0)
    material_eur = mass_g / 1000.0 * stock.price_eur_per_kg
    machine_eur = cyc["cycle_s"] / 3600.0 * machine.machine_rate_eur_per_h
    labour_eur = c.labour_per_part_s / 3600.0 * cap["labour_rate_eur_per_h"]
    fin_rows, finish_eur = [], 0.0
    for fid in finishes:
        f = rules.finish(fid)
        if f is None:
            continue
        e = f.cost_per_part_eur + area_mm2 * 1e-6 * f.area_cost_eur_per_m2
        finish_eur += e
        fin_rows.append({"id": f.id, "label": f.label, "rule_id": f.rule_id, "eur": _r(e, 4), "build_up_mm": f.build_up_mm, "lead_time_h": f.lead_time_h,
                         "applies": stock.material_class in f.material_classes})
    variable = (material_eur + machine_eur + setup_eur + labour_eur + finish_eur) * (1 + c.scrap_pct / 100.0)
    hours = (cyc["cycle_s"] * parts_month + setup_batch_s * c.batches_per_month_count) / 3600.0
    avail = cap["hours_per_month"] * cap["max_loading_pct"] / 100.0
    machines = max(1, math.ceil(hours / avail - 1e-9)) if hours > 0 else 0
    return {"cost_rule_id": c.rule_id, "volume_per_month": vpm, "qty_per_aircraft": qty, "parts_per_month": _r(parts_month, 1),
            "batches_per_month": c.batches_per_month_count, "batch_size": batch, "setup_per_batch_s": _r(setup_batch_s, 1),
            "material_mass_g": _r(mass_g, 3), "material_eur": _r(material_eur, 4), "machine_eur": _r(machine_eur, 4), "setup_eur": _r(setup_eur, 4),
            "labour_eur": _r(labour_eur, 4), "finish_eur": _r(finish_eur, 4), "finishes": fin_rows, "scrap_pct": c.scrap_pct,
            "variable_eur": _r(variable, 4), "unit_eur": [_r(variable * c.unit_cost_low_factor, 3), _r(variable * c.unit_cost_high_factor, 3)],
            "batch_eur": [_r(variable * c.unit_cost_low_factor * batch, 2), _r(variable * c.unit_cost_high_factor * batch, 2)],
            "machine_hours_per_month": _r(hours, 2), "available_hours_per_machine": _r(avail, 1), "machines_needed": machines,
            "machine_loading_pct": _r(100.0 * hours / (machines * cap["hours_per_month"]), 1) if machines else 0.0, "capacity": cap,
            "formula": "unit = (material + machine x cycle + setup x setups / batch + labour + finish) x (1 + scrap) x [low, high]; "
                       "hours / month = (cycle x parts + setups x setup time x batches) / 3600; machines = ceil(hours / (available x max loading))"}
