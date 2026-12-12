"""Pushrod guide-tube channel (rule RMN-PGT-001, generate/guide_tube.py): a straight printed channel from the servo pocket to where the
pushrod leaves the skin, a bought tube cut to length, and a FAIL finding (no channel) when the straight path cannot fit."""
import copy

import cadquery as cq
import numpy as np
import pytest
import trimesh

from dronecad.generate.guide_tube import build_guide_tube, guide_tube_finding, plan_guide_tube
from dronecad.generate.model import GenerationError, GenPart
from dronecad.rules import load_ruleset

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def _slab(z0=0.0, z1=20.0):
    m = trimesh.creation.box(extents=(200, 200, z1 - z0)); m.apply_translation((100, 100, (z0 + z1) / 2))
    return m


def _host():
    return GenPart("WNG-001-S1", "Wing segment 1", "print_segment", cq.Solid.makeBox(200, 200, 20, cq.Vector(0, 0, 0)), "petg", "print")


def _cut(sh, tool, what):
    return sh.cut(tool)


def test_rule_values_are_placeholders_from_remaining_yaml(rs):
    g = rs.remaining.pushrod_guide_tube
    assert g.rule_id == "RMN-PGT-001"
    assert g.tube_inner_diameter_mm < g.tube_outer_diameter_mm and g.min_bend_radius_mm > 0
    assert rs.material(g.tube_material) is not None


def test_straight_path_cuts_a_channel_and_adds_a_bought_tube(rs):
    mesh = _slab()
    # arm inside the pocket at mid depth, horn below the lower skin at the far end: the line leaves through the lower skin
    plan = plan_guide_tube(rs, mesh, [40, 100, 10], [180, 100, -10], 1.0, "test pushrod", pocket=[[30, 90, 2], [50, 110, 18]])
    assert plan["status"] == "ok", plan["message"]
    g = rs.remaining.pushrod_guide_tube
    assert plan["start"][0] == pytest.approx(50.0, abs=1e-6)          # starts where the line leaves the open servo pocket
    assert plan["end"][2] == pytest.approx(0.0, abs=1.0)               # ends where it leaves the lower skin
    assert plan["channel_r_mm"] == pytest.approx(g.tube_outer_diameter_mm / 2 + g.channel_clearance_mm)
    parts = [_host()]
    v0 = parts[0].shape.Volume()
    tube = build_guide_tube(parts, rs, plan, lambda p: p.kind == "print_segment", "WNG-001-CS01-PGT", "'Aileron'", _cut)
    assert tube is not None and tube.process == "purchased" and tube.kind == "guide_tube" and tube.standard
    assert parts[0].shape.Volume() < v0 - 1.0
    ch = [f for f in parts[0].features if f.kind == "guide_tube_channel"]
    assert ch and ch[0].rule_id == "RMN-PGT-001"
    assert tube.features[0].params["length_mm"] == pytest.approx(plan["length_mm"], abs=0.2)
    assert tube.mass_kg and tube.mass_kg > 0
    assert [(j.joint_type, j.part_a, j.part_b, j.method) for j in tube.joints] == [("guide_tube_bonded", "WNG-001-S1", "WNG-001-CS01-PGT", "bond")]
    f = guide_tube_finding(plan, tube.part_no)
    assert f.status == "PASS" and f.rule_id == "RMN-PGT-001" and "no bend needed" in f.message


def test_path_that_would_need_a_bend_is_refused_with_a_finding(rs):
    # two slabs with a gap: the straight line leaves the wing and enters it again
    a = _slab(); b = trimesh.creation.box(extents=(60, 200, 20)); b.apply_translation((300, 100, -30))
    mesh = trimesh.util.concatenate([a, b])
    plan = plan_guide_tube(rs, mesh, [40, 100, 10], [400, 100, -40], 1.0, "test pushrod")
    assert plan["status"] == "fail" and "bend" in plan["message"]
    f = guide_tube_finding(plan, "WNG-001-CS01-HRN")
    assert f.status == "FAIL" and "No guide tube channel was generated" in f.message and f.suggested_fix


def test_too_little_wall_is_refused_with_numbers(rs):
    mesh = _slab(0.0, 3.5)          # 3.5 mm thick: a 3.4 mm channel cannot keep 0.8 mm of wall
    plan = plan_guide_tube(rs, mesh, [20, 100, 1.75], [180, 100, -3.0], 1.0, "test pushrod")
    assert plan["status"] == "fail" and "wall" in plan["message"] and "RMN-PGT-001" in plan["message"]


def test_spar_too_close_is_refused(rs):
    plan = plan_guide_tube(rs, _slab(), [40, 100, 10], [180, 100, -10], 1.0, "test pushrod", spar=([60, 0, 10], [60, 200, 10], 6.0))
    assert plan["status"] == "fail" and "spar" in plan["message"]


def test_arm_outside_the_skin_needs_no_channel(rs):
    plan = plan_guide_tube(rs, _slab(), [40, 100, -8], [180, 100, -10], 1.0, "test pushrod")
    assert plan["status"] == "external"
    assert guide_tube_finding(plan, "X").status == "PASS"


def test_tube_bore_too_small_and_missing_rule_fail_loudly(rs):
    with pytest.raises(GenerationError) as e:
        plan_guide_tube(rs, _slab(), [40, 100, 10], [180, 100, -10], 5.0, "test pushrod")
    assert e.value.code == "GUIDE_TUBE_TOO_SMALL"
    rs2 = copy.deepcopy(rs)
    object.__setattr__(rs2.remaining, "pushrod_guide_tube", None)
    with pytest.raises(GenerationError) as e:
        plan_guide_tube(rs2, _slab(), [40, 100, 10], [180, 100, -10], 1.0, "test pushrod")
    assert e.value.code == "GUIDE_TUBE_RULE_MISSING"


def test_plan_is_deterministic(rs):
    a = plan_guide_tube(rs, _slab(), [40, 100, 10], [180, 100, -10], 1.0, "p")
    b = plan_guide_tube(rs, _slab(), [40, 100, 10], [180, 100, -10], 1.0, "p")
    assert a["start"] == b["start"] and a["end"] == b["end"] and np.isclose(a["length_mm"], b["length_mm"])
