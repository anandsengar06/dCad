"""Orchestrator for the foam + plastic/wood method."""
from __future__ import annotations

from dronecad.rules.ruleset import RuleSet

from .foam_wing import generate_foam_lifting_surface
from .model import DesignResult


def build_foam_design(solid, mesh, rs: RuleSet, base_no: str, components=None, control_surfaces=None) -> DesignResult:
    """components: placements to install ({component_id, label, span_frac, chord_frac, rotate_90}); pockets, hatch, cable
    channel, laser flat patterns, parts, mass and documents all follow from them.
    control_surfaces: [{name, polygon_mm} or {name, span_from_frac, span_to_frac, hinge_chord_frac}] (same format as printed wings),
    split from the wing at the hinge line with printed pin-hinge fittings (control_surface_cf.py)."""
    from dronecad.validate.foam_checks import run_foam_checks
    cs_specs = None
    if control_surfaces:                           # bad control-surface input fails before any CAD work
        from .control_surface import CSSpec
        cs_specs = CSSpec.parse(control_surfaces, mesh)
    parts, notes, info = generate_foam_lifting_surface(solid, mesh, rs, base_no)
    R = info["rules"]
    extra, placed = [], []
    if components:
        from .components import Placement
        from .components_cf import integrate_components_cf
        extra, placed = integrate_components_cf(parts, mesh, rs, R, info, Placement.parse(components), base_no, "foam_plastic")
        notes = list(notes) + [f"{len(placed)} component(s) installed: " + ", ".join(c["label"] for c in placed) + ". Foam pockets are cut after the hot-wire cut."]
    cs_sum = []
    if control_surfaces:                           # control surfaces after components: they are checked against the installed components
        from .control_surface_cf import integrate_control_surfaces_cf
        cs_f, cs_sum = integrate_control_surfaces_cf(parts, solid, mesh, rs, R, info, cs_specs, base_no, "foam_plastic", placed)
        extra = list(extra) + cs_f
        notes = list(notes) + [f"{len(cs_sum)} control surface(s) generated: " + ", ".join(c["name"] for c in cs_sum) + ". Hinge hardware (lugs, nose, horn) is printed and bonded in (JNT-HNG-001)."]
        notes = list(notes) + ["Control-surface foam pieces are cut from the hot-wire pieces along the hinge line as a secondary operation."]
    for p in parts:
        if p.mass_kg is not None:                  # purchased components / screws carry their rule mass
            continue
        m = rs.material(p.material_id)
        vol = p.shape.Volume()
        p.mass_kg = vol * 1e-9 * m.density_kg_m3 * (1 + m.mass_allowance_pct / 100.0)
        p.mass_note = f"{vol / 1000:.2f} cm3 x {m.density_kg_m3:g} kg/m3 (+{m.mass_allowance_pct:g}% allowance, {m.rule_id})"
    findings = list(extra) + run_foam_checks(parts, rs, R, info, mesh)
    made = sum(p.mass_kg for p in parts if p.process != "purchased")
    bought = sum(p.mass_kg * p.qty for p in parts if p.process == "purchased")
    counts = {s: sum(1 for f in findings if f.status == s) for s in ("PASS", "WARN", "FAIL")}
    summary = {"kind": "foam_plastic", "method": "foam_plastic", "printer_id": None, "material_id": f"{R.core_mat.id} / {R.skin_mat.id} / {R.rib_mat.id}", "segments": len(info["hotwire"]),
               "cuts_y_mm": [], "infill_pct": None, "printed_mass_kg": made, "made_mass_kg": made, "purchased_mass_kg": bought, "panel_mass_kg": made + bought, "plates": 0,
               "findings": counts, "section": "wing", "mirror_factor": 2, "parts_count": len(parts), "ribs": sum(1 for p in parts if p.kind == "rib"),
               "foam_pieces": len(info["hotwire"]), "total_plies": sum(e["plies"] for e in info["layup"]), "layup": info["layup"], "mould_split": info["mould_split"],
               "hotwire": [{k: v for k, v in h.items() if k != "rows"} for h in info["hotwire"]],
               "flat": [{"part_no": f["part_no"], "holes": len(f["holes"]) - 1, "kerf_mm": f["kerf_mm"]} for f in info["flat_patterns"]], "spar_axis_mm": info["axis"]}
    if components:
        summary["components"] = placed
    if control_surfaces:
        by_no = {p.part_no: p for p in parts}
        for c in cs_sum:
            c["mass_g"] = round(sum(by_no[n].mass_kg * by_no[n].qty for n in c["parts"] if n in by_no) * 1000, 2)
        summary["control_surfaces"] = cs_sum
    return DesignResult(parts=parts, findings=findings, notes=notes, summary=summary, plates=[], extra={"hotwire": info["hotwire"], "flat_patterns": info["flat_patterns"]})
