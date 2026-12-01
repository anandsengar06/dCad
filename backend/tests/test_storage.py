import io
import shutil
import zipfile

import pytest
from fastapi.testclient import TestClient

moto = pytest.importorskip("moto")
from moto import mock_aws

from dronecad.app import storage
from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.app.storage import LocalStore, S3Store

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


@pytest.fixture()
def s3(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    with mock_aws():
        st = S3Store("dronecad-test")
        storage.set_store(st)
        yield st
    storage.set_store(None)


def test_local_store_is_a_noop(tmp_path):
    s = LocalStore()
    assert s.sync_up(tmp_path, "x") == 0 and s.sync_down("x", tmp_path) == 0 and s.keys("x") == []


def test_s3_roundtrip_preserves_tree_and_skips_unchanged(s3, tmp_path):
    src = tmp_path / "a"
    (src / "sub").mkdir(parents=True)
    (src / "one.txt").write_text("hello")
    (src / "sub" / "two.bin").write_bytes(b"\x00\x01\x02")
    assert s3.sync_up(src, "designs/7") == 2
    assert s3.keys("designs/7") == ["designs/7/one.txt", "designs/7/sub/two.bin"]
    dst = tmp_path / "b"
    assert s3.sync_down("designs/7", dst) == 2
    assert (dst / "one.txt").read_text() == "hello" and (dst / "sub" / "two.bin").read_bytes() == b"\x00\x01\x02"
    assert s3.sync_down("designs/7", dst) == 0                                   # nothing to re-download
    assert s3.keys("designs/70") == []                                           # prefix is a folder, not a string prefix


def test_workers_and_api_on_different_hosts_share_files_through_the_store(s3, tmp_path):
    """Generate a design, then wipe the local state as if the API were another host: downloads still work."""
    shutil.copytree(CONFIG, tmp_path / "config")
    st = Settings.from_env(state_dir=tmp_path / "hostA", config_dir=tmp_path / "config", job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    pid = c.post("/api/projects", json={"name": "S3"}).json()["id"]
    with open(CAD / "fuselage_section_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{pid}/uploads", files={"file": ("f.step", f)}).json()
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "fuselage", "unit_scale": 1.0, "confirmed_by": "a"})
    d = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_a1", "material_id": "pla", "created_by": "a"}).json()
    assert c.get(f"/api/designs/{d['id']}").json()["status"] == "READY"
    keys = set(s3.keys(f"designs/{d['id']}"))
    assert f"designs/{d['id']}/model.glb" in keys and f"designs/{d['id']}/package/bom.xlsx" in keys
    assert {f"uploads/{u['id']}/original.step", f"uploads/{u['id']}/normalized.step", f"uploads/{u['id']}/model.glb"} <= set(s3.keys(f"uploads/{u['id']}"))
    shutil.rmtree(st.state_dir / "designs")                                      # the API host has no local copy
    shutil.rmtree(st.state_dir / "uploads")
    assert c.get(f"/api/designs/{d['id']}/glb").status_code == 200
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/designs/{d['id']}/export").content))
    assert "bom.xlsx" in z.namelist() and "plates/plate_01.3mf" in z.namelist()
    assert c.get(f"/api/uploads/{u['id']}/glb").status_code == 200
    # a worker on a fresh host can regenerate: it pulls the upload's files first
    shutil.rmtree(st.state_dir / "uploads")
    d2 = c.post(f"/api/uploads/{u['id']}/designs", json={"method": "print", "printer_id": "bambu_a1", "material_id": "pla", "created_by": "a"}).json()
    assert c.get(f"/api/designs/{d2['id']}").json()["status"] == "READY"
