"""Centre of gravity and balance (BAL-CG-001, BAL-MASS-001): pure-function tests against hand calculations, rule-file
validation, and one API test on a fabricated design (no CAD build). Frame: X aft, Y starboard, Z up; SI internally."""
import csv
import io
import json
import math
import shutil
import zipfile
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from dronecad.mass.balance import (BalanceError, BalanceInput, MassItem, PointMass, WingPlan, balance_report,
                                   box_inertia, mass_properties, mean_aerodynamic_chord, parse_point_masses, part_items)
from dronecad.rules import load_ruleset, validate_texts

from conftest import CONFIG


@pytest.fixture(scope="module")
def rules():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas").balance


def part(no, kg, c_m, bbox=None, qty=1):
    return NS(part_no=no, name=no, mass_kg=kg, qty=qty, centroid_m=c_m, bbox_mm=bbox)


# ------------------------------------------------------------------ MAC
def test_mac_rectangular_wing_matches_standard_formula():
    # Rectangular: Cr = Ct = 200 mm, semispan 800 mm, no sweep.
    # MAC = 2/3 (Cr + Ct - Cr Ct / (Cr + Ct)) = 2/3 (400 - 40000/400) = 2/3 * 300 = 200 mm (= the chord).
    # y_mac = s/3 (1 + 2 l)/(1 + l) = 800/3 * 3/2 = 400 mm (mid semispan); LE x = 0.
    m = mean_aerodynamic_chord(WingPlan(0.8, 0.2, 0.2, 0.0))
    assert m.length_m == pytest.approx(0.2) and m.y_from_root_m == pytest.approx(0.4) and m.le_x_m == pytest.approx(0.0)


def test_mac_tapered_swept_wing_hand_calc():
    # Cr 300, Ct 150, s 1000 mm, LE sweep 30 deg, l = 0.5.
    # MAC = 2/3 (300 + 150 - 300*150/450) = 2/3 (450 - 100) = 233.333 mm
    #     = 2/3 * 300 * (1 + 0.5 + 0.25)/1.5 = 233.333 mm (same, other form)
    # y_mac = 1000/3 * (1 + 1)/1.5 = 444.444 mm; LE x = 444.444 * tan 30 = 256.600 mm.
    # Root LE moved to (120, 35, 10) mm (assembly offset): LE x 376.600, station y 479.444, z 10.
    m = mean_aerodynamic_chord(WingPlan(1.0, 0.3, 0.15, 30.0, (0.12, 0.035, 0.01)))
    assert m.length_m * 1000 == pytest.approx(233.3333, abs=1e-3)
    assert m.length_m == pytest.approx(2 / 3 * (0.3 + 0.15 - 0.3 * 0.15 / 0.45))
    assert m.y_from_root_m * 1000 == pytest.approx(444.4444, abs=1e-3)
    assert m.le_x_m * 1000 == pytest.approx(120 + 444.4444 * math.tan(math.radians(30)), abs=1e-3)
    assert (m.station_y_m * 1000, m.z_m * 1000) == (pytest.approx(479.4444, abs=1e-3), pytest.approx(10))


def test_mac_rejects_invalid_planform_with_actionable_error():
    with pytest.raises(BalanceError) as e:
        mean_aerodynamic_chord(WingPlan(0.8, 0.0, 0.1, 0.0))
    assert e.value.code == "WING_PLAN_INVALID" and e.value.hint


# ------------------------------------------------------------------ mass properties
def test_cg_and_inertia_of_two_point_masses():
    # 1 kg at x = 0 and 3 kg at x = 0.4 m: CG x = (0 + 1.2)/4 = 0.3 m.
    # Iyy = Izz about the CG = 1 * 0.3^2 + 3 * 0.1^2 = 0.09 + 0.03 = 0.12 kg m^2; Ixx = 0 (both on the X axis).
    p = mass_properties([MassItem("a", 1.0, (0.0, 0, 0)), MassItem("b", 3.0, (0.4, 0, 0))])
    assert p.total_kg == 4.0 and p.cg_m[0] == pytest.approx(0.3)
    assert (p.ixx, p.iyy, p.izz) == (pytest.approx(0.0), pytest.approx(0.12), pytest.approx(0.12))


def test_box_inertia_and_products_of_inertia():
    # Uniform box 2 kg, 0.3 x 0.2 x 0.1 m: Ixx = 2/12 (0.04 + 0.01) = 0.0083333, Iyy = 2/12 (0.09 + 0.01) = 0.0166667,
    # Izz = 2/12 (0.09 + 0.04) = 0.0216667 kg m^2.
    assert box_inertia(2.0, (0.3, 0.2, 0.1)) == (pytest.approx(0.0083333, abs=1e-7), pytest.approx(0.0166667, abs=1e-7), pytest.approx(0.0216667, abs=1e-7))
    # 1 kg at (1, 1, 0) m and 1 kg at (-1, -1, 0) m: CG at 0, Ixy = sum m x y = 1 + 1 = 2; Izz = 2 * (1 + 1) = 4; Ixx = 2 * 1 = 2.
    p = mass_properties([MassItem("a", 1.0, (1.0, 1.0, 0.0)), MassItem("b", 1.0, (-1.0, -1.0, 0.0))])
    assert (p.ixy, p.izz, p.ixx, p.ixz) == (pytest.approx(2.0), pytest.approx(4.0), pytest.approx(2.0), pytest.approx(0.0))
    assert p.tensor()[0][1] == pytest.approx(-2.0)


def test_mirrored_panel_is_added_and_qty_multiplies_mass():
    # One starboard part 0.5 kg at y = 0.3 m, mirrored about Y = 0: 1.0 kg total, CG y = 0, Ixx = 2 * 0.5 * 0.3^2 = 0.09.
    # A purchased part qty 4 x 10 g at the centre plane, not mirrored: +40 g.
    items, excl = part_items([part("WNG-001-S01", 0.5, [0.1, 0.3, 0.0]), part("FUS-001-SCR", 0.01, [0.1, 0.0, 0.0], qty=4),
                              part("WNG-001-X", None, [0, 0, 0])], lambda no: no.startswith("WNG-001"))
    assert [i.source for i in items] == ["part", "mirror", "part"] and excl[0]["part_no"] == "WNG-001-X"
    p = mass_properties(items)
    assert p.total_kg == pytest.approx(1.04) and p.cg_m[1] == pytest.approx(0.0, abs=1e-12)
    assert p.ixx == pytest.approx(0.09)


# ------------------------------------------------------------------ envelope, findings, suggestion
def seeded(rules, battery_x=0.13, **kw):
    """Rectangular wing chord 200 mm, root LE at the origin -> MAC 200 mm, LE x 0 (hand calc above).
    Structure 1 kg at x 50 mm (25% MAC, mirrored pair of 0.5 kg) + battery 1 kg at x = battery_x.
    battery 130 mm -> CG x = (50 + 130)/2 = 90 mm = 45% MAC: 10% MAC aft of the 35% aft limit (placeholder rule)."""
    parts = [part("WNG-001-S01", 0.5, [0.05, 0.2, 0.0])]
    pms = [PointMass("Battery", 1.0, (battery_x, 0.0, 0.0))]
    return BalanceInput(parts, lambda no: True, pms, WingPlan(0.8, 0.2, 0.2, 0.0), rules, **kw)


def test_seeded_out_of_envelope_case_fails_with_hand_calc_suggestion(rules):
    r = balance_report(seeded(rules))
    assert r["cg_mm"] == [90.0, 0.0, 0.0] and r["cg_pct_mac"] == 45.0 and r["total_mass_g"] == 2000.0
    f = {x["check"]: x for x in r["findings"]}
    assert f["balance.cg_envelope"]["status"] == "FAIL" and f["balance.cg_envelope"]["rule_id"] == "BAL-CG-001"
    assert "10.0% MAC aft of the aft limit" in f["balance.cg_envelope"]["message"] and "mirrored about Y = 0" in f["balance.cg_envelope"]["message"]
    assert "Move 'Battery'" in f["balance.cg_envelope"]["suggested_fix"]
    assert "balance.point_masses" not in f and f["balance.total_mass"]["status"] == "PASS"
    s = r["suggestion"]
    # target = aft limit - margin = 35 - 2 = 33% -> x_t = 66 mm. Shift dx = (66 - 90) * M / m = -24 * 2 / 1 = -48 mm -> battery 130 -> 82 mm.
    # Check: (50 + 82)/2 = 66 mm. Ballast at the front-most modelled point (x 50 mm): m_b = M (x_t - x_cg)/(x_b - x_t) = 2 (-24)/(-16) = 3 kg.
    assert s["target_pct_mac"] == 33.0 and s["move"]["shift_x_mm"] == -48.0 and s["move"]["to_x_mm"] == 82.0 and s["move"]["direction"] == "forward"
    # The exact 3 kg lands the CG ON the 33% edge, which the check counts as inside the warn margin; the suggestion is rounded up to
    # whole grams, one gram at a time, until the CG is clear of the margin: 3001 g (and 2 + 3.001 kg is now just above the 5 kg limit).
    assert s["ballast"]["exact_mass_g"] == 3000.0 and s["ballast"]["mass_g"] == 3001.0 and s["ballast"]["rounding"] == "ceil"
    assert s["ballast"]["arm_x_mm"] == 50.0
    assert s["ballast"]["new_total_mass_g"] == 5001.0 and s["ballast"]["exceeds_mass_limit"] is True
    # middle target 30% -> x 60 mm -> dx = (60 - 90) * 2 = -60 mm; ballast at a given arm x = -100 mm: 2 (60 - 90)/(-100 - 60) = 0.375 kg.
    r2 = balance_report(seeded(rules), target="middle", ballast_x_mm=-100)
    assert r2["suggestion"]["move"]["shift_x_mm"] == -60.0 and r2["suggestion"]["ballast"]["mass_g"] == 375.0
    # applying the suggested move really puts the CG on the target
    r3 = balance_report(seeded(rules, battery_x=0.082))
    assert r3["cg_pct_mac"] == 33.0 and {x["check"]: x["status"] for x in r3["findings"]}["balance.cg_envelope"] == "PASS"


def test_warn_band_forward_fail_and_no_point_masses_warning(rules):
    stat = lambda bx: {x["check"]: x["status"] for x in balance_report(seeded(rules, battery_x=bx))["findings"]}["balance.cg_envelope"]
    assert stat(0.086) == "WARN"          # CG 68 mm = 34% MAC: inside, within 2% of the 35% aft limit
    assert stat(0.07) == "PASS"           # 30% MAC
    assert stat(0.03) == "FAIL"           # CG 40 mm = 20% MAC: forward of 25%
    inp = seeded(rules)
    inp.point_masses = []
    r = balance_report(inp)
    f = {x["check"]: x for x in r["findings"]}
    assert f["balance.point_masses"]["status"] == "WARN" and "modelled structure" in f["balance.point_masses"]["message"]
    assert r["suggestion"]["move"] is None                         # nothing to move -> ballast only


def test_mass_lateral_limits_and_disabled_check(rules):
    heavy = seeded(rules)
    heavy.point_masses = [PointMass("Battery", 4.85, (0.05, 0.0, 0.0))]          # 1 + 4.85 = 5.85 kg > 5 kg
    f = {x["check"]: x for x in balance_report(heavy)["findings"]}
    assert f["balance.total_mass"]["status"] == "FAIL" and f["balance.total_mass"]["rule_id"] == "BAL-MASS-001"
    near = seeded(rules)
    near.point_masses = [PointMass("Battery", 3.85, (0.05, 0.0, 0.0))]           # 4.85 kg: within 5% of 5 kg
    assert {x["check"]: x["status"] for x in balance_report(near)["findings"]}["balance.total_mass"] == "WARN"
    side = seeded(rules)
    side.point_masses = [PointMass("Camera", 1.0, (0.06, 0.03, 0.0))]           # CG y = 15 mm > 10 mm limit
    assert {x["check"]: x["status"] for x in balance_report(side)["findings"]}["balance.cg_lateral"] == "FAIL"
    off = seeded(rules, check=NS(severity_on_fail="FAIL", rule_id="AWC-CGE-001", enabled=False))
    cg = {x["check"]: x for x in balance_report(off)["findings"]}["balance.cg_envelope"]
    assert cg["status"] == "WARN" and "disabled" in cg["message"]


def test_no_wing_reference_warns_and_report_is_deterministic(rules):
    inp = seeded(rules)
    inp.plan, inp.no_mac_reason = None, "this design is built from a fuselage"
    r = balance_report(inp)
    assert r["mac"] is None and r["cg_pct_mac"] is None
    assert {x["check"]: x["status"] for x in r["findings"]}["balance.cg_envelope"] == "WARN"
    a = json.dumps(balance_report(seeded(rules)), sort_keys=True)
    assert a == json.dumps(balance_report(seeded(rules)), sort_keys=True)


def test_suggestion_named_mass_and_unknown_name(rules):
    inp = seeded(rules)
    inp.point_masses = [PointMass("Battery", 1.0, (0.13, 0, 0)), PointMass("Camera", 0.5, (0.02, 0, 0))]
    # M = 2.5 kg, CG = (50*1 + 130*1 + 20*0.5)/2.5 = 76 mm = 38% MAC; target 33% (66 mm). Camera (0.5 kg): dx = -10 * 2.5 / 0.5 = -50 mm.
    s = balance_report(inp, movable="camera")["suggestion"]
    assert s["move"]["name"] == "Camera" and s["move"]["shift_x_mm"] == -50.0 and s["move"]["chosen"] == "named"
    with pytest.raises(BalanceError) as e:
        balance_report(inp, movable="Payload")
    assert e.value.code == "POINT_MASS_UNKNOWN" and "Battery" in e.value.hint


@pytest.mark.parametrize("bad,needle", [
    ([{"name": "B", "mass_g": -5, "x_mm": 0, "y_mm": 0, "z_mm": 0}], "mass_g"),
    ([{"name": "B", "mass_g": 5, "x_mm": float("nan"), "y_mm": 0, "z_mm": 0}], "x_mm"),
    ([{"name": "B", "mass_g": "heavy", "x_mm": 0, "y_mm": 0, "z_mm": 0}], "must be a number"),
    ([{"name": "B", "mass_g": 5, "x_mm": 0, "y_mm": 0}], "missing z_mm"),
    ([{"name": "B", "mass_g": 5, "x_mm": 0, "y_mm": 0, "z_mm": 0, "mass_kg": 1}], "unknown field"),
    ([{"name": "B", "mass_g": 5, "x_mm": 0, "y_mm": 0, "z_mm": 0}, {"name": "b", "mass_g": 5, "x_mm": 0, "y_mm": 0, "z_mm": 0}], "used twice"),
    ([{"name": "B", "mass_g": 5, "x_mm": 0, "y_mm": 0, "z_mm": 0, "box_mm": [10, 0, 5]}], "box_mm[1]"),
])
def test_point_mass_validation_names_the_field(bad, needle):
    with pytest.raises(BalanceError) as e:
        parse_point_masses(bad)
    assert e.value.code == "POINT_MASS_INVALID" and needle in e.value.message and e.value.hint is not None


def test_point_mass_round_trip_is_si_internally():
    p = parse_point_masses([{"name": " Battery ", "mass_g": 350, "x_mm": 120, "y_mm": 0, "z_mm": -15, "box_mm": [70, 35, 30]}])[0]
    assert p.name == "Battery" and p.mass_kg == pytest.approx(0.35) and p.pos_m == pytest.approx((0.12, 0.0, -0.015))
    assert p.to_dict() == {"name": "Battery", "mass_g": 350.0, "x_mm": 120.0, "y_mm": 0.0, "z_mm": -15.0, "box_mm": [70.0, 35.0, 30.0]}


# ------------------------------------------------------------------ rule file
def test_balance_rules_are_traceable_and_placeholder(schema_dir):
    rs = load_ruleset(CONFIG / "rules", schema_dir)
    assert rs.trace("BAL-CG-001").file == "balance.yaml" and rs.trace("BAL-MASS-001").path == "mass_limits"
    assert "balance.yaml" in rs.placeholder_files
    assert (rs.balance.cg_limits.forward_limit_pct_mac, rs.balance.cg_limits.aft_limit_pct_mac) == \
           (rs.mass_budget.cg_envelope.cg_min_pct_mac, rs.mass_budget.cg_envelope.cg_max_pct_mac)


def test_invalid_balance_file_is_refused_and_missing_file_only_warns(texts, schema_dir):
    bad = dict(texts)
    bad["balance.yaml"] = bad["balance.yaml"].replace("aft_limit_pct_mac: 35", "aft_limit_pct_mac: 20")
    rs, issues = validate_texts(bad, schema_dir)
    errs = [i for i in issues if i.severity == "ERROR"]
    assert rs is None and any(i.file == "balance.yaml" and i.path == "cg_limits" and i.rule_id == "BAL-CG-001" and "forward_limit_pct_mac" in i.message for i in errs)
    bad["balance.yaml"] = texts["balance.yaml"].replace("max_total_mass_g: 5000", "max_total_mass_g: -1")
    rs, issues = validate_texts(bad, schema_dir)
    assert rs is None and any(i.path == "mass_limits.max_total_mass_g" and i.line for i in issues)
    missing = {k: v for k, v in texts.items() if k != "balance.yaml"}
    rs, issues = validate_texts(missing, schema_dir)
    assert rs is not None and rs.balance is None
    assert any(i.file == "balance.yaml" and i.severity == "WARNING" and "cannot run" in i.message for i in issues)


def test_envelope_mismatch_with_mass_budget_warns(texts, schema_dir):
    texts["balance.yaml"] = texts["balance.yaml"].replace("forward_limit_pct_mac: 25", "forward_limit_pct_mac: 22")
    rs, issues = validate_texts(texts, schema_dir)
    assert rs is not None
    assert any(i.source == "crossref" and i.severity == "WARNING" and "MSB-CG-001" in i.message for i in issues)


# ------------------------------------------------------------------ API (fabricated design: no CAD build)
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
        pr = Project(name="Balance"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="wing.step", ext=".step", sha256="0" * 64, status="READY",
                    ingest={"analysis": {"part_class": "wing", "unit_scale": 1.0, "flags": [],
                                         "params": {"semispan_mm": 800.0, "root_chord_mm": 200.0, "tip_chord_mm": 200.0, "le_sweep_deg": 0.0}}},
                    confirm={"part_class": "wing", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "t"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="WNG-001", name="Wing", part_class="wing"))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=rs.ruleset_id, options={},
                   summary={"kind": "wing", "mirror_factor": 2, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        # one starboard segment 0.5 kg at x 50 mm, y 200 mm (+ its port mirror): structure 1 kg at x 50 mm (25% MAC)
        s.add(DesignPart(design_id=d.id, part_no="WNG-001-S01", name="Segment 1", kind="print_segment", material_id="pla", process="print",
                         mass_kg=0.5, centroid_m=[0.05, 0.2, 0.0], bbox_mm=[0, 0, -10, 200, 400, 10]))
        s.commit()
        did = d.id
    pkg = st.state_dir / "designs" / str(did) / "package"
    pkg.mkdir(parents=True)
    (pkg / "design_document.md").write_text("# Design document\n\n## 6. Not covered\n")
    (pkg / "findings.csv").write_text("status,check,rule_id,rule_version,part_no,location_mm,message,suggested_fix\nPASS,mass.section_budget,MSB-SEC-001,1,,,ok,\n")
    (pkg / "manifest.json").write_text(json.dumps({"design": {}, "files": {"design_document.md": "x"}}))
    return TestClient(app), did, pkg


def test_api_balance_point_masses_and_package(api):
    c, did, pkg = api
    r = c.get(f"/api/designs/{did}/balance")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["cg_mm"] == [50.0, 0.0, 0.0] and b["cg_pct_mac"] == 25.0 and b["mac"]["length_mm"] == 200.0
    assert b["envelope"]["rule_id"] == "BAL-CG-001" and b["placeholder_rules"] is True and "not a stability" in b["disclaimer"]
    assert {f["check"]: f["status"] for f in b["findings"]}["balance.point_masses"] == "WARN"

    bad = c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [{"name": "Battery", "mass_g": 0, "x_mm": 1, "y_mm": 0, "z_mm": 0}], "updated_by": "ana"})
    assert bad.status_code == 422 and "POINT_MASS_INVALID" in bad.json()["detail"] and "mass_g" in bad.json()["detail"]
    assert c.put(f"/api/designs/{did}/point-masses", json={"point_masses": []}).status_code == 422       # who is required

    ok = c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [{"name": "Battery", "mass_g": 1000, "x_mm": 130, "y_mm": 0, "z_mm": 0}], "updated_by": "ana"})
    assert ok.status_code == 200, ok.text
    b = ok.json()
    # hand calc: (1 kg x 50 + 1 kg x 130)/2 = 90 mm = 45% MAC -> FAIL; move the battery 48 mm forward (see the seeded test)
    assert b["cg_pct_mac"] == 45.0 and {f["check"]: f["status"] for f in b["findings"]}["balance.cg_envelope"] == "FAIL"
    assert b["suggestion"]["move"]["shift_x_mm"] == -48.0 and b["point_masses_updated"]["by"] == "ana"
    d = c.get(f"/api/designs/{did}").json()
    assert d["options"]["point_masses"][0]["name"] == "Battery" and d["options"]["point_masses_log"][-1]["count"] == 1
    assert d["number"] == 1 and len(c.get(f"/api/projects/{d['project_id']}/designs").json()) == 1          # no new version
    assert c.get(f"/api/designs/{did}/balance?target=middle").json()["suggestion"]["move"]["shift_x_mm"] == -60.0
    assert c.get(f"/api/designs/{did}/balance?movable=Nope").status_code == 422

    # package documents: section, findings rows, manifest hash - replaced, not duplicated, on every change
    c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [{"name": "Battery", "mass_g": 1000, "x_mm": 82, "y_mm": 0, "z_mm": 0}], "updated_by": "ana"})
    doc = (pkg / "design_document.md").read_text()
    assert doc.count("## 7. Centre of gravity and balance") == 1 and "33.0% MAC" in doc and "Rule checks only" in doc and "## 6. Not covered" in doc
    rows = list(csv.DictReader(io.StringIO((pkg / "findings.csv").read_text())))
    assert rows[0]["check"] == "mass.section_budget" and sum(r["check"] == "balance.cg_envelope" for r in rows) == 1
    assert {r["check"]: r["status"] for r in rows}["balance.cg_envelope"] == "PASS"
    man = json.loads((pkg / "manifest.json").read_text())
    import hashlib
    assert man["files"]["design_document.md"] == hashlib.sha256((pkg / "design_document.md").read_bytes()).hexdigest() and "balance.json" in man["files"]
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/export").content))
    assert "Centre of gravity and balance" in z.read("design_document.md").decode() and "balance.json" in z.namelist()


def test_api_balance_refuses_unready_and_locked_designs(api):
    c, did, _ = api
    from dronecad.app.db import Design
    app = c.app
    with app.state.sm() as s:
        s.get(Design, did).state = "APPROVED"; s.commit()
    r = c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [], "updated_by": "x"})
    assert r.status_code == 409 and "new design version" in r.json()["detail"]
    with app.state.sm() as s:
        d = s.get(Design, did); d.state, d.status = "DRAFT", "GENERATING"; s.commit()
    assert c.get(f"/api/designs/{did}/balance").status_code == 409


def test_design_page_summary_includes_balance_blockers(api):
    """The release gate blocks on BAL-CG-001 FAIL; the design endpoint must carry that same finding so no pass/fail summary hides it."""
    c, did, _ = api
    d = c.get(f"/api/designs/{did}").json()
    bc = d["balance_check"]
    assert bc["error"] is None and bc["counts"]["FAIL"] == 0 and d["findings"] == []
    c.put(f"/api/designs/{did}/point-masses", json={"point_masses": [{"name": "Battery", "mass_g": 1000, "x_mm": 130, "y_mm": 0, "z_mm": 0}], "updated_by": "ana"})
    d = c.get(f"/api/designs/{did}").json()
    fails = [f for f in d["balance_check"]["findings"] if f["status"] == "FAIL"]
    assert d["balance_check"]["counts"]["FAIL"] == len(fails) >= 1 and any(f["rule_id"] == "BAL-CG-001" for f in fails)
    assert d["findings"] == [] and d["summary"]["findings"]["FAIL"] == 0            # stored design checks are untouched (kept separate and labelled)
    rel = c.get(f"/api/designs/{did}/release").json()
    blk = next(b for b in rel["blockers"] if b["kind"] == "fail_findings")
    assert {i["rule_id"] for i in blk["items"]} >= {f["rule_id"] for f in fails}      # same findings as the release blockers
