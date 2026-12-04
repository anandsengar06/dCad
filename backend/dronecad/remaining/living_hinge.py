"""Living (integral thin-web) hinge for printed and EPP control surfaces (rule RMN-LHG-001). Deterministic, flags only.

A strip of thickness t bent uniformly through the angle theta over the flex length L has the radius of curvature R = L / theta, so its surface strain
is eps = (t / 2) / R = t * theta / (2 L). The rule lists the allowable strain per material and process; the check compares, flags the margin and
solves the other way (largest deflection for the chosen strip, shortest flex length for the wanted deflection). The strain figure says nothing about
fatigue life, creep, temperature or moulding / print quality: the first article decides. For printing, a hinge only works with the layer lines running
ALONG the hinge axis (print the surface flat); a hinge printed standing up delaminates.
"""
from __future__ import annotations

import math

from . import RemainingError


def strain_pct(thickness_mm: float, flex_length_mm: float, deflection_deg: float) -> float:
    return 100.0 * thickness_mm * math.radians(abs(deflection_deg)) / (2.0 * flex_length_mm)


def check(rules, *, material: str, process: str, thickness_mm: float | None = None, flex_length_mm: float | None = None,
          deflection_deg: float | None = None, span_mm: float | None = None, printed_flat: bool | None = None) -> dict:
    """`rules` = RmnLivingHinge. Missing numbers take the rule defaults. Raises RemainingError for an unknown / unruled material."""
    if process not in ("print", "epp"):
        raise RemainingError("LIVING_HINGE_BAD_PROCESS", f"Process '{process}' is not 'print' or 'epp'.", "Living hinges are rule-checked for printed and EPP control surfaces.")
    lim = rules.limit_for(material, process)
    if lim is None:
        have = sorted({f"{m.material} ({m.process})" for m in rules.materials})
        raise RemainingError("LIVING_HINGE_MATERIAL_NOT_RULED", f"No allowable strain for '{material}' ({process}) in {rules.rule_id}. Ruled: {', '.join(have)}.",
                             "Print a hinge coupon, measure, and have engineers add the material to remaining.yaml through the rule approval flow. The app never guesses an allowable strain.")
    t = float(thickness_mm) if thickness_mm is not None else float(rules.hinge_thickness_mm)
    L = float(flex_length_mm) if flex_length_mm is not None else float(rules.flex_length_mm)
    th = float(deflection_deg) if deflection_deg is not None else float(rules.max_deflection_deg)
    for name, v in (("thickness_mm", t), ("flex_length_mm", L), ("deflection_deg", th)):
        if not (v > 0) or not math.isfinite(v):
            raise RemainingError("LIVING_HINGE_BAD_INPUT", f"{name} must be a positive number.", "Use the rule default by leaving it out.")
    eps = strain_pct(t, L, th)
    util = eps / lim.allowable_strain_pct
    max_defl = math.degrees(2.0 * L * (lim.allowable_strain_pct / 100.0) / t)
    min_L = t * math.radians(th) / (2.0 * (lim.allowable_strain_pct / 100.0))
    rid = rules.rule_id
    F: list[dict] = []

    def add(check_, status, code, message, hint=""):
        F.append({"check": f"living_hinge.{check_}", "status": status, "code": code, "message": message, "hint": hint, "rule_id": rid})
    if util > 1.0:
        add("strain", "FAIL", "LIVING_HINGE_STRAIN_EXCEEDED", f"Surface strain {eps:.2f} % at +/-{th:g} deg exceeds the allowable {lim.allowable_strain_pct:g} % for {material} ({process}). "
            f"This strip allows about +/-{max_defl:.0f} deg; for +/-{th:g} deg the flex length must be at least {min_L:.1f} mm.", "Make the web thinner, the flex zone longer, or reduce the deflection.")
    elif util > rules.warn_utilisation_ratio:
        add("strain", "WARN", "LIVING_HINGE_STRAIN_HIGH", f"Surface strain {eps:.2f} % is {100 * util:.0f} % of the allowable {lim.allowable_strain_pct:g} % ({material}, {process}); the rule warns above {100 * rules.warn_utilisation_ratio:.0f} %. "
            f"The strip allows about +/-{max_defl:.0f} deg.", "Lengthen the flex zone for margin; strain says nothing about fatigue life.")
    else:
        add("strain", "PASS", "LIVING_HINGE_STRAIN_OK", f"Surface strain {eps:.2f} % at +/-{th:g} deg is {100 * util:.0f} % of the allowable {lim.allowable_strain_pct:g} % ({material}, {process}). "
            f"The strip allows about +/-{max_defl:.0f} deg. Fatigue life is not assessed.")
    if t + 1e-12 < lim.min_thickness_mm:
        add("thickness", "FAIL", "LIVING_HINGE_TOO_THIN", f"Web thickness {t:g} mm is below the {lim.min_thickness_mm:g} mm minimum for {material} ({process}): it cannot be made reliably.", "Increase the web thickness.")
    else:
        add("thickness", "PASS", "LIVING_HINGE_THICKNESS_OK", f"Web thickness {t:g} mm is at least the {lim.min_thickness_mm:g} mm minimum for {material} ({process}).")
    if th > rules.max_deflection_deg + 1e-9:
        add("deflection", "WARN", "LIVING_HINGE_DEFLECTION_ABOVE_RULE", f"+/-{th:g} deg is above the rule's design deflection of +/-{rules.max_deflection_deg:g} deg.", "Check a coupon at this deflection before relying on it.")
    if process == "print":
        if rules.print_flat_required and printed_flat is False:
            add("orientation", "FAIL", "LIVING_HINGE_PRINT_ORIENTATION", "The hinge would be printed standing up, so the layer lines cross the hinge axis and the web delaminates when bent.",
                "Print the control surface flat with the hinge axis along the layer lines.")
        elif rules.print_flat_required:
            add("orientation", "PASS" if printed_flat else "WARN", "LIVING_HINGE_PRINT_FLAT" if printed_flat else "LIVING_HINGE_PRINT_ORIENTATION_UNKNOWN",
                "Print orientation: flat, layer lines along the hinge axis (rule requires it)." if printed_flat else
                "The rule requires the control surface to be printed flat (layer lines along the hinge axis); the print orientation is not known here.", "" if printed_flat else "Confirm the orientation in the slicer.")
    worst = "FAIL" if any(f["status"] == "FAIL" for f in F) else "WARN" if any(f["status"] == "WARN" for f in F) else "PASS"
    return {"rule_id": rid, "material": material, "process": process, "thickness_mm": t, "flex_length_mm": L, "deflection_deg": th, "span_mm": span_mm,
            "strain_pct": round(eps, 4), "allowable_strain_pct": lim.allowable_strain_pct, "utilisation_ratio": round(util, 4),
            "max_deflection_deg": round(max_defl, 2), "min_flex_length_mm": round(min_L, 3), "verdict": worst, "findings": F,
            "geometry": {"web_thickness_mm": t, "flex_length_mm": L, "web_span_mm": span_mm, "note": "Web centred on the hinge line; solid pads of at least the process minimum wall each side."}}


def coupon_solid(rules, *, thickness_mm: float | None = None, flex_length_mm: float | None = None, width_mm: float = 20.0, pad_mm: float = 12.0, pad_height_mm: float = 4.0):
    """Printable bend-test coupon: two pads joined by the web (hinge axis along Y, web at the bottom face so it prints flat). Returns a CadQuery solid."""
    import cadquery as cq
    t = float(thickness_mm if thickness_mm is not None else rules.hinge_thickness_mm)
    L = float(flex_length_mm if flex_length_mm is not None else rules.flex_length_mm)
    if t >= pad_height_mm:
        raise RemainingError("LIVING_HINGE_BAD_INPUT", f"Web thickness {t:g} mm is not below the coupon pad height {pad_height_mm:g} mm.", "Use a thinner web.")
    a = cq.Workplane("XY").box(pad_mm, width_mm, pad_height_mm, centered=False).translate((-pad_mm - L / 2, 0, 0))
    b = cq.Workplane("XY").box(pad_mm, width_mm, pad_height_mm, centered=False).translate((L / 2, 0, 0))
    web = cq.Workplane("XY").box(L, width_mm, t, centered=False).translate((-L / 2, 0, 0))
    return a.union(web).union(b).val()
