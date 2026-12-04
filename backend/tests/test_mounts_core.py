"""Mounts (docs/MOUNTS.md): convex distances, request validation, mount sizing, propeller clearance, mass / BOM / flags, determinism.
Expected numbers are worked out by hand in the comments (placeholder rule values of config/rules/mounts.yaml and joints.yaml)."""
import copy
import math

import numpy as np
import pytest

from conftest import CONFIG
from dronecad.mounts import MountError
from dronecad.mounts.check import Context, input_hash, run_check
from dronecad.mounts.convex import Box, cone, cylinder, disc, distance, support_min
from dronecad.mounts.request import mirror_item, parse_request
from dronecad.rules import load_ruleset


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def motor(id="M1", pos=(0, 0, 0), plane=30.0, prop_in=None, prop_mm=300.0, attach=None, **kw):
    pr = {"diameter_in": prop_in} if prop_in else {"diameter_mm": prop_mm}
    pr.update({"mass_g": 20, "plane_height_mm": plane})
    d = {"id": id, "kind": "motor", "position_mm": list(pos), "arm_dir": [-1, 0, 0],
         "motor": {"can_diameter_mm": 41, "can_height_mm": 20, "shaft_diameter_mm": 6, "bolt_pattern": {"type": "circle", "pcd_mm": 25, "count": 4}, "screw": "m3", "thread_depth_mm": 6, "mass_g": 150},
         "prop": pr, "attach": attach or {"type": "tube_clamp", "tube_od_mm": 25}}
    d.update(kw)
    return d


def gear(id="G1", pos=(0, 200, 0), below=60.0, comp=0.0, **kw):
    d = {"id": id, "kind": "gear", "position_mm": list(pos), "leg": {"od_mm": 12, "mass_g": 40}, "wheel": {"radius_mm": 50, "mass_g": 60}, "contact_below_pad_mm": below, "compression_mm": comp,
         "host_pattern": {"type": "rect", "a_mm": 30, "b_mm": 20}, "host_screw": "m3", "host_thickness_mm": 3}
    d.update(kw)
    return d


def R(items, **kw):
    return {"items": items, "use_design_parts": False, "dfm": False, **kw}


def by(res, check):
    return [f for f in res["findings"] if f["check"] == check]


# ------------------------------------------------------------------ convex distance
def test_convex_distances_by_hand():
    box = Box((-10, -10, 40), (10, 10, 50))
    d, _, _ = distance(disc((0, 0, 0), (0, 0, 1), 30.0), box)
    assert d == pytest.approx(40.0, abs=1e-5)                                 # disc plane z=0 to the box floor z=40, inside the footprint
    side = Box((50, -10, -5), (60, 10, 5))
    assert distance(disc((0, 0, 0), (0, 0, 1), 20.0), side)[0] == pytest.approx(30.0, abs=1e-5)       # 50 - 20 in the disc plane
    corner = Box((50, 50, -5), (60, 60, 5))
    assert distance(disc((0, 0, 0), (0, 0, 1), 20.0), corner)[0] == pytest.approx(math.hypot(50 - 20 / math.sqrt(2), 50 - 20 / math.sqrt(2)), abs=1e-5)
    assert distance(disc((0, 0, 0), (0, 0, 1), 20.0, 3.0), Box((0, 0, 1), (5, 5, 9)))[0] == 0.0     # overlaps the 3 mm half band
    assert distance(disc((0, 0, 0), (0, 0, 1), 10.0), disc((0, 0, 50), (0, 0, 1), 10.0))[0] == pytest.approx(50.0, abs=1e-5)
    assert distance(cylinder((0, 0, 0), (0, 0, 1), 10.0, 6.0), Box((0, 0, 20), (1, 1, 30)))[0] == pytest.approx(14.0, abs=1e-5)


def test_support_min_tilted_disc_by_hand():
    # centre z 30, band +-3, radius 153; normal tilted 5 deg: 27 cos5 - 153 sin5
    n = (math.sin(math.radians(5)), 0, math.cos(math.radians(5)))
    assert support_min(disc((0, 0, 30), (0, 0, 1), 153.0, 3.0), n) == pytest.approx(27 * math.cos(math.radians(5)) - 153 * math.sin(math.radians(5)), abs=1e-9)


# ------------------------------------------------------------------ request validation
def test_request_errors_are_loud_with_code_message_hint(rs):
    bad = [({"items": []}, "MOUNT_NO_ITEMS"), ({"items": [motor(screw=1)]}, "MOUNT_INPUT_INVALID"), ({"items": [{**motor(), "kind": "wing"}]}, "MOUNT_INPUT_INVALID")]
    for raw, code in bad:
        with pytest.raises(MountError) as e:
            parse_request(raw, rs)
        assert e.value.code == code and e.value.message and e.value.hint
    m = motor()
    m["motor"]["screw"] = "m9"
    with pytest.raises(MountError) as e:
        parse_request({"items": [m]}, rs)
    assert e.value.code == "MOUNT_SCREW_UNKNOWN" and "m3" in e.value.hint
    m = motor(prop_mm=300)
    m["prop"]["diameter_in"] = 12
    with pytest.raises(MountError):
        parse_request({"items": [m]}, rs)
    m = motor()
    del m["arm_dir"]
    with pytest.raises(MountError) as e:
        parse_request({"items": [m]}, rs)
    assert "arm_dir" in e.value.message
    with pytest.raises(MountError):
        parse_request({"items": [motor(), motor()]}, rs)                       # duplicate id
    with pytest.raises(MountError):
        parse_request({"items": [motor(material_id="carbon_ud")]}, rs)         # not printable on the printer
    with pytest.raises(MountError) as e:
        parse_request({"items": [motor()], "bogus": 1}, rs)
    assert "bogus" in e.value.message


def test_mirror_copy_flips_y_and_gets_an_r_suffix(rs):
    r = parse_request({"items": [motor(pos=(10, -100, 5), mirror_y=True)]}, rs)
    assert [i["id"] for i in r["items"]] == ["M1", "M1R"]
    a, b = r["items"]
    assert b["position_mm"] == [10.0, 100.0, 5.0] and b["arm_dir"][1] == -a["arm_dir"][1] or a["arm_dir"][1] == 0.0
    assert mirror_item(a)["mirrored_from"] == "M1"


def test_inch_prop_is_converted(rs):
    r = parse_request({"items": [motor(prop_in=15, prop_mm=None)]}, rs)
    assert r["items"][0]["prop"]["diameter_mm"] == pytest.approx(381.0)


# ------------------------------------------------------------------ sizing by hand
def test_motor_mount_sizing_by_hand(rs):
    res = run_check(Context(rs), R([motor()]))
    it = res["items"][0]
    info = it["info"]
    # M3 head: 5.5 dia x 3.0 high; pocket radius 2.75 + 0.3 = 3.05, depth 3.0 + 0.3 = 3.3; floor 1.2 -> plate = 3.3 + 1.2 = 4.5 (> 3.0, > 0.08 x 41 = 3.28)
    assert it["thickness_mm"] == 4.5 and info["pocket_diameter_mm"] == 6.1 and info["floor_mm"] == 1.2
    # JNT-ED-007: 2.5 x 3 mm = 7.5 mm edge distance; pcd 25 -> hole radius 12.5 -> plate radius 20
    assert info["plate_radius_mm"] == 20.0 and info["bolts_mm"][0] == [12.5, 0.0]
    assert any(c["rule_id"] == "JNT-ED-007" and c["mm"] == 7.5 for c in it["contributions"])
    assert info["centre_bore_mm"] == 8.0                                      # shaft 6 + 2 x 1.0
    # screw: floor 1.2 + engagement 1 x 3 = 4.2 -> stocked 5 mm; window top 1.2 + 6 - 0.5 = 6.7: 5 fits, 3.8 mm into the motor
    assert info["screw"] == "m3" and info["screw_length_mm"] == 5.0
    assert by(res, "mount.screw_length")[0]["status"] == "PASS"
    # prop plane = 4.5 + 20 + 3 default gap is only used when none is typed (here typed 30)
    assert info["prop_plane_height_mm"] == 30.0
    # clamp: bore 25 + 2 x 0.2; wall 3; saddle begins at the plate radius 20 (pocket reach 15.55 + 3 = 18.55 < 20); length 1.5 x 25 = 37.5
    c = info["clamp"]
    assert c["bore_diameter_mm"] == 25.4 and c["saddle_start_mm"] == 20.0 and c["saddle_length_mm"] == 37.5 and c["saddle_width_mm"] == 31.4
    # height = wall 3 + bore 25.4 + lip (2 x (1.5 + 0.2) + 2 x 0.8 = 5.0)
    assert c["saddle_height_mm"] == 33.4
    # every feature and finding traces to a rule id
    assert all(f["rule_id"] for f in it["features"]) and all(f["rule_id"] or f["check"] == "mount.cg" for f in res["findings"] if f["check"] != "mount.cg.after")
    assert it["dfm"].get("skipped")


def test_screw_longer_than_the_thread_depth_fails_and_missing_depth_warns(rs):
    m = motor()
    m["motor"]["thread_depth_mm"] = 3.0                                       # window top 1.2 + 3 - 0.5 = 3.7 < engagement 4.2
    res = run_check(Context(rs), R([m]))
    f = by(res, "mount.screw_length")[0]
    assert f["status"] == "FAIL" and f["rule_id"] == "MNT-MOT-001" and "bottom out" in f["suggested_fix"]
    m2 = motor()
    del m2["motor"]["thread_depth_mm"]
    f2 = by(run_check(Context(rs), R([m2])), "mount.screw_length")[0]
    assert f2["status"] == "WARN" and "thread depth" in f2["message"]


def test_flange_mount_host_bolts_and_gap(rs):
    fl = {"type": "flange", "host_pattern": {"type": "rect", "a_mm": 60, "b_mm": 40}, "host_screw": "m4", "host_thickness_mm": 3}
    res = run_check(Context(rs), R([motor(attach=fl)]))
    it = res["items"][0]
    assert it["info"]["host"]["screw"] == "m4" and len(it["info"]["host"]["holes_mm"]) == 4
    assert by(res, "mount.host_bolts") == [] or by(res, "mount.host_bolts")[0]["status"] in ("PASS", "FAIL")
    tight = {"type": "flange", "host_pattern": {"type": "rect", "a_mm": 20, "b_mm": 20}, "host_screw": "m4"}
    r2 = run_check(Context(rs), R([motor(attach=tight)]))
    assert any(f["status"] == "FAIL" and f["check"] in ("mount.host_bolts", "mount.host_bolt_access") for f in r2["findings"])


def test_gear_mount_sizing_by_hand(rs):
    res = run_check(Context(rs), R([gear()]))
    it = res["items"][0]
    # pad 3 mm; hole edge 7.5: a 30 x 20 pattern -> pad 45 x 35; socket OD = 12 + 0.4 + 6 = 18.4, depth 2 x 12 = 24
    assert it["thickness_mm"] == 3.0 and it["info"]["pad"] == {"x_mm": 45.0, "y_mm": 35.0}
    assert it["info"]["socket_outer_diameter_mm"] == 18.4 and it["info"]["socket_depth_mm"] == 24.0
    assert by(res, "mount.host_bolts")[0]["status"] == "PASS"


# ------------------------------------------------------------------ propeller clearance
def test_prop_clearance_by_hand(rs):
    # disc radius 150 x 1.02 = 153, band +-3 at z 30; boxes in the disc band
    obs = [{"name": "far", "kind": "fuselage", "box_mm": [200, -50, 20, 300, 50, 40]},           # 47 mm -> PASS (need 10, warn below 12)
           {"name": "close", "kind": "wing", "box_mm": [164, -50, 20, 300, 50, 40]},              # 11 mm -> WARN
           {"name": "touch", "kind": "tail", "box_mm": [160, -50, 20, 300, 50, 40]},              # 7 mm -> FAIL
           {"name": "gps", "kind": "antenna", "box_mm": [170, -10, 20, 180, 10, 40]},            # 17 mm -> FAIL (antenna needs 25)
           {"name": "above", "kind": "canopy", "box_mm": [-10, -10, 40, 10, 10, 50]}]            # disc top 33 -> 7 mm -> FAIL
    res = run_check(Context(rs), R([motor()], obstacles=obs))
    st = {f["details"]["obstacle"]: (f["status"], f["details"]["distance_mm"], f["details"]["required_mm"]) for f in res["findings"] if f["check"].startswith("prop.") and "obstacle" in f["details"]}
    assert st["far"] == ("PASS", 47.0, 10.0) and st["close"] == ("WARN", 11.0, 10.0) and st["touch"] == ("FAIL", 7.0, 10.0)
    assert st["gps"] == ("FAIL", 17.0, 25.0) and st["above"] == ("FAIL", 7.0, 10.0)
    assert all(f["rule_id"] == "MNT-CLR-001" for f in res["findings"] if f["check"].startswith("prop."))


def test_prop_to_prop_and_overlap(rs):
    res = run_check(Context(rs), R([motor("A"), motor("B", pos=(0, 400, 0)), motor("C", pos=(0, 300, 0))]))
    pp = {tuple(f["details"]["items"]): f for f in res["findings"] if f["check"] == "prop.prop"}
    assert pp[("A", "B")]["status"] == "PASS" and pp[("A", "B")]["details"]["distance_mm"] == 94.0          # 400 - 2 x 153
    assert pp[("A", "C")]["status"] == "FAIL" and pp[("A", "C")]["details"]["distance_mm"] == 0.0           # discs 300 apart overlap (306)


def test_ground_clearance_at_gear_compression_by_hand(rs):
    res = run_check(Context(rs), R([motor(), gear()]))
    g = by(res, "prop.ground")[0]
    # ground = lowest contact z = 0 - 60 = -60; compression 0; roll right worst: 27 cos5 - 153 sin5 - (200 sin5 - 60 cos5) = 55.903
    assert g["details"]["case"] == "roll right" and g["details"]["height_mm"] == pytest.approx(55.9, abs=0.01) and g["status"] == "WARN"      # need 50, warn below 60
    assert res["clearance"]["ground"]["z_mm"] == -60.0
    # compression 20 mm lifts the ground by 20 along Z: 20 cos5 off the tilted-plane height -> 35.98: FAIL
    r2 = run_check(Context(rs), R([motor(), gear(comp=20.0)]))
    g2 = by(r2, "prop.ground")[0]
    assert g2["status"] == "FAIL" and g2["details"]["height_mm"] == pytest.approx(55.903 - 20 * math.cos(math.radians(5)), abs=0.01) and g2["details"]["compression_mm"] == 20.0
    # no gear and no ground_z: a loud WARN, not silence
    r3 = run_check(Context(rs), R([motor()]))
    assert by(r3, "prop.ground")[0]["status"] == "WARN" and "ground reference" in by(r3, "prop.ground")[0]["message"]
    r4 = run_check(Context(rs), R([motor()], ground_z_mm=-100.0))
    assert by(r4, "prop.ground")[0]["details"]["height_mm"] > 100


def test_host_part_containing_the_mount_is_not_an_obstacle(rs):
    host = {"name": "Fuselage (F-1)", "kind": "fuselage", "box_mm": {"min": [-100, -100, -100], "max": [100, 100, 100]}, "source": "design_part"}
    res = run_check(Context(rs, obstacles=[host]), {"items": [motor()], "dfm": False})
    assert not [f for f in res["findings"] if f["check"] == "prop.fuselage"]
    assert any("host" in n for n in res["notes"])


# ------------------------------------------------------------------ mass, BOM, keep-outs, flags
def test_mass_points_bom_keepouts_flags(rs):
    res = run_check(Context(rs), R([motor(), gear()]))
    pts = {p["name"]: p for p in res["mass_points"]}
    assert set(pts) == {"Mount M1", "Motor M1", "Prop M1", "Mount G1", "Leg G1", "Wheel G1"}
    # motor: plate 4.5 + can 20 / 2 along thrust +Z; prop at the typed plane 30; leg at pad 3 + leg_length 60 / 2
    assert pts["Motor M1"]["mass_g"] == 150.0 and pts["Motor M1"]["pos_mm"][2] == 14.5 and pts["Prop M1"]["pos_mm"][2] == 30.0
    assert pts["Leg G1"]["pos_mm"][2] == pytest.approx(-(3.0 + 30.0), abs=0.01) and pts["Wheel G1"]["pos_mm"][2] == pytest.approx(-(60 - 50), abs=0.01)
    assert all(p["rule_id"] for p in res["mass_points"])
    # screws are counted in the mount's point mass: 4 x M3 x 5 mm = 4 x 0.8 x 5 / 12 g + 2 pinch (M3 x 30 + nut)
    assert pts["Mount M1"]["mass_g"] > res["items"][0]["mass_g"]
    make = [r for r in res["bom"] if r["make_buy"] == "make"]
    buy = [r for r in res["bom"] if r["make_buy"] == "buy"]
    assert {r["part_no"] for r in make} == {"MNT-M1", "MNT-G1"} and all(r["supplier"] is None for r in res["bom"])
    assert any("Motor" in r["name"] and r["mass_g_each"] == 150.0 and r["rule_id"] is None for r in buy)
    kinds = {k["kind"] for k in res["keepouts"]}
    assert {"mount", "motor", "prop_disc", "wheel_sweep"} <= kinds and all(k["rule_id"] for k in res["keepouts"])
    prop = next(k for k in res["keepouts"] if k["kind"] == "prop_disc")
    assert prop["radius_mm"] == 153.0 and prop["box_mm"]["max"][2] == 33.0 and prop["box_mm"]["min"][2] == 27.0
    topics = {f["details"]["topic"] for f in res["findings"] if f["check"].startswith("mount.flag.")}
    assert topics == {"thrust_load_path", "vibration", "motor_heat", "fastener_retention", "prop_strike"}
    assert all(f["status"] == "WARN" for f in res["findings"] if f["check"].startswith("mount.flag."))
    assert res["overall"] != "PASS" and "NOT" in res["disclaimer"].upper() or "Not a structural" in res["disclaimer"]


def test_double_count_warn_for_user_point_masses(rs):
    from dronecad.mass.balance import PointMass
    res = run_check(Context(rs, point_masses=[PointMass("Motor front", 0.15, (0.1, 0.2, 0.0))]), R([motor()]))
    assert any(f["check"] == "mount.double_count" and f["status"] == "WARN" for f in res["findings"])


def test_deterministic_and_input_hash(rs):
    raw = R([motor(), gear()], obstacles=[{"name": "f", "kind": "fuselage", "box_mm": [200, -50, 20, 300, 50, 40]}])
    a, b = run_check(Context(rs), copy.deepcopy(raw)), run_check(Context(rs), copy.deepcopy(raw))
    import json
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
    h1 = input_hash(parse_request(copy.deepcopy(raw), rs), Context(rs))
    raw2 = copy.deepcopy(raw)
    raw2["items"][0]["position_mm"] = [1, 0, 0]
    assert h1 != input_hash(parse_request(raw2, rs), Context(rs))


def test_rules_missing_is_loud(rs):
    import dataclasses
    broken = dataclasses.replace(rs, mounts=None) if dataclasses.is_dataclass(rs) else None
    if broken is None:
        pytest.skip("RuleSet is not a dataclass")
    with pytest.raises(Exception) as e:
        run_check(Context(broken), R([motor()]))
    assert getattr(e.value, "code", "") == "MOUNTS_RULES_MISSING"


def test_dfm_runs_through_the_existing_path(rs):
    res = run_check(Context(rs), {"items": [gear()], "use_design_parts": False, "dfm": True})
    d = res["items"][0]["dfm"]
    assert d["computed"] and d["orientation"]["build_direction"] and d["plan"]["chosen_process"] == "fdm_farm" and d["plan"]["make_buy"] == "make"
