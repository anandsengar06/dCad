"""Rule checks for the print method. Each finding names the rule that defines the limit, a 3D location and a fix.
These are RULE CHECKS against the configured rule set. They are not a structural analysis or a certification."""
from __future__ import annotations

from dronecad.generate.model import Finding

# a boolean overlap below this volume is numerical noise, not interference
INTERFERENCE_EPS_MM3 = 1e-3


def _check_rule(rs, check_type: str):
    return next((c for c in rs.checks.checks if c.check_type == check_type), None)


def _mk(status_on_fail: str, ok: bool, check: str, msg_ok: str, msg_bad: str, **kw) -> Finding:
    return Finding(check=check, status="PASS" if ok else status_on_fail, message=msg_ok if ok else msg_bad, **kw)


def run_print_checks(parts, rs, R, info, plates, infill_pct, kind: str = "wing", extra_findings=(), sections=None, supports_accepted=()) -> list[Finding]:
    """supports_accepted: part numbers whose supports a person accepted (design option, fix-it); their print.supports finding is PASS with that record."""
    F: list[Finding] = []
    proc, printer, mat = R.proc, R.printer, R.material
    printed = [p for p in parts if p.process == "print"]

    # --- material and printer
    F.append(Finding("print.material_on_printer", "PASS", f"{mat.id} is allowed on {printer.id} ({printer.rule_id}).", printer.rule_id, printer.version))
    F.append(Finding("print.nozzle", "PASS", f"{printer.nozzle_material} nozzle is suitable for {mat.id}" +
                     (" (abrasive material, hardened nozzle present)." if mat.requires_hardened_nozzle else "."), mat.rule_id, mat.version))

    # --- rule parameters vs process limits
    F.append(_mk("FAIL", R.skin.skin_thickness_mm >= proc.min_wall_thickness_mm, "print.min_wall",
                 f"Skin {R.skin.skin_thickness_mm:g} mm >= minimum wall {proc.min_wall_thickness_mm:g} mm.",
                 f"Skin {R.skin.skin_thickness_mm:g} mm is below the minimum wall {proc.min_wall_thickness_mm:g} mm.",
                 rule_id=proc.rule_id, rule_version=proc.version, suggested_fix="Increase skin_thickness_mm or lower min_wall_thickness_mm after process validation."))
    F.append(_mk("FAIL", R.rib.rib_thickness_mm >= proc.min_rib_thickness_mm, "print.min_rib",
                 f"Rib {R.rib.rib_thickness_mm:g} mm >= minimum rib {proc.min_rib_thickness_mm:g} mm.",
                 f"Rib {R.rib.rib_thickness_mm:g} mm is below the minimum rib {proc.min_rib_thickness_mm:g} mm.",
                 rule_id=proc.rule_id, rule_version=proc.version, suggested_fix="Increase rib_thickness_mm."))
    two_lines = 2 * proc.line_width_mm
    F.append(_mk("FAIL", R.skin.skin_thickness_mm >= two_lines, "print.perimeters",
                 f"Skin spans {R.skin.skin_thickness_mm / proc.line_width_mm:.1f} extrusion lines (>= 2).",
                 f"Skin {R.skin.skin_thickness_mm:g} mm is less than two extrusion lines ({two_lines:g} mm); it cannot print reliably.",
                 rule_id=R.skin.rule_id, rule_version=R.skin.version, suggested_fix="Raise skin_thickness_mm to at least two line widths."))
    F.append(_mk("FAIL", printer.min_layer_height_mm <= proc.layer_height_mm <= printer.max_layer_height_mm, "print.layer_height",
                 f"Layer height {proc.layer_height_mm:g} mm is within {printer.id}'s range {printer.min_layer_height_mm:g}-{printer.max_layer_height_mm:g} mm.",
                 f"Layer height {proc.layer_height_mm:g} mm is outside {printer.id}'s range {printer.min_layer_height_mm:g}-{printer.max_layer_height_mm:g} mm.",
                 rule_id=proc.rule_id, rule_version=proc.version, suggested_fix="Change layer_height_mm in processes.yaml or the printer profile."))
    tw = R.tongue.typed_parameters().tongue_width_mm
    F.append(_mk("WARN", tw >= 2 * printer.nozzle_diameter_mm, "print.min_feature",
                 f"Tongue width {tw:g} mm >= two nozzle diameters ({2 * printer.nozzle_diameter_mm:g} mm).",
                 f"Tongue width {tw:g} mm is under two nozzle diameters; it will be fragile.",
                 rule_id=R.tongue.rule_id, rule_version=R.tongue.version, suggested_fix="Increase tongue_width_mm."))

    # --- build volume, supports, orientation (per part)
    bad_fit = [p for p in printed if not p.orientation["fits"]]
    if bad_fit:
        for p in bad_fit:
            F.append(Finding("print.build_volume", "FAIL", f"{p.part_no} ({'x'.join(f'{v:.0f}' for v in p.orientation['size_mm'])} mm) does not fit {printer.id}.",
                             printer.rule_id, printer.version, p.part_no, suggested_fix="Use more segments or a larger printer."))
    else:
        F.append(Finding("print.build_volume", "PASS", f"All {len(printed)} printed parts fit the {printer.id} build volume "
                         f"{'x'.join(f'{v:g}' for v in printer.build_volume_mm)} mm (margin {proc.plate_margin_mm:g} mm).", printer.rule_id, printer.version))
    for p in printed:
        o = p.orientation
        if o["supports_needed"] and p.part_no in set(supports_accepted or ()):
            o["supports_accepted"] = True
            F.append(Finding("print.supports", "PASS", f"{p.part_no} needs supports in its best orientation ({o['build_direction']}): "
                             f"overhang {o['overhang_area_mm2']:.0f} mm2 beyond {proc.max_overhang_deg:g} deg, ~{o['support_volume_mm3'] / 1000:.1f} cm3. "
                             "Supports are accepted on this design version (print with tree supports).", proc.rule_id, proc.version, p.part_no))
        elif o["supports_needed"]:
            F.append(Finding("print.supports", "WARN", f"{p.part_no} needs supports in its best orientation ({o['build_direction']}): "
                             f"overhang {o['overhang_area_mm2']:.0f} mm2 beyond {proc.max_overhang_deg:g} deg, ~{o['support_volume_mm3'] / 1000:.1f} cm3.",
                             proc.rule_id, proc.version, p.part_no, suggested_fix="Accept supports (tree supports recommended), or change the design so internal ceilings are self-supporting."))
        if o["span_is_build_direction"]:
            F.append(Finding("print.layer_direction", "WARN", f"{p.part_no} prints with layers stacked along the span.", proc.rule_id, proc.version, p.part_no,
                             suggested_fix="Check whether another orientation fits."))
    if printed and not any(f.check == "print.supports" for f in F):
        F.append(Finding("print.supports", "PASS", "No part needs supports in its best orientation.", proc.rule_id, proc.version))
    F.append(Finding("print.plates", "PASS", f"{len(printed)} printed parts arranged on {len(plates)} plate(s).", printer.rule_id, printer.version))

    # --- interference between mated parts (assembled positions)
    chk = _check_rule(rs, "interference")
    sev = chk.severity_on_fail if chk else "FAIL"
    rid, rver = (chk.rule_id, chk.version) if chk else (None, None)
    pairs = [(parts[i], parts[j]) for i in range(len(parts)) for j in range(i + 1, len(parts))]
    max_depth = float(chk.parameters.get("max_interference_mm", 0.05)) if chk else 0.05
    worst = None
    n_checked = 0
    for a, b in pairs:
        ba, bb = a.shape.BoundingBox(), b.shape.BoundingBox()
        if ba.xmax < bb.xmin or bb.xmax < ba.xmin or ba.ymax < bb.ymin or bb.ymax < ba.ymin or ba.zmax < bb.zmin or bb.zmax < ba.zmin:
            continue
        n_checked += 1
        common = a.shape.intersect(b.shape)
        v = common.Volume() if common.Solids() else 0.0
        depth = 2 * v / common.Area() if v > INTERFERENCE_EPS_MM3 else 0.0           # exact for a slab: V = d*A, Area = 2A
        if depth > max_depth:
            c = common.Center()
            F.append(Finding("geometry.interference", sev, f"{a.part_no} and {b.part_no} overlap by {v:.1f} mm3 (about {depth:.3f} mm deep; rule limit {max_depth:g} mm).", rid, rver, a.part_no,
                             [round(c.x, 1), round(c.y, 1), round(c.z, 1)], "Increase fit clearance in the rule set or move the feature."))
            worst = v
    if worst is None:
        F.append(Finding("geometry.interference", "PASS", f"No interference between mated parts ({n_checked} touching pairs checked; tongue/groove, spar, dowels).", rid, rver))

    # --- mass budgets (per section; wings are mirrored; assemblies also get a total)
    mchk = _check_rule(rs, "mass_budget")
    msev = mchk.severity_on_fail if mchk else "WARN"
    if sections is None:
        sections = [{"section": "fuselage" if kind == "fuselage" else "wing", "prefix": "", "mirror": 1 if kind == "fuselage" else 2}]
    total_g = 0.0
    for sec in sections:
        mine = [p for p in parts if p.part_no.startswith(sec["prefix"])] if sec["prefix"] else parts
        g = sec["mirror"] * sum(p.mass_kg * p.qty for p in mine) * 1000
        total_g += g
        mb = next((b for b in rs.mass_budget.section_budgets if b.section == sec["section"]), None)
        if not mb:
            continue
        allowed = mb.max_mass_g * (1 + mb.tolerance_pct / 100.0)
        what = "Fuselage (structure only)" if sec["section"] == "fuselage" else f"{sec['section'].replace('_', ' ').title()} ({sec['mirror']} panels, structure only)"
        F.append(_mk(msev, g <= allowed, "mass.section_budget",
                     f"{what} {g:.0f} g <= budget {mb.max_mass_g:g} g (+{mb.tolerance_pct:g}%).",
                     f"{what} {g:.0f} g exceeds budget {mb.max_mass_g:g} g (+{mb.tolerance_pct:g}%) by {g - allowed:.0f} g.",
                     rule_id=mb.rule_id, rule_version=mb.version,
                     suggested_fix="Lower infill, thin the skin within rule limits, add lightening holes, or use a lighter material."))
    if len(sections) > 1:
        tb = rs.mass_budget.total_budget
        allowed = tb.max_empty_mass_g * (1 + tb.tolerance_pct / 100.0)
        F.append(_mk(msev, total_g <= allowed, "mass.total_budget",
                     f"Airframe structure {total_g:.0f} g <= empty-mass budget {tb.max_empty_mass_g:g} g (+{tb.tolerance_pct:g}%), before motors, battery and avionics.",
                     f"Airframe structure {total_g:.0f} g exceeds the empty-mass budget {tb.max_empty_mass_g:g} g (+{tb.tolerance_pct:g}%).",
                     rule_id=tb.rule_id, rule_version=tb.version, suggested_fix="Reduce structural mass; components are not included yet."))
    F.extend(extra_findings)
    F.append(Finding("analysis.structural", "WARN", "Structural strength and deflection are NOT analysed. These are rule checks only; "
                     "connect an FEA provider for structural verification.", None, None,
                     suggested_fix="Do not treat PASS results as airworthiness or structural approval."))
    return F
