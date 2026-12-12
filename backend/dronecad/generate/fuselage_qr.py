"""Tool-free quick-release at fuselage SECTION joints (rule RMN-FQR-001, same rules style as the wing's JNT-QR-001).

The plug-and-play split exists for wing segments (a ball-lock pin through a boss on the spar tube). A fuselage has no spar tube, but its section joints
already have everything a pin needs: both sections end in a SOLID bulkhead slab (thickness B = tongue depth + 2 rib thicknesses) and the tongue and the
dowels hold them in line. What is missing is a tool-free AXIAL retention. First principles:
  1. A pin whose axis lies IN the joint plane and crosses both bulkhead slabs (a hinge-pin arrangement, axis vertical) resists the sections pulling apart
     along the fuselage axis in double shear, and slides out by hand: one ball-lock pin per pin position, no loose parts.
  2. A printed hole needs edge distance (rule JNT-ED-*, e/d times the pin diameter) or it tears out: each slab is B thick, the hole centre lies in the joint
     plane, so B must be at least e. Otherwise the joint is refused with QR_BULKHEAD_TOO_THIN (never silently thickened).
  3. The pin position is scanned deterministically across the section, clear of the tongue, the dowel holes, every cable channel and the section sides by
     the rule's min_feature_gap_mm; no room refuses with FQR_NO_ROOM.
  4. The hole is blind from the top skin (pin length deep), so the bottom skin stays closed and the pin cannot fall out downwards.
Only FIELD joints get pins (JNT-FLD-001, generate.field_joints); factory section joints are reported and left closed.
Runs in the GENERATOR frame (barrel along +Y); the caller rotates the parts back. Rule-checked only: no strength claim.
"""
from __future__ import annotations

import cadquery as cq
import numpy as np

from . import geom
from .model import GenJoint, Feature, Finding, GenerationError, GenPart


def _occupied_x(parts, c: float, B: float) -> list[tuple[float, float]]:
    """(x, half width) of everything crossing the joint plane y = c: tongue, dowel holes, cable channels. Read from the features of the parts."""
    occ: list[tuple[float, float]] = []
    for p in parts:
        for f in p.features:
            if not f.location_mm:
                continue
            x, y = f.location_mm[0], f.location_mm[1]
            if f.kind == "tongue" and abs(y - c) < 1.0:
                occ.append((x, float(f.params.get("length_mm", 0.0)) / 2))
            elif f.kind == "groove" and abs(y - c) < 1.0:
                occ.append((x, float(f.params.get("width_mm", 0.0))))
            elif f.kind == "pin_hole" and abs(y - c) < 1.0:
                occ.append((x, float(f.params.get("diameter_mm", 0.0)) / 2))
            elif f.kind == "cable_channel":
                occ.append((x, float(f.params.get("diameter_mm", 0.0)) / 2))
    return occ


def integrate_fuselage_quick_release(parts: list[GenPart], solid, mesh, rs, R, info: dict, base_no: str):
    """Mutates `parts`. Returns (findings, summary list). Generator frame."""
    findings: list[Finding] = []
    summary: list[dict] = []
    rm = getattr(rs, "remaining", None)
    cuts, B = info["cuts"], info["bulkhead_mm"]
    if len(cuts) < 3:
        return findings, summary                                         # single section: nothing to release
    if rm is None:
        raise GenerationError("REMAINING_RULES_MISSING", f"Rule set {rs.ruleset_id} has no remaining.yaml, so the fuselage quick-release (RMN-FQR-001) cannot be generated.",
                              "Add config/rules/remaining.yaml (a shipped placeholder copy exists) through the rule approval flow.")
    Q = rm.fuselage_quick_release
    try:
        pin = rs.fastener(Q.pin_fastener)
    except (KeyError, StopIteration):
        raise GenerationError("RULE_MISSING", f"{Q.rule_id}: pin_fastener '{Q.pin_fastener}' is not in the fastener library.", "Add it to fastener_library in joints.yaml.")
    ed = next((e for e in rs.joints.edge_distance_rules if e.material == R.material.id), None)
    ef = ed.min_edge_distance_diameters if ed else 2.5
    d = pin.thread_diameter_mm
    e_req = ef * d
    r_h = d / 2 + Q.hole_clearance_mm
    skin_t = R.skin.skin_thickness_mm
    zlo, zhi = float(mesh.bounds[0][2]), float(mesh.bounds[1][2])
    seg = [p for p in parts if p.kind == "print_segment" and p.part_no.startswith(base_no) and "-HCH" not in p.part_no and "-CS" not in p.part_no]
    fm = rs.material(pin.material)
    from .field_joints import classify_section_joints
    classes, cf = classify_section_joints(rs, "fuselage_section", list(cuts), f"Fuselage {base_no}")
    findings += cf
    info["joint_classes"] = classes
    field = {d["joint"]: d for d in classes if d["joint_class"] == "field"}
    for i, c in enumerate(cuts[1:-1], 1):
        if i not in field:                                               # factory joint: no quick-release (JNT-FLD-001)
            continue
        lo = next((p for p in seg if p.shape.BoundingBox().ymin < c - 1.0 and p.shape.BoundingBox().ymax >= c - 0.5 and p.shape.BoundingBox().ymax < c + B + 1.0), None)
        hi = next((p for p in seg if abs(p.shape.BoundingBox().ymin - c) < 1.0), None)
        if lo is None or hi is None:
            raise GenerationError("FQR_NO_HOSTS", f"Fuselage joint {i} (y={c:.0f} mm): the two sections could not be identified.", "Report this design; it should not happen.")
        if B + 1e-9 < e_req:
            raise GenerationError("QR_BULKHEAD_TOO_THIN", f"Fuselage joint {i}: each joint bulkhead is {B:.1f} mm thick but the {pin.id} hole needs {e_req:.1f} mm of edge distance "
                                  f"({ef:g} x {d:g} mm, rule {ed.rule_id if ed else 'default'}) from the hole centre in the joint plane to the bulkhead face.",
                                  "Use a thinner pin, a deeper tongue (JNT-SS-001) or turn quick-release off.")
        poly = geom.slice_polygon(mesh, float(c))
        xmin, _, xmax, _ = poly.bounds
        occ = _occupied_x(parts, c, B)
        n_pins = Q.pins_per_joint_count
        prefs = [xmin + 0.18 * (xmax - xmin), xmin + 0.82 * (xmax - xmin)] if n_pins == 2 else [xmin + 0.22 * (xmax - xmin)]
        placed: list[float] = []
        for pref in prefs:
            chosen = None
            for k in range(0, 400):
                for sgn in ((1,) if k == 0 else (1, -1)):
                    x = pref + sgn * k * 0.5
                    if not (xmin + e_req <= x <= xmax - e_req):
                        continue
                    zr = geom.z_range_at_x(poly, x)
                    if not zr or (zr[1] - zr[0]) < 2 * skin_t + 2.0:
                        continue
                    if any(abs(x - ox) < ow + r_h + Q.min_feature_gap_mm for ox, ow in occ + [(q, r_h) for q in placed]):
                        continue
                    if any(abs(x - q) < 2 * r_h + Q.min_feature_gap_mm for q in placed):
                        continue
                    chosen = (x, zr)
                    break
                if chosen:
                    break
            if chosen is None:
                raise GenerationError("FQR_NO_ROOM", f"Fuselage joint {i} (y={c:.0f} mm): no place for the {pin.id} hole clear of the tongue, dowels, cable channels and the section sides "
                                      f"by {Q.min_feature_gap_mm:g} mm (rule {Q.rule_id}).", "Reduce pins_per_joint_count, move a component or cable, or change the section count.")
            placed.append(chosen[0])
            x, zr = chosen
            ztop = float(zr[1])
            depth = min(pin.length_mm, (zr[1] - zr[0]) - skin_t)
            hole = cq.Solid.makeCylinder(r_h, depth + 1.0, cq.Vector(float(x), float(c), ztop - depth), cq.Vector(0, 0, 1))
            for host in (lo, hi):
                host.shape = geom.largest_solid(geom.checked_boolean("cut", host.shape, hole, "FQR_BOOLEAN_CORRUPTED", f"drilling the quick-release hole at fuselage joint {i} in {host.part_no}",
                                                                      "Change the section count slightly or report it if it persists."))
                host.features.append(Feature("quick_release_hole", Q.rule_id, rm.fuselage_quick_release.version,
                                             {"diameter_mm": round(2 * r_h, 2), "pin": pin.id, "depth_mm": round(depth, 1), "joint": i}, [round(float(x), 2), round(float(c), 2), round(ztop - depth / 2, 2)]))
            body = cq.Solid.makeCylinder(d / 2, depth, cq.Vector(float(x), float(c), ztop - depth), cq.Vector(0, 0, 1))
            no = f"{base_no}-QR{i:02d}" + (f"{len(placed)}" if n_pins == 2 else "")
            parts.append(GenPart(no, f"Quick-release pin {pin.id} (fuselage joint {i})", "fastener", body, fm.id, "purchased", standard=True,
                                 features=[Feature("fastener", pin.rule_id, pin.version, {"fastener_id": pin.id, "tool_free": Q.tool_free, "role": "fuselage section quick-release"})],
                                 mass_kg=pin.mass_g / 1000.0, mass_note=f"Mass from fastener rule {pin.rule_id}", material_rule_id=fm.rule_id))
            parts[-1].joints.append(GenJoint("quick_release_pin", lo.part_no, hi.part_no, Q.rule_id, Q.version, hardware=[no],
                                             params={"pin": pin.id, "joint": i, "hole_diameter_mm": round(2 * r_h, 2), "depth_mm": round(depth, 1)}))
            findings.append(Finding("joint.fuselage_quick_release", "PASS",
                                    f"Fuselage joint {i} (y={c:.0f} mm, field joint: {field[i]['reason']}): tool-free {pin.id} in the joint plane at x={x:.0f} mm, blind from the top skin ({depth:.0f} mm), through both {B:.1f} mm bulkheads; "
                                    f"edge distance {B:.1f} mm >= {e_req:.1f} mm ({ef:g} x {d:g} mm, rule {ed.rule_id if ed else 'default'}); clear of the tongue, dowels and cables by {Q.min_feature_gap_mm:g} mm. "
                                    "Retention is by the pin in double shear; no strength is claimed.", Q.rule_id, Q.version, hi.part_no, [round(float(x), 1), round(float(c), 1), round(ztop, 1)]))
            summary.append({"joint": i, "y_mm": round(c, 1), "x_mm": round(float(x), 1), "pin": pin.id, "hole_diameter_mm": round(2 * r_h, 2), "depth_mm": round(depth, 1),
                            "edge_distance_mm": round(B, 2), "edge_required_mm": round(e_req, 2), "part_no": no, "rule_id": Q.rule_id,
                            "joint_class": "field", "reason": field[i]["reason"], "classification_rule_id": field[i]["rule_id"]})
    return findings, summary
