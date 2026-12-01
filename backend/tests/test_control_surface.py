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

from conftest import CONFIG, ROOT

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
    assert {"WNG-001-CS01", "WNG-001-CS01-PIN"} <= set(w)
    cs = w["WNG-001-CS01"]
    assert cs.shape.isValid() and cs.shape.Volume() > 1000
    kinds = {f.kind for f in cs.features} | {f.kind for f in w["WNG-001-S02"].features}
    assert {"hinge_nose", "hinge_slot", "control_surface_cut", "hinge_lug", "control_horn"} <= kinds
    lk = next(f for f in built.findings if f.check == "control_surface.linkage")
    assert lk.rule_id == "JNT-HRN-001" and "no servo" in lk.message
    assert all(f.rule_id in rs.rule_index for p in (cs, w["WNG-001-S02"]) for f in p.features)
    assert built.summary["control_surfaces"][0]["hinges"] == 3 and built.summary["control_surfaces"][0]["deflection_checked_deg"] == 30.0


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
