"""Control surfaces on a tail surface that is PART OF a printed fuselage body (a fin with a rudder, a stabiliser with an elevator).

The fuselage CAD is one solid: tube plus fin / stabiliser. The owner marks the tail surface once with a box (`region_mm` =
[xmin, xmax, ymin, ymax, zmin, zmax], mm, aircraft frame) that encloses the fin or stabiliser and stays clear of the tube. Then:
  * the region is split off as a DERIVED copy (the upload is never changed): fin = body AND box, tube = body MINUS box;
  * the fin is turned into the wing frame (span along Y from its root at Y = 0): a vertical fin is rotated about X so its height
    becomes the span; a stabiliser is only shifted so its root is at Y = 0 (it must lie on the +Y side of the centre line);
  * it is built with the SAME print machinery and rules as a printed tail: segments, spar, pin hinge JNT-HNG-001, horn JNT-HRN-001,
    clearance sweep AWC-CSC-001 (generate_parts + integrate_control_surfaces), then turned back into the fuselage frame;
  * the tube goes through the normal printed-fuselage generator; the two are joined by a bonded root joint recorded as a joint.
Rule-checked only: the bond between fin and tube is not analysed (WARN says so). The positions inside the control-surface
feature records and summary are in the TAIL-SURFACE frame (span along Y), stated in the summary entry (`frame`)."""
from __future__ import annotations

import cadquery as cq
import numpy as np
import trimesh

from . import geom
from .model import Feature, Finding, GenerationError, GenJoint, GenPart
from .orientation import tessellate

KINDS = {"fin": ("vertical_tail", "VTL"), "stabiliser": ("horizontal_tail", "HTL")}


def parse_region(specs: list[dict]) -> dict:
    """Group the control-surface specs of a fuselage design by tail surface. Every spec needs tail_surface ('fin' | 'stabiliser') and
    region_mm; all specs of one tail surface must give the same region. Returns {kind: {"region": [6 floats], "specs": [...]}}."""
    out: dict[str, dict] = {}
    for i, it in enumerate(specs):
        name = it.get("name") or f"CS{i + 1}"
        k = str(it.get("tail_surface") or "").lower()
        if k not in KINDS:
            raise GenerationError("COS_FUSELAGE_NEEDS_TAIL_SURFACE", f"'{name}': a control surface on a fuselage part needs tail_surface = 'fin' or 'stabiliser' and the region_mm of that tail surface.",
                                  "In the Control surfaces tab choose the tail surface and mark its box (x, y, z from-to in mm), or put the control surface on a wing/tail upload.")
        r = it.get("region_mm")
        if not (isinstance(r, (list, tuple)) and len(r) == 6 and all(isinstance(v, (int, float)) for v in r) and r[0] < r[1] and r[2] < r[3] and r[4] < r[5]):
            raise GenerationError("TAIL_REGION_INVALID", f"'{name}': region_mm must be [xmin, xmax, ymin, ymax, zmin, zmax] in mm with each min below its max.",
                                  "Mark a box that encloses the fin or stabiliser and stays clear of the tube.")
        r = [float(v) for v in r]
        g = out.setdefault(k, {"region": r, "specs": []})
        if g["region"] != r:
            raise GenerationError("TAIL_REGION_MISMATCH", f"All control surfaces on the {k} must use the same region_mm ('{name}' differs).", "Give the same box for every control surface of one tail surface.")
        g["specs"].append({kk: vv for kk, vv in it.items() if kk not in ("tail_surface", "region_mm")})
    return out


def _forward(kind: str, region: list[float]):
    """Functions that move a SHAPE from the fuselage frame into the tail-surface frame and back, and the same for a point."""
    x0, x1, y0, y1, z0, z1 = region
    if kind == "fin":
        def to(shape):
            return shape.translate(cq.Vector(0, 0, -z0)).rotate(cq.Vector(0, 0, 0), cq.Vector(1, 0, 0), -90)

        def back(shape):
            return shape.rotate(cq.Vector(0, 0, 0), cq.Vector(1, 0, 0), 90).translate(cq.Vector(0, 0, z0))

        def pt(p):                                        # tail frame -> fuselage frame
            return [p[0], -p[2], p[1] + z0]
    else:
        def to(shape):
            return shape.translate(cq.Vector(0, -y0, 0))

        def back(shape):
            return shape.translate(cq.Vector(0, y0, 0))

        def pt(p):
            return [p[0], p[1] + y0, p[2]]
    return to, back, pt


def split_region(solid, kind: str, region: list[float]):
    """(tail_surface_solid, tube_solid) from the fuselage solid; raises an actionable error when the box does not separate them."""
    x0, x1, y0, y1, z0, z1 = region
    if kind == "stabiliser" and y0 < -1e-6:
        raise GenerationError("TAIL_REGION_NEGATIVE_Y", f"The stabiliser region starts at y = {y0:g} mm. Mark the half on the +Y side of the centre line (ymin >= 0); the generator works on one half.",
                              "Set ymin to 0 or more, or flip the model so the half you mark is on +Y.")
    box = cq.Solid.makeBox(x1 - x0, y1 - y0, z1 - z0, cq.Vector(x0, y0, z0))
    fin = solid.intersect(box)
    sols = [s for s in fin.Solids() if s.Volume() > 1.0]
    if not sols:
        raise GenerationError("TAIL_REGION_EMPTY", f"The {kind} region holds no material of this part.", "Move or enlarge the box so it encloses the fin / stabiliser.")
    fin = max(sols, key=lambda s: s.Volume())
    if sum(s.Volume() for s in sols) > 1.02 * fin.Volume():
        raise GenerationError("TAIL_REGION_NOT_ONE_PIECE", f"The {kind} region holds {len(sols)} separate pieces of material.", "Shrink the box so it encloses only the fin / stabiliser (one connected piece).")
    tube = solid.cut(box)
    tsols = [s for s in tube.Solids() if s.Volume() > 1.0]
    if not tsols or max(s.Volume() for s in tsols) < 0.2 * solid.Volume():
        raise GenerationError("TAIL_REGION_SWALLOWS_BODY", f"The {kind} region contains most of the fuselage body.", "Mark a box around the fin / stabiliser only, clear of the tube.")
    tube = max(tsols, key=lambda s: s.Volume())
    return fin, tube


def build_tail_parts(kind: str, group: dict, solid, rs, opts, base_no: str, info_rules_holder: dict):
    """Fin / stabiliser parts in the FUSELAGE frame + findings + summary entries. `info_rules_holder` receives nothing; kept for symmetry."""
    from .control_surface import CSSpec, integrate_control_surfaces
    from .design import generate_parts
    part_class, code = KINDS[kind]
    region = group["region"]
    fin, tube = split_region(solid, kind, region)
    to, back, pt = _forward(kind, region)
    fin_g = to(fin)
    fin_m = tessellate(fin_g)
    no = f"{code}-{base_no.split('-')[-1]}"
    parts, notes, info = generate_parts(fin_g, fin_m, rs, opts, no, "wing")
    cf, cs_sum = integrate_control_surfaces(parts, fin_g, fin_m, rs, info["rules"], info, CSSpec.parse(group["specs"], fin_m), no, opts, [])
    for p in parts:
        p.shape = back(p.shape)
        p.infill_zones = [back(z) for z in p.infill_zones]
        for f in p.features:
            if f.location_mm:
                f.location_mm = [round(float(v), 2) for v in pt(f.location_mm)]
    for c in cs_sum:
        c["frame"] = f"{kind} frame (span along Y from the root)"
        c["tail_surface"] = kind
    return parts, cf, cs_sum, tube, notes, no


def join_root(kind: str, tail_parts: list[GenPart], body_parts: list[GenPart], region: list[float]) -> tuple[list[GenJoint], list[Finding]]:
    """Bonded root joint between the tail surface and the fuselage part nearest its root, and the WARN that the bond is not analysed."""
    x0, x1, y0, y1, z0, z1 = region
    root = np.array([(x0 + x1) / 2, (y0 + y1) / 2, z0] if kind == "fin" else [(x0 + x1) / 2, y0, (z0 + z1) / 2])
    tp = [p for p in tail_parts if p.process == "print" and p.kind not in ("control_surface", "control_horn", "hinge_cap")]
    if not tp or not body_parts:
        return [], []

    def dist(p):
        c = p.shape.Center()
        return float(np.linalg.norm(np.array([c.x, c.y, c.z]) - root))
    t = min(tp, key=dist)
    b = min((p for p in body_parts if p.process == "print"), key=dist)
    j = GenJoint("bonded", b.part_no, t.part_no, None, None, params={"role": f"{kind} root bonded to the fuselage body", "flat_root_face": True}, method="bond")
    f = Finding("fuselage.tail_root_joint", "WARN", f"The {kind} ({t.part_no}) is joined to the fuselage part {b.part_no} by bonding the flat cut face where the box meets the tube; "
                f"the bond and the load path are not analysed. Rule-checked only.", None, None, t.part_no, [round(float(v), 1) for v in root],
                suggested_fix="Check the root joint by hand (bond area, a pin or tongue if the fin takes load).")
    return [j], [f]
