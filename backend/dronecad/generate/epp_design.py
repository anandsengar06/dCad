"""EPP moulded design method ('epp_moulded'): the volume route for thousands of aircraft per month.

For one confirmed lifting surface (wing, tail, control surface) or fuselage section it generates the EPP MOULDED part set:
  * two steam-chest moulded EPP SHELLS split on the rule's parting plane (EPP-SHL-001): lifting surfaces on the leading-edge to
    trailing-edge chord line of every station (upper / lower shell), fuselage sections on the vertical centre plane (left / right
    shell, hollow with the rule's wall). The shells are booleans of the UNCHANGED source solid with a parting tool, so the outer
    mould line is the user's geometry; the source upload is never modified;
  * a SPAR TUBE CHANNEL (round, shared by the two shells) along the structure spar rule's axis (EPP-SPR-001 -> STR-SPR-001) with
    the rule's radial clearance, closed at the tip; the purchased carbon tube ends where the foam above / below it would get
    thinner than channel_min_wall_mm (recorded, never silent);
  * a plastic ROOT FITTING (tube socket) moulded into the shells at the root (EPP-FIT-001);
  * PUSH-FIT POCKETS for components placed with the existing components mechanism (EPP-PKT-001): body + fit allowance,
    keep-out zones + clearance, an access column through the lower shell closed by a plastic COVER whose outer face is the
    outer mould line, and a straight CABLE CHANNEL to the root; the minimum foam wall is checked around every pocket;
  * foam CONTROL SURFACES cut from the shells at a straight hinge line with a TAPE hinge and the rule gap (EPP-CS-001); living
    hinges are refused with EPP_LIVING_HINGE_NOT_SUPPORTED;
  * mass per part from the EPP density rule (core density from materials.yaml + the denser moulded skin layer);
  * every EPP part runs through the existing moulding analysis (moulding.tooling.part_report: parting, draft, bead-foam wall,
    fill guns, shrink, tooling), and every made part through the DFM feasibility of its process; the derived draft-corrected copy
    is produced only by the moulding module's own mechanism when the design option asks for it, and is recorded, never applied
    to the design geometry.
Booleans: one tool at a time, each verified by volume (components_cf._cut_checked); tools are offset by small amounts so no two
touching parts share coplanar faces (OCC's intersect is unreliable on them). Frame: X aft, Y span (root at min Y), Z up, mm.
RULE CHECKED ONLY: not a structural analysis, not a mould / tool design and not an airworthiness certification.
"""
from __future__ import annotations

import math
from types import SimpleNamespace

import cadquery as cq
import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.geometry import box as sbox

from . import geom
from .components import FACE_AXES, Placement, _cable_axes
from .components_cf import _bb_overlap
from .model import DesignResult, Feature, Finding, GenerationError, GenPart
from .print_wing import STATION_STEP_MM, _spar_axis

OFFSET_MM = 0.05          # tools of parts that will touch other parts are this much larger: no coplanar faces between neighbours
MAX_LISTED = 3            # moulding findings of one kind listed per part on the design (the moulding report has them all)
SCAN_STEP_MM = 5.0        # spacing of the sections used for the wall checks along the spar
LIFTING = ("wing", "horizontal_tail", "vertical_tail", "control_surface")
SECTION_OF = {"wing": "wing", "horizontal_tail": "horizontal_tail", "vertical_tail": "vertical_tail", "control_surface": "control_surface",
              "fuselage": "fuselage"}


# ------------------------------------------------------------------ rules
def pick_epp_rules(rs):
    if rs.epp is None:
        raise GenerationError("EPP_RULES_MISSING", f"Rule set {rs.ruleset_id} has no epp.yaml, so the EPP moulded method cannot run.",
                              "Add config/rules/epp.yaml (shipped with DroneCAD) through the rule approval flow.")
    E = rs.epp
    tube = next((r for r in rs.structure.spar_rules if r.rule_id == E.spar.spar_rule_id), None)
    if tube is None or tube.spar_type != "tube":
        raise GenerationError("RULE_MISSING", f"epp.yaml names spar rule {E.spar.spar_rule_id}, which is not a tube spar rule in this rule set.",
                              "Fix spar.spar_rule_id in epp.yaml.")
    return SimpleNamespace(E=E, shell=E.shell, spar=E.spar, pk=E.pockets, fit=E.fittings, cs=E.control_surfaces, bom=E.manufacturing_bom,
                           tube=tube, core_mat=rs.material(E.shell.material), tube_mat=rs.material(tube.material),
                           cover_mat=rs.material(E.pockets.cover_material), fit_mat=rs.material(E.fittings.material))


def epp_mass(shape, R) -> tuple[float, str]:
    """EPP density rule: core density (materials.yaml) for the volume minus the moulded skin layer, the skin density for
    skin thickness x outer area. Estimate only."""
    V, A = vol(shape), area(shape)
    ts = R.shell.moulded_skin_thickness_mm
    v_skin = min(V, A * ts)
    m = R.core_mat
    kg = ((V - v_skin) * m.density_kg_m3 + v_skin * R.shell.moulded_skin_density_kg_m3) * 1e-9 * (1 + m.mass_allowance_pct / 100.0)
    note = (f"{(V - v_skin) / 1000:.2f} cm3 core x {m.density_kg_m3:g} kg/m3 ({m.rule_id}) + {A / 100:.1f} cm2 moulded skin x {ts:g} mm "
            f"x {R.shell.moulded_skin_density_kg_m3:g} kg/m3 ({R.shell.rule_id})")
    return kg, note


def _solid_mass(shape, mat, what: str) -> tuple[float, str]:
    v = vol(shape)
    return v * 1e-9 * mat.density_kg_m3 * (1 + mat.mass_allowance_pct / 100.0), f"{v / 1000:.2f} cm3 x {mat.density_kg_m3:g} kg/m3 ({mat.rule_id}, {what})"


def _one_solid(shape, what: str, code: str = "EPP_BOOLEAN_FAILED"):
    """The single solid of a boolean result. Slivers below 1 mm3 are numerical noise; a second real piece is never dropped."""
    sols = sorted((s for s in shape.Solids() if vol(s) > 1.0), key=lambda q: -vol(q))
    if not sols:
        raise GenerationError(code, f"The CAD kernel produced no solid for the {what}.", "Check the upload is one closed solid; report the file if it is.")
    if len(sols) > 1:
        raise GenerationError("EPP_PART_SPLIT", f"The {what} falls apart into {len(sols)} pieces ({', '.join(f'{vol(q):.0f}' for q in sols[:4])} mm3).",
                              "Move the pocket, channel or hinge line so it leaves a continuous foam bridge.")
    s = sols[0]
    if not s.isValid():
        raise GenerationError(code, f"The {what} is not a valid solid after the boolean.", "Report the file; try a slightly different parting or section.")
    return s


def vol(shape, eps: float = 1e-6) -> float:
    """Volume by ADAPTIVE Gauss integration. Shape.Volume() (fixed order) is off by up to ~10 % on B-spline faces of imported STEP
    solids, enough to make a correct boolean look wrong; every EPP volume check and mass uses this instead."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    if not shape.Solids():
        return 0.0
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, p, eps, True)
    return abs(p.Mass())


def area(shape) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    p = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape.wrapped, p, 1e-6, True)
    return abs(p.Mass())


def _cut_checked(shape, make_tool, what: str):
    """Cut ONE tool from `shape`, verified by volume (removed == intersection, adaptive volumes). Returns (new_shape, removed_mm3), or
    (shape, 0) when the tool does not touch it. Retries once with the tool grown by 0.02 mm (moves coincident faces), else fails loudly."""
    for grow in (0.0, 0.02):
        tool = make_tool(grow)
        v_int = vol(shape.intersect(tool))
        if v_int <= 1e-3:
            return shape, 0.0
        v0 = vol(shape)
        new = shape.cut(tool)
        v1 = vol(new)
        if new.isValid() and v1 > 0 and abs((v0 - v1) - v_int) <= max(0.5, 0.005 * v_int) and geom.bbox_inside(geom.exact_bbox(new), geom.exact_bbox(shape)):
            return new, v0 - v1
    raise GenerationError("EPP_CUT_FAILED", f"Cutting {what} failed (the CAD kernel returned an inconsistent result: volume {v0:.1f} -> {v1:.1f} mm3, "
                          f"expected -{v_int:.1f} mm3).", "Move the component or hinge line slightly and regenerate; report it if it persists.")


def _cut(part: GenPart, make_tool, what: str) -> float:
    new, removed = _cut_checked(part.shape, make_tool, what)
    if removed > 0:
        part.shape = _one_solid(new, f"{part.name} after {what}")
    return removed


def _box(x0, x1, y0, y1, z0, z1):
    return geom.box_at(float(x0), float(x1), float(y0), float(y1), float(z0), float(z1))


def _cyl_between(a, b, r: float):
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    L = float(np.linalg.norm(d))
    return cq.Solid.makeCylinder(float(r), L, cq.Vector(*map(float, a)), cq.Vector(*map(float, d / L)))


def _section(mesh, y: float, y0: float, y1: float) -> Polygon:
    return geom.slice_polygon(mesh, min(max(float(y), y0 + 0.05), y1 - 0.05))


# ------------------------------------------------------------------ shells
def _chord_split(mesh, ys):
    split = []
    for y in ys:
        pts = np.array(geom.slice_polygon(mesh, y).exterior.coords)
        le = pts[pts[:, 0].argmin()]
        te = pts[pts[:, 0] >= pts[:, 0].max() - 0.5].mean(axis=0)
        split.append({"y_mm": round(float(y), 2), "le_xz_mm": [round(float(v), 3) for v in le], "te_xz_mm": [round(float(v), 3) for v in te]})
    return split


CAMBER_POINTS = 24        # points along the mid-thickness line of a station (cosine spacing: dense at the leading edge)


def _parting_line(sec: Polygon, s: dict, kind: str) -> list[tuple[float, float]]:
    """(x, z) points of the parting line of one station, continued 25 mm ahead of the LE and behind the TE.
    chord_plane: the straight LE-TE chord line. mid_thickness: the line half-way between the upper and lower surface (it passes
    through the spar axis, which the structure rule puts at mid-thickness, so the channel is split evenly between the shells)."""
    (lx, lz), (tx, tz) = s["le_xz_mm"], s["te_xz_mm"]
    k = (tz - lz) / (tx - lx) if tx != lx else 0.0
    pts = [(lx - 25.0, lz - 25.0 * k), (lx, lz)]
    if kind == "mid_thickness":
        for u in (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, CAMBER_POINTS + 2)[1:-1])):
            x = lx + float(u) * (tx - lx)
            q = geom.z_range_at_x(sec, x)
            pts.append((x, (q[0] + q[1]) / 2 if q else lz + k * (x - lx)))
    pts += [(tx, tz), (tx + 25.0, tz + 25.0 * k)]
    return pts


def _upper_tool(mesh, split, y0: float, y1: float, kind: str = "chord_plane"):
    """Ruled solid ABOVE the parting line of every station, reaching 2 mm past root and tip (no coplanar end faces)."""
    ztop = float(mesh.bounds[1][2]) + 20.0
    st = [(y0 - 2.0, split[0])] + [(s["y_mm"], s) for s in split] + [(y1 + 2.0, split[-1])]
    st = [st[0]] + [q for q in st[1:-1] if y0 + 0.5 < q[0] < y1 - 0.5] + [st[-1]]
    wires = []
    for y, s in st:
        line = _parting_line(geom.slice_polygon(mesh, min(max(s["y_mm"], y0 + 0.05), y1 - 0.05)), s, kind)
        s.setdefault("parting_xz_mm", [[round(float(a), 3), round(float(b), 3)] for a, b in line[1:-1]])
        pts = line + [(line[-1][0], ztop), (line[0][0], ztop)]
        wires.append(cq.Wire.makePolygon([cq.Vector(float(x), float(y), float(z)) for x, z in pts], close=True))
    t = cq.Solid.makeLoft(wires, True)
    if not t.isValid() or t.Volume() <= 0:
        raise GenerationError("EPP_PARTING_FAILED", "The chord-plane parting tool could not be built.", "Check the section shape near the root and tip.")
    return t


def _fuselage_shells(solid, mesh, R):
    """Hollow fuselage section (wall = fuselage_wall_mm) split on the vertical centre plane into left / right shells."""
    import trimesh
    t = R.shell.fuselage_wall_mm
    sg = solid.rotate((0, 0, 0), (0, 0, 1), 90)                # barrel along +Y for slicing (as the print generator does)
    mg = mesh.copy()
    mg.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 0, 1]))
    g0, g1 = float(mg.bounds[0][1]), float(mg.bounds[1][1])
    n = max(2, int(math.ceil((g1 - g0) / STATION_STEP_MM)) + 1)
    ys = [float(y) for y in np.linspace(g0, g1, n)]
    inner = [(y, geom.inset(geom.slice_polygon(mg, y), t, "fuselage wall", y)) for y in ys]
    inner = [(g0 - 1.0, inner[0][1])] + inner[1:-1] + [(g1 + 1.0, inner[-1][1])]      # open ends, no coplanar end faces
    cav = geom.loft_polygons(inner, 160)
    hollow = _one_solid(sg.cut(cav), "hollow fuselage shell").rotate((0, 0, 0), (0, 0, 1), -90)
    yc = float((mesh.bounds[0][1] + mesh.bounds[1][1]) / 2)
    lo, hi = mesh.bounds[0] - 10, mesh.bounds[1] + 10
    left = _one_solid(hollow.intersect(_box(lo[0], hi[0], lo[1], yc, lo[2], hi[2])), "left fuselage shell")
    right = _one_solid(hollow.intersect(_box(lo[0], hi[0], yc, hi[1], lo[2], hi[2])), "right fuselage shell")
    return left, right, yc, vol(hollow), vol(solid)


# ------------------------------------------------------------------ main entry
def build_epp_design(solid, mesh, rs, base_no: str, part_class: str = "wing", components=None, control_surfaces=None,
                     options: dict | None = None) -> DesignResult:
    """solid / mesh: the confirmed, normalised upload (aircraft frame, mm). options: {volume_per_month, draft_fix}.
    components / control_surfaces: same formats as the other methods. Returns a DesignResult (parts, findings, notes, summary)."""
    o = dict(options or {})
    R = pick_epp_rules(rs)
    cs_specs = None
    if control_surfaces:
        if part_class == "fuselage":
            raise GenerationError("COS_WING_ONLY", "Control surfaces are generated on lifting surfaces only.", "Use a wing or tail upload.")
        if R.cs.hinge_type == "living":
            raise GenerationError("EPP_LIVING_HINGE_NOT_SUPPORTED", f"The EPP control-surface rule {R.cs.rule_id} asks for a living hinge, which the "
                                  "EPP moulded generator does not build yet.", "Set control_surfaces.hinge_type to 'tape' in epp.yaml, or build the "
                                  "living hinge in CAD and upload it. The strain of a planned EPP living hinge can be checked on the Checks page "
                                  "(POST /api/remaining/living-hinge/check, process 'epp').")
        from .control_surface import CSSpec
        cs_specs = CSSpec.parse(control_surfaces, mesh)
    placements = []
    if components:
        if part_class == "fuselage":
            raise GenerationError("COMPONENTS_WING_ONLY", "Push-fit component pockets are generated in lifting surfaces only for now.",
                                  "Install components in a wing or tail design.")
        placements = Placement.parse(components)
    findings: list[Finding] = []
    notes: list[str] = []
    parts: list[GenPart] = []
    info: dict = {"rules": R}
    if part_class == "fuselage":
        _fuselage(solid, mesh, rs, R, base_no, parts, findings, notes, info)
    elif part_class in LIFTING:
        _lifting(solid, mesh, rs, R, base_no, parts, findings, notes, info)
        if placements:
            findings += _pockets(solid, mesh, rs, R, base_no, parts, info, placements, SECTION_OF[part_class])
        if cs_specs:
            findings += _control_surfaces(solid, mesh, rs, R, base_no, parts, info, cs_specs)
    else:
        raise GenerationError("UNSUPPORTED_PART_CLASS", f"The EPP moulded method builds wings, tails, control surfaces and fuselage sections; this part is '{part_class}'.",
                              "Components are installed into a wing or tail; upload the section they go in.")
    # --- mass (EPP density rule for foam, material density for plastic and the tube, rule mass for purchased components)
    for p in parts:
        if p.mass_kg is not None:
            continue
        if p.material_id == R.core_mat.id:
            p.mass_kg, p.mass_note = epp_mass(p.shape, R)
        else:
            p.mass_kg, p.mass_note = _solid_mass(p.shape, rs.material(p.material_id), "purchased part" if p.process == "purchased" else "solid plastic part")
    # --- BOM: make / buy, process family, DFM process
    bom = []
    for p in parts:
        fam, dproc = _family(p, R)
        bom.append({"part_no": p.part_no, "make_buy": "buy" if p.process == "purchased" else "make", "process_family": fam, "dfm_process": dproc,
                    "rule_id": R.bom.rule_id})
    info["bom"] = bom
    # --- checks: moulding per EPP part, DFM per made part, EPP rule checks, interference, mass budget
    vpm = float(o.get("volume_per_month") or (rs.techniques.selection.default_volume_per_month_count if rs.techniques else 1000))
    mreports = _moulding(parts, rs, R, info, vpm, bool(o.get("draft_fix")), findings, part_class)
    findings += _dfm(parts, rs, bom)
    from dronecad.validate.epp_checks import run_epp_checks
    findings += run_epp_checks(parts, rs, R, info, part_class)
    made = sum(p.mass_kg * p.qty for p in parts if p.process != "purchased")
    bought = sum(p.mass_kg * p.qty for p in parts if p.process == "purchased")
    counts = {s: sum(1 for f in findings if f.status == s) for s in ("PASS", "WARN", "FAIL")}
    summary = {"kind": "epp_moulded", "method": "epp_moulded", "technique_id": "epp_moulded", "printer_id": None,
               "material_id": f"{R.core_mat.id} / {R.fit_mat.id} / {R.tube_mat.id}", "segments": 1, "cuts_y_mm": [], "infill_pct": None,
               "printed_mass_kg": made, "made_mass_kg": made, "purchased_mass_kg": bought, "panel_mass_kg": made + bought, "plates": 0,
               "findings": counts, "section": "fuselage" if part_class == "fuselage" else ("wing" if part_class == "wing" else part_class),
               "mirror_factor": 1 if part_class == "fuselage" else 2, "parts_count": len(parts),
               "shells": info["shells"], "parting": info["parting"], "spar": info.get("spar"), "spar_axis_mm": info.get("axis"),
               "moulding": mreports, "bom": bom, "volume_per_month": vpm,
               "ruled": {"shell": R.shell.rule_id, "spar": R.spar.rule_id, "pockets": R.pk.rule_id, "fittings": R.fit.rule_id,
                         "control_surfaces": R.cs.rule_id, "bom": R.bom.rule_id}}
    if placements:
        summary["components"] = info["components"]
    if cs_specs:
        by_no = {p.part_no: p for p in parts}
        for c in info["control_surfaces"]:
            c["mass_g"] = round(sum(by_no[n].mass_kg * by_no[n].qty for n in c["parts"] if n in by_no) * 1000, 2)
        summary["control_surfaces"] = info["control_surfaces"]
    notes = notes + ["Rule checks only: not a structural analysis, not a mould or tool design, not an airworthiness certification. "
                     "Bead fusion quality, steam-chest design, cooling and real tooling are not modelled."]
    return DesignResult(parts=parts, findings=findings, notes=notes, summary=summary, plates=[], extra={"moulding": mreports})


def _family(p: GenPart, R) -> tuple[str, str | None]:
    if p.kind == "component" or p.kind == "fastener":
        return "purchased", None
    if p.kind == "spar_tube":
        return "purchased", R.bom.tube_dfm_process
    if p.material_id == R.core_mat.id:
        return "foam_moulded", R.bom.shell_dfm_process
    return "injection_moulded", R.bom.fitting_dfm_process


# ------------------------------------------------------------------ lifting surfaces
def _lifting(solid, mesh, rs, R, base_no, parts, findings, notes, info):
    S, SP = R.shell, R.spar
    y0, y1 = float(mesh.bounds[0][1]), float(mesh.bounds[1][1])
    span = y1 - y0
    n_st = max(2, int(math.ceil(span / STATION_STEP_MM)) + 1)
    ys = [float(y) for y in np.linspace(y0, y1, n_st)]
    split = _chord_split(mesh, ys)
    tool = _upper_tool(mesh, split, y0, y1, S.lifting_surface_parting)
    V = vol(solid)
    upper = _one_solid(solid.intersect(tool), "upper shell", "EPP_PARTING_FAILED")
    lower = _one_solid(solid.cut(tool), "lower shell", "EPP_PARTING_FAILED")
    dv = abs(vol(upper) + vol(lower) - V)
    if dv > max(1.0, 1e-3 * V):
        raise GenerationError("EPP_PARTING_FAILED", f"Splitting the solid on the parting surface lost {dv:.1f} mm3 of {V:.0f} mm3.",
                              "Check the upload is one closed solid with a clean leading and trailing edge.")
    shu = GenPart(f"{base_no}-SHU", "Upper EPP shell", "foam_shell", upper, R.core_mat.id, "foam", material_rule_id=R.core_mat.rule_id,
                  features=[Feature("epp_shell", S.rule_id, S.version, {"half": "upper", "parting": S.lifting_surface_parting, "pull": "+Z",
                                                                         "moulded_skin_mm": S.moulded_skin_thickness_mm})])
    shl = GenPart(f"{base_no}-SHL", "Lower EPP shell", "foam_shell", lower, R.core_mat.id, "foam", material_rule_id=R.core_mat.rule_id,
                  features=[Feature("epp_shell", S.rule_id, S.version, {"half": "lower", "parting": S.lifting_surface_parting, "pull": "-Z",
                                                                         "moulded_skin_mm": S.moulded_skin_thickness_mm})])
    for p in (shu, shl):
        p.features.append(Feature("parting_plane", S.rule_id, S.version, {"kind": S.lifting_surface_parting, "stations": len(split)}))
    parts += [shu, shl]
    thick = 0.0                                                   # thickest section of the surface (fusion / cooling check)
    for s in split:
        sec = geom.slice_polygon(mesh, s["y_mm"])
        for x in np.linspace(s["le_xz_mm"][0] + 1, s["te_xz_mm"][0] - 1, 41):
            q = geom.z_range_at_x(sec, float(x))
            if q:
                thick = max(thick, float(q[1] - q[0]))
    info.update({"shells": [shu.part_no, shl.part_no], "parting": {"kind": S.lifting_surface_parting, "rule_id": S.rule_id, "split": split,
                                                                   "volume_check_mm3": round(dv, 3)},
                 "max_section_thickness_mm": round(thick, 2), "y0": y0, "y1": y1, "mesh": mesh})
    notes.append(f"Two moulded EPP shells ({R.core_mat.id}) split on the {S.lifting_surface_parting.replace('_', ' ')} surface of {len(split)} stations ({S.rule_id}); upper shell pulls +Z, "
                 f"lower shell -Z. The outer mould line is the uploaded geometry; the upload itself is unchanged.")

    # --- spar channel and tube (EPP-SPR-001 -> structure tube rule)
    T = R.tube
    rt = T.outer_diameter_mm / 2
    rc = rt + SP.channel_radial_clearance_mm
    axis = _spar_axis(mesh, y0, y1, T.location_pct_chord)
    y_ok, y_fail = None, None
    for y in list(np.arange(y0 + 0.05, y1 - 0.05, SCAN_STEP_MM)) + [y1 - 0.05]:
        x, _, z = axis.at(float(y))
        if _section(mesh, y, y0, y1).buffer(-SP.channel_min_wall_mm).contains(geom.circle(x, z, rc)):
            y_ok = float(y)
        else:
            y_fail = float(y)
            break
    if y_ok is None:
        raise GenerationError("SPAR_DOES_NOT_FIT", f"The {T.outer_diameter_mm:g} mm spar tube ({T.rule_id}) in a {2 * rc:.2f} mm channel with "
                              f"{SP.channel_min_wall_mm:g} mm of foam above and below ({SP.rule_id}) does not fit at the root.",
                              "Use a smaller tube, a thicker section, or reduce channel_min_wall_mm in epp.yaml.")
    y_ch = min(y1 - SP.tip_closure_mm, y_ok)
    a_root, a_end = axis.at(y0 - 1.0), axis.at(y_ch)
    for p in (shu, shl):
        _cut(p, lambda g: _cyl_between(a_root, a_end, rc + g), f"the spar channel from {p.part_no}")
        p.features.append(Feature("spar_channel", SP.rule_id, SP.version, {"diameter_mm": round(2 * rc, 3), "tube_diameter_mm": T.outer_diameter_mm,
                                                                         "radial_clearance_mm": SP.channel_radial_clearance_mm, "end_y_mm": round(y_ch, 2),
                                                                         "closed_at_tip": True, "retention": SP.retention, "tube_rule": T.rule_id},
                                  [round(float(v), 2) for v in axis.at((y0 + y_ch) / 2)]))
    y_tube = y_ch - SP.axial_clearance_mm
    t0, t1 = axis.at(y0), axis.at(y_tube)
    tube = _cyl_between(t0, t1, rt).cut(_cyl_between(t0 - (t1 - t0) * 0.01, t1 + (t1 - t0) * 0.01, rt - T.wall_thickness_mm))
    L = float(np.linalg.norm(t1 - t0))
    parts.append(GenPart(f"{base_no}-SPAR", f"Spar tube {T.outer_diameter_mm:g} x {T.wall_thickness_mm:g} x {L:.0f} mm", "spar_tube", tube, R.tube_mat.id,
                         "purchased", standard=True, material_rule_id=R.tube_mat.rule_id,
                         features=[Feature("spar_tube", T.rule_id, T.version, {"length_mm": round(L, 2), "outer_diameter_mm": T.outer_diameter_mm}),
                                   Feature("spar_tube_end", SP.rule_id, SP.version, {"end_y_mm": round(y_tube, 2), "tip_y_mm": round(y1, 2),
                                                                                     "limited_by": "tip closure" if y_ch >= y1 - SP.tip_closure_mm - 1e-6 else "channel wall"})]))
    short = y1 - y_tube
    if y_fail is not None and y_ch < y1 - SP.tip_closure_mm - 1e-6:
        findings.append(Finding("epp.spar_length", "WARN", f"The spar tube stops at y={y_tube:.0f} mm, {short:.0f} mm short of the tip: outboard of y={y_fail:.0f} mm the "
                                f"section leaves less than {SP.channel_min_wall_mm:g} mm of foam above or below a {2 * rc:.2f} mm channel ({SP.rule_id}).",
                                SP.rule_id, SP.version, f"{base_no}-SPAR", [round(float(v), 1) for v in axis.at(y_fail)],
                                "Accept the shorter tube (outboard foam unreinforced), use a smaller tube there, or thicken the outer sections."))
    else:
        findings.append(Finding("epp.spar_length", "PASS", f"The spar tube runs from the root to y={y_tube:.0f} mm; the channel is closed {SP.tip_closure_mm:g} mm "
                                f"inside the tip so the tube cannot slide out ({SP.rule_id}).", SP.rule_id, SP.version, f"{base_no}-SPAR"))
    info["spar"] = {"tube_rule": T.rule_id, "rule_id": SP.rule_id, "tube_diameter_mm": T.outer_diameter_mm, "channel_diameter_mm": round(2 * rc, 3),
                    "radial_clearance_mm": SP.channel_radial_clearance_mm, "channel_end_y_mm": round(y_ch, 2), "tube_end_y_mm": round(y_tube, 2),
                    "tube_length_mm": round(L, 2), "retention": SP.retention}
    info["axis"] = [axis.p0.tolist(), axis.p1.tolist()]
    info["axis_obj"], info["rc"] = axis, rc
    if SP.retention == "snap":
        findings.append(Finding("epp.spar_retention", "WARN", "Spar retention 'snap' is recorded but snap features are not generated in the shells; "
                                "design them with the tool maker.", SP.rule_id, SP.version, shu.part_no))

    # --- plastic root fitting (tube socket) moulded into the shells
    F = R.fit
    ro = rc + F.wall_mm
    for y in (y0, y0 + F.length_mm):
        x, _, z = axis.at(y)
        if not _section(mesh, y, y0, y1).buffer(-S.min_wall_mm).contains(geom.circle(x, z, ro)):
            raise GenerationError("EPP_FITTING_DOES_NOT_FIT", f"The {2 * ro:.1f} mm root fitting ({F.rule_id}) leaves less than the {S.min_wall_mm:g} mm "
                                  f"minimum foam wall ({S.rule_id}) at y={y:.0f} mm.", "Reduce the fitting wall, use a smaller tube or a thicker root section.")
    f0, f1 = axis.at(y0), axis.at(y0 + F.length_mm)
    fit = _cyl_between(f0, f1, ro).cut(_cyl_between(f0 - (f1 - f0) * 0.01, f1 + (f1 - f0) * 0.01, rc))
    fp0, fp1 = axis.at(y0 - 1.0), axis.at(y0 + F.length_mm + OFFSET_MM)
    for p in (shu, shl):
        _cut(p, lambda g: _cyl_between(fp0, fp1, ro + OFFSET_MM + g), f"the root fitting pocket from {p.part_no}")
        p.features.append(Feature("fitting_pocket", F.rule_id, F.version, {"diameter_mm": round(2 * (ro + OFFSET_MM), 3), "depth_mm": F.length_mm},
                                  [round(float(v), 2) for v in f0]))
    parts.append(GenPart(f"{base_no}-RFT", "Root fitting (tube socket)", "root_fitting", _one_solid(fit, "root fitting"), R.fit_mat.id, "print",
                         material_rule_id=R.fit_mat.rule_id,
                         features=[Feature("root_fitting", F.rule_id, F.version, {"inner_diameter_mm": round(2 * rc, 3), "outer_diameter_mm": round(2 * ro, 3),
                                                                                  "length_mm": F.length_mm, "volume_process": "injection_moulded"},
                                           [round(float(v), 2) for v in f0])]))


# ------------------------------------------------------------------ fuselage sections
def _fuselage(solid, mesh, rs, R, base_no, parts, findings, notes, info):
    S = R.shell
    left, right, yc, vh, v0 = _fuselage_shells(solid, mesh, R)
    dv = abs(vol(left) + vol(right) - vh)
    if dv > max(1.0, 1e-3 * vh):
        raise GenerationError("EPP_PARTING_FAILED", f"Splitting the fuselage shell on the centre plane lost {dv:.1f} mm3.", "Check the upload is one closed solid.")
    for no, name, shp, half in ((f"{base_no}-SHP", "Left (port) EPP shell", left, "left"), (f"{base_no}-SHS", "Right (starboard) EPP shell", right, "right")):
        parts.append(GenPart(no, name, "foam_shell", shp, R.core_mat.id, "foam", material_rule_id=R.core_mat.rule_id,
                             features=[Feature("epp_shell", S.rule_id, S.version, {"half": half, "parting": S.fuselage_parting, "pull": "-Y" if half == "left" else "+Y",
                                                                                   "wall_mm": S.fuselage_wall_mm, "moulded_skin_mm": S.moulded_skin_thickness_mm}),
                                       Feature("parting_plane", S.rule_id, S.version, {"kind": "vertical_centre", "y_mm": round(yc, 3)})]))
    info.update({"shells": [f"{base_no}-SHP", f"{base_no}-SHS"], "parting": {"kind": "vertical_centre", "rule_id": S.rule_id, "y_mm": round(yc, 3),
                                                                             "volume_check_mm3": round(dv, 3)},
                 "max_section_thickness_mm": S.fuselage_wall_mm, "mesh": mesh, "hollow_volume_mm3": vh, "source_volume_mm3": v0})
    notes.append(f"Fuselage section as two moulded EPP shells ({R.core_mat.id}, {S.fuselage_wall_mm:g} mm wall, {S.rule_id}) split on the vertical "
                 f"centre plane y={yc:.1f} mm; open at both ends for the neighbouring sections. The upload itself is unchanged.")


# ------------------------------------------------------------------ push-fit pockets
def _pockets(solid, mesh, rs, R, base_no, parts, info, placements, section):
    S, PK, SP = R.shell, R.pk, R.spar
    y0, y1 = info["y0"], info["y1"]
    axis, rc = info["axis_obj"], info["rc"]
    zlo_all = float(mesh.bounds[0][2]) - 5.0
    shells = [p for p in parts if p.kind == "foam_shell"]
    F: list[Finding] = []
    summary: list[dict] = []
    taken: list[tuple] = []
    counters: dict[str, int] = {}
    fit = PK.fit_allowance_mm
    for pl in placements:
        try:
            comp = rs.component(pl.component_id)
        except KeyError:
            raise GenerationError("COMPONENT_UNKNOWN", f"No component '{pl.component_id}' in the rule set.",
                                  f"Known components: {', '.join(sorted(rs.components)) or 'none'}. Add one under config/rules/components.")
        if section not in comp.installable_in_sections:
            raise GenerationError("COMPONENT_NOT_FOR_SECTION", f"'{comp.id}' is not installable in a {section.replace('_', ' ')} "
                                  f"(allowed: {', '.join(comp.installable_in_sections)}).", "Choose another component or update installable_in_sections in its rule file.")
        if comp.mounting_pattern.face != "-z":
            raise GenerationError("COMPONENT_MOUNT_FACE", f"'{comp.id}' mounts on face {comp.mounting_pattern.face}; EPP pockets open on the lower shell ('-z') only.",
                                  "Change mounting_pattern.face in the rule file, or install this component differently.")
        if getattr(pl, "retention", "screws") == "snap":
            raise GenerationError("SNAP_FIT_PRINT_ONLY", f"'{pl.label or comp.id}': snap-fit hatch covers (JNT-SNP-001) are generated for printed wings only; "
                                  f"EPP covers are retained by {PK.cover_retention} ({PK.rule_id}).", "Use retention 'screws' or 'auto' (both mean the EPP cover rule here).")
        n = counters[comp.id] = counters.get(comp.id, 0) + 1
        tag = f"{comp.component_type[:3].upper()}{n:02d}"
        label = pl.label or f"{comp.display_name} {n}"
        d = comp.dimensions
        Lx, Wy, Hz = (d.width_mm, d.length_mm, d.height_mm) if pl.rotate_90 else (d.length_mm, d.width_mm, d.height_mm)
        yc = y0 + pl.span_frac * (y1 - y0)
        poly = _section(mesh, yc, y0, y1)
        bx0, _, bx1, _ = poly.bounds
        xc = bx0 + pl.chord_frac * (bx1 - bx0)
        zr = geom.z_range_at_x(poly, xc)
        if zr is None:
            raise GenerationError("COMPONENT_OUTSIDE", f"'{label}': chord fraction {pl.chord_frac:g} at span {yc:.0f} mm is outside the section.",
                                  "Pick a chord fraction nearer the middle of the chord.")
        # the component sits on its cover: highest point of the outer lower surface under the footprint + cover thickness + clearance
        zs = []
        for yy in np.linspace(yc - Wy / 2 - abs(fit), yc + Wy / 2 + abs(fit), 5):
            sec = _section(mesh, yy, y0, y1)
            for xx in np.linspace(xc - Lx / 2 - abs(fit), xc + Lx / 2 + abs(fit), 7):
                q = geom.z_range_at_x(sec, float(xx))
                if q is None:
                    raise GenerationError("COMPONENT_OUTSIDE", f"'{label}': the pocket at span {yy:.0f} mm, chord x {xx:.0f} mm is outside the section.",
                                          "Pick a chord fraction nearer the middle of the chord.")
                zs.append(q[0])
        z_cover = max(zs) + PK.cover_thickness_mm
        zc = z_cover + PK.cover_clearance_mm + fit + Hz / 2           # pocket floor = cover top + cover clearance
        c = np.array([xc, yc, zc])
        body = (c - [Lx / 2, Wy / 2, Hz / 2], c + [Lx / 2, Wy / 2, Hz / 2])
        pocket = (body[0] - fit, body[1] + fit)                      # push-fit pocket: body + fit allowance per side (EPP-PKT-001)
        zones = []
        for zn in comp.keep_out.zones or []:
            lo, hi = np.array(zn.min_mm, float), np.array(zn.max_mm, float)
            if pl.rotate_90:
                lo, hi = np.array([lo[1], lo[0], lo[2]]), np.array([hi[1], hi[0], hi[2]])
            zones.append((zn.name, c + lo - PK.keep_out_clearance_mm, c + hi + PK.keep_out_clearance_mm))
        env = (np.minimum.reduce([pocket[0]] + [z[1] for z in zones]), np.maximum.reduce([pocket[1]] + [z[2] for z in zones]))
        size = env[1] - env[0]
        if env[0][1] < y0 + S.min_wall_mm or env[1][1] > y1 - S.min_wall_mm:
            raise GenerationError("COMPONENT_OUTSIDE", f"'{label}': the {size[1]:.1f} mm long pocket at span {yc:.0f} mm leaves less than the {S.min_wall_mm:g} mm "
                                  f"minimum foam wall to the root or tip ({S.rule_id}).", "Move it inboard / outboard with span_frac.")
        # --- minimum foam wall above and beside the pocket (below it is the access column closed by the cover)
        for yy in (env[0][1], yc, env[1][1]):
            sec = _section(mesh, yy, y0, y1)
            top = min((geom.z_range_at_x(sec, float(xx)) or (0.0, -1e9))[1] for xx in np.linspace(env[0][0], env[1][0], 9))
            sides_ok = all(sec.contains(geom.circle(px, pz, 0.01)) for px in (env[0][0] - S.min_wall_mm, env[1][0] + S.min_wall_mm)
                           for pz in (env[0][2], env[1][2]))
            if top - env[1][2] < S.min_wall_mm or not sides_ok:
                raise GenerationError("COMPONENT_DOES_NOT_FIT",
                                      f"'{label}' ({comp.id}, {comp.rule_id}) needs a {size[0]:.1f} x {size[1]:.1f} x {size[2]:.1f} mm push-fit pocket (body + {fit:g} mm fit "
                                      f"per side, {PK.rule_id}) on a {PK.cover_thickness_mm:g} mm cover with {S.min_wall_mm:g} mm of foam above and beside it ({S.rule_id}); "
                                      f"at span {yy:.0f} mm, chord x {xc:.0f} mm only {max(0.0, top - env[1][2]):.1f} mm of foam is left above it.",
                                      "Move it toward the root (thicker section), change chord_frac, rotate it 90 degrees, or use a smaller component.")
        # --- spar channel and root fitting: foam of at least channel_min_wall_mm between them and the pocket
        keep = rc + SP.channel_min_wall_mm
        for yy in np.linspace(env[0][1], env[1][1], 5):
            sx, _, sz = axis.at(float(yy))
            dx = max(env[0][0] - sx, 0.0, sx - env[1][0])
            dz = max(env[0][2] - sz, 0.0, sz - env[1][2])
            if (dx * dx + dz * dz) ** 0.5 < keep + (R.fit.wall_mm if yy < y0 + R.fit.length_mm else 0.0):
                raise GenerationError("COMPONENT_HITS_SPAR", f"'{label}' pocket comes within {(dx * dx + dz * dz) ** 0.5:.1f} mm of the spar axis at y={yy:.0f} mm "
                                      f"(needs {keep:.1f} mm: {rc:.2f} mm channel + {SP.channel_min_wall_mm:g} mm foam, {SP.rule_id}).",
                                      f"Move it aft of the spar (chord_frac above about {(sx + keep + size[0] / 2 - bx0) / (bx1 - bx0):.2f}) or forward of it.")
        for e in taken:
            if all(env[0][i] < e[1][i] + S.min_wall_mm and env[1][i] > e[0][i] - S.min_wall_mm for i in range(3)):
                raise GenerationError("COMPONENTS_COLLIDE", f"'{label}' pocket is closer than {S.min_wall_mm:g} mm to another installed component's pocket.",
                                      "Change span_frac or chord_frac of one of them.")
        taken.append(env)
        # --- cable channel from the connector exit to the root (checked before any CAD)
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
        r_ch = (ce.cable_diameter_mm + PK.cable_channel_extra_mm) / 2
        for yy in list(np.arange(y0, ey, 10.0)) + [ey]:
            sx, _, sz = axis.at(float(yy))
            dd = ((sx - ex) ** 2 + (sz - ez) ** 2) ** 0.5
            if dd < rc + r_ch + SP.channel_min_wall_mm + (R.fit.wall_mm if yy < y0 + R.fit.length_mm else 0.0):
                raise GenerationError("COMPONENT_CABLE_HITS_SPAR", f"'{label}': the straight cable channel toward the root would come within {dd:.1f} mm of the spar "
                                      f"axis at y={yy:.0f} mm.", "Move the component forward or aft of the spar with chord_frac so its cable line clears the spar.")
            if not _section(mesh, yy, y0, y1).buffer(-SP.channel_min_wall_mm).contains(geom.circle(ex, ez, r_ch)):
                raise GenerationError("COMPONENT_CABLE_OUTSIDE", f"'{label}': the {2 * r_ch:.1f} mm cable channel at x {ex:.0f}, z {ez:.1f} mm would leave less than "
                                      f"{SP.channel_min_wall_mm:g} mm of foam near y={yy:.0f} mm.", "Move the component (chord_frac nearer the thickest part of the section).")
        # --- cover plate: outer face = the outer mould line, inner face flat at the highest outer point + cover thickness
        cc = PK.cover_clearance_mm
        cover = _one_solid(solid.intersect(_box(pocket[0][0] + cc, pocket[1][0] - cc, pocket[0][1] + cc, pocket[1][1] - cc, zlo_all, z_cover)), f"cover for {label}")
        # --- cut: body pocket, keep-out zones, access column, cable channel; each tool alone, volume-checked, from every shell it reaches
        tools = [("push-fit pocket", lambda g: _box(pocket[0][0] - g, pocket[1][0] + g, pocket[0][1] - g, pocket[1][1] + g, pocket[0][2] - g, pocket[1][2] + g)),
                 ("access column", lambda g: _box(pocket[0][0] - g, pocket[1][0] + g, pocket[0][1] - g, pocket[1][1] + g, zlo_all, pocket[0][2] + 0.5 + g))]
        for nm, lo, hi in zones:
            tools.append((f"keep-out zone {nm}", lambda g, lo=lo, hi=hi: _box(lo[0] - g, hi[0] + g, lo[1] - g, hi[1] + g, lo[2] - g, hi[2] + g)))
        tools.append(("cable channel", lambda g: geom.cylinder_y(ex, ez, y0 - 1.0, ey + g, r_ch + g)))
        hosts = []
        for sh in shells:
            removed, by_tool = 0.0, {}
            for nm, mk in tools:
                tb = mk(0.0).BoundingBox()
                if not _bb_overlap(sh.shape.BoundingBox(), (tb.xmin, tb.ymin, tb.zmin), (tb.xmax, tb.ymax, tb.zmax)):
                    continue
                by_tool[nm] = _cut(sh, mk, f"the {nm} for '{label}' from {sh.part_no}")
                removed += by_tool[nm]
            if removed > 0:
                hosts.append(sh.part_no)
                sh.features.append(Feature("push_fit_pocket", PK.rule_id, PK.version,
                                           {"component": comp.id, "label": label, "pocket_mm": [round(float(v), 3) for v in pocket[1] - pocket[0]],
                                            "body_mm": [Lx, Wy, Hz], "fit_allowance_mm": fit, "keep_out_zones": [z[0] for z in zones],
                                            "keep_out_clearance_mm": PK.keep_out_clearance_mm, "removed_mm3": round(removed, 1)},
                                           [round(float(v), 2) for v in c]))
            if by_tool.get("cable channel", 0.0) > 0:
                sh.features.append(Feature("cable_channel", PK.rule_id, PK.version, {"diameter_mm": round(2 * r_ch, 2), "cable_diameter_mm": ce.cable_diameter_mm, "for": label},
                                           [round(float(ex), 2), round(float((y0 + ey) / 2), 2), round(float(ez), 2)]))
        if f"{base_no}-SHL" not in hosts:
            raise GenerationError("COMPONENT_NO_HATCH", f"'{label}': the access column did not open the lower shell.", "Move the component so it sits over the lower shell.")
        cov = GenPart(f"{base_no}-HCH{tag}", f"Access cover for {label}", "hatch_cover", cover, R.cover_mat.id, "print", material_rule_id=R.cover_mat.rule_id,
                      features=[Feature("pocket_cover", PK.rule_id, PK.version, {"for": label, "min_thickness_mm": PK.cover_thickness_mm, "clearance_mm": cc,
                                                                                "retention": PK.cover_retention, "outer_face": "outer mould line",
                                                                                "volume_process": "injection_moulded"},
                                        [round(float(xc), 2), round(float(yc), 2), round(float(z_cover), 2)])])
        parts.append(cov)
        bshape = _box(*[v for pair in zip(body[0], body[1]) for v in pair])
        parts.append(GenPart(f"{base_no}-{tag}", f"{label} ({comp.display_name})", "component", bshape, "component", "purchased", standard=True,
                             features=[Feature("component", comp.rule_id, comp.version, {"component": comp.id, "mass_g": comp.mass_g, "fit": "push_fit",
                                                                                         "mount_holes_used": False,
                                                                                         "orientation": "length along X" if not pl.rotate_90 else "length along Y"},
                                               [round(float(xc), 2), round(float(yc), 2), round(float(zc), 2)])],
                             mass_kg=comp.mass_g / 1000.0, mass_note=f"Mass from component rule {comp.rule_id}", material_rule_id=comp.rule_id,
                             notes=[f"Push-fit into its pocket ({PK.rule_id}); no mounting screws in foam."]))
        F.append(Finding("epp.pocket", "PASS", f"'{label}' ({comp.id}) in a {size[0]:.1f} x {size[1]:.1f} x {size[2]:.1f} mm push-fit pocket (body + {fit:g} mm per side, "
                         f"keep-out zones + {PK.keep_out_clearance_mm:g} mm, {PK.rule_id}) with at least {S.min_wall_mm:g} mm of foam around it ({S.rule_id}), "
                         f"cut from {', '.join(hosts)}; {2 * r_ch:.1f} mm cable channel to the root; cover {cov.part_no} ({PK.cover_retention}). No screws: the "
                         f"component's mounting holes are not used in foam.", PK.rule_id, PK.version, cov.part_no, [round(float(v), 1) for v in c]))
        arm = None
        if comp.keep_out.zones:
            arm = [round(float(v), 2) for v in (zones[0][1] + zones[0][2]) / 2]
        summary.append({"component_id": comp.id, "type": comp.component_type, "arm_point_mm": arm, "label": label, "part_no": f"{base_no}-{tag}", "segment": 1,
                        "span_mm": round(yc, 1), "chord_x_mm": round(float(xc), 1), "mass_g": comp.mass_g, "rule_id": comp.rule_id,
                        "envelope_mm": [[round(float(v), 2) for v in env[0]], [round(float(v), 2) for v in env[1]]],
                        "pocket_mm": [[round(float(v), 3) for v in pocket[0]], [round(float(v), 3) for v in pocket[1]]],
                        "body_mm": [[round(float(v), 3) for v in body[0]], [round(float(v), 3) for v in body[1]]],
                        "fit_allowance_mm": fit, "channel_xy_mm": [round(float(ex), 2), round(float(ey), 2)], "span_frac": pl.span_frac,
                        "chord_frac": pl.chord_frac, "rotate_90": pl.rotate_90, "retention": PK.cover_retention, "cover": cov.part_no})
    info["components"] = summary
    return F


# ------------------------------------------------------------------ control surfaces (tape hinge)
def _control_surfaces(solid, mesh, rs, R, base_no, parts, info, specs):
    from .control_surface import _front_line
    CS, SP = R.cs, R.spar
    y0, y1 = info["y0"], info["y1"]
    axis, rc = info["axis_obj"], info["rc"]
    zlo, zhi = float(mesh.bounds[0][2]) - 5, float(mesh.bounds[1][2]) + 5
    gap = CS.hinge_gap_mm
    F: list[Finding] = []
    out: list[dict] = []
    shells = [p for p in parts if p.kind == "foam_shell"]
    for i_, a_ in enumerate(specs):
        for b_ in specs[i_ + 1:]:
            if Polygon(a_.polygon).buffer(gap + 1.0).intersects(Polygon(b_.polygon)):
                raise GenerationError("COS_OVERLAP", f"'{a_.name}' and '{b_.name}' overlap or are closer than the {gap:g} mm hinge gap.", "Keep control surfaces apart.")
    for ci, sp in enumerate(specs, 1):
        no = f"{base_no}-CS{ci:02d}"
        poly = Polygon(sp.polygon)                                   # (span y, aft x)
        ya, yb, xa, xb, dev = _front_line(poly)
        if dev > 1.5:
            raise GenerationError("COS_HINGE_NOT_STRAIGHT", f"'{sp.name}': the hinge line deviates {dev:.1f} mm from a straight line.", "Redraw the front edge as one straight segment.")
        if ya < y0 - 0.5 or yb > y1 + 0.5:
            raise GenerationError("COS_OUTSIDE_WING", f"'{sp.name}' extends past the root or tip ({y0:.0f}..{y1:.0f} mm).", "Redraw it inside the span.")
        guard = poly.buffer(gap + SP.channel_min_wall_mm, join_style=2)
        for y in np.linspace(max(ya, y0), min(yb, y1), 7):
            sx, _, sz = axis.at(float(y))
            if guard.intersects(geom.circle(float(y), float(sx), rc)):
                raise GenerationError("COS_HITS_SPAR", f"'{sp.name}': the hinge cut comes within {SP.channel_min_wall_mm:g} mm of the spar channel at span {y:.0f} mm ({SP.rule_id}).",
                                      "Move the hinge line further aft (a larger chord fraction).")
        for c in info.get("components") or []:
            ex0, ey0, _, ex1, ey1, _ = [v for p in c["envelope_mm"] for v in p]
            if guard.intersects(sbox(ey0, ex0, ey1, ex1)):
                raise GenerationError("COS_HITS_COMPONENT", f"'{sp.name}' overlaps the pocket of '{c['label']}'.", "Move the control surface or the component.")
            cx, cy = c["channel_xy_mm"]
            if cy > ya and LineString([(cy, cx), (y0, cx)]).intersects(guard):
                raise GenerationError("COS_CUTS_CABLE", f"'{sp.name}' would sever the cable channel of '{c['label']}'.", "Move the component or the control surface.")
        cut_poly = poly.buffer(gap, join_style=2)
        pts_cut = [(float(x), float(y)) for y, x in list(cut_poly.exterior.coords)[:-1]]
        pts_cs = [(float(x), float(y)) for y, x in list(poly.exterior.coords)[:-1]]

        def prism(pts, g, z0=zlo, z1=zhi):
            w = cq.Wire.makePolygon([cq.Vector(x, y, z0 - g) for x, y in pts], close=True)
            return cq.Solid.extrudeLinear(cq.Face.makeFromWires(w), cq.Vector(0, 0, z1 - z0 + 2 * g))
        cs_shape = _one_solid(solid.intersect(prism(pts_cs, 0.0)), f"control surface '{sp.name}'")
        hosts = []
        for sh in shells:
            if _cut(sh, lambda g: prism(pts_cut, g), f"the control surface '{sp.name}' from {sh.part_no}") > 0:
                hosts.append(sh.part_no)
                sh.features.append(Feature("hinge_cut", CS.rule_id, CS.version, {"for": sp.name, "gap_mm": gap, "hinge_type": CS.hinge_type},
                                           [round((xa + xb) / 2, 2), round((ya + yb) / 2, 2), 0.0]))
        if not hosts:
            raise GenerationError("COS_OUTSIDE_WING", f"'{sp.name}' does not overlap the wing shells.", "Redraw it on the wing.")
        zt = []
        for y in (ya, yb):
            q = geom.z_range_at_x(_section(mesh, y, y0, y1), xa if y == ya else xb)
            zt.append(q[1] if q else 0.0)
        parts.append(GenPart(no, f"Control surface '{sp.name}' (EPP)", "control_surface", cs_shape, R.core_mat.id, "foam", material_rule_id=R.core_mat.rule_id,
                             features=[Feature("epp_control_surface", CS.rule_id, CS.version, {"name": sp.name, "hinge_type": CS.hinge_type, "gap_mm": gap}),
                                       Feature("tape_hinge", CS.rule_id, CS.version, {"tape_width_mm": CS.tape_width_mm, "side": "upper surface",
                                                                                     "hinge_line_mm": [[round(xa, 2), round(ya, 2), round(zt[0], 2)], [round(xb, 2), round(yb, 2), round(zt[1], 2)]]},
                                               [round((xa + xb) / 2, 2), round((ya + yb) / 2, 2), round(sum(zt) / 2, 2)])]))
        F.append(Finding("epp.control_surface", "PASS", f"'{sp.name}' cut from {', '.join(hosts)} along a straight hinge line (x {xa:.0f} -> {xb:.0f} mm, span {ya:.0f}..{yb:.0f} mm) "
                         f"with a {gap:g} mm gap and a {CS.tape_width_mm:g} mm tape hinge on the upper surface ({CS.rule_id}); clear of the spar channel and pockets.",
                         CS.rule_id, CS.version, no))
        F.append(Finding("epp.control_surface_motion", "WARN", f"'{sp.name}': deflection clearance and the servo linkage / control horn are not generated or checked for "
                         "tape-hinged EPP surfaces.", CS.rule_id, CS.version, no, None, "Check the throw on the first article; add the horn in CAD or with the print method."))
        out.append({"name": sp.name, "part_no": no, "parts": [no], "span_mm": [round(ya, 2), round(yb, 2)], "hinge_line_x_mm": [round(xa, 2), round(xb, 2)],
                    "nose_radius_mm": 0.0, "gap_mm": gap, "hinges": 0, "pin": f"tape {CS.tape_width_mm:g} mm", "deflection_checked_deg": 0, "segment": 1,
                    "polygon_mm": [list(p) for p in sp.polygon], "hinge_type": CS.hinge_type})
    info["control_surfaces"] = out
    return F


# ------------------------------------------------------------------ moulding and DFM on the generated parts
def _moulding(parts, rs, R, info, vpm: float, draft_fix: bool, findings: list, part_class: str) -> dict:
    """Run the existing moulding analysis (moulding.tooling.part_report) on every EPP part; findings keep their MLD-* / DFM-* rule
    ids. The derived draft-corrected copy is only requested from the moulding module when draft_fix is set, and only recorded."""
    from dronecad.moulding import MouldingError
    from dronecad.moulding.tooling import part_report
    from .orientation import tessellate
    if rs.moulding is None:
        findings.append(Finding("mould.rules", "WARN", f"Rule set {rs.ruleset_id} has no moulding.yaml: the EPP shells were not run through the moulding checks.",
                                R.shell.rule_id, R.shell.version, None, None, "Add config/rules/moulding.yaml through the rule approval flow."))
        return {}
    out = {}
    pull = "y" if part_class == "fuselage" else "z"
    for p in parts:
        if p.material_id != R.core_mat.id:
            continue
        m = tessellate(p.shape, 0.1)
        try:
            rep, _ = part_report(m, part_no=p.part_no, name=p.name, family="foam", material_id=p.material_id, rs=rs, pull=pull,
                                 volume_per_month=vpm, qty=1, draft_fix=draft_fix)
        except MouldingError as e:
            findings.append(Finding("mould.report", "WARN", f"{p.part_no}: the moulding analysis could not run ({e.code}: {e.message}).", R.shell.rule_id, R.shell.version,
                                    p.part_no, None, e.hint))
            continue
        groups: dict[tuple, list] = {}
        for f in rep["findings"]:
            groups.setdefault((f["check"], f["status"]), []).append(f)
        for (chk, st), fs in groups.items():                       # many small regions of one kind: the 3 largest + one summary line
            for f in fs[:MAX_LISTED]:
                findings.append(Finding(chk, st, f"{p.part_no}: {f['message']}", f.get("rule_id"), f.get("rule_version"), p.part_no, f.get("location_mm"),
                                        f.get("suggested_fix") or ""))
            if len(fs) > MAX_LISTED:
                findings.append(Finding(chk, st, f"{p.part_no}: ... and {len(fs) - MAX_LISTED} more '{chk}' items of the same kind (full list in the Moulding tab "
                                        "and moulding report).", fs[0].get("rule_id"), fs[0].get("rule_version"), p.part_no, None, fs[0].get("suggested_fix") or ""))
        foam = rep.get("foam") or {}
        rec = {"pull": rep["pull"]["axis"], "parting_planar": rep["parting"].get("planar"), "parting_length_mm": rep["parting"].get("length_mm"),
               "min_draft_deg": rep["draft"]["min_draft_deg"], "required_draft_deg": rep["draft"]["required_deg"], "draft_rule": rep["draft"]["rule_id"],
               "deficient_area_mm2": rep["draft"]["deficient_area_mm2"], "undercut_area_mm2": rep["undercut_area_mm2"],
               "fill_guns": len(foam.get("fill_guns") or []), "foam": {k: v for k, v in foam.items() if k != "fill_guns"},
               "shrink": rep.get("shrink"), "tooling": {k: rep["tooling"].get(k) for k in ("status", "cavities_total", "tools_needed", "mould_size_mm", "notes") if k in rep["tooling"]},
               "findings": {s: sum(1 for f in rep["findings"] if f["status"] == s) for s in ("PASS", "WARN", "FAIL")}}
        if draft_fix:
            dc = rep.get("draft_correction") or {"status": "not_offered"}
            rec["draft_correction"] = dc
            p.features.append(Feature("draft_correction", rs.moulding.draft_correction.rule_id, rs.moulding.draft_correction.version,
                                      {"status": dc.get("status", "derived"), "code": dc.get("code"), "applied_to_design": False,
                                       "note": "derived copy only (moulding module); the design geometry is unchanged"}))
        p.features.append(Feature("moulding_check", rs.moulding.foam.rule_id, rs.moulding.foam.version, {"pull": rec["pull"], "fill_guns": rec["fill_guns"]}))
        out[p.part_no] = rec
    return out


def _dfm(parts, rs, bom) -> list[Finding]:
    """DFM feasibility of each made part against the DFM process of its BOM line (dfm_processes.yaml); findings keep DFM-PRC-* ids."""
    if rs.dfm is None:
        return [Finding("dfm.rules", "WARN", f"Rule set {rs.ruleset_id} has no dfm_processes.yaml: no DFM feasibility for the EPP parts.", None, None)]
    from dronecad.dfm.geometry import analyse
    from dronecad.dfm.plan import PartIn, feasibility
    from .orientation import tessellate
    procs = {p.id: p for p in rs.dfm.processes}
    out = []
    by = {b["part_no"]: b for b in bom}
    for p in parts:
        b = by[p.part_no]
        if b["make_buy"] != "make" or not b["dfm_process"] or b["dfm_process"] not in procs:
            continue
        proc = procs[b["dfm_process"]]
        g = analyse(tessellate(p.shape, 0.1), "auto", [proc.min_draft_deg] if proc.min_draft_deg > 0 else []).to_dict()
        st, fs, _ = feasibility(PartIn(p.part_no, p.name, p.qty, p.material_id, False, g, p.shape.Volume() / 1000, None, p.kind), proc)
        for f in fs:
            out.append(Finding(f["check"], f["status"], f"{p.part_no} ({proc.id}): {f['message']}", f["rule_id"], f["rule_version"], p.part_no, f.get("location_mm"),
                               f.get("suggested_fix") or ""))
    return out
