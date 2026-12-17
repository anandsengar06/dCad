"""Print-method generator for lifting surfaces (wing, tail): split to fit the printer, hollow with ribs,
carbon spar through every segment, tongue-and-groove + dowel pins between segments.

Deterministic: same (geometry, rule set, options) -> same parts, same numbers. Every feature records the
rule_id/version that produced it. Axis frame: X aft, Y span (root at min Y), Z up, mm.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cadquery as cq
import numpy as np
import trimesh
from shapely.geometry import Polygon

from dronecad import progress
from dronecad.rules.ruleset import RuleSet

from . import geom
from .model import GenJoint, Feature, GenPart, GenerationError, stock_dowel

# Algorithm constants (not design rules): section sampling and feature search.
STATION_STEP_MM = 80.0          # spacing of interior cross-sections used to loft each cavity
TONGUE_CHORD_FRACTION = 0.25    # tongue length as a fraction of local chord
TONGUE_MIN_LENGTH_MM = 20.0
SCAN_STEP = 0.01                # chord-fraction step when searching for room for a feature
RIB_EDGE_EPS_MM = 0.5


@dataclass
class PrintOptions:
    printer_id: str | None = None
    material_id: str | None = None
    segments: int | None = None          # None = fewest segments that fit the printer
    infill_pct: float | None = None      # None = rule default
    supports_accepted: tuple = ()        # part numbers whose supports a person accepted (fix-it 'Accept supports', PRC-PRINT-001)


@dataclass
class Rules:
    proc: object
    rib: object
    skin: object
    spar: object
    lh: object
    tongue: object
    pin: object
    printer: object
    material: object


def pick_rules(rs: RuleSet, opts: PrintOptions, need_spar: bool = True) -> Rules:
    def first(items, pred, what):
        for x in items:
            if pred(x):
                return x
        raise GenerationError("RULE_MISSING", f"The rule set {rs.ruleset_id} has no {what} for the print method.",
                              "Ask an Admin to add it (see config/rules).")
    printer = rs.printer(opts.printer_id)
    mat_id = opts.material_id or printer.supported_materials[0]
    if mat_id not in printer.supported_materials:
        raise GenerationError("MATERIAL_NOT_ON_PRINTER",
                              f"Printer '{printer.id}' is not configured to print '{mat_id}' "
                              f"(allowed: {', '.join(printer.supported_materials)}).",
                              "Pick an allowed material, or ask an Admin to update config/rules/printers.yaml.")
    material = rs.material(mat_id)
    if material.requires_hardened_nozzle and printer.nozzle_material != "hardened_steel":
        raise GenerationError("NOZZLE_NOT_SUITABLE", f"'{mat_id}' is abrasive and needs a hardened-steel nozzle; "
                              f"'{printer.id}' is set to {printer.nozzle_material}.", "Choose another material or printer.")
    s = rs.structure
    return Rules(
        proc=rs.process("print"),
        rib=first(s.rib_rules, lambda r: "print" in r.applies_to_methods, "rib rule"),
        skin=first(s.skin_rules, lambda r: "print" in r.applies_to_methods, "skin rule"),
        spar=first(s.spar_rules, lambda r: "print" in r.applies_to_methods and r.spar_type == "tube", "spar tube rule") if need_spar else None,
        lh=first(s.lightening_hole_rules, lambda r: r.process == "print", "lightening-hole rule"),
        tongue=first(rs.joints.joint_types, lambda j: j.joint_type == "tongue_and_groove" and j.applies_to == "section_section", "section tongue-and-groove joint"),
        pin=first(rs.joints.joint_types, lambda j: j.joint_type == "alignment_pins" and j.applies_to == "section_section", "section alignment-pin joint"),
        printer=printer, material=material)


def fits_printer(dx: float, dy: float, dz: float, printer, margin: float) -> bool:
    bed = sorted(v - 2 * margin for v in printer.build_volume_mm)
    return all(a <= b + 1e-9 for a, b in zip(sorted((dx, dy, dz)), bed))


class Axis:
    """Straight spar axis from the root to the tip section."""

    def __init__(self, p0, p1):
        self.p0, self.p1 = np.array(p0, float), np.array(p1, float)
        self.d = self.p1 - self.p0

    def at(self, y: float) -> np.ndarray:
        return self.p0 + self.d * ((y - self.p0[1]) / self.d[1])

    @property
    def length(self) -> float:
        return float(np.linalg.norm(self.d))


def _spar_axis(mesh, y0, y1, pct) -> Axis:
    pts = []
    for y in (y0, y1):
        poly = geom.slice_polygon(mesh, y)
        x0, _, x1, _ = poly.bounds
        x = x0 + pct / 100.0 * (x1 - x0)
        zr = geom.z_range_at_x(poly, x)
        if zr is None:
            raise GenerationError("SPAR_OUTSIDE_SECTION", f"The spar location ({pct:g}% chord) is outside the section at y={y:.1f}.", "Check spar location in structure.yaml.")
        pts.append((x, y, (zr[0] + zr[1]) / 2))
    return Axis(*pts)


def _clear(poly: Polygon, fp: Polygon, others: list[Polygon], web: float) -> bool:
    return poly.contains(fp) and all(fp.distance(o) >= web for o in others)


def _scan(preferred: float, lo: float, hi: float):
    yield preferred
    k = 1
    while preferred + k * SCAN_STEP <= hi or preferred - k * SCAN_STEP >= lo:
        for f in (preferred + k * SCAN_STEP, preferred - k * SCAN_STEP):
            if lo <= f <= hi:
                yield f
        k += 1


def plan_joint(y: float, mesh, R: Rules, axis: Axis, skin_t: float) -> dict:
    """Decide where the tongue and the dowel pins go at a cut plane. Raises if there is no room."""
    outer = geom.slice_polygon(mesh, y)
    inner = geom.inset(outer, skin_t, "skin", y)
    safe = inner.buffer(-RIB_EDGE_EPS_MM)
    xmin, _, xmax, _ = outer.bounds
    chord = xmax - xmin
    web = R.lh.min_web_between_holes_mm
    c = R.tongue.parameters["fit_clearance_mm"]
    tp = R.tongue.typed_parameters()
    pp = R.pin.typed_parameters()
    hole_clear = max(pp.fit_clearance_mm, R.proc.hole_clearance_mm)
    occupied = []
    if axis is not None:
        sx, _, sz = axis.at(y)
        occupied.append(geom.circle(sx, sz, R.spar.outer_diameter_mm / 2 + R.proc.hole_clearance_mm))

    L = max(TONGUE_MIN_LENGTH_MM, TONGUE_CHORD_FRACTION * chord)
    tongue = None
    for f in _scan(0.50, 0.30, 0.85):
        x = xmin + f * chord
        zr = geom.z_range_at_x(inner, x)
        if not zr:
            continue
        z = (zr[0] + zr[1]) / 2
        fp = geom.rect(x, z, L + 2 * c, tp.tongue_width_mm + 2 * c)
        if _clear(safe, fp, occupied, web):
            tongue = {"x": x, "z": z, "length": L, "width": tp.tongue_width_mm, "depth": tp.tongue_depth_mm, "clearance": c}
            occupied.append(fp)
            break
    if tongue is None:
        raise GenerationError("TONGUE_DOES_NOT_FIT", f"No room for the {tp.tongue_width_mm:g} x {L:.0f} mm tongue at y={y:.0f} mm "
                              "inside the skin, away from the spar.", "Move the cut (change segment count), reduce tongue size or skin thickness.")
    pins = []
    prefs = list(np.linspace(0.12, 0.78, pp.pin_count)) if pp.pin_count > 1 else [0.72]
    r = pp.pin_diameter_mm / 2 + hole_clear
    for pref in prefs:
        placed = False
        for f in _scan(float(pref), 0.05, 0.9):
            x = xmin + f * chord
            zr = geom.z_range_at_x(inner, x)
            if not zr:
                continue
            z = (zr[0] + zr[1]) / 2
            fp = geom.circle(x, z, r + R.proc.min_wall_thickness_mm)
            if _clear(safe, fp, occupied, web):
                pins.append({"x": x, "z": z, "d": pp.pin_diameter_mm, "hole_r": r})
                occupied.append(fp)
                placed = True
                break
        if not placed:
            raise GenerationError("PIN_DOES_NOT_FIT", f"No room for a {pp.pin_diameter_mm:g} mm dowel pin at y={y:.0f} mm.",
                                  "Reduce pin diameter/count in joints.yaml or change the segment count.")
    return {"y": y, "tongue": tongue, "pins": pins, "chord": chord}


def _check_spar_fits(mesh, R: Rules, axis: Axis, y0: float, y1: float, skin_t: float):
    r = R.spar.outer_diameter_mm / 2 + R.proc.hole_clearance_mm
    n = max(2, int(math.ceil((y1 - y0) / 25.0)) + 1)
    for y in np.linspace(y0, y1, n):
        inner = geom.inset(geom.slice_polygon(mesh, float(y)), skin_t, "skin", float(y))
        x, _, z = axis.at(float(y))
        if not inner.contains(geom.circle(x, z, r)):
            zr = geom.z_range_at_x(inner, x)
            room = (zr[1] - zr[0]) if zr else 0.0
            raise GenerationError("SPAR_DOES_NOT_FIT",
                                  f"The {R.spar.outer_diameter_mm:g} mm spar tube ({R.spar.rule_id}) does not fit inside the skin "
                                  f"at y={y:.0f} mm: interior height there is {room:.1f} mm, hole needs {2 * r:.1f} mm.",
                                  "Use a smaller spar tube, thinner skin, or move the spar to a thicker chord position.")


def _rib_ys(a: float, b: float, y0: float, grid: float, t: float, bt_root: float, bt_tip: float) -> list[float]:
    out, j = [], 1
    while y0 + j * grid < b:
        y = y0 + j * grid
        if y - t / 2 >= a + bt_root + 0.5 and y + t / 2 <= b - bt_tip - 0.5:
            out.append(y)
        j += 1
    return out


def _lightening_holes(inner: Polygon, spar_keepout: Polygon, R: Rules) -> list[tuple[float, float, float]]:
    """Greedy, deterministic row of circular holes from the leading edge backward."""
    lh = R.lh
    safe = inner.buffer(-lh.min_edge_distance_mm)
    if safe.is_empty:
        return []
    xmin, _, xmax, _ = safe.bounds
    holes: list[tuple[float, float, float]] = []
    cursor = xmin
    while cursor < xmax:
        placed = False
        c = cursor + lh.min_hole_diameter_mm / 2
        zr = geom.z_range_at_x(inner, c)
        if zr:
            h = zr[1] - zr[0]
            d = min(lh.max_hole_height_ratio * h, h - 2 * lh.min_edge_distance_mm)
            if d >= lh.min_hole_diameter_mm:
                c = cursor + d / 2
                zr2 = geom.z_range_at_x(inner, c)
                if zr2:
                    h2 = zr2[1] - zr2[0]
                    d = min(d, lh.max_hole_height_ratio * h2, h2 - 2 * lh.min_edge_distance_mm)
                    z = (zr2[0] + zr2[1]) / 2
                    fp = geom.circle(c, z, d / 2)
                    if d >= lh.min_hole_diameter_mm and safe.contains(fp) and (spar_keepout.is_empty or fp.distance(spar_keepout) >= lh.min_web_between_holes_mm):
                        holes.append((c, z, d))
                        cursor = c + d / 2 + lh.min_web_between_holes_mm
                        placed = True
        if not placed:
            cursor += 1.0
    return holes


def choose_cuts(solid, mesh, R: Rules, segments: int | None, tongue_depth: float) -> list[float]:
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    span = y1 - y0
    margin = R.proc.plate_margin_mm
    grid = R.rib.rib_spacing_mm

    def build(n):
        ideal = [y0 + k * span / n for k in range(1, n)]
        cuts = [y0] + [y0 + round((c - y0) / grid) * grid for c in ideal] + [y1]
        if any(b - a < 3 * grid * 0.5 for a, b in zip(cuts, cuts[1:])):
            cuts = [y0] + ideal + [y1]
        return cuts

    def ok(cuts):
        for a, b in zip(cuts, cuts[1:]):
            pa, pb = geom.slice_polygon(mesh, a), geom.slice_polygon(mesh, b)
            dx = max(pa.bounds[2] - pa.bounds[0], pb.bounds[2] - pb.bounds[0])
            z0 = min(pa.bounds[1], pb.bounds[1]); z1 = max(pa.bounds[3], pb.bounds[3])
            if not fits_printer(dx, (b - a) + tongue_depth, z1 - z0, R.printer, margin):
                return False
        return True

    if segments:
        cuts = build(segments)
        if not ok(cuts):
            raise GenerationError("SEGMENTS_DO_NOT_FIT", f"{segments} segment(s) do not fit the {R.printer.id} build volume "
                                  f"{R.printer.build_volume_mm} mm (margin {margin:g} mm).", "Use more segments or a larger printer.")
        return cuts
    for n in range(1, 41):
        cuts = build(n)
        if ok(cuts):
            return cuts
    raise GenerationError("DOES_NOT_FIT", f"Even 40 segments do not fit the {R.printer.id} build volume.",
                          "The chord or thickness exceeds the bed; choose a larger printer or split the part chordwise (not supported yet).")


def generate_print_lifting_surface(solid: cq.Shape, mesh: trimesh.Trimesh, rs: RuleSet, opts: PrintOptions, base_no: str, kind: str = "wing", mount_root: bool = False, tube_extension_mm: float = 0.0):
    """kind='wing': straight carbon spar through every segment. kind='fuselage': the barrel is passed in already laid
    along +Y (see generate.design); no spar, frames and joints only."""
    has_spar = kind == "wing"
    R = pick_rules(rs, opts, need_spar=has_spar)
    mat = R.material
    skin_t, rib_t = R.skin.skin_thickness_mm, R.rib.rib_thickness_mm
    if not (mat.thickness_min_mm <= skin_t <= mat.thickness_max_mm):
        raise GenerationError("SKIN_OUT_OF_MATERIAL_RANGE", f"Skin {skin_t:g} mm is outside {mat.id}'s range.", "Adjust rules.")
    tp = R.tongue.typed_parameters()
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    xmin, zmin, xmax, zmax = float(mesh.bounds[0][0]) - 5, float(mesh.bounds[0][2]) - 5, float(mesh.bounds[1][0]) + 5, float(mesh.bounds[1][2]) + 5

    cuts = choose_cuts(solid, mesh, R, opts.segments, tp.tongue_depth_mm)
    n = len(cuts) - 1
    axis = None
    if has_spar:
        axis = _spar_axis(mesh, y0, y1, R.spar.location_pct_chord)
        _check_spar_fits(mesh, R, axis, y0, y1, skin_t)
    B = tp.tongue_depth_mm + 2 * rib_t                  # bulkhead thickness at joints
    end_t = 2 * rib_t                                   # closed outer ends (fuselage joint is a later step)
    joints = [plan_joint(c, mesh, R, axis, skin_t) for c in cuts[1:-1]]
    pin_need = B                                        # at least B/2 into each segment's joint bulkhead
    pin_len, pin_stock = stock_dowel(rs, R.pin, pin_need, "Segment joint dowel pins") if joints else (pin_need, None)   # rounded UP to a stocked length
    if joints and pin_len / 2 > B - rib_t:
        raise GenerationError("DOWEL_TOO_LONG_FOR_BULKHEAD", f"The next stocked dowel length ({pin_len:g} mm, {pin_stock.rule_id}) would need {pin_len / 2:.1f} mm deep "
                              f"holes, but the {B:.1f} mm joint bulkhead allows at most {B - rib_t:.1f} mm (one rib thickness, {R.rib.rule_id}, stays behind each hole).",
                              f"Add a stocked length between {pin_need:.1f} and {2 * (B - rib_t):.1f} mm to {pin_stock.rule_id}, or use a deeper tongue ({R.tongue.rule_id}).")
    spar_r = (R.spar.outer_diameter_mm / 2 + R.proc.hole_clearance_mm) if has_spar else 0.0
    notes = ([f"Material {mat.id} ({mat.rule_id}) overrides the rule material '{R.rib.material}' for printed parts."] if mat.id != R.rib.material else []) + [
             (f"Segments: {n}; cut planes at y = {', '.join(f'{c:.0f}' for c in cuts[1:-1])} mm snapped to the rib grid." if cuts[1:-1] else f"Segments: {n}; no cut plane (the part fits one print)."),
             "Panel only (one side); mirror for the opposite wing." if has_spar else ("Control surface segments; ribs at the rib grid." if kind == "control_surface" else "Fuselage barrel segments; frames at the rib grid.")]

    parts: list[GenPart] = []
    for k in progress.each(range(n), "Building the wing segments"):
        a, b = cuts[k], cuts[k + 1]
        bt_root = B if (k > 0 or mount_root) else end_t
        bt_tip = B if k < n - 1 else end_t
        piece = geom.largest_solid(solid.intersect(geom.box_at(xmin, xmax, a, b, zmin, zmax)))
        # --- cavity = inner loft minus bulkheads and ribs
        n_st = max(2, int(math.ceil((b - a) / STATION_STEP_MM)) + 1)
        polys = [(float(y), geom.inset(geom.slice_polygon(mesh, float(y)), skin_t, "skin", float(y))) for y in np.linspace(a, b, n_st)]
        cavity = geom.loft_polygons(polys)
        rib_ys = _rib_ys(a, b, y0, R.rib.rib_spacing_mm, rib_t, bt_root, bt_tip)
        slabs = [geom.box_at(xmin, xmax, a - 1, a + bt_root, zmin, zmax), geom.box_at(xmin, xmax, b - bt_tip, b + 1, zmin, zmax)]
        slabs += [geom.box_at(xmin, xmax, y - rib_t / 2, y + rib_t / 2, zmin, zmax) for y in rib_ys]
        cav_net = cavity.cut(*slabs)
        part = geom.largest_solid(piece.cut(cav_net))
        feats = [Feature("shell", R.skin.rule_id, R.skin.version, {"skin_thickness_mm": skin_t}),
                 Feature("bulkhead", R.rib.rule_id, R.rib.version, {"root_thickness_mm": bt_root, "tip_thickness_mm": bt_tip})]
        for y in rib_ys:
            feats.append(Feature("rib", R.rib.rule_id, R.rib.version, {"thickness_mm": rib_t}, [0, round(y, 2), 0]))
        # --- spar channel through the whole segment
        if has_spar:
            pa, pb = axis.at(a - 1.0), axis.at(b + 1.0)
            dvec = pb - pa
            spar_cut = cq.Solid.makeCylinder(spar_r, float(np.linalg.norm(dvec)), cq.Vector(*map(float, pa)), cq.Vector(*map(float, dvec / np.linalg.norm(dvec))))
            part = geom.largest_solid(part.cut(spar_cut))
            feats.append(Feature("spar_hole", R.spar.rule_id, R.spar.version,
                                 {"tube_od_mm": R.spar.outer_diameter_mm, "hole_diameter_mm": 2 * spar_r}, [round(float(v), 2) for v in axis.at((a + b) / 2)]))
        # --- lightening holes in ribs
        cuts_lh = []
        for y in rib_ys:
            inner = geom.inset(geom.slice_polygon(mesh, y), skin_t, "skin", y)
            keep = geom.circle(float(axis.at(y)[0]), float(axis.at(y)[2]), spar_r) if has_spar else Polygon()
            for (cx, cz, d) in _lightening_holes(inner, keep, R):
                cuts_lh.append(geom.cylinder_y(cx, cz, y - rib_t / 2 - 0.2, y + rib_t / 2 + 0.2, d / 2))
                feats.append(Feature("lightening_hole", R.lh.rule_id, R.lh.version, {"diameter_mm": round(d, 2)}, [round(cx, 2), round(y, 2), round(cz, 2)]))
        if cuts_lh:
            part = geom.largest_solid(part.cut(*cuts_lh))
        # --- joint features
        if k > 0:                                       # root side: groove + pin holes
            j = joints[k - 1]
            t = j["tongue"]
            groove = geom.box_at(t["x"] - t["length"] / 2 - t["clearance"], t["x"] + t["length"] / 2 + t["clearance"], a - 0.2,
                                 a + t["depth"] + t["clearance"], t["z"] - t["width"] / 2 - t["clearance"], t["z"] + t["width"] / 2 + t["clearance"])
            part = geom.largest_solid(part.cut(groove))
            feats.append(Feature("groove", R.tongue.rule_id, R.tongue.version, {"depth_mm": t["depth"] + t["clearance"], "width_mm": t["width"] + 2 * t["clearance"]}, [round(t["x"], 2), round(a, 2), round(t["z"], 2)]))
            holes = [geom.cylinder_y(p["x"], p["z"], a - 0.2, a + pin_len / 2, p["hole_r"]) for p in j["pins"]]
            part = geom.largest_solid(part.cut(*holes))
            for p in j["pins"]:
                feats.append(Feature("pin_hole", R.pin.rule_id, R.pin.version, {"diameter_mm": 2 * p["hole_r"], "depth_mm": pin_len / 2}, [round(p["x"], 2), round(a, 2), round(p["z"], 2)]))
        if k < n - 1:                                   # tip side: tongue + pin holes
            j = joints[k]
            t = j["tongue"]
            tongue = geom.box_at(t["x"] - t["length"] / 2, t["x"] + t["length"] / 2, b - 1.0, b + t["depth"], t["z"] - t["width"] / 2, t["z"] + t["width"] / 2)
            holes = [geom.cylinder_y(p["x"], p["z"], b - pin_len / 2, b + 0.2, p["hole_r"]) for p in j["pins"]]
            part = geom.largest_solid(part.cut(*holes))
            part = geom.largest_solid(part.fuse(tongue))
            feats.append(Feature("tongue", R.tongue.rule_id, R.tongue.version, {"depth_mm": t["depth"], "width_mm": t["width"], "length_mm": t["length"]}, [round(t["x"], 2), round(b, 2), round(t["z"], 2)]))
            for p in j["pins"]:
                feats.append(Feature("pin_hole", R.pin.rule_id, R.pin.version, {"diameter_mm": 2 * p["hole_r"], "depth_mm": pin_len / 2}, [round(p["x"], 2), round(b, 2), round(p["z"], 2)]))
        part = part.clean() if hasattr(part, "clean") else part
        if not part.isValid():
            raise GenerationError("INVALID_PART", f"Segment {k + 1} is not a valid solid after features were added.", "Try a different segment count.")
        parts.append(GenPart(f"{base_no}-S{k + 1:02d}", f"Printed {'wing' if has_spar else 'fuselage'} segment {k + 1}/{n}", "print_segment", part, mat.id, "print",
                             features=feats, material_rule_id=mat.rule_id, infill_zones=[slabs[0], slabs[1]]))

    # --- purchased parts: spar tube (wings only) + dowel pins
    if has_spar:
        p0 = axis.at(y0 - tube_extension_mm) if tube_extension_mm else axis.p0
        L = float(np.linalg.norm(axis.p1 - p0))
        dirv = (axis.p1 - p0) / L
        od, wall = R.spar.outer_diameter_mm, R.spar.wall_thickness_mm
        tube = cq.Solid.makeCylinder(od / 2, L, cq.Vector(*map(float, p0)), cq.Vector(*map(float, dirv))).cut(
            cq.Solid.makeCylinder(od / 2 - wall, L, cq.Vector(*map(float, p0)), cq.Vector(*map(float, dirv))))
        sm = rs.material(R.spar.material)
        parts.append(GenPart(f"{base_no}-SPAR", f"Spar tube {od:g} x {wall:g} x {L:.0f} mm", "spar_tube", tube, sm.id, "purchased",
                             standard=True, features=[Feature("spar_tube", R.spar.rule_id, R.spar.version, {"length_mm": round(L, 2), "od_mm": od, "wall_mm": wall})],
                             material_rule_id=sm.rule_id))
        for seg in parts:                               # explicit joints: the tube runs through every segment's spar hole
            if seg.kind == "print_segment":
                seg.joints.append(GenJoint("spar_in_part", seg.part_no, f"{base_no}-SPAR", R.spar.rule_id, R.spar.version,
                                           params={"hole_diameter_mm": round(2 * spar_r, 3), "tube_od_mm": od}))
    pp = R.pin.typed_parameters()
    pm = rs.material(pp.pin_material)
    idx = 1
    for k, j in enumerate(joints, 1):                    # explicit joints: segment k to k+1 by the tongue + its dowel pins
        pins_j = [f"{base_no}-PIN{idx + q:02d}" for q in range(len(j["pins"]))]
        parts[k].joints.append(GenJoint("segment_tongue_dowel", f"{base_no}-S{k:02d}", f"{base_no}-S{k + 1:02d}", R.tongue.rule_id, R.tongue.version,
                                        hardware=pins_j, params={"y_mm": round(float(j["y"]), 2), "dowel_rule_id": R.pin.rule_id,
                                                                 "dowel_length_mm": pin_len, "dowel_count": len(pins_j)}))
        for p in j["pins"]:
            pin = cq.Solid.makeCylinder(pp.pin_diameter_mm / 2, pin_len, cq.Vector(p["x"], j["y"] - pin_len / 2, p["z"]), cq.Vector(0, 1, 0))
            parts.append(GenPart(f"{base_no}-PIN{idx:02d}", f"Dowel pin {pp.pin_diameter_mm:g} x {pin_len:g} mm", "dowel_pin", pin, pm.id, "purchased",
                                 standard=True, features=[Feature("dowel_pin", R.pin.rule_id, R.pin.version, {"diameter_mm": pp.pin_diameter_mm, "length_mm": pin_len,
                                                                                                           "required_length_mm": round(pin_need, 2), "stock_rule_id": pin_stock.rule_id}),
                                                          Feature("dowel_standard_length", pin_stock.rule_id, pin_stock.version, {"length_mm": pin_len, "required_length_mm": round(pin_need, 2)})],
                                 material_rule_id=pm.rule_id))
            idx += 1
    return parts, notes, {"cuts": cuts, "segments": n, "axis": [axis.p0.tolist(), axis.p1.tolist()] if has_spar else None, "bulkhead_mm": B, "rules": R}
