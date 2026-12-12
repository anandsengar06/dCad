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


def stock():
    return [WiPart("WNG-001-SPAR", "Spar tube 10 x 1 x 600 mm", "spar_tube", "design", bbox_mm=[95, 0, -5, 105, 600, 5], mirrored=True, standard=True,
                   features=[{"kind": "spar_tube", "rule_id": "STR-SPR-001", "params": {"length_mm": 600.0, "od_mm": 10.0, "wall_mm": 1.0}}]),
            WiPart("WNG-001-CS01-PRD", "Pushrod 1.5 mm, cut to 66 mm", "dowel_pin", "design", bbox_mm=[0, 0, 0, 25, 1.5, 1.5], mirrored=True, standard=True,
                   features=[{"kind": "pushrod", "rule_id": "JNT-HRN-001", "params": {"length_mm": 66.04, "diameter_mm": 1.5}}]),
            WiPart("WNG-001-CS02-PRD", "Pushrod 1.5 mm, cut to 66 mm", "dowel_pin", "design", bbox_mm=[0, 0, 0, 25, 1.5, 1.5], standard=True,
                   features=[{"kind": "pushrod", "rule_id": "JNT-HRN-001", "params": {"length_mm": 66.0, "diameter_mm": 1.5}}]),
            WiPart("WNG-001-CS01-PGT", "Pushrod guide tube", "guide_tube", "design", bbox_mm=[0, 0, 0, 36, 6, 6], standard=True,
                   features=[{"kind": "guide_tube", "rule_id": "RMN-PGT-001", "params": {"length_mm": 36.0, "outer_diameter_mm": 6.0, "inner_diameter_mm": 4.6}}])]


def test_one_cut_gauge_per_stock_diameter_and_length(rs):
    c = rs.workinst.fixtures.cut_gauge
    from dronecad.workinst.shop_aids import cut_gauge_geometry, cut_gauge_solid
    g = {x["id"]: x for x in cut_gauge_geometry(stock(), c)}
    assert set(g) == {"FX-CUT-SPAR10-600", "FX-CUT-ROD1.5-66", "FX-CUT-PGT6-36"}
    assert [p["part_no"] for p in g["FX-CUT-ROD1.5-66"]["parts"]] == ["WNG-001-CS01-PRD", "WNG-001-CS02-PRD"]    # same length: one gauge
    assert g["FX-CUT-ROD1.5-66"]["parts"][0]["qty"] == 2                                                       # starboard + port mirror
    assert g["FX-CUT-SPAR10-600"]["printable"] is False and g["FX-CUT-PGT6-36"]["printable"] is True        # 600 mm is over the bed limit
    gg = g["FX-CUT-PGT6-36"]
    sh = cut_gauge_solid(gg, c)
    assert sh.isValid() and len(sh.Solids()) == 1
    import cadquery as cq
    piece = cq.Solid.makeCylinder(3.0, 36.0, cq.Vector(0, 0, 3.0), cq.Vector(1, 0, 0))
    assert sh.intersect(piece).Volume() < 1e-3                                       # the stock lies in the groove from the stop to the slot
    assert sh.intersect(cq.Solid.makeBox(1.0, 4.0, 2.0, cq.Vector(-1.0, -2.0, 0.5))).Volume() > 1.0   # the end stop at s = 0
    blade = cq.Solid.makeBox(c.saw_slot_width_mm - 0.1, 40, 40, cq.Vector(36.05, -20, -c.floor_mm / 2 + 0.1))
    assert sh.intersect(blade).Volume() < 1e-3                                       # the saw slot is open at s = 36 mm


def test_cut_gauges_are_fixtures_with_files_and_kitting_steps(rs, tmp_path):
    plan = work_instructions(wing_parts() + stock(), rs, volume_per_month=3000)
    fx = {f["id"]: f for f in plan["fixtures"]}
    assert fx["FX-CUT-PGT6-36"]["generated"] and fx["FX-CUT-PGT6-36"]["rule_id"] == "WI-FIX-CUT"
    assert fx["FX-CUT-SPAR10-600"]["generated"] is False and "Definition only" in fx["FX-CUT-SPAR10-600"]["definition_only"]
    kit = next(s for s in plan["stations"] if s["id"] == "kitting")
    st = {s["fixture_id"]: s for s in kit["steps"] if (s.get("fixture_id") or "").startswith("FX-CUT-")}
    assert set(st) == {"FX-CUT-SPAR10-600", "FX-CUT-ROD1.5-66", "FX-CUT-PGT6-36"}
    assert "length stop" in st["FX-CUT-SPAR10-600"]["instructions"][0] and "RMN-PGT-001" in st["FX-CUT-PGT6-36"]["rule_ids"]
    write_fixture_files(plan["fixtures"], tmp_path, rs.workinst)
    assert {x["name"] for x in fx["FX-CUT-PGT6-36"]["files"]} == {"FX-CUT-PGT6-36.step", "FX-CUT-PGT6-36.stl"}
    assert not fx["FX-CUT-SPAR10-600"]["files"]


def test_standard_epp_cover_picks_the_smallest_fitting_size_or_says_why(rs):
    from dronecad.generate.epp_cover import pick_standard_cover
    fam = rs.epp.cover_family
    ok = lambda sx, sy: None
    ch, why = pick_standard_cover(fam, 35.0, 28.0, ok)
    assert ch["size_mm"] == [40.0, 30.0] and why == []                                    # smallest by area that exposes 35 x 28
    ch, why = pick_standard_cover(fam, 28.0, 38.0, ok)
    assert ch["size_mm"] == [30.0, 40.0] and ch["turned"] is True                          # turned 90 degrees (allow_rotation)
    ch, why = pick_standard_cover(fam, 35.0, 28.0, lambda sx, sy: None if sx >= 50 else "runs outside the wing section")
    assert ch["size_mm"][0] >= 50 and why and "runs outside the wing section" in why[0]
    ch, why = pick_standard_cover(fam, 500.0, 500.0, ok)
    assert ch is None and "larger than every standard cover" in why[0]


def core(pocket=(40.0, 30.0, 12.0)):
    """A hot-wire foam core 200 x 150 mm in plan (root face at y = 300), with a component pocket cut after the hot-wire cut."""
    return WiPart("WNG-001-FC02", "Foam core 2", "foam_core", "design", bbox_mm=[10, 300, -12, 210, 450, 14], label="Foam core 2",
                  features=[{"kind": "component_pocket", "rule_id": "CMP-ESC-001", "location_mm": [90, 360, -2],
                             "params": {"component": "esc_30a", "label": "ESC", "pocket_mm": list(pocket),
                                        "secondary_operation": "cut the pocket by hand or router after the hot-wire cut"}}])


def test_router_template_openings_are_the_pockets_grown_by_the_bush_offset(rs, tmp_path):
    rt = rs.workinst.fixtures.router_template
    from dronecad.workinst.shop_aids import router_template_geometry, write_router_template
    g = router_template_geometry([core()], rt)
    assert len(g) == 1 and g[0]["id"] == "FX-ROUTE-WNG-001-FC02"
    off = (rt.guide_bush_outer_diameter_mm - rt.cutter_diameter_mm) / 2
    pk = g[0]["pockets"][0]
    assert pk["u_mm"] == [60.0, 100.0] and pk["v_mm"] == [45.0, 75.0]                      # from the core's leading-edge side and root face
    assert pk["opening_u_mm"] == [pytest.approx(60 - off), pytest.approx(100 + off)] and pk["opening_v_mm"] == [pytest.approx(45 - off), pytest.approx(75 + off)]
    assert pk["depth_from_lower_face_mm"] == pytest.approx(16.0)                         # pocket top z = 4, core lower face z = -12
    files = write_router_template(g[0], rt, tmp_path, g[0]["id"])
    import ezdxf
    doc = ezdxf.readfile(tmp_path / files[0]["name"])
    cuts = [e for e in doc.modelspace() if e.dxf.layer == "CUT"]
    assert len(cuts) == 2                                                                   # plate outline + one opening
    narrow = router_template_geometry([core(pocket=(5.0, 30.0, 12.0))], rt)[0]
    assert narrow["pockets"] == [] and "narrower than" in narrow["refused"][0]             # nothing guessed: cut by hand


def test_router_template_is_a_fixture_with_a_dxf_and_a_kitting_step(rs, tmp_path):
    plan = work_instructions(wing_parts() + [core()], rs, volume_per_month=3000)
    fx = {f["id"]: f for f in plan["fixtures"]}
    f = fx["FX-ROUTE-WNG-001-FC02"]
    assert f["generated"] and f["rule_id"] == "WI-FIX-ROUTE"
    kit = next(s for s in plan["stations"] if s["id"] == "kitting")
    st = next(s for s in kit["steps"] if s.get("fixture_id") == "FX-ROUTE-WNG-001-FC02")
    assert "CMP-ESC-001" in st["rule_ids"] and any("16" in i for i in st["instructions"])
    write_fixture_files(plan["fixtures"], tmp_path, rs.workinst)
    assert [x["name"] for x in f["files"]] == ["FX-ROUTE-WNG-001-FC02.dxf"]
