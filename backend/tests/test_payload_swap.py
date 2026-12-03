"""Swappable payload mode (WP-C): hand-computed CG / mass / tray / ballast / connector values, verdict boundaries, loud refusals,
determinism, CRUD and validation errors (422 CODE: message Hint).

Fixture (same as test_balance.py): rectangular wing, chord 200 mm, MAC 200 mm, LE x 0. Structure 1 kg at x 50 mm + battery 1 kg at
x 82 mm  ->  M0 = 2.0 kg, CG x0 = 66 mm = 33% MAC. Envelope (placeholder BAL-CG-001): 25-35% MAC = x 50..70 mm, warn margin 2% = x 54..66 mm;
max all-up mass 5000 g (BAL-MASS-001), warn within 5%.
A payload of mass m with its CG at mount x p gives  x(m) = (2 * 66 + m p) / (2 + m)  (kg, mm)."""
import json
import random
from types import SimpleNamespace as NS

import pytest

from dronecad.mass.balance import BalanceInput, PointMass, WingPlan, balance_report
from dronecad.payload import PayloadError, parse_interface, parse_options, swap_check
from dronecad.rules import load_ruleset
from dronecad.rules.cr_common import CrRuleError

from conftest import CONFIG
from test_balance import api  # noqa: F401  (fixture reused)


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


def balance(rs, *, battery_x=0.082, extra_pm=(), target=None):
    part = NS(part_no="W1", name="W1", mass_kg=0.5, qty=1, centroid_m=[0.05, 0.2, 0.0], bbox_mm=[0, 0, -10, 200, 400, 10])
    pms = [PointMass("Battery", 1.0, (battery_x, 0.0, 0.0)), *extra_pm]
    return balance_report(BalanceInput([part], lambda n: True, pms, WingPlan(0.8, 0.2, 0.2, 0.0), rs.balance, design_target=target))


def iface(rs, **kw):
    raw = {"name": "Demo interface (example)", "mounting_pattern": {"kind": "bolt_plate"}, "mount_position_mm": [0, 0, 0],
           "connector_slots": [{"slot_id": "pwr", "connector_id": "molex_microfit_3", "role": "power"}],
           "aircraft_connector_slots": [{"slot_id": "ac_pwr", "connector_id": "molex_microfit_3", "role": "power"}],
           "mass_range_kg": [0.2, 0.65], **kw}
    return parse_interface(raw, (rs.payload_interfaces, rs.connectors))


def check(rs, bal=None, opts=(), **kw):
    ifk = {k: kw.pop(k) for k in list(kw) if k in ("mount_position_mm", "mass_range_kg", "cg_offset_mm", "connector_slots", "aircraft_connector_slots",
                                                   "replace_point_mass", "keepout_mm", "bay_envelope_mm", "tray_travel_limit_mm", "ballast_arm_x_mm", "from_template")}
    i = iface(rs, **ifk)
    return swap_check(bal or balance(rs), i, parse_options(list(opts), i), rs, **kw)


def row(rep, case):
    return next(t for t in rep["table"] if t["case"] == case)


def st(rep, case, chk):
    return row(rep, case)["checks"][chk]["status"]


# ------------------------------------------------------------------ CG at min / max / options (hand computed)
def test_cg_at_min_max_and_options_hand_computed(rs):
    # mount at x 40: min 0.2 kg -> (132 + 8)/2.2 = 63.636 mm = 31.82% MAC; max 0.65 -> (132 + 26)/2.65 = 59.623 mm = 29.81%; option 0.3 -> (132+12)/2.3 = 62.609 mm
    r = check(rs, mount_position_mm=[40, 0, 0], opts=[{"name": "EO camera (example)", "mass_kg": 0.3}])
    assert r["base"]["total_mass_g"] == 2000.0 and r["base"]["cg_mm"][0] == 66.0 and r["base"]["cg_pct_mac"] == 33.0
    lo, hi, eo = row(r, "Lightest payload"), row(r, "Heaviest payload"), row(r, "EO camera (example)")
    assert lo["total_mass_g"] == 2200.0 and lo["cg_mm"][0] == pytest.approx(63.64, abs=0.006) and lo["cg_pct_mac"] == pytest.approx(31.82, abs=0.006)
    assert hi["total_mass_g"] == 2650.0 and hi["cg_mm"][0] == pytest.approx(59.62, abs=0.006)
    assert eo["total_mass_g"] == 2300.0 and eo["cg_mm"][0] == pytest.approx(62.61, abs=0.006)
    assert r["range"]["shift_mm"] == pytest.approx(59.623 - 63.636, abs=0.01) and r["range"]["stays_in_envelope"] is True
    assert r["range"]["shift_pct_mac"] == pytest.approx(-2.0, abs=0.01)
    assert [t["case"] for t in r["table"]] == ["Lightest payload", "Heaviest payload", "EO camera (example)"]
    assert all(t["checks"]["cg_envelope"]["rule_id"] == "BAL-CG-001" and t["checks"]["mass"]["rule_id"] == "BAL-MASS-001" for t in r["table"])


def test_cg_is_monotone_so_end_cases_bound_every_mass(rs):
    r = check(rs, mount_position_mm=[40, 0, 0])
    a, b = r["range"]["cg_x_min_mm"], r["range"]["cg_x_max_mm"]
    random.seed(7)
    for _ in range(40):
        m = random.uniform(0.2, 0.65)
        x = (2.0 * 66 + m * 40) / (2.0 + m)
        assert a - 0.01 <= x <= b + 0.01


def test_payload_cg_offset_and_option_offset(rs):
    # interface offset 10 mm aft of the mount; option overrides it with -20 mm: mount 40 -> payload CG 50 / 20 mm
    r = check(rs, mount_position_mm=[40, 0, 0], cg_offset_mm=[10, 0, 0], opts=[{"name": "Fwd heavy", "mass_kg": 0.5, "cg_offset_mm": [-20, 0, 0]}])
    assert row(r, "Lightest payload")["payload_cg_mm"][0] == 50.0                       # (132 + 0.2*50)/2.2 = 64.545
    assert row(r, "Lightest payload")["cg_mm"][0] == pytest.approx(64.55, abs=0.006)
    assert row(r, "Fwd heavy")["cg_mm"][0] == pytest.approx((132 + 0.5 * 20) / 2.5, abs=0.006)   # 56.8


def test_replace_point_mass_takes_the_current_payload_out_first(rs):
    cur = PointMass("Payload", 0.5, (0.030, 0.0, 0.0))       # M = 2.5 kg, CG = (50 + 82 + 15)/2.5 = 58.8 mm
    bal = balance(rs, extra_pm=[cur])
    assert bal["total_mass_g"] == 2500.0 and bal["cg_mm"][0] == 58.8
    r = check(rs, bal, replace_point_mass="Payload", mount_position_mm=[0, 0, 0])
    assert r["base"]["total_mass_g"] == 2000.0 and r["base"]["cg_mm"][0] == pytest.approx(66.0, abs=0.01)
    assert r["base"]["replaced_point_mass"]["name"] == "Payload"
    with pytest.raises(PayloadError) as e:
        check(rs, bal, replace_point_mass="Nope")
    assert e.value.code == "REPLACE_POINT_MASS_NOT_FOUND" and "Payload" in e.value.hint


# ------------------------------------------------------------------ verdict boundaries (mount at x 0: x(m) = 132/(2+m))
@pytest.mark.parametrize("mass,cgst,pct", [
    (0.40, "PASS", 27.5),      # 55.0 mm: inside the warn margin (>= 54)
    (0.5, "WARN", 26.4),       # 52.8 mm: inside the envelope, within the 2% warn margin
    (0.64, "WARN", 25.0),      # exactly 50.0 mm = the forward limit: still inside (WARN: margin)
    (0.65, "FAIL", 24.906),    # 49.811 mm: 0.094% MAC forward of the limit
])
def test_cg_verdict_boundaries(rs, mass, cgst, pct):
    r = check(rs, mass_range_kg=[0.2, 1.0], opts=[{"name": "X", "mass_kg": mass}])
    assert st(r, "X", "cg_envelope") == cgst and row(r, "X")["cg_pct_mac"] == pytest.approx(pct, abs=0.006)


def test_mass_verdict_and_headroom(rs):
    # 4.75 kg all-up is exactly 95% of 5000 g: PASS; 2.8 kg payload -> 4800 g WARN (within 5%); 3.1 kg -> 5100 g FAIL
    r = check(rs, mass_range_kg=[0.2, 5.0], opts=[{"name": "A", "mass_kg": 2.75}, {"name": "B", "mass_kg": 2.8}, {"name": "C", "mass_kg": 3.1}])
    assert [st(r, n, "mass") for n in "ABC"] == ["PASS", "WARN", "FAIL"]
    assert row(r, "B")["mass_headroom_g"] == 200.0 and row(r, "C")["mass_headroom_g"] == -100.0
    assert st(r, "Heaviest payload", "mass") == "FAIL" and r["verdict"] == "FAIL"


def test_option_outside_interface_mass_range_fails_pif_swp(rs):
    r = check(rs, mass_range_kg=[0.2, 0.65], opts=[{"name": "Too heavy", "mass_kg": 0.7}])
    c = row(r, "Too heavy")["checks"]["mass_limit"]
    assert c == {"status": "FAIL", "rule_id": "PIF-SWP-001"}


# ------------------------------------------------------------------ allowed payload mass interval (inverse)
def test_allowed_payload_mass_interval_hand_computed(rs):
    r = check(rs, mass_range_kg=[0.2, 1.0])
    pb = {b["name"]: b for b in r["allowed_payload_mass"]["per_band"]}
    # mount x 0: hard band [50, 70]: 50 m <= 2 (66 - 50) -> m <= 0.64 kg ; warn-margin band [54, 66]: 54 m <= 2 (66 - 54) -> m <= 0.4444 kg
    assert pb["CG envelope (hard limits)"]["max_g"] == 640.0 and pb["CG envelope (hard limits)"]["covers_swap_range"] is False
    assert pb["CG envelope inside the warn margin"]["max_g"] == pytest.approx(444.44, abs=0.01)
    assert r["allowed_payload_mass"]["mass_limit_max_payload_g"] == 3000.0
    assert r["range"]["stays_in_envelope"] is False and r["verdict"] == "FAIL"


def test_allowed_interval_unbounded_when_payload_sits_on_the_cg(rs):
    r = check(rs, mount_position_mm=[66, 0, 0], mass_range_kg=[0.2, 5.0])
    hard = r["allowed_payload_mass"]["per_band"][0]
    assert hard["unbounded"] is True and hard["max_g_within_mass_limit"] == 3000.0     # only the all-up mass limit bounds it
    assert r["range"]["shift_mm"] == 0.0


# ------------------------------------------------------------------ design CG target (BAL-TGT-001)
def test_design_target_verdicts_and_band(rs):
    tgt = {"mode": "x_mm", "value": 60.0, "tolerance": 3.0}      # band 57..63; FAIL beyond 2 x 3 = 6 mm (rule factor 2)
    bal = balance(rs, target=tgt)
    r = check(rs, bal, mass_range_kg=[0.2, 1.0], opts=[{"name": "T0", "mass_kg": 0.2}, {"name": "T1", "mass_kg": 0.4}, {"name": "T2", "mass_kg": 0.65}])
    # mount 0: m=0.2 -> 60.0 (err 0) PASS ; 0.4 -> 55.0 (err 5 mm, <= 6) WARN ; 0.65 -> 49.81 (err 10.2) FAIL
    assert [st(r, n, "design_target") for n in ("T0", "T1", "T2")] == ["PASS", "WARN", "FAIL"]
    assert row(r, "T1")["checks"]["design_target"]["rule_id"] == "BAL-TGT-001"
    assert r["design_target"]["band_x_mm"] == [57.0, 63.0]
    tb = next(b for b in r["allowed_payload_mass"]["per_band"] if b["rule_id"] == "BAL-TGT-001")
    assert tb["max_g"] == pytest.approx(2.0 * (66 - 57) / 57 * 1000, abs=0.01)         # 57 m <= 2 (66 - 57) -> 315.79 g


def test_no_design_target_means_no_target_check(rs):
    r = check(rs)
    assert r["design_target"] is None and all("design_target" not in t["checks"] for t in r["table"])


# ------------------------------------------------------------------ battery travel and ballast (suggestions)
def test_tray_travel_and_ballast_hand_computed(rs):
    r = check(rs, mass_range_kg=[0.2, 1.0], opts=[{"name": "Heavy", "mass_kg": 0.65}])
    t = next(c for c in r["tray"]["per_case"] if c["case"] == "Heavy")
    # x = 132/2.65 = 49.811 mm, band [54, 66]: battery window = 82 + 2.65 (54 - 49.811)/1 = 93.10 .. 82 + 2.65 (66 - 49.811) = 124.90
    assert t["compensation_needed"] is True and t["window_mm"][0] == pytest.approx(93.10, abs=0.02) and t["window_mm"][1] == pytest.approx(124.90, abs=0.02)
    assert t["needed_x_mm"] == pytest.approx(93.10, abs=0.02) and t["move_mm"] == pytest.approx(11.10, abs=0.02)
    assert next(c for c in r["tray"]["per_case"] if c["case"] == "Lightest payload")["compensation_needed"] is False
    assert r["tray"]["battery"]["name"] == "Battery" and r["tray"]["rule_id"] == "PBY-TRY-001"
    # no single battery position serves all cases (the 0.2 kg case wants it at 82, 'Heavy' at 93.1, the 1.0 kg case (x 44 mm, window from 82 + 3 (54 - 44) = 112 mm)
    # at 112): an adjustable tray needs 112 - 82 = 30 mm of travel, inside the PBY-TRY-001 limit (60 mm)
    assert r["tray"]["travel_needed_mm"] == 30.0 and r["tray"]["common_battery_x_mm"] is None and r["tray"]["status"] == "PASS" and r["tray"]["travel_limit_mm"] == 60.0
    # ballast at the battery arm 82 mm: b = M (x_edge - x_cg) / (arm - x_edge) = 2.65 (54 - 49.811) / 28 = 0.3964 kg
    b = next(c for c in r["ballast"]["per_case"] if c["case"] == "Heavy")
    assert b["needed"] and b["mass_g"] == pytest.approx(396.4, abs=0.2) and b["within_max_ballast"] is True        # PIF-BAL-001 max 500 g
    assert b["new_total_mass_g"] == pytest.approx(3046.4, abs=0.3) and r["ballast"]["rule_id"] == "PIF-BAL-001"


def test_tray_travel_needed_when_no_common_position(rs):
    # 1.0 kg at x 0: x = 44 mm (window battery x 82 + 3 (54-44) = 112 ..), 0.2 kg at x 0: 60 mm (inside, needs nothing).
    # a payload FAR aft at x 200 mm, 1 kg: x = (132 + 200)/3 = 110.67 -> must move the battery FORWARD: window hi = 82 + 3 (66 - 110.67)/1 = -52 mm
    r = check(rs, mount_position_mm=[200, 0, 0], mass_range_kg=[0.2, 1.0], tray_travel_limit_mm=30)
    t = r["tray"]
    assert t["travel_limit_mm"] == 30 and t["travel_limit_source"].startswith("interface")
    assert t["travel_needed_mm"] > 30 and t["status"] == "WARN"


def test_ballast_wrong_side_is_reported_not_possible(rs):
    # CG too far forward (payload at x 0), ballast arm 20 mm (forward of the band edge 54): ballast cannot move the CG aft
    r = check(rs, mass_range_kg=[0.2, 1.0], opts=[{"name": "H", "mass_kg": 0.65}], ballast_arm_x_mm=20)
    b = next(c for c in r["ballast"]["per_case"] if c["case"] == "H")
    assert b["possible"] is False and r["ballast"]["status"] == "WARN"


def test_no_battery_point_mass_is_a_warn_not_a_guess(rs):
    part = NS(part_no="W1", name="W1", mass_kg=1.0, qty=1, centroid_m=[0.05, 0.0, 0.0], bbox_mm=None)
    bal = balance_report(BalanceInput([part], lambda n: False, [PointMass("Motor", 1.0, (0.082, 0, 0))], WingPlan(0.8, 0.2, 0.2, 0.0), rs.balance))
    r = check(rs, bal)
    assert r["tray"]["status"] == "NOT_RUN" and any(f["check"] == "battery_travel" and f["status"] == "WARN" for f in r["findings"])


# ------------------------------------------------------------------ connectors
def slot(cid, role="power", **kw):
    return {"slot_id": "s", "connector_id": cid, "role": role, **kw}


def test_connector_rating_boundary(rs):
    # molex_microfit_3 catalogue rating 8.5 A, no rating conflict
    for amps, want in ((8.0, "PASS"), (8.5, "PASS"), (9.0, "FAIL")):
        r = check(rs, connector_slots=[slot("molex_microfit_3", current_a=amps)], aircraft_connector_slots=[{**slot("molex_microfit_3"), "slot_id": "a"}])
        assert st(r, "Lightest payload", "connector_compat") == want, amps
    f = next(f for f in r["findings"] if f["check"] == "connector_compat" and f["status"] == "FAIL")
    assert f["rule_id"] == "CON-MOLEX-001" and "8.5 A" in f["message"]


def test_connector_with_conflicting_rating_is_warn_not_pass(rs):
    r = check(rs, connector_slots=[slot("xt60", current_a=20)], aircraft_connector_slots=[{**slot("xt60"), "slot_id": "a"}])
    f = next(f for f in r["findings"] if f["check"] == "connector_compat")
    assert f["status"] == "WARN" and f["rule_id"] == "CON-XT-001" and "disagree" in f["message"]
    r = check(rs, connector_slots=[slot("xt60", current_a=40)], aircraft_connector_slots=[{**slot("xt60"), "slot_id": "a"}])
    assert st(r, "Lightest payload", "connector_compat") == "FAIL"


def test_option_current_overrides_the_slot_current(rs):
    r = check(rs, connector_slots=[slot("molex_microfit_3", current_a=2)], aircraft_connector_slots=[{**slot("molex_microfit_3"), "slot_id": "a"}],
              opts=[{"name": "Hungry", "mass_kg": 0.3, "current_a": 12}])
    assert st(r, "Hungry", "connector_compat") == "FAIL" and st(r, "Lightest payload", "connector_compat") == "PASS"


def test_connector_mismatch_between_payload_and_aircraft_uses_pif_cmp_severity(rs):
    r = check(rs, connector_slots=[slot("xt60")], aircraft_connector_slots=[{**slot("molex_microfit_3"), "slot_id": "a"}])
    f = next(f for f in r["findings"] if f["check"] == "connector_compat" and f["status"] != "PASS")
    assert f["status"] == rs.payload_interfaces.compatibility.severity_on_mismatch and f["rule_id"] == "PIF-CMP-001"
    r = check(rs, connector_slots=[slot("xt60")], aircraft_connector_slots=[])
    assert st(r, "Lightest payload", "connector_compat") == "WARN"       # no aircraft side defined: cannot match


def test_blind_mate_requirement_against_the_catalogue(rs):
    r = check(rs, connector_slots=[slot("molex_microfit_3", blind_mate_required=True)], aircraft_connector_slots=[{**slot("molex_microfit_3"), "slot_id": "a"}])
    assert st(r, "Lightest payload", "connector_compat") == "FAIL"


def test_missing_footprint_is_flagged_and_refused_on_request(rs):
    r = check(rs)
    assert any(f["check"] == "connector_footprint" and f["status"] == "WARN" and f["rule_id"] == "CON-MOLEX-001" for f in r["findings"])
    with pytest.raises(CrRuleError) as e:
        check(rs, require_footprints=True)
    assert e.value.code == "CONNECTOR_FOOTPRINT_MISSING" and e.value.hint and e.value.status == 409


def test_unknown_connector_is_refused(rs):
    with pytest.raises(PayloadError) as e:
        iface(rs, connector_slots=[slot("not_a_connector")])
    assert e.value.code == "CONNECTOR_UNKNOWN" and e.value.hint


# ------------------------------------------------------------------ bay fit, flags, tags
def test_bay_fit_uses_envelope_and_tolerance(rs):
    # PIF-SWP-001 envelope tolerance 1.0 mm: 81 mm fits an 80 mm bay (within 1 mm), 82 does not
    bay = {"length_mm": 100, "width_mm": 80, "height_mm": 80}
    r = check(rs, bay_envelope_mm=bay, keepout_mm={"length_mm": 90, "width_mm": 70, "height_mm": 70},
              opts=[{"name": "A", "mass_kg": 0.3, "envelope_mm": {"length_mm": 100, "width_mm": 81, "height_mm": 80}},
                    {"name": "B", "mass_kg": 0.3, "envelope_mm": {"length_mm": 100, "width_mm": 82, "height_mm": 80}}])
    assert [st(r, n, "bay_fit") for n in ("Lightest payload", "A", "B")] == ["PASS", "PASS", "FAIL"]
    assert r["largest_envelope"]["name"] == "B"
    r = check(rs)      # no bay entered: WARN, never a silent PASS
    assert st(r, "Lightest payload", "bay_fit") == "WARN"


def test_flags_are_always_warn_or_info_with_rule_ids_and_never_pass(rs):
    r = check(rs)
    topics = {f["topic"]: f for f in r["flags"]}
    assert set(topics) == {"structure_at_mounts", "vibration", "thermal", "emi_ingress", "aerodynamic_fov"}
    assert all(f["status"] in ("WARN", "INFO") and f["rule_id"].startswith("PBY-FLG-") for f in r["flags"])
    assert not any(f["status"] == "PASS" for f in r["findings"] if f["check"].startswith("flag.")) and r["checklist_open"] == 5
    assert "not a structural, thermal, EMI, vibration or airworthiness analysis" in r["disclaimer"]


def test_every_finding_is_traceable_to_a_rule_id(rs):
    r = check(rs, bay_envelope_mm={"length_mm": 100, "width_mm": 80, "height_mm": 80}, opts=[{"name": "A", "mass_kg": 0.3}])
    assert all(f["rule_id"] and f["status"] in ("PASS", "INFO", "WARN", "FAIL") for f in r["findings"])
    assert all(t["rule_ids"] for t in r["table"])
    prefixes = ("PIF-", "PBY-", "BAL-", "CON-")
    assert all(f["rule_id"].startswith(prefixes) for f in r["findings"])


def test_tags_are_metadata_only_and_validated(rs):
    i = iface(rs, protocol_tag="my_gimbal_link", bus_tag="can_a")
    assert i["protocol_tag"] == "my_gimbal_link"
    for bad in ("Has Space", "UPPER", "x" * 70):
        with pytest.raises(PayloadError) as e:
            iface(rs, protocol_tag=bad)
        assert e.value.code == "PAYLOAD_TAG_INVALID"


# ------------------------------------------------------------------ determinism and the input hash
def test_deterministic_and_hash_tracks_inputs(rs):
    o = [{"name": "A", "mass_kg": 0.3}]
    a, b = check(rs, opts=o), check(rs, opts=o)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True) and len(a["input_hash"]) == 64
    assert check(rs, opts=[{"name": "A", "mass_kg": 0.31}])["input_hash"] != a["input_hash"]
    assert check(rs, mount_position_mm=[1, 0, 0], opts=o)["input_hash"] != a["input_hash"]
    assert check(rs, bal=balance(rs, battery_x=0.083), opts=o)["input_hash"] != a["input_hash"]


def test_check_does_not_modify_its_inputs(rs):
    bal = balance(rs)
    snap = json.dumps(bal, sort_keys=True)
    i = iface(rs)
    isnap = json.dumps(i, sort_keys=True)
    swap_check(bal, i, [], rs)
    assert json.dumps(bal, sort_keys=True) == snap and json.dumps(i, sort_keys=True) == isnap


def test_no_wing_mac_is_a_warn_with_mm_results_only(rs):
    part = NS(part_no="F1", name="F1", mass_kg=1.0, qty=1, centroid_m=[0.05, 0.0, 0.0], bbox_mm=None)
    bal = balance_report(BalanceInput([part], lambda n: False, [PointMass("Battery", 1.0, (0.082, 0, 0))], None, rs.balance, no_mac_reason="fuselage"))
    r = check(rs, bal)
    assert st(r, "Lightest payload", "cg_envelope") == "WARN" and row(r, "Lightest payload")["cg_pct_mac"] is None and r["range"]["stays_in_envelope"] is None


# ------------------------------------------------------------------ validation (CODE + message + hint)
@pytest.mark.parametrize("patch,code", [
    ({"mass_range_kg": [2, 1]}, "PAYLOAD_MASS_RANGE_INVALID"),
    ({"mass_range_kg": [0, 1]}, "PAYLOAD_MASS_RANGE_INVALID"),
    ({"mass_range_kg": ["a", 1]}, "PAYLOAD_MASS_RANGE_INVALID"),
    ({"mass_range_kg": [0.2, float("nan")]}, "PAYLOAD_MASS_RANGE_INVALID"),
    ({"mounting_pattern": {"kind": "magic"}}, "PAYLOAD_MOUNT_KIND_INVALID"),
    ({"mounting_pattern": {"kind": "bolt_plate", "face": "up"}}, "PAYLOAD_MOUNT_INVALID"),
    ({"mount_position_mm": [1, 2]}, "PAYLOAD_VALUE_INVALID"),
    ({"cg_offset_mm": [0, 0, "z"]}, "PAYLOAD_VALUE_INVALID"),
    ({"connector_slots": []}, "PAYLOAD_SLOTS_INVALID"),
    ({"connector_slots": [slot("xt60", role="bogus")]}, "PAYLOAD_SLOT_ROLE_INVALID"),
    ({"connector_slots": [slot("xt60", current_a=-1)]}, "PAYLOAD_CURRENT_INVALID"),
    ({"keepout_mm": {"length_mm": 10}}, "PAYLOAD_VALUE_INVALID"),
    ({"surprise": 1}, "PAYLOAD_FIELD_UNKNOWN"),
    ({"name": ""}, "PAYLOAD_VALUE_INVALID"),
    ({"from_template": "nope"}, "PAYLOAD_TEMPLATE_UNKNOWN"),
])
def test_interface_validation_is_loud(rs, patch, code):
    raw = {"name": "D", "mounting_pattern": {"kind": "bolt_plate"}, "mount_position_mm": [0, 0, 0], "connector_slots": [slot("xt60")], **patch}
    with pytest.raises(PayloadError) as e:
        parse_interface(raw, (rs.payload_interfaces, rs.connectors))
    assert e.value.code == code and e.value.message and e.value.hint


def test_mount_position_is_required_and_defaults_are_the_documented_ones(rs):
    with pytest.raises(PayloadError) as e:
        parse_interface({"name": "D", "mounting_pattern": {"kind": "bolt_plate"}, "connector_slots": [slot("xt60")]}, (rs.payload_interfaces, rs.connectors))
    assert e.value.code == "PAYLOAD_MOUNT_POSITION_MISSING"
    i = parse_interface({"name": "D", "mounting_pattern": {"kind": "bolt_plate"}, "mount_position_mm": [0, 0, 0], "connector_slots": [slot("xt60")]}, (rs.payload_interfaces, rs.connectors))
    assert i["mass_range_kg"] == [0.2, 5.0] and i["uav_class_mass_range_kg"] == [5.0, 35.0]       # editable form defaults, not rules


@pytest.mark.parametrize("opts,code", [
    ([{"name": "A", "mass_kg": 0}], "PAYLOAD_MASS_INVALID"),
    ([{"name": "A", "mass_kg": -1}], "PAYLOAD_MASS_INVALID"),
    ([{"name": "A", "mass_kg": 1}, {"name": "a", "mass_kg": 2}], "PAYLOAD_OPTION_DUPLICATE"),
    ([{"name": "bad/name", "mass_kg": 1}], "PAYLOAD_OPTION_NAME_INVALID"),
    ([{"mass_kg": 1}], "PAYLOAD_VALUE_INVALID"),
    ([{"name": "A", "mass_kg": 1, "wat": 2}], "PAYLOAD_FIELD_UNKNOWN"),
    ("nope", "PAYLOAD_OPTIONS_INVALID"),
])
def test_option_validation_is_loud(rs, opts, code):
    with pytest.raises(PayloadError) as e:
        parse_options(opts, iface(rs))
    assert e.value.code == code and e.value.hint


def test_missing_rule_files_fail_loudly(rs):
    import dataclasses
    bad = dataclasses.replace(rs, payload_interfaces=None)
    with pytest.raises(CrRuleError) as e:
        swap_check(balance(rs), iface(rs), [], bad)
    assert e.value.code == "PAYLOAD_INTERFACES_RULES_MISSING" and e.value.status == 409


# ------------------------------------------------------------------ API: CRUD, check, validation errors
IFACE = {"name": "Demo payload mount (example)", "mounting_pattern": {"kind": "bolt_plate", "face": "-z"}, "mount_position_mm": [0, 0, 0],
         "connector_slots": [{"slot_id": "pwr", "connector_id": "molex_microfit_3", "role": "power", "current_a": 3}],
         "aircraft_connector_slots": [{"slot_id": "ac", "connector_id": "molex_microfit_3", "role": "power"}], "mass_range_kg": [0.2, 0.65]}


def seed_battery(c, did):
    r = c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [{"name": "Battery", "mass_g": 1000, "x_mm": 82, "y_mm": 0, "z_mm": 0}], "updated_by": "t"})
    assert r.status_code == 200, r.text


def test_api_crud_check_and_hash(api):
    c, did, _ = api
    pid = c.get(f"/api/designs/{did}").json()["project_id"]
    v = c.get(f"/api/projects/{pid}/payload-interface").json()
    assert v["interface"] is None and v["options"] == [] and v["defaults"]["payload_mass_range_kg"] == [0.2, 5] and v["defaults"]["uav_class_mass_range_kg"] == [5, 35]
    assert any(t["id"] == "payload_hub_s" for t in v["templates"]) and any(k["id"] == "bolt_plate" for k in v["mounting_kinds"]) and any(x["id"] == "xt60" for x in v["connectors"])
    # options need an interface
    r = c.put(f"/api/projects/{pid}/payload-options", json={"options": []})
    assert r.status_code == 409 and r.json()["detail"].startswith("PAYLOAD_INTERFACE_MISSING") and "Hint:" in r.json()["detail"]
    # no interface, no body: loud refusal
    seed_battery(c, did)
    r = c.post(f"/api/designs/{did}/payload/swap-check", json={})
    assert r.status_code == 409 and r.json()["detail"].startswith("PAYLOAD_INTERFACE_MISSING")
    r = c.put(f"/api/projects/{pid}/payload-interface", json=IFACE)
    assert r.status_code == 200 and r.json()["interface"]["revision"] == 1
    r = c.put(f"/api/projects/{pid}/payload-options", json={"options": [{"name": "EO camera (example)", "mass_kg": 0.3}, {"name": "Heavy (example)", "mass_kg": 0.65}]})
    assert r.status_code == 200 and [o["name"] for o in r.json()["options"]] == ["EO camera (example)", "Heavy (example)"]
    rep = c.post(f"/api/designs/{did}/payload/swap-check", json={}).json()
    assert rep["check_only"] is True and rep["base"]["total_mass_g"] == 2000.0 and rep["design_id"] == did
    assert [t["case"] for t in rep["table"]] == ["Lightest payload", "Heaviest payload", "EO camera (example)", "Heavy (example)"]
    assert rep["range"]["stays_in_envelope"] is False and rep["verdict"] == "FAIL"
    rep2 = c.post(f"/api/designs/{did}/payload/swap-check", json={}).json()
    assert rep2["input_hash"] == rep["input_hash"]
    # unsaved interface in the body is checked without saving; revision stays 1
    body = {"interface": {**IFACE, "mount_position_mm": [66, 0, 0]}, "options": []}
    assert c.post(f"/api/designs/{did}/payload/swap-check", json=body).json()["verdict"] in ("WARN", "PASS")
    assert c.get(f"/api/projects/{pid}/payload-interface").json()["interface"]["mount_position_mm"] == [0, 0, 0]
    # nothing was moved: the stored point masses are unchanged by the check
    assert c.get(f"/api/designs/{did}/balance").json()["total_mass_g"] == 2000.0
    # reports
    md = c.get(f"/api/designs/{did}/payload/swap-report?format=md")
    assert md.status_code == 200 and "Payload swap check" in md.text and "BAL-CG-001" in md.text
    cs = c.get(f"/api/designs/{did}/payload/swap-report?format=csv").text.splitlines()
    assert cs[0].startswith("case,kind") and len(cs) == 5
    # replace, delete one option, delete all
    assert c.put(f"/api/projects/{pid}/payload-interface", json={**IFACE, "mass_range_kg": [0.2, 1.0]}).json()["interface"]["revision"] == 2
    assert len(c.get(f"/api/projects/{pid}/payload-interface").json()["options"]) == 2
    assert c.delete(f"/api/projects/{pid}/payload-options/Nope").status_code == 404
    assert len(c.delete(f"/api/projects/{pid}/payload-options/Heavy (example)").json()["options"]) == 1
    v = c.delete(f"/api/projects/{pid}/payload-interface").json()
    assert v["interface"] is None and v["options"] == [] and c.delete(f"/api/projects/{pid}/payload-interface").status_code == 200


def test_api_validation_errors_are_422_with_code_message_hint(api):
    c, did, _ = api
    pid = c.get(f"/api/designs/{did}").json()["project_id"]
    for patch, code in (({"mass_range_kg": [3, 1]}, "PAYLOAD_MASS_RANGE_INVALID"), ({"connector_slots": [{"slot_id": "a", "connector_id": "zzz", "role": "power"}]}, "CONNECTOR_UNKNOWN"),
                        ({"mounting_pattern": {"kind": "magic"}}, "PAYLOAD_MOUNT_KIND_INVALID")):
        r = c.put(f"/api/projects/{pid}/payload-interface", json={**IFACE, **patch})
        d = r.json()["detail"]
        assert r.status_code == 422 and d.startswith(code + ":") and "Hint:" in d, (code, d)
    assert c.get(f"/api/projects/{pid}/payload-interface").json()["interface"] is None          # nothing saved on a refusal
    assert c.put(f"/api/projects/{pid}/payload-interface", json=IFACE).status_code == 200
    r = c.put(f"/api/projects/{pid}/payload-options", json={"options": [{"name": "A", "mass_kg": 0}]})
    assert r.status_code == 422 and r.json()["detail"].startswith("PAYLOAD_MASS_INVALID:")
    r = c.post(f"/api/designs/{did}/payload/swap-check", json={"bogus": 1})
    assert r.status_code == 422 and r.json()["detail"].startswith("PAYLOAD_FIELD_UNKNOWN:")
    seed_battery(c, did)
    r = c.post(f"/api/designs/{did}/payload/swap-check", json={"require_footprints": True})
    assert r.status_code == 409 and r.json()["detail"].startswith("CONNECTOR_FOOTPRINT_MISSING:") and "Hint:" in r.json()["detail"]
    assert c.get("/api/projects/9999/payload-interface").status_code == 404
    assert c.post("/api/designs/9999/payload/swap-check", json={}).status_code == 404


def test_api_upload_check_is_check_only_and_needs_a_ready_design(api):
    c, did, _ = api
    d = c.get(f"/api/designs/{did}").json()
    pid, uid = d["project_id"], d["upload_id"]
    seed_battery(c, did)
    assert c.put(f"/api/projects/{pid}/payload-interface", json=IFACE).status_code == 200
    r = c.post(f"/api/uploads/{uid}/payload/swap-check", json={})
    assert r.status_code == 200 and r.json()["design_id"] == did and r.json()["check_only"] is True
    assert c.post("/api/uploads/9999/payload/swap-check", json={}).status_code == 404
