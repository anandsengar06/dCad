"""Plug-and-play: tool-free quick-release pin through a spar-tube boss at every FIELD segment joint (JNT-FLD-001)."""
import pytest

from dronecad.generate.design import build_print_design
from dronecad.generate.print_wing import PrintOptions
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from dronecad.generate.field_joints import classify_section_joints
from dronecad.generate.model import GenerationError

from conftest import CONFIG, ROOT, with_joint_classes

OPTS = PrintOptions("bambu_h2s", "petg")


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def wing():
    L = load_cad(ROOT / "samples" / "cad" / "wing_rough.step")
    return L.solids[0], L.mesh


@pytest.fixture(scope="module")
def base(rs, wing):
    return build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing")


@pytest.fixture(scope="module")
def qr(rs, wing):
    # every segment joint a field joint, to exercise the pin itself (the shipped rule makes the 600 mm sample wing's joint a factory joint)
    return build_print_design(wing[0], wing[1], with_joint_classes(rs, wing_segment="field"), OPTS, "WNG-001", "wing", quick_release=True)


def test_a_pin_part_and_drill_position_per_joint(qr, rs):
    pins = [p for p in qr.parts if p.part_no.startswith("WNG-001-QR")]
    assert len(pins) == qr.summary["segments"] - 1 == 1
    q = qr.summary["quick_release"][0]
    assert q["pin"] == "qr_pin_3" and q["tube_drill_from_root_end_mm"] > 0
    assert pins[0].mass_kg == pytest.approx(rs.fastener("qr_pin_3").mass_g / 1000)
    assert any("Plug-and-play" in n for n in qr.notes)


def test_boss_edge_distance_follows_the_rule_and_the_segment_gains_material(qr, base, rs):
    s2q = next(p for p in qr.parts if p.part_no == "WNG-001-S02")
    s2b = next(p for p in base.parts if p.part_no == "WNG-001-S02")
    feat = {f.kind: f for f in s2q.features}
    assert {"quick_release_boss", "quick_release_hole"} <= set(feat)
    ed = next(e for e in rs.joints.edge_distance_rules if e.material == "petg")
    assert feat["quick_release_boss"].params["edge_distance_mm"] >= ed.min_edge_distance_diameters * 3.0 - 1e-6
    assert s2q.shape.Volume() > s2b.shape.Volume()                      # the boss is solid material added around the tube


def test_no_failures_and_findings_explain_the_joint(qr):
    assert qr.summary["findings"]["FAIL"] == 0, [(f.check, f.message) for f in qr.findings if f.status == "FAIL"]
    f = next(f for f in qr.findings if f.check == "joint.quick_release")
    assert f.status == "PASS" and "Drill the spar tube" in f.message and f.rule_id == "JNT-QR-001"


def test_off_by_default(base):
    assert not any(p.part_no.startswith("WNG-001-QR") for p in base.parts)
    assert "quick_release" not in base.summary


def test_factory_segment_joint_gets_no_pin_and_says_why(rs, wing):
    """Shipped JNT-FLD-001: wing segment joints are transport splits only; the 600 mm sample wing fits the transport length in one
    panel, so its segment joint is a factory joint and gets no quick-release pin."""
    d = build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing", quick_release=True)
    assert not any(p.part_no.startswith("WNG-001-QR") for p in d.parts) and "quick_release" not in d.summary
    (c,) = d.summary["joint_classes"]
    assert c["joint_class"] == "factory" and c["rule_id"] == "JNT-FLD-001" and "1500" in c["reason"]
    f = next(f for f in d.findings if f.check == "joint.field_classification")
    assert f.status == "PASS" and "0 of 1" in f.message
    assert any("no wing segment joint is a field joint" in n for n in d.notes)


def test_field_pin_reports_its_class_and_reason(qr):
    q = qr.summary["quick_release"][0]
    assert q["joint_class"] == "field" and q["classification_rule_id"] == "JNT-FLD-001" and q["reason"]
    assert "field joint" in next(f for f in qr.findings if f.check == "joint.quick_release").message


def test_transport_split_picks_the_fewest_splits_from_the_root(rs):
    """Greedy and deterministic: the furthest joint that keeps the panel within the length, then again from there."""
    cuts = [0, 400, 800, 1200, 1600, 2000, 2400, 2800]                  # 7 segments, transport length 1500 (shipped placeholder)
    out, fs = classify_section_joints(rs, "wing_segment", cuts, "t")
    assert [d["joint"] for d in out if d["joint_class"] == "field"] == [3, 6]   # panels 0-1200, 1200-2400, 2400-2800
    assert all(d["rule_id"] == "JNT-FLD-001" for d in out) and not any(f.status == "FAIL" for f in fs)
    assert out == classify_section_joints(rs, "wing_segment", cuts, "t")[0]
    # required joint (the root pin relies on joint 1) is a field joint whatever the rule says
    out2, _ = classify_section_joints(rs, "wing_segment", cuts, "t", required={1: "root capture"})
    assert [d["joint"] for d in out2 if d["joint_class"] == "field"] == [1, 3, 6] and out2[0]["reason"] == "root capture"


def test_transport_split_too_long_a_section_is_a_fail(rs):
    out, fs = classify_section_joints(rs, "wing_segment", [0, 1800, 2400], "t")
    assert any(f.status == "FAIL" and f.rule_id == "JNT-FLD-001" and "1800 mm long" in f.message for f in fs)
    assert out[0]["joint_class"] == "field"


def test_missing_classification_rule_fails_loudly(rs, wing):
    import copy
    rs2 = copy.deepcopy(rs)
    object.__setattr__(rs2.joints, "joint_classification", None)
    with pytest.raises(GenerationError) as e:
        build_print_design(wing[0], wing[1], rs2, OPTS, "WNG-001", "wing", quick_release=True)
    assert e.value.code == "FIELD_JOINT_RULE_MISSING" and "joints.yaml" in e.value.hint
