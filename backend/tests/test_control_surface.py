"""Control surface + pin hinge from a sketch or numbers, with change-impact checks."""
import io
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.generate.control_surface import CSSpec, parse_sketch, sketch_template_dxf
from dronecad.generate.design import build_print_design
from dronecad.generate.model import GenerationError
from dronecad.generate.print_wing import PrintOptions
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT, with_joint_classes

CAD = ROOT / "samples" / "cad"
OPTS = PrintOptions("bambu_h2s", "petg")
AIL = {"name": "Aileron", "span_from_frac": 0.60, "span_to_frac": 0.92, "hinge_chord_frac": 0.72}


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    L = load_cad(CAD / "wing_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def built(rs, wing):
    return build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing", control_surfaces=[AIL])


def test_sketch_template_round_trips_through_the_parser(wing):
    dxf = sketch_template_dxf(wing[1])
    polys = parse_sketch(dxf, ".dxf")
    assert len(polys) == 1 and len(polys[0]) == 4                       # the CS layer only; the WING outline is context
    ys = [p[0] for p in polys[0]]
    assert 300 < min(ys) < max(ys) <= 600


def test_svg_sketch_is_read_in_mm():
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><polygon points="360,170 552,180 552,224 360,222"/><rect x="10" y="10" width="20" height="30"/></svg>'
    polys = parse_sketch(svg, ".svg")
    assert len(polys) == 2 and polys[0][0] == (360.0, 170.0)
    with pytest.raises(GenerationError) as e:
        parse_sketch(b"<svg/>", ".svg")
    assert e.value.code == "SKETCH_EMPTY"
    with pytest.raises(GenerationError) as e:
        parse_sketch(b"\x89PNG", ".png")
    assert e.value.code == "SKETCH_FORMAT"


def test_bad_inputs_are_explained(wing):
    with pytest.raises(GenerationError) as e:
        CSSpec.parse([{"name": "x", "span_from_frac": 0.9, "span_to_frac": 0.5}], wing[1])
    assert e.value.code == "COS_BAD_INPUT"
    with pytest.raises(GenerationError) as e:
        CSSpec.parse([{"name": "x", "polygon_mm": [[0, 0], [10, 10], [0, 10], [10, 0]]}], wing[1])           # bow-tie
    assert e.value.code == "COS_BAD_INPUT"


def test_control_surface_is_cut_from_the_wing_with_hinge_hardware(built, rs):
    w = {p.part_no: p for p in built.parts}
    assert {"WNG-001-CS01", "WNG-001-CS01-PIN", "WNG-001-CS01-CAP"} <= set(w)
    cs = w["WNG-001-CS01"]
    assert cs.shape.isValid() and cs.shape.Volume() > 1000
    kinds = {f.kind for f in cs.features} | {f.kind for f in w["WNG-001-S02"].features}
    assert {"hinge_nose", "hinge_slot", "control_surface_cut", "hinge_lug"} <= kinds
    assert "control_horn" not in {f.kind for f in cs.features}                 # the horn is its own part now
    lk = next(f for f in built.findings if f.check == "control_surface.linkage")
    assert lk.rule_id == "JNT-HRN-001" and "no servo" in lk.message
    assert all(f.rule_id in rs.rule_index for p in (cs, w["WNG-001-S02"], w["WNG-001-CS01-HRN"]) for f in p.features)
    assert built.summary["control_surfaces"][0]["hinges"] == 3 and built.summary["control_surfaces"][0]["deflection_checked_deg"] == 30.0


def test_hinge_pin_sits_in_a_blind_bore_and_is_retained_by_a_printed_snap_cap(built, rs):
    """JNT-HNG-001: the pin bore is open through the root end wall and blind in the tip end wall; a printed snap cap (own part number)
    closes the root end, seated in the wing segment, and the work instructions fit it after the pin."""
    import cadquery as cq
    w = {p.part_no: p for p in built.parts}
    hj = next(j for j in rs.joints.joint_types if j.rule_id == "JNT-HNG-001")
    hp = hj.typed_parameters()
    pin, cap, host = w["WNG-001-CS01-PIN"], w["WNG-001-CS01-CAP"], w["WNG-001-S02"]
    assert cap.process == "print" and cap.kind == "hinge_cap" and cap.shape.isValid() and len(cap.shape.Solids()) == 1 and cap.mass_kg and cap.mass_kg > 0
    fc = next(f for f in cap.features if f.kind == "hinge_cap")
    assert fc.rule_id == "JNT-HNG-001" and fc.rule_version == hj.version and fc.params["seated_in"] == host.part_no and fc.params["retains"] == pin.part_no
    assert fc.params["barb_length_mm"] == hp.cap_barb_length_mm < built.summary["control_surfaces"][0]["gap_mm"]
    assert next(f for f in pin.features if f.kind == "hinge_pin").params["retained_by"] == cap.part_no
    # no overlap: cap vs host, cap vs pin, pin vs host (the pin rides in the bore, the cap in its counterbore)
    for a, b in ((cap, host), (cap, pin), (pin, host), (cap, w["WNG-001-CS01"])):
        assert a.shape.intersect(b.shape).Volume() < 1e-3, (a.part_no, b.part_no)
    # blind at the tip: the bore stops inside the tip end wall, so the pin's tip end is enclosed by the host there
    ends = sorted((f.Center() for f in pin.shape.Faces() if f.geomType() == "PLANE"), key=lambda c: c.y)
    axis = (ends[-1] - ends[0]).normalized()
    assert host.shape.isInside(ends[-1] + axis * 0.3), "the pin bore must be blind (closed) at the tip end"
    assert not host.shape.isInside(ends[0] - axis * 1.0), "the bore must be open at the root end (where the cap goes)"
    h = next(f for f in built.findings if f.check == "control_surface.hinge")
    assert "snap cap WNG-001-CS01-CAP" in h.message and "blind" in h.message


def test_hinge_cap_rule_problems_fail_loudly(rs):
    from dronecad.generate.control_surface import hinge_cap_check
    hj = next(j for j in rs.joints.joint_types if j.rule_id == "JNT-HNG-001")
    hp = hj.typed_parameters()
    hinge_cap_check(hp, hj, 1.0, 1.0, "A")
    for bad, gap, t, code in ((hp.model_copy(update={"cap_barb_length_mm": None}), 1.0, 1.0, "HINGE_CAP_RULE_MISSING"),
                              (hp, hp.cap_barb_length_mm, 1.0, "HINGE_CAP_BARB_TOO_LONG"),
                              (hp, 1.0, hp.cap_head_thickness_mm + 0.1, "HINGE_CAP_WALL_TOO_THIN")):
        with pytest.raises(GenerationError) as e:
            hinge_cap_check(bad, hj, gap, t, "A")
        assert e.value.code == code and e.value.hint


def test_the_wing_and_surface_do_not_interfere_and_clear_full_deflection(built):
    fails = [f for f in built.findings if f.status == "FAIL"]
    assert not fails, [(f.check, f.message) for f in fails]
    c = next(f for f in built.findings if f.check == "control_surface.clearance")
    assert c.status == "PASS" and c.rule_id == "AWC-CSC-001"


def test_it_refuses_a_surface_that_crosses_a_segment_joint(rs, wing):
    with pytest.raises(GenerationError) as e:
        build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing", control_surfaces=[{"name": "Long", "span_from_frac": 0.3, "span_to_frac": 0.9, "hinge_chord_frac": 0.72}])
    assert e.value.code == "COS_ACROSS_JOINT"


def test_it_refuses_a_surface_that_would_disturb_an_installed_component(tmp_path, wing):
    shutil.copytree(CONFIG, tmp_path / "config")                       # a tiny strobe so it fits the thin outboard wing; the point is the conflict check
    f = tmp_path / "config" / "rules" / "components" / "strobe_light_led.yaml"
    f.write_text(f.read_text().replace("length_mm: 30.0, width_mm: 20.0, height_mm: 10.0", "length_mm: 10.0, width_mm: 8.0, height_mm: 4.0").replace("u_mm: -12.0", "u_mm: -3.0").replace("u_mm: 12.0", "u_mm: 3.0"))
    rs2 = load_ruleset(tmp_path / "config" / "rules", CONFIG / "schemas")
    strobe = {"component_id": "strobe_light_led", "label": "Wing strobe", "span_frac": 0.7, "chord_frac": 0.55}
    surface = {"name": "Aileron", "span_from_frac": 0.6, "span_to_frac": 0.92, "hinge_chord_frac": 0.45}
    with pytest.raises(GenerationError) as e:
        build_print_design(wing[0], wing[1], rs2, OPTS, "WNG-001", "wing", components=[strobe], control_surfaces=[surface])
    assert e.value.code in ("COS_HITS_COMPONENT", "COS_CUTS_CABLE") and "Wing strobe" in e.value.message


def test_it_refuses_a_hinge_through_the_spar(rs, wing):
    with pytest.raises(GenerationError) as e:
        build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing", control_surfaces=[{"name": "Fwd", "span_from_frac": 0.6, "span_to_frac": 0.9, "hinge_chord_frac": 0.3}])
    assert e.value.code in ("COS_HITS_SPAR", "COS_TOO_THIN")


GUIDE_STROBE = {"component_id": "strobe_light_led", "label": "Strobe", "span_frac": 0.22, "chord_frac": 0.55, "retention": "screws"}
GUIDE_AIL = {"name": "Aileron", "span_from_frac": 0.60, "span_to_frac": 0.95, "hinge_chord_frac": 0.72}


def test_strobe_then_aileron_on_a_quick_release_wing_stays_inside_the_wing(rs, wing):
    """Regression (user guide): strobe with a screwed hatch frame + aileron 0.60-0.95 on a quick-release printed wing.
    S01 used to come out ~605 mm long (bbox up to +/-3082 mm), print.build_volume FAILed and the balance front-most point moved to
    x = -119.7 mm. The B-rep was right; a sliver face left by a hatch-frame pilot hole was meshed with garbage nodes. Now every part's
    geometry, stored bbox and triangulation must lie inside the original wing, with no FAIL findings."""
    from dronecad.generate import geom
    from dronecad.generate.design import _proud_features
    from dronecad.generate.orientation import tessellate
    mesh = tessellate(wing[0], 0.05)                                                # as the API pipeline does after re-importing normalized.step
    r = build_print_design(wing[0], mesh, with_joint_classes(rs, wing_segment="field"), OPTS, "WNG-001", "wing", components=[GUIDE_STROBE], control_surfaces=[GUIDE_AIL], quick_release=True)
    fails = [(f.check, f.message) for f in r.findings if f.status == "FAIL"]
    assert not fails, fails
    env = geom.exact_bbox(wing[0])
    w = {p.part_no: p for p in r.parts}
    assert {"WNG-001-S01", "WNG-001-S02", "WNG-001-CS01", "WNG-001-HCHSTR01"} <= set(w)
    for p in r.parts:
        if p.process != "print":
            continue
        ex = _proud_features(p)
        lim = tuple(env[i] - ex[i] for i in range(3)) + tuple(env[i] + ex[i] for i in range(3, 6))
        bb = p.shape.BoundingBox()                                                  # what the pipeline stores (uses the triangulation)
        stored = (bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax)
        assert geom.bbox_inside(geom.exact_bbox(p.shape), lim, 1.0), (p.part_no, geom.exact_bbox(p.shape))
        assert geom.bbox_inside(stored, lim, 3.0), (p.part_no, stored)                   # +triangulation deflection; the bug was 100s of mm
        m = tessellate(p.shape)
        geom.check_mesh_matches(p.shape, m, p.part_no)
    s1 = geom.exact_bbox(w["WNG-001-S01"].shape)
    assert 320 < s1[4] - s1[1] < 332 and s1[0] > env[0] - 1.0


def test_control_horn_is_its_own_printed_part_not_fused_into_the_surface(built, rs):
    """Owner report: the horn was a plain block fused into the aileron. It is now part ...-HRN (printed, bonded to the surface), shaped
    by generate/horn.py, and the control-surface solid has no material below its lower skin at the horn."""
    import cadquery as cq
    w = {p.part_no: p for p in built.parts}
    hr = next(j for j in rs.joints.joint_types if j.joint_type == "control_horn")
    hh = hr.typed_parameters()
    cs, horn = w["WNG-001-CS01"], w["WNG-001-CS01-HRN"]
    assert horn.kind == "control_horn" and horn.process == "print" and horn.material_id == cs.material_id
    assert horn.name == "Control horn for 'Aileron' (printed, bonded to WNG-001-CS01)"
    assert horn.mass_kg and horn.mass_kg > 0 and horn.shape.isValid() and len(horn.shape.Solids()) == 1
    f = next(f for f in horn.features if f.kind == "control_horn")
    assert f.rule_id == hr.rule_id and f.params["bonded_to"] == "WNG-001-CS01"
    assert f.params["height_mm"] == hh.horn_height_mm and f.params["hole_diameter_mm"] == hh.hole_diameter_mm and f.params["hole_count"] == hh.hole_count
    # not fused: no shared volume, but in contact (bonded) with the surface
    ix = horn.shape.intersect(cs.shape)
    assert (ix.Volume() if ix.Solids() else 0.0) < 0.05
    hb, cb = horn.shape.BoundingBox(), cs.shape.BoundingBox()
    assert hb.zmin < cb.zmin - 5.0                                                # the horn hangs below the surface ...
    # ... and the surface has nothing below its skin there: the old fused block filled this whole box. The box stops 3 mm under
    # the base plate so the (curved) skin the plate is seated on stays out of it.
    top = hb.zmax - hh.base_thickness_mm - 3.0
    probe = cq.Solid.makeBox(hb.xlen, hb.ylen, top - hb.zmin, cq.Vector(hb.xmin, hb.ymin, hb.zmin))
    pix = cs.shape.intersect(probe)
    assert (pix.Volume() if pix.Solids() else 0.0) < 0.05
    assert horn.shape.intersect(probe).Volume() > 0.25 * horn.shape.Volume()       # the probe does cover the arm
    gap = horn.shape.distance(cs.shape) if hasattr(horn.shape, "distance") else 0.0
    assert gap < 0.05                                                              # seated on the skin
    # hole meaning unchanged: location = primary clevis hole, hole_from_hinge_axis_mm = its distance from the hinge axis,
    # hole_from_surface_mm below the skin; the hole is in line with the hinge line (rule hole_aft_of_hinge_line_mm = 0)
    s0 = next(s for s in built.summary["control_surfaces"] if s["part_no"] == "WNG-001-CS01")
    (ya, yb), (xa, xb) = s0["span_mm"], s0["hinge_line_x_mm"]
    hx, hy, hz = f.location_mm
    assert hx == pytest.approx(xa + (hy - ya) / (yb - ya) * (xb - xa) + hh.hole_aft_of_hinge_line_mm, abs=0.05)
    assert hb.zmax - hz == pytest.approx(hh.hole_from_surface_mm, abs=1.5)
    # the horn swings with the surface: the clearance sweep covers it and still passes
    assert next(x for x in built.findings if x.check == "control_surface.clearance").status == "PASS"
    lk = next(x for x in built.findings if x.check == "control_surface.linkage")
    assert lk.part_no == "WNG-001-CS01-HRN"
    # the design envelope allows the horn below the wing because the horn part carries its rule height
    from dronecad.generate.design import _proud_features
    assert _proud_features(horn)[2] == hh.horn_height_mm + 2.0 and _proud_features(cs)[2] == 0.0
