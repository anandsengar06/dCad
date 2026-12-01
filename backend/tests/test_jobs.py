import os
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from conftest import CONFIG, ROOT

CAD = ROOT / "samples" / "cad"


def _mk(tmp_path, backend):
    from dronecad.app.main import create_app
    from dronecad.app.settings import Settings
    cfg = tmp_path / "config"
    shutil.copytree(CONFIG, cfg)
    st = Settings.from_env(state_dir=tmp_path / "state", config_dir=cfg, job_backend=backend,
                           database_url=f"sqlite:///{tmp_path}/t.db")
    c = TestClient(create_app(st))
    c.pid = c.post("/api/projects", json={"name": "J"}).json()["id"]
    return c, st


def _wait(c, uid, want, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get(f"/api/uploads/{uid}").json()
        if s["status"] in want:
            return s
        time.sleep(0.2)
    raise AssertionError(f"timeout; last status {s['status']}")


def test_thread_backend_runs_async(tmp_path):
    c, _ = _mk(tmp_path, "thread")
    with open(CAD / "wing_rough.step", "rb") as f:
        u = c.post(f"/api/projects/{c.pid}/uploads", files={"file": ("w.step", f)}).json()
    s = _wait(c, u["id"], {"AWAITING_CONFIRMATION", "FAILED"})
    assert s["status"] == "AWAITING_CONFIRMATION"
    a = s["ingest"]["analysis"]
    c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": a["part_class"], "unit_scale": 1.0, "confirmed_by": "a"})
    assert _wait(c, u["id"], {"READY", "FAILED"})["status"] == "READY"


def test_dramatiq_backend_with_stub_broker(tmp_path, monkeypatch):
    dramatiq = pytest.importorskip("dramatiq")
    from dramatiq import Worker
    from dramatiq.brokers.stub import StubBroker
    monkeypatch.setenv("DRONECAD_NO_BROKER_INIT", "1")
    broker = StubBroker()
    broker.emit_after("process_boot")
    dramatiq.set_broker(broker)
    import sys
    sys.modules.pop("dronecad.app.worker", None)   # re-declare actors on the stub broker
    from dronecad.app import worker
    c, st = _mk(tmp_path, "dramatiq")
    monkeypatch.setenv("DRONECAD_STATE_DIR", str(st.state_dir))
    monkeypatch.setenv("DRONECAD_CONFIG_DIR", str(st.config_dir))
    monkeypatch.setenv("DATABASE_URL", st.database_url)
    worker._ctx.clear()
    w = Worker(broker, worker_timeout=100)
    w.start()
    try:
        with open(CAD / "wing_rough.step", "rb") as f:
            u = c.post(f"/api/projects/{c.pid}/uploads", files={"file": ("w.step", f)}).json()
        broker.join("default")
        w.join()
        s = c.get(f"/api/uploads/{u['id']}").json()
        assert s["status"] == "AWAITING_CONFIRMATION", s
        a = s["ingest"]["analysis"]
        c.post(f"/api/uploads/{u['id']}/confirm", json={"part_class": "wing", "unit_scale": 1.0, "confirmed_by": "a"})
        broker.join("default")
        w.join()
        assert c.get(f"/api/uploads/{u['id']}").json()["status"] == "READY"
    finally:
        w.stop()
        worker._ctx.clear()
