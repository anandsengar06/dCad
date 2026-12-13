"""Orchestrator for the composite method: generate -> mass -> validation -> summary (incl. ply schedule, mould lines)."""
from __future__ import annotations

from dronecad.rules.ruleset import RuleSet

from .composite_wing import generate_composite_lifting_surface
from .model import DesignResult


def build_composite_design(solid, mesh, rs: RuleSet, base_no: str, components=None, control_surfaces=None, wingtip=None, part_class: str = "wing",
                           supports_accepted=()) -> DesignResult:
    """components: placements to install ({component_id, label, span_frac, chord_frac, rotate_90}); the CAD, parts, mass,
    ply schedule and documents all follow from them.
    control_surfaces: [{name, polygon_mm} or {name, span_from_frac, span_to_frac, hinge_chord_frac}] (same format as printed wings),
    split from the wing at the hinge line with printed pin-hinge fittings (control_surface_cf.py).
    supports_accepted: printed part numbers whose supports a person accepted (a printed wingtip, WGL-MFG-002)."""
    from dronecad.validate.composite_checks import run_composite_checks
    cs_specs = None
    if control_surfaces:                           # bad control-surface input fails before any CAD work
        from .control_surface import CSSpec
        cs_specs = CSSpec.parse(control_surfaces, mesh)
    parts, notes, info = generate_composite_lifting_surface(solid, mesh, rs, base_no)
    R = info["rules"]
    extra, placed = [], []
    if components:
        from .components import Placement
        from .components_cf import integrate_components_cf
        extra, placed = integrate_components_cf(parts, mesh, rs, R, info, Placement.parse(components), base_no, "composite")
        notes = list(notes) + [f"{len(placed)} component(s) installed: " + ", ".join(c["label"] for c in placed) + "."]
    cs_sum = []
    if control_surfaces:                           # control surfaces after components: they are checked against the installed components
        from .control_surface_cf import integrate_control_surfaces_cf
        cs_f, cs_sum = integrate_control_surfaces_cf(parts, solid, mesh, rs, R, info, cs_specs, base_no, "composite", placed)
        extra = list(extra) + cs_f
        notes = list(notes) + [f"{len(cs_sum)} control surface(s) generated: " + ", ".join(c["name"] for c in cs_sum) + ". Hinge hardware (lugs, nose, horn) is printed and bonded in (JNT-HNG-001)."]
    tsum, tip = None, None
    if wingtip is not None:                        # generated tip laid up with the outer panel skins (winglets.yaml WGL-MFG-001)
        from . import wingtip as wt
        if wingtip.make == "print":                # the tip printed on its own, bonded on a plug inside the skins (WGL-MFG-002)
            tf, tsum, tip = wt.integrate_printed_tip(parts, mesh, rs, info, wingtip, base_no, "composite", part_class, tuple(supports_accepted or ()))
        else:
            tf, tsum, tip = wt.integrate_composite(parts, mesh, rs, R, info, wingtip, part_class)
        extra = list(extra) + tf
        notes = list(notes) + [f"Wingtip: {tsum['label']}, {tsum['reason']}. {wt.NOT_ANALYSIS}"]
    for p in parts:
        if p.mass_kg is not None:                  # purchased components / screws carry their rule mass
            continue
        m = rs.material(p.material_id)
        vol = p.shape.Volume()
        p.mass_kg = vol * 1e-9 * m.density_kg_m3 * (1 + m.mass_allowance_pct / 100.0)
        p.mass_note = f"{vol / 1000:.2f} cm3 x {m.density_kg_m3:g} kg/m3 (+{m.mass_allowance_pct:g}% resin/layup allowance, {m.rule_id})"
    findings = list(extra) + run_composite_checks(parts, rs, R, info, mesh)
    made = sum(p.mass_kg * p.qty for p in parts if p.process != "purchased")      # laminates + printed hinge fittings
    bought = sum(p.mass_kg * p.qty for p in parts if p.process == "purchased")
    counts = {s: sum(1 for f in findings if f.status == s) for s in ("PASS", "WARN", "FAIL")}
    total_plies = sum(e["plies"] for e in info["layup"])
    summary = {"kind": "composite", "method": "composite", "printer_id": None, "material_id": f"{R.skin_mat.id} / {R.rib_mat.id}", "segments": 1,
               "cuts_y_mm": [], "infill_pct": None, "printed_mass_kg": made, "made_mass_kg": made, "purchased_mass_kg": bought, "panel_mass_kg": made + bought,
               "plates": 0, "findings": counts, "section": "wing", "mirror_factor": 2, "parts_count": len(parts), "ribs": len([p for p in parts if p.kind == "rib"]),
               "total_plies": total_plies, "layup": info["layup"], "mould_split": info["mould_split"], "spar_axis_mm": info["axis"]}
    if components:
        summary["components"] = placed
    if control_surfaces:
        by_no = {p.part_no: p for p in parts}
        for c in cs_sum:
            c["mass_g"] = round(sum(by_no[n].mass_kg * by_no[n].qty for n in c["parts"] if n in by_no) * 1000, 2)
        summary["control_surfaces"] = cs_sum
    if tsum is not None:
        summary["wingtip"] = tsum
    return DesignResult(parts=parts, findings=findings, notes=notes, summary=summary, plates=[], extra={"wingtip": tip} if tip else {})
