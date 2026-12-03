"""The bay check (WP-B1): the pure orchestrator behind POST /api/designs/{id}/bay/check and /api/uploads/{id}/bay/check.

`run_check(ctx, raw)` takes a `Context` (rule set, host space, other items, point masses, a balance function: everything read from a
stored design or assembly by app/bay_service.py) and the request body, and returns one JSON-able result:
envelope (with every contribution and its rule id), fit table, what no longer fits, CG before / after, tray travel, connector footprint,
harness, canopy opening, findings (each with a rule_id) and the always-WARN flag findings (PBY-FLG-*, CNP-FLG-*). Deterministic: no
randomness, no clock; identical inputs give identical bytes. Nothing is generated, moved or saved. Check-only for imported assemblies.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Callable

from dronecad.mass.balance import BalanceError, PointMass
from dronecad.rules.cr_common import is_number, require_canopy, require_payload_bays

from . import DISCLAIMER, BayError
from . import canopy as canopy_mod
from . import harness as harness_mod
from . import sizing, tray as tray_mod
from .clearance import FACES, FACE_LABEL, OtherItem, fit_box, r2, what_no_longer_fits

ALLOWED = {"component_id", "custom", "position_mm", "rotate_90", "swappable", "retention", "process", "mass_range_g", "connector_footprint_mm",
           "connector_check", "available_mm", "wall_mm", "harness", "canopy", "swap_candidates", "replace_point_mass"}
STATUS_ORDER = {"FAIL": 3, "WARN": 2, "PASS": 1, "INFO": 0}


@dataclass
class Context:
    rs: object
    host_kind: str                                     # fuselage | wing | assembly | box
    host: object | None                                # BoxHost | MeshHost | None
    others: list[OtherItem] = field(default_factory=list)
    point_masses: list[PointMass] = field(default_factory=list)
    balance: Callable[[list[PointMass]], dict] | None = None     # complete point-mass list -> balance report (raises BalanceError)
    installed: list[dict] = field(default_factory=list)          # installed battery / payload components: {component_id, type, display_name, label, rule_id}
    method: str | None = None                                    # design method (print, epp_moulded, ...)
    check_only: bool = False                                     # imported assembly
    notes: list[str] = field(default_factory=list)
    fingerprint: dict = field(default_factory=dict)              # what the host and the balance were built from (for the input hash)


def canonical(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def input_hash(request: dict, ctx: Context) -> str:
    return hashlib.sha256(canonical({"v": 1, "request": request, "ruleset": ctx.rs.ruleset_id, "context": ctx.fingerprint}).encode()).hexdigest()


# ------------------------------------------------------------------ request
def _vec3(v, what: str) -> list[float]:
    if not isinstance(v, (list, tuple)) or len(v) != 3 or any(isinstance(x, bool) or not is_number(x) or x != x for x in v):
        raise BayError("BAY_INPUT_INVALID", f"{what} must be [x, y, z] in millimetres.", "Three plain numbers, aircraft frame X aft, Y starboard, Z up.", 422)
    if any(abs(x) > 100_000 for x in v):
        raise BayError("BAY_INPUT_INVALID", f"{what} has a value beyond 100 m.", "Check the unit: positions are in millimetres.", 422)
    return [float(x) for x in v]


def parse_request(raw: dict, pb) -> dict:
    if not isinstance(raw, dict):
        raise BayError("BAY_INPUT_INVALID", "The request body must be an object.", "", 422)
    extra = sorted(set(raw) - ALLOWED)
    if extra:
        raise BayError("BAY_INPUT_INVALID", f"Unknown field(s): {', '.join(extra)}.", f"Allowed: {', '.join(sorted(ALLOWED))}.", 422)
    if bool(raw.get("component_id")) == bool(raw.get("custom")):
        raise BayError("BAY_INPUT_INVALID", "Give exactly one of component_id (a battery / payload component rule) or custom (a typed size).",
                       "Pick a preset, or type length, width, height, mass for a custom item.", 422)
    if "position_mm" not in raw:
        raise BayError("BAY_INPUT_INVALID", "position_mm is missing.", "Give the wanted centre of the pack as [x, y, z] mm in the aircraft frame.", 422)
    out: dict = {"component_id": raw.get("component_id") or None, "custom": raw.get("custom") or None, "position_mm": _vec3(raw["position_mm"], "position_mm"),
                 "rotate_90": bool(raw.get("rotate_90", False)), "swappable": raw.get("swappable"), "retention": raw.get("retention"),
                 "process": raw.get("process"), "connector_check": raw.get("connector_check") or "require", "replace_point_mass": raw.get("replace_point_mass") or None,
                 "swap_candidates": list(raw.get("swap_candidates") or [])}
    if out["swappable"] is not None and not isinstance(out["swappable"], bool):
        raise BayError("BAY_INPUT_INVALID", "swappable must be true or false.", "", 422)
    if out["connector_check"] not in ("require", "skip"):
        raise BayError("BAY_INPUT_INVALID", f"connector_check '{out['connector_check']}' is not valid.", "Use 'require' (refuse while the footprint is missing) or 'skip' (reported as not checked).", 422)
    out["mass_range_g"] = sizing.parse_range(raw["mass_range_g"], "mass_range_g") if raw.get("mass_range_g") is not None else None
    fp = raw.get("connector_footprint_mm")
    if fp is not None:
        if not isinstance(fp, (list, tuple)) or len(fp) != 3 or any(isinstance(x, bool) or not is_number(x) or x <= 0 or x > 500 for x in fp):
            raise BayError("BAY_INPUT_INVALID", "connector_footprint_mm must be [length, width, height] in mm, each > 0 and <= 500.",
                           "Length along the mating direction. Enter the measured housing of the mated connector.", 422)
        fp = [float(x) for x in fp]
    out["connector_footprint_mm"] = fp
    av = raw.get("available_mm")
    if av is not None:
        if not isinstance(av, dict) or set(av) != {"min", "max"}:
            raise BayError("BAY_INPUT_INVALID", "available_mm must be {min: [x, y, z], max: [x, y, z]} in mm.", "The free interior box you type in, instead of the design geometry.", 422)
        lo, hi = _vec3(av["min"], "available_mm.min"), _vec3(av["max"], "available_mm.max")
        if any(hi[k] <= lo[k] for k in range(3)):
            raise BayError("BAY_INPUT_INVALID", "available_mm.max must be greater than available_mm.min on every axis.", "", 422)
        out["available_mm"] = {"min": lo, "max": hi}
    else:
        out["available_mm"] = None
    w = raw.get("wall_mm")
    if w is not None and (isinstance(w, bool) or not is_number(w) or w < 0 or w > 200):
        raise BayError("BAY_INPUT_INVALID", "wall_mm must be a number between 0 and 200 (mm).", "Skin thickness used to shrink a solid host silhouette.", 422)
    out["wall_mm"] = None if w is None else float(w)
    h = raw.get("harness")
    if h is not None:
        if not isinstance(h, dict) or set(h) - {"to_mm", "wire_class"} or "to_mm" not in h:
            raise BayError("BAY_INPUT_INVALID", "harness must be {to_mm: [x, y, z], wire_class?}.", "to_mm is where the harness ends (power board / ESC), in the aircraft frame.", 422)
        h = {"to_mm": _vec3(h["to_mm"], "harness.to_mm"), "wire_class": h.get("wire_class")}
    out["harness"] = h
    c = raw.get("canopy")
    if c is not None:
        if not isinstance(c, dict) or set(c) - {"opening_length_mm", "opening_width_mm", "swap_direction"}:
            raise BayError("BAY_INPUT_INVALID", "canopy must be {opening_length_mm?, opening_width_mm?, swap_direction?}.", "Send {} to just report the required opening.", 422)
        for k in ("opening_length_mm", "opening_width_mm"):
            if c.get(k) is not None and (isinstance(c[k], bool) or not is_number(c[k]) or c[k] <= 0 or c[k] > 5000):
                raise BayError("BAY_INPUT_INVALID", f"canopy.{k} must be a number > 0 and <= 5000 (mm).", "", 422)
        if (c.get("opening_length_mm") is None) != (c.get("opening_width_mm") is None):
            raise BayError("BAY_INPUT_INVALID", "Give both canopy.opening_length_mm and canopy.opening_width_mm, or neither.", "", 422)
        c = {"opening_length_mm": c.get("opening_length_mm"), "opening_width_mm": c.get("opening_width_mm"), "swap_direction": c.get("swap_direction") or "top"}
    out["canopy"] = c
    if out["process"] is not None and out["process"] not in sizing.PROCESSES:
        raise BayError("BAY_INPUT_INVALID", f"process '{out['process']}' is not valid.", "Use none, print or epp.", 422)
    return out


# ------------------------------------------------------------------ findings
def _f(check: str, status: str, message: str, rule_id: str | None, version: int | None, fix: str = "", details: dict | None = None) -> dict:
    return {"check": check, "status": status, "rule_id": rule_id, "rule_version": version, "message": message, "suggested_fix": fix, "details": details or {}}


def _worst(findings: list[dict]) -> str:
    return max((f["status"] for f in findings), key=lambda s: STATUS_ORDER[s], default="PASS")


def _norm(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def double_count(ctx: Context, item: sizing.BayItem, pms: list[PointMass], replace: str | None) -> list[dict]:
    """Report (never remove) a battery / payload that is counted twice: an installed component AND a user point mass of the same role or
    name, or the checked item AND an existing point mass of the same role or name that is not being replaced."""
    mass_rule = getattr(getattr(ctx.rs.balance, "mass_limits", None), "rule_id", None) if ctx.rs.balance is not None else None
    ver = getattr(getattr(ctx.rs.balance, "mass_limits", None), "version", None) if ctx.rs.balance is not None else None
    rule = mass_rule or "BAL-MASS-001"
    out = []

    def matches(pm_name: str, role: str, names: list[str]) -> bool:
        n = _norm(pm_name)
        return role in n or any(x and (_norm(x) in n or n in _norm(x)) for x in names if len(_norm(x)) >= 3)

    for comp in ctx.installed:
        for pm in pms:
            if matches(pm.name, comp["type"], [comp.get("display_name", ""), comp.get("label", ""), comp.get("component_id", "")]):
                out.append(_f("bay.double_count", "WARN",
                              f"The installed {comp['type']} component '{comp.get('label') or comp['component_id']}' ({comp['rule_id']}) adds its mass through the part list, and the point mass "
                              f"'{pm.name}' ({pm.mass_kg * 1000:g} g) has the same role or name: the balance counts BOTH. Nothing was excluded.",
                              rule, ver, f"Delete the point mass '{pm.name}' (Balance tab) if it represents the installed component, or remove the component if the point mass is the real item.",
                              {"component_id": comp["component_id"], "component_rule_id": comp["rule_id"], "point_mass": pm.name, "excluded": None}))
    for pm in pms:
        if replace and pm.name == replace:
            continue
        if matches(pm.name, item.kind, [item.name, item.component_id or ""]):
            out.append(_f("bay.double_count", "WARN",
                          f"The point mass '{pm.name}' ({pm.mass_kg * 1000:g} g) has the same role or name as the checked {item.kind} '{item.name}': the CG after counts BOTH "
                          f"unless you name it in replace_point_mass. Nothing was excluded.",
                          rule, ver, f"Set replace_point_mass to '{pm.name}' to compare moving it to the new position, or delete it before adding the item.",
                          {"point_mass": pm.name, "checked_item": item.name, "excluded": None}))
    for comp in ctx.installed:
        if comp["type"] == item.kind:
            out.append(_f("bay.double_count", "WARN",
                          f"The design already has an installed {comp['type']} component '{comp.get('label') or comp['component_id']}' ({comp['rule_id']}); the checked {item.kind} "
                          f"'{item.name}' would be a second one (mass counted in addition). Nothing was excluded.", rule, ver,
                          "Remove the installed component first if the check is meant to replace it.", {"component_id": comp["component_id"], "excluded": None}))
    return out


def _pm_name(base: str, pms: list[PointMass]) -> str:
    used = {p.name.lower() for p in pms}
    n = f"Bay check: {base}"[:80]
    k = 2
    while n.lower() in used:
        n = f"Bay check: {base}"[:70] + f" ({k})"
        k += 1
    return n


def _bal(ctx: Context, pms: list[PointMass]) -> dict:
    try:
        return ctx.balance(pms)
    except BalanceError as e:
        raise BayError(e.code, e.message, e.hint, 409)


def _cg_summary(rep: dict) -> dict:
    dt = rep.get("design_target")
    return {"total_mass_g": rep["total_mass_g"], "cg_mm": rep["cg_mm"], "cg_pct_mac": rep["cg_pct_mac"],
            "design_target": None if not dt or not dt.get("evaluable") else {"target_x_mm": dt["target_x_mm"], "band_x_mm": dt["band_x_mm"], "error_mm": dt["error_mm"],
                                                                         "within_tolerance": dt["within_tolerance"], "verdict": dt["verdict"], "rule_id": dt["rule_id"]},
            "no_mac_reason": rep.get("no_mac_reason")}


def _cg_finding(rep: dict, label: str, which: str) -> list[dict]:
    keep = [f for f in rep["findings"] if f["check"] in ("balance.cg_envelope", "balance.design_target", "balance.design_target_envelope", "balance.cg_lateral")]
    nonpass_mass = [f for f in rep["findings"] if f["check"] == "balance.total_mass" and f["status"] != "PASS"]
    if not keep:
        return []
    top = max(keep, key=lambda f: STATUS_ORDER[f["status"]])
    msg = " ".join(f["message"] for f in keep if f["status"] != "PASS") or " ".join(f["message"] for f in keep[:1])
    out = [_f(f"bay.cg.{which}", top["status"], f"CG {which} ({label}): {msg}", top["rule_id"], top["rule_version"], top.get("suggested_fix", ""),
              {"case": label, "cg_mm": rep["cg_mm"], "cg_pct_mac": rep["cg_pct_mac"], "total_mass_g": rep["total_mass_g"]})]
    out += [_f(f"bay.mass.{which}", f["status"], f"All-up mass {which} ({label}): {f['message']}", f["rule_id"], f["rule_version"], f.get("suggested_fix", ""), {"case": label}) for f in nonpass_mass]
    return out


# ------------------------------------------------------------------ the check
def run_check(ctx: Context, raw: dict) -> dict:
    rs = ctx.rs
    pb = require_payload_bays(rs)
    req = parse_request(raw, pb)
    item = sizing.item_from_component(rs, req["component_id"]) if req["component_id"] else sizing.item_from_custom(req["custom"])
    if ctx.balance is None:
        raise BayError("BAY_CONTEXT_INVALID", "No balance function was given for this host.", "Internal error.", 500)
    findings: list[dict] = []
    swappable = req["swappable"] if req["swappable"] is not None else (pb.ui_defaults.batteries_swappable if item.kind == "battery" else False)
    process = req["process"] or ("print" if ctx.method == "print" else "epp" if ctx.method == "epp_moulded" else "none")
    pos = req["position_mm"]
    o = sizing.oriented(item, req["rotate_90"])

    # host / component rules
    if ctx.host_kind == "wing" and item.component_id and "wing" not in item.installable_in:
        findings.append(_f("bay.component_section", "WARN", f"Component '{item.component_id}' ({item.rule_id}) is installable in {', '.join(item.installable_in) or 'no section'} only; "
                           "the host is a wing. The check is reported, but the generators refuse this combination (COMPONENT_NOT_FOR_WING).", item.rule_id, item.rule_version,
                           "Use a fuselage host, or allow the wing in the component rule through the rule approval flow."))

    # connectors (refuses loudly while a footprint is missing)
    conns = sizing.resolve_connectors(rs, item, footprint_override=req["connector_footprint_mm"], check=req["connector_check"])
    con = pb.connector_zone
    if not item.connectors:
        findings.append(_f("bay.connector", "INFO", "No connector is selected for this item: the connector zone is sized from the PBY-CON-001 access zone only, with no housing size.",
                           con.rule_id, con.version, "Pick a connector id (power connector) so its footprint is checked."))
    for k in conns["connectors"]:
        if k["checked"]:
            fp = k["footprint"]["housing_mm"]
            vf = k["verified"]
            findings.append(_f("bay.connector", "PASS" if vf else "WARN", f"Connector '{k['id']}' ({k['rule_id'] or 'user input'}): housing {fp[0]:g} x {fp[1]:g} x {fp[2]:g} mm from {k['source']}"
                               + ("" if vf else "; NOT verified against a datasheet or measured sample."), k["rule_id"] or con.rule_id, None,
                               "" if vf else "Compare with the datasheet or measure the part and set verified: true through the rule approval flow.", {"connector": k["id"], "role": k["role"]}))
        else:
            findings.append(_f("bay.connector", "WARN", f"Connector '{k['id']}' ({k['role']}) was NOT checked: {k['source']}. Its housing and mate path are missing from the envelope.",
                               k["rule_id"] or con.rule_id, None, "Measure the connector and enter connector_footprint_mm, or set the footprint in connectors.yaml, then check again.",
                               {"connector": k["id"], "role": k["role"]}))
    if o["exit"] is not None and o["exit"].get("assumed"):
        findings.append(_f("bay.connector_exit", "WARN", "The connector exit of this typed item is ASSUMED (+x face, centre, 5 mm cable, 25 mm bend radius): "
                           "those values are defaults of this check, not user data.", con.rule_id, con.version, "Enter the connector exit face, offset, cable diameter and bend radius of the real pack."))
    if swappable:
        findings.append(_f("bay.hot_swap", "WARN", con.hot_swap_flag_text, con.rule_id, con.version, "Engineer sign-off on pre-charge / anti-spark choice and polarity keying."))
    if item.cell_format is not None:
        findings.append(_f("bay.swell", "INFO", f"Swell allowance {pb.swell.rule_id} ({'pouch' if item.cell_format == 'pouch' else 'cylindrical'} format) is added to the pack size; it is a flag-only "
                           "placeholder allowance, not a safety claim.", pb.swell.rule_id, pb.swell.version))

    # mass cases
    existing = list(ctx.point_masses)
    rep_names = {p.name for p in existing}
    if req["replace_point_mass"] and req["replace_point_mass"] not in rep_names:
        raise BayError("BAY_INPUT_INVALID", f"replace_point_mass '{req['replace_point_mass']}' is not a point mass of this design.", f"Point masses: {', '.join(sorted(rep_names)) or 'none'}.", 422)
    rng_src = None
    if item.kind == "payload" and swappable:
        if req["mass_range_g"] is not None:
            rng, rng_src = req["mass_range_g"], "request"
        elif item.mass_range_g is not None:
            rng, rng_src = item.mass_range_g, f"component {item.rule_id} payload.mass_min_g / mass_max_g"
        else:
            lo, hi = pb.ui_defaults.payload_mass_range_kg
            rng, rng_src = (lo * 1000.0, hi * 1000.0), "payload_bays.yaml ui_defaults (an editable default, NOT a rule)"
        cases = [("m_min", rng[0]), ("m_max", rng[1])]
    else:
        rng = None
        cases = [("nominal", item.mass_g)]
    pm_name = _pm_name(item.name, existing)
    base = [p for p in existing if p.name != req["replace_point_mass"]]
    centre = [pos[k] + o["cg_offset_mm"][k] for k in range(3)]
    pack_dims = sizing.swollen_dims(item, o["dims_mm"], pb)[0]
    box_m = tuple(v * 1e-3 for v in pack_dims)

    def after_report(m_g: float) -> dict:
        return _bal(ctx, base + [PointMass(pm_name, m_g * 1e-3, tuple(v * 1e-3 for v in centre), box_m)])

    try:
        before = _bal(ctx, existing)
    except BayError as e:
        if e.code != "NO_MASS":
            raise
        before = None                                   # nothing with a mass in the model yet: the CG after is the item (and point masses) alone
    findings += double_count(ctx, item, existing, req["replace_point_mass"])
    reps = {k: after_report(m) for k, m in cases}
    for k, m in cases:
        findings += _cg_finding(reps[k], f"{k} {m:g} g", "after")
    if before is not None:
        findings += _cg_finding(before, "as stored", "before")
    else:
        findings.append(_f("bay.cg.before", "WARN", "The model has no mass or centroid yet, so there is no CG before.", None, None, "Assign materials / add point masses."))

    # tray travel
    host = ctx.host
    xr = host.x_range if host is not None else (-1e6, 1e6)
    tcases = []
    for k, m in cases:
        w = tray_mod.case_window(reps[k], name=pm_name, mass_g=m, x0_mm=centre[0], extent_mm=xr)
        w["key"] = k
        tcases.append(w)
    tr = tray_mod.summary(pb.tray, tcases, centre[0])
    tr["swappable"] = swappable
    tr["basis_note"] = ("The tray travel needed is the span of the nearest in-tolerance X position of each mass case and the wanted position. A fixed pack has no tray: "
                        "the same number is how far the pack must be moved.")
    if tr["status"] == "NOT_RUN":
        findings.append(_f("bay.tray", "WARN", f"Tray travel not computed: {tr['reason']}.", pb.tray.rule_id, pb.tray.version,
                           "Set a design CG target on the project, or use a wing / wing + fuselage design with a wing MAC."))
    elif tr["status"] == "INFEASIBLE":
        findings.append(_f("bay.tray", "FAIL", f"No pack position inside the host X extent [{xr[0]:g}, {xr[1]:g}] mm keeps the CG in tolerance for case(s) {', '.join(tr['infeasible_cases'])}.",
                           tcases[0].get("band_rule_id") or pb.tray.rule_id, None, "Add ballast or move other masses; see the balance suggestion.", {"cases": tr["infeasible_cases"]}))
    else:
        t = tr["travel_needed_mm"]
        ok = tr["within_max_travel"]
        if t <= 1e-9:
            msg = f"The CG stays in tolerance at the wanted position for every mass case; no tray travel is needed ({tcases[0]['band_basis']})."
        else:
            msg = (f"Tray travel needed {t:g} mm (X {tr['range_x_mm'][0]:g} to {tr['range_x_mm'][1]:g} mm) to hold the CG in tolerance for {', '.join(c['key'] for c in tcases)}; "
                   f"PBY-TRY-001 allows {pb.tray.max_tray_travel_mm:g} mm ({tr['detent_positions_count']} detent positions at {pb.tray.detent_pitch_mm:g} mm pitch).")
        findings.append(_f("bay.tray", "PASS" if ok else "FAIL", msg if ok else msg + f" That is {t - pb.tray.max_tray_travel_mm:g} mm over the limit.", pb.tray.rule_id, pb.tray.version,
                           "" if ok else "Move the wanted position nearer the in-tolerance window, add ballast, or ask engineering about a longer tray.",
                           {"basis": tcases[0]["band_basis"], "band_rule_id": tcases[0]["band_rule_id"]}))

    # envelope + fit
    travel = None
    if swappable and tr["status"] == "OK" and tr["travel_needed_mm"] > 1e-9:
        travel = (tr["range_x_mm"][0], tr["range_x_mm"][1])
    env = sizing.required_envelope(rs, item, position_mm=pos, rotate_90=req["rotate_90"], swappable=swappable, retention=req["retention"], process=process,
                                   connectors=conns, travel_x_mm=travel)
    for n in env["notes"]:
        findings.append(_f("bay.retention", "WARN", n, pb.retention.rule_id, pb.retention.version, "Size the latch / screw hardware and add its envelope."))
    findings.append(_f("bay.envelope", "INFO", f"Required bay envelope {env['union_size_mm'][0]:g} x {env['union_size_mm'][1]:g} x {env['union_size_mm'][2]:g} mm (X x Y x Z) incl. "
                       f"clearances ({pb.clearance.rule_id}), retention ({env['retention']}, {pb.retention.rule_id}), process '{process}' and the connector zone ({con.rule_id})"
                       + (f", swept over {tr['travel_needed_mm']:g} mm of tray travel" if travel else "") + ".", pb.clearance.rule_id, pb.clearance.version))
    fit = _fit_section(ctx, env, req, findings, pb)

    # harness
    harness = None
    if req["harness"] is not None:
        if o["exit"] is None:
            raise BayError("BAY_INPUT_INVALID", "A harness estimate needs a connector exit on the item.", "Give custom.connector_exit or use a component with a connector exit.", 422)
        ax, sg = sizing.FACE_AXIS[o["exit"]["face"]]
        wire = harness_mod.wire_class(pb, req["harness"].get("wire_class"), "heavy" if item.kind == "battery" else "medium")
        ep = env["zone_info"]["exit_point_mm"] if env["zone_info"] else sizing._exit_world(o["exit"], env["pack_mm"], pos)[2]
        harness = harness_mod.estimate(pb, exit_axis=ax, exit_sign=sg, exit_point_mm=ep, dest_mm=req["harness"]["to_mm"], cable_diameter_mm=o["exit"]["cable_diameter_mm"],
                                       min_bend_radius_mm=o["exit"]["min_bend_radius_mm"], wire=wire, travel_mm=tr.get("travel_needed_mm") or 0.0 if swappable else 0.0)
        bad = []
        if not harness["within_max_run"]:
            bad.append(f"length {harness['length_mm']:g} mm exceeds the longest run {harness['max_run_mm']:g} mm")
        if harness["short_legs"]:
            bad.append("leg(s) too short for the bend radius " + ", ".join(f"{s['leg_axis']} {s['length_mm']:g} < {s['needs_mm']:g} mm" for s in harness["short_legs"]))
        st = "FAIL" if not harness["within_max_run"] else ("WARN" if bad else "PASS")
        findings.append(_f("bay.harness", st, f"Harness {harness['length_mm']:g} mm incl. {harness['slack_pct']:g} % slack and {harness['travel_added_mm']:g} mm tray travel "
                           f"(routed {harness['routed_mm']:g} mm, straight {harness['straight_line_mm']:g} mm), bend radius {harness['bend_radius_mm']:g} mm, "
                           f"wire mass {harness['wire_mass_g']:g} g ({wire.id}); not included in the CG." + (" Problem: " + "; ".join(bad) + "." if bad else ""),
                           pb.cable.rule_id, pb.cable.version, "Move the destination nearer, shorten the run, or allow a longer run through the rules." if bad else ""))
    else:
        findings.append(_f("bay.harness", "INFO", "No harness destination given: the harness length and wire mass were not estimated.", pb.cable.rule_id, pb.cable.version,
                           "Give harness.to_mm (where the harness ends, e.g. the power board)."))

    # canopy
    canopy = None
    if req["canopy"] is not None:
        cn = require_canopy(rs)
        cands = [item] + [_cand(rs, c) for c in req["swap_candidates"]]
        sizes = [sizing.swollen_dims(c, sizing.oriented(c, req["rotate_90"])["dims_mm"], pb)[0] for c in cands]
        largest = [max(s[k] for s in sizes) for k in range(3)]
        canopy = canopy_mod.required_opening(cn, largest_mm=largest, travel_mm=(tr.get("travel_needed_mm") or 0.0) if swappable else 0.0, direction=req["canopy"]["swap_direction"],
                                             opening={"length_mm": req["canopy"]["opening_length_mm"], "width_mm": req["canopy"]["opening_width_mm"]})
        canopy["candidates"] = [{"name": c.name, "swollen_size_mm": [r2(v) for v in s]} for c, s in zip(cands, sizes)]
        canopy["largest_basis"] = "element-wise maximum of the swollen sizes of the item and every swap candidate"
        rq = canopy["required_mm"]
        if canopy["status"] == "REPORT":
            findings.append(_f("bay.canopy", "INFO", f"Required canopy opening {rq[0]:g} x {rq[1]:g} mm ({'x'.join(canopy['plan_axes'])} plane, {canopy['direction']} swap, largest item "
                               f"{' x '.join(f'{v:g}' for v in canopy['largest_item_mm'])} mm).", cn.opening.rule_id, cn.opening.version, "Enter the proposed opening to check it."))
        else:
            sh = canopy["shortfall_mm"]
            findings.append(_f("bay.canopy", canopy["status"], (f"Opening {canopy['given_mm'][0]:g} x {canopy['given_mm'][1]:g} mm covers the required {rq[0]:g} x {rq[1]:g} mm." if canopy["status"] == "PASS" else
                               f"Opening {canopy['given_mm'][0]:g} x {canopy['given_mm'][1]:g} mm is too small for the required {rq[0]:g} x {rq[1]:g} mm: short by {sh[0]:g} mm in length and {sh[1]:g} mm in width."),
                               cn.opening.rule_id, cn.opening.version, "" if canopy["status"] == "PASS" else "Enlarge the opening (move the split line) or choose a smaller swap set or another swap direction."))
        findings.append(_f("bay.canopy_scope", "INFO", "Frames, the root joint, the connector zone, antenna keep-outs and the structure around the opening are not checked (no geometry in B1).",
                           cn.opening.rule_id, cn.opening.version))

    # flags (always emitted, never PASS)
    flags = [{"rule_id": f.rule_id, "rule_version": f.version, "topic": f.topic, "status": f.status_emitted, "text": f.text, "required_signoff_role": f.required_signoff_role,
              "file": "payload_bays"} for f in pb.flags]
    if req["canopy"] is not None:
        flags += [{"rule_id": f.rule_id, "rule_version": f.version, "topic": f.topic, "status": f.status_emitted, "text": f.text, "required_signoff_role": f.required_signoff_role,
                   "file": "canopy"} for f in require_canopy(rs).flags]
    flag_findings = [_f(f"flag.{x['topic']}", x["status"], x["text"], x["rule_id"], x["rule_version"], f"Sign-off role: {x['required_signoff_role']}.", {"flag": True}) for x in flags]

    findings.sort(key=lambda f: (-STATUS_ORDER[f["status"]], f["check"], f["rule_id"] or ""))
    geometry = _worst(findings)
    allf = findings + flag_findings
    counts = {s: sum(1 for f in allf if f["status"] == s) for s in ("PASS", "WARN", "FAIL", "INFO")}
    return {
        "disclaimer": DISCLAIMER, "ruleset_id": rs.ruleset_id, "placeholder_rules": "payload_bays.yaml" in getattr(rs, "placeholder_files", ()),
        "check_only": ctx.check_only, "host_kind": ctx.host_kind, "host": host.describe() if host is not None else None,
        "inputs": {**req, "swappable": swappable, "process": process, "mass_cases": [{"key": k, "mass_g": m} for k, m in cases], "mass_range_source": rng_src,
                   "cg_position_mm": [r2(v) for v in centre]},
        "item": {"name": item.name, "kind": item.kind, "component_id": item.component_id, "rule_id": item.rule_id, "user_defined": item.user_defined, "mass_g": item.mass_g,
                 "dims_mm": list(item.dims_mm), "cell_format": item.cell_format, "cg_offset_mm": list(item.cg_offset_mm)},
        "envelope": env, "fit": fit, "connectors": conns["connectors"], "cg": {
            "before": None if before is None else _cg_summary(before), "after": {k: _cg_summary(r) for k, r in reps.items()},
            "delta_x_mm": {k: (None if before is None else r2(reps[k]["cg_mm"][0] - before["cg_mm"][0])) for k in reps},
            "delta_pct_mac": {k: (None if before is None or reps[k]["cg_pct_mac"] is None or before["cg_pct_mac"] is None else r2(reps[k]["cg_pct_mac"] - before["cg_pct_mac"])) for k in reps},
            "item_point_mass": pm_name, "replaced_point_mass": req["replace_point_mass"],
            "note": "The checked item is added as a point mass at the pack centre plus its CG offset; point masses and parts of the design are unchanged. Harness mass is not included."},
        "tray": tr, "harness": harness, "canopy": canopy, "findings": findings, "flags": flag_findings,
        "counts": counts, "geometry_status": geometry, "overall": "FAIL" if geometry == "FAIL" else "WARN",
        "overall_note": "The overall result is never PASS: the checklist flags (structure, vibration, thermal, EMI / ingress, aerodynamics, fire containment, retention in flight) are always WARN or INFO.",
        "notes": list(ctx.notes),
    }


def _cand(rs, c) -> sizing.BayItem:
    if isinstance(c, str):
        return sizing.item_from_component(rs, c)
    if isinstance(c, dict) and c.get("component_id"):
        return sizing.item_from_component(rs, c["component_id"])
    if isinstance(c, dict):
        return sizing.item_from_custom(c)
    raise BayError("BAY_INPUT_INVALID", "swap_candidates entries must be a component id or a custom size object.", "", 422)


def _fit_section(ctx: Context, env: dict, req: dict, findings: list[dict], pb) -> dict:
    host = ctx.host
    if host is None:
        findings.append(_f("bay.fit", "WARN", "No host geometry or typed available space: the fit was not checked.", pb.clearance.rule_id, pb.clearance.version,
                           "Type the available interior box (available_mm) or use a design / assembly with geometry."))
        return {"status": "NOT_RUN", "rows": [], "no_longer_fits": [], "host": None}
    swept = env["swept"]
    rows, boxes = [], []
    pieces = [("body", "Pack body with clearances, retention and key", swept["body"] if swept else env["body"], pb.clearance.rule_id, pb.clearance.version)]
    if env["zone"]:
        pieces.append(("zone", "Connector access zone (hot-swap / mate path)", swept["zone"] if swept else env["zone"], pb.connector_zone.rule_id, pb.connector_zone.version))
    ref = (env["position_mm"][1], env["position_mm"][2])
    for key, label, box, rid, ver in pieces:
        try:
            r = fit_box(host, box, ref)
        except ValueError as e:
            raise BayError("HOST_WALL_UNKNOWN", str(e), "Give wall_mm (the skin thickness) or type the available interior box (available_mm).", 422)
        boxes.append(box)
        short = [(f, v) for f, v in r["margins_mm"].items() if v is not None and v < 0]
        if r["fits"]:
            msg = f"{label} fits: smallest margin {r['worst_margin_mm']:g} mm (X {box['min'][0]:g} to {box['max'][0]:g} mm)."
        else:
            parts = [f"{FACE_LABEL[f]} short by {-v:g} mm" for f, v in short]
            if r["outside_host_x_mm"]:
                parts.append(f"outside the host along X at {', '.join(f'{x:g}' for x in r['outside_host_x_mm'][:4])} mm")
            if not parts:
                parts.append(f"{r['overlap_area_mm2']:g} mm2 of the section outside the host")
            msg = f"{label} does NOT fit: " + "; ".join(parts) + "."
        findings.append(_f(f"bay.fit.{key}", "PASS" if r["fits"] else "FAIL", msg, rid, ver, "" if r["fits"] else "Move the wanted position, reduce the item, choose another swap direction or enlarge the host space."))
        rows.append({"key": key, "label": label, "box_mm": box, "size_mm": [r2(box["max"][k] - box["min"][k]) for k in range(3)], "swept": bool(swept), "rule_id": rid, **r})
    others = what_no_longer_fits(boxes, ctx.others)
    for x in others:
        findings.append(_f("bay.no_longer_fits", "WARN", f"{x['name']} ({x['kind']}{' ' + x['ref'] if x['ref'] else ''}) {x['after']}. Bounding boxes are conservative.", pb.clearance.rule_id, pb.clearance.version,
                           "Move the item or the bay, or review the real shapes in CAD.", {"overlap_mm": x["overlap_mm"]}))
    return {"status": "FIT" if all(r["fits"] for r in rows) else "NO_FIT", "rows": rows, "no_longer_fits": others, "host": host.describe(), "faces": list(FACES)}
