"""One battery position for every variant (VAR-BAL-001). Pure interval arithmetic on the balance results of each variant.

For a variant with total mass M (battery included), CG x_cg and a battery of mass m at x_b0, moving only the battery to x_b
moves the CG to  x(x_b) = x_cg + m (x_b - x_b0) / M.  The CG must stay inside the envelope shrunk by the warn margin
(BAL-CG-001):  le + L (fwd + margin)/100 <= x <= le + L (aft - margin)/100, so the allowed battery positions are the interval
    x_b in [x_b0 + (x_lo - x_cg) M / m,  x_b0 + (x_hi - x_cg) M / m].
The intersection of the variants' intervals is where ONE battery position balances all of them. When it is empty the gap
between the intervals is the travel an adjustable battery tray would need; it is compared with max_battery_position_spread_mm.
Suggestion only: nothing is moved or saved (same contract as the balance module's suggestion).
"""
from __future__ import annotations

from . import finding


def _r(v, n=1):
    return None if v is None else round(float(v), n)


def battery_name(point_masses: list[dict], wanted: str) -> str | None:
    """The point mass named like the rule's battery_point_mass_name (case-insensitive, contains), else the heaviest."""
    if not point_masses:
        return None
    w = wanted.strip().lower()
    for p in point_masses:
        if str(p.get("name", "")).strip().lower() == w:
            return p["name"]
    for p in point_masses:
        if w in str(p.get("name", "")).lower():
            return p["name"]
    return max(point_masses, key=lambda p: float(p.get("mass_g") or 0))["name"]   # max keeps the first of equal masses


def plan(variants: list[dict], envelope: dict, rule, reference: str) -> dict:
    """variants: [{key, total_mass_g, cg_x_mm, mac: {le_x_mm, length_mm} | None, battery: {name, mass_g, x_mm} | None}]
    envelope: {forward_limit_pct_mac, aft_limit_pct_mac, warn_margin_pct_mac}."""
    out = {"rule_id": rule.rule_id, "rule_version": rule.version, "status": None, "battery": None, "reference_x_mm": None,
           "common_x_mm": None, "window_mm": None, "gap_mm": None, "tray_range_mm": None, "per_variant": [], "text": "",
           "note": "Suggestion only: nothing is moved or saved. Check the battery fits at the position, then update the point masses."}
    fwd, aft, mg = envelope["forward_limit_pct_mac"], envelope["aft_limit_pct_mac"], envelope["warn_margin_pct_mac"]
    rows, skipped = [], []
    for v in variants:
        if not v.get("mac") or not v.get("battery") or v.get("total_mass_g") in (None, 0) or v.get("cg_x_mm") is None:
            why = ("no balance result (no READY design)" if v.get("total_mass_g") in (None, 0) or v.get("cg_x_mm") is None else
                   "no MAC reference" if not v.get("mac") else "no battery point mass")
            skipped.append({"key": v["key"], "reason": why})
            continue
        M, m = v["total_mass_g"], v["battery"]["mass_g"]
        le, L, xcg, xb0 = v["mac"]["le_x_mm"], v["mac"]["length_mm"], v["cg_x_mm"], v["battery"]["x_mm"]
        x_lo, x_hi = le + L * (fwd + mg) / 100.0, le + L * (aft - mg) / 100.0
        lo, hi = xb0 + (x_lo - xcg) * M / m, xb0 + (x_hi - xcg) * M / m
        rows.append({"key": v["key"], "M": M, "m": m, "le": le, "L": L, "xcg": xcg, "xb0": xb0, "lo": lo, "hi": hi,
                     "battery": v["battery"]["name"]})
    out["skipped"] = skipped
    if not rows:
        why = "; ".join(f"{s['key']}: {s['reason']}" for s in skipped) or "no variants"
        out.update(status="NOT_RUN", text=f"No common battery position can be computed ({why}). Enter a battery point mass in the shared "
                                          "inputs (point_masses) of a wing variant set.")
        out["finding"] = finding("variant.balance.battery_position", "WARN", out["text"], rule, reference=reference,
                                 fix="Add the battery as a point mass and propagate it to every variant.")
        return out
    ref = next((r for r in rows if r["key"] == reference), rows[0])
    xr = ref["xb0"]
    out["battery"], out["reference_x_mm"] = ref["battery"], _r(xr)
    lo, hi = max(r["lo"] for r in rows), min(r["hi"] for r in rows)
    pct = lambda r, x: 100.0 * (x - r["le"]) / r["L"]
    cg_at = lambda r, xb: r["xcg"] + r["m"] * (xb - r["xb0"]) / r["M"]
    if lo <= hi:
        common = min(max(xr, lo), hi)
        out.update(common_x_mm=_r(common), window_mm=[_r(lo), _r(hi)], gap_mm=0.0, status="PASS")
        needed = {r["key"]: common for r in rows}
        moved = abs(common - xr) > 1e-9
        out["text"] = (f"One battery position balances every variant: x {common:.1f} mm (allowed window {lo:.1f}-{hi:.1f} mm)"
                       + (f"; move the battery {abs(common - xr):.1f} mm {'aft' if common > xr else 'forward'} from x {xr:.1f} mm." if moved
                          else "; the current position already works."))
        st = "PASS"
    else:
        gap = lo - hi
        needed = {r["key"]: min(max(xr, r["lo"]), r["hi"]) for r in rows}
        tray = [min(needed.values()), max(needed.values())]
        st = "PASS" if gap <= rule.max_battery_position_spread_mm else rule.severity_on_spread
        out.update(gap_mm=_r(gap), tray_range_mm=[_r(tray[0]), _r(tray[1])], status=st)
        out["text"] = (f"No single battery position balances every variant: the allowed windows are {gap:.1f} mm apart "
                       f"(limit {rule.max_battery_position_spread_mm:g} mm, {rule.rule_id}). Battery positions per variant: "
                       + ", ".join(f"{k} x {needed[k]:.1f} mm" for k in sorted(needed))
                       + (". An adjustable battery tray covering this range serves all variants." if st == "PASS" else
                          ". Re-balance with ballast per variant or move heavy items in the heavier variant."))
    for r in rows:
        xb = needed[r["key"]]
        out["per_variant"].append({"key": r["key"], "battery_x_now_mm": _r(r["xb0"]), "window_mm": [_r(r["lo"]), _r(r["hi"])],
                                   "battery_x_needed_mm": _r(xb), "move_mm": _r(xb - r["xb0"]),
                                   "cg_pct_mac_now": _r(pct(r, r["xcg"]), 2), "cg_pct_mac_after": _r(pct(r, cg_at(r, xb)), 2)})
    out["finding"] = finding("variant.balance.battery_position", st, out["text"], rule, reference=reference,
                             fix="" if st == "PASS" else "Add ballast per variant (see each variant's balance suggestion) or reduce the mass difference.",
                             details={"window_mm": out["window_mm"], "gap_mm": out["gap_mm"]})
    return out
