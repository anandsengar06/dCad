"""Cantilever snap strain: eps = 1.5 * t * y / L^2 (rectangular cantilever, end deflection y), the formula of the snap-fit joint rule JNT-SNP-001,
compared with the allowable strain of the chosen printed material from that rule's material_limits (placeholder values)."""
from __future__ import annotations


def strain_pct(t_mm: float, y_mm: float, length_mm: float) -> float:
    return 1.5 * t_mm * y_mm / (length_mm ** 2) * 100.0


def snap_rule(rs, rule_id: str):
    return next((j for j in rs.joints.joint_types if j.rule_id == rule_id and j.joint_type == "snap_fit"), None)


def allowable_pct(rs, rule_id: str, material_id: str) -> float | None:
    j = snap_rule(rs, rule_id)
    if j is None:
        return None
    prm = j.parameters if isinstance(j.parameters, dict) else j.parameters.model_dump()
    lim = next((m for m in prm.get("material_limits", []) if m["material"] == material_id), None)
    return None if lim is None else float(lim["allowable_strain_pct"])


def check(rs, rule_id: str, material_id: str, t_mm: float, y_mm: float, length_mm: float, utilisation_max: float, what: str, owner_rule_id: str, owner_version: int, part_no: str):
    """One finding dict for a printed snap beam."""
    eps = strain_pct(t_mm, y_mm, length_mm)
    lim = allowable_pct(rs, rule_id, material_id)
    if lim is None:
        return {"check": "bay.snap_strain", "status": "WARN", "part_no": part_no, "rule_id": owner_rule_id, "rule_version": owner_version,
                "message": f"{what}: strain {eps:.2f} % (1.5 t y / L^2 with t {t_mm:g}, y {y_mm:g}, L {length_mm:g} mm) could not be compared: {rule_id} has no allowable strain for '{material_id}'.",
                "suggested_fix": f"Add '{material_id}' to the material_limits of {rule_id} through the rule approval flow, or print in a material that has one.", "details": {"strain_pct": round(eps, 3)}}
    util = eps / lim
    ok = util <= utilisation_max + 1e-12
    return {"check": "bay.snap_strain", "status": "PASS" if ok else "FAIL", "part_no": part_no, "rule_id": owner_rule_id, "rule_version": owner_version,
            "message": (f"{what}: strain {eps:.2f} % (1.5 t y / L^2 with t {t_mm:g}, y {y_mm:g}, L {length_mm:g} mm) is {util * 100:.0f} % of the allowable {lim:g} % of {material_id} ({rule_id}); "
                        f"the limit is {utilisation_max * 100:.0f} %."),
            "suggested_fix": "" if ok else "Lengthen or thin the beam, or reduce the hook / overhang, through the rule approval flow; or print in a more flexible material.",
            "details": {"strain_pct": round(eps, 3), "allowable_pct": lim, "utilisation_ratio": round(util, 4)}}
