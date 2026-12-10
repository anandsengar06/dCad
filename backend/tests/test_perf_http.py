"""HTTP performance behaviour (docs/PERFORMANCE.md): hashed assets are cached for a year, index.html is always revalidated, text answers are
gzip-compressed, binary models are not, and a 3D model is revalidated with its ETag (304, no second download)."""
import shutil

import pytest
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings

from conftest import CONFIG, ROOT


@pytest.fixture()
def client(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>DroneCAD</title><div id=root></div>")
    (dist / "assets" / "index-abc123.js").write_text("console.log('x');\n" * 400)
    monkeypatch.setenv("DRONECAD_STATIC_DIR", str(dist))
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    c.pid = c.post("/api/projects", json={"name": "T"}).json()["id"]
    return c


def test_hashed_assets_cached_and_compressed(client):
    r = client.get("/assets/index-abc123.js", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert r.headers.get("content-encoding") == "gzip"
    assert r.text.startswith("console.log")                       # the client decodes it transparently


def test_index_always_revalidated(client):
    for path in ("/", "/designs/5/view"):                         # client-side routes fall back to index.html
        r = client.get(path)
        assert r.status_code == 200 and "DroneCAD" in r.text
        assert r.headers["cache-control"] == "no-cache"
    assert client.get("/api/does-not-exist").status_code == 404


def test_json_gzip_only_when_asked(client):
    for i in range(30):
        client.post("/api/projects", json={"name": f"Project number {i} with a reasonably long name"})
    plain = client.get("/api/projects", headers={"Accept-Encoding": "identity"})
    gz = client.get("/api/projects", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in plain.headers
    assert gz.headers.get("content-encoding") == "gzip"
    assert gz.json() == plain.json()


def test_model_glb_etag_revalidation(client):
    with open(ROOT / "samples" / "cad" / "wing_rough.step", "rb") as f:
        u = client.post(f"/api/projects/{client.pid}/uploads", files={"file": ("wing_rough.step", f)}, data={"part_hint": "auto"}).json()
    a = u["ingest"]["analysis"]
    r = client.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": a["unit_scale"],
                                                             "accept_unit_scale": a["unit_needs_confirmation"], "confirmed_by": "alice", "material_id": "epp_30"})
    assert r.status_code == 200 and r.json()["status"] == "READY"
    g = client.get(f"/api/uploads/{u['id']}/glb", headers={"Accept-Encoding": "gzip"})
    assert g.status_code == 200 and g.content[:4] == b"glTF"
    assert "content-encoding" not in g.headers                    # binary model: never compressed on the fly
    assert g.headers["cache-control"] == "no-cache" and g.headers["etag"]
    again = client.get(f"/api/uploads/{u['id']}/glb", headers={"If-None-Match": g.headers["etag"]})
    assert again.status_code == 304 and again.content == b""
    other = client.get(f"/api/uploads/{u['id']}/glb", headers={"If-None-Match": '"something-else"'})
    assert other.status_code == 200 and other.content == g.content
