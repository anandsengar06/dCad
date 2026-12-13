"""The owner's own winglet as STEP (docs/WINGLETS.md, winglets.yaml WGL-STP-001): one valid solid, a sensible size, a flat root face on
the wing tip face that matches the tip section within the tolerance rule; then merged as a NEW design version. Never scaled or reshaped;
a winglet that cannot be matched fails loudly with a code, a message and a hint.
HEAVY (two CAD generations): run alone, e.g.  flock /tmp/heavy_tests.lock python -m pytest tests/test_winglet_step.py -q"""
import shutil

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from dronecad.app.winglet_service import _read_step
from dronecad.generate import wingtip as wt
from dronecad.generate.model import GenerationError
from dronecad.geometry.ingest import load_cad
from dronecad.rules import load_ruleset

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture(scope="module")
def env():
    rs = load_ruleset(CONFIG / "rules", CONFIG / "schemas")
    L = load_cad(CAD / "wing_rough.step")
    tip = wt.build_tip(L.mesh, wt.resolve_spec(rs, {"type_id": "raked"}), rs.winglets).solid    # stands in for a winglet drawn in CAD
    return {"rs": rs, "W": rs.winglets, "mesh": L.mesh, "F": wt.tip_frame(L.mesh, rs.winglets), "tip": tip}


def _step_bytes(shape, tmp_path, name="w.step") -> bytes:
    p = tmp_path / name
    cq.exporters.export(cq.Workplane(obj=shape), str(p), exportType="STEP")
    return p.read_bytes()


def test_good_step_is_accepted_unchanged(env, tmp_path):
    shp = _read_step(_step_bytes(env["tip"], tmp_path))
    s, rep = wt.check_step_tip(shp, env["mesh"], env["W"])
    assert rep["rule_id"] == "WGL-STP-001" and rep["root_y_mm"] == pytest.approx(env["F"].y1, abs=0.01)
    assert rep["outline_deviation_mm"] <= env["W"].step_upload.root_outline_tolerance_mm and rep["area_deviation_pct"] < 1
    assert s.Volume() == pytest.approx(env["tip"].Volume(), rel=1e-6), "never scaled or reshaped"
    b0, b1 = env["tip"].BoundingBox(), s.BoundingBox()
    assert (b1.xmin, b1.ymin, b1.zmin, b1.xmax, b1.ymax, b1.zmax) == pytest.approx((b0.xmin, b0.ymin, b0.zmin, b0.xmax, b0.ymax, b0.zmax), abs=1e-3)


@pytest.mark.parametrize("make,code", [
    (lambda t, F: t.scale(1.05).translate(cq.Vector(0, -0.05 * F.y1, 0)), "WINGLET_STEP_ROOT_MISMATCH"),      # 5 % too big: never scaled to fit
    (lambda t, F: t.translate(cq.Vector(5, 0, 0)), "WINGLET_STEP_ROOT_MISMATCH"),                            # 5 mm aft of the section
    (lambda t, F: t.translate(cq.Vector(0, 20, 0)), "WINGLET_STEP_ROOT_NOT_FOUND"),                          # floats 20 mm off the tip face
    (lambda t, F: t.translate(cq.Vector(0, -5, 0)), "WINGLET_STEP_OVERLAPS_WING"),                           # reaches into the wing
    (lambda t, F: cq.Compound.makeCompound([t, t.translate(cq.Vector(0, 200, 0))]), "WINGLET_STEP_INVALID"),  # two bodies
    (lambda t, F: t.scale(10), "WINGLET_STEP_SIZE"),                                                        # exported in the wrong unit
    (lambda t, F: cq.Solid.makeBox(2, 2, 2, cq.Vector(0, F.y1, 0)), "WINGLET_STEP_SIZE"),
])
def test_bad_steps_fail_loudly(env, make, code):
    with pytest.raises(GenerationError) as e:
        wt.check_step_tip(make(env["tip"], env["F"]), env["mesh"], env["W"])
    assert e.value.code == code and e.value.hint
    assert "WGL-STP-001" in e.value.message or code == "WINGLET_STEP_INVALID"


def test_unreadable_step_fails_loudly():
    with pytest.raises(GenerationError) as e:
        _read_step(b"ISO-10303-21;\nthis is not a step file\n")
    assert e.value.code == "WINGLET_STEP_INVALID" and e.value.hint


# ------------------------------------------------------------------ through the API
@pytest.fixture(scope="module")
def api(tmp_path_factory, env):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    tmp = tmp_path_factory.mktemp("wstp")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "Own winglet"}).json()["id"]
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    a = u["ingest"]["analysis"]
    r = c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"],
                                                        "accept_unit_scale": a["unit_needs_confirmation"], "confirmed_by": "alice"})
    assert r.json()["status"] == "READY", r.text
    r = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "epp_moulded", "created_by": "alice"})
    assert r.status_code == 201, r.text
    d1 = c.get(f"/api/designs/{r.json()['id']}").json()
    return {"c": c, "st": st, "d1": d1, "tmp": tmp}


def _post(c, did, data: bytes, name="my_winglet.step", frame="dronecad"):
    return c.post(f"/api/designs/{did}/wingtip/step", files={"file": (name, data)}, data={"created_by": "bob", "frame": frame})


def test_api_bad_uploads_make_no_new_version(api, env, tmp_path):
    c, d1 = api["c"], api["d1"]
    n0 = len(c.get(f"/api/projects/{d1['project_id']}/designs").json())
    r = _post(c, d1["id"], b"")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "WINGLET_STEP_INVALID"
    r = _post(c, d1["id"], b"solid x", name="w.stl")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "WINGLET_STEP_INVALID"
    r = _post(c, d1["id"], _step_bytes(env["tip"].scale(1.05).translate(cq.Vector(0, -0.05 * env["F"].y1, 0)), tmp_path))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "WINGLET_STEP_ROOT_MISMATCH" and r.json()["detail"]["hint"]
    assert "never scales" in r.json()["detail"]["message"]
    assert len(c.get(f"/api/projects/{d1['project_id']}/designs").json()) == n0


def test_api_good_upload_is_merged_as_a_new_version(api, env, tmp_path):
    c, d1 = api["c"], api["d1"]
    assert d1["status"] == "READY", d1.get("error")
    data = _step_bytes(env["tip"], tmp_path)
    r = _post(c, d1["id"], data)
    assert r.status_code in (200, 201), r.text
    w = r.json()["wingtip"]
    assert w["type_id"] == "step" and w["rule_id"] == "WGL-STP-001" and w["step_name"] == "my_winglet.step" and len(w["step_sha256"]) == 64
    d2 = c.get(f"/api/designs/{r.json()['design']['id']}").json()
    assert d2["status"] == "READY", d2.get("error")
    assert d2["number"] == d1["number"] + 1 and d2["options"]["previous_design_id"] == d1["id"]
    s = d2["summary"]["wingtip"]
    assert s["type_id"] == "step" and s["attach"] == "printed_plug_bond" and s["make"] == "print"   # WGL-MFG-002 default: printed tip
    F = {f["check"]: f for f in d2["findings"] if f["check"].startswith("wingtip.")}
    assert F["wingtip.step_root"]["status"] == "PASS" and F["wingtip.parameters"]["message"].startswith("Uploaded winglet used exactly as drawn")
    assert all(f["rule_id"] for f in F.values())
    assert "wingtip" not in c.get(f"/api/designs/{d1['id']}").json()["options"]
    r = _post(c, d2["id"], data)                                            # the same file on the version that already has it
    assert r.status_code == 409 and r.json()["detail"]["code"] == "WINGLET_ALREADY_CHOSEN"
