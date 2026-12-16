"""Remaining-scope tools (docs/REMAINING_SCOPE.md): linkage kinematics, living hinge, mesh sliver guard, snapshot parity.
Expected numbers are worked out by hand in the comments, not copied from the code."""
import math
import shutil

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.remaining import RemainingError, linkage, living_hinge, mesh_guard, snapshot_parity
from dronecad.rules import load_ruleset
from dronecad.rules.manager import RuleSetManager

from conftest import CONFIG, ROOT


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


@pytest.fixture(scope="module")
def R(rs):
    return rs.remaining


def test_rule_file_is_placeholder_and_complete(rs, R):
    assert "remaining.yaml" in rs.placeholder_files
    for rid in (R.linkage.rule_id, R.living_hinge.rule_id, R.fuselage_quick_release.rule_id, R.mesh_guard.rule_id, R.snapshot.rule_id):
        assert rid in rs.rule_index
    assert R.mesh_guard.warn_flagged_pct < R.mesh_guard.fail_flagged_pct


def test_servo_arm_slot_is_sized_from_the_rule(rs, R):
    """RMN-SAS-001: width = arm thickness + 2 x clearance; length = 2 x arm (RMN-LNK-001) x sin(swing / 2) + 2 x margin, on the arm axis."""
    import copy
    import math

    import numpy as np
    from dronecad.generate.components import arm_slot_plan
    from dronecad.generate.model import GenerationError
    comp = rs.component("servo_micro_9g")
    zb = lambda zn: (np.array(zn.min_mm, float), np.array(zn.max_mm, float))
    sp = arm_slot_plan(rs, comp, 100.0, 200.0, zb, "s")
    S = R.servo_arm_slot
    assert S.rule_id == "RMN-SAS-001" and S.rule_id in rs.rule_index
    assert sp["w"] == pytest.approx(S.arm_thickness_mm + 2 * S.side_clearance_mm)
    assert sp["y1"] - sp["y0"] == pytest.approx(2 * R.linkage.servo_arm_length_mm * math.sin(math.radians(S.swing_angle_deg / 2)) + 2 * S.length_margin_mm)
    assert (sp["y0"] + sp["y1"]) / 2 == pytest.approx(200.0) and sp["x"] == pytest.approx(100.0)
    rs2 = copy.deepcopy(rs)
    object.__setattr__(rs2.remaining, "servo_arm_slot", None)
    with pytest.raises(GenerationError) as e:
        arm_slot_plan(rs2, comp, 0, 0, zb, "s")
    assert e.value.code == "ARM_SLOT_RULE_MISSING" and "remaining.yaml" in e.value.hint


# ------------------------------------------------------------------ linkage kinematics
def test_linkage_long_rod_matches_the_small_angle_hand_value(R):
    # Servo 1000 mm away, horn 15 mm, arm 10 mm, 5 deg: the rod is nearly parallel to the layout x axis, so the arm tip must move
    # sideways by the same 15*sin(5 deg) = 1.3073 mm as the horn hole: sin(theta) = 1.3073 / 10 -> theta = 7.512 deg.
    lay = linkage.planar_layout(15.0, 1000.0)
    res = linkage.analyse(arm_length_mm=10.0, deflection_deg=5.0, rules=R.linkage, **lay)
    want = math.degrees(math.asin(15 * math.sin(math.radians(5)) / 10))
    assert want == pytest.approx(7.512, abs=0.001)
    row = next(r for r in res["rows"] if r["deflection_deg"] == 5.0)
    assert abs(row["servo_deg"]) == pytest.approx(want, abs=0.1)
    assert res["lever_ratio"] == pytest.approx(10 / 15, abs=1e-4)
    assert res["bind_at_deg"] == []
    # symmetric layout: -5 deg gives the mirror angle
    rowm = next(r for r in res["rows"] if r["deflection_deg"] == -5.0)
    assert rowm["servo_deg"] == pytest.approx(-row["servo_deg"], abs=0.1)


def test_linkage_planar_rod_length_is_pythagoras(R):
    # Level layout: servo pivot 60 mm in front of the hinge axis, horn hole 15 mm below it and the pivot level with the hole.
    # Arm tip at neutral points straight at the horn hole's x offset... rod from arm tip (La toward the horn) is 60 - 12 = 48?
    # The neutral arm is perpendicular to the rod where possible, i.e. the arm tip sits 12 mm off the line: rod = sqrt(60^2 - 12^2) = 58.788.
    res = linkage.analyse(arm_length_mm=12.0, deflection_deg=20.0, rules=R.linkage, **linkage.planar_layout(15.0, 60.0))
    assert res["rod_length_mm"] == pytest.approx(math.sqrt(60 ** 2 - 12 ** 2), abs=0.01)
    assert res["neutral_perpendicular"] is True


def test_linkage_binds_when_the_arm_cannot_reach(R):
    # arm 2 mm against a 30 mm horn at 30 deg: the hole moves 15 mm sideways, the arm can only move 2 mm, so the rod binds.
    res = linkage.analyse(arm_length_mm=2.0, deflection_deg=30.0, rules=R.linkage, **linkage.planar_layout(30.0, 200.0))
    assert res["bind_at_deg"]
    fs = linkage.evaluate(res, R.linkage)
    assert any(f["status"] == "FAIL" for f in fs)
    assert all(f["rule_id"] == R.linkage.rule_id for f in fs)


def test_linkage_bad_input_fails_loudly(R):
    with pytest.raises(RemainingError) as e:
        linkage.analyse(arm_length_mm=-1.0, deflection_deg=20.0, rules=R.linkage, **linkage.planar_layout(15.0, 60.0))
    assert e.value.code == "LINKAGE_BAD_INPUT" and e.value.hint


def test_linkage_is_deterministic(R):
    a = linkage.analyse(arm_length_mm=12.0, deflection_deg=25.0, rules=R.linkage, **linkage.planar_layout(15.0, 60.0))
    b = linkage.analyse(arm_length_mm=12.0, deflection_deg=25.0, rules=R.linkage, **linkage.planar_layout(15.0, 60.0))
    assert a == b


# ------------------------------------------------------------------ living hinge
def test_living_hinge_strain_hand_check():
    # eps = t * theta / (2 L): 0.6 mm * (30 deg = 0.5236 rad) / (2 * 8 mm) = 0.019635 -> 1.9635 %
    assert living_hinge.strain_pct(0.6, 8.0, 30.0) == pytest.approx(1.9635, abs=1e-3)


def test_living_hinge_pass_fail_and_unruled(R):
    ok = living_hinge.check(R.living_hinge, material="petg", process="print", printed_flat=True)
    assert ok["verdict"] == "PASS" and ok["strain_pct"] == pytest.approx(1.9635, abs=1e-3)
    assert ok["utilisation_ratio"] == pytest.approx(1.9635 / 3.0, abs=1e-3)        # PETG allowable 3 % PLACEHOLDER
    # standing print: layer lines cross the hinge
    bad = living_hinge.check(R.living_hinge, material="petg", process="print", printed_flat=False)
    assert bad["verdict"] == "FAIL" and any(f["code"] == "LIVING_HINGE_PRINT_ORIENTATION" for f in bad["findings"])
    # thick web: 1.5 * 0.5236 / (2*8) = 4.9 % > 3 %
    thick = living_hinge.check(R.living_hinge, material="petg", process="print", thickness_mm=1.5, printed_flat=True)
    assert thick["verdict"] == "FAIL" and any(f["code"] == "LIVING_HINGE_STRAIN_EXCEEDED" for f in thick["findings"])
    with pytest.raises(RemainingError) as e:
        living_hinge.check(R.living_hinge, material="unobtainium", process="print")
    assert e.value.code == "LIVING_HINGE_MATERIAL_NOT_RULED"


def test_living_hinge_coupon_is_a_real_solid(R):
    s = living_hinge.coupon_solid(R.living_hinge)
    assert s.isValid() and s.Volume() > 500


# ------------------------------------------------------------------ mesh guard
def _box_with_sliver():
    box = trimesh.creation.box(extents=(10, 10, 10))
    sl = trimesh.Trimesh(vertices=[[0, 0, 20], [10, 0, 20], [5, 0.01, 20]], faces=[[0, 1, 2]], process=False)   # height 0.01 mm over a 10 mm edge
    return trimesh.util.concatenate([box, sl])


def test_mesh_guard_flags_a_sliver_with_a_location(R):
    m = _box_with_sliver()
    before = m.vertices.copy()
    res = mesh_guard.analyse(m, R.mesh_guard)
    assert res["counts"]["sliver"] == 1 and res["triangles"] == 13        # 12 box triangles + 1 sliver
    assert res["flagged_pct"] == pytest.approx(100 / 13, abs=1e-3)       # 7.69 % > warn 0.5 %, < fail 20 %
    assert res["verdict"] == "WARN"
    f = next(f for f in res["findings"] if f["code"] == "MESH_SLIVERS_WARN")
    assert f["rule_id"] == R.mesh_guard.rule_id
    loc = next(l for l in res["locations"] if l["category"] == "sliver")
    assert loc["triangle_ids"] == [12] and "z" in loc["hint"]
    assert res["changed_geometry"] is False
    assert np.array_equal(m.vertices, before)                               # nothing silently repaired


def test_mesh_guard_zero_area_is_a_fail(R):
    m = trimesh.Trimesh(vertices=[[0, 0, 0], [5, 0, 0], [10, 0, 0], [0, 5, 5]], faces=[[0, 1, 2], [0, 1, 3]], process=False)   # first triangle is collinear
    res = mesh_guard.analyse(m, R.mesh_guard)
    assert res["verdict"] == "FAIL" and any(f["code"] == "MESH_ZERO_AREA_TRIANGLES" for f in res["findings"])


def test_mesh_guard_clean_box_passes(R):
    res = mesh_guard.analyse(trimesh.creation.box(extents=(40, 20, 10)), R.mesh_guard)
    assert res["verdict"] == "PASS" and res["counts"]["flagged_total"] == 0


def test_mesh_guard_repair_preview_changes_nothing(R):
    m = _box_with_sliver()
    before = (m.vertices.copy(), m.faces.copy())
    pv = mesh_guard.repair_preview(m, R.mesh_guard)
    assert pv["applied"] is False
    assert np.array_equal(m.vertices, before[0]) and np.array_equal(m.faces, before[1])


def test_mesh_guard_on_the_sample_wing_names_the_knife_edge(R):
    m = trimesh.load(str(ROOT / "samples" / "cad" / "wing_rough.stl"), force="mesh", process=False)
    res = mesh_guard.analyse(m, R.mesh_guard, 1.0)
    assert res["triangles"] > 100 and res["verdict"] in ("WARN", "PASS")
    assert res["counts"]["thin_wall_sampled_faces"] > 0         # trailing edge is a knife edge
    assert res["locations"]


# ------------------------------------------------------------------ snapshot parity
@pytest.fixture()
def mgr(rules_copy, tmp_path, schema_dir):
    return RuleSetManager(rules_copy, schema_dir, tmp_path / "state")


def test_snapshot_parity_pass_missing_tampered_and_differs(mgr, rules_copy, schema_dir, tmp_path, R):
    P = R.snapshot
    rid = mgr.active.ruleset_id
    ok = snapshot_parity.check(mgr, rid, P)
    assert ok["verdict"] == "PASS" and {f["code"] for f in ok["findings"]} >= {"SNAPSHOT_FOUND", "SNAPSHOT_HASH_OK", "SNAPSHOT_EQUALS_ACTIVE"}
    miss = snapshot_parity.check(mgr, "0" * 64, P)
    assert miss["verdict"] == "FAIL" and any(f["code"] == "SNAPSHOT_MISSING" for f in miss["findings"])
    # a rule file changed on disk and the app restarted: the old snapshot is intact, the active set differs
    f = rules_copy / "materials.yaml"
    f.write_text(f.read_text().replace("density_kg_m3: 1550", "density_kg_m3: 1560"))
    mgr2 = RuleSetManager(rules_copy, schema_dir, tmp_path / "state")
    assert mgr2.active.ruleset_id != rid
    d = snapshot_parity.check(mgr2, rid, P)
    assert d["verdict"] == "WARN" and any(f["code"] == "SNAPSHOT_DIFFERS_FROM_ACTIVE" for f in d["findings"])
    assert d["changes_total"] >= 1
    # tamper with the stored copy: the content hash no longer matches the recorded id
    snap = tmp_path / "state" / "snapshots" / rid / "materials.yaml"
    snap.write_text(snap.read_text().replace("density_kg_m3: 1550", "density_kg_m3: 1551"))
    t = snapshot_parity.check(mgr2, rid, P)
    assert t["verdict"] == "FAIL" and any(f["code"] == "SNAPSHOT_HASH_MISMATCH" for f in t["findings"])


# ------------------------------------------------------------------ API
@pytest.fixture()
def client(tmp_path):
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    c.pid = c.post("/api/projects", json={"name": "T"}).json()["id"]
    return c


def test_api_summary_and_checks(client):
    s = client.get("/api/remaining/summary").json()
    assert s["available"] and "NOT" in s["disclaimer"].upper() and s["rules"]["linkage"] == "RMN-LNK-001"
    r = client.post("/api/remaining/linkage/check", json={"horn_radius_mm": 15, "servo_distance_mm": 60, "arm_length_mm": 12, "deflection_deg": 20})
    assert r.status_code == 200 and r.json()["result"]["rod_length_mm"] == pytest.approx(math.sqrt(60 ** 2 - 12 ** 2), abs=0.01)
    assert r.json()["arm_options"]
    bad = client.post("/api/remaining/linkage/check", json={"arm_length_mm": 12})
    assert bad.status_code == 422 or (bad.status_code == 400 and bad.json()["detail"]["code"] == "LINKAGE_BAD_INPUT")
    h = client.post("/api/remaining/living-hinge/check", json={"material": "petg", "process": "print", "printed_flat": True}).json()
    assert h["verdict"] == "PASS"
    u = client.post("/api/remaining/living-hinge/check", json={"material": "unobtainium"})
    assert u.status_code in (400, 409, 422) and u.json()["detail"]["code"] == "LIVING_HINGE_MATERIAL_NOT_RULED"
    c = client.get("/api/remaining/living-hinge/coupon?format=stl")
    assert c.status_code == 200 and len(c.content) > 200 and c.headers["X-Rule-Id"] == "RMN-LHG-001"


def test_api_mesh_guard_on_upload_and_ingest_warning(client):
    with open(ROOT / "samples" / "cad" / "wing_rough.stl", "rb") as f:
        r = client.post(f"/api/projects/{client.pid}/uploads", files={"file": ("wing_rough.stl", f)}, data={"part_hint": "auto"})
    assert r.status_code == 201, r.text
    up = r.json()
    mg = up["ingest"].get("mesh_guard")
    assert mg and mg["rule_id"] == "RMN-MSH-001" and mg["changed_geometry"] is False
    g = client.get(f"/api/uploads/{up['id']}/mesh-guard").json()
    assert g["cached"] is True and g["verdict"] == mg["verdict"]
    g2 = client.get(f"/api/uploads/{up['id']}/mesh-guard?fresh=true").json()
    assert g2["cached"] is False and g2["counts"] == mg["counts"]
    pv = client.post(f"/api/uploads/{up['id']}/mesh-guard/repair-preview").json()
    assert pv["applied"] is False
    # a STEP is not a mesh
    with open(ROOT / "samples" / "cad" / "wing_rough.step", "rb") as f:
        s = client.post(f"/api/projects/{client.pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    r = client.get(f"/api/uploads/{s['id']}/mesh-guard")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "MESH_GUARD_NOT_A_MESH"


def test_api_snapshot_parity_empty_and_unknown_design(client):
    r = client.get("/api/snapshot-parity").json()
    assert r["verdict"] == "PASS" and r["rulesets"] == []
    assert client.get("/api/designs/9999/snapshot-parity").status_code == 404
    assert client.get("/api/designs/9999/part-count").status_code == 404
