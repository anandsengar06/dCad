"""Plug-and-play: tool-free quick-release pin through a spar-tube boss at every segment joint."""
import pytest

from dronecad.generate.design import build_print_design
from dronecad.generate.print_wing import PrintOptions
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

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
    return build_print_design(wing[0], wing[1], rs, OPTS, "WNG-001", "wing", quick_release=True)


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
