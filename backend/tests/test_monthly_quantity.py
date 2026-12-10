"""Monthly quantity drives the manufacturing process (monthly_quantity.yaml, docs/MONTHLY_QUANTITY.md).

Fast tests: rule file validation and cross-file checks (with rule ids), the hand-checked band -> technique table, the plain sentence
with rule ids, the stand-in technique for definition-only processes, tooling facts read from existing rule values, loud errors, the
project field (not set by default, migration of an old database), the API round trip, overrides recorded (never silent) and the
'not set behaves exactly as before' guarantee."""
import json
import shutil

import pytest
import trimesh
from fastapi.testclient import TestClient

from dronecad.quantity import QuantityError
from dronecad.quantity.recommend import bands_table, check_quantity, classify, recommend, recommend_class
from dronecad.rules import load_ruleset
from dronecad.rules.loader import validate_texts

from conftest import CONFIG


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas")


# ---------------------------------------------------------------- rules
def test_rule_file_loads_placeholder_and_traceable(rs):
    qf = rs.monthly_quantity
    assert qf is not None and "monthly_quantity.yaml" in rs.placeholder_files
    ids = sorted(r for r, ref in rs.rule_index.items() if ref.file == "monthly_quantity.yaml")
    assert ids == ["QTY-BND-001", "QTY-BND-002", "QTY-BND-003", "QTY-BND-004", "QTY-BND-005", "QTY-CMP-001", "QTY-INP-001"]
    assert rs.trace("QTY-BND-004").path == "bands[3]"
    assert (qf.input.min_units_per_month_count, qf.input.max_units_per_month_count) == (1, 20000)
    # every technique named exists in techniques.yaml: no new process is invented
    known = {t.id for t in rs.techniques.techniques}
    assert {p for b in bands_table(rs) for p in (v["id"] for v in b["processes"].values())} <= known


@pytest.mark.parametrize("old,new,needle,rule_id", [
    ("    from_units_per_month_count: 10\n", "    from_units_per_month_count: 12\n", "a gap in the quantity bands", "QTY-BND-002"),
    ("    from_units_per_month_count: 100\n", "    from_units_per_month_count: 90\n", "an overlap in the quantity bands", "QTY-BND-003"),
    ("    to_units_per_month_count: 20000\n", "    to_units_per_month_count: 15000\n", "must cover the whole accepted range", "QTY-BND-005"),
    ("fittings: injection_moulded_shell,", "fittings: warp_moulding,", "'warp_moulding' is not defined in techniques.yaml", "QTY-BND-005"),
    ("rib_plate: cnc_routed_plate, spar: purchased_tube_spar}\n  - rule_id: QTY-BND-002", "rib_plate: epp_moulded, spar: purchased_tube_spar}\n  - rule_id: QTY-BND-002",
     "does not make rib_plate parts", "QTY-BND-001"),
    ("fuselage: epp_moulded,\n                fittings: injection_moulded_shell", "fuselage: 3d_printed,\n                fittings: injection_moulded_shell",
     "is not suitable at 1000 per month", "QTY-BND-005"),
    ("  variant: composite\n", "  variant: print_prototype\n", "is built by method 'print'", "QTY-CMP-001"),
    ("  max_units_per_month_count: 1500\n", "  max_units_per_month_count: 9000\n", "is not suitable at 9000 per month", "QTY-CMP-001"),
    ("  max_units_per_month_count: 20000\n", "  max_units_per_month_count: 0\n", "less than the minimum of 1", "QTY-INP-001"),
    ("    reason: so few a month", "    bogus: 1\n    reason: so few a month", "'bogus' is not allowed", "QTY-BND-001"),
])
def test_invalid_rule_file_is_rejected_with_rule_id(texts, schema_dir, old, new, needle, rule_id):
    f = "monthly_quantity.yaml"
    assert old in texts[f], old
    bad = dict(texts)
    bad[f] = bad[f].replace(old, new, 1)
    r, issues = validate_texts(bad, schema_dir)
    hits = [i for i in issues if i.file == f and i.severity == "ERROR" and needle in i.message]
    assert r is None and hits, [str(i) for i in issues if i.severity == "ERROR"]
    assert any(i.rule_id == rule_id for i in hits)


def test_missing_file_warns_and_fails_loudly(texts, schema_dir):
    gone = dict(texts)
    del gone["monthly_quantity.yaml"]
    r, issues = validate_texts(gone, schema_dir)
    assert r is not None and r.monthly_quantity is None
    assert any(i.file == "monthly_quantity.yaml" and i.severity == "WARNING" for i in issues)
    with pytest.raises(QuantityError) as e:
        recommend(r, 500)
    assert e.value.code == "QUANTITY_RULES_MISSING" and e.value.status == 409 and e.value.hint


# ---------------------------------------------------------------- recommendation table (hand-checked against the rule file)
TABLE = {   # quantity -> part class -> (band rule, recommended technique, technique DroneCAD makes)
    5: {"wing": ("QTY-BND-001", "3d_printed", "3d_printed"), "fuselage": ("QTY-BND-001", "3d_printed", "3d_printed"),
        "fittings": ("QTY-BND-001", "3d_printed", None), "rib_plate": ("QTY-BND-001", "cnc_routed_plate", None),
        "spar": ("QTY-BND-001", "purchased_tube_spar", None)},
    50: {"wing": ("QTY-BND-002", "foam_core_hotwire", "foam_core_hotwire"), "tail": ("QTY-BND-002", "foam_core_hotwire", "foam_core_hotwire"),
         "fuselage": ("QTY-BND-002", "vacuum_cast_silicone", "3d_printed"), "fittings": ("QTY-BND-002", "vacuum_cast_silicone", None)},
    200: {"wing": ("QTY-BND-003", "foam_core_hotwire", "foam_core_hotwire"), "fuselage": ("QTY-BND-003", "3d_printed", "3d_printed"),
          "fittings": ("QTY-BND-003", "3d_printed", None)},
    500: {"wing": ("QTY-BND-004", "epp_moulded", "epp_moulded"), "fuselage": ("QTY-BND-004", "epp_moulded", "epp_moulded"),
          "control_surface": ("QTY-BND-004", "epp_moulded", "epp_moulded"), "fittings": ("QTY-BND-004", "cnc_milled_metal_fitting", None)},
    3000: {"wing": ("QTY-BND-005", "epp_moulded", "epp_moulded"), "fuselage": ("QTY-BND-005", "epp_moulded", "epp_moulded"),
           "fittings": ("QTY-BND-005", "injection_moulded_shell", None), "spar": ("QTY-BND-005", "purchased_tube_spar", None)},
}


@pytest.mark.parametrize("n", sorted(TABLE))
def test_band_table(rs, n):
    for cls, (band, tech, make) in TABLE[n].items():
        r = recommend_class(rs, n, cls)
        assert (r["band"]["rule_id"], r["technique"]["id"]) == (band, tech), (n, cls)
        if make is not None:
            assert r["make_with"]["id"] == make, (n, cls)
        assert band in r["sentence"] and r["technique"]["rule_id"] in r["sentence"] and f"{n:,}" in r["sentence"]
        assert r["sentence"].count(".") >= 1 and "\n" not in r["sentence"]
        assert r["technique"]["verdict"] in ("recommended", "possible")       # never a process its own window calls not suitable


def test_band_edges(rs):
    assert recommend_class(rs, 9, "wing")["band"]["id"] == "prototype"
    assert recommend_class(rs, 10, "wing")["band"]["id"] == "soft_tooling"
    assert recommend_class(rs, 299, "wing")["technique"]["id"] == "foam_core_hotwire"
    assert recommend_class(rs, 300, "wing")["technique"]["id"] == "epp_moulded"
    assert recommend_class(rs, 20000, "fittings")["technique"]["id"] == "injection_moulded_shell"


def test_definition_only_gets_a_stand_in_with_a_note(rs):
    r = recommend_class(rs, 50, "fuselage")
    assert r["technique"]["id"] == "vacuum_cast_silicone" and r["make_with"]["id"] == "3d_printed"
    assert "cannot generate" in r["note"] and "TEC-VCS-001" in r["note"]
    r = recommend_class(rs, 3000, "fittings")
    # 3d_printed does not generate fittings, so there is no stand-in: said plainly, never guessed
    assert r["make_with"] is None and "no stand-in" in r["note"] and "TEC-INJ-001" in r["note"]
    assert recommend_class(rs, 500, "wing")["note"] is None


def test_tooling_facts_come_from_dfm_rule_values(rs):
    r = recommend_class(rs, 1000, "wing")
    epp = next(t for t in r["tooling"] if t["process"] == "epp_foam_moulding")
    p = next(p for p in rs.dfm.processes if p.id == "epp_foam_moulding")
    assert (epp["tooling_cost_min_eur"], epp["tooling_cost_max_eur"], epp["tooling_lead_time_weeks"], epp["rule_id"]) == \
        (p.tooling_cost_min_eur, p.tooling_cost_max_eur, p.tooling_lead_time_weeks, p.rule_id)
    assert epp["tool_life_months_at_quantity"] == round(p.tool_life_shots_count * p.cavities_count / 1000, 1)
    assert recommend_class(rs, 5, "wing")["technique"]["tooling_required"] is False
    assert all(t["tool_life_months_at_quantity"] is None for t in recommend_class(rs, 5, "wing")["tooling"])


def test_composite_units(rs):
    r = recommend_class(rs, 1200, "wing", composite_units=200)
    assert r["composite"]["technique"]["id"] == "composite_layup" and "QTY-CMP-001" in r["composite"]["sentence"] and not r["composite"]["above_limit"]
    assert recommend_class(rs, 1200, "fuselage", composite_units=200)["composite"] is None      # composite rule: lifting surfaces only
    hi = recommend_class(rs, 5000, "wing", composite_units=2000)["composite"]
    assert hi["above_limit"] and "above the 1,500 limit" in hi["sentence"]
    assert classify(r, "composite_layup")["override"] is False
    assert classify(recommend_class(rs, 1200, "wing"), "composite_layup")["override"] is True


@pytest.mark.parametrize("units,comp,code", [(0, 0, "BAD_QUANTITY"), (20001, 0, "BAD_QUANTITY"), (12.5, 0, "BAD_QUANTITY"), ("abc", 0, "BAD_QUANTITY"),
                                             (None, 0, "BAD_QUANTITY"), (100, 101, "BAD_COMPOSITE_QUANTITY"), (100, -1, "BAD_COMPOSITE_QUANTITY")])
def test_bad_quantities_fail_loudly(rs, units, comp, code):
    with pytest.raises(QuantityError) as e:
        check_quantity(rs, units, comp)
    assert e.value.code == code and e.value.hint and e.value.status == 422


def test_unknown_part_class(rs):
    with pytest.raises(QuantityError) as e:
        recommend(rs, 100, "propeller")
    assert e.value.code == "UNKNOWN_PART_CLASS"


def test_deterministic(rs):
    a = json.dumps(recommend(rs, 750, composite_units=50), sort_keys=True)
    assert a == json.dumps(recommend(rs, 750, composite_units=50), sort_keys=True)
    assert "not a structural analysis" in recommend(rs, 750)["disclaimer"] and "airworthiness" in recommend(rs, 750)["disclaimer"]


def test_classify(rs):
    r = recommend_class(rs, 50, "fuselage")
    assert classify(r, "vacuum_cast_silicone")["override"] is False
    assert classify(r, "3d_printed")["override"] is False            # the stand-in DroneCAD makes meanwhile follows the recommendation
    o = classify(r, "epp_moulded")
    assert o["override"] is True and o["recommended_technique_id"] == "vacuum_cast_silicone" and o["band_rule_id"] == "QTY-BND-002"
    assert classify(None, "epp_moulded") == {"basis": "no_quantity", "override": False}


# ---------------------------------------------------------------- database field
def test_old_database_gets_the_column_and_stays_not_set(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from dronecad.app.db import Project, make_sessionmaker
    e = create_engine(f"sqlite:///{tmp_path}/old.db")
    with e.begin() as c:
        c.execute(text("CREATE TABLE projects (id INTEGER PRIMARY KEY, name VARCHAR(200), created_at DATETIME, parent_id INTEGER, kind VARCHAR(10), "
                       "code VARCHAR(20), description VARCHAR(1000))"))
        c.execute(text("INSERT INTO projects (id, name, kind, code, description) VALUES (1, 'Old', 'project', '', '')"))
    sm = make_sessionmaker(e)
    assert "monthly_quantity" in {c["name"] for c in inspect(e).get_columns("projects")}
    with sm() as s:
        assert s.get(Project, 1).monthly_quantity is None and s.get(Project, 1).name == "Old"
    make_sessionmaker(e)          # idempotent


# ---------------------------------------------------------------- API
def _client(tmp_path, monkeypatch, drop=()):
    from dronecad.app.jobs import JobRunner
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    monkeypatch.setattr(JobRunner, "enqueue", lambda self, *a, **k: None)
    shutil.copytree(CONFIG, tmp_path / "config")
    for f in drop:
        (tmp_path / "config" / "rules" / f).unlink()
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    app = create_app(st)
    return TestClient(app), app, st


def _box(dims):
    m = trimesh.creation.box(dims)
    m.apply_translation([d / 2 for d in dims])
    return m


def _fake_upload(app, st, parts, pid=None):
    from dronecad.app.db import Part, Project, Upload
    from dronecad.app.pipeline import upload_dir
    from dronecad.geometry.gltf import PartGeo, export_glb
    with app.state.sm() as s:
        if pid is None:
            pr = Project(name="Q"); s.add(pr); s.flush(); pid = pr.id
        up = Upload(project_id=pid, filename="x.step", ext=".step", sha256="0" * 64, status="READY", ingest={}, confirm={"part_class": parts[0][1]})
        s.add(up); s.flush()
        for no, cls, mat, m in parts:
            s.add(Part(upload_id=up.id, part_no=no, name=no, part_class=cls, material_id=mat, volume_m3=float(m.volume) * 1e-9, centroid_m=[0, 0, 0],
                       bbox_mm=[float(v) for v in m.bounds.flatten()], volume_trusted=True))
        s.commit()
        uid = up.id
    export_glb([PartGeo(no, m, None, {}) for no, _, _, m in parts], upload_dir(st.state_dir, uid) / "model.glb")
    return pid, uid


def test_api_project_quantity_round_trip(tmp_path, monkeypatch):
    c, app, st = _client(tmp_path, monkeypatch)
    pid, uid = _fake_upload(app, st, [("ASM-001-B001", "wing", "epp_30", _box([220, 600, 26])), ("ASM-001-B002", "hardware", "stainless_a2", _box([10, 10, 10])),
                                      ("ASM-001-B003", "skin", "abs", _box([100, 100, 2]))])
    v = c.get(f"/api/projects/{pid}/monthly-quantity").json()
    assert v["set"] is False and v["quantity"] is None and len(v["bands"]) == 5 and v["rules"]["placeholder"] is True
    assert all(p["recommendation"] is None for p in v["parts"])                  # not set: no recommendation, nothing changes
    assert c.get(f"/api/projects/{pid}").json()["monthly_quantity"] is None
    r = c.put(f"/api/projects/{pid}/monthly-quantity", json={"units_per_month": 1500, "updated_by": "pat"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["set"] and v["quantity"]["units_per_month"] == 1500 and v["quantity"]["set_by"] == "pat" and v["quantity"]["rule_id"] == "QTY-INP-001"
    parts = {p["part_no"]: p for p in v["parts"]}
    assert parts["ASM-001-B001"]["recommendation"]["technique"]["id"] == "epp_moulded"
    assert parts["ASM-001-B002"]["recommendation"]["technique"]["id"] == "injection_moulded_shell"       # hardware body -> fittings
    assert parts["ASM-001-B003"]["recommendation"] is None and parts["ASM-001-B003"]["uncovered"]           # a skin body has no part class
    assert c.get(f"/api/projects/{pid}").json()["monthly_quantity"]["units_per_month"] == 1500
    # loud errors
    r = c.put(f"/api/projects/{pid}/monthly-quantity", json={"units_per_month": 0, "updated_by": "pat"})
    assert r.status_code == 422 and "BAD_QUANTITY" in r.text and "QTY-INP-001" in r.text
    r = c.put(f"/api/projects/{pid}/monthly-quantity", json={"units_per_month": 100, "composite_units_per_month": 200, "updated_by": "pat"})
    assert r.status_code == 422 and "BAD_COMPOSITE_QUANTITY" in r.text
    assert c.get("/api/projects/999/monthly-quantity").status_code == 404
    assert c.put(f"/api/projects/{pid}/monthly-quantity", json={"units_per_month": 10}).status_code == 422      # updated_by required
    # unchanged after refused writes
    assert c.get(f"/api/projects/{pid}/monthly-quantity").json()["quantity"]["units_per_month"] == 1500
    # clear: back to not set, idempotent
    for _ in range(2):
        v = c.delete(f"/api/projects/{pid}/monthly-quantity").json()
        assert v["set"] is False and v["quantity"] is None


def test_api_recommend_endpoint(tmp_path, monkeypatch):
    c, app, st = _client(tmp_path, monkeypatch)
    j = c.get("/api/monthly-quantity/recommend", params={"units_per_month": 40}).json()
    assert [r["part_class"] for r in j["recommendations"]] == ["wing", "tail", "fuselage", "control_surface", "fittings", "spar", "rib_plate"]
    assert j["placeholder"] is True and "airworthiness" in j["disclaimer"]
    j = c.get("/api/monthly-quantity/recommend", params={"units_per_month": 40, "part_class": "wing"}).json()
    assert len(j["recommendations"]) == 1 and j["recommendations"][0]["technique"]["id"] == "foam_core_hotwire"
    r = c.get("/api/monthly-quantity/recommend", params={"units_per_month": 999999})
    assert r.status_code == 422 and "BAD_QUANTITY" in r.text
    # before confirmation the Simple page passes the upload's own class; both lists accept it
    j = c.get("/api/monthly-quantity/recommend", params={"units_per_month": 60, "part_class": "horizontal_tail"}).json()
    assert j["recommendations"][0]["part_class"] == "tail"
    r = c.get("/api/techniques", params={"volume_per_month": 60, "part_class": "horizontal_tail"})
    assert r.status_code == 200, r.text


def test_api_rules_missing_is_loud(tmp_path, monkeypatch):
    c, app, st = _client(tmp_path, monkeypatch, drop=("monthly_quantity.yaml",))
    r = c.get("/api/monthly-quantity/recommend", params={"units_per_month": 40})
    assert r.status_code == 409 and "QUANTITY_RULES_MISSING" in r.text
    pid, uid = _fake_upload(app, st, [("WNG-001", "wing", "epp_30", _box([220, 600, 26]))])
    assert c.put(f"/api/projects/{pid}/monthly-quantity", json={"units_per_month": 40, "updated_by": "pat"}).status_code == 409
    v = c.get(f"/api/projects/{pid}/monthly-quantity").json()
    assert v["set"] is False and v["rules"] is None
    # without a quantity, technique choices work exactly as before
    r = c.post(f"/api/uploads/{uid}/designs", json={"method": "print", "created_by": "ann"})
    assert r.status_code == 201


def test_overrides_are_recorded_never_silent(tmp_path, monkeypatch):
    c, app, st = _client(tmp_path, monkeypatch)
    pid, uid = _fake_upload(app, st, [("WNG-001", "wing", "epp_30", _box([220, 600, 26]))])
    # not set: the stored choice is exactly as before (no quantity key)
    d0 = c.post(f"/api/uploads/{uid}/designs", json={"method": "print", "created_by": "ann"}).json()
    from dronecad.techniques.db import TechniqueChoice
    with app.state.sm() as s:
        row = s.query(TechniqueChoice).filter(TechniqueChoice.target_kind == "design", TechniqueChoice.target_id == d0["id"]).one()
        assert "quantity" not in row.data
    c.put(f"/api/projects/{pid}/monthly-quantity", json={"units_per_month": 2000, "updated_by": "pat"})
    ok = c.post(f"/api/uploads/{uid}/designs", json={"method": "epp_moulded", "volume_per_month": 2000, "created_by": "ann"}).json()
    over = c.post(f"/api/uploads/{uid}/designs", json={"method": "print", "created_by": "bob"}).json()
    with app.state.sm() as s:
        q_ok = s.query(TechniqueChoice).filter(TechniqueChoice.target_id == ok["id"], TechniqueChoice.target_kind == "design").one().data["quantity"]
        q_over = s.query(TechniqueChoice).filter(TechniqueChoice.target_id == over["id"], TechniqueChoice.target_kind == "design").one().data["quantity"]
    assert q_ok["override"] is False and q_ok["recommended_technique_id"] == "epp_moulded"
    assert q_over["override"] is True and q_over["chosen_technique_id"] == "3d_printed" and q_over["band_rule_id"] == "QTY-BND-005"
    v = c.get(f"/api/projects/{pid}/monthly-quantity").json()
    assert [(o["chosen_technique_id"], o["recommended_technique_id"], o["by"]) for o in v["overrides"]] == [("3d_printed", "epp_moulded", "bob")]
    wing = v["parts"][0]
    assert wing["current"]["technique_id"] == "3d_printed" and wing["follows"]["override"] is True
    # a per-body technique choice on an assembly records the same
    _, aid = _fake_upload(app, st, [("ASM-001-B001", "rib_plate", "birch_ply", _box([200, 20, 3]))], pid=pid)
    r = c.post(f"/api/uploads/{aid}/techniques/choices", json={"part_no": "ASM-001-B001", "technique_id": "plate_cut_ribs", "accepted_by": "eve"})
    assert r.status_code == 201
    assert r.json()["current"]["ASM-001-B001"]["quantity"]["override"] is True
    r = c.post(f"/api/uploads/{aid}/techniques/choices", json={"part_no": "ASM-001-B001", "technique_id": "cnc_routed_plate", "accepted_by": "eve"})
    assert r.json()["current"]["ASM-001-B001"]["quantity"]["override"] is False
    assert len(c.get(f"/api/projects/{pid}/monthly-quantity").json()["overrides"]) == 2


def test_production_plan_uses_the_project_quantity_only_when_nothing_else_is_given(tmp_path, monkeypatch):
    c, app, st = _client(tmp_path, monkeypatch)
    pid, uid = _fake_upload(app, st, [("WNG-001", "wing", "epp_30", _box([220, 600, 26]))])
    base = c.get(f"/api/uploads/{uid}/production").json()
    assert "volume_source" not in base                                   # not set: exactly as before
    c.put(f"/api/projects/{pid}/monthly-quantity", json={"units_per_month": 750, "updated_by": "pat"})
    p = c.get(f"/api/uploads/{uid}/production").json()
    assert p["volume"]["aircraft_per_month"] == 750 and p["volume_source"] == "project monthly quantity"
    q = c.get(f"/api/uploads/{uid}/production", params={"volume_per_month": 40}).json()
    assert q["volume"]["aircraft_per_month"] == 40 and "volume_source" not in q


def test_upload_class_names_map_to_technique_part_classes(rs):
    """The confirm page passes the upload's class ('horizontal_tail'); it maps like the technique screen does."""
    r = recommend(rs, 60, "horizontal_tail")["recommendations"][0]
    assert r["part_class"] == "tail" and r["technique"]["id"] == "foam_core_hotwire"
    assert recommend(rs, 60, "component")["recommendations"][0]["part_class"] == "fittings"
    with pytest.raises(QuantityError) as e:
        recommend(rs, 60, "banana")
    assert e.value.code == "UNKNOWN_PART_CLASS"
