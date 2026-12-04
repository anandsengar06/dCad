"""Recovery bay + hatch (docs/RECOVERY.md): sizing, deployment cone by hand, mass / BOM, canopy interface, flags, determinism."""
import copy
import json

import pytest

from conftest import CONFIG
from dronecad.recovery import RecoveryError
from dronecad.recovery.check import Context, input_hash, parse_request, run_check
from dronecad.rules import load_ruleset


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def req(**kw):
    r = {"position_mm": [500, 0, 60], "direction": "up", "parachute": {"canopy_diameter_mm": 1500, "packed_diameter_mm": 90, "packed_length_mm": 160, "mass_g": 300},
         "use_design_parts": False, "dfm": False}
    r.update(kw)
    return r


def by(res, check):
    return [f for f in res["findings"] if f["check"] == check]


def test_sizing_by_hand(rs):
    res = run_check(Context(rs), req())
    d = res["dims"]
    # opening = packed 90 + margin 6 = 96; bore = max(90 + 2 x 5, 96) = 100; length = 160 + 10 = 170; wall = max(1.6, 0.8) = 1.6
    assert d["opening_diameter_mm"] == 96.0 and d["bore_diameter_mm"] == 100.0 and d["bay_length_mm"] == 170.0 and d["wall_mm"] == 1.6
    # canopy rules are used: rim ledge 4 mm (CNP-RIM-001); latch screws M3: hole 3.4 mm -> ring = max(4, 3.4 + 2 x 0.8) = 5.0; flange radius = 50 + 1.6 + 5 = 56.6
    assert d["flange_radius_mm"] == 56.6 and d["hatch_thickness_mm"] == 2.0
    assert set(res["rule_ids"]["canopy"]) == {"CNP-RIM-001", "CNP-CAN-001", "CNP-OPN-001"}
    assert res["parts"]["hatch"]["mass_g"] > 0 and res["parts"]["bay"]["mass_g"] > res["parts"]["hatch"]["mass_g"]
    assert all(f["rule_id"] for p in res["parts"].values() for f in p["features"])


def test_deployment_cone_by_hand(rs):
    obs = [{"name": "vtail", "kind": "tail", "box_mm": [900, -5, 60, 1000, 5, 300]},
           {"name": "gps", "kind": "antenna", "box_mm": [560, -10, 130, 600, 10, 200]}]
    res = run_check(Context(rs), req(obstacles=obs))
    c = res["cone"]
    # length 1.0 x 1500 + line 0; base radius 48; end radius 48 + 1500 tan 30 = 914.03; base 5 mm above the hatch plane
    assert c["length_mm"] == 1500.0 and c["base_radius_mm"] == 48.0 and c["end_radius_mm"] == pytest.approx(914.03, abs=0.01) and c["base_mm"][2] == 65.0
    t = by(res, "deploy.tail")[0]
    # nearest tail point (900, 0, 300): offset (352, 235) from the cone rim (48, 0); distance to the slant line = 352 cos30 - 235 sin30 = 187.35
    assert t["details"]["distance_mm"] == pytest.approx(187.35, abs=0.05) and t["status"] == "PASS" and t["rule_id"] == "RCV-DEP-001"
    a = by(res, "deploy.antenna")[0]
    assert a["status"] == "FAIL" and a["details"]["distance_mm"] == 0.0 and a["details"]["required_mm"] == 20.0
    # line length lengthens the cone
    r2 = run_check(Context(rs), req(parachute={"canopy_diameter_mm": 1500, "packed_diameter_mm": 90, "packed_length_mm": 160, "mass_g": 300, "line_length_mm": 500}))
    assert r2["cone"]["length_mm"] == 2000.0


def test_prop_in_the_path_and_no_data_warning(rs):
    p = {"name": "P1", "centre_mm": [500, 0, 400], "axis": [0, 0, 1], "diameter_mm": 300}
    res = run_check(Context(rs), req(props=[p]))
    f = by(res, "deploy.prop")[0]
    assert f["status"] == "FAIL" and f["details"]["distance_mm"] == 0.0                                 # a disc across the cone
    none = run_check(Context(rs), req())
    assert by(none, "deploy.none")[0]["status"] == "WARN"


def test_host_part_is_not_an_obstacle_and_props_come_from_mounts(rs):
    host = {"name": "Fuselage", "kind": "fuselage", "box_mm": {"min": [0, -60, -50], "max": [1000, 60, 100]}, "source": "design_part"}
    res = run_check(Context(rs, obstacles=[host], props=[{"item": "M1", "centre_mm": [500, 400, 60], "axis": [0, 0, 1], "radius_mm": 150, "band_mm": 6}]), {**req(), "use_design_parts": True})
    assert not by(res, "deploy.fuselage") and any("host" in n for n in res["notes"])
    assert by(res, "deploy.prop")[0]["status"] == "PASS"


def test_mass_points_bom_canopy_variant_flags(rs):
    res = run_check(Context(rs), req())
    pts = {p["name"]: p for p in res["mass_points"]}
    assert set(pts) == {"Recovery hatch", "Recovery bay", "Parachute"} and pts["Parachute"]["mass_g"] == 300.0
    assert pts["Parachute"]["pos_mm"] == [500.0, 0.0, 60.0 - 85.0]                                      # bay centre: hatch plane - length / 2
    assert pts["Recovery hatch"]["pos_mm"][2] > 60.0 - 1 and pts["Recovery bay"]["pos_mm"][2] < 60.0
    assert {r["part_no"] for r in res["bom"] if r["make_buy"] == "make"} == {"RCV-HATCH", "RCV-BAY"} and all(r["supplier"] is None for r in res["bom"])
    v = res["canopy_variant"]
    assert v["variant_id"] == "recovery_hatch" and v["interface_version"] == 1 and v["opening"]["diameter_mm"] == 96.0 and v["opening"]["normal"] == [0.0, 0.0, 1.0]
    assert v["rim"]["rule_ids"] == ["CNP-RIM-001", "CNP-CAN-001", "CNP-OPN-001"] and v["keep_out_cone"]["rule_id"] == "RCV-DEP-001"
    topics = {f["details"]["topic"] for f in res["findings"] if f["check"].startswith("recovery.flag.")}
    assert topics == {"descent_rate", "deployment_reliability", "attachment_loads", "hatch_retention", "regulatory"}
    assert res["overall"] != "PASS" and res["keepouts"][0]["kind"] == "deployment_cone"


def test_direction_changes_the_frame(rs):
    res = run_check(Context(rs), req(direction="aft", position_mm=[900, 0, 0]))
    assert res["cone"]["axis"] == [1.0, 0.0, 0.0] and res["canopy_variant"]["opening"]["normal"] == [1.0, 0.0, 0.0]


def test_latch_types_and_errors_are_loud(rs):
    for raw, code in [(req(latch_type="velcro"), "RECOVERY_LATCH_INVALID"), (req(direction="sideways"), "RECOVERY_DIRECTION_INVALID"), (req(material_id="nope"), "RECOVERY_MATERIAL_UNKNOWN")]:
        with pytest.raises(RecoveryError) as e:
            run_check(Context(rs), raw)
        assert e.value.code == code and e.value.hint
    bad = req()
    bad["parachute"]["packed_diameter_mm"] = -5
    with pytest.raises(RecoveryError) as e:
        run_check(Context(rs), bad)
    assert "packed_diameter_mm" in e.value.message
    mp = run_check(Context(rs), req(latch_type="magnet_pin"))
    assert any(f["kind"] == "magnet_pocket" for f in mp["parts"]["hatch"]["features"])
    sn = run_check(Context(rs), req(latch_type="snap"))
    assert by(sn, "hatch.latch")[0]["status"] == "WARN"


def test_deterministic_and_dfm(rs):
    a, b = run_check(Context(rs), copy.deepcopy(req())), run_check(Context(rs), copy.deepcopy(req()))
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
    assert input_hash(parse_request(req(), rs), Context(rs)) != input_hash(parse_request(req(position_mm=[501, 0, 60]), rs), Context(rs))
    d = run_check(Context(rs), {**req(), "dfm": True})
    assert d["parts"]["hatch"]["dfm"]["computed"] and d["parts"]["bay"]["dfm"]["plan"]["make_buy"] == "make"
