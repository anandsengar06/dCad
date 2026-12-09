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


# ------------------------------------------------------------------ the balance (CG) check as the release gate sees it, shared by every view
# Rule-set snapshots are content-addressed (the ruleset_id is a hash of the rule texts), so a parsed snapshot never changes and can be reused
# across requests. Without this, every list row of a design generated with an older rule set would re-read and re-validate the YAML.
_SNAPSHOTS: dict[tuple[str, str], object] = {}
_SNAPSHOTS_MAX = 16


def design_ruleset(rules, ruleset_id: str | None):
    """(rule set the design was generated with, note) - the active set when it is that one; the parsed snapshot otherwise (cached);
    the active set plus a note when the snapshot cannot be loaded. `rules` is the RuleManager."""
    act = rules.active
    if not ruleset_id or ruleset_id == act.ruleset_id:
        return act, None
    key = (str(getattr(rules, "state_dir", "")), ruleset_id)
    rs = _SNAPSHOTS.get(key)
    if rs is None:
        try:
            rs = rules.get_snapshot(ruleset_id)
        except Exception as e:                                  # noqa: BLE001 - snapshot missing or no longer loadable
            return act, f"The snapshot of rule set {ruleset_id} could not be loaded ({e}); placeholder status taken from the active set."
        if len(_SNAPSHOTS) >= _SNAPSHOTS_MAX:
            _SNAPSHOTS.clear()                                   # bounded; a re-parse is only slower, never different
        _SNAPSHOTS[key] = rs
    return rs, None


def mass_rows(s, d) -> list:
    """The stored parts of a design with only the columns the balance needs (part_no, name, mass_kg, qty, centroid_m, bbox_mm), in the
    same order as d.parts (by id). Much cheaper than loading full DesignPart rows (features, orientation ...) for every row of a list view;
    uses d.parts when they are already loaded in this session."""
    from sqlalchemy import inspect as sa_inspect
    from .db import DesignPart
    if "parts" not in sa_inspect(d).unloaded:
        return list(d.parts)
    return (s.query(DesignPart.part_no, DesignPart.name, DesignPart.mass_kg, DesignPart.qty, DesignPart.centroid_m, DesignPart.bbox_mm)
            .filter(DesignPart.design_id == d.id).order_by(DesignPart.id).all())


def gate_balance(s, d, rules) -> tuple[list[dict], str | None, str | None]:
    """ALL findings (PASS/WARN/FAIL) of the balance (CG) check exactly as the release gate evaluates it: the design's own rule set (the
    active one when that set has no balance.yaml), the stored parts and point masses, no design CG target. Returns (findings, error text,
    error code); the error is set when the check could not be run, and then findings is empty. Pure arithmetic on stored rows: no geometry."""
    if d.status != "READY":
        return [], None, None
    try:
        from .db import Upload
        rs, _ = design_ruleset(rules, d.ruleset_id)
        if rs.balance is None:
            rs = rules.active
        rep = design_balance(d, s.get(Upload, d.upload_id), mass_rows(s, d), rs)
        return list(rep.get("findings", [])), None, None
    except Exception as e:                                      # noqa: BLE001
        code = e.code if isinstance(e, BalanceError) else "BALANCE_CHECK_ERROR"      # only the balance module's own codes are passed on
        return [], f"The balance (CG) check could not be run: {getattr(e, 'message', e)}", code


STATUSES = ("PASS", "WARN", "FAIL")


def balance_check(s, d, rules) -> dict | None:
    """The balance_check block every view returns next to a design (None when the design is not READY):
    {findings, counts, error, code}. findings keep their rule_id (BAL-CG-001, BAL-MASS-001 ...)."""
    if d.status != "READY":
        return None
    bf, err, code = gate_balance(s, d, rules)
    return {"findings": bf, "error": err, "code": code, "counts": {k: sum(1 for f in bf if f.get("status") == k) for k in STATUSES}}


def check_counts(design_findings: list[dict] | None, bc: dict | None) -> dict:
    """pass / review / fail of the stored design checks PLUS the balance (CG) checks: the same set the release gate blocks on and the
    design page's Checks KPI shows (frontend findingCounts). `balance` says whether the balance part was included: 'checked',
    'not_checked' (with `balance_code` / `balance_error`: the counts are then the design checks only), or 'not_ready'."""
    out = {k: sum(1 for f in (design_findings or []) if f.get("status") == k) for k in STATUSES}
    if bc is None:
        return {**out, "balance": "not_ready", "balance_code": None, "balance_error": None}
    for k in STATUSES:
        out[k] += bc["counts"][k]
    return {**out, "balance": "not_checked" if bc.get("error") else "checked", "balance_code": bc.get("code"), "balance_error": bc.get("error")}
