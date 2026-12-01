"""Tolerance stack-ups at the assembly interfaces that matter, from the characteristics' nominals and tolerances.

Linear stack: gap = sum(s_i x nominal_i); worst case WC = sum(|s_i| x T_i); RSS = sqrt(sum((s_i x T_i)^2)).
Functional limits from quality.yaml (QLT-STK-*; the hinge-gap lower limit from AWC-CSC-001 min_clearance_mm).
Status: nominal outside the limits -> FAIL; WC range inside -> PASS; only the RSS range inside -> WARN (needs a capable,
SPC-controlled process); RSS range outside -> FAIL. Margins: (nominal - WC) - lower and upper - (nominal + WC), same for RSS.
Dominant tolerances: share of the RSS variance (s_i T_i)^2 / sum.
Position deviations enter with nominal 0 and their +/- tolerance. A misalignment between two holes a pin must pass through can
only reduce the clearance: such contributors are one-sided (counted on the low side only).
"""
from __future__ import annotations

import math
from typing import Optional

from .characteristics import _f, _r


def evaluate(name: str, contributors: list[dict], lower: Optional[float], upper: Optional[float]) -> dict:
    """Contributors with one_sided=True (a misalignment) can only reduce the gap: they count on the low side only."""
    nom = sum(c["sensitivity"] * c["nominal"] for c in contributors)
    wc_lo = sum(abs(c["sensitivity"]) * c["tol"] for c in contributors)
    wc_hi = sum(abs(c["sensitivity"]) * c["tol"] for c in contributors if not c.get("one_sided"))
    var = [(c["sensitivity"] * c["tol"]) ** 2 for c in contributors]
    rss_lo = math.sqrt(sum(var))
    rss_hi = math.sqrt(sum(v for v, c in zip(var, contributors) if not c.get("one_sided")))
    tot = sum(var)
    share = [(v / tot * 100.0 if tot > 0 else 0.0) for v in var]
    rows = [{**c, "contribution_wc": _r(abs(c["sensitivity"]) * c["tol"], 4), "share_rss_pct": _r(s, 1)} for c, s in zip(contributors, share)]
    dom = sorted(rows, key=lambda r: (-r["share_rss_pct"], r["label"]))
    m = {}
    for key, lo_t, hi_t in (("wc", wc_lo, wc_hi), ("rss", rss_lo, rss_hi)):
        m[f"{key}_min"] = _r(nom - lo_t, 4)
        m[f"{key}_max"] = _r(nom + hi_t, 4)
        m[f"{key}_margin_low"] = None if lower is None else _r(nom - lo_t - lower, 4)
        m[f"{key}_margin_high"] = None if upper is None else _r(upper - (nom + hi_t), 4)
    ok = lambda lo_m, hi_m: (lo_m is None or lo_m >= -1e-9) and (hi_m is None or hi_m >= -1e-9)
    nominal_ok = (lower is None or nom >= lower - 1e-9) and (upper is None or nom <= upper + 1e-9)
    if not nominal_ok:
        status = "FAIL"
    elif ok(m["wc_margin_low"], m["wc_margin_high"]):
        status = "PASS"
    elif ok(m["rss_margin_low"], m["rss_margin_high"]):
        status = "WARN"
    else:
        status = "FAIL"
    return {"name": name, "nominal": _r(nom, 4), "worst_case": _r(wc_lo, 4), "rss": _r(rss_lo, 4), "worst_case_high": _r(wc_hi, 4),
            "rss_high": _r(rss_hi, 4), "lower_limit": lower, "upper_limit": upper, **m,
            "status": status, "contributors": rows, "dominant": [d["label"] for d in dom if d["share_rss_pct"] and d["share_rss_pct"] >= 25.0][:3] or
            [d["label"] for d in dom[:1]]}


def _contrib(c: dict, s: float, label: Optional[str] = None) -> dict:
    t = ((c.get("tol_minus") or 0.0) + (c.get("tol_plus") or 0.0)) / 2.0
    return {"label": label or c["name"], "characteristic": c["id"], "kind": c["kind"], "part_no": c["part_no"], "nominal": c["nominal"],
            "tol": t, "sensitivity": s, "rule_ids": c["rule_ids"][:2]}


def _fixed(label: str, nominal: float, rule_id: str, s: float) -> dict:
    return {"label": label, "characteristic": None, "kind": "assumed", "part_no": None, "nominal": nominal, "tol": 0.0, "sensitivity": s,
            "rule_ids": [rule_id]}


def _dist(a, b) -> float:
    if not a or not b:
        return math.inf
    d = [(x - y) ** 2 for x, y in zip(a, b) if x is not None and y is not None]
    return math.sqrt(sum(d)) if d else math.inf


def _near(chars: list[dict], kind: str, loc, maxd: float = 15.0, pred=lambda c: True) -> Optional[dict]:
    best = None
    for c in chars:
        if c["kind"] != kind or not pred(c) or c.get("tol_plus") is None:
            continue
        d = _dist(c.get("location_mm"), loc)
        if d <= maxd and (best is None or d < best[0]):
            best = (d, c)
    return best[1] if best else None


def _first(chars, kind, pred=lambda c: True):
    return next((c for c in chars if c["kind"] == kind and pred(c) and c.get("tol_plus") is not None), None)


def _has_rule(c, rid):
    return rid in c["rule_ids"]


def build_stacks(chars: list[dict], rs, findings: list) -> list[dict]:
    q = rs.quality
    out: list[dict] = []
    seen_ids: set[str] = set()

    def lim(sid):
        r = q.stack(sid)
        if r is None:
            return None, None, None, []
        lo, extra = r.min_gap_mm, []
        if r.min_gap_from_check:
            ck = next((c for c in rs.checks.checks if c.id == r.min_gap_from_check), None)
            if ck is not None:
                lo = float(ck.parameters.get("min_clearance_mm"))
                extra.append(ck.rule_id)
        return r, lo, r.max_gap_mm, extra

    def add(sid: str, name: str, contribs: list[dict], loc, parts: list[str]):
        seen_ids.add(sid)
        r, lo, hi, extra = lim(sid)
        if r is None:
            findings.append(_f("quality.rule_missing", "WARN", f"The design has a '{sid}' interface ({name}) but quality.yaml has no stack-up rule "
                               "for it, so its tolerance stack is not checked.", None, parts[0] if parts else None,
                               f"Add a stack_ups entry with id '{sid}' (functional limits) to quality.yaml.", loc))
            return
        ev = evaluate(name, contribs, lo, hi)
        rids = [r.rule_id] + extra + sorted({x for c in contribs for x in c["rule_ids"]})
        sig = (sid, tuple((c["kind"], round(c["nominal"], 4), round(c["tol"], 4), c["sensitivity"]) for c in contribs))
        prev = next((s for s in out if s.get("_sig") == sig), None)
        if prev is not None:
            prev["instances"].append({"location_mm": loc, "parts": parts})
            return
        out.append({"id": sid, "rule_id": r.rule_id, "rule_version": r.version, "description": r.description, **ev, "rule_ids": list(dict.fromkeys(rids)),
                    "instances": [{"location_mm": loc, "parts": parts}], "_sig": sig})

    made = lambda c: c["stage"] != "incoming"
    pins = [c for c in chars if c["kind"] == "pin_diameter"]
    # --- alignment dowels (segment joints) and wing-root pins
    for c in chars:
        if c["kind"] == "pin_hole_diameter" and c.get("tol_plus") is not None:
            root = any(x.startswith("JNT-WF") for x in c["rule_ids"])
            pin = _near(pins, "pin_diameter", c["location_mm"], 20.0, lambda p: "Dowel" in p["name"]) or _first(pins, "pin_diameter", lambda p: "Dowel" in p["name"])
            if pin is None:
                continue
            add("wing_root_pin_fit" if root else "dowel_pin_fit", f"{'Root alignment pin' if root else 'Dowel'} in {c['part_no']} hole (diametral clearance)",
                [_contrib(c, 1.0, "hole diameter"), _contrib(pin, -1.0, "pin diameter")], c["location_mm"], [c["part_no"], pin["part_no"]])
    # --- quick-release pin through the boss and the tube cross hole
    for c in chars:
        if c["kind"] == "qr_hole_diameter" and made(c) and not any(x.startswith("STR-SPR") for x in c["rule_ids"]) and "Tube" not in c["name"]:
            pos = _near(chars, "qr_hole_position", c["location_mm"], 1.0, lambda x: x["part_no"] == c["part_no"])
            th = _near(chars, "qr_hole_diameter", c["location_mm"], 20.0, lambda x: "Tube" in x["name"])
            tp = _near(chars, "tube_cross_hole_position", c["location_mm"], 20.0)
            pin = _near(pins, "pin_diameter", c["location_mm"], 40.0, lambda p: "Quick-release" in p["name"]) or _first(pins, "pin_diameter", lambda p: "Quick-release" in p["name"])
            if th is None or pin is None:
                continue
            cs = [_contrib(c, 0.5, "boss hole diameter (x 0.5)"), _contrib(th, 0.5, "tube cross-hole diameter (x 0.5)"), _contrib(pin, -1.0, "pin shank diameter")]
            if pos is not None:
                cs.append({**_contrib(pos, -1.0, "boss hole position (misalignment)"), "nominal": 0.0, "one_sided": True})
            if tp is not None:
                cs.append({**_contrib(tp, -1.0, "tube cross-hole position (misalignment)"), "nominal": 0.0, "one_sided": True})
            add("quick_release_pin", f"Quick-release pin through {c['part_no']} boss and the spar tube (radial clearance budget)", cs, c["location_mm"],
                sorted({c["part_no"], th["part_no"], pin["part_no"]}))
    # --- spar tube in its sockets / wing root sleeve
    tube = _first(chars, "tube_outer_diameter")
    for c in chars:
        if c["kind"] == "spar_bore_diameter" and c.get("tol_plus") is not None and tube is not None:
            root = any(x.startswith("JNT-WF") for x in c["rule_ids"])
            add("wing_root_sleeve_fit" if root else "spar_tube_fit", f"Spar tube in the {'root sleeve bore' if root else 'spar socket'} of {c['part_no']} (diametral clearance)",
                [_contrib(c, 1.0, "bore diameter"), _contrib(tube, -1.0, "tube outer diameter")], c["location_mm"], [c["part_no"], tube["part_no"]])
    # --- hinge: pin in the lug bores, and the gap control surface / wing
    hpin = _first(pins, "pin_diameter", lambda p: "Hinge" in p["name"])
    bores = [c for c in chars if c["kind"] == "hinge_bore_diameter" and c.get("tol_plus") is not None]
    for c in bores:
        if hpin is not None:
            add("hinge_pin_fit", f"Hinge pin in the lug bore of {c['part_no']} (diametral clearance)", [_contrib(c, 1.0, "lug bore diameter"),
                _contrib(hpin, -1.0, "hinge pin diameter")], c["location_mm"], [c["part_no"], hpin["part_no"]])
    for g in chars:
        if g["kind"] != "hinge_gap":
            continue
        cs = []
        cut = _near(chars, "hinge_line_position", g["location_mm"], 200.0, lambda x: "cut-out" in x["name"])
        nose = _near(chars, "hinge_line_position", g["location_mm"], 1.0, lambda x: x["part_no"] == g["part_no"])
        lug = _near(chars, "hinge_line_position", g["location_mm"], 200.0, lambda x: "lug" in x["name"])
        for x, lab in ((cut, "wing cut-out edge position"), (nose, "control-surface nose / bore position"), (lug, "wing lug bore position")):
            if x is not None:
                cs.append({**_contrib(x, -1.0, lab), "nominal": 0.0})
        if bores and hpin is not None:
            b = bores[0]
            tb = (b["tol_plus"] + b["tol_minus"]) / 2
            tp = (hpin["tol_plus"] + hpin["tol_minus"]) / 2
            play = (b["nominal"] - hpin["nominal"]) / 2 + (tb + tp) / 2
            cs.append({"label": "hinge pin radial play", "characteristic": f"{b['id']}+{hpin['id']}", "kind": "hinge_play", "part_no": b["part_no"],
                       "nominal": 0.0, "tol": play, "sensitivity": -1.0, "rule_ids": b["rule_ids"][:1] + hpin["rule_ids"][:1]})
        add("hinge_gap", f"Hinge gap control surface {g['part_no']} to the wing", [{**_contrib(g, 1.0, "designed hinge gap"), "tol": 0.0}] + cs,
            g["location_mm"], sorted({g["part_no"]} | {x["part_no"] for x in cs if x["part_no"]}))
    # --- servo arm slot
    for c in chars:
        if c["kind"] == "servo_arm_slot_width" and c.get("tol_plus") is not None:
            r = q.stack("servo_arm_slot")
            w = (r.assumed_mating_width_mm if r and r.assumed_mating_width_mm else 3.0)
            add("servo_arm_slot", f"Servo pushrod / clevis in the arm slot of {c['part_no']} (side clearance)",
                [_contrib(c, 1.0, "slot width"), _fixed(f"assumed link width {w:g} mm", w, r.rule_id if r else "QLT-STK-ARM", -1.0)], c["location_mm"], [c["part_no"]])
    # --- hatch cover fit and snap engagement
    for c in chars:
        if c["kind"] == "hatch_cover_outline" and c.get("tol_plus") is not None:
            ax = "X" if "along X" in c["name"] else "Y"
            op = _first(chars, "hatch_opening", lambda x: x["part_no"] == c["part_no"] and f"along {ax}" in x["name"])
            if op is None:
                continue
            add("hatch_cover_fit", f"Hatch cover {c['part_no']} in its opening along {ax} (total clearance)", [_contrib(op, 1.0, f"opening along {ax}"),
                _contrib(c, -1.0, f"cover outline along {ax}")], c["location_mm"], [c["part_no"]])
            barb = _first(chars, "snap_barb_protrusion", lambda x: x["part_no"] == c["part_no"])
            if barb is not None and ax == "Y":
                add("snap_engagement", f"Snap barb engagement of {c['part_no']} (protrusion - side clearance)", [_contrib(barb, 1.0, "barb protrusion"),
                    _contrib(op, -0.5, "opening along Y (x 0.5)"), _contrib(c, 0.5, "cover outline along Y (x 0.5)")], barb["location_mm"], [c["part_no"]])
    # --- tongue in groove
    for t in chars:
        if t["kind"] == "tongue_width" and t.get("tol_plus") is not None:
            gr = _near(chars, "groove_width", t["location_mm"], 5.0)
            if gr is not None:
                add("tongue_groove_fit", f"Tongue of {t['part_no']} in the groove of {gr['part_no']} (clearance)", [_contrib(gr, 1.0, "groove width"),
                    _contrib(t, -1.0, "tongue width")], t["location_mm"], [t["part_no"], gr["part_no"]])
    for s in out:
        s.pop("_sig", None)
        fix = ""
        if s["status"] != "PASS":
            lo, hi = s["lower_limit"], s["upper_limit"]
            need = []
            both = lo is not None and hi is not None and (s["rss_margin_low"] or 0) < 0 and (s["rss_margin_high"] or 0) < 0
            if both:
                need.append(f"the RSS spread {s['rss_max'] - s['rss_min']:.3f} mm is wider than the limit window {hi - lo:g} mm, so moving the nominal "
                            "cannot fix it")
            elif lo is not None and (s["rss_margin_low"] or 0) < 0:
                need.append(f"raise the nominal by >= {-s['rss_margin_low']:.3f} mm (RSS) / {-(s['wc_margin_low'] or 0):.3f} mm (worst case)")
            elif hi is not None and (s["rss_margin_high"] or 0) < 0:
                need.append(f"lower the nominal by >= {-s['rss_margin_high']:.3f} mm (RSS)")
            fix = ("; ".join(need) + "; or " if need else "") + f"tighten the dominant tolerance(s): {', '.join(s['dominant'])}" + \
                  ("; WARN = acceptable only with a capable (Cpk), SPC-controlled process." if s["status"] == "WARN" else ".")
        lim_txt = f"limits {'-' if s['lower_limit'] is None else format(s['lower_limit'], 'g')} .. {'-' if s['upper_limit'] is None else format(s['upper_limit'], 'g')} mm"
        msg = (f"{s['name']}: nominal {s['nominal']:g} mm, worst case {s['wc_min']:g}..{s['wc_max']:g} mm, RSS "
               f"{s['rss_min']:g}..{s['rss_max']:g} mm; {lim_txt}. Dominant: {', '.join(s['dominant'])}."
               + (f" {len(s['instances'])} identical instances." if len(s["instances"]) > 1 else ""))
        s["message"], s["suggested_fix"] = msg, fix
        findings.append(_f(f"quality.stack.{s['id']}", s["status"], msg, s["rule_id"], s["instances"][0]["parts"][0] if s["instances"][0]["parts"] else None,
                           fix, s["instances"][0]["location_mm"]))
    for r in q.stack_ups:
        if r.id not in seen_ids:
            out.append({"id": r.id, "rule_id": r.rule_id, "rule_version": r.version, "description": r.description, "status": "NOT_APPLICABLE",
                        "message": f"No {r.id.replace('_', ' ')} interface in this {'design' if chars else 'model'} (or its features are not modelled).",
                        "instances": [], "contributors": [], "rule_ids": [r.rule_id]})
    order = {"FAIL": 0, "WARN": 1, "PASS": 2, "NOT_APPLICABLE": 3}
    out.sort(key=lambda s: (order[s["status"]], s["id"], s.get("name", "")))
    return out
