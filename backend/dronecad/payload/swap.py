"""Swap CG check: the aircraft's balance state + the user's payload interface and options -> CG, mass, verdicts at the lightest and
heaviest payload and at every named option (docs/PAYLOAD_SWAP.md). Pure and deterministic; never moves or changes anything.

Method (closed form, SI inside, mm / g in the result). Base state = the balance report WITHOUT the swap payload: total mass M0 and CG x0
(when the user's current payload is already a point mass, it is named in `replace_point_mass` and taken out first):
    M0 = M - m_r,   x0 = (M x - m_r x_r) / M0
A payload of mass m at the payload CG p = mount + cg_offset gives
    M(m) = M0 + m,   x(m) = (M0 x0 + m p) / (M0 + m)
x(m) is MONOTONE in m (it moves from x0 toward p), so the CG over the whole swap range lies between x(m_min) and x(m_max): the two end
cases decide whether the aircraft stays in the envelope; every named option is reported as well. The allowed payload mass interval at the
mount is the inverse: for a CG band [lo, hi]
    m (p - hi) <= M0 (hi - x0)      and      m (lo - p) <= M0 (x0 - lo),   m >= 0.
Battery travel / ballast reuse the point-mass travel of the balance module (BAL-TGT-001) and the same one-position logic as the variant
battery plan (VAR-BAL-001). Findings carry the rule ids BAL-CG-001 / BAL-MASS-001 / BAL-TGT-001, PIF-SWP-001 / PIF-BAL-001 / PIF-CMP-001,
CON-* (connector catalogue) and PBY-FLG-* (always-WARN flags: structure at mounts, vibration, thermal, EMI / ingress, aerodynamics).
Rule checks only: NOT a structural, thermal, EMI, vibration or airworthiness analysis.
"""
from __future__ import annotations

import hashlib
import json
import math

from dronecad.mass.balance import MassProperties, ResolvedTarget, point_mass_travel, PointMass
from dronecad.rules.cr_common import connector_footprint, is_number, require_rules

from .interface import PayloadError

DISCLAIMER = ("Rule checks only: closed-form CG and mass arithmetic on the entered masses and positions, compared with the configured CG envelope "
              "and optional design CG target. This is not a structural, thermal, EMI, vibration or airworthiness analysis. The payload interface "
              "is your own definition; rule values marked PLACEHOLDER are examples, not approved engineering data.")
ORDER = {"PASS": 0, "INFO": 1, "WARN": 2, "FAIL": 3}
FLAG_TOPICS = ("structure_at_mounts", "vibration", "thermal", "emi_ingress", "aerodynamic_fov")
EPS = 1e-9


def _r(v, n=2):
    return None if v is None else round(float(v), n)


def worst(statuses) -> str:
    out = "PASS"
    for s in statuses:
        if s in ORDER and ORDER[s] > ORDER[out]:
            out = s
    return out


def _f(check: str, status: str, message: str, rule_id: str | None, version=None, case: str | None = None, fix: str = "") -> dict:
    return {"check": check, "status": status, "message": message, "rule_id": rule_id, "rule_version": version, "case": case, "suggested_fix": fix}


def _interval(a1, b1, a2, b2):
    """m >= 0 with a1 m <= b1 and a2 m <= b2 -> (lo, hi or None) or None when infeasible (same closed form as the balance zone budget)."""
    lo, hi, tiny = 0.0, math.inf, 1e-12
    for a, b in ((a1, b1), (a2, b2)):
        if a > tiny:
            hi = min(hi, b / a)
        elif a < -tiny:
            lo = max(lo, b / a)
        elif b < -tiny:
            return None
    if lo > hi + tiny:
        return None
    return lo, (None if math.isinf(hi) else hi)


# ------------------------------------------------------------------ the balance state
def _state(bal: dict, replace: str | None) -> dict:
    for k in ("total_mass_g", "cg_mm", "envelope"):
        if bal.get(k) is None:
            raise PayloadError("SWAP_BALANCE_STATE_INVALID", f"The balance state has no '{k}'.", "Check the design balance first (Balance tab); the swap check reads its report.", 409)
    M, cg = float(bal["total_mass_g"]) / 1000.0, [float(v) for v in bal["cg_mm"]]
    pm_rows = bal.get("point_masses") or []
    rep = None
    if replace:
        rep = next((p for p in pm_rows if str(p.get("name", "")).strip().lower() == replace.strip().lower()), None)
        if rep is None:
            raise PayloadError("REPLACE_POINT_MASS_NOT_FOUND", f"replace_point_mass '{replace}' is not a point mass of this design.",
                               "Use the exact name from the Balance tab point masses (" + (", ".join(p["name"] for p in pm_rows) or "none entered") + "), or leave it empty to ADD the payload on top of the current balance.")
        mr = float(rep["mass_g"]) / 1000.0
        M0 = M - mr
        if M0 <= 1e-9:
            raise PayloadError("SWAP_BASE_MASS_INVALID", "Taking the replaced point mass out leaves no mass in the aircraft.", "Check the point mass name and the design.")
        pos = [float(rep["x_mm"]), float(rep["y_mm"]), float(rep["z_mm"])]
        cg0 = [(M * cg[k] - mr * pos[k]) / M0 for k in range(3)]
    else:
        M0, cg0 = M, cg
    return {"M": M, "cg": cg, "M0": M0, "cg0": cg0, "replaced": None if rep is None else {"name": rep["name"], "mass_g": float(rep["mass_g"]), "x_mm": float(rep["x_mm"])}}


def _bands(bal: dict) -> dict:
    env, mac, tgt = bal["envelope"], bal.get("mac"), bal.get("design_target")
    out = {"mac": mac, "env": env, "target": None, "target_error": None, "hard": None, "pass": None, "band": None, "band_name": None}
    if mac:
        le, L = float(mac["le_x_mm"]), float(mac["length_mm"])
        f, a, mg = env["forward_limit_pct_mac"], env["aft_limit_pct_mac"], env["warn_margin_pct_mac"]
        out["hard"] = (le + L * f / 100.0, le + L * a / 100.0)
        out["pass"] = (le + L * (f + mg) / 100.0, le + L * (a - mg) / 100.0)
    if tgt:
        if tgt.get("evaluable"):
            tol = float(tgt["tolerance"]["mm"])
            out["target"] = {"x_mm": float(tgt["target_x_mm"]), "tol_mm": tol, "fail_multiple": float(tgt["tolerance"]["fail_beyond_multiple_x"]),
                             "rule_id": tgt["rule_id"], "rule_version": tgt.get("rule_version")}
            out["band"] = (out["target"]["x_mm"] - tol, out["target"]["x_mm"] + tol)
            out["band_name"] = "design CG target tolerance band"
        else:
            out["target_error"] = tgt.get("error") or {"code": "DESIGN_TARGET_NOT_EVALUABLE", "message": "not evaluable"}
    if out["band"] is None and out["pass"] is not None:
        out["band"], out["band_name"] = out["pass"], "CG envelope inside the warn margin"
    return out


def _pct(mac, x):
    return None if not mac else (x - float(mac["le_x_mm"])) / float(mac["length_mm"]) * 100.0


# ------------------------------------------------------------------ connectors
def _rating(c):
    return float(c.current_rating_a) if c.rating_known else None


def _connectors(iface: dict, current_override: float | None, rs, require_footprints: bool, case: str | None) -> tuple[list[dict], list[dict]]:
    cf, pif = require_rules(rs, "connectors"), require_rules(rs, "payload_interfaces")
    cmp_ = pif.compatibility
    ac = iface.get("aircraft_connector_slots") or []
    rows, F = [], []
    for s in iface["connector_slots"]:
        c = cf.connector(s["connector_id"])
        if c is None:
            raise PayloadError("CONNECTOR_UNKNOWN", f"Connector '{s['connector_id']}' (slot {s['slot_id']}) is not in connectors.yaml.", "Use a catalogue id.")
        cur = s.get("current_a")
        if current_override is not None and s["role"] in ("power", "power_data"):
            cur = current_override
        same_role = [a for a in ac if a["role"] == s["role"]]
        match = next((a for a in same_role if a["connector_id"] == s["connector_id"]), None)
        row = {"slot_id": s["slot_id"], "connector_id": s["connector_id"], "role": s["role"], "connector_rule_id": c.rule_id, "current_a": cur,
               "rating_a": _rating(c), "aircraft_slot_id": None if match is None else match["slot_id"], "status": "PASS", "notes": []}
        stat = []
        if not ac:
            stat.append(("WARN", f"No aircraft connector slots are defined, so slot '{s['slot_id']}' ({s['connector_id']}) cannot be matched to the aircraft side.", pif.compatibility.rule_id,
                         "Enter the connectors the aircraft mount offers (aircraft_connector_slots)."))
        elif match is None:
            offered = ", ".join(f"{a['slot_id']}={a['connector_id']}" for a in same_role) or f"no '{s['role']}' slot"
            stat.append((cmp_.severity_on_mismatch if cmp_.match_connector_slots else "WARN",
                         f"Payload slot '{s['slot_id']}' needs connector {s['connector_id']} ({c.rule_id}) with role {s['role']}; the aircraft offers {offered}.",
                         cmp_.rule_id, "Use the same connector on both sides, or fit an adapter (not modelled)."))
        if s["blind_mate_required"] and not c.blind_mate:
            stat.append(("FAIL", f"Slot '{s['slot_id']}' needs a blind-mate connector but {s['connector_id']} ({c.rule_id}) is not blind-mate in the catalogue.", c.rule_id,
                         "Pick a blind-mate connector or drop the requirement."))
        if cur is not None and s["role"] in ("power", "power_data"):
            r = _rating(c)
            if match is not None and match["connector_id"] != s["connector_id"]:
                r = None
            if r is None:
                stat.append(("WARN", f"Slot '{s['slot_id']}': {cur:g} A is entered but the current rating of {s['connector_id']} ({c.rule_id}) is not known (PLACEHOLDER); it is not checked.", c.rule_id,
                             "Read the datasheet or measure, and enter the rating in connectors.yaml."))
            elif cur > r + EPS:
                stat.append(("FAIL", f"Slot '{s['slot_id']}': {cur:g} A exceeds the catalogue rating {r:g} A of {s['connector_id']} ({c.rule_id}).", c.rule_id,
                             "Use a connector with a higher rating, split the load over more contacts, or lower the payload current."))
            elif c.rating_conflict:
                stat.append(("WARN", f"Slot '{s['slot_id']}': {cur:g} A is within the lower published rating {r:g} A of {s['connector_id']} ({c.rule_id}), but the sources disagree on that rating (rating_conflict).", c.rule_id,
                             "Read the datasheet for the exact part number before relying on the rating."))
            else:
                row["notes"].append(f"{cur:g} A <= {r:g} A catalogue rating (not derated: derating is not analysed)")
        elif cur is None and s["role"] in ("power", "power_data"):
            row["notes"].append("no payload current entered: the connector rating is not checked")
        row["status"] = worst(x[0] for x in stat)
        for st_, msg, rid, fix in stat:
            F.append(_f("connector_compat", st_, msg, rid, None, case, fix))
        rows.append(row)
    for cid in sorted({s["connector_id"] for s in iface["connector_slots"]} | {a["connector_id"] for a in ac}):
        c = cf.connector(cid)
        if c is None:
            raise PayloadError("CONNECTOR_UNKNOWN", f"Aircraft connector '{cid}' is not in connectors.yaml.", "Use a catalogue id.")
        if not c.footprint_known:
            if require_footprints:
                connector_footprint(rs, cid)        # raises CONNECTOR_FOOTPRINT_MISSING (409): a footprint is never guessed
            F.append(_f("connector_footprint", "WARN", f"Connector {cid} ({c.rule_id}) has no measured housing size, so clearance and cut-out around it are not checked.",
                        c.rule_id, None, case, "Measure the part and enter housing_mm / panel_cutout_mm in connectors.yaml (or request the check with require_footprints to refuse instead)."))
    return rows, F


# ------------------------------------------------------------------ envelope fit
def _fit(env_mm, bay, tol):
    return all(env_mm[k] <= bay[k] + tol + EPS for k in ("length_mm", "width_mm", "height_mm"))


def _vol(d):
    return d["length_mm"] * d["width_mm"] * d["height_mm"]


# ------------------------------------------------------------------ the check
def swap_check(balance: dict, interface: dict, options: list[dict], rs, *, require_footprints: bool = False, battery_point_mass: str | None = None) -> dict:
    """balance: the design balance report dict (mass.balance.balance_report). interface / options: normalised (interface.parse_*).
    rs: rule set with payload_interfaces, payload_bays and connectors (CrRuleError 409 when one is missing). Returns the report dict."""
    pif, pby = require_rules(rs, "payload_interfaces"), require_rules(rs, "payload_bays")
    require_rules(rs, "connectors")
    swp, bal_rule = pif.swap, pif.ballast
    S = _state(balance, interface.get("replace_point_mass"))
    B = _bands(balance)
    env = balance["envelope"]
    mac = balance.get("mac")
    sev = env.get("severity_on_fail", "FAIL")
    lat_lim = env.get("max_lateral_offset_mm")
    M0, cg0 = S["M0"], S["cg0"]
    mount, off0 = interface["mount_position_mm"], interface["cg_offset_mm"]
    m_lo, m_hi = interface["mass_range_kg"]
    bay = interface.get("bay_envelope_mm")
    keep = interface.get("keepout_mm")
    tol_env = swp.envelope_tolerance_mm
    findings: list[dict] = []

    cases = [{"key": "min", "name": "Lightest payload", "mass_kg": m_lo, "off": off0, "env": keep, "current": None, "kind": "min"},
             {"key": "max", "name": "Heaviest payload", "mass_kg": m_hi, "off": off0, "env": keep, "current": None, "kind": "max"}]
    for o in options:
        cases.append({"key": "opt:" + o["name"], "name": o["name"], "mass_kg": o["mass_kg"], "off": o["cg_offset_mm"] or off0,
                      "env": o["envelope_mm"] or keep, "current": o["current_a"], "kind": "option"})
    loads = set(swp.loads_checked)
    cases = [c for c in cases if (c["kind"] == "min" and "min" in loads) or (c["kind"] == "max" and "max" in loads) or (c["kind"] == "option" and "named_candidates" in loads)]

    # battery for travel / ballast
    pms = balance.get("point_masses") or []
    cand = [p for p in pms if not S["replaced"] or p["name"] != S["replaced"]["name"]]
    batt = None
    if battery_point_mass or interface.get("battery_point_mass"):
        want = (battery_point_mass or interface["battery_point_mass"]).strip().lower()
        batt = next((p for p in cand if p["name"].strip().lower() == want), None)
        if batt is None:
            raise PayloadError("BATTERY_POINT_MASS_NOT_FOUND", f"battery point mass '{want}' is not among the design's point masses.", "Use the exact name from the Balance tab, or leave it empty to auto-detect a point mass named like 'battery'.")
    else:
        batt = next((p for p in cand if "batt" in p["name"].lower()), None)

    xp_for = lambda c: mount[0] + c["off"][0]
    for c in cases:
        m = c["mass_kg"]
        p = [mount[k] + c["off"][k] for k in range(3)]
        Mt = M0 + m
        cg = [(M0 * cg0[k] + m * p[k]) / Mt for k in range(3)]
        c.update(p=p, Mt=Mt, cg=cg, pct=_pct(mac, cg[0]), checks={}, F=[])
        key = c["name"]
        # --- CG envelope (BAL-CG-001), same bands as the balance module
        if mac is None:
            c["checks"]["cg_envelope"] = ("WARN", env["rule_id"])
            c["F"].append(_f("cg_envelope", "WARN", f"CG at x {cg[0]:.1f} mm cannot be checked in % MAC: {balance.get('no_mac_reason') or 'no wing reference'}.", env["rule_id"], env.get("rule_version"), key,
                             "Check the swap on a wing design or a wing + fuselage assembly."))
        else:
            pct, lo, hi, mg = c["pct"], env["forward_limit_pct_mac"], env["aft_limit_pct_mac"], env["warn_margin_pct_mac"]
            where = f"CG at {pct:.1f}% MAC (x {cg[0]:.1f} mm), allowed {lo:g}-{hi:g}% MAC"
            if pct < lo - EPS or pct > hi + EPS:
                st = sev if env.get("check_enabled", True) else "WARN"
                side = f"{lo - pct:.1f}% MAC forward of the forward limit" if pct < lo else f"{pct - hi:.1f}% MAC aft of the aft limit"
                msg = f"{where}: {side}."
            elif pct < lo + mg - EPS or pct > hi - mg + EPS:
                st, msg = "WARN", f"{where}: inside, but within the {mg:g}% MAC warn margin of the {'forward' if pct < lo + mg else 'aft'} limit."
            else:
                st, msg = "PASS", f"{where}: inside the envelope."
            c["checks"]["cg_envelope"] = (st, env["rule_id"])
            c["F"].append(_f("cg_envelope", st, msg, env["rule_id"], env.get("rule_version"), key, "" if st == "PASS" else "See the battery travel / ballast suggestion for this case."))
        if lat_lim is not None:
            st = "PASS" if abs(cg[1]) <= lat_lim + EPS else sev
            c["checks"]["cg_lateral"] = (st, env["rule_id"])
            c["F"].append(_f("cg_lateral", st, f"CG {abs(cg[1]):.1f} mm from the centre plane; allowed {lat_lim:g} mm.", env["rule_id"], env.get("rule_version"), key,
                             "" if st == "PASS" else "Mount the payload nearer Y = 0 or balance it left and right."))
        # --- design CG target (BAL-TGT-001)
        if B["target"]:
            t = B["target"]
            err = cg[0] - t["x_mm"]
            if abs(err) <= t["tol_mm"] + EPS:
                st = "PASS"
            elif abs(err) <= t["fail_multiple"] * t["tol_mm"] + EPS:
                st = "WARN"
            else:
                st = "FAIL"
            c["checks"]["design_target"] = (st, t["rule_id"])
            c["F"].append(_f("design_target", st, f"CG x {cg[0]:.1f} mm is {abs(err):.1f} mm {'aft of' if err > 0 else 'forward of'} the design CG target x {t['x_mm']:.1f} mm; tolerance +/- {t['tol_mm']:.1f} mm "
                                                  f"(FAIL beyond {t['fail_multiple']:g}x).", t["rule_id"], t["rule_version"], key, "" if st == "PASS" else "See the battery travel / ballast suggestion for this case."))
        # --- all-up mass (BAL-MASS-001)
        g = Mt * 1000.0
        lim, wm = env["max_total_mass_g"], env["mass_warn_margin_pct"]
        if g > lim + EPS:
            st, msg = sev, f"All-up mass {g:.1f} g exceeds the maximum {lim:g} g by {g - lim:.1f} g."
        elif g > lim * (1 - wm / 100.0) + EPS:
            st, msg = "WARN", f"All-up mass {g:.1f} g is within {wm:g}% of the maximum {lim:g} g."
        else:
            st, msg = "PASS", f"All-up mass {g:.1f} g <= maximum {lim:g} g."
        c["checks"]["mass"] = (st, env["mass_rule_id"])
        c["headroom_g"] = lim - g
        c["F"].append(_f("mass", st, msg, env["mass_rule_id"], env.get("mass_rule_version"), key, "" if st == "PASS" else "Choose a lighter payload or reduce other mass."))
        # --- interface mass range (the user's own limit; PIF-SWP-001 check_mass_limit)
        if swp.check_mass_limit:
            ok = m_lo - EPS <= m <= m_hi + EPS
            c["checks"]["mass_limit"] = ("PASS" if ok else "FAIL", swp.rule_id)
            c["F"].append(_f("mass_limit", "PASS" if ok else "FAIL", f"Payload {m * 1000:.0f} g {'is inside' if ok else 'is outside'} the interface mass range {m_lo * 1000:.0f}-{m_hi * 1000:.0f} g.",
                             swp.rule_id, swp.version, key, "" if ok else "Raise the interface mass range (your own limit) or choose another payload."))
        # --- keep-out envelope against the bay
        e = c["env"]
        if swp.check_bay_fit_largest_envelope or c["kind"] == "option":
            if bay is None or e is None:
                c["checks"]["bay_fit"] = ("WARN", swp.rule_id)
                c["F"].append(_f("bay_fit", "WARN", "Bay fit not checked: " + ("no bay envelope entered" if bay is None else "no envelope for this payload (keep-out or option envelope)") + ".", swp.rule_id, swp.version, key,
                                 "Enter bay_envelope_mm and the payload keep-out / option envelope to check the fit."))
            else:
                ok = _fit(e, bay, tol_env)
                c["checks"]["bay_fit"] = ("PASS" if ok else "FAIL", swp.rule_id)
                c["F"].append(_f("bay_fit", "PASS" if ok else "FAIL",
                                 f"Envelope {e['length_mm']:g} x {e['width_mm']:g} x {e['height_mm']:g} mm {'fits' if ok else 'does not fit'} the bay {bay['length_mm']:g} x {bay['width_mm']:g} x {bay['height_mm']:g} mm"
                                 f" (tolerance {tol_env:g} mm, no rotation).", swp.rule_id, swp.version, key, "" if ok else "Enlarge the bay, or use a smaller payload / envelope."))
        # --- connectors
        rows, cf_ = _connectors(interface, c["current"], rs, require_footprints, key)
        c["connectors"] = rows
        st = worst(r["status"] for r in rows)
        c["checks"]["connector_compat"] = (st, pif.compatibility.rule_id)
        c["F"] += [x for x in cf_ if x["check"] == "connector_compat"]
        if c is cases[0]:
            findings += [x for x in cf_ if x["check"] == "connector_footprint"]

    # --- largest envelope (PIF-SWP-001): reported even when an option has none
    envs = [(c["name"], c["env"]) for c in cases if c["env"]]
    largest = max(envs, key=lambda t: _vol(t[1])) if envs else None

    # --- interface compatibility with the template it started from (PIF-CMP-001)
    iface_checks = []
    cmp_ = pif.compatibility
    tpl = pif.interface(interface["from_template"]) if interface.get("from_template") else None
    if tpl is not None and cmp_.match_mounting_pattern:
        mp, tp = interface["mounting_pattern"], tpl.mounting_pattern
        diffs = []
        if mp["kind"] != tp.kind:
            diffs.append(f"kind {mp['kind']} vs {tp.kind}")
        for k in ("plate_length_mm", "plate_width_mm"):
            if k in mp and abs(mp[k] - getattr(tp, k)) > cmp_.pattern_position_tolerance_mm + EPS:
                diffs.append(f"{k} {mp[k]:g} vs {getattr(tp, k):g}")
        if "holes" in mp:
            a, b = sorted((h["u_mm"], h["v_mm"]) for h in mp["holes"]), sorted((h.u_mm, h.v_mm) for h in tp.holes)
            if len(a) != len(b) or any(abs(x[0] - y[0]) > cmp_.pattern_position_tolerance_mm + EPS or abs(x[1] - y[1]) > cmp_.pattern_position_tolerance_mm + EPS for x, y in zip(a, b)):
                diffs.append(f"hole pattern ({len(a)} holes vs {len(b)}, tolerance {cmp_.pattern_position_tolerance_mm:g} mm)")
        st = cmp_.severity_on_mismatch if diffs else "PASS"
        iface_checks.append(_f("interface_compat", st, ("Mounting pattern differs from template " + tpl.id + ": " + "; ".join(diffs) + ".") if diffs else f"Mounting pattern matches template {tpl.id} within {cmp_.pattern_position_tolerance_mm:g} mm.",
                               cmp_.rule_id, cmp_.version, None, "" if not diffs else "Correct the pattern or drop from_template (your own definition stays valid)."))
    elif tpl is None:
        iface_checks.append(_f("interface_compat", "PASS", "Your own interface definition (no template): the mounting pattern kind is enabled in PIF-DEF-001.", pif.definition.rule_id, pif.definition.version, None, ""))
    findings += iface_checks

    # --- range over the swap interval (end cases decide: x(m) is monotone)
    ends = [c for c in cases if c["kind"] in ("min", "max")]
    rng = None
    if len(ends) == 2:
        a, b = ends
        x_lo, x_hi = min(a["cg"][0], b["cg"][0]), max(a["cg"][0], b["cg"][0])
        shift = b["cg"][0] - a["cg"][0]
        in_env = None if B["hard"] is None else (x_lo >= B["hard"][0] - EPS and x_hi <= B["hard"][1] + EPS)
        in_pass = None if B["pass"] is None else (x_lo >= B["pass"][0] - EPS and x_hi <= B["pass"][1] + EPS)
        in_band = None if B["target"] is None else (x_lo >= B["band"][0] - EPS and x_hi <= B["band"][1] + EPS)
        rng = {"cg_x_min_mm": _r(x_lo), "cg_x_max_mm": _r(x_hi), "shift_mm": _r(shift),
               "shift_pct_mac": None if mac is None else _r(shift / float(mac["length_mm"]) * 100.0),
               "cg_pct_mac_min": None if mac is None else _r(_pct(mac, x_lo)), "cg_pct_mac_max": None if mac is None else _r(_pct(mac, x_hi)),
               "stays_in_envelope": in_env, "stays_inside_warn_margin": in_pass, "stays_in_target_band": in_band,
               "monotone_note": "The CG moves monotonically with payload mass at a fixed mount, so the minimum and maximum payload bound the CG for every mass in between."}
        findings.append(_f("range", "PASS" if in_env else ("FAIL" if in_env is False else "WARN"),
                           ("The CG stays inside the envelope across the whole swap range" if in_env else
                            "The CG leaves the envelope somewhere in the swap range" if in_env is False else "The envelope cannot be evaluated (no wing MAC)")
                           + f": x {x_lo:.1f} to {x_hi:.1f} mm, a shift of {abs(shift):.1f} mm" + ("" if mac is None else f" ({abs(shift) / float(mac['length_mm']) * 100.0:.2f}% MAC)") + ".",
                           env["rule_id"], env.get("rule_version"), None, "" if in_env else "See the allowed payload mass interval and the battery travel."))

    # --- allowed payload mass at the mount (inverse of the CG formula)
    p_ref = xp_for({"off": off0})
    allowed = {"mount_x_mm": _r(p_ref), "note": "x-axis arithmetic at the interface payload CG (mount + cg_offset); everything else fixed", "per_band": []}
    lim_g = env["max_total_mass_g"]
    cap = max((lim_g / 1000.0 - M0), 0.0)
    allowed["mass_limit_max_payload_g"] = _r(cap * 1000.0)
    for nm, band, rid in (("CG envelope (hard limits)", B["hard"], env["rule_id"]), ("CG envelope inside the warn margin", B["pass"], env["rule_id"]),
                          ("design CG target band", B["band"] if B["target"] else None, B["target"]["rule_id"] if B["target"] else None)):
        if band is None:
            continue
        lo, hi = band
        iv = _interval(p_ref - hi, M0 * (hi - cg0[0]), lo - p_ref, M0 * (cg0[0] - lo))
        row = {"name": nm, "rule_id": rid, "band_x_mm": [_r(lo), _r(hi)], "feasible": iv is not None, "min_g": None, "max_g": None, "unbounded": False, "covers_swap_range": None}
        if iv is not None:
            row["min_g"] = _r(iv[0] * 1000.0)
            if iv[1] is None:
                row["unbounded"] = True
            else:
                row["max_g"] = _r(iv[1] * 1000.0)
            top = cap if iv[1] is None else min(iv[1], cap)
            row["max_g_within_mass_limit"] = _r(top * 1000.0)
            row["covers_swap_range"] = iv[0] <= m_lo + EPS and m_hi <= top + EPS
        allowed["per_band"].append(row)
    if B["target_error"]:
        findings.append(_f("design_target", "WARN", f"The design CG target cannot be evaluated: {B['target_error'].get('message', '')}", "BAL-TGT-001", None, None, B["target_error"].get("hint", "")))

    # --- battery tray travel / ballast to compensate (suggestions only)
    tray = {"status": "NOT_RUN", "battery": None, "rule_id": pby.tray.rule_id, "per_case": [], "note": "Suggestion only: nothing is moved or saved. Check the battery fits at the position before changing the point mass."}
    ballast = {"status": "NOT_RUN", "rule_id": bal_rule.rule_id, "per_case": []}
    band = B["band"]
    if band is not None and cases:
        centre, half = (band[0] + band[1]) / 2.0, (band[1] - band[0]) / 2.0
        rt = ResolvedTarget("x_mm", centre / 1000.0, half / 1000.0, half, "swap check band", 1.0, B["target"]["rule_id"] if B["target"] else env["rule_id"], 1)
        if batt is not None:
            tray["battery"] = {"name": batt["name"], "mass_g": batt["mass_g"], "x_mm": batt["x_mm"]}
            xs = []
            for c in cases:
                props = MassProperties(c["Mt"], tuple(v / 1000.0 for v in c["cg"]), 0, 0, 0, 0, 0, 0)
                row = point_mass_travel(props, rt, [PointMass(batt["name"], batt["mass_g"] / 1000.0, (batt["x_mm"] / 1000.0, 0.0, 0.0))], (-1e6, 1e6))[0]
                lo_x, hi_x = row["min_x_mm"], row["max_x_mm"]
                inside = band[0] - EPS <= c["cg"][0] <= band[1] + EPS
                need = batt["x_mm"] if inside else min(max(batt["x_mm"], lo_x), hi_x)
                c["tray"] = {"window_mm": [lo_x, hi_x], "needed_x_mm": _r(need), "move_mm": _r(need - batt["x_mm"]), "compensation_needed": not inside}
                tray["per_case"].append({"case": c["name"], **c["tray"]})
                xs.append((c, lo_x, hi_x, need))
            los, his = max(x[1] for x in xs), min(x[2] for x in xs)
            needing = [x for x in xs if x[0]["tray"]["compensation_needed"]]
            if not needing:
                travel, common = 0.0, None
            elif los <= his:
                common = min(max(batt["x_mm"], los), his)
                travel = 0.0
            else:
                common = None
                nd = [x[3] for x in xs]
                travel = max(nd) - min(nd)
            lim_mm = interface.get("tray_travel_limit_mm")
            lim_src = "interface tray_travel_limit_mm" if lim_mm is not None else f"{pby.tray.rule_id} max_tray_travel_mm"
            lim_mm = pby.tray.max_tray_travel_mm if lim_mm is None else lim_mm
            tray.update(status="PASS", travel_needed_mm=_r(travel), common_battery_x_mm=_r(common) if common is not None else None, travel_limit_mm=lim_mm, travel_limit_source=lim_src,
                        band=B["band_name"], text="")
            if not needing:
                tray["text"] = "No battery movement is needed: the CG stays inside the band at every payload."
            elif common is not None:
                tray["text"] = f"One battery position balances every payload: x {common:.1f} mm (move {common - batt['x_mm']:+.1f} mm); no tray travel needed."
            else:
                tray["text"] = f"No single battery position balances every payload: an adjustable tray needs {travel:.1f} mm of travel (limit {lim_mm:g} mm, {lim_src})."
            st = "PASS"
            if needing and travel > lim_mm + EPS:
                st = "WARN"
            if needing and not bal_rule.tray_may_move and (travel > EPS or (common is not None and abs(common - batt["x_mm"]) > EPS)):
                st = "WARN"
                tray["text"] += f" The policy {bal_rule.rule_id} says the tray may not move."
            tray["status"] = st
            findings.append(_f("battery_travel", st, tray["text"], pby.tray.rule_id, pby.tray.version, None, "" if st == "PASS" else "Reduce the payload mass spread, use ballast, or enlarge the tray travel."))
        else:
            tray["text"] = "No battery point mass found (name one 'battery' or pass battery_point_mass): tray travel cannot be computed."
            findings.append(_f("battery_travel", "WARN", tray["text"], pby.tray.rule_id, pby.tray.version, None, "Enter the battery as a point mass in the Balance tab."))
        # ballast: minimum mass at one arm that brings the CG to the nearest band edge
        arm = interface.get("ballast_arm_x_mm")
        arm_src = "interface ballast_arm_x_mm"
        if arm is None and batt is not None and "on_tray" in bal_rule.ballast_positions:
            arm, arm_src = batt["x_mm"], "battery position (on_tray)"
        if arm is None:
            ballast["text"] = "No ballast arm: enter ballast_arm_x_mm, or define a battery point mass (on_tray)."
        elif not bal_rule.allow_ballast:
            ballast.update(status="PASS", text=f"Ballast is not allowed by {bal_rule.rule_id}.")
        else:
            ballast.update(status="PASS", arm_x_mm=_r(arm), arm_source=arm_src, max_ballast_g=bal_rule.max_ballast_g, text="")
            for c in cases:
                x1, M1 = c["cg"][0], c["Mt"]
                row = {"case": c["name"], "needed": False, "mass_g": 0.0, "possible": True, "within_max_ballast": True, "new_total_mass_g": _r(M1 * 1000.0), "exceeds_mass_limit": False}
                if x1 > band[1] + EPS or x1 < band[0] - EPS:
                    xe = band[1] if x1 > band[1] else band[0]
                    row["needed"] = True
                    den = arm - xe
                    b = M1 * (xe - x1) / den if abs(den) > EPS else -1.0
                    if b <= 0:
                        row.update(possible=False, mass_g=None, note=f"Ballast at x {arm:.1f} mm cannot move the CG {'forward' if x1 > xe else 'aft'}: it must sit {'forward' if x1 > xe else 'aft'} of x {xe:.1f} mm.")
                    else:
                        row.update(mass_g=_r(b * 1000.0), within_max_ballast=b * 1000.0 <= bal_rule.max_ballast_g + EPS, new_total_mass_g=_r((M1 + b) * 1000.0),
                                   exceeds_mass_limit=(M1 + b) * 1000.0 > env["max_total_mass_g"] + EPS,
                                   note=f"{b * 1000:.1f} g at x {arm:.1f} mm brings the CG to x {xe:.1f} mm (band edge): b = M (x_edge - x_cg) / (arm - x_edge).")
                else:
                    row["note"] = "No ballast needed."
                ballast["per_case"].append(row)
                c["ballast"] = row
            bad = [r for r in ballast["per_case"] if r["needed"] and (not r["possible"] or not r["within_max_ballast"] or r["exceeds_mass_limit"])]
            ballast["text"] = ("Ballast: " + "; ".join(f"{r['case']}: " + (f"{r['mass_g']:.1f} g" if r["possible"] else "not possible at this arm") for r in ballast["per_case"] if r["needed"])
                               if any(r["needed"] for r in ballast["per_case"]) else "No ballast needed at any payload.")
            if bad:
                ballast["status"] = "WARN"
                ballast["text"] += f" Not workable for: {', '.join(r['case'] for r in bad)} (arm, {bal_rule.rule_id} max {bal_rule.max_ballast_g:g} g, or the mass limit)."
            findings.append(_f("ballast", ballast["status"], ballast["text"], bal_rule.rule_id, bal_rule.version, None, "" if ballast["status"] == "PASS" else "Move the battery, use another arm, or lighten the heavy payload."))

    # --- always-WARN flags (never PASS)
    flags = []
    for topic in FLAG_TOPICS:
        fl = pby.flag(topic)
        if fl is None:
            continue
        flags.append({"topic": topic, "rule_id": fl.rule_id, "rule_version": fl.version, "status": fl.status_emitted, "text": fl.text, "required_signoff_role": fl.required_signoff_role})
    for fl in flags:
        findings.append(_f("flag." + fl["topic"], fl["status"], fl["text"], fl["rule_id"], fl["rule_version"], None, "Engineer sign-off; not analysed by this software."))
    # class range (informational, a form default: not a rule)
    uc = interface["uav_class_mass_range_kg"]
    for c in cases:
        c["in_uav_class"] = uc[0] - EPS <= c["Mt"] <= uc[1] + EPS
    if largest:
        findings.append(_f("largest_envelope", "INFO", f"Largest payload envelope: {largest[0]} ({largest[1]['length_mm']:g} x {largest[1]['width_mm']:g} x {largest[1]['height_mm']:g} mm).", swp.rule_id, swp.version, None, ""))

    # --- table and findings assembly
    table = []
    for c in cases:
        for f_ in c["F"]:
            findings.append(f_)
        v = worst(s for s, _ in c["checks"].values())
        c["verdict"] = v
        table.append({"case": c["name"], "kind": c["kind"], "mass_g": _r(c["mass_kg"] * 1000.0), "payload_cg_mm": [_r(x) for x in c["p"]], "total_mass_g": _r(c["Mt"] * 1000.0),
                      "cg_mm": [_r(x) for x in c["cg"]], "cg_pct_mac": None if c["pct"] is None else _r(c["pct"]), "shift_from_base_mm": _r(c["cg"][0] - cg0[0]),
                      "mass_headroom_g": _r(c["headroom_g"]), "in_uav_class_range": c["in_uav_class"],
                      "checks": {k: {"status": s, "rule_id": rid} for k, (s, rid) in c["checks"].items()}, "verdict": v,
                      "rule_ids": sorted({rid for _, rid in c["checks"].values() if rid}),
                      "tray": c.get("tray"), "ballast": c.get("ballast"), "connectors": c["connectors"]})
    required = {}
    for chk in swp.required_pass_checks:
        sts = ([s for c in cases for k, (s, _) in c["checks"].items() if k == chk] or ([x["status"] for x in iface_checks] if chk == "interface_compat" else []))
        required[chk] = worst(sts) if sts else "NOT_RUN"
    not_pass = sorted(k for k, v in required.items() if v != "PASS")
    comp = worst([f_["status"] for f_ in findings if not f_["check"].startswith("flag.")] + ["PASS"])
    if not_pass and comp == "PASS":
        comp = "WARN"
    findings.sort(key=lambda f_: (-ORDER.get(f_["status"], 0), f_["check"], f_["case"] or ""))
    canon = {"b": {"M": balance["total_mass_g"], "cg": balance["cg_mm"], "mac": mac, "env": env, "tgt": balance.get("design_target"), "pm": pms},
             "i": interface, "o": options, "fp": bool(require_footprints), "bp": battery_point_mass,
             "rules": {"swp": [swp.rule_id, swp.version], "bal": [bal_rule.rule_id, bal_rule.version], "cmp": [cmp_.rule_id, cmp_.version], "try": [pby.tray.rule_id, pby.tray.version]}}
    h = hashlib.sha256(json.dumps(canon, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
    return {"input_hash": h, "disclaimer": DISCLAIMER, "verdict": comp, "required_checks": required, "required_checks_not_pass": not_pass,
            "base": {"total_mass_g": _r(M0 * 1000.0), "cg_mm": [_r(x) for x in cg0], "cg_pct_mac": None if not mac else _r(_pct(mac, cg0[0])),
                     "balance_total_mass_g": _r(S["M"] * 1000.0), "balance_cg_mm": [_r(x) for x in S["cg"]], "replaced_point_mass": S["replaced"]},
            "mount": {"position_mm": mount, "cg_offset_mm": off0, "payload_cg_x_mm": _r(p_ref)},
            "envelope": {**{k: env.get(k) for k in ("rule_id", "rule_version", "forward_limit_pct_mac", "aft_limit_pct_mac", "warn_margin_pct_mac", "max_total_mass_g", "mass_rule_id", "max_lateral_offset_mm")},
                         "forward_x_mm": _r(B["hard"][0]) if B["hard"] else None, "aft_x_mm": _r(B["hard"][1]) if B["hard"] else None,
                         "warn_forward_x_mm": _r(B["pass"][0]) if B["pass"] else None, "warn_aft_x_mm": _r(B["pass"][1]) if B["pass"] else None},
            "design_target": None if not B["target"] else {"rule_id": B["target"]["rule_id"], "target_x_mm": _r(B["target"]["x_mm"]), "tolerance_mm": _r(B["target"]["tol_mm"]),
                                                             "band_x_mm": [_r(B["band"][0]), _r(B["band"][1])]},
            "mac": mac, "mass_range_kg": [m_lo, m_hi], "uav_class_mass_range_kg": uc,
            "range": rng, "allowed_payload_mass": allowed, "tray": tray, "ballast": ballast, "table": table, "findings": findings, "flags": flags,
            "checklist_open": len(flags), "largest_envelope": None if not largest else {"name": largest[0], "envelope_mm": largest[1]},
            "protocol_tag": interface.get("protocol_tag"), "bus_tag": interface.get("bus_tag"),
            "tags_note": "Protocol and bus tags are metadata only; nothing implements a protocol."}
