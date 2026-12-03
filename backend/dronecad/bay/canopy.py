"""Canopy opening check against the largest swappable battery or payload (CNP-OPN-001), WP-B1. Check only: no opening is generated.

The opening must cover the largest item that is swapped through it, plus the battery clearance on both sides of each dimension and the
finger / tool clearance on every side (both rule values from canopy.yaml). "Largest" = the element-wise maximum of the swollen pack sizes
of the item and every swap candidate in the bay orientation (so no candidate is left out); the X extent also includes the tray travel
when the item is loaded through the top or the side. Plan axes of the opening by swap direction:
    top  -> (X length, Y width)      side -> (X length, Z height)      rear -> (Y width, Z height)
required = dimension + 2 x battery_clearance_mm + 2 x finger_tool_clearance_mm, at least min_opening_length_mm / min_opening_width_mm.
Frames, the root joint, the connector zone, antenna keep-outs and the structure around the opening are NOT checked here (no geometry):
those need the generated bay. avionics_reach_mm is not used in B1.
"""
from __future__ import annotations

from . import BayError
from .clearance import r2

PLAN_AXES = {"top": (0, 1), "side": (0, 2), "rear": (1, 2)}


def required_opening(cn, *, largest_mm: list[float], travel_mm: float, direction: str, opening: dict | None) -> dict:
    op = cn.opening
    if direction not in PLAN_AXES:
        raise BayError("BAY_INPUT_INVALID", f"swap direction '{direction}' is not valid.", "Use top, side or rear.", 422)
    if direction not in op.swap_directions_allowed:
        raise BayError("CANOPY_DIRECTION_NOT_ALLOWED", f"Swap direction '{direction}' is not allowed by {op.rule_id} (allowed: {', '.join(op.swap_directions_allowed)}).",
                       "Choose an allowed direction or ask engineering to change the rule through the approval flow.", 422)
    a0, a1 = PLAN_AXES[direction]
    sizes = list(largest_mm)
    if direction in ("top", "side"):
        sizes[0] += travel_mm
    per_side = op.battery_clearance_mm
    tool = op.finger_tool_clearance_mm
    dims = []
    for a in (a0, a1):
        raw = sizes[a]
        req = raw + 2 * per_side + 2 * tool
        dims.append({"axis": "XYZ"[a], "item_mm": r2(raw), "battery_clearance_both_sides_mm": r2(2 * per_side), "finger_tool_both_sides_mm": r2(2 * tool), "required_mm": r2(req)})
    req_l = max(dims[0]["required_mm"], op.min_opening_length_mm)
    req_w = max(dims[1]["required_mm"], op.min_opening_width_mm)
    out = {"rule_id": op.rule_id, "rule_version": op.version, "direction": direction, "plan_axes": ["XYZ"[a0], "XYZ"[a1]], "largest_item_mm": [r2(v) for v in largest_mm],
           "tray_travel_included_mm": r2(travel_mm if direction in ("top", "side") else 0.0), "dimensions": dims,
           "min_opening_mm": [op.min_opening_length_mm, op.min_opening_width_mm], "required_mm": [r2(req_l), r2(req_w)],
           "corner_radius_mm": op.corner_radius_mm, "given_mm": None, "shortfall_mm": None, "status": "REPORT"}
    if opening and opening.get("length_mm") is not None and opening.get("width_mm") is not None:
        gl, gw = float(opening["length_mm"]), float(opening["width_mm"])
        sl, sw = max(req_l - gl, 0.0), max(req_w - gw, 0.0)
        if sl < 1e-9:
            sl = 0.0
        if sw < 1e-9:
            sw = 0.0
        out.update(given_mm=[r2(gl), r2(gw)], shortfall_mm=[r2(sl), r2(sw)], status="PASS" if sl == 0.0 and sw == 0.0 else "FAIL")
    return out
