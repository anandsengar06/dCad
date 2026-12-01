"""Assembly variant sets: map every confirmed body onto a variant's process family, material and DFM process by its confirmed
role (variants.yaml role_map). Pure. The bodies' geometry is never changed: a variant only re-estimates mass with its material
(volume x density x (1 + allowance), materials.yaml) or, where the role has thickness_override_mm, with a wall-thickness
ESTIMATE  (closed body: surface area / 2 x thickness, open surface: area x thickness).
"""
from __future__ import annotations


MACHINED_TAGS = ("machined", "cnc_milled_metal_fitting", "cnc_turned_hardware", "cnc_routed_plate")


def _r(v, n=3):
    return None if v is None else round(float(v), n)


def map_parts(parts: list[dict], areas: dict[str, tuple[float, str]], vdef, materials: dict[str, tuple[float, float, str]]) -> list[dict]:
    """parts: [{part_no, name, role, material_id, process_family, volume_cm3, centroid_mm, bbox_mm}] (confirmed upload parts);
    areas: part_no -> (area_mm2, 'solid'|'surface'); materials: id -> (density_kg_m3, allowance_pct, rule_id).
    Returns BOM rows in the same order."""
    out = []
    for p in parts:
        e = vdef.role(p["role"])
        kept = p.get("process_family") in MACHINED_TAGS and getattr(vdef, "machined_parts", "keep") == "keep"
        if kept:                                    # machined parts keep their process in every variant unless the rule says remap
            e = None
        mat = e.material if e else p.get("material_id")
        fam = e.process_family if e else p.get("process_family")
        vol, basis = p.get("volume_cm3"), "body volume"
        area, kind = areas.get(p["part_no"], (None, "solid"))
        if e is not None and e.thickness_override_mm and area:
            eff = area if kind == "surface" else area / 2.0
            vol, basis = eff * e.thickness_override_mm / 1000.0, (f"thickness ESTIMATE {e.thickness_override_mm:g} mm x "
                                                                    f"{'area' if kind == 'surface' else 'area / 2'} {eff:,.0f} mm2")
        m = materials.get(mat) if mat else None
        mass = None
        note = ""
        if vol is None:
            note = "no trusted volume (open surface or unconfirmed); mass not estimated"
        elif m is None:
            note = "no material; mass not estimated"
        else:
            mass = vol * m[0] / 1000.0 * (1 + m[1] / 100.0)
            note = f"{basis}: {vol:,.2f} cm3 x {m[0]:g} kg/m3 (+{m[1]:g}%, {m[2]})"
        out.append({"part_no": p["part_no"], "name": p["name"], "kind": p["role"], "material_id": mat, "process": fam or "unassigned",
                    "process_family": fam, "dfm_process": e.dfm_process if e else None, "qty": 1, "mass_g": _r(mass),
                    "volume_cm3": _r(p.get("volume_cm3")), "centroid_mm": p.get("centroid_mm"), "standard": fam == "purchased",
                    "mass_note": note + ("; machined part kept (variant machined_parts: keep)" if kept else ""), "rule_id": vdef.rule_id,
                    "mapped": e is not None, "kept_machined": kept})
    return out


def mass_cg(bom: list[dict], point_masses: list[dict]) -> dict:
    """Total mass (g) and CG (mm) of the mapped bodies plus point masses; bodies without a mass are listed, not guessed."""
    m = mx = my = mz = 0.0
    missing = []
    for b in bom:
        if b["mass_g"] is None or not b.get("centroid_mm"):
            missing.append(b["part_no"])
            continue
        q = b["mass_g"] * b.get("qty", 1)
        m += q
        mx, my, mz = mx + q * b["centroid_mm"][0], my + q * b["centroid_mm"][1], mz + q * b["centroid_mm"][2]
    for p in point_masses or []:
        q = float(p["mass_g"])
        m += q
        mx, my, mz = mx + q * float(p["x_mm"]), my + q * float(p["y_mm"]), mz + q * float(p["z_mm"])
    cg = [round(mx / m, 2), round(my / m, 2), round(mz / m, 2)] if m > 0 else None
    return {"mass_g": round(m, 2), "cg_mm": cg, "incomplete": missing}
