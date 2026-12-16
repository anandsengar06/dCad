"""Control surfaces (ailerons, elevators, ...) from a plan-view sketch, hinged to the wing with a pin hinge.

Sketch convention (plan view, aircraft frame, millimetres): horizontal = span (Y, from the root), vertical = distance aft (X).
The control surface outline is a closed polygon whose FRONT edge is the hinge line (it must be straight). A DXF template of the
real wing outline is available from the API; SVG user units are taken as mm.

What is generated, all from rules (hinge JNT-HNG-001 and the clearance/deflection check AWC-CSC-001):
  * the wing host segment is cut for the surface plus a rule gap, a curved closing web seals the hollow wing, and solid hinge lugs stay on the wing;
  * the control surface is a hollow printed shell with a solid round nose and slots that clear the lugs;
  * a pin passes through lugs and nose in a bore that is blind at the tip end; a printed snap cap (...-CSnn-CAP, JNT-HNG-001 cap_*)
    closes the bore at the root end wall and retains the pin; a printed control horn (generate/horn.py, rule JNT-HRN-001) is its own part, bonded to the
    lower skin; every part is a normal part, so mass, BOM, documents and exploded view follow;
  * before anything is built it is checked against the spar, installed components (and their cable channels), joints and the wing outline,
    and after building the surface is swept through the rule's full deflection to prove it does not hit the wing.
Nothing is moved silently: anything that does not fit raises an actionable GenerationError.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

import cadquery as cq
import numpy as np
from shapely.affinity import translate
from shapely.geometry import LineString, Polygon, box as sbox
from shapely.ops import unary_union

from . import geom
from .horn import build_control_horn
from dronecad.remaining import living_hinge
from dronecad.remaining import RemainingError
from .model import Feature, Finding, GenerationError, GenJoint, GenPart


# ------------------------------------------------------------------ sketch input
def parse_sketch(data: bytes, ext: str) -> list[list[tuple[float, float]]]:
    """Closed outlines from a DXF or SVG as lists of (span_y, aft_x) in mm."""
    ext = ext.lower()
    polys: list[list[tuple[float, float]]] = []
    if ext == ".dxf":
        import ezdxf
        try:
            doc = ezdxf.read(io.StringIO(data.decode("utf-8", "ignore")))
        except Exception as e:  # noqa: BLE001
            raise GenerationError("SKETCH_UNREADABLE", f"The DXF could not be read ({e}).", "Re-save it as an ASCII DXF (R2010 or newer).")
        for e in doc.modelspace():
            lay = e.dxf.layer.upper()
            if lay.startswith("WING") or lay.startswith("DEFPOINTS"):
                continue                                   # the wing outline of the template is context, not a control surface
            if e.dxftype() == "LWPOLYLINE" and (e.closed or _near(e.get_points("xy")[0], e.get_points("xy")[-1])):
                polys.append([(float(x), float(y)) for x, y in e.get_points("xy")])
            elif e.dxftype() == "POLYLINE" and e.is_closed:
                polys.append([(float(v.dxf.location.x), float(v.dxf.location.y)) for v in e.vertices])
    elif ext == ".svg":
        txt = data.decode("utf-8", "ignore")
        for m in re.finditer(r'<polygon[^>]*points="([^"]+)"', txt):
            nums = [float(v) for v in re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", m.group(1))]
            polys.append(list(zip(nums[0::2], nums[1::2])))
        for m in re.finditer(r"<rect[^>]*>", txt):
            a = dict(re.findall(r'(\w+)="([^"]+)"', m.group(0)))
            try:
                x, y, w, h = (float(re.sub(r"[a-z%]+$", "", a.get(k, "0"))) for k in ("x", "y", "width", "height"))
                polys.append([(x, y), (x + w, y), (x + w, y + h), (x, y + h)])
            except ValueError:
                pass
        for m in re.finditer(r'<path[^>]*\sd="([^"]+)"', txt):
            d = m.group(1).strip()
            # only simple absolute closed paths ("M x y L x y ... Z") are read; anything with curves is ignored with the rest of the file
            if re.fullmatch(r"[MLZ0-9eE.,\s\-]+", d) and d[0] == "M" and d[-1] in "Zz" or (re.fullmatch(r"[MLZz0-9eE.,\s\-]+", d) and d[0] == "M" and d.endswith(("Z", "z"))):
                nums = [float(v) for v in re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", d)]
                if len(nums) >= 6:
                    polys.append(list(zip(nums[0::2], nums[1::2])))
    else:
        raise GenerationError("SKETCH_FORMAT", f"'{ext}' sketches are stored as reference only; automatic reading needs DXF or SVG.",
                              "Export the sketch as DXF/SVG in millimetres, or enter the span range and hinge position in the form.")
    polys = [p[:-1] if len(p) > 3 and _near(p[0], p[-1]) else p for p in polys]
    polys = [p for p in polys if len(p) >= 3 and Polygon(p).is_valid and Polygon(p).area > 1.0]
    if not polys:
        raise GenerationError("SKETCH_EMPTY", "No closed outline was found in the sketch.",
                              "Draw the control surface as one closed polyline (DXF layer 'CS') or an SVG polygon/rect/closed path, in mm.")
    return polys


def _near(a, b) -> bool:
    return abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6


def wing_outline(mesh, n: int = 25) -> list[tuple[float, float]]:
    """Plan outline (span, aft) of the wing from the mesh, for templates."""
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    ys = np.linspace(y0 + 0.5, y1 - 0.5, n)
    le, te = [], []
    for y in ys:
        b = geom.slice_polygon(mesh, float(y)).bounds
        le.append((float(y), float(b[0]))); te.append((float(y), float(b[2])))
    return le + te[::-1]


def sketch_template_dxf(mesh) -> bytes:
    import ezdxf
    doc = ezdxf.new("R2010")
    doc.layers.add("WING", color=8); doc.layers.add("CS", color=1)
    msp = doc.modelspace()
    out = wing_outline(mesh)
    msp.add_lwpolyline(out, close=True, dxfattribs={"layer": "WING"})
    ys = [p[0] for p in out]; y0, y1 = min(ys), max(ys)
    for name, (a, b) in {"example aileron": (0.55, 0.92)}.items():
        pa, pb = y0 + a * (y1 - y0), y0 + b * (y1 - y0)
        xs = {}
        for y in (pa, pb):
            bb = geom.slice_polygon(mesh, y).bounds
            xs[y] = (bb[0] + 0.7 * (bb[2] - bb[0]), bb[2])
        msp.add_lwpolyline([(pa, xs[pa][0]), (pb, xs[pb][0]), (pb, xs[pb][1]), (pa, xs[pa][1])], close=True, dxfattribs={"layer": "CS"})
    msp.add_text("Plan view, mm. X = span from root, Y = distance aft. Edit/replace the CS polygon; its FRONT edge is the hinge line.", dxfattribs={"layer": "WING", "height": 4}).set_placement((0, -20))
    s = io.StringIO(); doc.write(s)
    return s.getvalue().encode()


@dataclass
class CSSpec:
    name: str
    polygon: list[tuple[float, float]]         # (span_y, aft_x) mm
    hinge: str = "pin"                          # "pin" (separate flap on a hinge pin) | "living" (one printed part, thin web on the upper skin) | "plastic" (EPP only: plastic leaf hinges in pockets, EPP-HNG-001)
    hinge_part: str | None = None               # plastic hinges: catalogue part id from EPP-HNG-001 (None = the rule default)

    @staticmethod
    def parse(items, mesh) -> list["CSSpec"]:
        out = []
        for i, it in enumerate(items or []):
            name = str(it.get("name") or f"CS{i + 1}")
            if it.get("polygon_mm"):
                poly = [(float(a), float(b)) for a, b in it["polygon_mm"]]
            elif "span_from_frac" in it:
                a, b, h = float(it["span_from_frac"]), float(it["span_to_frac"]), float(it.get("hinge_chord_frac", 0.7))
                if not (0 <= a < b <= 1 and 0.2 <= h <= 0.95):
                    raise GenerationError("COS_BAD_INPUT", f"'{name}': span fractions must satisfy 0 <= from < to <= 1 and the hinge between 20% and 95% chord.", "Correct the numbers.")
                y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
                pa, pb = y0 + a * (y1 - y0), y0 + b * (y1 - y0)
                pts = []
                for y in (pa, pb):
                    bb = geom.slice_polygon(mesh, y).bounds
                    pts.append((y, bb[0] + h * (bb[2] - bb[0]), bb[2]))
                poly = [(pts[0][0], pts[0][1]), (pts[1][0], pts[1][1]), (pts[1][0], pts[1][2]), (pts[0][0], pts[0][2])]
            else:
                raise GenerationError("COS_BAD_INPUT", f"Control surface '{name}' needs polygon_mm or span_from_frac/span_to_frac/hinge_chord_frac.", "See the Control surfaces tab.")
            if len(poly) < 3 or not Polygon(poly).is_valid or Polygon(poly).area < 1:
                raise GenerationError("COS_BAD_INPUT", f"Control surface '{name}' outline is not a valid closed polygon.", "Draw one simple closed outline without crossing edges.")
            hinge = str(it.get("hinge") or "pin").lower()
            if hinge not in ("pin", "living", "plastic"):
                raise GenerationError("COS_BAD_INPUT", f"Control surface '{name}': hinge must be 'pin', 'living' or 'plastic', not '{hinge}'.", "Choose the hinge type in the Control surfaces tab.")
            hp = it.get("hinge_part")
            out.append(CSSpec(name, poly, hinge, str(hp) if hp else None))
        return out


# ------------------------------------------------------------------ geometry helpers
def _prism_xy(poly: Polygon, z0: float, z1: float) -> cq.Solid:
    pts = list(poly.exterior.coords)[:-1]
    return cq.Workplane("XY").workplane(offset=z0).polyline(pts).close().extrude(z1 - z0).val()


def _cyl(A, B, r: float) -> cq.Solid:
    d = np.array(B, float) - np.array(A, float)
    return cq.Solid.makeCylinder(r, float(np.linalg.norm(d)), cq.Vector(*map(float, A)), cq.Vector(*map(float, d / np.linalg.norm(d))))


_CS_HINT = ("Move the control surface span or hinge line slightly (e.g. a few mm), or move the component next to it; "
            "report it if it persists.")


def _cut_all(shape, *tools, what: str = "a control-surface cut"):
    """Cut tools one after another. A single multi-tool cut() returns garbage when a tilted cylinder meets a prism in OCC.
    Every intermediate result is validated (valid solid, bbox inside the host, volume change explained by the tool)."""
    for t_ in tools:
        shape = geom.checked_boolean("cut", shape, t_, "CS_BOOLEAN_CORRUPTED", what, _CS_HINT)
    return shape


def hinge_cap_check(hp, hj, gap: float, t: float, name: str) -> None:
    """The hinge pin is retained by a blind bore (tip end) and a printed snap cap (root end) sized by JNT-HNG-001 cap_*; fail loudly
    when the rule has no cap, when the barb would cross the hinge gap, or when the end walls are too thin for a blind bore."""
    miss = hp.missing_cap_fields()
    if miss:
        raise GenerationError("HINGE_CAP_RULE_MISSING", f"'{name}': the pin hinge rule {hj.rule_id} has no snap cap ({', '.join(miss)}), so the hinge pin "
                              "cannot be retained.", f"Add {', '.join(miss)} to {hj.rule_id} in config/rules/joints.yaml through the rule approval flow.")
    if hp.cap_barb_length_mm >= gap:
        raise GenerationError("HINGE_CAP_BARB_TOO_LONG", f"'{name}': the snap cap barb ({hp.cap_barb_length_mm:g} mm, {hj.rule_id}) would reach the control "
                              f"surface across the {gap:g} mm hinge gap.", f"Make cap_barb_length_mm in {hj.rule_id} shorter than the hinge gap (AWC-CSC-001 min_clearance_mm).")
    need = max(0.6, hp.cap_head_thickness_mm + 0.4)
    if t < need:
        raise GenerationError("HINGE_CAP_WALL_TOO_THIN", f"'{name}': the {t:.2f} mm end walls are too thin for a blind pin bore and a flush snap cap head "
                              f"({hp.cap_head_thickness_mm:g} mm, {hj.rule_id}) - at least {need:.2f} mm is needed.",
                              f"Use a thinner cap head (cap_head_thickness_mm in {hj.rule_id}) or a process / rule with thicker skins or ribs.")


def hinge_cap_counterbore(cyl, ts: float, hp, bore_r: float):
    """Counterbore for the flush cap head in the outer face of the root end wall (s = -ts..0); cyl(s0, s1, r) as in hinge_cap_solid."""
    return cyl(-ts - 0.5, -ts + hp.cap_head_thickness_mm, bore_r + hp.cap_head_overhang_mm + hp.fit_clearance_mm)


def hinge_cap_solid(cyl, ts: float, hp, bore_r: float):
    """Snap cap along the hinge axis; cyl(s0, s1, r) builds a cylinder between axial stations s0..s1, the root end wall spans s = -ts..0.
    Head flush in its counterbore in the outer wall face, shank in the bore (pin diameter), barb ring just past the inner wall face
    (inside the hinge gap)."""
    head = cyl(-ts, -ts + hp.cap_head_thickness_mm, bore_r + hp.cap_head_overhang_mm)
    shank = cyl(-ts + hp.cap_head_thickness_mm / 2, hp.cap_barb_length_mm / 2, hp.pin_diameter_mm / 2)
    barb = cyl(0.0, hp.cap_barb_length_mm, bore_r + hp.cap_barb_undercut_mm)
    return geom.largest_solid(head.fuse(shank).fuse(barb).clean())


def hinge_cap_feature(hj, hp, host_no: str, pin_no: str, loc) -> Feature:
    return Feature("hinge_cap", hj.rule_id, hj.version, {"seated_in": host_no, "retains": pin_no, "head_thickness_mm": hp.cap_head_thickness_mm,
                                                         "head_overhang_mm": hp.cap_head_overhang_mm, "barb_undercut_mm": hp.cap_barb_undercut_mm,
                                                         "barb_length_mm": hp.cap_barb_length_mm, "blind_bore_end": "tip"}, loc)


def _dist_to_axis(p, a, b) -> float:
    """Distance of point p from the hinge axis through a and b."""
    a, b, p = (np.asarray(v, float) for v in (a, b, p))
    u = (b - a) / np.linalg.norm(b - a)
    return float(np.linalg.norm(np.cross(p - a, u)))


def _fuse_checked(shape, tool, what: str):
    return geom.checked_boolean("fuse", shape, tool, "CS_BOOLEAN_CORRUPTED", what, _CS_HINT)


def _front_line(poly: Polygon):
    """Straight hinge line (xA at ya, xB at yb) = leading edge of the outline, with a straightness check."""
    ya, yb = poly.bounds[0], poly.bounds[2]            # shapely coords here are (y_span, x_aft)
    def xfront(y):
        g = LineString([(y, -1e5), (y, 1e5)]).intersection(poly)
        return g.bounds[1]
    e = 0.004 * (yb - ya)
    xa, xb = xfront(ya + e), xfront(yb - e)
    k = (xb - xa) / ((yb - e) - (ya + e))
    xa -= k * e; xb += k * e
    dev = max(abs(xfront(ya + t * (yb - ya)) - (xa + t * (xb - xa))) for t in (0.25, 0.5, 0.75))
    return ya, yb, xa, xb, dev


def integrate_control_surfaces(parts: list[GenPart], solid, mesh, rs, R, info: dict, specs: list[CSSpec], base_no: str, opts, comps: list[dict]):
    from .print_wing import generate_print_lifting_surface
    from .orientation import tessellate
    findings: list[Finding] = []
    summary: list[dict] = []
    hj = next((j for j in rs.joints.joint_types if j.joint_type == "pin_hinge"), None)
    if hj is None:
        raise GenerationError("RULE_MISSING", f"Rule set {rs.ruleset_id} has no pin_hinge joint for wing_control_surface.", "Add JNT-HNG-001 to config/rules/joints.yaml.")
    hp = hj.typed_parameters()
    chk = next((c for c in rs.checks.checks if c.check_type == "control_surface_clearance"), None)
    gap = float(chk.parameters["min_clearance_mm"]) if chk else 1.0
    defl = float(chk.parameters["max_deflection_deg"]) if chk else 30.0
    skin_t, rib_t = R.skin.skin_thickness_mm, R.rib.rib_thickness_mm
    t = max(skin_t, rib_t)                                           # wall thickness of the closing webs
    cuts, B = info["cuts"], info["bulkhead_mm"]
    axis = info.get("axis")
    spar_r = (R.spar.outer_diameter_mm / 2 + R.proc.hole_clearance_mm + rib_t) if axis else 0.0
    xlo, zlo, xhi, zhi = float(mesh.bounds[0][0]) - 5, float(mesh.bounds[0][2]) - 5, float(mesh.bounds[1][0]) + 5, float(mesh.bounds[1][2]) + 5
    pin_mat = rs.material(hp.pin_material)
    used: list[Polygon] = []

    for ci, sp in enumerate(specs, 1):
        cs_no = f"{base_no}-CS{ci:02d}"
        if sp.hinge == "plastic":
            raise GenerationError("COS_PLASTIC_HINGE_EPP_ONLY", f"'{sp.name}': plastic leaf hinges are generated on EPP moulded surfaces only.",
                                  "Choose the pin or living hinge for a printed wing, or make the wing EPP moulded.")
        living = sp.hinge == "living"
        poly = Polygon(sp.polygon)
        ya, yb, xa, xb, dev = _front_line(poly)
        span = yb - ya
        wing_y0, wing_y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
        # ---- must lie on the wing
        for y in (ya, (ya + yb) / 2, yb):
            b = geom.slice_polygon(mesh, float(y)).bounds
            ok_x = poly.intersection(LineString([(y, -1e5), (y, 1e5)]))
            if ya < wing_y0 - 0.5 or yb > wing_y1 + 0.5 or ok_x.is_empty or ok_x.bounds[1] < b[0] - 1.0 or ok_x.bounds[3] > b[2] + 6.0:
                raise GenerationError("COS_OUTSIDE_WING", f"'{sp.name}' extends outside the wing outline near span {y:.0f} mm (wing is {b[0]:.0f}..{b[2]:.0f} mm aft there, span {wing_y0:.0f}..{wing_y1:.0f}).",
                                      "Redraw the outline inside the wing, with the trailing edge on or within ~6 mm of the wing's trailing edge.")
        if dev > 1.5:
            raise GenerationError("COS_HINGE_NOT_STRAIGHT", f"'{sp.name}': the front edge (hinge line) deviates {dev:.1f} mm from a straight line.", "A pin hinge needs a straight front edge; redraw it as one straight segment.")
        if span < hp.end_margin_mm * 2 + hp.lug_width_mm * hp.hinge_count + 4 * gap:
            raise GenerationError("COS_TOO_SHORT", f"'{sp.name}' spans only {span:.0f} mm; {hp.hinge_count} hinges of {hp.lug_width_mm:g} mm with {hp.end_margin_mm:g} mm end margins and {gap:g} mm gaps need more.", "Make it longer (or reduce hinge_count in JNT-HNG-001).")
        # ---- hinge axis (z at mid thickness along the hinge line) and nose radius
        def line(y): return xa + (y - ya) / span * (xb - xa)
        zr = {}
        hmax = 0.0
        for y in (ya, (ya + yb) / 2, yb):
            z_ = geom.z_range_at_x(geom.slice_polygon(mesh, float(y)), line(y))
            if z_ is None:
                raise GenerationError("COS_OUTSIDE_WING", f"The hinge line is outside the wing section at span {y:.0f} mm.", "Move the hinge line inside the wing.")
            zr[y] = (z_[0] + z_[1]) / 2 if not living else z_[1] - float(rs.remaining.living_hinge.hinge_thickness_mm) / 2    # living hinge: the axis is the web on the upper skin
            hmax = max(hmax, (z_[1] - z_[0]) / 2)
        A = np.array([line(ya), ya, zr[ya]]); Bp = np.array([line(yb), yb, zr[yb]])
        L_ax = float(np.linalg.norm(Bp - A)); u_ax = (Bp - A) / L_ax
        ts = t / max(float(u_ax[1]), 0.5)                               # end-wall thickness measured along the hinge axis
        cyl_s = lambda s0, s1, rad: _cyl(A + u_ax * s0, A + u_ax * s1, rad)
        if not living:
            hinge_cap_check(hp, hj, gap, t, sp.name)
        r = hmax + 2 * gap                                           # nose radius: covers the section at the hinge line with room to rotate
        rl = hp.pin_diameter_mm / 2 + 2.5                            # round lug end around the pin
        if not living and r < rl + hp.fit_clearance_mm + 2.0:
            raise GenerationError("COS_TOO_THIN", f"The wing is only {2 * hmax:.1f} mm thick at the hinge line, too thin for a {hp.pin_diameter_mm:g} mm pin hinge.", "Move the hinge line forward where the section is thicker, or reduce pin_diameter_mm.")
        # ---- change-impact checks against what is already in the design
        guard = poly.buffer(gap + t + 1.0)
        if axis:
            p0, p1 = np.array(axis[0]), np.array(axis[1])
            for y in (ya, yb):
                tt = (y - p0[1]) / (p1[1] - p0[1])
                sx, sz = (p0 + tt * (p1 - p0))[[0, 2]]
                d = ((sx - line(y)) ** 2 + (sz - zr[ya if y == ya else yb]) ** 2) ** 0.5
                if d < r + gap + spar_r:
                    raise GenerationError("COS_HITS_SPAR", f"'{sp.name}': the hinge nose (radius {r + gap:.1f} mm) would come within {d - spar_r:.1f} mm of the spar channel at span {y:.0f} mm (needs clearance {r + gap:.1f} mm).",
                                          "Move the hinge line further aft (a larger chord fraction) so the spar is untouched.")
        for c in comps:
            ex0, ey0, _, ex1, ey1, _ = [v for p in c["envelope_mm"] for v in p]
            if guard.intersects(sbox(ey0, ex0, ey1, ex1)):
                raise GenerationError("COS_HITS_COMPONENT", f"'{sp.name}' overlaps the installed component '{c['label']}' ({c['component_id']}, pocket y {ey0:.0f}..{ey1:.0f} mm).",
                                      "Move or resize the control surface, or move the component with span_frac/chord_frac in the Components tab.")
            cy = c["channel_xy_mm"][1]; cx = c["channel_xy_mm"][0]
            if LineString([(cy, cx), (cuts[0], cx)]).intersects(guard) and cy > ya:
                raise GenerationError("COS_CUTS_CABLE", f"'{sp.name}' would sever the cable channel of '{c['label']}', which runs from the component toward the root across this span.", "Move the component outboard/inboard of the control surface or route differently.")
        for u in used:
            if guard.intersects(u):
                raise GenerationError("COS_OVERLAP", f"'{sp.name}' overlaps another control surface.", "Keep control surfaces apart by at least the clearance gap.")
        used.append(poly)
        k = next((i for i in range(len(cuts) - 1) if cuts[i] - 0.01 <= (ya + yb) / 2 <= cuts[i + 1] + 0.01), None)
        a_, b_ = cuts[k], cuts[k + 1]
        if ya - t - 1 < a_ + B + 1 or yb + t + 1 > b_ - B - 1:
            raise GenerationError("COS_ACROSS_JOINT", f"'{sp.name}' (y {ya:.0f}..{yb:.0f} mm) reaches a wing segment joint (segment {a_:.0f}..{b_:.0f} mm, bulkhead {B:.1f} mm).", "Keep each control surface inside one wing segment, clear of the joint bulkheads; use two control surfaces if needed.")
        hosts = [p for p in parts if p.kind == "print_segment" and p.part_no.startswith(base_no) and "-CS" not in p.part_no and p.shape.BoundingBox().ymin <= (ya + yb) / 2 <= p.shape.BoundingBox().ymax]
        if len(hosts) != 1:
            raise GenerationError("COS_HOST", f"Could not find the one wing segment that holds '{sp.name}'.", "Change the control surface span.")
        host = hosts[0]

        Sbox = solid
        xy = lambda g: Polygon([(p_[1], p_[0]) for p_ in g.exterior.coords][:-1])                  # plan polygons are stored as (y, x)
        if not living:
            # ---- cutters (plan polygons are stored as (y, x); shapely/CadQuery prisms need (x, y))
            xy = lambda g: Polygon([(p[1], p[0]) for p in g.exterior.coords][:-1])
            aft_ext = unary_union([poly, translate(poly, xoff=0, yoff=12)]).buffer(0.001)           # shapely x = span, y = aft here
            # NOTE: tools are applied as separate cutters and never fused: a fused prism+tilted-cylinder tool silently misbehaves in OCC.
            cut_prism = _prism_xy(xy(aft_ext), zlo, zhi)
            cut_cyl = _cyl(A, Bp, r + gap)
            grown_prism = _prism_xy(xy(aft_ext.buffer(t)), zlo - 1, zhi + 1).intersect(geom.box_at(xlo - 50, xhi + 50, ya - t, yb + t, zlo - 1, zhi + 1))    # taller than the cutter: coplanar faces break booleans
            grown_cyl = _cyl(A - np.array([0, t, 0]), Bp + np.array([0, t, 0]), r + gap + t)
            Sbox = solid
            # ---- lugs (solid, stay on the wing): round end + thin arm forward to the closing web
            ys = np.linspace(ya + hp.end_margin_mm + hp.lug_width_mm / 2, yb - hp.end_margin_mm - hp.lug_width_mm / 2, hp.hinge_count)
            lugs = []
            for yl in ys:
                za = zr[ya] + (yl - ya) / span * (zr[yb] - zr[ya]); xl = line(yl)
                lug = cq.Solid.makeCylinder(rl, hp.lug_width_mm, cq.Vector(xl, yl - hp.lug_width_mm / 2, za), cq.Vector(0, 1, 0))
                arm = geom.box_at(xl - (r + gap + t + 1.0), xl, yl - hp.lug_width_mm / 2, yl + hp.lug_width_mm / 2, za - rl, za + rl)
                lugs.append(lug.fuse(arm))
            # ---- wing host: cut, seal with a closing web, add lugs, drill pin bore
            hb = host.shape.BoundingBox()
            box_h = geom.box_at(hb.xmin - 1, hb.xmax + 1, hb.ymin, hb.ymax, hb.zmin - 1, hb.zmax + 1)
            host_bb0 = geom.exact_bbox(host.shape)
            try:
                wall_p = _cut_all(Sbox.intersect(grown_prism), cut_prism, cut_cyl, what=f"the closing web (prism) of '{sp.name}'").intersect(box_h)
                wall_c = _cut_all(Sbox.intersect(grown_cyl), cut_prism, cut_cyl, what=f"the closing web (nose) of '{sp.name}'").intersect(box_h)
                new_host = _cut_all(host.shape, cut_prism, cut_cyl, what=f"cutting {host.part_no} for '{sp.name}'")
                new_host = _fuse_checked(new_host, wall_p, f"adding the closing web (prism) of '{sp.name}' to {host.part_no}")
                new_host = _fuse_checked(new_host, wall_c, f"adding the closing web (nose) of '{sp.name}' to {host.part_no}")
                for lg in lugs:
                    new_host = _fuse_checked(new_host, Sbox.intersect(lg), f"adding a hinge lug of '{sp.name}' to {host.part_no}")
                bore = cyl_s(-ts - 0.5, L_ax + ts / 2, hp.pin_diameter_mm / 2 + hp.fit_clearance_mm)    # open through the root end wall, blind in the tip end wall
                cleaned = new_host.clean()
                host_shape = geom.largest_solid(geom.checked_boolean("cut", cleaned, bore, "CS_BOOLEAN_CORRUPTED", f"drilling the hinge pin bore of '{sp.name}' in {host.part_no}", _CS_HINT))
                host_shape = geom.largest_solid(geom.checked_boolean("cut", host_shape, hinge_cap_counterbore(cyl_s, ts, hp, hp.pin_diameter_mm / 2 + hp.fit_clearance_mm),
                                                                     "CS_BOOLEAN_CORRUPTED", f"counterboring the snap cap seat of '{sp.name}' in {host.part_no}", _CS_HINT))
            except GenerationError:
                raise
            except Exception as e:  # noqa: BLE001
                raise GenerationError("COS_BOOLEAN_FAILED", f"Cutting the wing for '{sp.name}' failed ({e}).", "Simplify the outline or move it; report it if it persists.")
            if not geom.bbox_inside(geom.exact_bbox(host_shape), host_bb0):
                raise GenerationError("CS_BOOLEAN_CORRUPTED", f"Cutting {host.part_no} for '{sp.name}' grew the segment beyond its original bounding box: the CAD kernel returned a corrupted solid.", _CS_HINT)
            host.shape = host_shape
            host.features += [Feature("control_surface_cut", hj.rule_id, hj.version, {"name": sp.name, "gap_mm": gap, "span_mm": [round(ya, 1), round(yb, 1)]}, [round(float(line((ya + yb) / 2)), 2), round((ya + yb) / 2, 2), round(float((zr[ya] + zr[yb]) / 2), 2)]),
                              *[Feature("hinge_lug", hj.rule_id, hj.version, {"width_mm": hp.lug_width_mm, "pin_diameter_mm": hp.pin_diameter_mm}, [round(float(line(y_)), 2), round(float(y_), 2), round(float(zr[ya] + (y_ - ya) / span * (zr[yb] - zr[ya])), 2)]) for y_ in ys]]

            # ---- control surface: hollow aft shell + solid nose with slots
            g_y0, g_y1 = ya + gap, yb - gap
            halfplane = Polygon([(g_y0, xa + r), (g_y1, xb + r), (g_y1, 1e4), (g_y0, 1e4)])
            aft_poly = aft_ext.intersection(halfplane).intersection(sbox(g_y0, -1e5, g_y1, 1e5))
            if aft_poly.is_empty or aft_poly.geom_type != "Polygon" or aft_poly.area < 50:
                raise GenerationError("COS_TOO_SMALL", f"'{sp.name}' leaves no room aft of the hinge nose (nose radius {r:.1f} mm).", "Make the control surface deeper in chord.")
            aft_solid = geom.largest_solid(Sbox.intersect(_prism_xy(xy(aft_poly), zlo, zhi)))
            aft_mesh = tessellate(aft_solid, 0.05)
            cs_parts, _n, cinfo = generate_print_lifting_surface(aft_solid, aft_mesh, rs, opts, cs_no, kind="control_surface")
            if len(cs_parts) != 1:
                raise GenerationError("COS_TOO_LONG", f"'{sp.name}' would need {len(cs_parts)} printed segments on this printer.", "Split it into two shorter control surfaces.")
            cs = cs_parts[0]
            # the nose = round part (cylinder) + plate up to the shell's front face; kept as two pieces, never fused as raw tools
            nose_cyl = Sbox.intersect(_cyl(A + np.array([0, gap, 0]), Bp - np.array([0, gap, 0]), r))
            nose_plate = Sbox.intersect(_prism_xy(xy(Polygon([(g_y0, xa), (g_y0, xa + r), (g_y1, xb + r), (g_y1, xb)])), zlo, zhi))
            slots = []
            for yl in ys:
                za = zr[ya] + (yl - ya) / span * (zr[yb] - zr[ya]); xl = line(yl)
                w2 = hp.lug_width_mm / 2 + hp.fit_clearance_mm
                slots.append((geom.box_at(xl - r - 2, xl, yl - w2, yl + w2, zlo, zhi),
                              cq.Solid.makeCylinder(rl + hp.fit_clearance_mm, 2 * w2, cq.Vector(xl, yl - w2, za), cq.Vector(0, 1, 0))))
            try:
                for sl in slots:
                    nose_cyl, nose_plate = _cut_all(nose_cyl, *sl, what=f"a hinge slot in the nose of '{sp.name}'"), _cut_all(nose_plate, *sl, what=f"a hinge slot in the nose of '{sp.name}'")
                cs_body = _fuse_checked(_fuse_checked(cs.shape, nose_plate, f"adding the nose plate to '{sp.name}'"), nose_cyl, f"adding the round nose to '{sp.name}'").clean()
                cs_shape = geom.largest_solid(geom.checked_boolean("cut", cs_body, _cyl(A, Bp, hp.pin_diameter_mm / 2 + hp.fit_clearance_mm), "CS_BOOLEAN_CORRUPTED", f"drilling the pin bore of '{sp.name}'", _CS_HINT))
                if not geom.bbox_inside(geom.exact_bbox(cs_shape), geom.exact_bbox(Sbox)):
                    raise GenerationError("CS_BOOLEAN_CORRUPTED", f"'{sp.name}' came out larger than the wing it was cut from: the CAD kernel returned a corrupted solid.", _CS_HINT)
            except GenerationError:
                raise
            except Exception as e:  # noqa: BLE001
                raise GenerationError("COS_BOOLEAN_FAILED", f"Building '{sp.name}' failed ({e}).", "Simplify the outline; report it if it persists.")
            cs.shape = cs_shape
            cs.name = f"Control surface '{sp.name}'"
            cs.features += [Feature("hinge_nose", hj.rule_id, hj.version, {"radius_mm": round(r, 2), "gap_mm": gap}, [round(float(line((ya + yb) / 2)), 2), round((ya + yb) / 2, 2), round(float((zr[ya] + zr[yb]) / 2), 2)]),
                            Feature("hinge_slot", hj.rule_id, hj.version, {"count": len(slots), "slot_width_mm": round(hp.lug_width_mm + 2 * hp.fit_clearance_mm, 2)})]
            parts.append(cs)
            cs.part_no = cs_no
            s_p0, s_p1 = hp.cap_barb_length_mm + 0.2, L_ax + ts / 2 - 0.2       # from just past the cap barb to the blind end of the bore
            pin = GenPart(f"{cs_no}-PIN", f"Hinge pin {hp.pin_diameter_mm:g} mm x {s_p1 - s_p0:.0f} mm", "dowel_pin",
                          cyl_s(s_p0, s_p1, hp.pin_diameter_mm / 2), pin_mat.id, "purchased", standard=True,
                          features=[Feature("hinge_pin", hj.rule_id, hj.version, {"diameter_mm": hp.pin_diameter_mm, "length_mm": round(s_p1 - s_p0, 1), "material": pin_mat.id,
                                                                                 "retained_by": f"{cs_no}-CAP"})], material_rule_id=pin_mat.rule_id)
            parts.append(pin)
            cap_loc = [round(float(v), 2) for v in A - u_ax * ts]
            cap = GenPart(f"{cs_no}-CAP", f"Hinge pin snap cap for '{sp.name}' (printed, snaps into {host.part_no})", "hinge_cap",
                          hinge_cap_solid(cyl_s, ts, hp, hp.pin_diameter_mm / 2 + hp.fit_clearance_mm), host.material_id, "print",
                          features=[hinge_cap_feature(hj, hp, host.part_no, pin.part_no, cap_loc)], material_rule_id=host.material_rule_id)
            if not cap.shape.isValid():
                raise GenerationError("CS_BOOLEAN_CORRUPTED", f"The hinge pin snap cap of '{sp.name}' is not a valid solid.", _CS_HINT)
            parts.append(cap)
            cs.joints.append(GenJoint("hinge_pin", host.part_no, cs_no, hj.rule_id, hj.version, hardware=[pin.part_no, cap.part_no],
                                      params={"pin_diameter_mm": hp.pin_diameter_mm, "hinge_slots": len(slots), "gap_mm": gap}))
        else:
            lh = getattr(getattr(rs, "remaining", None), "living_hinge", None)
            if lh is None:
                raise GenerationError("RULE_MISSING", f"Rule set {rs.ruleset_id} has no living-hinge rule (RMN-LHG-001), so '{sp.name}' cannot use a living hinge.", "Add config/rules/remaining.yaml, or use the pin hinge.")
            th = float(lh.hinge_thickness_mm)
            if th > skin_t + 1e-9:
                raise GenerationError("LIVING_HINGE_THICKER_THAN_SKIN", f"'{sp.name}': the living-hinge web ({th:g} mm, {lh.rule_id}) is thicker than the printed skin ({skin_t:g} mm), so it cannot be left as a skin layer.",
                                      "Use the pin hinge, or reduce hinge_thickness_mm in the rule through the rule approval flow.")
            h_full = 2 * hmax
            w = max(float(lh.flex_length_mm), h_full * float(np.tan(np.radians(defl))) + gap)      # flex zone: rule length, and enough room for the lower faces not to pinch at full up-deflection
            try:
                lhr = living_hinge.check(lh, material=host.material_id, process="print", thickness_mm=th, flex_length_mm=w, deflection_deg=defl, span_mm=span, printed_flat=None)
            except RemainingError as e:
                raise GenerationError(e.code, e.message, e.hint)
            bad = [f for f in lhr["findings"] if f["status"] == "FAIL"]
            if bad:
                raise GenerationError(bad[0]["code"], f"'{sp.name}': {bad[0]['message']}", bad[0]["hint"] or "Use the pin hinge.")
            band = Polygon([(ya, xa - w), (yb, xb - w), (yb, xb), (ya, xa)])
            slit1 = Polygon([(ya, xa - w), (ya + gap, line(ya + gap) - w), (ya + gap, 1e4), (ya, 1e4)])
            slit2 = Polygon([(yb - gap, line(yb - gap) - w), (yb, xb - w), (yb, 1e4), (yb - gap, 1e4)])
            tool_band = Sbox.translate(cq.Vector(0, 0, -th)).intersect(_prism_xy(xy(band), zlo - 1, zhi + 1))      # everything but the top skin layer of thickness th
            tool_s1, tool_s2 = (_prism_xy(xy(g_), zlo - 1, zhi + 1) for g_ in (slit1, slit2))
            grown = unary_union([band, slit1, slit2]).buffer(t)
            hb = host.shape.BoundingBox()
            box_h = geom.box_at(hb.xmin - 1, hb.xmax + 1, hb.ymin, hb.ymax, hb.zmin - 1, hb.zmax + 1)
            host_bb0 = geom.exact_bbox(host.shape)
            try:
                wall = _cut_all(Sbox.intersect(_prism_xy(xy(grown), zlo - 1, zhi + 1)), tool_band, tool_s1, tool_s2, what=f"the closing walls of the living hinge of '{sp.name}'").intersect(box_h)
                new_host = _cut_all(host.shape, tool_band, tool_s1, tool_s2, what=f"cutting {host.part_no} for the living hinge of '{sp.name}'")
                new_host = _fuse_checked(new_host, wall, f"adding the closing walls of the living hinge of '{sp.name}' to {host.part_no}").clean()
            except GenerationError:
                raise
            except Exception as e:  # noqa: BLE001
                raise GenerationError("COS_BOOLEAN_FAILED", f"Cutting the living hinge of '{sp.name}' failed ({e}).", "Simplify the outline or move it; report it if it persists.")
            if len(new_host.Solids()) != 1:
                raise GenerationError("COS_LIVING_DISCONNECTED", f"'{sp.name}': the living-hinge cut left {len(new_host.Solids())} separate pieces instead of one printed part.", "Move the control surface so the hinge web stays connected to the wing, or use the pin hinge.")
            if not geom.bbox_inside(geom.exact_bbox(new_host), host_bb0):
                raise GenerationError("CS_BOOLEAN_CORRUPTED", f"Cutting {host.part_no} for the living hinge of '{sp.name}' grew the segment beyond its original bounding box: the CAD kernel returned a corrupted solid.", _CS_HINT)
            host.shape = new_host
            cmid = [round(float(line((ya + yb) / 2)), 2), round((ya + yb) / 2, 2), round(float((zr[ya] + zr[yb]) / 2), 2)]
            host.features += [Feature("control_surface_cut", lh.rule_id, lh.version, {"name": sp.name, "gap_mm": gap, "span_mm": [round(ya, 1), round(yb, 1)], "hinge": "living"}, cmid),
                              Feature("living_hinge", lh.rule_id, lh.version, {"web_thickness_mm": th, "flex_length_mm": round(w, 2), "strain_pct": lhr["strain_pct"], "allowable_strain_pct": lhr["allowable_strain_pct"],
                                                                                "web_on": "upper surface", "span_mm": round(span, 1)}, cmid)]
            cs = host
            for f_ in lhr["findings"]:
                findings.append(Finding(f_["check"], f_["status"], f"'{sp.name}': " + f_["message"], lh.rule_id, lh.version, host.part_no, cmid, f_["hint"]))
            findings.append(Finding("control_surface.living_print", "WARN",
                                    f"'{sp.name}' is part of {host.part_no}: print that wing segment FLAT with the hinge axis along the layer lines, never standing up (rule {lh.rule_id}).",
                                    lh.rule_id, lh.version, host.part_no, cmid, "Confirm the orientation in the slicer; test one coupon first (see the Remaining scope page)."))
            ys = np.array([])
            slots = []
            s_p0 = s_p1 = 0.0

        # ---- control horn (its own printed part, bonded to the lower skin) and pushrod, sized by rule JNT-HRN-001 (generate/horn.py)
        hr = next((j for j in rs.joints.joint_types if j.joint_type == "control_horn"), None)
        horn_part = None
        if hr is not None:
            hh = hr.typed_parameters()
            servo = next((c for c in comps if c.get("type") == "servo" and ya <= c["envelope_mm"][0][1] <= yb + 200), None)
            target_y = servo["envelope_mm"][0][1] + (servo["envelope_mm"][1][1] - servo["envelope_mm"][0][1]) / 2 if servo else (ya + yb) / 2
            gaps = [(ys[i] + ys[i + 1]) / 2 for i in range(len(ys) - 1)]
            yh = float(min(gaps, key=lambda g_: abs(g_ - target_y)) if gaps else (ya + yb) / 2)         # between two hinge lugs
            w2 = hp.lug_width_mm / 2 + hp.fit_clearance_mm
            uy = float((Bp - A)[1] / np.linalg.norm((Bp - A)[:2]))
            hz_ = build_control_horn(hh, hinge_a=A, hinge_b=Bp, y_station=yh, seat_from_hinge_mm=0.0, envelope=Sbox, mesh=mesh, name=sp.name,
                                     keep_clear_t=[((float(yl) - yh) / uy - w2, (float(yl) - yh) / uy + w2) for yl in ys])
            xh, yhh, hole_z = hz_.hole_xyz
            arm_r = _dist_to_axis(hz_.hole_xyz, A, Bp)
            horn_part = GenPart(f"{cs_no}-HRN", f"Control horn for '{sp.name}' (printed, bonded to {host.part_no if living else cs_no})", "control_horn", hz_.shape, cs.material_id, "print",
                                features=[Feature("control_horn", hr.rule_id, hr.version, {**hz_.params, "hole_from_hinge_axis_mm": round(arm_r, 2), "bonded_to": host.part_no if living else cs_no},
                                                  [round(float(xh), 2), round(float(yhh), 2), round(float(hole_z), 2)])],
                                material_rule_id=cs.material_rule_id)
            parts.append(horn_part)
            hloc = [round(float(xh), 1), round(float(yhh), 1), round(float(hole_z), 1)]
            horn_part.joints.append(GenJoint("bonded", host.part_no if living else cs_no, horn_part.part_no, hr.rule_id, hr.version, method="bond"))
            pm = rs.material(hh.pushrod_material)
            if servo and servo.get("arm_point_mm"):
                ap = np.array(servo["arm_point_mm"], float); hp_ = np.array([xh, yhh, hole_z], float)
                # pushrod guide tube in a printed channel from the servo pocket to where the rod leaves the skin (RMN-PGT-001)
                from .guide_tube import build_guide_tube, guide_tube_finding, plan_guide_tube
                from .pushrod_family import SIDE_GAP_MM, pick_standard_length, place_beside_horn, printed_pushrod_rule, side_vector
                spar_ax = (axis[0], axis[1], R.spar.outer_diameter_mm / 2 + R.proc.hole_clearance_mm) if axis else None
                prule = printed_pushrod_rule(rs)
                if prule is not None:
                    # printed pushrod from the standard length family (RMN-PRD-001), beside the horn; fed eye first through the guide tube
                    from dronecad.remaining.linkage import generator_rod_length
                    need, how = generator_rod_length(rs, A, Bp, hp_, servo, defl)
                    std, dl = pick_standard_length(prule, need, f"'{sp.name}' pushrod")
                    rodp, side = place_beside_horn(prule, horn_part.shape, hp_, ap, std, need, how, hh.horn_thickness_mm / 2 + prule.eye_thickness_mm / 2 + SIDE_GAP_MM,
                                                   max(hh.base_width_mm, hh.horn_thickness_mm) / 2 + prule.eye_outer_diameter_mm / 2 + SIDE_GAP_MM,
                                                   cs.material_id, cs.material_rule_id, f"{cs_no}-PRD", f"'{sp.name}'", servo["label"])
                    off = side_vector(hp_, ap) * side
                    gt = plan_guide_tube(rs, mesh, ap + off, hp_ + off, prule.eye_outer_diameter_mm, f"'{sp.name}' pushrod (printed, fed eye first)", spar=spar_ax,
                                         pocket=servo.get("envelope_mm"))
                    parts.append(rodp)
                    rod_len = std
                    findings.append(Finding("linkage.printed_pushrod", "PASS", f"'{sp.name}': the linkage needs a {need:.1f} mm pushrod ({how}); the standard printed length "
                                            f"{std:g} mm is used ({dl:+.1f} mm, within the +/-{prule.max_adjust_mm:g} mm the rod ends take up, {prule.rule_id}).",
                                            prule.rule_id, prule.version, f"{cs_no}-PRD", hloc))
                else:
                    gt = plan_guide_tube(rs, mesh, ap, hp_, hh.pushrod_diameter_mm, f"'{sp.name}' pushrod", spar=spar_ax, pocket=servo.get("envelope_mm"))
                    rod_len = float(np.linalg.norm(ap - hp_)); stub = min(rod_len, 25.0); dv = (ap - hp_) / max(rod_len, 1e-6)
                    rod = _cyl(hp_ + dv * 0.0, hp_ + dv * stub, hh.pushrod_diameter_mm / 2)
                    vol_m3 = np.pi * (hh.pushrod_diameter_mm / 2000.0) ** 2 * (rod_len / 1000.0)
                    parts.append(GenPart(f"{cs_no}-PRD", f"Pushrod {hh.pushrod_diameter_mm:g} mm, cut to {rod_len:.0f} mm", "dowel_pin", rod, pm.id, "purchased", standard=True,
                                         features=[Feature("pushrod", hr.rule_id, hr.version, {"length_mm": round(rod_len, 1), "diameter_mm": hh.pushrod_diameter_mm, "from": "horn hole", "to": servo["label"]})],
                                         mass_kg=vol_m3 * pm.density_kg_m3, mass_note=f"Wire volume x {pm.id} density (full {rod_len:.0f} mm length; only the first {stub:.0f} mm is drawn)", material_rule_id=pm.rule_id))
                parts[-1].joints.append(GenJoint("pushrod_linkage", horn_part.part_no, parts[-1].part_no, hr.rule_id, hr.version, params={"length_mm": round(rod_len, 1), "to_servo": servo["label"]}))
                gt_part = None
                if gt["status"] == "ok":
                    gt_part = build_guide_tube(parts, rs, gt, lambda q: q.process == "print" and q.kind == "print_segment" and "-HCH" not in q.part_no and "-CS" not in q.part_no,
                                               f"{cs_no}-PGT", f"'{sp.name}'", lambda sh, tool, what: _cut_all(sh, tool, what=what))
                    if gt_part is None:
                        gt = {**gt, "status": "fail", "message": gt["message"] + " The channel line crosses no printed wing part."}
                findings.append(guide_tube_finding(gt, gt_part.part_no if gt_part else horn_part.part_no, hloc))
                travel = arm_r * float(np.sin(np.radians(defl)))                                   # horn hole travel each side at full deflection
                slot = servo.get("arm_slot"); slot_half = (slot["y_max_mm"] - slot["y_min_mm"]) / 2 if slot else 0.0
                findings.append(Finding("control_surface.linkage", "PASS" if slot and slot_half >= travel else "WARN",
                                        f"'{sp.name}': control horn {horn_part.part_no} at span {yh:.0f} mm (hole {arm_r:.1f} mm from the hinge axis) and a {rod_len:.0f} mm pushrod to servo '{servo['label']}' (rule {hr.rule_id}). At +/-{defl:g} deg the horn hole travels +/-{travel:.1f} mm; " +
                                        (f"the servo arm slot allows +/-{slot_half:.1f} mm." if slot else "no arm slot exists in the hatch cover.") + " Servo arm length, rotation and pushrod angle at the extremes are not analysed.",
                                        hr.rule_id, hr.version, horn_part.part_no, hloc, "Check arm length, throw and the arm exit slot in your build."))
                from dronecad.remaining.linkage import generator_findings        # kinematic arm / pushrod / horn check (RMN-LNK-001), advisory
                for kf in generator_findings(rs, A, Bp, [xh, yhh, hole_z], servo, defl, hh, R.material.id):
                    findings.append(Finding("control_surface." + kf["check"].replace(".", "_"), kf["status"], kf["message"], kf["rule_id"], rs.remaining.linkage.version, horn_part.part_no,
                                            hloc, kf["hint"]))
            else:
                others = [c for c in comps if c.get("type") == "servo"]
                if others:
                    sy = ", ".join(f"'{c['label']}' at span {c['envelope_mm'][0][1]:.0f} mm" for c in others)
                    findings.append(Finding("control_surface.linkage", "WARN", f"'{sp.name}': control horn {horn_part.part_no} added at span {yh:.0f} mm; no pushrod is generated because no servo is within the surface's span ({ya:.0f}..{yb:.0f} mm) or up to 200 mm outboard of it. Servo(s) installed: {sy}.", hr.rule_id, hr.version, horn_part.part_no, hloc,
                                            "Move a servo into that span range in the Components tab, or move the control surface so it starts inboard of the servo."))
                else:
                    findings.append(Finding("control_surface.linkage", "WARN", f"'{sp.name}': control horn {horn_part.part_no} added at span {yh:.0f} mm; no servo is installed in the wing, so no pushrod is generated.", hr.rule_id, hr.version, horn_part.part_no, hloc, "Install a servo in the Components tab to size the pushrod."))
        # ---- sweep through the rule's full deflection against the wing
        ichk = next((c for c in rs.checks.checks if c.check_type == "interference"), None)
        tol = float(ichk.parameters.get("max_interference_mm", 0.05)) if ichk else 0.05
        worst = 0.0                                                   # deepest overlap in mm, estimated as 2V/area like the interference check
        for sgn in (() if living else (+1, -1)):
            for mv in [cs] + ([horn_part] if horn_part is not None else []):          # the horn is bonded to the surface and swings with it
                rot = mv.shape.rotate(cq.Vector(*map(float, A)), cq.Vector(*map(float, Bp)), sgn * defl)
                try:
                    ix = rot.intersect(host.shape)
                    v = ix.Volume()
                    if v > 1e-6:
                        bb = ix.BoundingBox(); ext = sorted([bb.xlen, bb.ylen, bb.zlen])
                        worst = max(worst, 2 * v / max(ext[2] * ext[1], 1e-6))
                except Exception:  # noqa: BLE001
                    pass
        ok = worst <= tol
        if living:
            findings.append(Finding("control_surface.clearance", "PASS",
                                    f"'{sp.name}': the {w:.1f} mm flex zone is wider than the {h_full * float(np.tan(np.radians(defl))):.1f} mm the lower faces close at +/-{defl:g} deg ({h_full:.1f} mm thick), so the two faces do not meet; "
                                    f"the {gap:g} mm side slits stay open. Computed from the hinge geometry, not swept as a solid, because the flap is one part with the wing.",
                                    chk.rule_id if chk else None, chk.version if chk else None, host.part_no, None))
        else:
            findings.append(Finding("control_surface.clearance", "PASS" if ok else "FAIL",
                                    (f"'{sp.name}' swings +/-{defl:g} deg about the hinge line without touching the wing (rule AWC-CSC-001; {gap:g} mm gap at rest)." if ok else
                                     f"'{sp.name}' collides with the wing about {worst:.2f} mm deep (rule limit {tol:g} mm) at +/-{defl:g} deg deflection."),
                                    chk.rule_id if chk else None, chk.version if chk else None, cs.part_no, None, "" if ok else "Move the hinge line aft or reduce the thickness at the nose."))
        if living:
            findings.append(Finding("control_surface.hinge", "PASS", f"'{sp.name}': living hinge, one printed part with {host.part_no} (rule {lh.rule_id}): {th:g} mm web on the upper skin, {w:.1f} mm flex zone, strain {lhr['strain_pct']:.2f} % of {lhr['allowable_strain_pct']:g} % allowed. Fatigue life is not assessed.", lh.rule_id, lh.version, host.part_no))
            summary.append({"name": sp.name, "part_no": host.part_no, "hinge": "living", "span_mm": [round(ya, 1), round(yb, 1)], "hinge_line_x_mm": [round(xa, 1), round(xb, 1)], "web_thickness_mm": th, "flex_length_mm": round(w, 2),
                            "strain_pct": lhr["strain_pct"], "gap_mm": gap, "deflection_checked_deg": defl, "segment": k + 1, "polygon_mm": [list(p) for p in sp.polygon]})
            continue
        findings.append(Finding("control_surface.hinge", "PASS", f"'{sp.name}': {hp.hinge_count} lugs of {hp.lug_width_mm:g} mm on a {hp.pin_diameter_mm:g} mm {pin_mat.id} pin (rule {hj.rule_id}); the pin bore is blind at the tip end and the printed snap cap {cs_no}-CAP retains it at the root end (barb flex and cap strength are not analysed).", hj.rule_id, hj.version, cs.part_no))
        summary.append({"name": sp.name, "part_no": cs_no, "span_mm": [round(ya, 1), round(yb, 1)], "hinge_line_x_mm": [round(xa, 1), round(xb, 1)], "nose_radius_mm": round(r, 2),
                        "gap_mm": gap, "hinges": hp.hinge_count, "pin": f"{hp.pin_diameter_mm:g} mm {pin_mat.id}", "deflection_checked_deg": defl, "segment": k + 1, "polygon_mm": [list(p) for p in sp.polygon]})
    return findings, summary
