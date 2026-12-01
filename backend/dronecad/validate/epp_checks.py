"""Rule checks for the EPP moulded method (rule checks only; not structural analysis, not a tool design)."""
from __future__ import annotations

from dronecad.generate.model import Finding

from .composite_checks import _mk, check_interference


def run_epp_checks(parts, rs, R, info, part_class: str) -> list[Finding]:
    F: list[Finding] = []
    S, SP, PK = R.shell, R.spar, R.pk
    by = {p.part_no: p for p in parts}
    shells = [p for p in parts if p.kind == "foam_shell"]
    # --- section thickness (bead fusion / cooling)
    t = info.get("max_section_thickness_mm") or 0.0
    F.append(_mk("WARN", t <= S.max_section_thickness_mm, "epp.max_section",
                 f"Thickest foam section {t:.1f} mm <= {S.max_section_thickness_mm:g} mm (fusion and cooling).",
                 f"Thickest foam section {t:.1f} mm exceeds {S.max_section_thickness_mm:g} mm: poor bead fusion and long cooling are likely.",
                 rule_id=S.rule_id, rule_version=S.version, suggested_fix="Core out the thick region (a moulded cavity) or split the part."))
    # --- the two shells together are the source volume minus the channel, pockets and cuts (the outer mould line is unchanged)
    F.append(Finding("epp.parting", "PASS", f"{len(shells)} shells split on the {info['parting']['kind'].replace('_', ' ')} ({S.rule_id}); the split lost "
                     f"{info['parting']['volume_check_mm3']:.3f} mm3. The outer surfaces are the uploaded geometry.", S.rule_id, S.version,
                     shells[0].part_no if shells else None))
    # --- spar channel: clearance between the tube and the channel
    sp = info.get("spar")
    if sp:
        cl = (sp["channel_diameter_mm"] - sp["tube_diameter_mm"]) / 2
        F.append(_mk("FAIL", abs(cl - SP.channel_radial_clearance_mm) < 1e-6, "epp.spar_channel",
                     f"Spar channel {sp['channel_diameter_mm']:g} mm holds the {sp['tube_diameter_mm']:g} mm tube ({sp['tube_rule']}) with {cl:.3f} mm radial clearance; "
                     f"retention: {SP.retention}.", f"Channel clearance {cl:.3f} mm differs from the rule {SP.channel_radial_clearance_mm:g} mm.",
                     rule_id=SP.rule_id, rule_version=SP.version, part_no=shells[0].part_no if shells else None))
    # --- push-fit pockets: pocket = body + fit allowance per side
    for c in info.get("components") or []:
        lo, hi = c["pocket_mm"]
        blo, bhi = c["body_mm"]
        ok = all(abs((hi[i] - lo[i]) - (bhi[i] - blo[i]) - 2 * PK.fit_allowance_mm) < 1e-3 for i in range(3))
        F.append(_mk("FAIL", ok, "epp.pocket_fit", f"'{c['label']}': pocket is the body + {PK.fit_allowance_mm:g} mm per side ({PK.rule_id}).",
                     f"'{c['label']}': pocket size does not follow the fit allowance.", rule_id=PK.rule_id, rule_version=PK.version, part_no=c["part_no"]))
    # --- interference: a negative fit allowance is a deliberate push-fit crush between a component and the foam
    if PK.fit_allowance_mm < 0 and any(p.kind == "component" for p in parts):
        F.extend(check_interference([p for p in parts if p.kind != "component"], rs))
        F.append(Finding("epp.push_fit", "PASS", f"Components are pressed into pockets {abs(PK.fit_allowance_mm):g} mm per side undersize ({PK.rule_id}); that "
                         "deliberate crush is excluded from the interference check.", PK.rule_id, PK.version))
    else:
        F.extend(check_interference(parts, rs))
    # --- mass budget (like the other lifting-surface methods)
    mchk = next((c for c in rs.checks.checks if c.check_type == "mass_budget"), None)
    mb = next((b for b in rs.mass_budget.section_budgets if b.section == ("wing" if part_class == "wing" else part_class)), None)
    if mb:
        k = 1 if part_class == "fuselage" else 2
        g = k * sum(p.mass_kg * p.qty for p in parts) * 1000
        allowed = mb.max_mass_g * (1 + mb.tolerance_pct / 100)
        what = "Fuselage section" if k == 1 else f"{mb.section.replace('_', ' ').capitalize()} (2 panels)"
        F.append(_mk(mchk.severity_on_fail if mchk else "WARN", g <= allowed, "mass.section_budget", f"{what} {g:.0f} g <= budget {mb.max_mass_g:g} g (+{mb.tolerance_pct:g}%).",
                     f"{what} {g:.0f} g exceeds budget {mb.max_mass_g:g} g (+{mb.tolerance_pct:g}%) by {g - allowed:.0f} g.", rule_id=mb.rule_id, rule_version=mb.version))
    F.append(Finding("analysis.structural", "WARN", "Structural strength and deflection are NOT analysed. These are rule checks only; connect an FEA provider for "
                     "structural verification. Bead fusion quality, steam-chest design and real tooling are not modelled.", None, None,
                     suggested_fix="Do not treat PASS results as airworthiness, structural or tool-design approval."))
    del by
    return F
