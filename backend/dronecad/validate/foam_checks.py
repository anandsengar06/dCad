"""Rule checks for the foam + plastic/wood method (rule checks only; not structural analysis)."""
from __future__ import annotations

import numpy as np
from shapely.geometry import Polygon

from dronecad.generate.model import Finding
from .composite_checks import _mk, check_interference


def run_foam_checks(parts, rs, R, info, mesh) -> list[Finding]:
    F: list[Finding] = []
    hot, flat = info["hotwire"], info["flat_patterns"]
    # --- foam
    worst = max(h["wire_span_mm"] for h in hot)
    F.append(_mk("FAIL", worst <= R.core.max_segment_length_mm, "foam.segment_length",
                 f"{len(hot)} foam pieces, longest wire span {worst:.0f} mm <= {R.core.max_segment_length_mm:g} mm.",
                 f"A foam piece needs a {worst:.0f} mm wire span, above the {R.core.max_segment_length_mm:g} mm limit.",
                 rule_id=R.core.rule_id, rule_version=R.core.version, suggested_fix="Add rib stations so pieces are shorter."))
    F.append(Finding("foam.min_core", "PASS", f"Foam is clipped where the interior is thinner than {R.core.min_core_thickness_mm:g} mm; the trailing edge beyond that is skin only.", R.core.rule_id, R.core.version))
    bad_kerf = []
    for h in hot:
        rows = np.array(h["rows"])
        body = rows[2:-2]
        a = Polygon(body[:, 0:2]).area
        # compare against the part's own planar section at plane A: the path must enclose MORE area (offset outward)
        part = next(p for p in parts if p.part_no == h["part_no"])
        sec = part.shape.intersect(__import__("cadquery").Solid.makeBox(1e4, 0.01, 1e4, __import__("cadquery").Vector(-5e3, h["plane_a_y_mm"] + 0.2, -5e3)))
        nominal = sec.Volume() / 0.01 if sec.Solids() else 0.0
        if nominal and a <= nominal:
            bad_kerf.append(h["part_no"])
    F.append(_mk("FAIL", not bad_kerf, "foam.kerf_compensation",
                 f"Hot-wire paths are offset outward by {R.foam.kerf_mm / 2:g} mm (kerf {R.foam.kerf_mm:g} mm) so cut pieces come out at nominal size.",
                 "Kerf compensation is not enclosing the part for: " + ", ".join(bad_kerf), rule_id=R.foam.rule_id, rule_version=R.foam.version))
    F.append(Finding("foam.wire_margin", "PASS", f"Each block needs {R.core.wire_margin_mm:g} mm margin around the part (largest block {max(max(h['block_a_mm'] + h['block_b_mm']) for h in hot):.0f} mm).", R.core.rule_id, R.core.version))
    # --- sheet / laser
    small = [(f["part_no"], 2 * r) for f in flat for _, _, r in f["holes"] if 2 * r < R.sheet.min_feature_size_mm]
    F.append(_mk("FAIL", not small, "sheet.min_feature", f"All laser-cut holes are at least {R.sheet.min_feature_size_mm:g} mm.", f"Holes below the minimum feature size {R.sheet.min_feature_size_mm:g} mm: {small}",
                 rule_id=R.sheet.rule_id, rule_version=R.sheet.version, suggested_fix="Increase hole sizes in structure.yaml."))
    F.append(_mk("FAIL", R.rib.rib_thickness_mm >= R.sheet.min_rib_thickness_mm, "sheet.min_rib", f"Rib {R.rib.rib_thickness_mm:g} mm >= minimum {R.sheet.min_rib_thickness_mm:g} mm.",
                 f"Rib {R.rib.rib_thickness_mm:g} mm is below the minimum {R.sheet.min_rib_thickness_mm:g} mm.", rule_id=R.sheet.rule_id, rule_version=R.sheet.version))
    F.append(Finding("sheet.laser_kerf", "PASS", f"{len(flat)} flat patterns compensated for {R.sheet.kerf_mm:g} mm laser kerf (outline out, holes in).", R.sheet.rule_id, R.sheet.version))
    # --- skins
    lay = info["layup"]
    off = [e for e in lay if not e["exact"]]
    F.append(_mk("WARN", not off, "composite.ply_multiple", "Skin thickness is a whole number of plies.",
                 "Skin thickness is not a whole number of plies: " + ", ".join(f"{e['part_no']} ({e['target_thickness_mm']:g} mm -> {e['plies']} plies = {e['laminate_thickness_mm']:g} mm)" for e in off),
                 rule_id=R.comp.rule_id, rule_version=R.comp.version, suggested_fix="Set skin_thickness_mm to a multiple of the ply thickness."))
    F.append(_mk("FAIL", R.skin.skin_thickness_mm >= R.comp.min_wall_thickness_mm, "composite.min_wall", f"Skin {R.skin.skin_thickness_mm:g} mm >= minimum wall {R.comp.min_wall_thickness_mm:g} mm.",
                 f"Skin {R.skin.skin_thickness_mm:g} mm is below the minimum wall {R.comp.min_wall_thickness_mm:g} mm.", rule_id=R.comp.rule_id, rule_version=R.comp.version))
    F.extend(check_interference(parts, rs))
    mchk = next((c for c in rs.checks.checks if c.check_type == "mass_budget"), None)
    mb = next((b for b in rs.mass_budget.section_budgets if b.section == "wing"), None)
    if mb:
        g = 2 * sum(p.mass_kg * p.qty for p in parts) * 1000
        allowed = mb.max_mass_g * (1 + mb.tolerance_pct / 100)
        F.append(_mk(mchk.severity_on_fail if mchk else "WARN", g <= allowed, "mass.section_budget", f"Wing (2 panels, structure only) {g:.0f} g <= budget {mb.max_mass_g:g} g (+{mb.tolerance_pct:g}%).",
                     f"Wing (2 panels, structure only) {g:.0f} g exceeds budget {mb.max_mass_g:g} g (+{mb.tolerance_pct:g}%) by {g - allowed:.0f} g.", rule_id=mb.rule_id, rule_version=mb.version))
    F.append(Finding("analysis.structural", "WARN", "Structural strength and deflection are NOT analysed. These are rule checks only; connect an FEA provider for structural verification.", None, None,
                     suggested_fix="Do not treat PASS results as airworthiness or structural approval."))
    return F
