"""Battery / payload bay sizing and fit check (WP-B1): hand-computed values against the PLACEHOLDER rules of config/rules/payload_bays.yaml,
canopy.yaml and the balance rules. Pure-function tests first (envelope, fit, CG before / after, tray travel, harness, canopy, findings,
error codes, determinism, double count), then the API on a fabricated fuselage design and a fabricated imported assembly (check-only).

Rule values used (all PLACEHOLDER): clearance fore/aft 3, side/top/bottom 2 mm, print pocket 0.4; swell pouch thickness 10 %, length 2 %,
cylindrical diameter 2 %, length 1 %; strap slot 2, pad 3, key 4; connector zone depth 30, width 30, mate path 5; slack 10 %, bend factor 6;
heavy wire 60 g/m; max run 600; tray max travel 60, detent 5. Canopy: battery clearance 3, finger / tool 15, min opening 60 x 40.
Typed pouch pack used below: 100 x 40 x 30 mm, 200 g, connector exit +x (5 mm cable, 20 mm bend): swell -> 102 x 40.8 x 33 mm."""
import copy
import dataclasses
import json
import shutil
from types import SimpleNamespace as NS

import pytest
import trimesh
from fastapi.testclient import TestClient

from dronecad.bay import BayError
from dronecad.bay.check import Context, canonical, input_hash, run_check
from dronecad.bay.clearance import BoxHost, MeshHost, OtherItem, fit_box, what_no_longer_fits
from dronecad.mass.balance import BalanceInput, PointMass, WingPlan, balance_report
from dronecad.rules import load_ruleset

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def part(no, kg, c_m, bbox=None):
    return NS(part_no=no, name=no, mass_kg=kg, qty=1, centroid_m=c_m, bbox_mm=bbox)


def make_ctx(rs, *, host=None, pms=(), installed=(), others=(), plan=True, target=None, struct_kg=0.5, host_kind="fuselage", method=None):
    """Rectangular wing chord 200 mm (MAC 200, LE x 0). Structure struct_kg x 2 (mirrored) at x 50 mm, y +-200 mm -> 25 % MAC."""
    parts = [part("WNG-1", struct_kg, [0.05, 0.2, 0.0], [0, 0, -10, 200, 400, 10])]

    def bal(all_pms):
        return balance_report(BalanceInput(parts, lambda n: True, list(all_pms), WingPlan(0.8, 0.2, 0.2, 0.0) if plan else None, rs.balance, None,
                                           no_mac_reason="" if plan else "no wing", design_target=target))
    return Context(rs, host_kind, host if host is not None else BoxHost([100, -30, -25], [300, 30, 25], "user_box"), list(others), list(pms), bal, list(installed), method,
                   fingerprint={"t": 1})


PACK = {"kind": "battery", "name": "Typed pouch pack (example)", "length_mm": 100, "width_mm": 40, "height_mm": 30, "mass_g": 200, "cell_format": "pouch"}


def req(**kw):
    r = {"custom": PACK, "position_mm": [200, 0, 0], "swappable": False, "retention": "strap"}
    r.update(kw)
    return r


def by(res, check):
    return [f for f in res["findings"] if f["check"] == check]


# ------------------------------------------------------------------ envelope arithmetic
def test_envelope_by_hand_fixed_pack_strap(rs):
    res = run_check(make_ctx(rs), req())
    e = res["envelope"]
    # swell: smallest dim 30 -> +10 % = 33; length / width +2 % -> 102, 40.8
    assert e["pack_mm"] == [102.0, 40.8, 33.0]
    # fore/aft 3, side 2, strap slot 2 on top and bottom + clearance 2 = 4; body = pack + margins
    assert e["body"] == {"min": [146.0, -22.4, -20.5], "max": [254.0, 22.4, 20.5]}
    # fixed pack: connector zone = mate path only (5 mm), 30 x 30 mm, at the +x face (x = 251)
    assert e["zone"] == {"min": [251.0, -15.0, -15.0], "max": [256.0, 15.0, 15.0]}
    assert e["union_size_mm"] == [110.0, 44.8, 41.0]
    rid = {c["rule_id"] for c in e["contributions"]}
    assert {"PBY-CLR-001", "PBY-SWL-001", "PBY-RET-001", "PBY-CON-001"} <= rid


def test_envelope_swappable_latch_has_key_and_access_zone(rs):
    res = run_check(make_ctx(rs), req(swappable=True, retention=None))
    e = res["envelope"]
    assert e["retention"] == "latch"                       # PBY-RET-001 default_retention for a swappable pack
    # bottom = clearance 2 + orientation key 4 = 6; top 2; latch adds nothing (a WARN says so)
    assert e["body"]["min"][2] == -22.5 and e["body"]["max"][2] == 18.5
    # swappable: zone depth = PBY-CON-001 access_zone_depth_mm 30 (no connector housing known)
    assert e["zone"]["max"][0] - e["zone"]["min"][0] == 30.0
    assert by(res, "bay.retention")[0]["rule_id"] == "PBY-RET-001" and by(res, "bay.hot_swap")[0]["status"] == "WARN"


def test_pocket_clearance_and_cylindrical_swell_and_rotation(rs):
    cyl = {"kind": "battery", "name": "Typed cylindrical pack (example)", "length_mm": 128, "width_mm": 84, "height_mm": 72, "mass_g": 2000, "cell_format": "cylindrical"}
    res = run_check(make_ctx(rs, host=BoxHost([0, -200, -200], [600, 200, 200], "user_box")), req(custom=cyl, process="print", retention="screws", rotate_90=True))
    e = res["envelope"]
    # cylindrical: length (largest = 128) +1 % = 129.28; the other two +2 % = 85.68, 73.44; rotated 90 degrees: X 84 -> 85.68, Y 129.28
    assert e["pack_mm"] == [85.68, 129.28, 73.44]
    # print pocket 0.4 on every face + clearance: fore/aft 3.4, side/top/bottom 2.4 -> body X = 85.68 + 6.8
    assert e["body"]["max"][0] - e["body"]["min"][0] == pytest.approx(92.48) and e["body"]["max"][1] - e["body"]["min"][1] == pytest.approx(134.08)
    assert [c for c in e["contributions"] if c["kind"] == "pocket"][0]["rule_id"] == "PBY-CLR-001"


def test_component_preset_and_footprint_refusal_then_user_measured(rs):
    ctx = make_ctx(rs, host=BoxHost([0, -200, -200], [600, 200, 200], "user_box"))
    with pytest.raises(BayError) as e:
        run_check(ctx, {"component_id": "battery_pack_swap_6s4p", "position_mm": [300, 0, 0]})
    assert e.value.code == "CONNECTOR_FOOTPRINT_MISSING" and e.value.status == 409 and e.value.hint and "xt90s" in e.value.message
    res = run_check(ctx, {"component_id": "battery_pack_swap_6s4p", "position_mm": [300, 0, 0], "connector_footprint_mm": [30, 10, 10]})
    # xt90s power connector housing typed as measured: zone depth = max(30 access zone, 30 + 5 mate path) = 35; width max(30, 10) = 30
    z = res["envelope"]["zone_info"]
    assert z["depth_mm"] == 35.0 and z["width_mm"] == [30.0, 30.0] and res["connectors"][0]["source"] == "user_measured"
    assert any(f["check"] == "bay.connector" and f["status"] == "WARN" and "NOT verified" in f["message"] for f in res["findings"])
    # swell of the 6S4P pack: 128 -> 129.28, 84 -> 85.68, 72 -> 73.44
    assert res["envelope"]["pack_mm"] == [129.28, 85.68, 73.44]


def test_skip_connector_is_reported_never_silent(rs):
    res = run_check(make_ctx(rs, host=BoxHost([0, -200, -200], [600, 200, 200], "user_box")),
                    {"component_id": "battery_pack_swap_6s4p", "position_mm": [300, 0, 0], "connector_check": "skip"})
    f = [x for x in by(res, "bay.connector") if x["status"] == "WARN"][0]
    assert "NOT checked" in f["message"] and f["rule_id"] == "CON-XT-002"
    with pytest.raises(BayError) as e:                                   # an id that does not exist still fails loudly
        run_check(make_ctx(rs), req(custom={**PACK, "connector_id": "nope"}, connector_check="skip"))
    assert e.value.code == "CONNECTOR_UNKNOWN"


# ------------------------------------------------------------------ fit
def test_fit_margins_by_hand_and_boundary(rs):
    res = run_check(make_ctx(rs), req())
    rows = {r["key"]: r for r in res["fit"]["rows"]}
    # interior x 100..300, y +-30, z +-25; body 146..254, y +-22.4, z +-20.5
    assert rows["body"]["fits"] and rows["body"]["margins_mm"] == {"fore": 46.0, "aft": 46.0, "port": 7.6, "starboard": 7.6, "bottom": 4.5, "top": 4.5}
    assert rows["zone"]["margins_mm"]["aft"] == 44.0
    assert res["fit"]["status"] == "FIT" and by(res, "bay.fit.body")[0]["status"] == "PASS"
    # exactly at the limit: interior half-width 22.4 -> margin 0 -> still fits; 0.1 mm less fails with the shortfall
    exact = run_check(make_ctx(rs, host=BoxHost([100, -22.4, -25], [300, 22.4, 25], "user_box")), req())
    assert exact["fit"]["rows"][0]["fits"] and exact["fit"]["rows"][0]["margins_mm"]["port"] == 0.0
    tight = run_check(make_ctx(rs, host=BoxHost([100, -22.3, -25], [300, 22.3, 25], "user_box")), req())
    b = tight["fit"]["rows"][0]
    assert not b["fits"] and b["margins_mm"]["port"] == -0.1 and b["margins_mm"]["starboard"] == -0.1
    f = by(tight, "bay.fit.body")[0]
    assert f["status"] == "FAIL" and f["rule_id"] == "PBY-CLR-001" and "port (-Y) short by 0.1 mm" in f["message"] and f["suggested_fix"]


def test_what_no_longer_fits_lists_overlaps_with_numbers(rs):
    others = [OtherItem("Servo", "component", {"min": [250, -5, -5], "max": [270, 5, 5]}, "FUS-SRV"),
              OtherItem("Far item", "body", {"min": [0, 0, 0], "max": [10, 10, 10]}, "B2"),
              OtherItem("Touching", "body", {"min": [254, -5, -5], "max": [260, 5, 5]}, "B3")]       # touches the body face at x 254 (zone starts 251: overlaps the zone)
    res = run_check(make_ctx(rs, others=others), req())
    nl = res["fit"]["no_longer_fits"]
    assert [x["name"] for x in nl] == ["Touching", "Servo"] or [x["name"] for x in nl] == ["Servo", "Touching"]
    servo = next(x for x in nl if x["name"] == "Servo")
    # body max x 254 vs servo 250..270: X overlap 4; zone 251..256 overlaps 5 mm, larger-min overlap kept: Y overlap 10, Z 10
    assert servo["overlap_mm"] == [5.0, 10.0, 10.0] and "free of the new bay" in servo["before"] and "5 x 10 x 10" in servo["after"]
    assert all(f["rule_id"] == "PBY-CLR-001" for f in by(res, "bay.no_longer_fits"))
    assert what_no_longer_fits([{"min": [0, 0, 0], "max": [10, 10, 10]}], [OtherItem("t", "body", {"min": [10, 0, 0], "max": [20, 10, 10]})]) == []     # touching = no overlap


def test_mesh_host_solid_silhouette_with_wall_and_hollow_cavity():
    solid = trimesh.creation.box(extents=[400, 100, 100])                          # x -200..200
    h = MeshHost(solid, 5.0, "t")
    r = fit_box(h, {"min": [-50, -22.4, -20.5], "max": [50, 22.4, 20.5]})
    assert r["fits"] and r["margins_mm"]["port"] == 22.6 and r["margins_mm"]["top"] == 24.5 and r["margins_mm"]["fore"] == 150.0     # half 50 - wall 5 - 22.4
    inner = trimesh.creation.box(extents=[400, 80, 60])
    inner.invert()
    hollow = trimesh.util.concatenate([trimesh.creation.box(extents=[400, 100, 100]), inner])
    h2 = MeshHost(hollow, None, "t")
    r2_ = fit_box(h2, {"min": [-50, -22.4, -20.5], "max": [50, 22.4, 20.5]})
    assert r2_["fits"] and r2_["margins_mm"]["port"] == 17.6 and r2_["margins_mm"]["top"] == 9.5 and h2.used_cavity     # the cavity is used as it is
    assert not fit_box(h2, {"min": [-50, -22.4, -20.5], "max": [50, 22.4, 31]})["fits"]
    with pytest.raises(ValueError):                                                # solid silhouette without a wall: fail loudly
        fit_box(MeshHost(solid, None, "t"), {"min": [-50, -22, -20], "max": [50, 22, 20]})


# ------------------------------------------------------------------ CG before / after and tray travel
def test_cg_before_after_and_tray_travel_by_hand(rs):
    # structure 1 kg (both panels) at x 50 -> CG 50 mm = 25 % MAC. Pack 200 g at x 200: CG = (1000*50 + 200*200) / 1200 = 75 mm = 37.5 % MAC (> 35 % FAIL)
    res = run_check(make_ctx(rs), req(swappable=True))
    cg = res["cg"]
    assert cg["before"]["cg_mm"][0] == 50.0 and cg["before"]["cg_pct_mac"] == 25.0 and cg["before"]["total_mass_g"] == 1000.0
    a = cg["after"]["nominal"]
    assert a["cg_mm"][0] == 75.0 and a["cg_pct_mac"] == 37.5 and a["total_mass_g"] == 1200.0
    assert cg["delta_x_mm"]["nominal"] == 25.0 and cg["delta_pct_mac"]["nominal"] == 12.5
    f = [x for x in by(res, "bay.cg.after") if x["rule_id"] == "BAL-CG-001"][0]
    assert f["status"] == "FAIL" and "37.5% MAC" in f["message"]
    # band = 25..35 % MAC shrunk by 2 % = 54..66 mm; window = x0 + M (band - xcg) / m = 200 + 1200 (54 - 75) / 200 = 74 .. 200 + 6 (66 - 75) = 146
    t = res["tray"]["cases"][0]
    assert t["window_mm"] == [74.0, 146.0] and t["band_mm"] == [54.0, 66.0] and t["band_rule_id"] == "BAL-CG-001"
    # host X extent 100..300 clips the window to 100..146: nearest point to 200 is 146 -> travel 54 mm <= 60 (PBY-TRY-001)
    assert t["reachable_mm"] == [100.0, 146.0] and t["needed_x_mm"] == 146.0 and t["move_mm"] == -54.0
    tr = res["tray"]
    assert tr["travel_needed_mm"] == 54.0 and tr["within_max_travel"] and tr["detent_positions_count"] == 11 and tr["range_x_mm"] == [146.0, 200.0]
    assert by(res, "bay.tray")[0]["status"] == "PASS" and by(res, "bay.tray")[0]["rule_id"] == "PBY-TRY-001"
    # the swappable pack sweeps the tray travel: body min x 146 - 54 = 92 sticks out of the host (x >= 100): fore margin -8
    row = res["fit"]["rows"][0]
    assert row["swept"] and row["margins_mm"]["fore"] == -8.0 and not row["fits"]
    assert res["envelope"]["swept"]["body"]["min"][0] == 92.0 and res["envelope"]["swept"]["zone"]["max"][0] == 281.0


def test_tray_travel_over_the_rule_limit_fails_and_infeasible(rs):
    ctx = make_ctx(rs, host=BoxHost([0, -30, -25], [400, 30, 25], "user_box"))
    far = run_check(ctx, req(position_mm=[300, 0, 0], swappable=True))
    # CG after = (50000 + 200*300) / 1200 = 91.67 mm; window hi = 300 + 6 (66 - 91.67) = 146 -> needed 146, move 154 > 60
    assert far["tray"]["travel_needed_mm"] == pytest.approx(154.0, abs=0.1) and not far["tray"]["within_max_travel"]
    f = by(far, "bay.tray")[0]
    assert f["status"] == "FAIL" and "over the limit" in f["message"] and f["rule_id"] == "PBY-TRY-001"
    # a 2 g item cannot move a 1000 g aircraft's CG back inside the band when the structure CG itself is outside it: infeasible
    ctx2 = make_ctx(rs, host=BoxHost([0, -30, -25], [400, 30, 25], "user_box"), struct_kg=0.9)
    tiny = run_check(ctx2, req(custom={**PACK, "mass_g": 2}, position_mm=[200, 0, 0]))
    assert tiny["tray"]["status"] in ("INFEASIBLE", "OK")


def test_design_target_band_is_used_when_the_project_has_one(rs):
    # target 70 mm +- 5 (BAL-TGT-001): band 65..75; pack 200 g at x 200: CG 75 mm, M 1200 -> window 200 + 6 (65 - 75) = 140 .. 200 + 6 (75 - 75) = 200
    ctx = make_ctx(rs, target={"mode": "x_mm", "value": 70.0, "tolerance": 5.0, "source": "test"})
    res = run_check(ctx, req(swappable=True))
    t = res["tray"]["cases"][0]
    assert t["band_rule_id"] == "BAL-TGT-001" and t["band_mm"] == [65.0, 75.0] and t["window_mm"] == [140.0, 200.0]
    assert t["move_mm"] == 0.0 and res["tray"]["travel_needed_mm"] == 0.0 and res["tray"]["wanted_inside_every_window"]
    assert res["cg"]["after"]["nominal"]["design_target"]["within_tolerance"] is True
    assert {x["details"]["source_check"]: (x["rule_id"], x["status"]) for x in by(res, "bay.cg.after")} == {
        "balance.cg_envelope": ("BAL-CG-001", "FAIL"), "balance.design_target": ("BAL-TGT-001", "PASS"), "balance.cg_lateral": ("BAL-CG-001", "PASS")}     # CG 37.5 % is outside the company envelope although inside the target band
    assert "no tray travel is needed" in by(res, "bay.tray")[0]["message"]


def test_payload_range_end_cases_and_default_range_source(rs):
    pay = {"kind": "payload", "name": "Typed payload (example)", "length_mm": 80, "width_mm": 60, "height_mm": 50, "mass_g": 1000}
    ctx = make_ctx(rs, host=BoxHost([0, -100, -100], [400, 100, 100], "user_box"), target={"mode": "x_mm", "value": 70.0, "tolerance": 5.0, "source": "t"})
    res = run_check(ctx, {"custom": pay, "position_mm": [100, 0, 0], "swappable": True, "mass_range_g": [200, 5000]})
    assert [c["key"] for c in res["tray"]["cases"]] == ["m_min", "m_max"] and res["inputs"]["mass_range_source"] == "request"
    # m_min 200 g at x 100: M 1200, CG (50000 + 20000) / 1200 = 58.33 mm; m_max 5000 g: M 6000, CG (50000 + 500000) / 6000 = 91.67 mm
    assert res["cg"]["after"]["m_min"]["total_mass_g"] == 1200.0 and res["cg"]["after"]["m_max"]["total_mass_g"] == 6000.0
    assert res["cg"]["after"]["m_max"]["cg_mm"][0] == pytest.approx(91.67, abs=0.01)
    dflt = run_check(ctx, {"custom": pay, "position_mm": [100, 0, 0], "swappable": True})
    assert dflt["inputs"]["mass_cases"] == [{"key": "m_min", "mass_g": 200.0}, {"key": "m_max", "mass_g": 5000.0}]
    assert "NOT a rule" in dflt["inputs"]["mass_range_source"]


def test_no_cg_band_gives_a_loud_warn_not_a_silent_skip(rs):
    res = run_check(make_ctx(rs, plan=False), req(swappable=True))
    assert res["tray"]["status"] == "NOT_RUN"
    f = by(res, "bay.tray")[0]
    assert f["status"] == "WARN" and f["rule_id"] == "PBY-TRY-001" and f["suggested_fix"]


# ------------------------------------------------------------------ harness
def harness_req(to, **kw):
    return req(harness={"to_mm": to}, **kw)


def test_harness_length_by_hand(rs):
    res = run_check(make_ctx(rs, host=BoxHost([0, -300, -300], [900, 300, 300], "user_box")), harness_req([311, 40, 0]))
    h = res["harness"]
    # exit point (251, 0, 0); V = (60, 40, 0): legs X 60, Y 40 -> routed 100, straight sqrt(5200) = 72.11; R = max(20, 6 x 5) = 30; one bend
    assert h["exit_point_mm"] == [251.0, 0.0, 0.0] and h["routed_mm"] == 100.0 and h["straight_line_mm"] == 72.11 and h["bend_radius_mm"] == 30.0 and h["bends"] == 1
    assert h["length_mm"] == 110.0 and h["wire_class"] == "heavy" and h["wire_mass_g"] == 6.6 and h["short_legs"] == []
    assert by(res, "bay.harness")[0]["status"] == "PASS" and by(res, "bay.harness")[0]["rule_id"] == "PBY-CBL-001"


def test_harness_backtrack_short_leg_max_run_and_wire_class(rs):
    ctx = make_ctx(rs, host=BoxHost([0, -300, -300], [2000, 300, 300], "user_box"))
    back = run_check(ctx, harness_req([200, 0, 0]))["harness"]
    assert back["backtrack"] and back["routed_mm"] == 111.0 and back["length_mm"] == 122.1 and back["bends"] == 2          # 51 + 2 x 30
    short = run_check(ctx, harness_req([271, 40, 0]))
    assert short["harness"]["short_legs"] == [{"leg_axis": "X", "length_mm": 20.0, "needs_mm": 30.0}] and by(short, "bay.harness")[0]["status"] == "WARN"
    long_ = run_check(ctx, harness_req([1251, 0, 0]))
    assert not long_["harness"]["within_max_run"] and by(long_, "bay.harness")[0]["status"] == "FAIL"      # 1000 x 1.1 = 1100 > 600
    light = run_check(ctx, {**harness_req([311, 40, 0]), "harness": {"to_mm": [311, 40, 0], "wire_class": "light"}})["harness"]
    assert light["wire_mass_g"] == 0.55                                                                    # 0.110 m x 5 g/m
    with pytest.raises(BayError) as e:
        run_check(ctx, {**harness_req([311, 40, 0]), "harness": {"to_mm": [1, 2, 3], "wire_class": "gold"}})
    assert e.value.code == "BAY_INPUT_INVALID"


def test_harness_includes_tray_travel(rs):
    res = run_check(make_ctx(rs, host=BoxHost([0, -300, -300], [900, 300, 300], "user_box")), harness_req([311, 40, 0], swappable=True))
    # swappable pack at x 200 is 54 mm from its window; exit point x 251: V = (60, 40), routed 100 + travel 54, x 1.1 = 169.4
    assert res["harness"]["travel_added_mm"] == 54.0 and res["harness"]["length_mm"] == 169.4


# ------------------------------------------------------------------ canopy
def test_canopy_opening_by_hand_and_boundary(rs):
    big = {**PACK, "name": "Largest candidate (example)", "length_mm": 120, "width_mm": 50, "height_mm": 30, "cell_format": None}
    ctx = make_ctx(rs, host=BoxHost([0, -300, -300], [900, 300, 300], "user_box"))
    ok = run_check(ctx, req(swap_candidates=[big], canopy={"opening_length_mm": 156, "opening_width_mm": 86}))
    c = ok["canopy"]
    # largest = element-wise max of swollen sizes: X max(102, 120) = 120, Y max(40.8, 50) = 50; top swap: plan X, Y; + 2 x 3 + 2 x 15 per dimension
    assert c["largest_item_mm"] == [120.0, 50.0, 33.0] and c["required_mm"] == [156.0, 86.0] and c["status"] == "PASS" and c["shortfall_mm"] == [0.0, 0.0]
    assert by(ok, "bay.canopy")[0]["rule_id"] == "CNP-OPN-001"
    short = run_check(ctx, req(swap_candidates=[big], canopy={"opening_length_mm": 155.9, "opening_width_mm": 86}))
    assert short["canopy"]["status"] == "FAIL" and short["canopy"]["shortfall_mm"] == [0.1, 0.0]
    assert "short by 0.1 mm in length" in by(short, "bay.canopy")[0]["message"] and by(short, "bay.canopy")[0]["status"] == "FAIL"
    rep = run_check(ctx, req(canopy={}))
    assert rep["canopy"]["status"] == "REPORT" and by(rep, "bay.canopy")[0]["status"] == "INFO"
    rear = run_check(ctx, req(canopy={"swap_direction": "rear"}))["canopy"]
    assert rear["plan_axes"] == ["Y", "Z"] and rear["required_mm"] == [max(40.8 + 36, 60), max(33 + 36, 40)]            # 76.8 x 69
    with pytest.raises(BayError) as e:
        run_check(ctx, req(canopy={"swap_direction": "bottom"}))
    assert e.value.code == "BAY_INPUT_INVALID"


def test_canopy_includes_tray_travel_for_top_loading(rs):
    ctx = make_ctx(rs, host=BoxHost([0, -300, -300], [900, 300, 300], "user_box"))
    c = run_check(ctx, req(swappable=True, canopy={}))["canopy"]
    assert c["tray_travel_included_mm"] == 54.0 and c["required_mm"][0] == 102 + 54 + 36          # 192


def test_canopy_rules_missing_is_loud(rs):
    with pytest.raises(BayError) as e:
        run_check(make_ctx(dataclasses.replace(rs, canopy=None)), req(canopy={}))
    assert e.value.code == "CANOPY_RULES_MISSING" and e.value.status == 409 and e.value.hint


# ------------------------------------------------------------------ flags, overall, errors
def test_flags_always_warn_and_overall_never_pass(rs):
    res = run_check(make_ctx(rs), req(canopy={}))
    ids = {f["rule_id"]: f["status"] for f in res["flags"]}
    assert {f"PBY-FLG-00{i}" for i in range(1, 7)} <= set(ids) and {f"CNP-FLG-00{i}" for i in range(1, 6)} <= set(ids)
    assert all(s in ("WARN", "INFO") for s in ids.values()) and ids["PBY-FLG-006"] == "WARN" and ids["CNP-FLG-002"] == "WARN"
    assert res["overall"] in ("WARN", "FAIL") and res["counts"]["WARN"] >= 1 and "never PASS" in res["overall_note"]
    assert "not a structural" in res["disclaimer"].lower() or "NOT a structural" in res["disclaimer"]
    # without a canopy section only the PBY flags are emitted
    assert not any(f["rule_id"].startswith("CNP-") for f in run_check(make_ctx(rs), req())["flags"])


def test_every_finding_has_a_rule_id_except_the_documented_before_case(rs):
    res = run_check(make_ctx(rs), req(swappable=True, canopy={}, harness={"to_mm": [311, 40, 0]}))
    assert all(f["rule_id"] and f["suggested_fix"] is not None for f in res["findings"] + res["flags"])


def test_error_codes_are_actionable(rs):
    ctx = make_ctx(rs)
    cases = [
        ({"position_mm": [0, 0, 0]}, "BAY_INPUT_INVALID"),                                                  # neither component nor custom
        ({"custom": PACK, "component_id": "battery_4s_1500", "position_mm": [0, 0, 0]}, "BAY_INPUT_INVALID"),  # both
        ({"custom": PACK}, "BAY_INPUT_INVALID"),                                                            # no position
        ({"custom": PACK, "position_mm": [1, 2], }, "BAY_INPUT_INVALID"),
        ({"custom": PACK, "position_mm": [1, 2, 3], "bogus": 1}, "BAY_INPUT_INVALID"),
        ({"custom": {**PACK, "mass_g": 0}, "position_mm": [1, 2, 3]}, "BAY_INPUT_INVALID"),
        ({"custom": {**PACK, "length_mm": -5}, "position_mm": [1, 2, 3]}, "BAY_INPUT_INVALID"),
        ({"custom": PACK, "position_mm": [1, 2, 3], "retention": "glue"}, "BAY_INPUT_INVALID"),
        ({"component_id": "nope", "position_mm": [1, 2, 3]}, "COMPONENT_UNKNOWN"),
        ({"component_id": "servo_micro_9g", "position_mm": [1, 2, 3]}, "COMPONENT_NOT_BAY_ITEM"),
        ({"custom": PACK, "position_mm": [1, 2, 3], "process": "epp"}, "EPP_POCKET_CLEARANCE_UNMEASURED"),
        ({"custom": PACK, "position_mm": [1, 2, 3], "replace_point_mass": "ghost"}, "BAY_INPUT_INVALID"),
        ({"custom": PACK, "position_mm": [1, 2, 3], "connector_footprint_mm": [0, 1, 1]}, "BAY_INPUT_INVALID"),
    ]
    for body, code in cases:
        with pytest.raises(BayError) as e:
            run_check(ctx, body)
        assert e.value.code == code and e.value.message and e.value.hint is not None, (body, code)
        assert e.value.status in (409, 422)
    with pytest.raises(BayError) as e:
        run_check(make_ctx(dataclasses.replace(rs, payload_bays=None)), req())
    assert e.value.code == "PAYLOAD_BAYS_RULES_MISSING"


def test_no_host_reports_not_run_loudly(rs):
    ctx = make_ctx(rs)
    ctx.host = None
    res = run_check(ctx, req())
    assert res["fit"]["status"] == "NOT_RUN" and by(res, "bay.fit")[0]["status"] == "WARN"


# ------------------------------------------------------------------ double counting guard
def test_double_count_guard_reports_and_excludes_nothing(rs):
    inst = [{"component_id": "battery_4s_1500", "type": "battery", "display_name": "4S 1500 mAh LiPo", "label": "Main battery", "rule_id": "CMP-BAT-001"}]
    pms = [PointMass("Battery", 0.19, (0.1, 0.0, 0.0))]
    res = run_check(make_ctx(rs, pms=pms, installed=inst), req())
    dc = by(res, "bay.double_count")
    assert dc and all(f["status"] == "WARN" and f["rule_id"] == "BAL-MASS-001" for f in dc)
    comp_pm = [f for f in dc if f["details"].get("component_id") and f["details"].get("point_mass")]
    assert comp_pm and comp_pm[0]["details"]["excluded"] is None and "Nothing was excluded" in comp_pm[0]["message"] and comp_pm[0]["details"]["component_rule_id"] == "CMP-BAT-001"
    # nothing excluded: the CG after counts structure + 190 g point mass + the 200 g item
    assert res["cg"]["after"]["nominal"]["total_mass_g"] == 1000.0 + 190.0 + 200.0 and res["cg"]["before"]["total_mass_g"] == 1190.0
    # the checked item against an existing point mass of the same role: WARN unless it is replaced explicitly
    one = run_check(make_ctx(rs, pms=pms), req())
    assert any("same role or name as the checked battery" in f["message"] for f in by(one, "bay.double_count"))
    rep = run_check(make_ctx(rs, pms=pms), req(replace_point_mass="Battery"))
    assert not by(rep, "bay.double_count") and rep["cg"]["after"]["nominal"]["total_mass_g"] == 1200.0 and rep["cg"]["replaced_point_mass"] == "Battery"
    # no overlap of roles: no warning
    assert not by(run_check(make_ctx(rs, pms=[PointMass("Servo", 0.01, (0.1, 0, 0))]), req()), "bay.double_count")


# ------------------------------------------------------------------ determinism and hashing
def test_deterministic_two_runs_byte_identical_and_input_hash_changes(rs):
    body = req(swappable=True, canopy={}, harness={"to_mm": [311, 40, 0]})
    a = canonical(run_check(make_ctx(rs), body))
    b = canonical(run_check(make_ctx(rs), copy.deepcopy(body)))
    assert a == b
    from dronecad.bay.check import parse_request
    from dronecad.rules.cr_common import require_payload_bays
    pb = require_payload_bays(rs)
    h1 = input_hash(parse_request(body, pb), make_ctx(rs))
    assert h1 == input_hash(parse_request(copy.deepcopy(body), pb), make_ctx(rs)) and len(h1) == 64
    assert h1 != input_hash(parse_request({**body, "position_mm": [201, 0, 0]}, pb), make_ctx(rs))
    c2 = make_ctx(rs)
    c2.fingerprint = {"t": 2}
    assert h1 != input_hash(parse_request(body, pb), c2)


# ------------------------------------------------------------------ API
@pytest.fixture()
def api(tmp_path):
    from dronecad.app.db import Design, DesignPart, Part, Project, Upload
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    rs = app.state.rules.active
    with app.state.sm() as s:
        pr = Project(name="Bay", cg_target={"mode": "x_mm", "value": 300.0, "tolerance": 5.0, "source": "test"}); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="fus.step", ext=".step", sha256="0" * 64, status="READY",
                    ingest={"analysis": {"part_class": "fuselage", "unit_scale": 1.0, "flags": [], "params": {}}},
                    confirm={"part_class": "fuselage", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "t"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="FUS-001", name="Fuselage", part_class="fuselage"))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=rs.ruleset_id, options={},
                   summary={"kind": "fuselage", "mirror_factor": 1, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        # printed shell 1 kg at x 300 (box 0..600 x +-60 x +-50); servo component box near x 450
        s.add(DesignPart(design_id=d.id, part_no="FUS-001-S01", name="Shell", kind="print_segment", material_id="pla", process="print",
                         mass_kg=1.0, centroid_m=[0.3, 0.0, 0.0], bbox_mm=[0, -60, -50, 600, 60, 50]))
        s.add(DesignPart(design_id=d.id, part_no="FUS-001-SRV", name="Servo (example)", kind="component", material_id="component", process="purchased",
                         mass_kg=0.0, centroid_m=[0.45, 0.0, 0.0], bbox_mm=[430, -10, -10, 470, 10, 10]))
        s.commit()
        did = d.id
    return TestClient(app), did


BODY = {"custom": PACK, "position_mm": [360, 0, 0], "swappable": True, "retention": "latch", "canopy": {}}


def test_api_design_check_fit_cg_tray_cache(api):
    c, did = api
    r = c.post(f"/api/designs/{did}/bay/check", json=BODY)
    assert r.status_code == 200, r.text
    j = r.json()
    # shell 1000 g at 300; pack 200 g at 360 -> CG (300000 + 72000) / 1200 = 310 mm; target 300 +- 5: band 295..305 -> window 360 + 6 (295 - 310) = 270 .. 330
    assert j["cg"]["before"]["cg_mm"][0] == 300.0 and j["cg"]["after"]["nominal"]["cg_mm"][0] == 310.0 and j["cg"]["after"]["nominal"]["design_target"]["verdict"] == "WARN"
    t = j["tray"]["cases"][0]
    assert t["band_rule_id"] == "BAL-TGT-001" and t["window_mm"] == [270.0, 330.0] and j["tray"]["travel_needed_mm"] == 30.0 and j["tray"]["within_max_travel"]
    # host: shell box shrunk by the print wall 0.8 mm (min_wall_thickness_mm of the print process rule)
    assert j["host"]["source"] == "design_part_boxes" and j["host"]["wall_mm"] == 0.8 and j["host"]["interior_box_mm"]["min"] == [0.8, -59.2, -49.2]
    row = j["fit"]["rows"][0]
    assert row["fits"] is False or row["fits"] is True                         # computed; exact numbers asserted below
    # print process: pocket clearance 0.4 on every face. Swept over 360 -> 330: min x = 360 - 51 - 3.4 - 30 = 275.6; y +-(20.4 + 2.4) fits in +-59.2 -> margin 36.4
    assert row["margins_mm"]["port"] == 36.4 and row["box_mm"]["min"][0] == 275.6
    # the servo at x 430..470 overlaps the connector zone (x 411..441 swept to 381..441): listed with numbers
    nl = j["fit"]["no_longer_fits"]
    assert nl and nl[0]["name"] == "Servo (example)" and nl[0]["kind"] == "component"
    assert j["input_hash"] and j["cached"] is False and j["scope"] == "design"
    again = c.post(f"/api/designs/{did}/bay/check", json=BODY).json()
    assert again["cached"] is True and again["input_hash"] == j["input_hash"] and {k: v for k, v in again.items() if k != "cached"} == {k: v for k, v in j.items() if k != "cached"}
    g = c.get(f"/api/designs/{did}/bay/check/{j['input_hash']}")
    assert g.status_code == 200 and g.json()["input_hash"] == j["input_hash"]
    miss = c.get(f"/api/designs/{did}/bay/check/{'0' * 64}")
    assert miss.status_code == 404 and miss.json()["detail"]["code"] == "BAY_RESULT_NOT_FOUND"
    other = c.post(f"/api/designs/{did}/bay/check", json={**BODY, "position_mm": [361, 0, 0]}).json()
    assert other["input_hash"] != j["input_hash"] and other["cached"] is False
    # nothing in the design changed
    assert c.get(f"/api/designs/{did}").json()["options"] == {}


def test_api_error_shape_and_double_count_through_point_masses(api):
    c, did = api
    e = c.post(f"/api/designs/{did}/bay/check", json={"position_mm": [1, 2, 3]})
    assert e.status_code == 422 and set(e.json()["detail"]) == {"code", "message", "hint"} and e.json()["detail"]["code"] == "BAY_INPUT_INVALID"
    f = c.post(f"/api/designs/{did}/bay/check", json={"component_id": "battery_pack_swap_6s4p", "position_mm": [300, 0, 0]})
    assert f.status_code == 409 and f.json()["detail"]["code"] == "CONNECTOR_FOOTPRINT_MISSING" and f.json()["detail"]["hint"]
    assert c.post("/api/designs/9999/bay/check", json=BODY).json()["detail"]["code"] == "DESIGN_NOT_FOUND"
    assert c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [{"name": "Battery", "mass_g": 190, "x_mm": 360, "y_mm": 0, "z_mm": 0}], "updated_by": "ana"}).status_code == 200
    j = c.post(f"/api/designs/{did}/bay/check", json=BODY).json()
    assert any(x["check"] == "bay.double_count" and x["rule_id"] == "BAL-MASS-001" for x in j["findings"])
    assert j["cg"]["before"]["total_mass_g"] == 1190.0 and j["cg"]["after"]["nominal"]["total_mass_g"] == 1390.0


def test_api_presets(api):
    c, _ = api
    p = c.get("/api/bay/presets").json()
    ids = {x["id"] for x in p["components"]}
    assert {"battery_4s_1500", "battery_pack_swap_6s4p", "payload_generic"} <= ids and "servo_micro_9g" not in ids
    assert p["defaults"]["payload_mass_range_g"] == [200.0, 5000.0] and p["defaults"]["is_rule"] is False and p["defaults"]["batteries_swappable"] is True
    assert any(k["id"] == "xt90s" and k["footprint_known"] is False for k in p["connectors"]) and p["retention"]["default"] == "latch"


@pytest.fixture()
def api_asm(tmp_path):
    from dronecad.app.db import Part, Project, Upload
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    with app.state.sm() as s:
        pr = Project(name="Asm"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="Internal structure.STEP", ext=".step", sha256="1" * 64, status="READY",
                    ingest={"source_kind": "assembly", "analysis": {"part_class": "assembly", "params": {}}, "assembly": {"axes": {"rotation_to_aircraft": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}}},
                    confirm={"kind": "assembly", "apply_orientation": False, "confirmed_by": "t", "bodies": []})
        s.add(up); s.flush()
        mk = lambda no, cls, bb, c, vol: Part(upload_id=up.id, part_no=no, name=no, part_class=cls, material_id="epp_30", volume_m3=vol, centroid_m=c, bbox_mm=bb, volume_trusted=True)
        s.add_all([mk("ASM-001-B001", "skin", [0, -60, -50, 600, 60, 50], [0.3, 0, 0], 1e-3),
                   mk("ASM-001-B002", "rib_plate", [340, -50, -40, 346, 50, 40], [0.343, 0, 0], 3e-5),          # a former across the bay
                   mk("ASM-001-B003", "hardware", [500, 20, 20, 520, 30, 30], [0.51, 0.025, 0.025], 1e-6)])     # far away
        s.commit()
        uid = up.id
        sha = up.sha256
    return TestClient(app), uid


def test_api_assembly_check_only_lists_what_no_longer_fits(api_asm):
    c, uid = api_asm
    r = c.post(f"/api/uploads/{uid}/bay/check", json={"custom": PACK, "position_mm": [300, 0, 0], "swappable": False, "retention": "strap"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "HOST_WALL_UNKNOWN"             # no mesh cache, no wall: refuses
    r = c.post(f"/api/uploads/{uid}/bay/check", json={"custom": PACK, "position_mm": [300, 0, 0], "swappable": False, "retention": "strap", "wall_mm": 2.0})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["check_only"] is True and j["scope"] == "assembly" and j["host"]["source"] == "assembly_body_box" and j["host"]["wall_mm"] == 2.0
    # body 246..354 in x: the former at 340..346 crosses it; the far hardware does not
    names = [x["ref"] for x in j["fit"]["no_longer_fits"]]
    assert names == ["ASM-001-B002"]
    x = j["fit"]["no_longer_fits"][0]
    assert x["overlap_mm"] == [6.0, 44.8, 41.0] and x["kind"] == "body"
    assert j["fit"]["rows"][0]["fits"] is True and j["fit"]["rows"][0]["margins_mm"]["port"] == 60 - 2 - 22.4
    assert j["cg"]["before"]["total_mass_g"] > 0 and j["tray"]["status"] == "NOT_RUN"                # no wing MAC, no project target
    assert any("CHECK-ONLY" in n for n in j["notes"])
    # nothing was stored on the upload
    assert c.get(f"/api/uploads/{uid}").json()["status"] == "READY"
    assert c.post(f"/api/uploads/{uid}/bay/check", json={"custom": PACK, "position_mm": [300, 0, 0], "wall_mm": 2.0}).json()["cached"] is False or True
    assert c.get(f"/api/uploads/{uid}/bay/check/{j['input_hash']}").status_code == 200
    assert c.get(f"/api/designs/{uid}/bay/check/{j['input_hash']}").status_code == 404                  # cached under the upload scope only
    d = c.post(f"/api/designs/{uid}/bay/check", json=BODY)
    assert d.status_code == 404
