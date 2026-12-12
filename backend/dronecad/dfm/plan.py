"""Process feasibility, cost estimate ranges, ranking, break-even and the assembly-level production plan.

Pure functions of (part measurements, DFM rules, materials, volume). No I/O, no randomness; parts are processed in the order
given and every list is sorted with explicit tie-breaks. Every finding carries the rule_id/version it comes from.

ESTIMATES ONLY - see dronecad.dfm.DISCLAIMER. Money in EUR, times in seconds internally, volumes in aircraft per month.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import combinations
from typing import Optional

from dronecad import progress

from . import DISCLAIMER, DfmError

STATUS_ORDER = {"feasible": 0, "feasible_with_changes": 1, "infeasible": 2}
ROLE_PROCESS = {"spar_tube": "purchased_tube"}      # confirmed assembly role -> process used when feasible (a 980 mm carbon spar was
                                                     # otherwise 'injection moulded' as the cheapest mid estimate)
CHANGE_CHECKS = {"dfm.draft", "dfm.undercut", "dfm.sharp_corner", "dfm.warpage", "dfm.wall_variation", "dfm.thin_feature"}


@dataclass
class PartIn:
    """One part as the plan sees it. `geometry` is dronecad.dfm.geometry.PartGeometry.to_dict() or None (no mesh)."""
    part_no: str
    name: str
    qty: int = 1                              # per aircraft (mirror copies already included)
    material_id: Optional[str] = None
    purchased: Optional[bool] = None          # design 'standard' parts: True; uploads: None (decided from geometry)
    geometry: Optional[dict] = None
    volume_cm3: Optional[float] = None        # fallback when the mesh is not watertight
    bbox_mm: Optional[list] = None
    kind: str = ""
    notes: list = field(default_factory=list)
    cnc: Optional[dict] = None                # DFM process id -> CNC estimate (dronecad.cnc; stock, removal, setups) replacing the generic model
    not_costed: Optional[str] = None          # reason this part is NOT costed (open surface, invalid body, ...): listed, never priced at 0
    prefer: tuple = ()                        # processes of the technique a person confirmed for this part (assembly Make), tried first in this order


def _f(check, status, message, rule, part_no, fix="", loc=None, process=None) -> dict:
    return {"check": check, "status": status, "process": process, "rule_id": rule.rule_id if rule else None,
            "rule_version": rule.version if rule else None, "part_no": part_no, "location_mm": loc, "message": message,
            "suggested_fix": fix}


def _r(v, n=2):
    return None if v is None else round(float(v), n)


# ------------------------------------------------------------------ part classification
def is_hardware(p: PartIn, asm) -> bool:
    if p.kind in ("fastener", "dowel_pin", "spar_sleeve", "component"):
        return True
    if p.kind == "hardware" and p.purchased is not False:      # confirmed 'hardware' role of an assembly body, unless tagged as made
        return True
    g = p.geometry
    ext = (g or {}).get("extents_mm") or (sorted((abs(p.bbox_mm[i + 3] - p.bbox_mm[i]) for i in range(3)), reverse=True) if p.bbox_mm else None)
    if p.purchased and ext and ext[0] <= asm.hardware_max_dimension_mm:
        return True
    return bool(p.purchased is None and ext and ext[0] <= asm.hardware_max_dimension_mm)


# ------------------------------------------------------------------ feasibility
def feasibility(p: PartIn, proc) -> tuple[str, list[dict], dict]:
    """(status, findings, facts) of one process for one part. status: feasible | feasible_with_changes | infeasible."""
    g = p.geometry
    out: list[dict] = []
    facts: dict = {}
    if g is None:
        out.append(_f("dfm.geometry", "FAIL", f"No mesh for this part, so it cannot be checked against {proc.id}.", proc, p.part_no,
                      "Re-publish the upload (or regenerate the design) so its model GLB exists."))
        return "infeasible", out, facts
    ext = g["extents_mm"]
    env = sorted(proc.max_envelope_mm, reverse=True)
    if any(a > b + 1e-9 for a, b in zip(ext, env)):
        out.append(_f("dfm.envelope", "FAIL", f"Part {ext[0]:g} x {ext[1]:g} x {ext[2]:g} mm does not fit the {proc.id} envelope "
                      f"{env[0]:g} x {env[1]:g} x {env[2]:g} mm ({proc.machine}) in any orientation.", proc, p.part_no,
                      "Split the part (halves / segments with a designed joint) or use a larger machine; update max_envelope_mm only "
                      "with a real machine quote.", g["bbox_mm"], proc.id))
    wall = g["wall"]
    plate, tube = g["plate"], g["tube"]
    if proc.shape_requirement == "flat_plate":
        if not plate["is_plate"]:
            out.append(_f("dfm.shape", "FAIL", "Not a flat plate of constant thickness (2-D profile), so it cannot be profile-cut.",
                          proc, p.part_no, "Make the part a flat profile, or choose a moulding / machining process.", None, proc.id))
        thick_min = thick_max = plate["thickness_mm"]
    elif proc.shape_requirement == "tube":
        if not tube["is_tube"]:
            out.append(_f("dfm.shape", "FAIL", "Not a straight round tube or rod, so it cannot be bought as tube stock.", proc, p.part_no,
                          "Only straight constant-section round tubes/rods are catalogue items.", None, proc.id))
            thick_min = thick_max = None
        else:
            thick_min = thick_max = tube["wall_mm"]
            if not (proc.tube_od_min_mm <= tube["od_mm"] <= proc.tube_od_max_mm):
                out.append(_f("dfm.tube", "FAIL", f"Outer diameter {tube['od_mm']:g} mm is outside the stocked range "
                              f"{proc.tube_od_min_mm:g}-{proc.tube_od_max_mm:g} mm.", proc, p.part_no, "Use a stocked diameter.", None, proc.id))
            if tube["length_mm"] > proc.max_stock_length_mm:
                out.append(_f("dfm.tube", "FAIL", f"Length {tube['length_mm']:g} mm exceeds the stock length {proc.max_stock_length_mm:g} mm.",
                              proc, p.part_no, "Split the tube with a joiner, or source longer stock.", None, proc.id))
            facts["tube"] = {"od_mm": tube["od_mm"], "id_mm": tube["id_mm"], "length_mm": tube["length_mm"], "kind": tube["kind"]}
    elif proc.shape_requirement == "rotational":
        rot = g.get("rotational") or {}
        if not rot.get("is_rotational"):
            out.append(_f("dfm.shape", "FAIL", f"Not a turned part: only {rot.get('rotational_area_pct') or 0:g}% of the surface is rotationally "
                          "symmetric about one axis (or the cross-section is not round), so it cannot be turned on a lathe.", proc, p.part_no,
                          "Mill it, or make it a body of revolution (pin, bushing, sleeve) with cross features as secondary operations.", None, proc.id))
        else:
            facts["rotational"] = {"axis": rot["axis"], "max_diameter_mm": rot["max_diameter_mm"], "length_mm": rot["length_mm"]}
        thick_min, thick_max = wall["p10_mm"], wall["p90_mm"]
    elif proc.shape_requirement == "uniform_thickness":
        if not g["uniform_thickness"]:
            out.append(_f("dfm.shape", "FAIL", f"Wall is not uniform (10th-90th percentile {wall['p10_mm']}-{wall['p90_mm']} mm); sheet "
                          "metal needs one sheet thickness.", proc, p.part_no, "Make the part a constant-thickness sheet.", None, proc.id))
        thick_min = thick_max = wall["median_mm"]
    else:
        thick_min = plate["thickness_mm"] if plate["is_plate"] else tube["wall_mm"] if tube["is_tube"] else wall["p10_mm"]
        if not plate["is_plate"] and not tube["is_tube"] and wall["min_mm"] is not None and wall["p10_mm"] is not None \
                and wall["min_mm"] < proc.min_wall_mm - 1e-9 <= wall["p10_mm"]:
            out.append(_f("dfm.thin_feature", "WARN", f"Local thin feature {wall['min_mm']:g} mm (e.g. a trailing edge or a chamfer) below the "
                          f"{proc.id} minimum wall {proc.min_wall_mm:g} mm; 90% of the surface is thicker.", proc, p.part_no,
                          f"Blunt the edge to >= {proc.min_wall_mm:g} mm or accept a trimmed/finished edge.", wall.get("min_location_mm"), proc.id))
        thick_max = plate["thickness_mm"] if plate["is_plate"] else tube["wall_mm"] if tube["is_tube"] else wall["p90_mm"]
    if thick_min is None and proc.shape_requirement != "tube":
        out.append(_f("dfm.wall", "FAIL", f"Wall thickness unknown ({wall.get('note') or 'no measurement'}).", proc, p.part_no,
                      "Fix the mesh (closed, outward normals) and re-run.", None, proc.id))
    if thick_min is not None and thick_min < proc.min_wall_mm - 1e-9:
        out.append(_f("dfm.wall", "FAIL", f"Thin wall {thick_min:g} mm ({'10th percentile' if proc.shape_requirement == 'any' and not plate['is_plate'] and not tube['is_tube'] else 'measured'}) "
                      f"is below the {proc.id} minimum {proc.min_wall_mm:g} mm.", proc, p.part_no,
                      f"Thicken to >= {proc.min_wall_mm:g} mm or choose a process with thinner walls.", None, proc.id))
    if thick_max is not None and thick_max > proc.max_wall_mm + 1e-9:
        out.append(_f("dfm.wall", "FAIL", f"Thick wall {thick_max:g} mm (90th percentile) exceeds the {proc.id} maximum {proc.max_wall_mm:g} mm.",
                      proc, p.part_no, "Core out thick sections (uniform wall with ribs) or choose another process.", None, proc.id))
    nominal = plate["thickness_mm"] if plate["is_plate"] else tube["wall_mm"] if tube["is_tube"] else wall["median_mm"]
    facts["nominal_wall_mm"] = nominal
    if proc.shape_requirement == "any" and wall["p10_mm"] and wall["p90_mm"] and not plate["is_plate"] and not tube["is_tube"]:
        ratio = wall["p90_mm"] / wall["p10_mm"]
        if ratio > proc.max_wall_variation_ratio:
            out.append(_f("dfm.wall_variation", "WARN", f"Wall varies {ratio:.2f}:1 (90th/10th percentile {wall['p90_mm']}/{wall['p10_mm']} mm), "
                          f"above {proc.max_wall_variation_ratio:g}:1 for {proc.id} (sink, voids, warpage).", proc, p.part_no,
                          f"Make walls uniform; ribs <= {proc.max_rib_to_wall_ratio:g} x wall.", None, proc.id))
    pull = g["pull"]
    if proc.min_draft_deg > 0:
        low = (pull.get("low_draft_area_mm2") or {}).get(f"{proc.min_draft_deg:g}")
        if low is None:
            low = 0.0
        if low > 0.5:
            regs = [r for r in pull.get("low_draft_regions") or []][:3]
            out.append(_f("dfm.draft", "WARN", f"{low:g} mm2 of faces have less than {proc.min_draft_deg:g} deg draft along the pull axis "
                          f"{pull['axis'].upper()} (minimum {pull['min_draft_deg']:g} deg); largest region at {regs[0]['centre_mm'] if regs else '-'} mm.",
                          proc, p.part_no, f"Add >= {proc.min_draft_deg:g} deg draft to walls parallel to {pull['axis'].upper()}, or pick another pull axis.",
                          regs[0]["centre_mm"] if regs else None, proc.id))
            facts["low_draft_area_mm2"] = low
    uc = pull.get("undercut_area_mm2") or 0.0
    facts["undercut"] = False
    if uc > 1.0 and proc.undercut_handling != "not_applicable":
        regs = pull.get("undercut_regions") or []
        loc = regs[0]["centre_mm"] if regs else None
        if proc.undercut_handling == "not_possible":
            out.append(_f("dfm.undercut", "FAIL", f"{uc:g} mm2 of undercut along {pull['axis'].upper()}; {proc.id} cannot release undercuts.",
                          proc, p.part_no, "Remove the undercut or split the part.", loc, proc.id))
        else:
            how = "side actions (slides/lifters)" if proc.undercut_handling == "slides" else "a split mould"
            out.append(_f("dfm.undercut", "WARN", f"{uc:g} mm2 of undercut along {pull['axis'].upper()} needs {how}; tooling + "
                          f"{proc.undercut_tooling_adder_eur:g} EUR per tool is added to the estimate.", proc, p.part_no,
                          "Redesign to remove the undercut (cheaper tool), or accept the side action.", loc, proc.id))
            facts["undercut"] = True
    sc = g.get("sharp_corners") or {}
    if proc.min_inside_radius_mm > 0 and (sc.get("count") or 0) > 0:
        locs = sc.get("locations_mm") or []
        out.append(_f("dfm.sharp_corner", "WARN", f"{sc['count']} sharp inside edges ({sc['length_mm']:g} mm total) without a fillet; "
                      f"{proc.id} needs inside radii >= {proc.min_inside_radius_mm:g} mm.", proc, p.part_no,
                      f"Fillet inside corners (>= {proc.min_inside_radius_mm:g} mm).", locs[0] if locs else None, proc.id))
    if proc.max_length_to_wall_ratio and nominal:
        ratio = ext[0] / nominal
        if ratio > proc.max_length_to_wall_ratio:
            out.append(_f("dfm.warpage", "WARN", f"Long thin part: length {ext[0]:g} mm / nominal wall {nominal:g} mm = {ratio:.0f}:1, above "
                          f"{proc.max_length_to_wall_ratio:g}:1 for {proc.id}; warpage and fill risk (multiple gates, flow simulation).",
                          proc, p.part_no, "Add ribs/curvature, thicken the wall, use a filled grade, or split the part; run a fill/warp simulation.",
                          None, proc.id))
    if any(f["status"] == "FAIL" for f in out):
        status = "infeasible"
    elif any(f["status"] == "WARN" and f["check"] in CHANGE_CHECKS for f in out):
        status = "feasible_with_changes"
    else:
        status = "feasible"
    if not out:
        out.append(_f("dfm.process", "PASS", f"Meets the {proc.id} geometric limits.", proc, p.part_no, process=proc.id))
    return status, out, facts


# ------------------------------------------------------------------ cost
@dataclass(frozen=True)
class Volume:
    per_month: float                         # aircraft per month

    @property
    def per_year(self) -> float:
        return self.per_month * 12


def pick_material(p: PartIn, proc, override: Optional[str], rs) -> tuple[str, list[str]]:
    notes = []
    for cand, why in ((override, "requested"), (p.material_id, "part")):
        if cand:
            if cand in proc.materials:
                return cand, notes
            notes.append(f"{why} material '{cand}' is not listed for {proc.id}; using its default '{proc.materials[0]}'.")
    return proc.materials[0], notes


def cost(p: PartIn, proc, facts: dict, vol: Volume, dfm, rs, material: str) -> dict:
    """Unit cost range and capacity for one part made by one process at `vol` aircraft per month. All terms are returned."""
    g = p.geometry or {}
    v_cm3 = g.get("volume_cm3") if g.get("volume_cm3") else p.volume_cm3
    if v_cm3 is None:
        return {"computed": False, "reason": "volume unknown (open mesh and no stored volume)"}
    mat = rs.material(material)
    price = dfm.price(material, proc.id)
    plant = dfm.plant
    area = float(g.get("area_dm2") or 0.0)
    wall = float(facts.get("nominal_wall_mm") or 0.0)
    mass_kg = v_cm3 * 1e-6 * mat.density_kg_m3
    material_eur = mass_kg * price.price_eur_per_kg / (proc.material_utilisation_pct / 100)
    cycle_s = proc.cycle_fixed_s + proc.cycle_per_cm3_s * v_cm3 + proc.cycle_per_dm2_s * area + proc.cycle_per_wall_mm2_s * wall * wall
    machine_eur = cycle_s / 3600 * proc.machine_rate_eur_per_h / proc.cavities_count
    labour_s = proc.labour_per_part_s + proc.labour_per_dm2_s * area
    extra_eur = 0.0
    cnc = (p.cnc or {}).get(proc.id)
    if cnc:                     # CNC module estimate (stock, removal volume, setups, finish) replaces the generic cycle / material model
        material_eur, cycle_s, machine_eur = cnc["material_eur"], cnc["cycle_s"], cnc["machine_eur"]
        labour_s, extra_eur = cnc["labour_s"], cnc["finish_eur"] + cnc["setup_eur"]
    labour_eur = labour_s / 3600 * plant.labour_rate_eur_per_h
    variable = (material_eur + machine_eur + labour_eur + extra_eur) * (1 + proc.scrap_pct / 100)
    parts_month = vol.per_month * p.qty
    months = plant.tooling_amortisation_months_count
    shots_month = parts_month / proc.cavities_count
    shots_per_tool_month = plant.machine_hours_per_month * 3600 / cycle_s if cycle_s > 0 else math.inf
    usable = shots_per_tool_month * plant.max_loading_pct / 100
    tools_rate = max(1, math.ceil(shots_month / usable - 1e-9)) if shots_month > 0 else 1
    tools_life = max(1, math.ceil(shots_month * months / proc.tool_life_shots_count - 1e-9)) if shots_month > 0 else 1
    has_tool = proc.tooling_cost_max_eur > 0
    tools = max(tools_rate, tools_life) if has_tool else 0
    adder = proc.undercut_tooling_adder_eur if facts.get("undercut") else 0.0
    t_min = tools * (proc.tooling_cost_min_eur + adder) if has_tool else 0.0
    t_max = tools * (proc.tooling_cost_max_eur + adder) if has_tool else 0.0
    n_amort = parts_month * months
    low = variable * proc.unit_cost_low_factor + (t_min / n_amort if n_amort else 0.0)
    high = variable * proc.unit_cost_high_factor + (t_max / n_amort if n_amort else 0.0)
    return {"computed": True, "material_id": material, "material_rule_id": mat.rule_id, "price_rule_id": price.rule_id,
            "mass_g": _r(mass_kg * 1000, 2), "volume_cm3": _r(v_cm3, 3), "area_dm2": _r(area, 3), "nominal_wall_mm": _r(wall, 3),
            "material_eur": _r(material_eur, 4), "cycle_s": _r(cycle_s, 1), "machine_eur": _r(machine_eur, 4), "labour_s": _r(labour_s, 1),
            "labour_eur": _r(labour_eur, 4), "scrap_pct": proc.scrap_pct, "variable_eur": _r(variable, 4),
            "parts_per_month": _r(parts_month, 1), "shots_per_tool_per_month": _r(shots_per_tool_month, 0) if math.isfinite(shots_per_tool_month) else None,
            "machines_needed": tools_rate, "tools_for_rate": tools_rate if has_tool else 0, "tools_for_life": tools_life if has_tool else 0,
            "tool_sets": tools, "machine_loading_pct": _r(100 * shots_month / (tools_rate * shots_per_tool_month), 1) if math.isfinite(shots_per_tool_month) else None,
            "tooling_eur": [_r(t_min, 0), _r(t_max, 0)], "undercut_adder_eur": adder, "amortised_over_parts": _r(n_amort, 0),
            "tooling_lead_time_weeks": proc.tooling_lead_time_weeks,
            "unit_eur": [_r(low, 3), _r(high, 3)], "unit_mid_eur": _r((low + high) / 2, 4),
            "variable_mid_eur": variable * (proc.unit_cost_low_factor + proc.unit_cost_high_factor) / 2,
            "tooling_mid_eur": (t_min + t_max) / 2, "below_economic_batch": vol.per_year * p.qty < proc.min_economic_batch_count,
            "machine_hours_per_month": _r(cycle_s * shots_month / 3600, 1),
            "estimate_source": "cnc" if cnc else "dfm", "cnc_rule_ids": list(cnc["rule_ids"]) if cnc else [],
            "finish_setup_eur": _r(extra_eur, 4)}


def break_even(a_id: str, a: dict, b_id: str, b: dict, qty: int, months: int) -> Optional[dict]:
    """Aircraft per month where the mid unit cost of a equals that of b (one tool set each, as at the requested volume)."""
    va, vb = a["variable_mid_eur"], b["variable_mid_eur"]
    ta, tb = a["tooling_mid_eur"], b["tooling_mid_eur"]
    if abs(va - vb) < 1e-12:
        return None
    n = (tb - ta) / (va - vb)          # parts over the amortisation period
    if n <= 0:
        return None
    cheap_low, cheap_high = (a_id, b_id) if ta < tb else (b_id, a_id)
    return {"a": a_id, "b": b_id, "parts_over_amortisation": _r(n, 0), "aircraft_per_month": _r(n / (qty * months), 2),
            "below": cheap_low, "above": cheap_high,
            "text": f"Below about {n / (qty * months):,.1f} aircraft/month {cheap_low} is cheaper; above it {cheap_high} is cheaper "
                    f"(mid estimates, one tool set each, {months}-month amortisation)."}


# ------------------------------------------------------------------ per part
def plan_part(p: PartIn, dfm, rs, vol: Volume, prefer: Optional[str] = None, material: Optional[str] = None) -> dict:
    asm = dfm.assembly
    row = {"part_no": p.part_no, "name": p.name, "qty": p.qty, "kind": p.kind, "notes": list(p.notes),
           "geometry": _geo_summary(p.geometry), "options": [], "ranking": [], "break_even": [], "findings": []}
    if p.not_costed:
        row.update({"make_buy": None, "category": "not_costed", "chosen_process": None, "reason": p.not_costed, "not_costed_reason": p.not_costed})
        return row
    if is_hardware(p, asm):
        row.update({"make_buy": "buy", "category": "purchased_hardware", "chosen_process": None,
                    "reason": f"Purchased hardware (catalogue part; largest dimension <= {asm.hardware_max_dimension_mm:g} mm, rule "
                              f"{asm.rule_id}, or a standard part of the design).", "rule_id": asm.rule_id})
        return row
    opts = []
    for proc in dfm.processes:
        status, fnd, facts = feasibility(p, proc)
        mat, mnotes = pick_material(p, proc, material, rs)
        c = cost(p, proc, facts, vol, dfm, rs, mat) if status != "infeasible" else {"computed": False, "reason": "infeasible"}
        if c.get("computed") and c["below_economic_batch"]:
            fnd.append(_f("dfm.batch", "WARN", f"{vol.per_year * p.qty:,.0f} parts/year is below the minimum economic batch "
                          f"{proc.min_economic_batch_count:,} for {proc.id}.", proc, p.part_no, "Consider a lower-tooling process at this volume.",
                          None, proc.id))
        opts.append({"process": proc.id, "family": proc.family, "intended_use": proc.intended_use, "rule_id": proc.rule_id,
                     "rule_version": proc.version, "status": status, "findings": fnd, "cost": c, "notes": mnotes,
                     "tolerance_mm": proc.achievable_tolerance_mm, "facts": facts})
    row["options"] = opts
    ranked = sorted([o for o in opts if o["status"] != "infeasible" and o["cost"].get("computed")],
                    key=lambda o: (o["cost"]["unit_mid_eur"], o["process"]))
    row["ranking"] = [o["process"] for o in ranked]
    chosen = None
    if prefer:
        chosen = next((o for o in ranked if o["process"] == prefer), None)
        if chosen is None and prefer in {x.id for x in dfm.processes}:
            row["notes"].append(f"Requested process '{prefer}' is not feasible for this part; the cheapest feasible process is used.")
    part_pick = None
    if chosen is None and p.prefer:                      # the confirmed technique's processes (assembly Make), when one is feasible
        part_pick = next((o for pp in p.prefer for o in ranked if o["process"] == pp), None)
        chosen = part_pick
        if chosen is None:
            row["notes"].append(f"The confirmed process ({', '.join(p.prefer)}) is not feasible for this part as modelled; the cheapest feasible process is shown.")
    role_pick = None
    if chosen is None and p.kind in ROLE_PROCESS:          # a confirmed role that names how the part is sourced (a spar tube is bought)
        role_pick = next((o for o in ranked if o["process"] == ROLE_PROCESS[p.kind]), None)
        chosen = role_pick
    chosen = chosen or (ranked[0] if ranked else None)
    if chosen is None:
        row.update({"make_buy": "make", "category": "no_feasible_process", "chosen_process": None,
                    "reason": "No configured process can make this part as modelled; see the FAIL findings per process."})
    else:
        fam = chosen["family"]
        row.update({"make_buy": "buy" if fam == "purchased" else "make", "category": fam, "chosen_process": chosen["process"],
                    "reason": (f"Confirmed role {p.kind}: {chosen['process']} (feasible; the cheapest mid estimate would be {ranked[0]['process']})"
                               if role_pick is not None and ranked[0] is not role_pick else
                               f"{'Requested' if prefer == chosen['process'] else 'Confirmed process' if part_pick is not None else 'Confirmed role ' + p.kind if role_pick is not None else 'Lowest mid estimate'}"
                               f" among {len(ranked)} feasible process(es)")
                              + (" - needs design changes (see WARN findings)" if chosen["status"] == "feasible_with_changes" else "")})
    months = dfm.plant.tooling_amortisation_months_count
    top = ranked[:4]
    for a, b in combinations(top, 2):
        be = break_even(a["process"], a["cost"], b["process"], b["cost"], p.qty, months)
        if be:
            row["break_even"].append(be)
    row["break_even"].sort(key=lambda x: (x["aircraft_per_month"], x["a"], x["b"]))
    row["findings"] = [f for o in opts for f in o["findings"]]
    return row


def _geo_summary(g):
    if not g:
        return None
    return {"extents_mm": g["extents_mm"], "bbox_mm": g["bbox_mm"], "volume_cm3": g["volume_cm3"], "area_dm2": g["area_dm2"],
            "watertight": g["watertight"], "wall": g["wall"], "plate": g["plate"]["is_plate"], "plate_thickness_mm": g["plate"]["thickness_mm"],
            "tube": g["tube"] if g["tube"]["is_tube"] else None, "uniform_thickness": g["uniform_thickness"], "pull_axis": g["pull_axis"],
            "pull_candidates": g["pull_candidates"], "min_draft_deg": g["pull"]["min_draft_deg"],
            "low_draft_regions": g["pull"]["low_draft_regions"], "undercut_area_mm2": g["pull"]["undercut_area_mm2"],
            "undercut_regions": g["pull"]["undercut_regions"], "undercut_estimated": g["pull"]["undercut_estimated"],
            "sharp_corners": g["sharp_corners"], "triangles": g["triangles"], "notes": g["notes"]}


# ------------------------------------------------------------------ assembly
def _bbox(p: PartIn):
    g = p.geometry
    b = (g or {}).get("bbox_mm") or p.bbox_mm
    return None if not b else [float(v) for v in b]


def contacts(parts: list[PartIn], gap: float) -> list[tuple[int, int]]:
    boxes = [_bbox(p) for p in parts]
    out = []
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            a, b = boxes[i], boxes[j]
            if a is None or b is None:
                continue
            if all(a[k] - gap <= b[k + 3] and b[k] - gap <= a[k + 3] for k in range(3)):
                out.append((i, j))
    return out


def mirror_pairs(parts: list[PartIn]) -> list[list[str]]:
    out, used = [], set()
    for i, a in enumerate(parts):
        for j in range(i + 1, len(parts)):
            b = parts[j]
            if i in used or j in used:
                continue
            ba, bb = _bbox(a), _bbox(b)
            va = (a.geometry or {}).get("volume_cm3") or a.volume_cm3
            vb = (b.geometry or {}).get("volume_cm3") or b.volume_cm3
            if not ba or not bb or not va or not vb or abs(va - vb) > 0.005 * max(va, vb):
                continue
            ea = [ba[k + 3] - ba[k] for k in range(3)]
            eb = [bb[k + 3] - bb[k] for k in range(3)]
            cya, cyb = (ba[1] + ba[4]) / 2, (bb[1] + bb[4]) / 2
            if all(abs(x - y) <= 0.5 for x, y in zip(ea, eb)) and abs(cya + cyb) <= 1.0 and abs(cya) > 1.0:
                out.append([a.part_no, b.part_no])
                used |= {i, j}
    return out


_bbox_mirror_pairs = mirror_pairs          # production_plan's `mirror_pairs` argument shadows the function name


def _components(n: int, edges: list[tuple[int, int]]) -> list[list[int]]:
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return [sorted(v) for _, v in sorted(groups.items())]


def assembly_plan(parts: list[PartIn], rows: list[dict], dfm, vol: Volume) -> dict:
    asm, plant = dfm.assembly, dfm.plant
    hw = [i for i, r in enumerate(rows) if r["category"] == "purchased_hardware"]
    structural = [i for i in range(len(parts)) if i not in set(hw)]
    sub = [parts[i] for i in structural]
    pairs = [(structural[a], structural[b]) for a, b in contacts(sub, asm.contact_gap_mm)]
    bonded = len(pairs)
    fastened = sum(parts[i].qty for i in hw)
    total_parts = sum(p.qty for p in parts)
    labour_s = bonded * asm.bonded_joint_labour_s + fastened * asm.fastened_joint_labour_s + total_parts * asm.part_handling_labour_s + asm.end_of_line_test_s
    takt_s = plant.line_hours_per_month * 3600 / vol.per_month
    on_line = labour_s / takt_s / (asm.line_balance_pct / 100)
    fixtures = []
    comps = [c for c in _components(len(parts), pairs) if len(c) > 1]
    for k, c in enumerate(comps, 1):
        names = [parts[i].part_no for i in c]
        loop = math.ceil(asm.bond_cure_s / takt_s) if bonded else 1
        fixtures.append({"id": f"FIX-BOND-{k:02d}", "kind": "bonding / joining fixture", "parts": names, "joints": sum(1 for a, b in pairs if a in c),
                         "quantity_in_loop": loop, "reason": f"{len(names)} parts in contact (bounding boxes within {asm.contact_gap_mm:g} mm, "
                         f"{asm.rule_id}); each needs a datum while the joint cures ({asm.bond_cure_s / 60:g} min cure / {takt_s / 60:.2f} min takt "
                         f"= {loop} fixture(s) in the loop)."})
    tubes = [r["part_no"] for r in rows if r.get("chosen_process") == "purchased_tube"]
    if tubes:
        fixtures.append({"id": "FIX-TUBE-CUT", "kind": "tube cut-to-length and drill jig", "parts": tubes, "joints": 0, "quantity_in_loop": 1,
                         "reason": "Purchased tubes are cut and drilled in a jig with a length stop so every tube is identical."})
    if fastened:
        fixtures.append({"id": "FIX-DRILL", "kind": "drill / fastening jig", "parts": [parts[i].part_no for i in hw], "joints": fastened,
                         "quantity_in_loop": 1, "reason": f"{fastened} purchased hardware item(s) (fasteners, pins, inserts) need jig-located holes."})
    if len(comps) > 1 or (comps and len(parts) > 10):
        fixtures.append({"id": "FIX-MASTER", "kind": "master assembly / alignment jig", "parts": [], "joints": 0, "quantity_in_loop": 1,
                         "reason": "Holds the fuselage on its datum and sets wing incidence, dihedral and tail alignment; drill the attachment holes here."})
    return {"rule_id": asm.rule_id, "rule_version": asm.version, "joints": {"bonded_or_joined": bonded, "fastened": fastened,
            "method": "bonded_or_joined = part pairs whose bounding boxes touch (placeholder: the joint method is a customer decision); "
                      "fastened = purchased hardware items"},
            "parts_per_aircraft": total_parts, "labour_s_per_aircraft": _r(labour_s, 0), "labour_h_per_aircraft": _r(labour_s / 3600, 2),
            "takt_s": _r(takt_s, 1), "takt_min": _r(takt_s / 60, 2), "operators_on_line": _r(on_line, 1),
            "headcount_all_shifts": math.ceil(on_line * plant.shifts_per_day_count - 1e-9),
            "labour_eur_per_aircraft": _r(labour_s / 3600 * plant.labour_rate_eur_per_h, 2), "fixtures": fixtures,
            "formula": "takt = shifts x hours x days / aircraft per month; operators = labour / takt / line balance; "
                       "fixtures in loop = bond cure / takt"}


def _chosen_cost(r: dict) -> Optional[dict]:
    o = next((x for x in r["options"] if x["process"] == r.get("chosen_process")), None)
    return o["cost"] if o is not None and o["cost"].get("computed") else None


def _hands(parts: list[PartIn], pairs: list[list[str]]) -> dict[str, tuple]:
    """part_no -> (axis, side) for members of a mirror pair: the side of the mirror plane the part sits on (one hand of a chiral part)."""
    by = {p.part_no: p for p in parts}
    out = {}
    for a, b in pairs:
        ba, bb = _bbox(by[a]) if a in by else None, _bbox(by[b]) if b in by else None
        if not ba or not bb:
            continue
        d = [(ba[k] + ba[k + 3]) / 2 - (bb[k] + bb[k + 3]) / 2 for k in range(3)]
        ax = max(range(3), key=lambda k: abs(d[k]))
        out[a], out[b] = (ax, 1 if d[ax] > 0 else -1), (ax, -1 if d[ax] > 0 else 1)
    return out


def tool_groups(parts: list[PartIn], rows: list[dict], dfm, vol: Volume, pairs: list[list[str]], family_processes: set[str]) -> list[dict]:
    """Tool sets shared across parts (the moulding module's rule, dronecad.moulding.tooling.tooling_list): identical parts (same chosen
    process, material, volume, envelope and area; same hand) share one tool sized for their combined demand; a mirror pair shares a
    family mould (one left + one right per shot) when its process's moulding family rule allows it (moulding.yaml family_mould_allowed).
    Parts without tooling (printing, purchased stock without a jig) form no group."""
    procs = {p.id: p for p in dfm.processes}
    plant = dfm.plant
    hands = _hands(parts, pairs)
    by_no = {p.part_no: i for i, p in enumerate(parts)}
    sigs: dict[tuple, list[int]] = {}
    for i, r in enumerate(rows):
        c = _chosen_cost(r)
        if c is None or not procs[r["chosen_process"]].tooling_cost_max_eur > 0:
            continue
        g = parts[i].geometry or {}
        ext = tuple(round(float(v), 1) for v in (g.get("extents_mm") or []))
        key = (r["chosen_process"], c["material_id"], round(float(c["volume_cm3"] or 0), 1), ext, round(float(g.get("area_dm2") or 0), 2))
        # congruent copies only: the translation-invariant shape key when measured (a chiral mirror copy differs), else the
        # side of a known mirror plane, else the part itself (never merge parts whose congruence is unknown)
        same = g.get("shape_key") or (("hand",) + hands[r["part_no"]] if r["part_no"] in hands else ("part", r["part_no"]))
        sigs.setdefault(key + (same,), []).append(i)
    groups = [{"members": m, "family": False} for m in sigs.values()]
    where = {i: k for k, gr in enumerate(groups) for i in gr["members"]}
    for a, b in pairs:
        ia, ib = by_no.get(a), by_no.get(b)
        if ia is None or ib is None or ia not in where or ib not in where:
            continue
        ga, gb = where[ia], where[ib]
        if ga == gb or groups[ga]["family"] or groups[gb]["family"] or rows[ia]["chosen_process"] != rows[ib]["chosen_process"] \
                or rows[ia]["chosen_process"] not in family_processes:
            continue
        groups[ga] = {"members": groups[ga]["members"], "family": True, "right": groups[gb]["members"]}
        groups[gb] = {"members": [], "family": False}
        for i in groups[ga]["right"]:
            where[i] = ga
    out = []
    months = plant.tooling_amortisation_months_count
    for gr in groups:
        left = gr["members"]
        if not left:
            continue
        right = gr.get("right", [])
        members = left + right
        proc = procs[rows[left[0]]["chosen_process"]]
        cs = [_chosen_cost(rows[i]) for i in members]
        side = lambda ids: sum(_chosen_cost(rows[i])["parts_per_month"] for i in ids)      # noqa: E731
        shots = (max(side(left), side(right)) if gr["family"] else side(left)) / proc.cavities_count
        per_tool = min(c["shots_per_tool_per_month"] or math.inf for c in cs)
        usable = per_tool * plant.max_loading_pct / 100
        rate = max(1, math.ceil(shots / usable - 1e-9)) if shots > 0 and math.isfinite(usable) else 1
        life = max(1, math.ceil(shots * months / proc.tool_life_shots_count - 1e-9)) if shots > 0 else 1
        n = max(rate, life)
        per_set = [[c["tooling_eur"][0] / max(c["tool_sets"], 1), c["tooling_eur"][1] / max(c["tool_sets"], 1)] for c in cs]
        if gr["family"]:              # a two-cavity family mould: dearer than one single mould, cheaper than two (no rule: both bounds kept)
            t = [n * max(x[0] for x in per_set), n * (max(x[1] for x in per_set[:len(left)]) + max(x[1] for x in per_set[len(left):]))]
            kind = "family mould (mirror pair: one left + one right per shot)"
        else:
            t = [n * per_set[0][0], n * per_set[0][1]]
            kind = "single-part tool" if len(members) == 1 else f"one tool for {len(members)} identical parts"
        out.append({"process": proc.id, "parts": [rows[i]["part_no"] for i in members], "kind": kind, "tool_sets": n,
                    "tool_sets_if_dedicated": sum(c["tool_sets"] for c in cs), "tooling_eur": [_r(t[0], 0), _r(t[1], 0)],
                    "tooling_eur_if_dedicated": [_r(sum(c["tooling_eur"][0] for c in cs), 0), _r(sum(c["tooling_eur"][1] for c in cs), 0)],
                    "shots_per_month": _r(shots, 1)})
    out.sort(key=lambda g: (g["process"], g["parts"][0]))
    return out


def _totals(rows: list[dict], parts: Optional[list[PartIn]] = None, dfm=None, vol: Optional[Volume] = None,
            pairs: Optional[list[list[str]]] = None, family_processes: Optional[set] = None) -> dict:
    """Aircraft-level sums. With parts/dfm/vol, tooling is counted per shared tool group (identical parts and allowed mirror family
    moulds share tools) and machines per process from the summed machine hours (machines run several tools in turn); the
    per-part 'dedicated' figures are kept alongside."""
    lo = hi = 0.0
    t_lo = t_hi = 0.0
    tools = 0
    unknown, reasons = [], {}
    by_proc: dict[str, dict] = {}
    for r in rows:
        if r["category"] == "purchased_hardware":
            unknown.append(r["part_no"])
            reasons[r["part_no"]] = "purchased hardware (catalogue price not included)"
            continue
        c = _chosen_cost(r)
        if c is None:
            unknown.append(r["part_no"])
            reasons[r["part_no"]] = r.get("not_costed_reason") or ("no feasible process" if r["category"] == "no_feasible_process" else "not computed")
            continue
        lo += c["unit_eur"][0] * r["qty"]
        hi += c["unit_eur"][1] * r["qty"]
        t_lo += c["tooling_eur"][0]
        t_hi += c["tooling_eur"][1]
        tools += c["tool_sets"]
        b = by_proc.setdefault(r["chosen_process"], {"process": r["chosen_process"], "parts": 0, "tool_sets": 0, "machines_needed": 0,
                                                     "tooling_eur": [0.0, 0.0], "machine_hours_per_month": 0.0})
        b["parts"] += 1
        b["machine_hours_per_month"] = _r(b["machine_hours_per_month"] + (c.get("machine_hours_per_month") or 0.0), 1)
        b["tool_sets"] += c["tool_sets"]
        b["machines_needed"] += c["machines_needed"]
        b["tooling_eur"] = [b["tooling_eur"][0] + c["tooling_eur"][0], b["tooling_eur"][1] + c["tooling_eur"][1]]
    out = {"parts_cost_eur_per_aircraft": [_r(lo, 2), _r(hi, 2)], "tooling_eur": [_r(t_lo, 0), _r(t_hi, 0)], "tool_sets": tools,
           "by_process": sorted(by_proc.values(), key=lambda x: x["process"]), "not_costed": unknown, "not_costed_reasons": reasons,
           "note": "Sum of chosen-process part estimates (incl. amortised tooling); purchased hardware, assembly overhead, logistics, "
                   "quality, NRE and margin are NOT included."}
    if parts is None or dfm is None or vol is None:
        return out
    plant = dfm.plant
    groups = tool_groups(parts, rows, dfm, vol, pairs or [], family_processes or set())
    g_lo, g_hi = sum(g["tooling_eur"][0] for g in groups), sum(g["tooling_eur"][1] for g in groups)
    own_lo = sum(g["tooling_eur_if_dedicated"][0] for g in groups)
    own_hi = sum(g["tooling_eur_if_dedicated"][1] for g in groups)
    amort = vol.per_month * plant.tooling_amortisation_months_count       # aircraft over the amortisation period
    usable_h = plant.machine_hours_per_month * plant.max_loading_pct / 100
    for b in out["by_process"]:
        gs = [g for g in groups if g["process"] == b["process"]]
        b["tool_sets_if_dedicated"], b["machines_needed_if_dedicated"] = b["tool_sets"], b["machines_needed"]
        b["tool_sets"] = sum(g["tool_sets"] for g in gs)
        b["tooling_eur"] = [_r(sum(g["tooling_eur"][0] for g in gs), 0), _r(sum(g["tooling_eur"][1] for g in gs), 0)]
        b["tool_groups"] = len(gs)
        hrs = b["machine_hours_per_month"] or 0.0
        b["machines_needed"] = max(1, math.ceil(hrs / usable_h - 1e-9)) if hrs > 0 else 0
    out.update({"tool_sets_if_dedicated": tools, "tool_sets": sum(g["tool_sets"] for g in groups),
                "tooling_eur_if_dedicated": out["tooling_eur"], "tooling_eur": [_r(t_lo - own_lo + g_lo, 0), _r(t_hi - own_hi + g_hi, 0)],
                "parts_cost_eur_per_aircraft": [_r(lo + (g_lo - own_lo) / amort, 2), _r(hi + (g_hi - own_hi) / amort, 2)],
                "tool_groups": groups, "machines_needed": sum(b["machines_needed"] for b in out["by_process"]),
                "machines_needed_if_dedicated": sum(b["machines_needed_if_dedicated"] for b in out["by_process"]),
                "sharing_note": "Tool sets: identical parts share one tool (sized for their combined demand); a mirror pair shares a family "
                                "mould where the moulding family rule allows it (family_mould_allowed); a family mould's cost is kept as a range "
                                "between one single mould and both. Machines per process = summed machine hours / usable hours per machine "
                                f"({usable_h:.0f} h/month at {plant.max_loading_pct:g}% loading): tools are changed over between parts. "
                                "Per-part rows still show each part with its own tool and machine ('dedicated')."})
    return out


def production_plan(parts: list[PartIn], dfm, rs, *, volume_per_month: float, prefer: Optional[str] = None,
                    material: Optional[str] = None, scenarios: Optional[list[float]] = None, assumptions: Optional[dict] = None,
                    mirror_pairs: Optional[list[list[str]]] = None, family_mould_processes: Optional[set] = None) -> dict:
    """`mirror_pairs`: known mirror pairs as part numbers (e.g. the assembly importer's, any mirror plane); None = the bbox test about
    Y = 0 (generated designs). `family_mould_processes`: DFM process ids whose moulding family rule allows a mirror-pair family mould."""
    if dfm is None:
        raise DfmError("DFM_RULES_MISSING", f"Rule set {rs.ruleset_id} has no dfm_processes.yaml, so no process limits or cost model are defined.",
                       "Add config/rules/dfm_processes.yaml (shipped with DroneCAD) through the rule approval flow.")
    if not parts:
        raise DfmError("NO_PARTS", "There are no parts to plan.", "Confirm the upload (or wait for the design to be READY) first.")
    if not (volume_per_month > 0) or volume_per_month > 10_000_000:
        raise DfmError("BAD_VOLUME", f"Volume {volume_per_month!r} aircraft/month is not usable.", "Give a positive number up to 10,000,000.")
    if prefer is not None and prefer not in {p.id for p in dfm.processes}:
        raise DfmError("UNKNOWN_PROCESS", f"Process '{prefer}' is not defined in dfm_processes.yaml.",
                       f"Use one of: {', '.join(p.id for p in dfm.processes)}.")
    if material is not None:
        try:
            rs.material(material)
        except StopIteration:
            raise DfmError("UNKNOWN_MATERIAL", f"Material '{material}' is not defined in materials.yaml.", "Use a material id from the rule set.") from None
    vol = Volume(float(volume_per_month))
    pairs = mirror_pairs if mirror_pairs is not None else _bbox_mirror_pairs(parts)
    fam = set(family_mould_processes or ())
    rows = [plan_part(p, dfm, rs, vol, prefer, material) for p in progress.each(parts, "Costing parts and comparing processes")]
    asm = assembly_plan(parts, rows, dfm, vol)
    scen = []
    for v in (scenarios if scenarios is not None else dfm.plant.default_volumes_per_month_count):
        sv = Volume(float(v))
        srows = rows if float(v) == vol.per_month else [plan_part(p, dfm, rs, sv, prefer, material) for p in parts]
        sa = asm if float(v) == vol.per_month else assembly_plan(parts, srows, dfm, sv)
        t = _totals(srows, parts, dfm, sv, pairs, fam)
        scen.append({"aircraft_per_month": v, "aircraft_per_year": v * 12, **t, "takt_min": sa["takt_min"],
                     "operators_on_line": sa["operators_on_line"], "headcount_all_shifts": sa["headcount_all_shifts"],
                     "assembly_labour_eur_per_aircraft": sa["labour_eur_per_aircraft"],
                     "chosen": {r["part_no"]: r.get("chosen_process") for r in srows}})
    plant = dfm.plant
    used = sorted({o["rule_id"] for r in rows for o in r["options"]} | {plant.rule_id, dfm.assembly.rule_id}
                  | {o["cost"].get("price_rule_id") for r in rows for o in r["options"] if o["cost"].get("price_rule_id")})
    return {"disclaimer": DISCLAIMER, "ruleset_id": rs.ruleset_id, "placeholder_rules": "dfm_processes.yaml" in rs.placeholder_files,
            "volume": {"aircraft_per_month": vol.per_month, "aircraft_per_year": vol.per_year}, "preferred_process": prefer,
            "material_override": material, "parts": rows, "assembly": asm, "totals": _totals(rows, parts, dfm, vol, pairs, fam), "scenarios": scen,
            "mirror_pairs": pairs,
            "processes": [{"id": p.id, "rule_id": p.rule_id, "rule_version": p.version, "family": p.family, "intended_use": p.intended_use,
                           "machine": p.machine, "tooling_eur": [p.tooling_cost_min_eur, p.tooling_cost_max_eur],
                           "tooling_lead_time_weeks": p.tooling_lead_time_weeks, "tolerance_mm": p.achievable_tolerance_mm,
                           "min_wall_mm": p.min_wall_mm, "max_wall_mm": p.max_wall_mm, "min_draft_deg": p.min_draft_deg,
                           "max_rib_to_wall_ratio": p.max_rib_to_wall_ratio, "max_envelope_mm": p.max_envelope_mm,
                           "tool_life_shots": p.tool_life_shots_count, "cavities": p.cavities_count} for p in dfm.processes],
            "assumptions": {
                "plant": {"rule_id": plant.rule_id, "shifts_per_day": plant.shifts_per_day_count, "hours_per_shift": plant.hours_per_shift_h,
                          "working_days_per_month": plant.working_days_per_month_count, "oee_pct": plant.oee_pct,
                          "machine_hours_per_month": _r(plant.machine_hours_per_month, 1), "labour_rate_eur_per_h": plant.labour_rate_eur_per_h,
                          "tooling_amortisation_months": plant.tooling_amortisation_months_count, "max_loading_pct": plant.max_loading_pct},
                "cost_model": "unit = (material + machine + labour) x (1 + scrap) x [low, high factor] + tool sets x tooling [min, max] / "
                              "parts over the amortisation period; material = mass x price / utilisation; machine = cycle x rate / cavities; "
                              "cycle = fixed + k_cm3 x volume + k_dm2 x area + k_wall x wall^2; tool sets = max(for rate, for tool life)",
                "excluded": "overhead, logistics, quality cost, NRE, certification, purchased hardware price, margin, currency, inflation",
                "materials_gap": "materials.yaml has no PP / PA-GF grades yet; moulding also uses the nearest existing material ids (nylon_pa12, cf_nylon)",
                "stored": assumptions},
            "rule_ids_used": used}
