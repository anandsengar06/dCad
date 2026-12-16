"""Printed pushrod family (rule RMN-PRD-001, generate/pushrod_family.py): the length the linkage needs is rounded to the nearest standard
length the rod ends take up; none close enough fails loudly; the printed rod has an eye at each end at the standard length."""
import numpy as np
import pytest

from dronecad.generate.model import GenerationError
from dronecad.generate.pushrod_family import build_printed_pushrod, pick_standard_length, side_vector
from dronecad.rules import load_ruleset, validate_texts

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def rule(rs):
    return rs.remaining.printed_pushrod


def test_rule_is_loaded_and_its_eye_passes_the_guide_tube(rs, rule):
    assert rule.rule_id == "RMN-PRD-001" and rule.standard_lengths_mm == sorted(rule.standard_lengths_mm)
    g = rs.remaining.pushrod_guide_tube
    assert rule.eye_outer_diameter_mm + 2 * g.rod_clearance_mm <= g.tube_inner_diameter_mm      # fed eye first through the tube


def test_nearest_standard_length_within_the_adjustment(rule):
    s = rule.standard_lengths_mm
    std, d = pick_standard_length(rule, s[3] + 1.0, "p")
    assert std == s[3] and d == pytest.approx(-1.0)
    mid = (s[3] + s[4]) / 2 if s[4] - s[3] <= 2 * rule.max_adjust_mm else None
    if mid is not None:
        assert pick_standard_length(rule, mid, "p")[0] == s[3]                         # a tie goes to the shorter rod


def test_no_standard_length_close_enough_fails_loudly(rule):
    with pytest.raises(GenerationError) as e:
        pick_standard_length(rule, rule.standard_lengths_mm[-1] + rule.max_adjust_mm + 5.0, "'Aileron' pushrod")
    assert e.value.code == "PUSHROD_NO_STANDARD_LENGTH" and "RMN-PRD-001" in e.value.message and e.value.hint
    with pytest.raises(GenerationError) as e:
        pick_standard_length(rule, rule.standard_lengths_mm[0] - rule.max_adjust_mm - 5.0, "p")
    assert e.value.code == "PUSHROD_NO_STANDARD_LENGTH"


def test_printed_rod_has_two_eyes_at_the_standard_length(rule):
    h, a = np.array([100.0, 50.0, -10.0]), np.array([20.0, 60.0, 5.0])
    std = rule.standard_lengths_mm[8]
    p = build_printed_pushrod(rule, h, a, std, std - 1.0, "test", 3.0, "petg", None, "WNG-001-CS01-PRD", "'Aileron'", "Aileron servo")
    assert p.process == "print" and p.kind == "pushrod" and p.part_no == "WNG-001-CS01-PRD"
    assert p.shape.isValid() and len(p.shape.Solids()) == 1
    f = p.features[0]
    assert f.rule_id == "RMN-PRD-001" and f.params["standard_length_mm"] == std and f.params["needed_length_mm"] == pytest.approx(std - 1.0)
    w = side_vector(h, a)
    assert abs(w[1]) > 0.9 and abs(float(np.dot(w, (a - h) / np.linalg.norm(a - h)))) < 1e-9    # spanwise eye axis, square to the rod
    bb = p.shape.BoundingBox()
    ext = np.linalg.norm([bb.xlen, bb.ylen, bb.zlen])
    assert std < ext < std + rule.eye_outer_diameter_mm + rule.eye_thickness_mm + 1.0          # eye centres std apart


@pytest.mark.parametrize("old,new,msg", [
    ("standard_lengths_mm: [30, 35,", "standard_lengths_mm: [35, 30,", "strictly increasing"),
    ("eye_hole_diameter_mm: 1.2 ", "eye_hole_diameter_mm: 9.0 ", "eye_hole_diameter_mm must be smaller"),
])
def test_bad_rule_values_are_rejected(texts, old, new, msg):
    assert old in texts["remaining.yaml"]
    texts["remaining.yaml"] = texts["remaining.yaml"].replace(old, new)
    rs_, issues = validate_texts(texts, CONFIG / "schemas")
    assert rs_ is None and any(msg in i.message for i in issues), issues


@pytest.fixture(scope="module")
def wing_with_servo(tmp_path_factory):
    """Printed wing, aileron and a (shrunk, so it fits wing_rough) servo next to it: the printed pushrod runs in a guide tube."""
    import shutil
    from dronecad.generate.design import build_print_design
    from dronecad.generate.print_wing import PrintOptions
    from dronecad.geometry.ingest import load_cad
    from conftest import ROOT
    t = tmp_path_factory.mktemp("prd")
    shutil.copytree(CONFIG, t / "config")
    f = t / "config" / "rules" / "components" / "servo_micro_9g.yaml"
    f.write_text(f.read_text().replace("height_mm: 22.5", "height_mm: 5.0").replace("min_mm: [-12.0, -14.0, 11.0], max_mm: [12.0, 14.0, 20.0]",
                 "min_mm: [-6.0, -8.0, 2.5], max_mm: [6.0, 8.0, 5.5]").replace("u_mm: -14.0", "u_mm: -9.0").replace("u_mm: 14.0", "u_mm: 9.0"))
    rs2 = load_ruleset(t / "config" / "rules", t / "config" / "schemas")
    L = load_cad(ROOT / "samples" / "cad" / "wing_rough.step")
    return build_print_design(L.solids[0], L.mesh, rs2, PrintOptions("bambu_h2s", "petg"), "WNG-001", "wing",
                              components=[{"component_id": "servo_micro_9g", "label": "Aileron servo", "span_frac": 0.62, "chord_frac": 0.45}],
                              control_surfaces=[{"name": "Aileron", "span_from_frac": 0.60, "span_to_frac": 0.92, "hinge_chord_frac": 0.72}])


def test_printed_wing_gets_a_standard_printed_pushrod_in_a_guide_tube(wing_with_servo, rule):
    r = wing_with_servo
    w = {p.part_no: p for p in r.parts}
    prd, pgt = w["WNG-001-CS01-PRD"], w["WNG-001-CS01-PGT"]
    assert prd.process == "print" and prd.kind == "pushrod" and prd.features[0].params["standard_length_mm"] in rule.standard_lengths_mm
    assert pgt.process == "purchased" and pgt.kind == "guide_tube"
    assert any(f.kind == "guide_tube_channel" for p in r.parts if p.kind == "print_segment" for f in p.features)
    st = {f.check: f for f in r.findings}
    assert st["linkage.printed_pushrod"].status == "PASS" and st["linkage.printed_pushrod"].rule_id == "RMN-PRD-001"
    assert st["linkage.guide_tube"].status == "PASS" and st["linkage.guide_tube"].rule_id == "RMN-PGT-001"
    bad = [f.message for f in r.findings if f.check == "geometry.interference" and f.status == "FAIL" and ("-PRD" in f.message or "-PGT" in f.message)]
    assert not bad, bad                                          # the rod sits beside the horn, in the tube, clear of the servo and the skin
    from dronecad.generate.model import joint_list
    kinds = {(j["joint_type"], p_) for j in joint_list(r.parts) for p_ in (j["part_a"], j["part_b"])}     # joint_list orders the two parts itself
    assert ("pushrod_linkage", "WNG-001-CS01-PRD") in kinds and ("guide_tube_bonded", "WNG-001-CS01-PGT") in kinds


def test_servo_inboard_of_the_surface_says_why_no_pushrod_is_made(tmp_path):
    """A servo installed but outside the surface's span window gives a finding that names it, not 'no servo is installed'."""
    import shutil
    from dronecad.generate.design import build_print_design
    from dronecad.generate.print_wing import PrintOptions
    from dronecad.geometry.ingest import load_cad
    from conftest import ROOT
    shutil.copytree(CONFIG, tmp_path / "config")
    f = tmp_path / "config" / "rules" / "components" / "servo_micro_9g.yaml"
    f.write_text(f.read_text().replace("height_mm: 22.5", "height_mm: 5.0").replace("min_mm: [-12.0, -14.0, 11.0], max_mm: [12.0, 14.0, 20.0]",
                 "min_mm: [-6.0, -8.0, 2.5], max_mm: [6.0, 8.0, 5.5]").replace("u_mm: -14.0", "u_mm: -9.0").replace("u_mm: 14.0", "u_mm: 9.0"))
    rs2 = load_ruleset(tmp_path / "config" / "rules", tmp_path / "config" / "schemas")
    L = load_cad(ROOT / "samples" / "cad" / "wing_rough.step")
    r = build_print_design(L.solids[0], L.mesh, rs2, PrintOptions("bambu_h2s", "petg"), "WNG-001", "wing",
                           components=[{"component_id": "servo_micro_9g", "label": "Inboard servo", "span_frac": 0.2, "chord_frac": 0.45}],
                           control_surfaces=[{"name": "Aileron", "span_from_frac": 0.60, "span_to_frac": 0.92, "hinge_chord_frac": 0.72}])
    # servo at span ~120 mm; the aileron window is 360 .. 552 + 200 mm -> the servo is inboard of it
    m = [x for x in r.findings if x.check == "control_surface.linkage"]
    assert m and "Inboard servo" in m[0].message and "no servo is installed" not in m[0].message
