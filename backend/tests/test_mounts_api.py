"""Mounts + recovery through the API: check, store (PUT) and the balance it feeds, freeze rule, permissions, export, package hook, upload check-only."""
import io
import shutil
import zipfile

import pytest
from fastapi.testclient import TestClient

from conftest import CONFIG
from test_mounts_core import gear, motor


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
        pr = Project(name="Mnt"); s.add(pr); s.flush()
        up = Upload(project_id=pr.id, filename="fus.step", ext=".step", sha256="0" * 64, status="READY",
                    ingest={"analysis": {"part_class": "fuselage", "unit_scale": 1.0, "flags": [], "params": {}}},
                    confirm={"part_class": "fuselage", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "t"})
        s.add(up); s.flush()
        s.add(Part(upload_id=up.id, part_no="FUS-001", name="Fuselage", part_class="fuselage", bbox_mm=[0, -60, -50, 600, 60, 50]))
        d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=rs.ruleset_id, options={},
                   summary={"kind": "fuselage", "mirror_factor": 1, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="t")
        s.add(d); s.flush()
        s.add(DesignPart(design_id=d.id, part_no="FUS-001-S01", name="Shell", kind="print_segment", material_id="pla", process="print", mass_kg=1.0, centroid_m=[0.3, 0.0, 0.0], bbox_mm=[0, -60, -50, 600, 60, 50]))
        s.commit()
        did, uid = d.id, up.id
    return TestClient(app), did, uid, app


def body(**kw):
    r = {"items": [motor(pos=(300, 300, 0)), gear(pos=(300, 120, -50), below=100.0)], "use_design_parts": False, "dfm": False}
    r.update(kw)
    return r


def test_check_cg_before_after_by_hand_and_cache(api):
    c, did, _, _ = api
    j = c.post(f"/api/designs/{did}/mounts/check", json=body()).json()
    pts = j["mass_points"]
    tot = sum(p["mass_g"] for p in pts)
    assert j["balance"]["before"]["total_mass_g"] == 1000.0 and j["balance"]["before"]["cg_mm"][0] == 300.0
    after = j["balance"]["after"]
    assert after["total_mass_g"] == pytest.approx(1000.0 + tot, abs=0.05)
    assert after["cg_mm"][0] == pytest.approx((300 * 1000 + sum(p["mass_g"] * p["pos_mm"][0] for p in pts)) / (1000 + tot), abs=0.05)
    assert j["cached"] is False and c.post(f"/api/designs/{did}/mounts/check", json=body()).json()["cached"] is True
    assert c.get(f"/api/designs/{did}").json()["options"] == {}                       # check stores nothing


def test_put_applies_masses_to_the_balance_and_bay_check_and_is_frozen(api):
    c, did, _, app = api
    r = c.put(f"/api/designs/{did}/mounts", json={"request": body(), "updated_by": "ana", "accept_failures": True})
    assert r.status_code == 200, r.text
    pts = r.json()["applied"]["mass_points"]
    tot = sum(p["mass_g"] for p in pts)
    bal = c.get(f"/api/designs/{did}/balance").json()
    assert bal["total_mass_g"] == pytest.approx(1000.0 + tot, abs=0.1)
    assert c.get(f"/api/designs/{did}/mounts").json()["stored"] is True
    # the user's own point masses are untouched
    assert c.get(f"/api/designs/{did}").json()["options"].get("point_masses") in (None, [])
    bay = c.post(f"/api/designs/{did}/bay/check", json={"custom": {"kind": "battery", "name": "x", "length_mm": 100, "width_mm": 40, "height_mm": 30, "mass_g": 200, "cell_format": "pouch"},
                                                         "position_mm": [300, 0, 0], "swappable": False, "retention": "strap"}).json()
    assert bay["cg"]["before"]["total_mass_g"] == pytest.approx(1000.0 + tot, abs=0.1)
    # updated_by is required; frozen designs refuse
    assert c.put(f"/api/designs/{did}/mounts", json={"request": body()}).json()["detail"]["code"] == "UPDATED_BY_REQUIRED"
    from dronecad.app.db import Design
    with app.state.sm() as s:
        s.get(Design, did).state = "IN_REVIEW"; s.commit()
    r2 = c.put(f"/api/designs/{did}/mounts", json={"request": body(), "updated_by": "ana", "accept_failures": True})
    assert r2.status_code in (403, 409), r2.text
    assert c.delete(f"/api/designs/{did}/mounts").status_code in (403, 409)


def test_failures_block_apply_unless_accepted(api):
    c, did, _, _ = api
    b = body(obstacles=[{"name": "wall", "kind": "wing", "box_mm": [150, 250, -10, 300, 350, 60]}])
    r = c.put(f"/api/designs/{did}/mounts", json={"request": b, "updated_by": "ana"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "MOUNTS_HAS_FAILURES"
    assert c.get(f"/api/designs/{did}/mounts").json()["stored"] is False


def test_errors_have_code_message_hint(api):
    c, did, uid, _ = api
    e = c.post(f"/api/designs/{did}/mounts/check", json={"items": []})
    assert e.status_code == 422 and set(e.json()["detail"]) == {"code", "message", "hint"}
    assert c.post("/api/designs/9999/mounts/check", json=body()).json()["detail"]["code"] == "DESIGN_NOT_FOUND"


def test_export_zip_and_package_hook(api, tmp_path):
    c, did, _, app = api
    assert c.get(f"/api/designs/{did}/mounts/export").status_code == 404
    c.put(f"/api/designs/{did}/mounts", json={"request": body(), "updated_by": "ana", "accept_failures": True})
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/mounts/export").content))
    names = set(z.namelist())
    assert {"MNT-M1.step", "MNT-M1.stl", "MNT-G1.step", "bom.csv", "keepouts.json", "report.json", "report.md"} <= names
    assert b"Not a structural" in z.read("report.md") or b"not" in z.read("report.md").lower()
    assert z.read("bom.csv").startswith(b"part_no,")
    from dronecad.app.db import Design
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "manifest.json").write_text('{"files": {}}')
    with app.state.sm() as s:
        app.state.mounts_package(s, s.get(Design, did), pkg)
    assert (pkg / "mounts" / "bom.csv").exists() and "mounts/bom.csv" in (pkg / "manifest.json").read_text()


def test_recovery_flow_uses_stored_mounts_props(api):
    c, did, _, _ = api
    rec = {"position_mm": [300, 0, 50], "direction": "up", "parachute": {"canopy_diameter_mm": 1500, "packed_diameter_mm": 90, "packed_length_mm": 160, "mass_g": 300}, "use_design_parts": True, "dfm": False}
    j = c.post(f"/api/designs/{did}/recovery/check", json=rec).json()
    assert j["balance"]["before"]["total_mass_g"] == 1000.0
    assert any("host" in n for n in j["notes"])                                       # the fuselage box contains the hatch: host, not obstacle
    c.put(f"/api/designs/{did}/mounts", json={"request": body(), "updated_by": "ana", "accept_failures": True})
    j2 = c.post(f"/api/designs/{did}/recovery/check", json=rec).json()
    assert any(f["check"] == "deploy.prop" for f in j2["findings"])                    # mounts' propeller is now in the deployment check
    r = c.put(f"/api/designs/{did}/recovery", json={"request": rec, "updated_by": "ana", "accept_failures": True})
    assert r.status_code == 200, r.text
    tot = sum(p["mass_g"] for k in ("mounts", "recovery") for p in c.get(f"/api/designs/{did}/{k}").json()["applied"]["mass_points"])
    assert c.get(f"/api/designs/{did}/balance").json()["total_mass_g"] == pytest.approx(1000.0 + tot, abs=0.1)
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{did}/recovery/export").content))
    assert {"RCV-HATCH.step", "RCV-BAY.stl", "canopy_variant.json", "bom.csv"} <= set(z.namelist())


def test_upload_check_only_and_presets(api):
    c, did, uid, _ = api
    j = c.post(f"/api/uploads/{uid}/mounts/check", json=body()).json()
    assert j["scope"] == "upload" and j["balance"]["before"] is None
    p = c.get("/api/mounts/presets").json()
    assert {f["id"] for f in p["fasteners"]} >= {"m3", "m4"} and p["example"]["note"].startswith("ILLUSTRATIVE")
    assert c.get("/api/recovery/presets").json()["canopy_rules_used"] is True


def test_permissions_resolve_explicitly():
    from dronecad.app.access import permission_for
    assert permission_for("PUT", "/api/designs/{did}/mounts") == "edit_point_masses" and permission_for("POST", "/api/designs/{did}/recovery/check") == "view"
    assert permission_for("GET", "/api/designs/{did}/mounts/export") == "export"
