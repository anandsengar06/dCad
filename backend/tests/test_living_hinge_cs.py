"""Living-hinge control surface on printed wings (RMN-LHG-001): one printed part, a thin web on the upper skin, strain checked against the rule."""
import pytest

from dronecad.generate.control_surface import CSSpec
from dronecad.generate.design import build_print_design
from dronecad.generate.model import GenerationError
from dronecad.generate.print_wing import PrintOptions
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"
AIL = {"name": "Aileron", "span_from_frac": 0.60, "span_to_frac": 0.92, "hinge_chord_frac": 0.72, "hinge": "living"}


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    L = load_cad(CAD / "wing_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def built(rs, wing):
    return build_print_design(wing[0], wing[1], rs, PrintOptions("bambu_h2s", "petg"), "WNG-001", "wing", control_surfaces=[AIL])


def test_hinge_choice_is_parsed_and_validated(wing):
    assert CSSpec.parse([AIL], wing[1])[0].hinge == "living"
    assert CSSpec.parse([{**AIL, "hinge": None}], wing[1])[0].hinge == "pin"
    with pytest.raises(GenerationError) as e:
        CSSpec.parse([{**AIL, "hinge": "rubber"}], wing[1])
    assert e.value.code == "COS_BAD_INPUT"


def test_living_hinge_makes_one_part_with_no_pin_or_cap(built):
    parts = built["parts"] if isinstance(built, dict) else built.parts
    nos = [p.part_no for p in parts]
    assert not any(n.endswith(("-PIN", "-CAP")) for n in nos)
    assert not any(n.endswith("-CS01") for n in nos)                       # no separate flap: it is part of the wing segment
    host = next(p for p in parts if any(f.kind == "living_hinge" for f in p.features))
    assert len(host.shape.Solids()) == 1
    lf = next(f for f in host.features if f.kind == "living_hinge")
    assert lf.rule_id == "RMN-LHG-001" and lf.params["web_thickness_mm"] == 0.6


def test_strain_and_clearance_findings_trace_to_the_rule(built):
    fs = built["findings"] if isinstance(built, dict) else built.findings
    by = {f.check: f for f in fs}
    assert by["living_hinge.strain"].rule_id == "RMN-LHG-001" and by["living_hinge.strain"].status in ("PASS", "WARN")
    assert by["control_surface.clearance"].status == "PASS"
    assert by["control_surface.living_print"].status == "WARN"            # print orientation is the user's to confirm
    assert "RMN-LHG-001" in by["control_surface.hinge"].message


def test_unruled_material_is_refused_not_guessed(rs, wing):
    with pytest.raises(GenerationError) as e:
        build_print_design(wing[0], wing[1], rs, PrintOptions("bambu_h2s", "pla"), "WNG-001", "wing", control_surfaces=[AIL])
    assert e.value.code == "LIVING_HINGE_MATERIAL_NOT_RULED"
