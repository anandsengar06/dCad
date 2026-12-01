import io
import shutil
import zipfile

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.master import classify
from dronecad.app.settings import Settings

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture(scope="module")
def c(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("master")
    shutil.copytree(CONFIG, tmp / "config")
    st = Settings.from_env(state_dir=tmp / "state", config_dir=tmp / "config", job_backend="inline", database_url=f"sqlite:///{tmp}/t.db")
    cl = TestClient(create_app(st))
    m = cl.post("/api/projects", json={"name": "UAV-1", "kind": "master", "code": "uav"}).json()
    sub = cl.post("/api/projects", json={"name": "Fuselage", "parent_id": m["id"], "code": "fus"}).json()
    sub2 = cl.post("/api/projects", json={"name": "Aft section", "parent_id": sub["id"], "code": "aft"}).json()
    with open(CAD / "fuselage_section_rough.step", "rb") as f:
        u = cl.post(f"/api/projects/{sub['id']}/uploads", files={"file": ("f.step", f)}).json()
    cl.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "fuselage", "unit_scale": 1.0, "confirmed_by": "a"})
    d = cl.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_a1", "material_id": "pla", "created_by": "a"}).json()
    cl.ids = {"m": m["id"], "sub": sub["id"], "sub2": sub2["id"], "design": d["id"]}
    return cl


def test_hierarchy_and_rollups(c):
    t = c.get(f"/api/projects/{c.ids['m']}/tree").json()
    assert t["kind"] == "master" and t["code"] == "UAV"
    assert t["total"]["subprojects"] == 2 and t["total"]["designs"] == 1
    fus = t["children"][0]
    assert fus["children"][0]["name"] == "Aft section"
    assert t["total"]["parts"] == fus["own"]["parts"] > 0
    assert t["total"]["mass_kg"] == pytest.approx(fus["own"]["mass_kg"]) and t["total"]["mass_kg"] > 0
    assert [x["id"] for x in c.get("/api/master-tree").json()] == [c.ids["m"]]


def test_missing_parent_and_cycles_are_rejected_with_a_message(c):
    assert c.post("/api/projects", json={"name": "x", "parent_id": 9999}).status_code == 404
    r = c.patch(f"/api/projects/{c.ids['m']}", json={"move": True, "parent_id": c.ids["sub2"]})
    assert r.status_code == 422 and "inside itself" in r.json()["detail"]
    r = c.patch(f"/api/projects/{c.ids['sub2']}", json={"move": True, "parent_id": c.ids["m"]})
    assert r.status_code == 200
    assert c.patch(f"/api/projects/{c.ids['sub2']}", json={"move": True, "parent_id": c.ids["sub"]}).status_code == 200


def test_vault_groups_files_into_categories(c):
    v = c.get(f"/api/projects/{c.ids['m']}/vault").json()
    fus = next(p for p in v["projects"] if p["project_id"] == c.ids["sub"])
    cats = {x["key"]: x for x in fus["categories"]}
    assert {"cad", "assembly", "nomenclature", "manufacturing"} <= set(cats)
    assert any(f["path"].endswith(".step") for f in cats["cad"]["files"])
    f = cats["nomenclature"]["files"][0]
    r = c.get(f"/api/projects/{c.ids['m']}/vault/file", params={"project_id": f["project_id"], "path": f["path"]})
    assert r.status_code == 200 and len(r.content) > 0
    assert c.get(f"/api/projects/{c.ids['sub']}/vault/file", params={"project_id": c.ids["m"], "path": f["path"]}).status_code == 404


def test_master_package_is_organised_and_marked_draft(c):
    r = c.get(f"/api/projects/{c.ids['m']}/master-package")
    assert r.status_code == 200 and "DRAFT" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert any(n.endswith("MASTER_NOMENCLATURE.csv") for n in names)
    assert any("/cad/" in n and n.endswith(".step") for n in names) and any("/manufacturing/" in n for n in names)
    txt = z.read([n for n in names if n.endswith("README.txt")][0]).decode()
    assert "not an airworthiness certification" in txt


def test_classifier():
    assert classify("exploded_view.svg") == "exploded" and classify("wireframe_3view.svg") == "wireframe"
    assert classify("nomenclature.csv") == "nomenclature" and classify("design_document.md") == "design_doc"
    assert classify("assembly_instructions.md") == "assembly_doc" and classify("parts/A.step") == "cad"
    assert classify("plates/plate_01.3mf") == "manufacturing" and classify("findings.csv") == "reports"
