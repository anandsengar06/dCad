"""Fuselage-joined components and fuselage quick-release (RMN-FQR-001)."""
import pytest

from dronecad.generate.design import build_print_design
from dronecad.generate.model import GenerationError
from dronecad.generate.print_wing import PrintOptions
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT, with_joint_classes

OPTS = PrintOptions("bambu_a1", "pla")
BAT = {"component_id": "battery_4s_1500", "label": "Battery", "span_frac": 0.2, "chord_frac": 0.5}


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def fus():
    L = load_cad(ROOT / "samples" / "cad" / "fuselage_section_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def built(rs, fus):
    # the shipped JNT-FLD-001 makes printed fuselage section joints factory joints (no pin): here they are field joints
    return build_print_design(fus[0], fus[1], with_joint_classes(rs, fuselage_section="field"), OPTS, "FUS-001", "fuselage", components=[BAT], quick_release=True)


def test_factory_section_joints_get_no_quick_release(rs, fus):
    """Shipped rule: printed fuselage section joints are factory joints, so quick-release adds no pin and says why (JNT-FLD-001)."""
    d = build_print_design(fus[0], fus[1], rs, OPTS, "FUS-001", "fuselage", quick_release=True)
    assert not any("-QR" in p.part_no for p in d.parts) and "quick_release" not in d.summary
    jc = d.summary["joint_classes"]
    assert [c["joint_class"] for c in jc] == ["factory"] * len(jc) and jc and all(c["rule_id"] == "JNT-FLD-001" and c["reason"] for c in jc)
    f = next(f for f in d.findings if f.check == "joint.field_classification")
    assert f.status == "PASS" and f.rule_id == "JNT-FLD-001" and "0 of" in f.message
    assert any("no fuselage section joint is a field joint" in n for n in d.notes)


def test_quick_release_pin_hole_and_part(built, rs):
    qr = built.summary["quick_release"][0]
    # rule values: qr_pin_3 = 3 mm pin, 24 mm long; hole = 3 + 2 * 0.2 mm clearance = 3.4 mm; bulkhead = tongue 6 + 2 * rib 1.2 = 8.4 mm
    assert qr["rule_id"] == "RMN-FQR-001" and qr["pin"] == "qr_pin_3"
    assert qr["hole_diameter_mm"] == pytest.approx(3.4) and qr["depth_mm"] == pytest.approx(24.0)
    assert qr["edge_distance_mm"] == pytest.approx(8.4, abs=0.05)
    assert qr["edge_required_mm"] == pytest.approx(7.5)        # pla 2.5 x 3 mm (JNT-ED)
    assert any(p.part_no == "FUS-001-QR01" and p.kind == "fastener" for p in built.parts)
    f = next(f for f in built.findings if f.check == "joint.fuselage_quick_release")
    assert f.status == "PASS" and f.rule_id == "RMN-FQR-001" and "field joint" in f.message
    assert qr["joint_class"] == "field" and qr["classification_rule_id"] == "JNT-FLD-001"
    # pin lies in the joint plane (the file frame has the fuselage along x, joint at x = 160)
    pin = next(p for p in built.parts if p.part_no == "FUS-001-QR01")
    bb = pin.shape.BoundingBox()
    assert bb.xmin < 160 < bb.xmax


def test_component_installed_in_a_fuselage_section(built):
    c = built.summary["components"][0]
    assert c["component_id"] == "battery_4s_1500" and c["rule_id"] == "CMP-BAT-001"
    assert any(p.part_no == "FUS-001-BAT01" for p in built.parts)
    assert any(p.part_no == "FUS-001-HCHBAT01" for p in built.parts)      # lower-skin hatch
    # all pieces are valid solids
    assert all(p.shape.isValid() for p in built.parts)


def test_component_across_the_joint_is_refused(rs, fus):
    with pytest.raises(GenerationError) as e:
        build_print_design(fus[0], fus[1], rs, OPTS, "FUS-001", "fuselage", components=[{**BAT, "span_frac": 0.5}])
    assert e.value.code == "COMPONENT_ACROSS_JOINT"


def test_thin_bulkhead_refuses_the_pin_instead_of_thickening(rs, fus):
    from dronecad.rules.loader import read_texts, validate_texts
    texts = read_texts(CONFIG / "rules")
    texts["joints.yaml"] = texts["joints.yaml"].replace("material: pla, min_edge_distance_diameters: 2.5", "material: pla, min_edge_distance_diameters: 4.0")
    assert texts["joints.yaml"] != read_texts(CONFIG / "rules")["joints.yaml"]       # 4 x 3 mm = 12 mm > the 8.4 mm bulkhead
    rs2, issues = validate_texts(texts, CONFIG / "schemas")
    assert rs2 is not None, issues
    with pytest.raises(GenerationError) as e:
        build_print_design(fus[0], fus[1], with_joint_classes(rs2, fuselage_section="field"), OPTS, "FUS-001", "fuselage", quick_release=True)
    assert e.value.code == "QR_BULKHEAD_TOO_THIN" and e.value.hint
