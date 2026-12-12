"""Printed shop aids made from the generated geometry (dronecad.workinst.shop_aids): tooling with its own print files and kitting step,
located only from the generated features; nothing is guessed and the aircraft parts are never changed."""
import numpy as np
import pytest

from dronecad.rules import load_ruleset
from dronecad.workinst.fixtures import write_fixture_files
from dronecad.workinst.parts import WiPart
from dronecad.workinst.plan import work_instructions
from dronecad.workinst.shop_aids import sleeve_jig_geometry, sleeve_jig_solid

from conftest import CONFIG
from test_workinst import wing_parts


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def sleeve(**kw):
    """A bought sleeve along y from 5 to 85 mm (outboard end at y = 85), 12 mm OD, with the quick-release cross hole 20 mm from it."""
    return WiPart("WNG-001-SLV", "Spar sleeve 12 x 80 mm", "spar_sleeve", "design", bbox_mm=[94, 5, -6, 106, 85, 6], label="Spar sleeve", standard=True,
                  features=[{"kind": "spar_sleeve", "rule_id": "JNT-SLV-001", "params": {"length_mm": 80}},
                            {"kind": "tube_cross_hole", "rule_id": "JNT-QRR-001", "params": {"diameter_mm": 4.2, "from_outboard_end_mm": 20.0},
                             "location_mm": [100, 65, 0]}], **kw)


def test_sleeve_jig_is_located_from_the_generated_cross_hole(rs):
    j = rs.workinst.fixtures.sleeve_drill_jig
    g = sleeve_jig_geometry([sleeve()], j)
    assert len(g) == 1
    g = g[0]
    assert g["axis"] == "y" and g["drill_axis"] == "z" and g["outboard_end"] == "high" and g["outboard_end_mm"] == 85
    assert g["hole_s_mm"] == 20.0 and g["sleeve_od_mm"] == pytest.approx(12.0)
    assert g["drill_diameter_mm"] == pytest.approx(4.2 + j.drill_clearance_mm) and g["bore_diameter_mm"] == pytest.approx(12 + 2 * j.bore_clearance_mm)
    sh = sleeve_jig_solid(g, j)
    assert sh.isValid() and len(sh.Solids()) == 1
    import cadquery as cq
    probe = cq.Solid.makeCylinder(g["drill_diameter_mm"] / 2 - 0.05, 60, cq.Vector(20, 0, -30), cq.Vector(0, 0, 1))
    assert sh.intersect(probe).Volume() < 1e-3                                    # the drill guide is open through the jig
    tube = cq.Solid.makeCylinder(6.0, 25, cq.Vector(0, 0, 0), cq.Vector(1, 0, 0))
    assert sh.intersect(tube).Volume() < 1e-3                                     # the sleeve slides into the bore up to the end stop
    stop = cq.Solid.makeCylinder(6.0, 1.0, cq.Vector(-1.0, 0, 0), cq.Vector(1, 0, 0))
    assert sh.intersect(stop).Volume() > 1.0                                      # ... and the end stop holds it at s = 0


def test_no_jig_without_the_feature_or_with_a_non_matching_end(rs):
    j = rs.workinst.fixtures.sleeve_drill_jig
    s = sleeve()
    s.features = [f for f in s.features if f["kind"] != "tube_cross_hole"]
    assert sleeve_jig_geometry([s], j) == []
    s = sleeve()
    s.features[1]["params"]["from_outboard_end_mm"] = 33.0                      # matches neither end: nothing is guessed
    assert sleeve_jig_geometry([s], j) == []


def test_jig_is_a_fixture_with_print_files_and_a_kitting_step(rs, tmp_path):
    plan = work_instructions(wing_parts() + [sleeve(mirrored=True)], rs, volume_per_month=3000)
    fx = {f["id"]: f for f in plan["fixtures"]}
    f = fx["FX-SDRILL-WNG-001-SLV"]
    assert f["generated"] and f["printed"] and f["rule_id"] == "WI-FIX-SDJ" and f["parts"] == ["WNG-001-SLV"]
    kit = next(s for s in plan["stations"] if s["id"] == "kitting")
    st = next(s for s in kit["steps"] if s.get("fixture_id") == "FX-SDRILL-WNG-001-SLV")
    assert "WI-FIX-SDJ" in st["rule_ids"] and any("20" in i for i in st["instructions"])
    write_fixture_files(plan["fixtures"], tmp_path, rs.workinst)
    names = {x["name"] for x in f["files"]}
    assert names == {"FX-SDRILL-WNG-001-SLV.step", "FX-SDRILL-WNG-001-SLV.stl"}
    assert all((tmp_path / x["path"]).stat().st_size > 0 for x in f["files"])
    assert not any(p["part_no"].startswith("FX-") for st_ in plan["stations"] for s in st_["steps"] for p in s["parts"])   # tooling, not aircraft parts
