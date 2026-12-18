"""Orchestrator for the print method: generate -> mass -> orientation -> plates -> validation."""
from __future__ import annotations

import cadquery as cq
import trimesh

from dronecad import progress
from dronecad.rules.ruleset import RuleSet

from . import geom
from .model import DesignResult, GenerationError, GenPart
from .orientation import choose_orientation, layout_plates, tessellate
from .print_wing import PrintOptions, generate_print_lifting_surface


def print_part_mass(shape, material, proc, infill_pct: float, zones=()) -> tuple[float, str]:
    """Estimated printed mass (kg).

    Thin features (skins, ribs: thinner than two perimeters) print as solid walls whatever the infill. Only the
    thick zones (bulkheads) have a core: core = zone volume - (zone surface area x perimeter depth), filled at
    infill_pct. Allowance from the material rule. An estimate: the slicer's own report is authoritative."""
    V = shape.Volume()                                         # mm3
    depth = proc.wall_line_count * proc.line_width_mm
    core = 0.0
    for z in zones:
        piece = shape.intersect(z)
        if piece.Solids():
            core += max(0.0, piece.Volume() - piece.Area() * depth)
    eff = V - core * (1 - infill_pct / 100.0)
    kg = eff * 1e-9 * material.density_kg_m3 * (1 + material.mass_allowance_pct / 100.0)
    note = (f"{V / 1000:.1f} cm3 solid part, of which {core / 1000:.1f} cm3 is infillable core (bulkheads) at {infill_pct:g}% infill "
            f"-> {eff / 1000:.1f} cm3 x {material.density_kg_m3:g} kg/m3 (+{material.mass_allowance_pct:g}% allowance); "
            f"walls: {proc.wall_line_count} x {proc.line_width_mm:g} mm")
    return kg, note


def solid_mass(shape, material) -> tuple[float, str]:
    kg = shape.Volume() * 1e-9 * material.density_kg_m3 * (1 + material.mass_allowance_pct / 100.0)
    return kg, f"{shape.Volume() / 1000:.2f} cm3 x {material.density_kg_m3:g} kg/m3 (purchased part, solid)"


def _rot_xy(x: float, y: float, deg: float) -> tuple[float, float]:
    import math
    c, s_ = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return x * c - y * s_, x * s_ + y * c


def generate_parts(solid, mesh, rs, opts, base_no, kind="wing", **kw):
    """Generate parts for one body in its own (original) frame. kind='wing' or 'fuselage'."""
    import numpy as np
    if kind == "fuselage":
        # lay the barrel along +Y (the segmenting axis), generate, then rotate everything back
        solid_g = solid.rotate((0, 0, 0), (0, 0, 1), 90)
        mesh_g = mesh.copy()
        mesh_g.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 0, 1]))
    else:
        solid_g, mesh_g = solid, mesh
    parts, notes, info = generate_print_lifting_surface(solid_g, mesh_g, rs, opts, base_no, kind="fuselage" if kind == "fuselage" else "wing", **kw)
    if kind == "fuselage":
        for p in parts:
            p.shape = p.shape.rotate((0, 0, 0), (0, 0, 1), -90)
            p.infill_zones = [z.rotate((0, 0, 0), (0, 0, 1), -90) for z in p.infill_zones]
            for f in p.features:
                if f.location_mm:
                    x, y = _rot_xy(f.location_mm[0], f.location_mm[1], -90)
                    f.location_mm = [round(x, 2), round(y, 2), f.location_mm[2]]
    return parts, notes, info


def finish_design(parts, notes, info, rs, opts, kind, extra_findings=None, sections=None) -> DesignResult:
    """Mass, orientation, plate layout, validation and summary for a set of generated parts."""
    from dronecad.validate.print_checks import run_print_checks
    R = info["rules"]
    infill = opts.infill_pct if opts.infill_pct is not None else R.proc.default_infill_pct
    items = []
    ph = progress.Phases({"orient": 13, "checks": 6})          # measured on the demo wing (seconds)
    ph.next("orient", "Mass and print orientation per part")
    n_print, k_print = sum(1 for p in parts if p.process == "print"), 0    # only the printed parts take time here: count those
    for p in parts:
        if p.process == "print":
            progress.tick(k_print, n_print)
            k_print += 1
            p.mass_kg, p.mass_note = print_part_mass(p.shape, R.material, R.proc, infill, p.infill_zones)
            wing_like = p.part_no.startswith(("WNG", "HTL", "VTL", "CSF"))
            pm = tessellate(p.shape)
            geom.check_mesh_matches(p.shape, pm, p.part_no)          # a corrupted triangulation must never reach orientation, balance or export
            p.orientation = choose_orientation(pm, R.printer, R.proc, structural=wing_like,
                                               span_axis=(0, 1, 0))
            o = p.orientation["size_mm"]
            if p.orientation["fits"]:
                items.append((p.part_no, o[0], o[1]))
        elif p.mass_kg is None:
            p.mass_kg, p.mass_note = solid_mass(p.shape, rs.material(p.material_id))
    plates = layout_plates(items, R.printer, R.proc)
    notes = list(notes) + [f"Printer {R.printer.id} ({R.printer.model}), {R.material.id}, infill {infill:g}% (estimate; set the real infill in the slicer)."]
    ph.next("checks", "Print checks")
    findings = run_print_checks(parts, rs, R, info, plates, infill, kind, extra_findings or [], sections, supports_accepted=getattr(opts, 'supports_accepted', ()))
    ph.done()
    printed = sum(p.mass_kg for p in parts if p.process == "print")
    bought = sum(p.mass_kg * p.qty for p in parts if p.process != "print")
    counts = {s: sum(1 for f in findings if f.status == s) for s in ("PASS", "WARN", "FAIL")}
    summary = {"kind": kind, "printer_id": R.printer.id, "material_id": R.material.id, "segments": info["segments"],
               "cuts_y_mm": [round(c, 2) for c in info["cuts"]], "infill_pct": infill, "printed_mass_kg": printed,
               "purchased_mass_kg": bought, "panel_mass_kg": printed + bought, "plates": len(plates), "findings": counts,
               "spar_axis_mm": info["axis"], "section": "fuselage" if kind == "fuselage" else kind,
               "mirror_factor": 1 if kind in ("fuselage",) else 2}
    summary.update(info.get("summary_extra", {}))
    return DesignResult(parts=parts, findings=findings, notes=notes, summary=summary, plates=plates)


def _proud_features(part) -> tuple:
    """Extra room (mm, lo xyz / hi xyz) for parts that legitimately stand outside the wing outline: the control horn (its own part,
    kind control_horn, part no ...-HRN) hangs below the skin by up to its rule height (JNT-HRN-001 horn_height_mm, on its feature)."""
    h = max((float(f.params.get("height_mm", 0.0)) for f in part.features if f.kind == "control_horn"), default=0.0)
    if part.kind == "control_horn" and not h:
        raise GenerationError("HRN_NO_FEATURE", f"Control horn {part.part_no} carries no control_horn feature, so its allowed depth below the wing is unknown.",
                              "Regenerate the design; report it if it persists.")
    return (0.0, 0.0, h + 2.0 if h else 0.0, 0.0, 0.0, 0.0)


def build_print_design(solid: cq.Shape, mesh: trimesh.Trimesh, rs: RuleSet, opts: PrintOptions, base_no: str, kind: str = "wing", components=None, control_surfaces=None, quick_release: bool = False,
                       wingtip=None, part_class: str = "wing") -> DesignResult:
    """kind='wing' (lifting surface, spar) or 'fuselage' (barrel along +X, frames + joints, no spar).
    components: placements to install (wing only); the CAD, parts, mass and documents all follow from them.
    wingtip: a generated tip (generate/wingtip.py TipSpec), added last: it stands outside the drawn wing on purpose."""
    # measured split of the print build (seconds on the demo wing; the integration steps are rough): progress.Phases
    ph = progress.Phases({"parts": 25, "joints": 15 if (kind == "fuselage" and (components or quick_release)) or (kind == "wing" and quick_release) else 0,
                          "components": 15 if components and kind == "wing" else 0, "cs": 20 if control_surfaces else 0,
                          "tip": 16 if wingtip is not None else 0, "finish": 19})
    ph.next("parts", "Building the wing segments")
    tail_groups: dict = {}
    if kind == "fuselage" and control_surfaces:
        # rudder / elevator on a fin or stabiliser that is part of the fuselage body (generate/tail_on_fuselage.py): split it off, build it as a printed tail
        from .tail_on_fuselage import KINDS as _TK, build_tail_parts, join_root, parse_region, split_region
        tail_groups = parse_region(control_surfaces)
        tail_built = {}
        tube = solid
        for tk_, grp in tail_groups.items():
            tp_, tcf_, tsum_, tube, tnotes_, tno_ = build_tail_parts(tk_, grp, tube, rs, opts, base_no, {})
            tail_built[tk_] = (tp_, tcf_, tsum_, tnotes_)
        solid = tube
        mesh = tessellate(solid)
        control_surfaces = None
    parts, notes, info = generate_parts(solid, mesh, rs, opts, base_no, kind)
    extra: list = []
    if tail_groups:
        cs_all = []
        for tk_, (tp_, tcf_, tsum_, tnotes_) in tail_built.items():
            jj, ff = join_root(tk_, tp_, parts, tail_groups[tk_]["region"])
            if jj:
                tp_[0].joints.extend(jj)
            parts = list(parts) + tp_
            extra += tcf_ + ff
            cs_all += tsum_
        info.setdefault("summary_extra", {})["control_surfaces"] = cs_all
        notes = list(notes) + [f"{len(cs_all)} control surface(s) generated on the fuselage's tail surface(s): " + ", ".join(c["name"] for c in cs_all) + "."]
    envelope = geom.exact_bbox(solid) if kind == "wing" and (quick_release or components or control_surfaces) else None

    def guard(stage: str) -> None:
        """After every integration step every printed part must still lie inside the original wing (control horns may stand proud below it)."""
        if envelope is not None:
            geom.check_parts_inside(parts, envelope, stage, allowance=_proud_features)

    if kind == "fuselage" and (components or quick_release):
        ph.next("joints", "Adding the joints and components")
        # components and tool-free section quick-release on a printed fuselage (generator frame, see fuselage_ext.py)
        from .fuselage_ext import integrate_fuselage
        ff, fx, fnotes = integrate_fuselage(parts, solid, mesh, rs, info, base_no, components=components, quick_release=quick_release)
        extra += ff
        info.setdefault("summary_extra", {}).update(fx)
        notes = list(notes) + fnotes
        components = None                                          # done; the wing path below must not run again
    if kind == "wing" and info.get("axis") and quick_release:
        from .quick_release import integrate_quick_release
        ph.next("joints", "Adding the quick-release joints")
        qf, qsum = integrate_quick_release(parts, solid, mesh, rs, info["rules"], info, base_no)
        guard("adding the quick-release joints")
        extra += qf
        if info.get("joint_classes"):
            info.setdefault("summary_extra", {})["joint_classes"] = info["joint_classes"]
        if qsum:
            info.setdefault("summary_extra", {})["quick_release"] = qsum
            notes = list(notes) + [f"Plug-and-play: {len(qsum)} tool-free quick-release field joint(s) (JNT-FLD-001); drill the spar tube at the listed positions."]
        elif info.get("joint_classes"):
            notes = list(notes) + ["Quick-release: no wing segment joint is a field joint (JNT-FLD-001), so the segments are joined at the factory and get no quick-release pins."]
    if components:
        from .components import Placement, integrate_components
        if kind != "wing":
            raise GenerationError("COMPONENTS_WING_ONLY", "Component installation is available for wing designs only for now.", "Install components in a wing design.")
        ph.next("components", "Installing the components")
        comp_findings, placed = integrate_components(parts, mesh, rs, info["rules"], info, Placement.parse(components), base_no, solid)
        guard("installing the components")
        extra = list(extra) + comp_findings                       # keep the quick-release findings added above
        info.setdefault("summary_extra", {})["components"] = placed
        notes = list(notes) + [f"{len(placed)} component(s) installed: " + ", ".join(c["label"] for c in placed) + "."]
    if control_surfaces:
        from .control_surface import CSSpec, integrate_control_surfaces
        if kind != "wing":
            raise GenerationError("COS_WING_ONLY", "Control surfaces are generated on lifting-surface designs (wings, tails) and on a fin / stabiliser marked on a printed fuselage body (tail_surface + region_mm); a plain fuselage section has no hinge line to cut.",
                                  "Put the control surface on the wing or tail upload; when that surface is joined to a fuselage (wing-fuselage design) its control surfaces and components are generated there.")
        placed_c = info.get("summary_extra", {}).get("components", [])
        ph.next("cs", "Adding the control surfaces")
        cf, cs_sum = integrate_control_surfaces(parts, solid, mesh, rs, info["rules"], info, CSSpec.parse(control_surfaces, mesh), base_no, opts, placed_c)
        guard("adding the control surfaces")
        extra = list(extra) + cf
        info.setdefault("summary_extra", {})["control_surfaces"] = cs_sum
        notes = list(notes) + [f"{len(cs_sum)} control surface(s) generated: " + ", ".join(c["name"] for c in cs_sum) + "."]
    tip = None
    if wingtip is not None:
        from . import wingtip as wt
        if kind != "wing":
            raise GenerationError("WINGLET_PART_CLASS_NOT_SUPPORTED", "A wingtip is added to a wing, not to a fuselage section.", "Pick no tip for this part.")
        ph.next("tip", "Adding the wingtip")
        tf, tsum, tip = wt.integrate_print(parts, mesh, rs, info["rules"], info, wingtip, base_no, part_class)
        extra = list(extra) + tf
        info.setdefault("summary_extra", {})["wingtip"] = tsum
        notes = list(notes) + [f"Wingtip: {tsum['label']}, {tsum['reason']}. {wt.NOT_ANALYSIS}"]
    ph.next("finish", "Mass, print orientation and checks")
    res = finish_design(parts, notes, info, rs, opts, kind, extra_findings=extra)
    ph.done()
    if tip is not None:
        res.findings.append(wt.print_fit_finding(parts, res.summary["wingtip"], info["rules"]))
        res.summary["findings"] = {s_: sum(1 for f in res.findings if f.status == s_) for s_ in ("PASS", "WARN", "FAIL")}
        res.extra = {**(res.extra or {}), "wingtip": tip}
    return res
