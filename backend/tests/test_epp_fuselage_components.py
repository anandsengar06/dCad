"""Components placed and fit-checked in the hollow EPP fuselage cavity (no retention generated)."""
import pytest

from dronecad.generate.epp_design import build_epp_design
from dronecad.generate.model import GenerationError
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

BAT = {"component_id": "battery_4s_1500", "label": "Battery", "span_frac": 0.5, "chord_frac": 0.5}


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def fus():
    L = load_cad(ROOT / "samples" / "cad" / "fuselage_section_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def built(rs, fus):
    return build_epp_design(fus[0], fus[1], rs, "FUS-001", "fuselage", components=[BAT])


def test_battery_placed_and_fit(built):
    p = next(p for p in built.parts if p.part_no == "FUS-001-BAT01")
    assert p.process == "purchased" and p.mass_kg > 0
    f = next(f for f in built.findings if f.check == "epp.fuselage_component")
    assert f.status == "PASS" and f.rule_id == "EPP-PKT-001"
    c = built.summary["components"][0]
    assert c["part_no"] == "FUS-001-BAT01" and c["retention"].startswith("none")
    assert not [f for f in built.findings if f.status == "FAIL"]


def test_retention_is_flagged_not_generated(built):
    w = next(f for f in built.findings if f.check == "epp.fuselage_retention")
    assert w.status == "WARN" and "NOT generated" in w.message
    assert {p.part_no for p in built.parts} >= {"FUS-001-SHP", "FUS-001-SHS", "FUS-001-BAT01"}
    assert not any(p.kind == "hatch_cover" for p in built.parts)


def test_too_big_or_unknown_is_refused(rs, fus):
    with pytest.raises(GenerationError) as e:
        build_epp_design(fus[0], fus[1], rs, "FUS-001", "fuselage", components=[{**BAT, "component_id": "nope"}])
    assert e.value.code == "COMPONENT_UNKNOWN"
    with pytest.raises(GenerationError) as e:
        build_epp_design(fus[0], fus[1], rs, "FUS-001", "fuselage", components=[{**BAT, "chord_frac": 0.0}])
    assert e.value.code in ("COMPONENT_DOES_NOT_FIT", "COMPONENT_OUTSIDE")
    with pytest.raises(GenerationError) as e:
        build_epp_design(fus[0], fus[1], rs, "FUS-001", "fuselage", components=[{**BAT, "component_id": "payload_generic"}])
    assert e.value.code in ("COMPONENT_DOES_NOT_FIT", "COMPONENT_OUTSIDE")


def test_collision_is_refused(rs, fus):
    with pytest.raises(GenerationError) as e:
        build_epp_design(fus[0], fus[1], rs, "FUS-001", "fuselage", components=[BAT, {**BAT, "label": "Battery 2"}])
    assert e.value.code == "COMPONENTS_COLLIDE"
