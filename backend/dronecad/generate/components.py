"""Install components (servos, strobes, antennas, ...) into a generated lifting-surface design.

Given placements (component id + span fraction + chord fraction) this module changes the CAD, not just the BOM:
  * a pocket sized from the component's rule file (body + keep-out zones + margin) is cut through the ribs of the host segment
    and out through the lower skin, which becomes the access hatch;
  * the hatch cover is a separate printed part with the component's mounting holes;
  * a cable channel is cut from the connector exit toward the root;
  * the component itself and its mounting screws are added as purchased parts, so mass, BOM, exploded view and documents follow.
Every feature carries the component's rule id (or the structure rule that sizes it). Anything that does not fit raises an
actionable GenerationError; nothing is moved silently.
"""
from __future__ import annotations

from dataclasses import dataclass

import cadquery as cq
import numpy as np
from shapely.geometry import box as sbox

from . import geom
from .model import GenJoint, Feature, Finding, GenerationError, GenPart, pilot_hole_mm

FACE_AXES = {"x": ("y", "z"), "y": ("x", "z"), "z": ("x", "y")}      # in-plane (u, v) axes of a face normal to x / y / z


@dataclass
class Placement:
    component_id: str
    label: str = ""
    span_frac: float = 0.5          # 0 = root, 1 = tip (along the segmenting axis, Y)
    chord_frac: float = 0.4         # 0 = leading edge at that station, 1 = trailing edge
    rotate_90: bool = False         # swap the component's length and width in plan
    retention: str = "screws"       # hatch cover retention: screws (default) | snap (JNT-SNP-001) | auto (snap when the rule check allows, else screws)

    @staticmethod
    def parse(items, default_retention: str = "screws") -> list["Placement"]:
        default_retention = check_retention(default_retention, "default_retention")
        out = []
        for i, it in enumerate(items or []):
            try:
                p = Placement(str(it["component_id"]), str(it.get("label") or ""), float(it.get("span_frac", 0.5)),
                              float(it.get("chord_frac", 0.4)), bool(it.get("rotate_90", False)))
            except (KeyError, TypeError, ValueError) as e:
                raise GenerationError("COMPONENT_BAD_INPUT", f"Component #{i + 1} is malformed ({e}).", "Each component needs component_id, span_frac (0-1) and chord_frac (0-1).")
            p.retention = check_retention(it.get("retention") if it.get("retention") is not None else default_retention, f"Component #{i + 1} ({p.component_id}) retention")
            if not (0.0 <= p.span_frac <= 1.0 and 0.0 <= p.chord_frac <= 1.0):
                raise GenerationError("COMPONENT_BAD_INPUT", f"Component '{p.component_id}': span_frac and chord_frac must be between 0 and 1.", "Use fractions of the span and chord.")
            out.append(p)
        return out


RETENTION_CHOICES = ("screws", "snap", "auto")
# Default for user-facing inputs (new designs, component edits, variant shared inputs): snap-fit where the JNT-SNP-001 check passes and the
# component is not flagged for positive clamping, otherwise screws (with the reason). Screws stay selectable. Direct generator calls
# (Placement.parse without a default) keep "screws" so a placement never changes retention silently.
DEFAULT_RETENTION = "auto"


def check_retention(value, what: str = "retention") -> str:
    """Validate a hatch retention choice; raises an actionable GenerationError for anything else."""
    v = str(value).strip().lower() if value is not None else ""
    if v not in RETENTION_CHOICES:
        raise GenerationError("COMPONENT_BAD_RETENTION", f"{what} '{value}' is not a known hatch retention.",
                              "Use 'screws' (4 screws into a printed frame), 'snap' (snap-fit cover, rule JNT-SNP-001) or 'auto' (snap when the strain check allows, otherwise screws).")
    return v


def with_default_retention(items, default_retention: str = "screws") -> list[dict]:
    """Return the placements with `retention` filled from the design default where a placement does not set its own (validated)."""
    d = check_retention(default_retention, "default_retention")
    out = []
    for i, it in enumerate(items or []):
        it = dict(it)
        it["retention"] = check_retention(it.get("retention") if it.get("retention") is not None else d, f"Component #{i + 1} retention")
        out.append(it)
    return out


def _axis_range(box, ax: str):
    i = "xyz".index(ax)
    return box[0][i], box[1][i]


def _cable_axes(face: str):
    return face[-1], ("-" if face[0] == "-" else "+")


def integrate_components(parts: list[GenPart], mesh, rs, R, info: dict, placements: list[Placement], wing_no: str, solid=None, section: str = "wing"):
    """Mutates `parts` (cuts host segments, appends new parts). Returns (findings, summary list)."""
    findings: list[Finding] = []
    summary: list[dict] = []
    skin_t, rib_t = R.skin.skin_thickness_mm, R.rib.rib_thickness_mm
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    cuts, B = info["cuts"], info["bulkhead_mm"]
    axis = info.get("axis")
    spar_r = (R.spar.outer_diameter_mm / 2 + R.proc.hole_clearance_mm + rib_t) if axis else 0.0
    zlo_all = float(mesh.bounds[0][2]) - 5
    taken: list[tuple] = []                        # envelopes already used, to detect two components colliding
    counters: dict[str, int] = {}

    for pl in placements:
        try:
            comp = rs.component(pl.component_id)
        except KeyError:
            raise GenerationError("COMPONENT_UNKNOWN", f"No component '{pl.component_id}' in the rule set.",
                                  f"Known components: {', '.join(sorted(rs.components)) or 'none'}. Add one under config/rules/components.")
        if section not in comp.installable_in_sections:
            raise GenerationError("COMPONENT_NOT_FOR_WING" if section == "wing" else "COMPONENT_NOT_FOR_SECTION",
                                  f"'{comp.id}' is not installable in a {section} (allowed: {', '.join(comp.installable_in_sections)}).",
                                  "Choose another component or update installable_in_sections in its rule file.")
        n = counters[comp.id] = counters.get(comp.id, 0) + 1
        tag = f"{comp.component_type[:3].upper()}{n:02d}"
        label = pl.label or f"{comp.display_name} {n}"
        d = comp.dimensions
        Lx, Wy, Hz = (d.width_mm, d.length_mm, d.height_mm) if pl.rotate_90 else (d.length_mm, d.width_mm, d.height_mm)
        margin = comp.keep_out.margin_mm

        # --- position from fractions, using the real section at that span station
        yc = y0 + pl.span_frac * (y1 - y0)
        poly = geom.slice_polygon(mesh, yc)
        bx0, bz0, bx1, bz1 = poly.bounds
        xc = bx0 + pl.chord_frac * (bx1 - bx0)
        zr = geom.z_range_at_x(poly, xc)
        if zr is None:
            raise GenerationError("COMPONENT_OUTSIDE", f"'{label}': chord fraction {pl.chord_frac:g} at span {yc:.0f} mm is outside the section.", "Pick a chord fraction nearer the middle of the chord.")
        zc = (zr[0] + zr[1]) / 2 + comp.cg_offset_mm[2] * 0

        # --- envelope = body + keep-out zones + margin (zones are in component axes about the body centre)
        def zone_box(zn):
            lo, hi = np.array(zn.min_mm, float), np.array(zn.max_mm, float)
            if pl.rotate_90:
                lo, hi = np.array([lo[1], lo[0], lo[2]]), np.array([hi[1], hi[0], hi[2]])
            return lo, hi
        lo_all = np.array([-Lx / 2, -Wy / 2, -Hz / 2])
        hi_all = np.array([Lx / 2, Wy / 2, Hz / 2])
        for zn in comp.keep_out.zones or []:
            lo, hi = zone_box(zn)
            lo_all, hi_all = np.minimum(lo_all, lo), np.maximum(hi_all, hi)
        lo_all -= margin
        hi_all += margin
        env = (np.array([xc, yc, zc]) + lo_all, np.array([xc, yc, zc]) + hi_all)

        # --- fit inside the cavity (inset by the skin) at the start, middle and end of the pocket
        for yy in (env[0][1], yc, env[1][1]):
            inner = geom.inset(geom.slice_polygon(mesh, float(yy)), skin_t, "skin", float(yy))
            if not inner.contains(sbox(env[0][0], env[0][2], env[1][0], env[1][2])):
                have = (zr[1] - zr[0]) - 2 * skin_t
                raise GenerationError(
                    "COMPONENT_DOES_NOT_FIT",
                    f"'{label}' ({comp.id}, {comp.rule_id}) needs a {env[1][0] - env[0][0]:.1f} x {env[1][1] - env[0][1]:.1f} x {env[1][2] - env[0][2]:.1f} mm pocket "
                    f"(body + keep-out + {margin:g} mm margin); at span {yc:.0f} mm only about {have:.1f} mm of internal height is available between the skins.",
                    "Move it toward the root (thicker section), change chord_frac, rotate it 90 degrees, or use a smaller component.")
        # --- keep clear of the spar
        if axis:
            p0, p1 = np.array(axis[0]), np.array(axis[1])
            t = (yc - p0[1]) / (p1[1] - p0[1]) if p1[1] != p0[1] else 0.0
            sx, sz = (p0 + t * (p1 - p0))[[0, 2]]
            dx = max(env[0][0] - sx, 0.0, sx - env[1][0])
            dz = max(env[0][2] - sz, 0.0, sz - env[1][2])
            if (dx * dx + dz * dz) ** 0.5 < spar_r:
                raise GenerationError("COMPONENT_HITS_SPAR", f"'{label}' pocket comes within {(dx * dx + dz * dz) ** 0.5:.1f} mm of the spar axis (needs {spar_r:.1f} mm for tube, clearance and wall).",
                                      "Move it forward or aft of the spar with chord_frac.")
        # --- one host segment, away from joint bulkheads
        hosts = [p for p in parts if p.kind == "print_segment" and _overlap(p.shape.BoundingBox(), env)]
        if len(hosts) != 1:
            raise GenerationError("COMPONENT_ACROSS_JOINT", f"'{label}' pocket (y {env[0][1]:.0f}..{env[1][1]:.0f} mm) touches {len(hosts)} segments; it must sit inside one.",
                                  "Change span_frac so the pocket is between two segment joints.")
        host = hosts[0]
        k = next(i for i in range(len(cuts) - 1) if cuts[i] - 0.01 <= (env[0][1] + env[1][1]) / 2 <= cuts[i + 1] + 0.01)
        a, b = cuts[k], cuts[k + 1]
        if env[0][1] < a + B + 1 or env[1][1] > b - B - 1:
            raise GenerationError("COMPONENT_NEAR_JOINT", f"'{label}' pocket y {env[0][1]:.0f}..{env[1][1]:.0f} mm is within a joint bulkhead zone (segment {a:.0f}..{b:.0f} mm, bulkhead {B:.1f} mm).",
                                  "Move it away from the segment joints with span_frac.")
        for e in taken:
            if all(env[0][i] < e[1][i] and env[1][i] > e[0][i] for i in range(3)):
                raise GenerationError("COMPONENTS_COLLIDE", f"'{label}' overlaps another installed component's pocket.", "Change span_frac or chord_frac of one of them.")
        taken.append(env)

        # --- geometry: pocket column down through the lower skin = hatch opening
        col = geom.box_at(env[0][0], env[1][0], env[0][1], env[1][1], zlo_all, env[1][2])
        floor_z = env[0][2]
        cover_cut = geom.box_at(env[0][0], env[1][0], env[0][1], env[1][1], zlo_all, floor_z)
        orig = host.shape
        cover_shape = geom.largest_solid(orig.intersect(cover_cut))
        retention = None
        snap = None
        auto_reason = ""
        if solid is None and pl.retention == "snap":
            raise GenerationError("SNAP_FIT_NOT_AVAILABLE", f"'{label}': snap-fit hatch retention needs the printed wing solid, which this design path does not provide.", "Use retention 'screws' or 'auto'.")
        if solid is not None and pl.retention in ("snap", "auto"):
            try:
                snap = _plan_snap(comp, pl, R, rs, mesh, env, floor_z, xc, yc, (a, b, B), (sx, sz) if axis else None, spar_r, taken[:-1], label, zone_box)
            except GenerationError as e_:
                if pl.retention == "snap":
                    raise
                auto_reason = f"{e_.message} ({e_.code})"
        if solid is not None and snap is None:
            # hatch retention: a solid printed frame around the opening, a shallow recess in the outer skin, and a cover flange held by M2 screws
            hole_fids = [h.fastener for h in comp.mounting_pattern.holes]
            rf = rs.fastener(hole_fids[0]) if hole_fids else None
            if rf is not None:
                pilot_hole_mm(rf, f"'{label}' hatch screws")                            # fail before any CAD work when the rule has no pilot size
                ed = next((e_ for e_ in rs.joints.edge_distance_rules if e_.material == R.material.id), None)
                efac = ed.min_edge_distance_diameters if ed else 2.5
                lip = 2.0 * efac * rf.thread_diameter_mm                                  # screw centres sit at lip/2, so each is one edge distance from both edges
                depth = skin_t
                x0, x1, y0_, y1_ = env[0][0] - lip, env[1][0] + lip, env[0][1] - lip, env[1][1] + lip
                if env[0][1] - lip < a + B + 1 or env[1][1] + lip > b - B - 1:
                    raise GenerationError("COMPONENT_NEAR_JOINT", f"'{label}': the hatch retention frame (lip {lip:.1f} mm = 2 x {efac:g} x {rf.thread_diameter_mm:g} mm edge distance) reaches a joint bulkhead zone.", "Move the component away from the segment joints with span_frac.")
                if axis:
                    dx = max(x0 - sx, 0.0, sx - x1); dz = max(env[0][2] - sz, 0.0, sz - env[1][2])
                    if (dx * dx + dz * dz) ** 0.5 < spar_r:
                        raise GenerationError("COMPONENT_HATCH_HITS_SPAR", f"'{label}': the hatch retention frame would come within {(dx * dx + dz * dz) ** 0.5:.1f} mm of the spar axis.", "Move the component forward or aft of the spar with chord_frac.")
                frame = geom.largest_solid(_cut_seq(solid.intersect(geom.box_at(x0, x1, y0_, y1_, zlo_all, floor_z)), geom.box_at(env[0][0], env[1][0], env[0][1], env[1][1], zlo_all - 1, floor_z + 1)))
                layer = _cut_seq(solid.intersect(geom.box_at(x0, x1, y0_, y1_, zlo_all, floor_z + 1)), solid.translate(cq.Vector(0, 0, depth)))      # the bottom `depth` of skin in the recess area
                flange = _cut_seq(layer, geom.box_at(env[0][0], env[1][0], env[0][1], env[1][1], zlo_all - 1, floor_z + 2))
                retention = {"fastener": rf, "lip": lip, "depth": depth, "frame": frame, "layer": layer, "flange": flange, "box": (x0, x1, y0_, y1_), "efac": efac, "ed": ed}
        if retention:
            hs = geom.checked_boolean("fuse", orig, retention["frame"], "COMPONENT_BOOLEAN_CORRUPTED", f"adding the hatch frame of '{label}'",
                                      "Move the component slightly with span_frac/chord_frac and try again; report it if it persists.")
            hs = _cut_seq(hs, col)
            hs = _cut_seq(hs, retention["layer"])
            host.shape = geom.largest_solid(hs)
            cover_shape = geom.largest_solid(cover_shape.fuse(retention["flange"]))
        elif snap is not None:
            cover_shape = _build_snap(snap, host, orig, solid, col, env, floor_z, zlo_all)
        else:
            host.shape = geom.largest_solid(orig.cut(col))
        host.features.append(Feature("component_pocket", comp.rule_id, comp.version,
                                     {"component": comp.id, "label": label, "pocket_mm": [round(float(v), 2) for v in env[1] - env[0]], "margin_mm": margin},
                                     [round(float(xc), 2), round(float(yc), 2), round(float(zc), 2)]))
        # mounting holes through the hatch cover (component face is -z: holes in the cover's x-y plane)
        mp = comp.mounting_pattern
        holes = []
        for h in mp.holes:
            u, v = (h.v_mm, h.u_mm) if pl.rotate_90 else (h.u_mm, h.v_mm)
            holes.append((xc + u, yc + v, h.diameter_mm, h.fastener))
        if mp.face != "-z":
            raise GenerationError("COMPONENT_MOUNT_FACE", f"'{comp.id}' mounts on face {mp.face}; only '-z' (hatch side) is supported for wings right now.",
                                  "Change mounting_pattern.face in the rule file, or install this component differently.")
        for (hx, hy, hd, _f) in holes:
            if not (env[0][0] + hd / 2 <= hx <= env[1][0] - hd / 2 and env[0][1] + hd / 2 <= hy <= env[1][1] - hd / 2):
                raise GenerationError("COMPONENT_MOUNT_OUTSIDE_POCKET", f"'{label}': a mounting hole at x {hx:.1f}, y {hy:.1f} mm lies outside the hatch opening (x {env[0][0]:.1f}..{env[1][0]:.1f}, y {env[0][1]:.1f}..{env[1][1]:.1f}), so its screw would hit the wing structure.",
                                      "Fix the mounting_pattern in the component rule file, or enlarge keep_out.margin_mm so the opening covers the holes.")
            cover_shape = cover_shape.cut(cq.Solid.makeCylinder(hd / 2 + R.proc.hole_clearance_mm, 80, cq.Vector(hx, hy, zlo_all), cq.Vector(0, 0, 1)))
        cover = GenPart(f"{wing_no}-HCH{tag}", f"Access hatch cover for {label}", "print_segment", cover_shape, R.material.id, "print",
                        features=[Feature("hatch_cover", comp.rule_id, comp.version, {"for": label, "holes": len(holes)}, [round(float(xc), 2), round(float(yc), 2), round(float(floor_z), 2)])] +
                                 [Feature("mount_hole", comp.rule_id, comp.version, {"diameter_mm": hd, "fastener": f}, [round(hx, 2), round(hy, 2), round(floor_z, 2)]) for hx, hy, hd, f in holes],
                        material_rule_id=R.material.rule_id)
        arm_slot = None
        if comp.component_type == "servo" and comp.keep_out.zones:
            sp_ = arm_slot_plan(rs, comp, xc, yc, zone_box, label)
            sr_, em_, ax_, sw_ = sp_["rule"], sp_["edge"], sp_["x"], sp_["w"]
            loc_ = [round(ax_, 1), round(float(yc), 1), round(float(floor_z), 1)]
            if env[0][0] + em_ <= ax_ - sw_ / 2 and ax_ + sw_ / 2 <= env[1][0] - em_:
                y0c, y1c = max(sp_["y0"], env[0][1] + em_), min(sp_["y1"], env[1][1] - em_)
                cover.shape = _safe_cut(cover.shape, geom.box_at(ax_ - sw_ / 2, ax_ + sw_ / 2, y0c, y1c, zlo_all - 1, floor_z + 1), "the servo arm slot in the hatch cover")
                arm_slot = {"x_mm": round(ax_, 2), "y_min_mm": round(y0c, 2), "y_max_mm": round(y1c, 2), "width_mm": round(sw_, 2), "rule_id": sr_.rule_id,
                            "required_length_mm": round(sp_["y1"] - sp_["y0"], 2)}
                cover.features.append(Feature("arm_slot", sr_.rule_id, sr_.version, {"width_mm": round(sw_, 2), "length_mm": round(y1c - y0c, 2), "required_length_mm": round(sp_["y1"] - sp_["y0"], 2),
                                                                                     "arm_length_mm": sp_["arm_mm"], "swing_angle_deg": sr_.swing_angle_deg, "length_rule_id": sp_["lnk"].rule_id},
                                              [round(ax_, 2), round(float(yc), 2), round(float(floor_z), 2)]))
                short = (sp_["y1"] - sp_["y0"]) - (y1c - y0c)
                why = (f"{sr_.arm_thickness_mm:g} mm arm + 2 x {sr_.side_clearance_mm:g} mm clearance wide; {sp_['arm_mm']:g} mm arm ({sp_['lnk'].rule_id}) swinging "
                       f"{sr_.swing_angle_deg:g} deg + 2 x {sr_.length_margin_mm:g} mm margin long")
                if short > 1e-6:
                    findings.append(Finding("component.arm_slot", "FAIL", f"'{label}': the servo arm slot needs {sp_['y1'] - sp_['y0']:.1f} mm ({why}, rule {sr_.rule_id}) but the hatch opening "
                                            f"leaves only {y1c - y0c:.1f} mm with {em_:g} mm of cover at each end: the arm would hit the cover by {short:.1f} mm.",
                                            sr_.rule_id, sr_.version, cover.part_no, loc_, "Enlarge keep_out.margin_mm in the component rule (a larger opening) or reduce swing_angle_deg / the arm length through the rule approval flow."))
                else:
                    findings.append(Finding("component.arm_slot", "PASS", f"'{label}': a {sw_:.1f} x {y1c - y0c:.1f} mm slot in the hatch cover lets the servo arm swing ({why}, rule {sr_.rule_id}).",
                                            sr_.rule_id, sr_.version, cover.part_no, loc_))
            else:
                findings.append(Finding("component.arm_slot", "WARN", f"'{label}': the {sw_:.1f} mm wide servo arm slot (rule {sr_.rule_id}) does not lie inside the hatch opening with {em_:g} mm of cover each side, so no arm slot was cut.",
                                        sr_.rule_id, sr_.version, cover.part_no, None, "Widen keep_out.margin_mm or move the zone in the component rule."))
        parts.append(cover)
        if retention:
            rf, lip, depth = retention["fastener"], retention["lip"], retention["depth"]
            rx0, rx1, ry0, ry1 = retention["box"]
            sp = [(env[0][0] - lip / 2, env[0][1] - lip / 2), (env[1][0] + lip / 2, env[0][1] - lip / 2), (env[0][0] - lip / 2, env[1][1] + lip / 2), (env[1][0] + lip / 2, env[1][1] + lip / 2)]
            pil, clr = pilot_hole_mm(rf, f"'{label}' hatch screws") / 2, rf.thread_diameter_mm / 2 + R.proc.hole_clearance_mm
            for (px, py) in sp:
                zr_ = geom.z_range_at_x(geom.slice_polygon(mesh, float(py)), float(px))
                zl = (zr_[0] if zr_ else zlo_all + 5)
                host.shape = _safe_cut(host.shape, cq.Solid.makeCylinder(pil, rf.length_mm, cq.Vector(px, py, zl), cq.Vector(0, 0, 1)), 'a hatch screw pilot hole')
                cover.shape = _safe_cut(cover.shape, cq.Solid.makeCylinder(clr, 8.0, cq.Vector(px, py, zl - 2.0), cq.Vector(0, 0, 1)), 'a hatch cover screw hole')
            cover.features.append(Feature("hatch_retention", comp.rule_id, comp.version, {"screws": 4, "fastener": rf.id, "lip_mm": round(lip, 2), "recess_depth_mm": depth}, [round(float(xc), 2), round(float(yc), 2), round(float(floor_z), 2)]))
            host.features.append(Feature("hatch_frame", comp.rule_id, comp.version, {"lip_mm": round(lip, 2), "pilot_diameter_mm": round(2 * pil, 2), "pilot_rule_id": rf.rule_id, "fastener": rf.id}, [round(float(xc), 2), round(float(yc), 2), round(float(floor_z), 2)]))
            fm_ = rs.material(rf.material)
            # the screw is drawn at its pilot (thread core) diameter: the thread it cuts into the pilot hole is not modelled as an overlap
            parts.append(GenPart(f"{wing_no}-{tag}-RSC", f"Hatch retention screw {rf.id} for {label}", "fastener", cq.Solid.makeCylinder(pil, rf.length_mm, cq.Vector(sp[0][0], sp[0][1], zl - 2.0 + 0.0), cq.Vector(0, 0, 1)),
                                 fm_.id, "purchased", qty=4, standard=True, features=[Feature("fastener", rf.rule_id, rf.version, {"fastener_id": rf.id, "length_mm": rf.length_mm, "count": 4, "role": "hatch retention"})],
                                 mass_kg=rf.mass_g / 1000.0, mass_note=f"Mass from fastener rule {rf.rule_id}", material_rule_id=fm_.rule_id))
            findings.append(Finding("component.hatch_retention", "PASS", f"'{label}': the hatch cover is held by 4 x {rf.id} into a solid printed frame; screw centres {lip / 2:.1f} mm from the opening and recess edges = {retention['efac']:g} x {rf.thread_diameter_mm:g} mm edge distance (rule {retention['ed'].rule_id if retention['ed'] else 'default'}). Torque is not specified by the rules."
                                    + (f" Retention 'auto' chose screws because snap-fit was not allowed: {auto_reason}" if pl.retention == "auto" else ""),
                                    comp.rule_id, comp.version, cover.part_no, [round(float(xc), 1), round(float(yc), 1), round(float(floor_z), 1)]))
        if snap is not None:
            _snap_features_and_findings(snap, comp, label, host, cover, findings, xc, yc, floor_z, pl.retention)
        # explicit joint: the hatch cover closes the opening in its host (screwed, snap-fit or a plain plug)
        if retention:
            cover.joints.append(GenJoint("hatch_screwed", host.part_no, cover.part_no, retention["fastener"].rule_id, retention["fastener"].version,
                                         hardware=[f"{wing_no}-{tag}-RSC"], params={"screws": 4, "fastener": retention["fastener"].id, "for": label}))
        elif snap is not None:
            cover.joints.append(GenJoint("hatch_snap_fit", host.part_no, cover.part_no, snap["rule"].rule_id, snap["rule"].version, params={"for": label}, method="snap_fit"))
        else:
            cover.joints.append(GenJoint("hatch_plug", host.part_no, cover.part_no, comp.rule_id, comp.version, params={"for": label}))

        # --- cable channel from the connector exit toward the root
        ce = comp.connector_exit
        nax, sgn = _cable_axes(ce.face)
        ua, va = FACE_AXES[nax]
        local = {"x": 0.0, "y": 0.0, "z": 0.0}
        local[ua], local[va] = ce.u_mm, ce.v_mm
        if pl.rotate_90:
            local["x"], local["y"] = local["y"], local["x"]
        half = {"x": Lx / 2, "y": Wy / 2, "z": Hz / 2}
        local[nax] = half[nax] * (-1 if sgn == "-" else 1)
        ex, ey, ez = xc + local["x"], yc + local["y"], zc + local["z"]
        r_cab = ce.cable_diameter_mm / 2 + R.proc.hole_clearance_mm
        channel = cq.Solid.makeCylinder(r_cab, ey - (a - 1.0), cq.Vector(ex, a - 1.0, ez), cq.Vector(0, 1, 0))
        host.shape = _safe_cut(host.shape, channel, 'the cable channel')
        host.features.append(Feature("cable_channel", comp.rule_id, comp.version, {"diameter_mm": round(2 * r_cab, 2), "cable_diameter_mm": ce.cable_diameter_mm, "min_bend_radius_mm": ce.min_bend_radius_mm},
                                     [round(float(ex), 2), round(float(ey), 2), round(float(ez), 2)]))
        # continue the same straight channel through every inboard segment (and their bulkheads) so the cable can reach the root
        through = [host.part_no]
        for other in sorted([p for p in parts if p.kind == "print_segment" and "-CS" not in p.part_no and "-HCH" not in p.part_no and p is not host and (p.shape.BoundingBox().ymin + p.shape.BoundingBox().ymax) / 2 < (host.shape.BoundingBox().ymin + host.shape.BoundingBox().ymax) / 2],
                            key=lambda q: -q.shape.BoundingBox().ymax):
            ob = other.shape.BoundingBox()
            if axis:
                p0_, p1_ = np.array(axis[0]), np.array(axis[1])
                for yy in (ob.ymin, ob.ymax):
                    sx_, sz_ = (p0_ + (p1_ - p0_) * ((yy - p0_[1]) / (p1_[1] - p0_[1])))[[0, 2]]
                    if ((sx_ - ex) ** 2 + (sz_ - ez) ** 2) ** 0.5 < spar_r + r_cab:
                        raise GenerationError("COMPONENT_CABLE_HITS_SPAR", f"'{label}': the straight cable channel toward the root would run into the spar channel in segment {other.part_no} (within {((sx_ - ex) ** 2 + (sz_ - ez) ** 2) ** 0.5:.1f} mm of its axis).",
                                              "Move the component forward or aft of the spar with chord_frac so its cable line clears the spar.")
            other.shape = _safe_cut(other.shape, cq.Solid.makeCylinder(r_cab, ob.ymax - ob.ymin + 2.0, cq.Vector(ex, ob.ymin - 1.0, ez), cq.Vector(0, 1, 0)), f'the cable channel in {other.part_no}')
            other.features.append(Feature("cable_channel", comp.rule_id, comp.version, {"diameter_mm": round(2 * r_cab, 2), "continues_from": host.part_no}, [round(float(ex), 2), round(float((ob.ymin + ob.ymax) / 2), 2), round(float(ez), 2)]))
            through.append(other.part_no)
        findings.append(Finding("component.cable_channel", "PASS",
                                f"'{label}': straight {2 * r_cab:.1f} mm cable channel (min bend radius not needed, it is straight) from the connector exit to the root through {', '.join(through)}.",
                                comp.rule_id, comp.version, host.part_no, [round(float(ex), 1), round(float(ey), 1), round(float(ez), 1)]))

        # --- the component itself and its screws
        body = cq.Workplane("XY").box(Lx, Wy, Hz).translate((xc, yc, zc)).val()
        parts.append(GenPart(f"{wing_no}-{tag}", f"{label} ({comp.display_name})", "component", body, "component", "purchased", standard=True,
                             features=[Feature("component", comp.rule_id, comp.version, {"component": comp.id, "mass_g": comp.mass_g, "orientation": "length along X" if not pl.rotate_90 else "length along Y"},
                                               [round(float(xc), 2), round(float(yc), 2), round(float(zc), 2)])],
                             mass_kg=comp.mass_g / 1000.0, mass_note=f"Mass from component rule {comp.rule_id}", material_rule_id=comp.rule_id))
        fids: dict[str, int] = {}
        for *_x, fid in holes:
            fids[fid] = fids.get(fid, 0) + 1
        for fid, cnt in fids.items():
            f = rs.fastener(fid)
            fm = rs.material(f.material)
            hx, hy = next((h[0], h[1]) for h in holes if h[3] == fid)
            screw = cq.Solid.makeCylinder(f.thread_diameter_mm / 2, f.length_mm, cq.Vector(hx, hy, zc - Hz / 2 - f.length_mm), cq.Vector(0, 0, 1))      # enters the component from below, through the cover
            parts.append(GenPart(f"{wing_no}-{tag}-SCR", f"Screw {f.id} for {label}", "fastener", screw, fm.id, "purchased", qty=cnt, standard=True,
                                 features=[Feature("fastener", f.rule_id, f.version, {"fastener_id": f.id, "length_mm": f.length_mm, "count": cnt})],
                                 mass_kg=f.mass_g / 1000.0, mass_note=f"Mass from fastener rule {f.rule_id}", material_rule_id=fm.rule_id))
        comp_part = next(p for p in parts if p.part_no == f"{wing_no}-{tag}")      # explicit joints: the component in its pocket, screwed through the cover
        comp_part.joints.append(GenJoint("component_in_pocket", host.part_no, comp_part.part_no, comp.rule_id, comp.version, params={"component": comp.id}))
        if fids:
            comp_part.joints.append(GenJoint("component_screwed", cover.part_no, comp_part.part_no, comp.rule_id, comp.version, hardware=[f"{wing_no}-{tag}-SCR"],
                                             params={"fasteners": dict(sorted(fids.items()))}))
        findings.append(Finding("component.pocket", "PASS", f"'{label}' ({comp.id}, {comp.rule_id}) installed at span {yc:.0f} mm, chord {xc:.0f} mm in segment {k + 1}; "
                                f"pocket {env[1][0] - env[0][0]:.1f} x {env[1][1] - env[0][1]:.1f} x {env[1][2] - env[0][2]:.1f} mm incl. keep-out and {margin:g} mm margin.", comp.rule_id, comp.version,
                                host.part_no, [round(float(xc), 1), round(float(yc), 1), round(float(zc), 1)]))
        if not retention and snap is None: findings.append(Finding("component.hatch_retention", "WARN", f"'{label}': the hatch cover is a flush plug held only by the component screws; cover retention hardware (lip, screws or tape) is not generated yet.",
                                comp.rule_id, comp.version, cover.part_no, None, "Add retention per your process (bond, tape, or add a rule for a hatch lip and screws)."))
        if comp.requires_access_hatch:
            findings.append(Finding("component.access", "PASS", f"'{label}' is serviceable through the lower-skin hatch ({cover.part_no}).", comp.rule_id, comp.version, cover.part_no))
        arm = None
        if comp.keep_out.zones:
            zlo_, zhi_ = zone_box(comp.keep_out.zones[0]); cen = (zlo_ + zhi_) / 2
            arm = [round(float(xc + cen[0]), 2), round(float(yc + cen[1]), 2), round(float(zc + cen[2]), 2)]
        summary.append({"component_id": comp.id, "type": comp.component_type, "arm_point_mm": arm, "arm_slot": arm_slot, "label": label, "part_no": f"{wing_no}-{tag}", "segment": k + 1, "span_mm": round(yc, 1), "chord_x_mm": round(float(xc), 1),
                        "mass_g": comp.mass_g, "rule_id": comp.rule_id, "envelope_mm": [[round(float(v), 2) for v in env[0]], [round(float(v), 2) for v in env[1]]], "channel_xy_mm": [round(float(ex), 2), round(float(ey), 2)], "span_frac": pl.span_frac, "chord_frac": pl.chord_frac, "rotate_90": pl.rotate_90,
                        "retention": ("snap" if snap is not None else "screws" if retention else "none"), "retention_requested": pl.retention,
                        "retention_reason": (f"snap-fit {snap['rule'].rule_id}: {snap['n']} beams, strain {100 * snap['eps']:.2f} % <= {100 * snap['eps_allow']:.2f} % allowable ({snap['mat_id']})" if snap is not None else auto_reason or None)})
    return findings, summary


# ----------------------------------------------------------------------------------------------------- snap-fit hatch cover (JNT-SNP-001)
# First principles:
#  1. A service cover only has to resist its own weight, vibration and air loads, so a positive mechanical latch that needs no loose parts is enough;
#     covers the rule flags as needing positive clamping (e.g. batteries) keep screws.
#  2. FDM parts are weakest between layers, so the spring beams lie IN the plate plane (the plate is printed flat): the beam bends along its layers.
#  3. A barb on the free end of each beam overlaps the frame wall by the undercut depth u; to pass, the beam end deflects y = u + fit clearance.
#     For a rectangular cantilever the root strain is eps = 1.5 * t * y / L^2; it must stay below the printed material's allowable strain (rule),
#     otherwise the beam yields or cracks on the first fitting.
#  4. The catch is a groove cut into the solid printed frame wall around the opening; the frame material below the groove (catch) must be at
#     least the process minimum wall thick, and the wall behind the groove two minimum walls thick.
#  5. Push-in force (estimate, not analysed): P = b * t^2 * E * eps / (6 L) per beam, W = P (mu + tan a) / (1 - mu tan a) with lead-in angle a.
_BARB_LAND_MM = 0.3            # a flat on the barb tip so it is not a knife edge (about one extrusion line); geometry, not a rule value


def arm_slot_plan(rs, comp, xc: float, yc: float, zone_box, label: str) -> dict:
    """The servo arm slot through the hatch cover, sized by RMN-SAS-001 (never hard-coded): width = arm thickness + 2 x side clearance,
    length = 2 x arm length (RMN-LNK-001) x sin(swing / 2) + 2 x length margin, centred on the arm axis (the centre of the arm sweep zone).
    Returns x (arm axis), width, y0 / y1 (full required length, not yet clipped to the opening) and the rule."""
    rm = getattr(rs, "remaining", None)
    sr = getattr(rm, "servo_arm_slot", None) if rm is not None else None
    if sr is None:
        raise GenerationError("ARM_SLOT_RULE_MISSING", f"'{label}': a servo needs a slot for its arm in the hatch cover, but rule set {rs.ruleset_id} has no "
                              "servo_arm_slot rule (RMN-SAS-001), so the slot cannot be sized.",
                              "Add servo_arm_slot to config/rules/remaining.yaml through the rule approval flow (a placeholder copy is shipped).")
    arm = float(rm.linkage.servo_arm_length_mm)
    zlo_, zhi_ = zone_box(comp.keep_out.zones[0]); cen_ = (zlo_ + zhi_) / 2
    half = arm * float(np.sin(np.radians(sr.swing_angle_deg / 2))) + sr.length_margin_mm
    w = sr.arm_thickness_mm + 2 * sr.side_clearance_mm
    return {"x": float(xc + cen_[0]), "y_axis": float(yc + cen_[1]), "w": w, "y0": float(yc + cen_[1]) - half, "y1": float(yc + cen_[1]) + half,
            "half": half, "arm_mm": arm, "rule": sr, "edge": float(sr.edge_margin_mm), "lnk": rm.linkage}


def _rect_dist(r, q) -> float:
    """Gap between two axis-aligned rectangles (x0, x1, y0, y1); 0 if they touch or overlap."""
    dx = max(q[0] - r[1], r[0] - q[1], 0.0)
    dy = max(q[2] - r[3], r[2] - q[3], 0.0)
    return (dx * dx + dy * dy) ** 0.5


def _nrect(ax_n: str, sign: int, wall: float, n0: float, n1: float, a0: float, a1: float):
    """Rectangle (x0, x1, y0, y1) from edge-local coordinates: n outward from the opening wall, a along the edge."""
    w0, w1 = sorted((wall + sign * n0, wall + sign * n1))
    a0, a1 = sorted((a0, a1))
    return (w0, w1, a0, a1) if ax_n == "x" else (a0, a1, w0, w1)


def _lower_z(mesh, x: float, y: float, fallback: float) -> float:
    zr = geom.z_range_at_x(geom.slice_polygon(mesh, float(y)), float(x))
    return float(zr[0]) if zr else fallback


def _plan_snap(comp, pl, R, rs, mesh, env, floor_z, xc, yc, seg, spar_xz, spar_r, others, label, zone_box):
    """Pure checks + layout of the snap-fit cover. Raises an actionable GenerationError when snap-fit is not allowed for this hatch."""
    j = next((j for j in rs.joints.joint_types if j.joint_type == "snap_fit" and j.applies_to == "component_hatch"), None)
    if j is None:
        raise GenerationError("SNAP_FIT_NO_RULE", f"'{label}': the rule set has no snap_fit joint rule for component hatches.", "Add a joint_types entry with joint_type snap_fit, applies_to component_hatch (e.g. JNT-SNP-001) in joints.yaml, or use retention 'screws'.")
    p = j.typed_parameters()
    rid = j.rule_id
    if comp.component_type in p.positive_clamp_component_types:
        raise GenerationError("SNAP_FIT_CLAMP_REQUIRED", f"'{label}': rule {rid} requires positive clamping (screws) for {comp.component_type} covers.",
                              f"Use retention 'screws', or remove '{comp.component_type}' from positive_clamp_component_types in {rid}.")
    mat = R.material
    ml = next((m for m in p.material_limits if m.material == mat.id), None)
    if ml is None:
        raise GenerationError("SNAP_FIT_NO_MATERIAL_LIMIT", f"'{label}': rule {rid} gives no allowable strain for the printed material '{mat.id}'.",
                              f"Add a material_limits entry for '{mat.id}' to {rid}, print in {', '.join(m.material for m in p.material_limits)}, or use retention 'screws'.")
    mw, hc = R.proc.min_wall_thickness_mm, R.proc.hole_clearance_mm
    c, u, t, L, T = p.fit_clearance_mm, p.undercut_depth_mm, p.beam_thickness_mm, p.beam_length_mm, p.cover_plate_thickness_mm
    y = u + c                                                   # end deflection needed to pass the barb (undercut + tolerance of the printed opening)
    s = y + c                                                   # slot beside the beam: room to deflect plus clearance
    eps = 1.5 * t * y / (L * L)
    eps_allow = ml.allowable_strain_pct / 100.0
    if eps > eps_allow:
        L_need = (1.5 * t * y / eps_allow) ** 0.5
        raise GenerationError("SNAP_FIT_STRAIN_EXCEEDED",
                              f"'{label}': snap beam strain eps = 1.5 x t {t:g} x y {y:.2f} / L {L:g}^2 = {100 * eps:.2f} % exceeds the allowable {ml.allowable_strain_pct:g} % for {mat.id} (rule {rid}).",
                              f"Lengthen the beam to at least {L_need:.1f} mm, make it thinner than {t:g} mm, or reduce the undercut depth ({u:g} mm) in {rid}; or use retention 'screws'.")
    mu = p.friction_coefficient_ratio
    ta, tr = np.tan(np.radians(p.lead_in_angle_deg)), np.tan(np.radians(p.retention_angle_deg))
    if 1 - mu * ta <= 0.05:
        raise GenerationError("SNAP_FIT_LEAD_IN_LOCKS", f"'{label}': with lead-in angle {p.lead_in_angle_deg:g} deg and friction {mu:g} the barb self-locks on insertion (1 - mu tan a <= 0).",
                              f"Reduce lead_in_angle_deg in {rid} (below {np.degrees(np.arctan(1 / max(mu, 1e-6))):.0f} deg).")
    h_b = u + c                                                 # barb protrusion from the plate edge (plate edge sits c inside the wall)
    barb_h = h_b * (1.0 / ta + (0.0 if p.retention_angle_deg >= 89.999 else 1.0 / tr)) + _BARB_LAND_MM
    catch = T - barb_h - c
    if catch < mw:
        raise GenerationError("SNAP_FIT_NO_CATCH", f"'{label}': the barb is {barb_h:.2f} mm tall in a {T:g} mm plate, leaving a {catch:.2f} mm catch in the frame below the groove (min wall {mw:g} mm, rule {R.proc.rule_id}).",
                              f"Increase cover_plate_thickness_mm, steepen the lead-in angle or reduce the undercut in {rid}.")
    X0, X1, Y0, Y1 = float(env[0][0]), float(env[1][0]), float(env[0][1]), float(env[1][1])
    # plate must stay below the pocket floor everywhere (it is the bottom T of the wing solid inside the opening)
    zs_list = [_lower_z(mesh, xx, yy, floor_z) for xx in (X0 + c, xc, X1 - c) for yy in (Y0 + c, yc, Y1 - c)]
    if max(zs_list) + T > floor_z + 1e-6:
        raise GenerationError("SNAP_FIT_PLATE_TOO_THICK", f"'{label}': a {T:g} mm snap cover plate reaches {max(zs_list) + T - floor_z:.2f} mm into the pocket floor of the component.",
                              f"Use a thinner cover_plate_thickness_mm in {rid}, move the component to a thicker station, or use retention 'screws'.")
    # beam layout: 2 = one on each of the longer pair of edges, 4 = one per edge; roots point-symmetric
    edges = {"y+": ("y", +1, Y1, X0, X1), "y-": ("y", -1, Y0, X0, X1), "x+": ("x", +1, X1, Y0, Y1), "x-": ("x", -1, X0, Y0, Y1)}
    if p.beam_count == 4:
        options = [["y+", "y-", "x+", "x-"]]
    else:
        options = [["y+", "y-"], ["x+", "x-"]] if (X1 - X0) >= (Y1 - Y0) else [["x+", "x-"], ["y+", "y-"]]
    holes = []
    for h in comp.mounting_pattern.holes:
        hu, hv = (h.v_mm, h.u_mm) if pl.rotate_90 else (h.u_mm, h.v_mm)
        holes.append((xc + hu, yc + hv, h.diameter_mm / 2 + hc + mw))
    keep = []
    if comp.component_type == "servo" and comp.keep_out.zones:        # the arm slot the hatch cover will get (same rule RMN-SAS-001 as the slot code)
        sp_ = arm_slot_plan(rs, comp, xc, yc, zone_box, label)
        ax_, sw_, em_ = sp_["x"], sp_["w"], sp_["edge"]
        if X0 + em_ <= ax_ - sw_ / 2 and ax_ + sw_ / 2 <= X1 - em_:
            keep.append(("the servo arm slot", (ax_ - sw_ / 2, ax_ + sw_ / 2, max(sp_["y0"], Y0 + em_), min(sp_["y1"], Y1 - em_))))
    span = L + s
    depth = c + t + s
    first_err = None
    beams = None
    for opt in options:
        try:
            bl = []
            for e in opt:
                ax_n, sg, wall, A0, A1 = edges[e]
                if span + 2 * (c + mw) > A1 - A0:
                    raise GenerationError("SNAP_FIT_BEAM_TOO_LONG", f"'{label}': a {L:g} mm snap beam plus its {s:.2f} mm end slot needs {span + 2 * (c + mw):.1f} mm of edge, the hatch edge is {A1 - A0:.1f} mm.",
                                          f"Use a shorter beam_length_mm in {rid} (check the strain), rotate the component, or use retention 'screws'.")
                d_ = +1 if e.endswith("+") else -1
                mid = (A0 + A1) / 2
                root = mid - d_ * span / 2
                free = root + d_ * L
                zone = _nrect(ax_n, sg, wall, -depth, 0.0, root, root + d_ * span)
                bl.append({"edge": e, "ax_n": ax_n, "sign": sg, "wall": wall, "dir": d_, "root": root, "free": free, "zone": zone,
                           "barb_a": (free - d_ * p.barb_length_mm, free)})
            for i_ in range(len(bl)):
                for k_ in range(i_ + 1, len(bl)):
                    if _rect_dist(bl[i_]["zone"], bl[k_]["zone"]) < mw:
                        raise GenerationError("SNAP_FIT_BEAMS_CLASH", f"'{label}': the snap beams on edges {bl[i_]['edge']} and {bl[k_]['edge']} come closer than the {mw:g} mm minimum wall.",
                                              f"Use beam_count 2 or a shorter beam in {rid}, or use retention 'screws'.")
            for bm in bl:
                for (hx, hy, rr) in holes:
                    z_ = bm["zone"]
                    if _rect_dist(z_, (hx, hx, hy, hy)) < rr:
                        raise GenerationError("SNAP_FIT_HITS_MOUNT_HOLE", f"'{label}': the snap beam on edge {bm['edge']} (with its slots) comes within {_rect_dist(z_, (hx, hx, hy, hy)):.1f} mm of a mounting hole at x {hx:.1f}, y {hy:.1f} mm (needs {rr:.1f} mm).",
                                              f"Shorten or thin the beam in {rid}, rotate the component, or use retention 'screws'.")
                for what, kr in keep:
                    if _rect_dist(bm["zone"], kr) < mw:
                        raise GenerationError("SNAP_FIT_HITS_KEEP_OUT", f"'{label}': the snap beam on edge {bm['edge']} would cut into {what}.", f"Rotate the component or use retention 'screws'.")
            beams = bl
            break
        except GenerationError as e_:
            first_err = first_err or e_
    if beams is None:
        raise first_err
    # frame: wall behind the groove = 2 minimum walls
    lip = u + c + 2 * mw
    a, b, B = seg
    if Y0 - lip < a + B + 1 or Y1 + lip > b - B - 1:
        raise GenerationError("COMPONENT_NEAR_JOINT", f"'{label}': the snap-fit hatch frame (lip {lip:.1f} mm) reaches a joint bulkhead zone.", "Move the component away from the segment joints with span_frac.")
    fx0, fx1, fy0, fy1 = X0 - lip, X1 + lip, Y0 - lip, Y1 + lip
    if spar_xz is not None:
        sx, sz = spar_xz
        dx = max(fx0 - sx, 0.0, sx - fx1); dz = max(float(env[0][2]) - sz, 0.0, sz - float(env[1][2]))
        if (dx * dx + dz * dz) ** 0.5 < spar_r:
            raise GenerationError("COMPONENT_HATCH_HITS_SPAR", f"'{label}': the snap-fit hatch frame would come within {(dx * dx + dz * dz) ** 0.5:.1f} mm of the spar axis.", "Move the component forward or aft of the spar with chord_frac.")
    for o in others:
        if fx0 < o[1][0] and fx1 > o[0][0] and fy0 < o[1][1] and fy1 > o[0][1] and float(env[0][2]) < o[1][2] and float(env[1][2]) > o[0][2]:
            raise GenerationError("COMPONENT_HATCH_FRAMES_COLLIDE", f"'{label}': the snap-fit hatch frame overlaps another installed component's pocket.", "Change span_frac or chord_frac of one of them.")
    # barb heights at each barb (the plate follows the lower surface)
    for bm in beams:
        am = (bm["barb_a"][0] + bm["barb_a"][1]) / 2
        bx, by = (bm["wall"], am) if bm["ax_n"] == "x" else (am, bm["wall"])
        zs = _lower_z(mesh, bx - bm["sign"] * 0.5 * (bm["ax_n"] == "x"), by - bm["sign"] * 0.5 * (bm["ax_n"] == "y"), min(zs_list))
        bm["zb1"] = zs + T - 0.05
        bm["zb0"] = bm["zb1"] - barb_h
    E = ml.flexural_modulus_mpa
    P = T * t * t * E * eps / (6.0 * L)                         # N per beam (mm, MPa)
    W = P * (mu + ta) / (1 - mu * ta)
    self_lock = p.retention_angle_deg >= 89.999 or 1 - mu * tr <= 0
    W_out = None if self_lock else P * (mu + tr) / (1 - mu * tr)
    return {"rule": j, "p": p, "n": len(beams), "beams": beams, "eps": eps, "eps_allow": eps_allow, "y": y, "s": s, "c": c, "u": u, "t": t, "L": L, "T": T,
            "h_b": h_b, "barb_h": barb_h, "catch": catch, "lip": lip, "frame": (fx0, fx1, fy0, fy1), "P": P, "W": W, "W_out": W_out, "self_lock": self_lock,
            "mat_id": mat.id, "mat_rule": mat.rule_id, "E": E, "ta": ta, "tr": tr, "mw": mw}


def _barb_solid(bm, sn):
    """Barb prism: profile in the (outward n, z) plane, extruded along the edge over the barb length."""
    c, u, hb = sn["c"], sn["u"], sn["h_b"]
    zb0, zb1 = bm["zb0"], bm["zb1"]
    z_r = zb0 + hb * (0.0 if sn["p"].retention_angle_deg >= 89.999 else 1.0 / sn["tr"])
    prof = [(-c - 0.05, zb0), (-c, zb0), (u, z_r), (u, z_r + _BARB_LAND_MM), (-c, zb1), (-c - 0.05, zb1)]
    pts = [(bm["wall"] + bm["sign"] * n, z) for n, z in prof]
    if bm["sign"] < 0:
        pts = pts[::-1]
    a0, a1 = sorted(bm["barb_a"])
    if bm["ax_n"] == "y":
        wp = cq.Workplane("YZ").polyline(pts).close().extrude(a1 - a0)
        sol = wp.val()
        bb = sol.BoundingBox()
        return sol.translate(cq.Vector(a0 - bb.xmin, 0, 0))
    wp = cq.Workplane("XZ").polyline(pts).close().extrude(a1 - a0)
    sol = wp.val()
    bb = sol.BoundingBox()
    return sol.translate(cq.Vector(0, a0 - bb.ymin, 0))


def _build_snap(sn, host, orig, solid, col, env, floor_z, zlo_all):
    """Geometry of the snap-fit hatch: solid frame ring fused into the host, opening cut, one groove per barb (cut one at a time, verified);
    flat cover plate = the bottom T of the wing solid inside the opening less the fit clearance, L-slots around each beam, barbs fused on."""
    X0, X1, Y0, Y1 = float(env[0][0]), float(env[1][0]), float(env[0][1]), float(env[1][1])
    fx0, fx1, fy0, fy1 = sn["frame"]
    c, T, t, s, u, L = sn["c"], sn["T"], sn["t"], sn["s"], sn["u"], sn["L"]
    frame = geom.largest_solid(_cut_seq(solid.intersect(geom.box_at(fx0, fx1, fy0, fy1, zlo_all, floor_z)), geom.box_at(X0, X1, Y0, Y1, zlo_all - 1, floor_z + 1)))
    hs = geom.largest_solid(_cut_seq(orig.fuse(frame), col))
    if not hs.isValid():
        raise GenerationError("COMPONENT_CUT_FAILED", "The CAD kernel could not build the snap-fit hatch frame cleanly (result invalid).", "Move the component slightly with span_frac/chord_frac and try again.")
    host.shape = hs
    for bm in sn["beams"]:
        a0, a1 = sorted(bm["barb_a"])
        g = _nrect(bm["ax_n"], bm["sign"], bm["wall"], -0.3, u + c, a0 - c, a1 + c)
        host.shape = _safe_cut(host.shape, geom.box_at(g[0], g[1], g[2], g[3], bm["zb0"] - c, floor_z + 0.5), "a snap-fit groove in the hatch frame")
        bm["groove"] = g
    plate = geom.largest_solid(_cut_seq(solid.intersect(geom.box_at(X0 + c, X1 - c, Y0 + c, Y1 - c, zlo_all, floor_z)), solid.translate(cq.Vector(0, 0, T))))
    if not plate.isValid() or plate.Volume() <= 0:
        raise GenerationError("COMPONENT_CUT_FAILED", "The CAD kernel could not build the snap-fit cover plate cleanly.", "Move the component slightly with span_frac/chord_frac and try again.")
    for bm in sn["beams"]:
        d_, root = bm["dir"], bm["root"]
        long_ = _nrect(bm["ax_n"], bm["sign"], bm["wall"], -(c + t + s), -(c + t), root, root + d_ * (L + s))
        end_ = _nrect(bm["ax_n"], bm["sign"], bm["wall"], -(c + t + s) - 0.05, -c + 0.5, root + d_ * L, root + d_ * (L + s))
        plate = _safe_cut(plate, geom.box_at(long_[0], long_[1], long_[2], long_[3], zlo_all - 1, floor_z + 1), "a snap beam slot in the hatch cover")
        plate = _safe_cut(plate, geom.box_at(end_[0], end_[1], end_[2], end_[3], zlo_all - 1, floor_z + 1), "a snap beam end slot in the hatch cover")
    for bm in sn["beams"]:
        v0 = plate.Volume()
        out = geom.largest_solid(plate.fuse(_barb_solid(bm, sn)).clean())
        if not out.isValid() or out.Volume() <= v0:
            raise GenerationError("COMPONENT_CUT_FAILED", "The CAD kernel could not add a snap-fit barb to the hatch cover cleanly.", "Move the component slightly with span_frac/chord_frac and try again.")
        plate = out
    return plate


def _snap_features_and_findings(sn, comp, label, host, cover, findings, xc, yc, floor_z, requested):
    j, p = sn["rule"], sn["p"]
    loc = [round(float(xc), 2), round(float(yc), 2), round(float(floor_z), 2)]
    for bm in sn["beams"]:
        am = (bm["barb_a"][0] + bm["barb_a"][1]) / 2
        bl = [bm["wall"], am] if bm["ax_n"] == "x" else [am, bm["wall"]]
        cover.features.append(Feature("snap_beam", j.rule_id, j.version, {"edge": bm["edge"], "length_mm": sn["L"], "thickness_mm": sn["t"], "width_mm": sn["T"], "slot_mm": round(sn["s"], 2),
                                                                         "deflection_mm": round(sn["y"], 3), "strain_pct": round(100 * sn["eps"], 3), "allowable_strain_pct": round(100 * sn["eps_allow"], 3),
                                                                         "material": sn["mat_id"]}, [round(float(bl[0]), 2), round(float(bl[1]), 2), round(float(bm["zb0"]), 2)]))
        cover.features.append(Feature("snap_barb", j.rule_id, j.version, {"undercut_mm": sn["u"], "protrusion_mm": round(sn["h_b"], 3), "height_mm": round(sn["barb_h"], 3), "length_mm": p.barb_length_mm,
                                                                         "lead_in_angle_deg": p.lead_in_angle_deg, "retention_angle_deg": p.retention_angle_deg}, [round(float(bl[0]), 2), round(float(bl[1]), 2), round(float(bm["zb0"]), 2)]))
        g = bm["groove"]
        host.features.append(Feature("snap_groove", j.rule_id, j.version, {"depth_mm": round(sn["u"] + sn["c"], 3), "catch_height_mm": round(sn["catch"], 3), "length_mm": round(p.barb_length_mm + 2 * sn["c"], 3)},
                                     [round((g[0] + g[1]) / 2, 2), round((g[2] + g[3]) / 2, 2), round(float(bm["zb0"]), 2)]))
    cover.features.append(Feature("hatch_retention", j.rule_id, j.version, {"mode": "snap", "beams": sn["n"], "plate_thickness_mm": sn["T"], "strain_pct": round(100 * sn["eps"], 3),
                                                                           "allowable_strain_pct": round(100 * sn["eps_allow"], 3), "push_in_force_estimate_n": round(sn["W"] * sn["n"], 1)}, loc))
    host.features.append(Feature("hatch_frame", j.rule_id, j.version, {"mode": "snap", "lip_mm": round(sn["lip"], 2), "grooves": sn["n"]}, loc))
    why = ("requested 'snap'" if requested == "snap" else "retention 'auto' chose snap-fit because the strain check passes and the cover is not flagged for positive clamping")
    out = (f"the retention face self-locks (mu tan {p.retention_angle_deg:g} deg >= 1), so the cover is effectively permanent; lower retention_angle_deg in {j.rule_id} for a removable cover"
           if sn["self_lock"] else f"pull-out force estimate {sn['W_out'] * sn['n']:.0f} N (same formula with the {p.retention_angle_deg:g} deg retention angle), so it can be pried open for service")
    findings.append(Finding("component.hatch_retention", "PASS",
                            f"'{label}': snap-fit hatch cover ({why}), rule {j.rule_id}: {sn['n']} in-plane cantilever beams L {sn['L']:g} x t {sn['t']:g} x b {sn['T']:g} mm, barb undercut {sn['u']:g} mm; "
                            f"strain eps = 1.5 t y / L^2 = {100 * sn['eps']:.2f} % <= allowable {100 * sn['eps_allow']:.2f} % for {sn['mat_id']} (y = {sn['y']:.2f} mm). "
                            f"Push-in force estimate {sn['W'] * sn['n']:.0f} N total (P = b t^2 E eps / 6L, W = P (mu + tan a)/(1 - mu tan a), E {sn['E']:g} MPa; estimate only, not a structural analysis); {out}. No retention screws.",
                            j.rule_id, j.version, cover.part_no, [round(float(xc), 1), round(float(yc), 1), round(float(floor_z), 1)]))


def _safe_cut(shape, tool, what: str):
    """One cut, verified: the result must stay valid and shrink (or stay equal). OCC occasionally returns an inverted/empty solid for tangent or
    near-coincident tools (typically a small cylinder crossing the B-spline recess face of a lofted skin). Retry deterministically: the tool nudged
    0.013 / -0.011 mm, then the same three with a 0.001 mm fuzzy boolean (far below the 0.1 mm print tolerance); every candidate is verified the same
    way (valid, no growth, bbox inside, volume change explained by the tool), and only then fail loudly instead of carrying a broken part forward."""
    v0 = shape.Volume()
    b0 = geom.exact_bbox(shape)
    slivers0 = _sliver_count(shape)
    fallback = None
    for tol in (None, 1e-3):
        for dx in (0.0, 0.013, -0.011):
            t_ = tool if dx == 0.0 else tool.translate(cq.Vector(dx, dx * 0.7, 0.0))
            try:
                out = geom.largest_solid(shape.cut(t_) if tol is None else shape.cut(t_, tol=tol))
            except Exception:  # noqa: BLE001
                continue
            if out.isValid() and max(v0 - t_.Volume(), 0.0) - 1.0 < out.Volume() <= v0 + 1e-3 and out.Volume() > 0 and geom.bbox_inside(geom.exact_bbox(out), b0):
                # a tool that grazes a skin leaves a near-zero-area sliver face; it is valid B-rep but meshes badly, so prefer a nudged cut without one
                if _sliver_count(out) <= slivers0:
                    return out
                fallback = fallback or out
        if fallback is not None:
            return fallback
    raise GenerationError("COMPONENT_CUT_FAILED", f"The CAD kernel could not cut {what} cleanly (result invalid, or its size/volume did not match the cut).", "Move the component slightly with span_frac/chord_frac and try again.")


SLIVER_AREA_MM2 = 0.01


def _sliver_count(shape) -> int:
    return sum(1 for f in shape.Faces() if f.Area() < SLIVER_AREA_MM2)


def _cut_seq(shape, *tools):
    """Cut tools one at a time: a multi-tool cut() silently returns garbage for some tool combinations in OCC.
    Each step is validated (valid solid, bbox inside the host, volume change explained by the tool)."""
    for t_ in tools:
        shape = geom.checked_boolean("cut", shape, t_, "COMPONENT_BOOLEAN_CORRUPTED", "a component pocket / hatch cut",
                                     "Move the component slightly with span_frac/chord_frac and try again; report it if it persists.")
    return shape


def _overlap(bb, env) -> bool:
    return (bb.xmin < env[1][0] and bb.xmax > env[0][0] and bb.ymin < env[1][1] and bb.ymax > env[0][1] and bb.zmin < env[1][2] and bb.zmax > env[0][2])
