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

from dronecad import progress
from . import geom
from .components import FACE_AXES, Placement, _cable_axes
from .components_cf import _bb_overlap
from .model import DesignResult, Feature, Finding, GenJoint, GenerationError, GenPart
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
                           lnk=E.control_linkage, rjt=E.root_joint, key=E.locating_keys, ph=E.plastic_hinge,
                           tube=tube, core_mat=rs.material(E.shell.material), tube_mat=rs.material(tube.material),
                           cover_mat=rs.material(E.pockets.cover_material), fit_mat=rs.material(E.fittings.material),
                           horn_mat=rs.material(E.control_linkage.horn_material))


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
                     options: dict | None = None, wingtip=None) -> DesignResult:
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
        placements = Placement.parse(components)
    findings: list[Finding] = []
    notes: list[str] = []
    parts: list[GenPart] = []
    info: dict = {"rules": R, "round_nose": o.get("round_nose", True) is not False, "wing_solid": solid}
    # measured split of the EPP build (seconds on the demo wing; pockets, control surfaces and the tip are rough): progress.Phases
    ph = progress.Phases({"shells": 10, "pockets": 10 if placements and (part_class in LIFTING or part_class == "fuselage") else 0, "cs": 15 if cs_specs and part_class in LIFTING else 0,
                          "tip": 17 if wingtip is not None and part_class in LIFTING else 0, "keys": 11, "moulding": 24, "dfm": 33, "checks": 14})
    ph.next("shells", "Moulded shells and spar channel")
    if part_class == "fuselage":
        _fuselage(solid, mesh, rs, R, base_no, parts, findings, notes, info)
        if placements:
            ph.next("pockets", "Placing components in the cavity")
            findings += _fuselage_components(mesh, rs, R, base_no, parts, info, placements, notes)
    elif part_class in LIFTING:
        _lifting(solid, mesh, rs, R, base_no, parts, findings, notes, info)
        if placements:
            ph.next("pockets", "Component pockets")
            findings += _pockets(solid, mesh, rs, R, base_no, parts, info, placements, SECTION_OF[part_class])
        if cs_specs:
            ph.next("cs", "Control surfaces")
            findings += _control_surfaces(solid, mesh, rs, R, base_no, parts, info, cs_specs)
        if wingtip is not None:                   # generated tip moulded with the outer shells (winglets.yaml WGL-MFG-001), before the keys
            from . import wingtip as wt
            ph.next("tip", "Adding the wingtip")
            if wingtip.make == "print":           # the tip printed on its own and bonded into a socket in the shells (WGL-MFG-002)
                tf, tsum, tip = wt.integrate_printed_tip(parts, mesh, rs, info, wingtip, base_no, "epp_moulded", part_class,
                                                         tuple(o.get("supports_accepted") or ()))
            else:
                tf, tsum, tip = wt.integrate_epp(parts, mesh, rs, R, info, wingtip, part_class)
            findings += tf
            info["wingtip"], info["wingtip_extra"] = tsum, tip
            notes.append(f"Wingtip: {tsum['label']}, {tsum['reason']}. {wt.NOT_ANALYSIS}")
    else:
        raise GenerationError("UNSUPPORTED_PART_CLASS", f"The EPP moulded method builds wings, tails, control surfaces and fuselage sections; this part is '{part_class}'.",
                              "Components are installed into a wing or tail; upload the section they go in.")
    # --- moulded locating keys on the parting faces (EPP-KEY-001), after every other cut so they keep clear of them
    ph.next("keys", "Locating keys on the parting faces")
    findings += _locating_keys(parts, R, info, part_class, notes)
    _epp_joints(parts, R, info)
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
        if p.kind == "wingtip" and p.process == "print":     # printed tip (WGL-MFG-002): its own printed BOM line
            fam, dproc = "printed", info.get("wingtip_dfm_process")
        bom.append({"part_no": p.part_no, "make_buy": "buy" if p.process == "purchased" else "make", "process_family": fam, "dfm_process": dproc,
                    "rule_id": R.bom.rule_id})
    info["bom"] = bom
    # --- checks: moulding per EPP part, DFM per made part, EPP rule checks, interference, mass budget
    vpm = float(o.get("volume_per_month") or (rs.techniques.selection.default_volume_per_month_count if rs.techniques else 1000))
    ph.next("moulding", "Moulding checks per part")
    mreports = _moulding(parts, rs, R, info, vpm, bool(o.get("draft_fix")), findings, part_class)
    ph.next("dfm", "Manufacturability checks")
    findings += _dfm(parts, rs, bom)
    ph.next("checks", "EPP rule checks")
    from dronecad.validate.epp_checks import run_epp_checks
    findings += run_epp_checks(parts, rs, R, info, part_class)
    ph.done()
    made = sum(p.mass_kg * p.qty for p in parts if p.process != "purchased")
    bought = sum(p.mass_kg * p.qty for p in parts if p.process == "purchased")
    counts = {s: sum(1 for f in findings if f.status == s) for s in ("PASS", "WARN", "FAIL")}
    summary = {"kind": "epp_moulded", "method": "epp_moulded", "technique_id": "epp_moulded", "printer_id": None,
               "material_id": f"{R.core_mat.id} / {R.fit_mat.id} / {R.tube_mat.id}", "segments": 1, "cuts_y_mm": [], "infill_pct": None,
               "printed_mass_kg": made, "made_mass_kg": made, "purchased_mass_kg": bought, "panel_mass_kg": made + bought, "plates": 0,
               "findings": counts, "section": "fuselage" if part_class == "fuselage" else ("wing" if part_class == "wing" else part_class),
               "mirror_factor": 1 if part_class == "fuselage" else 2, "parts_count": len(parts),
               "shells": info["shells"], "parting": info["parting"], "spar": info.get("spar"), "spar_axis_mm": info.get("axis"),
               "moulding": mreports, "bom": bom, "volume_per_month": vpm, "locating_keys": info.get("locating_keys"),
               "ruled": {"shell": R.shell.rule_id, "spar": R.spar.rule_id, "pockets": R.pk.rule_id, "fittings": R.fit.rule_id,
                         "control_surfaces": R.cs.rule_id, "bom": R.bom.rule_id,
                         "control_linkage": R.lnk.rule_id, "root_joint": R.rjt.rule_id,
                         "locating_keys": R.key.rule_id if R.key is not None else None}}
    if placements:
        summary["components"] = info["components"]
    if info.get("wingtip"):
        summary["wingtip"] = info["wingtip"]
    if cs_specs:
        by_no = {p.part_no: p for p in parts}
        for c in info["control_surfaces"]:
            c["mass_g"] = round(sum(by_no[n].mass_kg * by_no[n].qty for n in c["parts"] if n in by_no) * 1000, 2)
        summary["control_surfaces"] = info["control_surfaces"]
    notes = notes + ["Rule checks only: not a structural analysis, not a mould or tool design, not an airworthiness certification. "
                     "Bead fusion quality, steam-chest design, cooling and real tooling are not modelled."]
    extra = {"moulding": mreports}
    if info.get("wingtip_extra"):
        extra["wingtip"] = info["wingtip_extra"]
    return DesignResult(parts=parts, findings=findings, notes=notes, summary=summary, plates=[], extra=extra)


def _family(p: GenPart, R) -> tuple[str, str | None]:
    if p.kind == "component" or p.kind == "fastener" or (p.process == "purchased" and p.kind != "spar_tube"):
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
    elif SP.retention == "friction_fit" and SP.channel_radial_clearance_mm > 0:
        findings.append(Finding("epp.spar_retention", "WARN", f"Spar retention 'friction_fit' is recorded but the channel has {SP.channel_radial_clearance_mm:g} mm "
                                "radial clearance, so nothing grips the tube.", SP.rule_id, SP.version, shu.part_no, None,
                                "Set channel_radial_clearance_mm to 0 (or a crush value agreed with the moulder) or use retention 'bond'."))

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
    # --- wing-root joint (EPP-RJT-001): anti-rotation keys on the fitting, in the parting plane first (each shell forms half a slot)
    RJ = R.rjt
    a_ = (f1 - f0) / np.linalg.norm(f1 - f0)
    u_ = np.cross(a_, [0.0, 0.0, 1.0]); u_ /= np.linalg.norm(u_)                # chordwise, in the parting plane
    w_ = np.cross(u_, a_)                                                          # up
    kdirs = {0: [], 2: [("aft", u_), ("fore", -u_)], 4: [("aft", u_), ("fore", -u_), ("up", w_), ("down", -w_)]}[RJ.anti_rotation_keys_count]
    def keyed_outline(y):                                     # fitting circle + key rectangles in the section plane (x, z)
        x_, _, z_ = axis.at(y)
        sh_ = geom.circle(x_, z_, ro)
        for _, d in kdirs:
            ex = np.array([d[0], d[2]]) / (np.linalg.norm([d[0], d[2]]) or 1.0)
            px = np.array([-ex[1], ex[0]])
            c0 = np.array([x_, z_]) + ex * ro
            pts = [c0 - px * RJ.key_width_mm / 2, c0 + px * RJ.key_width_mm / 2, c0 + px * RJ.key_width_mm / 2 + ex * RJ.key_height_mm,
                   c0 - px * RJ.key_width_mm / 2 + ex * RJ.key_height_mm]
            sh_ = sh_.union(Polygon([tuple(q) for q in pts]))
        return sh_
    if kdirs and not all(_section(mesh, y, y0, y1).buffer(-S.min_wall_mm).contains(keyed_outline(y)) for y in (y0, y0 + F.length_mm)):
        findings.append(Finding("epp.root_joint", "WARN", f"The {RJ.anti_rotation_keys_count} anti-rotation keys ({RJ.key_height_mm:g} mm, {RJ.rule_id}) would leave "
                                f"less than the {S.min_wall_mm:g} mm minimum foam wall ({S.rule_id}) at the root: the fitting has no keys and can turn in the foam.",
                                RJ.rule_id, RJ.version, f"{base_no}-RFT", [round(float(v), 2) for v in f0],
                                "Use a thicker root section, a smaller key_height_mm, or bond the fitting with a keyed adhesive joint."))
        kdirs = []

    def key_box(c0, d, length, r_in, r_out, width, grow=0.0):
        mid = np.asarray(c0, float) + a_ * length / 2 + d * (r_in + r_out) / 2
        pl = cq.Plane(origin=cq.Vector(*map(float, mid)), xDir=cq.Vector(*map(float, d)), normal=cq.Vector(*map(float, a_)))
        return cq.Workplane(pl).rect(r_out - r_in + 2 * grow, width + 2 * grow).extrude(length / 2 + grow, both=True).val()
    for _, d in kdirs:
        fit = fit.fuse(key_box(f0, d, F.length_mm, ro - 0.3, ro + RJ.key_height_mm, RJ.key_width_mm))
    Lp = float(np.linalg.norm(fp1 - fp0))
    for p in (shu, shl):
        _cut(p, lambda g: _cyl_between(fp0, fp1, ro + OFFSET_MM + g), f"the root fitting pocket from {p.part_no}")
        p.features.append(Feature("fitting_pocket", F.rule_id, F.version, {"diameter_mm": round(2 * (ro + OFFSET_MM), 3), "depth_mm": F.length_mm},
                                  [round(float(v), 2) for v in f0]))
        for kname, d in kdirs:
            kc = RJ.key_clearance_mm + OFFSET_MM
            if _cut(p, lambda g: key_box(fp0, d, Lp, ro - 0.3, ro + RJ.key_height_mm + kc, RJ.key_width_mm + 2 * kc, g),
                    f"the {kname} root-key slot from {p.part_no}") > 0:
                p.features.append(Feature("root_key_slot", RJ.rule_id, RJ.version, {"side": kname, "width_mm": round(RJ.key_width_mm + 2 * kc, 3),
                                                                                    "height_mm": round(RJ.key_height_mm + kc, 3), "depth_mm": F.length_mm,
                                                                                    "moulded_in": True}, [round(float(v), 2) for v in f0]))
    parts.append(GenPart(f"{base_no}-RFT", "Root fitting (tube socket)", "root_fitting", _one_solid(fit, "root fitting"), R.fit_mat.id, "print",
                         material_rule_id=R.fit_mat.rule_id,
                         features=[Feature("root_fitting", F.rule_id, F.version, {"inner_diameter_mm": round(2 * rc, 3), "outer_diameter_mm": round(2 * ro, 3),
                                                                                  "length_mm": F.length_mm, "volume_process": "injection_moulded"},
                                           [round(float(v), 2) for v in f0]),
                                   Feature("root_joint", RJ.rule_id, RJ.version, {"insert_type": RJ.insert_type, "anti_rotation_keys": len(kdirs),
                                                                                "key_sides": [k for k, _ in kdirs], "key_width_mm": RJ.key_width_mm,
                                                                                "key_height_mm": RJ.key_height_mm, "key_clearance_mm": RJ.key_clearance_mm},
                                           [round(float(v), 2) for v in f0])]))
    how = ("placed in the steam-chest tool before the beads fill (moulded in: the foam forms around it)" if RJ.insert_type == "moulded_in"
           else "bonded into the moulded pocket after moulding")
    if kdirs:
        findings.append(Finding("epp.root_joint", "PASS", f"Root fitting {base_no}-RFT is an insert {how}, with {len(kdirs)} anti-rotation keys "
                                f"({', '.join(k for k, _ in kdirs)}; {RJ.key_width_mm:g} x {RJ.key_height_mm:g} mm, slots +{RJ.key_clearance_mm:g} mm per side) "
                                f"formed by the shell tools ({RJ.rule_id}).", RJ.rule_id, RJ.version, f"{base_no}-RFT", [round(float(v), 2) for v in f0]))
    elif RJ.anti_rotation_keys_count == 0:
        findings.append(Finding("epp.root_joint", "WARN", f"Root fitting {base_no}-RFT is an insert {how} with no anti-rotation keys ({RJ.rule_id}): only the "
                                "bond or the foam grip stops it turning.", RJ.rule_id, RJ.version, f"{base_no}-RFT", [round(float(v), 2) for v in f0],
                                "Set anti_rotation_keys_count to 2 in epp.yaml."))


# ------------------------------------------------------------------ moulded locating keys (EPP-KEY-001)
def _cone(p, n, below: float, above: float, r_part: float, slope: float, grow: float = 0.0):
    """Drafted boss / socket along unit axis n through point p on the parting face: from `below` mm under the face to `above` mm over
    it, radius r_part at the face shrinking by `slope` (tan draft) per mm along n, every surface offset outward by `grow`."""
    p, n = np.asarray(p, float), np.asarray(n, float)
    r0 = r_part + slope * below + grow
    r1 = r_part - slope * above + grow
    base = p - n * below
    return cq.Solid.makeCone(float(r0), float(max(r1, 0.05)), float(below + above), cq.Vector(*map(float, base)), cq.Vector(*map(float, n)))


def _key_candidates(K, info, part_class, mesh):
    """[(station label, [(point on the parting face, axis into the female shell), ...])]: candidates per station, first that fits wins."""
    out = []
    if part_class == "fuselage":
        yc = info["parting"]["y_mm"]
        sec = geom.slice_polygon(mesh, yc)
        x0, _, x1, _ = sec.bounds
        L = x1 - x0 - 2 * K.edge_distance_mm
        n = max(1, int(math.floor(L / K.spacing_mm)) + 1) if L > 0 else 1
        xs = [float(v) for v in (np.linspace(x0 + K.edge_distance_mm, x1 - K.edge_distance_mm, n) if L > 0 and n > 1 else [(x0 + x1) / 2])]
        ax = np.array([0.0, 1.0, 0.0]) if K.male_half_fuselage == "left" else np.array([0.0, -1.0, 0.0])
        w = info["fuselage_wall_mm"]
        for where in ("top", "bottom"):
            for x in xs:
                q = geom.z_range_at_x(sec, x)
                if not q:
                    continue
                z = q[1] - w / 2 if where == "top" else q[0] + w / 2
                out.append((f"x {x:.0f} mm, {where} wall", [(np.array([x, yc, z]), ax)]))
        return out
    y0, y1 = info["y0"], info["y1"]
    L = y1 - y0 - 2 * K.edge_distance_mm
    n = max(1, int(math.floor(L / K.spacing_mm)) + 1) if L > 0 else 1
    ys = [float(v) for v in (np.linspace(y0 + K.edge_distance_mm, y1 - K.edge_distance_mm, n) if L > 0 and n > 1 else [(y0 + y1) / 2])]
    ax = np.array([0.0, 0.0, 1.0]) if K.male_half_lifting == "lower" else np.array([0.0, 0.0, -1.0])
    kind = info["parting"]["kind"]
    for y in ys:
        sec = _section(mesh, y, y0, y1)
        pts = np.array(sec.exterior.coords)
        le = pts[pts[:, 0].argmin()]
        te = pts[pts[:, 0] >= pts[:, 0].max() - 0.5].mean(axis=0)
        cands = []
        for pct in K.chord_positions_pct:
            x = float(le[0] + pct / 100.0 * (te[0] - le[0]))
            q = geom.z_range_at_x(sec, x)
            if not q:
                continue
            z = (q[0] + q[1]) / 2 if kind == "mid_thickness" else float(le[1] + (x - le[0]) * (te[1] - le[1]) / ((te[0] - le[0]) or 1.0))
            cands.append((np.array([x, y, z]), ax))
        out.append((f"span {y:.0f} mm", cands))
    return out


def _locating_keys(parts, R, info, part_class, notes) -> list[Finding]:
    """Male drafted bosses fused to one shell, female sockets (+ clearance) cut in the other, on the parting faces of the two joined
    shells. A key is placed only where its socket grown by the rule wall lies wholly inside the two shells (outer surface, spar channel,
    fitting, pockets, control-surface cuts all kept clear); a station where no candidate fits is reported, never forced."""
    K = R.key
    shells = {p.part_no: p for p in parts if p.kind == "foam_shell"}
    names = info.get("shells") or []
    if len(names) != 2 or any(n not in shells for n in names):
        return []
    if K is None:
        notes.append("No locating keys: epp.yaml has no locating_keys rule (EPP-KEY-001), so the shells are registered by hand on the parting line.")
        return [Finding("epp.locating_keys", "WARN", "The two EPP shells get no moulded locating keys: epp.yaml has no locating_keys rule.", None, None,
                        shells[names[0]].part_no, None, "Add the locating_keys rule (EPP-KEY-001) to epp.yaml through the rule approval flow.")]
    a, b = shells[names[0]], shells[names[1]]
    if part_class == "fuselage":
        male, female = (a, b) if K.male_half_fuselage == "left" else (b, a)             # names: [left (SHP), right (SHS)]
        info["fuselage_wall_mm"] = R.shell.fuselage_wall_mm
    else:
        male, female = (b, a) if K.male_half_lifting == "lower" else (a, b)             # names: [upper (SHU), lower (SHL)]
    slope = math.tan(math.radians(K.draft_deg))
    r = K.male_diameter_mm / 2
    c, w = K.clearance_mm, K.min_wall_around_mm
    F: list[Finding] = []
    placed = []
    for label, cands in _key_candidates(K, info, part_class, info["mesh"]):
        hit = None
        for p, n in cands:
            chk = _cone(p, n, K.embed_mm + w, K.height_mm + c + w, r + c, slope, w)
            v = vol(chk)
            inside = vol(chk.intersect(male.shape)) + vol(chk.intersect(female.shape))
            if inside >= v - max(0.5, 0.003 * v):
                hit = (p, n)
                break
        if hit is None:
            F.append(Finding("epp.locating_key", "WARN", f"No locating key at {label}: a {K.male_diameter_mm:g} mm key ({K.height_mm:g} mm high, +{c:g} mm socket "
                             f"clearance) with {w:g} mm of foam around it does not fit the wall there at any of the chord positions "
                             f"{', '.join(format(x, 'g') + ' %' for x in K.chord_positions_pct)} ({K.rule_id}).", K.rule_id, K.version, female.part_no,
                             [round(float(v), 1) for v in cands[0][0]] if cands else None,
                             "Accept fewer keys, use a smaller key in epp.yaml, or thicken the section there."))
            continue
        p, n = hit
        boss = _cone(p, n, K.embed_mm, K.height_mm, r, slope)
        v0 = vol(male.shape)
        grown = male.shape.fuse(boss)
        added = vol(grown) - v0
        expect = vol(boss) - vol(boss.intersect(male.shape))
        if not grown.isValid() or abs(added - expect) > max(0.5, 0.01 * vol(boss)):
            raise GenerationError("EPP_KEY_FAILED", f"Adding the locating key at {label} to {male.part_no} failed (the CAD kernel added {added:.1f} mm3, expected "
                                  f"{expect:.1f} mm3).", "Move the key positions slightly in epp.yaml (chord_positions_pct); report it if it persists.")
        male.shape = _one_solid(grown, f"{male.name} with its locating keys")
        _cut(female, lambda g: _cone(p, n, 1.0, K.height_mm + c, r + c, slope, g), f"the locating key socket at {label} from {female.part_no}")
        loc = [round(float(v), 2) for v in p]
        male.features.append(Feature("locating_key", K.rule_id, K.version, {"type": "male", "diameter_mm": K.male_diameter_mm, "height_mm": K.height_mm,
                                                                             "draft_deg": K.draft_deg, "embed_mm": K.embed_mm, "mates_with": female.part_no,
                                                                             "axis": [round(float(v), 3) for v in n]}, loc))
        female.features.append(Feature("locating_socket", K.rule_id, K.version, {"type": "female", "diameter_mm": round(K.male_diameter_mm + 2 * c, 3),
                                                                                  "depth_mm": round(K.height_mm + c, 3), "clearance_mm": c, "draft_deg": K.draft_deg,
                                                                                  "mates_with": male.part_no, "axis": [round(float(v), 3) for v in n]}, loc))
        placed.append({"at": label, "location_mm": loc})
    n_ = len(placed)
    info["locating_keys"] = {"rule_id": K.rule_id, "rule_version": K.version, "count": n_, "male_on": male.part_no, "female_on": female.part_no,
                             "diameter_mm": K.male_diameter_mm, "height_mm": K.height_mm, "clearance_mm": c, "draft_deg": K.draft_deg, "keys": placed}
    if n_ < K.min_count:
        F.append(Finding("epp.locating_keys", "FAIL", f"Only {n_} moulded locating key(s) fit between {male.part_no} and {female.part_no}; the rule asks for at least "
                         f"{K.min_count} ({K.rule_id}), so the shells cannot register on the keys alone.", K.rule_id, K.version, female.part_no, None,
                         "Use a smaller key or a smaller min_wall_around_mm in epp.yaml, thicken the section, or register the shells in a fixture."))
    else:
        F.append(Finding("epp.locating_keys", "PASS", f"{n_} moulded locating keys: {K.male_diameter_mm:g} mm drafted bosses ({K.draft_deg:g} deg, {K.height_mm:g} mm high) on "
                         f"{male.part_no} in sockets +{c:g} mm in {female.part_no}, each with at least {w:g} mm of foam around it ({K.rule_id}).",
                         K.rule_id, K.version, female.part_no))
    notes.append(f"Moulded locating keys ({K.rule_id}): {n_} male bosses on {male.part_no} register in sockets in {female.part_no} before the shells are joined; "
                 "generated features of the shells, the outer mould line is unchanged.")
    return F


def _epp_joints(parts, R, info) -> None:
    """Explicit joint list (generate/model.py GenJoint) of the EPP part set, from what this generator made."""
    by = {p.part_no: p for p in parts}
    names = [n for n in (info.get("shells") or []) if n in by]
    feats = lambda p, k: [f for f in p.features if f.kind == k]          # noqa: E731
    if len(names) == 2:
        prm = {"parting": info["parting"]["kind"]}
        if info.get("locating_keys"):
            lk = info["locating_keys"]
            prm["locating_keys"] = {"count": lk["count"], "rule_id": lk["rule_id"], "male_on": lk["male_on"], "female_on": lk["female_on"]}
        by[names[1]].joints.append(GenJoint("shell_parting", names[0], names[1], R.shell.rule_id, R.shell.version, params=prm))
    spar = next((p for p in parts if p.kind == "spar_tube"), None)
    rft = next((p for p in parts if p.kind == "root_fitting"), None)
    for n in names:
        if spar is not None and feats(by[n], "spar_channel"):
            spar.joints.append(GenJoint("spar_in_part", n, spar.part_no, R.spar.rule_id, R.spar.version, params={"retention": R.spar.retention}))
        if rft is not None and feats(by[n], "fitting_pocket"):
            rft.joints.append(GenJoint("root_fitting_socket", n, rft.part_no, R.rjt.rule_id, R.rjt.version,
                                       params={"insert_type": R.rjt.insert_type, "fitting_rule_id": R.fit.rule_id}))
    if rft is not None and spar is not None:
        spar.joints.append(GenJoint("tube_in_fitting", rft.part_no, spar.part_no, R.fit.rule_id, R.fit.version))
    for p in parts:
        if p.kind == "hatch_cover":
            label = next((f.params.get("for") for f in feats(p, "pocket_cover")), None)
            host = next((n for n in names if n.endswith("-SHL")), names[-1] if names else None)
            if host:
                p.joints.append(GenJoint("pocket_cover", host, p.part_no, R.pk.rule_id, R.pk.version, params={"for": label, "retention": R.pk.cover_retention}))
        elif p.kind == "component":
            label = next((f.params.get("label") for f in feats(p, "component")), None)
            hosts = [n for n in names if any(f.params.get("component") == next((g.params.get("component") for g in feats(p, "component")), None)
                                             for f in feats(by[n], "push_fit_pocket"))]
            for h in hosts:
                p.joints.append(GenJoint("component_in_pocket", h, p.part_no, R.pk.rule_id, R.pk.version, params={"fit": "push_fit", "label": label}))
        elif p.kind == "control_surface":
            nm = next((f.params.get("name") for f in feats(p, "epp_control_surface")), None)
            hosts = [n for n in names if any(f.params.get("for") == nm for f in feats(by[n], "hinge_cut"))]
            up = [n for n in hosts if n.endswith("-SHU")] or hosts[:1]          # the tape is on the upper surface: taped to that shell
            for h in ([] if feats(p, "plastic_hinge") else up):
                p.joints.append(GenJoint("tape_hinge", h, p.part_no, R.cs.rule_id, R.cs.version, params={"tape_width_mm": R.cs.tape_width_mm}, method="tape_hinge"))
        elif p.kind == "hinge_leaf":
            for f_ in feats(p, "plastic_hinge_leaf"):
                for tgt in [f_.params.get("surface")] + list(f_.params.get("pocketed_in") or []):
                    if tgt in by:
                        p.joints.append(GenJoint("plastic_hinge", tgt, p.part_no, f_.rule_id, f_.rule_version, params={"part_id": f_.params.get("part_id"), "sku": f_.params.get("sku")}, method="plastic_hinge"))
        elif p.kind == "control_horn":
            to = next((f.params.get("bonded_to") for f in feats(p, "control_horn")), None)
            if to in by:
                p.joints.append(GenJoint("horn_insert", to, p.part_no, R.lnk.rule_id, R.lnk.version, params={"horn_type": R.lnk.horn_type}))
        elif p.kind == "dowel_pin" and feats(p, "pushrod"):
            horn = f"{p.part_no[:-4]}-HRN"
            if horn in by:
                p.joints.append(GenJoint("pushrod_linkage", horn, p.part_no, feats(p, "pushrod")[0].rule_id, feats(p, "pushrod")[0].rule_version))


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


# ------------------------------------------------------------------ components in the hollow fuselage cavity (place and fit-check only)
def _fuselage_components(mesh, rs, R, base_no, parts, info, placements, notes):
    """Place components inside the hollow EPP fuselage cavity and check they fit. Placement: span_frac = position along the fuselage (0 = nose end of the
    section), chord_frac = position across it (0.5 = centre), the component rests on the cavity floor; its length runs along the fuselage unless rotate_90.
    Rules used: EPP-PKT-001 fit allowance and keep-out clearance, the cavity is the outer surface minus the shell wall (EPP-SHL fuselage_wall_mm).
    NOT generated: any retention (tray, cradle, bulkhead, foam block): no rule for it exists, so a WARN says it is up to the builder."""
    import trimesh
    from shapely.geometry import box as sbox
    S, PK = R.shell, R.pk
    t = S.fuselage_wall_mm
    mg = mesh.copy()
    mg.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 0, 1]))     # barrel along +Y: x_g = -y, y_g = x (aircraft)
    g0, g1 = float(mg.bounds[0][1]), float(mg.bounds[1][1])
    fit = PK.fit_allowance_mm
    F: list[Finding] = []
    summary: list[dict] = []
    taken: list[tuple] = []
    counters: dict[str, int] = {}

    def cavity(y):
        return geom.inset(geom.slice_polygon(mg, y), t, "fuselage wall", y)

    for pl in placements:
        try:
            comp = rs.component(pl.component_id)
        except KeyError:
            raise GenerationError("COMPONENT_UNKNOWN", f"No component '{pl.component_id}' in the rule set.",
                                  f"Known components: {', '.join(sorted(rs.components)) or 'none'}. Add one under config/rules/components.")
        if "fuselage" not in comp.installable_in_sections:
            raise GenerationError("COMPONENT_NOT_FOR_SECTION", f"'{comp.id}' is not installable in a fuselage (allowed: {', '.join(comp.installable_in_sections)}).",
                                  "Choose another component or update installable_in_sections in its rule file.")
        n = counters[comp.id] = counters.get(comp.id, 0) + 1
        tag = f"{comp.component_type[:3].upper()}{n:02d}"
        label = pl.label or f"{comp.display_name} {n}"
        d = comp.dimensions
        Lx, Wy, Hz = (d.width_mm, d.length_mm, d.height_mm) if pl.rotate_90 else (d.length_mm, d.width_mm, d.height_mm)     # x along the fuselage, y across
        xa = g0 + pl.span_frac * (g1 - g0)
        poly = geom.slice_polygon(mg, xa)
        bx0, _, bx1, _ = poly.bounds
        xg = bx0 + pl.chord_frac * (bx1 - bx0)                                             # across (generator x); aircraft y = -xg
        ya = -xg
        ax = max(abs(fit), 0.0)
        floors = []
        for yy in np.linspace(xa - Lx / 2 - ax, xa + Lx / 2 + ax, 5):
            cv = cavity(float(yy))
            for xx in np.linspace(xg - Wy / 2 - ax, xg + Wy / 2 + ax, 5):
                q = geom.z_range_at_x(cv, float(xx))
                if q is None:
                    raise GenerationError("COMPONENT_OUTSIDE", f"'{label}': the footprint at x {yy:.0f} mm, y {-xx:.0f} mm is outside the fuselage cavity.",
                                          "Move it toward the middle of the section (chord_frac nearer 0.5) or along it (span_frac).")
                floors.append(q[0])
        zc = max(floors) + ax + Hz / 2
        c = np.array([xa, ya, zc])
        body = (c - [Lx / 2, Wy / 2, Hz / 2], c + [Lx / 2, Wy / 2, Hz / 2])
        pocket = (body[0] - fit, body[1] + fit)
        zones = []
        for zn in comp.keep_out.zones or []:
            lo, hi = np.array(zn.min_mm, float), np.array(zn.max_mm, float)
            if pl.rotate_90:
                lo, hi = np.array([lo[1], lo[0], lo[2]]), np.array([hi[1], hi[0], hi[2]])
            zones.append((zn.name, c + lo - PK.keep_out_clearance_mm, c + hi + PK.keep_out_clearance_mm))
        env = (np.minimum.reduce([pocket[0]] + [z[1] for z in zones]), np.maximum.reduce([pocket[1]] + [z[2] for z in zones]))
        size = env[1] - env[0]
        short = None
        for yy in np.linspace(env[0][0], env[1][0], 7):
            cv = cavity(float(yy))
            if not cv.buffer(1e-3).contains(sbox(-env[1][1], env[0][2], -env[0][1], env[1][2])):
                short = float(yy)
                break
        if short is not None:
            raise GenerationError("COMPONENT_DOES_NOT_FIT", f"'{label}' ({comp.id}, {comp.rule_id}) needs a {size[0]:.1f} x {size[1]:.1f} x {size[2]:.1f} mm space (body + "
                                  f"{fit:g} mm per side, keep-out zones + {PK.keep_out_clearance_mm:g} mm, {PK.rule_id}) inside the cavity; at x = {short:.0f} mm "
                                  f"it reaches the {t:g} mm shell wall ({S.rule_id}).",
                                  "Move it to a wider part of the section (span_frac), centre it (chord_frac 0.5), rotate it 90 degrees, or use a smaller component.")
        for e in taken:
            m = PK.keep_out_clearance_mm
            if all(env[0][i] < e[1][i] + m and env[1][i] > e[0][i] - m for i in range(3)):
                raise GenerationError("COMPONENTS_COLLIDE", f"'{label}' is closer than {m:g} mm to another installed component.", "Change span_frac or chord_frac of one of them.")
        taken.append(env)
        pn = f"{base_no}-{tag}"
        parts.append(GenPart(pn, f"{label} ({comp.display_name})", "component", _box(*[v for pair in zip(body[0], body[1]) for v in pair]), "component", "purchased",
                             standard=True,
                             features=[Feature("component", comp.rule_id, comp.version, {"component": comp.id, "mass_g": comp.mass_g, "fit": "free_in_cavity",
                                                                                         "mount_holes_used": False, "retention_generated": False,
                                                                                         "orientation": "length along X" if not pl.rotate_90 else "length along Y"},
                                               [round(float(v), 2) for v in c])],
                             mass_kg=comp.mass_g / 1000.0, mass_note=f"Mass from component rule {comp.rule_id}", material_rule_id=comp.rule_id,
                             notes=["Sits in the hollow fuselage cavity; no retention part is generated."]))
        F.append(Finding("epp.fuselage_component", "PASS", f"'{label}' ({comp.id}) fits in the fuselage cavity: {size[0]:.1f} x {size[1]:.1f} x {size[2]:.1f} mm space "
                         f"(body + {fit:g} mm per side, keep-out zones + {PK.keep_out_clearance_mm:g} mm, {PK.rule_id}) inside the {t:g} mm shell wall ({S.rule_id}).",
                         PK.rule_id, PK.version, pn, [round(float(v), 1) for v in c]))
        F.append(Finding("epp.fuselage_retention", "WARN", f"'{label}': how it is held is NOT generated and not checked (no tray, cradle, bulkhead or foam block, and no "
                         "rule for one). It is placed and fit-checked only; its mass and position count in the balance.", None, None, pn,
                         [round(float(v), 1) for v in c], "Hold it with your own tray, strap or foam block, or ask for a retention rule to be added through the rule approval flow."))
        arm = [round(float(v), 2) for v in (zones[0][1] + zones[0][2]) / 2] if zones else None
        summary.append({"component_id": comp.id, "type": comp.component_type, "arm_point_mm": arm, "label": label, "part_no": pn, "segment": 1,
                        "span_mm": round(float(ya), 1), "chord_x_mm": round(float(xa), 1), "mass_g": comp.mass_g, "rule_id": comp.rule_id,
                        "envelope_mm": [[round(float(v), 2) for v in env[0]], [round(float(v), 2) for v in env[1]]],
                        "pocket_mm": [[round(float(v), 3) for v in pocket[0]], [round(float(v), 3) for v in pocket[1]]],
                        "body_mm": [[round(float(v), 3) for v in body[0]], [round(float(v), 3) for v in body[1]]],
                        "fit_allowance_mm": fit, "span_frac": pl.span_frac, "chord_frac": pl.chord_frac, "rotate_90": pl.rotate_90,
                        "retention": "none (not generated)", "cover": None})
    info["components"] = summary
    notes.append(f"{len(summary)} component(s) placed in the hollow EPP fuselage cavity and fit-checked: " + ", ".join(c["label"] for c in summary)
                 + ". No retention is generated.")
    return F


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
        # --- standard access cover (EPP-CVR-001): the smallest standard opening that exposes the pocket and keeps the foam rules
        opening = (float(pocket[0][0]), float(pocket[1][0]), float(pocket[0][1]), float(pocket[1][1]))
        std_cover, cover_reasons = None, []
        from .epp_cover import cover_family_rule, pick_standard_cover
        CR = cover_family_rule(rs)
        if CR is not None:
            pcx, pcy = float(c[0]), float(c[1])
            z_col = float(pocket[0][2])

            def _opening_ok(sx, sy):
                ox0, ox1, oy0, oy1 = pcx - sx / 2, pcx + sx / 2, pcy - sy / 2, pcy + sy / 2
                if oy0 < y0 + S.min_wall_mm or oy1 > y1 - S.min_wall_mm:
                    return f"leaves less than {S.min_wall_mm:g} mm of foam to the root or tip ({S.rule_id})"
                for yy in (oy0, pcy, oy1):
                    sec = _section(mesh, yy, y0, y1)
                    for xx in (ox0, pcx, ox1):
                        q = geom.z_range_at_x(sec, float(xx))
                        if q is None:
                            return "runs outside the wing section"
                        if q[0] > max(zs) + 1e-6:
                            return "the lower surface rises under it, so the cover would be thinner than the rule"
                for yy in (oy0, (oy0 + oy1) / 2, oy1):
                    sx_, _, sz_ = axis.at(float(yy))
                    dx = max(ox0 - sx_, 0.0, sx_ - ox1)
                    dz = max(zlo_all - sz_, 0.0, sz_ - z_col)
                    if (dx * dx + dz * dz) ** 0.5 < keep + (R.fit.wall_mm if yy < y0 + R.fit.length_mm else 0.0):
                        return f"comes within {(dx * dx + dz * dz) ** 0.5:.1f} mm of the spar axis ({SP.rule_id} needs {keep:.1f} mm)"
                for e in taken:
                    if ox0 < e[1][0] + S.min_wall_mm and ox1 > e[0][0] - S.min_wall_mm and oy0 < e[1][1] + S.min_wall_mm and oy1 > e[0][1] - S.min_wall_mm \
                            and zlo_all < e[1][2] and z_col > e[0][2]:
                        return "is closer than the foam wall to another pocket"
                return None

            std_cover, cover_reasons = pick_standard_cover(CR, opening[1] - opening[0], opening[3] - opening[2], _opening_ok)
            if std_cover is not None:
                sx, sy = std_cover["size_mm"]
                opening = (pcx - sx / 2, pcx + sx / 2, pcy - sy / 2, pcy + sy / 2)
                env = (np.minimum(env[0], [opening[0], opening[2], zlo_all]), np.maximum(env[1], [opening[1], opening[3], env[1][2]]))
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
        cover = _one_solid(solid.intersect(_box(opening[0] + cc, opening[1] - cc, opening[2] + cc, opening[3] - cc, zlo_all, z_cover)), f"cover for {label}")
        # --- cut: body pocket, keep-out zones, access column, cable channel; each tool alone, volume-checked, from every shell it reaches
        tools = [("push-fit pocket", lambda g: _box(pocket[0][0] - g, pocket[1][0] + g, pocket[0][1] - g, pocket[1][1] + g, pocket[0][2] - g, pocket[1][2] + g)),
                 ("access column", lambda g: _box(opening[0] - g, opening[1] + g, opening[2] - g, opening[3] + g, zlo_all, pocket[0][2] + 0.5 + g))]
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
                                                                                "volume_process": "injection_moulded",
                                                                                "opening_mm": [round(opening[1] - opening[0], 2), round(opening[3] - opening[2], 2)]},
                                        [round(float(xc), 2), round(float(yc), 2), round(float(z_cover), 2)])])
        if std_cover is not None:
            cov.name = f"Standard access cover {std_cover['name']} for {label}"
            cov.features.append(Feature("standard_cover", CR.rule_id, CR.version, {"size_mm": std_cover["size_mm"], "turned_90": std_cover["turned"],
                                                                                   "pocket_opening_mm": [round(float(pocket[1][0] - pocket[0][0]), 2), round(float(pocket[1][1] - pocket[0][1]), 2)]}))
            F.append(Finding("epp.cover_standard", "PASS", f"'{label}': standard access cover {std_cover['name']} ({CR.rule_id}) used for the "
                             f"{pocket[1][0] - pocket[0][0]:.1f} x {pocket[1][1] - pocket[0][1]:.1f} mm pocket: the smallest standard size that exposes the pocket and keeps "
                             f"the foam rules; the access opening was enlarged to it (generated)."
                             + (f" Smaller standard sizes refused: {'; '.join(cover_reasons)}." if cover_reasons else ""), CR.rule_id, CR.version, cov.part_no,
                             [round(float(xc), 1), round(float(yc), 1), round(float(z_cover), 1)]))
        elif CR is not None:
            F.append(Finding("epp.cover_standard", "WARN", f"'{label}': no standard access cover fits ({CR.rule_id}): " + "; ".join(cover_reasons)
                             + ". The pocket keeps its own cover (one more cover tool).", CR.rule_id, CR.version, cov.part_no,
                             [round(float(xc), 1), round(float(yc), 1), round(float(z_cover), 1)],
                             "Move the component, or add a standard cover size to epp.yaml cover_family through the rule approval flow."))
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
        if sp.hinge == "living":
            raise GenerationError("EPP_LIVING_HINGE_NOT_SUPPORTED", f"'{sp.name}': the living hinge is not built on EPP moulded surfaces.",
                                  "Choose the tape hinge or the plastic hinges for an EPP surface.")
        plastic = sp.hinge == "plastic"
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
                             features=[Feature("epp_control_surface", CS.rule_id, CS.version, {"name": sp.name, "hinge_type": "plastic" if plastic else CS.hinge_type, "gap_mm": gap}),
                                       Feature("plastic_hinge" if plastic else "tape_hinge", CS.rule_id, CS.version,
                                               {"hinge_line_mm": [[round(xa, 2), round(ya, 2), round(zt[0], 2)], [round(xb, 2), round(yb, 2), round(zt[1], 2)]]} if plastic else
                                               {"tape_width_mm": CS.tape_width_mm, "side": "upper surface",
                                                "hinge_line_mm": [[round(xa, 2), round(ya, 2), round(zt[0], 2)], [round(xb, 2), round(yb, 2), round(zt[1], 2)]]},
                                               [round((xa + xb) / 2, 2), round((ya + yb) / 2, 2), round(sum(zt) / 2, 2)])]))
        hinge_txt = "plastic leaf hinges (EPP-HNG-001, below)" if plastic else f"a {CS.tape_width_mm:g} mm tape hinge on the upper surface ({CS.rule_id})"
        F.append(Finding("epp.control_surface", "PASS", f"'{sp.name}' cut from {', '.join(hosts)} along a straight hinge line (x {xa:.0f} -> {xb:.0f} mm, span {ya:.0f}..{yb:.0f} mm) "
                         f"with a {gap:g} mm gap and {hinge_txt}; clear of the spar channel and pockets.",
                         CS.rule_id, CS.version, no))
        hn = 0
        if plastic:
            f_h, hn = _plastic_hinges(rs, R, mesh, info, sp, cs=parts[-1], shells=shells, hosts=hosts, A=(xa, ya), B=(xb, yb), gap=gap, parts=parts)
            F += f_h
        F += _epp_horn(solid, mesh, rs, R, parts, info, sp.name, parts[-1], (xa, ya, zt[0]), (xb, yb, zt[1]), gap)
        checked_deg = 0
        if plastic and hn:
            hp = [q for q in parts if q.part_no.startswith(f"{no}-HNG")]
            F += _hinge_swing_check(rs, R.ph, sp, next(q for q in parts if q.part_no == no), shells, hp)
            cc_ = next((c for c in rs.checks.checks if c.check_type == "control_surface_clearance"), None)
            checked_deg = int(float(cc_.parameters.get("max_deflection_deg", 30.0))) if cc_ else 30
        else:
            F.append(Finding("epp.control_surface_motion", "WARN", f"'{sp.name}': the deflection clearance of tape-hinged EPP surfaces is not checked.",
                             CS.rule_id, CS.version, no, None, "Check the throw on the first article."))
        out.append({"name": sp.name, "part_no": no, "parts": [no], "span_mm": [round(ya, 2), round(yb, 2)], "hinge_line_x_mm": [round(xa, 2), round(xb, 2)],
                    "nose_radius_mm": float((info.get("nose_radius_mm") or {}).get(sp.name, 0.0)), "gap_mm": gap, "hinges": hn, "pin": (f"plastic hinges x{hn}" if plastic else f"tape {CS.tape_width_mm:g} mm"), "deflection_checked_deg": checked_deg, "segment": 1,
                    "polygon_mm": [list(p) for p in sp.polygon], "hinge_type": "plastic" if plastic else CS.hinge_type})
    info["control_surfaces"] = out
    return F


def _pinned_hinge(pl, zc, w, Lh, t, od, H, what: str):
    """A pinned two-leaf hinge as drawn (EPP-HNG-001 shape_* values are drawing choices, not supplier data): leaf A and leaf B each carry
    every other knuckle, a pin runs through all of them, and clearance gaps separate neighbouring knuckles so the leaves can turn about
    the pin axis. Returned as a compound of three solids (leaf A, leaf B, pin). It is ONE purchased part in the BOM."""
    n, g = H.shape_knuckle_count, H.shape_knuckle_gap_mm
    pin_d = od * H.shape_pin_diameter_pct / 100.0
    bore = pin_d + 0.2
    seg = (w - (n - 1) * g) / n
    if seg < 0.5:
        raise GenerationError("EPP_HINGE_SHAPE", f"The {what} is too narrow ({w:g} mm) for {n} knuckles with {g:g} mm gaps.",
                              "Lower shape_knuckle_count in EPP-HNG-001 or pick a wider hinge part.")
    ax = cq.Plane(origin=pl.origin, xDir=cq.Vector(0, 0, 1), normal=pl.xDir)                      # normal = along the hinge line (the pin axis)

    def cyl(r, a, b):                                                                              # cylinder of radius r from a to b along the pin axis
        return cq.Workplane(ax).workplane(offset=a).circle(r).extrude(b - a).val()

    def plate(y1):                                                                                 # leaf plate from the pin axis to y1 chordwise, full width, thickness t
        return cq.Workplane(pl).center(0, y1 / 2).rect(w, abs(y1)).extrude(t / 2, both=True).val()
    segs = [(-w / 2 + i * (seg + g), -w / 2 + i * (seg + g) + seg) for i in range(n)]
    leaves = []
    for side in (0, 1):                                                                            # 0: leaf A (chordwise minus), 1: leaf B (chordwise plus)
        sign = -1.0 if side == 0 else 1.0
        body = plate(sign * Lh / 2)
        for i, (a, b) in enumerate(segs):
            if i % 2 == side:
                body = body.fuse(cyl(od / 2, a, b))
        for i, (a, b) in enumerate(segs):
            if i % 2 != side:                                                                      # room for the other leaf's knuckle
                body = body.cut(cyl(od / 2 + g, a - g / 2, b + g / 2))
        body = body.cut(cyl(bore / 2, -w, w))
        leaves.append(_one_solid(body.clean(), f"{what}, leaf {'AB'[side]}"))
    return cq.Compound.makeCompound(leaves + [cyl(pin_d / 2, -w / 2, w / 2)])


def _hinge_swing_check(rs, H, sp, cs: GenPart, shells, hinges: list[GenPart]) -> list[Finding]:
    """Swing the control surface (with the hinge leaves bonded to it) about the hinge pins through the full throw and check nothing
    obstructs it (EPP-HNG-001). Fixed side: the wing shells and the leaves bonded to the wing. Moving side: the surface and its leaves.
    The throw is the max_deflection_deg of AWC-CSC-001. Any overlap above the rule tolerance, at rest or during the swing, is a FAIL
    with the first angle that jams. Kinematic geometry only: no strength, no aerodynamic load."""
    cc = next((c for c in rs.checks.checks if c.check_type == "control_surface_clearance"), None)
    rid, rver = (cc.rule_id, cc.version) if cc else (H.rule_id, H.version)
    throw = float(cc.parameters.get("max_deflection_deg", 30.0)) if cc else 30.0
    pts = [np.array(f.location_mm, float) for h in hinges for f in h.features if f.kind == "plastic_hinge_leaf" and f.location_mm]
    if len(pts) < 2:
        return [Finding("epp.control_surface_motion", "WARN", f"'{sp.name}': fewer than two hinge pins, so the swing could not be checked.", H.rule_id, H.version, cs.part_no, None,
                        "Use at least two hinges on a surface.")]
    p0, p1 = pts[0], pts[-1]
    d = (p1 - p0) / np.linalg.norm(p1 - p0)
    off = max(float(np.linalg.norm((q - p0) - np.dot(q - p0, d) * d)) for q in pts)
    if off > H.max_axis_offset_mm:
        return [Finding("epp.control_surface_motion", "FAIL", f"'{sp.name}': the hinge pins are not on one straight line (worst {off:.2f} mm off, limit {H.max_axis_offset_mm:g} mm), so the "
                        f"surface would bind when it turns.", H.rule_id, H.version, cs.part_no, [round(float(v), 1) for v in p0],
                        "Move the hinge line so the section height at each hinge is closer, or use a thinner wing section at the hinges.")]
    sv, ev = cq.Vector(*map(float, p0)), cq.Vector(*map(float, p1))
    fixed = [(sh.part_no, sh.shape) for sh in shells] + [(h.part_no + " leaf B (wing side)", h.shape.Solids()[1]) for h in hinges]
    moving = [(cs.part_no, cs.shape)] + [(h.part_no + " leaf A (surface side)", h.shape.Solids()[0]) for h in hinges]
    # crop to a slab around the hinge line: only foam near the gap can touch, and the booleans on whole shells are slow
    L = float(np.linalg.norm(p1 - p0))
    zax = np.array([0.0, 0.0, 1.0])
    side = np.cross(d, zax)
    side /= np.linalg.norm(side)
    ctr = (p0 + p1) / 2
    pl = cq.Plane(origin=cq.Vector(*map(float, ctr)), xDir=cq.Vector(*map(float, d)), normal=cq.Vector(0, 0, 1))
    slab = cq.Workplane(pl).rect(L + 60.0, 120.0).extrude(400.0, both=True).val()

    def crop(sh):
        try:
            c = sh.intersect(slab)
            return c if vol(c) > 1.0 else None
        except Exception:
            return sh
    fixed = [(n, c) for n, sh in fixed if (c := crop(sh)) is not None]
    moving = [(n, c) for n, sh in moving if (c := crop(sh)) is not None]
    steps = [0.0] + [sgn * throw * i / H.sweep_steps_count for i in range(1, H.sweep_steps_count + 1) for sgn in (1.0, -1.0)]
    worst = (0.0, None, None, None, None)
    for ang in steps:
        for mn, ms in moving:
            r = ms if ang == 0.0 else ms.rotate(sv, ev, ang)
            for fn, fs in fixed:
                if "leaf" in mn and "leaf" in fn and fn.split(" leaf")[0] == mn.split(" leaf")[0]:
                    continue                                              # a hinge's own two leaves turn on each other by design (the clearance gaps are in the drawing)
                inter = r.intersect(fs)
                v = vol(inter)
                if v > worst[0]:
                    bb = inter.BoundingBox()
                    worst = (v, ang, mn, fn, [round(bb.center.x, 1), round(bb.center.y, 1), round(bb.center.z, 1)])
        if worst[0] > (H.max_swept_overlap_cm3 * 1000.0):
            break
    if worst[0] > (H.max_swept_overlap_cm3 * 1000.0):
        v, ang, mn, fn, at = worst
        when = "at rest" if ang == 0.0 else f"at {abs(ang):g} deg {'down' if ang < 0 else 'up'} (full throw {throw:g} deg, {rid})"
        return [Finding("epp.control_surface_motion", "FAIL", f"'{sp.name}': the surface is obstructed {when}: {mn} runs into {fn} ({v:.1f} mm3 overlap, limit "
                        f"{(H.max_swept_overlap_cm3 * 1000.0):g} mm3). A hinge or foam edge blocks its movement (at x, y, z = {at} mm).", rid, rver, cs.part_no, at,
                        "Widen the hinge gap, move the hinge line, or use a hinge part with a smaller knuckle; then rebuild.")]
    return [Finding("epp.control_surface_motion", "PASS", f"'{sp.name}': swung through +/-{throw:g} deg in {H.sweep_steps_count} steps about {len(pts)} hinge pins with no obstruction "
                    f"by the foam, the hinge leaves or the pockets (kinematic check, {rid}; not a strength or flight-load check).", rid, rver, cs.part_no)]


def _add_nose(cs: GenPart, solid, pivots, A, B, gap: float, name: str) -> float:
    """Opt-in rounded nose (fix-it 'round the front'): a half-cylinder about the hinge axis is added to the front of the control surface and
    clipped to the wing's own outline, so its top and bottom corners are round instead of square. Its radius is the distance of the flat
    face's farthest corner from the axis, so the corners stay where they were. The wing then gets a matching cove (_hinge_cove). Returns
    the radius (mm), 0 when the face is too small to round."""
    p0, p1 = pivots[0], pivots[-1]
    d = (p1 - p0) / np.linalg.norm(p1 - p0)
    nrm = np.array([d[1], -d[0], 0.0])
    vs, _ = cs.shape.tessellate(0.05)
    face = []
    for v in vs:
        q = np.array([v.x, v.y, v.z]) - p0
        if abs(float(np.dot(q, nrm)) - gap / 2) <= 0.6:                              # on the flat leading face
            face.append(float(np.linalg.norm(q - np.dot(q, d) * d)))
    rn = max(face) if face else 0.0
    if rn < 1.0:
        return 0.0
    ta = (A[1] - p0[1]) / d[1] if abs(d[1]) > 1e-9 else 0.0
    tb = (B[1] - p0[1]) / d[1] if abs(d[1]) > 1e-9 else 0.0
    t0, t1 = min(ta, tb), max(ta, tb)
    base = p0 + d * t0
    cyl = cq.Solid.makeCylinder(rn, t1 - t0, cq.Vector(*map(float, base)), cq.Vector(*map(float, d)))
    dxy = np.array([d[0], d[1], 0.0]); dxy /= np.linalg.norm(dxy)
    zs = [float(p[2]) for p in pivots]
    zm, zh = (min(zs) + max(zs)) / 2, (max(zs) - min(zs)) / 2 + rn + 3.0
    pln = cq.Plane(origin=cq.Vector(float(base[0]), float(base[1]), zm - zh), xDir=cq.Vector(*map(float, dxy)), normal=cq.Vector(0, 0, 1))   # local y = forward
    y_aft, y_fwd = -(gap / 2 + 1.0), rn + 1.0
    slab = cq.Workplane(pln).center((t1 - t0) / 2, (y_aft + y_fwd) / 2).rect((t1 - t0) + 4 * rn, y_fwd - y_aft).extrude(2 * zh).val()
    nose = solid.intersect(cyl.intersect(slab))
    if vol(nose) < 1.0:
        return 0.0
    cs.shape = _one_solid(cs.shape.fuse(nose, tol=0.01).clean(), f"control surface '{name}' with its rounded nose")
    cs.features.append(Feature("rounded_nose", "EPP-HNG-001", 1, {"radius_mm": round(rn, 2), "for": name}))
    return rn


def _hinge_cove(cs: GenPart, shells, pivots, A, B, gap: float, Lh: float, H, name: str, throw_deg: float = 30.0) -> float:
    """A control surface turning on a pin needs room: its flat leading face swings into the wing's flat trailing face as soon as the throw
    is more than a few degrees. The wing gets a concave cylindrical cove about the hinge axis, deep enough for the farthest corner of the
    surface plus the hinge gap, over the span of the surface. Returns the cove radius (mm). The swing check below then proves it."""
    p0, p1 = pivots[0], pivots[-1]
    d = (p1 - p0) / np.linalg.norm(p1 - p0)
    nrm = np.array([d[1], -d[0], 0.0])
    near = []
    vs, _ = cs.shape.tessellate(0.05)                 # skin edges can bulge past the corner vertices: measure the skin itself
    th = np.radians(np.linspace(-min(throw_deg, 80.0), min(throw_deg, 80.0), 25))
    for v in vs:
        q = np.array([v.x, v.y, v.z]) - p0
        c_, z_ = float(np.dot(q, nrm)), float(q[2] - np.dot(q, d) * d[2])
        if abs(c_) > Lh / 2 + 5.0:
            continue
        if float(np.min(c_ * np.cos(th) - z_ * np.sin(th))) < gap / 2 + 1.0 or abs(c_) < 1e-9:   # only points that can swing forward into the wing
            near.append(float(np.linalg.norm(q - np.dot(q, d) * d)))
    rn = max(near) if near else 0.0
    rc = rn + gap
    ta = (A[1] - p0[1]) / d[1] if abs(d[1]) > 1e-9 else 0.0
    tb = (B[1] - p0[1]) / d[1] if abs(d[1]) > 1e-9 else 0.0
    ext = rc * math.sin(math.radians(min(throw_deg, 80.0)))      # on a swept hinge line the surface's end corners also move along the span
    t0, t1 = min(ta, tb) - ext, max(ta, tb) + ext
    base = p0 + d * t0

    def tool(g):
        return cq.Solid.makeCylinder(rc + g, t1 - t0, cq.Vector(*map(float, base)), cq.Vector(*map(float, d)))
    for sh in shells:
        if _cut(sh, tool, f"the hinge cove of '{name}' from {sh.part_no}") > 0:
            sh.features.append(Feature("hinge_cove", H.rule_id, H.version, {"for": name, "radius_mm": round(rc, 2)}, [round(float(base[0]), 2), round(float(base[1]), 2), round(float(base[2]), 2)]))
    return rc


def _plastic_hinges(rs, R, mesh, info, sp, cs: GenPart, shells, hosts, A, B, gap: float, parts):
    """Plastic leaf hinges of an EPP control surface (EPP-HNG-001): n hinges spaced along the hinge line, each in a pocket cut across the
    hinge gap into the surface and the wing shells (pocket = hinge + clearance, so the bond line has room). Every hinge is a purchased
    part (catalogue entry; SKU and the manufacturer's sizes come from the rule). Returns (findings, count). Layouts that cannot be made
    raise a coded error: nothing is placed by guesswork."""
    H = R.ph
    if H is None:
        raise GenerationError("EPP_HINGE_RULE_MISSING", f"'{sp.name}' asks for plastic hinges but epp.yaml has no plastic_hinge rule (EPP-HNG-001).",
                              "Add the EPP-HNG-001 rule (through the rule approval flow) or use the tape hinge.")
    part = next((q for q in H.parts if q.id == (sp.hinge_part or H.default_part)), None)
    if part is None:
        raise GenerationError("EPP_HINGE_PART_UNKNOWN", f"'{sp.name}': hinge part '{sp.hinge_part}' is not in {H.rule_id}.",
                              "Choose one of: " + ", ".join(q.id for q in H.parts) + ".")
    c, w, Lh, t, od = H.pocket_clearance_mm, part.width_mm, part.length_mm, part.thickness_mm, part.knuckle_od_mm
    ph = od + 2 * c                                               # pocket height (across the surface)
    y0, y1, axis, rc = info["y0"], info["y1"], info["axis_obj"], info["rc"]
    (xa, ya), (xb, yb) = A, B
    L = math.hypot(xb - xa, yb - ya)
    if L < 1e-6 or yb <= ya:
        raise GenerationError("COS_HINGE_NOT_STRAIGHT", f"'{sp.name}': the hinge line has no length along the span.", "Redraw the front edge of the surface.")
    ux, uy = (xb - xa) / L, (yb - ya) / L                         # along the hinge line (x aft, y span)
    nx, ny = uy, -ux                                              # aft normal in plan
    if nx < 0:
        nx, ny = -nx, -ny
    servo = next((q for q in info.get("components") or [] if q.get("type") == "servo"), None)
    yh = float(servo["span_mm"]) if servo and ya <= servo["span_mm"] <= yb else (ya + yb) / 2
    keep = R.lnk.base_width_mm / 2 + w / 2 + c + H.horn_keepout_mm
    usable = L - 2 * H.edge_margin_mm
    layout = None
    if usable >= 0:
        for n in range(H.min_count, H.min_count + 9):
            ts = [H.edge_margin_mm + (usable * i / (n - 1) if n > 1 else usable / 2) for i in range(n)]
            pitch = usable / (n - 1) if n > 1 else 0.0
            if n > 1 and (pitch > H.max_pitch_mm + 1e-9 or pitch - w < 2 * H.min_foam_each_side_mm):
                continue
            if any(abs((ya + tt * uy) - yh) < keep for tt in ts):
                continue
            layout = (n, ts, pitch)
            break
    if layout is None:
        raise GenerationError("EPP_HINGE_NO_LAYOUT", f"'{sp.name}': no hinge layout fits - the hinge line is {L:.0f} mm long, hinges {w:g} mm wide must be at most "
                              f"{H.max_pitch_mm:g} mm apart, at least {H.min_count} of them, {H.edge_margin_mm:g} mm from each end and {keep:.0f} mm clear of the horn plate ({H.rule_id}).",
                              "Make the surface longer, pick a narrower hinge part, or move the servo / horn station.")
    n, ts, pitch = layout
    pl_of = lambda P, z: cq.Plane(origin=cq.Vector(float(P[0]), float(P[1]), float(z)), xDir=cq.Vector(ux, uy, 0), normal=cq.Vector(0, 0, 1))
    F: list[Finding] = []
    made = []
    pivots = []
    planes = []
    for k, tt in enumerate(ts, 1):
        P = np.array([xa + ux * tt - nx * gap / 2, ya + uy * tt - ny * gap / 2])      # pivot: middle of the hinge gap
        samples = []
        for du in (-w / 2 - c, 0.0, w / 2 + c):
            for dn in (-Lh / 2 - c, 0.0, Lh / 2 + c):
                q = P + du * np.array([ux, uy]) + dn * np.array([nx, ny])
                zr = geom.z_range_at_x(_section(mesh, q[1], y0, y1), float(q[0]))
                if zr is None:
                    raise GenerationError("EPP_HINGE_OUTSIDE", f"'{sp.name}': hinge {k} pocket reaches outside the wing section.", "Make the surface deeper in chord or pick a smaller hinge part.")
                samples.append(zr)
        zc = sum(0.5 * (z[0] + z[1]) for z in samples[3:6]) / 3.0                     # section middle at the pivot
        margin = min(min(z[1] - (zc + ph / 2), (zc - ph / 2) - z[0]) for z in samples)       # foam left above / below the pocket, worst point
        if margin < H.min_foam_each_side_mm - 1e-9:
            raise GenerationError("EPP_HINGE_SECTION_TOO_THIN", f"'{sp.name}': at hinge {k} the {part.name} pocket ({ph:.1f} mm high) leaves only {margin:.1f} mm of foam "
                                  f"above or below it; {H.rule_id} needs {H.min_foam_each_side_mm:g} mm.",
                                  "Move the hinge line forward (thicker section), shorten the hinge part or use a thinner one.")
        fp = Polygon([(float(P[1] + du * uy + dn * ny), float(P[0] + du * ux + dn * nx))
                      for du, dn in ((-w / 2 - c, -Lh / 2 - c), (w / 2 + c, -Lh / 2 - c), (w / 2 + c, Lh / 2 + c), (-w / 2 - c, Lh / 2 + c))])
        guard = fp.buffer(R.spar.channel_min_wall_mm, join_style=2)
        for y in np.linspace(fp.bounds[0], fp.bounds[2], 5):
            sx, _, _ = axis.at(float(y))
            if guard.intersects(geom.circle(float(y), float(sx), rc)):
                raise GenerationError("COS_HINGE_HITS_SPAR", f"'{sp.name}': hinge {k} pocket comes within {R.spar.channel_min_wall_mm:g} mm of the spar channel ({R.spar.rule_id}).",
                                      "Move the hinge line further aft or pick a shorter hinge part.")
        gc = fp.buffer(R.shell.min_wall_mm, join_style=2)
        for q in info.get("components") or []:
            ex0, ey0, _, ex1, ey1, _ = [v for pp in q["envelope_mm"] for v in pp]
            if gc.intersects(sbox(ey0, ex0, ey1, ex1)):
                raise GenerationError("COS_HITS_COMPONENT", f"'{sp.name}': hinge {k} pocket is within {R.shell.min_wall_mm:g} mm of the pocket of '{q['label']}'.", "Move the component or the surface.")
        pl = pl_of(P, zc)
        planes.append(pl)

        def pocket(g, pl=pl):
            return cq.Workplane(pl).rect(w + 2 * (c + g), Lh + 2 * (c + g)).extrude((ph + 2 * g) / 2, both=True).val()
        pocketed, removed_total = [], 0.0
        for tgt in [cs] + list(shells):
            rem = _cut(tgt, pocket, f"hinge pocket {k} of '{sp.name}' from {tgt.part_no}")
            if rem > 0:
                pocketed.append(tgt.part_no)
                removed_total += rem
                tgt.features.append(Feature("hinge_pocket", H.rule_id, H.version, {"for": f"{cs.part_no}-HNG{k:02d}", "pocket_mm": [round(w + 2 * c, 2), round(Lh + 2 * c, 2), round(ph, 2)]},
                                            [round(float(P[0]), 2), round(float(P[1]), 2), round(float(zc), 2)]))
        if removed_total <= 0:
            raise GenerationError("EPP_HINGE_POCKET_EMPTY", f"'{sp.name}': hinge {k} pocket removed no foam.", "Check the hinge line against the wing.")
        shape = _pinned_hinge(pl, zc, w, Lh, t, od, H, f"hinge {k} of '{sp.name}'")
        mat = rs.material("nylon_pa12")
        hno = f"{cs.part_no}-HNG{k:02d}"
        loc = [round(float(P[0]), 1), round(float(P[1]), 1), round(float(zc), 1)]
        parts.append(GenPart(hno, f"Plastic hinge {k} of '{sp.name}' ({part.name}{', SKU ' + part.sku if part.sku else ''})", "hinge_leaf", shape, mat.id, "purchased", standard=True,
                             features=[Feature("plastic_hinge_leaf", H.rule_id, H.version, {"part_id": part.id, "sku": part.sku or None, "supplier": part.supplier or None,
                                                                                               "size_mm": [w, Lh, t], "knuckle_od_mm": od, "surface": cs.part_no,
                                                                                               "pocketed_in": [x for x in pocketed if x != cs.part_no], "source": part.source}, loc)],
                             mass_kg=part.mass_g / 1000.0, mass_note=f"Catalogue mass {part.mass_g:g} g ({part.source.split(' (')[0]})", material_rule_id=mat.rule_id))
        made.append(hno)
        pivots.append(np.array([float(P[0]), float(P[1]), float(zc)]))
    cc_ = next((c_ for c_ in rs.checks.checks if c_.check_type == "control_surface_clearance"), None)
    nose_r = 0.0
    if info.get("round_nose"):
        nose_r = _add_nose(cs, info["wing_solid"], pivots, A, B, gap, sp.name)
        cc0 = next((c_ for c_ in rs.checks.checks if c_.check_type == "control_surface_clearance"), None)
        thr = math.radians(min(float(cc0.parameters.get("max_deflection_deg", 30.0)) if cc0 else 30.0, 80.0))
        for k_, pl_ in enumerate(planes, 1):             # the nose must not fill the hinge pockets, nor the way the fixed leaf swings through it
            _cut(cs, lambda g, pl_=pl_: cq.Workplane(pl_).rect(w + 2 * (c + g), Lh + 2 * (c + g)).extrude((ph + 2 * g) / 2, both=True).val(), f"hinge pocket {k_} of '{sp.name}' after the nose")
            axp = cq.Plane(origin=pl_.origin, xDir=cq.Vector(0, 0, 1), normal=pl_.xDir)                      # local x = up, local y = aft, normal = along the hinge line
            arc = [(math.sin(f_) * (Lh / 2 + c), -math.cos(f_) * (Lh / 2 + c)) for f_ in np.linspace(-thr, thr, 13)]
            sector = Polygon([(0.0, 0.0)] + arc).buffer(ph / 2, join_style=2)
            _cut(cs, lambda g, axp=axp, sector=sector: cq.Workplane(axp).polyline([(float(x_), float(y_)) for x_, y_ in list(sector.buffer(g, join_style=2).exterior.coords)[:-1]]).close()
                 .extrude((w + 2 * (c + g)) / 2, both=True).val(), f"the swing slot of hinge {k_} of '{sp.name}' in the nose")
    info.setdefault("nose_radius_mm", {})[sp.name] = round(nose_r, 2)
    cove = _hinge_cove(cs, shells, pivots, A, B, gap, Lh, H, sp.name, float(cc_.parameters.get("max_deflection_deg", 30.0)) if cc_ else 30.0)
    F.append(Finding("epp.plastic_hinge", "PASS", f"'{sp.name}': {n} plastic hinges ({part.name}{', SKU ' + part.sku if part.sku else ''}; {w:g} x {Lh:g} x {t:g} mm) "
                     f"{'every %.0f mm' % pitch if n > 1 else 'in the middle'} along the {L:.0f} mm hinge line, each in a pocket across the {gap:g} mm hinge gap "
                     f"(+{c:g} mm clearance, {H.min_foam_each_side_mm:g} mm foam each side, clear of the spar channel, pockets and the horn plate; {H.rule_id}).",
                     H.rule_id, H.version, cs.part_no))
    if not part.sku:
        F.append(Finding("epp.part_data", "WARN", f"'{sp.name}': needs part data - the hinge part '{part.id}' has no supplier SKU; its shape is a placeholder.",
                         H.rule_id, H.version, cs.part_no, None, "Choose a catalogue hinge, or enter the real part in epp.yaml (plastic_hinge.parts)."))
    if H.tested_hinge_load_n is None:
        F.append(Finding("epp.hinge_strength", "WARN", f"'{sp.name}': needs part data - no tested load per hinge ({H.rule_id} tested_hinge_load_n is empty), "
                         "so the hinge strength (pull-out of the bond in foam, hinge shear) is NOT assessed. The manufacturer publishes no load rating.",
                         H.rule_id, H.version, cs.part_no, None, "Pull-test a bonded hinge in EPP and enter the result in epp.yaml, or accept this warning on the first article."))
    return F, n


def _epp_horn(solid, mesh, rs, R, parts, info, name: str, cs: GenPart, A, B, gap: float) -> list[Finding]:
    """Control horn of a tape-hinged EPP surface (EPP-LNK-001): a plastic INSERT horn whose arm follows the printed horn rule (JNT-HRN-001)
    and whose larger bond plate sits flush in a recess moulded into the foam surface (the recess is a feature of the surface tool, so
    no machining or hand-cutting of foam). Pushrod to a servo pocket when one is installed; a long pushrod gets a guide-tube finding.
    Geometry that cannot be made gives a WARN with its code (the surface stays tape-hinged and usable), never a silent skip."""
    from .horn import build_control_horn
    L = R.lnk
    F: list[Finding] = []
    hr = next((j for j in rs.joints.joint_types if j.joint_type == "control_horn"), None)
    if hr is None:
        return [Finding("epp.control_horn", "WARN", f"'{name}': joints.yaml has no control_horn rule, so no horn insert is generated.", L.rule_id, L.version,
                        cs.part_no, None, "Add the JNT-HRN-001 control horn rule.")]
    try:
        hh = type(hr.typed_parameters()).model_validate({**hr.typed_parameters().model_dump(), "base_length_mm": L.base_length_mm, "base_width_mm": L.base_width_mm})
    except ValueError as e:
        return [Finding("epp.control_horn", "WARN", f"'{name}': the insert bond plate of {L.rule_id} does not fit the horn rule {hr.rule_id} ({e}).",
                        L.rule_id, L.version, cs.part_no, None, "Check base_length_mm / base_width_mm in epp.yaml.")]
    A, B = np.asarray(A, float), np.asarray(B, float)
    servo = next((c for c in info.get("components") or [] if c.get("type") == "servo"), None)
    yh = float(servo["span_mm"]) if servo and min(A[1], B[1]) <= servo["span_mm"] <= max(A[1], B[1]) else float((A[1] + B[1]) / 2)
    c, tb = L.recess_clearance_mm, hh.base_thickness_mm
    s0 = gap + c                                                  # the recess starts one hinge gap behind the hinge line
    try:
        hz = build_control_horn(hh, hinge_a=A, hinge_b=B, y_station=yh, seat_from_hinge_mm=s0, envelope=solid, mesh=mesh, name=name)
        # plan frame of the horn (as generate/horn.py): d along the hinge line, n aft, O on the hinge line at the arm plane
        dpl = (B - A)[:2] / np.linalg.norm((B - A)[:2])
        dpl = -dpl if dpl[1] < 0 else dpl
        n = np.array([dpl[1], -dpl[0], 0.0])
        O = A + ((yh - A[1]) / (B[1] - A[1]) if abs(B[1] - A[1]) > 1e-9 else 0.0) * (B - A)
        corners = [O + s_ * n + t_ * np.array([dpl[0], dpl[1], 0.0]) for s_ in (s0, s0 + hh.base_length_mm) for t_ in (-hh.base_width_mm / 2, hh.base_width_mm / 2)]
        zs = []
        for q in corners + [O + (s0 + hh.base_length_mm / 2) * n]:
            zr = geom.z_range_at_x(geom.slice_polygon(mesh, float(q[1])), float(q[0]))
            if zr is None:
                raise GenerationError("EPP_HORN_OUTSIDE", f"'{name}': no surface section under the horn bond plate.", "Make the control surface deeper in chord.")
            zs.append(zr)
        z_floor = max(z[0] for z in zs) + tb + c                  # flat recess floor: the plate sits flush, the bond line takes the skin curvature
        foam_above = min(z[1] for z in zs) - z_floor
        if foam_above < L.min_foam_above_recess_mm - 1e-9:
            raise GenerationError("EPP_HORN_RECESS_TOO_DEEP", f"'{name}': the {tb:g} mm horn plate recess leaves {foam_above:.1f} mm of foam to the upper "
                                  f"surface, below the {L.min_foam_above_recess_mm:g} mm of {L.rule_id}.", "Move the hinge line forward (thicker section) or use a thinner plate.")
        horn = hz.shape.translate(cq.Vector(0, 0, tb))            # the plate moves into the recess: its outer face is the skin
        z_lo = min(z[0] for z in zs) - 2.0
        pc = O + (s0 + hh.base_length_mm / 2) * n

        def recess(g):
            pl = cq.Plane(origin=cq.Vector(float(pc[0]), float(pc[1]), z_lo), xDir=cq.Vector(*map(float, n)), normal=cq.Vector(0, 0, 1))
            return cq.Workplane(pl).rect(hh.base_length_mm + 2 * (c + g), hh.base_width_mm + 2 * (c + g)).extrude(z_floor - z_lo + g).val()
        removed = _cut(cs, recess, f"the horn recess from {cs.part_no}")
        clash = max(vol(horn.intersect(p.shape)) for p in parts if p.kind in ("control_surface", "foam_shell"))
        if removed <= 0 or clash > 0.5:
            raise GenerationError("EPP_HORN_CLASH", f"'{name}': the horn insert overlaps the foam by {clash:.1f} mm3 after the recess.", "Move the control surface.")
    except GenerationError as e:
        return [Finding("epp.control_horn", "WARN", f"'{name}': no horn insert generated ({e.code}: {e.message})", L.rule_id, L.version, cs.part_no, None,
                        e.hint or "Fit a horn by hand on the first article.")]
    hole = [float(v) for v in hz.hole_xyz]
    hole[2] += tb
    hloc = [round(v, 1) for v in hole]
    kind_txt = "glued into" if L.horn_type == "bonded_insert" else "moulded into (placed in the steam-chest tool before fill)"
    horn_no = f"{cs.part_no}-HRN"
    params = {**hz.params, "horn_type": L.horn_type, "recess_clearance_mm": c, "recess_floor_flat": True, "foam_above_recess_mm": round(foam_above, 2),
              "insert_part_number": L.insert_part_number or None, "arm_rule_id": hr.rule_id, "bonded_to": cs.part_no}
    parts.append(GenPart(horn_no, f"Control horn insert for '{name}' ({'bonded' if L.horn_type == 'bonded_insert' else 'moulded-in'})", "control_horn",
                         _one_solid(horn, f"control horn of '{name}'"), R.horn_mat.id, "print", material_rule_id=R.horn_mat.rule_id,
                         features=[Feature("control_horn", L.rule_id, L.version, params, hloc)]))
    cs.features.append(Feature("horn_recess", L.rule_id, L.version, {"for": horn_no, "plate_mm": [hh.base_length_mm, hh.base_width_mm, tb], "clearance_mm": c,
                                                                     "depth_mm": round(z_floor - min(z[0] for z in zs), 2), "moulded_in": True},
                               [round(float(v), 2) for v in pc]))
    F.append(Finding("epp.control_horn", "PASS", f"'{name}': horn insert {horn_no} ({R.horn_mat.id}, arm per {hr.rule_id}) with a {hh.base_length_mm:g} x "
                     f"{hh.base_width_mm:g} mm bond plate {kind_txt} a recess moulded in {cs.part_no} (+{c:g} mm per side, {foam_above:.1f} mm of foam above it, "
                     f"{L.rule_id}). No screws into foam.", L.rule_id, L.version, horn_no, hloc))
    if not L.insert_part_number:
        F.append(Finding("epp.part_data", "WARN", f"'{name}': needs part data - {L.rule_id} insert_part_number is empty, so {horn_no} is a generic insert "
                         "shape; no supplier part is assumed.", L.rule_id, L.version, horn_no, None,
                         "Enter the horn insert part number in epp.yaml (control_linkage.insert_part_number) when the part is chosen."))
    if servo and servo.get("arm_point_mm"):
        ap = np.array(servo["arm_point_mm"], float)
        hp = np.array(hole, float)
        rod_len = float(np.linalg.norm(ap - hp))
        pm = rs.material(hh.pushrod_material)
        dv = (ap - hp) / max(rod_len, 1e-6)
        stub = min(rod_len, 25.0)
        parts.append(GenPart(f"{cs.part_no}-PRD", f"Pushrod {hh.pushrod_diameter_mm:g} mm, cut to {rod_len:.0f} mm", "dowel_pin",
                             _cyl_between(hp, hp + dv * stub, hh.pushrod_diameter_mm / 2), pm.id, "purchased", standard=True,
                             features=[Feature("pushrod", hr.rule_id, hr.version, {"length_mm": round(rod_len, 1), "diameter_mm": hh.pushrod_diameter_mm,
                                                                                    "from": "horn hole", "to": servo["label"]})],
                             mass_kg=np.pi * (hh.pushrod_diameter_mm / 2000.0) ** 2 * (rod_len / 1000.0) * pm.density_kg_m3,
                             mass_note=f"Wire volume x {pm.id} density (full {rod_len:.0f} mm; only the first {stub:.0f} mm is drawn)", material_rule_id=pm.rule_id))
        gid = hh.pushrod_diameter_mm + 2 * L.guide_tube_clearance_mm
        long_ = rod_len > L.max_unsupported_pushrod_mm + 1e-9
        F.append(Finding("epp.linkage", "WARN" if long_ else "PASS",
                         f"'{name}': {rod_len:.0f} mm pushrod from horn {horn_no} to servo '{servo['label']}'" +
                         (f", longer than the {L.max_unsupported_pushrod_mm:g} mm a pushrod may run unsupported in foam: run it in a guide tube "
                          f"(bore {gid:g} mm) in a channel moulded into the shell." if long_ else
                          f", within the {L.max_unsupported_pushrod_mm:g} mm unsupported length.") + f" ({L.rule_id}). The servo cover needs an arm exit "
                         "slot, which is not generated.", L.rule_id, L.version, horn_no, hloc, "Cut the arm exit slot in the servo cover." if not long_ else
                         "Add a guide-tube channel to the shell tool; cut the arm exit slot in the servo cover."))
    else:
        F.append(Finding("epp.linkage", "WARN", f"'{name}': horn insert {horn_no} added; no servo is installed in the wing, so no pushrod is generated.",
                         L.rule_id, L.version, horn_no, hloc, "Install a servo in the Components tab to size the pushrod."))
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
    for p in progress.each(parts, "Moulding checks per part"):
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
    for p in progress.each(parts, "Manufacturability checks per part"):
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
