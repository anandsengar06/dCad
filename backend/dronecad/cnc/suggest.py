"""Suggested process for an assembly body from the import classifier's measurements (role, box dimensions, B-rep surface types).
A proposal only: the role is never changed and the person confirms (or ignores) the suggestion on the confirm page.

  flat plate   role rib_plate and smallest profile side / thickness >= plate_min_profile_to_thickness_ratio -> cnc_routed_plate
  turned       round cross-section (the two smaller box sides equal within turned_max_cross_section_ratio), plane + cylinder + cone +
               torus area >= turned_min_rotational_area_pct with >= 30 % cylinder, and fits the lathe          -> cnc_turned_hardware
  prismatic    role block / hardware / complex, plane + cylinder area >= 100 - prismatic_max_free_form_area_pct, box fill >= 0.3
               and fits the 3-axis mill (metal-like fitting, connector, joint block)                           -> cnc_milled_metal_fitting
Thresholds are the CNC-CLS-001 rule values (cnc.yaml); without cnc.yaml there is no suggestion."""
from __future__ import annotations

from typing import Optional

LABEL = {"cnc_routed_plate": "CNC routed plate", "cnc_turned_hardware": "CNC turned hardware", "cnc_milled_metal_fitting": "CNC milled fitting"}


def suggest_process(body: dict, rs) -> Optional[dict]:
    cnc = getattr(rs, "cnc", None)
    if cnc is None or body.get("kind") != "solid":
        return None
    cls = cnc.classification
    role = (body.get("role") or {}).get("role")
    dims = sorted((float(x) for x in body.get("box_dims_mm") or [0, 0, 0]), reverse=True)
    if len(dims) != 3 or dims[2] <= 0:
        return None
    pct = body.get("surface_area_pct") or {}
    plane, cyl = float(pct.get("Plane", 0.0)), float(pct.get("Cylinder", 0.0))
    rot = plane + cyl + float(pct.get("Cone", 0.0)) + float(pct.get("Torus", 0.0))
    fill = ((body.get("role") or {}).get("features") or {}).get("fill_ratio")

    def out(tag: str, why: str) -> dict:
        return {"process_family": tag, "technique": tag, "label": LABEL[tag], "rule_id": cls.rule_id, "reason": f"{cls.rule_id}: {why}"}
    if role == "rib_plate" and dims[1] / dims[2] >= cls.plate_min_profile_to_thickness_ratio:
        return out("cnc_routed_plate", f"flat plate {dims[0]:.0f} x {dims[1]:.0f} x {dims[2]:.1f} mm (profile / thickness {dims[1] / dims[2]:.1f} >= "
                   f"{cls.plate_min_profile_to_thickness_ratio:g}): profile cut on the CNC router")
    lathe = cnc.machine_of_kind("lathe")
    mill = cnc.machine_of_kind("mill_3axis")
    if (dims[1] / dims[2] <= cls.turned_max_cross_section_ratio and rot >= cls.turned_min_rotational_area_pct and cyl >= 30.0 and lathe is not None
            and dims[1] <= (lathe.max_turning_diameter_mm or 0) and dims[0] <= (lathe.max_turning_length_mm or 0)):
        return out("cnc_turned_hardware", f"round cross-section {dims[1]:.1f} x {dims[2]:.1f} mm, {rot:.0f}% plane / cylinder / cone area ({cyl:.0f}% "
                   f"cylinder), fits the lathe: pin, bushing or sleeve")
    if (role in ("block", "hardware", "complex") and plane + cyl >= 100.0 - cls.prismatic_max_free_form_area_pct and (fill is None or fill >= 0.3)
            and mill is not None and all(a <= b for a, b in zip(dims, sorted(mill.envelope_mm, reverse=True)))):
        return out("cnc_milled_metal_fitting", f"compact prismatic body {dims[0]:.0f} x {dims[1]:.0f} x {dims[2]:.0f} mm with {plane + cyl:.0f}% plane / "
                   "cylinder faces: machined fitting, connector or joint block")
    return None
