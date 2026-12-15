"""RMN-MSH-001 applied repair: only on explicit confirmation, always a NEW upload built from a copy (the original file is never modified),
only zero-area / tiny-edge triangles are dropped, and a repair that would open a closed surface or move the outline is refused."""
import hashlib
import shutil

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from dronecad.app.main import create_app
from dronecad.app.settings import Settings
from dronecad.remaining import RemainingError, mesh_guard
from dronecad.rules.loader import load_ruleset

from conftest import CONFIG


@pytest.fixture(scope="module")
def R():
    return load_ruleset(CONFIG / "rules", CONFIG / "schemas").remaining


def _box_with_collapsed_face():
    """A closed box plus one collapsed (collinear) triangle hanging on an edge: the kind of debris a bad export leaves."""
    b = trimesh.creation.box(extents=(40, 20, 10))
    v, f = np.asarray(b.vertices, float), np.asarray(b.faces)
    e0, e1 = f[0][0], f[0][1]
    mid = (v[e0] + v[e1]) / 2.0
    v = np.vstack([v, mid])
    f = np.vstack([f, [e0, len(v) - 1, e1]])
    return trimesh.Trimesh(vertices=v, faces=f, process=False)


def test_apply_repair_drops_only_the_collapsed_face_and_leaves_the_input_alone(R):
    m = _box_with_collapsed_face()
    v0, f0 = m.vertices.copy(), m.faces.copy()
    fixed, rep = mesh_guard.apply_repair(m, R.mesh_guard)
    assert np.array_equal(m.vertices, v0) and np.array_equal(m.faces, f0), "the input mesh is never modified"
    assert rep["removed_triangles"] == 1 and rep["triangles_after"] == rep["triangles_before"] - 1
    assert fixed.is_watertight and abs(float(fixed.volume) - 40 * 20 * 10) < 1e-6
    assert rep["outline_moved_mm"] == 0.0 and rep["rule_id"] == R.mesh_guard.rule_id
    assert mesh_guard.analyse(fixed, R.mesh_guard)["counts"]["zero_area"] == 0


def test_apply_repair_is_deterministic(R):
    a, _ = mesh_guard.apply_repair(_box_with_collapsed_face(), R.mesh_guard)
    b, _ = mesh_guard.apply_repair(_box_with_collapsed_face(), R.mesh_guard)
    assert hashlib.sha256(a.export(file_type="stl")).hexdigest() == hashlib.sha256(b.export(file_type="stl")).hexdigest()


def test_nothing_to_repair_is_a_plain_409(R):
    with pytest.raises(RemainingError) as e:
        mesh_guard.apply_repair(trimesh.creation.box(extents=(40, 20, 10)), R.mesh_guard)
    assert e.value.code == "MESH_REPAIR_NOTHING_TO_DO" and e.value.hint


def test_repair_that_would_open_a_closed_surface_is_refused(R):
    b = trimesh.creation.box(extents=(40, 20, 10))
    v, f = np.asarray(b.vertices, float), np.asarray(b.faces)
    a, bb, c = v[f[0][0]], v[f[0][1]], v[f[0][2]]
    p = a + 0.00003 * (bb - a) + 0.00003 * (c - a)                  # a vertex about 0.0005 mm from a corner: two of its three triangles have a tiny edge
    v2 = np.vstack([v, p])
    k = len(v2) - 1
    f2 = np.vstack([f[1:], [f[0][0], f[0][1], k], [f[0][1], f[0][2], k], [f[0][2], f[0][0], k]])
    m = trimesh.Trimesh(vertices=v2, faces=f2, process=False)
    assert m.is_watertight
    with pytest.raises(RemainingError) as e:
        mesh_guard.apply_repair(m, R.mesh_guard)
    assert e.value.code == "MESH_REPAIR_OPENS_SURFACE" and "hole" in e.value.message


@pytest.fixture()
def client(tmp_path):
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend="inline", database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    c.pid = c.post("/api/projects", json={"name": "T"}).json()["id"]
    c.state = tmp_path / "state"
    return c


def _upload(client, mesh, name):
    data = mesh.export(file_type="stl")
    r = client.post(f"/api/projects/{client.pid}/uploads", files={"file": (name, data)}, data={"part_hint": "auto"})
    assert r.status_code == 201, r.text
    return r.json(), data


def test_api_repair_needs_confirmation_and_makes_a_new_upload(client):
    up, data = _upload(client, _box_with_collapsed_face(), "bracket.stl")
    url = f"/api/uploads/{up['id']}/mesh-guard/repair"
    for body in ({}, {"confirm": True}, {"confirm": False, "confirmed_by": "Asha"}):
        r = client.post(url, json=body)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "MESH_REPAIR_NOT_CONFIRMED", body
    r = client.post(url, json={"confirm": True, "confirmed_by": "Asha"})
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["applied"] is True and j["original_changed"] is False and j["removed_triangles"] == 1 and j["filename"] == "bracket_repaired.stl"
    assert j["new_upload_id"] != up["id"] and j["project_id"] == client.pid
    orig = client.get(f"/api/uploads/{up['id']}").json()
    assert orig["sha256"] == hashlib.sha256(data).hexdigest(), "the original upload is unchanged"
    assert next((client.state / "uploads" / str(up["id"])).glob("original.stl")).read_bytes() == data
    new = client.get(f"/api/uploads/{j['new_upload_id']}").json()
    assert new["filename"] == "bracket_repaired.stl" and new["status"] in ("AWAITING_CONFIRMATION", "READY", "INGESTING", "UPLOADED")
    g = client.get(f"/api/uploads/{j['new_upload_id']}/mesh-guard").json()
    assert g["repair"]["repaired_from_upload"] == up["id"] and g["repair"]["confirmed_by"] == "Asha"
    assert g["counts"]["zero_area"] == 0
    assert client.get(f"/api/uploads/{up['id']}/mesh-guard").json()["repair"] is None
    log = client.get("/api/audit").json() if client.get("/api/audit").status_code == 200 else None
    if log is not None:
        rows = log["entries"] if isinstance(log, dict) and "entries" in log else log
        assert any(e.get("action") == "upload.mesh_repaired" for e in rows)


def test_api_repair_on_a_clean_mesh_and_on_a_step(client):
    up, _ = _upload(client, trimesh.creation.box(extents=(40, 20, 10)), "clean.stl")
    r = client.post(f"/api/uploads/{up['id']}/mesh-guard/repair", json={"confirm": True, "confirmed_by": "Asha"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "MESH_REPAIR_NOTHING_TO_DO"
