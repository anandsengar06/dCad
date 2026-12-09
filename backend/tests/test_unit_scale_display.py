"""Every length shown for a confirmed upload uses the CONFIRMED unit scale, not the scale ingest proposed (half-scale header bug)."""
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.scaling import scale_factor, scaled_params
from dronecad.app.settings import Settings

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


def test_scale_factor_and_params_unit():
    a = {"unit_scale": 1.0, "params": {"semispan_mm": 600.0, "le_sweep_deg": 10.0, "extents_mm": [600.0, 100.0, 20.0], "taper_ratio": 0.5}}
    assert scale_factor(None, a) == 1.0 and scale_factor({"unit_scale": 0.5}, None) == 1.0
    assert scale_factor({"unit_scale": 0.0}, a) == 1.0 and scale_factor({"unit_scale": "x"}, a) == 1.0
    p = scaled_params({"unit_scale": 0.5}, a)
    assert p["semispan_mm"] == 300.0 and p["extents_mm"] == [300.0, 50.0, 10.0]
    assert p["le_sweep_deg"] == 10.0 and p["taper_ratio"] == 0.5                       # angles and ratios are not lengths
    assert a["params"]["semispan_mm"] == 600.0                                           # the detected record is never modified


@pytest.fixture(scope="module")
def c(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("scale")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    return TestClient(create_app(st))


def test_api_views_use_confirmed_scale(c):
    pid = c.post("/api/projects", json={"name": "Half"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("w.step", f)}).json()
    u = c.get(f"/api/uploads/{u['id']}").json()
    full = u["ingest"]["analysis"]["params"]["semispan_mm"]
    assert u["scale_factor"] == 1.0 and u["params_mm"]["semispan_mm"] == full
    prop = u["ingest"]["analysis"]["unit_scale"]
    r = c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": prop * 0.5, "accept_unit_scale": True, "confirmed_by": "t"})
    assert r.status_code == 200, r.text
    u2 = c.get(f"/api/uploads/{u['id']}").json()
    assert u2["scale_factor"] == pytest.approx(0.5)
    assert u2["params_mm"]["semispan_mm"] == pytest.approx(full * 0.5, rel=1e-6)
    assert u2["ingest"]["analysis"]["params"]["semispan_mm"] == full                    # detected record untouched
    dash = c.get("/api/dashboard").json()
    row = next(x for p in dash["projects"] if p["id"] == pid for x in p["uploads"] if x["id"] == u["id"])
    assert row["plan"]["semispan_mm"] == pytest.approx(full * 0.5, rel=1e-6)
