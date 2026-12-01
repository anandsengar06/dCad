import shutil
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture(scope="module")
def c(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("dash")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    cl = TestClient(create_app(st))
    cl.empty = cl.get("/api/dashboard").json()                       # before anything exists
    pid = cl.post("/api/projects", json={"name": "Dash"}).json()["id"]
    with open(CAD / "fuselage_section_rough.step", "rb") as f:
        u = cl.post(f"/api/projects/{pid}/uploads", files={"file": ("f.step", f)}).json()
    cl.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "fuselage", "unit_scale": 1.0, "confirmed_by": "a"})
    cl.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_a1", "material_id": "pla", "created_by": "a"})
    return cl


def test_empty_dashboard_is_valid(c):
    d = c.empty
    assert d["projects"] == [] and d["activity"] == [] and d["featured"] is None
    assert d["stats"]["uploads"] == 0 and d["ruleset"]["rule_count"] > 0 and len(d["printers"]) == 2


def test_dashboard_mixes_naive_and_aware_timestamps_without_error(c):
    """SQLite drops timezones while the rule audit log keeps them; the log must still sort (regression)."""
    mgr = c.app.state.rules
    text = mgr.active.texts["materials.yaml"].replace("density_kg_m3: 1240", "density_kg_m3: 1250")
    mgr.propose("materials.yaml", text, "alice")                      # adds an aware-timestamp audit event
    r = c.get("/api/dashboard")
    assert r.status_code == 200
    ts = [datetime.fromisoformat(a["ts"]) for a in r.json()["activity"]]
    assert all(t.tzinfo for t in ts) and ts == sorted(ts, reverse=True)
    kinds = {a["kind"] for a in r.json()["activity"]}
    assert {"upload", "confirm", "design", "rules"} <= kinds


def test_featured_design_and_stats(c):
    d = c.get("/api/dashboard").json()
    f = d["featured"]
    assert f["project_name"] == "Dash" and f["method"] == "print" and f["part_class"] == "fuselage"
    assert f["summary"]["segments"] == 2 and f["params"]["length_mm"] == pytest.approx(300, abs=1)
    s = d["stats"]
    assert s["uploads"] == 1 and s["projects"] == 1 and s["designs"] == 1 and s["panel_mass_g"] > 100
    assert d["projects"][0]["latest_design"]["status"] == "READY"
