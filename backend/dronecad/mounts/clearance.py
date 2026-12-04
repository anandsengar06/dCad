"""Propeller clearance (MNT-CLR-001): the swept disc of every propeller against structure, antennas, other propellers and the ground.

The propeller is a RIGID disc (radius = tip radius x (1 + flex allowance), thickness = prop_band_thickness_mm) normal to the thrust
direction at the propeller plane. Obstacles are axis-aligned boxes (the user's, or the bounding boxes of the design parts): box-derived
obstacles are CONSERVATIVE (the real shape may be farther). Distances are exact (dronecad.mounts.convex), not sampled. The ground is a
plane through the lowest gear contact point raised by the gear compression, tilted by the pitch / roll attitudes of the rule.
"""
from __future__ import annotations

import math

import numpy as np

from .convex import Box, cylinder, disc, distance, support_min
from .inputs import r1, rl

STATUS_RANK = {"FAIL": 3, "WARN": 2, "PASS": 1, "INFO": 0}


def _fnd(check, status, message, rule, fix="", details=None):
    return {"check": check, "status": status, "rule_id": rule.rule_id, "rule_version": rule.version, "message": message, "suggested_fix": fix, "details": details or {}}


def _grade(gap: float, need: float, warn_pct: float) -> str:
    if gap < need:
        return "FAIL"
    return "WARN" if gap < need * (1 + warn_pct / 100.0) else "PASS"


def prop_disc(built, clr):
    it = built.item
    x, y, z, o = built.frame
    P = it["prop"]
    plane = built.info["prop_plane_height_mm"]
    centre = np.asarray(o, float) + z * plane
    R = P["diameter_mm"] / 2.0 * (1 + clr.tip_flex_allowance_pct / 100.0)
    return disc(centre, z, R, clr.prop_band_thickness_mm / 2.0), centre, R


def run(built_items: list, obstacles: list[dict], ground_z_mm, rs) -> dict:
    mf = rs.mounts
    clr = mf.prop_clearance
    checks, props = [], []
    motors = [b for b in built_items if b.item["kind"] == "motor"]
    gears = [b for b in built_items if b.item["kind"] == "gear"]
    for b in motors:
        d, c, R = prop_disc(b, clr)
        props.append({"item": b.item["id"], "origin": np.asarray(b.frame[3], float), "disc": d, "centre_mm": rl(c), "radius_mm": r1(R), "axis": rl(b.frame[2], 4)})
    # ---- structure / antenna
    hosts = []
    for p in props:
        for ob in obstacles:
            lo_, hi_ = ob["box_mm"]["min"], ob["box_mm"]["max"]
            if ob.get("source", "user") != "user" and all(lo_[k] - 2 <= p["origin"][k] <= hi_[k] + 2 for k in range(3)):
                hosts.append(f"{ob['name']} (host of {p['item']})")
                continue
            need = clr.min_tip_to_antenna_mm if ob["kind"] == "antenna" else clr.min_tip_to_structure_mm
            dist, pa, pb = distance(p["disc"], Box(tuple(ob["box_mm"]["min"]), tuple(ob["box_mm"]["max"])))
            st = _grade(dist, need, clr.warn_margin_pct)
            what = "antenna" if ob["kind"] == "antenna" else ob["kind"]
            msg = (f"Propeller {p['item']} (tip radius {p['radius_mm']:g} mm with flex allowance) is {dist:.1f} mm from {what} '{ob['name']}'; "
                   f"{clr.rule_id} needs {need:g} mm" + (f" (WARN below {need * (1 + clr.warn_margin_pct / 100):g} mm)" if st != "FAIL" else "") + ".")
            checks.append({**_fnd(f"prop.{ob['kind']}", st, msg, clr, "" if st == "PASS" else "Move the motor out, shorten the propeller, or move / reshape the obstacle.",
                                  {"item": p["item"], "obstacle": ob["name"], "distance_mm": r1(dist), "required_mm": need, "closest_prop_mm": rl(pa), "closest_obstacle_mm": rl(pb),
                                   "obstacle_source": ob.get("source", "user")}), "item": p["item"], "other": ob["name"]})
    # ---- other propellers
    for i in range(len(props)):
        for j in range(i + 1, len(props)):
            a, b = props[i], props[j]
            dist, pa, pb = distance(a["disc"], b["disc"])
            st = _grade(dist, clr.min_tip_to_prop_mm, clr.warn_margin_pct)
            msg = f"Propellers {a['item']} and {b['item']} are {dist:.1f} mm apart (swept discs); {clr.rule_id} needs {clr.min_tip_to_prop_mm:g} mm."
            checks.append({**_fnd("prop.prop", st, msg, clr, "" if st == "PASS" else "Increase the motor spacing or use smaller propellers (overlapping discs need synchronised phasing, not checked here).",
                                  {"items": [a["item"], b["item"]], "distance_mm": r1(dist), "required_mm": clr.min_tip_to_prop_mm}), "item": a["item"], "other": b["item"]})
    # ---- ground at gear compression
    ground = None
    if props:
        contacts = [np.asarray(g.frame[3], float) + g.frame[2] * g.item["contact_below_pad_mm"] for g in gears]
        comp = max([g.item["compression_mm"] for g in gears], default=0.0)
        if ground_z_mm is not None:
            z0, src = float(ground_z_mm), "ground_z_mm entered"
        elif contacts:
            z0, src = min(c[2] for c in contacts), "lowest gear contact point (position + leg direction x contact_below_pad_mm)"
        else:
            z0, src = None, ""
        if z0 is None:
            checks.append({**_fnd("prop.ground", "WARN", "No ground reference: no landing gear and no ground_z_mm entered, so the propeller to ground clearance was not checked.", clr,
                                  "Add the landing gear mounts or enter ground_z_mm (the Z of the ground with the aircraft standing, mm)."), "item": None, "other": "ground"})
        else:
            zg = z0 + comp
            cx, cy = (float(np.mean([c[0] for c in contacts])), float(np.mean([c[1] for c in contacts]))) if contacts else (0.0, 0.0)
            p0 = np.array([cx, cy, zg])
            cases = [("level", 0.0, 0.0), ("pitch up", clr.ground_pitch_deg, 0.0), ("pitch down", -clr.ground_pitch_deg, 0.0), ("roll right", 0.0, clr.ground_roll_deg), ("roll left", 0.0, -clr.ground_roll_deg)]
            rows = []
            for p in props:
                worst = None
                for lab, pit, rol in cases:
                    n = np.array([math.sin(math.radians(pit)), math.sin(math.radians(rol)), 0.0])
                    n[2] = math.sqrt(max(0.0, 1 - n[0] ** 2 - n[1] ** 2))
                    h = support_min(p["disc"], n) - float(n @ p0)
                    if worst is None or h < worst[0]:
                        worst = (h, lab)
                st = _grade(worst[0], clr.min_tip_to_ground_mm, clr.warn_margin_pct)
                msg = (f"Propeller {p['item']} lowest point is {worst[0]:.1f} mm above the ground in case '{worst[1]}' with gear compressed {comp:g} mm "
                       f"(ground at Z {z0:g} mm from the {src}, raised {comp:g} mm; attitudes +/-{clr.ground_pitch_deg:g} deg pitch, +/-{clr.ground_roll_deg:g} deg roll); {clr.rule_id} needs {clr.min_tip_to_ground_mm:g} mm.")
                checks.append({**_fnd("prop.ground", st, msg, clr, "" if st == "PASS" else "Lengthen the gear, raise the motor, or use a smaller propeller.",
                                      {"item": p["item"], "height_mm": r1(worst[0]), "case": worst[1], "required_mm": clr.min_tip_to_ground_mm, "compression_mm": comp}), "item": p["item"], "other": "ground"})
                rows.append({"item": p["item"], "height_mm": r1(worst[0]), "case": worst[1]})
            ground = {"z_mm": r1(z0), "source": src, "compression_mm": r1(comp), "raised_z_mm": r1(zg), "pivot_xy_mm": [r1(cx), r1(cy)], "cases": [c[0] for c in cases], "rows": rows}
    return {"checks": checks, "props": [{k: v for k, v in p.items() if k not in ("disc", "origin")} for p in props], "ground": ground, "rule_id": clr.rule_id, "hosts": sorted(set(hosts))}


def keepouts(built_items: list, rs) -> list[dict]:
    """Volumes other items must stay out of: prop swept disc, motor body, mount envelope, wheel sweep. Each lists its rule id and a box that contains it."""
    mf = rs.mounts
    ko, clr = mf.keep_out, mf.prop_clearance
    out = []
    for b in built_items:
        x, y, z, o = b.frame
        o = np.asarray(o, float)
        bb = [r1(v) for v in _aabb_of(b.shape)]
        m = ko.mount_margin_mm
        out.append({"id": f"KO-{b.item['id']}-MOUNT", "item": b.item["id"], "kind": "mount", "shape": "box", "rule_id": ko.rule_id, "margin_mm": m,
                    "box_mm": {"min": [bb[0] - m, bb[1] - m, bb[2] - m], "max": [bb[3] + m, bb[4] + m, bb[5] + m]}})
        if b.item["kind"] == "motor":
            M, P = b.item["motor"], b.item["prop"]
            mm = ko.motor_margin_mm
            base = o + z * b.t_mm
            d = disc(base, z, M["can_diameter_mm"] / 2 + mm)
            ext = cylinder(base, z, M["can_diameter_mm"] / 2 + mm, M["can_height_mm"] + mm)
            out.append({"id": f"KO-{b.item['id']}-MOTOR", "item": b.item["id"], "kind": "motor", "shape": "cylinder", "rule_id": ko.rule_id, "margin_mm": mm,
                        "base_mm": rl(base), "axis": rl(z, 4), "radius_mm": r1(M["can_diameter_mm"] / 2 + mm), "length_mm": r1(M["can_height_mm"] + mm), "box_mm": _rev_box(ext)})
            c = o + z * b.info["prop_plane_height_mm"]
            R = P["diameter_mm"] / 2 * (1 + clr.tip_flex_allowance_pct / 100)
            sw = cylinder(c - z * clr.prop_band_thickness_mm / 2, z, R, clr.prop_band_thickness_mm)
            out.append({"id": f"KO-{b.item['id']}-PROP", "item": b.item["id"], "kind": "prop_disc", "shape": "cylinder", "rule_id": clr.rule_id, "margin_mm": r1(R - P["diameter_mm"] / 2),
                        "base_mm": rl(c - z * clr.prop_band_thickness_mm / 2), "axis": rl(z, 4), "radius_mm": r1(R), "length_mm": clr.prop_band_thickness_mm, "box_mm": _rev_box(sw)})
        elif b.item.get("wheel"):
            w = b.item["wheel"]
            m = ko.wheel_sweep_margin_mm
            c0 = o + z * (b.item["contact_below_pad_mm"] - w["radius_mm"])
            c1 = c0 + np.array([0.0, 0.0, b.item["compression_mm"]])
            wd = (w.get("width_mm") or 2 * w["radius_mm"] * 0.3) / 2 + m
            ax = np.asarray(w["axle_dir"], float)
            ext = np.abs(ax) * wd + (1 - np.abs(ax)) * (w["radius_mm"] + m)      # conservative axis-aligned extent of the wheel
            lo = np.minimum(c0, c1) - ext
            hi = np.maximum(c0, c1) + ext
            out.append({"id": f"KO-{b.item['id']}-WHEEL", "item": b.item["id"], "kind": "wheel_sweep", "shape": "box", "rule_id": ko.rule_id, "margin_mm": m,
                        "box_mm": {"min": rl(lo), "max": rl(hi)}})
    return out


def _aabb_of(shape):
    from dronecad.generate import geom
    return geom.exact_bbox(shape)


def _rev_box(rev):
    lo, hi = rev.aabb()
    return {"min": rl(lo), "max": rl(hi)}
