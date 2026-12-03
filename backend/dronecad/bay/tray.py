"""Tray travel needed to hold the CG in tolerance (WP-B1). Reuses the closed-form point-mass travel of dronecad.mass.balance.

For one mass case (total mass M, CG x_cg, pack mass m at x0, everything else fixed) the pack can sit anywhere in
    x in [x0 + M (lo - x_cg) / m,  x0 + M (hi - x_cg) / m]
and keep the CG inside [lo, hi] (balance.point_mass_travel). [lo, hi] is the design CG target band when the project has one (BAL-TGT-001),
otherwise the CG envelope shrunk by its warn margin (BAL-CG-001, as variants/balance_plan does). The window is clipped to the host's X
extent. The tray must reach, for every mass case, the window point nearest the wanted position; the travel needed is the span of those
positions together with the wanted position, compared with PBY-TRY-001 max_tray_travel_mm. For a payload range the CG is monotone in the
payload mass, so the two end cases are enough. Closed-form arithmetic on the entered masses: not a stability analysis.
"""
from __future__ import annotations

import math

from dronecad.mass.balance import MassItem, PointMass, ResolvedTarget, mass_properties, point_mass_travel

from .clearance import r2


def band(rep: dict) -> dict | None:
    """The CG band [lo, hi] (mm, X) the pack must keep the CG in, from a balance report: design target first, else the CG envelope."""
    dt = rep.get("design_target")
    if dt and dt.get("evaluable"):
        lo, hi = dt["band_x_mm"]
        return {"lo_mm": lo, "hi_mm": hi, "rule_id": dt["rule_id"], "rule_version": dt["rule_version"], "basis": "design CG target band (BAL-TGT-001)"}
    mac, env = rep.get("mac"), rep.get("envelope") or {}
    if mac and env.get("forward_x_mm") is not None:
        mg = env["warn_margin_pct_mac"] / 100.0 * mac["length_mm"]
        return {"lo_mm": env["forward_x_mm"] + mg, "hi_mm": env["aft_x_mm"] - mg, "rule_id": env["rule_id"], "rule_version": env["rule_version"],
                "basis": f"CG envelope {env['forward_limit_pct_mac']:g}-{env['aft_limit_pct_mac']:g} % MAC shrunk by the {env['warn_margin_pct_mac']:g} % warn margin (BAL-CG-001)"}
    return None


def case_window(rep: dict, *, name: str, mass_g: float, x0_mm: float, extent_mm: tuple[float, float]) -> dict:
    """Window of pack X positions that keeps the CG in the band for this case's balance report (the report includes the pack)."""
    b = band(rep)
    if b is None:
        return {"status": "NOT_RUN", "reason": "no CG band: the design has no CG target and no wing MAC reference for the CG envelope"}
    M, xcg = rep["total_mass_g"] * 1e-3, rep["cg_mm"][0] * 1e-3
    lo, hi = b["lo_mm"] * 1e-3, b["hi_mm"] * 1e-3
    rt = ResolvedTarget("x_mm", (lo + hi) / 2.0, (hi - lo) / 2.0, 0.0, "band", 1.0, b["rule_id"], b["rule_version"], "")
    props = mass_properties([MassItem("aircraft", M, (xcg, 0.0, 0.0))])
    row = point_mass_travel(props, rt, [PointMass(name, mass_g * 1e-3, (x0_mm * 1e-3, 0.0, 0.0))], (extent_mm[0] * 1e-3, extent_mm[1] * 1e-3))[0]
    feasible = row["within_modelled_extent"]
    needed = None
    if feasible:
        needed = min(max(x0_mm, row["reachable_min_x_mm"]), row["reachable_max_x_mm"])
    return {"status": "OK", "band_mm": [r2(b["lo_mm"]), r2(b["hi_mm"])], "band_rule_id": b["rule_id"], "band_basis": b["basis"],
            "window_mm": [row["min_x_mm"], row["max_x_mm"]], "reachable_mm": [row["reachable_min_x_mm"], row["reachable_max_x_mm"]] if feasible else None,
            "feasible": feasible, "needed_x_mm": None if needed is None else r2(needed), "move_mm": None if needed is None else r2(needed - x0_mm),
            "cg_x_mm": rep["cg_mm"][0], "total_mass_g": rep["total_mass_g"], "mass_g": mass_g}


def summary(tray_rule, cases: list[dict], x0_mm: float) -> dict:
    """Combine the mass cases: travel needed, detent positions, common window, verdict inputs. `cases` are case_window results plus a `key`."""
    out = {"rule_id": tray_rule.rule_id, "rule_version": tray_rule.version, "max_tray_travel_mm": tray_rule.max_tray_travel_mm,
           "detent_pitch_mm": tray_rule.detent_pitch_mm, "slot_width_mm": tray_rule.slot_width_mm, "wanted_x_mm": r2(x0_mm), "cases": cases}
    if any(c["status"] == "NOT_RUN" for c in cases):
        out.update(status="NOT_RUN", reason=cases[0].get("reason", ""), travel_needed_mm=None, range_x_mm=None, common_window_mm=None)
        return out
    bad = [c["key"] for c in cases if not c["feasible"]]
    if bad:
        out.update(status="INFEASIBLE", infeasible_cases=bad, travel_needed_mm=None, range_x_mm=None, common_window_mm=None)
        return out
    xs = [x0_mm] + [c["needed_x_mm"] for c in cases]
    lo, hi = min(xs), max(xs)
    travel = hi - lo
    cw = [max(c["reachable_mm"][0] for c in cases), min(c["reachable_mm"][1] for c in cases)]
    out.update(status="OK", range_x_mm=[r2(lo), r2(hi)], travel_needed_mm=r2(travel), within_max_travel=travel <= tray_rule.max_tray_travel_mm + 1e-9,
               detent_positions_count=int(math.floor(travel / tray_rule.detent_pitch_mm + 1e-9)) + 1,
               common_window_mm=[r2(cw[0]), r2(cw[1])] if cw[0] <= cw[1] else None,
               one_position_serves_all=cw[0] <= cw[1] + 1e-9, wanted_inside_every_window=all(abs(c["move_mm"]) <= 1e-9 for c in cases))
    return out
