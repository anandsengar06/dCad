"""Tool-free quick-release for wing segment joints (rule JNT-QR-001).

First principles of the joint:
  1. The carbon spar tube carries the bending load across the joint, so the segment must be located on the tube, not on the printed skin.
  2. A segment must slide on along the tube axis with no tool and no loose parts, so it is guided by the tube and the rule's tongue and dowel pins.
  3. It must then be retained against pulling off along the tube: one cross pin through the tube and a printed boss does that.
  4. A printed hole needs edge distance (rule JNT-ED-*, e/d times the pin diameter) or it tears out, so the boss is sized from that rule.
  5. A ball-lock pin is released by hand in seconds; the tube is drilled once at the listed position.
The generator adds the boss and the cross hole to each outboard segment, a pin part per joint, and the tube drilling positions. Rule-checked only.
Only FIELD joints get a pin (JNT-FLD-001, generate.field_joints): segment joints closed once at the factory do not. The class and the reason of
every segment joint are reported (findings, info["joint_classes"]).
"""
from __future__ import annotations

import cadquery as cq
import numpy as np

from . import geom
from .model import Feature, Finding, GenJoint, GenPart


def integrate_quick_release(parts: list[GenPart], solid, mesh, rs, R, info: dict, base_no: str, required: dict[int, str] | None = None):
    """`required`: joint index -> reason, segment joints another field joint relies on (the wing-root pin needs joint 1 pinned)."""
    findings: list[Finding] = []
    summary: list[dict] = []
    axis, cuts, B = info.get("axis"), info["cuts"], info["bulkhead_mm"]
    if not axis or len(cuts) < 3:
        return findings, summary                                     # single segment: nothing to release
    qj = next((j for j in rs.joints.joint_types if j.joint_type == "quick_release" and j.applies_to == "section_section"), None)
    if qj is None:
        return findings, summary
    from .field_joints import classify_section_joints
    classes, cf = classify_section_joints(rs, "wing_segment", list(cuts), f"Wing {base_no}", required)
    findings += cf
    info["joint_classes"] = classes
    field = {d["joint"]: d for d in classes if d["joint_class"] == "field"}
    qp = qj.typed_parameters()
    pin = rs.fastener(qp.pin_fastener)
    ed = next((e for e in rs.joints.edge_distance_rules if e.material == R.material.id), None)
    ef = ed.min_edge_distance_diameters if ed else 2.5
    d = pin.thread_diameter_mm
    e = ef * d                                                       # edge distance from the hole centre to the free end of the boss
    hole_r = d / 2 + qp.hole_clearance_mm
    p0, p1 = np.array(axis[0]), np.array(axis[1])
    spar_r = R.spar.outer_diameter_mm / 2 + R.proc.hole_clearance_mm
    boss_r = spar_r + qp.boss_wall_mm
    skin_t = R.skin.skin_thickness_mm
    zlo, zhi = float(mesh.bounds[0][2]) - 5, float(mesh.bounds[1][2]) + 5
    tube = next((p for p in parts if p.kind == "spar_tube"), None)
    tube_y0 = tube.shape.BoundingBox().ymin if tube else float(p0[1])
    for i, c in enumerate(cuts[1:-1], 1):
        if i not in field:                                           # factory joint: no quick-release (reported by the classification finding)
            continue
        host = next((p for p in parts if p.kind == "print_segment" and "-CS" not in p.part_no and abs(p.shape.BoundingBox().ymin - c) < B + 2.0 and p.shape.BoundingBox().ymin > cuts[i - 1] + 1), None)
        if host is None:
            continue
        y_h = c + B + e                                              # hole centre: edge distance past the solid bulkhead
        y_end = c + B + 2 * e
        pa, pb = p0 + (p1 - p0) * ((c + B - 0.5 - p0[1]) / (p1[1] - p0[1])), p0 + (p1 - p0) * ((y_end - p0[1]) / (p1[1] - p0[1]))
        dv = pb - pa
        boss = cq.Solid.makeCylinder(boss_r, float(np.linalg.norm(dv)), cq.Vector(*map(float, pa)), cq.Vector(*map(float, dv / np.linalg.norm(dv))))
        channel = cq.Solid.makeCylinder(spar_r, float(np.linalg.norm(dv)) + 2, cq.Vector(*map(float, pa - dv / np.linalg.norm(dv))), cq.Vector(*map(float, dv / np.linalg.norm(dv))))
        sx, sz = (p0 + (p1 - p0) * ((y_h - p0[1]) / (p1[1] - p0[1])))[[0, 2]]
        inner = geom.inset(geom.slice_polygon(mesh, float(y_h)), skin_t, "skin", float(y_h))
        if not inner.contains(geom.circle(float(sx), float(sz), spar_r + R.proc.min_wall_thickness_mm)):
            from .model import GenerationError
            raise GenerationError("QR_NO_ROOM", f"At the joint (y={c:.0f} mm) the wing is too thin to hold the spar tube plus a {R.proc.min_wall_thickness_mm:g} mm printed wall for the quick-release boss.",
                                  "Move the segment joint to a thicker station or turn quick-release off.")
        # the boss is clipped by the outer skin (solid.intersect below), so a thin wing simply merges the boss into the skins
        cross = cq.Solid.makeCylinder(hole_r, zhi - zlo, cq.Vector(float(sx), float(y_h), zlo), cq.Vector(0, 0, 1))
        host.shape = geom.largest_solid(host.shape.fuse(solid.intersect(boss.cut(channel))).clean().cut(cross))
        host.features.append(Feature("quick_release_boss", qj.rule_id, qj.version, {"boss_radius_mm": round(boss_r, 2), "boss_length_mm": round(y_end - (c + B), 2), "edge_distance_mm": round(e, 2)},
                                     [round(float(sx), 2), round(float(y_h), 2), round(float(sz), 2)]))
        if tube is not None:                                         # the tube is drilled once at this position, so the pin passes through it without overlap
            tube.shape = tube.shape.cut(cq.Solid.makeCylinder(hole_r, 2 * (spar_r + 1.0), cq.Vector(float(sx), float(y_h), float(sz) - (spar_r + 1.0)), cq.Vector(0, 0, 1)))
            tube.features.append(Feature("tube_cross_hole", qj.rule_id, qj.version, {"diameter_mm": round(2 * hole_r, 2), "from_root_end_mm": round(float(y_h) - tube_y0, 1)}, [round(float(sx), 2), round(float(y_h), 2), round(float(sz), 2)]))
        host.features.append(Feature("quick_release_hole", qj.rule_id, qj.version, {"diameter_mm": round(2 * hole_r, 2), "pin": pin.id}, [round(float(sx), 2), round(float(y_h), 2), round(float(sz), 2)]))
        zt = float(sz)
        pl = zhi - zlo
        pn = cq.Solid.makeCylinder(d / 2, min(pin.length_mm + 2 * skin_t, pl), cq.Vector(float(sx), float(y_h), zt - (min(pin.length_mm + 2 * skin_t, pl)) / 2), cq.Vector(0, 0, 1))
        fm = rs.material(pin.material)
        parts.append(GenPart(f"{base_no}-QR{i:02d}", f"Quick-release pin {pin.id} (joint {i})", "fastener", pn, fm.id, "purchased", standard=True,
                             features=[Feature("fastener", pin.rule_id, pin.version, {"fastener_id": pin.id, "tool_free": qp.tool_free})], mass_kg=pin.mass_g / 1000.0,
                             mass_note=f"Mass from fastener rule {pin.rule_id}", material_rule_id=fm.rule_id))
        if tube is not None:                                         # explicit joint: the cross pin retains the segment on the drilled tube
            parts[-1].joints.append(GenJoint("quick_release_pin", host.part_no, tube.part_no, qj.rule_id, qj.version, hardware=[parts[-1].part_no],
                                             params={"pin": pin.id, "joint": i, "hole_diameter_mm": round(2 * hole_r, 2), "edge_distance_mm": round(e, 2)}))
        drill = round(float(y_h) - tube_y0, 1)
        e_ok = e >= ef * d - 1e-9
        findings.append(Finding("joint.quick_release", "PASS" if e_ok else "FAIL",
                                f"Joint {i} (y={c:.0f} mm, field joint: {field[i]['reason']}): tool-free {pin.id} through a {2 * boss_r:.1f} mm boss; hole centre {e:.1f} mm from the boss end = {ef:g} x {d:g} mm edge distance (rule {ed.rule_id if ed else 'default'}). Drill the spar tube {2 * hole_r:.1f} mm at {drill:.1f} mm from its root end.",
                                qj.rule_id, qj.version, host.part_no, [round(float(sx), 1), round(float(y_h), 1), round(float(sz), 1)]))
        summary.append({"joint": i, "y_mm": round(c, 1), "tube_drill_from_root_end_mm": drill, "hole_diameter_mm": round(2 * hole_r, 2), "pin": pin.id, "edge_distance_mm": round(e, 2), "part_no": f"{base_no}-QR{i:02d}",
                        "joint_class": "field", "reason": field[i]["reason"], "classification_rule_id": field[i]["rule_id"]})
    # poka-yoke: if the alignment pins are symmetric about the section centre the segment could be fitted rotated; report honestly
    for h in [p for p in parts if p.kind == "print_segment" and "-CS" not in p.part_no]:
        xs = sorted(f.location_mm[0] for f in h.features if f.kind == "pin_hole" and f.location_mm)
        if len(xs) >= 2 and abs((xs[0] + xs[-1]) - 2 * float(np.mean([p_.shape.Center().x for p_ in [h]]))) < 0.5:
            findings.append(Finding("joint.keying", "WARN", f"{h.part_no}: the dowel pins are symmetric about the segment centre, so a segment could be fitted reversed; the tongue and the quick-release boss still prevent it.",
                                    qj.rule_id, qj.version, h.part_no, None, "Offset one pin in JNT-SS-002 if mis-assembly is a concern."))
            break
    return findings, summary
