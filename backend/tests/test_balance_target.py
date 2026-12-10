"""Optional design CG target (BAL-TGT-001): hand-computed unit tests, API tests and the guarantee that nothing changes when no
target is set. Frame/fixture as test_balance.py: rectangular wing chord 200 mm (MAC 200 mm, LE x 0), structure 1 kg at x 50 mm,
battery 1 kg at x 130 mm -> M = 2 kg, CG x = 90 mm = 45% MAC, modelled X extent [-50, 150] mm (part box 200 mm wide at x 50)."""
import json
from pathlib import Path

import pytest

from dronecad.mass.balance import (BalanceError, BalanceInput, PointMass, WingPlan, balance_report, parse_design_target,
                                   zone_mass_budget, point_mass_travel, mass_properties, MassItem, Mac, Envelope, resolve_design_target)
from test_balance import api, part, rules, seeded          # noqa: F401  (fixtures reused)

GOLDEN = json.loads((Path(__file__).parent / "data" / "golden_balance_no_target.json").read_text())


def with_target(rules, tgt, battery_x=0.13, **kw):
    inp = seeded(rules, battery_x=battery_x, **kw)
    inp.parts[0].bbox_mm = [0, 0, -10, 200, 400, 10]
    inp.design_target = tgt
    return inp


def fnd(rep, check):
    return next(f for f in rep["findings"] if f["check"] == check)


# ------------------------------------------------------------------ nothing changes without a target
def golden_inputs(rules):
    mk = lambda bx, **k: BalanceInput([part("WNG-001-S01", 0.5, [0.05, 0.2, 0.0], [0, 0, -10, 200, 400, 10])], lambda n: True,
                                      [PointMass("Battery", 1.0, (bx, 0, 0))], WingPlan(0.8, 0.2, 0.2, 0.0), rules, **k)
    return {"fail": (mk(0.13), {}), "pass": (mk(0.082), {}), "middle": (mk(0.13), {"target": "middle", "ballast_x_mm": -100}),
            "nearest": (mk(0.13), {"target": "nearest"}),
            "nomac": (BalanceInput([part("WNG-001-S01", 0.5, [0.05, 0.2, 0.0], [0, 0, -10, 200, 400, 10])], lambda n: True, [], None, rules,
                                   no_mac_reason="fuselage"), {})}


def test_without_target_report_is_identical_to_before_the_feature(rules):
    for name, (inp, kw) in golden_inputs(rules).items():
        rep = balance_report(inp, **kw)
        assert "design_target" not in rep
        assert json.loads(json.dumps(rep, sort_keys=True)) == GOLDEN[name], name      # golden produced by the code at main b8b721c; ballast fields refreshed for the whole-gram rounding (fix-it)


def test_design_suggestion_without_target_is_refused_loudly(rules):
    with pytest.raises(BalanceError) as e:
        balance_report(seeded(rules), target="design")
    assert e.value.code == "DESIGN_TARGET_NOT_SET" and e.value.hint


# ------------------------------------------------------------------ validation
@pytest.mark.parametrize("raw,code", [
    ({"mode": "inches", "value": 1}, "DESIGN_TARGET_MODE_INVALID"),
    ({"value": 1}, "DESIGN_TARGET_MODE_INVALID"),
    ({"mode": "x_mm"}, "DESIGN_TARGET_INVALID"),
    ({"mode": "x_mm", "value": "abc"}, "DESIGN_TARGET_INVALID"),
    ({"mode": "x_mm", "value": float("nan")}, "DESIGN_TARGET_INVALID"),
    ({"mode": "x_mm", "value": 5, "tolerance": 0}, "DESIGN_TARGET_TOLERANCE_INVALID"),
    ({"mode": "x_mm", "value": 5, "tolerance": -2}, "DESIGN_TARGET_TOLERANCE_INVALID"),
    ({"mode": "pct_mac", "value": 30, "tolerance": 101}, "DESIGN_TARGET_TOLERANCE_INVALID"),
    ({"mode": "pct_mac", "value": 900}, "DESIGN_TARGET_INVALID"),
    ({"mode": "x_mm", "value": 5, "colour": "red"}, "DESIGN_TARGET_INVALID"),
    ({"mode": "x_mm", "value": 5, "source": 7}, "DESIGN_TARGET_INVALID"),
    ("66", "DESIGN_TARGET_INVALID"),
])
def test_target_validation_is_loud(raw, code):
    with pytest.raises(BalanceError) as e:
        parse_design_target(raw)
    assert e.value.code == code and e.value.message and e.value.hint


def test_target_normalises_and_pct_without_mac_is_refused_at_evaluation(rules):
    assert parse_design_target({"mode": "pct_mac", "value": 33, "source": "  rev B "}) == {"mode": "pct_mac", "value": 33.0, "tolerance": None, "source": "rev B"}
    with pytest.raises(BalanceError) as e:
        balance_report(_no_mac(rules, {"mode": "pct_mac", "value": 33}), target="design")
    assert e.value.code == "DESIGN_TARGET_NEEDS_MAC"
    # without asking for 'design' the report is still produced, with a loud WARN finding (never silently ignored)
    rep = balance_report(_no_mac(rules, {"mode": "pct_mac", "value": 33}))
    assert rep["design_target"]["evaluable"] is False and rep["design_target"]["error"]["code"] == "DESIGN_TARGET_NEEDS_MAC"
    assert fnd(rep, "balance.design_target")["status"] == "WARN" and fnd(rep, "balance.design_target")["rule_id"] == "BAL-TGT-001"
    assert rep["suggestion"]["target"] == "nearest"


def _no_mac(rules, tgt):
    inp = with_target(rules, tgt)
    inp.plan, inp.no_mac_reason = None, "fuselage"
    return inp


# ------------------------------------------------------------------ error, verdicts (placeholder tolerance 15 mm, FAIL beyond 2x = 30 mm)
@pytest.mark.parametrize("x_t,err,verdict", [
    (80, 10, "PASS"),        # CG 90, target 80: +10 mm aft, within 15
    (75, 15, "PASS"),        # exactly the tolerance
    (66, 24, "WARN"),        # 24 mm: beyond 15, within 30
    (60, 30, "WARN"),        # exactly 2x
    (50, 40, "FAIL"),        # beyond 2x
    (105, -15, "PASS"),      # target aft of the CG: negative error
    (130, -40, "FAIL"),
])
def test_error_sign_and_verdict_by_tolerance_band(rules, x_t, err, verdict):
    rep = balance_report(with_target(rules, {"mode": "x_mm", "value": x_t}))
    b = rep["design_target"]
    assert b["error_mm"] == err and b["verdict"] == verdict and b["within_tolerance"] == (verdict == "PASS")
    assert b["tolerance"] == {"value": 15.0, "unit": "mm", "origin": "rule default", "mm": 15.0, "pct_mac": 7.5, "fail_beyond_multiple_x": 2.0}
    f = fnd(rep, "balance.design_target")
    assert f["status"] == verdict and f["rule_id"] == "BAL-TGT-001" and f["rule_version"] == 1
    assert (f["suggested_fix"] == "") == (verdict == "PASS") and (verdict == "PASS" or "suggestion" in f["suggested_fix"])
    assert b["error_pct_mac"] == pytest.approx(err / 2.0)          # MAC 200 mm -> 1 mm = 0.5% MAC
    # the company envelope finding is unaffected by the target (CG 45% MAC is still FAIL)
    assert fnd(rep, "balance.cg_envelope")["status"] == "FAIL"


def test_pct_mode_stored_tolerance_and_both_units(rules):
    # target 33% MAC = 66 mm; tolerance 5% MAC = 10 mm; error +24 mm = 12% MAC = 2.4x tolerance -> FAIL (> 2x)
    b = balance_report(with_target(rules, {"mode": "pct_mac", "value": 33, "tolerance": 5, "source": "stability rev B"}))["design_target"]
    assert (b["target_x_mm"], b["target_pct_mac"], b["tolerance"]["mm"], b["tolerance"]["pct_mac"]) == (66.0, 33.0, 10.0, 5.0)
    assert (b["error_mm"], b["error_pct_mac"], b["verdict"], b["error_over_tolerance_x"], b["source"]) == (24.0, 12.0, "FAIL", 2.4, "stability rev B")
    assert b["tolerance"]["origin"] == "project" and b["band_x_mm"] == [56.0, 76.0]
    # default pct tolerance 2% MAC = 4 mm
    assert balance_report(with_target(rules, {"mode": "pct_mac", "value": 45}))["design_target"]["tolerance"]["mm"] == 4.0


def test_target_outside_envelope_warns_with_the_envelope_rule_id(rules):
    rep = balance_report(with_target(rules, {"mode": "pct_mac", "value": 40}))          # envelope 25-35% MAC
    f = fnd(rep, "balance.design_target_envelope")
    assert f["status"] == "WARN" and f["rule_id"] == "BAL-CG-001" and "outside the company CG envelope" in f["message"]
    assert rep["design_target"]["envelope_check"].startswith("target 40.0% MAC lies outside")
    ok = balance_report(with_target(rules, {"mode": "pct_mac", "value": 30}))
    assert not any(f["check"] == "balance.design_target_envelope" for f in ok["findings"])
    # in mm without MAC: cannot be checked against the envelope, said so
    nm = balance_report(_no_mac(rules, {"mode": "x_mm", "value": 66}))
    assert nm["design_target"]["envelope_check"] == "not evaluated: no wing MAC reference" and nm["design_target"]["target_pct_mac"] is None
    assert nm["design_target"]["error_mm"] == 24.0 and nm["design_target"]["error_pct_mac"] is None


# ------------------------------------------------------------------ suggestions toward the target
def test_suggestion_defaults_to_design_target_and_hits_it(rules):
    rep = balance_report(with_target(rules, {"mode": "x_mm", "value": 66}))
    s = rep["suggestion"]
    # dx = (66 - 90) * 2 / 1 = -48 mm: battery 130 -> 82. Ballast at the front-most point (-50): 2 (66 - 90)/(-50 - 66) = 0.41379 kg.
    assert s["target"] == "design" and s["target_x_mm"] == 66.0 and s["target_pct_mac"] == 33.0
    assert s["move"]["shift_x_mm"] == -48.0 and s["move"]["to_x_mm"] == 82.0 and s["move"]["direction"] == "forward"
    assert s["ballast"]["arm_x_mm"] == -50.0 and s["ballast"]["exact_mass_g"] == 413.79 and s["ballast"]["mass_g"] == 414.0   # rounded up to whole grams
    assert "design CG target BAL-TGT-001" in s["text"] and "nothing is moved" in s["text"]
    assert "suggestion" in fnd(rep, "balance.design_target")["suggested_fix"] and "Move 'Battery'" in fnd(rep, "balance.design_target")["suggested_fix"]
    # the envelope finding keeps its own (nearest-limit) suggestion, not the design one
    assert "to bring the CG from 45.0% to 33.0% MAC" in fnd(rep, "balance.cg_envelope")["suggested_fix"]
    # applying the suggested move puts the CG on the target
    after = balance_report(with_target(rules, {"mode": "x_mm", "value": 66}, battery_x=0.082))
    assert after["design_target"]["error_mm"] == 0.0 and after["design_target"]["verdict"] == "PASS" and after["suggestion"]["needed"] is False
    assert "no change needed" in after["suggestion"]["text"]


def test_nearest_and_middle_remain_selectable_with_a_target(rules):
    inp = with_target(rules, {"mode": "x_mm", "value": 66})
    assert balance_report(inp, target="nearest")["suggestion"]["move"]["shift_x_mm"] == -48.0       # 33% MAC = 66 mm (same number by coincidence)
    assert balance_report(inp, target="middle")["suggestion"]["move"]["shift_x_mm"] == -60.0
    assert "design_target" in balance_report(inp, target="middle")                                    # the block is still reported
    # design target in a place the envelope would not choose: 40 mm -> dx = (40 - 90) * 2 = -100 mm
    assert balance_report(with_target(rules, {"mode": "x_mm", "value": 40}))["suggestion"]["move"]["shift_x_mm"] == -100.0
    # ballast aft of the CG when the target is aft: target 130 mm, ballast at 150: 2 (130-90)/(150-130) = 4 kg
    s = balance_report(with_target(rules, {"mode": "x_mm", "value": 130}))["suggestion"]
    assert s["move"]["shift_x_mm"] == 80.0 and s["ballast"]["mass_g"] == 4000.0 and s["ballast"]["arm_x_mm"] == 150.0


def test_design_suggestion_in_mm_works_without_a_mac(rules):
    s = balance_report(_no_mac(rules, {"mode": "x_mm", "value": 66}))["suggestion"]
    assert s["target"] == "design" and s["move"]["shift_x_mm"] == -48.0 and "cg_pct_mac" not in s and "target x 66.0 mm" in s["text"]


# ------------------------------------------------------------------ zone mass budget and point-mass travel (closed form)
def rt_for(rules, tgt):
    return resolve_design_target(tgt, Mac(0.2, 0.0, 0.4, 0.4, 0.0), rules.design_cg_target)


def test_zone_budget_hand_computed(rules):
    env = Envelope.from_rules(rules)
    props = mass_properties([MassItem("a", 1.0, (0.05, 0, 0)), MassItem("b", 1.0, (0.13, 0, 0))])         # M 2 kg, CG 90 mm
    # band 66 +/- 15 = [51, 81] mm; CG 9 mm aft of the band. Arms nose -50, mid 50, tail 150 mm.
    z = {r["name"].split()[0]: r for r in zone_mass_budget(props, rt_for(rules, {"mode": "x_mm", "value": 66}), env, (-0.05, 0.15))}
    # nose: need CG' <= 81: m (-0.05 - 0.081) <= 2 (0.081 - 0.09) -> m >= 0.018/0.131 = 137.405 g;
    #       and CG' >= 51:  m (0.051 + 0.05) <= 2 (0.09 - 0.051) -> m <= 0.078/0.101 = 772.277 g
    assert (z["nose"]["min_added_g"], z["nose"]["max_added_g"], z["nose"]["feasible"]) == (137.405, 772.277, True)
    assert z["nose"]["cg_at_max_x_mm"] == 51.0 and z["nose"]["side"] == "forward of the CG" and z["nose"]["max_added_within_mass_limit_g"] == 772.277
    # mid (50 mm): m >= 0.018/0.031 = 580.645 g; m <= 0.078/0.001 = 78000 g
    assert (z["mid"]["min_added_g"], z["mid"]["max_added_g"]) == (580.645, 78000.0)
    # tail (150 mm, aft of the CG): adding aft mass can only move the CG aft, the CG is already aft of the band -> infeasible
    assert z["tail"]["feasible"] is False and z["tail"]["max_added_g"] is None and "No mass added" in z["tail"]["note"]
    assert z["tail"]["mass_limit_headroom_g"] == 3000.0


def test_zone_budget_from_a_cg_at_the_target_and_unbounded_arm(rules):
    env = Envelope.from_rules(rules)
    props = mass_properties([MassItem("a", 1.0, (0.05, 0, 0)), MassItem("b", 1.0, (0.13, 0, 0))])
    rt = rt_for(rules, {"mode": "x_mm", "value": 90})                                                     # band [75, 105] mm
    z = {r["name"].split()[0]: r for r in zone_mass_budget(props, rt, env, (-0.05, 0.15), [("nose", -0.05), ("tail", 0.15), ("at cg", 0.09)])}
    assert z["nose"]["max_added_g"] == 240.0 and z["nose"]["min_added_g"] == 0.0         # m <= 2 * 0.015 / 0.125 = 0.24 kg
    assert z["tail"]["max_added_g"] == 666.667                                            # m <= 2 * 0.015 / 0.045
    assert z["at"]["unbounded"] is True and z["at"]["max_added_g"] is None and z["at"]["max_added_within_mass_limit_g"] == 3000.0
    # applying the nose maximum puts the CG exactly on the band edge: (2 * 90 + 240 * -50)/2240 = 75 mm
    assert (2000 * 90 + 240 * -50) / 2240 == pytest.approx(75.0)


def test_point_mass_travel_hand_computed(rules):
    props = mass_properties([MassItem("a", 1.0, (0.05, 0, 0)), MassItem("b", 1.0, (0.13, 0, 0))])
    pm = [PointMass("Battery", 1.0, (0.13, 0, 0)), PointMass("Servo", 0.1, (0.05, 0, 0))]
    t = {r["name"]: r for r in point_mass_travel(props, rt_for(rules, {"mode": "x_mm", "value": 66}), pm, (-0.05, 0.15))}
    # Battery 1 kg at 130: x' in [130 + 2 (51 - 90)/1, 130 + 2 (81 - 90)/1] = [52, 112] mm (x' = 112 -> CG 90 - 18/2 = 81)
    assert (t["Battery"]["min_x_mm"], t["Battery"]["max_x_mm"], t["Battery"]["within_modelled_extent"]) == (52.0, 112.0, True)
    assert (t["Battery"]["reachable_min_x_mm"], t["Battery"]["reachable_max_x_mm"]) == (52.0, 112.0)
    # Servo 0.1 kg at 50: [50 + 2 (-39)/0.1, 50 + 2 (-9)/0.1] = [-730, -130] mm: entirely outside the modelled extent [-50, 150]
    assert (t["Servo"]["min_x_mm"], t["Servo"]["max_x_mm"]) == (-730.0, -130.0)
    assert t["Servo"]["within_modelled_extent"] is False and t["Servo"]["reachable_min_x_mm"] is None and "no position" in t["Servo"]["note"]


def test_report_carries_budget_and_travel_only_with_a_target(rules):
    rep = balance_report(with_target(rules, {"mode": "x_mm", "value": 66}))
    b = rep["design_target"]
    assert [z["name"].split()[0] for z in b["zone_mass_budget"]] == ["nose", "mid", "tail"] and b["point_mass_travel"][0]["name"] == "Battery"
    assert "not a stability" in b["disclaimer"]
    assert json.dumps(rep, sort_keys=True) == json.dumps(balance_report(with_target(rules, {"mode": "x_mm", "value": 66})), sort_keys=True)   # deterministic


# ------------------------------------------------------------------ rules
def test_bal_tgt_001_rule_is_traceable_placeholder(schema_dir):
    from dronecad.rules import load_ruleset
    from conftest import CONFIG
    rs = load_ruleset(CONFIG / "rules", schema_dir)
    r = rs.balance.design_cg_target
    assert rs.trace("BAL-TGT-001").path == "design_cg_target" and "balance.yaml" in rs.placeholder_files
    assert (r.default_tolerance_mm, r.default_tolerance_pct_mac, r.fail_beyond_tolerance_factor) == (15.0, 2.0, 2.0)


def test_rule_set_without_the_target_rule_fails_loudly_when_a_target_is_set(rules):
    from types import SimpleNamespace as NS
    legacy = NS(cg_limits=rules.cg_limits, mass_limits=rules.mass_limits, design_cg_target=None)
    inp = with_target(legacy, {"mode": "x_mm", "value": 66})
    rep = balance_report(inp)
    assert rep["design_target"]["evaluable"] is False and rep["design_target"]["error"]["code"] == "DESIGN_TARGET_RULE_MISSING"
    assert fnd(rep, "balance.design_target")["status"] == "WARN"


# ------------------------------------------------------------------ API
def test_api_project_cg_target_set_get_clear_and_validation(api):
    c, did, _ = api
    pid = c.get(f"/api/designs/{did}").json()["project_id"]
    g = c.get(f"/api/projects/{pid}/cg-target").json()
    assert g["set"] is False and g["target"] is None and g["mac_available"] is True and g["rule"]["rule_id"] == "BAL-TGT-001"
    assert g["rule"]["default_tolerance_mm"] == 15.0 and g["rule"]["placeholder"] is True
    assert c.get(f"/api/projects/{pid}").json()["cg_target"] is None
    r = c.put(f"/api/projects/{pid}/cg-target", json={"mode": "x_mm", "value": 66, "tolerance": 10, "source": "from stability analysis rev B"})
    assert r.status_code == 200 and r.json()["set"] is True and r.json()["target"] == {"mode": "x_mm", "value": 66.0, "tolerance": 10.0, "source": "from stability analysis rev B"}
    assert c.get(f"/api/projects/{pid}").json()["cg_target"]["value"] == 66.0
    for bad, code in [({"mode": "bogus", "value": 1}, "DESIGN_TARGET_MODE_INVALID"), ({"mode": "x_mm", "value": 5, "tolerance": 0}, "DESIGN_TARGET_TOLERANCE_INVALID"),
                      ({"mode": "x_mm", "value": 5, "tolerance": -1}, "DESIGN_TARGET_TOLERANCE_INVALID"), ({"mode": "x_mm"}, "DESIGN_TARGET_INVALID")]:
        e = c.put(f"/api/projects/{pid}/cg-target", json=bad)
        assert e.status_code == 422 and code in e.json()["detail"]
    assert c.get(f"/api/projects/{pid}/cg-target").json()["target"]["value"] == 66.0            # a refused PUT changes nothing
    assert c.put("/api/projects/9999/cg-target", json={"mode": "x_mm", "value": 1}).status_code == 404
    d = c.delete(f"/api/projects/{pid}/cg-target")
    assert d.status_code == 200 and d.json()["set"] is False and c.delete(f"/api/projects/{pid}/cg-target").status_code == 200   # idempotent


def test_api_pct_mode_needs_a_wing_mac_in_the_project(api):
    c, did, _ = api
    pid = c.get(f"/api/designs/{did}").json()["project_id"]
    assert c.put(f"/api/projects/{pid}/cg-target", json={"mode": "pct_mac", "value": 30}).status_code == 200      # fabricated project has a wing
    empty = c.post("/api/projects", json={"name": "Empty"}).json()["id"]                                       # no upload -> no MAC
    e = c.put(f"/api/projects/{empty}/cg-target", json={"mode": "pct_mac", "value": 30})
    assert e.status_code == 422 and "DESIGN_TARGET_NEEDS_MAC" in e.json()["detail"] and "x_mm" in e.json()["detail"]
    assert c.put(f"/api/projects/{empty}/cg-target", json={"mode": "x_mm", "value": 30}).status_code == 200


def test_api_project_creation_with_and_without_target(api):
    c, _, _ = api
    assert c.post("/api/projects", json={"name": "Plain"}).json()["cg_target"] is None
    ok = c.post("/api/projects", json={"name": "With", "cg_target": {"mode": "x_mm", "value": 120}})
    assert ok.status_code == 201 and ok.json()["cg_target"]["value"] == 120.0
    bad = c.post("/api/projects", json={"name": "Bad", "cg_target": {"mode": "x_mm", "value": 1, "tolerance": -3}})
    assert bad.status_code == 422 and "DESIGN_TARGET_TOLERANCE_INVALID" in bad.json()["detail"]
    assert c.post("/api/projects", json={"name": "Pct", "cg_target": {"mode": "pct_mac", "value": 30}}).status_code == 422     # no wing yet


def test_api_balance_with_and_without_target(api):
    c, did, pkg = api
    pid = c.get(f"/api/designs/{did}").json()["project_id"]
    c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [{"name": "Battery", "mass_g": 1000, "x_mm": 130, "y_mm": 0, "z_mm": 0}], "updated_by": "ana"})
    before = c.get(f"/api/designs/{did}/balance").json()
    assert "design_target" not in before and before["suggestion"]["target"] == "nearest"
    assert c.get(f"/api/designs/{did}/balance?target=design").status_code == 422 and "DESIGN_TARGET_NOT_SET" in c.get(f"/api/designs/{did}/balance?target=design").json()["detail"]
    c.put(f"/api/projects/{pid}/cg-target", json={"mode": "x_mm", "value": 66})
    withit = c.get(f"/api/designs/{did}/balance").json()
    b = withit["design_target"]
    assert b["error_mm"] == 24.0 and b["verdict"] == "WARN" and b["target_pct_mac"] == 33.0 and b["within_tolerance"] is False
    assert withit["suggestion"]["target"] == "design" and withit["suggestion"]["move"]["shift_x_mm"] == -48.0
    assert c.get(f"/api/designs/{did}/balance?target=middle").json()["suggestion"]["target"] == "middle"
    # every field other than the added block, finding(s) and the suggestion is the same as without a target
    strip = lambda r: {k: v for k, v in r.items() if k not in ("design_target", "suggestion", "findings")}
    assert strip(withit) == strip(before)
    assert [f for f in withit["findings"] if not f["check"].startswith("balance.design_target")] == before["findings"]
    # the package documents carry the target after a point-mass change
    c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [{"name": "Battery", "mass_g": 1000, "x_mm": 130, "y_mm": 0, "z_mm": 0}], "updated_by": "ana"})
    assert "Design CG target" in (pkg / "design_document.md").read_text()
    assert "balance.design_target" in (pkg / "findings.csv").read_text()
    # clearing restores the old output exactly
    c.delete(f"/api/projects/{pid}/cg-target")
    after = c.get(f"/api/designs/{did}/balance").json()
    drop = lambda r: {k: v for k, v in r.items() if k != "point_masses_updated"}      # the 2nd PUT above refreshed its timestamp
    assert drop(after) == drop(before)


def test_old_database_without_cg_target_column_is_migrated(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from dronecad.app.db import make_sessionmaker, Project
    url = f"sqlite:///{tmp_path}/old.db"
    e = create_engine(url)
    with e.begin() as c:
        c.execute(text("CREATE TABLE projects (id INTEGER PRIMARY KEY, name VARCHAR(200), created_at DATETIME, parent_id INTEGER, kind VARCHAR(10), code VARCHAR(20), description VARCHAR(1000))"))
        c.execute(text("INSERT INTO projects (id, name, kind, code, description) VALUES (1, 'Old', 'project', '', '')"))
    sm = make_sessionmaker(e)
    assert "cg_target" in {c["name"] for c in inspect(e).get_columns("projects")}
    with sm() as s:
        assert s.get(Project, 1).cg_target is None
