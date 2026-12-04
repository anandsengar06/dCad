"""Glue between stored designs and the pure balance module (dronecad.mass.balance): picks the wing planform, the mirrored
parts and the rule set, and refreshes the balance section of a design's package documents. No geometry is changed here."""
from __future__ import annotations

import math
from pathlib import Path

from dronecad.mass.balance import BalanceError, BalanceInput, WingPlan, balance_report, parse_point_masses


def mirrored_fn(summary: dict | None, wing_part_no: str | None):
    """Which stored parts have an unmodelled mirror twin (the port wing panel). Follows the generators' own convention:
    assemblies mirror only the wing (parts numbered under the wing upload), other designs use summary.mirror_factor."""
    s = summary or {}
    if s.get("assembly"):
        pre = wing_part_no or "\0"
        return lambda no: no == pre or no.startswith(pre + "-")
    if int(s.get("mirror_factor") or 1) == 2:
        return lambda no: True
    return lambda no: False


def wing_plan(upload, summary: dict | None) -> tuple[WingPlan | None, str, list[str]]:
    """Trapezoid planform of the design's wing panel in the design frame, from the confirmed upload. Returns (plan, why-not, notes).
    The planform values were measured at ingest with the proposed unit scale; when the user confirmed another scale the lengths
    are rescaled by confirmed / proposed (sweep is unchanged)."""
    confirm = upload.confirm or {}
    analysis = (upload.ingest or {}).get("analysis") or {}
    cls = confirm.get("part_class") or analysis.get("part_class") or (upload.parts[0].part_class if upload.parts else None)
    s = summary or {}
    if cls != "wing":
        what = "a fuselage" if cls == "fuselage" else f"a {str(cls).replace('_', ' ')}"
        return None, f"this design is built from {what}, not a wing, so there is no wing MAC to reference", []
    if not confirm.get("apply_orientation", True):
        return None, ("the wing was confirmed without applying the proposed orientation, so its root leading edge is not known to be at "
                      "the origin; re-confirm the geometry with the orientation applied"), []
    oa = confirm.get("orientation_applied") or {}
    if oa and not oa.get("identity", True):
        return None, (f"the model was turned to a saved orientation ({oa.get('label')}), so the planform measured at ingest no longer describes its axes; "
                      "no wing MAC is shown. Set the orientation back to as-imported, or turn the model in the CAD file and upload it again"), []
    prm = analysis.get("params") or {}
    keys = ("semispan_mm", "root_chord_mm", "tip_chord_mm", "le_sweep_deg")
    if any(not isinstance(prm.get(k), (int, float)) or not math.isfinite(prm[k]) for k in keys):
        return None, "the wing planform (semispan, root/tip chord, LE sweep) was not measured at ingest", []
    k = 1.0
    try:
        if confirm.get("unit_scale") and analysis.get("unit_scale"):
            k = float(confirm["unit_scale"]) / float(analysis["unit_scale"])
    except (TypeError, ValueError, ZeroDivisionError):
        k = 1.0
    notes = []
    if abs(k - 1.0) > 1e-9:
        notes.append(f"Wing planform rescaled by {k:g} (confirmed unit scale / proposed unit scale).")
    if any("NONLINEAR_PLANFORM" in f for f in analysis.get("flags") or []):
        notes.append("The wing planform is not a straight taper; the MAC uses the linear fit (see the station table on the confirmation page).")
    off = [0.0, 0.0, 0.0]
    if s.get("assembly"):
        off = [float(v) for v in (s.get("wing_offset_mm") or off)]
        notes.append(f"Wing + fuselage assembly: the wing panel root leading edge is at {off} mm; MAC of the exposed (modelled) wing panels.")
    plan = WingPlan(prm["semispan_mm"] * k * 1e-3, prm["root_chord_mm"] * k * 1e-3, prm["tip_chord_mm"] * k * 1e-3, float(prm["le_sweep_deg"]),
                    tuple(v * 1e-3 for v in off))  # type: ignore[arg-type]
    return plan, "", notes


def cg_check(rs):
    return next((c for c in rs.checks.checks if c.check_type == "cg_envelope"), None)


def project_design_target(d) -> dict | None:
    """The project's optional design CG target (None = skipped), read through the design's own session. Never raises."""
    from sqlalchemy.orm import object_session
    from .db import Project
    s = object_session(d)
    p = s.get(Project, d.project_id) if s is not None else None
    return (p.cg_target or None) if p is not None else None


def derived_point_masses(d) -> list:
    """Point masses DERIVED from the design's stored mounts and recovery requests (options['mounts'|'recovery'].applied.mass_points), kept apart from the
    user's own point masses; the same names must not appear twice (the check warns about a possible double count)."""
    out = []
    for key in ("mounts", "recovery"):
        pts = (((d.options or {}).get(key) or {}).get("applied") or {}).get("mass_points") or []
        if pts:
            out += parse_point_masses([{"name": p["name"], "mass_g": p["mass_g"], "x_mm": p["pos_mm"][0], "y_mm": p["pos_mm"][1], "z_mm": p["pos_mm"][2]} for p in pts])
    return out


def design_balance(d, upload, parts, rs, *, notes=(), movable=None, target=None, ballast_x_mm=None, design_target=None) -> dict:
    """Balance report for a stored design. Raises BalanceError (actionable) when it cannot be computed.
    design_target (the project's optional CG target, or None = skipped) is passed explicitly: the release gate and variants do not
    pass it, so their results are unchanged by this optional feature."""
    if rs.balance is None:
        raise BalanceError("BALANCE_RULES_MISSING", f"Rule set {rs.ruleset_id} has no balance.yaml, so the CG envelope (BAL-CG-001) is not defined.",
                           "Add config/rules/balance.yaml (shipped with DroneCAD) through the rule approval flow.")
    pms = parse_point_masses((d.options or {}).get("point_masses") or []) + derived_point_masses(d)
    plan, why, plan_notes = wing_plan(upload, d.summary)
    wing_no = upload.parts[0].part_no if upload.parts else None
    inp = BalanceInput(parts=list(parts), mirrored=mirrored_fn(d.summary, wing_no), point_masses=pms, plan=plan,
                       balance_rules=rs.balance, check=cg_check(rs), no_mac_reason=why, notes=[*notes, *plan_notes], design_target=design_target)
    rep = balance_report(inp, movable=movable, target=target, ballast_x_mm=ballast_x_mm)
    rep.update({"design_id": d.id, "ruleset_id": rs.ruleset_id, "design_ruleset_id": d.ruleset_id,
                "placeholder_rules": "balance.yaml" in rs.placeholder_files,
                "point_masses_updated": (d.options or {}).get("point_masses_updated")})
    return rep


def refresh_package(pkg: Path, report: dict | None, error: BalanceError | None = None) -> bool:
    """Rewrite the balance section of the package documents (design_document.md, findings.csv, balance.json, manifest).
    Idempotent. Returns False when the design has no package on disk."""
    if not (pkg / "design_document.md").exists():
        return False
    from dronecad.export.documents import write_balance_section
    from dronecad.export.package import DISCLAIMER
    write_balance_section(pkg, report, DISCLAIMER, error=error.to_dict() if error else None)
    return True
