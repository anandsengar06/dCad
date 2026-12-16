"""Per-part moulding report and the assembly tooling list. Pure functions of (mesh, rule set, choices, volume); deterministic.

Tooling sizing (estimates):
* cycle time from the DFM process cycle model of the family's dfm_process (dfm_processes.yaml), as the production plan uses it
* cavities = the smallest option in cavity_options_count with which ONE tool meets the monthly demand at the plant's machine hours
  and loading (DFM-PLANT-001) and the shot / clamp still fit a press (injection) or the steam-chest tool size (foam); when no
  option meets the demand with one tool, the largest fitting option and several identical tools
* mould footprint = cavities in the most compact rows x columns grid of the part's projected box + cavity spacing + wall margin;
  height = part depth + 2 x steel above the cavity + stack allowance; weight = L x W x H x tool density x solid fraction
* SPI class = the first class whose max_cycles_count covers the cycles one tool runs over the DFM amortisation period
* mirror pairs share a family mould (one left + one right per set) when the family rule allows it; identical parts share a mould
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np
import trimesh

from dronecad.dfm.geometry import AXES, GeoConfig
from dronecad.dfm.geometry import analyse as dfm_analyse

from . import DISCLAIMER, MouldingError
from . import draftfix, ejection, gating, parting, wallmap
from .gating import TONNE_N

FAMILIES = ("injection", "foam", "composite")


def _r(v, n=3):
    return None if v is None else round(float(v), n) + 0.0          # + 0.0: never print -0


def finding(check, status, message, rule, part_no, fix="", loc=None) -> dict:
    return {"check": check, "status": status, "rule_id": getattr(rule, "rule_id", None), "rule_version": getattr(rule, "version", None),
            "part_no": part_no, "location_mm": loc, "message": message, "suggested_fix": fix}


# ------------------------------------------------------------------ sizing helpers
def mould_layout(cavities: int, a: float, b: float, gap: float, margin: float) -> tuple[int, int, float, float]:
    """(cols, rows, length, width) of the most compact grid for `cavities` parts of footprint a x b (a >= b)."""
    best = None
    for cols in range(1, cavities + 1):
        rows = math.ceil(cavities / cols)
        L = cols * a + (cols - 1) * gap + 2 * margin
        W = rows * b + (rows - 1) * gap + 2 * margin
        key = (round(max(L, W), 6), round(L * W, 6), cols)
        if best is None or key < best[0]:
            best = (key, cols, rows, L, W)
    _, cols, rows, L, W = best
    return cols, rows, (max(L, W)), (min(L, W))


def spi_class(rules, cycles: float):
    for s in rules.spi_classes:
        if cycles <= s.max_cycles_count:
            return s
    return rules.spi_classes[-1]


def cycle_time_s(dproc, vol_cm3: float, area_dm2: float, wall_mm: float) -> float:
    return dproc.cycle_fixed_s + dproc.cycle_per_cm3_s * vol_cm3 + dproc.cycle_per_dm2_s * area_dm2 + dproc.cycle_per_wall_mm2_s * wall_mm * wall_mm


def size_tooling(inp: dict, rules, dfm, demand_per_month: float, sets_per_shot: int = 1) -> dict:
    """Cavities, tools, mould size / weight, press, SPI class and tooling estimate for one mould. `sets_per_shot` = 2 for a family
    mould of a mirror pair (each set = one left + one right part)."""
    fam = inp["family"]
    T = rules.family(fam)
    dproc = None
    if dfm is not None:
        dproc = next((p for p in dfm.processes if p.id == T.dfm_process), None)
    plant = dfm.plant if dfm is not None else None
    notes, status = [], "PASS"
    if dproc is None or plant is None:
        cycle = None
        cap = None
        notes.append(f"No DFM process '{T.dfm_process}' / plant rule: cycle time and cavities cannot be estimated (dfm_processes.yaml).")
    else:
        cycle = cycle_time_s(dproc, inp["volume_cm3"] or 0.0, inp["area_dm2"], inp["wall_mm"] or 0.0)
        cap = plant.machine_hours_per_month * 3600 / cycle * plant.max_loading_pct / 100 if cycle > 0 else math.inf
    options = list(getattr(T, "cavity_options_count", [1]))
    a, b, depth = inp["footprint_mm"][0], inp["footprint_mm"][1], inp["depth_mm"]
    gap = getattr(T, "cavity_spacing_mm", 0.0)

    def evaluate(c):
        total = c * sets_per_shot
        cols, rows, L, W = mould_layout(total, a, b, gap, T.mould_wall_margin_mm)
        H = depth + 2 * T.steel_above_cavity_mm + T.stack_allowance_mm
        res = {"cavities_per_part": c, "cavities_total": total, "layout": f"{cols} x {rows}", "mould_mm": [_r(L, 0), _r(W, 0), _r(H, 0)],
               "mould_weight_kg": _r(L * W * H * 1e-9 * T.tool_density_kg_m3 * T.mould_solid_fraction_pct / 100, 0), "fits": True, "why": []}
        if fam == "injection":
            I = rules.injection
            force = gating.clamp_force_n(inp["projected_area_mm2"], I.cavity_pressure_mpa, total, I.clamp_safety_factor)
            shot = gating.shot_weight_g(inp["part_mass_g"] or 0.0, total, I.runner_allowance_pct)
            press, rej = gating.pick_press(rules, force, shot, (L, W, H))
            res.update({"clamp_force_n": _r(force, 0), "clamp_force_t": _r(force / TONNE_N, 2), "shot_weight_g": _r(shot, 1),
                        "press": press.id if press else None, "press_rule_id": press.rule_id if press else None, "press_rejections": rej})
            if press is None:
                res["fits"] = False
                res["why"].append("no press in the plant list fits (clamp, shot, tie bars or height)")
        elif fam == "foam":
            mx = sorted(rules.foam.max_tool_size_mm)
            if min(L, W) > mx[0] or max(L, W) > mx[1]:
                res["fits"] = False
                res["why"].append(f"tool {L:.0f} x {W:.0f} mm exceeds the steam-chest size {mx[1]:g} x {mx[0]:g} mm")
        return res

    evals = [evaluate(c) for c in options]
    fitting = [x for x in evals if x["fits"]]
    if not fitting:
        chosen = evals[0]
        status = "FAIL"
        notes.append("Even one cavity does not fit: " + "; ".join(chosen["why"]) + ".")
    elif cap is None:
        chosen = fitting[0]
    else:
        one_tool = [x for x in fitting if x["cavities_per_part"] * cap >= demand_per_month - 1e-9]
        chosen = one_tool[0] if one_tool else fitting[-1]
    c = chosen["cavities_per_part"]
    tools = 1 if cap is None or demand_per_month <= 0 else max(1, math.ceil(demand_per_month / (c * cap) - 1e-9))
    months = plant.tooling_amortisation_months_count if plant else 12
    cycles_per_tool = demand_per_month * months / (c * tools) if demand_per_month > 0 else 0.0
    spi = spi_class(rules, cycles_per_tool)
    n_side = inp["slides"] + inp["lifters"]
    cost = None
    if dproc is not None and dproc.tooling_cost_max_eur > 0:
        add = n_side * dproc.undercut_tooling_adder_eur
        cost = [_r(tools * (dproc.tooling_cost_min_eur + add), 0), _r(tools * (dproc.tooling_cost_max_eur + add), 0)]
    loading = (demand_per_month / (c * tools * cap / (plant.max_loading_pct / 100)) * 100) if cap and cap != math.inf and plant else None
    return {**chosen, "status": status, "notes": notes, "tools": tools, "cycle_s": _r(cycle, 1), "demand_parts_per_month": _r(demand_per_month, 1),
            "capacity_per_cavity_per_month": _r(cap, 0) if cap not in (None, math.inf) else None, "machine_loading_pct": _r(loading, 1),
            "cycles_per_tool_over_amortisation": _r(cycles_per_tool, 0), "amortisation_months": months, "spi_class": spi.spi_class,
            "spi_rule_id": spi.rule_id, "slides": inp["slides"], "lifters": inp["lifters"], "tooling_eur_estimate": cost,
            "tooling_lead_time_weeks": dproc.tooling_lead_time_weeks if dproc else None, "dfm_process": T.dfm_process,
            "dfm_rule_id": dproc.rule_id if dproc else None, "family_rule_id": T.rule_id, "sets_per_shot": sets_per_shot,
            "options": [{k: x[k] for k in ("cavities_per_part", "cavities_total", "mould_mm", "fits", "why", "clamp_force_t", "press") if k in x}
                        for x in evals]}


def side_mechanisms(acts: list[dict]) -> dict:
    """Slides / lifters a tool needs: one mechanism per (action, direction) - a slide moving +X carries the cores of every external
    undercut region on that side, a lifter direction likewise - not one per undercut region (a tessellated skin can have hundreds
    of small regions, which gave hundreds of 'slides' per foam mould on a real customer file)."""
    mech = {(s["action"], s["direction"]) for s in acts}
    return {"slides": sum(1 for a, _ in mech if a == "slide"), "lifters": sum(1 for a, _ in mech if a == "lifter"),
            "undercut_regions": len(acts)}


# ------------------------------------------------------------------ per part
def part_report(mesh: trimesh.Trimesh, *, part_no: str, name: str, family: str, material_id: Optional[str], rs, pull: str = "auto",
                eject: str = "auto", finish: str = "polished", volume_per_month: float = 1000.0, qty: int = 1,
                draft_fix: bool = False, cfg: GeoConfig = GeoConfig()) -> tuple[dict, dict]:
    """(report, internals). internals holds the arrays / meshes the export and the viewer need (never serialised as such)."""
    rules = rs.moulding
    if rules is None:
        raise MouldingError("MOULDING_RULES_MISSING", f"Rule set {rs.ruleset_id} has no moulding.yaml.",
                            "Add config/rules/moulding.yaml (shipped with DroneCAD) through the rule approval flow.")
    if family not in FAMILIES:
        raise MouldingError("NOT_MOULDED", f"Part {part_no} is not a moulded part (process '{family}').",
                            "Tag the body foam_moulded / injection_moulded / composite, or pass process=injection|foam|composite.")
    if pull not in ("auto", "x", "y", "z"):
        raise MouldingError("BAD_PULL", f"pull must be auto, x, y or z (got {pull!r}).", "Use pull=auto or an axis.")
    if eject not in ("auto", "+", "-"):
        raise MouldingError("BAD_EJECT", f"eject must be auto, + or - (got {eject!r}).", "Use eject=auto, + or -.")
    if finish not in ("polished", "textured"):
        raise MouldingError("BAD_FINISH", f"finish must be polished or textured (got {finish!r}).", "Use finish=polished or textured.")
    if len(mesh.faces) == 0:
        raise MouldingError("EMPTY_MESH", f"Part {part_no} has no triangles.", "Re-publish the model.")
    drule = rules.draft_rule(family)
    geo = dfm_analyse(mesh, pull, [drule.min_draft_polished_deg, drule.min_draft_textured_deg], cfg).to_dict()
    axis = geo["pull_axis"]
    part = parting.analyse(mesh, axis, eject, rules, family, finish, cfg)
    F = []
    P = rules.parting
    pull_info = {"axis": axis, "chosen_by": "user" if pull != "auto" else "rule",
                 "rule": "least undercut area, then least low-draft area; z, y, x on ties (DFM pull-axis logic)",
                 "candidates": geo["pull_candidates"]}
    if not geo["watertight"]:
        F.append(finding("mould.mesh", "WARN", "Mesh is not closed: volumes, wall thickness, undercuts and inserts are unreliable.", P, part_no,
                         "Repair the body (closed, outward normals)."))
    pl = part["parting_line"]
    if not pl["edges"]:
        F.append(finding("mould.parting", "WARN", "No parting line found (the whole part faces one mould half).", P, part_no,
                         "Check the pull axis / ejection side."))
    elif not pl["planar"]:
        F.append(finding("mould.parting", "WARN", f"Stepped (3-D) parting line: levels vary by {pl['level_range_mm']:g} mm along {axis.upper()}; the "
                         "tool needs a stepped parting surface with shut-offs.", P, part_no,
                         "Prefer a flat parting plane (move features), or accept a stepped tool; no core / cavity solids are exported."))
    else:
        F.append(finding("mould.parting", "PASS", f"Flat parting plane at {axis.upper()} = {pl['level_mm']:g} mm, parting line {pl['length_mm']:g} mm.",
                         P, part_no))
    for s in part["side_actions"]:
        F.append(finding("mould.undercut", "WARN", f"Undercut {s['id']} ({s['area_mm2']:g} mm2) needs a {s['action']} moving {s['direction']} "
                         f"({s['free_pct']:g}% of it is free that way).", P, part_no,
                         "Remove the undercut (cheaper, faster tool) or accept the side action.", s["centre_mm"]))
    for so in part["shut_offs"]:
        if so["risk"] == "high":
            what = "Through-hole shut-off" if so["kind"] == "through_hole_shut_off" else "Internal parting loop (stepped shut-off)"
            msg = (f"{what} {so['id']}: walls have {so['wall_min_draft_deg']:g} deg draft, below the {P.shutoff_min_draft_deg:g} deg "
                   "shut-off minimum (steel-on-steel wear, flash)." if so["kind"] != "stepped_parting_line"
                   else f"Stepped parting line ({so.get('level_range_mm')} mm): shut-off faces along the steps.")
            F.append(finding("mould.shut_off", "WARN", msg, P, part_no, f"Give shut-off faces >= {P.shutoff_min_draft_deg:g} deg.", so["centre_mm"]))
    defs = part["draft_deficiencies"]
    for r in defs[:10]:
        F.append(finding("mould.draft", "WARN", f"{r['id']}: {r['area_mm2']:g} mm2 on the {r['half']} side ({r['surface']}) has {r['min_draft_deg']:g} deg "
                         f"draft, below {r['required_deg']:g} deg.", drule, part_no,
                         f"Add >= {r['required_deg']:g} deg draft (or use the derived draft-corrected variant where offered).", r["centre_mm"]))
    if len(defs) > 10:
        F.append(finding("mould.draft", "WARN", f"... and {len(defs) - 10} more low-draft regions (see the list).", drule, part_no))
    if not defs:
        F.append(finding("mould.draft", "PASS", f"Every face has at least the rule draft ({drule.min_draft_polished_deg:g} deg polished"
                         + (f", {drule.min_draft_textured_deg:g} deg textured" if finish == "textured" else "") + ").", drule, part_no))
    # material, shrink, density
    mat = rules.material(material_id, family)
    dens = None
    if material_id:
        try:
            dens = rs.material(material_id).density_kg_m3
        except StopIteration:
            dens = None
    if mat is None:
        F.append(finding("mould.material", "FAIL", f"No moulding rule for material '{material_id}' in the {family} family (shrink, flow limit).",
                         rules.parting, part_no, f"Set the part material to one listed in moulding.yaml for {family} "
                         f"({', '.join(m.material for m in rules.materials if m.process_family == family)}), or add the material rule."))
    outline = parting.projected_outline(mesh, axis)
    area = float(outline.area)
    out = {"part_no": part_no, "name": name, "family": family, "material_id": material_id, "material_rule_id": mat.rule_id if mat else None,
           "pull": pull_info, "eject": part["eject"], "eject_info": part["eject_info"], "finish": finish, "qty": qty,
           "geometry": {"extents_mm": geo["extents_mm"], "bbox_mm": geo["bbox_mm"], "volume_cm3": geo["volume_cm3"], "area_dm2": geo["area_dm2"],
                        "watertight": geo["watertight"], "wall": geo["wall"], "plate": geo["plate"]["is_plate"], "triangles": geo["triangles"],
                        "nominal_wall_mm": gating.nominal_wall(geo)},
           "parting": {"axis": axis, "core_half": part["core_half"], "cavity_half": part["cavity_half"],
                       **{k: v for k, v in part["parting_line"].items() if k != "segments_mm"},
                       "loops": part["loops"], "rule_id": P.rule_id},
           "side_actions": part["side_actions"], "undercut_area_mm2": part["undercut_area_mm2"], "shut_offs": part["shut_offs"],
           "draft": {"rule_id": drule.rule_id, "rule_version": drule.version, "required_deg": part["required_draft_deg"],
                     "cosmetic_side": part["cosmetic_side"], "min_draft_deg": part["min_draft_deg"], "deficient_area_mm2": part["deficient_area_mm2"],
                     "deficiencies": defs[:50], "deficiency_count": len(defs), "histogram": part["draft_histogram"]},
           "projected_area_mm2": _r(area, 1)}
    part_g = (geo["volume_cm3"] * dens / 1000) if (geo["volume_cm3"] is not None and dens) else None
    # gating / foam
    if family == "injection":
        g, gf = gating.injection(mesh, part, geo, rules, mat, dens or 0.0, area)
        out["gating"] = g
        F += [finding(c, s, m, r, part_no, fx, loc) for c, s, m, r, fx, loc in gf]
    elif family == "foam":
        g, gf = gating.foam(mesh, part, geo, rules, outline)
        out["foam"] = g
        F += [finding(c, s, m, r, part_no, fx, loc) for c, s, m, r, fx, loc in gf]
    # wall-thickness map (thin: short shot / bead fill, thick: sink / fusion) and vent notes
    wall_tri, wall_samples = None, []
    wrule = rules.wall_rule(family) if family in ("injection", "foam") else None
    if wrule is not None:
        wm, wall_tri, wall_samples = wallmap.wall_map(mesh, wrule, rules.mould_pack.wall_map_samples_count, cfg)
        out["wall_map"] = wm
        F += [finding(c, s, m, r, part_no, fx, loc) for c, s, m, r, fx, loc in wallmap.wall_findings(wm, wrule, family)]
    vrule = rules.vent_rule(family) if family in ("injection", "foam") else None
    if vrule is not None:
        v = wallmap.vents(vrule, family, pl.get("length_mm") or 0.0, area, (out.get("gating") or {}).get("weld_lines") or [])
        out["vents"] = v
        F.append(finding("mould.vents", "PASS", v["note"], vrule, part_no))
    # ejection
    ej_rule = rules.ejection_rule(family)
    if ej_rule is not None:
        ej = ejection.propose(mesh, part, ej_rule)
        out["ejection"] = ej
        F.append(finding("mould.ejection", ej["status"], ej["message"], ej_rule, part_no,
                         "" if ej["status"] == "PASS" else "Add flat ejection pads on the core side or plan stripper / blade ejection."))
    # shrink
    if mat is not None:
        f = 1 + mat.shrink_pct / 100
        lo, hi = mesh.bounds
        dims = [("length_x_mm", hi[0] - lo[0]), ("length_y_mm", hi[1] - lo[1]), ("length_z_mm", hi[2] - lo[2])]
        nw = gating.nominal_wall(geo)
        if nw:
            dims.append(("nominal_wall_mm", nw))
        out["shrink"] = {"rule_id": mat.rule_id, "shrink_pct": mat.shrink_pct, "scale_factor": f, "scale_about_mm": [_r(v, 3) for v in (lo + hi) / 2],
                         "convention": "mould cavity size = part size x (1 + shrink_pct / 100); isotropic",
                         "key_dimensions": [{"dimension": k, "part_mm": _r(v, 3), "cavity_mm": _r(v * f, 3), "change_mm": _r(v * (f - 1), 3)} for k, v in dims]}
    # warpage (DFM rule)
    T = rules.family(family)
    dproc = next((p for p in rs.dfm.processes if p.id == T.dfm_process), None) if rs.dfm else None
    nw = gating.nominal_wall(geo)
    if dproc is not None and dproc.max_length_to_wall_ratio and nw:
        ratio = geo["extents_mm"][0] / nw
        st = "WARN" if ratio > dproc.max_length_to_wall_ratio else "PASS"
        out["warpage"] = {"rule_id": dproc.rule_id, "length_mm": geo["extents_mm"][0], "nominal_wall_mm": nw, "ratio": _r(ratio, 1),
                          "limit": dproc.max_length_to_wall_ratio, "status": st,
                          "shrink_over_length_mm": _r(geo["extents_mm"][0] * mat.shrink_pct / 100, 3) if mat else None}
        if st == "WARN":
            F.append(finding("mould.warpage", "WARN", f"Long thin part: {geo['extents_mm'][0]:g} mm / {nw:g} mm wall = {ratio:.0f}:1, above "
                             f"{dproc.max_length_to_wall_ratio:g}:1 ({dproc.rule_id}): warpage risk"
                             + (f"; it shrinks {geo['extents_mm'][0] * mat.shrink_pct / 100:.2f} mm over its length." if mat else "."),
                             dproc, part_no, "Add ribs / curvature, use a filled grade, or split the part; run a warp simulation before cutting steel."))
    # tooling
    a_b = sorted([float(outline.bounds[2] - outline.bounds[0]), float(outline.bounds[3] - outline.bounds[1])], reverse=True) if area > 0 else [0.0, 0.0]
    inp = {"family": family, "volume_cm3": geo["volume_cm3"], "area_dm2": geo["area_dm2"], "wall_mm": nw, "footprint_mm": a_b,
           "depth_mm": part["depth_mm"], "projected_area_mm2": area, "part_mass_g": part_g,
           **side_mechanisms(part["side_actions"])}
    tl = size_tooling(inp, rules, rs.dfm, volume_per_month * qty)
    out["tooling"] = {**tl, "inputs": {k: (_r(v, 3) if isinstance(v, float) else v) for k, v in inp.items()}}
    if tl["status"] == "FAIL":
        F.append(finding("mould.tooling", "FAIL", " ".join(tl["notes"]), rules.family(family), part_no,
                         "Split the part, add a larger press / machine to the plant list, or choose another process."))
    elif family == "injection":
        F.append(finding("mould.press", "PASS", f"{tl['cavities_total']} cavit{'y' if tl['cavities_total'] == 1 else 'ies'}: clamp {tl['clamp_force_t']:g} t "
                         f"(projected {area:,.0f} mm2 x {rules.injection.cavity_pressure_mpa:g} MPa x {tl['cavities_total']} x {rules.injection.clamp_safety_factor:g}), "
                         f"shot {tl['shot_weight_g']:g} g -> press {tl['press']}.", rules.injection, part_no))
    # optional derived draft-corrected variant
    derived = None
    if draft_fix:
        try:
            derived, rec = draftfix.correct_draft(mesh, axis, part, rules, cfg)
            out["draft_correction"] = rec
        except MouldingError as e:
            out["draft_correction"] = {"status": "refused", **e.to_dict(), "rule_id": rules.draft_correction.rule_id}
            F.append(finding("mould.draft_correction", "WARN", f"{e.code}: {e.message}", rules.draft_correction, part_no, e.hint))
    out["findings"] = F
    out["summary"] = {s: sum(1 for f in F if f["status"] == s) for s in ("PASS", "WARN", "FAIL")}
    out["rule_ids_used"] = sorted({f["rule_id"] for f in F if f["rule_id"]} | {drule.rule_id, P.rule_id, rules.family(family).rule_id}
                                  | ({mat.rule_id} if mat else set()) | ({tl["spi_rule_id"]} if tl.get("spi_rule_id") else set())
                                  | ({tl["press_rule_id"]} if tl.get("press_rule_id") else set()))
    internals = {"part": part, "outline": outline, "derived": derived, "axis": axis, "mesh": mesh, "wall_tri": wall_tri, "wall_samples": wall_samples}
    return out, internals


# ------------------------------------------------------------------ assembly tooling list
def _sig(r: dict) -> tuple:
    g = r["geometry"]
    return (r["family"], r["material_id"], round(g["volume_cm3"] or -1, 2), tuple(round(v, 1) for v in g["extents_mm"]), g["triangles"])


def tooling_list(reports: list[dict], rules, dfm, volume_per_month: float, mirror_pairs: list[list[str]],
                 port_twins: Optional[dict] = None) -> list[dict]:
    """One mould per distinct part (identical parts share it); mirror pairs share a family mould where the family rule allows."""
    by_no = {r["part_no"]: r for r in reports}
    used: set[str] = set()
    rows = []
    for a, b in sorted((port_twins or {}).items()):
        # the port part is the mirror image of the stored starboard part and is not a stored part: one family mould, one shot = one left + one right
        ra = by_no.get(a)
        if not ra or ra["family"] == "composite" or not getattr(rules.family(ra["family"]), "family_mould_allowed", False):
            continue
        inp = dict(ra["tooling"]["inputs"])
        inp["slides"] = ra["tooling"]["slides"] * 2
        inp["lifters"] = ra["tooling"]["lifters"] * 2
        demand = volume_per_month * max(1, ra["qty"] // 2)
        t = size_tooling(inp, rules, dfm, demand, sets_per_shot=2)
        rows.append(_row(f"T-{a}", [a, b], ra, t, "family mould (mirror pair: one left + one right per set; the port part is the stored part mirrored)"))
        used |= {a}
    for a, b in mirror_pairs:
        ra, rb = by_no.get(a), by_no.get(b)
        if not ra or not rb or ra["family"] != rb["family"] or ra["material_id"] != rb["material_id"] or ra["family"] == "composite":
            continue
        if not getattr(rules.family(ra["family"]), "family_mould_allowed", False):
            continue
        inp = dict(ra["tooling"]["inputs"])
        inp["slides"] = ra["tooling"]["slides"] + rb["tooling"]["slides"]
        inp["lifters"] = ra["tooling"]["lifters"] + rb["tooling"]["lifters"]
        demand = volume_per_month * max(ra["qty"], rb["qty"])
        t = size_tooling(inp, rules, dfm, demand, sets_per_shot=2)
        rows.append(_row(f"T-{a}", [a, b], ra, t, "family mould (mirror pair: one left + one right per set)"))
        used |= {a, b}
    groups: dict[tuple, list[dict]] = {}
    for r in reports:
        if r["part_no"] in used:
            continue
        groups.setdefault(_sig(r), []).append(r)
    for _, rs_ in groups.items():
        r0 = rs_[0]
        qty = sum(x["qty"] for x in rs_)
        t = r0["tooling"] if len(rs_) == 1 else size_tooling(r0["tooling"]["inputs"], rules, dfm, volume_per_month * qty)
        rows.append(_row(f"T-{r0['part_no']}", [x["part_no"] for x in rs_], r0, t,
                         "single-part mould" if len(rs_) == 1 else f"one mould for {len(rs_)} identical parts"))
    rows.sort(key=lambda x: x["mould_id"])
    return rows


def _row(mid, parts, r0, t, kind) -> dict:
    return {"mould_id": mid, "parts": parts, "kind": kind, "family": r0["family"], "material_id": r0["material_id"],
            "pull_axis": r0["pull"]["axis"], "cavities_total": t["cavities_total"], "cavities_per_part": t["cavities_per_part"], "tools": t["tools"],
            "slides": t["slides"], "lifters": t["lifters"], "mould_mm": t["mould_mm"], "mould_weight_kg": t["mould_weight_kg"],
            "spi_class": t["spi_class"], "press": t.get("press"), "clamp_force_t": t.get("clamp_force_t"), "shot_weight_g": t.get("shot_weight_g"),
            "cycle_s": t["cycle_s"], "tooling_eur_estimate": t["tooling_eur_estimate"], "lead_time_weeks": t["tooling_lead_time_weeks"],
            "status": t["status"], "notes": t["notes"],
            "rule_ids": sorted(x for x in {t.get("family_rule_id"), t.get("spi_rule_id"), t.get("press_rule_id"), t.get("dfm_rule_id")} if x)}


def moulding_report(parts_in: list[dict], rs, *, volume_per_month: float, mirror_pairs: list[list[str]], not_moulded: list[dict],
                    port_twins: Optional[dict] = None) -> dict:
    """Assembly-level report from part reports (`parts_in` = list of part_report()[0])."""
    rules = rs.moulding
    tl = tooling_list(parts_in, rules, rs.dfm, volume_per_month, mirror_pairs, port_twins)
    return {"disclaimer": DISCLAIMER, "ruleset_id": rs.ruleset_id, "placeholder_rules": "moulding.yaml" in rs.placeholder_files,
            "volume": {"aircraft_per_month": volume_per_month}, "parts": parts_in, "not_moulded": not_moulded, "tooling_list": tl,
            "totals": {"moulds": len(tl), "tools": sum(r["tools"] for r in tl), "slides": sum(r["slides"] * r["tools"] for r in tl),
                       "lifters": sum(r["lifters"] * r["tools"] for r in tl),
                       "tooling_eur_estimate": [sum((r["tooling_eur_estimate"] or [0, 0])[0] for r in tl), sum((r["tooling_eur_estimate"] or [0, 0])[1] for r in tl)],
                       "mould_weight_kg": _r(sum((r["mould_weight_kg"] or 0) * r["tools"] for r in tl), 0)},
            "rule_ids_used": sorted({x for p in parts_in for x in p["rule_ids_used"]} | {x for r in tl for x in r["rule_ids"]})}
